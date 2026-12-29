#!/bin/bash
# 样片（2026-12-28 定）：用户按预估价充值后先看样片，补齐差价才给正片。
# 480p、加水印"样片 · nal-ai.org"（画面中间半透明大字 + 右下角小字），其余与正片相同。
# 用法：bash preview.sh <正片.mp4> <样片.mp4>
set -e
SRC="$1"; OUT="$2"
[ -f "$SRC" ] || { echo "没有正片 $SRC，跳过样片"; exit 0; }
FONT="$(fc-match -f '%{file}' 'Noto Sans CJK SC:bold' 2>/dev/null || true)"
[ -f "$FONT" ] || FONT=/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc
ffmpeg -v error -y -i "$SRC" -vf "scale=854:480:flags=lanczos,\
drawtext=fontfile=$FONT:text='样片 PREVIEW':fontsize=72:fontcolor=white@0.35:borderw=2:bordercolor=black@0.25:x=(w-tw)/2:y=(h-th)/2,\
drawtext=fontfile=$FONT:text='样片 · nal-ai.org':fontsize=20:fontcolor=white@0.7:borderw=1:bordercolor=black@0.5:x=w-tw-14:y=h-th-12" \
  -c:v libx264 -preset veryfast -crf 26 -maxrate 1M -bufsize 2M -pix_fmt yuv420p -c:a aac -b:a 96k \
  -metadata comment="样片，非正片" -movflags +faststart "$OUT"
echo "样片：$OUT"
