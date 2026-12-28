"""管理员处理质检没过的镜头。改完项目文件、作废受影响的产出后，打印接下来要跑的阶段（anim.ps1 fix 会接着在后台跑）。

python3 fix.py <书> <镜头> accept                 接受现在这一版
python3 fix.py <书> <镜头> prompt --text-b64 …    在改图和动作要求末尾补一句话（UTF-8 再 base64，避免命令行引号问题），然后重做
python3 fix.py <书> <镜头> engine --engine wan    换引擎重做这个镜头（国内、择优模式）
python3 fix.py <书> <镜头> still                  退回原画：首帧静图加轻微推镜，不再生成
每次处理都记在 fix_<书>.log 里。
"""
import argparse, base64, json, os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc

p = qc.p
STAGES2 = "images qcimages audio custreview clips qcclips picks bridges qcbridges bpicks compose review preview"
STAGES1 = "audio custreview clips qcclips composite picks compose review preview"


def reset_qc(book, keys):
    res_f, det_f = p(f"qc_{book}.json"), p(f"qc_{book}_detail.json")
    res, det = qc.jload(res_f, {}), qc.jload(det_f, {})
    for k in keys:
        sid, m = k.split("/"); det.pop(k, None); res.get(sid, {}).pop(m, None)
    qc.jsave(res_f, res); qc.jsave(det_f, det)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("book"); ap.add_argument("shot"); ap.add_argument("action", choices=["accept", "prompt", "engine", "still"])
    ap.add_argument("--text-b64", default=""); ap.add_argument("--engine", default="")
    a = ap.parse_args()
    book, sid = a.book, a.shot
    import fcntl
    lock = open(p(f".lock_{book}"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)        # 有任务在跑时不改项目文件
    except BlockingIOError:
        sys.exit("这本书还有任务在跑，请等日志出现“完成”后再处理")
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    out = p(plan["out_dir"]); rej = os.path.join(out, "rejected"); os.makedirs(rej, exist_ok=True)
    mode1 = plan.get("mode") == 1
    is_bridge = sid.startswith("BS")
    kind_key = "bridge_picks" if is_bridge else "clip_picks"
    cur = plan.get(kind_key, {}).get(sid) or qc.ORDER[plan.get("engine", "foreign")][0]
    note = ""

    if a.action == "accept":
        res_f, det_f = p(f"qc_{book}.json"), p(f"qc_{book}_detail.json")
        res, det = qc.jload(res_f, {}), qc.jload(det_f, {})
        for k in [k for k in det if k.startswith(sid + "/")]:
            det[k]["accepted"] = True; m = k.split("/")[1]; res.setdefault(sid, {})[m] = 0
        qc.jsave(res_f, res); qc.jsave(det_f, det)
        stages = STAGES1 if mode1 else STAGES2       # 已完成的都会跳过；接受的若是被卡住的改图，就接着往下生成
        note = "接受现版本"

    elif a.action == "prompt":
        text = base64.b64decode(a.text_b64).decode("utf-8").strip()
        if not text: sys.exit("没有补充要求")
        for j in plan.get("images", []) + plan["clips"] + plan.get("bridges", []):
            if j["id"] == sid: j["prompt"] = j["prompt"].rstrip() + " " + text
        json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        victims = []
        img = qc.src_of(f"img:{sid}", plan)
        img_ok = qc.jload(p(f"qc_{book}.json"), {}).get(sid, {}).get("image", 9) < qc.VETO
        if img and not mode1 and not is_bridge and not img_ok:   # 改图本身没过质检：改图也重做，下游跟着作废
            os.rename(img, os.path.join(rej, os.path.basename(img) + f".fix{int(time.time())}" + os.path.splitext(img)[1]))
            victims.append(f"{sid}/image"); qc.stale(plan, out, rej, "images", sid)
        else:
            for f in [f for f in os.listdir(out) if f.startswith(sid + "_") and f.endswith(".mp4")]:
                os.rename(os.path.join(out, f), os.path.join(rej, f + f".fix{int(time.time())}.mp4"))
            if not is_bridge: qc.stale(plan, out, rej, "clips", sid)
        reset_qc(book, victims + [f"{sid}/{m}" for m in ("gemini", "hwan", "wan")])
        stages = STAGES1 if mode1 else STAGES2
        note = f"补充要求：{text}"

    elif a.action == "engine":
        e = a.engine
        if e not in ("gemini", "hwan", "wan"): sys.exit("引擎只能是 gemini / hwan / wan")
        if plan.get("engine") == "domestic" and e == "gemini": sys.exit("国内模式不用 Gemini（作品不出境）")
        for j in plan["clips"] + plan.get("bridges", []):
            if j["id"] == sid: j["models"] = sorted(set(j.get("models", []) + [e]))
        plan.setdefault("pick_overrides", {})[sid] = e
        json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if not is_bridge: qc.stale(plan, out, rej, "clips", sid)
        reset_qc(book, [f"{sid}/{e}"])
        stages = STAGES1 if mode1 else STAGES2
        note = f"换引擎 {e}"

    else:  # still
        if is_bridge: sys.exit("过渡镜头不能退回原画")
        job = next(j for j in plan["clips"] if j["id"] == sid)
        first = qc.src_of(job["first"], plan); dur = job.get("duration", 6)
        dst = os.path.join(out, f"{sid}_still.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", first, "-t", str(dur), "-r", "24",
                        "-vf", f"scale=2560:-2,zoompan=z='1+0.04*on/({dur}*24)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=24",
                        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", dst], check=True)
        plan.setdefault("pick_overrides", {})[sid] = "still"
        json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if not mode1: qc.stale(plan, out, rej, "clips", sid)
        stages = (STAGES1 if mode1 else "picks bridges qcbridges bpicks compose review preview")
        note = "退回原画（静图推镜）"

    with open(p(f"fix_{book}.log"), "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{sid}\t{a.action}\t{note}\n")
    print(f"{sid}：{note}", file=sys.stderr)
    print(stages)


if __name__ == "__main__":
    main()
