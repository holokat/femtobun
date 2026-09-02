# Boulderbun

Boulderbun is a read-only macOS large-file scanner with two builds:

- **Boulderbun Femtobun** sums file sizes with C generated from the 40-byte Femtobun `checked_sum` module.
- **Boulderbun Swift** uses a checked Swift loop.

Both builds use the same SwiftUI view, folder enumeration, ranking code, timing code, and release optimization settings. Only the size-summing engine changes.

## Build and run

```sh
cd apps/boulderbun
./build-apps.sh
open ".build/apps/Boulderbun Femtobun.app"
open ".build/apps/Boulderbun Swift.app"
```

Choose the same folder in each app. Compare the engine rate, not only scan time. Total scan time includes macOS directory enumeration and metadata access, which often costs much more than summing the collected sizes.

Run the tests with:

```sh
swift test -c release
```

Regenerate the checked-in C kernel from the canonical Femtobun module with:

```sh
./regenerate-kernel.sh
```

## Safety boundary

Boulderbun asks the user to choose one folder. It reads directory entries and file-size metadata. It does not open file contents, upload data, move files, or delete files. Symbolic links are not followed.

## Measurement boundary

The app reports three different measurements:

- **Scan time** includes folder enumeration, metadata reads, ranking, and one checked sum.
- **Engine pass** times one checked sum over the collected file sizes.
- **Engine rate** repeats that checked sum over the real selected sizes for at least 150 milliseconds and reports processed size values per second.

This design can reveal a compute difference without presenting disk or operating-system time as language performance. Results remain machine, folder, cache, compiler, and thermal-state specific.
