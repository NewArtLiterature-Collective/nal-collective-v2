"""私有桶读写。默认 Cloudflare R2 为主、成片另存阿里云 OSS 香港私有桶（国内用户从那里播放）；
STORAGE_PRIMARY=oss 时（与 nal-api 同步切换）阿里云 OSS 私有桶为唯一存储，R2 只作读取回退（还没复制过来的旧订单）。
订单文件都在 anim/<订单号>/ 下：
  pages/p-01.jpg …          用户上传的书页（网站后端写入）
  review/r<轮>/…            用户审核页的图片、录音和 review.json
  out/<订单号>_zh.mp4 …      正片；out/preview_<订单号>_zh.mp4 … 样片
环境变量与 nal-api 相同：R2_ACCOUNT_ID、R2_ACCESS_KEY_ID、R2_SECRET_ACCESS_KEY、R2_PRIVATE_BUCKET；
OSS（选填）：OSS_HK_ACCESS_KEY_ID、OSS_HK_ACCESS_KEY_SECRET、OSS_HK_ENDPOINT、OSS_HK_REGION、OSS_HK_PRIVATE_BUCKET。"""
import mimetypes, os
from functools import lru_cache

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config

PART = TransferConfig(multipart_threshold=16 * 1024 * 1024, multipart_chunksize=16 * 1024 * 1024, max_concurrency=4)


def _opt(n): return "".join((os.environ.get(n) or "").split()).strip("'\"")


@lru_cache(maxsize=1)
def r2():
    return boto3.client("s3", endpoint_url=f"https://{_opt('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
                        aws_access_key_id=_opt("R2_ACCESS_KEY_ID"), aws_secret_access_key=_opt("R2_SECRET_ACCESS_KEY"),
                        region_name="auto", config=Config(signature_version="s3v4", retries={"max_attempts": 5, "mode": "standard"}))


@lru_cache(maxsize=1)
def oss():
    if not all(_opt(n) for n in ("OSS_HK_ACCESS_KEY_ID", "OSS_HK_ACCESS_KEY_SECRET", "OSS_HK_ENDPOINT", "OSS_HK_PRIVATE_BUCKET")):
        return None
    return boto3.client("s3", endpoint_url=_opt("OSS_HK_ENDPOINT"), aws_access_key_id=_opt("OSS_HK_ACCESS_KEY_ID"),
                        aws_secret_access_key=_opt("OSS_HK_ACCESS_KEY_SECRET"), region_name=_opt("OSS_HK_REGION") or "oss-cn-hongkong",
                        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"},
                                      request_checksum_calculation="when_required", response_checksum_validation="when_required",
                                      retries={"max_attempts": 5, "mode": "standard"}))


def primary_is_oss():
    return _opt("STORAGE_PRIMARY").lower() == "oss" and oss() is not None


def main():
    """主存储的 (客户端, 桶)。"""
    return (oss(), _opt("OSS_HK_PRIVATE_BUCKET")) if primary_is_oss() else (r2(), _opt("R2_PRIVATE_BUCKET"))


def bucket(): return main()[1]


def _r2_ready(): return all(_opt(n) for n in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_PRIVATE_BUCKET"))


def download_prefix(prefix, dst):
    """把 prefix 下的文件下载到 dst（保持文件名），返回文件列表。"""
    os.makedirs(dst, exist_ok=True)
    sources = [main()]
    if primary_is_oss() and _r2_ready(): sources.append((r2(), _opt("R2_PRIVATE_BUCKET")))   # 旧订单的文件可能还在 R2
    for cli, bk in sources:
        got = []
        for page in cli.get_paginator("list_objects_v2").paginate(Bucket=bk, Prefix=prefix):
            for o in page.get("Contents", []):
                name = o["Key"][len(prefix):]
                if not name or "/" in name: continue
                f = os.path.join(dst, name); cli.download_file(bk, o["Key"], f); got.append(f)
        if got: return sorted(got)
    return []


def upload(path, key, mirror=False):
    ct = mimetypes.guess_type(path)[0] or "application/octet-stream"
    cli, bk = main()
    cli.upload_file(path, bk, key, ExtraArgs={"ContentType": ct}, Config=PART)
    if mirror and oss() and not primary_is_oss():     # R2 为主时，成片另存一份到 OSS 供国内播放
        try: oss().upload_file(path, _opt("OSS_HK_PRIVATE_BUCKET"), key, ExtraArgs={"ContentType": ct}, Config=PART)
        except Exception as e: print(f"⚠️ OSS 副本上传失败（国内改用 R2 播放）：{key}: {e}")
    return key


def upload_dir(src, prefix):
    keys = {}
    for name in sorted(os.listdir(src)):
        f = os.path.join(src, name)
        if os.path.isfile(f): keys[name] = upload(f, prefix + name)
    return keys


def delete_prefix(prefix):
    """删除 prefix 下的全部文件（R2，及 OSS 香港副本）。返回删掉的个数。"""
    if not prefix or not prefix.startswith("anim/") or prefix.count("/") < 2: raise ValueError(f"拒绝删除：{prefix}")
    n = 0
    targets = ([(r2(), _opt("R2_PRIVATE_BUCKET"))] if _r2_ready() else []) + ([(oss(), _opt("OSS_HK_PRIVATE_BUCKET"))] if oss() else [])
    for cli, bk in targets:
        try:
            pg = cli.get_paginator("list_objects_v2")
            for page in pg.paginate(Bucket=bk, Prefix=prefix):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                for i in range(0, len(keys), 1000):
                    if not (oss() is not None and cli is oss()): cli.delete_objects(Bucket=bk, Delete={"Objects": keys[i:i + 1000], "Quiet": True})
                    else:
                        for k in keys[i:i + 1000]: cli.delete_object(Bucket=bk, Key=k["Key"])   # OSS 批量删除要 Content-MD5，逐个删更稳
                    n += len(keys[i:i + 1000])
        except Exception as e:
            print(f"⚠️ 删除 {prefix} 出错：{e}")
    return n
