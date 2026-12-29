"""制作端守护进程（2026-12-28）：从 anim_jobs 领任务，一次做一本（合成占满 CPU，全局排队）。

任务种类
  prepare  付款后：下载书页 → 自动分镜 → run_book.sh（分镜复核、推荐引擎、改图、质检、旁白），停在用户审核
           → 导出审核数据到私有桶 → 订单改为"待用户确认"
  revise   用户提交了修改意见（只能一轮）：改项目文件 → 重做相关改图和旁白 → 再导出审核数据
  produce  用户确认（或 24 小时超时自动确认）：生成视频、合成、样片 → 上传正片和样片 → 结算
另外每轮检查：待确认超过时限的订单，自动建 produce 任务。

在服务器上由 docker compose 的 daemon 服务常驻运行（restart: unless-stopped）。
工作目录 /work/<订单号>/，与命令行 anim.ps1 共用同一套流水线和日志（run.log），管理员仍可用 anim.ps1 log/fix 处理。
"""
import datetime, json, os, re, shutil, socket, subprocess, sys, threading, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import db, store

WORK = os.environ.get("ANIM_WORK_ROOT", "/work")
WORKER = os.environ.get("WORKER_NAME") or socket.gethostname()
POLL = int(os.environ.get("POLL_SECONDS", "30"))
CONFIRM_HOURS = float(os.environ.get("CONFIRM_HOURS", "24"))
KEEP_DAYS = 182


def now_iso(dt=None): return (dt or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
def log(*a): print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


# ------------------------------------------------------------------ 跑流水线
def run(cmd, wd, book, engine, extra_env=None):
    """在订单工作目录里跑一条命令，输出追加进 run.log（anim.ps1 log 看得到）。返回退出码。"""
    env = dict(os.environ, ANIM_WORK=wd, ENGINE=engine, **(extra_env or {}))
    with open(os.path.join(wd, "run.log"), "a", encoding="utf-8") as f:
        f.write(f"\n[{time.strftime('%H:%M:%S')}] $ {' '.join(cmd)}\n"); f.flush()
        return subprocess.call(cmd, cwd=wd, env=env, stdout=f, stderr=subprocess.STDOUT)


def run_book(wd, book, engine, stages=()):
    return run(["bash", f"{APP}/pipeline/run_book.sh", book, *stages], wd, book, engine)


def cust(wd, book, *args):
    env = dict(os.environ, ANIM_WORK=wd)
    r = subprocess.run([sys.executable, f"{APP}/pipeline/cust_review.py", *args], cwd=wd, env=env,
                       capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


class Progress(threading.Thread):
    """每分钟读一次 run.log 的最后一个阶段，写进订单的 progress（订单页显示）。"""
    NAMES = {"sbreview": "分镜复核", "engine": "选择视频引擎", "crops": "裁图", "prep": "整理页面", "images": "改图",
             "qcimages": "检查改图", "audio": "旁白与配乐", "custreview": "生成审核页", "clips": "生成主镜头",
             "qcclips": "检查主镜头", "composite": "贴回原图文字", "picks": "选定版本", "bridges": "生成过渡镜头",
             "qcbridges": "检查过渡镜头", "bpicks": "选定过渡", "compose": "合成", "review": "整理", "preview": "压制样片"}

    def __init__(self, order_id, wd):
        super().__init__(daemon=True); self.order_id, self.wd, self.stop = order_id, wd, threading.Event(); self.last = None

    def run(self):
        while not self.stop.wait(60):
            try:
                txt = open(os.path.join(self.wd, "run.log"), encoding="utf-8", errors="replace").read()[-20000:]
                m = re.findall(r"== (\w+)（", txt)
                if m and m[-1] != self.last:
                    self.last = m[-1]
                    db.update_order(self.order_id, progress={"stage": m[-1], "note": self.NAMES.get(m[-1], m[-1]), "at": now_iso()})
            except Exception as e:
                log("进度更新失败：", e)


def set_progress(order_id, note, **extra):
    db.update_order(order_id, progress={"note": note, "at": now_iso()}, **extra)


# ------------------------------------------------------------------ 三种任务
def publish_review(o, wd, book):
    """导出审核数据并上传；订单改为待用户确认。"""
    st = json.load(open(os.path.join(wd, f"confirm_{book}.json"), encoding="utf-8"))
    rnd = st.get("round", 0)
    dst = os.path.join(wd, "final", f"review_r{rnd}")
    shutil.rmtree(dst, ignore_errors=True)
    code, out, err = cust(wd, book, "export_dir", book, dst)
    if code != 0: raise RuntimeError(f"导出审核数据失败：{err[-300:]}")
    prefix = f"anim/{book}/review/r{rnd}/"
    store.upload_dir(dst, prefix)
    data = json.load(open(os.path.join(dst, "review.json"), encoding="utf-8"))
    data["prefix"] = prefix
    deadline = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=CONFIRM_HOURS)
    plan = json.load(open(os.path.join(wd, f"{book}_plan.json"), encoding="utf-8"))
    db.update_order(o["id"], status="awaiting_confirm", review=data, review_round=rnd, confirm_deadline=now_iso(deadline),
                    engine_note=plan.get("engine_reason") and {"order": plan.get("engine_order"), **plan["engine_reason"]},
                    progress={"note": "请审核" if rnd == 0 else "修改完成，请确认", "at": now_iso()}, error=None)


def do_prepare(o, job, wd, book):
    set_progress(o["id"], "下载书页", status="preparing")
    pages = store.download_prefix(f"anim/{book}/pages/", os.path.join(wd, "pages"))
    if not pages: raise RuntimeError("私有桶里没有书页")
    sb = os.path.join(wd, f"sb_{book}")
    if not os.path.exists(os.path.join(sb, f"{book}_plan.json")):
        set_progress(o["id"], "自动分镜")
        code = run([sys.executable, f"{APP}/storyboard.py", "--pages", os.path.join(wd, "pages"), "--out", sb,
                    "--name", book, "--mode", str(o["mode"])], wd, book, o["engine"])
        if code != 0 or not os.path.exists(os.path.join(sb, f"{book}_plan.json")):
            raise RuntimeError("自动分镜失败，详见 run.log")
        for f in (f"{book}_plan.json", f"narration_{book}.json", f"{book}_crops.json", f"{book}_m1.json"):
            if os.path.exists(os.path.join(sb, f)): shutil.copy(os.path.join(sb, f), os.path.join(wd, f))
        tl = os.path.join(wd, "pages", "text.json")
        if os.path.exists(tl): shutil.copy(tl, os.path.join(sb, "text.json"))
    code = run_book(wd, book, o["engine"])
    if code != 0: raise RuntimeError(f"流水线出错（退出码 {code}），详见 run.log")
    code, status, _ = cust(wd, book, "status", book)
    if status != "waiting":
        raise RuntimeError("改图质检未过或流水线没有走到用户审核，等管理员处理（review 页 + anim.ps1 fix）")
    publish_review(o, wd, book)


def do_revise(o, job, wd, book):
    set_progress(o["id"], "按修改意见重做", status="revising")
    nf = os.path.join(wd, "notes_platform.json")
    json.dump(job.get("payload") or {}, open(nf, "w", encoding="utf-8"), ensure_ascii=False)
    code, stages, err = cust(wd, book, "confirm", book, "--notes", nf)
    if code != 0: raise RuntimeError(f"修改意见没能应用：{err[-300:]}")
    code = run_book(wd, book, o["engine"], stages.split())
    if code != 0: raise RuntimeError(f"重做出错（退出码 {code}），详见 run.log")
    publish_review(o, wd, book)


def do_produce(o, job, wd, book):
    code, status, _ = cust(wd, book, "status", book)
    if status == "waiting":
        args = ["confirm", book] + (["--auto"] if (job.get("payload") or {}).get("auto") else [])
        code, _, err = cust(wd, book, *args)
        if code != 0: raise RuntimeError(f"确认失败：{err[-300:]}")
    db.update_order(o["id"], status="producing", confirmed_at=o.get("confirmed_at") or now_iso(),
                    progress={"note": "生成视频", "at": now_iso()})
    code = run_book(wd, book, o["engine"])
    if code != 0: raise RuntimeError(f"制作出错（退出码 {code}），详见 run.log")
    langs = o.get("langs") or ["zh"]
    outputs = {"final": {}, "preview": {}}
    for L in langs:
        f, pv = os.path.join(wd, "final", f"{book}_{L}.mp4"), os.path.join(wd, "final", f"preview_{book}_{L}.mp4")
        if not os.path.exists(f): raise RuntimeError(f"没有生成 {L} 版成片")
        outputs["final"][L] = store.upload(f, f"anim/{book}/out/{book}_{L}.mp4", mirror=True)
        if os.path.exists(pv): outputs["preview"][L] = store.upload(pv, f"anim/{book}/out/preview_{book}_{L}.mp4", mirror=True)
    cost = None
    try:
        txt = open(os.path.join(wd, "run.log"), encoding="utf-8", errors="replace").read()
        m = re.findall(r"总计\s+([\d.]+)\s*元", txt); cost = float(m[-1]) if m else None
    except Exception: pass
    actual = o.get("actual_cny") or o["estimate_cny"]           # 实际价格：默认等于预估，管理员可在后台改
    done = now_iso(); exp = now_iso(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=KEEP_DAYS))
    st = "delivered" if (o.get("paid_cny") or 0) >= actual else "awaiting_balance"
    db.update_order(o["id"], status=st, outputs=outputs, actual_cny=actual, cost_cny=cost,
                    delivered_at=done if st == "delivered" else None, expires_at=exp if st == "delivered" else None,
                    progress={"note": "已完成" if st == "delivered" else "待补差价", "at": done}, error=None)


HANDLERS = {"prepare": do_prepare, "revise": do_revise, "produce": do_produce}


def handle(job):
    o = db.order(job["order_id"])
    if not o: db.finish_job(job["id"], "failed", "订单不存在"); return
    book = o["order_no"]; wd = os.path.join(WORK, book); os.makedirs(wd, exist_ok=True)
    open(os.path.join(wd, ".platform"), "w").write(o["id"])          # 标记网站订单：命令行的超时脚本跳过它
    log(f"任务 {job['id']} {job['kind']} 订单 {book}（{o['title']}）")
    prog = Progress(o["id"], wd); prog.start()
    try:
        HANDLERS[job["kind"]](o, job, wd, book)
        db.finish_job(job["id"], "done"); log(f"任务 {job['id']} 完成")
    except Exception as e:
        msg = str(e)[:500]; log(f"任务 {job['id']} 失败：{msg}"); traceback.print_exc()
        db.finish_job(job["id"], "failed", msg)
        db.update_order(o["id"], status="failed", error=msg, progress={"note": "制作暂停，管理员处理中", "at": now_iso()})
    finally:
        prog.stop.set()


def auto_confirm():
    """待确认超过时限的订单：自动确认，建 produce 任务。"""
    for o in db.orders_where(status="eq.awaiting_confirm", confirm_deadline=f"lt.{now_iso()}"):
        if db.open_jobs(o["id"]): continue
        log(f"订单 {o['order_no']} 超过确认时限，自动确认")
        db.update_order(o["id"], status="producing", confirmed_at=now_iso(), progress={"note": "超时自动确认，生成视频", "at": now_iso()})
        db.add_job(o["id"], "produce", {"auto": True})


def main():
    log(f"制作端守护进程启动：{WORKER}，工作目录 {WORK}")
    while True:
        try:
            auto_confirm()
            job = db.claim(WORKER)
            if job: handle(job); continue
        except Exception as e:
            log("轮询出错：", e)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
