"""邮件通知（2026-12-30）：给用户发审核、完成、补差价、到期提醒；给管理员发出错和需抽查。

发信方式按环境变量自动选（都没配就只记日志、不发，流程照常）：
  RESEND_API_KEY                         Resend（https://resend.com）
  SMTP_HOST、SMTP_PORT、SMTP_USER、SMTP_PASSWORD  任意 SMTP（如阿里云邮件推送、企业邮箱）
共用：
  MAIL_FROM     发件人，如  nal-ai.org <notice@nal-ai.org>（域名要先在发信服务里验证）
  SITE_URL      订单页所在站点，如 https://www.nal-ai.org（v2 测试站填 https://v2.nal-ai.org）
  ADMIN_EMAIL   管理员收件地址，多个用逗号隔开
"""
import datetime, html, json, os, smtplib, ssl, urllib.error, urllib.request
from email.message import EmailMessage


def _env(n, d=""): return (os.environ.get(n) or d).strip().strip("'\"")


def site(): return _env("SITE_URL", "https://www.nal-ai.org").rstrip("/")
def order_url(o): return f"{site()}/animation?order={o['id']}"


def fmt_time(iso):
    """截止时间同时写北京时间和多伦多时间（用户多在这两地）。"""
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return iso or ""
    bj = t.astimezone(datetime.timezone(datetime.timedelta(hours=8)))
    try:
        from zoneinfo import ZoneInfo
        to = t.astimezone(ZoneInfo("America/Toronto")); to_s = to.strftime("%m-%d %H:%M") + " 多伦多"
    except Exception:
        to_s = t.strftime("%m-%d %H:%M") + " UTC"
    return f"{bj.strftime('%Y-%m-%d %H:%M')} 北京时间（{to_s}）"


def configured(): return bool(_env("RESEND_API_KEY") or _env("SMTP_HOST"))


def send(to, subject, body_lines, button=None):
    """body_lines：段落列表（纯文本，自动转义）；button：(文字, 链接)。返回是否发出。"""
    to = [x.strip() for x in (to if isinstance(to, list) else str(to or "").split(",")) if x and x.strip()]
    if not to: return False
    paras = "".join(f"<p style='margin:0 0 14px;line-height:1.7'>{html.escape(x)}</p>" for x in body_lines)
    btn = (f"<p style='margin:22px 0'><a href='{html.escape(button[1])}' style='background:#2c4a7a;color:#fff;"
           f"padding:10px 20px;border-radius:6px;text-decoration:none'>{html.escape(button[0])}</a></p>") if button else ""
    doc = (f"<div style='font-family:-apple-system,\"PingFang SC\",\"Microsoft YaHei\",sans-serif;color:#1f2933;"
           f"max-width:560px;font-size:15px'>{paras}{btn}<p style='color:#7b8794;font-size:12px;margin-top:28px'>"
           f"这封邮件由 nal-ai.org 绘本动画服务自动发出，请勿直接回复。如有问题请写信至 info@nal-ai.org。</p></div>")
    text = "\n\n".join(body_lines) + (f"\n\n{button[0]}：{button[1]}" if button else "")
    sender = _env("MAIL_FROM", "nal-ai.org <notice@nal-ai.org>")
    if not configured():
        print(f"[邮件未配置，未发] {to} {subject}", flush=True); return False
    try:
        if _env("RESEND_API_KEY"):
            req = urllib.request.Request("https://api.resend.com/emails", method="POST",
                                         data=json.dumps({"from": sender, "to": to, "subject": subject, "html": doc, "text": text}).encode(),
                                         headers={"Authorization": "Bearer " + _env("RESEND_API_KEY"), "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r: r.read()
        else:
            msg = EmailMessage(); msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(to), subject
            msg.set_content(text); msg.add_alternative(doc, subtype="html")
            port = int(_env("SMTP_PORT", "465"))
            if port == 465:
                with smtplib.SMTP_SSL(_env("SMTP_HOST"), port, context=ssl.create_default_context(), timeout=30) as s:
                    s.login(_env("SMTP_USER"), _env("SMTP_PASSWORD")); s.send_message(msg)
            else:
                with smtplib.SMTP(_env("SMTP_HOST"), port, timeout=30) as s:
                    s.starttls(context=ssl.create_default_context()); s.login(_env("SMTP_USER"), _env("SMTP_PASSWORD")); s.send_message(msg)
        print(f"[邮件已发] {to} {subject}", flush=True); return True
    except urllib.error.HTTPError as e:
        print(f"[邮件发送失败] {to} {subject}: HTTP {e.code} {e.read()[:200]!r}", flush=True)
    except Exception as e:
        print(f"[邮件发送失败] {to} {subject}: {e}", flush=True)
    return False


# ------------------------------------------------------------------ 各种通知的文字
def to_user(o, kind):
    """kind：review / review_remind / delivered / balance / expiry_warn。返回 (主题, 段落, 按钮)。"""
    t = f"《{o['title']}》"; url = order_url(o)
    if kind == "review":
        final = (o.get("review_round") or 0) >= 1
        return (f"请审核{t}的镜头和旁白" if not final else f"{t}已按您的意见修改，请确认",
                [f"您好，{t}的改图和旁白已经做好。" if not final else f"您好，{t}已按您的修改意见重做。",
                 "生成视频前，请逐个镜头看一下画面、动作说明和旁白。" + ("可以提交一轮修改意见。" if not final else "这一轮只能确认。"),
                 f"请在 {fmt_time(o.get('confirm_deadline'))} 前确认；到时未确认，系统会按现有内容继续制作，之后不能再修改。"],
                ("打开审核页", url))
    if kind == "review_remind":
        return (f"提醒：{t}的审核还剩不到 4 小时",
                [f"您好，{t}的审核页还没有确认。", f"截止时间：{fmt_time(o.get('confirm_deadline'))}。到时未确认，系统会按现有内容继续制作，之后不能再修改。"],
                ("打开审核页", url))
    if kind == "delivered":
        return (f"{t}动画已完成",
                [f"您好，{t}的动画已经做好，可以在订单页观看和下载。",
                 f"成片保存到 {fmt_time(o.get('expires_at'))}，到期后删除，请及时下载备份。"],
                ("观看和下载", url))
    if kind == "balance":
        due = int(o.get("actual_cny") or 0) - int(o.get("paid_cny") or 0)
        return (f"{t}动画已完成，补差价后取正片",
                [f"您好，{t}的动画已经做好，实际价格 ¥{o.get('actual_cny')}，已付 ¥{o.get('paid_cny')}，还需补 ¥{due}。",
                 "现在可以在订单页先看带水印的样片；补齐差价后即可观看、下载无水印正片。"],
                ("看样片、补差价", url))
    if kind == "expiry_warn":
        return (f"{t}动画将于 14 天后删除",
                [f"您好，{t}的成片保存到 {fmt_time(o.get('expires_at'))}，到期后将删除，届时无法恢复。",
                 "如需保留，请在此之前下载备份。"],
                ("下载成片", url))
    raise ValueError(kind)


def to_admin(o, kind, detail=""):
    t = f"《{o['title']}》（{o['order_no']}）"
    admin_url = f"{site()}/admin/animation"
    if kind == "failed":
        return (f"[绘本动画] 制作暂停：{t}", [f"订单 {t} 制作出错，已暂停，等管理员处理。", f"原因：{detail or o.get('error') or '见 run.log'}",
                                         f"服务器上看日志：sudo tail -60 /srv/anim/work/{o['order_no']}/run.log"], ("打开管理台", admin_url))
    if kind == "warn":
        return (f"[绘本动画] 需抽查：{t}", [f"订单 {t} 已交付，但以下镜头各版都被质检否决，暂用问题最轻的一版：", detail], ("打开管理台", admin_url))
    raise ValueError(kind)
