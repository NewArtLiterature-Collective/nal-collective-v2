# nal-api/routes/lab.py
# ============================================================================
# AI 实验室课程（2026-11-30，主编确认；2026-12-10 新增第三个实验室：小模型调教实验室）
#   · 单独收费，有效期 1 个月，只针对注册用户；不含在 Pro 内；到期后才能再买
#     2026-12-10 起两档：前两门（文字、绘本插画）¥50；三门（加小模型调教）¥100；
#     有效期内的前两门可补差价 ¥50 升级为三门，到期时间不变（升级款单独退款：3 天内且未打开过调教实验室）
#   · 只提供线上版：程序与教材不放在公开地址，登录且在有效期内才发给浏览器（no-store）
#   · 训练数据只存在用户自己的浏览器里（按账号分库），课程到期或"结束课程"时由网站清空
#   · 退款：开通 3 天内、从未打开过实验室，可邮件申请全额退款（lab_first_opened_at 为判断依据）
#   · 识别资源（Tesseract）按访问地选择存储：中国大陆 IP → 阿里云 OSS；其他 → Cloudflare R2
#
#   GET /api/v1/lab/status            登录用户：课程状态 + 资源地址（未登录也可调用，只返回资源地址）
#   GET /api/v1/lab/page/{name}       有效期内：实验室程序（transformer / picturebook / tuning）
#   GET /api/v1/lab/course/{name}     有效期内：配套教材（Markdown）
#   POST /api/v1/lab/bulk/checkout    大客户批量购买：{tier, quantity} → Stripe 付款链接（付款后生成消费码）
#   GET /api/v1/lab/bulk/orders       大客户：我的批量订单与消费码
#   GET /api/v1/lab/code/check        公开：检查消费码是否可用（?code=）
#   POST /api/v1/lab/redeem           登录用户：兑换消费码 {code}
# ============================================================================

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse, PlainTextResponse

from services import lab_codes
from services.payment_service import PaymentService
from services.user_service import supabase_admin, UserService, lab_expiry, lab_active, lab_tier, lab_can_use, LAB_FULL_ONLY

router = APIRouter()

LAB_DIR = Path(__file__).resolve().parent.parent / "labs"
PAGES = {"transformer": "transformer-lab.html", "picturebook": "picturebook-lab.html", "tuning": "tuning-lab.html"}
COURSES = {"text": "text.md", "picturebook": "picturebook.md", "tuning": "tuning.md"}
NO_STORE = {"Cache-Control": "no-store, max-age=0", "X-Robots-Tag": "noindex"}


def _env(name: str) -> str:
    return "".join((os.getenv(name) or "").split()).strip("'\"")


def _asset_bases():
    """识别资源的两个存放地址。未单独设置时，海外地址默认用 R2 公开桶下的 lab-assets/。"""
    glob_base = _env("LAB_ASSET_BASE_GLOBAL") or (
        f"{_env('R2_PUBLIC_BASE_URL').rstrip('/')}/lab-assets" if _env("R2_PUBLIC_BASE_URL") else "")
    cn_base = _env("LAB_ASSET_BASE_CN") or glob_base
    return cn_base.rstrip("/"), glob_base.rstrip("/")


def _region(request: Request) -> str:
    """按 IP 所在国家判断访问地：Cloudflare 代理会带上 CF-IPCountry。拿不到时返回 unknown，由前端按时区补判。"""
    c = (request.headers.get("cf-ipcountry") or "").strip().upper()
    if not c or c in ("XX", "T1"):
        return "unknown"
    return "cn" if c == "CN" else "global"


def _user(authorization: Optional[str]):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="请先登录。")
    try:
        res = supabase_admin.auth.get_user(authorization.split(" ", 1)[1])
        if not res or not res.user:
            raise ValueError
        return res.user
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录。")


def _fresh_app(user_id: str) -> dict:
    """从服务端读取最新的 app_metadata（用户令牌里的可能是付款前的旧值）。"""
    try:
        r = supabase_admin.auth.admin.get_user_by_id(user_id)
        return (r.user.app_metadata or {}) if r and getattr(r, "user", None) else {}
    except Exception:
        return {}


def _require_active(authorization: Optional[str], name: str = ""):
    user = _user(authorization)
    app = _fresh_app(user.id)
    if not lab_active(app):
        raise HTTPException(status_code=403, detail="AI 实验室课程未开通或已到期。")
    if not lab_can_use(app, name):
        raise HTTPException(status_code=403, detail="小模型调教实验室包含在三门课套餐里；可在 AI 实验室页补差价 ¥50 升级，有效期不变。")
    return user, app


@router.get("/status")
async def lab_status(request: Request, authorization: str = Header(None)):
    cn_base, glob_base = _asset_bases()
    region = _region(request)
    out = {
        "region": region,
        "asset_base_cn": cn_base,
        "asset_base_global": glob_base,
        "asset_base": cn_base if region == "cn" else glob_base,
        "price_cny": 50, "price_full_cny": 100, "upgrade_cny": 50, "months": 1,
        "logged_in": False, "active": False, "expires": None,
    }
    if authorization and authorization.startswith("Bearer "):
        try:
            user = _user(authorization)
        except HTTPException:
            return out
        app = _fresh_app(user.id)
        exp = lab_expiry(app)
        out.update({
            "logged_in": True,
            "uid": user.id,
            "active": lab_active(app),
            "expires": exp.strftime('%Y-%m-%dT%H:%M:%SZ') if exp else None,
            "purchased_at": app.get("lab_purchased_at"),
            "first_opened_at": app.get("lab_first_opened_at"),
            "tier": lab_tier(app) if lab_active(app) else None,
            "can_buy": not lab_active(app),
            "can_upgrade": lab_active(app) and lab_tier(app) != "full",
            "upgraded_at": app.get("lab_upgraded_at"),
        })
    return out


@router.get("/page/{name}")
async def lab_page(name: str, authorization: str = Header(None)):
    fn = PAGES.get(name)
    if not fn:
        raise HTTPException(status_code=404, detail="没有这个实验室。")
    user, app = _require_active(authorization, name)
    # 记录本期首次打开时间（退款"未使用"的依据）；调教实验室另记一次（升级款退款的依据）
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    changed = False
    if not app.get("lab_first_opened_at"):
        app["lab_first_opened_at"] = now; changed = True
    if name in LAB_FULL_ONLY and not app.get("lab_tuning_first_opened_at"):
        app["lab_tuning_first_opened_at"] = now; changed = True
    if changed:
        try:
            UserService._save_entitlements(user.id, app)
        except Exception as e:
            print(f"⚠️ 记录实验室首次打开时间失败: {e}")
    try:
        html = (LAB_DIR / fn).read_text(encoding="utf-8")
    except Exception:
        raise HTTPException(status_code=500, detail="实验室程序暂时无法读取，请稍后重试。")
    return HTMLResponse(content=html, headers=NO_STORE)


@router.get("/course/{name}")
async def lab_course(name: str, authorization: str = Header(None)):
    fn = COURSES.get(name)
    if not fn:
        raise HTTPException(status_code=404, detail="没有这套教材。")
    _require_active(authorization, name)
    try:
        md = (LAB_DIR / "courses" / fn).read_text(encoding="utf-8")
    except Exception:
        raise HTTPException(status_code=500, detail="教材暂时无法读取，请稍后重试。")
    return PlainTextResponse(content=md, media_type="text/markdown; charset=utf-8", headers=NO_STORE)


# ---------------- 大客户批量购买（消费码，2026-12-11） ----------------
@router.post("/bulk/checkout")
async def bulk_checkout(request: Request, authorization: str = Header(None)):
    user = _user(authorization)
    try:
        body = await request.json()
    except Exception:
        body = {}
    tier = body.get("tier")
    try:
        qty = int(body.get("quantity") or 0)
    except Exception:
        qty = 0
    if tier not in lab_codes.BULK_UNIT_CNY:
        raise HTTPException(status_code=400, detail="请选择课程档位。")
    if not (lab_codes.BULK_MIN <= qty <= lab_codes.BULK_MAX):
        raise HTTPException(status_code=400, detail=f"批量购买数量为 {lab_codes.BULK_MIN}–{lab_codes.BULK_MAX} 份；更多请联系 info@nal-ai.org。")
    try:
        order = lab_codes.create_order(user.id, user.email, tier, qty)
        session = PaymentService.create_bulk_lab_checkout(user.id, user.email, order)
        lab_codes.set_order_session(order["id"], session.id)
        return {"url": session.url}
    except HTTPException:
        raise
    except Exception as e:
        print(f"🚨 创建批量订单失败: {e}")
        raise HTTPException(status_code=502, detail="支付服务暂时不可用，请稍后重试；如多次失败请联系 info@nal-ai.org。")


@router.get("/bulk/orders")
async def bulk_orders(authorization: str = Header(None)):
    user = _user(authorization)
    return {"orders": lab_codes.list_orders(user.id),
            "unit_cny": lab_codes.BULK_UNIT_CNY, "min": lab_codes.BULK_MIN, "max": lab_codes.BULK_MAX}


@router.get("/code/check")
async def code_check(code: str = ""):
    info = lab_codes.check_code(code)
    info.pop("code", None) if not info.get("valid") else None
    return info


@router.post("/redeem")
async def code_redeem(request: Request, authorization: str = Header(None)):
    user = _user(authorization)
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        return lab_codes.redeem(user, body.get("code") or "")
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        print(f"🚨 兑换消费码失败: {e}")
        raise HTTPException(status_code=500, detail="兑换暂时失败，请稍后重试；消费码没有被使用。")
