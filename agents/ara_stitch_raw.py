#!/usr/bin/env python3
"""Raw concat Ara clips — NO re-encode, NO overlay, NO transitions.
Just byte-perfect concatenation: last frame of clip N = first frame of clip N+1.
"""
import argparse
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

def main():
    parser = argparse.ArgumentParser(description="Raw concat Ara clips (stream copy only)")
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

    # Write concat list
    list_path = Path(args.output).parent / "_concat_list.txt"
    with open(list_path, "w") as f:
        for c in clips:
            f.write(f"file '{c.resolve()}'\n")

    print("  🔗 Concatenando (stream copy, sin re-encode)...")
    r = subprocess.run(
        [FF, "-y", "-f", "concat", "-safe", "0",
         "-i", str(list_path), "-c", "copy", args.output],
        capture_output=True, text=True, timeout=120
    )
    list_path.unlink(missing_ok=True)

    if r.returncode != 0:
        print(f"  ❌ Concat falló: {r.stderr[-500:]}")
        return 1

    new_dur = probe_duration(args.output)
    size_kb = Path(args.output).stat().st_size / 1024
    print(f"  ✅ Video final: {new_dur:.3f}s  ({size_kb:.0f} KB) — SIN re-encode, SIN transiciones")
    return 0

if __name__ == "__main__":
    sys.exit(main())
