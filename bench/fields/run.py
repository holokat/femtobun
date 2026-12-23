"""Build the same field with and without periodic storage and measure both."""

import argparse
import csv
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def generate(folder, name, target, dense=False):
    dest = folder / (("dense" if dense else "field") + (".metal" if target == "metal" else ".h"))
    subprocess.run([ROOT / "fbu", "field", ROOT / "examples/fields" / (name + ".fbf"),
                    "--target", target, "-o", dest, *(["--dense"] if dense else [])],
                   check=True, stdout=subprocess.DEVNULL)
    return dest


def cpu(folder, name, output):
    generate(folder, name, "c")
    dense = generate(folder, name, "c", True)
    clang = ["clang", "-std=c11", "-O3", "-ffp-contract=off"]
    subprocess.run([*clang, "-Dfbu_bake=full", "-Dfbu_update=full_update", "-x", "c",
                    "-c", dense, "-o", folder / "dense.o"], check=True)
    subprocess.run([*clang, "-D" + name.upper(), "-I", folder,
                    HERE / "cpu.c", folder / "dense.o", "-lm", "-o", folder / "cpu"], check=True)
    frame = [output / "studio.ppm"] if name == "studio" else []
    result = subprocess.run([folder / "cpu", *frame], stdout=subprocess.PIPE, text=True, check=True)
    (output / (name + ".csv")).write_text(result.stdout)
    rows = list(csv.DictReader(result.stdout.splitlines()))
    rows_ns = [[float(row[k]) for row in rows] for k in ("dense_ns", "optimized_ns", "manual_local_ns")]
    ratio = median(a / b for a, b in zip(*rows_ns[:2]))
    print(name, "median ns (dense, optimized, manual if applicable)", *map(median, rows_ns),
          "paired speedup", round(ratio, 2), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--metal", action="store_true")
    parser.add_argument("--video", action="store_true", help="also stream 64 frames to ffmpeg")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name in ("studio", "terrain", "resonance"):
            cpu(folder, name, args.output)
        if args.metal or args.video:
            generate(folder, "resonance", "metal")
            generate(folder, "resonance", "metal", True)
            # A second baseline bakes just the 512 x 128 coordinates the mesh uses.
            visible = folder / "visible.fbf"
            source = (ROOT / "examples/fields/resonance.fbf").read_text()
            visible.write_text(source.replace("grid 2048 2048", "grid 512 128"))
            subprocess.run([ROOT / "fbu", "field", visible, "--target", "metal", "--dense",
                            "-o", folder / "visible.metal"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["clang", "-O3", "-ffp-contract=off", "-fobjc-arc",
                            "-framework", "Foundation", "-framework", "Metal",
                            "-framework", "ImageIO", "-framework", "CoreGraphics",
                            "-I", folder, HERE / "render.m", "-o", folder / "render"], check=True)
            render = [folder / "render", folder, HERE / "surface.metal", args.output]
            subprocess.run(render, check=True)
            rows = list(csv.DictReader((args.output / "metal.csv").read_text().splitlines()))
            for clock in ("gpu", "wall"):
                for mode in ("dense", "visible"):
                    ratios = [float(r[f"{mode}_{clock}_ms"]) / float(r[f"tile_{clock}_ms"])
                              for r in rows]
                    print(f"Metal {clock}, {mode} / tile: {median(ratios):.3f}x")
            if args.video:
                with subprocess.Popen(render, stdout=subprocess.PIPE,
                                      env=dict(os.environ, FBU_RENDER_RGBA="1")) as frames:
                    subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "rawvideo",
                                    "-pixel_format", "rgba", "-video_size", "1200x1200",
                                    "-framerate", "24", "-i", "-", "-c:v", "libx264",
                                    "-pix_fmt", "yuv420p", "-crf", "15", "-movflags", "+faststart",
                                    args.output / "resonance.mp4"], stdin=frames.stdout, check=True)
                    if frames.wait():
                        raise RuntimeError("Metal frame validation failed")


if __name__ == "__main__":
    main()
