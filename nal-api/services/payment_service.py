import stripe
from core.config import settings

stripe.api_key = settings.STRIPE_SECRET_KEY_EFFECTIVE

class PaymentService:
    @staticmethod
    def create_bulk_lab_checkout(buyer_id: str, buyer_email: str, order: dict):
        """AI 实验室大客户批量购买：一次付清 quantity 份，付款后生成消费码（见 services/lab_codes.py）。"""
        tier_name = '三门' if order['tier'] == 'full' else '前两门'
        meta = {"user_id": buyer_id, "email": buyer_email, "plan": "lab_bulk", "order_id": order["id"]}
        extra = {}
        if buyer_email and "@" in buyer_email:
            extra["customer_email"] = buyer_email.strip()
        try:
            session = stripe.checkout.Session.create(
                **extra,
                payment_method_options={"wechat_pay": {"client": "web"}},
                line_items=[{
                    'price_data': {
                        'currency': 'cny',
                        'product_data': {'name': f'NAL AI 实验室课程 · {tier_name} · 消费码（每码 1 人 1 个月）'},
                        'unit_amount': int(order['unit_cny']) * 100,
                    },
                    'quantity': int(order['quantity']),
                }],
                mode='payment',
                success_url=f"{settings.FRONTEND_URL}/lab/bulk?paid={order['id']}",
                cancel_url=f"{settings.FRONTEND_URL}/lab/bulk",
                metadata=dict(meta),
                payment_intent_data={"metadata": dict(meta)},
            )
            return session
        except Exception as e:
            print(f"Stripe API Error: {type(e).__name__}: {e}")
            raise Exception(f"Stripe 会话创建失败: {str(e)}")

    @staticmethod
    def create_checkout_session(user_id: str, user_email: str, plan: str = 'contestant', contest_id: str = None):
        try:
            # 参赛报名：把购买时的当前赛事 ID 写进订单，webhook 据此发放"本届"参赛资格
            meta = {"user_id": user_id, "email": user_email, "plan": plan}
            if contest_id:
                meta["contest_id"] = contest_id

            # 1. 动态配置商品信息 (10元 / 20元 / 500元)
            if plan == 'pro':
                product_name = 'NAL 专业会员 (1年期)'
                amount = 50000  # 500.00 CNY
            elif plan == 'lab':
                product_name = 'NAL AI 实验室课程 · 前两门（1 个月）'
                amount = 5000   # 50.00 CNY
            elif plan == 'lab_full':
                product_name = 'NAL AI 实验室课程 · 三门（1 个月）'
                amount = 10000  # 100.00 CNY
            elif plan == 'lab_upgrade':
                product_name = 'NAL AI 实验室课程 · 升级为三门（补差价，有效期不变）'
                amount = 5000   # 50.00 CNY
            elif plan == 'contestant':
                product_name = 'NAL“童心”征文大赛 报名资格'
                amount = 2000   # 20.00 CNY
            else:
                product_name = 'NAL 资源加油包'
                amount = 2000   # 20.00 CNY

            # 2. 创建 Stripe 支付会话
            #    ⚠️ 新版 Stripe 不再支持 payment_method_types：支付方式改由 Dashboard
            #       (Settings → Payment methods) 的「动态支付方式」统一管理。此处不再传该参数，
            #       要启用 微信/支付宝/卡 等请到 Dashboard 开启。
            #    payment_method_options 仍可保留（微信支付 web 客户端声明，启用微信时必需）。
            #    customer_email：带入登录账号的邮箱，支付页直接显示、无需用户再输入（收据也发到这个邮箱）
            extra = {}
            if user_email and "@" in user_email:
                extra["customer_email"] = user_email.strip()
            session = stripe.checkout.Session.create(
                **extra,
                payment_method_options={
                    "wechat_pay": {
                        "client": "web"
                    }
                },

                line_items=[{
                    'price_data': {
                        'currency': 'cny', 
                        'product_data': {
                            'name': product_name,
                        },
                        'unit_amount': amount,
                    },
                    'quantity': 1,
                }],
                mode='payment',
                # AI 实验室课程付款后回到实验室页，其余回工作台
                success_url=(f"{settings.FRONTEND_URL}/lab?paid={'upgrade' if plan == 'lab_upgrade' else '1'}" if plan.startswith('lab')
                             else f"{settings.FRONTEND_URL}/dashboard?session_id={{CHECKOUT_SESSION_ID}}"),
                cancel_url=f"{settings.FRONTEND_URL}/{'lab' if plan.startswith('lab') else 'dashboard'}",
                metadata=dict(meta),   # 套餐标记（及参赛报名的赛事 ID）传给 Webhook
                # 同一份标记也写到付款（PaymentIntent / Charge）上，退款 webhook 才能知道是谁的哪种订单
                payment_intent_data={
                    "metadata": dict(meta)
                }
            )
            return session.url
        except Exception as e:
            print(f"Stripe API Error: {type(e).__name__}: {e}")   # 输出时全局打码
            raise Exception(f"Stripe 会话创建失败: {str(e)}")
