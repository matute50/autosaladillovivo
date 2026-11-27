#!/usr/bin/env python3
"""Exact frame-paste stitching: last frame of clip N = first frame of clip N+1."""
import argparse, subprocess, sys, os, tempfile, re
from pathlib import Path

FF = "/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffprobe"
FFMPEG = "/home/matias/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg"

def probe_duration(path):
    r = subprocess.run([FF, "-i", path],
                       capture_output=True, text=True, timeout=15)
    match = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr)
    if match:
        h, m, s = match.groups()
        return int(h)*3600 + int(m)*60 + float(s)
    return 0.0

def exact_stitch(clips, output):
    if len(clips) < 2:
        print("  ❌ Need at least 2 clips")
        return False

    print(f"  🎬 Exact frame-paste stitching {len(clips)} clips...")

    with tempfile.TemporaryDirectory() as tmpdir:
        processed = []
        for i, clip in enumerate(clips):
            if i == 0:
                processed.append(clip)
                continue

            prev = clips[i-1]
            curr = clip

            # Get duration of previous clip
            dur_prev = probe_duration(prev)
            if dur_prev <= 0:
                print(f"  ❌ Invalid duration for clip {i}")
                return False

            # Extract last frame of previous clip (0.04s before end)
            last_frame = os.path.join(tmpdir, f"last_{i-1}.png")
            r = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{dur_prev - 0.04}", "-i", prev, "-vframes", "1", "-q:v", "2", last_frame],
                               capture_output=True, timeout=10)
            if r.returncode != 0 or not os.path.exists(last_frame):
                print(f"  ❌ Failed to extract last frame of clip {i}: {r.stderr[-200:]}")
                return False

            # Create a version of current clip with first frame replaced
            temp_curr = os.path.join(tmpdir, f"curr_{i}.mp4")
            # First 0.04s segment (replaced with last_frame)
            seg1 = os.path.join(tmpdir, f"seg1_{i}.mp4")
            r = subprocess.run([
                FFMPEG, "-y", "-loop", "1", "-i", last_frame, "-t", "0.04", "-vframes", "1", "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", seg1
            ], capture_output=True, timeout=15)
            if r.returncode != 0:
                print(f"  ❌ Failed to create seg1: {r.stderr[-200:]}")
                return False

            # Remainder of current clip (skip first 0.04s)
            seg2 = os.path.join(tmpdir, f"seg2_{i}.mp4")
            r = subprocess.run([
                FFMPEG, "-y", "-ss", "0.04", "-i", curr, "-c", "copy", seg2
            ], capture_output=True, timeout=15)
            if r.returncode != 0:
                print(f"  ❌ Failed to copy seg2: {r.stderr[-200:]}")
                return False

            # Concat seg1 + seg2
            list_file = os.path.join(tmpdir, f"list_{i}.txt")
            with open(list_file, "w") as f:
                f.write(f"file '{os.path.abspath(seg1)}'\n")
                f.write(f"file '{os.path.abspath(seg2)}'\n")

            r = subprocess.run([
                FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", temp_curr
            ], capture_output=True, timeout=15)
            if r.returncode != 0:
                print(f"  ❌ Failed to concat seg1+seg2: {r.stderr[-200:]}")
                return False

            processed.append(temp_curr)

        # Concat all processed clips with stream copy
        list_file = os.path.join(tmpdir, "concat_list.txt")
        with open(list_file, "w") as f:
            for p in processed:
                f.write(f"file '{os.path.abspath(p)}'\n")

        print("  🔗 Concatenating (stream copy)...")
        r = subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", output],
                           capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            print(f"  ✅ Video final: {output}")
            return True
        else:
            print(f"  ❌ Concat failed: {r.stderr[-400:]}")
            return False

def main():
    parser = argparse.ArgumentParser(description="Exact frame-paste stitching (last frame N = first frame N+1)")
    parser.add_argument("--clips", nargs="+", required=True, help="Clip files in order")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    clips = [Path(c) for c in args.clips]
    for c in clips:
        if not c.exists():
            print(f"❌ No existe: {c}")
            return 1
        dur = probe_duration(str(c))
        print(f"  📹 {c.name}: {dur:.3f}s")

    if exact_stitch(clips, args.output):
        dur = probe_duration(args.output)
        size = os.path.getsize(args.output) / 1024
        print(f"  ✅ Final: {dur:.3f}s ({size:.0f} KB) — SIN re-encode total, SIN transiciones")
        return 0
    else:
        return 1

if __name__ == "__main__":
    sys.exit(main())
