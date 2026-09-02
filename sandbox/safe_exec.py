#!/usr/bin/env python3
"""Run one command under the Femtobun sandbox and resource limits."""

from __future__ import annotations

import argparse
import functools
import math
import os
import resource
import signal
import subprocess
import sys
import time
from pathlib import Path


MAX_RSS_KIB = 4 * 1024 * 1024
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_OPEN_FILES = 128
MAX_SANDBOX_PROCESSES = 128
MAX_CPU_SECONDS = 60
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORK_ROOT = PROJECT_ROOT / ".sandbox-work"


def developer_directory() -> Path:
    override = os.environ.get("FBU_DEVELOPER_DIR") or os.environ.get("DEVELOPER_DIR")
    if override:
        return Path(override).expanduser().resolve()
    try:
        completed = subprocess.run(
            ["/usr/bin/xcode-select", "-p"],
            text=True,
            capture_output=True,
            timeout=2,
            check=True,
        )
        return Path(completed.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        return Path("/usr")


def set_limits(max_user_processes: int) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (MAX_CPU_SECONDS, MAX_CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (MAX_OPEN_FILES, MAX_OPEN_FILES))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (max_user_processes, max_user_processes))


def process_table() -> dict[int, tuple[int, int, int]]:
    """Return PID to (parent PID, process group, resident KiB)."""
    completed = subprocess.run(
        ["/bin/ps", "-axo", "pid=,ppid=,pgid=,rss="],
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )
    table: dict[int, tuple[int, int, int]] = {}
    for line in completed.stdout.splitlines():
        fields = line.split()
        if len(fields) == 4:
            pid, parent, process_group, rss_kib = (int(field) for field in fields)
            table[pid] = (parent, process_group, rss_kib)
    return table


def monitored_usage(root_pid: int, tracked: set[int]) -> tuple[set[int], int]:
    """Track the original process group and every descendant observed from it."""

    table = process_table()
    live = {pid for pid in tracked if pid in table}
    if root_pid in table:
        live.add(root_pid)
    live.update(pid for pid, (_, process_group, _) in table.items() if process_group == root_pid)
    changed = True
    while changed:
        changed = False
        for pid, (parent, _, _) in table.items():
            if parent in live and pid not in live:
                live.add(pid)
                changed = True
    return live, sum(table[pid][2] for pid in live)


def current_user_processes() -> int:
    completed = subprocess.run(
        ["/bin/ps", "-axo", "uid="],
        text=True,
        capture_output=True,
        timeout=2,
        check=True,
    )
    user_id = os.getuid()
    return sum(1 for field in completed.stdout.split() if int(field) == user_id)


def kill_monitored(root_pid: int, tracked: set[int]) -> None:
    try:
        os.killpg(root_pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    for pid in sorted(tracked, reverse=True):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def terminate_and_wait(process: subprocess.Popen[bytes], tracked: set[int]) -> None:
    kill_monitored(process.pid, tracked)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        kill_monitored(process.pid, tracked)
        process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command and args.command[0] == "--":
        args.command = args.command[1:]
    if not args.command:
        parser.error("a command is required after --")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be a finite positive number")
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").exists():
        parser.error("safe_exec requires macOS with /usr/bin/sandbox-exec")

    allowed_work_root = Path(
        os.environ.get("FBU_ALLOWED_WORK_ROOT", str(DEFAULT_WORK_ROOT))
    ).expanduser().resolve()
    work_dir = args.work_dir.resolve()
    cwd = args.cwd.resolve()
    if not work_dir.is_relative_to(allowed_work_root) or work_dir == allowed_work_root:
        parser.error(f"work directory must be a child of {allowed_work_root}")
    if not cwd.is_relative_to(PROJECT_ROOT):
        parser.error(f"working directory must be inside {PROJECT_ROOT}")
    profile = Path(__file__).with_name("femtobun.sb").resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_dir = work_dir / "tmp"
    temp_dir.mkdir(exist_ok=True)
    module_cache = work_dir / "module-cache"
    module_cache.mkdir(exist_ok=True)
    cargo_home = work_dir / "cargo-home"
    cargo_home.mkdir(exist_ok=True)

    inherited_path = os.environ.get("PATH", "/usr/bin:/bin")
    python_bin = str(Path(sys.executable).parent)
    user_home = Path.home()
    source_cargo_home = Path(
        os.environ.get("CARGO_HOME", str(user_home / ".cargo"))
    ).expanduser().resolve()
    rustup_home = Path(
        os.environ.get("RUSTUP_HOME", str(user_home / ".rustup"))
    ).expanduser().resolve()
    selected_developer_dir = developer_directory()
    selected_developer_contents = (
        selected_developer_dir.parent
        if selected_developer_dir.name == "Developer"
        and selected_developer_dir.parent.name == "Contents"
        else selected_developer_dir
    )
    developer_bin = (
        selected_developer_dir
        / "Toolchains"
        / "XcodeDefault.xctoolchain"
        / "usr"
        / "bin"
    )
    macos_sdk = (
        selected_developer_dir
        / "Platforms"
        / "MacOSX.platform"
        / "Developer"
        / "SDKs"
        / "MacOSX.sdk"
    )
    environment = {
        "DEVELOPER_DIR": str(selected_developer_dir),
        "HOME": str(work_dir / "home"),
        "LANG": "C",
        "LC_ALL": "C",
        "PATH": f"{python_bin}:{developer_bin}:{inherited_path}",
        "PYTHONDONTWRITEBYTECODE": "1",
        "FBU_PYTHON_EXECUTABLE": str(Path(sys.executable).resolve()),
        "FBU_SANDBOX_ACTIVE": "1",
        "FBU_SANDBOX_WORK_DIR": str(work_dir),
        "CARGO_HOME": str(cargo_home),
        "CLANG_MODULE_CACHE_PATH": str(module_cache),
        "RUSTUP_HOME": str(rustup_home),
        "SWIFT_MODULE_CACHE_PATH": str(module_cache),
        "TMPDIR": str(temp_dir),
    }
    if macos_sdk.exists():
        environment["SDKROOT"] = str(macos_sdk.resolve())
    if os.environ.get("FBU_RUN_NATIVE_TESTS") == "1":
        environment["FBU_RUN_NATIVE_TESTS"] = "1"
    Path(environment["HOME"]).mkdir(exist_ok=True)
    command = [
        "/usr/bin/sandbox-exec",
        "-D",
        f"FBU_WORK_DIR={work_dir}",
        "-D",
        f"FBU_PROJECT_ROOT={PROJECT_ROOT}",
        "-D",
        f"FBU_DEVELOPER_DIR={selected_developer_dir}",
        "-D",
        f"FBU_DEVELOPER_CONTENTS={selected_developer_contents}",
        "-D",
        f"FBU_PYTHON_PREFIX={Path(sys.prefix).resolve()}",
        "-D",
        f"FBU_PYTHON_BASE_PREFIX={Path(sys.base_prefix).resolve()}",
        "-D",
        f"FBU_PYTHON_EXEC_ROOT={Path(sys.executable).parent}",
        "-D",
        f"FBU_CARGO_BIN={source_cargo_home / 'bin'}",
        "-D",
        f"FBU_RUSTUP_SETTINGS={rustup_home / 'settings.toml'}",
        "-D",
        f"FBU_RUSTUP_TOOLCHAINS={rustup_home / 'toolchains'}",
        "-D",
        f"FBU_RUSTUP_HASHES={rustup_home / 'update-hashes'}",
        "-f",
        str(profile),
        *args.command,
    ]
    try:
        max_user_processes = current_user_processes() + MAX_SANDBOX_PROCESSES
        if hasattr(resource, "RLIMIT_NPROC"):
            _, hard_process_limit = resource.getrlimit(resource.RLIMIT_NPROC)
            if hard_process_limit != resource.RLIM_INFINITY:
                max_user_processes = min(max_user_processes, hard_process_limit)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"safe_exec: cannot establish process limit: {error}", file=sys.stderr)
        return 125
    interrupted: int | None = None

    def request_shutdown(signum: int, _frame: object) -> None:
        nonlocal interrupted
        if interrupted is None:
            interrupted = signum

    handled_signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        handled_signals.append(signal.SIGHUP)
    previous_handlers = {item: signal.getsignal(item) for item in handled_signals}
    for item in handled_signals:
        signal.signal(item, request_shutdown)
    process: subprocess.Popen[bytes] | None = None
    tracked: set[int] = set()
    try:
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=environment,
                start_new_session=True,
                preexec_fn=functools.partial(set_limits, max_user_processes),
            )
        except (OSError, subprocess.SubprocessError) as error:
            print(f"safe_exec: cannot start sandbox: {error}", file=sys.stderr)
            return 125
        deadline = time.monotonic() + args.timeout
        reason = None
        tracked = {process.pid}
        quiet_samples = 0
        while True:
            if interrupted is not None:
                reason = f"supervisor received {signal.Signals(interrupted).name}"
                break
            if time.monotonic() >= deadline:
                reason = f"wall time exceeded {args.timeout:.1f} seconds"
                break
            try:
                tracked, rss_kib = monitored_usage(process.pid, tracked)
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                reason = f"resource monitor failed: {error}"
                break
            count = len(tracked)
            if count > MAX_SANDBOX_PROCESSES:
                reason = f"process count {count} exceeded {MAX_SANDBOX_PROCESSES}"
                break
            if rss_kib > MAX_RSS_KIB:
                reason = f"resident memory {rss_kib} KiB exceeded {MAX_RSS_KIB} KiB"
                break
            leader_done = process.poll() is not None
            if leader_done and not tracked:
                quiet_samples += 1
                if quiet_samples >= 2:
                    break
            else:
                quiet_samples = 0
            time.sleep(0.1)
        if reason is not None:
            terminate_and_wait(process, tracked)
            print(f"safe_exec: killed command because {reason}", file=sys.stderr)
            return 128 + interrupted if interrupted is not None else 124
        return int(process.returncode or 0)
    except BaseException:
        if process is not None:
            terminate_and_wait(process, tracked)
        raise
    finally:
        for item, previous in previous_handlers.items():
            signal.signal(item, previous)


if __name__ == "__main__":
    raise SystemExit(main())
