"""按画风推荐首选视频引擎（2026-12-28 定）：拆好镜头之后、开始制作之前，由 Claude 看几页原画判断全书画风，
推荐主镜头的引擎顺序，写进 plan["engine_order"] 和 plan["engine_reason"]，随后流水线按它逐级补拍。

依据（《绣远方》同一批改图的对比）：HappyWan 守得住水墨、写意、留白和简笔人物；Gemini 更生动，但会把小而简的人物
"升级"成写实、精细、带五官的样子，这种偏差质检只判 2 级、不触发补拍，所以必须在开工前选对首选引擎。

python3 pick_engine.py <书>     已有推荐的跳过（管理员要改，直接改 plan 的 engine_order，或删掉它重跑）
国内模式只在 HappyWan、Wan 里排；国外模式在 Gemini、HappyWan、Wan 里排。
"""
import glob, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc, sb_review
from engines import allowed, order_of, NAMES

p = qc.p
TRAITS = {
    "gemini": "Gemini：动作最生动、幅度大、镜头感强；但倾向把画面\"升级\"——小而简的人物会被画成写实、精细、带五官的样子，"
              "水墨留白会被填满。适合色彩饱满、造型清楚的卡通或现代插画、动作戏多的书。",
    "hwan": "HappyWan：最守原画的笔触、材质和简笔造型，水墨、写意、剪纸、版画、留白都不走样；动作偏轻、偏保守，大动作不够有力。"
            "适合东方画风、写意、简笔、留白多的书。",
    "wan": "Wan 3.0：动作幅度大，但更容易出现变形和画风漂移，只作补拍的最后一家，不推荐作首选。",
}
ASK = """你是绘本动画的制作主管。附图是同一本绘本里抽出的几页原画。请判断全书画风，并为主镜头选择视频引擎的先后顺序
（第一家是首选，每个镜头先只用它；被质检否决才补拍下一家）。可选引擎：
{traits}
判断时最看重：成片要忠于原画的画风和人物造型；其次才是动作是否生动。
只输出一个 JSON 对象：{{"style": "一句话说明画风（媒介、色彩、人物画法）", "order": [{allowed}中的引擎键，按先后排，全部列出],
"reason": "两三句中文理由，说明为什么首选这一家、它在这本书上要注意什么"}}"""


def sample_pages(n=4):
    pages = sorted(glob.glob(p("pages", "*.jpg")) + glob.glob(p("pages", "*.png")))
    if not pages:                   # 模式三没有书页：看参考素材（场景在前）
        pages = sorted(glob.glob(p("materials", "*.jpg")) + glob.glob(p("materials", "*.png")))
    if len(pages) <= n: return pages
    step = (len(pages) - 1) / (n - 1)
    return [pages[round(i * step)] for i in range(n)]


def main(book):
    import cv2, base64
    plan_f = p(f"{book}_plan.json"); plan = json.load(open(plan_f, encoding="utf-8"))
    if plan.get("engine_order"):
        print("已有引擎推荐，跳过：" + " → ".join(NAMES[e] for e in order_of(plan))); return
    base = allowed(plan.get("engine", "foreign"))
    if len(base) < 2: return
    pages = sample_pages()
    if not pages: qc.say("没有原页面，按默认顺序"); return
    text = ASK.format(traits="\n".join(TRAITS[e] for e in base), allowed=json.dumps(base))
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": qc.jpeg_b64(cv2.imread(f), maxw=1000)}} for f in pages]
    try:
        r, ti, to = sb_review.call_multi(content, text)
    except Exception as e:
        qc.say(f"引擎推荐失败，按默认顺序：{e}"); return
    order = [e for e in r.get("order", []) if e in base]
    order += [e for e in base if e not in order]
    plan["engine_order"] = order
    plan["engine_reason"] = {"style": r.get("style", ""), "reason": r.get("reason", ""), "model": sb_review.MODEL}
    json.dump(plan, open(plan_f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    pi, po = sb_review.PRICE.get(sb_review.MODEL, (0, 0))
    qc.say("画风：" + r.get("style", ""))
    qc.say("推荐主镜头顺序：" + " → ".join(NAMES[e] for e in order) + "。" + r.get("reason", ""))
    qc.say(f"引擎推荐约 {round((ti * pi + to * po) / 1e6, 3)} 美元")


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])
