#!/bin/bash
# 成片规格（2026-12-26 定）：720p（1280x720）、24 帧、网页版；高清版（2026-12-30 加，环境变量 VIDEO_RES=1080p）为 1920x1080。
# 用法：bash finalize_web.sh <分段目录，如 seg_ship/zh> <输出文件.mp4>
# 先把 render_*.sh 生成的分段（part*.mp4）按顺序拼接，再配上 audio.wav，
# 最后统一压成网页版：H.264、码率上限约 2 Mbps、AAC 128k、faststart（播放、下载共用同一个文件）。
# 隐式标识（《人工智能生成合成内容标识办法》）：在 MP4 元数据写入 AI 生成属性、服务提供者和内容编号。
#   内容编号取环境变量 CONTENT_ID（上线后用订单号），未设时用输出文件名。显式标识由片尾说明卡提供。
set -e
DIR="$1"; OUT="$2"
[ -z "$DIR" ] || [ -z "$OUT" ] && { echo "用法：bash finalize_web.sh <分段目录> <输出.mp4>"; exit 1; }
CID="${CONTENT_ID:-$(basename "$OUT" .mp4)}"
if [ "${VIDEO_RES:-720p}" = "1080p" ]; then SCALE="1920:1080"; RATE="-maxrate 4500k -bufsize 9M"; else SCALE="1280:720"; RATE="-maxrate 2M -bufsize 4M"; fi
AIGC="{\"AIGC\":{\"Label\":\"1\",\"ContentProducer\":\"NewArtLiterature Collective (nal-ai.org)\",\"ProduceID\":\"$CID\"},\"note\":\"本内容含人工智能生成合成内容\"}"
case "$OUT" in /*) ;; *) OUT="$PWD/$OUT";; esac
cd "$DIR"
ls part0*.mp4 | sed "s/^/file '/;s/$/'/" > list.txt
ffmpeg -v error -y -f concat -safe 0 -i list.txt -i audio.wav \
  -map 0:v -map 1:a -vf "scale=$SCALE:flags=lanczos,fps=24" \
  -c:v libx264 -preset veryfast -crf 23 $RATE -pix_fmt yuv420p \
  -c:a aac -b:a 128k -shortest \
  -metadata comment="$AIGC" -metadata description="$AIGC" -metadata copyright="NewArtLiterature Collective (nal-ai.org)" \
  -movflags +faststart+use_metadata_tags "$OUT"
ffprobe -v error -show_entries stream=width,height,r_frame_rate -show_entries format=duration,size -of compact "$OUT"
