"""制作端的例行事务（2026-12-30）：发通知邮件、按版权声明清理文件。由 daemon.py 定时调用，也可单独跑：
  python3 platform/housekeep.py            发通知 + 清理
  python3 platform/housekeep.py --dry-run  只列出会做什么，不发信、不删除

通知（每种每单只发一次，记在 anim_orders.notified）：
  待审核（每轮一次）、审核截止前 4 小时提醒、已完成、待补差价、到期前 14 天提醒；
  管理员：制作暂停（同一错误只发一次，重新排队后再出错会再发）、交付后需抽查。
清理（记在 anim_orders.purged；版权声明第七条）：
  成片完成 30 天后：删服务器工作目录（中间文件、书页副本）和私有桶里的审核数据；
  到期（完成后 6 个月）：删私有桶里这一单的全部文件（书页、成片、样片），订单改为已过期；
  下单后 30 天仍未付款：删上传的书页，订单改为已取消。
"""
import datetime, hashlib, os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db, notify, store

WORK = os.environ.get("ANIM_WORK_ROOT", "/work")       # 与 daemon.py 相同
KEEP_DAYS = 182
TMP_DAYS = 30            # 中间文件：交付后 30 日内删除
UNPAID_DAYS = 30
REMIND_HOURS = 4
WARN_DAYS = 14


def now(): return datetime.datetime.now(datetime.timezone.utc)
def iso(t): return t.strftime("%Y-%m-%dT%H:%M:%SZ")
def parse(s):
    try: return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception: return None
def log(*a): print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 例行：", *a, flush=True)


def mark(o, field, key, dry):
    d = dict(o.get(field) or {}); d[key] = iso(now())
    if not dry: db.update_order(o["id"], **{field: d})
    o[field] = d


def notify_all(dry=False):
    admins = os.environ.get("ADMIN_EMAIL", "")
    for o in db.orders_where(status="in.(awaiting_confirm,delivered,awaiting_balance,failed)"):
        sent = o.get("notified") or {}
        st = o["status"]; rnd = o.get("review_round") or 0
        todo = []
        if st == "awaiting_confirm":
            if f"review_r{rnd}" not in sent: todo.append(("user", "review", f"review_r{rnd}"))
            dl = parse(o.get("confirm_deadline"))
            if dl and dl - now() < datetime.timedelta(hours=REMIND_HOURS) and dl > now() and f"review_r{rnd}_remind" not in sent \
                    and f"review_r{rnd}" in sent:
                todo.append(("user", "review_remind", f"review_r{rnd}_remind"))
        elif st == "delivered":
            if "delivered" not in sent: todo.append(("user", "delivered", "delivered"))
            ex = parse(o.get("expires_at"))
            if ex and now() < ex < now() + datetime.timedelta(days=WARN_DAYS) and "expiry_warn" not in sent:
                todo.append(("user", "expiry_warn", "expiry_warn"))
            if (o.get("progress") or {}).get("warnings") and "admin_warn" not in sent and admins:
                todo.append(("admin", "warn", "admin_warn"))
        elif st == "awaiting_balance":
            if "balance" not in sent: todo.append(("user", "balance", "balance"))
            if (o.get("progress") or {}).get("warnings") and "admin_warn" not in sent and admins:
                todo.append(("admin", "warn", "admin_warn"))
        elif st == "failed" and admins:
            key = "admin_failed:" + hashlib.md5((o.get("error") or "").encode()).hexdigest()[:8]   # 同一错误只发一次
            if key not in sent: todo.append(("admin", "failed", key))
        for who, kind, key in todo:
            if who == "user":
                subj, body, btn = notify.to_user(o, kind); to = o.get("user_email")
            else:
                subj, body, btn = notify.to_admin(o, kind, "\n".join((o.get("progress") or {}).get("warnings") or []))
                to = admins
            log(("（演练）" if dry else "") + f"通知 {o['order_no']} {kind} → {to}")
            if dry: continue
            if notify.send(to, subj, body, btn) or not notify.configured():
                mark(o, "notified", key, dry)      # 没配发信服务时也记下，免得配好后把旧通知一股脑补发


def purge_all(dry=False):
    t = now()
    # 1. 完成 30 天后：服务器工作目录 + 私有桶审核数据
    for o in db.orders_where(status="in.(delivered,awaiting_balance,expired)", expires_at="not.is.null"):
        ex = parse(o["expires_at"]); pg = o.get("purged") or {}
        if not ex or "work" in pg: continue
        if t < ex - datetime.timedelta(days=KEEP_DAYS - TMP_DAYS): continue
        wd = os.path.join(WORK, o["order_no"])
        log(("（演练）" if dry else "") + f"清中间文件 {o['order_no']}：{wd}、anim/{o['order_no']}/review/")
        if not dry:
            if os.path.isdir(wd) and os.path.realpath(wd).startswith(os.path.realpath(WORK) + os.sep): shutil.rmtree(wd, ignore_errors=True)
            store.delete_prefix(f"anim/{o['order_no']}/review/")
        mark(o, "purged", "work", dry)
    # 2. 到期：私有桶全部删除，订单改为已过期
    for o in db.orders_where(status="in.(delivered,awaiting_balance)", expires_at=f"lt.{iso(t)}"):
        if "all" in (o.get("purged") or {}): continue
        log(("（演练）" if dry else "") + f"到期删除 {o['order_no']}：anim/{o['order_no']}/")
        if dry: continue
        store.delete_prefix(f"anim/{o['order_no']}/")
        wd = os.path.join(WORK, o["order_no"])
        if os.path.isdir(wd) and os.path.realpath(wd).startswith(os.path.realpath(WORK) + os.sep): shutil.rmtree(wd, ignore_errors=True)
        mark(o, "purged", "all", dry)
        db.update_order(o["id"], status="expired", outputs=None, review=None,
                        progress={"note": "已过期，文件已删除", "at": iso(t)})
    # 3. 下单 30 天仍未付款：删书页，订单取消
    for o in db.orders_where(status="eq.pending_payment", created_at=f"lt.{iso(t - datetime.timedelta(days=UNPAID_DAYS))}"):
        log(("（演练）" if dry else "") + f"未付款超过 {UNPAID_DAYS} 天，删除书页并取消 {o['order_no']}")
        if dry: continue
        store.delete_prefix(f"anim/{o['order_no']}/")
        mark(o, "purged", "all", dry)
        db.update_order(o["id"], status="cancelled", progress={"note": f"下单 {UNPAID_DAYS} 天未付款，已取消", "at": iso(t)})


def disk_check():
    """工作目录所在磁盘剩余不足 15% 时提醒管理员（服务器只有 40 GB）。"""
    try:
        du = shutil.disk_usage(WORK); free = du.free / du.total
        stamp = os.path.join(WORK, ".disk_warned")
        if free < 0.15 and not (os.path.exists(stamp) and datetime.datetime.now().timestamp() - os.path.getmtime(stamp) < 86400):
            open(stamp, "w").close()                      # 一天最多提醒一次
            log(f"磁盘剩余 {free:.0%}")
            admins = os.environ.get("ADMIN_EMAIL", "")
            if admins: notify.send(admins, "[绘本动画] 制作服务器磁盘快满了",
                                   [f"剩余 {du.free / 2**30:.1f} GB（{free:.0%}）。请清理 /srv/anim/work 下已交付的订单目录。"])
            return free
    except Exception as e: log("磁盘检查失败：", e)
    return None


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    notify_all(dry); purge_all(dry); disk_check()
