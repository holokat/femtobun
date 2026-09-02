"""Command-line interface for agents and build systems."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

from .agent import apply_transaction, dependency_slice, semantic_diff
from .checked_sum import CheckedSum
from .clf import ClfSummary
from .codec import content_hash, decode, encode
from .lower import analyze, emit_c, interpret
from .model import ByteBufferInput, FbuError, program_from_dict


class AgentArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise FbuError("E_ARGUMENT", message)


def _json_value(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FbuError("E_JSON", f"cannot read JSON from {path}: {error}") from error


def _json_file(path: Path) -> Dict[str, Any]:
    raw = _json_value(path)
    if not isinstance(raw, dict):
        raise FbuError("E_JSON", f"{path} must contain a JSON object")
    return raw


def _module(path: Path):
    try:
        return decode(path.read_bytes())
    except OSError as error:
        raise FbuError("E_IO", f"cannot read {path}: {error}") from error


def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise FbuError("E_IO", f"cannot write {path}: {error}") from error


def _atomic_write_text(path: Path, value: str) -> None:
    _atomic_write_bytes(path, value.encode("utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = AgentArgumentParser(prog="fbu", description="Femtobun v0.4 compiler and agent protocol")
    commands = parser.add_subparsers(dest="command", required=True)

    pack = commands.add_parser("pack", help="verify JSON and write canonical .fbu")
    pack.add_argument("source", type=Path)
    pack.add_argument("output", type=Path)

    unpack = commands.add_parser("unpack", help="render canonical .fbu as JSON")
    unpack.add_argument("module", type=Path)

    verify = commands.add_parser("verify", help="verify a canonical module")
    verify.add_argument("module", type=Path)

    inspect = commands.add_parser("inspect", help="inspect a module or dependency slice")
    inspect.add_argument("module", type=Path)
    inspect.add_argument("--node", type=int)

    analysis = commands.add_parser("analyze", help="report static resources and selected lowering")
    analysis.add_argument("module", type=Path)
    analysis.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)

    lower = commands.add_parser("emit-c", help="emit C11-mode code using Clang/GCC extensions")
    lower.add_argument("module", type=Path)
    lower.add_argument("output", type=Path)
    lower.add_argument("--symbol", default="fbu_kernel")
    lower.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)

    compile_cmd = commands.add_parser("compile", help="compile a module to a native object")
    compile_cmd.add_argument("module", type=Path)
    compile_cmd.add_argument("output", type=Path)
    compile_cmd.add_argument("--symbol", default="fbu_kernel")
    compile_cmd.add_argument("--specialize", action=argparse.BooleanOptionalAction, default=True)
    compile_cmd.add_argument("--clang", default="clang")
    compile_cmd.add_argument("--keep-c", type=Path)

    run = commands.add_parser("run", help="execute with the reference interpreter")
    run.add_argument("module", type=Path)
    run.add_argument("input", type=int)

    run_buffer = commands.add_parser("run-buffer", help="execute a buffer module with a JSON array")
    run_buffer.add_argument("module", type=Path)
    run_buffer.add_argument("input", type=Path)

    run_bytes = commands.add_parser("run-bytes", help="execute a byte-buffer module with a raw file")
    run_bytes.add_argument("module", type=Path)
    run_bytes.add_argument("input", type=Path)

    patch = commands.add_parser("apply", help="apply an atomic stable-ID patch")
    patch.add_argument("module", type=Path)
    patch.add_argument("patch", type=Path)
    patch.add_argument("output", type=Path)

    diff = commands.add_parser("diff", help="produce a semantic stable-ID diff")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    return parser


def execute(args: argparse.Namespace) -> None:
    if args.command == "pack":
        program = program_from_dict(_json_file(args.source))
        data = encode(program)
        _atomic_write_bytes(args.output, data)
        _print({"ok": True, "bytes": len(data), "output": str(args.output), "sha256": content_hash(data)})
    elif args.command == "unpack":
        _print(_module(args.module).to_dict())
    elif args.command == "verify":
        program = _module(args.module)
        _print({"ok": True, "program_id": program.program_id, "sha256": content_hash(program)})
    elif args.command == "inspect":
        program = _module(args.module)
        _print(program.to_dict() if args.node is None else dependency_slice(program, args.node))
    elif args.command == "analyze":
        _print(analyze(_module(args.module), specialize=args.specialize))
    elif args.command == "emit-c":
        text = emit_c(_module(args.module), specialize=args.specialize, symbol=args.symbol)
        _atomic_write_text(args.output, text)
        _print({"ok": True, "bytes": len(text.encode("utf-8")), "output": str(args.output)})
    elif args.command == "compile":
        text = emit_c(_module(args.module), specialize=args.specialize, symbol=args.symbol)
        c_path = args.keep_c or args.output.with_suffix(".generated.c")
        _atomic_write_text(c_path, text)
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise FbuError("E_IO", f"cannot create output directory {args.output.parent}: {error}") from error
        command = [args.clang, "-std=c11", "-O3", "-DNDEBUG", "-c", str(c_path), "-o", str(args.output)]
        try:
            completed = subprocess.run(command, text=True, capture_output=True)
        except OSError as error:
            raise FbuError("E_BACKEND", f"cannot start Clang: {error}") from error
        if completed.returncode:
            raise FbuError("E_BACKEND", completed.stderr.strip() or "Clang failed")
        if args.keep_c is None:
            c_path.unlink()
        _print({"ok": True, "command": command, "output": str(args.output)})
    elif args.command == "run":
        program = _module(args.module)
        _print({"ok": True, "input": args.input, "result": interpret(program, args.input)})
    elif args.command == "run-buffer":
        values = _json_value(args.input)
        if not isinstance(values, list):
            raise FbuError("E_JSON", f"{args.input} must contain a JSON array")
        result = interpret(_module(args.module), values)
        if isinstance(result, CheckedSum):
            result = result.to_dict()
        _print({"ok": True, "input_items": len(values), "result": result})
    elif args.command == "run-bytes":
        program = _module(args.module)
        if not isinstance(program.input, ByteBufferInput):
            raise FbuError("E_INTERPRETER", "run-bytes requires a CLF summary module")
        try:
            input_size = args.input.stat().st_size
            if input_size > program.input.maximum_bytes:
                raise FbuError(
                    "E_PRECONDITION",
                    "byte buffer length is outside the declared bound",
                )
            with args.input.open("rb") as handle:
                values = handle.read(program.input.maximum_bytes + 1)
        except OSError as error:
            raise FbuError("E_IO", f"cannot read {args.input}: {error}") from error
        if len(values) > program.input.maximum_bytes:
            raise FbuError(
                "E_PRECONDITION",
                "byte buffer length is outside the declared bound",
            )
        result = interpret(program, values)
        if not isinstance(result, ClfSummary):  # pragma: no cover, guarded by input type
            raise FbuError("E_INTERPRETER", "run-bytes requires a CLF summary module")
        _print({"ok": True, "input_bytes": len(values), "result": result.to_dict()})
    elif args.command == "apply":
        result = apply_transaction(_module(args.module), _json_file(args.patch))
        data = encode(result)
        _atomic_write_bytes(args.output, data)
        _print({"ok": True, "output": str(args.output), "sha256": content_hash(data)})
    elif args.command == "diff":
        _print(semantic_diff(_module(args.before), _module(args.after)))
    else:  # pragma: no cover
        raise FbuError("E_COMMAND", f"unsupported command {args.command!r}")


def main(argv: list[str] | None = None) -> int:
    try:
        execute(build_parser().parse_args(argv))
        return 0
    except FbuError as error:
        print(json.dumps({"ok": False, "error": error.as_dict()}, sort_keys=True), file=sys.stderr)
        return 2
    except OSError as error:
        wrapped = FbuError("E_IO", str(error))
        print(json.dumps({"ok": False, "error": wrapped.as_dict()}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
