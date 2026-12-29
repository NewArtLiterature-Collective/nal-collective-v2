# nal-api/main.py
# 🔒 最先安装输出打码：之后任何 print / traceback 里出现的密钥都会被隐藏
from core.redact import install_output_redaction, install_log_redaction, redact, redact_obj
install_output_redaction()

import stripe
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from core.config import settings
from routes import admin

# 导入你的路由模块
from routes.evaluation import router as evaluation_router
from routes import payment
from routes import gallery  # 🆕 展厅签名接口（私有桶下展厅取图）
from routes import contest  # 🆕 参赛投稿接口（经后端校验 + 平台级拦截）
from routes import account  # 🆕 用户自助注销账号
from routes import media  # 🆕 文件上传 / 签名（Cloudflare R2）
from routes import lab  # 🧪 AI 实验室课程（付费开通、受保护的程序与教材）
from routes import animation  # 🎬 绘本转动画服务（下单、审核、补差价、播放；生成在 anim-worker）

app = FastAPI(title="NAL API")
install_log_redaction()


# 🔒 返回给浏览器的错误提示统一打码；未捕获的异常只回通用提示，细节（已打码）只进日志
from fastapi import Request, HTTPException as _HTTPException
from fastapi.responses import JSONResponse as _JSONResponse
from starlette.exceptions import HTTPException as _StarletteHTTPException


@app.exception_handler(_StarletteHTTPException)
async def _redacted_http_exception(request: Request, exc: _StarletteHTTPException):
    return _JSONResponse(status_code=exc.status_code, content={"detail": redact_obj(exc.detail)},
                         headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def _redacted_unhandled(request: Request, exc: Exception):
    print(f"🚨 未捕获的异常 {request.method} {request.url.path}: {redact(repr(exc))}")
    return _JSONResponse(status_code=500, content={"detail": "服务器内部错误，请稍后重试。"})

# --- 1. 配置 CORS (允许前端访问) ---
# 注意：allow_origins=["*"] 时 allow_credentials 必须为 False
# 前端用 Authorization header 传 token，不依赖 cookie，所以没有影响
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin.router)

# --- 2. 初始化 Stripe ---
stripe.api_key = settings.STRIPE_SECRET_KEY_EFFECTIVE
print(f"💳 Stripe 模式: {'LIVE（真实收款）' if settings.STRIPE_USE_LIVE else 'TEST（沙盒）'}")

# --- 3. 注册路由 (核心修改点：统一在这里加前缀) ---
app.include_router(evaluation_router, prefix="/api/v1/evaluate", tags=["Evaluation"])
app.include_router(payment.router, prefix="/api/v1/payment", tags=["Payment"])
app.include_router(gallery.router, prefix="/api/v1", tags=["Exhibition"])  # 🆕 → /api/v1/gallery/images
app.include_router(contest.router, prefix="/api/v1/contest", tags=["Contest"])  # 🆕 → /api/v1/contest/submit
app.include_router(account.router, prefix="/api/v1/account", tags=["Account"])  # 🆕 → /api/v1/account/delete
app.include_router(media.router, prefix="/api/v1/media", tags=["Media"])  # 🆕 → /api/v1/media/*
app.include_router(lab.router, prefix="/api/v1/lab", tags=["Lab"])  # 🧪 → /api/v1/lab/*
app.include_router(animation.router, prefix="/api/v1/anim", tags=["Animation"])  # 🎬 → /api/v1/anim/*

# --- 4. 基础健康检查 ---
@app.get("/")
async def health_check():
    return {"status": "ok", "message": "NAL API Server is running smoothly"}

# 🚨 注意：这里不再有任何具体的 @app.post("/api/v1/payment/...") 代码

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
