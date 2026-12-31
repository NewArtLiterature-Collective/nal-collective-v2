#!/usr/bin/env bash
# 模式一 / 模式二整本制作（命令行版；plan 里 mode=1 为模式一，数据库和下单接入之前用于在服务器上跑通整条链路）。
#
# 用法：bash run_book.sh <书> [阶段...]
#   书：分镜文件的简称，工作目录里需要有 <书>_plan.json、narration_<书>.json、<书>_crops.json、pages/
#   阶段：模式二 sbreview engine crops images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview；
#         模式一 sbreview engine prep audio custreview clips qcclips composite picks compose review preview；
#         模式三 engine images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview（先跑 script3.py 出脚本）；
#         默认全部按顺序做；已完成的会跳过（各脚本自己判断）。
#   engine    按全书画风推荐主镜头引擎顺序（Claude 看 4 页原画；国内模式只在 HappyWan、Wan 里排）
#   sbreview  分镜复核（管理员审分镜，由 Claude 逐页对照原画核对，2026-12-28 定）
#   custreview 用户审核关口：改图和旁白做好后出用户审核页并停下，用户确认（或 1 天超时）后才生成视频
#   preview   带水印的样片（用户补齐差价前只看样片）
# 环境变量：
#   ANIM_WORK    工作目录（默认当前目录）
#   ENGINE       主镜头模式 foreign / domestic / best（默认取 plan 里的 engine）
#   IMAGE_ENGINE 改图 foreign（Nano Banana）/ domestic（千问改图），默认：国外模式 foreign，其余 domestic
#   TTS          旁白 domestic（千问，默认）/ foreign（Gemini）
#   ENV_FILE     .env 路径（默认 $ANIM_WORK/.env）
set -euo pipefail
BOOK="$1"; shift || true
HERE="$(cd "$(dirname "$0")" && pwd)"
export ANIM_WORK="${ANIM_WORK:-$PWD}"; cd "$ANIM_WORK"
PLAN="${BOOK}_plan.json"; [ -f "$PLAN" ] || { echo "找不到 $PLAN"; exit 1; }
# 同一本书同一时间只跑一个任务：后来的排队等前一个结束（两个任务同时改项目文件、同时合成会互相覆盖）
exec 9>".lock_${BOOK}"
if ! flock -n 9; then echo "[$(date +%H:%M:%S)] 这本书已有任务在跑，排队等它结束……"; flock 9; fi
ENGINE="${ENGINE:-$(python3 -c "import json;print(json.load(open('$PLAN'))['engine'])")}"
IMAGE_ENGINE="${IMAGE_ENGINE:-$([ "$ENGINE" = foreign ] && echo foreign || echo domestic)}"
TTS_ENGINE="${TTS:-domestic}"
ENV_FILE="${ENV_FILE:-$ANIM_WORK/.env}"
ENVARG=""; [ -f "$ENV_FILE" ] && ENVARG="--env $ENV_FILE"     # 容器里 Key 已由 docker compose 的 env_file 注入，没有文件也可以
MODE="$(python3 -c "import json;print(json.load(open('$PLAN')).get('mode', 2))")"
if [ "$MODE" = 1 ]; then DEFAULT="sbreview engine prep audio custreview clips qcclips composite picks compose review preview"
elif [ "$MODE" = 3 ]; then DEFAULT="engine images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview"   # 模式三：没有书页，首帧按脚本用素材生成
else DEFAULT="sbreview engine crops images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview"; fi
STAGES="${*:-$DEFAULT}"
log() { echo "[$(date +%H:%M:%S)] $*"; }
WORKERS="${WORKERS:-$([ "$ENGINE" = foreign ] && echo 4 || echo 2)}"     # 百炼个人账号并发低，国内改图等默认 2 路
# 视频单独配了账号（国际站新加坡企业账号，HappyWan、Wan 各 5 并发）时，主镜头、过渡用 4 路；否则同上
HAS_VKEY="${VIDEO_DASHSCOPE_API_KEY:-}"
[ -z "$HAS_VKEY" ] && [ -f "$ENV_FILE" ] && HAS_VKEY="$({ grep -E '^VIDEO_DASHSCOPE_API_KEY=.+' "$ENV_FILE" || true; } | head -1)"
VWORKERS="${VIDEO_WORKERS:-$([ -n "$HAS_VKEY" ] && echo 4 || echo "$WORKERS")}"
if [ -f .platform ] && [ -z "${LANGS:-}" ]; then     # 网站订单必须由制作端传入语言；没传说明守护进程还是旧代码（拉取后没重启）
  echo "[$(date +%H:%M:%S)] 网站订单没有拿到语言（LANGS），请重启守护进程：docker compose up -d --force-recreate daemon"; exit 1
fi
LANGS_CSV="${LANGS:-zh,en}"; OUT_LANGS="${LANGS_CSV//,/ }"   # 订单选的语言（平台传 LANGS；命令行默认中英）：译文、配音、合成、样片只做这几种
export LANGS="$LANGS_CSV"                                       # cust_review 审核页也只列这几种
I2V="python3 $HERE/run_i2v.py --pilot $PLAN --engine $ENGINE --image-engine $IMAGE_ENGINE $ENVARG"
i2v() {          # 按阶段选并发：clips / bridges 走视频账号
  local w="$WORKERS"
  case " $* " in *" --stage clips "*|*" --stage bridges "*) w="$VWORKERS" ;; esac
  $I2V --workers "$w" "$@"
}

# 让 plan 里的 engine 与本次一致（steps.py 选版本时按它取固定顺序）
python3 - "$PLAN" "$ENGINE" <<'EOF'
import json, sys
f, e = sys.argv[1], sys.argv[2]; p = json.load(open(f, encoding="utf-8"))
if p.get("engine") != e: p["engine"] = e; json.dump(p, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
EOF

# 生成并补齐：被限流或接口失败的项再跑，最多三轮（已完成的自动跳过）
gen_all() {
  local stage="$1"
  for round in 1 2 3; do
    i2v --stage "$stage" || true
    local miss; miss="$(python3 "$HERE/steps.py" missing "$BOOK" --what "$stage")"
    [ -z "$miss" ] && return 0
    [ "$round" = 3 ] && break
    log "  还缺：$miss，60 秒后补跑（第 $round 轮）"; sleep 60
  done
  log "  仍有未完成：$(python3 "$HERE/steps.py" missing "$BOOK" --what "$stage")，请查看日志"
  exit 1          # 缺镜头不能往下做（会合成出缺段的片子）：停下交管理员，修好后重新排队，已完成的会跳过
}

# 质检 + 重做：被否决且没有别的版本可用的镜头重新生成，最多两轮（qc.py 记轮次，超过的交管理员）
qc_loop() {
  local kind="$1" stage="$2"
  for round in 1 2 3 4; do
    python3 "$HERE/qc.py" "$kind" "$BOOK"
    local redo; redo="$(cat "qc_redo_${BOOK}.txt" 2>/dev/null)"
    [ -z "$redo" ] && return 0
    log "  第 $round 轮重做/补拍：$redo"
    if [[ "$redo" == *:* ]]; then                 # 视频：按要补拍的引擎分组，逐家补拍
      for m in gemini hwan wan; do
        local ids; ids="$(echo "$redo" | tr ',' '\n' | { grep ":$m\$" || true; } | cut -d: -f1 | paste -sd, -)"   # 没有这家时 grep 退出码 1，pipefail 下会让整个流水线退出
        if [ -n "$ids" ]; then i2v --stage "$stage" --shots "$ids" --models "$m"; fi
      done
    else
      i2v --stage "$stage" --shots "$redo"
    fi
  done
}


# 合成、压样片占满 CPU：两张单同时做时轮流来（守护进程可并行做两单，视频生成在云端，不占本机 CPU）
CPU_LOCK="${ANIM_WORK_ROOT:-$(dirname "$PWD")}/.cpu.lock"
cpu_lock()   { command -v flock >/dev/null || return 0; exec 9>"$CPU_LOCK"
               flock -n 9 || { log "  另一本正在合成，等它完成…"; flock 9; }; }
cpu_unlock() { command -v flock >/dev/null || return 0; flock -u 9; exec 9>&-; }

for S in $STAGES; do
  log "== $S（主镜头 $ENGINE，改图 $IMAGE_ENGINE，旁白 $TTS_ENGINE，语言 $LANGS_CSV，${VIDEO_RES:-720p}）"
  case "$S" in
    sbreview) python3 "$HERE/sb_review.py" "$BOOK" ;;
    engine)  python3 "$HERE/pick_engine.py" "$BOOK" ;;     # 按画风推荐首选视频引擎，写进 plan 的 engine_order
    custreview)
      if [ "$(python3 "$HERE/cust_review.py" status "$BOOK")" != confirmed ]; then
        python3 "$HERE/cust_review.py" page "$BOOK"
        log "等用户审核：final/confirm_${BOOK}.html。确认用 anim.ps1 confirm ${BOOK}（有修改意见加 -Notes 文件）；1 天内不确认自动继续。"
        exit 0
      fi ;;
    crops)   python3 "$HERE/steps.py" crops "$BOOK" ;;
    prep)    python3 "$HERE/mode1.py" prep "$BOOK" ;;          # 模式一：原页补成 16:9 + 冻结遮罩
    composite) python3 "$HERE/mode1.py" composite "$BOOK" ;;   # 模式一：贴回原图文字
    images)  gen_all images ;;
    clips)   gen_all clips ;;
    qcimages)  qc_loop images images
               BLOCK="$(cat "qc_block_${BOOK}.txt" 2>/dev/null)"
               if [ -n "$BLOCK" ]; then
                 python3 "$HERE/review.py" "$BOOK"
                 log "改图 $BLOCK 重做后仍未通过质检，流水线停在改图这一步，免得用有问题的图去生成视频。"
                 log "请打开审核页 final/review_${BOOK}.html，用 anim.ps1 fix 处理后再运行 run（已完成的会跳过）。"
                 exit 0
               fi ;;
    qcclips)   qc_loop clips clips ;;
    qcbridges) qc_loop bridges bridges ;;
    picks)   python3 "$HERE/steps.py" picks "$BOOK" --kind clip ;;
    bridges) gen_all bridges ;;
    bpicks)  python3 "$HERE/steps.py" picks "$BOOK" --kind bridge ;;
    audio)   python3 "$HERE/translate.py" "$BOOK" --langs "$LANGS_CSV"        # 补齐订单所选外文的译文（英、法、西）
             python3 "$HERE/run_audio.py" --script "narration_${BOOK}.json" --voices soft_female --foreign-voices deep_male \
               --langs "$LANGS_CSV" --tts-engine "$TTS_ENGINE" $ENVARG ;;
    compose)
      export BOOK TTS="$TTS_ENGINE"
      cpu_lock
      mkdir -p "seg_${BOOK}"
      for L in $OUT_LANGS; do
        python3 "$HERE/compose_book.py" $L --audio > "seg_${BOOK}/log_audio_$L.txt" 2>&1
        for i in 0 2 4 6; do      # 2 核：每次并行两段；后台那段失败也要停（否则成片会悄悄少一段）
          python3 "$HERE/compose_book.py" $L --part $i 8 > "seg_${BOOK}/log_p${i}_$L.txt" 2>&1 &
          local_pid=$!
          python3 "$HERE/compose_book.py" $L --part $((i+1)) 8 > "seg_${BOOK}/log_p$((i+1))_$L.txt" 2>&1
          wait "$local_pid" || { log "  $L 第 $((i+1)) 段合成失败，见 seg_${BOOK}/log_p${i}_$L.txt"; exit 1; }
          log "  $L 第 $((i+1))–$((i+2)) 段完成"
        done
        mkdir -p final
        CONTENT_ID="${CONTENT_ID:-${BOOK}}_$L" bash "$HERE/finalize_web.sh" "seg_${BOOK}/$L" "final/${BOOK}_$L.mp4"
      done
      cpu_unlock ;;
    review)  python3 "$HERE/review.py" "$BOOK" ;;       # 管理员审核页 final/review_<书>.html
    preview) cpu_lock
             for L in $OUT_LANGS; do bash "$HERE/preview.sh" "final/${BOOK}_$L.mp4" "final/preview_${BOOK}_$L.mp4"; done
             cpu_unlock ;;
    *) echo "未知阶段 $S"; exit 1 ;;
  esac
done
log "完成：$STAGES"
python3 "$HERE/cost_ledger.py" 2>/dev/null | tail -5 || true
