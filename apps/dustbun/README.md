# Dustbun

Dustbun is a local folder-size viewer powered by Femtobun 0.4. Choose a folder or a group of files to see the logical byte total, file count, empty-file count, space by filename type, and the ten largest files.

The app is aimed at ordinary computer users. It has one task: show what occupies a folder without reading file contents or changing anything.

## Run it

From the repository root:

```sh
python3 apps/dustbun/server.py
```

Open `http://127.0.0.1:8766` in Brave or another current browser. Stop the server with Ctrl-C.

The checked-in WebAssembly kernel is ready to use. Rebuild it only when the Femtobun module or compiler changes:

```sh
python3 apps/dustbun/build_wasm.py
```

The build uses the installed Clang `wasm32` target and the `rust-lld` bundled with Rust. It compiles the generated C but does not execute the resulting native object. No package installation is required on the recorded development machine.

## What Femtobun does

The browser enumerates the files the user selected and classifies each filename by extension. It passes only numeric byte lengths into the Femtobun program:

```text
checked_sum(elements(values))
```

Dustbun calls the same checked sum for each nonempty type group, then calls it once more over those group totals. Femtobun returns a wrapping `u64` total plus a sticky overflow flag at both levels. Dustbun refuses to show a total if either level overflows and checks that every selected file belongs to exactly one group.

The browser keeps filename classification and the largest-file list because those operations need names. Femtobun performs the byte aggregation. This boundary keeps names out of the kernel and gives the arithmetic an explicit one-pass, zero-allocation contract.

The build artifacts checked into `web/` are:

```text
Femtobun module:  40 bytes  36ca9613b96775e9127f8716b196cc928b74e5e2057051fc13f00ed1cae50029
WebAssembly:     296 bytes  61dae16b6408f2f2ea8fcd2b344577d5eabf09cd299eb71adbbfccbf3a36e0d8
```

`kernel-meta.json` records the module, generated-source, and WebAssembly hashes. The browser verifies the WebAssembly byte length and SHA-256 before instantiation, then runs boundary self-tests before accepting a folder. The module starts with 128 KiB of linear memory and has a fixed 64 MiB maximum. Memory grows only when a category needs more input space.

## Privacy and safety boundary

- Dustbun never calls `File.text()`, `File.arrayBuffer()`, or another content-reading API.
- Filenames, relative paths, and byte lengths remain in browser memory. They are rendered locally and are not submitted to the Python server.
- The server supports only allowlisted static `GET` routes. It has no upload endpoint, storage, cookies, analytics, external scripts, or external network integration.
- A strict content security policy limits scripts, styles, and connections to the loopback origin.
- The prebuilt Femtobun kernel runs as WebAssembly inside the browser sandbox. A WebAssembly trap ends that calculation and is shown as an error; it does not launch a native process.
- The static server binds to `127.0.0.1`. Keep it on loopback. Do not port-forward it or place it behind a public reverse proxy.

Dustbun is read-only. It cannot delete, move, rename, or modify selected files.

## Limits

- One analysis accepts at most 4,194,304 files, matching the canonical module bound.
- WebAssembly linear memory starts at 128 KiB and cannot grow beyond 64 MiB. JavaScript also retains the browser's `File` objects, one numeric size entry per file, type-group arrays, and the rendered result.
- Each size must fit in `u64`. The app rejects a complete or category total that wraps past `2^64 - 1`.
- Results use the logical file length reported by the browser. They do not include filesystem allocation overhead, directory entries, compression, snapshots, or freeable-space estimates.
- Type groups use filename extensions. Dustbun does not inspect file signatures, so an absent or misleading extension falls under `Other` or the extension's group.
- The folder picker can omit entries that the browser or operating system does not expose.
- The displayed kernel time measures only WebAssembly sum calls. It excludes file enumeration, grouping, top-file selection, memory copies, module loading, rendering, and server startup. It is a local diagnostic, not benchmark evidence.

## Tests

```sh
python3 -m unittest discover -s apps/dustbun/tests -v
```

The suite verifies the static-server allowlist and headers, rejects untrusted hosts and mutating methods, checks the artifact hashes, rebuilds the kernel for reproducibility, tests filename grouping and byte formatting in Node, and calls the WebAssembly ABI across normal and overflow inputs.
