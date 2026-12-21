# 《新儿童文学研究》网络版 —— 内容与生成

《新儿童文学研究》（*New Children's Literature Studies*）是新艺文社出版的年刊，网址是 `https://www.nal-ai.org/journal/`。

页面是静态 HTML，由 `scripts/build_journal.py` 根据本目录的内容生成，输出到 `public/journal/`，随前端一起部署。做成静态页面，是为了让学术检索能直接读到每篇文章的元数据和全文。

## 目录
- `journal.yaml`：刊名、出版者、出版地、ISSN、版权等刊物信息。
  - `draft: true` 时所有页面都不被搜索引擎收录。正式上线前改为 `false`。
  - 拿到 ISSN 后填入 `issn_online`。
- `pages/*.md`：关于本刊、编委会、出版政策、投稿须知。
  - YAML 头里写 `slug`、`order` 和中英文 `title`。
  - 正文先写中文，再写一行 `<!-- en -->`，后面写英文。
- `volumes/<卷号>/volume.yaml`：卷号、年份、出版日期，以及本卷各栏目的顺序。
- `volumes/<卷号>/articles/*.md`：每篇文章一个文件，YAML 头的字段见 `00-sample.md`。
  - 标题、作者及单位、摘要和关键词都要写中英文。
  - 作者的 `mla` 字段填 MLA 写法的姓名。中文姓名姓在前、不加逗号，例如 `Chen Bochui`。
  - 收稿、录用、发表日期分别填 `received`、`accepted`、`published`。
  - `works_cited` 按 MLA 第 9 版书写，可以用 `*斜体*`。
  - 图片等文件放在 `volumes/<卷号>/media/<slug>/`，生成时会复制到文章网址下，正文里用 `fig-1.jpg` 这样的相对地址引用。
  - PDF 由 `scripts/journal_pdf.py` 生成，存成 `media/<slug>/<slug>.pdf` 后会自动挂到文章页；也可以用 `pdf` 字段指定别处的地址。两样都没有时，页面上的按钮显示「PDF 即将提供」。
  - `translation_note` 可以替换这一篇摘要下方的翻译说明（默认用 journal.yaml 里的 `ai_translation_note`）。
  - 正文用 Markdown 写，注释用 `[^1]` 脚注语法。
  - `sample: true` 的是排版样张，正式文章到位后删除。

## 生成
```
cd nal-web
python3 scripts/build_journal.py   # 生成网页，需要 markdown、pyyaml
python3 scripts/journal_pdf.py     # 生成各篇 PDF，需要 playwright（Chromium）
python3 scripts/build_journal.py   # 再生成一次，把 PDF 挂到文章页
```

## 第 1 卷的编辑说明
- 正文、注释由作者 PDF 原稿转换，逐字核对过，汉字数量与原稿一致。
- 注释保留作者原稿的写法；文末参考文献已改为 MLA 第 9 版格式，按作者字母排序。中文文献的拼音转写与英译题名由编辑部添加。
- 英文标题、摘要与关键词采用作者提供的版本，经编辑部校订。
生成的 `public/journal/` 要一起提交。`public/journal/assets/` 里的样式和脚本是手写的，生成时不会被覆盖。

## 文章网址
- 每卷：`/journal/v<卷号>/`
- 每篇文章：`/journal/v<卷号>/<slug>/`

网址一经发表就不再改动，引用格式里用的就是这个网址。
