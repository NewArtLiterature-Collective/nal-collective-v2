"""通用模式二整本合成（BOOK=ship 等，读 <BOOK>_plan.json 的 order/joins/bridge_after/clip_picks）。由 compose_full.py 改写：画面跟旁白走、分场配乐、字幕、片尾说明。

python3 compose_full.py zh   [--stills t1 t2 ...] [--scenes 1,2]   中文柔和女声版
python3 compose_full.py en   ...                                   英文深沉男声版
渲染按场次分段（seg_full/<语言>/s<N>.mp4），改一场只需重渲那一场，最后无损拼接再混音。
"""
import sys, os, json, subprocess, math
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.environ.get("ANIM_WORK") or os.path.dirname(os.path.abspath(__file__))   # 服务器上由 ANIM_WORK 指定工作目录
UP = os.environ.get("ANIM_WORK") or "/mnt/user-data/uploads/qitian_i2v_test"
W, H, FPS, SR = 1920, 1080, 24, 48000
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc"
BOOK = os.environ.get("BOOK", "ship")                     # 书名代号：ship_plan.json、narration_ship.json、out_ship、out_audio_ship
PLAN = json.load(open(os.path.join(HERE, f"{BOOK}_plan.json"), encoding="utf-8"))
_NJ = json.load(open(os.path.join(HERE, f"narration_{BOOK}.json"), encoding="utf-8"))
NARR = _NJ["lines"]
NARR_SOURCE = _NJ.get("source", "book")          # 旁白来源：book 朗读书中文字 / ai / user / none
FULL = UP + "/" + PLAN["out_dir"]
AUD = UP + f"/out_audio_{BOOK}"
# 旁白默认用千问（2026-12-26 定），放在 out_audio_<BOOK>_cn；TTS=foreign 时改用 Gemini 旁白。配乐始终在 out_audio_<BOOK>/music
TTS = os.environ.get("TTS", "domestic" if os.path.isdir(AUD + "_cn/voice") else "foreign")
VROOT = AUD + "_cn" if TTS == "domestic" else AUD
VOICE_DIR = {l: VROOT + ("/voice/soft_female_zh" if l == "zh" else f"/voice/deep_male_{l}") for l in ("zh", "en", "fr", "es")}
TEMPO = {"zh": 0.92, "en": 1.0, "fr": 1.0, "es": 1.0} if TTS == "domestic" else {"zh": 1.10, "en": 1.06, "fr": 1.04, "es": 1.04}   # 千问中文偏快略放慢；Gemini 偏慢略加快（与《齐天小圣》两版一致）
SEG = f"seg_{BOOK}"
GAP, LEAD, PRELAP, SPILL, KMAX = 0.4, 0.3, 1.0, 2.0, 2.0
MODE1 = PLAN.get("mode") == 1

def pick_path(sid, kind="clip"):
    picks = PLAN["clip_picks"] if kind == "clip" else PLAN.get("bridge_picks", {})
    m = picks.get(sid)
    if m is None: return None, None
    if m.endswith("_t2"): return f"{FULL}/{sid}_{m[:-3]}_t2.mp4", m[:-3]
    return f"{FULL}/{sid}_{m}.mp4", m

# ---------------------------------------------------------------- 时间线：镜头顺序
def timeline():
    """按分镜文件的 order（每场镜头）、joins（镜头接法）、bridge_after（场间过渡）排时间线。"""
    segs = []
    def add(sid, path, model, scene, join="dissolve", **kw):
        if path and os.path.exists(path):
            # 模式一整本只有一场：配乐按场（mscene），旁白与画面的对齐按页（scene 取每页自己的编号），免得长旁白一页页往后拖
            segs.append(dict(id=sid, path=path, speed=0.8 if model == "wan" else 1.0, mscene=scene,
                             scene=(len(segs) + 1) if MODE1 else scene, join=join, **kw))
            return True
        return False
    order, joins, ba = PLAN["order"], PLAN.get("joins", {}), PLAN.get("bridge_after", {})
    scenes = sorted(int(k) for k in order)
    pending_match = False
    for sc in scenes:
        for i, sid in enumerate(order[str(sc)]):
            p, m = pick_path(sid)
            j = "match" if pending_match else ("cut" if (i == 0 and sc != scenes[0]) else joins.get(sid, "dissolve"))
            last = sc == scenes[-1] and i == len(order[str(sc)]) - 1
            ok = add(sid, p, m, sc, j, **({"iris_out": True} if last else {}))
            if ok: pending_match = False
        b = ba.get(str(sc))
        if b:
            bp = pick_path(b, "bridge")
            if bp[0] and add(b, bp[0], bp[1], sc, "match"): pending_match = True
            elif segs: segs[-1]["fade_out_long"] = True
        elif segs and sc != scenes[-1]: segs[-1]["fade_out_long"] = True     # 两场不相连、没写过渡：较长的淡入淡出，不硬切
    return segs

# ---------------------------------------------------------------- 画面读取
class Clip:
    def __init__(self, d):
        self.__dict__.update(d)
        self.cap = cv2.VideoCapture(self.path); self.fps = self.cap.get(5); self.n = int(self.cap.get(7))
        self.D0 = self.n / self.fps / self.speed; self.D = self.D0; self.idx = -1; self.buf = {}
        self.patch = None
        if hasattr(self, "patch_img") and self.__dict__.get("patch_img"):
            img_path, (x0, y0, x1, y1) = self.patch_img
            img = cv2.resize(cv2.imread(img_path), (W, H), interpolation=cv2.INTER_AREA)
            X0, Y0, X1, Y1 = int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)
            a = np.zeros((Y1 - Y0, X1 - X0), np.float32); a[20:, 20:] = 1
            a = cv2.GaussianBlur(a, (41, 41), 0)[..., None]
            self.patch = (img[Y0:Y1, X0:X1].astype(np.float32), a, (Y0, Y1, X0, X1))
        if self.__dict__.get("patch_arr") is not None: self.patch = self.patch_arr
    def _frame(self, i):
        while self.idx < i:
            ok, f = self.cap.read()
            if not ok: break
            self.idx += 1
            if hasattr(self, "crop") and self.__dict__.get("crop"):
                x0, y0, x1, y1 = self.crop; h, w = f.shape[:2]
                f = f[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
                # 保持 16:9：按宽裁后再取中间高度
                th = int(f.shape[1] * 9 / 16); oy = (f.shape[0] - th) // 2; f = f[oy:oy + th]
            f = cv2.resize(f, (W, H), interpolation=cv2.INTER_LANCZOS4)
            f = cv2.addWeighted(f, 1.3, cv2.GaussianBlur(f, (0, 0), 1.2), -0.3, 0)
            self.buf[self.idx] = f
            for k in [k for k in self.buf if k < self.idx - 2]: del self.buf[k]
        return self.buf.get(i, self.buf[max(self.buf)])
    def at(self, t):
        pos = min(t * self.speed * self.fps, self.n - 1.0)
        i0 = int(pos); i1 = min(i0 + 1, self.n - 1); a = pos - i0
        f0 = self._frame(i1) if i1 > self.idx else None
        f0 = self.buf.get(i0, self._frame(i0)); f1 = self.buf.get(i1, f0)
        f = f0 if a < 0.04 else cv2.addWeighted(f0, 1 - a, f1, a, 0)
        if self.patch is not None:
            img, al, (y0, y1, x0, x1) = self.patch
            f = f.copy(); r = f[y0:y1, x0:x1]
            f[y0:y1, x0:x1] = (r * (1 - al) + img * al).astype(np.uint8)
        return f

# ---------------------------------------------------------------- 声音
def load_line(path, lang):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-af",
                          "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                          "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                          f"atempo={TEMPO[lang]},aresample={SR}", "-ac", "1", "-f", "f32le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, np.float32).copy()
    return a * (0.10 / (np.sqrt(np.mean(a ** 2)) + 1e-9))

CAPS = [bool(l.get("caption")) for l in NARR]     # 画面文字：不提前进场（旁白可以压在上一镜头的尾巴上，字幕不行）


def place(segs, lines_audio, anchors, ks):
    """给定每个镜头的放慢倍数，排出镜头起点和每句台词的开口时间（台词可顺延到后面的镜头）。"""
    starts, seg_start, joins, t_seg, t_voice = [None] * len(lines_audio), [], [], 0.0, 0.0
    for si, s in enumerate(segs):
        jd = {"cut": 0, "match": 4 / 24, "dissolve": 0.35}[s["join"]] if si else 0
        if si and segs[si - 1].get("fade_out_long"): jd = 0.9
        t0 = max(0.0, t_seg - jd); seg_start.append(t0); joins.append(jd)
        for i in [i for i, a in enumerate(anchors) if a == si]:
            pre = 0 if (i < len(CAPS) and CAPS[i]) else PRELAP
            st = max(t0 + max(LEAD, jd + 0.2) if pre == 0 else t0 + LEAD - (pre if i else 0), (t_voice + GAP) if i else 0.8)
            starts[i] = st; t_voice = st + len(lines_audio[i]) / SR
        t_seg = t0 + s["clip"].D0 * ks[si]
    return starts, seg_start, joins, t_seg

def plan(segs, lines_audio, anchors):
    """按整场分配放慢：每个镜头先按自己的台词放慢（≤KMAX）；若一场的台词说不完，
    再把本场其他镜头匀着放慢（≤KMAX）；还不够，就让本场最后一个主镜头末尾停留。过渡镜头不放慢。"""
    n = len(segs); ks = [1.0] * n
    dur = lambda i: len(lines_audio[i]) / SR
    for si in range(n):                       # 第一轮：各镜头自己的台词
        mine = [i for i, a in enumerate(anchors) if a == si]
        if mine and not segs[si]["id"].startswith("BS"):
            need = LEAD + sum(dur(i) for i in mine) + GAP * (len(mine) - 1) - SPILL
            ks[si] = min(KMAX, max(1.0, need / segs[si]["clip"].D0))
    scenes = sorted(set(s["scene"] for s in segs))
    for _ in range(80):                       # 第二轮：按顺序逐场检查，补完一场就重新排
        starts, seg_start, joins, total = place(segs, lines_audio, anchors, ks)
        changed = False
        for sc in scenes:
            if changed: break
            idx = [i for i, s in enumerate(segs) if s["scene"] == sc]
            body = [i for i in idx if not segs[i]["id"].startswith("BS")]
            lines = [i for i, a in enumerate(anchors) if segs[a]["scene"] == sc]
            if not lines or not body: continue
            v_end = max(starts[i] + dur(i) for i in lines)
            last = body[-1]
            p_end = seg_start[last] + segs[last]["clip"].D0 * ks[last]
            deficit = v_end + 0.6 - p_end
            if deficit > 0.05:
                room = [(i, (KMAX - ks[i]) * segs[i]["clip"].D0) for i in body if ks[i] < KMAX - 1e-3]
                tot = sum(r for _, r in room)
                if tot > 0.05:
                    f = min(1.0, deficit / tot)
                    for i, r in room: ks[i] += f * r / segs[i]["clip"].D0
                else:
                    ks[last] += deficit / segs[last]["clip"].D0      # 停在最后一帧
                changed = True
        if not changed: break
    starts, seg_start, joins, total = place(segs, lines_audio, anchors, ks)
    for s, k in zip(segs, ks):
        s["k"] = k; s["clip"].speed = s["speed"] / min(k, KMAX); s["clip"].D = s["clip"].D0 * k
    v_end = max((st + dur(i) for i, st in enumerate(starts)), default=0.0)     # 没有旁白时按画面总长
    return starts, seg_start, joins, max(total, v_end + 2.0) if starts else total

def read_time(text, lang):
    """画面文字的停留时间：中文每秒约 4 字、外文每秒约 2.5 词，另加 1 秒看画面，至少 2.5 秒。"""
    n = len([c for c in text if not c.isspace()]) / 4.0 if lang == "zh" else len(text.split()) / 2.5
    return max(2.5, n + 1.0)

# ---------------------------------------------------------------- 字幕
_font = ImageFont.truetype(FONT, 46, index=2); _cache = {}
def wrap(text, lang):
    if lang == "zh":
        if len(text) <= 22: return [text]
        # 在中间附近的标点处断成两行
        mid = len(text) // 2; cands = [i for i, c in enumerate(text) if c in "，。！？；：、—…" and 6 < i < len(text) - 4]
        cut = min(cands, key=lambda i: abs(i - mid)) + 1 if cands else mid
        out = [text[:cut], text[cut:]]
        return out if all(len(x) <= 30 for x in out) else [text[:len(text) // 2], text[len(text) // 2:]]
    words, lines, cur = text.split(" "), [], ""
    for w_ in words:
        if len(cur) + len(w_) + 1 > 46 and cur: lines.append(cur); cur = w_
        else: cur = (cur + " " + w_).strip()
    return lines + [cur]

def sub_layer(text, lang):
    key = (text, lang)
    if key in _cache: return _cache[key]
    lines = wrap(text, lang)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh); lh = 64; y0 = H - 70 - lh * len(lines)
    for i, ln in enumerate(lines):
        x = (W - d.textlength(ln, font=_font)) / 2; y = y0 + i * lh
        ds.text((x, y), ln, font=_font, fill=(0, 0, 0, 200), stroke_width=6, stroke_fill=(0, 0, 0, 200))
        d.text((x, y), ln, font=_font, fill=(255, 255, 255, 255))
    comp = np.array(Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)), im))
    ys = np.where(comp[..., 3].max(1) > 0)[0]; a0, a1 = ys.min(), ys.max() + 1
    rgb = comp[a0:a1, :, :3][..., ::-1].astype(np.float32); al = comp[a0:a1, :, 3:].astype(np.float32) / 255
    _cache[key] = (rgb, al, a0); return _cache[key]

AI_LINE = {"zh": "本片含 AI 生成内容", "en": "Contains AI-generated content", "fr": "Contient du contenu généré par IA",
           "es": "Contiene contenido generado por IA"}
ANIM_LINE = {"zh": "动画：绘本转动画服务 · nal-ai.org", "en": "Animation: Picture Book to Animation · nal-ai.org",
             "fr": "Animation : nal-ai.org", "es": "Animación: nal-ai.org"}


def credit_line(lang):
    """片尾署名只用订单里用户填的作者（plan.credit，由制作端写入）；没填就不写这一行（不再出现"作者待确认"）。"""
    c = PLAN.get("credit") or {}
    a, il = (c.get("author") or "").strip(), (c.get("illustrator") or "").strip()
    if not a and not il: return None
    if lang == "zh":
        return f"原作：{a}" + (f"　绘：{il}" if il and il != a else "") if a else f"绘：{il}"
    by = {"en": ("Original book by ", ", illustrated by "), "fr": ("D'après le livre de ", ", illustré par "),
          "es": ("Basado en el libro de ", ", ilustrado por ")}[lang]
    return (by[0] + a + (by[1] + il if il and il != a else "")) if a else by[1].strip(", ").capitalize() + " " + il


def card_lines(lang):
    ec = PLAN.get("end_card", {}).get(lang) or []          # 只取第一行片名（译文由 translate.py 写进 plan.end_card）
    title = (ec[0] if ec else "") or _NJ.get("title") or PLAN.get("title", "")
    return [title] + [x for x in (credit_line(lang), ANIM_LINE[lang], AI_LINE[lang]) if x]


END_CARD = {l: card_lines(l) for l in ("zh", "en", "fr", "es")}
def end_card(lang):
    im = Image.new("RGB", (W, H), (12, 10, 10)); d = ImageDraw.Draw(im)
    big = ImageFont.truetype(FONT, 72, index=2); small = ImageFont.truetype(FONT, 38, index=2)
    y = 360
    for i, t in enumerate(END_CARD[lang]):
        f = big if i == 0 else small
        d.text(((W - d.textlength(t, font=f)) / 2, y), t, font=f, fill=(240, 232, 220) if i == 0 else (200, 190, 180))
        y += 130 if i == 0 else 70
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)

# ---------------------------------------------------------------- 组装
def build(lang):
    segs = timeline()
    for s in segs: s["clip"] = Clip({k: v for k, v in s.items() if k not in ("clip",)})
    ids = [s["id"] for s in segs]
    anchors = [ids.index(l["shot"]) for l in NARR]
    # 无字绘本没有旁白：不读声音目录（不存在），只配乐。画面文字（caption，不配音的订单）不读录音，
    # 用一段等长的静音占位，按阅读时间排进时间线：镜头放慢、整场顺延的规则与旁白完全一样
    voiced = [l for l in NARR if not l.get("caption")]
    byno = {int(f[:2]): f for f in os.listdir(VOICE_DIR[lang]) if f.endswith(".wav") and f[:2].isdigit()} if voiced else {}
    la = [np.zeros(int(read_time(l[lang], lang) * SR), np.float32) if l.get("caption")
          else load_line(os.path.join(VOICE_DIR[lang], byno[l["file_no"]]), lang) for l in NARR]
    starts, seg_start, joins, total = plan(segs, la, anchors)
    ends = [st + len(a) / SR for st, a in zip(starts, la)]
    subs = []
    for i, (st, en) in enumerate(zip(starts, ends)):
        if i == 0 and NARR[0].get("title"): continue           # 片名已在画面上
        if MODE1 and lang == "zh" and NARR_SOURCE == "book": continue   # 模式一原页上已有这句中文，不再叠中文字幕
        subs.append((st - 0.15, en + 0.35, NARR[i][lang]))
    END = 5.0
    caption = [bool(l.get("caption")) for l in NARR]
    return dict(segs=segs, seg_start=seg_start, joins=joins, total=total, END=END, starts=starts, ends=ends, la=la, subs=subs,
                caption=caption)

def frame_at(B, T, lang):
    segs, ss = B["segs"], B["seg_start"]
    if T >= B["total"]:
        if "card" not in B: B["card"] = end_card(lang)
        a = min(1.0, (T - B["total"]) / 0.8, max(0.0, (B["total"] + B["END"] - T) / 0.8))
        return (B["card"] * a).astype(np.uint8)
    fr = None
    for i, s in enumerate(segs):
        t0 = ss[i]; t1 = t0 + s["clip"].D
        if t0 <= T < t1 or (i == len(segs) - 1 and T >= t0):
            f = s["clip"].at(min(T - t0, s["clip"].D - 1e-3))
            if fr is None: fr = f
            else:
                d = B["joins"][i]; p = min(1.0, (T - t0) / d) if d > 0 else 1.0
                p = p * p * (3 - 2 * p); fr = cv2.addWeighted(fr, 1 - p, f, p, 0)
    if fr is None: fr = np.zeros((H, W, 3), np.uint8)
    last = segs[-1]
    if last.get("iris_out"):                                     # 片尾圈出
        te = B["total"] - T
        if te < 2.2:
            r = max(0.0, te / 2.2) * math.hypot(W, H) / 2
            m = np.zeros((H, W), np.uint8); cv2.circle(m, (int(W * 0.42), int(H * 0.62)), int(r), 255, -1, cv2.LINE_AA)
            fr = (fr * (m[..., None] / 255.0)).astype(np.uint8)
    for a0, a1, text in B["subs"]:
        if a0 <= T < a1:
            alpha = min(1, (T - a0) / 0.25, (a1 - T) / 0.25)
            rgb, al, y0 = sub_layer(text, lang); al = al * alpha; y1 = y0 + al.shape[0]
            fr[y0:y1] = (fr[y0:y1] * (1 - al) + rgb * al).astype(np.uint8)
    if T < 1.0: fr = (fr * T).astype(np.uint8)
    return fr

def mix_audio(B, lang, out):
    total = B["total"] + B["END"]; N = int(total * SR)
    voice = np.zeros(N, np.float32)
    for st, a in zip(B["starts"], B["la"]):
        i = int(st * SR); voice[i:i + len(a)] += a[:max(0, N - i)]
    mus = np.zeros((N, 2), np.float32)
    segs, ss = B["segs"], B["seg_start"]
    scenes = sorted(set(s["mscene"] for s in segs))
    for sc in scenes:
        idx = [i for i, s in enumerate(segs) if s["mscene"] == sc]
        a = ss[idx[0]]; b = ss[idx[-1]] + segs[idx[-1]]["clip"].D
        if sc == scenes[-1]: b = total
        path = f"{AUD}/music/ms{sc}.mp3"
        mdur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                    capture_output=True, text=True).stdout)
        L = b - a + 2.0
        tempo = mdur / L
        af = f"rubberband=tempo={tempo:.4f}," if tempo < 0.97 else ""     # 偏短才拉长，偏长就截断
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-af", f"{af}aresample={SR}", "-ac", "2", "-f", "f32le", "-"],
                             capture_output=True).stdout
        m = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
        n = int(L * SR); m = m[:n]
        if len(m) < n: m = np.vstack([m, np.zeros((n - len(m), 2), np.float32)])
        m *= 0.06 / (np.sqrt(np.mean(m ** 2)) + 1e-9)
        fi, fo = int(1.5 * SR), int(2.5 * SR)
        env = np.ones(n, np.float32); env[:fi] = np.linspace(0, 1, fi); env[-fo:] = np.linspace(1, 0, fo)
        i0 = int(max(0, a - 1.0) * SR); seg = (m * env[:, None])[:max(0, N - i0)]
        mus[i0:i0 + len(seg)] += seg
    duck = np.ones(N, np.float32)
    for st, en, cap in zip(B["starts"], B["ends"], B.get("caption") or [False] * len(B["starts"])):
        if cap: continue                     # 画面文字没有人声，配乐不压低
        duck[int((st - 0.3) * SR):int((en + 0.4) * SR)] = 0.38
    k = int(0.35 * SR); duck = np.convolve(duck, np.ones(k, np.float32) / k, mode="same")
    endfade = np.ones(N, np.float32); e0 = int(B["total"] * SR); duck[e0:] *= np.linspace(1, 0, N - e0)
    mix = mus * duck[:, None] + voice[:, None]
    mix = np.clip(mix / max(1.0, np.abs(mix).max() / 0.95), -1, 1)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", str(SR), out], input=mix.astype(np.float32).tobytes())

def render_range(B, lang, a, b, out):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out],
                         stdin=subprocess.PIPE)
    for i in range(a, b):
        p.stdin.write(cv2.cvtColor(frame_at(B, i / FPS, lang), cv2.COLOR_BGR2RGB).tobytes())
    p.stdin.close(); p.wait()

def main():
    lang = sys.argv[1]; args = sys.argv[2:]
    B = build(lang)
    od = os.path.join(HERE, SEG, lang); os.makedirs(od, exist_ok=True)
    total = B["total"] + B["END"]
    print(f"{lang}: 成片 {total:.1f} 秒（{total / 60:.1f} 分钟），{len(B['segs'])} 个镜头")
    if "--report" in args:
        for s, t0 in zip(B["segs"], B["seg_start"]):
            print(f"  {t0:7.1f}s  第{s['scene']}场 {s['id']:8s} {s['clip'].D:5.1f}s  放慢 {s['k']:.2f}")
        return
    if "--stills" in args:
        ts = [float(x) for x in args[args.index("--stills") + 1:]]
        for T in sorted(ts):
            cv2.imwrite(f"{od}/still_{T:07.2f}.jpg", frame_at(B, T, lang), [cv2.IMWRITE_JPEG_QUALITY, 82])
        return
    if "--audio" in args:
        mix_audio(B, lang, f"{od}/audio.wav"); return
    if "--part" in args:                       # --part i n：把整片均分成 n 段，渲染第 i 段
        i, n = int(args[args.index("--part") + 1]), int(args[args.index("--part") + 2])
        nf = int(total * FPS); a, b = nf * i // n, nf * (i + 1) // n
        render_range(B, lang, a, b, f"{od}/part{i:02d}.mp4"); return

if __name__ == "__main__":
    main()
