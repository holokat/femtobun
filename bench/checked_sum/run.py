"""Compare scalar and NEON builds of the same checked_sum module."""

import csv
import itertools
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        source = directory / "kernel.c"
        subprocess.run([str(ROOT / "fbu"), "emit-c", "--symbol",
                        "kernel", str(ROOT / "examples/checked_sum.fbu"), str(source)],
                       check=True, stdout=subprocess.DEVNULL)
        flags = ["clang", "-O3", "-std=c11"]
        objects = []
        for variant in ("scalar", "optimized"):
            obj = directory / (variant + ".o")
            defines = ["-DFBU_CHECKED_SUM_SCALAR"] if variant == "scalar" else []
            subprocess.run([*flags, *defines, "-Dkernel=" + variant, "-c", source,
                            "-o", obj], check=True)
            objects.append(obj)
        driver = directory / "compare"
        subprocess.run([*flags, Path(__file__).with_name("compare.c"), *objects,
                        "-o", driver], check=True)
        folder = Path("/usr/bin")
        sizes = [str(p.stat().st_size) for p in sorted(folder.iterdir())
                 if not p.is_symlink() and p.is_file()] if folder.is_dir() else []
        result = subprocess.run([driver], input="\n".join(sizes), text=True,
                                stdout=subprocess.PIPE, check=True)
    sys.stdout.write(result.stdout)
    rows = csv.DictReader(result.stdout.splitlines())
    for key, group in itertools.groupby(rows, lambda r: (r["pattern"], r["items"])):
        ratios = [float(r["scalar_ns"]) / float(r["optimized_ns"]) for r in group]
        print(*key, f"{statistics.median(ratios):.2f}x", file=sys.stderr)


if __name__ == "__main__":
    main()
