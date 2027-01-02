# 数据库每日备份（ops/db-backup）

nal-ai.org 与 apply（chenbcfoundation.org/apply）的正式库都在 Supabase 免费版上，免费版**没有自动备份**。
本工具在 anim-worker 服务器（阿里云新加坡）上每天导出一次两个正式库，上传到阿里云 OSS 香港私有桶，保留 30 天。
2027-01-02 起用。

每次备份做四件事：

1. 用 `pg_dump` 导出（自定义格式，可按 schema、按表恢复）：默认导出 `public`（业务表、RLS 规则、函数、权限）
   和 `auth`（登录账号，含密码哈希）。Supabase 自带的其他 schema 不导出。
2. 检查备份目录里有 `auth.users` 和业务表数据。
3. **试恢复**：在容器里起一个临时 Postgres，把备份真正恢复进去，数出账号数和业务表数，然后删掉。
4. 上传到 `<桶>/db-backups/<名字>/<名字>-<UTC时间>.dump`，写 `latest.json`，删掉超过 30 天的旧备份。
   服务器本地 `/srv/anim/backups/` 只留最近 3 份。

结果在 nal-ai.org 后台的 **🩺 存储状态 → 数据库备份** 里看：显示每个库最近一次备份的时间、大小、试恢复结果；
失败、试恢复不通过、超过 36 小时没有新备份都会标 ❌。填了 Resend 的话，失败时还会发邮件。

## 文件

| 文件 | 作用 |
|---|---|
| `backup.py` | 导出、检查、试恢复、上传、清理 |
| `Dockerfile` | `postgres:17-alpine` + boto3（pg_dump 17 可导出 15 和 17 的库） |
| `run.sh` | cron 调用的入口：`docker run` 这个镜像，读 `/srv/anim/.env` 和 `/srv/anim/backup.env` |
| `backup.env.template` | 连接串和选项的模板 |

## 部署（一次）

在 anim-worker 上，用 admin 用户（在 docker 组里）：

```bash
cd /srv/anim/repo && sudo -u anim git pull
docker build -t nal-db-backup /srv/anim/repo/ops/db-backup

# 本地备份目录：/srv/anim 属于 anim 用户，admin 不能在里面新建，先用 sudo 建好交给 admin
sudo mkdir -p /srv/anim/backups && sudo chown admin:admin /srv/anim/backups

# 连接串：Supabase 控制台 → 项目 → Connect → Session pooler（端口 5432），两个正式库各复制一条
sudo cp /srv/anim/repo/ops/db-backup/backup.env.template /srv/anim/backup.env
sudo nano /srv/anim/backup.env          # 填 DB_BACKUP_nal_prod、DB_BACKUP_apply_prod，其余按需
sudo chown admin:admin /srv/anim/backup.env && sudo chmod 600 /srv/anim/backup.env

# 先手动跑一次，看到两个 ✅ 再加定时
/srv/anim/repo/ops/db-backup/run.sh

# 每天北京时间 04:20（UTC 20:20）跑一次，日志追加到 /srv/anim/backups/backup.log
(crontab -l 2>/dev/null; echo "20 20 * * * /srv/anim/repo/ops/db-backup/run.sh >> /srv/anim/backups/backup.log 2>&1") | crontab -
```

- OSS 的 AccessKey 用 `/srv/anim/.env` 里已有的 `OSS_HK_*`，不用另配。
- 连接串里有数据库密码：只放在 `/srv/anim/backup.env`，不要进仓库，也不要发给任何人。
- 不要用 Direct connection（免费版直连只有 IPv6），也不要用端口 6543 的 Transaction pooler。
- **后台能看到备份状态的前提**：Render 上 nal-api 正式站的 `BACKUP_BUCKET`、`BACKUP_PREFIX` 要与 `backup.env`
  一致。两边都不填时，都用 `OSS_HK_PRIVATE_BUCKET` 和 `db-backups/`；只要服务器和正式站的 `OSS_HK_PRIVATE_BUCKET` 是同一个桶就不用填。

## 日常

```bash
/srv/anim/repo/ops/db-backup/run.sh              # 立即备份全部
/srv/anim/repo/ops/db-backup/run.sh apply_prod   # 只备份一个
/srv/anim/repo/ops/db-backup/run.sh --list       # 列出 OSS 上的备份
tail -50 /srv/anim/backups/backup.log            # 看日志
```

改了 `backup.py` 只要 `git pull`；改了 `Dockerfile` 才要重新 `docker build`。

## 恢复

恢复用的 `pg_restore` 大版本要不低于备份时的 `pg_dump`（17）。目标库是 Supabase 项目时，连接串同样用 Session pooler。
先把要用的备份下载到服务器（或直接用 `/srv/anim/backups/` 里最近 3 份）：

```bash
F=/srv/anim/backups/apply_prod-20270103T202000Z.dump    # 换成实际文件
T='postgresql://postgres.xxxx:密码@aws-0-us-east-1.pooler.supabase.com:5432/postgres'   # 目标库
PG="docker run --rm -i -v /srv/anim/backups:/srv/anim/backups --entrypoint"
```

**恢复到一个新建的 Supabase 项目**（整库出问题时）：

```bash
# 1) 登录账号先导：新项目里 auth 的表已经建好，只导数据（去掉迁移记录表）。
#    业务表里有指向 auth.users 的外键，所以账号必须先到位。
$PG sh nal-db-backup -c "pg_restore -l '$F' | grep 'TABLE DATA auth' | grep -v schema_migrations > /tmp/auth.list && \
  pg_restore --data-only -L /tmp/auth.list -d '$T' '$F'"

# 2) 业务表：结构 + 数据 + RLS 规则（会报 "schema public already exists"，属正常）
$PG pg_restore nal-db-backup --no-owner -n public -d "$T" "$F"
```

然后把 Render 上后端的 `SUPABASE_URL`、各个 key 换成新项目的，前端的 `VITE_SUPABASE_URL`、`VITE_SUPABASE_ANON_KEY` 同样换掉，
重新部署。用户密码随 `auth.users` 一起恢复，不用重新注册。

**只找回一张表**（误删数据时）：先恢复进一个临时库查看，再把要的行手动导回。

```bash
$PG pg_restore nal-db-backup -l "$F" | grep "TABLE DATA public"      # 看有哪些表
$PG pg_restore nal-db-backup --data-only -t contest_submissions -f - "$F" > /srv/anim/backups/rows.sql
```

建议每月一次，把最新备份恢复进对应的测试库（nal-ai.org → v2 测试库，apply → apply 测试库），打开测试站看一眼。
