"""制作端的例行事务（2026-12-30）：按版权声明清理文件。由 daemon.py 每小时调用一次，也可单独跑：
  python3 platform/housekeep.py            清理
  python3 platform/housekeep.py --dry-run  只列出会删什么，不删除
（不发邮件：待审核、已完成、待补差价、快到期的提醒，由网站在用户登录后显示，见 nal-web/src/AnimNotices.jsx。）
清理（记在 anim_orders.purged；版权声明第七条）：
  成片完成 30 天后：删服务器工作目录（中间文件、书页副本）和私有桶里的审核数据；
  到期（完成后 6 个月）：删私有桶里这一单的全部文件（书页、成片、样片），订单改为已过期；
  下单后 30 天仍未付款：删上传的书页，订单改为已取消。
"""
import datetime, os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db, store

WORK = os.environ.get("ANIM_WORK_ROOT", "/work")       # 与 daemon.py 相同
KEEP_DAYS = 182
TMP_DAYS = 30            # 中间文件：交付后 30 日内删除
UNPAID_DAYS = 30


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
    """工作目录所在磁盘剩余不足 15% 时在日志里提醒（服务器只有 40 GB）。"""
    try:
        du = shutil.disk_usage(WORK); free = du.free / du.total
        if free < 0.15: log(f"⚠️ 磁盘剩余 {du.free / 2**30:.1f} GB（{free:.0%}），请清理 /srv/anim/work 下已交付的订单目录")
        return free
    except Exception as e: log("磁盘检查失败：", e)
    return None


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    purge_all(dry); disk_check()
