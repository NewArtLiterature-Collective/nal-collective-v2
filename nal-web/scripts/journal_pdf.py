#!/usr/bin/env python3
"""为《新儿童文学研究》各篇文章生成 PDF（A4，页眉刊名卷次，页脚页码与固定网址）。

先运行 build_journal.py 生成网页，再运行本脚本：
    pip install playwright && playwright install chromium   # 本机首次
    python3 scripts/journal_pdf.py            # 全部文章
    python3 scripts/journal_pdf.py <slug>     # 只生成某一篇
PDF 写入 journal/volumes/<卷>/media/<slug>/<slug>.pdf，再运行一次 build_journal.py 即可挂到文章页。
"""
import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
SRC = ROOT / "journal"


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(PUBLIC))
    handler.log_message = lambda *a: None
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    j = yaml.safe_load((SRC / "journal.yaml").read_text(encoding="utf-8"))
    base = j["base_url"].rstrip("/")
    httpd = serve()
    port = httpd.server_address[1]
    jobs = []
    for vdir in sorted((SRC / "volumes").iterdir()):
        if not (vdir / "volume.yaml").exists():
            continue
        vol = yaml.safe_load((vdir / "volume.yaml").read_text(encoding="utf-8"))
        for f in sorted((vdir / "articles").glob("*.md")):
            meta = yaml.safe_load(f.read_text(encoding="utf-8").split("---", 2)[1])
            if meta.get("sample") or (only and meta["slug"] != only):
                continue
            jobs.append((vol, meta, "zh"))
            if (vdir / "articles" / "en" / f"{meta['slug']}.md").exists():
                jobs.append((vol, meta, "en"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        for vol, meta, lang in jobs:
            slug, n = meta["slug"], vol["number"]
            url = f"http://127.0.0.1:{port}/journal/v{n}/{slug}/?lang={lang}"
            page.goto(url, wait_until="networkidle")
            page.evaluate("""async () => {
                document.querySelectorAll('img[loading=lazy]').forEach(i => i.loading = 'eager');
                await Promise.all([...document.images].map(i => i.complete ? 1 : new Promise(r => { i.onload = i.onerror = r; })));
            }""")
            header = (f'<div style="width:100%;font-size:8px;color:#6d655b;padding:0 20mm;display:flex;justify-content:space-between;'
                      f'font-family:Noto Serif CJK SC,serif"><span>{(j["title"]["zh"] + " · ") if lang == "zh" else ""}{j["title"]["en"]}</span>'
                      f'<span>{vol["label"][lang]}</span></div>')
            footer = (f'<div style="width:100%;font-size:8px;color:#6d655b;padding:0 20mm;display:flex;justify-content:space-between;'
                      f'font-family:Noto Serif CJK SC,serif"><span>{base}/v{n}/{slug}/</span>'
                      f'<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
            out = SRC / "volumes" / str(n) / "media" / slug / (f"{slug}.pdf" if lang == "zh" else f"{slug}.en.pdf")
            out.parent.mkdir(parents=True, exist_ok=True)
            page.pdf(path=str(out), format="A4", print_background=True, display_header_footer=True,
                     header_template=header, footer_template=footer,
                     margin={"top": "22mm", "bottom": "20mm", "left": "20mm", "right": "20mm"})
            print(f"{out.relative_to(ROOT)}  {out.stat().st_size // 1024} KB")
        browser.close()
    httpd.shutdown()


if __name__ == "__main__":
    main()
