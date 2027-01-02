# nal-api/services/storage_service.py
# ============================================================================
# 文件存储：Cloudflare R2（S3 兼容接口），取代 Supabase Storage（2026-11）
#
# 每个环境两个桶（v2 与生产各自一套，互不相通）：
#   · 私有桶 R2_PRIVATE_BUCKET（不开公开访问）
#       contest_works/<对象名>              参赛配图（数据库 image_urls 里只存 <对象名>）
#       eval_uploads/<用户ID>/<文件名>      日常评审上传的图片（临时，建议在 R2 设生命周期 30 天自动删除）
#     读取一律由后端生成限时签名链接。
#   · 公开桶 R2_PUBLIC_BUCKET（绑定自定义域名，例如 https://media.nal-ai.org）
#       showcase/<作品ID>/<页>.jpg         陈伯吹新儿童文学绘本插画大赛厅展品（数据库 pages 里只存 <作品ID>/<页>.jpg）
#       showcase-video/<作品ID>/<语言>-<时间戳>.mp4 / -poster.jpg
#                                          绘本动画（模式二，1080p）及封面；数据库 videos 里存完整对象名
#
# 展厅图片（showcase/）与绘本动画（showcase-video/）都另存一份到阿里云 OSS 香港桶（同样的对象名），
# 国内访客从 OSS 读取，海外访客从 R2 读取（R2 在中国大陆常打不开）。
# OSS 兼容 S3 接口，用同一个 boto3 客户端访问；未配置 OSS 时只存 R2。
# 视频文件大，不经后端中转：后端签发限时上传地址，管理员浏览器直接 PUT 到两个桶。
#
# 环境变量：R2_ACCOUNT_ID、R2_ACCESS_KEY_ID、R2_SECRET_ACCESS_KEY、
#           R2_PRIVATE_BUCKET、R2_PUBLIC_BUCKET、R2_PUBLIC_BASE_URL
# 阿里云 OSS（选填，绘本动画国内分发）：OSS_HK_ACCESS_KEY_ID、OSS_HK_ACCESS_KEY_SECRET、
#           OSS_HK_BUCKET、OSS_HK_ENDPOINT（例如 https://oss-cn-hongkong.aliyuncs.com）、
#           OSS_HK_REGION（默认 oss-cn-hongkong）、OSS_HK_PUBLIC_BASE_URL（桶的公开访问地址）
#           OSS_HK_PRIVATE_BUCKET（选填，私有桶：竞赛厅参赛配图的国内副本，contest_works/<对象名>）
# ============================================================================

import os
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

CONTEST_PREFIX = "contest_works/"
EVAL_PREFIX = "eval_uploads/"
SHOWCASE_PREFIX = "showcase/"
VIDEO_PREFIX = "showcase-video/"


def _env(name: str) -> str:
    v = "".join((os.getenv(name) or "").split())
    if not v:
        raise RuntimeError(f"未配置环境变量 {name}（Cloudflare R2）")
    return v


@lru_cache(maxsize=1)
def _client():
    return boto3.client(
        "s3",
        endpoint_url=f"https://{_env('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
        aws_access_key_id=_env("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=_env("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
        config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
    )


def private_bucket() -> str:
    return _env("R2_PRIVATE_BUCKET")


def public_bucket() -> str:
    return _env("R2_PUBLIC_BUCKET")


def contest_object_name(url_or_path: str) -> str:
    """数据库里的参赛图片可能是旧的 Supabase 完整网址，也可能只是对象名：统一取出对象名。"""
    if not url_or_path:
        return ""
    marker = "/contest_works/"
    if marker in url_or_path:
        return url_or_path.split(marker, 1)[1].split("?", 1)[0]
    return url_or_path.lstrip("/")


# ---------------- 通用操作 ----------------
def put(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream"):
    _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def get(bucket: str, key: str) -> bytes:
    return _client().get_object(Bucket=bucket, Key=key)["Body"].read()


def exists(bucket: str, key: str) -> bool:
    try:
        _client().head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def delete(bucket: str, keys: list):
    keys = [k for k in keys if k]
    for i in range(0, len(keys), 1000):
        _client().delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})


def list_keys(bucket: str, prefix: str) -> list:
    out, token = [], None
    while True:
        kw = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kw["ContinuationToken"] = token
        res = _client().list_objects_v2(**kw)
        out += [o["Key"] for o in res.get("Contents", [])]
        if not res.get("IsTruncated"):
            return out
        token = res.get("NextContinuationToken")


def signed_get_url(bucket: str, key: str, ttl: int = 3600) -> str:
    return _client().generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=ttl)


def public_url(key: str) -> str:
    return f"{_env('R2_PUBLIC_BASE_URL').rstrip('/')}/{key}"


# ---------------- 业务封装 ----------------
def put_contest_image(object_name: str, data: bytes, content_type: str):
    put(private_bucket(), CONTEST_PREFIX + object_name, data, content_type)
    # 国内副本不在投稿时写：只有入展作品才需要，由 sign_contest_image_cn 在国内访客首次查看时补齐


def get_contest_image(url_or_path: str) -> bytes:
    return get(private_bucket(), CONTEST_PREFIX + contest_object_name(url_or_path))


def sign_contest_image(url_or_path: str, ttl: int = 3600) -> str:
    name = contest_object_name(url_or_path)
    return signed_get_url(private_bucket(), CONTEST_PREFIX + name, ttl) if name else ""


def delete_contest_images(urls_or_paths: list):
    keys = [CONTEST_PREFIX + contest_object_name(u) for u in urls_or_paths if contest_object_name(u)]
    delete(private_bucket(), keys)
    if oss_private_configured():
        try:
            c = _oss_client()
            for i in range(0, len(keys), 1000):
                c.delete_objects(Bucket=_opt("OSS_HK_PRIVATE_BUCKET"),
                                 Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})
        except Exception as e:
            print(f"⚠️ OSS 参赛配图国内副本删除失败: {e}")


def put_eval_upload(user_id: str, filename: str, data: bytes, content_type: str) -> str:
    key = f"{EVAL_PREFIX}{user_id}/{filename}"
    put(private_bucket(), key, data, content_type)
    return key


def delete_eval_uploads(user_id: str) -> int:
    keys = list_keys(private_bucket(), f"{EVAL_PREFIX}{user_id}/")
    delete(private_bucket(), keys)
    return len(keys)


def put_showcase(path: str, data: bytes, content_type: str = "image/jpeg"):
    key = SHOWCASE_PREFIX + path.lstrip("/")
    put(public_bucket(), key, data, content_type)
    oss_put_quiet(key, data, content_type)          # 国内副本：失败只记日志，可在后台"同步国内副本"补齐


def get_showcase(path: str) -> bytes:
    return get(public_bucket(), SHOWCASE_PREFIX + path.lstrip("/"))


def delete_showcase(paths: list):
    keys = [SHOWCASE_PREFIX + p.lstrip("/") for p in paths if p]
    delete(public_bucket(), keys)
    oss_delete_quiet(keys)


# ---------------- 绘本动画：R2 + 阿里云 OSS 香港 ----------------
def _opt(name: str) -> str:
    return "".join((os.getenv(name) or "").split()).strip("'\"")


def oss_configured() -> bool:
    return all(_opt(n) for n in ("OSS_HK_ACCESS_KEY_ID", "OSS_HK_ACCESS_KEY_SECRET", "OSS_HK_BUCKET", "OSS_HK_ENDPOINT"))


@lru_cache(maxsize=1)
def _oss_client():
    return boto3.client(
        "s3",
        endpoint_url=_opt("OSS_HK_ENDPOINT"),
        aws_access_key_id=_opt("OSS_HK_ACCESS_KEY_ID"),
        aws_secret_access_key=_opt("OSS_HK_ACCESS_KEY_SECRET"),
        region_name=_opt("OSS_HK_REGION") or "oss-cn-hongkong",
        # OSS 只接受虚拟主机式地址（<桶>.<endpoint>）；
        # boto3 1.36 起默认给上传附加 CRC 校验（aws-chunked），OSS 的 S3 兼容接口不支持，改为仅在必需时附加
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"},
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required",
                      retries={"max_attempts": 3, "mode": "standard"}),
    )


def video_bases() -> dict:
    """播放地址前缀：global = R2 公开域名，cn = OSS 公开地址（未配置时与 global 相同）。"""
    glob = _opt("R2_PUBLIC_BASE_URL").rstrip("/")
    cn = (_opt("OSS_HK_PUBLIC_BASE_URL").rstrip("/") if oss_configured() else "") or glob
    return {"global": glob, "cn": cn}


def presign_video_put(key: str, content_type: str, size: int, ttl: int = 3600) -> dict:
    """为一个视频 / 封面对象签发两个上传地址（R2 必有，OSS 视配置）。签名里带上类型与大小，上传时必须一致。"""
    params = {"Key": key, "ContentType": content_type, "ContentLength": size}
    out = {"r2": _client().generate_presigned_url("put_object", Params={"Bucket": public_bucket(), **params}, ExpiresIn=ttl)}
    out["cn"] = (_oss_client().generate_presigned_url("put_object", Params={"Bucket": _opt("OSS_HK_BUCKET"), **params}, ExpiresIn=ttl)
                 if oss_configured() else None)
    return out


def video_exists(key: str) -> dict:
    res = {"r2": exists(public_bucket(), key)}
    if oss_configured():
        try:
            _oss_client().head_object(Bucket=_opt("OSS_HK_BUCKET"), Key=key)
            res["cn"] = True
        except ClientError:
            res["cn"] = False
    return res


def delete_videos(keys: list):
    keys = [k for k in keys if k and k.startswith(VIDEO_PREFIX)]
    if not keys:
        return
    delete(public_bucket(), keys)
    if oss_configured():
        c = _oss_client()
        for i in range(0, len(keys), 1000):
            c.delete_objects(Bucket=_opt("OSS_HK_BUCKET"),
                             Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})


# ---------------- 阿里云 OSS 通用（展厅图片国内副本） ----------------
def oss_put_quiet(key: str, data: bytes, content_type: str):
    if not oss_configured():
        return
    try:
        _oss_client().put_object(Bucket=_opt("OSS_HK_BUCKET"), Key=key, Body=data, ContentType=content_type)
    except Exception as e:
        print(f"⚠️ OSS 国内副本写入失败 [{key}]: {e}")


def oss_delete_quiet(keys: list):
    keys = [k for k in keys if k]
    if not keys or not oss_configured():
        return
    try:
        c = _oss_client()
        for i in range(0, len(keys), 1000):
            c.delete_objects(Bucket=_opt("OSS_HK_BUCKET"),
                             Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})
    except Exception as e:
        print(f"⚠️ OSS 国内副本删除失败: {e}")


def oss_list_keys(prefix: str) -> list:
    out, token = [], None
    c = _oss_client()
    while True:
        kw = {"Bucket": _opt("OSS_HK_BUCKET"), "Prefix": prefix}
        if token:
            kw["ContinuationToken"] = token
        res = c.list_objects_v2(**kw)
        out += [o["Key"] for o in res.get("Contents", [])]
        if not res.get("IsTruncated"):
            return out
        token = res.get("NextContinuationToken")


def sync_showcase_to_oss(limit: int = 40) -> dict:
    """把 R2 里有、OSS 里还没有的展厅图片复制过去，每次最多 limit 张（避免请求超时）；返回进度。"""
    if not oss_configured():
        raise RuntimeError("未配置阿里云 OSS（OSS_HK_*）")
    r2 = set(list_keys(public_bucket(), SHOWCASE_PREFIX))
    cn = set(oss_list_keys(SHOWCASE_PREFIX))
    missing = sorted(r2 - cn)
    copied, failed = 0, []
    c = _oss_client()
    for key in missing[:limit]:
        try:
            obj = _client().get_object(Bucket=public_bucket(), Key=key)
            c.put_object(Bucket=_opt("OSS_HK_BUCKET"), Key=key, Body=obj["Body"].read(),
                         ContentType=obj.get("ContentType") or "image/jpeg")
            copied += 1
        except Exception as e:
            failed.append(f"{key}: {e}")
    return {"total": len(r2), "copied": copied, "remaining": len(missing) - copied, "failed": failed[:5]}


# ---------------- 竞赛厅参赛配图：国内副本（阿里云 OSS 私有桶） ----------------
_cn_contest_known: set = set()          # 本进程已确认在 OSS 私有桶里的对象，避免每次都查询


def oss_private_configured() -> bool:
    return oss_configured() and bool(_opt("OSS_HK_PRIVATE_BUCKET"))


def sign_contest_image_cn(url_or_path: str, ttl: int = 3600) -> str:
    """国内访客：返回 OSS 私有桶的限时链接；该图还没有国内副本时先从 R2 复制过去。失败返回空串（调用方改用 R2）。"""
    name = contest_object_name(url_or_path)
    if not name or not oss_private_configured():
        return ""
    key = CONTEST_PREFIX + name
    bucket = _opt("OSS_HK_PRIVATE_BUCKET")
    c = _oss_client()
    try:
        if key not in _cn_contest_known:
            try:
                c.head_object(Bucket=bucket, Key=key)
            except ClientError:
                obj = _client().get_object(Bucket=private_bucket(), Key=key)
                c.put_object(Bucket=bucket, Key=key, Body=obj["Body"].read(),
                             ContentType=obj.get("ContentType") or "image/jpeg")
            _cn_contest_known.add(key)
        return c.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=ttl)
    except Exception as e:
        print(f"⚠️ 参赛配图国内副本失败 [{key}]: {e}")
        return ""


# ---------------- 存储状态检查（管理员后台"🩺 存储状态"） ----------------
def _http_status(url: str, timeout: int = 10) -> int:
    """匿名 GET 一个地址，返回 HTTP 状态码（网络错误返回 0）。"""
    import urllib.request, urllib.error
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "nal-health"}), timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def storage_health() -> list:
    """逐项检查 R2 与阿里云 OSS（公开桶、私有桶），以及数据库每日备份是否按时完成。每项：{group, name, ok(True/False/None), detail, ms}。
    写入测试用 _health/ 下的临时文件，检查完立即删除。"""
    import time as _t
    out = []

    def run(group, name, fn):
        t0 = _t.time()
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {str(e)[:300]}"
        out.append({"group": group, "name": name, "ok": ok, "detail": detail, "ms": int((_t.time() - t0) * 1000)})
        return ok

    stamp = str(int(_t.time() * 1000))
    body = f"nal health {stamp}".encode()

    # ---- R2 公开桶（海外读取） ----
    r2_key = f"{SHOWCASE_PREFIX}_health/{stamp}.txt"
    def r2_write():
        put(public_bucket(), r2_key, body, "text/plain")
        return True, f"已写入 {public_bucket()}/{r2_key}"
    def r2_public():
        base = _opt("R2_PUBLIC_BASE_URL").rstrip("/")
        if not base:
            return None, "未配置 R2_PUBLIC_BASE_URL"
        code = _http_status(f"{base}/{r2_key}")
        return code == 200, f"公开地址匿名访问返回 {code or '网络错误'}"
    if run("R2", "公开桶写入", r2_write):
        run("R2", "公开地址可访问", r2_public)
        try:
            delete(public_bucket(), [r2_key])
        except Exception:
            pass

    # ---- 阿里云 OSS 公开桶（展厅图片、绘本动画的国内副本） ----
    if not oss_configured():
        out.append({"group": "阿里云公开桶", "name": "配置", "ok": False, "detail": "缺少 OSS_HK_* 环境变量", "ms": 0})
    else:
        c, bucket = _oss_client(), _opt("OSS_HK_BUCKET")
        key = f"{SHOWCASE_PREFIX}_health/{stamp}.txt"
        run("阿里云公开桶", "配置", lambda: (True, f"桶 {bucket}，接口 {_opt('OSS_HK_ENDPOINT')}"))
        def oss_write():
            c.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/plain")
            return True, f"已写入 {bucket}/{key}"
        def oss_public():
            base = _opt("OSS_HK_PUBLIC_BASE_URL").rstrip("/")
            if not base:
                return False, "未配置 OSS_HK_PUBLIC_BASE_URL，国内访客会退回 R2"
            code = _http_status(f"{base}/{key}")
            return code == 200, f"公开地址匿名访问返回 {code or '网络错误'}" + ("" if code == 200 else "（桶的读写权限应为公共读）")
        if run("阿里云公开桶", "写入", oss_write):
            run("阿里云公开桶", "公开地址可访问", oss_public)
            run("阿里云公开桶", "删除", lambda: (c.delete_object(Bucket=bucket, Key=key) or True, "测试文件已删除"))
        def oss_sync():
            r2 = set(k for k in list_keys(public_bucket(), SHOWCASE_PREFIX) if "/_health/" not in k)
            cn = set(k for k in oss_list_keys(SHOWCASE_PREFIX) if "/_health/" not in k)
            miss = len(r2 - cn)
            return (miss == 0), (f"R2 {len(r2)} 张，国内副本 {len(cn)} 张" +
                                 (f"，缺 {miss} 张——请点“🇨🇳 同步国内副本”" if miss else "，已齐全"))
        run("阿里云公开桶", "展厅图片国内副本", oss_sync)

    # ---- 阿里云 OSS 私有桶（竞赛厅参赛配图的国内副本） ----
    if not oss_private_configured():
        out.append({"group": "阿里云私有桶", "name": "配置", "ok": None,
                    "detail": "未配置 OSS_HK_PRIVATE_BUCKET：参赛配图国内外都走 R2", "ms": 0})
    else:
        c, bucket = _oss_client(), _opt("OSS_HK_PRIVATE_BUCKET")
        key = f"{CONTEST_PREFIX}_health/{stamp}.txt"
        run("阿里云私有桶", "配置", lambda: (True, f"桶 {bucket}"))
        def p_write():
            c.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/plain")
            return True, f"已写入 {bucket}/{key}"
        def p_signed():
            url = c.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=120)
            code = _http_status(url)
            return code == 200, f"限时链接访问返回 {code or '网络错误'}"
        def p_private():
            host = _opt("OSS_HK_ENDPOINT").split("://", 1)[-1].rstrip("/")
            code = _http_status(f"https://{bucket}.{host}/{key}")
            if code == 403:
                return True, "匿名访问被拒绝（403），桶确为私有"
            if code == 200:
                return False, "匿名访问成功（200）——桶不是私有的，参赛作品会被公开下载！请把读写权限改为私有"
            return None, f"匿名访问返回 {code or '网络错误'}"
        if run("阿里云私有桶", "写入", p_write):
            run("阿里云私有桶", "限时链接可访问", p_signed)
            run("阿里云私有桶", "确为私有", p_private)
            run("阿里云私有桶", "删除", lambda: (c.delete_object(Bucket=bucket, Key=key) or True, "测试文件已删除"))

    # ---- 数据库每日备份（anim-worker 上的 ops/db-backup 写入 OSS 私有桶，这里只读 latest.json）----
    backup_health(out)
    return out


BACKUP_STALE_HOURS = 36   # 每天一次，超过 36 小时没有新备份就报警


def backup_health(out: list):
    """读取各库最近一次备份的记录（<BACKUP_PREFIX><名字>/latest.json），追加到 out。
    桶与目录：BACKUP_BUCKET（默认 OSS_HK_PRIVATE_BUCKET）、BACKUP_PREFIX（默认 db-backups/），须与服务器上的 backup.env 一致。"""
    import json as _json
    import datetime as _dt
    g = "数据库备份"
    bucket = _opt("BACKUP_BUCKET") or _opt("OSS_HK_PRIVATE_BUCKET")
    pre = (_opt("BACKUP_PREFIX") or "db-backups/").rstrip("/") + "/"
    if not (oss_configured() and bucket):
        out.append({"group": g, "name": "配置", "ok": None, "detail": "未配置 OSS 私有桶，无法读取备份记录", "ms": 0})
        return
    c = _oss_client()
    try:
        page = c.list_objects_v2(Bucket=bucket, Prefix=pre, Delimiter="/")
        names = [p["Prefix"][len(pre):].strip("/") for p in page.get("CommonPrefixes", [])]
    except Exception as e:
        out.append({"group": g, "name": "读取", "ok": False, "detail": f"{type(e).__name__}: {str(e)[:200]}", "ms": 0})
        return
    if not names:
        out.append({"group": g, "name": "备份记录", "ok": False,
                    "detail": f"{bucket}/{pre} 下还没有任何备份——请在 anim-worker 上部署 ops/db-backup", "ms": 0})
        return
    now = _dt.datetime.now(_dt.timezone.utc)
    for n in names:
        try:
            info = _json.loads(c.get_object(Bucket=bucket, Key=f"{pre}{n}/latest.json")["Body"].read())
        except Exception as e:
            out.append({"group": g, "name": n, "ok": False, "detail": f"读不到 latest.json：{type(e).__name__}", "ms": 0})
            continue
        at = _dt.datetime.fromisoformat(info.get("at", "1970-01-01T00:00:00+00:00"))
        hours = (now - at).total_seconds() / 3600
        when = at.astimezone(_dt.timezone(_dt.timedelta(hours=8))).strftime("%m-%d %H:%M") + "（北京时间）"
        if not info.get("ok"):
            out.append({"group": g, "name": n, "ok": False, "detail": f"{when} 备份失败：{info.get('error', '')[:200]}", "ms": 0})
            continue
        b = info.get("bytes", 0)
        size = f"{b / 1024 / 1024:.1f} MB" if b >= 1024 * 1024 else f"{b / 1024:.0f} KB"
        detail = f"最近一次 {when}，{size}"
        ok = hours <= BACKUP_STALE_HOURS
        if "restore_ok" in info:
            if info["restore_ok"]:
                detail += f"；试恢复通过：账号 {info.get('restore_users')} 个、业务表 {info.get('restore_public_tables')} 张"
            else:
                ok = False
                detail += f"；试恢复失败：{info.get('restore_error', '没有恢复出业务表')}"
        if hours > BACKUP_STALE_HOURS:
            detail = f"已 {hours:.0f} 小时没有新备份（应每天一次）。" + detail
        out.append({"group": g, "name": n, "ok": ok, "detail": detail, "ms": 0})
