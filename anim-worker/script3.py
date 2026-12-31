"""模式三（故事成片）：故事文字 + 人物、场景素材 → 分镜 → 制作用的 plan / narration（与模式二同一条流水线）。

  python3 script3.py --story story.txt --materials materials.json --out sb_<书> --name <书> [--title 书名] [--author 作者]
                     [--engine domestic|foreign] [--narration none]
  python3 script3.py --convert sb_<书>/storyboard.json --name <书>       # 只转换

materials.json：[{"id": "c1", "file": "materials/girl.jpg", "kind": "character|scene|other", "name": "小禾", "note": "主角"}, …]
  file 相对工作目录；kind 为 character（角色）、scene（场景）、other（道具等）。
模型：国内模式用千问（qwen4-max，国内账号 Token Plan；作品不出境），国外模式用 Claude（与模式二分镜同一个模型）。
输出：sb_<书>/storyboard.json，及工作目录里的 <书>_plan.json、narration_<书>.json（plan.mode = 3，没有 crops）。
"""
import argparse, base64, copy, datetime, json, os, re, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import storyboard as SB          # 复用：规程、规则检查、转换、Claude 流式调用

SPEC = os.path.join(HERE, "spec")
MAX_STORY = 1500                 # 故事字数上限（2026-12-30 暂定，约 2–3 分钟成片）
QWEN = os.environ.get("SCRIPT3_QWEN_MODEL", "qwen4-max")
PRICE = {QWEN: (10 / 7.2, 30 / 7.2), **SB.PRICE}
say = SB.say


def schema3():
    """模式二分镜格式，主镜头的 page / crop / keep_text 换成 refs。"""
    s = json.load(open(os.path.join(SPEC, "storyboard_schema.json"), encoding="utf-8"))
    s.pop("$schema", None); s.pop("title", None)
    shot = s["properties"]["shots"]["items"]
    for k in ("page", "crop", "keep_text"): shot["properties"].pop(k, None)
    shot["required"] = [r for r in shot["required"] if r not in ("page", "crop")] + ["refs"]
    shot["properties"]["refs"] = {"type": "array", "items": {"type": "string"}, "minItems": 1,
                                  "description": "这个镜头用到的参考素材编号，按重要性排，第一张定画风"}
    s["properties"]["notes"] = {"type": "string", "description": "给管理员的提醒（如缺哪个角色的素材）"}
    return s


def rules3():
    return (open(os.path.join(SPEC, "storyboard_rules.md"), encoding="utf-8").read() + "\n\n"
            + open(os.path.join(SPEC, "mode3_rules.md"), encoding="utf-8").read())


def ask_text(story, mats, title, author, narration):
    lst = "\n".join(f"- {m['id']}（{ {'character': '角色', 'scene': '场景'}.get(m.get('kind'), '其他') }）：{m.get('name', '')}"
                    + (f"，{m['note']}" if m.get("note") else "") for m in mats)
    return (f"书名：{title}\n作者：{author or '佚名'}\n\n素材清单（编号：类别、名称）：\n{lst}\n\n故事：\n{story}\n\n"
            + (SB.NARRATION_NOTE["none"] + "\n" if narration == "none" else "")
            + "请按分镜规程和模式三补充，为这个故事写模式二（电影级）格式的分镜：每个主镜头用 refs 列参考素材，不写 page、crop。"
              "逐条做完自查。")


def img_b64(path, maxw=1280):
    import cv2
    im = cv2.imread(path)
    if im is None: raise SystemExit(f"读不到素材 {path}")
    h, w = im.shape[:2]
    if w > maxw: im = cv2.resize(im, (maxw, int(h * maxw / w)), interpolation=cv2.INTER_AREA)
    return base64.b64encode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])[1]).decode()


def call_qwen(mats, text, schema):
    key = os.environ.get("I2V_DASHSCOPE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not key: raise SystemExit("没有 DASHSCOPE_API_KEY")
    content = []
    for m in mats:
        content += [{"type": "text", "text": f"素材 {m['id']}（{m.get('name', '')}）："},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img_b64(m["path"])}}]
    content.append({"type": "text", "text": text + "\n\n只输出一个 JSON 对象，符合下面的 JSON Schema，不要任何其他文字：\n"
                    + json.dumps(schema, ensure_ascii=False)})
    body = {"model": QWEN, "messages": [{"role": "system", "content": rules3()}, {"role": "user", "content": content}],
            "enable_thinking": True, "stream": True, "stream_options": {"include_usage": True}}
    base = os.environ.get("QC_DASHSCOPE_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    out, usage = [], {}
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            for raw in r:
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:") or line == "data: [DONE]": continue
                ev = json.loads(line[5:])
                if ev.get("usage"): usage = ev["usage"]
                for ch in ev.get("choices") or []:
                    out.append((ch.get("delta") or {}).get("content") or "")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"千问 HTTP {e.code}：{e.read().decode(errors='replace')[:500]}")
    text_out = "".join(out)
    return SB.extract_json(text_out), text_out, {"input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0)}


def call_claude(mats, text, schema, model, thinking):
    content = []
    for m in mats:
        content += [{"type": "text", "text": f"素材 {m['id']}（{m.get('name', '')}）："},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img_b64(m["path"])}}]
    content.append({"type": "text", "text": text + " 然后调用 submit_storyboard 工具提交分镜。"})
    body = {"model": model, "max_tokens": 32000, "stream": True, "system": rules3(),
            "tools": [{"name": "submit_storyboard", "description": "提交整部作品的分镜", "input_schema": schema}],
            "messages": [{"role": "user", "content": content}]}
    if thinking: body["thinking"] = {"type": "adaptive"}; body["tool_choice"] = {"type": "auto"}
    else: body["tool_choice"] = {"type": "tool", "name": "submit_storyboard"}
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key: raise SystemExit("没有 ANTHROPIC_API_KEY")
    tool, txt, usage = SB.call_claude(body, key)
    return tool or SB.extract_json(txt), txt, usage


def check3(sb, mats):
    ids = {m["id"] for m in mats}
    fake = copy.deepcopy(sb)
    for s in fake["shots"]: s.setdefault("page", 1); s.setdefault("crop", [0, 0, 1, 1])
    out = SB.check(fake, 1)
    for s in sb["shots"]:
        bad = [r for r in s.get("refs") or [] if r not in ids]
        if not s.get("refs"): out.append(f"{s['id']} 没有 refs")
        if bad: out.append(f"{s['id']} 用了不存在的素材 {','.join(bad)}")
    chars = {m["id"] for m in mats if m.get("kind") == "character"}
    unused = chars - {r for s in sb["shots"] for r in s.get("refs") or []}
    if unused: out.append(f"角色素材没用上：{','.join(sorted(unused))}")
    return out


def convert3(sb, name, mats, out_dir, narration="story", engine="foreign"):
    by_id = {m["id"]: m for m in mats}
    fake = copy.deepcopy(sb)
    for s in fake["shots"]: s.setdefault("page", 1); s.setdefault("crop", [0, 0, 1, 1])
    plan, narr, _ = SB.convert(fake, name)
    refs = {s["id"]: s["refs"] for s in sb["shots"]}
    for im in plan["images"]:
        im["inputs"] = [f"file:{by_id[r]['file']}" for r in refs[im["id"]] if r in by_id][:3]   # 改图模型最多吃 3 张参考
        im["page"] = ""; im["refs"] = refs[im["id"]]
    plan.update(mode=3, engine=engine, title=f"模式三：《{sb['title']}》（{sb.get('author') or '佚名'}）", note="由 script3.py 生成",
                materials=mats)
    narr["source"] = "story" if narration != "none" else "none"
    if narration == "none": narr["lines"] = []
    for fn, obj in [(f"{name}_plan.json", plan), (f"narration_{name}.json", narr)]:
        json.dump(obj, open(os.path.join(out_dir, fn), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    say("已生成", f"{name}_plan.json", f"narration_{name}.json",
        f"（{len(plan['clips'])} 个主镜头，{len(plan['bridges'])} 个过渡，{len(narr['lines'])} 条旁白，"
        f"主镜头共 {sum(c['duration'] for c in plan['clips'])} 秒）")
    return plan


def load_materials(f, work):
    mats = json.load(open(f, encoding="utf-8"))
    for m in mats:
        m["path"] = os.path.join(work, m["file"])
        if not os.path.exists(m["path"]): raise SystemExit(f"找不到素材 {m['file']}")
    if not any(m.get("kind") == "character" for m in mats): raise SystemExit("至少要有一张角色素材")
    return mats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--story"); ap.add_argument("--materials", required=True)
    ap.add_argument("--out"); ap.add_argument("--name"); ap.add_argument("--title", default=""); ap.add_argument("--author", default="")
    ap.add_argument("--engine", choices=["domestic", "foreign"], default="foreign")
    ap.add_argument("--narration", choices=["story", "none"], default="story")
    ap.add_argument("--convert")
    a = ap.parse_args()
    SB.load_env(os.path.join(os.getcwd(), ".env")); SB.load_env(os.path.join(HERE, ".env"))
    work = os.getcwd()
    mats = load_materials(a.materials, work)
    if a.convert:
        sb = json.load(open(a.convert, encoding="utf-8"))
        name = a.name or os.path.basename(os.path.dirname(os.path.abspath(a.convert))).replace("sb_", "")
        convert3(sb, name, mats, work, a.narration, a.engine); return
    if not (a.story and a.out): ap.error("需要 --story 和 --out（或者用 --convert）")
    story = open(a.story, encoding="utf-8").read().strip()
    n = len(re.sub(r"\s", "", story))
    if not n: raise SystemExit("故事是空的")
    if n > MAX_STORY: raise SystemExit(f"故事 {n} 字，超过上限 {MAX_STORY} 字")
    title = a.title or os.path.splitext(os.path.basename(a.story))[0]
    os.makedirs(a.out, exist_ok=True)
    schema = schema3(); text = ask_text(story, mats, title, a.author, a.narration)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if a.engine == "domestic":
        model = QWEN; say(f"故事 {n} 字、素材 {len(mats)} 张，千问 {model} 出分镜（作品不出境）")
        sb, raw, usage = call_qwen(mats, text, schema)
    else:
        model = os.environ.get("STORYBOARD_MODEL", "claude-opus-5-5"); say(f"故事 {n} 字、素材 {len(mats)} 张，{model} 出分镜")
        sb, raw, usage = call_claude(mats, text, schema, model, os.environ.get("STORYBOARD_THINKING", "1") != "0")
    open(os.path.join(a.out, f"raw_{stamp}.txt"), "w", encoding="utf-8").write(raw)
    pi, po = PRICE.get(model, (0, 0)); tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    usd = (tin * pi + tout * po) / 1e6
    json.dump({"model": model, "input_tokens": tin, "output_tokens": tout, "usd": round(usd, 3), "time": stamp},
              open(os.path.join(a.out, "usage.json"), "w"), indent=1)
    say(f"token 输入 {tin:,}，输出 {tout:,}，约 {usd:.2f} 美元")
    if not sb or "shots" not in sb: raise SystemExit(f"回答里没有分镜，原文见 raw_{stamp}.txt")
    sb.setdefault("title", title)
    json.dump(sb, open(os.path.join(a.out, "storyboard.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    probs = check3(sb, mats)
    say(f"分镜：{len(sb['scenes'])} 场，{len(sb['shots'])} 个主镜头，{len(sb['bridges'])} 个过渡，{len(sb['narration'])} 条旁白")
    for p in probs: say("  检查：", p)
    if sb.get("notes"): say("  分镜师提醒：", sb["notes"])
    convert3(sb, a.name or os.path.basename(os.path.abspath(a.out)).replace("sb_", ""), mats, work, a.narration, a.engine)


if __name__ == "__main__":
    main()
