# nal-api/routes/media.py
# ============================================================================
# 文件上传 / 签名接口（Cloudflare R2，2026-11）
# 浏览器不持有 R2 密钥，所有写入都经后端；私有文件的读取由后端签发限时链接。
#   POST /api/v1/media/eval-upload          登录用户：日常评审上传一张图片 → 返回限时链接（交给评审接口）
#   POST /api/v1/media/admin/sign-contest   管理员：为参赛配图签发限时链接（管理后台查看作品）
#   POST /api/v1/media/showcase/upload      管理员：上传一张展厅图片（已在浏览器压缩并加水印）
#   POST /api/v1/media/showcase/delete      管理员：删除展厅图片
#   GET  /api/v1/media/showcase/raw         管理员：取回展厅图片原始字节（补加水印用）
#   GET  /api/v1/media/showcase/video-base  公开：展厅图片与绘本动画的读取地址（按访客 IP 选国内 OSS 或海外 R2；STORAGE_PRIMARY=oss 时都用 OSS，R2 作回退）
#   POST /api/v1/media/showcase/sync-cn     管理员：把 R2 里的展厅图片补齐到国内 OSS（每次一批，前端循环调用）
#   POST /api/v1/media/admin/migrate-to-oss 管理员：开始把 R2 两个桶的全部文件复制到阿里云 OSS（后台执行；GET 同一地址查进度）；只在 STORAGE_PRIMARY=oss 的环境执行
#   GET  /api/v1/media/admin/storage-status 管理员：检查 R2 与阿里云 OSS 公开桶、私有桶是否正常（读写、公开 / 私有、国内副本是否齐全），以及数据库每日备份是否按时完成
#   POST /api/v1/media/showcase/video/presign 管理员：签发绘本动画 / 封面的直传地址（R2 + OSS 各一个）
#   POST /api/v1/media/showcase/video/check 管理员：确认上传后的对象在两个桶里都已存在
#   POST /api/v1/media/showcase/video/delete 管理员：删除绘本动画 / 封面（两个桶一起删）
# ============================================================================

import re
import time
import uuid
import asyncio
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import Response

from services.user_service import supabase_admin
from services import storage_service as storage

router = APIRouter()

EVAL_MAX_BYTES = 15 * 1024 * 1024        # 与视觉评审的单张下载上限一致
EVAL_URL_TTL = 2 * 3600                  # 评审排队 + Pro 二次读图，留足 2 小时
SHOWCASE_MAX_BYTES = 5 * 1024 * 1024     # 展厅图片已在浏览器压缩到长边 2400px
CONTEST_URL_TTL = 3600
_SHOWCASE_PATH = re.compile(r"^[0-9a-fA-F-]{36}/[\w.\-]{1,80}\.(jpg|jpeg|png)$")
_IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png"}


def _user(authorization: Optional[str]):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录。")
    try:
        res = supabase_admin.auth.get_user(authorization.split(" ", 1)[1])
        if not res or not res.user:
            raise ValueError
        return res.user
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录。")


def _admin(authorization: Optional[str]):
    u = _user(authorization)
    if (u.app_metadata or {}).get("role") != "admin":
        raise HTTPException(status_code=403, detail="无管理员权限")
    return u


def _sniff_image(data: bytes) -> Optional[str]:
    """按文件头判断格式，不信任浏览器给的类型。"""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


async def _read_limited(f: UploadFile, limit: int) -> bytes:
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"图片不得超过 {limit // (1024 * 1024)}MB。")
    if not data:
        raise HTTPException(status_code=422, detail="文件为空。")
    return data


@router.post("/eval-upload")
async def eval_upload(authorization: str = Header(None), file: UploadFile = File(...)):
    user = _user(authorization)
    data = await _read_limited(file, EVAL_MAX_BYTES)
    ctype = _sniff_image(data)
    if not ctype:
        raise HTTPException(status_code=422, detail="仅支持 JPG / PNG 图片。")
    name = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}.{_IMAGE_TYPES[ctype]}"
    try:
        key = await asyncio.to_thread(storage.put_eval_upload, user.id, name, data, ctype)
        url = await asyncio.to_thread(storage.signed_get_url, storage.private_bucket(), key, EVAL_URL_TTL)
    except Exception as e:
        print(f"🚨 评审图片上传失败: {e}")
        raise HTTPException(status_code=500, detail="图片上传失败，请稍后重试。")
    return {"url": url}


@router.post("/admin/sign-contest")
async def admin_sign_contest(request: Request, authorization: str = Header(None)):
    _admin(authorization)
    body = await request.json()
    names = [n for n in (body.get("names") or []) if isinstance(n, str)][:500]
    out, fallback = {}, {}
    for n in names:
        try:
            out[n] = storage.sign_contest_image(n, CONTEST_URL_TTL)
        except Exception as e:
            print(f"⚠️ 签名失败 [{n}]: {e}")
    # 国内管理员（前端按 IP / 时区判断后传 region=cn）：换成阿里云 OSS 私有桶的链接，R2 链接作备用；并发复制以免首次很慢
    if body.get("region") == "cn" and storage.oss_private_configured() and out:
        from concurrent.futures import ThreadPoolExecutor
        def _cn(n):
            return n, storage.sign_contest_image_cn(n, CONTEST_URL_TTL)
        with ThreadPoolExecutor(max_workers=8) as pool:
            pairs = await asyncio.to_thread(lambda: list(pool.map(_cn, list(out.keys()))))
        for n, cn_url in pairs:
            if cn_url:
                fallback[n] = out[n]
                out[n] = cn_url
    return {"data": out, "fallback": fallback}


@router.post("/showcase/upload")
async def showcase_upload(authorization: str = Header(None), path: str = Form(...), file: UploadFile = File(...)):
    _admin(authorization)
    if not _SHOWCASE_PATH.match(path or ""):
        raise HTTPException(status_code=422, detail="图片路径不合法。")
    data = await _read_limited(file, SHOWCASE_MAX_BYTES)
    ctype = _sniff_image(data)
    if not ctype:
        raise HTTPException(status_code=422, detail="仅支持 JPG / PNG 图片。")
    try:
        await asyncio.to_thread(storage.put_showcase, path, data, ctype)
    except Exception as e:
        print(f"🚨 展厅图片上传失败: {e}")
        raise HTTPException(status_code=500, detail="图片上传失败，请稍后重试。")
    return {"status": "success", "path": path}


@router.post("/showcase/delete")
async def showcase_delete(request: Request, authorization: str = Header(None)):
    _admin(authorization)
    body = await request.json()
    paths = [p for p in (body.get("paths") or []) if isinstance(p, str) and _SHOWCASE_PATH.match(p)]
    if paths:
        try:
            await asyncio.to_thread(storage.delete_showcase, paths)
        except Exception as e:
            print(f"🚨 展厅图片删除失败: {e}")
            raise HTTPException(status_code=500, detail="图片删除失败，请稍后重试。")
    return {"status": "success", "deleted": len(paths)}


@router.get("/showcase/raw")
async def showcase_raw(path: str, authorization: str = Header(None)):
    _admin(authorization)
    if not _SHOWCASE_PATH.match(path or ""):
        raise HTTPException(status_code=422, detail="图片路径不合法。")
    try:
        data = await asyncio.to_thread(storage.get_showcase, path)
    except Exception:
        raise HTTPException(status_code=404, detail="图片不存在。")
    return Response(content=data, media_type="image/png" if path.lower().endswith(".png") else "image/jpeg",
                    headers={"Cache-Control": "no-store"})


# ---------------- 绘本动画（模式二，1080p） ----------------
VIDEO_MAX_BYTES = 800 * 1024 * 1024          # 30 页以内的动画，1080p 一般在 500MB 以内
POSTER_MAX_BYTES = 5 * 1024 * 1024
_VIDEO_KEY = re.compile(r"^showcase-video/[0-9a-fA-F-]{36}/(zh|en)-\d{10,14}(-poster)?\.(mp4|jpg)$")


def _region(request: Request) -> str:
    """与 AI 实验室相同：看 Cloudflare 带来的 CF-IPCountry；拿不到时返回 unknown，由前端按时区补判。"""
    c = (request.headers.get("cf-ipcountry") or "").strip().upper()
    if not c or c in ("XX", "T1"):
        return "unknown"
    return "cn" if c == "CN" else "global"


@router.get("/showcase/video-base")
async def showcase_video_base(request: Request):
    b = storage.video_bases()
    return {"region": _region(request), "base_cn": b["cn"], "base_global": b["global"],
            "base_fallback": b["fallback"], "primary": b["primary"]}


@router.post("/showcase/video/presign")
async def showcase_video_presign(payload: dict, authorization: str = Header(None)):
    """payload: {work_id, lang: zh|en, video: {size}, poster: {size}} → {video: {key, r2, cn}, poster: {...}}"""
    _admin(authorization)
    work_id = str(payload.get("work_id") or "")
    lang = payload.get("lang")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", work_id) or lang not in ("zh", "en"):
        raise HTTPException(status_code=422, detail="参数不正确。")
    v_size = int((payload.get("video") or {}).get("size") or 0)
    p_size = int((payload.get("poster") or {}).get("size") or 0)
    if not 0 < v_size <= VIDEO_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"视频不得超过 {VIDEO_MAX_BYTES // (1024 * 1024)}MB。")
    if not 0 < p_size <= POSTER_MAX_BYTES:
        raise HTTPException(status_code=413, detail="封面图片不正确。")
    stamp = str(int(time.time() * 1000))       # 每次上传换新对象名，避免浏览器 / CDN 缓存旧片
    vkey = f"{storage.VIDEO_PREFIX}{work_id}/{lang}-{stamp}.mp4"
    pkey = f"{storage.VIDEO_PREFIX}{work_id}/{lang}-{stamp}-poster.jpg"
    try:
        v = await asyncio.to_thread(storage.presign_video_put, vkey, "video/mp4", v_size)
        p = await asyncio.to_thread(storage.presign_video_put, pkey, "image/jpeg", p_size)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"签发上传地址失败：{e}")
    return {"video": {"key": vkey, **v}, "poster": {"key": pkey, **p}}


@router.post("/showcase/video/check")
async def showcase_video_check(payload: dict, authorization: str = Header(None)):
    _admin(authorization)
    keys = [k for k in (payload.get("keys") or []) if isinstance(k, str) and _VIDEO_KEY.match(k)]
    if not keys:
        raise HTTPException(status_code=422, detail="参数不正确。")
    res = {}
    for k in keys:
        res[k] = await asyncio.to_thread(storage.video_exists, k)
    return {"data": res}


@router.post("/showcase/video/delete")
async def showcase_video_delete(payload: dict, authorization: str = Header(None)):
    _admin(authorization)
    keys = [k for k in (payload.get("keys") or []) if isinstance(k, str) and _VIDEO_KEY.match(k)]
    if keys:
        await asyncio.to_thread(storage.delete_videos, keys)
    return {"deleted": len(keys)}


@router.post("/showcase/sync-cn")
async def showcase_sync_cn(authorization: str = Header(None)):
    _admin(authorization)
    try:
        return await asyncio.to_thread(storage.sync_showcase_to_oss, 40)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"同步失败：{e}")


@router.post("/admin/migrate-to-oss")
async def admin_migrate_to_oss(authorization: str = Header(None)):
    """开始把 R2 的文件复制到阿里云 OSS（后台线程执行，立即返回进度）；已在复制中则只返回进度。"""
    _admin(authorization)
    try:
        return storage.start_migration()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"复制失败：{e}")


@router.get("/admin/migrate-to-oss")
async def admin_migrate_status(authorization: str = Header(None)):
    """复制进度：{running, copied, copied_mb, remaining, groups, current, failed, error}。"""
    _admin(authorization)
    return storage.migration_status()


@router.get("/admin/storage-status")
async def admin_storage_status(authorization: str = Header(None)):
    _admin(authorization)
    checks = await asyncio.to_thread(storage.storage_health)
    return {"checks": checks, "checked_at": int(time.time())}
