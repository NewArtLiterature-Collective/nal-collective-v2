"""声音生成：旁白样音（多种声音 × 多语言）+ 自动配乐。只用 Python 标准库。

用法：
  python3 run_audio.py --dry-run                 # 检查 Key 和请求，不花钱
  python3 run_audio.py                           # 默认：中文 4 种声音 + 英/法/西各 1 种 + 配乐 2 版
  python3 run_audio.py --voices soft_female,child --langs zh,en
  python3 run_audio.py --stage music --takes 3   # 只做配乐
输出：out_audio/voice/<声音>_<语言>/NN_<角色>.wav，out_audio/music/m1.mp3 …
旁白稿在 narration_s6.json（第 6 场，中/英/法/西）。外文为初译，需译者审定。
"""
import argparse, base64, json, os, struct, sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_i2v as R

HERE = os.environ.get("ANIM_WORK") or os.path.dirname(os.path.abspath(__file__))   # 服务器上由 ANIM_WORK 指定工作目录
OUT = os.path.join(HERE, "out_audio")
GEM = "https://generativelanguage.googleapis.com/v1beta"
FORCE = False

LANG_NAME = {"zh": "Mandarin Chinese (standard Putonghua)", "en": "English", "fr": "French", "es": "Spanish"}

# 旁白声音（Gemini 预置声音 + 语气指示）。性别按 Google 文档的声音描述选定。
VOICES = {
    "soft_female": {"voice": "Sulafat", "label": "柔和女声", "zh": "用温柔、舒缓，像给小朋友讲睡前故事的语气说", "en": "Say gently and soothingly, like a bedtime story for young children",
                    "style": "a gentle, warm female storyteller reading a bedtime picture book to young children; soft and soothing"},
    "deep_male":   {"voice": "Algenib", "label": "深沉男声", "zh": "用低沉、稳重、语速稍慢的语气说", "en": "Say in a deep, calm, slightly slow voice",
                    "style": "a deep, calm, resonant male narrator; steady and slightly slow, with quiet gravity"},
    "warm_male":   {"voice": "Umbriel", "label": "温暖男声", "zh": "用温暖、亲切、自然的语气说", "en": "Say warmly and kindly, in a relaxed way",
                    "style": "a warm, relaxed, friendly male storyteller; natural and kind"},
    "child":       {"voice": "Leda", "label": "儿童", "zh": "像一个八九岁的孩子，用天真、活泼的童声说", "en": "Say like an 8-year-old child, bright and lively",
                    "style": "an 8-to-9-year-old child telling the story to friends; innocent, bright and lively, a child's voice"},
}
# 书中人物的声音：宁宁的心里话、观众的对白，与旁白分开
ROLES = {
    "ningning":  {"voice": "Leda", "zh": "像一个小男孩在心里给自己打气，认真而坚定地说", "en": "Say like a young boy cheering himself on, earnest and determined", "style": "a young boy speaking his inner thoughts, determined and earnest"},
    "audience1": {"voice": "Kore", "zh": "像观众席里一位妈妈，高兴地小声对旁边的人说", "en": "Say like a delighted mother in the audience, softly to her neighbour", "style": "a mother in the audience, delighted, speaking softly to the person next to her"},
    "teacher":    {"voice": "Despina", "zh": "", "en": "Say like a strict but caring female teacher at rehearsal, a little impatient", "style": "teacher"},
    "classmate1": {"voice": "Laomedeia", "zh": "", "en": "Say like a lively young schoolgirl", "style": "classmate"},
    "classmate2": {"voice": "Fenrir", "zh": "", "en": "Say like a cheeky young schoolboy, laughing", "style": "classmate"},
    "mother1":    {"voice": "Achernar", "zh": "", "en": "Say like a curious mother chatting with a friend", "style": "mother"},
    "mother2":    {"voice": "Vindemiatrix", "zh": "", "en": "Say like a proud mother pointing at a photo, half joking", "style": "mother"},
    "mrship":    {"voice": "Achird", "zh": "像一位快乐、好奇的老船长，惊喜地说", "en": "Say like a cheerful, curious old sea captain, delighted and surprised", "style": "Mr. Ship, a cheerful, curious little steamship with the voice of a kindly old captain, delighted and surprised"},
    "moon":      {"voice": "Gacrux", "zh": "像一个生气的月亮，皱着眉头大声说", "en": "Say like a cross, grumpy moon, frowning and loud", "style": "the Moon, cross and grumpy, frowning, speaking loudly"},
    "audience2": {"voice": "Puck", "zh": "像观众席里一位爸爸，开心地附和", "en": "Say like a cheerful father in the audience, agreeing", "style": "a father in the audience, cheerful and amused"},
}

MUSIC_PROMPT = """Instrumental only, no vocals. A gentle, child-friendly underscore for an animated picture book,
exactly 60 seconds long, soft enough to sit under narration. Small chamber ensemble with a light Chinese colour
(guzheng or dizi used sparingly). No loud drums, no cinematic hits.
[0:00 - 0:12] On stage: light and curious, pizzicato strings and woodwinds, a small boy noticing something.
[0:12 - 0:30] Memory: tender solo piano, warm and intimate, practising alone with quiet joy.
[0:30 - 0:36] Building: rising strings, growing confidence.
[0:36 - 0:47] Night sky: dreamy and floating, celesta, soft strings and guzheng, starlight over water.
[0:47 - 0:53] The punch: a short warm swell, not loud.
[0:53 - 1:00] Applause: warm, happy resolution, ending softly."""

MUSIC_FULL = {
 1: "Instrumental only, no vocals. About 30 seconds. A bright, warm opening theme for a Chinese children's picture book animation: light percussion, dizi flute and pizzicato strings, playful and welcoming, ending softly.",
 2: "Instrumental only, no vocals. About 90 seconds. Cheerful, bouncy rehearsal music for children practising Monkey King kung fu: pizzicato strings, woodblock, light dizi melody, playful and proud. Soft enough to sit under narration.",
 3: "Instrumental only, no vocals. About 100 seconds. A small boy is sad and sulky after being moved to the back row and imagines nobody will see him: gentle melancholy piano and clarinet, a little wistful, with a quiet determined lift at the very end.",
 4: "Instrumental only, no vocals. About 90 seconds. Comic, clumsy music as a boy tries too hard and everything goes wrong: bassoon and pizzicato, playful stumbling rhythms, a slightly chaotic spinning passage near the end that collapses softly.",
 5: "Instrumental only, no vocals. About 80 seconds. Quiet, subdued backstage tension before a show: soft strings and a lonely piano line, a feeling of a boy who has given up; the last part shows a stage performance that feels limp and muffled.",
 7: "Instrumental only, no vocals. About 40 seconds. A warm, contented ending: gentle strings and guzheng, peaceful and happy, a boy satisfied with himself, ending softly.",
}

MUSIC_SHIP = {   # 《船的岛》按场次配乐（--music-set ship）
 1: "Instrumental only, no vocals. About 25 seconds. A calm, airy opening on a quiet sea: soft ukulele and glockenspiel over gentle strings, light and curious, ending softly.",
 2: "Instrumental only, no vocals. About 50 seconds. Playful treasure-hunting music for a happy little steamship collecting floating things: bouncy pizzicato, ukulele, clarinet and soft whistling-like flute, cheerful and light. Soft enough to sit under narration.",
 3: "Instrumental only, no vocals. About 20 seconds. Sunny seagulls by day turning into a cosy underwater night party: bright marimba that becomes dreamy celesta and soft bass, whimsical and warm.",
 4: "Instrumental only, no vocals. About 65 seconds. Growing ambition: a playful theme that keeps adding instruments and climbing higher and higher, becoming a little pompous and wobbly, with a hint of worry at night; still child-friendly and soft enough to sit under narration.",
 5: "Instrumental only, no vocals. About 25 seconds. Suspense and collapse: a single held note and soft ticking, then a gentle tumbling cascade of xylophone and harp, a soft splash-like swell that settles, not loud.",
 6: "Instrumental only, no vocals. About 25 seconds. Relief and freedom: a light, carefree ukulele and gentle strings melody, peaceful and happy, sailing away, ending softly.",
}

def gem_key():
    k = os.environ.get("GEMINI_API_KEY")
    if not k: raise RuntimeError("缺少 GEMINI_API_KEY")
    return k

def find_audio(resp):
    found = []
    def walk(o):
        if isinstance(o, dict):
            t = str(o.get("type", "")) + str(o.get("mime_type", "")) + str(o.get("mimeType", ""))
            if o.get("data") and "audio" in t:
                found.append(o)
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(resp)
    return found[-1] if found else None

def wav_from_pcm(pcm, rate=24000):
    hdr = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    return hdr + b"data" + struct.pack("<I", len(pcm)) + pcm

def interact(body, log, timeout=600):
    hdr = {"x-goog-api-key": gem_key(), "Content-Type": "application/json"}
    st, raw, _ = R.http("POST", GEM + "/interactions", hdr, body, timeout=timeout)
    resp = R.as_json(raw); log.add(f"create {st}", resp)
    if st != 200:
        raise RuntimeError(f"请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:400]}")
    iid = resp.get("id")
    import time
    t0 = time.time()
    while resp.get("status") not in (None, "completed", "failed", "cancelled") and not find_audio(resp):
        time.sleep(5)
        st, raw, _ = R.http("GET", f"{GEM}/interactions/{iid}", {"x-goog-api-key": gem_key()})
        resp = R.as_json(raw)
        if time.time() - t0 > 900: raise RuntimeError("等待超过 15 分钟")
    log.add("final", resp)
    a = find_audio(resp)
    if not a: raise RuntimeError("没有拿到音频，请看日志 " + log.path)
    return base64.b64decode(a["data"]), a.get("mime_type", "")

def expected_seconds(text, lang):
    n = len(text.strip())
    return n / 4.0 if lang == "zh" else n / 13.0      # 中文约每秒 4 字，西文约每秒 13 个字符

def wav_seconds(path_or_bytes):
    b = open(path_or_bytes, "rb").read() if isinstance(path_or_bytes, str) else path_or_bytes
    try:
        rate = struct.unpack("<I", b[24:28])[0]; i = b.find(b"data")
        return (len(b) - i - 8) / (rate * 2)
    except Exception:
        return 0

def too_long(sec, job):
    return sec > expected_seconds(job["text"], job["lang"]) * 1.6 + 1.5

def generate(model, body, log):
    hdr = {"x-goog-api-key": gem_key(), "Content-Type": "application/json"}
    url = f"{GEM}/models/{model}:generateContent"
    st, raw, _ = R.http("POST", url, hdr, body, timeout=300)
    resp = R.as_json(raw); log.add(f"generate {st}", resp)
    if st == 400 and "prebuilt" in json.dumps(resp).lower():      # 新写法：voiceConfig.voice
        v = body["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
        body["generationConfig"]["speechConfig"]["voiceConfig"] = {"voice": v}
        st, raw, _ = R.http("POST", url, hdr, body, timeout=300)
        resp = R.as_json(raw); log.add(f"retry-voice {st}", resp)
    if st != 200:
        raise RuntimeError(f"请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:400]}")
    a = find_audio(resp)
    if not a: raise RuntimeError("没有拿到音频，请看日志 " + log.path)
    return base64.b64decode(a["data"]), a.get("mime_type") or a.get("mimeType", "")

def tts_job(job, dry):
    dst = job["dst"]
    if os.path.exists(dst) and FORCE:
        os.remove(dst)
    if os.path.exists(dst):
        if too_long(wav_seconds(dst), job):
            R.say(job["name"], "旧文件时长异常（念了多余内容），重新生成"); os.remove(dst)
        else:
            R.say(job["name"], "已存在，跳过"); return
    # Gemini 3.8 TTS：text 字段只放台词（逐字照念），语气放在 speech_metadata.style，不会被念出来。
    # 之前把指示写进正文（英文长指令、"……的语气说："），模型都把指示念了出来。
    model = os.environ.get("I2V_TTS_MODEL", "gemini-3.8-flash-tts")
    text = job["text"]
    body = {"contents": [{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": job["direction"]}}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": job["voice"]}}}}}
    if dry:
        R.say(job["name"], "dry-run", job["voice"], "| style:", job["direction"], "| text:", text[:30]); return
    ok = False
    for attempt in (1, 2, 3):
        data, mime = generate(model, body, R.Log("tts_" + job["name"]))
        if data[:4] != b"RIFF":           # 无文件头的 PCM：按 24kHz 16bit 单声道补上 WAV 头
            rate = 24000
            if "rate=" in mime:
                try: rate = int(mime.split("rate=")[1].split(";")[0])
                except ValueError: pass
            data = wav_from_pcm(data, rate)
        sec = wav_seconds(data)
        if not too_long(sec, job):
            ok = True; break
        R.say(job["name"], f"时长 {sec:.1f} 秒，明显超过台词长度，重抽（第 {attempt} 次）")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if not ok:
        open(dst[:-4] + "_异常.wav", "wb").write(data)
        raise RuntimeError(f"三次都偏长，已另存为 {os.path.basename(dst)[:-4]}_异常.wav 供人工检查")
    open(dst, "wb").write(data)
    R.say(job["name"], f"完成（{sec:.1f} 秒）")

def music_job(n, prompt, dry):
    dst_base = os.path.join(OUT, "music", f"m{n}")
    if any(os.path.exists(dst_base + e) for e in (".mp3", ".wav")):
        R.say(f"m{n}", "已存在，跳过"); return
    body = {"model": os.environ.get("I2V_MUSIC_MODEL", "lyria-3.5"), "input": prompt}
    if dry:
        R.say(f"m{n}", "dry-run", body["model"]); return
    R.say(f"m{n}", "配乐生成中，约 1–3 分钟……")
    data, mime = interact(body, R.Log(f"music_m{n}"), timeout=900)
    ext = ".wav" if data[:4] == b"RIFF" else ".mp3"
    os.makedirs(os.path.dirname(dst_base), exist_ok=True)
    open(dst_base + ext, "wb").write(data)
    R.say(f"m{n}", "完成 →", dst_base + ext)

# ---------------------------------------------------------------- 国内旁白：千问 Qwen-Audio-3.1-TTS（百炼）
# 音色名见百炼"Qwen-Audio-TTS 音色列表"。中文精品音色只说普通话；四个旗舰音色（龙安灵心、许南川等）
# 还能说英语、法语等；西语用专门的西语音色。instruction 的语言要与台词一致，上限 100 字符（汉字算 2 个）。
TTS_ENGINE = {"value": "foreign"}
CN_DIRECTION = {
    "fr": "Lisez doucement et chaleureusement, comme une histoire du soir pour de jeunes enfants.",
    "es": "Lee con calma y calidez, como un cuento para dormir a niños pequeños.",
}
VOICES_CN = {   # 旁白：每种声音、每种语言用哪个音色
    "soft_female": {"zh": "xieshurou_v3.1", "en": "longanlingxin_v3.1", "fr": "longanlingxin_v3.1",
                    "es": "qwen-audio-3.1-tts-flash-brisa_es_mx", "label": "谢书柔（柔和自然）"},
    "deep_male":   {"zh": "longsanshu_v3.1", "en": "xunanchuan_v3.1", "fr": "xunanchuan_v3.1",
                    "es": "qwen-audio-3.1-tts-flash-albor_es", "label": "龙三叔（沉稳）/许南川（磁性）"},
    "warm_male":   {"zh": "anmingyuan_v3.1", "en": "xunanchuan_v3.1", "fr": "xunanchuan_v3.1",
                    "es": "qwen-audio-3.1-tts-flash-albor_es", "label": "安明远（清亮自然）"},
    "child":       {"zh": "longke_v3.1", "en": "longanhuan_v3.1", "fr": "longanhuan_v3.1",
                    "es": "qwen-audio-3.1-tts-flash-brisa_es_mx", "label": "龙可（童声）"},
}
ROLES_CN = {    # 书中人物：中文用精品童声/成人音色，英文用英语音色（英语没有童声，用语气指示补）
    "ningning":   {"zh": "longniuniu_v3.1",   "en": "longanhuan_v3.1", "zh_i": "像小男孩在心里给自己打气，认真而坚定"},
    "teacher":    {"zh": "guyunshu_v3.1",     "en": "Emily_v3.1",  "zh_i": "像严格又关心学生的女老师，排练时有点着急"},
    "classmate1": {"zh": "longling_v3.1",     "en": "Annie_v3.1",  "zh_i": "像活泼的小女孩"},
    "classmate2": {"zh": "longshanshan_v3.1", "en": "Eric_v3.1",   "zh_i": "像调皮的小男孩，边说边笑"},
    "mother1":    {"zh": "yeqinghe_v3.1",     "en": "Beth_v3.1",   "zh_i": "像好奇的妈妈和朋友聊天"},
    "mother2":    {"zh": "xuyuyuan_v3.1",     "en": "Donna_v3.1",  "zh_i": "像骄傲的妈妈指着照片，半开玩笑"},
    "audience1":  {"zh": "anxiaolan_v3.1",    "en": "Abby_v3.1",   "zh_i": "像观众席里的妈妈，高兴地小声对旁边的人说"},
    "audience2":  {"zh": "longsanshu_v3.1",   "en": "David_v3.1",  "zh_i": "像观众席里的爸爸，开心地附和"},
    "mrship":     {"zh": "longsanshu_v3.1",   "en": "David_v3.1",  "zh_i": "像一位快乐、好奇的老船长，惊喜地说"},
    "moon":       {"zh": "guyunshu_v3.1",     "en": "Donna_v3.1",  "zh_i": "像一个生气的月亮，皱着眉头大声说"},
}
# 新书里的人物若还没在 ROLES_CN 里配音色：中文用旁白音色，语气指示沿用 ROLES 里的中文描述
# 自动分镜（storyboard.py）的旁白稿带 roles：按性别、年龄自动配音色，人物描述作语气指示
BOOK_ROLES = {}
GENERIC_CN = {("child", "male"): ("longshanshan_v3.1", "Eric_v3.1"), ("child", "female"): ("longling_v3.1", "Annie_v3.1"),
              ("child", "neutral"): ("longke_v3.1", "longanhuan_v3.1"), ("adult", "male"): ("longsanshu_v3.1", "David_v3.1"),
              ("adult", "female"): ("guyunshu_v3.1", "Donna_v3.1"), ("adult", "neutral"): ("guyunshu_v3.1", "Donna_v3.1"),
              ("elder", "male"): ("longsanshu_v3.1", "David_v3.1"), ("elder", "female"): ("yeqinghe_v3.1", "Beth_v3.1"),
              ("elder", "neutral"): ("longsanshu_v3.1", "David_v3.1")}
GENERIC_GEMINI = {"child": "Leda", "male": "Achird", "female": "Kore", "neutral": "Puck"}

def book_role_cn(role):
    m = BOOK_ROLES.get(role)
    if not m: return None
    zh, en = GENERIC_CN.get((m.get("age", "adult"), m.get("gender", "neutral")), GENERIC_CN[("adult", "neutral")])
    return {"zh": zh, "en": en, "zh_i": f"像{m.get('name', '')}，{m.get('traits', '')}"[:60]}

def book_role_gemini(role):
    m = BOOK_ROLES.get(role)
    if not m: return None
    v = GENERIC_GEMINI["child"] if m.get("age") == "child" else GENERIC_GEMINI.get(m.get("gender", "neutral"), "Puck")
    t = m.get("traits", "")
    return {"voice": v, "zh": f"像{m.get('name', '')}，{t}", "en": f"Say in character: {t}", "style": f"{m.get('name', '')}: {t}"}

def role_cn(role, vname):
    if role in ROLES_CN: return ROLES_CN[role]
    if book_role_cn(role): return book_role_cn(role)
    r = ROLES.get(role, {})
    return {"zh": VOICES_CN[vname]["zh"], "en": VOICES_CN[vname]["en"], "zh_i": r.get("zh", "")}

def instr_cut(t, limit=100):
    n, out = 0, ""
    for ch in t:
        n += 2 if "\u4e00" <= ch <= "\u9fff" else 1
        if n > limit: break
        out += ch
    return out

def tts_cn_job(job, dry):
    dst = job["dst"]
    if os.path.exists(dst) and FORCE: os.remove(dst)
    if os.path.exists(dst):
        R.say(job["name"], "已存在，跳过"); return
    model = os.environ.get("I2V_CN_TTS_MODEL", "qwen-audio-3.1-tts-flash")
    inp = {"text": job["text"], "voice": job["voice"], "format": "wav", "sample_rate": 24000}
    if job.get("direction"): inp["instruction"] = instr_cut(job["direction"])
    body = {"model": model, "input": inp}
    if dry:
        R.say(job["name"], "dry-run", model, job["voice"], "| 指示:", inp.get("instruction", ""), "| text:", job["text"][:30]); return
    key, base, reg = R.cn_key_base()
    hdr = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    url = base + "/services/audio/tts/SpeechSynthesizer"
    ok = False
    for attempt in (1, 2, 3):
        log = R.Log("tts_" + job["name"]); log.add("request", {"model": model, "voice": job["voice"], "region": reg})
        st, raw, _ = R.http("POST", url, hdr, body, timeout=300)
        resp = R.as_json(raw); log.add(f"create {st}", resp)
        if st == 400 and "instruction" in body["input"] and "instruction" in json.dumps(resp).lower():
            R.say(job["name"], "这个音色不接受语气指示，去掉后重试"); body["input"].pop("instruction")
            st, raw, _ = R.http("POST", url, hdr, body, timeout=300)
            resp = R.as_json(raw); log.add(f"retry-noinstr {st}", resp)
        if st != 200:
            raise RuntimeError(f"请求失败 HTTP {st}: {json.dumps(resp, ensure_ascii=False)[:400]}")
        aurl = R.find_key(resp, lambda k, v: k == "url" and isinstance(v, str) and v.startswith("http"))
        if not aurl: raise RuntimeError("没有拿到音频地址，请看日志 " + log.path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".part"; R.download(aurl, tmp)
        data = open(tmp, "rb").read(); os.remove(tmp)
        if data[:4] == b"RIFF":   # 千问返回的 WAV 头里长度是流式占位值：按实际数据重写文件头
            i = data.find(b"data"); rate = struct.unpack("<I", data[24:28])[0]
            data = wav_from_pcm(data[i + 8:], rate)
        sec = wav_seconds(data) if data[:4] == b"RIFF" else 0
        if not sec or not too_long(sec, job):
            ok = True; break
        R.say(job["name"], f"时长 {sec:.1f} 秒，明显超过台词长度，重抽（第 {attempt} 次）")
    if not ok:
        open(dst[:-4] + "_异常.wav", "wb").write(data)
        raise RuntimeError(f"三次都偏长，已另存为 {os.path.basename(dst)[:-4]}_异常.wav 供人工检查")
    open(dst if data[:4] == b"RIFF" else dst[:-4] + ".mp3", "wb").write(data)
    R.say(job["name"], f"完成（{sec:.1f} 秒）" if sec else "完成")

def parse_lines(spec, n):
    if not spec: return set(range(1, n + 1))
    out = set()
    for part in spec.split(","):
        if "-" in part:
            a_, b_ = part.split("-"); out.update(range(int(a_), int(b_) + 1))
        elif part: out.add(int(part))
    return out

def main():
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["all", "voice", "music"], default="all")
    ap.add_argument("--voices", default="soft_female,deep_male,warm_male,child")
    ap.add_argument("--langs", default="zh,en,fr,es")
    ap.add_argument("--foreign-voices", default="soft_female", help="外语只用这些声音（省钱）")
    ap.add_argument("--no-roles", action="store_true", help="人物对白也用旁白声音")
    ap.add_argument("--takes", type=int, default=2, help="配乐版本数")
    ap.add_argument("--music-set", choices=["s6", "full", "ship", "plan"], default=None, help="full：整本按场次生成配乐（第 6 场沿用 m1）")
    ap.add_argument("--script", default="narration_s6.json")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="旁白全部重新生成（覆盖已有文件）")
    ap.add_argument("--tts-engine", choices=["foreign", "domestic"], default="domestic",
                    help="旁白：domestic 国内（千问 Qwen-Audio-3.1-TTS，默认，2026-12-26 定）、foreign 国外（Gemini TTS）")
    ap.add_argument("--lines", default=None, help="只做部分句子（旁白稿里的行号），如 1-14 或 2,5,9")
    ap.add_argument("--env")
    a = ap.parse_args()
    global FORCE; FORCE = a.force
    TTS_ENGINE["value"] = a.tts_engine
    cn = a.tts_engine == "domestic"
    envp = R.find_env(a.env)
    if envp: R.load_env(envp); R.say("已读取", envp)
    R.say("Gemini Key:", "已找到" if os.environ.get("GEMINI_API_KEY") else "未找到",
          "| 百炼 Key:", "已找到" if (os.environ.get("I2V_DASHSCOPE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")) else "未找到")
    R.LOGS = os.path.join(OUT, "logs"); os.makedirs(R.LOGS, exist_ok=True)

    stem = os.path.splitext(os.path.basename(a.script))[0]
    if stem != "narration_s6":                 # 整本等其他旁白稿：单独的输出文件夹，不覆盖第 6 场样音
        OUT = os.path.join(HERE, "out_audio_" + stem.replace("narration_", ""))
    BASE_OUT = OUT                             # 配乐（Lyria）始终放在不带 _cn 的文件夹，国内、国外旁白共用
    if cn:                                     # 国内旁白另放 *_cn 文件夹，便于与国外版对比
        OUT = OUT + "_cn"
    R.LOGS = os.path.join(OUT, "logs"); os.makedirs(R.LOGS, exist_ok=True)
    script_obj = json.load(open(os.path.join(HERE, a.script), encoding="utf-8"))
    BOOK_ROLES.update({k: v for k, v in script_obj.get("roles", {}).items() if k != "narrator"})
    for k in BOOK_ROLES:                       # 新书人物：Gemini 旁白也能找到音色
        if k not in ROLES: ROLES[k] = book_role_gemini(k)
    plan_music = script_obj.get("music")       # 自动分镜写入的分场配乐提示词 {场号: 提示词}
    music_set = a.music_set or ("plan" if plan_music else {"narration_full": "full", "narration_ship": "ship"}.get(stem, "s6"))
    jobs = []
    if a.stage in ("all", "voice"):
        lines = json.load(open(os.path.join(HERE, a.script), encoding="utf-8"))["lines"]
        keep = parse_lines(a.lines, len(lines))
        for lang in a.langs.split(","):
            vs = a.voices.split(",") if lang == "zh" else [v for v in a.foreign_voices.split(",")]
            for vname in vs:
                v = VOICES[vname]
                for k, ln in enumerate(lines, 1):
                    if k not in keep: continue
                    if ln.get("caption"): continue    # 画面文字（不配音的订单）：不录音
                    i = ln.get("file_no", k)          # 录音文件编号（整本旁白稿里与行号不同）
                    role = ln.get("role", "narrator")
                    if cn:
                        if role == "narrator" or a.no_roles or lang not in ("zh", "en"):
                            voice = VOICES_CN[vname][lang]
                            direc = v["zh"] if lang == "zh" else (v["en"] if lang == "en" else CN_DIRECTION.get(lang, ""))
                        else:
                            rc = role_cn(role, vname); voice = rc[lang]
                            direc = rc["zh_i"] if lang == "zh" else ROLES.get(role, {}).get("en", v["en"])
                        jobs.append({"name": f"{vname}_{lang}_{i:02d}", "lang": lang, "voice": voice, "direction": direc,
                                     "text": ln[lang], "dst": os.path.join(OUT, "voice", f"{vname}_{lang}", f"{i:02d}_{role}.wav")})
                        continue
                    spec = v if (role == "narrator" or a.no_roles) else ROLES[role]
                    name = f"{vname}_{lang}_{i:02d}"
                    jobs.append({"name": name, "lang": lang, "voice": spec["voice"], "style": spec["style"],
                                 "direction": spec["en"].replace("Say like ", "Like ").replace("Say ", "").rstrip(),
                                 "text": ln[lang], "dst": os.path.join(OUT, "voice", f"{vname}_{lang}", f"{i:02d}_{role}.wav")})
        R.say(f"旁白共 {len(jobs)} 句")
    with ThreadPoolExecutor(max_workers=1 if a.dry_run else a.workers) as ex:
        def go(j):
            try: (tts_cn_job if cn else tts_job)(j, a.dry_run)
            except Exception as e: R.say(j["name"], "失败：", e)
        list(ex.map(go, jobs))
    if a.stage in ("music", "all"):            # 配乐只有 Lyria，写到不带 _cn 的文件夹；已有的会跳过
        OUT = BASE_OUT
        if music_set in ("full", "ship", "plan"):
            table = {"full": MUSIC_FULL, "ship": MUSIC_SHIP}.get(music_set) or {int(k): v for k, v in plan_music.items()}
            for sc, prompt in table.items():
                try: music_job(f"s{sc}", prompt, a.dry_run)
                except Exception as e: R.say(f"ms{sc}", "失败：", e)
        else:
            for n in range(1, a.takes + 1):
                try: music_job(n, MUSIC_PROMPT, a.dry_run)
                except Exception as e: R.say(f"m{n}", "失败：", e)
    R.say("全部结束。失败的直接重跑即可，已完成的会跳过。")

if __name__ == "__main__":
    main()
