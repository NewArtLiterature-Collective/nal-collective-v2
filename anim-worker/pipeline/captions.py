"""给已经做好的"不配音"订单补上画面文字（2026-12-31 以后新下的单由分镜直接写出，不用这一步）。

  python3 captions.py <书> [--force]

逐页把原页面和这页各镜头的首帧（改图）交给 Claude：原页上印刷的文字，改图里已经没有的，一字不改抄出来，
挂到这页对应的镜头上，写进 narration_<书>.json 作为画面文字（caption: true，不配音，合成时显示在画面下方）。
画家手写、画进画面并保留在改图里的字（拟声词、大号感叹字、对话气泡）不抄。
已有旁白（配音的订单）不动；已有画面文字的不重做，除非加 --force。有原书文字层（pages/text.json）时用字以它为准。
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2
import qc

ASK = """第一张图是一本儿童绘本的原页面，后面几张是动画里这一页各镜头的第一个画面（印刷文字已被擦掉）。
镜头依次是：{shots}
{layer}
请找出原页面上**印刷的文字**（排版字体的叙述、对白、献词），凡是在后面这些画面里已经看不到的，一字不改地抄出来（含标点），
按内容挂到对应的镜头上（一般挂在这一页的第一个镜头；文字明显对应某个镜头的画面时挂到那个镜头）。
不抄：画家手写、画进画面、而且在后面画面里还保留着的字（拟声词、大号感叹字、招牌、对话气泡里的字）；页码、作者署名、出版信息。
每条中文不超过 40 字，长的在句读处分成几条，挂同一个镜头。en 写忠实、简洁、适合孩子读的英文。
这一页没有要抄的文字时 lines 为空。
只输出一个 JSON 对象：{{"lines": [{{"shot": "<镜头号>", "zh": "<原文>", "en": "<英文>"}}]}}"""


def first_json(text):
    dec = json.JSONDecoder()
    for i, c in enumerate(text):
        if c != "{": continue
        try: o, _ = dec.raw_decode(text[i:])
        except ValueError: continue
        if isinstance(o, dict) and isinstance(o.get("lines"), list): return o
    return None


def edited_of(plan, sid):
    out = qc.p(plan["out_dir"], "images")
    for e in (".png", ".jpg"):
        if os.path.exists(os.path.join(out, sid + e)): return os.path.join(out, sid + e)
    return None


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("book"); ap.add_argument("--force", action="store_true")
    a = ap.parse_args(); book = a.book
    narr_f, plan_f = qc.p(f"narration_{book}.json"), qc.p(f"{book}_plan.json")
    narr, plan = qc.jload(narr_f, None), qc.jload(plan_f, None)
    if not narr or not plan: sys.exit("找不到分镜或旁白文件")
    if plan.get("mode") == 1: sys.exit("模式一的原页上本来就有文字，不需要画面文字")
    lines = narr.get("lines", [])
    if any(not l.get("caption") for l in lines): sys.exit("这本书有配音旁白，不需要画面文字")
    if lines and not a.force: sys.exit(f"已有 {len(lines)} 条画面文字；要重做加 --force")
    crops = qc.jload(qc.p(f"{book}_crops.json"), {})
    layer = qc.jload(qc.p("pages", "text.json"), {})
    order = [c["id"] for c in plan["clips"]]
    by_page = {}
    for sid in order:
        c = crops.get(sid)
        if c: by_page.setdefault(c["src"], []).append(sid)
    new = []
    for src, sids in sorted(by_page.items(), key=lambda kv: order.index(kv[1][0])):
        page = cv2.imread(qc.p(src))
        if page is None: qc.say(f"读不到 {src}，跳过"); continue
        frames = [cv2.imread(f) for f in (edited_of(plan, s) for s in sids) if f]
        stem = os.path.splitext(os.path.basename(src))[0]
        t = layer.get(stem) if isinstance(layer, dict) else None
        text = ASK.format(shots="、".join(sids), layer=f"原书文字层（用字以此为准，顺序和换行可能是乱的）：{json.dumps(t, ensure_ascii=False)}" if t else "")
        got = None
        for _ in range(2):
            try:
                out, _, _ = qc.call_claude([qc.jpeg_b64(page, maxw=1600)] + [qc.jpeg_b64(f, maxw=960) for f in frames if f is not None], text)
                got = first_json(out)
                if got is not None: break
            except Exception as e: qc.say(f"{stem} 出错：{e}")
        if got is None: sys.exit(f"{stem} 没有拿到结果，重跑即可（已做的页不保存）")
        for ln in got["lines"]:
            if ln.get("shot") not in sids: ln["shot"] = sids[0]
            if (ln.get("zh") or "").strip(): new.append({"shot": ln["shot"], "role": "narrator", "zh": ln["zh"].strip(),
                                                         "en": (ln.get("en") or "").strip(), "caption": True})
        qc.say(f"{stem}（{'、'.join(sids)}）：{len(got['lines'])} 条" + ("：" + " / ".join(l["zh"] for l in got["lines"]) if got["lines"] else ""))
    new.sort(key=lambda l: order.index(l["shot"]))
    for k, l in enumerate(new, 1): l["file_no"] = k
    narr["lines"] = new; narr["source"] = narr.get("source") or "none"
    qc.jsave(narr_f, narr)
    qc.say(f"画面文字共 {len(new)} 条，已写入 narration_{book}.json")


if __name__ == "__main__":
    main()
