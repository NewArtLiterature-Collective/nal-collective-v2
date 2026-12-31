"""平台自动分镜：页面图片 + 分镜规程 → 分镜 JSON → 制作用的 plan / narration。

只用 Python 标准库（本机和服务器都能跑）。

用法
  python3 storyboard.py --pages books/xiaoyan --out sb_xiaoyan            # 调 Claude 出分镜
  python3 storyboard.py --pages books/xiaoyan --out sb_xiaoyan_m1 --mode 1  # 模式一分镜
  python3 storyboard.py --convert sb_xiaoyan/storyboard.json --name xiaoyan  # 只把分镜转成 plan / narration

说明
- 页面图片按文件名排序，序号从 1 开始，对应分镜里的 page。
- 模型只看到：分镜规程（spec/storyboard_rules.md）、输出格式（spec/storyboard_schema.json）和页面图片。
  这正是平台上的条件；对话版分镜和平台版分镜的差别就靠这一点来检验。
- 默认 claude-opus-5-5，开思考；用 STORYBOARD_MODEL / STORYBOARD_THINKING 环境变量可改。
- 每次调用的原始回答存成 raw_<时间>.txt，token 和费用写进 usage.json。
"""
import argparse, base64, datetime, json, os, re, sys, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.join(HERE, "spec")
PRICE = {"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10)}   # 美元 / 百万 token（输入, 输出）


def load_env(path):
    """读取 .env（KEY=VALUE，支持 export 前缀、引号和 # 注释），不覆盖已有环境变量。"""
    if not os.path.exists(path): return
    for line in open(path, encoding="utf-8-sig"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        if line.startswith("export "): line = line[7:]
        k, v = line.split("=", 1); k = k.strip(); v = v.strip()
        if " #" in v and not v.startswith(("'", '"')): v = v.split(" #", 1)[0].strip()
        v = v.strip("'\"")
        os.environ.setdefault(k, v)


def say(*a): print(datetime.datetime.now().strftime("[%H:%M:%S]"), *a, flush=True)


def pages_of(d):
    fs = sorted(f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png")))
    if not fs: sys.exit(f"{d} 里没有页面图片")
    return [os.path.join(d, f) for f in fs]


def image_block(p):
    mt = "image/png" if p.lower().endswith(".png") else "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": mt,
                                         "data": base64.b64encode(open(p, "rb").read()).decode()}}


# 旁白来源（下单时选）：book 朗读书中文字（规程默认）；其余三种在提交前另加说明，覆盖规程"旁白"一节的取字规则
NARRATION_NOTE = {
    "ai": "【旁白要求】本订单的旁白由你按画面编写，不取书上印的字：规程“旁白”一节“一字不改取自原书”的规定不适用，改为——"
          "按画面和情节为全书写旁白，用给 3–8 岁孩子讲绘本的口吻，简洁、具体、有节奏；只写画面里看得到、情节里说得通的东西，"
          "不编新角色、新情节；每个主镜头 0–2 句，每句中文不超过 25 字；第一条是书名（title: true）；英文是对应的自然译文。"
          "其余规则照常（镜头时长要够读完旁白）。",
    "user": "【旁白要求】本订单的旁白由用户逐页提供（见下）：规程“旁白”一节“一字不改取自原书”改为一字不改取自用户提供的文字，"
            "不取画面上印的字。每页的文字挂在该页对应的镜头上，可在句读处切成几条分给该页的几个镜头，但不得改写、增删或挪到别的页；"
            "标“不配旁白”的页不写旁白。第一条仍是书名（title: true）。英文是对应的自然译文。其余规则照常。",
    "none": "【旁白要求】本订单不配音，但书上的文字要留在片子里：narration 照规程“旁白”一节写（一字不改取自原书印刷文字，第一条书名 title: true），"
            "这些文字将作为画面字幕显示、不朗读。每个镜头的时长要够观众读完挂在它上面的文字（中文约每秒 4 字，英文约每秒 2.5 个词），"
            "不够就加长该镜头。原书没有文字的页不写；作者署名、出版信息不写。",
}


SPEC_FILES = {2: ("storyboard_rules.md", "storyboard_schema.json"), 1: ("mode1_rules.md", "mode1_schema.json")}


def build_request(pages, model, thinking, mode=2, narration="book", texts=None):
    rf, sf = SPEC_FILES[mode]
    rules = open(os.path.join(SPEC, rf), encoding="utf-8").read()
    schema = json.load(open(os.path.join(SPEC, sf), encoding="utf-8"))
    schema.pop("$schema", None); schema.pop("title", None)
    content = []
    for i, p in enumerate(pages, 1):
        content += [{"type": "text", "text": f"第 {i} 张页面图片："}, image_block(p)]
    tj = os.path.join(os.path.dirname(pages[0]), "text.json")
    if narration in ("book", "none") and os.path.exists(tj):   # 不配音时书上的字做成画面字幕，同样以文字层为准          # PDF 原稿带文字层：交给模型作为旁白用字的依据（图片里的字容易认错，如“魇”认成“魔”）
        layer = json.load(open(tj, encoding="utf-8"))
        content.append({"type": "text", "text": "原书的文字层（从 PDF 提取，用字以此为准；顺序、空格和换行可能是乱的，需对照画面整理）：\n"
                        + "\n".join(f"第 {k} 张：{v}" for k, v in layer.items() if v.strip())})
    if narration != "book":
        content.append({"type": "text", "text": NARRATION_NOTE[narration] + (
            "\n用户提供的逐页旁白稿：\n" + "\n".join(f"第 {k} 张：{t}" if t else f"第 {k} 张：（不配旁白）" for k, t in enumerate(texts or [], 1))
            if narration == "user" else "")})
    content.append({"type": "text", "text":
        f"以上是一本绘本的全部 {len(pages)} 张页面图片。请严格按分镜规程为它写"
        + ("模式二（电影级）的分镜，逐条做完规程最后一节的自查，" if mode == 2 else "模式一（让原作动起来）的分镜，逐条做完规程最后一节的自查，")
        + "然后调用 submit_storyboard 工具提交分镜。"})
    body = {"model": model, "max_tokens": 32000, "stream": True,
            "system": rules,
            "tools": [{"name": "submit_storyboard", "description": "提交整本书的分镜", "input_schema": schema}],
            "messages": [{"role": "user", "content": content}]}
    if thinking:
        body["thinking"] = {"type": "adaptive"}          # Claude 4.7 以后的模型只接受 adaptive，旧的 enabled + budget_tokens 会报 400
        body["tool_choice"] = {"type": "auto"}          # 开思考时不强制指定工具
    else:
        body["tool_choice"] = {"type": "tool", "name": "submit_storyboard"}
    return body


def call_claude(body, key):
    """流式调用（输出长，非流式请求会超时）。返回 (工具输入 dict 或 None, 全部文字, usage)。"""
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    blocks, usage, text = {}, {}, []
    try:
        r = urllib.request.urlopen(req, timeout=1800)
    except urllib.error.HTTPError as e:
        sys.exit(f"接口报错 HTTP {e.code}：{e.read().decode(errors='replace')[:800]}")
    with r:
        for raw in r:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"): continue
            ev = json.loads(line[5:])
            t = ev.get("type")
            if t == "message_start": usage.update(ev["message"].get("usage", {}))
            elif t == "content_block_start": blocks[ev["index"]] = dict(ev["content_block"], _buf="")
            elif t == "content_block_delta":
                d = ev["delta"]; b = blocks[ev["index"]]
                if d["type"] == "text_delta": b["_buf"] += d["text"]
                elif d["type"] == "input_json_delta": b["_buf"] += d["partial_json"]
            elif t == "message_delta": usage.update(ev.get("usage", {}))
            elif t == "error": raise RuntimeError(json.dumps(ev, ensure_ascii=False))
    tool = None
    for i in sorted(blocks):
        b = blocks[i]
        if b["type"] == "text": text.append(b["_buf"])
        elif b["type"] == "tool_use" and b["name"] == "submit_storyboard":
            tool = json.loads(b["_buf"]) if b["_buf"] else b.get("input")
    return tool, "\n".join(text), usage


def extract_json(text):
    """模型没调工具、把 JSON 写在文字里时的兜底。"""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and "shots" in obj: return obj
    return None


def check1(sb, npages, narration="book"):
    out = []; ids = [p["id"] for p in sb["pages"]]
    if len(set(ids)) != len(ids): out.append("镜头编号有重复")
    for p in sb["pages"]:
        if not 1 <= p["page"] <= npages: out.append(f"{p['id']} 页码 {p['page']} 超出范围")
        for b in p["keep_boxes"]:
            if not (0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1): out.append(f"{p['id']} keep_box 不合法 {b}")
        if "camera is completely still" not in p["clip_prompt"].lower(): out.append(f"{p['id']} 动作提示词缺少固定镜头的开头")
    dur = {p["id"]: p["duration"] for p in sb["pages"]}; zh = {}
    for l in sb["narration"]:
        if l["shot"] not in ids: out.append(f"旁白挂在不存在的镜头 {l['shot']}")
        zh[l["shot"]] = zh.get(l["shot"], 0) + len(l["zh"])
    for k, n in zh.items():
        if k in dur and n / 4.0 > dur[k]: out.append(f"{k} 旁白约 {n} 字，{dur[k]} 秒读不完")
    if narration != "none" and not any(l.get("title") for l in sb["narration"]): out.append("没有书名旁白（title: true）")
    return out


def check(sb, npages, narration="book"):
    """规则检查：只报问题，不改分镜。"""
    if "pages" in sb: return check1(sb, npages, narration)
    out = []; ids = [s["id"] for s in sb["shots"]]
    if len(set(ids)) != len(ids): out.append("镜头编号有重复")
    scenes = [s["no"] for s in sb["scenes"]]
    for s in sb["shots"]:
        if not 1 <= s["page"] <= npages: out.append(f"{s['id']} 页码 {s['page']} 超出范围")
        x0, y0, x1, y1 = s["crop"]
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1): out.append(f"{s['id']} crop 不合法 {s['crop']}")
        if s["scene"] not in scenes: out.append(f"{s['id']} 所属场 {s['scene']} 不存在")
    by_scene = {n: [s for s in sb["shots"] if s["scene"] == n] for n in scenes}
    for n, ss in by_scene.items():
        for k, s in enumerate(ss):
            if k and "join" not in s: out.append(f"{s['id']} 缺少 join")
    if len(sb["bridges"]) > max(len(scenes) - 1, 0): out.append(f"过渡镜头 {len(sb['bridges'])} 个，多于场间数 {len(scenes) - 1}")
    lasts = {ss[-1]["id"] for ss in by_scene.values() if ss}; firsts = {ss[0]["id"] for ss in by_scene.values() if ss}
    for b in sb["bridges"]:                # 过渡只写在空间相连的两场之间（2026-12-31 起不再要求每两场都有）
        if b["after"] not in ids or b["to"] not in ids: out.append(f"{b['id']} 指向不存在的镜头")
        elif b["after"] not in lasts or b["to"] not in firsts or \
                scenes.index(next(x["scene"] for x in sb["shots"] if x["id"] == b["to"])) != \
                scenes.index(next(x["scene"] for x in sb["shots"] if x["id"] == b["after"])) + 1: out.append(f"{b['id']} 不在两场之间（after 应是一场的最后一个镜头，to 是下一场的第一个）")
    na = sum(1 for s in sb["shots"] if s.get("action"))
    if na * 3 > len(ids): out.append(f"动作戏 {na}/{len(ids)}，超过三分之一")
    dur = {s["id"]: s["duration"] for s in sb["shots"]}
    zh = {}
    for l in sb["narration"]:
        if l["shot"] not in ids: out.append(f"旁白挂在不存在的镜头 {l['shot']}")
        zh[l["shot"]] = zh.get(l["shot"], 0) + len(l["zh"])
    for k, n in zh.items():
        if k in dur and n / 4.0 > dur[k]: out.append(f"{k} 旁白约 {n} 字，{dur[k]} 秒读不完")
    if narration != "none" and not any(l.get("title") for l in sb["narration"]): out.append("没有书名旁白（title: true）")
    return out


def convert(sb, name, page_dir="pages"):
    """分镜 → 现有脚本使用的 <name>_plan.json、narration_<name>.json、<name>_crops.json。"""
    fr = f"frames_{name}"
    shots = sb["shots"]
    scenes = [s["no"] for s in sorted(sb["scenes"], key=lambda x: x["no"])]
    images = [{"id": s["id"], "scene": s["scene"], "page": f"{s['page']:02d}",
               "inputs": [f"file:{fr}/src_{s['id']}.jpg"], "prompt": s["image_prompt"]} for s in shots]
    clips = [{"id": s["id"], "scene": s["scene"], "first": f"img:{s['id']}", "duration": s["duration"],
              "prompt": s["clip_prompt"], **({"action_zh": s["action_zh"]} if s.get("action_zh") else {}),
              **({"action": True} if s.get("action") else {})} for s in shots]
    bridges = [{"id": b["id"], "after": b["after"], "first": f"file:{fr}/last_{b['after']}.jpg",
                "last": f"img:{b['to']}", "duration": b.get("duration", 6), "prompt": b["prompt"],
                **({"action_zh": b["action_zh"]} if b.get("action_zh") else {})} for b in sb["bridges"]]
    scene_of_after = {b["after"]: b["id"] for b in sb["bridges"]}
    bridge_after = {}
    for n in scenes:
        ss = [s["id"] for s in shots if s["scene"] == n]
        if ss and ss[-1] in scene_of_after: bridge_after[str(n)] = scene_of_after[ss[-1]]
    plan = {"title": f"模式二：《{sb['title']}》（{sb['author']}）", "out_dir": f"out_{name}", "engine": "foreign",
            "note": "由 storyboard.py 自动生成", "image_style": sb["image_style"],
            "images": images, "clips": clips, "bridges": bridges, "picks": {}, "clip_picks": {}, "bridge_picks": {},
            "scene_names": {str(s["no"]): s["name"] for s in sb["scenes"]},
            "joins": {s["id"]: s["join"] for s in shots if s.get("join")},
            "order": {str(n): [s["id"] for s in shots if s["scene"] == n] for n in scenes},
            "bridge_after": bridge_after, "end_card": sb["end_card"]}
    lines = [dict({"shot": l["shot"], "role": l["role"], "zh": l["zh"], "en": l["en"], "file_no": k},
                  **({"title": True} if l.get("title") else {})) for k, l in enumerate(sb["narration"], 1)]
    narr = {"title": sb["title"], "lines": lines, "roles": sb["roles"],
            "music": {str(s["no"]): s["music"] for s in sb["scenes"] if s.get("music")}}
    crops = {s["id"]: {"page": s["page"], "box": s["crop"], "src": f"{page_dir}/p-{s['page']:02d}.jpg",
                       "out": f"{fr}/src_{s['id']}.jpg"} for s in shots}
    return plan, narr, crops


def convert1(sb, name, page_dir="pages"):
    """模式一：每页一个镜头，首帧是补成 16:9 的原页（mode1.py prep 生成），没有改图和过渡。"""
    fr = f"frames_{name}"; ids = [p["id"] for p in sb["pages"]]
    clips = [{"id": p["id"], "scene": 1, "first": f"file:{fr}/src_{p['id']}.jpg", "duration": p["duration"],
              "prompt": p["clip_prompt"], "page": f"{p['page']:02d}" if isinstance(p.get("page"), int) else p.get("page"),
              **({"action_zh": p["action_zh"]} if p.get("action_zh") else {})} for p in sb["pages"]]
    plan = {"title": f"模式一：《{sb['title']}》（{sb['author']}）", "out_dir": f"out_{name}", "engine": "foreign", "mode": 1,
            "note": "由 storyboard.py --mode 1 自动生成", "images": [], "clips": clips, "bridges": [], "picks": {},
            "clip_picks": {}, "bridge_picks": {}, "scene_names": {"1": sb["title"]},
            "joins": {i: "dissolve" for i in ids[1:]}, "order": {"1": ids}, "bridge_after": {}, "end_card": sb["end_card"]}
    lines = [dict({"shot": l["shot"], "role": l["role"], "zh": l["zh"], "en": l["en"], "file_no": k},
                  **({"title": True} if l.get("title") else {})) for k, l in enumerate(sb["narration"], 1)]
    narr = {"title": sb["title"], "lines": lines, "roles": sb["roles"], "music": {"1": sb["music"]}}
    m1 = {p["id"]: {"page": p["page"], "src": f"{page_dir}/p-{p['page']:02d}.jpg", "keep_boxes": p["keep_boxes"],
                    "out": f"{fr}/src_{p['id']}.jpg"} for p in sb["pages"]}
    return plan, narr, m1


def write_converted(sb, name, out_dir, narration="book"):
    plan, narr, crops = convert1(sb, name) if "pages" in sb else convert(sb, name)
    narr["source"] = narration                     # sb_review 按来源复核旁白
    if narration == "none":
        # 不配音：模式一原页上的字本来就在（贴回原图文字），不另加；模式二改图会去掉印刷文字，书上的字改作画面字幕（不朗读）
        # 2026-12-31《十一的城市》：不配音又擦了字，整本书的故事线丢了
        if "pages" in sb: narr["lines"] = []
        else:
            for ln in narr["lines"]: ln["caption"] = True
    for fn, obj in [(f"{name}_plan.json", plan), (f"narration_{name}.json", narr),
                    ((f"{name}_m1.json" if "pages" in sb else f"{name}_crops.json"), crops)]:
        json.dump(obj, open(os.path.join(out_dir, fn), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    say("已生成", f"{name}_plan.json", f"narration_{name}.json", f"{name}_m1.json" if "pages" in sb else f"{name}_crops.json",
        f"（{len(plan['clips'])} 个主镜头，{len(plan['bridges'])} 个过渡，{(('不配音，' + str(len(narr['lines'])) + ' 条画面文字') if narr['lines'] else '不要旁白') if narration == 'none' else str(len(narr['lines'])) + ' 条旁白'}，"
        f"主镜头共 {sum(c['duration'] for c in plan['clips'])} 秒）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", help="页面图片文件夹")
    ap.add_argument("--out", help="输出文件夹")
    ap.add_argument("--name", help="书的简称，用于转换后的文件名（默认取输出文件夹名）")
    ap.add_argument("--convert", help="只转换已有的 storyboard.json")
    ap.add_argument("--mode", type=int, choices=[1, 2], default=2, help="2：电影级（默认）；1：让原作动起来")
    ap.add_argument("--narration", choices=["book", "ai", "user", "none"], default="book",
                    help="旁白来源：book 朗读书中文字（默认）；ai 按画面编写；user 用户逐页提供（--texts）；none 不要旁白")
    ap.add_argument("--texts", help="--narration user 时：逐页旁白稿 JSON（字符串列表，按页序）")
    a = ap.parse_args()
    load_env(os.path.join(os.getcwd(), ".env")); load_env(os.path.join(HERE, ".env"))

    if a.convert:
        sb = json.load(open(a.convert, encoding="utf-8"))
        name = a.name or os.path.basename(os.path.dirname(os.path.abspath(a.convert))).replace("sb_", "")
        write_converted(sb, name, os.path.dirname(os.path.abspath(a.convert)), a.narration); return

    if not (a.pages and a.out): ap.error("需要 --pages 和 --out（或者用 --convert）")
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key: sys.exit("没有 ANTHROPIC_API_KEY（请写在 .env 里）")
    model = os.environ.get("STORYBOARD_MODEL", "claude-opus-5-5")
    thinking = os.environ.get("STORYBOARD_THINKING", "1") != "0"
    os.makedirs(a.out, exist_ok=True)
    pages = pages_of(a.pages)
    texts = None
    if a.narration == "user":
        if not a.texts: ap.error("--narration user 需要 --texts")
        texts = json.load(open(a.texts, encoding="utf-8"))
        if len(texts) != len(pages): sys.exit(f"旁白稿 {len(texts)} 页，书页 {len(pages)} 页，对不上")
    say(f"{len(pages)} 张页面，模型 {model}，思考 {'开' if thinking else '关'}，开始出分镜（约需几分钟）")
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    say(f"旁白来源：{a.narration}")
    tool, text, usage = call_claude(build_request(pages, model, thinking, a.mode, a.narration, texts), key)
    open(os.path.join(a.out, f"raw_{stamp}.txt"), "w", encoding="utf-8").write(
        text + "\n\n=== tool input ===\n" + json.dumps(tool, ensure_ascii=False, indent=1))
    sb = tool or extract_json(text)
    pi, po = PRICE.get(model, (0, 0))
    tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    cost = (tin * pi + tout * po) / 1e6
    json.dump({"model": model, "thinking": thinking, "input_tokens": tin, "output_tokens": tout,
               "usd": round(cost, 3), "time": stamp}, open(os.path.join(a.out, "usage.json"), "w"), indent=1)
    say(f"token 输入 {tin:,}，输出 {tout:,}，约 {cost:.2f} 美元")
    if not sb: sys.exit(f"回答里没有分镜，原文见 raw_{stamp}.txt")
    json.dump(sb, open(os.path.join(a.out, "storyboard.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    probs = check(sb, len(pages), a.narration)
    if "pages" in sb: say(f"模式一分镜：{len(sb['pages'])} 个镜头，" + ("不要旁白" if a.narration == "none" else f"{len(sb['narration'])} 条旁白"))
    else: say(f"分镜：{len(sb['scenes'])} 场，{len(sb['shots'])} 个主镜头，{len(sb['bridges'])} 个过渡，"
              + ("不要旁白" if a.narration == "none" else f"{len(sb['narration'])} 条旁白"))
    for p in probs: say("  检查：", p)
    if not probs: say("  规则检查通过")
    write_converted(sb, a.name or os.path.basename(os.path.abspath(a.out)).replace("sb_", ""), a.out, a.narration)


if __name__ == "__main__":
    main()
