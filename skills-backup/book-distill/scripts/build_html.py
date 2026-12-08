#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""book-distill HTML builder.

Usage: py -3 build_html.py <distill_dir> <output.html> [--title "书名"] [--author "作者"]

Reads the conventional distill files inside <distill_dir>:
  00-roadmap.md   (optional) 精读路线图
  01-core.md      核心观点（markdown, may contain #ch-N links)
  02-chapters.md  all chapters as '## <name>' sections + final 还看今朝-style chapter
  03-glossary.md  table: 术语 | 人话画面 | 解释  (or 术语 | 解释)
  04-methods.md   (optional) 方法论与框架

Output: one self-contained HTML file (no external assets).
"""
import re, io, os, sys, argparse
import markdown

CN = "零一二三四五六七八九十"

def cn2int(s):
    if s == "十": return 10
    if "十" in s:
        a, _, b = s.partition("十")
        return (CN.index(a) + 1 if a else 1) * 10 + (CN.index(b) if b else 0)
    return CN.index(s) + 1

def build_chmap(toc):
    """toc: list of (anchor, name). Return {text_variant: anchor}."""
    m = {}
    for anchor, name in toc:
        m[name] = anchor
        mm = re.match(r"第\s*([零一二三四五六七八九十百]+)\s*章", name)
        if mm:
            n = cn2int(mm.group(1))
            m[f"第{n}章"] = anchor
            m[f"第 {n} 章"] = anchor
        else:
            # non-章 headings: map first token (e.g. 还看今朝, 前言, 结语)
            tok = re.split(r"[\s：:—-]", name)[0]
            if tok:
                m[tok] = anchor
    return m

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("distill_dir")
    ap.add_argument("output")
    ap.add_argument("--title", default="蒸馏版")
    ap.add_argument("--author", default="")
    ap.add_argument("--subtitle", default="")
    args = ap.parse_args()

    def read(name):
        p = os.path.join(args.distill_dir, name)
        return io.open(p, encoding="utf-8").read() if os.path.exists(p) else ""

    roadmap, core = read("00-roadmap.md"), read("01-core.md")
    chapters, glossary, methods = read("02-chapters.md"), read("03-glossary.md"), read("04-methods.md")

    VD_CLS = {"印证": "ok", "奏效": "ok", "修正": "warn", "失效": "bad", "待观察": "dim"}
    VD_RE1 = re.compile(r"<strong>(?:判定·)?(印证|修正|失效|待观察|奏效)｜([^<]*)</strong>")
    VD_RE2 = re.compile(r"<strong>判定·(印证|修正|失效|待观察|奏效)</strong>｜")
    VD_RE3 = re.compile(r"<strong>(印证|修正|失效|待观察|奏效)</strong>｜")

    def md(t):
        h = markdown.markdown(t, extensions=["tables", "fenced_code", "sane_lists"])
        h = VD_RE1.sub(lambda m: f'<span class="vd vd-{VD_CLS[m.group(1)]}"><b>{m.group(1)}</b>｜{m.group(2)}</span>', h)
        h = VD_RE2.sub(lambda m: f'<span class="vd vd-{VD_CLS[m.group(1)]}"><b>{m.group(1)}</b></span>｜', h)
        return VD_RE3.sub(lambda m: f'<span class="vd vd-{VD_CLS[m.group(1)]}"><b>{m.group(1)}</b></span>｜', h)

    # chapters -> collapsible details + toc
    parts = re.split(r"(?m)^(## .+)$", chapters)
    chapter_html, toc = "", []
    for i in range(1, len(parts), 2):
        head, body = parts[i].strip(), (parts[i + 1] if i + 1 < len(parts) else "")
        name = re.sub(r"^##\s+", "", head).strip()
        anchor = f"ch-{len(toc)}"
        toc.append((anchor, name))
        chapter_html += (f'<details class="ch" id="{anchor}"><summary>{md(head)}</summary>'
                         f'<div class="ch-body prose">{md(body)}</div></details>')
    toc_links = "".join(f'<li><a href="#{a}">{n}</a></li>' for a, n in toc)

    # roadmap: linkify chapter mentions
    if roadmap:
        chmap = build_chmap(toc)
        rh = md(roadmap)
        for text, anchor in sorted(chmap.items(), key=lambda x: -len(x[0])):
            rh = rh.replace(text, f'<a href="#{anchor}">{text}</a>')
        roadmap_html = f'<div class="prose">{rh}</div>'
    else:
        roadmap_html = ""

    # glossary rows: support 2-col (术语|解释) and 3-col (术语|画面|解释)
    rows = re.findall(r"(?m)^\|(.+)\|$", glossary)
    terms = []
    for r in rows:
        cells = [c.strip() for c in r.strip("|").split("|")]
        if len(cells) >= 2 and cells[0] not in ("术语", "---") and not set(cells[0]) <= set("-: "):
            terms.append(cells)
    if terms and len(terms[0]) >= 3:
        term_rows = "".join(
            f'<tr data-term="{t[0]}{t[1]}{t[2]}"><td class="term">{t[0]}</td><td class="pic">{t[1]}</td><td>{t[2]}</td></tr>'
            for t in terms)
    else:
        term_rows = "".join(
            f'<tr data-term="{t[0]}{t[1] if len(t)>1 else ""}"><td class="term">{t[0]}</td><td>{t[1] if len(t)>1 else ""}</td></tr>'
            for t in terms)

    title = args.title
    author = args.author
    subtitle = args.subtitle or "自学体蒸馏版"

    html = TEMPLATE.format(
        title=title, author=author, subtitle=subtitle,
        roadmap_section=(f'<h2 class="h2" id="roadmap">精读路线图</h2>{roadmap_html}' if roadmap else ""),
        core_html=f'<div class="prose">{md(core)}</div>' if core else "",
        toc_links=toc_links, chapter_html=chapter_html,
        methods_section=(f'<h2 class="h2" id="methods">方法论与可迁移框架</h2><div class="prose">{md(methods)}</div>' if methods else ""),
        glossary_section=(f'<h2 class="h2" id="glossary">术语表</h2>'
            f'<input class="gsearch" id="gq" type="search" placeholder="搜索术语或人话画面" oninput="filt()">'
            f'<table class="gloss"><tbody id="gt">{term_rows}</tbody></table>' if terms else ""),
        author_line=f'{author}《{title}》' if author else title)

    io.open(args.output, "w", encoding="utf-8").write(html)
    print(f"written: {args.output}  chapters={len(toc)} terms={len(terms)}")

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} · {subtitle}</title>
<style>
:root {{ --ink:#1a1a2e; --accent:#8a5a2b; --bg:#f7f4ef; --card:#fff; --line:#e3ddd0; --dim:#8a7f6d; }}
* {{ box-sizing:border-box; }}
html {{ scroll-behavior:smooth; }}
body {{ font-family:"Source Han Serif SC","Noto Serif SC","Songti SC",serif; color:var(--ink); background:var(--bg); margin:0; line-height:1.95; -webkit-font-smoothing:antialiased; }}
.wrap {{ max-width:920px; margin:0 auto; padding:0 20px 80px; }}
.cover {{ background:linear-gradient(135deg,#2b2118,#4a3524); color:#f3e9d7; padding:56px 20px 44px; text-align:center; }}
.cover h1 {{ font-size:2.1rem; margin:0 0 8px; letter-spacing:.08em; }}
.cover .sub {{ opacity:.85; font-size:1rem; }}
.cover .meta {{ margin-top:18px; font-size:.85rem; opacity:.7; max-width:640px; margin-left:auto; margin-right:auto; }}
.cover::after {{ content:""; display:block; width:120px; height:2px; background:rgba(243,233,215,.4); margin:22px auto 0; }}
nav.toc {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:20px 26px; margin:28px 0; }}
nav.toc h2 {{ margin:0 0 10px; font-size:1.05rem; }}
nav.toc ol {{ margin:0; padding-left:20px; columns:2; column-gap:32px; }}
nav.toc a {{ color:var(--accent); text-decoration:none; }}
nav.toc a:hover {{ text-decoration:underline; }}
section.h2, h2.h2 {{ margin:44px 0 18px; padding-bottom:8px; border-bottom:2px solid var(--accent); font-size:1.4rem; }}
h3 {{ font-size:1.12rem; margin:30px 0 12px; padding-left:10px; border-left:3px solid var(--accent); }}
h4 {{ font-size:1rem; margin:20px 0 8px; color:#3d3226; }}
p {{ margin:10px 0; }}
.prose p {{ text-indent:2em; }}
.prose h3+p, .prose h4+p, .prose blockquote+p, .prose ul+p, .prose ol+p, .prose pre+p, .prose table+p, .prose hr+p, .prose p:first-child, .prose li p, .prose td p, .prose blockquote p {{ text-indent:0; }}
ul,ol {{ padding-left:24px; }}
li {{ margin:4px 0; }}
blockquote {{ border-left:3px solid var(--accent); margin:14px 0; padding:6px 16px; background:#faf6ee; color:#4a3f30; }}
code {{ background:#efe9dd; padding:1px 6px; border-radius:4px; font-size:.9em; }}
pre {{ background:#26221c; color:#e8dfc9; padding:16px; border-radius:8px; overflow-x:auto; }}
pre code {{ background:none; color:inherit; padding:0; }}
hr {{ border:none; border-top:1px solid var(--line); margin:30px 0; }}
details.ch {{ background:var(--card); border:1px solid var(--line); border-radius:10px; margin:14px 0; box-shadow:0 1px 3px rgba(60,45,25,.05); }}
details.ch[open] {{ border-color:#d8c9ae; }}
details.ch summary {{ cursor:pointer; padding:14px 20px; font-weight:600; font-size:1.08rem; list-style:none; }}
details.ch summary::before {{ content:"▸ "; color:var(--accent); }}
details.ch[open] summary::before {{ content:"▾ "; }}
details.ch summary:hover {{ background:#faf6ee; border-radius:10px; }}
.ch-body {{ padding:0 22px 18px; border-top:1px dashed var(--line); }}
.ch-body h2 {{ display:none; }}
.prose table {{ border-collapse:collapse; width:100%; margin:16px 0; font-size:.92rem; background:var(--card); }}
.prose th {{ background:#efe8da; font-weight:600; }}
.prose th, .prose td {{ border:1px solid var(--line); padding:8px 12px; text-align:left; vertical-align:top; }}
.prose tr:nth-child(even) td {{ background:#fbf8f2; }}
.vd {{ display:inline-block; padding:0 8px; border-radius:4px; font-size:.85em; font-weight:600; margin-right:2px; }}
.vd-ok {{ background:#e4f0e4; color:#3c6b3c; }}
.vd-warn {{ background:#faf0d9; color:#8a6a1f; }}
.vd-bad {{ background:#f6e2e0; color:#9a3b32; }}
.vd-dim {{ background:#eceae4; color:#6b6558; }}
.backtop {{ position:fixed; right:22px; bottom:22px; width:40px; height:40px; border-radius:50%; background:var(--accent); color:#fff; text-align:center; line-height:40px; text-decoration:none; opacity:.75; font-size:1.1rem; }}
.backtop:hover {{ opacity:1; }}
.gsearch {{ width:100%; padding:10px 14px; font-size:1rem; border:1px solid var(--line); border-radius:8px; margin:14px 0; font-family:inherit; }}
table.gloss {{ width:100%; border-collapse:collapse; background:var(--card); font-size:.88rem; }}
table.gloss td {{ border:1px solid var(--line); padding:8px 12px; vertical-align:top; }}
table.gloss td.term {{ font-weight:600; width:14%; white-space:nowrap; }}
table.gloss td.pic {{ width:26%; color:var(--dim); font-style:italic; }}
tr.hide {{ display:none; }}
.formula {{ background:linear-gradient(135deg,#3a2f22,#5a4630); color:#f3e9d7; border-radius:10px; padding:20px 24px; margin:18px 0; font-size:1.05rem; }}
.formula .f {{ font-size:1.2rem; font-weight:600; text-align:center; margin:8px 0; }}
.formula .note {{ font-size:.85rem; opacity:.8; text-align:center; }}
.numgrid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px; margin:18px 0; }}
.numcard {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; text-align:center; }}
.numcard .n {{ font-size:1.6rem; font-weight:700; color:var(--accent); }}
.numcard .d {{ font-size:.82rem; color:var(--dim); margin-top:4px; }}
footer {{ margin-top:60px; padding-top:20px; border-top:1px solid var(--line); font-size:.8rem; color:var(--dim); text-align:center; }}
@media (max-width:640px) {{ nav.toc ol {{ columns:1; }} .cover h1 {{ font-size:1.6rem; }} table.gloss {{ font-size:.8rem; }} }}
@media print {{ details.ch {{ display:block; }} details.ch .ch-body {{ display:block; }} }}
</style>
</head>
<body>
<div class="cover">
  <h1>{title}</h1>
  <div class="sub">{author} · {subtitle}</div>
  <div class="meta">带着问题读这本书：每章先押答案，再看机制，再做自测。翻到哪章学哪章，每节可独立读懂。</div>
</div>
<div class="wrap">
{roadmap_section}
<h2 class="h2" id="core">核心观点</h2>
{core_html}
<h2 class="h2" id="toc">目录</h2>
<nav class="toc"><ol>{toc_links}</ol></nav>
<h2 class="h2" id="chapters">分章精读</h2>
<p style="color:var(--dim);font-size:.9rem">每章结构：先押个答案 → 机制拆解 → 案例四向（原书/平行/当代镜鉴/边界）→ 自测 → 收敛。点击标题展开。</p>
{chapter_html}
{methods_section}
{glossary_section}
<footer>
本页面由 book-distill skill 生成 · 蒸馏笔记，非原书文本 · 原书版权归作者及出版社所有<br>
{author_line}
</footer>
</div>
<script>
function filt() {{
  var q = document.getElementById('gq').value.trim().toLowerCase();
  document.querySelectorAll('#gt tr').forEach(function(tr) {{
    tr.classList.toggle('hide', q && tr.dataset.term.toLowerCase().indexOf(q) === -1);
  }});
}}
</script>
<a class="backtop" href="#roadmap" title="回到顶部">↑</a>
</body>
</html>"""

if __name__ == "__main__":
    main()
