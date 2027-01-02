#!/bin/sh
# 每日备份入口（cron 调用）。用法：/srv/anim/repo/ops/db-backup/run.sh
# 先 docker build -t nal-db-backup /srv/anim/repo/ops/db-backup（只需一次，依赖变了才重建）
set -e
REPO=/srv/anim/repo
[ -d /srv/anim/backups ] || { echo "缺少 /srv/anim/backups：先运行 sudo mkdir -p /srv/anim/backups && sudo chown admin:admin /srv/anim/backups" >&2; exit 1; }
exec docker run --rm \
  --env-file /srv/anim/.env \
  --env-file /srv/anim/backup.env \
  -v "$REPO/ops/db-backup:/app:ro" \
  -v /srv/anim/backups:/backups \
  nal-db-backup "$@"
