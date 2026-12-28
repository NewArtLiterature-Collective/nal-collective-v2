"""制作流程里的几个小步骤（服务器和沙箱通用）。所有路径相对于工作目录 ANIM_WORK（默认当前目录）。

python3 steps.py crops  <书>                       按 <书>_crops.json 从页面图裁出 frames_<书>/src_<镜头>.jpg
python3 steps.py picks  <书> --kind clip|bridge    按主镜头模式的固定顺序选版本（质检否决的跳过），写回 plan，
                                                   并为选中的主镜头抽尾帧 frames_<书>/last_<镜头>.jpg（过渡镜头的首帧）
质检结果（可选）：qc_<书>.json，格式 {"V01": {"gemini": 1, "hwan": 3}, ...}，数字为最高严重度，>= 3 即否决。
"""
import argparse, json, os, subprocess, sys

WORK = os.environ.get("ANIM_WORK") or os.getcwd()
ORDER = {"foreign": ["gemini", "hwan", "wan"], "domestic": ["hwan", "wan"], "best": ["gemini", "hwan", "wan"]}   # 逐级补拍的顺序（2026-12-28）   # 2026-12-27 质检盲评定案
VETO = 3


def p(*a): return os.path.join(WORK, *a)


def crops(book):
    import cv2
    spec = json.load(open(p(f"{book}_crops.json"), encoding="utf-8"))
    n = 0
    for sid, c in spec.items():
        im = cv2.imread(p(c["src"]))
        if im is None: sys.exit(f"读不到页面图 {c['src']}")
        h, w = im.shape[:2]; x0, y0, x1, y1 = c["box"]
        out = im[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
        os.makedirs(os.path.dirname(p(c["out"])), exist_ok=True)
        cv2.imwrite(p(c["out"]), out, [cv2.IMWRITE_JPEG_QUALITY, 93]); n += 1
    print(f"裁出 {n} 张")


def last_frame(src, dst):
    """抽视频最后一帧。-sseof 太靠近结尾时有的视频解不出帧且不报错（《笑魇快跑》重做后的 V02b），
    所以从结尾前 1 秒开始解码、不断覆盖写同一个文件，最后留下的就是末帧；仍没有文件时用 OpenCV 兜底。"""
    if os.path.exists(dst): os.remove(dst)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-1", "-i", src, "-update", "1", "-q:v", "2", dst], check=False)
    if not os.path.exists(dst):
        import cv2
        cap = cv2.VideoCapture(src); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); last = None
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, n - 30))
        while True:
            ok, f = cap.read()
            if not ok: break
            last = f
        cap.release()
        if last is None: raise RuntimeError(f"抽不出末帧：{src}")
        cv2.imwrite(dst, last, [cv2.IMWRITE_JPEG_QUALITY, 95])


def picks(book, kind):
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    engine = plan.get("engine", "foreign"); order = ORDER[engine]
    qc = json.load(open(p(f"qc_{book}.json"), encoding="utf-8")) if os.path.exists(p(f"qc_{book}.json")) else {}
    out = p(plan["out_dir"]); fr = p(f"frames_{book}"); os.makedirs(fr, exist_ok=True)
    items = plan["clips"] if kind == "clip" else plan["bridges"]
    key = "clip_picks" if kind == "clip" else "bridge_picks"
    res, admin = {}, []
    ov = plan.get("pick_overrides", {})                     # 管理员指定（fix.py）：换引擎或退回原画
    for it in items:
        sid = it["id"]
        if sid in ov and os.path.exists(os.path.join(out, f"{sid}_{ov[sid]}.mp4")):
            res[sid] = ov[sid]; continue
        have = [m for m in order if os.path.exists(os.path.join(out, f"{sid}_{m}.mp4"))]
        if not have: admin.append(f"{sid}：没有生成好的版本"); continue
        ok = [m for m in have if qc.get(sid, {}).get(m, 0) < VETO]
        res[sid] = (ok or have)[0]
        if not ok: admin.append(f"{sid}：各版都被质检否决，暂用 {res[sid]}，请管理员处理")
    plan[key] = res
    json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if kind == "clip":
        for sid, m in res.items():
            last_frame(os.path.join(out, f"{sid}_{m}.mp4"), os.path.join(fr, f"last_{sid}.jpg"))
    print(f"{kind}：选定 {len(res)} 个", {m: list(res.values()).count(m) for m in set(res.values())})
    for a in admin: print("  需处理：", a)


def missing(book, what):
    """还缺哪些产出（被限流、接口失败的）：打印逗号分隔的镜头号，没有缺的打印空行。"""
    plan = json.load(open(p(f"{book}_plan.json"), encoding="utf-8")); out = p(plan["out_dir"])
    order = ORDER[plan.get("engine", "foreign")]; miss = []
    if what == "images":
        miss = [j["id"] for j in plan["images"] if not any(os.path.exists(os.path.join(out, "images", j["id"] + e)) for e in (".png", ".jpg"))]
    else:
        ov = plan.get("pick_overrides", {})
        for j in (plan["clips"] if what == "clips" else plan["bridges"]):
            if ov.get(j["id"]) and os.path.exists(os.path.join(out, f"{j['id']}_{ov[j['id']]}.mp4")): continue
            want = j.get("models") or order[:1]               # 只要求首选引擎；补拍的由质检触发
            if not any(os.path.exists(os.path.join(out, f"{j['id']}_{m}.mp4")) for m in want + order): miss.append(j["id"])
    print(",".join(miss))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["crops", "picks", "missing"]); ap.add_argument("book")
    ap.add_argument("--kind", choices=["clip", "bridge"], default="clip")
    ap.add_argument("--what", choices=["images", "clips", "bridges"], default="images")
    a = ap.parse_args()
    if a.step == "crops": crops(a.book)
    elif a.step == "picks": picks(a.book, a.kind)
    else: missing(a.book, a.what)
