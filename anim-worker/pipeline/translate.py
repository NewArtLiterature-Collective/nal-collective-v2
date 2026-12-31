"""旁白译文：订单选了中文以外的语言（英、法、西），补齐每句旁白和片尾卡缺的译文。

  python3 translate.py <书> [--langs en,fr,es]      # 默认读环境变量 LANGS（平台按订单传入）

- 以中文为准翻译（已有英文的附上作参考）；只补缺的，已有的不动。用户审核时改了中文、没改某种外文，
  cust_review 会清掉那句外文，这里重译。
- 千问（qwen4-max，国内账号 Token Plan）主译，失败换 Claude Sonnet。
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc

NAME = {"en": "English", "fr": "French", "es": "Spanish"}
END_DEFAULT = {"en": "Contains AI-generated content", "fr": "Contient du contenu généré par IA",
               "es": "Contiene contenido generado por IA"}

ASK = """把下面这本儿童绘本动画的中文旁白译成 {name}。
要求：给 3–8 岁孩子听的朗读稿，口语、简洁、有节奏，忠实原意，不增删情节；人名、地名前后一致；
每句译文长度与中文相当（朗读时间要对得上画面）；书名一句照样译成书名。
已有英文译文的附在 en 字段，可作参考，但以中文为准。
只输出一个 JSON 对象：{{"lines": {{"<file_no>": "<译文>"}}, "title": "<书名译文>"}}

书名：{title}
旁白：
{lines}"""


def first_json(text):
    dec = json.JSONDecoder()
    for i, c in enumerate(text):
        if c != "{": continue
        try: o, _ = dec.raw_decode(text[i:])
        except ValueError: continue
        if isinstance(o, dict) and isinstance(o.get("lines"), dict): return o
    return None


def ask(text):
    last = None
    for fn in (qc.call_qwen, qc.call_claude):
        for _ in range(2):
            try:
                out, ti, to = fn([], text)
                obj = first_json(out)
                if obj: return obj
                last = "返回格式不对"
            except Exception as e: last = e
    raise RuntimeError(f"翻译失败：{last}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("book")
    ap.add_argument("--langs", default=os.environ.get("LANGS", "zh,en"))
    a = ap.parse_args()
    langs = [l for l in a.langs.split(",") if l and l != "zh"]
    narr_f, plan_f = qc.p(f"narration_{a.book}.json"), qc.p(f"{a.book}_plan.json")
    narr, plan = qc.jload(narr_f, {"lines": []}), qc.jload(plan_f, {})
    lines = narr.get("lines", [])
    for lang in langs:
        if lang not in NAME: sys.exit(f"不支持的语言 {lang}")
        todo = [(str(ln.get("file_no", k)), ln) for k, ln in enumerate(lines, 1) if ln.get("zh") and not (ln.get(lang) or "").strip()]
        card = plan.get("end_card") or {}
        need_card = bool(plan) and lang not in card
        if not todo and not need_card: continue
        title = narr.get("title") or plan.get("title", "")
        got = {"lines": {}, "title": ""}
        if todo or need_card:
            src = "\n".join(json.dumps({"file_no": fno, "zh": ln["zh"], **({"en": ln["en"]} if ln.get("en") and lang != "en" else {})},
                                       ensure_ascii=False) for fno, ln in (todo or [(str(k), ln) for k, ln in enumerate(lines[:1], 1)]))
            got = ask(ASK.format(name=NAME[lang], title=title, lines=src or "（无）"))
        n = 0
        for fno, ln in todo:
            t = (got["lines"].get(fno) or "").strip()
            if t: ln[lang] = t; n += 1
        miss = [fno for fno, ln in todo if not (ln.get(lang) or "").strip()]
        if miss: sys.exit(f"{NAME[lang]} 译文缺第 {'、'.join(miss)} 句，重跑本阶段即可补")
        if need_card:
            card[lang] = [got.get("title") or title, END_DEFAULT[lang]]
            plan["end_card"] = card
        qc.say(f"{NAME[lang]} 译文补了 {n} 句" + ("，片尾卡已加" if need_card else ""))
    qc.jsave(narr_f, narr)
    if plan: json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
