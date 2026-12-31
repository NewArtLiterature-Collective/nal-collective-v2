# nal-api/routes/animation.py
# ============================================================================
# 绘本转动画服务（2026-12-28）：下单、充值、查进度、用户审核、补差价、播放。
#
# 网站只负责订单和收费，生成全部在新加坡制作服务器（anim-worker/platform/daemon.py）上做：
#   下单：上传书页（平台级内容拦截，不合格的不收、不存）→ 书页存私有桶 anim/<订单号>/pages/
#         → 订单 pending_payment → Stripe 按预估价充值（plan=anim）
#   付款：webhook 把订单改为 queued，建 prepare 任务 → 制作端出分镜、复核、改图、旁白，停在用户审核
#   审核：订单页显示审核数据；用户确认 → produce 任务；提交修改意见（只能一轮）→ revise 任务
#         24 小时不确认由制作端自动确认
#   成片：实际价格不超过已付 → 直接给正片；否则先给带水印样片，补差价（plan=anim_balance）后给正片
# 价格不信任浏览器：一律按 anim_settings.prices 在后端算。
# ============================================================================

import asyncio
import io
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import PIL.Image
import stripe
from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile

from core.config import settings
from services import storage_service as storage
from services.user_service import supabase_admin
from routes.media import _user, _admin, _sniff_image, _read_limited

router = APIRouter()

MAX_PAGES = 30
MAX_PAGE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 120 * 1024 * 1024
LANGS = {"zh": "中文", "en": "英文", "fr": "法文", "es": "西班牙文"}
KEEP_DAYS = 182
STATUS_TEXT = {
    "pending_payment": "待充值", "queued": "排队中", "preparing": "出分镜、改图与旁白", "awaiting_confirm": "待您审核",
    "revising": "按修改意见重做", "producing": "制作中", "awaiting_balance": "待补差价", "delivered": "已完成",
    "expired": "已过期", "failed": "制作暂停（管理员处理中）", "cancelled": "已取消", "refunded": "已退款",
}


# ---------------------------------------------------------------- 价格与设置
def _settings() -> dict:
    """读不到设置（还没建表、数据库出错）时按"暂停接单"处理，不让页面报错。"""
    try:
        r = supabase_admin.table("anim_settings").select("*").eq("id", 1).maybe_single().execute()
        row = r.data if r else None
    except Exception as e:
        print(f"⚠️ 读取 anim_settings 失败（是否已运行 sql/anim_orders.sql？）：{e}")
        row = None
    return row or {"accepting": False, "note": "绘本动画即将开放，敬请期待", "prices": {}}


NARRATIONS = {"book": "朗读书中文字", "ai": "AI 看图编写旁白", "user": "用户提供旁白稿", "none": "不要旁白"}
AI_WRITE_CNY = 19                 # AI 看图编写旁白：每本另收（可在 anim_settings.prices.ai_write 改）
MAX_TEXT_CHARS = 300              # 用户旁白稿：每页上限


HD_PAGE_CNY = {"2": 30}           # 高清版（1080p）每页价：目前只有模式二提供（可在 anim_settings.prices.<模式>.hd_page 改）


def hd_page(prices: dict, mode: int):
    return (prices.get(str(mode)) or {}).get("hd_page", HD_PAGE_CNY.get(str(mode)))


def quote(prices: dict, mode: int, engine: str, pages: int, langs: list, narration: str = "book", hd: bool = False) -> dict:
    p = prices[str(mode)]
    e = dict(p[engine])
    if hd:
        if not hd_page(prices, mode): raise HTTPException(400, "这种模式暂不提供高清版")
        e["page"] = int(hd_page(prices, mode))
    extra = 0 if narration == "none" else max(0, len(langs) - 1)          # 不要旁白：只出一个版本，不收语言费
    ai = int(prices.get("ai_write", AI_WRITE_CNY)) if narration == "ai" else 0
    total = e["base"] + e["page"] * pages + p["lang"] * extra + ai
    return {"base": e["base"], "per_page": e["page"], "pages": pages, "extra_langs": extra, "per_lang": p["lang"],
            "narration": narration, "ai_write": ai, "hd": bool(hd), "total": int(total)}


def _check_params(mode: int, engine: str, langs: list):
    if mode not in (1, 2): raise HTTPException(400, "模式只能是 1 或 2")
    if engine not in ("foreign", "domestic"): raise HTTPException(400, "主镜头模式只能是国外或国内")
    if not langs or any(l not in LANGS for l in langs) or len(set(langs)) != len(langs):
        raise HTTPException(400, "语言只能选中文、英文、法文、西班牙文")


def _check_narration(narration: str, texts, pages: int) -> list:
    if narration not in NARRATIONS: raise HTTPException(400, "旁白方式只能是：" + "、".join(NARRATIONS.values()))
    if narration != "user": return []
    if not isinstance(texts, list) or len(texts) != pages: raise HTTPException(400, "旁白稿要逐页填写，页数与书页不符")
    texts = [str(t or "").strip() for t in texts]
    if not any(texts): raise HTTPException(400, "请至少为一页填写旁白")
    long = [str(i) for i, t in enumerate(texts, 1) if len(t) > MAX_TEXT_CHARS]
    if long: raise HTTPException(400, f"第 {'、'.join(long)} 页旁白超过 {MAX_TEXT_CHARS} 字")
    return texts


@router.get("/settings")
async def anim_settings():
    s = _settings()
    return {"accepting": bool(s.get("accepting")), "note": s.get("note"), "prices": s.get("prices"),
            "max_pages": MAX_PAGES, "langs": LANGS, "narrations": NARRATIONS,
            "ai_write": int((s.get("prices") or {}).get("ai_write", AI_WRITE_CNY)), "max_text_chars": MAX_TEXT_CHARS,
            "hd_page": {m: hd_page(s.get("prices") or {}, int(m)) for m in ("1", "2")}}


@router.post("/quote")
async def anim_quote(payload: dict):
    mode, engine = int(payload.get("mode") or 2), payload.get("engine") or "foreign"
    langs = payload.get("langs") or ["zh"]
    pages = int(payload.get("pages") or 0)
    narration = payload.get("narration") or "book"
    _check_params(mode, engine, langs)
    if narration not in NARRATIONS: raise HTTPException(400, "旁白方式不对")
    if not 1 <= pages <= MAX_PAGES: raise HTTPException(400, f"页数须在 1–{MAX_PAGES} 之间")
    return quote(_settings()["prices"], mode, engine, pages, langs, narration, bool(payload.get("hd")))


# ---------------------------------------------------------------- 内容拦截（与参赛投稿同一口径：只认平台拦截）
async def _screen_pages(images: list) -> list:
    from routes.contest import _platform_check, SCREEN_DIM
    sem = asyncio.Semaphore(4)

    async def one(i, data):
        img = PIL.Image.open(io.BytesIO(data))
        try: img.draft("RGB", (SCREEN_DIM, SCREEN_DIM))
        except Exception: pass
        img = img.convert("RGB"); img.thumbnail((SCREEN_DIM, SCREEN_DIM))
        r = "error"
        for k in range(2):              # 检查服务出错或超时：隔几秒再试一次
            async with sem:
                try: r = await asyncio.wait_for(_platform_check(["绘本页面：", img]), timeout=60)
                except asyncio.TimeoutError: r = "error"
            if r != "error": break
            await asyncio.sleep(3)
        return i, r
    res = await asyncio.gather(*[one(i, d) for i, d in enumerate(images, 1)])
    return [i for i, r in res if r == "blocked"], [i for i, r in res if r == "error"]


# ---------------------------------------------------------------- Stripe
def _checkout(order: dict, amount: int, plan: str, name: str) -> stripe.checkout.Session:
    meta = {"user_id": order["user_id"], "email": order.get("user_email") or "", "plan": plan,
            "anim_order_id": order["id"], "order_no": order["order_no"]}
    extra = {"customer_email": order["user_email"]} if order.get("user_email") else {}
    return stripe.checkout.Session.create(
        **extra,
        payment_method_options={"wechat_pay": {"client": "web"}},
        line_items=[{"price_data": {"currency": "cny", "product_data": {"name": name}, "unit_amount": int(amount) * 100},
                     "quantity": 1}],
        mode="payment",
        success_url=f"{settings.FRONTEND_URL}/animation?order={order['id']}&paid=1",
        cancel_url=f"{settings.FRONTEND_URL}/animation?order={order['id']}",
        metadata=dict(meta), payment_intent_data={"metadata": dict(meta)},
    )


def _reuse_or_new(order: dict, field: str, amount: int, plan: str, name: str) -> str:
    sid = order.get(field)
    if sid:
        try:
            s = stripe.checkout.Session.retrieve(sid)
            if s.status == "open" and s.amount_total == amount * 100: return s.url
        except Exception: pass
    s = _checkout(order, amount, plan, name)
    supabase_admin.table("anim_orders").update({field: s.id}).eq("id", order["id"]).execute()
    return s.url


# ---------------------------------------------------------------- 下单
@router.post("/orders")
async def create_order(
    authorization: str = Header(None),
    title: str = Form(...), mode: int = Form(2), engine: str = Form("foreign"), langs: str = Form("zh"),
    voice: str = Form("{}"), agree: bool = Form(False), files: List[UploadFile] = File(...),
    narration: str = Form("book"), texts: str = Form("[]"), hd: bool = Form(False), auto_confirm: bool = Form(False),
    author: str = Form(""), illustrator: str = Form(""),
):
    user = _user(authorization)
    s = _settings()
    if not s.get("accepting"): raise HTTPException(503, s.get("note") or "绘本动画暂停接单，请稍后再来。")
    if not agree: raise HTTPException(400, "请先阅读并同意《绘本转动画服务 版权声明与授权承诺》。")
    title = (title or "").strip()[:60]
    if not title: raise HTTPException(400, "请填写书名")
    lang_list = [l for l in (langs or "zh").split(",") if l]
    _check_params(mode, engine, lang_list)
    if not 1 <= len(files) <= MAX_PAGES: raise HTTPException(400, f"请上传 1–{MAX_PAGES} 页")
    try: text_list = json.loads(texts or "[]")
    except Exception: raise HTTPException(400, "旁白稿格式不对")
    user_texts = _check_narration(narration, text_list, len(files))      # 先查旁白，再读图、做内容检查
    # 页序以网页发来的顺序为准（网页已按文件名 01、02… 自然排序，逐页旁白稿也按这个顺序对应）
    datas = []
    for f in files:
        d = await _read_limited(f, MAX_PAGE_BYTES)
        ct = _sniff_image(d)
        if ct not in ("image/jpeg", "image/png"): raise HTTPException(400, f"{f.filename} 不是 JPG / PNG 图片")
        datas.append((d, "jpg" if ct == "image/jpeg" else "png", ct))
        if sum(len(x[0]) for x in datas) > MAX_TOTAL_BYTES: raise HTTPException(413, "书页合计超过 120MB，请压缩后再上传。")
    blocked, unchecked = await _screen_pages([d for d, _, _ in datas])
    if blocked:
        raise HTTPException(422, f"第 {'、'.join(map(str, blocked))} 页未通过平台内容检查，本次上传不予接收。")
    if unchecked:       # 检查没做成的不放行（与参赛投稿不同：这里的书页会送去多家模型生成视频）
        raise HTTPException(503, f"内容检查服务暂时不可用（第 {'、'.join(map(str, unchecked))} 页没检查成），书页没有收下，请过几分钟再提交。")
    try: voice_obj = json.loads(voice or "{}")
    except Exception: voice_obj = {}
    credit = {k: v for k, v in (("author", (author or "").strip()[:40]), ("illustrator", (illustrator or "").strip()[:40])) if v}
    voice_obj = {**(voice_obj if isinstance(voice_obj, dict) else {}), "narration": narration, "auto_confirm": bool(auto_confirm),
                 **({"credit": credit} if credit else {}),
                 **({"texts": user_texts} if narration == "user" else {})}
    if narration == "none": lang_list = lang_list[:1]               # 不要旁白：只出一个版本
    q = quote(s["prices"], mode, engine, len(datas), lang_list, narration, hd)
    order_no = "an" + datetime.now(timezone.utc).strftime("%y%m%d%H%M") + secrets.token_hex(2)
    saved = []
    try:
        for i, (d, ext, ct) in enumerate(datas, 1):
            k = f"anim/{order_no}/pages/p-{i:02d}.{ext}"
            storage.put(storage.private_bucket(), k, d, ct); saved.append(k)
        row = supabase_admin.table("anim_orders").insert({
            "order_no": order_no, "user_id": user.id, "user_email": user.email, "title": title, "pages": len(datas),
            "mode": mode, "engine": engine, "langs": lang_list, "voice": voice_obj, "quote": q, "estimate_cny": q["total"],
            "status": "pending_payment", "progress": {"note": "待充值"},
        }).execute().data[0]
    except Exception as e:
        # 书页存了一半、或订单没写进去：删掉已存的书页，免得桶里留下没有订单的文件
        try:
            if saved: storage.delete(storage.private_bucket(), saved)
        except Exception as e2: print(f"⚠️ 绘本动画下单失败后清理书页出错 {order_no}: {e2}")
        print(f"⚠️ 绘本动画下单失败 {order_no}: {e}")
        raise HTTPException(500, "下单没有成功，书页没有保存，请稍后重试。")
    name = f"绘本动画 · 《{title}》 · 模式{'一' if mode == 1 else '二'}{' · 高清' if hd else ''} · {len(datas)} 页（预估价）"
    url = _reuse_or_new(row, "stripe_session", q["total"], "anim", name)
    return {"order": _public(row), "url": url}


@router.post("/orders/{order_id}/pay")
async def pay_order(order_id: str, authorization: str = Header(None)):
    o = _own(order_id, _user(authorization))
    if o["status"] != "pending_payment": raise HTTPException(400, "这张订单已付款")
    name = f"绘本动画 · 《{o['title']}》{' · 高清' if (o.get('quote') or {}).get('hd') else ''} · {o['pages']} 页（预估价）"
    return {"url": _reuse_or_new(o, "stripe_session", o["estimate_cny"], "anim", name)}


@router.post("/orders/{order_id}/balance")
async def pay_balance(order_id: str, authorization: str = Header(None)):
    o = _own(order_id, _user(authorization))
    if o["status"] != "awaiting_balance": raise HTTPException(400, "这张订单不需要补差价")
    due = int(o["actual_cny"]) - int(o["paid_cny"] or 0)
    if due <= 0: raise HTTPException(400, "这张订单不需要补差价")
    return {"url": _reuse_or_new(o, "balance_session", due, "anim_balance", f"绘本动画 · 《{o['title']}》 · 补差价")}


# ---------------------------------------------------------------- 查询
def _own(order_id: str, user) -> dict:
    r = supabase_admin.table("anim_orders").select("*").eq("id", order_id).maybe_single().execute()
    o = r.data if r else None
    if not o or o["user_id"] != user.id: raise HTTPException(404, "找不到这张订单")
    return o


def _public(o: dict) -> dict:
    keep = ("id", "order_no", "title", "pages", "mode", "engine", "langs", "quote", "estimate_cny", "actual_cny", "paid_cny",
            "status", "review_round", "confirm_deadline", "confirmed_at", "progress", "created_at", "paid_at", "delivered_at", "expires_at")
    d = {k: o.get(k) for k in keep}
    d["status_text"] = STATUS_TEXT.get(o["status"], o["status"])
    return d


def _region(request: Request) -> str:
    c = (request.headers.get("cf-ipcountry") or "").upper()
    return "cn" if c in ("CN",) else "global"


def _sign(key: str, region: str, ttl: int = 3 * 3600, filename: str = "") -> str:
    """签名地址。给了 filename 就加上 Content-Disposition: attachment，浏览器直接下载而不是打开播放
    （跨域地址上 <a download> 不起作用，只能靠响应头）。"""
    from urllib.parse import quote
    extra = {"ResponseContentDisposition": f"attachment; filename*=UTF-8''{quote(filename)}"} if filename else {}
    if region == "cn" and storage.oss_private_configured():
        try:
            return storage._oss_client().generate_presigned_url(
                "get_object", Params={"Bucket": storage._opt("OSS_HK_PRIVATE_BUCKET"), "Key": key, **extra}, ExpiresIn=ttl)
        except Exception: pass
    if extra:
        return storage._client().generate_presigned_url(
            "get_object", Params={"Bucket": storage.private_bucket(), "Key": key, **extra}, ExpiresIn=ttl)
    return storage.signed_get_url(storage.private_bucket(), key, ttl)


@router.get("/orders")
async def my_orders(authorization: str = Header(None)):
    user = _user(authorization)
    try:
        r = supabase_admin.table("anim_orders").select("*").eq("user_id", user.id).order("created_at", desc=True).limit(50).execute()
    except Exception as e:
        print(f"⚠️ 读取 anim_orders 失败（是否已运行 sql/anim_orders.sql？）：{e}")
        return {"orders": []}
    return {"orders": [_public(o) for o in (r.data or [])]}


@router.get("/orders/{order_id}")
async def order_detail(order_id: str, request: Request, authorization: str = Header(None)):
    o = _own(order_id, _user(authorization))
    d = _public(o)
    rv = o.get("review")
    if rv and o["status"] in ("awaiting_confirm", "revising", "producing"):
        pre = rv.get("prefix", ""); sig = lambda n: n and storage.signed_get_url(storage.private_bucket(), pre + n, 3 * 3600)
        d["review"] = {"round": rv.get("round", 0), "final_round": rv.get("final_round"), "mode": rv.get("mode"),
                       "shots": [{**s, "orig": sig(s.get("orig")), "edited": sig(s.get("edited")),
                                  "lines": [{**ln, "audio": {k: sig(v) for k, v in (ln.get("audio") or {}).items()}}
                                            for ln in s.get("lines", [])]} for s in rv.get("shots", [])]}
    if o["status"] in ("queued", "revising", "producing"):
        try: d["queue"] = _queue_info(o["id"])
        except Exception: pass
    out = o.get("outputs") or {}
    region = _region(request)
    if o["status"] == "delivered":
        d["videos"] = {L: _sign(k, region) for L, k in (out.get("final") or {}).items()}
        d["downloads"] = {L: _sign(k, region, filename=f"{o['title']}_{LANGS.get(L, L)}.mp4")
                          for L, k in (out.get("final") or {}).items()}
    elif o["status"] == "awaiting_balance":
        d["previews"] = {L: _sign(k, region) for L, k in (out.get("preview") or {}).items()}
        d["balance_due"] = int(o["actual_cny"]) - int(o["paid_cny"] or 0)
    return d


# ---------------------------------------------------------------- 排队位置
def _queue_info(order_id: str):
    """这张单还在排队时：前面有几单在等、几单在做。已经开始做了返回 None。"""
    mine = supabase_admin.table("anim_jobs").select("created_at").eq("order_id", order_id).eq("status", "queued") \
        .order("created_at").limit(1).execute().data
    if not mine: return None
    ahead = supabase_admin.table("anim_jobs").select("order_id").eq("status", "queued").lt("created_at", mine[0]["created_at"]).execute().data or []
    running = supabase_admin.table("anim_jobs").select("order_id").eq("status", "running").execute().data or []
    return {"ahead": len({j["order_id"] for j in ahead} - {order_id}), "running": len({j["order_id"] for j in running} - {order_id})}


# ---------------------------------------------------------------- 状态切换（只在当前状态符合时才改，防止连点、两处同时改出两份任务）
def _move(order_id: str, expect, upd: dict) -> bool:
    q = supabase_admin.table("anim_orders").update(upd).eq("id", order_id)
    q = q.in_("status", list(expect)) if isinstance(expect, (list, tuple)) else q.eq("status", expect)
    return bool(q.execute().data)


def _open_jobs(order_id: str) -> list:
    return supabase_admin.table("anim_jobs").select("id, kind, status").eq("order_id", order_id).in_("status", ["queued", "running"]).execute().data or []


# ---------------------------------------------------------------- 用户审核
@router.post("/orders/{order_id}/confirm")
async def confirm_order(order_id: str, payload: dict, authorization: str = Header(None)):
    """payload：{} 全部确认；{"notes": {"shots": {...}, "lines": {...}}} 提交修改意见（只能一轮）；
    {"revert": true} 第二轮按修改前的版本制作。"""
    o = _own(order_id, _user(authorization))
    if o["status"] != "awaiting_confirm": raise HTTPException(400, "这张订单现在不在审核阶段")
    if o.get("confirm_deadline") and datetime.fromisoformat(o["confirm_deadline"].replace("Z", "+00:00")) < datetime.now(timezone.utc):
        raise HTTPException(400, "已超过确认时限，系统已按现有内容继续制作。")
    notes = payload.get("notes") or {}
    shots = {k: {kk: str(vv).strip()[:300] for kk, vv in (v or {}).items() if kk in ("image", "action") and str(vv).strip()}
             for k, v in (notes.get("shots") or {}).items()}
    lines = {str(k): {kk: str(vv).strip()[:500] for kk, vv in (v or {}).items() if kk in LANGS and str(vv).strip()}
             for k, v in (notes.get("lines") or {}).items()}
    shots = {k: v for k, v in shots.items() if v}; lines = {k: v for k, v in lines.items() if v}
    now = datetime.now(timezone.utc).isoformat()
    if shots or lines:
        if (o.get("review_round") or 0) >= 1: raise HTTPException(400, "只能修改一轮，这一次请直接确认。")
        if not _move(o["id"], "awaiting_confirm", {"status": "revising", "progress": {"note": "按修改意见重做", "at": now}}):
            raise HTTPException(409, "这张订单已经提交过了，请刷新页面。")
        supabase_admin.table("anim_jobs").insert({"order_id": o["id"], "kind": "revise", "payload": {"shots": shots, "lines": lines}}).execute()
        return {"ok": True, "status": "revising"}
    revert = bool(payload.get("revert"))                     # 第二轮可选：按修改前的版本制作
    if revert and (o.get("review_round") or 0) < 1: raise HTTPException(400, "还没有修改过，直接确认即可。")
    if not _move(o["id"], "awaiting_confirm", {"status": "producing", "confirmed_at": now,
                                               "progress": {"note": "按修改前的版本制作" if revert else "已确认，生成视频", "at": now}}):
        raise HTTPException(409, "这张订单已经确认过了，请刷新页面。")        # 连点两次、或制作端刚好超时自动确认
    supabase_admin.table("anim_jobs").insert({"order_id": o["id"], "kind": "produce", "payload": {"revert": True} if revert else {}}).execute()
    return {"ok": True, "status": "producing"}


# ---------------------------------------------------------------- 付款回调（由 routes/payment.py 的 webhook 调用）
def on_paid(meta: dict, session: dict) -> dict:
    oid, plan = meta.get("anim_order_id"), meta.get("plan")
    o = supabase_admin.table("anim_orders").select("*").eq("id", oid).maybe_single().execute()
    o = o.data if o else None
    if not o: return {"error": "order not found"}
    amount = int(session.get("amount_total") or 0) // 100
    now = datetime.now(timezone.utc)
    if plan == "anim":
        if o["status"] != "pending_payment": return {"skipped": "already paid"}
        supabase_admin.table("anim_orders").update({"status": "queued", "paid_cny": int(o["paid_cny"] or 0) + amount,
                                                    "paid_at": now.isoformat(), "progress": {"note": "排队中", "at": now.isoformat()}}).eq("id", oid).execute()
        supabase_admin.table("anim_jobs").insert({"order_id": oid, "kind": "prepare"}).execute()
        return {"ok": "queued"}
    if plan == "anim_balance":
        if o["status"] != "awaiting_balance": return {"skipped": "not awaiting balance"}
        paid = int(o["paid_cny"] or 0) + amount
        upd = {"paid_cny": paid}
        if paid >= int(o["actual_cny"] or 0):
            upd.update(status="delivered", delivered_at=now.isoformat(), expires_at=(now + timedelta(days=KEEP_DAYS)).isoformat(),
                       progress={"note": "已完成", "at": now.isoformat()})
        supabase_admin.table("anim_orders").update(upd).eq("id", oid).execute()
        return {"ok": "balance"}
    return {"skipped": plan}


# ---------------------------------------------------------------- 管理员
@router.get("/admin/orders")
async def admin_orders(authorization: str = Header(None), status: Optional[str] = None):
    _admin(authorization)
    q = supabase_admin.table("anim_orders").select("*").order("created_at", desc=True).limit(200)
    if status: q = q.eq("status", status)
    rows = q.execute().data or []
    return {"orders": [{**_public(o), "user_email": o.get("user_email"), "error": o.get("error"),
                        "cost_cny": o.get("cost_cny"), "engine_note": o.get("engine_note"), "confirmed_at": o.get("confirmed_at"),
                        "narration": (o.get("voice") or {}).get("narration") or "book",
                        "narration_texts": (o.get("voice") or {}).get("texts"),
                        "auto_confirm": bool((o.get("voice") or {}).get("auto_confirm")),
                        "credit": (o.get("voice") or {}).get("credit")} for o in rows],
            "settings": _settings()}


@router.post("/admin/settings")
async def admin_settings(payload: dict, authorization: str = Header(None)):
    _admin(authorization)
    upd = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if "accepting" in payload: upd["accepting"] = bool(payload["accepting"])
    if "note" in payload: upd["note"] = (payload.get("note") or "")[:200]
    if "prices" in payload: upd["prices"] = payload["prices"]
    supabase_admin.table("anim_settings").update(upd).eq("id", 1).execute()
    return {"ok": True}


@router.post("/admin/orders/{order_id}/requeue")
async def admin_requeue(order_id: str, payload: dict, authorization: str = Header(None)):
    """管理员处理完（anim.ps1 fix 等）后重新排队：kind = prepare / produce。"""
    _admin(authorization)
    kind = payload.get("kind")
    if kind not in ("prepare", "produce"): raise HTTPException(400, "kind 只能是 prepare 或 produce")
    if kind == "produce":
        o = (supabase_admin.table("anim_orders").select("confirmed_at, voice").eq("id", order_id).limit(1).execute().data or [{}])[0]
        if not o.get("confirmed_at") and not (o.get("voice") or {}).get("auto_confirm"):
            raise HTTPException(400, "这张单用户还没审核确认过，不能直接生成视频，请用“重新排队：审核前”")
    if _open_jobs(order_id): raise HTTPException(409, "这张单还有任务在排队或运行，请等它结束后再处理。")
    st = "queued" if kind == "prepare" else "producing"
    if not _move(order_id, "failed", {"status": st, "error": None, **({"confirmed_at": None} if kind == "prepare" else {})}):
        raise HTTPException(409, "只有“制作暂停”的订单才能重新排队（可能已经排过了），请刷新页面。")
    supabase_admin.table("anim_jobs").insert({"order_id": order_id, "kind": kind}).execute()
    return {"ok": True}


@router.post("/admin/orders/{order_id}/actual")
async def admin_actual(order_id: str, payload: dict, authorization: str = Header(None)):
    """改实际价格（成片前改；成片后改会影响是否需要补差价）。"""
    _admin(authorization)
    cny = int(payload.get("cny") or 0)
    if cny <= 0: raise HTTPException(400, "金额须大于 0")
    supabase_admin.table("anim_orders").update({"actual_cny": cny}).eq("id", order_id).execute()
    return {"ok": True}
