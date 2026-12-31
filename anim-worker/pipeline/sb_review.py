"""分镜复核（管理员审分镜，由 Claude 完成；2026-12-28 定，必须保留）。

出分镜和复核分开做：出分镜的模型容易顺着自己的第一印象写下去（《船的岛》第 12 页把海鸥落下的鸟屎认成"一片绿叶"，
改图、视频、质检都照错的分镜做，到成片才被作者发现）。复核时逐页把原页面和这一页的镜头要求、旁白一起交给 Claude，
专门核对"画面里的东西认对了没有"，有错就直接改掉，改动记进 sbreview_<书>.json，并在用户审核页里列出来。

python3 sb_review.py <书>          逐页复核，已复核过的跳过（删掉 sbreview_<书>.json 可重做）
环境变量：SBREVIEW_MODEL（默认 claude-opus-5-5）
"""
import base64, glob, json, os, sys, time, urllib.request, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc

p = qc.p
MODEL = os.environ.get("SBREVIEW_MODEL", "claude-opus-5-5")
PRICE = {"claude-opus-5-5": (5, 25)}        # 美元 / 百万 token

ASK = """你是绘本动画的分镜复核员。附图是绘本原书的一页，下面是另一位分镜师为这一页写的镜头要求（英文，交给改图和视频模型）和旁白。
请对照原画逐项核对，只找"认错了、写错了"的地方：
1 画面里每个小而关键的物件（尤其推动情节的：掉落的东西、手里拿的东西、远处的小东西、表情和动作），分镜有没有认错。
  例：海鸥身下一小滴深绿色的东西是鸟屎，不是树叶；拿不准时按故事情节判断。
2 人物、动物的数量、颜色、发型、衣服，分镜写的与原画是否一致。
3 动作要求是否与这一页的情节、旁白相符，有没有编出原画和故事里没有的东西。
4 旁白与页面上印的文字是否一致（页面文字以 text.json 为准时已经给出）。旁白按镜头分配，
  页面上印的一句可能被安排在下一页的镜头里读（如页尾的"忽然……"放到下一页开头）：说某句"漏了"之前，先查后面附的全书旁白表，
  别的镜头里已经有的不算漏，不要重复添加。
5 你只看到这一页，判断情绪和结局时以全书旁白表里的故事为准，不要因为这一页没画出来就删掉合理的情绪描写。
不要改写风格、不要润色、不要因为个人偏好改动作；没有错就不改。
另外，为这一页的每个主镜头写一句给作者看的中文动作说明（action_zh）：谁、做什么、镜头怎么动，不用技术词。
只输出一个 JSON 对象：
{"issues": [{"shot": "V12a", "kind": "image|clip|line", "file_no": 18, "lang": "zh", "problem": "中文说明错在哪", "new_text": "改正后的完整文字（image/clip 是完整的英文要求，line 是完整的旁白）"}],
 "action_zh": {"V12a": "…"}}
没有错时 issues 为空数组。"""

# 旁白来源不是"朗读书中文字"时，第 4 项改按下面核对（narration_<书>.json 的 source，下单时选）
SOURCE_NOTE = {
    "ai": "\n注意：本书旁白是按画面新编的，不取书上印的字。第 4 项改为：只查旁白与画面、情节是否相符，"
          "有没有说出画面里没有的东西；不要求与页面文字一致，也不要把旁白改成书上的字。",
    "user": "\n注意：本书旁白由用户提供，必须一字不改。第 4 项不做，不要报 kind=line 的问题。",
    "none": "\n注意：本书不配音，旁白作为画面字幕显示，仍须与原书印刷文字一字不差（第 4 项照做）；没有旁白的就不做第 4 项。",
}


def call(page_img, text):
    return call_multi([{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": page_img}}], text)


def call_multi(images, text):
    key = qc.env_key("ANTHROPIC_API_KEY")
    if not key: raise RuntimeError("没有 ANTHROPIC_API_KEY")
    body = {"model": MODEL, "max_tokens": 16000, "thinking": {"type": "adaptive"},
            "messages": [{"role": "user", "content": images + [{"type": "text", "text": text}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    for k in range(4):
        try:
            with urllib.request.urlopen(req, timeout=900) as r: d = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 529) and k < 3: time.sleep(20 * (k + 1)); continue
            raise RuntimeError(f"Claude HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    txt = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
    u = d.get("usage", {})
    return json.loads(txt[txt.index("{"):txt.rindex("}") + 1]), u.get("input_tokens", 0), u.get("output_tokens", 0)


def page_of(plan, book):
    """镜头 → 页面文件。改图的 inputs 是裁图，借 <书>_crops.json 找回原页面；模式一直接看 page 字段。"""
    crops = qc.jload(p(f"{book}_crops.json"), {})
    by_out = {c["out"]: c["src"] for c in crops.values()}
    img_page = {}
    for j in plan.get("images", []):
        src = j["inputs"][0][5:] if j["inputs"][0].startswith("file:") else ""
        img_page[j["id"]] = by_out.get(src)
    pages = sorted(glob.glob(p("pages", "*.jpg")) + glob.glob(p("pages", "*.png")))
    def by_no(no):
        for f in pages:
            stem = os.path.splitext(os.path.basename(f))[0]
            if stem.split("-")[-1].lstrip("0") == str(no).lstrip("0"): return os.path.relpath(f, p())
    res = {}
    for j in plan["clips"]:
        first = j.get("first", "")
        pg = img_page.get(first[4:]) if first.startswith("img:") else None
        res[j["id"]] = pg or (by_no(j["page"]) if j.get("page") else None)
    return res


def main(book):
    log_f = p(f"sbreview_{book}.json")
    if os.path.exists(log_f): print("分镜已复核过，跳过"); return
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    narr_f = p(f"narration_{book}.json"); narr = qc.jload(narr_f, {"lines": []})
    text_layer = qc.jload(p("pages", "text.json"), None)
    imgs = {j["id"]: j for j in plan.get("images", [])}
    clips = {j["id"]: j for j in plan["clips"]}
    groups = {}
    for sid, pg in page_of(plan, book).items(): groups.setdefault(pg, []).append(sid)
    log = {"model": MODEL, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "changes": [], "tokens": [0, 0]}
    import cv2
    for pg, sids in groups.items():
        if not pg: qc.say("找不到原页面，跳过：", ",".join(sids)); continue
        shots = []
        for sid in sids:
            c = clips[sid]; first = c.get("first", "")
            im = imgs.get(first[4:]) if first.startswith("img:") else None
            shots.append({"shot": sid, "image": im["prompt"] if im else None, "clip": c["prompt"],
                          "lines": [{"file_no": ln.get("file_no", k), "zh": ln.get("zh"), "en": ln.get("en")}
                                    for k, ln in enumerate(narr["lines"], 1) if ln.get("shot") == sid]})
        extra = SOURCE_NOTE.get(narr.get("source", "book"), "")
        if text_layer and narr.get("source", "book") in ("book", "none"):
            stem = os.path.splitext(os.path.basename(pg))[0]
            t = text_layer.get(stem) if isinstance(text_layer, dict) else None
            if t: extra = "\n页面印刷文字（文字层）：" + json.dumps(t, ensure_ascii=False)
        story = [{"shot": ln.get("shot"), "zh": ln.get("zh")} for ln in narr["lines"]]
        extra += "\n全书旁白表（按镜头顺序，供核对，不要改别页的）：" + json.dumps(story, ensure_ascii=False)
        img = cv2.imread(p(pg))
        try:
            r, ti, to = call(qc.jpeg_b64(img, maxw=1600), ASK + extra + "\n\n镜头：\n" + json.dumps(shots, ensure_ascii=False, indent=1))
        except Exception as e:
            qc.say(f"{pg} 复核失败：{e}"); continue
        log["tokens"][0] += ti; log["tokens"][1] += to
        for sid, zh in (r.get("action_zh") or {}).items():
            if sid in clips: clips[sid]["action_zh"] = zh
        for it in r.get("issues", []):
            sid, kind, new = it.get("shot"), it.get("kind"), (it.get("new_text") or "").strip()
            if sid not in clips or not new: continue
            if kind == "clip":
                old = clips[sid]["prompt"]; clips[sid]["prompt"] = new
            elif kind == "image":
                first = clips[sid].get("first", "")
                im = imgs.get(first[4:]) if first.startswith("img:") else None
                if not im: continue
                old = im["prompt"]; im["prompt"] = new
            elif kind == "line":
                ln = next((ln for k, ln in enumerate(narr["lines"], 1) if str(ln.get("file_no", k)) == str(it.get("file_no"))), None)
                lang = it.get("lang", "zh")
                if not ln or lang not in ("zh", "en"): continue
                if narr.get("source") == "user" and lang == "zh": continue      # 用户提供的中文旁白一字不改
                old = ln.get(lang); ln[lang] = new
            else: continue
            log["changes"].append({"shot": sid, "kind": kind, "problem": it.get("problem", ""), "old": old, "new": new,
                                   **({"file_no": it.get("file_no"), "lang": it.get("lang")} if kind == "line" else {})})
            qc.say(f"{sid} {kind} 已改：{it.get('problem', '')}")
        qc.say(f"{os.path.basename(pg)} 复核完（{len(sids)} 个镜头）")
    json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    qc.jsave(narr_f, narr)
    pi, po = PRICE.get(MODEL, (0, 0))
    log["usd"] = round((log["tokens"][0] * pi + log["tokens"][1] * po) / 1e6, 3)
    qc.jsave(log_f, log)
    qc.say(f"分镜复核完成：改了 {len(log['changes'])} 处，约 {log['usd']} 美元")


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])
