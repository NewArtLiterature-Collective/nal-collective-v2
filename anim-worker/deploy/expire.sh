#!/bin/bash
# 用户审核超时（1 天）自动确认并续跑。由 cron 每 10 分钟运行一次（安装见 deploy/README.md）：
#   */10 * * * * /srv/anim/repo/anim-worker/deploy/expire.sh >> /srv/anim/work/expire.log 2>&1
cd /srv/anim/repo/anim-worker || exit 1
docker compose run --rm -T --entrypoint python3 worker /app/pipeline/cust_review.py expire /work 2>/dev/null |
while read -r dir book; do
  [ -n "$book" ] || continue
  echo "[$(date '+%F %T')] $book 超过确认时限，自动确认并继续制作"
  setsid nohup docker compose run --rm -T -e ANIM_WORK=/work/$dir worker "$book" < /dev/null >> "/srv/anim/work/$dir/run.log" 2>&1 &
done
