"""每日数据库备份：导出 Supabase 正式库 → 校验 → 上传阿里云 OSS 私有桶 → 清理过期备份。

为什么要有它（2027-01-02 定）：nal-ai.org 与 apply（chenbcfoundation.org）的正式库都在 Supabase 免费版上，
免费版没有自动备份。本脚本在 anim-worker 服务器上每天跑一次，用 Docker 里的 pg_dump 导出。

要备份的库由环境变量 DB_BACKUP_<名字>=<连接串> 给出（见 backup.env.template），每个名字一个目录：
    <BACKUP_PREFIX><名字>/<名字>-<UTC时间>.dump     pg_dump 自定义格式（-Fc），可按 schema / 表选择性恢复
    <BACKUP_PREFIX><名字>/latest.json               最近一次的结果（成功或失败）；nal-api 后台"存储状态"读它

导出范围：默认 public（业务表，含 RLS 规则、函数、权限）和 auth（登录账号，含密码哈希）；
BACKUP_SCHEMAS 可以再加 storage（Supabase 存储的文件目录，不含文件本身）。其余 schema 由 Supabase 平台维护，不导出。

用法（在容器里，由 run.sh 调用）：
    python3 backup.py              备份全部库
    python3 backup.py nal_prod     只备份一个
    python3 backup.py --list       列出 OSS 上已有的备份

每份备份上传前都会先在容器里恢复进一个临时 Postgres 试一遍（BACKUP_RESTORE_TEST=0 可关闭），
确认能恢复出账号和业务表，结果写进 latest.json。
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.request

LOCAL_DIR = os.environ.get("BACKUP_LOCAL_DIR", "/backups")
LOCAL_KEEP = 3


def env(name, default=""):
    return "".join((os.environ.get(name) or "").split()).strip("'\"") or default


def schemas():
    """要导出的 schema。默认 public（业务表）和 auth（登录账号）；可用 BACKUP_SCHEMAS=public,auth,storage 加上 storage。"""
    return [x for x in re.split(r"[,\s]+", env("BACKUP_SCHEMAS", "public,auth")) if x]


def targets():
    """DB_BACKUP_<名字>=连接串 → {名字: 连接串}。"""
    out = {}
    for k, v in sorted(os.environ.items()):
        m = re.fullmatch(r"DB_BACKUP_([A-Za-z0-9_]+)", k)
        if m and v.strip():
            out[m.group(1)] = v.strip().strip("'\"")
    return out


def oss():
    import boto3
    from botocore.config import Config
    need = ("OSS_HK_ACCESS_KEY_ID", "OSS_HK_ACCESS_KEY_SECRET", "OSS_HK_ENDPOINT")
    miss = [n for n in need if not env(n)]
    if miss:
        raise SystemExit(f"缺少环境变量：{', '.join(miss)}（放在 /srv/anim/.env）")
    return boto3.client(
        "s3", endpoint_url=env("OSS_HK_ENDPOINT"),
        aws_access_key_id=env("OSS_HK_ACCESS_KEY_ID"), aws_secret_access_key=env("OSS_HK_ACCESS_KEY_SECRET"),
        region_name=env("OSS_HK_REGION", "oss-cn-hongkong"),
        # OSS 兼容 S3，但不支持 boto3 1.36 起默认的 CRC 校验头；只在必须时才算校验和
        config=Config(s3={"addressing_style": env("BACKUP_S3_ADDRESSING", "virtual")}, signature_version="s3v4",
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"))


def bucket():
    b = env("BACKUP_BUCKET") or env("OSS_HK_PRIVATE_BUCKET")
    if not b:
        raise SystemExit("未设置 BACKUP_BUCKET，也没有 OSS_HK_PRIVATE_BUCKET")
    return b


def prefix():
    p = env("BACKUP_PREFIX", "db-backups/")
    return p if p.endswith("/") else p + "/"


def redact(text, url):
    """日志里去掉连接串中的密码。"""
    pw = re.search(r"://[^:/@]+:([^@]+)@", url or "")
    return text.replace(pw.group(1), "***") if pw else text


def dump(name, url, path):
    cmd = ["pg_dump", "--format=custom", "--compress=6", "--no-password", "--verbose"]
    for s in schemas():
        cmd += ["--schema", s]
    cmd += ["--file", path, "--dbname", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-8:])
        raise RuntimeError(f"pg_dump 失败（退出码 {r.returncode}）：{redact(tail, url)}")


def check(path):
    """读出备份的目录（不连数据库），确认关键内容都在。返回统计。"""
    r = subprocess.run(["pg_restore", "--list", path], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"备份文件无法读取：{r.stderr.strip()[-300:]}")
    toc = r.stdout
    data = re.findall(r"TABLE DATA (\S+) (\S+) ", toc)
    tables = {f"{s}.{t}" for s, t in data}
    stats = {
        "public_tables": sum(1 for s, _ in data if s == "public"),
        "auth_tables": sum(1 for s, _ in data if s == "auth"),
        "has_auth_users": "auth.users" in tables,
    }
    if not stats["has_auth_users"]:
        raise RuntimeError("备份里没有 auth.users（登录账号表），导出不完整")
    if stats["public_tables"] == 0:
        raise RuntimeError("备份里没有 public 业务表的数据，导出不完整")
    return stats


def _as_pg(cmd):
    """postgres 不肯以 root 运行：容器里是 root 时切到 postgres 用户（有 su-exec / gosu 用它们，否则用系统自带的 su）。"""
    import shlex
    import shutil
    if os.geteuid() != 0:
        return cmd
    for tool in ("su-exec", "gosu"):
        if shutil.which(tool):
            return [tool, "postgres"] + cmd
    return ["su", "postgres", "-s", "/bin/sh", "-c", shlex.join(cmd)]


def restore_test(path):
    """把备份真正恢复进一个临时的本地 Postgres（容器内，用完即删），数一数账号和业务表的行数。
    只说明"这份备份能恢复出数据"；Supabase 平台自带的扩展、角色在这里是模拟的，个别对象报错属正常。"""
    import shutil
    import tempfile
    base = tempfile.mkdtemp(prefix="pgtest-")
    data, sock = os.path.join(base, "data"), base
    if os.geteuid() == 0:
        shutil.chown(base, "postgres", "postgres")
    bin_dir = next((d for d in ("/usr/local/bin", "/usr/lib/postgresql/17/bin", "/usr/lib/postgresql/16/bin")
                    if os.path.exists(os.path.join(d, "initdb"))), "")
    pgb = lambda n: os.path.join(bin_dir, n) if bin_dir else n
    port = "55433"
    conn = ["-h", sock, "-p", port, "-U", "postgres"]
    try:
        subprocess.run(_as_pg([pgb("initdb"), "-D", data, "-A", "trust", "-U", "postgres"]),
                       check=True, capture_output=True, timeout=120)
        subprocess.run(_as_pg([pgb("pg_ctl"), "-D", data, "-o", f"-p {port} -k {sock} -c listen_addresses=''",
                               "-w", "-l", os.path.join(base, "log"), "start"]), check=True, capture_output=True, timeout=120)
        prep = ("create schema if not exists extensions; create extension if not exists \"uuid-ossp\" schema extensions; "
                "create extension if not exists pgcrypto schema extensions; "
                + "".join(f"do $$ begin create role {r} nologin; exception when duplicate_object then null; end $$; "
                          for r in ("anon", "authenticated", "service_role", "supabase_auth_admin",
                                    "supabase_storage_admin", "authenticator", "dashboard_user")))
        subprocess.run(["psql", *conn, "-q", "-c", prep], capture_output=True, text=True, timeout=60)
        r = subprocess.run(["pg_restore", *conn, "-d", "postgres", "--no-owner", path],
                           capture_output=True, text=True, timeout=1200)
        benign = ('schema "public" already exists', "already exists")   # 新库自带 public schema 等，属正常
        errors = sum(1 for blk in re.split(r"^pg_restore: error:", r.stderr, flags=re.M)[1:]
                     if not any(b in blk for b in benign))
        q = ("select (select count(*) from auth.users), "
             "(select count(*) from pg_tables where schemaname='public'), "
             "(select coalesce(sum(n_live_tup),0) from pg_stat_user_tables where schemaname='public')")
        subprocess.run(["psql", *conn, "-q", "-c", "analyze"], capture_output=True, timeout=300)
        out = subprocess.run(["psql", *conn, "-tA", "-F", ",", "-c", q], capture_output=True, text=True, timeout=60)
        users, tables, rows = (int(x) for x in out.stdout.strip().split(","))
        return {"restore_ok": tables > 0, "restore_users": users, "restore_public_tables": tables,
                "restore_public_rows": rows, "restore_errors": errors}
    except Exception as e:
        return {"restore_ok": False, "restore_error": str(e)[:300]}
    finally:
        try:        # 清理出错不能连累备份本身
            if os.path.exists(os.path.join(data, "postmaster.pid")):
                subprocess.run(_as_pg([pgb("pg_ctl"), "-D", data, "-m", "immediate", "stop"]), capture_output=True, timeout=60)
        except Exception as e:
            print(f"⚠️ 试恢复用的临时库关闭失败：{e}")
        shutil.rmtree(base, ignore_errors=True)


def put_json(cli, key, obj):
    cli.put_object(Bucket=bucket(), Key=key, Body=json.dumps(obj, ensure_ascii=False, indent=1).encode(),
                   ContentType="application/json")


def prune_remote(cli, name, keep_days):
    """删除 OSS 上超过保留天数的备份（latest.json 不动）。按文件名里的时间判断，不依赖 OSS 的修改时间。"""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=keep_days)
    pre = f"{prefix()}{name}/"
    gone = 0
    token = None
    while True:
        kw = {"Bucket": bucket(), "Prefix": pre}
        if token:
            kw["ContinuationToken"] = token
        page = cli.list_objects_v2(**kw)
        for o in page.get("Contents", []):
            m = re.search(r"-(\d{8}T\d{6}Z)\.dump$", o["Key"])
            if m and dt.datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc) < cutoff:
                cli.delete_object(Bucket=bucket(), Key=o["Key"])   # OSS 批量删除要 Content-MD5，逐个删更稳
                gone += 1
        if not page.get("IsTruncated"):
            return gone
        token = page.get("NextContinuationToken")


def prune_local(name):
    files = sorted(f for f in os.listdir(LOCAL_DIR) if f.startswith(name + "-") and f.endswith(".dump"))
    for f in files[:-LOCAL_KEEP]:
        os.remove(os.path.join(LOCAL_DIR, f))


def alert(subject, body):
    key, to, frm = env("RESEND_API_KEY"), env("BACKUP_ALERT_TO"), env("BACKUP_ALERT_FROM")
    if not (key and to and frm):
        return
    req = urllib.request.Request(
        "https://api.resend.com/emails", method="POST",
        data=json.dumps({"from": frm, "to": [to], "subject": subject, "text": body}).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        print(f"⚠️ 提醒邮件没发出去：{e}")


def backup_one(cli, name, url):
    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    fname = f"{name}-{stamp}.dump"
    path = os.path.join(LOCAL_DIR, fname)
    key = f"{prefix()}{name}/{fname}"
    t0 = now
    try:
        dump(name, url, path)
        stats = check(path)
        if env("BACKUP_RESTORE_TEST", "1") != "0":
            stats.update(restore_test(path))
        size = os.path.getsize(path)
        cli.upload_file(path, bucket(), key, ExtraArgs={"ContentType": "application/octet-stream"})
        head = cli.head_object(Bucket=bucket(), Key=key)
        if int(head["ContentLength"]) != size:
            raise RuntimeError(f"上传后大小不一致：本地 {size}，OSS {head['ContentLength']}")
        secs = int((dt.datetime.now(dt.timezone.utc) - t0).total_seconds())
        info = {"ok": True, "name": name, "key": key, "bytes": size, "at": now.isoformat(timespec="seconds"),
                "seconds": secs, "schemas": schemas(), **stats}
        put_json(cli, f"{prefix()}{name}/latest.json", info)
        gone = prune_remote(cli, name, int(env("BACKUP_RETENTION_DAYS", "30")))
        prune_local(name)
        rt = ("" if "restore_ok" not in stats else
              f"，试恢复：账号 {stats.get('restore_users')} 个、业务表 {stats.get('restore_public_tables')} 张"
              if stats["restore_ok"] else f"，⚠️ 试恢复失败：{stats.get('restore_error', '没有恢复出业务表')}")
        print(f"✅ {name}: {size / 1024:.0f} KB，public 表 {stats['public_tables']} 张，用时 {secs}s{rt}"
              + (f"，清理过期备份 {gone} 份" if gone else ""))
        if stats.get("restore_ok") is False:
            alert(f"[NAL] 数据库备份试恢复失败：{name}", f"备份已上传：{key}\n但恢复测试没通过：{stats}\n请人工检查。")
        return True
    except Exception as e:
        msg = redact(str(e), url)
        print(f"❌ {name}: {msg}")
        try:
            put_json(cli, f"{prefix()}{name}/latest.json",
                     {"ok": False, "name": name, "at": now.isoformat(timespec="seconds"), "error": msg[:800]})
        except Exception as e2:
            print(f"⚠️ {name}: 连失败记录也写不进 OSS：{e2}")
        alert(f"[NAL] 数据库备份失败：{name}", f"时间（UTC）：{stamp}\n库：{name}\n原因：{msg}\n\n"
              "请登录 anim-worker 查看 /srv/anim/backups/backup.log。")
        if os.path.exists(path):
            os.remove(path)
        return False


def list_remote(cli):
    page = cli.list_objects_v2(Bucket=bucket(), Prefix=prefix())
    for o in page.get("Contents", []):
        print(f"{o['LastModified']:%Y-%m-%d %H:%M}  {o['Size'] / 1024:>8.0f} KB  {o['Key']}")


def main(argv):
    cli = oss()
    if argv[:1] == ["--list"]:
        return list_remote(cli)
    all_t = targets()
    if not all_t:
        raise SystemExit("没有要备份的库：请在 /srv/anim/backup.env 里写 DB_BACKUP_<名字>=连接串")
    want = argv or list(all_t)
    unknown = [n for n in want if n not in all_t]
    if unknown:
        raise SystemExit(f"没有这些库的连接串：{', '.join(unknown)}（已配置：{', '.join(all_t)}）")
    os.makedirs(LOCAL_DIR, exist_ok=True)
    print(f"== {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} UTC，备份到 {bucket()}/{prefix()}")
    ok = [backup_one(cli, n, all_t[n]) for n in want]
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
