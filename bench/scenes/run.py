"""Validate a generated scene against a spatially binned full redraw."""

import argparse
import csv
import json
import subprocess
import tempfile
from pathlib import Path
from statistics import median

from workloads import board

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def generate(folder, source, target):
    dest = folder / ("scene.h" if target == "c" else "scene.metal")
    subprocess.run([ROOT / "fbu", "scene", source, "--target", target, "-o", dest],
                   check=True, stdout=subprocess.DEVNULL)
    return dest


def cpu(folder, scene, output):
    generate(folder, scene, "c")
    executable = folder / "cpu"
    subprocess.run(["clang", "-std=c11", "-O3", "-ffp-contract=off", "-I", folder,
                    HERE / "cpu.c", "-lm", "-o", executable], check=True)
    result = subprocess.run([executable], capture_output=True, text=True)
    print(result.stderr, end="")
    result.check_returncode()
    output.write_text(result.stdout)
    rows = list(csv.DictReader(result.stdout.splitlines()))
    print(scene.stem, "median ns, full and retained",
          *(median(int(r[k]) for r in rows) for k in ("full_ns", "retained_ns")),
          "median paired speedup", median(int(r["full_ns"])/int(r["retained_ns"]) for r in rows),
          "median tiles", median(int(r["tiles"]) for r in rows), flush=True)


def metal(folder, scene, output, frames, video):
    generate(folder, scene, "c")
    shader = generate(folder, scene, "metal")
    report = json.loads(subprocess.check_output([ROOT / "fbu", "scene", scene]))
    width, height = report["dimensions"]
    subprocess.run(["clang", "-O3", "-fobjc-arc", "-framework", "Foundation",
                    "-framework", "Metal", "-framework", "ImageIO", "-framework", "CoreGraphics",
                    "-I", folder, HERE / "render.m", "-o", folder / "render"], check=True)
    render = [folder / "render", shader, output, str(frames), str(int(video))]
    if video:
        with subprocess.Popen(render, stdout=subprocess.PIPE) as source:
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "rawvideo",
                                "-pixel_format", "rgba", "-video_size", f"{width}x{height}",
                                "-framerate", "24", "-i", "-", "-c:v", "libx264", "-pix_fmt",
                                "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                                "-crf", "15", "-movflags", "+faststart", output / "scene.mp4"],
                               stdin=source.stdout, check=True)
            finally:
                source.stdout.close()
            if source.wait():
                raise RuntimeError("Metal frame validation failed")
    else:
        subprocess.run(render, check=True)
    rows = list(csv.DictReader((output / "metal.csv").read_text().splitlines()))[2:]
    for clock in ("gpu", "wall"):
        ratios = [float(r[f"full_{clock}_ms"]) / float(r[f"retained_{clock}_ms"])
                  for r in rows if float(r[f"retained_{clock}_ms"]) > 0]
        if ratios:
            print(f"Metal {clock}, full / retained: {median(ratios):.3f}x")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", type=Path, help="render a .fbs scene on Metal instead of the CPU trials")
    parser.add_argument("--frames", type=int, default=96)
    parser.add_argument("--video", action="store_true", help="stream RGBA to ffmpeg")
    args = parser.parse_args()
    if (args.video and not args.scene) or not 1 <= args.frames <= 3600:
        parser.error("--video requires --scene and --frames must be between 1 and 3600")
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.scene:
            metal(folder, args.scene, args.output, args.frames, args.video)
            return
        for moving in (1, 216):
            source = folder / f"board-{moving}.fbs"
            source.write_text(board(moving))
            cpu(folder, source, args.output / (source.stem + ".csv"))


if __name__ == "__main__":
    main()
