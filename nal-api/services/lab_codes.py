# nal-api/services/lab_codes.py
# ============================================================================
# AI 实验室 · 大客户批量购买（消费码）—— 2026-12-11 主编确认
#   · 大客户在网站上自助购买：选档位（前两门 / 三门）和数量，Stripe 一次付清
#   · 付款成功后按数量生成消费码（每码开通一人），码在付款后 6 个月内有效
#   · 学员用"消费码 + 邮箱"注册（或老用户登录后输入消费码），兑换当天起算 1 个月
#   · 课程有效期内不能再兑换（到期后可以）；码兑换后作废，不能再用
#   · 退款：付款 3 天内，未兑换的码可按数量退款，退款后这些码作废（webhook 自动处理）
#   表结构见 labs/lab_codes.sql（只由 service_role 读写）
# ============================================================================

import secrets
from datetime import datetime, timezone

from services.user_service import supabase_admin, UserService, add_months, lab_active, lab_tier, LAB_MONTHS

BULK_UNIT_CNY = {"basic": 50, "full": 100}
BULK_MIN, BULK_MAX = 2, 500
CODE_VALID_MONTHS = 6
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 去掉易混的 I、O、0、1


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))   # 60 比特，无法穷举
    return f"NAL-{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def normalize_code(code: str) -> str:
    s = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    if s.startswith("NAL"):
        s = s[3:]
    if len(s) != 12:
        return ""
    return f"NAL-{s[0:4]}-{s[4:8]}-{s[8:12]}"


def mask_email(e: str) -> str:
    if not e or "@" not in e:
        return ""
    name, dom = e.split("@", 1)
    return (name[:2] + "***" if len(name) > 2 else name[:1] + "***") + "@" + dom


# ---------------- 订单 ----------------
def create_order(buyer_id: str, buyer_email: str, tier: str, quantity: int) -> dict:
    unit = BULK_UNIT_CNY[tier]
    row = {"buyer_id": buyer_id, "buyer_email": buyer_email, "tier": tier, "quantity": quantity,
           "unit_cny": unit, "amount_cny": unit * quantity, "status": "pending"}
    res = supabase_admin.table("lab_code_orders").insert(row).execute()
    return res.data[0]


def set_order_session(order_id: str, session_id: str):
    supabase_admin.table("lab_code_orders").update({"stripe_session": session_id}).eq("id", order_id).execute()


def fulfill_order(order_id: str, payment_intent: str = None) -> str:
    """付款成功：生成消费码。重复到达的 webhook 不会重复生成（先把 pending 改成 paid，改成功的那一次才生成）。"""
    now = _now()
    upd = supabase_admin.table("lab_code_orders").update(
        {"status": "paid", "paid_at": _iso(now), "payment_intent": payment_intent}
    ).eq("id", order_id).eq("status", "pending").execute()
    if not upd.data:
        return "already_fulfilled_or_missing"
    order = upd.data[0]
    exp = _iso(add_months(now, CODE_VALID_MONTHS))
    codes = set()
    while len(codes) < order["quantity"]:
        codes.add(new_code())
    rows = [{"code": c, "order_id": order_id, "tier": order["tier"], "expires_at": exp} for c in codes]
    for i in range(0, len(rows), 200):
        supabase_admin.table("lab_codes").insert(rows[i:i + 200]).execute()
    print(f"🎟️ 批量订单 {order_id} 已付款：生成 {len(rows)} 个消费码（{order['tier']}），{exp} 前有效")
    return "fulfilled"


def refund_order(payment_intent: str, amount_refunded_cny: int) -> str:
    """退款（全额或部分）：按退款金额作废相应数量的未兑换码。已兑换的码不受影响。"""
    res = supabase_admin.table("lab_code_orders").select("*").eq("payment_intent", payment_intent).limit(1).execute()
    if not res.data:
        return "order_not_found"
    order = res.data[0]
    unit = int(order["unit_cny"])
    should_void = min(int(amount_refunded_cny) // unit, int(order["quantity"]))
    already = int(order.get("refunded_cny") or 0) // unit
    n = should_void - already
    if n > 0:
        unused = supabase_admin.table("lab_codes").select("code").eq("order_id", order["id"]) \
            .eq("status", "unused").limit(n).execute().data or []
        for r in unused:
            supabase_admin.table("lab_codes").update({"status": "void"}).eq("code", r["code"]).eq("status", "unused").execute()
        if len(unused) < n:
            print(f"⚠️ 批量订单 {order['id']} 退款 {n} 份，但只剩 {len(unused)} 个未兑换的码，请人工核对")
    full = should_void >= int(order["quantity"])
    supabase_admin.table("lab_code_orders").update({
        "refunded_cny": int(amount_refunded_cny),
        "status": "refunded" if full else "partially_refunded",
    }).eq("id", order["id"]).execute()
    print(f"↩️ 批量订单 {order['id']} 退款 ¥{amount_refunded_cny}：作废 {max(n, 0)} 个未兑换的码")
    return "ok"


def list_orders(buyer_id: str) -> list:
    orders = supabase_admin.table("lab_code_orders").select("*").eq("buyer_id", buyer_id) \
        .neq("status", "pending").order("created_at", desc=True).limit(50).execute().data or []
    for o in orders:
        codes = supabase_admin.table("lab_codes").select("code,status,expires_at,redeemed_email,redeemed_at") \
            .eq("order_id", o["id"]).order("code").limit(1000).execute().data or []
        for c in codes:
            c["redeemed_email"] = mask_email(c.get("redeemed_email"))
        o["codes"] = codes
        o["redeemed"] = sum(1 for c in codes if c["status"] == "redeemed")
        for k in ("stripe_session", "payment_intent", "buyer_id"):
            o.pop(k, None)
    return orders


# ---------------- 兑换 ----------------
def check_code(code: str) -> dict:
    c = normalize_code(code)
    if not c:
        return {"valid": False, "reason": "消费码格式不对，应为 NAL-XXXX-XXXX-XXXX。"}
    res = supabase_admin.table("lab_codes").select("code,tier,status,expires_at").eq("code", c).limit(1).execute()
    row = (res.data or [None])[0]
    if not row:
        return {"valid": False, "reason": "没有这个消费码，请核对后重新输入。"}
    if row["status"] == "redeemed":
        return {"valid": False, "reason": "这个消费码已经兑换过了。"}
    if row["status"] == "void":
        return {"valid": False, "reason": "这个消费码已作废（订单已退款）。"}
    if datetime.fromisoformat(str(row["expires_at"]).replace("Z", "+00:00")) <= _now():
        return {"valid": False, "reason": "这个消费码已过期（须在购买后 6 个月内兑换）。"}
    return {"valid": True, "code": c, "tier": row["tier"], "expires_at": row["expires_at"]}


def redeem(user, code: str) -> dict:
    """登录用户兑换消费码：先占用码（原子更新，只有 unused 且未过期才成功），再开通课程。"""
    info = check_code(code)
    if not info["valid"]:
        raise ValueError(info["reason"])
    user_res = UserService.get_user_by_id(user.id)
    app = (user_res.user.app_metadata or {}) if user_res and hasattr(user_res, "user") else {}
    if lab_active(app):
        raise ValueError("您的 AI 实验室课程仍在有效期内，到期后才能兑换新的消费码。消费码没有被使用。")
    now = _now()
    upd = supabase_admin.table("lab_codes").update({
        "status": "redeemed", "redeemed_by": user.id, "redeemed_email": user.email, "redeemed_at": _iso(now),
    }).eq("code", info["code"]).eq("status", "unused").gt("expires_at", _iso(now)).execute()
    if not upd.data:
        raise ValueError("这个消费码刚刚已被使用或已失效。")
    app["lab_expiry"] = _iso(add_months(now, LAB_MONTHS))
    app["lab_purchased_at"] = _iso(now)
    app["lab_tier"] = info["tier"]
    app["lab_code"] = info["code"]
    app["lab_payment_intent"] = None          # 消费码开通：退款走大客户订单，不在学员账号上处理
    for k in ("lab_first_opened_at", "lab_refunded_at", "lab_upgrade_payment_intent",
              "lab_upgraded_at", "lab_tuning_first_opened_at", "lab_upgrade_refunded_at"):
        app.pop(k, None)
    try:
        UserService._save_entitlements(user.id, app)
    except Exception:
        # 开通失败：把码还回去，避免白白作废
        supabase_admin.table("lab_codes").update({"status": "unused", "redeemed_by": None, "redeemed_email": None,
                                                  "redeemed_at": None}).eq("code", info["code"]).execute()
        raise
    print(f"🎟️ 用户 {user.id} 用消费码 {info['code']} 开通 AI 实验室（{info['tier']}），有效期至 {app['lab_expiry']}")
    return {"tier": info["tier"], "expires": app["lab_expiry"]}
