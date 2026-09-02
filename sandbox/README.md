# Sandboxed execution

`safe_exec.py` runs a command through the built-in macOS sandbox. The profile denies network access and permits writes only under the selected disposable work directory. File-content reads are limited to the project, work directory, selected Python runtime, active Xcode installation, Cargo binary directory, Rust toolchains plus Rustup settings and update hashes, and required operating-system paths. It does not grant content access to unrelated files in the user profile. File metadata remains globally readable. The wrapper also applies these controls:

- 60 CPU seconds per process
- 4 GB sampled aggregate resident-memory ceiling for the original process group and observed descendants
- 512 MB output file size
- 128 open files per process
- 128 monitored processes
- an inherited total-user-process limit set to the launch-time count plus 128, capped by the existing hard limit
- no core dumps
- a finite positive five-minute wall timeout by default

The memory ceiling is sampled, not a kernel-enforced aggregate limit. The 512 MB ceiling is per file, not an aggregate work-directory quota. The monitor follows the original process group and descendants it observes, even after an observed child changes parent or process group. A child that reparents and changes process group before the first observation can evade that monitor. Inherited CPU, file, descriptor, sandbox, and user-process limits still apply. SIGINT, SIGTERM, SIGHUP, and unexpected supervisor exceptions trigger cleanup of the original process group and observed descendants.

This is process isolation for reviewed code and accidental failures, not a virtual machine or a hard boundary for hostile native code. It shares the macOS kernel, permits broad Mach service lookup for the toolchains, and cannot contain a kernel vulnerability. Use a hardware-backed VM for adversarial compiler input, unreviewed third-party executables, or secrets that must be isolated from the process.

Example:

```sh
sandbox/run --python -m unittest discover -s tests -v
```

Choose a separate disposable directory for a run with:

```sh
FBU_SANDBOX_WORK_DIR="$PWD/.sandbox-work/manual" \
  sandbox/run --python -m unittest discover -s tests -v
```

For short commands, `sandbox/run` applies the same wrapper with the repository and disposable work paths preselected:

```sh
sandbox/run ./fbu verify examples/sum_even_squares.fbu
```

Set `FBU_SANDBOX_WORK_DIR` to choose another child of `.sandbox-work`. Set `FBU_ALLOWED_WORK_ROOT` as well when an external disposable root is required. `FBU_SANDBOX_TIMEOUT` selects a finite positive wall timeout in seconds. `FBU_PYTHON` and `FBU_DEVELOPER_DIR` select non-default Python and Xcode installations.
