#!/usr/bin/env python3
"""
《齐天小圣》图生视频对比测试：Wan 3.0（阿里云百炼）vs Gemini Omni 1.2 Flash（Google）

只用 Python 标准库（3.8+），不需要 pip 安装任何包。

用法：
  export DASHSCOPE_API_KEY=...      # 百炼 API Key
  export GEMINI_API_KEY=...         # Gemini API Key
  python3 run_i2v.py --dry-run      # 只检查配置和请求体，不花钱
  python3 run_i2v.py                # 4 个镜头 × 2 家，共 8 段
  python3 run_i2v.py --models wan --shots S2_papapa   # 只跑一部分

可选环境变量：
  I2V_DASHSCOPE_BASE_URL 默认 https://dashscope.aliyuncs.com/api/v1（北京）
                       新加坡：https://dashscope-intl.aliyuncs.com/api/v1
                       业务空间专属域名：https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1
  I2V_WAN_MODEL        默认 wan3.0-video
  I2V_GEMINI_MODEL     默认 gemini-omni-1.2-flash
  I2V_FRAME_BASE_URL   如果百炼不接受 base64 首帧，把 frames/ 里的图片放到公网（如 R2），
                       在这里填目录 URL（末尾带 /），脚本会改用 URL 传图。

输出：
  out/<镜头>_<模型>.mp4      生成的视频
  out/logs/<镜头>_<模型>.json 每次请求与返回的原始记录（排错用）
已经生成过的会自动跳过，可以放心重跑。
"""
import re, argparse, base64, json, os, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, wait as fwait
import threading

HERE = os.environ.get("ANIM_WORK") or os.path.dirname(os.path.abspath(__file__))   # 服务器上由 ANIM_WORK 指定工作目录
FRAMES = os.path.join(HERE, "frames")
PLAN = {}   # 整本模式下：id -> {duration, en, zh}
OUT = os.path.join(HERE, "out")
LOGS = os.path.join(OUT, "logs")

DURATION = 5          # 秒
SEED = 20261224

STYLE_EN = (
    "Animate this existing children's picture-book illustration. Preserve exactly the hand-painted gouache "
    "style, dry-brush texture, colours, line work and character design of the first frame; it must still look "
    "like the same painting, now moving, like high-quality hand-drawn 2D animation. Locked-off static camera: "
    "no zoom, no pan, no cuts, no change of framing. Do not add, remove or redraw any characters, and keep all "
    "Chinese text and calligraphy exactly as it is. No dialogue, no music."
)
RES = os.environ.get("VIDEO_RES", "720p").lower()     # 视频分辨率：720p（标准）/ 1080p（高清版，订单选）
assert RES in ("720p", "1080p"), f"VIDEO_RES 只能是 720p 或 1080p：{RES}"

STYLE_ZH = (
    "让这幅儿童绘本插画动起来。严格保持首帧的手绘水粉画风、干笔触质感、配色、线条和角色造型，看起来仍是同一幅画，"
    "只是动了起来，像高质量的手绘二维动画。镜头完全固定：不推拉、不平移、不切镜头、构图不变。不要增加、删除或重画任何角色，"
    "画面中所有中文文字和书法字保持原样不变。无对白，无音乐。"
)

SHOTS = {
    "S1_cover": {
        "en": "The big boy in the yellow Monkey King costume keeps his hand at his brow in the classic shading-eyes "
              "pose and scans slowly from side to side, then blinks twice with a determined look. The mint-outlined "
              "red clouds behind him drift and curl gently. The small Monkey King boy on the left does one quick "
              "somersault in mid-air and lands back in the same spot. The red background and the black calligraphy "
              "title stay completely still.",
        "zh": "穿黄色美猴王戏服的大男孩保持手搭凉棚的经典动作，慢慢左右张望，然后坚定地眨两下眼。他身后浅绿描边的红色祥云"
              "缓缓飘动、卷曲。左边的小猴子在空中利落地翻一个筋斗，落回原处。红色背景和黑色书法标题完全静止。",
    },
    "S2_papapa": {
        "en": "The boy throws three quick, rhythmic punches in place, snapping back to his stance after each one; his "
              "sleeves and the pompoms on his cap bounce with every strike; the warm orange glow behind him pulses on "
              "each punch and the hand-drawn yellow zigzag lines flicker. The handwritten text stays unchanged.",
        "zh": "男孩原地有节奏地快速打出三拳，每一拳后迅速收回成架势；袖子和帽子上的小绒球随每一拳弹动；身后暖橙色的光晕"
              "随出拳一明一暗地跳动，手绘的黄色闪电线条闪烁。手写的文字保持不变。",
    },
    "S3_night": {
        "en": "The boy floats above the dark water holding his martial-arts pose, rising and sinking very slightly; "
              "his reflection in the water ripples softly with slow expanding rings beneath his feet; the stars "
              "twinkle; the pale-blue cloud patterns drift slowly; the willow branches at both edges sway gently in "
              "the night breeze. The small white text stays unchanged.",
        "zh": "男孩保持武术架势悬浮在深色水面上方，极轻微地上下浮动；脚下的水中倒影随着缓缓扩散的涟漪轻轻荡漾；星星闪烁；"
              "淡蓝色的云纹慢慢飘移；两侧的柳枝在夜风中轻轻摇摆。白色小字保持不变。",
    },
    "S4_punch": {
        "en": "Close-up. The boy draws his fist back slightly and then punches forward hard to the right; his fierce "
              "eyes stay fixed; the fur texture of his costume and the dust behind his arm blow back with the force "
              "of the punch; the warm yellow background shimmers softly. The small black text stays unchanged.",
        "zh": "特写。男孩把拳头微微收回，然后用力向右前方打出；凶猛的眼神始终不变；戏服的毛绒质感和手臂后方的尘雾随出拳的"
              "力道向后飘散；暖黄色背景轻微闪动。黑色小字保持不变。",
    },
}

# ----------------------------------------------------------------- helpers
def http(method, url, headers=None, body=None, timeout=120, tries=4):
    throttled = 0
    for i in range(tries + 6):
        try:
            st, raw, ct = _http(method, url, headers, body, timeout)
            if st == 429 and throttled < 6:          # 限流（百炼个人账号并发低）：等一会儿再试，最多 6 次
                throttled += 1; wait = 15 * throttled
                say(f"被限流（429），{wait} 秒后重试 {throttled}/6：{url.split('?')[0][:60]}")
                time.sleep(wait); continue
            return st, raw, ct
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            if isinstance(e, urllib.error.HTTPError) or i == tries - 1:
                raise
            say(f"网络错误（{e}），{5 * (i + 1)} 秒后重试 {i + 1}/{tries - 1}：{url.split('?')[0][:80]}")
            time.sleep(5 * (i + 1))

def _http(method, url, headers=None, body=None, timeout=120):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            return r.status, raw, ctype
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "")

def as_json(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {"_raw": raw[:2000].decode("utf-8", "replace")}

def find_key(obj, pred):
    """递归查找第一个满足 pred(key, value) 的值。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if pred(k, v):
                return v
        for v in obj.values():
            r = find_key(v, pred)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, pred)
            if r is not None:
                return r
    return None

def download(url, path, headers=None):
    """先写 .part，下完再改名：中途断了不会留下半截文件（重跑时会被当成"已存在"跳过，质检也会读到半截）。"""
    req = urllib.request.Request(url, headers=headers or {})
    tmp = path + ".part"
    with urllib.request.urlopen(req, timeout=600) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    os.replace(tmp, path)


def write_b64(path, val):
    tmp = path + ".part"
    with open(tmp, "wb") as f: f.write(base64.b64decode(val))
    os.replace(tmp, path)

class Log:
    def __init__(self, name):
        self.path = os.path.join(LOGS, name + ".json")
        self.items = []
    def add(self, what, obj):
        if isinstance(obj, dict):
            obj = json.loads(json.dumps(obj))  # copy
            strip_b64(obj)
        self.items.append({"t": time.strftime("%H:%M:%S"), "what": what, "data": obj})
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)

def strip_b64(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, str) and (len(v) > 2000 or (len(v) > 400 and k in ("data", "url", "img_url"))):
                o[k] = v[:60] + f"...<{len(v)} chars>"
            else:
                strip_b64(v)
    elif isinstance(o, list):
        for v in o:
            strip_b64(v)

def shot_duration(shot):
    return int(PLAN.get(shot, {}).get("duration", DURATION))

def shot_text(shot, lang):
    d = PLAN.get(shot) or SHOTS[shot]
    return d.get(lang) or d.get("en") or d.get("zh")

def frame_b64(shot):
    shot = shot.split("~")[0]
    with open(os.path.join(FRAMES, shot + ".jpg"), "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")

def say(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)

# ----------------------------------------------------------------- Wan 3.0
def dashscope_base():
    """优先 I2V_DASHSCOPE_BASE_URL；否则从 .env 里已有的 DASHSCOPE_BASE_URL 推断同一地区的域名。"""
    v = os.environ.get("I2V_DASHSCOPE_BASE_URL")
    if v:
        return v.rstrip("/"), "I2V_DASHSCOPE_BASE_URL"
    other = os.environ.get("DASHSCOPE_BASE_URL", "")
    if other.startswith("http"):
        from urllib.parse import urlparse
        u = urlparse(other)
        return f"{u.scheme}://{u.netloc}/api/v1", f"由 DASHSCOPE_BASE_URL 的域名 {u.netloc} 推断"
    return "https://dashscope.aliyuncs.com/api/v1", "默认（北京）"

def region_of(base):
    return "intl-singapore" if ("dashscope-intl" in base or "ap-southeast-1" in base) else ("cn-beijing" if "aliyuncs.com" in base else base)


def video_key_base():
    """视频（HappyWan、Wan）用的账号：VIDEO_DASHSCOPE_API_KEY + VIDEO_DASHSCOPE_BASE_URL（如国际站新加坡业务空间
    https://<业务空间ID>.ap-southeast-1.maas.aliyuncs.com/api/v1）；没配就沿用改图、旁白、质检同一个账号。
    这样视频可以单独搬到国际站，改图、旁白、质检继续用国内账号（Token Plan、节省计划）。"""
    vkey = os.environ.get("VIDEO_DASHSCOPE_API_KEY")
    if vkey:          # 只有填了视频 Key 才用视频域名，免得国内 Key 打到新加坡
        return vkey, (os.environ.get("VIDEO_DASHSCOPE_BASE_URL") or "").rstrip("/") or dashscope_base()[0]
    return os.environ.get("I2V_DASHSCOPE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY"), dashscope_base()[0]


def wan_body(shot, with_audio_flag=True):
    base_url = os.environ.get("I2V_FRAME_BASE_URL")
    base_shot, take = split_take(shot)
    url = (base_url + base_shot + ".jpg") if base_url else "data:image/jpeg;base64," + frame_b64(base_shot)
    params = {"resolution": RES.upper(), "ratio": "adaptive", "duration": shot_duration(base_shot),
              "prompt_extend": False, "seed": SEED + take}
    if with_audio_flag:
        params["audio"] = False
    return {
        "model": os.environ.get("I2V_WAN_MODEL", "wan3.0-video"),
        "input": {"prompt": shot_text(base_shot, "zh") + STYLE_ZH,
                  "media": [{"type": "first_frame", "url": url}]},
        "parameters": params,
    }

def split_take(shot):
    if "~" in shot:
        b, t = shot.split("~"); return b, int(t)
    return shot, 1

def out_name(shot, model):
    b, t = split_take(shot)
    return f"{b}_{model}" + (f"_t{t}" if t > 1 else "")

def run_wan(shot, dry):
    name = out_name(shot, "wan")
    dst = os.path.join(OUT, name + ".mp4")
    if os.path.exists(dst):
        say(name, "已存在，跳过"); return dst
    key, base = video_key_base()
    body = wan_body(shot)
    if dry:
        say(name, "dry-run 请求体大小", len(json.dumps(body)) // 1024, "KB；Key", "已设置" if key else "未设置！")
        return None
    if not key:
        raise RuntimeError("缺少 DASHSCOPE_API_KEY")
    log = Log(name); log.add("region", {"base_url": base, "region": region_of(base)})
    hdr = {"Authorization": "Bearer " + key, "Content-Type": "application/json", "X-DashScope-Async": "enable"}
    st, raw, _ = http("POST", base + "/services/aigc/video-generation/video-synthesis", hdr, body)
    resp = as_json(raw); log.add(f"create {st}", resp)
    if st == 400 and "audio" in json.dumps(resp).lower():
        say(name, "服务端不认 audio 参数，去掉后重试")
        body = wan_body(shot, with_audio_flag=False)
        st, raw, _ = http("POST", base + "/services/aigc/video-generation/video-synthesis", hdr, body)
        resp = as_json(raw); log.add(f"create-retry {st}", resp)
    if st != 200:
        hint = ""
        if "url" in json.dumps(resp).lower() or "image" in json.dumps(resp).lower():
            hint = "（如果是首帧图片被拒：把 frames/ 上传到公网并设置 I2V_FRAME_BASE_URL）"
        raise RuntimeError(f"创建任务失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:500]} {hint}")
    task_id = find_key(resp, lambda k, v: k == "task_id")
    say(name, "任务已提交", task_id)
    t0 = time.time()
    while True:
        time.sleep(15)
        st, raw, _ = http("GET", f"{base}/tasks/{task_id}", {"Authorization": "Bearer " + key})
        resp = as_json(raw)
        status = find_key(resp, lambda k, v: k == "task_status") or "?"
        if status in ("SUCCEEDED", "FAILED", "CANCELED", "UNKNOWN"):
            log.add(f"final {st}", resp); break
        say(name, status, f"{int(time.time() - t0)}s")
        if time.time() - t0 > 1800:
            log.add("timeout", resp); raise RuntimeError("等待超过 30 分钟")
    if status != "SUCCEEDED":
        raise RuntimeError(f"任务 {status}: {json.dumps(resp, ensure_ascii=False)[:500]}")
    vurl = find_key(resp, lambda k, v: k == "video_url" and isinstance(v, str)) or \
           find_key(resp, lambda k, v: isinstance(v, str) and v.startswith("http") and ".mp4" in v)
    if not vurl:
        raise RuntimeError("成功了但没找到视频地址，请看日志 " + log.path)
    download(vurl, dst)
    say(name, "完成 →", dst)
    return dst

# ----------------------------------------------------------------- Gemini Omni
GEM = "https://generativelanguage.googleapis.com/v1beta"

def gem_body(shot):
    base_shot, take = split_take(shot)
    return {
        "model": os.environ.get("I2V_GEMINI_MODEL", "gemini-omni-1.2-flash"),
        "input": [
            {"type": "image", "data": frame_b64(base_shot), "mime_type": "image/jpeg"},
            {"type": "text", "text": shot_text(base_shot, "en") + " " + STYLE_EN},
        ],
        "generation_config": {"video_config": {"task": "image_to_video"}, "seed": SEED + take},
        "response_format": {"type": "video", "duration": f"{shot_duration(base_shot)}s", "aspect_ratio": "16:9",
                            "resolution": RES, "delivery": "uri"},
    }

def gem_find_video(obj):
    """返回 ('data', base64) 或 ('uri', url)。"""
    def is_video(d):
        return isinstance(d, dict) and (str(d.get("mime_type", "")).startswith("video")
                                        or d.get("type") == "video") and ("data" in d or "uri" in d)
    def walk(o):
        if is_video(o):
            return ("data", o["data"]) if o.get("data") else ("uri", o["uri"])
        if isinstance(o, dict):
            for v in o.values():
                r = walk(v)
                if r: return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r: return r
        return None
    return walk(obj)

def run_gemini(shot, dry):
    name = out_name(shot, "gemini")
    dst = os.path.join(OUT, name + ".mp4")
    if os.path.exists(dst):
        say(name, "已存在，跳过"); return dst
    key = os.environ.get("GEMINI_API_KEY")
    body = gem_body(shot)
    if dry:
        say(name, "dry-run 请求体大小", len(json.dumps(body)) // 1024, "KB；Key", "已设置" if key else "未设置！")
        return None
    if not key:
        raise RuntimeError("缺少 GEMINI_API_KEY")
    log = Log(name)
    hdr = {"x-goog-api-key": key, "Content-Type": "application/json"}
    say(name, "已提交，Gemini 同步生成通常要 1–5 分钟……")
    st, raw, _ = http("POST", GEM + "/interactions", hdr, body, timeout=1200)
    resp = as_json(raw); log.add(f"create {st}", resp)
    if st != 200:
        raise RuntimeError(f"请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:600]}")
    iid = resp.get("id")
    t0 = time.time()
    while resp.get("status") not in (None, "completed", "failed", "cancelled") and not gem_find_video(resp):
        time.sleep(15)
        st, raw, _ = http("GET", f"{GEM}/interactions/{iid}", {"x-goog-api-key": key})
        resp = as_json(raw)
        say(name, resp.get("status"), f"{int(time.time() - t0)}s")
        if time.time() - t0 > 1800:
            log.add("timeout", resp); raise RuntimeError("等待超过 30 分钟")
    log.add("final", resp)
    vid = gem_find_video(resp)
    if not vid and iid:  # 文档说明：之后 GET 交互会返回内联 base64
        st, raw, _ = http("GET", f"{GEM}/interactions/{iid}", {"x-goog-api-key": key}, timeout=600)
        resp = as_json(raw); log.add(f"get {st}", resp); vid = gem_find_video(resp)
    if not vid:
        raise RuntimeError("没有拿到视频，请看日志 " + log.path)
    kind, val = vid
    if kind == "data":
        write_b64(dst, val)
    else:
        file_url = val if val.startswith("http") else f"{GEM}/{val.lstrip('/')}"
        for _ in range(120):  # 等文件变为 ACTIVE
            st, raw, _ = http("GET", file_url, {"x-goog-api-key": key})
            meta = as_json(raw)
            state = find_key(meta, lambda k, v: k == "state")
            if state in (None, "ACTIVE"):
                break
            time.sleep(5)
        dl = meta.get("downloadUri") or meta.get("download_uri") or \
             (file_url + ("&" if "?" in file_url else "?") + "alt=media")
        download(dl, dst, {"x-goog-api-key": key})
    say(name, "完成 →", dst)
    return dst


# ================================================================= 模式二试点（pilot）
STYLE_MOVE_EN = (
    "Keep exactly the hand-painted gouache style, dry-brush texture, colours, line work and character designs of the "
    "given frames; it must look like the same picture book, now moving, like high-quality hand-drawn 2D animation. "
    "Follow the camera movement described, smoothly and continuously, with no cuts. Do not add or redraw characters. "
    "No dialogue, no music."
)
PILOT = {}
# 模式二：画面已去掉原书文字。模式一的“保留文字和书法”会诱导 Wan 自己写题字、盖印章，这里改为明确禁止
NO_TEXT_EN = (" The frame contains no text: do not add any writing, letters, Chinese characters, calligraphy, "
              "inscriptions, seals, stamps, signatures or watermarks.")
WAN_NEGATIVE = "文字，汉字，书法，题字，题诗，落款，印章，签名，水印，字幕，text, letters, calligraphy, seal, stamp, signature, watermark"

def img_ext(mime):
    return ".jpg" if "jpeg" in mime or "jpg" in mime else ".png"

def mime_of(path):
    return "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "image/png"

def pilot_img_path(img_id, take=None):
    """out_pilot/images 里某张图的文件：take 未指定时用 picks 里选定的版本，默认第 1 版。"""
    take = take or int(PILOT.get("picks", {}).get(img_id, 1))
    base = img_id + (f"_t{take}" if take > 1 else "")
    for ext in (".png", ".jpg"):
        p = os.path.join(OUT, "images", base + ext)
        if os.path.exists(p):
            return p
    return None

def resolve(ref):
    """'img:014R' 或 'file:frames_pilot/x.jpg' → (路径, mime)。"""
    if ref.startswith("img:"):
        p = pilot_img_path(ref[4:])
        if not p:
            raise RuntimeError(f"还没有图片 {ref}：请先运行 --stage images")
    elif ref.startswith("file:"):
        p = os.path.join(HERE, ref[5:])
        if not os.path.exists(p):
            raise RuntimeError(f"找不到文件 {p}")
    else:
        raise RuntimeError(f"无法识别的图片引用 {ref}")
    return p, mime_of(p)

def b64_of(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")

IMAGE_ENGINE = {"value": None}   # 命令行 --image-engine；None 时读分镜文件的 image_engine，默认 foreign

COMPOSE3 = ("Create a brand-new 16:9 picture-book illustration as described. Draw every named character exactly as in their "
            "reference image (face, hair, clothes, colours, proportions); use the first reference image for the drawing style, "
            "medium, line work and texture. No text, captions, watermarks or borders. ")

def style_note():
    """全书画风说明只作参考：《绣远方》国内改图时，千问把说明里写到的人物、太阳、彩点都画进了每一张（质检全部否决）。"""
    st = PILOT.get("image_style", "")
    if PILOT.get("mode") == 3:          # 模式三：按脚本用参考素材重新构图，不是在原图上延伸
        return COMPOSE3 + (f"Overall style: {st}" if st else "")
    if not st: return ""
    return ("Only extend what is already in the input image. The following book style notes are a reference for drawing style "
            "and for how characters look IF they already appear in the input image; never add any character, object, sun, "
            "colour accent or text from these notes that is not already in the input image. Style notes: " + st)

def cn_key_base():
    key = os.environ.get("I2V_DASHSCOPE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not key: raise RuntimeError("缺少 DASHSCOPE_API_KEY")
    base = dashscope_base()[0]
    reg = "cn-beijing" if "dashscope.aliyuncs.com" in base else ("intl-singapore" if "dashscope-intl" in base else base)
    return key, base, reg

def run_image_cn(job, name, inputs, take, dry):
    """国内改图：千问图像编辑（百炼 multimodal-generation 同步接口）。默认 qwen-image-3.0-pro（2.0-pro 会重画人物和画风，不用）。"""
    model = job.get("model") or os.environ.get("I2V_CN_IMAGE_MODEL", "qwen-image-3.0-pro")
    # 2.0 系列：总像素 ≤ 2048*2048，2720*1530 正好在内；edit-max：宽高各 ≤ 2048
    size = "2048*1152" if "edit" in model else "2720*1530"
    # 千问改图不带全书画风说明：它会把说明里写到的人物和图案（《绣远方》的奶奶、绣花头像、太阳）硬画进每一张，
    # 加了"只作参考"的限定也压不住；千问本来就沿用输入图的画风，只要一句通用要求即可。
    prompt = (job["prompt"] + " " + COMPOSE3) if PILOT.get("mode") == 3 else \
        job["prompt"] + (" Keep exactly the same drawing style, medium, colours, line work and texture as the input image. "
                         "Do not add any person, animal, object, sun or text that is not already in the input image.")
    body = {"model": model,
            "input": {"messages": [{"role": "user", "content":
                      [{"image": f"data:{m};base64," + b64_of(p)} for p, m in inputs] + [{"text": prompt}]}]},
            "parameters": {"n": 1, "size": size, "prompt_extend": False, "watermark": False, "seed": SEED + take}}
    if dry:
        say(name, f"dry-run 国内改图（{model}，{size}），输入 {len(inputs)} 张，请求体 {len(json.dumps(body)) // 1024} KB"); return None
    key, base, reg = cn_key_base()
    log = Log("img_" + name); log.add("request", {"model": model, "size": size, "region": reg})
    hdr = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    url = base + "/services/aigc/multimodal-generation/generation"
    st, raw, _ = http("POST", url, hdr, body, timeout=600)
    resp = as_json(raw); log.add(f"create {st}", resp)
    if st == 400 and "size" in json.dumps(resp).lower():
        say(name, "服务端不接受这个尺寸，改用默认尺寸重试"); body["parameters"].pop("size", None)
        st, raw, _ = http("POST", url, hdr, body, timeout=600)
        resp = as_json(raw); log.add(f"retry-size {st}", resp)
    if st != 200:
        raise RuntimeError(f"国内改图失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:500]}")
    iurl = find_key(resp, lambda k, v: k == "image" and isinstance(v, str) and v.startswith("http"))
    if not iurl: raise RuntimeError("没有拿到图片地址，请看日志 " + log.path)
    os.makedirs(os.path.join(OUT, "images"), exist_ok=True)
    dst = os.path.join(OUT, "images", name + ".png")
    download(iurl, dst)
    # 记下百炼临时地址（约 24 小时有效）：生成视频时直接传地址，不用把 5–7 MB 的 PNG 从海外上传
    m_ = re.search(r"Expires=(\d+)", iurl)
    with open(dst[:-4] + ".url", "w", encoding="utf-8") as f:
        f.write(iurl + "\n" + (m_.group(1) if m_ else str(int(time.time()) + 20 * 3600)))
    say(name, f"国内改图完成（{model}）→", dst)
    return dst

def run_image_job(job, take, dry):
    name = job["id"] + (f"_t{take}" if take > 1 else "")
    if pilot_img_path(job["id"], take):
        say(name, "图片已存在，跳过"); return None
    inputs = [resolve(r) for r in job["inputs"]]
    if (job.get("image_engine") or IMAGE_ENGINE["value"] or PILOT.get("image_engine", "foreign")) == "domestic":
        return run_image_cn(job, name, inputs, take, dry)
    model = os.environ.get("I2V_IMAGE_MODEL", "gemini-nano-banana-3")
    body = {"model": model,
            "input": [{"type": "text", "text": job["prompt"] + " " + style_note()}] +
                     [{"type": "image", "data": b64_of(p), "mime_type": m} for p, m in inputs],
            "response_format": {"type": "image", "aspect_ratio": "16:9", "image_size": "2K"}}
    if dry:
        say(name, f"dry-run 图片编辑（{model}），输入 {len(inputs)} 张，请求体 {len(json.dumps(body)) // 1024} KB"); return None
    key = os.environ.get("GEMINI_API_KEY")
    if not key: raise RuntimeError("缺少 GEMINI_API_KEY")
    log = Log("img_" + name)
    hdr = {"x-goog-api-key": key, "Content-Type": "application/json"}
    st, raw, _ = http("POST", GEM + "/interactions", hdr, body, timeout=600)
    resp = as_json(raw); log.add(f"create {st}", resp)
    for field in ("image_size", "aspect_ratio"):
        if st == 400 and field in json.dumps(resp):
            say(name, f"服务端不接受 {field}，去掉后重试")
            body["response_format"].pop(field, None)
            st, raw, _ = http("POST", GEM + "/interactions", hdr, body, timeout=600)
            resp = as_json(raw); log.add(f"retry-{field} {st}", resp)
    if st != 200:
        raise RuntimeError(f"图片请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:500]}")
    found = []
    def walk(o):
        if isinstance(o, dict):
            if str(o.get("mime_type", "")).startswith("image") and o.get("data"):
                found.append(o)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(resp)
    if not found:
        raise RuntimeError("没有拿到图片，请看日志 " + log.path)
    im = found[-1]
    os.makedirs(os.path.join(OUT, "images"), exist_ok=True)
    dst = os.path.join(OUT, "images", name + img_ext(im["mime_type"]))
    write_b64(dst, im["data"])
    say(name, "图片完成 →", dst)
    return dst

def run_video_job(job, model, take, dry, bridge):
    name = f"{job['id']}_{model}" + (f"_t{take}" if take > 1 else "")
    dst = os.path.join(OUT, name + ".mp4")
    if os.path.exists(dst):
        say(name, "已存在，跳过"); return dst
    frames = [resolve(job["first"])] + ([resolve(job["last"])] if job.get("last") else [])
    # 千问改图输出 PNG（5–7 MB），从海外上传到北京易超时：同名 .jpg 存在就改用 .jpg
    frames = [((p[:-4] + ".jpg"), "image/jpeg") if p.lower().endswith(".png") and os.path.exists(p[:-4] + ".jpg") else (p, m)
              for p, m in frames]
    dur = int(job.get("duration", 5))
    if len(frames) == 2: dur = min(dur, 10)
    style = STYLE_MOVE_EN if bridge else STYLE_EN
    if PILOT:   # 模式二（试点/整本）：去掉“保留中文文字和书法”，改为禁止加字
        style = style.replace(", and keep all Chinese text and calligraphy exactly as it is", "") \
                     .replace("keep all Chinese text and calligraphy exactly as it is", "") + NO_TEXT_EN
    prompt = job["prompt"] + " " + style
    if model == "gemini":
        body = {"model": os.environ.get("I2V_GEMINI_MODEL", "gemini-omni-1.2-flash"),
                "input": [{"type": "image", "data": b64_of(p), "mime_type": m} for p, m in frames] +
                         [{"type": "text", "text": prompt}],
                "generation_config": {"video_config": {"task": "image_to_video"}, "seed": SEED + take},
                "response_format": {"type": "video", "duration": f"{dur}s", "aspect_ratio": "16:9",
                                    "resolution": job.get("resolution", RES), "delivery": "uri"}}
    else:
        def media_url(p, m):
            side = os.path.splitext(p)[0] + ".url"      # 千问改图留下的临时地址，未过期就直接用
            if os.path.exists(side):
                try:
                    u, exp = open(side, encoding="utf-8").read().split()
                    if int(exp) - time.time() > 1800: return u
                except ValueError:
                    pass
            return f"data:{m};base64," + b64_of(p)
        media = [{"type": "first_frame", "url": media_url(*frames[0])}]
        if len(frames) == 2:
            media.append({"type": "last_frame", "url": media_url(*frames[1])})
        hw = model == "hwan"   # HappyWan：与 Wan 3.0 同一接口，模型名不同，默认带声音须关掉
        body = {"model": os.environ.get("I2V_HAPPYWAN_MODEL", "happywan") if hw else
                         os.environ.get("I2V_WAN_MODEL", "wan3.0-video"),
                "input": {"prompt": job.get("prompt_zh", "") + prompt, "media": media,
                          **({"negative_prompt": WAN_NEGATIVE} if PILOT else {})},
                "parameters": {"resolution": job.get("resolution", RES).upper(), "ratio": "adaptive",
                               "duration": dur, "prompt_extend": False, "seed": SEED + take,
                               **({"audio": False, "watermark": False} if hw else {})}}
    if dry:
        say(name, f"dry-run {'首尾帧过渡' if len(frames) == 2 else '图生视频'} {dur}s，请求体 {len(json.dumps(body)) // 1024} KB")
        return None
    return submit_video(name, model, body, dst)

def submit_video(name, model, body, dst):
    """把已构造好的请求体提交给对应平台并下载结果（沿用前面的轮询逻辑）。"""
    if model == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key: raise RuntimeError("缺少 GEMINI_API_KEY")
        log = Log(name); hdr = {"x-goog-api-key": key, "Content-Type": "application/json"}
        say(name, "已提交 Gemini……")
        st, raw, _ = http("POST", GEM + "/interactions", hdr, body, timeout=1200)
        resp = as_json(raw); log.add(f"create {st}", resp)
        if st != 200: raise RuntimeError(f"请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:600]}")
        iid = resp.get("id"); t0 = time.time()
        while resp.get("status") not in (None, "completed", "failed", "cancelled") and not gem_find_video(resp):
            time.sleep(15)
            st, raw, _ = http("GET", f"{GEM}/interactions/{iid}", {"x-goog-api-key": key}); resp = as_json(raw)
            if time.time() - t0 > 1800: raise RuntimeError("等待超过 30 分钟")
        log.add("final", resp)
        vid = gem_find_video(resp)
        if not vid and iid:
            st, raw, _ = http("GET", f"{GEM}/interactions/{iid}", {"x-goog-api-key": key}, timeout=600)
            resp = as_json(raw); log.add(f"get {st}", resp); vid = gem_find_video(resp)
        if not vid: raise RuntimeError("没有拿到视频，请看日志 " + log.path)
        kind, val = vid
        if kind == "data":
            write_b64(dst, val)
        else:
            file_url = val if val.startswith("http") else f"{GEM}/{val.lstrip('/')}"
            meta = {}
            for _ in range(120):
                st, raw, _ = http("GET", file_url, {"x-goog-api-key": key}); meta = as_json(raw)
                if find_key(meta, lambda k, v: k == "state") in (None, "ACTIVE"): break
                time.sleep(5)
            dl = meta.get("downloadUri") or meta.get("download_uri") or (file_url + ("&" if "?" in file_url else "?") + "alt=media")
            download(dl, dst, {"x-goog-api-key": key})
    else:
        key, base = video_key_base()                     # 视频账号可单独配置（见 video_key_base）
        if not key: raise RuntimeError("缺少 DASHSCOPE_API_KEY")
        log = Log(name)
        log.add("region", {"base_url": base, "region": region_of(base)})
        hdr = {"Authorization": "Bearer " + key, "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        st, raw, _ = http("POST", base + "/services/aigc/video-generation/video-synthesis", hdr, body, timeout=600)
        resp = as_json(raw); log.add(f"create {st}", resp)
        bad = json.dumps(resp).lower()
        if st == 400 and model == "hwan" and any(k in bad for k in ("negative_prompt", "seed", "prompt_extend")):
            # HappyWan 未公开是否支持这几个字段：报错里点名这几个参数时才去掉重试（余额不足等错误不重试）
            body["input"].pop("negative_prompt", None)
            for k in ("seed", "prompt_extend"): body["parameters"].pop(k, None)
            say(name, "HappyWan 拒收部分参数，去掉 negative_prompt/seed/prompt_extend 后重试")
            st, raw, _ = http("POST", base + "/services/aigc/video-generation/video-synthesis", hdr, body)
            resp = as_json(raw); log.add(f"create-retry {st}", resp)
        if st != 200: raise RuntimeError(f"创建任务失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:500]}")
        task_id = find_key(resp, lambda k, v: k == "task_id"); say(name, "Wan 任务已提交", task_id); t0 = time.time()
        while True:
            time.sleep(15)
            st, raw, _ = http("GET", f"{base}/tasks/{task_id}", {"Authorization": "Bearer " + key}); resp = as_json(raw)
            status = find_key(resp, lambda k, v: k == "task_status") or "?"
            if status in ("SUCCEEDED", "FAILED", "CANCELED", "UNKNOWN"): log.add(f"final {st}", resp); break
            if time.time() - t0 > 1800: raise RuntimeError("等待超过 30 分钟")
        if status != "SUCCEEDED": raise RuntimeError(f"任务 {status}: {json.dumps(resp, ensure_ascii=False)[:500]}")
        vurl = find_key(resp, lambda k, v: k == "video_url" and isinstance(v, str)) or \
               find_key(resp, lambda k, v: isinstance(v, str) and v.startswith("http") and ".mp4" in v)
        if not vurl: raise RuntimeError("成功了但没找到视频地址，请看日志 " + log.path)
        download(vurl, dst)
    say(name, "完成 →", dst)
    return dst

# 主镜头三种模式（2026-12-26 定）：
#   foreign 国外：只用 Gemini
#   domestic 国内：以 HappyWan 为主，Wan 3.0 为辅——分镜里标了 "action": true 的动作戏另补一版 Wan 3.0，人工二选一
#   best 择优：Gemini、Wan 3.0、HappyWan 三家都生成，人工挑选
# 2026-12-28 定案：取消择优。每个模式先只生成首选引擎，质检否决了才逐级补拍下一家（顺序见 steps.py / qc.py 的 ORDER）。
ENGINES = {"foreign": ["gemini"], "domestic": ["hwan"], "best": ["gemini"]}
ENGINE_NAMES = {"foreign": "国外模式（Gemini，被否决时补拍 HappyWan、Wan）", "domestic": "国内模式（HappyWan，被否决时补拍 Wan 3.0）",
                "best": "择优模式已取消，按国外模式处理"}
ENGINE_ALIAS = {"happywan": "domestic", "best3": "foreign", "best": "foreign"}   # 兼容旧写法
ACTION_EXTRA = {}                                           # 动作戏不再预先补拍，改为被否决时逐级补拍
def engine_models(engine, j):
    ms = list(ENGINES[engine])
    if PILOT.get("engine_order"):                       # 按画风推荐的首选引擎（pick_engine.py）
        from engines import order_of
        ms = [order_of(dict(PILOT, engine=engine))[0]]
    if j.get("action"):
        ms += [m for m in ACTION_EXTRA.get(engine, []) if m not in ms]
    return ms

def run_pilot(a):
    global OUT, LOGS
    planp = a.pilot if os.path.isabs(a.pilot) else os.path.join(HERE, a.pilot)
    PILOT.update(json.load(open(planp, encoding="utf-8")))
    OUT = os.path.join(HERE, PILOT.get("out_dir", "out_pilot")); LOGS = os.path.join(OUT, "logs")
    os.makedirs(LOGS, exist_ok=True)
    stage = a.stage or "images"
    group = {"images": "images", "clips": "clips", "bridges": "bridges"}[stage]
    items = PILOT.get(group, [])
    if a.shots:
        want = a.shots.split(","); items = [j for j in items if j["id"] in want]
    takes = range(1, a.takes + 1)
    # 主镜头模式见 ENGINES
    engine = a.engine or PILOT.get("engine", "best")
    engine = ENGINE_ALIAS.get(engine, engine)
    if engine not in ENGINES: raise SystemExit(f"--engine 只能是 {'/'.join(ENGINES)}")
    if stage != "images":
        if PILOT.get("engine_order"):
            from engines import order_of, NAMES
            say("主镜头顺序（按画风推荐）：" + " → ".join(NAMES[e] for e in order_of(dict(PILOT, engine=engine))))
        else: say(f"主镜头模式：{ENGINE_NAMES[engine]}")
    jobs = []
    for j in items:
        for t in takes:
            if stage == "images":
                jobs.append(("img", j, None, t))
            else:
                models = a.models.split(",") if a.models else j.get("models", engine_models(engine, j))
                for m in models:
                    jobs.append(("vid", j, m, t))
    gsec = sum(int(j.get("duration", 5)) for kind, j, m, t in jobs if kind == "vid" and m == "gemini")
    wsec = sum(int(j.get("duration", 5)) for kind, j, m, t in jobs if kind == "vid" and m in ("wan", "hwan"))
    imgs = sum(1 for kind, *_ in jobs if kind == "img")
    parts = [f"阶段 {stage}：{len(jobs)} 项"]
    if gsec: parts.append(f"Gemini 视频 {gsec} 秒（按 0.07 美元/秒约 {gsec * 0.07:.1f} 美元）")
    if wsec: parts.append(f"Wan/HappyWan 视频 {wsec} 秒（按百炼 {RES.upper()} 价格另计）")
    if imgs: parts.append(f"图片 {imgs} 张（约 {imgs * 0.05:.2f} 美元）")
    say("，".join(parts))
    results = {}
    # 边生成边质检（2026-12-31）：主镜头、过渡每完成一段就送质检；被否决的马上按引擎顺序补拍下一家，
    # 不用等整批生成完。质检逐个排队（qc.py 读写同一份记录），补拍和其他镜头共用同一个并发池。
    stream = stage in ("clips", "bridges") and not a.dry_run and os.environ.get("QC_STREAM", "1") != "0"
    book = os.path.basename(a.pilot)[:-len("_plan.json")] if a.pilot.endswith("_plan.json") else None
    if stream and book:
        sys.path.insert(0, HERE); import qc as QC
    else: stream = False
    by_id = {j["id"]: j for j in items}
    submitted = {(j["id"], m) for kind, j, m, t in jobs}
    futs, flock = [], threading.Lock()
    ex = ThreadPoolExecutor(max_workers=1 if a.dry_run else a.workers)
    qc_ex = ThreadPoolExecutor(max_workers=1)

    def check():
        try: redo = QC.run(stage, book, quiet=True) or []      # 边生成边质检：每完成一段查一次，汇总只在最后的 qcclips 打印
        except BaseException as e: say("边生成边质检出错（生成完后会统一再查）：", e); return
        for r in redo:
            sid, _, m = r.partition(":")
            if not m or sid not in by_id or (sid, m) in submitted: continue
            submitted.add((sid, m)); say(f"{sid} 被否决，马上补拍 {m}")
            nj = ("vid", by_id[sid], m, 1); jobs.append(nj)
            with flock: futs.append(ex.submit(go, nj))

    def go(job):
        kind, j, m, t = job
        key = (j["id"], m, t)
        try:
            r = run_image_job(j, t, a.dry_run) if kind == "img" else run_video_job(j, m, t, a.dry_run, stage == "bridges")
            results[key] = ("ok", r)
            if stream: qc_ex.submit(check)
        except Exception as e:
            results[key] = ("err", str(e)); say(f"{j['id']} {m or ''} 失败：", e)
    with flock: futs.extend(ex.submit(go, jb) for jb in list(jobs))
    while True:                                   # 补拍会追加任务：等到没有未完成的为止
        with flock: pending = [f for f in futs if not f.done()]
        if pending: fwait(pending); continue
        qc_ex.shutdown(wait=True)                 # 最后几次质检可能又追加了补拍
        with flock: pending = [f for f in futs if not f.done()]
        if not pending: break
        qc_ex = ThreadPoolExecutor(max_workers=1)
    ex.shutdown(wait=True)
    print("\n==== 汇总 ====")
    for kind, j, m, t in jobs:
        st, info = results.get((j["id"], m, t), ("err", "未运行"))
        print(f"{j['id']:<10} {(m or 'image'):<7} t{t} {'✓' if st == 'ok' else '✗'} {info or ''}")

# ----------------------------------------------------------------- .env
ALIASES = {
    "GEMINI_API_KEY": ["GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY", "GEMINI_KEY"],
    "DASHSCOPE_API_KEY": ["DASHSCOPE_API_KEY", "DASHSCOPE_KEY", "QWEN_API_KEY", "ALIBABA_API_KEY",
                          "BAILIAN_API_KEY", "ALIYUN_API_KEY", "ALI_API_KEY"],
}

def load_env(path):
    """读取 .env（KEY=VALUE 格式，支持 export 前缀、引号和 # 注释），不覆盖已有环境变量。"""
    found = []
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-16", "gbk", "latin-1"):
        try:
            text = raw.decode(enc)
            if "=" in text or ":" in text:
                break
        except Exception:
            continue
    for line in (text or "").splitlines():
        if True:
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line and ":" in line:   # 也接受 KEY: value
                line = line.replace(":", "=", 1)
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:]
            k, v = line.split("=", 1)
            k = k.strip(); v = v.strip()
            if v[:1] in "\"'" and v[-1:] == v[:1]:
                v = v[1:-1]
            elif " #" in v:
                v = v.split(" #", 1)[0].strip()
            if k and v and not os.environ.get(k):
                os.environ[k] = v
            found.append(k)
    for std, names in ALIASES.items():
        if not os.environ.get(std):
            for n in names:
                if os.environ.get(n):
                    os.environ[std] = os.environ[n]
                    say(f".env 中用 {n} 作为 {std}")
                    break
    return found

ENV_SEARCHED = []
def find_env(arg):
    if arg:
        cands = [arg]
    else:
        cands = []
        for d in (HERE, os.getcwd(), os.path.dirname(HERE)):
            for n in (".env", ".env.txt", "env", "env.txt"):
                cands.append(os.path.join(d, n))
    for c in cands:
        ENV_SEARCHED.append(c)
        if c and os.path.isfile(c):
            return c
    return None

# ----------------------------------------------------------------- main
def main():
    global FRAMES, OUT, LOGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", help="模式二试点：计划文件，如 pilot_plan.json")
    ap.add_argument("--stage", choices=["images", "clips", "bridges"], help="试点阶段：images → clips → bridges")
    ap.add_argument("--plan", help="整本模式：计划文件，如 book_plan.json（默认只用 Gemini）")
    ap.add_argument("--models", default=None, help="默认：四镜头测试 wan,gemini；整本模式 gemini")
    ap.add_argument("--engine", choices=["foreign", "domestic", "best", "happywan", "best3"], default=None,
                    help="主镜头模式：foreign 国外（Gemini）、domestic 国内（HappyWan 为主，分镜标 action:true 的动作戏另补 Wan 3.0）、best 择优（三家都生成，人工挑选）；默认读分镜文件的 engine，未写则为 best。单独补跑某一家用 --models")
    ap.add_argument("--image-engine", choices=["foreign", "domestic"], default=None,
                    help="改图：foreign 国外（Nano Banana 3）、domestic 国内（千问图像编辑）；默认读分镜文件的 image_engine，未写则为 foreign")
    ap.add_argument("--shots", default=None, help="只跑部分镜头，逗号分隔，如 P001,P017")
    ap.add_argument("--takes", type=int, default=1, help="每个镜头生成几版（换随机种子），默认 1")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--env", help=".env 文件路径；不填则依次找脚本目录、当前目录、上一级目录")
    a = ap.parse_args()
    IMAGE_ENGINE["value"] = a.image_engine
    envp = find_env(a.env)
    names = []
    if envp:
        names = load_env(envp)
        say(f"已读取 {envp}（{len(names)} 个变量）")
    elif a.env:
        sys.exit(f"找不到 .env 文件：{a.env}")
    for std in ALIASES:
        if not os.environ.get(std):
            say(f"注意：没有找到 {std}。" + (f".env 里的变量名：{', '.join(names)}" if envp
                else "也没有找到 .env 文件。查找过：" + "；".join(dict.fromkeys(ENV_SEARCHED))
                + "。请把 .env 放到脚本旁边，或用 --env 指定完整路径"))
    os.makedirs(LOGS, exist_ok=True)
    if a.pilot:
        run_pilot(a); return
    runners = {"wan": run_wan, "gemini": run_gemini}   # HappyWan 只在模式二（--pilot）里用
    if a.plan:
        planp = a.plan if os.path.isabs(a.plan) else os.path.join(HERE, a.plan)
        plan = json.load(open(planp, encoding="utf-8"))
        for sh in plan["shots"]:
            PLAN[sh["id"]] = sh
        FRAMES = os.path.join(HERE, plan.get("frames_dir", "frames_book"))
        OUT = os.path.join(HERE, "out_book"); LOGS = os.path.join(OUT, "logs")
        os.makedirs(LOGS, exist_ok=True)
        valid = list(PLAN); models = (a.models or "gemini").split(",")
    else:
        valid = list(SHOTS); models = (a.models or "wan,gemini").split(",")
    shots = a.shots.split(",") if a.shots else valid
    for sh in shots:
        if sh not in valid: sys.exit(f"未知镜头：{sh}")
    for m in models:
        if m not in runners: sys.exit(f"未知模型：{m}")
    takes = [""] + [f"~{k}" for k in range(2, a.takes + 1)]
    jobs = [(m, sh + tk) for sh in shots for tk in takes for m in models]
    secs = sum(shot_duration(split_take(j[1])[0]) for j in jobs)
    gusd = 0.104 if RES == "1080p" else 0.07
    say(f"共 {len(jobs)} 段，合计 {secs} 秒，{RES}；按 Gemini {gusd} 美元/秒估算约 {secs * gusd:.1f} 美元")
    say("Wan 模型:", os.environ.get("I2V_WAN_MODEL", "wan3.0-video"),
        "| 接口:", "%s（%s）" % dashscope_base(),
        "| Key:", "已找到" if os.environ.get("DASHSCOPE_API_KEY") else "未找到")
    say("Gemini 模型:", os.environ.get("I2V_GEMINI_MODEL", "gemini-omni-1.2-flash"),
        "| Key:", "已找到" if os.environ.get("GEMINI_API_KEY") else "未找到")
    results = {}
    def go(job):
        m, s = job
        try:
            results[job] = ("ok", runners[m](s, a.dry_run))
        except Exception as e:
            results[job] = ("err", str(e))
            say(f"{s}_{m} 失败：", e)
    with ThreadPoolExecutor(max_workers=1 if a.dry_run else a.workers) as ex:
        list(ex.map(go, jobs))
    print("\n==== 汇总 ====")
    for job in jobs:
        st, info = results.get(job, ("err", "未运行"))
        print(f"{job[1]:<12} {job[0]:<7} {'✓' if st == 'ok' else '✗'} {info or ''}")
    bad = [j for j in jobs if results.get(j, ("err",))[0] != "ok"]
    if bad and not a.dry_run:
        print(f"\n{len(bad)} 段失败，直接重跑同一条命令即可（已完成的会跳过）。")

if __name__ == "__main__":
    main()
