"""主镜头引擎的逐级补拍顺序（2026-12-28 定）。

ORDER 是各模式的默认顺序；分镜复核后 pick_engine.py 按全书画风推荐首选引擎，写进 plan["engine_order"]，
order_of() 以推荐为准，但只在本模式允许的引擎里排：国内模式作品不出境，永远不用 Gemini。
"""
ORDER = {"foreign": ["gemini", "hwan", "wan"], "domestic": ["hwan", "wan"], "best": ["gemini", "hwan", "wan"]}
NAMES = {"gemini": "Gemini", "hwan": "HappyWan", "wan": "Wan 3.0"}


def allowed(engine):
    return ORDER.get(engine, ORDER["foreign"])


def order_of(plan):
    base = allowed(plan.get("engine", "foreign"))
    want = [e for e in plan.get("engine_order") or [] if e in base]
    return want + [e for e in base if e not in want]
