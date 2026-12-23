"""Build the standalone macOS playground or measure the shared renderer."""
import argparse
import csv
import math
import plistlib
from pathlib import Path
from statistics import median
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
METHODS = ("femtobun", "dense", "tile", "direct", "femtobun_inline")


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, target, path in (("ridge", "c", "ridge.h"), ("lake", "metal", "field.metal")):
        subprocess.run([ROOT / "fbu", "field", ROOT / "examples/fields" / (name + ".fbf"),
                        "--target", target, "-o", folder / path], check=True, stdout=subprocess.DEVNULL)
    # Keep rounding consistent between generated statements and nested expressions.
    return ("#pragma clang fp contract(off)\n" + (folder / "field.metal").read_text() +
            "\n" + (HERE / "lake.metal").read_text())


def build(folder, name, executable, flags=()):
    frameworks = ["Foundation", "Metal", "ImageIO", "CoreGraphics"]
    if name == "playground":
        frameworks += ["AppKit", "MetalKit", "QuartzCore"]
    subprocess.run(["clang++", "-std=c++17", "-O3", "-ffp-contract=off", "-fobjc-arc",
                    "-Wall", "-Wextra", *flags, "-I", folder, HERE / (name + ".mm"),
                    *[arg for f in frameworks for arg in ("-framework", f)],
                    "-o", executable], check=True)


def app(folder, shader, destination):
    contents = destination / "Lakehouse.app/Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Resources").mkdir(exist_ok=True)
    build(folder, "playground", contents / "MacOS/Lakehouse")
    (contents / "Resources/lake.metal").write_text(shader)
    info = dict(CFBundleExecutable="Lakehouse", CFBundleName="Lakehouse",
                CFBundlePackageType="APPL", CFBundleIdentifier="org.femtobun.lakehouse",
                NSHighResolutionCapable=True, NSPrincipalClass="NSApplication")
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    print(contents.parent)


def summarize(path):
    def rows(filename):
        with (path / filename).open() as f:
            return list(csv.DictReader(f))
    frames, bakes, checks = (rows(name + ".csv") for name in ("timings", "bakes", "pixels"))
    if (len(checks) != 128 * 4 or
        {(int(r["tick"]), r["method"]) for r in checks} !=
        {(t, m) for t in range(128) for m in METHODS[1:]} or
            any(int(r["different_pixels"]) or int(r["max_channel_error"]) for r in checks)):
        raise ValueError("Missing or unequal frames")

    def series(data, method, metric):
        result = [float(r[metric]) for r in data if r["method"] == method]
        if not result or not all(math.isfinite(t) and t > 0 for t in result):
            raise ValueError("Invalid Metal timestamps")
        return result

    print("All four controls matched the generated tile at all 128 ticks.")
    ref = series(frames, "femtobun", "gpu_ms")
    print("Method             GPU p50    GPU p95    Wall p50    Bake p50    Paired GPU / FBU")
    for m in METHODS:
        measured = series(frames, m, "gpu_ms")
        if len(measured) != len(ref):
            raise ValueError("Missing method in frame measurements")
        times = sorted(measured)
        wall = series(frames, m, "wall_ms")
        ratio = median(t / f for t, f in zip(measured, ref))
        p95 = times[math.ceil(.95 * len(times)) - 1]
        bake = f'{1000 * median(series(bakes, m, "gpu_ms_per_dispatch")):.2f} µs' if m in METHODS[:3] else "inline"
        print(f"{m:17} {median(times):6.3f} ms  {p95:6.3f} ms   {median(wall):6.3f} ms  {bake:>10}   {ratio:.4f}×")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--app", action="store_true", help="build the app instead of benchmarking")
    parser.add_argument("--check", action="store_true", help="test the app offscreen")
    parser.add_argument("--app-dir", type=Path, help="optional destination for the .app only")
    parser.add_argument("--loops", type=int, default=5)
    parser.add_argument("--summary", action="store_true", help="read existing CSV files")
    args = parser.parse_args()
    if args.summary:
        summarize(args.output)
        return
    if not 1 <= args.loops <= 100:
        parser.error("--loops must be between 1 and 100")
    folder = args.output / "build"
    shader = generate(folder)
    if args.app:
        app(folder, shader, args.app_dir or args.output)
        return
    (folder / "lake.metal").write_text(shader)
    if args.check:
        build(folder, "playground", folder / "check", ["-DLAKE_CHECK"])
        subprocess.run([folder / "check", folder / "lake.metal", args.output], check=True)
        return
    build(folder, "lake", folder / "bench")
    subprocess.run([folder / "bench", folder / "lake.metal", args.output,
                    "1920", "1080", "bench", str(args.loops)], check=True)
    summarize(args.output)


if __name__ == "__main__":
    main()
