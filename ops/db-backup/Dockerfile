# 数据库每日备份用的小镜像：pg_dump/pg_restore（17，可导出 15 和 17 的库）+ 上传 OSS 用的 boto3。
# 脚本本身从仓库只读挂载（/app），改了脚本只要 git pull，不必重建镜像。
# 构建：docker build -t nal-db-backup /srv/anim/repo/ops/db-backup
FROM postgres:17-alpine
RUN apk add --no-cache python3 py3-boto3 ca-certificates su-exec && rm -rf /var/cache/apk/*
WORKDIR /app
ENTRYPOINT ["python3", "-u", "/app/backup.py"]
