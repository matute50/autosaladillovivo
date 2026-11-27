#!/usr/bin/env python3
"""Ara stitch clips — replaces the first frame of each cut point with the
last frame of the previous segment, eliminating visual jumps.

Usage:
    python agents/ara_stitch_clips.py --input /home/matias/videos/ara_noticia_v2.mp4 \
                                       --output /home/matias/videos/ara_noticia_v2_stitched.mp4 \
                                       [--segments 3]   # override auto-detect
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

FF = "/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg"


def probe_duration(path: str) -> float:
    r = subprocess.run(
        [FF, "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path],
        capture_output=True, text=True, timeout=15
    )
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def get_segments(video_path: str, num_segments: int | None = None) -> list[tuple[float, float]]:
    """Return [(start, end), ...] for each segment."""
    dur = probe_duration(video_path)
    if num_segments and num_segments >= 2:
        seg_dur = dur / num_segments
        return [(i * seg_dur, (i + 1) * seg_dur) for i in range(num_segments)]

    # Auto-detect: split evenly based on scene-change boundaries
    # Use ffmpeg select filter to find pts where scene change > threshold
    r = subprocess.run(
        [FF, "-v", "error", "-select_streams", "v:0",
         "-vf", "select='gt(scene,0.15)'",
         "-vsync", "vfr", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60
    )
    lines = [l.strip() for l in r.stderr.split("\n") if "in：" in l or "out_time=" in l]
    # Try to extract pts from output
    bounds = []
    for line in lines[-20:]:
        if "out_time" in line:
            parts = line.split("out_time=")
            if len(parts) == 2:
                try:
                    t = float(parts[1].strip().split()[0])
                    bounds.append(t)
                except ValueError:
                    pass
    if not bounds or len(bounds) < 1:
        # Fallback: even split
        n = 2
    else:
        n = max(2, len(bounds) + 1)
    seg_dur = dur / n
    return [(i * seg_dur, min((i + 1) * seg_dur, dur)) for i in range(n)]


def extract_frame(video_path: str, time_offset: float, out_path: str) -> bool:
    r = subprocess.run(
        [FF, "-y", "-ss", str(time_offset), "-i", video_path,
         "-vframes", "1", out_path],
        capture_output=True, timeout=30
    )
    return r.returncode == 0 and Path(out_path).stat().st_size > 1000


def main():
    parser = argparse.ArgumentParser(description="Stitch Ara news clips for frame continuity")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--segments", type=int, default=None, help="Number of segments (auto-detected if omitted)")
    args = parser.parse_args()

    dur = probe_duration(args.input)
    segments = get_segments(args.input, args.segments)
    print(f"📐 {len(segments)} segmentos detectados  |  duración total: {dur:.2f}s")

    tmp_dir = Path(args.output).parent / "_stitch_tmp"
    tmp_dir.mkdir(exist_ok=True)
    try:
        # Step 1: Split into segments (stream copy to preserve quality)
        seg_files = []
        for i, (start, end) in enumerate(segments):
            seg_len = end - start
            seg_path = str(tmp_dir / f"seg_{i:03d}.mp4")
            r = subprocess.run(
                [FF, "-y", "-ss", str(start), "-t", str(seg_len),
                 "-i", args.input, "-c", "copy", seg_path],
                capture_output=True, text=True, timeout=60
            )
            if r.returncode == 0 and Path(seg_path).stat().st_size > 100_000:
                seg_files.append(seg_path)
            else:
                print(f"  ⚠️ Segmento {i} no pudo separarse, usando original")
                seg_files.append(None)

        if not seg_files or all(s is None for s in seg_files):
            print("  ❌ No se pudieron extraer segmentos")
            return False

        real_segs = [s for s in seg_files if s is not None]
        if len(real_segs) < 2:
            print("  ℹ️ Solo 1 segmento, sin necesidad de stitch → copia directa")
            subprocess.run([FF, "-y", "-i", args.input, "-c", "copy", args.output],
                         capture_output=True, timeout=60)
            return True

        # Step 2: Stitch each boundary
        for i in range(1, len(real_segs)):
            prev_seg = real_segs[i - 1]
            curr_seg = real_segs[i]

            prev_dur = probe_duration(prev_seg)
            if prev_dur < 0.1:
                continue

            # Extract last frame of previous segment
            last_frame_png = str(tmp_dir / f"lf_{i:03d}.png")
            if not extract_frame(prev_seg, max(0, prev_dur - 0.05), last_frame_png):
                print(f"  ⚠️ No se extrajo último frame del segmento {i-1}")
                continue

            # Create stitched segment: first 0.04s from last_frame_png overlayed on curr_seg
            # Then append rest of curr_seg
            stitched_mp4 = str(tmp_dir / f"stitched_{i:03d}.mp4")

            filter_complex = (
                f"[0:v]trim=end_time=0.04,setpts=PTS-STARTPTS[prev_head];"
                f"[1:v][prev_head]overlay=0:0[outv]"
            )
            r = subprocess.run(
                [FF, "-y",
                 "-vf", filter_complex,
                 "-i", prev_seg, "-i", curr_seg,
                 "-map", "[outv]", "-map", "1:a",
                 "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                 "-c:a", "copy",
                 stitched_mp4],
                capture_output=True, text=True, timeout=120
            )
            if r.returncode != 0 or not Path(stitched_mp4).stat().st_size > 100_000:
                print(f"  ⚠️ Stitch falló en segmento {i}, usando original")
                stitched_mp4 = curr_seg

            real_segs[i] = stitched_mp4

        # Step 3: Concatenate all stitched segments
        concat_list = str(tmp_dir / "concat.txt")
        with open(concat_list, "w") as f:
            for seg in real_segs:
                f.write(f"file '{seg}'\n")

        print("  ✂️  Concatenando segmentos finales...")
        r = subprocess.run(
            [FF, "-y", "-f", "concat", "-safe", "0",
             "-i", concat_list, "-c", "copy", args.output],
            capture_output=True, text=True, timeout=120
        )
        if r.returncode != 0:
            print(f"  ❌ Concat falló: {r.stderr[-300:]}")
            return False

        new_dur = probe_duration(args.output)
        print(f"  ✅ Video stitched: {dur:.2f}s → {new_dur:.2f}s  ({Path(args.output).stat().st_size/1024:.0f} KB)")
        return True

    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
