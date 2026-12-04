#!/usr/bin/env bash
# Recodifica los intros de Saladillo Vivo al presupuesto P2 (spec 2026-12-04).
# Uso: bash scripts/recode-intros.sh [originales_out [nuevos_out]]
set -euo pipefail
SRC_DIR="${1:-public/videos_intro}"
OUT_DIR="${2:-scratch/intros-out}"
FILES=(intro1.mp4 intro2.mp4 intro3.mp4 intro4.mp4 intro5.mp4 noticias.mp4)
mkdir -p "$OUT_DIR"
for f in "${FILES[@]}"; do
  ffmpeg -hide_banner -loglevel error -y -i "$SRC_DIR/$f" \
    -vf "hqdn3d=5:3:7:5,scale=1280:720" \
    -c:v libx264 -preset slow -crf 23 -maxrate 600k -bufsize 600k \
    -pix_fmt yuv420p -c:a aac -b:a 96k \
    -movflags +faststart "$OUT_DIR/$f"
  printf "%-14s %s -> %s KB\n" "$f" "" "$(( $(stat -c %s "$OUT_DIR/$f") / 1024 ))"
done
