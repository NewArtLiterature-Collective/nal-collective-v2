"""制作端守护进程（2026-12-28）：从 anim_jobs 领任务，最多同时做 ORDER_SLOTS 本（默认 2）。
视频在云端生成，不占本机 CPU；合成、压样片占满 CPU，由 run_book.sh 的 cpu_lock 让两本轮流合成。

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
import db, store, housekeep

WORK = os.environ.get("ANIM_WORK_ROOT", "/work")
WORKER = os.environ.get("WORKER_NAME") or socket.gethostname()
POLL = int(os.environ.get("POLL_SECONDS", "30"))
CONFIRM_HOURS = float(os.environ.get("CONFIRM_HOURS", "24"))
KEEP_DAYS = 182
SLOTS = max(1, int(os.environ.get("ORDER_SLOTS", "2")))      # 同时做几本
CTX = threading.local()            # 每个任务线程自己的环境变量（语言、分辨率、并发），不能写进全局 os.environ
ACTIVE, ACTIVE_LOCK = {}, threading.Lock()     # 正在做的订单 → 线程


def job_env(): return getattr(CTX, "env", None) or {}


def now_iso(dt=None): return (dt or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
def log(*a): print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


# ------------------------------------------------------------------ 跑流水线
def run(cmd, wd, book, engine, extra_env=None):
    """在订单工作目录里跑一条命令，输出追加进 run.log（anim.ps1 log 看得到）。返回退出码。"""
    env = {**os.environ, "ANIM_WORK": wd, "ENGINE": engine, **job_env(), **(extra_env or {})}
    with open(os.path.join(wd, "run.log"), "a", encoding="utf-8") as f:
        f.write(f"\n[{time.strftime('%H:%M:%S')}] $ {' '.join(cmd)}\n"); f.flush()
        return subprocess.call(cmd, cwd=wd, env=env, stdout=f, stderr=subprocess.STDOUT)


def run_book(wd, book, engine, stages=(), langs=None):
    """langs：订单选的语言（handle 已写进环境变量 LANGS，这里可再显式指定）。"""
    return run(["bash", f"{APP}/pipeline/run_book.sh", book, *stages], wd, book, engine,
               {"LANGS": ",".join(langs)} if langs else None)


def cust(wd, book, *args):
    env = {**os.environ, "ANIM_WORK": wd, **job_env()}
    r = subprocess.run([sys.executable, f"{APP}/pipeline/cust_review.py", *args], cwd=wd, env=env,
                       capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


PHASES = {   # 订单页"当前步骤"清单：审核前一段、确认后一段（与 run_book.sh 的默认阶段一致）
    (2, "prep"): "sbreview engine crops images qcimages audio custreview",
    (2, "make"): "clips qcclips picks bridges qcbridges bpicks compose preview",
    (1, "prep"): "sbreview engine prep audio custreview",
    (1, "make"): "clips qcclips composite picks compose preview",
    (3, "prep"): "engine images qcimages audio custreview",
    (3, "make"): "clips qcclips picks bridges qcbridges bpicks compose preview",
}
DONE_RE = re.compile(r"^\[[\d:]+\] (\S+?)(?:/\w+)? .*?(完成 →|改图完成|图片完成|已存在，跳过|图片已存在|通过（|否决（|复核完|失败)", re.M)


class Progress(threading.Thread):
    """每 15 秒读一次 run.log：当前阶段、阶段内完成了几项（如"生成主镜头 7/18"），连同整段步骤清单写进订单的 progress。"""
    NAMES = {"sbreview": "分镜复核", "engine": "选择视频引擎", "crops": "裁图", "prep": "整理页面", "images": "改图",
             "qcimages": "检查改图", "audio": "旁白与配乐", "custreview": "生成审核页", "clips": "生成主镜头",
             "qcclips": "检查主镜头", "composite": "贴回原图文字", "picks": "选定版本", "bridges": "生成过渡镜头",
             "qcbridges": "检查过渡镜头", "bpicks": "选定过渡", "compose": "合成", "review": "整理", "preview": "压制样片"}

    def __init__(self, order_id, wd, book, mode, phase):
        super().__init__(daemon=True)
        self.order_id, self.wd, self.book, self.stop = order_id, wd, book, threading.Event()
        self.steps = PHASES[(mode, phase)].split(); self.last = None

    def totals(self):
        try: plan = json.load(open(os.path.join(self.wd, f"{self.book}_plan.json"), encoding="utf-8"))
        except Exception: plan = {}
        n_img, n_clip, n_br = len(plan.get("images", [])), len(plan.get("clips", [])), len(plan.get("bridges", []))
        n_pages = len([f for f in os.listdir(os.path.join(self.wd, "pages")) if f.lower().endswith((".jpg", ".png"))]) \
            if os.path.isdir(os.path.join(self.wd, "pages")) else 0
        return {"sbreview": n_pages, "images": n_img, "qcimages": n_img, "clips": n_clip, "qcclips": n_clip,
                "bridges": n_br, "qcbridges": n_br}

    def snapshot(self):
        f = os.path.join(self.wd, "run.log")
        if not os.path.exists(f): return None
        txt = open(f, encoding="utf-8", errors="replace").read()[-200000:]
        heads = list(re.finditer(r"== (\w+)（", txt))
        if not heads: return None
        stage = heads[-1].group(1)
        sec = txt[heads[-1].end():]
        done = len({m.group(1) for m in DONE_RE.finditer(sec)})
        m = re.search(r"阶段 \w+：(\d+) 项", sec)
        total = int(m.group(1)) if m else self.totals().get(stage, 0)
        if total: done = min(done, total)
        name = self.NAMES.get(stage, stage)
        seen = [h.group(1) for h in heads]
        idx = self.steps.index(stage) if stage in self.steps else -1
        steps = [{"key": s, "name": self.NAMES.get(s, s),
                  "state": "now" if s == stage else ("done" if (idx >= 0 and i < idx) or (idx < 0 and s in seen) else "todo")}
                 for i, s in enumerate(self.steps)]
        return {"stage": stage, "note": f"{name}（{done}/{total}）" if total else name, "done": done, "total": total,
                "steps": steps, "at": now_iso()}

    def run(self):
        while not self.stop.wait(15):
            try:
                snap = self.snapshot()
                key = snap and (snap["stage"], snap["done"])
                if snap and key != self.last:
                    self.last = key
                    db.update_order(self.order_id, progress=snap)
            except Exception as e:
                log("进度更新失败：", e)


def set_progress(order_id, note, **extra):
    db.update_order(order_id, progress={"note": note, "at": now_iso()}, **extra)


def set_credit(o, wd, book):
    """片尾署名：用订单里用户填的作者、绘者（voice.credit），写进 plan.credit 给合成用；没填就清掉（片尾不写署名）。"""
    f = os.path.join(wd, f"{book}_plan.json")
    if not os.path.exists(f): return
    plan = json.load(open(f, encoding="utf-8")); c = (o.get("voice") or {}).get("credit") or {}
    if plan.get("credit") == (c or None): return
    if c: plan["credit"] = c
    else: plan.pop("credit", None)
    json.dump(plan, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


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
        voice = o.get("voice") or {}
        narration = voice.get("narration") or "book"             # 下单时选的旁白来源
        extra = ["--narration", narration]
        if narration == "user":
            tf = os.path.join(wd, "user_texts.json")
            json.dump(voice.get("texts") or [], open(tf, "w", encoding="utf-8"), ensure_ascii=False)
            extra += ["--texts", tf]
        code = run([sys.executable, f"{APP}/storyboard.py", "--pages", os.path.join(wd, "pages"), "--out", sb,
                    "--name", book, "--mode", str(o["mode"])] + extra, wd, book, o["engine"])
        if code != 0 or not os.path.exists(os.path.join(sb, f"{book}_plan.json")):
            raise RuntimeError("自动分镜失败，详见 run.log")
        for f in (f"{book}_plan.json", f"narration_{book}.json", f"{book}_crops.json", f"{book}_m1.json"):
            if os.path.exists(os.path.join(sb, f)): shutil.copy(os.path.join(sb, f), os.path.join(wd, f))
        tl = os.path.join(wd, "pages", "text.json")
        if os.path.exists(tl): shutil.copy(tl, os.path.join(sb, "text.json"))
    # 审核前的任务只跑到审核页为止：即使审核状态被误标成已确认，也不会接着生成视频（2026-12-31《十一的城市》）
    code = run_book(wd, book, o["engine"], PHASES[(o["mode"], "prep")].split())
    if code != 0: raise RuntimeError(f"流水线出错（退出码 {code}），详见 run.log")
    code, status, _ = cust(wd, book, "status", book)
    if status != "waiting":
        raise RuntimeError("改图质检未过或流水线没有走到用户审核，等管理员处理（review 页 + anim.ps1 fix）")
    publish_review(o, wd, book)
    if (o.get("voice") or {}).get("auto_confirm"):      # 下单时选了"自动确认"：审核页照样存档，直接接着生成视频
        db.update_order(o["id"], status="producing", confirmed_at=now_iso(),
                        progress={"note": "已按下单时的选择自动确认，生成视频", "at": now_iso()})
        db.add_job(o["id"], "produce", {"auto": True})


def do_revise(o, job, wd, book):
    set_progress(o["id"], "按修改意见重做", status="revising")
    nf = os.path.join(wd, "notes_platform.json")
    json.dump(job.get("payload") or {}, open(nf, "w", encoding="utf-8"), ensure_ascii=False)
    code, stages, err = cust(wd, book, "confirm", book, "--notes", nf)
    if code != 0: raise RuntimeError(f"修改意见没能应用：{err[-300:]}")
    code = run_book(wd, book, o["engine"], stages.split())
    if code != 0: raise RuntimeError(f"重做出错（退出码 {code}），详见 run.log")
    code, status, _ = cust(wd, book, "status", book)
    if status != "waiting":         # 重做的改图仍未过质检时流水线停在改图，不能把有问题的图发给用户
        raise RuntimeError("重做的改图质检未过，等管理员处理（review 页 + anim.ps1 fix）")
    publish_review(o, wd, book)


def do_produce(o, job, wd, book):
    code, status, _ = cust(wd, book, "status", book)
    pl = job.get("payload") or {}
    user_ok = o.get("confirmed_at") or pl.get("auto") or pl.get("revert") or (o.get("voice") or {}).get("auto_confirm")
    if status != "confirmed" and not user_ok:
        # 用户还没审核过（比如审核前暂停的单被点了"重新排队：生成视频"）：不能替用户确认，改走审核前的流程
        log(f"订单 {book} 还没经过用户审核，改为先出审核页")
        return do_prepare(o, job, wd, book)
    if status == "waiting":
        args = ["confirm", book] + (["--auto"] if pl.get("auto") else []) + (["--revert"] if pl.get("revert") else [])
        code, _, err = cust(wd, book, *args)
        if code != 0: raise RuntimeError(f"确认失败：{err[-300:]}")
        code, status, _ = cust(wd, book, "status", book)
    if status != "confirmed":       # 审核记录与订单对不上（如手工改过状态文件）：不往下做，免得流水线停在审核页、却报"没有成片"
        raise RuntimeError(f"审核记录是“{status}”，与订单的“已确认”不一致，请管理员核对 confirm_{book}.json 后再排队")
    db.update_order(o["id"], status="producing", confirmed_at=o.get("confirmed_at") or now_iso(),
                    progress={"note": "生成视频", "at": now_iso()})
    set_credit(o, wd, book)
    langs = o.get("langs") or ["zh"]
    code = run_book(wd, book, o["engine"], langs=langs)
    if code != 0: raise RuntimeError(f"制作出错（退出码 {code}），详见 run.log")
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
    warn = []                                                    # 质检交给管理员的（各版都被否决、暂用最轻的）：成片照交，管理台标出来抽查
    for k in ("images", "clips", "bridges"):
        try: warn += json.load(open(os.path.join(wd, f"qc_admin_{book}_{k}.json"), encoding="utf-8"))
        except Exception: pass
    actual = o.get("actual_cny") or o["estimate_cny"]           # 实际价格：默认等于预估，管理员可在后台改
    done = now_iso(); exp = now_iso(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=KEEP_DAYS))
    st = "delivered" if (o.get("paid_cny") or 0) >= actual else "awaiting_balance"
    db.update_order(o["id"], status=st, outputs=outputs, actual_cny=actual, cost_cny=cost,
                    delivered_at=done if st == "delivered" else None, expires_at=exp,      # 待补差价的同样从成片完成起算 6 个月
                    progress={"note": "已完成" if st == "delivered" else "待补差价", "at": done,
                              **({"warnings": warn} if warn else {})}, error=None)


HANDLERS = {"prepare": do_prepare, "revise": do_revise, "produce": do_produce}


EXPECT = {"prepare": ("queued", "preparing"), "revise": ("revising",), "produce": ("producing",)}


def handle(job):
    o = db.order(job["order_id"])
    if not o: db.finish_job(job["id"], "failed", "订单不存在"); return
    if o["status"] not in EXPECT.get(job["kind"], ()):
        # 网站在建任务前先把订单改成对应状态；对不上说明是重复的任务（连点、重复排队），或订单已被处理：跳过，不动订单
        db.finish_job(job["id"], "done", f"跳过：订单状态是 {o['status']}，与 {job['kind']} 任务不符（重复任务）")
        log(f"任务 {job['id']} {job['kind']} 跳过：订单 {o['order_no']} 状态 {o['status']}"); return
    book = o["order_no"]; wd = os.path.join(WORK, book); os.makedirs(wd, exist_ok=True)
    open(os.path.join(wd, ".platform"), "w").write(o["id"])          # 标记网站订单：命令行的超时脚本跳过它
    env = {"LANGS": ",".join(o.get("langs") or ["zh"]),               # 订单语言：译文、配音、审核页、合成都只做这几种
           "VIDEO_RES": "1080p" if (o.get("quote") or {}).get("hd") else "720p"}   # 高清版：视频与成片 1080p
    with ACTIVE_LOCK: busy = len(ACTIVE)
    if busy > 1 and not os.environ.get("VIDEO_WORKERS"):
        env.update(VIDEO_WORKERS="2", WORKERS="2")      # 两本同时做：各用 2 路，合起来不超过账号并发（视频 5 路），超了也有 429 重试
    CTX.env = env
    log(f"任务 {job['id']} {job['kind']} 订单 {book}（{o['title']}），语言 {env['LANGS']}，{env['VIDEO_RES']}，同时在做 {busy} 本")
    prog = Progress(o["id"], wd, book, o["mode"], "make" if job["kind"] == "produce" else "prep"); prog.start()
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


def chores(last):
    """清理和磁盘检查每小时一次。返回上次清理的时间。"""
    if time.time() - last < 3600: return last
    try: housekeep.purge_all(); housekeep.disk_check()
    except Exception as e: log("清理出错：", e)
    return time.time()


def code_stamp():
    """platform/*.py 里最新的修改时间：git pull 后它会变。"""
    d = os.path.join(APP, "platform")
    return max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d) if f.endswith(".py"))


def worker(job, prev=None):
    try:
        if prev: prev.join()          # 同一张单的上一个任务还在做：等它做完（同一张单的任务永远一个接一个）
        handle(job)
    except Exception as e: log(f"任务 {job.get('id')} 线程出错：", e); traceback.print_exc()
    finally:
        with ACTIVE_LOCK:
            if ACTIVE.get(job["order_id"]) is threading.current_thread(): ACTIVE.pop(job["order_id"])


def fill_slots():
    """有空位就领任务，每个任务一个线程。
    同一张单已经在做的（如"审核前"做完时自动确认建的生成任务），接在那个线程后面，不另占位置，也不堵住后面别的单。"""
    while True:
        with ACTIVE_LOCK:
            if len(ACTIVE) >= SLOTS: return
        job = db.claim(WORKER)
        if not job: return
        with ACTIVE_LOCK:
            prev = ACTIVE.get(job["order_id"])
            t = threading.Thread(target=worker, args=(job, prev), daemon=True)
            ACTIVE[job["order_id"]] = t
        t.start()


def main():
    stamp = code_stamp()
    log(f"制作端守护进程启动：{WORKER}，工作目录 {WORK}，同时做 {SLOTS} 本，代码时间 {time.strftime('%m-%d %H:%M', time.localtime(stamp))}")
    last_purge, updating = 0, False
    while True:
        try:
            if code_stamp() != stamp:        # 拉取了新代码：不再领新任务，手上的做完就退出，由 docker（restart: unless-stopped）用新代码重启
                if not updating: log("守护进程代码已更新，做完手上的任务后重启"); updating = True
                with ACTIVE_LOCK: idle = not ACTIVE
                if idle: log("重启以加载新代码"); sys.exit(0)
            else:
                auto_confirm()
                last_purge = chores(last_purge)
                fill_slots()
        except Exception as e:
            log("轮询出错：", e)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
