import os
from datetime import datetime, timedelta, timezone  # 确保导入了 timezone
from supabase import create_client
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
supabase_admin = create_client(
    SUPABASE_URL,
    SUPABASE_SERVICE_KEY if SUPABASE_SERVICE_KEY else os.getenv("SUPABASE_KEY")
)


LAB_MONTHS = 1   # AI 实验室课程有效期（月）


def add_months(dt, months: int):
    """日历月相加：1 月 31 日 + 1 个月 → 2 月最后一天。"""
    m = dt.month - 1 + months
    y, m = dt.year + m // 12, m % 12 + 1
    import calendar
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def lab_expiry(app: dict):
    """AI 实验室课程到期时间（datetime，UTC）；未开通或无法解析时返回 None。"""
    v = (app or {}).get("lab_expiry")
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def lab_active(app: dict) -> bool:
    exp = lab_expiry(app)
    return bool(exp and datetime.now(timezone.utc) < exp)


# AI 实验室两档（2026-12-10 主编确认）：basic = 前两门（文字、绘本插画）¥50；full = 三门（加小模型调教）¥100。
# 有效期内的 basic 可补差价 ¥50 升级为 full，到期时间不变。旧订单没有 lab_tier，按 basic 处理。
LAB_FULL_ONLY = {"tuning"}     # 只对三门套餐开放的实验室 / 教材


def lab_tier(app: dict) -> str:
    return "full" if (app or {}).get("lab_tier") == "full" else "basic"


def lab_can_use(app: dict, name: str) -> bool:
    """课程在有效期内，且所买档位包含这个实验室（或教材）。"""
    return lab_active(app) and (name not in LAB_FULL_ONLY or lab_tier(app) == "full")


class UserService:
    # ==========================================================
    # 🔒 权益权威来源 = app_metadata（仅 service_role 可写，用户改不了）：
    #    role / flash_left / pro_credits / expiry_date / paid_contest_id /
    #    booster_contest_id / pro_daily_used / last_active_date /
    #    pro_eval_count（Pro 本期已用评审次数）/ pro_activated_at / pro_payment_intents / pro_refunded_at。
    #    user_metadata 只放用户自有资料（real_name/phone/gender/agreed_contests），本服务不碰。
    # ==========================================================
    @staticmethod
    def _save_entitlements(user_id: str, app_meta: dict):
        """把整份权益字典写回 app_metadata。"""
        supabase_admin.auth.admin.update_user_by_id(
            user_id, {"app_metadata": app_meta}
        )

    @staticmethod
    def _get_current_contest_id():
        """实时去 site_settings 动态单例表获取当前举办的赛事 ID"""
        try:
            res = supabase_admin.from_("site_settings").select("current_contest_id").single().execute()
            if res.data:
                return res.data.get("current_contest_id", "default_v1")
        except Exception as e:
            print(f"⚠️ 警告：从配置表抓取 current_contest_id 失败: {e}，启用保底默认 ID")
        return "default_v1"

    @staticmethod
    def get_user_by_id(user_id: str):
        """获取用户核心方法：注入动态过期自愈清洗（权益均在 app_metadata）"""
        try:
            res = supabase_admin.auth.admin.get_user_by_id(user_id)
            if not res or not hasattr(res, 'user'):
                return res

            user = res.user
            app = user.app_metadata or {}

            # 🚨 自然过期静默清洗自愈防线
            if app.get("role") == "pro" and app.get("expiry_date"):
                try:
                    expiry_dt = datetime.fromisoformat(app.get("expiry_date"))
                    if datetime.now(timezone.utc) > expiry_dt:
                        print(f"⚠️ 发现过期 Pro 用户 {user_id}（到期: {app.get('expiry_date')}），强制静默降级...")
                        app["role"] = "free"
                        app["expiry_date"] = None
                        app["flash_left"] = 3
                        app["pro_credits"] = 0
                        app.pop("is_paid", None)
                        app.pop("has_bought_booster", None)
                        UserService._save_entitlements(user_id, app)
                except Exception as ex:
                    print(f"🚨 自动化过期拦截校验失败: {ex}")

            return res
        except Exception as e:
            print(f"❌ 获取用户失败: {e}")
            return None

    @classmethod
    def update_user_metadata(cls, user_id: str, new_meta: dict):
        """
        兼容旧调用：把传入的权益字典合并写入 app_metadata（历史上它写的就是权益）。
        role 等字段不再落 user_metadata。
        """
        try:
            res = supabase_admin.auth.admin.get_user_by_id(user_id)
            existing = (res.user.app_metadata or {}) if res and hasattr(res, 'user') else {}
        except Exception:
            existing = {}
        merged = {**existing, **(new_meta or {})}
        merged.pop("is_paid", None)
        cls._save_entitlements(user_id, merged)

    @staticmethod
    def upgrade_user_to_pro(user_id: str, plan: str = "contestant", payment_intent: str = None):
        """支付回调后的发货车间（权益全部读写 app_metadata）。
        payment_intent：Stripe 付款 ID，Pro 订单用于退款时识别是哪一笔付款。"""
        try:
            user_res = UserService.get_user_by_id(user_id)
            if not user_res:
                return
            app = user_res.user.app_metadata or {}
            current_id = UserService._get_current_contest_id()

            # 📦 逻辑 1：资源加油包 (addon) —— 只加额度
            if plan == "addon":
                app["booster_contest_id"] = current_id
                app.pop("has_bought_booster", None)
                current_flash = int(app.get("flash_left") if app.get("flash_left") is not None else 0)
                current_pro = int(app.get("pro_credits") if app.get("pro_credits") is not None else 0)
                app["flash_left"] = current_flash + 3
                app["pro_credits"] = current_pro + 2
                print(f"📦 用户 {user_id} 获得加油包：+3 Flash, +2 Pro。绑定赛事: {current_id}")

            # 🏆 逻辑 2：大奖赛门票/参赛费 (contestant)
            elif plan == "contestant":
                app["role"] = "contestant"
                app["paid_contest_id"] = current_id
                app.pop("is_paid", None)
                if app.get("booster_contest_id") != current_id:
                    current_flash = int(app.get("flash_left") if app.get("flash_left") is not None else 0)
                    current_pro = int(app.get("pro_credits") if app.get("pro_credits") is not None else 0)
                    app["flash_left"] = current_flash + 3
                    app["pro_credits"] = current_pro + 2
                    print(f"🏆 用户 {user_id} 报名【{current_id}】，发放初始资源：+3 Flash, +2 Pro。")
                else:
                    print(f"🏆 用户 {user_id} 报名【{current_id}】，本赛季已购包，不重复白送。")

            # 🧪 逻辑 2.5：AI 实验室课程 —— 有效期 1 个月，不含在 Pro 内，到期后才能再买
            #    lab = 前两门 ¥50；lab_full = 三门 ¥100；lab_upgrade = 有效期内前两门补差价 ¥50 升级为三门，到期时间不变
            elif plan in ("lab", "lab_full"):
                now_utc = datetime.now(timezone.utc)
                app["lab_expiry"] = add_months(now_utc, LAB_MONTHS).strftime('%Y-%m-%dT%H:%M:%SZ')
                app["lab_purchased_at"] = now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
                app["lab_payment_intent"] = payment_intent
                app["lab_tier"] = "full" if plan == "lab_full" else "basic"
                for k in ("lab_first_opened_at", "lab_refunded_at", "lab_upgrade_payment_intent",
                          "lab_upgraded_at", "lab_tuning_first_opened_at", "lab_upgrade_refunded_at"):
                    app.pop(k, None)     # 新的一期：重新记录首次打开（退款"未使用"的依据）
                print(f"🧪 用户 {user_id} 开通 AI 实验室课程（{app['lab_tier']}），有效期至 {app['lab_expiry']}")

            elif plan == "lab_upgrade":
                now_utc = datetime.now(timezone.utc)
                if not lab_active(app):
                    print(f"⚠️ 用户 {user_id} 付了实验室升级款，但课程已不在有效期内，未升级，请人工退款（payment_intent={payment_intent}）")
                else:
                    app["lab_tier"] = "full"
                    app["lab_upgrade_payment_intent"] = payment_intent
                    app["lab_upgraded_at"] = now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
                    app.pop("lab_tuning_first_opened_at", None)
                    app.pop("lab_upgrade_refunded_at", None)
                    print(f"🧪 用户 {user_id} 升级为 AI 实验室三门课，有效期仍至 {app.get('lab_expiry')}")

            # ✨ 逻辑 3：年费专业版 (pro)
            elif plan == "pro":
                # 开通前是否已是有效 Pro（重复扣款 / 提前续费时为 True）
                now_utc = datetime.now(timezone.utc)
                was_active = False
                if app.get("role") == "pro" and app.get("expiry_date"):
                    try:
                        was_active = datetime.fromisoformat(
                            str(app["expiry_date"]).replace("Z", "+00:00")) > now_utc
                    except Exception:
                        was_active = False

                # 📊 使用计数与退款追踪：新开通从 0 计数；仍在有效期内的追加付款只登记付款 ID。
                #    付款 ID 去重：Stripe webhook 可能重复投递同一事件。
                intents = list(app.get("pro_payment_intents") or []) if was_active else []
                if payment_intent and payment_intent not in intents:
                    intents.append(payment_intent)
                app["pro_payment_intents"] = intents
                if not was_active:
                    app["pro_eval_count"] = 0
                    app["pro_activated_at"] = now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
                app.pop("pro_refunded_at", None)

                app["role"] = "pro"
                app.pop("is_paid", None)
                app.pop("has_bought_booster", None)
                expiry_date = datetime.now(timezone.utc) + timedelta(days=365)
                app["expiry_date"] = expiry_date.strftime('%Y-%m-%dT%H:%M:%SZ')
                app["flash_left"] = 9999
                app["pro_credits"] = 9999
                app["pro_daily_used"] = 0
                app["last_active_date"] = datetime.now().date().isoformat()
                print(f"✨ 用户 {user_id} 升级年费专业版，有效期至 {app['expiry_date']}")

            UserService._save_entitlements(user_id, app)
        except Exception as e:
            print(f"❌ 发货车间数据库写入失败: {e}")
            raise e

    @staticmethod
    def revoke_pro_for_refund(user_id: str, payment_intent: str = None) -> str:
        """Pro 订单全额退款后撤销会员权益（由 Stripe charge.refunded webhook 调用）。
        - 退的是当前会员期的付款，且名下没有其它未退款的 Pro 付款 → 撤销
        - 重复扣款只退其中一笔（名下仍有其它有效付款）→ 保留 Pro
        - 退的是不属于当前会员期的旧付款 → 不动
        返回处理结果，供日志记录。"""
        user_res = UserService.get_user_by_id(user_id)
        if not user_res or not hasattr(user_res, "user"):
            return "user_not_found"
        app = user_res.user.app_metadata or {}
        intents = list(app.get("pro_payment_intents") or [])

        if payment_intent and payment_intent in intents:
            intents.remove(payment_intent)
            app["pro_payment_intents"] = intents
            if intents:
                UserService._save_entitlements(user_id, app)
                return "kept_other_payment"
        elif intents:
            return "not_current_membership"
        # 走到这里：退的就是当前会员期的付款，或旧数据没有登记付款 ID

        if app.get("role") != "pro":
            UserService._save_entitlements(user_id, app)
            return "not_pro"

        # 退款后按新注册用户处理：免费评审 3 次、高级评审 0 次（与新用户缺省、会员到期降级一致）
        # 若此前单独付过参赛报名（不退款项目），保留参赛选手身份；否则为免费用户
        app["role"] = "contestant" if app.get("paid_contest_id") else "free"
        app["expiry_date"] = None
        app["flash_left"] = 3
        app["pro_credits"] = 0
        app["pro_daily_used"] = 0
        app.pop("is_paid", None)
        app.pop("has_bought_booster", None)
        app["pro_payment_intents"] = []
        app["pro_refunded_at"] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        UserService._save_entitlements(user_id, app)
        print(f"↩️ 用户 {user_id} Pro 已因退款撤销，身份恢复为 {app['role']}")
        return "revoked"

    @staticmethod
    def revoke_lab_for_refund(user_id: str, payment_intent: str = None) -> str:
        """AI 实验室课程全额退款后收回课程（由 Stripe charge.refunded webhook 调用）。
        只收回与退款付款对应的那一期；旧付款或对不上的不动。"""
        user_res = UserService.get_user_by_id(user_id)
        if not user_res or not hasattr(user_res, "user"):
            return "user_not_found"
        app = user_res.user.app_metadata or {}
        if payment_intent and app.get("lab_payment_intent") and app.get("lab_payment_intent") != payment_intent:
            return "not_current_period"
        if not app.get("lab_expiry"):
            return "not_active"
        app["lab_expiry"] = None
        app["lab_refunded_at"] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        UserService._save_entitlements(user_id, app)
        print(f"↩️ 用户 {user_id} AI 实验室课程已因退款收回")
        return "revoked"

    @staticmethod
    def revoke_lab_upgrade_for_refund(user_id: str, payment_intent: str = None) -> str:
        """实验室升级款（¥50 补差价）全额退款后，退回前两门：只收回调教实验室，有效期不变。"""
        user_res = UserService.get_user_by_id(user_id)
        if not user_res or not hasattr(user_res, "user"):
            return "user_not_found"
        app = user_res.user.app_metadata or {}
        if payment_intent and app.get("lab_upgrade_payment_intent") != payment_intent:
            return "not_current_upgrade"
        if app.get("lab_tier") != "full":
            return "not_upgraded"
        app["lab_tier"] = "basic"
        app["lab_upgrade_refunded_at"] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        UserService._save_entitlements(user_id, app)
        print(f"↩️ 用户 {user_id} AI 实验室升级已因退款收回，恢复为前两门")
        return "revoked"

    @staticmethod
    def apply_free_contestant(user_id: str):
        """免费报名参赛（权益全部读写 app_metadata）"""
        try:
            user_res = UserService.get_user_by_id(user_id)
            if not user_res:
                return False, "用户不存在"
            app = user_res.user.app_metadata or {}
            current_id = UserService._get_current_contest_id()

            is_current_contestant = (app.get("role") == "contestant" and app.get("paid_contest_id") == current_id)
            is_pro = (app.get("role") == "pro")
            if is_pro or is_current_contestant:
                return True, "您已具备相应资格"

            app["role"] = "contestant"
            app["paid_contest_id"] = current_id
            app.pop("is_paid", None)

            if app.get("booster_contest_id") == current_id:
                print(f"⚠️ 用户 {user_id} 免费报名成功（本赛季已购包，不送资源）。")
            else:
                current_flash = int(app.get("flash_left") if app.get("flash_left") is not None else 0)
                current_pro = int(app.get("pro_credits") if app.get("pro_credits") is not None else 0)
                app["flash_left"] = current_flash + 3
                app["pro_credits"] = current_pro + 2
                print(f"🏆 用户 {user_id} 免费报名成功，获得资格及资源：+3 Flash, +2 Pro。")

            UserService._save_entitlements(user_id, app)
            return True, "报名成功"
        except Exception as e:
            print(f"❌ 免费报名车间执行崩溃: {e}")
            raise e
