#!/bin/sh
# 每日备份入口（cron 调用）。用法：/srv/anim/repo/ops/db-backup/run.sh
# 先 docker build -t nal-db-backup /srv/anim/repo/ops/db-backup（只需一次，依赖变了才重建）
set -e
REPO=/srv/anim/repo
mkdir -p /srv/anim/backups
exec docker run --rm \
  --env-file /srv/anim/.env \
  --env-file /srv/anim/backup.env \
  -v "$REPO/ops/db-backup:/app:ro" \
  -v /srv/anim/backups:/backups \
  nal-db-backup "$@"
