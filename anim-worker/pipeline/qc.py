"""自动质检（2026-12-27 盲评定案）：模型只做一票否决，不替人挑版本。

python3 qc.py images  <书>     检查改图：人物数量、新增物体、印刷文字残留、手写字、画风
python3 qc.py clips   <书>     检查主镜头（每秒 2 帧的抽帧拼图对照首帧目标图）
python3 qc.py bridges <书>     检查过渡镜头（对照首尾两张目标图）

规则
- 质检员：千问 Qwen4-Max（看抽帧拼图）；被百炼内容审核拦下、接口出错或回答两次读不出时，改用 Claude Sonnet 5.5。
- 判到 3 级即否决。一个镜头的所有候选都被否决时，把首选引擎那一版移到 rejected/，并把镜头号写进 qc_redo_<书>.txt，
  由 run_book.sh 重新生成后再查；重做两轮仍不过的，列入"需管理员处理"。
- 主镜头先量运动量（motion）：几乎不动的直接否决（不送模型，省钱），照常逐级补拍下一家。
  2026-12-31《十一的城市》成片约四成时间画面静止，模型质检只查"画错"，查不出"不动"。
- 结果：qc_<书>.json（{镜头: {引擎: 最高严重度}}，steps.py 选版本时读取），qc_<书>_detail.json（问题描述、质检员、轮次），
  qc_<书>_usage.json（token 与费用）。已查过且文件未变的候选不重复查。
"""
import base64, json, os, re, sys, time, urllib.request, urllib.error
import cv2, numpy as np

WORK = os.environ.get("ANIM_WORK") or os.getcwd()
VETO = 3
MAX_REDO = int(os.environ.get("QC_MAX_REDO", "1"))     # 重做轮数：盲评里 3 级否决不多，一轮够用；重做仍不过的挑各版里最轻的一版
from engines import ORDER, order_of   # 逐级补拍的顺序（2026-12-28）
QWEN = os.environ.get("QC_QWEN_MODEL", "qwen4-max")
CLAUDE = os.environ.get("QC_CLAUDE_MODEL", "claude-sonnet-5-5")
PRICE = {QWEN: (10 / 7.2, 30 / 7.2), CLAUDE: (2, 10)}      # 美元 / 百万 token


def p(*a): return os.path.join(WORK, *a)
def say(*a): print(time.strftime("[%H:%M:%S]"), *a, flush=True)
def jload(f, d): return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else d
def jsave(f, o): json.dump(o, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 画面准备
def jpeg_b64(img, maxw=1280):
    h, w = img.shape[:2]
    if w > maxw: img = cv2.resize(img, (maxw, int(h * maxw / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf.tobytes()).decode()


def frames_sheet(video, fps=2, cell=(320, 180), cols=4):
    """每秒 2 帧抽帧，按从左到右、从上到下拼成一张图（盲评里找毛病最准的形式）。"""
    cap = cv2.VideoCapture(video); vf = cap.get(cv2.CAP_PROP_FPS) or 24; n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    idx = [int(i * vf / fps) for i in range(int(n / vf * fps) + 1)] + [n - 1]
    frames = []
    for i in sorted(set(min(i, n - 1) for i in idx)):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i); ok, f = cap.read()
        if ok: frames.append(cv2.resize(f, cell, interpolation=cv2.INTER_AREA))
    cap.release()
    if not frames: raise RuntimeError(f"读不出视频 {video}")
    rows = (len(frames) + cols - 1) // cols
    sheet = np.full((rows * (cell[1] + 4), cols * (cell[0] + 4), 3), 255, np.uint8)
    for k, f in enumerate(frames):
        r, c = divmod(k, cols); sheet[r * (cell[1] + 4):r * (cell[1] + 4) + cell[1], c * (cell[0] + 4):c * (cell[0] + 4) + cell[0]] = f
    return sheet


# ---------------------------------------------------------------- 运动量
STILL = float(os.environ.get("QC_STILL", "0.8"))  # 低于它判"几乎不动"，否决
SLOW = float(os.environ.get("QC_SLOW", "1.5"))    # 低于它算"动作偏小"：选版本时，有明显更生动的合格版本就换用


def motion(video):
    """画面里东西自己动了多少（扣掉镜头整体的推拉摇移）。单位：缩到 320 宽时、相隔半秒两帧之间的像素位移。
    做法：每隔 1/4 秒取一对相隔半秒的帧，算稠密光流，用 RANSAC 拟合整体的平移缩放旋转（镜头运动），
    剩下的残差取第 97 百分位（画面里小小的角色在动也量得出来），各对取中位数。
    2026-12-31 用《十一的城市》三家引擎对比校准：真正不动 0.07–0.33，静图推镜 0.4–0.65（不算动），
    眨眼皱眉、裂纹蔓延这类细腻动作 2.0–3.0，正常动作 2–4。第一版用帧差，推镜会被算成"在动"、表情会被算成"不动"，已弃用。"""
    cap = cv2.VideoCapture(video); vf = cap.get(cv2.CAP_PROP_FPS) or 24
    frames = []
    while True:
        ok, f = cap.read()
        if not ok: break
        h, w = f.shape[:2]
        frames.append(cv2.cvtColor(cv2.resize(f, (320, max(2, int(320 * h / w))), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
    cap.release()
    gap, step = max(1, int(round(vf / 2))), max(1, int(round(vf / 4)))
    if len(frames) <= gap: return 0.0
    H, W = frames[0].shape
    ys, xs = np.mgrid[4:H - 4:4, 4:W - 4:4]; ys, xs = ys.ravel(), xs.ravel()
    pts = np.stack([xs, ys], 1).astype(np.float32); vals = []
    for i in range(0, len(frames) - gap, step):
        fl = cv2.calcOpticalFlowFarneback(frames[i], frames[i + gap], None, 0.5, 3, 15, 3, 5, 1.2, 0)
        q = pts + fl[ys, xs]
        M, _ = cv2.estimateAffinePartial2D(pts, q, method=cv2.RANSAC, ransacReprojThreshold=1.0)
        pred = pts if M is None else pts @ M[:, :2].T + M[:, 2]
        vals.append(float(np.percentile(np.linalg.norm(q - pred, axis=1), 97)))
    return float(np.median(vals)) if vals else 0.0


# ---------------------------------------------------------------- 提示词
COMMON = """严重度：1 轻微（可接受）；2 明显（观众会注意到，但仍可用）；3 严重（不能用）。
只有以下情况判 3 级：人物或动物数量与参考图不同，或出现参考图里没有的人物、动物；凭空出现参考图里没有的显眼物体或特效（如爆炸、星形光效）；
整体画风变成另一种（如手绘变成写实照片、3D、大片写实烟雾）；人物或主体严重变形到认不出；画面里出现原画没有的大块边缘整齐的矩形色块或明显拼接痕；
剪影人物长出五官。
以下最多判 2 级：动作幅度比要求大或小、动作没做完（如门全部关上而不是稍微合拢）；局部笔触、颜色略有变化；门、窗等按动作要求开合后露出的暗部或新画面。
拿不准时判 2 级，不要判 3 级。
只输出一个 JSON 对象，不要其他文字：{{"defects": [{{"type": "…", "desc": "…", "severity": 3}}], "max_severity": 3}}
没有问题时：{{"defects": [], "max_severity": 0}}"""

P_IMAGE = """你是绘本动画的质检员，检查一张"改图"：系统把绘本原图的一块区域补画成满幅 16:9，作为视频首帧。
第一张是原图区域，第二张是改图结果。改图要求：{prompt}
全书画风与角色说明：{style}
请检查：1 人物数量是否与原图完全一致（逐个数清楚）；2 是否新增了原图没有的人物、物体或文字；3 印刷的旁白文字是否已去干净；
4 要求保留（KEEP）的手写字是否还在、样子不变；5 画风、颜色、笔触是否与原图一致；6 原图的主体是否走样。
""" + COMMON

P_IMAGE3 = """你是绘本动画的质检员，检查一张"首帧"：系统按文字脚本，用参考素材重新画出这个镜头的 16:9 画面。
前面几张是参考素材（角色、场景），最后一张是生成结果。画面要求：{prompt}
全片画风与角色说明：{style}
请检查：1 角色是否认得出是参考图里的那个人（长相、发型、服装、配色、比例）；2 画面里的人物数量、动作、位置是否符合要求；
3 是否出现文字、字幕、水印、边框；4 画风、笔触、材质是否与参考素材一致；5 是否有明显的肢体错误（多手指、断臂、五官错位）。
""" + COMMON

P_CLIP = """你是绘本动画的质检员，检查一个视频镜头。第一张是镜头首帧的目标画面，第二张是生成视频每秒 2 帧的抽帧（从左到右、从上到下）。
镜头要求：{prompt}
请检查：1 走样：人物、动物或物体变形、比例或大小突变；2 新增：出现目标画面里没有的人物、物体或文字，人物数量变化；
3 拼接与闪烁：局部色块、矩形拼接痕、画面突然跳变；4 画风：颜色、笔触与目标画面明显不同；5 动作：没完成要求，或幅度过大导致构图混乱；
6 手写字是否保持不动、不变形。
""" + COMMON

P_BRIDGE = """你是绘本动画的质检员，检查一个过渡镜头。第一张是开头要接上的画面（上一镜头的尾帧），第二张是结尾要到达的画面，第三张是生成视频每秒 2 帧的抽帧。
过渡要求：{prompt}
请检查：1 开头是否接上第一张、结尾是否到达第二张；2 中间是否出现两张参考图里都没有的东西（如爆炸、星形、光效、新人物）；
3 画风是否一直与参考图一致；4 运动是否连续，有没有突然跳变；5 拼接痕与闪烁。
""" + COMMON


# ---------------------------------------------------------------- 调用模型
def env_key(*names):
    for n in names:
        if os.environ.get(n): return os.environ[n]
    return None


def call_qwen(images, text):
    key = env_key("I2V_DASHSCOPE_API_KEY", "DASHSCOPE_API_KEY")
    if not key: raise RuntimeError("没有 DASHSCOPE_API_KEY")
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in images]
    content.append({"type": "text", "text": text})
    body = {"model": QWEN, "messages": [{"role": "user", "content": content}], "enable_thinking": True}
    base = os.environ.get("QC_DASHSCOPE_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r: d = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"千问 HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    u = d.get("usage", {})
    return d["choices"][0]["message"]["content"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


def call_claude(images, text):
    key = env_key("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("没有 ANTHROPIC_API_KEY")
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in images]
    content.append({"type": "text", "text": text})
    body = {"model": CLAUDE, "max_tokens": 2000, "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r: d = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Claude HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    u = d.get("usage", {})
    return "".join(b.get("text", "") for b in d.get("content", [])), u.get("input_tokens", 0), u.get("output_tokens", 0)


def parse(text):
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            o, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(o, dict) and ("max_severity" in o or "defects" in o):
            sev = o.get("max_severity")
            if sev is None: sev = max([int(d.get("severity", 0)) for d in o.get("defects", [])] or [0])
            return {"defects": o.get("defects", []), "max_severity": int(sev)}
    m = re.search(r'"max_severity"\s*:\s*(\d)', text)                 # 括号放错时按字段抠
    if m: return {"defects": [], "max_severity": int(m.group(1)), "repaired": True}
    raise ValueError("回答里没有质检结论")


def inspect(images, text, usage):
    """先千问，不行再 Claude。返回 (结论, 质检员)。"""
    errs = []
    for who, fn, tries in [(QWEN, call_qwen, 2), (CLAUDE, call_claude, 2)]:
        for t in range(tries):
            try:
                ans, ti, to = fn(images, text)
                u = usage.setdefault(who, [0, 0]); u[0] += ti; u[1] += to
                return parse(ans), who
            except Exception as e:
                msg = str(e); errs.append(f"{who}: {msg[:120]}")
                if "_API_KEY" in msg or "data_inspection" in msg or "HTTP 4" in msg: break   # 缺 Key、被审核拦、请求本身有问题：直接换下一家
                time.sleep(3)
    raise RuntimeError("；".join(errs))


# ---------------------------------------------------------------- 三类检查
def load_plan(book): return jload(p(f"{book}_plan.json"), None)


def src_of(ref, plan):
    if ref.startswith("file:"): return p(ref[5:])
    if ref.startswith("img:"):
        for ext in (".png", ".jpg"):
            f = p(plan["out_dir"], "images", ref[4:] + ext)
            if os.path.exists(f): return f
    return None


def pad_to_169(src, dst, W=2048, H=1152):
    """原图（裁图）等比放进 16:9：四周底色均匀时用底色补边，否则用同一张图放大模糊作底。返回用的哪种。"""
    im = cv2.imread(src)
    if im is None: raise RuntimeError(f"读不到原图 {src}")
    h, w = im.shape[:2]; k = min(W / w, H / h)
    fg = cv2.resize(im, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_LANCZOS4 if k > 1 else cv2.INTER_AREA)
    b = max(2, int(min(h, w) * 0.03))
    edge = np.concatenate([im[:b].reshape(-1, 3), im[-b:].reshape(-1, 3), im[:, :b].reshape(-1, 3), im[:, -b:].reshape(-1, 3)])
    if edge.std(axis=0).max() < 14:
        bg = np.full((H, W, 3), np.median(edge, axis=0), np.uint8); how = "补底色"
    else:
        kk = max(W / w, H / h); big = cv2.resize(im, (int(w * kk) + 1, int(h * kk) + 1))
        y0, x0 = (big.shape[0] - H) // 2, (big.shape[1] - W) // 2
        bg = (cv2.GaussianBlur(big[y0:y0 + H, x0:x0 + W], (0, 0), 40) * 0.85).astype(np.uint8); how = "模糊补边"
    y, x = (H - fg.shape[0]) // 2, (W - fg.shape[1]) // 2
    bg[y:y + fg.shape[0], x:x + fg.shape[1]] = fg
    cv2.imwrite(dst, bg); return how


def stale(plan, out, rej, kind, sid):
    """重做一张改图或一个主镜头后，依赖它的下游视频也作废，移到 rejected/ 等着重新生成：
    改图 → 用它当首帧的主镜头（各引擎）、以它为终点的过渡；主镜头 → 以它的尾帧为起点的过渡。"""
    victims = []
    if kind == "images":
        victims += [f for f in os.listdir(out) if f.startswith(sid + "_") and f.endswith(".mp4")]
    for b in plan.get("bridges", []):
        if (kind == "images" and (b["last"] == f"img:{sid}" or b["after"] == sid)) or (kind == "clips" and b["after"] == sid):
            victims += [f for f in os.listdir(out) if f.startswith(b["id"] + "_") and f.endswith(".mp4")]
    for f in victims:
        os.rename(os.path.join(out, f), os.path.join(rej, f + ".stale.mp4"))
        say(f"  {f} 依赖 {sid}，一并作废，稍后重新生成")


def run(kind, book, quiet=False):
    plan = load_plan(book)
    if not plan: sys.exit(f"找不到 {book}_plan.json")
    out = p(plan["out_dir"]); order = order_of(plan)
    res_f, det_f, use_f, redo_f = p(f"qc_{book}.json"), p(f"qc_{book}_detail.json"), p(f"qc_{book}_usage.json"), p(f"qc_redo_{book}.txt")
    res, det, usage = jload(res_f, {}), jload(det_f, {}), jload(use_f, {})
    style = plan.get("image_style", "")
    redo, admin = [], []
    rej = os.path.join(out, "rejected"); os.makedirs(rej, exist_ok=True)

    if kind == "images":
        items = [(j["id"], {"image": src_of(f"img:{j['id']}", plan)}, j) for j in plan["images"]]
    else:
        src = plan["clips"] if kind == "clips" else plan["bridges"]
        items = [(j["id"], {m: os.path.join(out, f"{j['id']}_{m}.mp4") for m in order + ["wan"] if os.path.exists(os.path.join(out, f"{j['id']}_{m}.mp4"))}, j) for j in src]

    for sid, cands, job in items:
        for m, f in cands.items():
            if not f or not os.path.exists(f): continue
            stamp = f"{os.path.getsize(f)}:{int(os.path.getmtime(f))}"
            key = f"{sid}/{m}"
            if det.get(key, {}).get("stamp") == stamp:                     # 查过且文件没变
                if kind != "clips" or det[key].get("motion_v") == 2: continue
                # 运动量检查（或第一版测法）之前查过的：用现在的测法补量一次
                mv = motion(f); old_by = det[key].get("by"); det[key].update(motion=round(mv, 2), motion_v=2)
                if mv < STILL:
                    det[key].update(max_severity=3, by="运动量检查",
                                    defects=[{"severity": 3, "desc": f"画面几乎不动（运动量 {mv:.2f}，低于 {STILL:g}）"}])
                    res.setdefault(sid, {})[m] = 3; say(f"{key} 否决（画面几乎不动，运动量 {mv:.2f}）"); continue
                if old_by != "运动量检查": continue                        # 模型查过、动得也够：结论不变
                say(f"{key} 第一版测法误判为不动（现为 {mv:.2f}），重新送模型质检")   # 往下走，当场送模型
            try:
                if kind == "images" and plan.get("mode") == 3:       # 模式三：参考素材重新构图
                    refs = [cv2.imread(src_of(r, plan)) for r in job["inputs"]]; new = cv2.imread(f)
                    verdict, who = inspect([jpeg_b64(x) for x in refs if x is not None] + [jpeg_b64(new)],
                                           P_IMAGE3.format(prompt=job["prompt"], style=style), usage)
                elif kind == "images":
                    orig = cv2.imread(src_of(job["inputs"][0], plan)); new = cv2.imread(f)
                    verdict, who = inspect([jpeg_b64(orig), jpeg_b64(new)], P_IMAGE.format(prompt=job["prompt"], style=style), usage)
                elif kind == "clips":
                    mv = motion(f)
                    if mv < STILL:
                        verdict, who = {"max_severity": 3, "defects": [{"severity": 3, "desc": f"画面几乎不动（运动量 {mv:.2f}，低于 {STILL:g}）"}]}, "运动量检查"
                    else:
                        first = cv2.imread(src_of(job["first"], plan))
                        verdict, who = inspect([jpeg_b64(first), jpeg_b64(frames_sheet(f))], P_CLIP.format(prompt=job["prompt"]), usage)
                    verdict = {**verdict, "motion": round(mv, 2), "motion_v": 2}
                else:
                    a = cv2.imread(src_of(job["first"], plan)); b = cv2.imread(src_of(job["last"], plan))
                    verdict, who = inspect([jpeg_b64(a), jpeg_b64(b), jpeg_b64(frames_sheet(f))], P_BRIDGE.format(prompt=job["prompt"]), usage)
            except Exception as e:
                say(f"{key} 质检失败：{e}"); admin.append(f"{key}：两家质检员都没给出结论"); continue
            rounds = det.get(key, {}).get("rounds", 0); hist = det.get(key, {}).get("history", [])
            det[key] = {"stamp": stamp, "by": who, "rounds": rounds, "history": hist, **verdict}
            res.setdefault(sid, {})[m] = verdict["max_severity"]
            mark = "否决" if verdict["max_severity"] >= VETO else "通过"
            say(f"{key} {mark}（{verdict['max_severity']} 级，{who}）" +
                ("：" + "；".join(d.get("desc", "")[:40] for d in verdict["defects"] if int(d.get("severity", 0)) >= 2) if verdict["defects"] else ""))

        # 这个镜头还有没有能用的版本
        sevs = res.get(sid, {})
        if kind == "images":
            have = ["image"] if cands.get("image") and os.path.exists(cands["image"]) else []
            if have and sevs.get("image", 0) >= VETO:
                key = f"{sid}/image"; rounds = det.get(key, {}).get("rounds", 0)
                if rounds >= MAX_REDO:          # AI 改图重做后仍被否决：用原图补边兜底（不增不减任何东西），不让整单卡住
                    try:
                        f = cands["image"]; dst = os.path.join(rej, f"{os.path.basename(f)}.r{rounds + 1}{os.path.splitext(f)[1]}")
                        os.rename(f, dst); det[key].setdefault("history", []).append([dst, sevs.get("image", 9)])
                        how = pad_to_169(src_of(job["inputs"][0], plan), os.path.splitext(f)[0] + ".png")
                        f2 = os.path.splitext(f)[0] + ".png"
                        det[key].update(stamp=f"{os.path.getsize(f2)}:{int(os.path.getmtime(f2))}", accepted=True, fallback=how,
                                        max_severity=0)
                        res[sid]["image"] = 0; stale(plan, out, rej, kind, sid)
                        admin.append(f"{key}：AI 改图重做 {rounds} 轮仍被否决，已改用原图{how}兜底，请抽查")
                        say(f"{key} 改用原图{how}兜底")
                    except Exception as e:
                        admin.append(f"{key}：重做 {rounds} 轮仍被否决，兜底也失败（{e}），请管理员处理")
                else:
                    f = cands["image"]; dst = os.path.join(rej, f"{os.path.basename(f)}.r{rounds + 1}{os.path.splitext(f)[1]}")
                    os.rename(f, dst); det[key].setdefault("history", []).append([dst, sevs.get("image", 9)])
                    det[key]["rounds"] = rounds + 1; det[key]["stamp"] = None
                    res[sid].pop("image", None); redo.append(sid); stale(plan, out, rej, kind, sid)
            continue
        have = [m for m in order if m in cands]
        if not have or any(sevs.get(m, 9) < VETO for m in have): continue          # 有通过的，或还没查
        nxt = [m for m in order if m not in have]
        if nxt:                                                                     # 逐级补拍下一家
            redo.append(f"{sid}:{nxt[0]}")
            if kind == "clips": stale(plan, out, rej, "clips", sid)                 # 换了镜头，依赖它尾帧的过渡作废
        else:
            best = min(have, key=lambda m: (sevs.get(m, 9), -det.get(f"{sid}/{m}", {}).get("motion", 0)))   # 同样严重时取动得多的
            admin.append(f"{sid}：{'、'.join(have)} 都被否决，暂用最轻的 {best}（{sevs.get(best)} 级），请管理员处理")

    jsave(res_f, res); jsave(det_f, det); jsave(use_f, usage)
    open(redo_f, "w").write(",".join(redo))      # 改图："V01,V03"；视频："V05:hwan,V09:wan"（镜头:要补拍的引擎）
    if kind == "images":       # 改图是下游视频的起点：重做后仍被否决（且管理员未接受）的，记下来让流水线停在这里
        block = [sid for sid, _, _ in items
                 if res.get(sid, {}).get("image", 0) >= VETO and not det.get(f"{sid}/image", {}).get("accepted") and sid not in redo]
        open(p(f"qc_block_{book}.txt"), "w").write(",".join(block))
    usd = sum(PRICE.get(k, (0, 0))[0] * v[0] / 1e6 + PRICE.get(k, (0, 0))[1] * v[1] / 1e6 for k, v in usage.items())
    if not quiet or redo:
        say(f"{kind} 质检完成：需重做 {len(redo)} 个{('（' + ','.join(redo) + '）') if redo else ''}；质检累计约 {usd:.2f} 美元")
    if not quiet:
        for a in admin: say("  需管理员处理：", a)
    jsave(p(f"qc_admin_{book}_{kind}.json"), admin)     # 制作端把它带到管理台（需抽查）
    return redo


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("images", "clips", "bridges"): sys.exit(__doc__)
    run(sys.argv[1], sys.argv[2])
