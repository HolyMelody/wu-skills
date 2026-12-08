#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-distill v3 · 单文件 HTML 生成器

用法:
    python build_html.py <distill目录> <输出.html> --title 书名 --author 作者 [--subtitle 副题]

读取 v3 七件套（00-contract / 01-problem / 02-map / 03-chapters / 04-verdict / 05-terms / 06-appendix），
缺文件时自动回退 v2 命名（00-roadmap / 01-core / 02-chapters / 03-glossary / 04-methods / 05-chart），
方便旧目录继续出图。
"""

import argparse
import html
import os
import re
import sys
import json
from datetime import date

# ---------------------------------------------------------------- 读取

STYLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "references", "style-contract.md")


def load_style(path=STYLE_FILE):
    """版式数字的唯一真源：references/style-contract.md 里的 ```json 块。

    以前这些数散在 SKILL 正文、CSS 变量和命令行缺省里，三处一漂移，
    执行的人就只能停下来问"到底按哪个"。现在只有这一处，脚本读它。
    """
    try:
        raw = read_file(path) or ""
    except OSError:
        return {}
    m = re.search(r"```json\s*(\{.*?\})\s*```", raw, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except ValueError:
        return {}

V3 = {
    "contract": "00-contract.md",
    "problem": "01-problem.md",
    "map": "02-map.md",
    "chapters": "03-chapters.md",
    "verdict": "04-verdict.md",
    "terms": "05-terms.md",
    "appendix": "06-appendix.md",
}
V2_FALLBACK = {
    "map": ["00-roadmap.md", "01-core.md"],
    "chapters": ["02-chapters.md"],
    "terms": ["03-glossary.md"],
    "appendix": ["04-methods.md", "05-chart.md"],
}


def read_file(path):
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
        except FileNotFoundError:
            return ""
    return ""


def load(directory):
    data = {}
    for key, name in V3.items():
        p = os.path.join(directory, name)
        if os.path.exists(p):
            data[key] = strip_private(read_file(p))
    for key, names in V2_FALLBACK.items():
        if key in data:
            continue
        parts = []
        for n in names:
            p = os.path.join(directory, n)
            if os.path.exists(p):
                parts.append(strip_private(read_file(p)))
        if parts:
            data[key] = "\n\n".join(parts)
    return data


# ---------------------------------------------------------------- Markdown

def inline(s):
    s = html.escape(s, quote=False)
    # 直引号转中文弯引号（成对才转，落单的保持原样）
    s = re.sub(r'"([^"\n]{1,120})"', "“\\1”", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(#([^)]+)\)", r'<a href="#\2">\1</a>', s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    return s


BLOCK_START = re.compile(r"^(#{2,5}\s|>\s?|\||[-*]\s|\d+\.\s|<details|<div|```)")


def md_to_html(md, demote=False):
    if not md:
        return ""
    lines = md.replace("\r\n", "\n").split("\n")
    # 去掉文件首个一级标题（书名已在封面）
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].startswith("# "):
        lines.pop(0)

    out, i, n = [], 0, len(lines)
    while i < n:
        raw = lines[i]
        s = raw.strip()
        if not s:
            i += 1
            continue

        # 原始 HTML 单行透传（权重标签等）
        if s.startswith("<p class=") or s.startswith("<span") or s.startswith("<br"):
            out.append(s)
            i += 1
            continue

        # 原始 HTML 透传（details 等）
        if s.startswith("<details") or s.startswith("<div") or s.startswith("<figure"):
            buf = [raw]
            i += 1
            while i < n and lines[i].strip() and not lines[i].strip().startswith("<"):
                buf.append(lines[i])
                i += 1
            if i < n and lines[i].strip().startswith("</"):
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        # 标题
        m = re.match(r"^(#{2,5})\s+(.*)$", s)
        if m:
            level = len(m.group(1))
            if demote:
                level = min(level + 1, 6)   # 节内小标题降一级：章是 h2，节内从 h3 起
            text = m.group(2).strip()
            anchor = ""
            am = re.search(r"\{#([\w\-]+)\}\s*$", text)
            if am:
                anchor = am.group(1)
                text = text[: am.start()].strip()
            attr = f' id="{anchor}"' if anchor else ""
            out.append(f"<h{level}{attr}>{inline(text)}</h{level}>")
            i += 1
            continue

        # 表格
        if s.startswith("|"):
            rows = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            body = [r for r in cells if not re.match(r"^:?-{2,}:?$", r[0] or "")]
            if not body:
                continue
            out.append('<div class="tw"><table>')
            out.append("<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in body[0]) + "</tr></thead>")
            out.append("<tbody>")
            for r in body[1:]:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            out.append("</tbody></table></div>")
            continue

        # 引用
        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + inline(" ".join(x.strip() for x in buf if x.strip())) + "</blockquote>")
            continue

        # 列表
        if re.match(r"^[-*]\s|^\d+\.\s", s):
            items = []
            while i < n:
                cur = lines[i]
                mm = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", cur)
                if mm:
                    items.append((mm.group(1), mm.group(2)))
                    i += 1
                    continue
                if not cur.strip():
                    j = i + 1
                    while j < n and not lines[j].strip():
                        j += 1
                    if j < n and re.match(r"^\s*([-*]|\d+\.)\s+", lines[j]):
                        i = j
                        continue
                break
            out.append(render_list(items))
            continue

        # 段落
        buf = []
        while i < n and lines[i].strip() and not BLOCK_START.match(lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            out.append(f"<p>{inline(' '.join(buf))}</p>")
        else:
            i += 1
    return "\n".join(out)


def render_list(items):
    out, mode = [], None
    for mk, txt in items:
        tag = "ol" if mk.endswith(".") else "ul"
        if tag != mode:
            if mode:
                out.append(f"</{mode}>")
            out.append(f"<{tag}>")
            mode = tag
        out.append(f"<li>{inline(txt)}</li>")
    if mode:
        out.append(f"</{mode}>")
    return "\n".join(out)


# ---------------------------------------------------------------- 徽章

STATUS = {
    "仍有效": "ok", "局部有效": "part", "已被替代": "no",
    "被推翻": "no", "待观察": "part",
    "成立": "ok", "存疑": "part", "局部成立": "part",
    "奏效": "ok", "修正": "part", "失效": "no",
    "印证": "ok", "适用": "ok", "不适用": "no",
    "有用": "ok", "过时": "no",
}
STATUS_RE = "|".join(sorted(STATUS, key=len, reverse=True))


def decorate(h):
    # 自测答案包一层，便于排版
    h = re.sub(
        r'<details class="ans">\s*<summary>(.*?)</summary>(.*?)</details>',
        lambda m: f'<details class="ans"><summary>{m.group(1)}</summary><div class="a">{m.group(2).strip()}</div></details>',
        h,
        flags=re.S,
    )

    def cell(m):
        t = m.group(1)
        return f'<td class="st"><span class="chip {STATUS[t]}">{t}</span></td>'

    h = re.sub(r"<td>\s*(" + STATUS_RE + r")\s*</td>", cell, h)
    # "本章回答"降为轻量提问行，把重量让给章首题记
    h = h.replace("<blockquote>本章回答", '<blockquote class="ask">本章回答')
    for k, cls in (("硬", "e1"), ("软", "e2"), ("理", "e3")):
        h = h.replace(f"〔{k}〕", f'<span class="ev {cls}">{k}</span>')
    h = h.replace("★", '<span class="star">★</span>')
    return h


# ---------------------------------------------------------------- 章节切分

CH_RE = re.compile(r"^##\s+(.*)$", re.M)


def split_chapters(md):
    """按二级标题切章，返回 [(anchor, title, html)]"""
    md = md.replace("\r\n", "\n")
    parts = CH_RE.split(md)
    # parts[0] 是首个 ## 之前的内容
    head = parts[0]
    chunks = []
    for k in range(1, len(parts), 2):
        title = parts[k].strip()
        body = parts[k + 1] if k + 1 < len(parts) else ""
        anchor = ""
        am = re.search(r"\{#([\w\-]+)\}\s*$", title)
        if am:
            anchor = am.group(1)
            title = title[: am.start()].strip()
        chunks.append((anchor, title, body))
    return head, chunks


PRIVATE = re.compile(r"不发布|工艺参数")


def strip_private(md):
    """去掉标了"不发布"的二级节：契约里的字数、档位、配额是写给作者看的，不印给读者。"""
    head, chunks = split_chapters(md)
    kept = [f"## {t}\n{b}" for _, t, b in chunks if not PRIVATE.search(t)]
    return head + "\n" + "\n".join(kept)


def chapter_articles(md, start_index=1):
    head, chunks = split_chapters(md)
    out = [md_to_html(head)] if head.strip() else []
    for idx, (anchor, title, body) in enumerate(chunks, start=start_index):
        cid = anchor or f"ch-{idx}"
        out.append(
            f'<article class="chapter" id="{cid}">'
            f'<h2 class="ctitle">{inline(title)}</h2>'
            f"{md_to_html(body)}</article>"
        )
    return "\n".join(out), [c[1] for c in chunks], [c[0] or f"ch-{i}" for i, c in enumerate(chunks, start=start_index)]


# ---------------------------------------------------------------- 模板

CSS = """
:root{
  --ink:#1c1a17; --ink2:#3f3a33; --muted:#7d7568; --line:#e2dbcf;
  --paper:#f7f3ea; --card:#fffdf8;
  --ok:#3f6b4f; --part:#a1742a; --no:#9c4632;
  --accent:#5a4a38;
  --cols:31; --fs:17px; --pad:28px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0;background:var(--paper);color:var(--ink);
  font-family:"Source Han Serif SC","Noto Serif SC","Songti SC","SimSun",Georgia,serif;
  font-size:var(--fs);line-height:1.85;
  -webkit-font-smoothing:antialiased; overflow-x:hidden;
}
#bar{position:fixed;top:0;left:0;height:2px;width:0;background:var(--accent);z-index:99;opacity:.6}
/* 版心 = 行长 × 字号。先定一行多少字，再反推宽度，不要先画框再塞字 */
.wrap{max-width:calc(var(--cols) * var(--fs) + var(--pad) * 2);margin:0 auto;padding:0 var(--pad) 96px}

/* 封面 */
.cover{
  width:100vw;
  margin-left:calc(50% - 50vw);
  margin-right:calc(50% - 50vw);
  padding:96px 0 68px;
  background:linear-gradient(160deg,#211d18,#3a3128 60%,#4a3d2e);
  color:#f4ecdd; position:relative; overflow:hidden;
}
.cover-in{max-width:calc(var(--cols) * var(--fs) + var(--pad) * 2);margin:0 auto;padding:0 var(--pad);position:relative;z-index:1}
.cover:after{
  content:"";position:absolute;right:-80px;top:-60px;width:320px;height:320px;
  border:1px solid rgba(244,236,221,.16);border-radius:50%;
}
.cover .kicker{
  font:600 13px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;
  letter-spacing:.34em;text-transform:uppercase;color:#c9b48d;margin-bottom:26px;
}
.cover h1{
  font-size:44px;line-height:1.24;margin:0 0 18px;font-weight:600;letter-spacing:.04em;
  max-width:640px;
}
.cover .by{font:400 15px/1.7 "PingFang SC","Microsoft YaHei",sans-serif;color:#cbbfa8;letter-spacing:.08em}
.cover .formula{
  margin-top:34px;padding-top:20px;border-top:1px solid rgba(244,236,221,.2);
  font:400 15px/1.9 "PingFang SC","Microsoft YaHei",sans-serif;color:#e4d6bd;max-width:660px;
}
.cover .stamp{
  margin-top:30px;font:400 13px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;
  color:#9d907a;letter-spacing:.14em;
}

/* 扉页：封面与目录之间的一页，底本落在这里 */
.titlepage{padding:84px 0 64px;text-align:center;margin-bottom:52px}
.titlepage .t1{font-size:30px;font-weight:600;letter-spacing:.06em;margin:0 0 14px}
.titlepage .t2{font-size:15px;color:var(--muted);letter-spacing:.08em;margin:0 0 26px}
.titlepage .t3{font-size:13px;color:var(--muted);line-height:1.9;margin:0}
.titlepage .rule{width:48px;height:1px;background:var(--line);margin:0 auto 26px}

/* 目录 */
nav.toc{
  background:none;border:0;border-top:1px solid var(--line);border-bottom:1px solid var(--line);
  border-radius:0;padding:20px 0;margin:0 0 56px;
  font:400 15px/2 "PingFang SC","Microsoft YaHei",sans-serif;
}
nav.toc b{display:block;font:600 13px/1.6 "PingFang SC",sans-serif;letter-spacing:.2em;color:var(--muted);margin-bottom:10px}
nav.toc a{display:flex;align-items:baseline;color:var(--ink2);text-decoration:none;padding:4px 0;white-space:normal;border-bottom:1px solid transparent}
nav.toc a:hover{color:var(--accent);border-bottom-color:var(--accent)}
/* 目录右栏只有一个槽：屏上是章次（04·2），纸上由 to_pdf 覆盖成页码。百分比不进这个槽。 */
nav.toc .tt{flex:0 1 auto}
nav.toc .td{flex:1 1 auto;min-width:1.2em;margin:0 8px 4px;border-bottom:1px dotted #d9cbb2}
nav.toc .tp{flex:0 0 auto;color:var(--muted);font-size:13px;font-variant-numeric:tabular-nums;letter-spacing:.02em}
.tocch{margin-top:14px;padding-top:12px;border-top:1px solid var(--line);font:400 13px/2 "PingFang SC","Microsoft YaHei",sans-serif}
.tocch a{display:flex;align-items:baseline;color:#5f574b;text-decoration:none;padding:3px 0;margin-left:1.4em;white-space:normal;border-bottom:1px solid transparent}
.tocch a:hover{color:var(--accent);border-bottom-color:var(--accent)}

/* 区块 */
.sec{margin:0 0 72px}
.sechead{display:flex;align-items:baseline;gap:14px;margin:0 0 26px;padding-bottom:12px;border-bottom:1px solid var(--line)}
.sechead .num{font:600 13px/1 "PingFang SC",sans-serif;color:var(--muted);letter-spacing:.2em}
.sechead h2{font-size:23px;margin:0;font-weight:600;letter-spacing:.03em}
.sechead .dek{margin:0 0 0 auto;font:400 13px/1.6 "PingFang SC",sans-serif;color:var(--muted);text-align:right}

/* 正文 */
/* 正文：书籍排版——首行缩进两字，段间只留三成行距 */
.body p{margin:0 0 .3em;text-indent:2em;text-align:justify;text-justify:inter-ideograph;line-break:strict;word-break:normal;hanging-punctuation:allow-end}
/* 引文、列表、表格、题记、图注不缩进，层级才看得出来 */
.body blockquote p,.body li p,.body td p,.body th p,.body figure.epi p,
.body figure.epi .q,.body figcaption,.body .tw p{text-indent:0}
.body h2{
  font-size:20px;font-weight:600;margin:2.2em 0 .7em;letter-spacing:.02em;
  color:var(--ink);padding-bottom:8px;border-bottom:1px solid #eee6d8;
}
.body h2:first-child{margin-top:0}
.body h3{
  font-size:17px;margin:2em 0 .7em;font-weight:600;color:var(--ink);
  padding-left:11px;border-left:3px solid var(--accent);
}
.body h4{font-size:17px;margin:1.5em 0 .5em;color:var(--ink2);font-weight:600}
.body strong{font-weight:600;color:#151310}
.body a{color:var(--accent);text-decoration:none;border-bottom:1px solid #d8cbb4;white-space:nowrap}
.body code{font:13px/1.6 "SFMono-Regular",Consolas,monospace;background:#efe8da;padding:1px 5px;border-radius:3px}
.body ul,.body ol{margin:0 0 1em;padding-left:1.3em}
.body li{margin:.3em 0}
.body blockquote{
  margin:1.4em 0;padding:14px 20px;background:#f0e9db;border-left:3px solid #c8b795;
  color:var(--ink2);font-size:17px;border-radius:0 4px 4px 0;
}
/* 章首题记：全书只给骨架章用，是整个版式里唯一的"重" */
.body figure.epi{margin:0 0 1.9em;padding:2px 0 4px 20px;border-left:2px solid #c9b48d}
.body figure.epi .q{font-size:20px;line-height:1.86;color:#231e18}
.body figure.epi figcaption{
  margin-top:10px;font:400 13px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;
  color:var(--muted);letter-spacing:.12em;
}
/* 本章回答：轻，别跟题记抢重量 */
.body blockquote.ask{
  margin:0 0 1.7em;padding:0 0 0 14px;background:transparent;border-left:2px solid #ddd0b6;
  color:#6a5d49;font-size:15px;line-height:1.8;
}
.body hr{border:0;border-top:1px solid var(--line);margin:2em 0}

/* 表格 */
.tw{overflow-x:auto;margin:1.3em 0}
table{border-collapse:collapse;width:100%;font:400 15px/1.7 "PingFang SC","Microsoft YaHei",sans-serif}
th{
  text-align:left;padding:9px 12px;background:#efe8da;color:var(--ink2);
  font-weight:600;font-size:13px;letter-spacing:.04em;border-bottom:1px solid #ddd2bd;
}
td{padding:10px 12px;border-bottom:1px solid #eee6d8;vertical-align:top}
tr:hover td{background:#fbf7ee}
td.st{white-space:nowrap}

/* 徽章 */
.chip{
  display:inline-block;padding:1px 9px;border-radius:11px;font-size:13px;line-height:1.8;
  font-family:"PingFang SC","Microsoft YaHei",sans-serif;white-space:nowrap;
}
.chip.ok{color:var(--ok);background:#e6efe6;border:1px solid #c6dbcb}
.chip.part{color:var(--part);background:#f6ecd8;border:1px solid #e4d0a8}
.chip.no{color:var(--no);background:#f6e3de;border:1px solid #e2c0b6}
.ev{
  display:inline-block;min-width:1.5em;text-align:center;margin-left:2px;
  font:400 11px/1.6 "PingFang SC",sans-serif;padding:0 3px;border-radius:3px;vertical-align:1px;
}
.ev.e1{color:#3f6b4f;border:1px solid #bdd2c2}
.ev.e2{color:#7d6b45;border:1px solid #d8c9a5}
.ev.e3{color:#5b6270;border:1px solid #c6ccd6}
.star{color:#b98c3a;font-size:13px}

/* 章节卡 */
.chapter{
  background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
  border-radius:4px;padding:30px 32px 26px;margin:0 0 34px;
}
.chapter .ctitle{
  display:flex;align-items:baseline;gap:12px;font-size:20px;font-weight:600;
  margin:0 0 22px;padding-bottom:12px;border-bottom:1px solid #eee6d8;letter-spacing:.02em;
}
.chapter .cnum{font:600 13px/1 "PingFang SC",sans-serif;color:var(--muted);letter-spacing:.18em}
.wtag{
  margin:-10px 0 20px;font:400 11px/1.6 "PingFang SC","Microsoft YaHei",sans-serif;
  color:#9a8c74;letter-spacing:.14em;text-transform:uppercase;
}

/* 契约卡 */
.contract{background:#f1ebdd;border:1px solid #e0d4bc;border-radius:5px;padding:8px 24px 18px}
.contract table{font-size:15px}
.contract th{background:transparent;border-bottom:1px solid #d8c9ad;color:#6d5f49}
.contract td:first-child{width:1%;white-space:nowrap;color:#6d5f49;font-size:13px;letter-spacing:.04em}

/* 自测折叠 */
details.ans{
  margin:.9em 0 1.2em;padding-left:0;
}
details.ans summary{
  display:inline-block;cursor:pointer;
  font:400 13px/1.7 "PingFang SC","Microsoft YaHei",sans-serif;color:#7d6234;
  background:#f3ebda;border:1px solid #e2d3b6;border-radius:13px;
  padding:2px 12px;list-style:none;letter-spacing:.06em;transition:.15s;
}
details.ans summary:hover{background:#eee2c9}
details.ans summary::-webkit-details-marker{display:none}
details.ans summary:after{content:"　展开";font-size:11px;color:#a08a5f}
details.ans[open] summary:after{content:"　收起"}
details.ans .a{font-size:15px;color:var(--ink2);padding:8px 0 0 14px;border-left:2px solid #d8c9ad;margin-top:8px}

/* 页脚 */
footer{
  border-top:1px solid var(--line);margin-top:40px;padding-top:22px;
  font:400 13px/1.9 "PingFang SC",sans-serif;color:var(--muted);
}
/* 悬浮导航：读到中段也能一步回目录、换章 */
#jump{position:fixed;right:24px;bottom:24px;z-index:80;display:none;flex-direction:column;align-items:flex-end;gap:9px}
#jump.on{display:flex}
#jump .panel{
  display:none;max-height:min(56vh,430px);overflow:auto;
  background:var(--card);border:1px solid var(--line);border-radius:8px;
  padding:9px 6px;box-shadow:0 10px 30px rgba(60,48,32,.14);min-width:200px;
  font:400 13px/1.95 "PingFang SC","Microsoft YaHei",sans-serif;
}
#jump.open .panel{display:block}
#jump .panel .ph{
  font:600 11px/1.6 "PingFang SC",sans-serif;letter-spacing:.2em;color:var(--muted);
  padding:0 12px 6px;
}
#jump .panel a{
  display:block;color:var(--ink2);text-decoration:none;padding:2px 12px;
  border-left:2px solid transparent;white-space:nowrap;
}
#jump .panel a:hover{background:#f3ebda;color:var(--accent)}
#jump .panel a.cur{color:var(--accent);border-left-color:var(--accent);background:#f7f1e3}
#jump button:focus-visible,#jump .panel a:focus-visible{outline:2px solid #c9b48d;outline-offset:2px}
.chapter,.sec{scroll-margin-top:28px}
#jump .row{display:flex;gap:8px}
#jump button{
  font:400 13px/1 "PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink2);
  background:var(--card);border:1px solid var(--line);border-radius:17px;padding:10px 15px;
  cursor:pointer;box-shadow:0 3px 12px rgba(60,48,32,.08);letter-spacing:.04em;
}
#jump button:hover{border-color:#cbb994;color:var(--accent)}
#jump button:active{transform:translateY(1px)}

/* 章末换章 */
.chnav{
  display:flex;justify-content:space-between;align-items:flex-start;gap:18px;
  margin-top:28px;padding-top:14px;border-top:1px dashed #e6ddc9;
  font:400 13px/1.7 "PingFang SC","Microsoft YaHei",sans-serif;
}
.chnav a{color:var(--muted);text-decoration:none;max-width:47%}
.chnav a:hover{color:var(--accent)}
.chnav a .k{display:block;font-size:11px;letter-spacing:.14em;color:#a89a83;margin-bottom:1px}
.chnav a.nx{text-align:right;margin-left:auto}

@media (max-width:640px){
  body{font-size:17px}
  .wrap{padding:0 18px 72px}
  .cover{padding:64px 0 48px}
  .cover h1{font-size:30px}
  .chapter{padding:22px 20px}
  .sechead .dek{display:none}
  nav.toc{padding:18px 18px}
  nav.toc a{display:block;white-space:normal;margin:0}
  .tocch a{display:block;white-space:normal;margin-right:0}
  table{font-size:13px}
  th,td{padding:8px 8px}
  .contract{padding:4px 14px 12px}
  .contract td:first-child{white-space:normal;width:62px;font-size:13px}
  #jump{right:12px;bottom:12px}
  #jump .panel{max-height:46vh;min-width:184px}
  .chnav{font-size:13px}
}

@media print{
  /* 交互件只在屏幕上存在 */
  #bar,#top,#jump,.chnav{display:none!important}
  /* 纸上的书：封面、扉页、目录、每章，各占一页起 */
  header.cover, section.titlepage, nav.toc{page-break-after:always}
  article.chapter, section.sec{page-break-before:always}
  .chapter, .apx{border:0!important;background:transparent!important;page-break-inside:auto}
  .cover{background:#fff;color:#000;margin:0;padding:0;border:0;width:auto}
  .cover:after{display:none}
  .cover h1{font-size:26pt}
  .cover .kicker,.cover .by,.cover .formula,.cover .stamp{color:#333}
  .wrap{max-width:none!important;padding:0!important}
  body{background:#fff;font-size:10.5pt;line-height:1.75}
  p{orphans:2;widows:2}
  /* 目录必须一页装下：条目多时收紧，不许剩一行翻到次页 */
  nav.toc{font-size:10pt!important;line-height:1.55!important;margin:0!important;padding:14pt 0!important}
  nav.toc a{padding:2px 0!important}
  nav.toc .tocch a{padding:1px 0!important}
  h1,h2,h3{page-break-after:avoid}
  a{color:#000;text-decoration:none}
  img{max-width:100%!important;height:auto!important}
}
"""

JS = """
(function(){
  var bar=document.getElementById('bar'),
      jump=document.getElementById('jump'),
      panel=document.getElementById('jumpPanel'),
      btnToc=document.getElementById('btnToc'),
      btnTop=document.getElementById('btnTop'),
      toc=document.querySelector('nav.toc');
  var chs=[].slice.call(document.querySelectorAll('.chapter'));

  // 把章节列表搬进浮动面板
  var src=document.querySelector('nav.toc .tocch');
  panel.innerHTML='<div class="ph">跳到</div>'+(src?src.innerHTML:'');
  var links=[].slice.call(panel.querySelectorAll('a'));

  // 章末换章
  chs.forEach(function(ch,i){
    function title(k){
      var h=chs[k]&&chs[k].querySelector('h2');
      return h?h.textContent.replace(/\\s+/g,' ').trim():'';
    }
    var d=document.createElement('div');d.className='chnav';
    d.innerHTML=
      (i>0?'<a href="#'+chs[i-1].id+'"><span class="k">上一章</span>'+title(i-1)+'</a>':'<span></span>')+
      (i<chs.length-1?'<a class="nx" href="#'+chs[i+1].id+'"><span class="k">下一章</span>'+title(i+1)+'</a>':'');
    ch.appendChild(d);
  });

  // 当前位置
  var cur=-1;
  function mark(){
    var y=window.scrollY+140,n=-1;
    for(var i=0;i<chs.length;i++){ if(chs[i].offsetTop<=y) n=i; }
    if(n===cur)return; cur=n;
    links.forEach(function(a,k){a.classList.toggle('cur',k===n)});
  }
  function onScroll(){
    var h=document.documentElement;
    var p=h.scrollTop/Math.max(1,(h.scrollHeight-h.clientHeight));
    bar.style.width=(p*100).toFixed(2)+'%';
    jump.classList.toggle('on',h.scrollTop>520);
    mark();
  }
  document.addEventListener('scroll',onScroll,{passive:true});onScroll();
  window.addEventListener('resize',mark);

  btnTop.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'})});
  btnToc.addEventListener('click',function(e){
    e.stopPropagation();
    var opening=!jump.classList.contains('open');
    jump.classList.toggle('open',opening);
    if(opening){
      mark();
      var c=panel.querySelector('a.cur');
      if(c&&c.scrollIntoView) c.scrollIntoView({block:'nearest'});
    }
  });
  document.addEventListener('click',function(e){
    if(jump.classList.contains('open')&&!jump.contains(e.target)) jump.classList.remove('open');
  });
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape') jump.classList.remove('open');
  });
  panel.addEventListener('click',function(e){
    if(e.target.closest('a')) jump.classList.remove('open');
  });

  window.addEventListener('beforeprint',function(){
    document.querySelectorAll('details').forEach(function(d){d.open=true});
  });
  document.addEventListener('click',function(e){
    var a=e.target.closest('a[href^="#"]');
    if(!a)return;
    var el=document.getElementById(a.getAttribute('href').slice(1));
    if(el){e.preventDefault();el.scrollIntoView({behavior:'smooth',block:'start'});}
  });
})();
"""


def build(data, title, author, subtitle="", edition=""):
    # 章节
    ch_html, ch_titles, ch_ids = "", [], []
    if data.get("chapters"):
        ch_html, ch_titles, ch_ids = chapter_articles(data["chapters"])

    formula = ""
    if data.get("map"):
        m = re.search(r"^>\s*(.+)$", data["map"], re.M)
        if m:
            formula = m.group(1).strip()

    secs = []

    if data.get("contract"):
        secs.append((
            "sec-contract", "01", "这本书的读法", "它属于哪一类，该按什么速度读",
            f'<div class="contract">{md_to_html(data["contract"], demote=True)}</div>',
        ))
    if data.get("problem"):
        secs.append(("sec-problem", "02", "作者的问题", "他在跟谁吵，刀落在哪",
                     md_to_html(data["problem"], demote=True)))
    if data.get("map"):
        secs.append(("sec-map", "03", "全书地图", "主线、承重论点、读法",
                     md_to_html(data["map"], demote=True)))
    if ch_html:
        secs.append(("sec-chapters", "04", "分章精读", "骨架详读，肌理略读",
                     ch_html))
    if data.get("verdict"):
        secs.append(("sec-verdict", "05", "判定与争点", "分层判，不混判",
                     md_to_html(data["verdict"], demote=True)))
    if data.get("terms"):
        secs.append(("sec-terms", "06", "术语", "只在正文用到时才收",
                     md_to_html(data["terms"], demote=True)))
    if data.get("appendix"):
        secs.append(("sec-appendix", "07", "附录", "公式、框架、延伸",
                     md_to_html(data["appendix"], demote=True)))

    toc = []
    for sid, num, name, dek, _ in secs:
        toc.append(f'<a href="#{sid}"><span class="tt">{name}</span>'
                   f'<span class="td"></span><span class="tp">{num}</span></a>')

    body = []
    for sid, num, name, dek, content in secs:
        body.append(
            f'<section class="sec" id="{sid}">'
            f'<div class="sechead"><span class="num">{num}</span><h2>{name}</h2>'
            f'<p class="dek">{dek}</p></div>'
            f'<div class="body">{content}</div></section>'
        )

    ch_list = ""
    if ch_ids:
        # 分章精读里的每章，右栏给章次号：所属部分号 · 章序（04·1、04·2…），章序不补零。
        # 号由脚本按序算，作者不手写——手写就会和各书各自的编号体例打架。
        part = next((n for s, n, _, _, _ in secs if s == "sec-chapters"), "04")
        ch_list = '<div class="tocch">' + "".join(
            f'<a href="#{i}"><span class="tt">{html.escape(t)}</span>'
            f'<span class="td"></span><span class="tp">{part}·{k}</span></a>'
            for k, (i, t) in enumerate(zip(ch_ids, ch_titles), 1)
        ) + "</div>"

    today = date.today().strftime("%Y.%m.%d")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · 蒸馏笔记</title>
<style>{CSS}</style>
</head>
<body>
<div id="bar"></div>
<header class="cover">
  <div class="cover-in">
  <div class="kicker">蒸馏笔记</div>
  <h1>{html.escape(title)}</h1>
  <div class="by">{html.escape(author)}{'　·　' + html.escape(subtitle) if subtitle else ''}</div>
  {f'<div class="formula">{html.escape(formula)}</div>' if formula else ''}
  </div>
</header>
<div class="wrap">
<section class="titlepage">
  <h2 class="t1">{html.escape(title)}</h2>
  {f'<p class="t2">{html.escape(subtitle)}</p>' if subtitle else ''}
  <div class="rule"></div>
  <p class="t3">{html.escape(author)}{f'<br>{html.escape(edition)}' if edition else ''}</p>
</section>
<nav class="toc"><b>目录</b>{''.join(toc)}{ch_list}</nav>
{''.join(body)}
<footer>
  本文是蒸馏笔记，不是原书替代。判定与证据标注为读者自查入口：〔硬〕可查文献或数据，〔软〕印象式评论，〔理〕作者推理。<br>
  引文均取自原书，转述处已标"转述"。
</footer>
</div>
<div id="jump">
  <div class="panel" id="jumpPanel"></div>
  <div class="row">
    <button id="btnToc" title="章节目录（Esc 关闭）">目录</button>
    <button id="btnTop" title="回到顶部">↑</button>
  </div>
</div>
<script>{JS}</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("output")
    ap.add_argument("--title", required=True)
    ap.add_argument("--author", default="")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--edition", default="", help="底本：版本、译者、出版信息，落在扉页")
    ap.add_argument("--cols", type=int, default=None,
                    help="一行多少字。缺省取 references/style-contract.md 里的 cols（现为 31）")
    a = ap.parse_args()
    st = load_style()
    a.cols = a.cols or st.get("cols", 31)
    fs = st.get("font_px", 17)
    pad = st.get("pad_px", 28)

    if not os.path.isdir(a.directory):
        sys.exit(f"目录不存在: {a.directory}")
    data = load(a.directory)
    if not data:
        sys.exit("目录里没有可读的 md 文件")
    out = decorate(build(data, a.title, a.author, a.subtitle, a.edition))
    out = out.replace("--cols:31;", f"--cols:{a.cols};")
    # 落成字面值：var()/calc() 会让第三方体检工具读不到版心与字号
    out = out.replace("font-size:var(--fs)", f"font-size:{fs}px")
    out = out.replace("calc(var(--cols) * var(--fs) + var(--pad) * 2)",
                      f"{a.cols * fs + pad * 2}px")
    out = out.replace("var(--pad)", f"{pad}px")
    with open(a.output, "w", encoding="utf-8") as f:
        f.write(out)
    print(f"OK  {a.output}  {len(out):,} 字符  章节 {out.count('class=\"chapter\"')}"
          f"  行长 {a.cols} 字")


if __name__ == "__main__":
    main()