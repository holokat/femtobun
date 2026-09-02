# Bunlog

Bunlog is a loopback-only web interface for the Femtobun v0.3 Apache Common Log Format kernel. It accepts a log as a streamed `application/octet-stream` upload and rejects files above 256 MiB before reading the body. It temporarily stores one upload at a time in the private `app/.sandbox-work/bunlog-app-runtime` directory. The local API returns an allowlisted aggregate only, with every `u64` value encoded as exact decimal text.

Run it from the Femtobun project root:

```sh
python3 app/server.py
```

Open `http://127.0.0.1:8765`. No browser is launched by the server. Femtobun-only analysis is the default. The comparison option runs Femtobun, C, and Rust on the same upload and rejects any aggregate mismatch. It targets 64 MiB of parser input, capped at 1,000,000 passes; inputs at least 64 MiB run once, while very small inputs can fall short of the target. The displayed interval includes kernel calls, summary validation, checksum mixing, and loop control. It excludes upload, compilation, mapping, prefaulting, warmup, process launch, and JSON output. This is a local diagnostic measurement, not benchmark evidence.

All compilation and native execution are launched through `sandbox/run` with `FBU_SANDBOX_WORK_DIR` set to Bunlog's runtime root. The inner runner refuses direct execution without the sandbox marker. The sandbox is process isolation for this reviewed project, not a virtual machine for hostile native code. Bunlog does not support chunked uploads because it requires a bounded `Content-Length` before accepting a file.

The server removes its temporary upload before returning success. It also removes stale upload files when it starts. A forced shutdown or power loss can leave a `0600` upload inside the `0700` runtime directory until the next launch. If deletion fails during normal operation, the UI reports a cleanup error instead of reporting success.

Bunlog has no authentication. Keep it on loopback, do not port-forward it, and do not place it behind a public reverse proxy. It accepts the exact [`clf_summary/0` profile](../SPEC.md#common-log-format-profile), not Apache Combined Log Format. Malformed physical lines are counted and excluded from status, method, and byte totals. Use `examples/apache_common.log` for a smoke test, and stop the server with Ctrl-C.

Requirements: macOS, Python 3.9 or later, and a full Xcode installation selected through `xcode-select` or `FBU_DEVELOPER_DIR`. Standalone Command Line Tools do not provide the SDK layout expected by Bunlog. Rust is required only for the three-engine comparison. The app uses the Python standard library and the existing Femtobun code and toolchains.
