#!/usr/bin/env python3
"""《新儿童文学研究》静态页面生成器

读取 nal-web/journal/ 下的刊物信息、栏目页面和各卷文章，
生成 nal-web/public/journal/ 下的静态 HTML（随前端一起部署到 /journal/）。

为什么是静态页面：学术检索（Google Scholar 等）只读服务器直接返回的 HTML，
读不到浏览器端渲染的内容；每篇文章都要有固定网址和 citation_* 元数据。

用法（在 nal-web 目录下）：
    pip install markdown pyyaml
    python3 scripts/build_journal.py

内容格式见 journal/README.md。
"""
import html
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import markdown
import yaml

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "journal"
OUT = ROOT / "public" / "journal"
URL_PREFIX = "/journal"

esc = html.escape


# ---------------------------------------------------------------- 读取内容
def read_front(path: Path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise SystemExit(f"{path}: 缺少 YAML 头")
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def md(text: str) -> str:
    return markdown.markdown(text or "", extensions=["footnotes", "tables", "sane_lists"],
                             extension_configs={"footnotes": {"BACKLINK_TEXT": "↩"}})


def md_inline(text: str) -> str:
    out = md(text).strip()
    return re.sub(r"^<p>(.*)</p>$", r"\1", out, flags=re.S)


def split_lang(body: str):
    parts = re.split(r"^<!--\s*en\s*-->\s*$", body, maxsplit=1, flags=re.M)
    return parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")


def load():
    j = yaml.safe_load((SRC / "journal.yaml").read_text(encoding="utf-8"))
    pages = []
    for p in sorted((SRC / "pages").glob("*.md")):
        meta, body = read_front(p)
        zh, en = split_lang(body)
        pages.append({**meta, "zh": zh, "en": en})
    pages.sort(key=lambda x: x.get("order", 99))
    vols = []
    for vdir in sorted((SRC / "volumes").iterdir(), key=lambda d: int(d.name) if d.name.isdigit() else 0):
        if not vdir.is_dir():
            continue
        v = yaml.safe_load((vdir / "volume.yaml").read_text(encoding="utf-8"))
        arts = []
        for a in sorted((vdir / "articles").glob("*.md")):
            meta, body = read_front(a)
            meta["body"] = body
            enf = vdir / "articles" / "en" / f"{meta.get('slug')}.md"
            meta["body_en"] = enf.read_text(encoding="utf-8") if enf.exists() else None
            meta["volume"] = v["number"]
            arts.append(meta)
        arts.sort(key=lambda x: (x.get("order", 99), x.get("slug", "")))
        v["articles"] = arts
        vols.append(v)
    vols.sort(key=lambda v: v["number"], reverse=True)   # 最新一卷在前
    return j, pages, vols


# ---------------------------------------------------------------- 小工具
def bi(d, tag="span", cls=""):
    """中英文各一份，按当前界面语言显示其中一份。"""
    c = f" {cls}" if cls else ""
    return f'<{tag} class="zh{c}">{d["zh"]}</{tag}><{tag} class="en{c}">{d["en"]}</{tag}>'


HAN_RE = re.compile(r"[\u3400-\u9fff]")


def strip_han(s):
    """英文版用：去掉含汉字的片段（MLA 条目里的原文题名、作者原名等）。"""
    s = re.sub(r"\s*[\u3400-\u9fff][\u3400-\u9fff0-9·—…《》〈〉“”‘’（）：，、！？；．]*", "", s)
    return re.sub(r"\s+([,.\]])", r"\1", s)


def T(zh, en, tag="span"):
    return bi({"zh": zh, "en": en}, tag)


def art_url(a):
    return f"{URL_PREFIX}/v{a['volume']}/{a['slug']}/"


def fmt_date(s, lang):
    if not s:
        return ""
    d = s if isinstance(s, date) else date.fromisoformat(str(s))
    if lang == "zh":
        return f"{d.year} 年 {d.month} 月 {d.day} 日"
    return d.strftime("%-d %B %Y")


def issn_line(j):
    n = j.get("issn_online") or ""
    return T(f"ISSN {n}（网络版）", f"ISSN {n} (Online)") if n else T("ISSN（网络版）申请中", "ISSN (Online) pending")


def mla_authors(authors):
    names = [a.get("mla") or a["name_en"] for a in authors]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]}, and {authors[1]['name_en']}"
    return f"{names[0]}, et al"


def mla_citation(j, a, vol):
    t = a["title"]
    title = t["zh"] if t.get("en") in (None, "", t["zh"]) else f'{t["zh"]} [{t["en"]}]'
    au = mla_authors(a.get("authors", [])).rstrip(".")
    year = vol["year"]
    return (f'{esc(au)}. “{esc(title)}.” <i>{esc(j["title"]["en"])}</i>, vol. {vol["number"]}, {year}, '
            f'{esc(j["base_url"].rstrip("/").rsplit("/journal", 1)[0])}{art_url(a)}.')


# ---------------------------------------------------------------- 页面骨架
HEAD_JS = ("(function(){var l=null;try{l=new URLSearchParams(location.search).get('lang')||localStorage.getItem('ncls-lang')}catch(e){}"
           "l=l==='en'?'en':'zh';var d=document.documentElement;d.className='lang-'+l;d.lang=l==='en'?'en':'zh-Hans';})();")


def layout(j, *, title, body, canonical, meta="", noindex=False, active=""):
    t_zh = f"{title['zh']} · {j['title']['zh']}" if title else f"{j['title']['zh']} | {j['title']['en']}"
    t_en = f"{title['en']} · {j['title']['en']}" if title else j['title']['en']
    robots = '<meta name="robots" content="noindex, nofollow">' if (noindex or j.get("draft")) else ""
    nav_items = [("", T("本卷", "Current Issue")), ("archive", T("过刊", "Archive")),
                 ("about", T("关于本刊", "About")), ("board", T("编委会", "Editorial Board")),
                 ("policies", T("出版政策", "Policies")), ("submissions", T("投稿须知", "Submissions"))]
    nav = "".join(
        f'<a href="{URL_PREFIX}/{k + "/" if k else ""}"{" class=on" if k == active else ""}>{lbl}</a>'
        for k, lbl in nav_items)
    draft = (f'<div class="draft">{T("预览版：本刊尚在筹备中，页面内容为草稿。", "Preview: this journal is in preparation; content is provisional.")}</div>'
             if j.get("draft") else "")
    return f"""<!DOCTYPE html>
<html lang="zh-Hans" class="lang-zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(t_zh)}</title>
<script>{HEAD_JS}</script>
{robots}
<link rel="canonical" href="{esc(canonical)}">
<link rel="stylesheet" href="{URL_PREFIX}/assets/journal.css">
<link rel="icon" href="/favicon.svg">
{meta}
</head>
<body data-title-zh="{esc(t_zh)}" data-title-en="{esc(t_en)}">
<div class="topbar"><div class="wrap">
  <a href="/" class="home">{T("新艺文社 NAL", "NewArtLiterature Collective")}</a>
  <span class="langsw"><button data-lang="zh"><span class="zh">中文</span><span class="en">Chinese</span></button><span>/</span><button data-lang="en">English</button></span>
</div></div>
{draft}
<header class="mast"><div class="wrap">
  <a href="{URL_PREFIX}/" class="jt">
    <span class="jt-zh zh">{esc(j['title']['zh'])}</span>
    <span class="jt-en">{esc(j['title']['en'])}</span>
  </a>
  <div class="jsub">{bi(j['subtitle'])} · {issn_line(j)}</div>
  <nav class="jnav">{nav}</nav>
</div></header>
<main class="wrap">
{body}
</main>
<footer class="foot"><div class="wrap">
  <div><b class="zh">{esc(j['title']['zh'])} · </b><i>{esc(j['title']['en'])}</i></div>
  <div>{T("出版", "Published by")} {bi(j['publisher'])} · {bi(j['place'])} · {bi(j['frequency'])} · {issn_line(j)}</div>
  <div>{bi(j['copyright'])} <a href="mailto:{esc(j['email'])}">{esc(j['email'])}</a></div>
</div></footer>
<script src="{URL_PREFIX}/assets/journal.js"></script>
</body>
</html>
"""


# ---------------------------------------------------------------- 各类页面
def toc(vol):
    out = []
    for sec in vol.get("sections", []):
        items = [a for a in vol["articles"] if a.get("section") == sec["key"]]
        if not items:
            continue
        out.append(f'<h3 class="sec">{bi(sec)}</h3><ol class="toc">')
        for a in items:
            names = "、".join(x["name_zh"] for x in a.get("authors", []))
            names_en = ", ".join(x["name_en"] for x in a.get("authors", []))
            tag = f'<span class="tag">{T("样张", "Sample")}</span>' if a.get("sample") else ""
            out.append(f"""<li><a href="{art_url(a)}" class="t-zh zh">{esc(a['title']['zh'])}</a><a href="{art_url(a)}" class="t-zh en">{esc(a['title'].get('en', ''))}</a>{tag}
  <div class="t-en zh">{esc(a['title'].get('en', ''))}</div>
  <div class="au"><span class="zh">{esc(names)}</span><span class="en">{esc(names_en)}</span></div></li>""")
        out.append("</ol>")
    if not vol["articles"]:
        out.append(f'<p class="muted">{T("本卷文章即将发布。", "Articles in this volume are forthcoming.")}</p>')
    return "\n".join(out)


def page_home(j, pages, vols):
    about = next((p for p in pages if p["slug"] == "about"), None)
    first = lambda s: md(s.split("\n\n")[0]) if s else ""
    cur = vols[0] if vols else None
    body = f"""
<section class="intro">
  <div class="zh">{first(about['zh']) if about else ''}</div>
  <div class="en">{first(about['en']) if about else ''}</div>
  <p class="more"><a href="{URL_PREFIX}/about/">{T("关于本刊 →", "About the journal →")}</a></p>
</section>
<section>
  <h2 class="vh">{bi(cur['label']) if cur else ''}</h2>
  {toc(cur) if cur else ''}
</section>"""
    return layout(j, title=None, body=body, canonical=j["base_url"].rstrip("/") + "/", active="")


def page_volume(j, vol):
    pub = (f'<p class="muted">{T("出版日期：", "Published: ")}<span class="zh">{fmt_date(vol["published"], "zh")}</span>'
           f'<span class="en">{fmt_date(vol["published"], "en")}</span></p>') if vol.get("published") else ""
    body = f'<h1 class="ph">{bi(vol["label"])}</h1>{pub}{toc(vol)}'
    return layout(j, title=vol["label"], body=body, canonical=f'{j["base_url"].rstrip("/")}/v{vol["number"]}/')


def page_archive(j, vols):
    items = "".join(f'<li><a href="{URL_PREFIX}/v{v["number"]}/">{bi(v["label"])}</a>'
                    f'<span class="muted"> · {len([a for a in v["articles"] if not a.get("sample")])} {T("篇", "articles")}</span></li>'
                    for v in vols)
    body = f'<h1 class="ph">{T("过刊", "Archive")}</h1><ul class="arch">{items}</ul>'
    return layout(j, title={"zh": "过刊", "en": "Archive"}, body=body,
                  canonical=f'{j["base_url"].rstrip("/")}/archive/', active="archive")


def page_static(j, p):
    extra = ""
    if p["slug"] == "about":
        rows = [("刊名", "Title", f'{esc(j["title"]["zh"])}（{esc(j["title_translit"])}）', f'<i>{esc(j["title"]["en"])}</i>'),
                ("出版者", "Publisher", esc(j["publisher"]["zh"]), esc(j["publisher"]["en"])),
                ("出版地", "Place of publication", esc(j["place"]["zh"]), esc(j["place"]["en"])),
                ("创刊", "Founded", str(j["founded"]), str(j["founded"])),
                ("出版周期", "Frequency", esc(j["frequency"]["zh"]), esc(j["frequency"]["en"])),
                ("语言", "Languages", esc(j["languages"]["zh"]), esc(j["languages"]["en"])),
                ("形式", "Format", "网络版", "Online"),
                ("ISSN", "ISSN", (f'{j["issn_online"]}（网络版）' if j.get("issn_online") else "申请中"),
                 (f'{j["issn_online"]} (Online)' if j.get("issn_online") else "Pending")),
                ("引用格式", "Citation style", "MLA（第 9 版）", "MLA (9th edition)"),
                ("联系", "Contact", esc(j["email"]), esc(j["email"]))]
        tr = "".join(f"<tr><th>{T(a, b)}</th><td>{T(c, d)}</td></tr>" for a, b, c, d in rows)
        extra = f'<h2>{T("刊物信息", "Masthead")}</h2><table class="mastinfo">{tr}</table>'
    body = f'<h1 class="ph">{bi(p["title"])}</h1><div class="prose"><div class="zh">{md(p["zh"])}</div><div class="en">{md(p["en"])}</div>{extra}</div>'
    return layout(j, title=p["title"], body=body, canonical=f'{j["base_url"].rstrip("/")}/{p["slug"]}/', active=p["slug"])


def page_article(j, vol, a):
    url = j["base_url"].rstrip("/").rsplit("/journal", 1)[0] + art_url(a)
    authors = a.get("authors", [])
    affs = []
    for x in authors:
        k = (x.get("affiliation_zh", ""), x.get("affiliation_en", ""))
        if k not in affs:
            affs.append(k)
    affs = [a_ for a_ in affs if a_[0] or a_[1]]
    def sup_for(x):
        k = (x.get("affiliation_zh", ""), x.get("affiliation_en", ""))
        return f"<sup>{affs.index(k) + 1}</sup>" if k in affs and len(affs) > 1 else ""
    au_html = "".join(
        f'<span class="author"><span class="zh">{esc(x["name_zh"])}</span><span class="en">{esc(x["name_en"])}</span>'
        + sup_for(x)
        + (f' <a class="orcid" href="https://orcid.org/{esc(x["orcid"])}">ORCID</a>' if x.get("orcid") else "")
        + "</span>" for x in authors)
    aff_html = "".join(f'<div>{f"<sup>{i + 1}</sup> " if len(affs) > 1 else ""}<span class="zh">{esc(z)}</span><span class="en">{esc(e)}</span></div>'
                       for i, (z, e) in enumerate(affs))
    dates = "".join(
        f'<span>{T(lz, le)}<span class="zh">{fmt_date(a.get(k), "zh")}</span><span class="en">{fmt_date(a.get(k), "en")}</span></span>'
        for k, lz, le in (("received", "收稿：", "Received: "), ("accepted", "录用：", "Accepted: "), ("published", "发表：", "Published: "))
        if a.get(k))
    kw = a.get("keywords", {})
    pdf = a.get("pdf")
    if not pdf and (SRC / "volumes" / str(vol["number"]) / "media" / a["slug"] / f"{a['slug']}.pdf").exists():
        pdf = f"{URL_PREFIX}/v{vol['number']}/{a['slug']}/{a['slug']}.pdf"
    pdf_en = None
    if (SRC / "volumes" / str(vol["number"]) / "media" / a["slug"] / f"{a['slug']}.en.pdf").exists():
        pdf_en = f"{URL_PREFIX}/v{vol['number']}/{a['slug']}/{a['slug']}.en.pdf"
    off = lambda t: f'<span class="btn off">{t}</span>'
    pdf_btn = ((f'<a class="btn zh" href="{esc(pdf)}">下载 PDF</a>' if pdf else off('<span class="zh">PDF 即将提供</span>').replace('class="btn off"', 'class="btn off zh"'))
               + (f'<a class="btn en" href="{esc(pdf_en)}">Download PDF</a>' if pdf_en else '<span class="btn off en">PDF forthcoming</span>'))
    works = a.get("works_cited") or []
    works_en = a.get("works_cited_en") or [strip_han(w) for w in works]
    works_html = (f'<section class="refs"><h2>{T("参考文献", "Works Cited")}</h2>'
                  + '<ul class="zh">' + "".join(f"<li>{md_inline(w)}</li>" for w in works) + "</ul>"
                  + '<ul class="en">' + "".join(f"<li>{md_inline(w)}</li>" for w in works_en) + "</ul></section>") if works else ""
    cite = mla_citation(j, a, vol)
    site_ = esc(j["base_url"].rstrip("/").rsplit("/journal", 1)[0])
    au_en = esc(mla_authors([{"mla": x.get("name_en"), "name_en": x.get("name_en")} for x in a.get("authors", [])]).rstrip("."))
    cite_en = (f'{au_en}. “{esc(a["title"].get("en", "")).rstrip(".")}.” <i>{esc(j["title"]["en"])}</i>, vol. {vol["number"]}, '
               f'{vol["year"]}, {site_}{art_url(a)}.')
    sample = (f'<div class="samplebar">{T("排版样张：本页仅用于展示版式，不是正式发表的文章。", "Layout sample: this page only demonstrates the layout and is not a published article.")}</div>'
              if a.get("sample") else "")
    body_html = md(a["body"])
    # markdown 的脚注区块加上标题
    body_html = body_html.replace('<div class="footnote">', '<div class="footnote"><h2>注释</h2>', 1)
    if a.get("body_en"):
        en_html = md(a["body_en"]).replace('<div class="footnote">', '<div class="footnote"><h2>Notes</h2>', 1)
        en_html = en_html.replace('id="fn:', 'id="fnen:').replace('href="#fn:', 'href="#fnen:') \
                         .replace('id="fnref:', 'id="fnrefen:').replace('href="#fnref:', 'href="#fnrefen:')
    else:
        en_html = '<p class="muted">English translation in preparation.</p>'
    body_html = f'<div class="zh">{body_html}</div><div class="en" lang="en">{en_html}</div>'

    pubdate = a.get("published") or vol.get("published") or ""
    pd = str(pubdate).replace("-", "/") if pubdate else str(vol["year"])
    metas = [("citation_title", a["title"]["zh"]), ("citation_journal_title", j["title"]["en"]),
             ("citation_journal_abbrev", j.get("abbrev", "")), ("citation_publisher", j["publisher"]["en"]),
             ("citation_publication_date", pd), ("citation_volume", str(vol["number"])),
             ("citation_language", a.get("language", "zh")), ("citation_abstract_html_url", url),
             ("citation_keywords", "; ".join(kw.get("zh", []) + kw.get("en", []))),
             ("DC.title", a["title"]["zh"]), ("DC.title.alternative", a["title"].get("en", "")),
             ("description", a.get("abstract", {}).get("zh", ""))]
    metas += [("citation_author", x["name_zh"]) for x in authors]
    metas += [("citation_author_institution", x.get("affiliation_zh", "")) for x in authors[:1]]
    if j.get("issn_online"):
        metas.append(("citation_issn", j["issn_online"]))
    if pdf:
        site = j["base_url"].rstrip("/").rsplit("/journal", 1)[0]
        metas.append(("citation_pdf_url", pdf if pdf.startswith("http") else site + pdf))
    meta = "\n".join(f'<meta name="{k}" content="{esc(str(v))}">' for k, v in metas if v)

    lang_note = T("", "Full text in Chinese. ") if a.get("language", "zh") == "zh" else ""
    sec = next((s for s in vol.get("sections", []) if s["key"] == a.get("section")), None)
    body = f"""{sample}
<div class="crumb"><a href="{URL_PREFIX}/v{vol['number']}/">{bi(vol['label'])}</a>{(' · ' + bi(sec)) if sec else ''}</div>
<article class="art">
  <h1 class="at-zh zh">{esc(a['title']['zh'])}</h1>
  <h1 class="at-zh at-en-main en">{esc(a['title'].get('en', ''))}</h1>
  <div class="at-en zh">{esc(a['title'].get('en', ''))}</div>
  <div class="authors">{au_html}</div>
  <div class="affs">{aff_html}</div>
  <div class="dates">{dates}</div>
  <div class="actions">{pdf_btn}<a class="btn ghost" href="#cite">{T("引用本文", "Cite this article")}</a></div>

  <section class="abs">
    <div class="zh"><h2>摘要</h2><p>{esc(a.get('abstract', {}).get('zh', ''))}</p>
    <p class="kw"><b>关键词：</b>{'；'.join(esc(k) for k in kw.get('zh', []))}</p></div>
    <h2 lang="en">Abstract</h2><p lang="en">{esc(a.get('abstract', {}).get('en', ''))}</p>
    <p class="kw" lang="en"><b>Keywords:</b> {'; '.join(esc(k) for k in kw.get('en', []))}</p>
    <p class="ainote"><span class="zh">{(a.get('translation_note') or j['ai_translation_note'])['zh']}</span><span class="en">{(j['en_translation_note']['en'] if a.get('body_en') else (a.get('translation_note') or j['ai_translation_note'])['en'])}</span></p>
  </section>

  <div class="prose body">
    {body_html}
  </div>
  {works_html}

  <section class="cite" id="cite">
    <h2>{T("引用本文（MLA）", "Cite this article (MLA)")}</h2>
    <p class="citetext zh">{cite}</p>
    <p class="citetext en">{cite_en}</p>
    <button class="btn ghost copy" data-copy=".citetext">{T("复制", "Copy")}</button>
  </section>
  <p class="rights">{bi(j['copyright'])} {bi(j['access'])}</p>
</article>"""
    return layout(j, title=a["title"], body=body, canonical=url, meta=meta, noindex=bool(a.get("sample")))


# ---------------------------------------------------------------- 输出
def write(rel: str, content: str):
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def main():
    j, pages, vols = load()
    assets = OUT / "assets"
    keep_assets = assets.exists()
    if OUT.exists():
        for child in OUT.iterdir():
            if child.name != "assets":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
    if not keep_assets:
        print("缺少 public/journal/assets/（样式与脚本），请从仓库恢复", file=sys.stderr)
    write("index.html", page_home(j, pages, vols))
    write("archive/index.html", page_archive(j, vols))
    for p in pages:
        write(f"{p['slug']}/index.html", page_static(j, p))
    n = 0
    for v in vols:
        write(f"v{v['number']}/index.html", page_volume(j, v))
        for a in v["articles"]:
            write(f"v{v['number']}/{a['slug']}/index.html", page_article(j, v, a))
            media = SRC / "volumes" / str(v["number"]) / "media" / a["slug"]
            if media.is_dir():
                for f in media.iterdir():
                    shutil.copy(f, OUT / f"v{v['number']}" / a["slug"] / f.name)
            n += 1
    print(f"已生成：{len(pages)} 个栏目页，{len(vols)} 卷，{n} 篇文章 → {OUT}")


if __name__ == "__main__":
    main()
