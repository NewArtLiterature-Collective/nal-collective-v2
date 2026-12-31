"""用户审核（2026-12-28 定）：改图和旁白做好后、生成视频前，请用户逐镜头核对，确认后才继续。

规则
- 审核页每个镜头一行：原页面（框出裁取范围）｜改图（视频首帧）｜动作说明（中文）｜旁白（中英文，可试听）。
- 用户只能修改一轮：提交修改意见后，系统重做相关改图和旁白，再给一次审核页，这一次只能确认。
- 时限 1 天：审核页发出 24 小时内不确认，按现有内容自动确认、继续制作（expire）。
- 收费：下单时按预估价充值；成片后先给带水印的样片，补齐差价后取正片（平台侧实现，见设计文档）。

python3 cust_review.py page    <书>                  生成 final/confirm_<书>.html，状态记为"待确认"，开始计时
python3 cust_review.py confirm <书> [--notes 文件]   确认；带修改意见（JSON）时改项目文件，打印接下来要跑的阶段
python3 cust_review.py status  <书>                  打印 none / waiting / revising / confirmed
python3 cust_review.py expire  [工作根目录]          超时未确认的自动确认，每行打印一个书名（expire.sh 据此续跑）
python3 cust_review.py export_dir <书> <文件夹>       导出网站订单页用的审核数据（review.json + 图片、录音）

修改意见格式（审核页"下载修改意见"按钮生成）：
  {"shots": {"V12a": {"image": "落下的是鸟屎，不是树叶", "action": "…"}},
   "lines": {"18": {"zh": "新的中文旁白", "en": "New English line"}}}
"""
import argparse, base64, glob, html, json, os, re, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc

LANG_NAME = {"zh": "中文", "en": "英文", "fr": "法文", "es": "西班牙文"}
def shown_langs():
    """审核页列哪些语言：中文（旁白底稿）+ 订单选的外文（环境变量 LANGS，命令行默认中英）。"""
    ls = [l for l in os.environ.get("LANGS", "zh,en").split(",") if l in LANG_NAME and l != "zh"]
    return ["zh"] + ls

p = qc.p
HOURS = float(os.environ.get("CONFIRM_HOURS", "24"))
STAGES_REVISE2 = "images qcimages audio custreview"
STAGES_REVISE1 = "audio custreview"


def state_f(book): return p(f"confirm_{book}.json")
def load_state(book): return qc.jload(state_f(book), {"status": "none", "round": 0, "history": []})
def save_state(book, st): qc.jsave(state_f(book), st)
def now(): return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 中文动作说明
def call_claude_text(prompt):
    key = qc.env_key("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("没有 ANTHROPIC_API_KEY")
    import urllib.request
    body = {"model": qc.CLAUDE, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r: d = json.load(r)
    return "".join(b.get("text", "") for b in d["content"])


def ensure_action_zh(plan, plan_f):
    """分镜没有 action_zh 的（旧分镜），把英文动作提示词一次性译成给用户看的中文说明，写回 plan。"""
    todo = {j["id"]: j["prompt"] for j in plan["clips"] + plan.get("bridges", []) if not j.get("action_zh")}
    if not todo: return
    ask = ("下面是绘本动画每个镜头给视频模型的英文动作要求。把每条改写成给绘本作者看的一两句中文说明："
           "说清画面里谁、做什么动作、镜头怎么动，不要技术词，不要加原文没有的内容。"
           "只输出一个 JSON 对象，键是镜头号，值是中文说明。\n" + json.dumps(todo, ensure_ascii=False, indent=1))
    try:
        txt = call_claude_text(ask)
        got = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    except Exception as e:
        qc.say("中文动作说明生成失败，审核页先显示英文：", e); return
    for j in plan["clips"] + plan.get("bridges", []):
        if j["id"] in got: j["action_zh"] = got[j["id"]]
    json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 画面与声音
def page_with_box(plan, book, img_id):
    """原页面，红框标出这个镜头裁取的范围。"""
    import cv2
    crops = qc.jload(p(f"{book}_crops.json"), {})
    job = next((j for j in plan.get("images", []) if j["id"] == img_id), None)
    src_rel = job["inputs"][0][5:] if job and job["inputs"][0].startswith("file:") else f"frames_{book}/src_{img_id}.jpg"
    c = next((c for c in crops.values() if c.get("out") == src_rel), None)
    if not c: return cv2.imread(p(src_rel))
    im = cv2.imread(p(c["src"]))
    if im is None: return None
    h, w = im.shape[:2]; x0, y0, x1, y1 = c["box"]
    t = max(3, w // 250)
    cv2.rectangle(im, (int(x0 * w) + t, int(y0 * h) + t), (int(x1 * w) - t, int(y1 * h) - t), (40, 40, 220), t)
    return im


def audio_tag(book, file_no, lang):
    pats = [p(f"out_audio_{book}{s}", "voice", f"*_{lang}", f"{int(file_no):02d}_*.wav") for s in ("_cn", "")]
    files = [f for pat in pats for f in sorted(glob.glob(pat))]
    if not files: return "<span class='miss'>（录音未生成）</span>"
    with tempfile.NamedTemporaryFile(suffix=".m4a") as t:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", files[0], "-c:a", "aac", "-b:a", "48k", t.name], check=True)
        b = base64.b64encode(open(t.name, "rb").read()).decode()
    return f"<audio controls preload='none' src='data:audio/mp4;base64,{b}'></audio>"


def img_tag(img, w):
    if img is None: return "<div class='miss'>（没有图）</div>"
    return f"<img src='data:image/jpeg;base64,{qc.jpeg_b64(img, maxw=w * 2)}'>"


# ---------------------------------------------------------------- 审核页
def page(book):
    import cv2
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    st = load_state(book)
    if st["status"] == "confirmed":
        print("已确认，跳过"); return
    ensure_action_zh(plan, plan_f)
    mode1 = plan.get("mode") == 1
    lines = qc.jload(p(f"narration_{book}.json"), {"lines": []})["lines"]
    by_shot = {}
    for k, ln in enumerate(lines, 1): by_shot.setdefault(ln.get("shot"), []).append((ln.get("file_no", k), ln))
    bridges_after = {b["after"]: b for b in plan.get("bridges", [])}
    rows, n = [], 0
    for j in plan["clips"]:
        sid = j["id"]; n += 1
        first = j.get("first", "")
        img_id = first[4:] if first.startswith("img:") else sid
        edited = cv2.imread(qc.src_of(first, plan) or "")
        orig = edited if mode1 else page_with_box(plan, book, img_id)
        pg_no = j.get("page") or next((x.get("page") for x in plan.get("images", []) if x["id"] == img_id), "")
        narr = ""
        for fno, ln in by_shot.get(sid, []):
            ls = shown_langs()
            narr += (f"<div class='line'><div class='lno'>旁白 {fno}</div>"
                     + "".join(f"<div>{LANG_NAME[l]}：{html.escape(ln.get(l, ''))} {audio_tag(book, fno, l)}</div>" for l in ls)
                     + "".join(f"<textarea data-line='{fno}' data-lang='{l}' placeholder='{LANG_NAME[l]}旁白怎么改：写新句子或修改要求，如“把外婆改成奶奶”（不改就空着）'></textarea>" for l in ls)
                     + "</div>")
        narr = narr or "<div class='miss'>这个镜头没有旁白</div>"
        figs = (f"<figure>{img_tag(orig, 420)}<figcaption>{'原页面（本模式镜头固定，只让画中人物动）' if mode1 else ('参考素材' if plan.get('mode') == 3 else '原页面（红框为这个镜头取用的范围）')}</figcaption></figure>"
                + ("" if mode1 else f"<figure>{img_tag(edited, 420)}<figcaption>改图：视频的第一个画面</figcaption></figure>"))
        img_note = "" if mode1 else "<textarea data-shot='{0}' data-kind='image' placeholder='画面有问题，写在这里（例如：落下的是鸟屎，不是树叶）'></textarea>".format(sid)
        br = bridges_after.get(sid)
        br_html = (f"<div class='bridge'>接下来是场与场之间的过渡：{html.escape(br.get('action_zh') or br['prompt'])}</div>" if br else "")
        rows.append(f"""<section><h2>镜头 {n} <small>{sid} · 第 {html.escape(str(pg_no or '?'))} 页</small></h2>
<div class='grid'><div class='figs'>{figs}</div><div class='txt'>
<div class='act'><b>会怎么动：</b>{html.escape(j.get('action_zh') or j['prompt'])}</div>
{img_note}<textarea data-shot='{sid}' data-kind='action' placeholder='动作要调整，写在这里（不改就空着）'></textarea>
{narr}</div></div>{br_html}</section>""")
    if st["status"] in ("none", "revising"):
        st["status"] = "waiting"
        st["sent"] = now()
        st["deadline"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + HOURS * 3600))
        st["history"].append({"at": now(), "event": "发出审核页" + ("（修改后）" if st["round"] else "")})
        save_state(book, st)
    final_round = st["round"] >= 1
    note = ("这是修改后的版本。按规定只能修改一轮，这一次请直接确认。" if final_round else
            "请逐个镜头核对：画面有没有画错、动作对不对、旁白文字和读音对不对。需要改的地方写在对应格子里；没问题就空着。只能修改一轮。")
    js = """<script>
function collect(){const o={shots:{},lines:{}};let n=0;
document.querySelectorAll('textarea').forEach(t=>{const v=t.value.trim();if(!v)return;n++;
 if(t.dataset.shot){(o.shots[t.dataset.shot]=o.shots[t.dataset.shot]||{})[t.dataset.kind]=v}
 else{(o.lines[t.dataset.line]=o.lines[t.dataset.line]||{})[t.dataset.lang]=v}});return [o,n]}
function save(){const [o,n]=collect();if(!n){alert('没有填写任何修改意见。没问题请直接点“全部确认”。');return}
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(o,null,1)],{type:'application/json'}));
 a.download='notes_BOOK.json';a.click()}
function ok(){const [o,n]=collect();if(n&&!confirm('还有填写了的修改意见，确定不改、全部确认吗？'))return;
 document.getElementById('done').style.display='block'}
</script>""".replace("BOOK", book)
    hide = "style='display:none'" if final_round else ""
    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>请确认：{html.escape(plan.get('title', book))}</title>
<style>body{{font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;margin:24px auto;max-width:1400px;color:#222;background:#fafafa;padding:0 16px}}
section{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:14px;margin:16px 0}}h2{{margin:0 0 8px;font-size:17px}}h2 small{{color:#888;font-weight:normal}}
.grid{{display:flex;gap:16px;flex-wrap:wrap}}.figs{{display:flex;gap:10px;flex-wrap:wrap}}figure{{margin:0;width:420px}}img{{width:420px;border:1px solid #ccc}}
figcaption{{font-size:12px;color:#666}}.txt{{flex:1;min-width:320px;font-size:14px}}.act{{background:#f4f7ff;padding:8px;border-radius:4px;margin-bottom:6px}}
.line{{border-top:1px dashed #ddd;padding:6px 0}}.lno{{font-size:12px;color:#888}}audio{{height:28px;vertical-align:middle}}
textarea{{width:100%;box-sizing:border-box;min-height:34px;margin:3px 0;font:inherit;font-size:13px;border:1px solid #ccc;border-radius:4px;padding:4px}}
.miss{{color:#999;font-size:13px}}.bridge{{font-size:13px;color:#555;margin-top:8px;padding:6px;background:#f8f8f8;border-radius:4px}}
.bar{{position:sticky;top:0;background:#fffbe6;border:1px solid #f0d878;padding:10px 14px;border-radius:8px;z-index:9}}
button{{font-size:15px;padding:6px 16px;margin-right:10px;cursor:pointer}}#done{{display:none;color:#2e7d32;margin-top:6px}}</style></head><body>
<h1>请确认：{html.escape(plan.get('title', book))}</h1>
<div class='bar'>{note}<br>请在 <b>{st['deadline']}</b> 前确认；到时未确认，将按现有内容继续制作。<br>
<button onclick='ok()'>全部确认</button><button onclick='save()' {hide}>下载修改意见</button>
<div id='done'>已记下。请告诉制作方"确认"，制作方会开始生成视频。</div></div>
{''.join(rows)}{js}</body></html>"""
    os.makedirs(p("final"), exist_ok=True)
    dst = p("final", f"confirm_{book}.html")
    open(dst, "w", encoding="utf-8").write(doc)
    print(f"用户审核页：{dst}（{n} 个镜头，确认时限 {st['deadline']}）")


# ---------------------------------------------------------------- 网站用的审核数据
def export(book, dst_dir):
    """给网站订单页用：把审核页的内容拆成 review.json + 图片、录音文件（写进 dst_dir），由制作端守护进程上传到私有桶。
    结构：{round, final_round, deadline, title, mode, shots: [{id, page, orig, edited, action_zh,
            lines: [{file_no, zh, en, audio: {zh, en}}], bridge}]}，文件字段都是 dst_dir 里的相对文件名。"""
    import cv2
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    ensure_action_zh(plan, plan_f)
    st = load_state(book); mode1 = plan.get("mode") == 1
    os.makedirs(dst_dir, exist_ok=True)
    lines = qc.jload(p(f"narration_{book}.json"), {"lines": []})["lines"]
    by_shot = {}
    for k, ln in enumerate(lines, 1): by_shot.setdefault(ln.get("shot"), []).append((ln.get("file_no", k), ln))
    bridges_after = {b["after"]: b for b in plan.get("bridges", [])}

    def save_img(img, name, maxw=960):
        if img is None: return None
        h, w = img.shape[:2]
        if w > maxw: img = cv2.resize(img, (maxw, int(h * maxw / w)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(os.path.join(dst_dir, name), img, [cv2.IMWRITE_JPEG_QUALITY, 85]); return name

    def save_audio(fno, lang):
        pats = [p(f"out_audio_{book}{s}", "voice", f"*_{lang}", f"{int(fno):02d}_*.wav") for s in ("_cn", "")]
        files = [f for pat in pats for f in sorted(glob.glob(pat))]
        if not files: return None
        name = f"a_{int(fno):02d}_{lang}.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", files[0], "-c:a", "aac", "-b:a", "48k",
                        os.path.join(dst_dir, name)], check=True)
        return name

    shots = []
    for j in plan["clips"]:
        sid = j["id"]; first = j.get("first", "")
        img_id = first[4:] if first.startswith("img:") else sid
        edited = cv2.imread(qc.src_of(first, plan) or "")
        orig = edited if mode1 else page_with_box(plan, book, img_id)
        pg = j.get("page") or next((x.get("page") for x in plan.get("images", []) if x["id"] == img_id), "")
        br = bridges_after.get(sid)
        shots.append({
            "id": sid, "page": str(pg or ""),
            "orig": save_img(orig, f"o_{sid}.jpg"),
            "edited": None if mode1 else save_img(edited, f"e_{sid}.jpg"),
            "action_zh": j.get("action_zh") or j["prompt"],
            "lines": [{"file_no": fno, **{l: ln.get(l, "") for l in shown_langs()},
                       **({"caption": True} if ln.get("caption") else {}),
                       "audio": {} if ln.get("caption") else {l: save_audio(fno, l) for l in shown_langs()}}
                      for fno, ln in by_shot.get(sid, [])],
            "bridge": (br.get("action_zh") or br["prompt"]) if br else None})
    data = {"round": st.get("round", 0), "final_round": st.get("round", 0) >= 1, "deadline": st.get("deadline"),
            "title": plan.get("title", book), "mode": 2 if not mode1 else 1, "shots": shots}
    json.dump(data, open(os.path.join(dst_dir, "review.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return data


# ---------------------------------------------------------------- 确认与修改
# ------------------------------------------------------------------ 旁白修改意见：用户常写"把外婆改成奶奶"这样的要求，不是新句子
SUB_RE = re.compile(r"^\s*(?:请)?(?:把|将)?(?:旁白(?:中|里)?的?)?[“\"「']?(.+?)[”\"」']?\s*(?:改成|改为|换成|替换成|替换为|改作)\s*[“\"「']?(.+?)[”\"」']?\s*[。.！!]?\s*$")
ASK_LINE = """下面是绘本动画的一句{lang}旁白，以及作者写的修改意见。
如果修改意见本身就是一句完整的新旁白，原样输出它；如果是修改要求（比如"把外婆改成奶奶""删掉最后半句""语气轻一点"），
按要求改原旁白，改动尽量小，输出改好的完整旁白。只输出旁白文字本身，不要引号、不要解释。
原旁白：{old}
修改意见：{note}"""


def rewrite_line(old, note, lang):
    """按修改意见改一句旁白：千问主改，Claude 兜底；都失败时，意见像要求就不改，像句子就照用。"""
    looks_like_ask = bool(re.search(r"改成|改为|换成|替换|删掉|删去|去掉|加上|不要|应该|太长|太短|语气", note))
    for fn in (qc.call_qwen, qc.call_claude):
        try:
            out, _, _ = fn([], ASK_LINE.format(lang=LANG_NAME.get(lang, lang), old=old, note=note))
            out = out.strip().strip("“”\"'「」").strip()
            if out and "修改意见" not in out and len(out) < max(200, len(old) * 3): return out
        except Exception as e:
            print(f"改旁白调用失败：{e}", file=sys.stderr)
    return old if looks_like_ask else note


def apply_notes(book, plan, notes):
    plan_f = p(f"{book}_plan.json")
    out = p(plan["out_dir"]); rej = os.path.join(out, "rejected"); os.makedirs(rej, exist_ok=True)
    mode1 = plan.get("mode") == 1
    changed, redo_img = [], []
    clips = {j["id"]: j for j in plan["clips"]}
    for sid, d in notes.get("shots", {}).items():
        j = clips.get(sid)
        if not j: sys.exit(f"没有镜头 {sid}")
        img_txt, act_txt = d.get("image", "").strip(), d.get("action", "").strip()
        if img_txt and mode1: act_txt = (act_txt + " " + img_txt).strip(); img_txt = ""
        if img_txt:
            first = j.get("first", ""); img_id = first[4:] if first.startswith("img:") else sid
            img_job = next((x for x in plan.get("images", []) if x["id"] == img_id), None)
            if not img_job: sys.exit(f"{sid} 没有对应的改图")
            img_job["prompt"] = img_job["prompt"].rstrip() + f" Author's correction, must follow: {img_txt}"
            if not first.startswith("img:"): j["first"] = f"img:{img_id}"     # 首帧原是手工处理过的图：改用重做的改图
            f = qc.src_of(f"img:{img_id}", plan)
            if f: os.rename(f, os.path.join(rej, os.path.basename(f) + f".author{int(time.time())}" + os.path.splitext(f)[1]))
            redo_img.append(img_id); changed.append(f"{sid} 改图：{img_txt}")
        if act_txt:
            j["prompt"] = j["prompt"].rstrip() + f" Author's correction, must follow: {act_txt}"
            j["action_zh"] = (j.get("action_zh") or "") + f"（作者要求：{act_txt}）"
            changed.append(f"{sid} 动作：{act_txt}")
    narr_f = p(f"narration_{book}.json"); narr = qc.jload(narr_f, {"lines": []})
    global_subs = []
    for fno, d in notes.get("lines", {}).items():
        hit = [ln for k, ln in enumerate(narr["lines"], 1) if str(ln.get("file_no", k)) == str(fno)]
        if not hit: sys.exit(f"没有第 {fno} 句旁白")
        edits = {}
        for l, t in d.items():
            t = (t or "").strip()
            if l not in LANG_NAME or not t: continue
            m = SUB_RE.match(t) if l == "zh" else None
            if m and m.group(1) and m.group(1) in (hit[0].get(l) or "") + "".join(x.get(l) or "" for x in narr["lines"]):
                global_subs.append((l, m.group(1), m.group(2)))       # "把外婆改成奶奶"：全片统一替换（下面统一处理）
                continue
            edits[l] = rewrite_line(hit[0].get(l) or "", t, l)
        if "zh" in edits:          # 改了中文、没改的外文：清掉，translate.py 按新中文重译
            for l in shown_langs():
                if l != "zh" and l not in edits: hit[0][l] = ""; edits[l] = None
        for lang, txt in edits.items():
            if txt is None: changed.append(f"旁白 {fno}（{lang}）：按新中文重译")
            else: hit[0][lang] = txt; changed.append(f"旁白 {fno}（{lang}）：{txt}")
            for s in ("_cn", ""):
                for f in glob.glob(p(f"out_audio_{book}{s}", "voice", f"*_{lang}", f"{int(fno):02d}_*.wav")): os.remove(f)
    for lang, a, b in dict.fromkeys(global_subs):              # 全片替换：凡含原词的句子都改，外文重译、录音重做
        n = 0
        for k, ln in enumerate(narr["lines"], 1):
            if a in (ln.get(lang) or ""):
                ln[lang] = ln[lang].replace(a, b); n += 1; fno = ln.get("file_no", k)
                for l in shown_langs():
                    if l != lang: ln[l] = ""
                for l in shown_langs():
                    for s in ("_cn", ""):
                        for f in glob.glob(p(f"out_audio_{book}{s}", "voice", f"*_{l}", f"{int(fno):02d}_*.wav")): os.remove(f)
        changed.append(f"旁白全片“{a}”改为“{b}”：{n} 句")
    json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    qc.jsave(narr_f, narr)
    if redo_img:                                     # 改图重做：清掉它的质检记录
        res_f, det_f = p(f"qc_{book}.json"), p(f"qc_{book}_detail.json")
        res, det = qc.jload(res_f, {}), qc.jload(det_f, {})
        for i in redo_img: det.pop(f"{i}/image", None); res.get(i, {}).pop("image", None)
        qc.jsave(res_f, res); qc.jsave(det_f, det)
    return changed


# ------------------------------------------------------------------ 修改前的版本：提交修改意见前整份存起来，第二轮可选"按修改前的版本制作"
def snap_dir(book): return p(f"before_r1_{book}")


def snapshot(book, plan):
    """存下修改前会被改动的东西：plan、旁白稿、质检记录、改图、录音。"""
    d = snap_dir(book); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    for f in (f"{book}_plan.json", f"narration_{book}.json", f"qc_{book}.json", f"qc_{book}_detail.json"):
        if os.path.exists(p(f)): shutil.copy2(p(f), os.path.join(d, f))
    img = p(plan["out_dir"], "images")
    if os.path.isdir(img): shutil.copytree(img, os.path.join(d, "images"))
    for s in ("_cn", ""):
        v = p(f"out_audio_{book}{s}", "voice")
        if os.path.isdir(v): shutil.copytree(v, os.path.join(d, f"voice{s or '_'}"))


def restore(book):
    d = snap_dir(book)
    if not os.path.isdir(d): sys.exit("没有修改前的版本可以恢复")
    for f in os.listdir(d):
        if f.endswith(".json"): shutil.copy2(os.path.join(d, f), p(f))
    plan = qc.load_plan(book)
    if os.path.isdir(os.path.join(d, "images")):
        img = p(plan["out_dir"], "images"); shutil.rmtree(img, ignore_errors=True); shutil.copytree(os.path.join(d, "images"), img)
    for s in ("_cn", ""):
        src = os.path.join(d, f"voice{s or '_'}")
        if os.path.isdir(src):
            v = p(f"out_audio_{book}{s}", "voice"); shutil.rmtree(v, ignore_errors=True); shutil.copytree(src, v)


def confirm(book, notes_file, auto=False, revert=False):
    import fcntl
    lock = open(p(f".lock_{book}"), "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: sys.exit("这本书还有任务在跑，请等日志出现“完成”后再确认")
    st = load_state(book)
    if st["status"] == "confirmed": sys.exit("已经确认过了")
    if st["status"] != "waiting": sys.exit("还没有发出审核页（status=%s）" % st["status"])
    notes = json.load(open(notes_file, encoding="utf-8")) if notes_file else {}
    has = bool(notes.get("shots") or notes.get("lines"))
    if has and st["round"] >= 1: sys.exit("只能修改一轮，这一次只能确认")
    if has and time.strftime("%Y-%m-%d %H:%M:%S") > st.get("deadline", "9"):
        sys.exit("已超过确认时限，不能再修改")
    plan = qc.load_plan(book)
    if revert:                                       # 第二轮：不用修改后的版本，按修改前的版本制作
        if st["round"] < 1: sys.exit("还没有修改过，直接确认即可")
        restore(book)
        st.update(status="confirmed", confirmed=now(), auto=False, reverted=True)
        st["history"].append({"at": now(), "event": "用户选择按修改前的版本制作"})
        save_state(book, st)
        print("已恢复修改前的版本，开始生成视频", file=sys.stderr); print(""); return
    if has:
        snapshot(book, plan)
        changed = apply_notes(book, plan, notes)
        st.update(status="revising", round=st["round"] + 1)
        st["history"].append({"at": now(), "event": "用户提交修改意见", "changes": changed})
        save_state(book, st)
        qc.jsave(p(f"notes_{book}_r{st['round']}.json"), notes)
        print("\n".join(changed), file=sys.stderr)
        print(STAGES_REVISE1 if plan.get("mode") == 1 else STAGES_REVISE2)
    else:
        st.update(status="confirmed", confirmed=now(), auto=auto)
        st["history"].append({"at": now(), "event": "超时自动确认" if auto else "用户确认"})
        save_state(book, st)
        print("已确认，开始生成视频", file=sys.stderr)
        print("")                                    # 空：run_book.sh 按默认阶段续跑（已完成的跳过）


def expire(root):
    for f in glob.glob(os.path.join(root, "*", "confirm_*.json")):
        if os.path.exists(os.path.join(os.path.dirname(f), ".platform")): continue   # 网站订单由守护进程处理
        st = qc.jload(f, {})
        if st.get("status") == "waiting" and st.get("deadline", "9") < time.strftime("%Y-%m-%d %H:%M:%S"):
            book = os.path.basename(f)[8:-5]
            st.update(status="confirmed", confirmed=now(), auto=True)
            st.setdefault("history", []).append({"at": now(), "event": "超时自动确认"})
            qc.jsave(f, st)
            print(os.path.basename(os.path.dirname(f)), book)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["page", "confirm", "status", "expire", "export_dir"]); ap.add_argument("book", nargs="?")
    ap.add_argument("dst", nargs="?", help="export_dir：导出到哪个文件夹")
    ap.add_argument("--notes", default=""); ap.add_argument("--auto", action="store_true", help="超时自动确认")
    ap.add_argument("--revert", action="store_true", help="第二轮：按修改前的版本制作")
    a = ap.parse_args()
    if a.cmd == "expire": expire(a.book or "/work")
    elif not a.book: sys.exit("缺书名")
    elif a.cmd == "page": page(a.book)
    elif a.cmd == "export_dir":
        if not a.dst: sys.exit("缺导出文件夹")
        export(a.book, a.dst)
    elif a.cmd == "confirm": confirm(a.book, a.notes, auto=a.auto, revert=a.revert)
    else: print(load_state(a.book)["status"])
