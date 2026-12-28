"""管理员审核页：把质检后仍被否决的镜头集中到一个网页，附目标图、抽帧、质检原话和处理命令。

python3 review.py <书>     生成 final/review_<书>.html（自包含，图片内嵌），anim.ps1 get 时一起取回
"""
import base64, html, json, os, sys, time
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qc

WORK = qc.WORK
p = qc.p


def img_tag(img, w=560):
    if img is None: return "<div class='miss'>（没有图）</div>"
    return f"<img src='data:image/jpeg;base64,{qc.jpeg_b64(img, maxw=w * 2)}' style='width:{w}px'>"


def main(book):
    plan = qc.load_plan(book)
    res, det = qc.jload(p(f"qc_{book}.json"), {}), qc.jload(p(f"qc_{book}_detail.json"), {})
    out = p(plan["out_dir"]); jobs = {}
    for kind, items in (("images", plan.get("images", [])), ("clips", plan["clips"]), ("bridges", plan.get("bridges", []))):
        for j in items: jobs[(kind, j["id"])] = j
    picks = {**plan.get("clip_picks", {}), **plan.get("bridge_picks", {})}
    rows = []
    for key, d in sorted(det.items()):
        sid, m = key.split("/")
        if d.get("accepted") or res.get(sid, {}).get(m, 0) < qc.VETO: continue
        kind = "images" if m == "image" else ("bridges" if sid.startswith("BS") else "clips")
        if kind != "images" and picks.get(sid) not in (None, m): continue       # 用的不是这一版（别的引擎通过了），不用处理
        j = jobs.get((kind, sid))
        if not j: continue
        if kind == "images":
            refs = [cv2.imread(qc.src_of(j["inputs"][0], plan)), cv2.imread(qc.src_of(f"img:{sid}", plan) or "")]
            labels = ["原图区域", "改图结果"]
        else:
            f = os.path.join(out, f"{sid}_{m}.mp4")
            first = cv2.imread(qc.src_of(j["first"], plan) or "")
            sheet = qc.frames_sheet(f) if os.path.exists(f) else None
            refs = ([first, cv2.imread(qc.src_of(j["last"], plan) or ""), sheet] if kind == "bridges" else [first, sheet])
            labels = (["开头要接上的画面", "结尾要到达的画面", "生成视频（每秒 2 帧）"] if kind == "bridges" else ["首帧目标", "生成视频（每秒 2 帧）"])
        defects = "".join(f"<li><b>{html.escape(str(x.get('severity', '')))} 级 · {html.escape(str(x.get('type', '')))}</b>：{html.escape(str(x.get('desc', '')))}</li>"
                          for x in d.get("defects", []))
        hist = "、".join(f"第 {i + 1} 版 {h[1]} 级" for i, h in enumerate(d.get("history", []))) or "无"
        cmd = lambda a, extra="": f"powershell -ExecutionPolicy Bypass -File deploy\\anim.ps1 fix {book} -Shot {sid} -Action {a}{extra}"
        engines = [] if plan.get("engine") == "foreign" else [e for e in qc.ORDER["best"] if e != m]
        cmds = [("接受现在这一版", cmd("accept")),
                ("补充要求后重做（改 -Text 的内容）", cmd("prompt", ' -Text "只有两个孩子，不要加任何人物或物体"'))]
        cmds += [(f"换成 {e} 重做", cmd("engine", f" -Engine {e}")) for e in engines if kind != "images"]
        if kind == "clips": cmds.append(("退回原画（首帧静图加轻微推镜）", cmd("still")))
        cmd_html = "".join(f"<div class='cmd'><span>{html.escape(t)}</span><code>{html.escape(c)}</code></div>" for t, c in cmds)
        figs = "".join(f"<figure>{img_tag(im, 900 if 'frames' in lb or '视频' in lb else 420)}<figcaption>{lb}</figcaption></figure>" for im, lb in zip(refs, labels))
        prompt = j.get("prompt", "")
        rows.append(f"""<section><h2>{sid} · {'改图' if kind == 'images' else ('过渡' if kind == 'bridges' else '主镜头')} · {m}
<span class='sev'>{res[sid][m]} 级</span></h2>
<div class='figs'>{figs}</div>
<p class='meta'>质检员：{html.escape(d.get('by', ''))}；重做记录：{hist}</p>
<p class='prompt'><b>要求：</b>{html.escape(prompt)}</p><ul>{defects}</ul>{cmd_html}</section>""")
    os.makedirs(p("final"), exist_ok=True)
    body = "".join(rows) or "<p class='ok'>没有需要管理员处理的镜头。</p>"
    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>审核：{html.escape(plan.get('title', book))}</title>
<style>body{{font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;margin:24px;color:#222;background:#fafafa}}
section{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:16px;margin:18px 0}}h2{{margin:0 0 10px;font-size:18px}}
.sev{{background:#c0392b;color:#fff;border-radius:4px;padding:1px 8px;font-size:13px;margin-left:8px}}
.figs{{display:flex;flex-wrap:wrap;gap:12px}}figure{{margin:0}}figcaption{{font-size:12px;color:#666}}img{{border:1px solid #ccc}}
.meta{{color:#666;font-size:13px}}.prompt{{font-size:13px;background:#f4f4f4;padding:8px;border-radius:4px}}
.cmd{{margin:6px 0;font-size:13px}}.cmd span{{display:inline-block;min-width:240px;color:#555}}code{{background:#eef;padding:3px 6px;border-radius:3px;user-select:all}}
.ok{{font-size:18px;color:#2e7d32}}</style></head><body>
<h1>审核：{html.escape(plan.get('title', book))}</h1><p>生成于 {time.strftime('%Y-%m-%d %H:%M')}，共 {len(rows)} 个镜头需要处理。
每个镜头选一条命令，在 cmd（qitian_i2v_test 文件夹）里运行；服务器只重做这个镜头和受它影响的部分，然后重新合成。</p>{body}</body></html>"""
    dst = p("final", f"review_{book}.html")
    open(dst, "w", encoding="utf-8").write(doc)
    print(f"审核页：{dst}（{len(rows)} 个待处理）")


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])
