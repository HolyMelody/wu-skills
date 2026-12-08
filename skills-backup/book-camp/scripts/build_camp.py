#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-camp v1 · 主题集训手册的 HTML 生成器（沿用 book-merge 的版式与目录逻辑）

用法:
    python build_camp.py <集训目录> <输出.html> [--title 主题] [--subtitle 副题] [--kicker 眉标]

集训目录约定:
    00-*.md            路线页（主线、节点、时间表），渲染成轻量前置节
    01-*.md … NN-*.md  关卡，每关首个 "# " 为关名；关数不受 8 章上限约束
    a1-*.md 及以后      附录（取不到数字编号的 md 一律进附录）
    每个文件内 "## " 为节标题，"### " 为子标题
    <details class="ans">…</details> 折叠答案（每关一个，答案不与题同屏）
"""

import argparse
import glob
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(HERE)
_ASSETS = os.path.join(_ROOT, "assets")
ASSETS = _ASSETS if os.path.isdir(_ASSETS) else HERE


def read(path):
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    return ""


def inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r'"([^"\n]{1,140})"', "“\\1”", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(#([^)]+)\)", r'<a href="#\2">\1</a>', s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    return s


BLOCK_START = re.compile(r"^(#{2,5}\s|>\s?|\||[-*]\s|\d+\.\s|<details|<div|```)")


def md_to_html(md, demote=False, qid="", ans=""):
    if not md:
        return ""
    lines = md.replace("\r\n", "\n").split("\n")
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

        if s.startswith("<p class=") or s.startswith("<span") or s.startswith("<br"):
            out.append(s)
            i += 1
            continue

        if s.startswith("<details") or s.startswith("<div") or s.startswith("<figure"):
            tag = "figure" if s.startswith("<figure") else ("details" if s.startswith("<details") else "div")
            buf = [raw]
            i += 1
            while i < n and f"</{tag}>" not in buf[-1]:
                buf.append(lines[i])
                i += 1
            out.append("\n".join(buf))
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", s):
            out.append("<hr>")
            i += 1
            continue

        m = re.match(r"^(#{2,5})\s+(.*)$", s)
        if m:
            level = len(m.group(1))
            if demote:
                level = min(level + 1, 6)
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

        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>" + inline(" ".join(x.strip() for x in buf if x.strip())) + "</blockquote>")
            continue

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

        buf = []
        while i < n and lines[i].strip() and not BLOCK_START.match(lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            out.append(render_para(buf, qid, ans))
        else:
            i += 1
    return "\n".join(out)


OPT_LINE = re.compile(r"^[A-D][.．、]\s+\S")
DEF_LINE = re.compile(r"^(主线|地板|分裂点)[：:]")
PICK_LINE = re.compile(r"^你的选择")
PICK_CLASS = {"opt": ' class="opt"', "pick": ' class="pick"', "def": ' class="def"', "txt": ""}


def render_para(lines, qid="", ans=""):
    """选项行单独成行、单独给类，避免 A/B/C/D 被并成一段。

    有 qid（关卡号）时，选项与"你的选择"两行升级成答题卡：可点、可写、可导出。
    """
    runs, cur, kind = [], [], None
    for ln in lines:
        k = ("opt" if OPT_LINE.match(ln) else "pick" if PICK_LINE.match(ln) else "def" if DEF_LINE.match(ln) else "txt")
        if k != kind and cur:
            runs.append((kind, cur))
            cur = []
        kind = k
        cur.append(ln)
    if cur:
        runs.append((kind, cur))
    out = []
    for k, v in runs:
        if k == "opt" and qid:
            btns = []
            for x in v:
                m = re.match(r"^([A-D])[.．、]\s+(.*)$", x)
                key, body = (m.group(1), m.group(2)) if m else ("", x)
                btns.append(f'<button class="opt" type="button" data-k="{key}"><b>{key}</b>'
                            f"<span>{inline(body)}</span></button>")
            out.append(f'<div class="opts" data-q="{qid}" data-ans="{ans}">' + "".join(btns) + "</div>")
        elif k == "pick" and qid:
            out.append(f'<div class="zone" data-q="{qid}">'
                       '<textarea class="why" rows="2" placeholder="写一句理由，可留空"></textarea>'
                       '<div class="meta"><span class="st">还没选</span></div></div>')
        elif k in ("opt", "def"):            # 选项、定义行各占一段
            out.extend(f'<p class="{ "opt" if k == "opt" else "def" }">{inline(x)}</p>' for x in v)
        else:
            out.append(f'<p{PICK_CLASS[k]}>{inline(" ".join(v))}</p>')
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


def decorate(h):
    def _ans(m):
        inner = m.group(2).strip()
        # 稿件里自己写了 <div class="a"> 的，不再套一层
        if inner.startswith('<div class="a"'):
            return f'<details class="ans"><summary>{m.group(1)}</summary>{inner}</details>'
        return (f'<details class="ans"><summary>{m.group(1)}</summary>'
                f'<div class="a">{inner}</div></details>')

    h = re.sub(
        r'<details class="ans">\s*<summary>(.*?)</summary>(.*?)</details>',
        _ans,
        h,
        flags=re.S,
    )
    h = h.replace("〔例〕", '<span class="tagx">例</span>')
    h = h.replace("〔误〕", '<span class="tagx bad">误</span>')
    h = h.replace("★", '<span class="star">★</span>')
    return h


def first_heading(md):
    m = re.search(r"^#\s+(.*)$", md, re.M)
    if not m:
        return ""
    t = m.group(1).strip()
    t = re.sub(r"\s*\{#[\w\-]+\}\s*$", "", t)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("output")
    ap.add_argument("--title", default="")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--edition", default="", help="底本：版本、译者、出版信息，落在扉页")
    ap.add_argument("--kicker", default="集训")
    ap.add_argument("--lead", default="")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.directory, "*.md")))
    if not files:
        sys.exit("目录里没有 md")

    front, chapters, apps, head_lead = [], [], [], ""
    for p in files:
        base = os.path.basename(p)
        num = re.match(r"(\d+)", base)
        k = int(num.group(1)) if num else 999     # 无数字前缀（a1-*）进附录，别落进关卡段
        md = read(p)
        title = first_heading(md)
        qid = f"{k:02d}" if 1 <= k <= 99 else ""
        ans_m = re.search(r"正确项[：:]\s*([A-D])", md)
        body = md_to_html(md, demote=True, qid=qid, ans=(ans_m.group(1) if ans_m else ""))
        if k == 0:
            front.append((title, body))
        elif 1 <= k <= 99:
            chapters.append((title, body, f"ch-{k}"))
        else:
            apps.append((title, body, f"ap-{k}"))

    title = a.title or (front[0][0] if front else "未命名")
    subtitle = a.subtitle

    css = read(os.path.join(ASSETS, "style.css"))
    js = read(os.path.join(ASSETS, "app.js"))
    extra_css = """
.kicker{letter-spacing:.34em}
.body .tagx{display:inline-block;font:400 11px/1.6 "PingFang SC",sans-serif;padding:0 3px;vertical-align:1px;color:#8a6d3b;border:1px solid #d8c9a5;margin-right:2px}
.body .tagx.bad{color:#9c4632;border-color:#e2c0b6}
.cover .lede{margin-top:26px;font:400 17px/1.9 "PingFang SC","Microsoft YaHei",sans-serif;color:#e6d8bf;max-width:620px}
.frontnote{border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:22px 0}
.frontnote p{font-size:17px}
.apx{background:transparent;border:0;border-top:1px solid var(--line);padding-top:24px;padding:28px 32px;margin:0 0 34px}
.titlepage{padding:76px 0 56px;text-align:center;margin-bottom:48px}
.titlepage .t1{font-size:30px;font-weight:600;letter-spacing:.06em;margin:0 0 14px}
.titlepage .t2{font-size:15px;color:var(--muted);letter-spacing:.08em;margin:0 0 24px}
.titlepage .rule{width:48px;height:1px;background:var(--line);margin:0 auto 24px}
.titlepage .t3{font-size:13px;color:var(--muted);line-height:1.9;margin:0}
"""

    # 目录右栏只放章次号：单层章两位（01、02），附录用「附1」。号由脚本按序算，作者不手写。
    toc_ch = "".join(
        f'<a href="#{i}"><span class="tt">{html.escape(t)}</span>'
        f'<span class="td"></span><span class="tp">{k:02d}</span></a>'
        for k, (t, _, i) in enumerate(chapters, 1))
    toc_ap = "".join(
        f'<a href="#{i}"><span class="tt">{html.escape(t)}</span>'
        f'<span class="td"></span><span class="tp">附{k}</span></a>'
        for k, (t, _, i) in enumerate(apps, 1))

    parts = []
    if front:
        for fi, (t, b) in enumerate(front):
            parts.append(f'<section class="sec" id="sec-front-{fi}"><div class="sechead"><span class="num">00</span>'
                         f'<h2>{inline(t)}</h2></div><div class="body"><div class="frontnote">{b}</div></div></section>')
    for t, b, cid in chapters:
        parts.append(f'<article class="chapter" id="{cid}"><h2 class="ctitle">{inline(t)}</h2>{b}</article>')
    if apps:
        inner = "".join(f'<div class="apx" id="{i}"><h2 class="ctitle">{inline(t)}</h2>{b}</div>' for t, b, i in apps)
        parts.append(f'<section class="sec" id="sec-appendix"><div class="sechead"><span class="num">附</span>'
                     f'<h2>附录</h2><p class="dek">速查、名词、底本</p></div>{inner}</section>')

    out = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>{css}{extra_css}</style>
</head>
<body data-q="{len(chapters)}" data-book="{html.escape(title)}">
<div id="bar"></div>
<div id="answ">
  <span id="prog">已答 0 / {len(chapters)}</span>
  <button id="btnExport" type="button">导出答案</button>
</div>
<header class="cover">
  <div class="cover-in">
  <div class="kicker">{html.escape(a.kicker)}</div>
  <h1>{html.escape(title)}</h1>
  <div class="by">{html.escape(subtitle)}</div>
  {f'<div class="lede">{html.escape(a.lead)}</div>' if a.lead else ''}
  </div>
</header>
<div class="wrap">
<section class="titlepage">
  <div class="t1">{html.escape(title)}</div>
  {f'<p class="t2">{html.escape(subtitle)}</p>' if subtitle else ''}
  <div class="rule"></div>
  <p class="t3">{html.escape(a.edition)}</p>
</section>
<nav class="toc"><b>目次</b><a href="#sec-front-0">路线</a>
<div class="tocch">{toc_ch}</div>
<div class="tocch">{toc_ap}</div>
</nav>
{''.join(parts)}
<footer>
  书中引文取自所列底本，短引随文标出说话人；转述与作者判断不加引号。凡标〔例〕处为示例，标〔误〕处为典型错误说法，供对照，不是主张。
</footer>
</div>
<div id="exModal" class="exm">
  <div class="exbox">
    <div class="exh"><b>答案数据</b><span id="exClose">关闭</span></div>
    <p class="exhint">复制下面这段，粘回对话即可；也可以存成文件。</p>
    <textarea id="exText" rows="12" readonly></textarea>
    <div class="exrow">
      <button id="exCopy" type="button">复制</button>
      <button id="exDl" type="button">存成 .txt</button>
    </div>
  </div>
</div>
<div id="jump">
  <div class="panel" id="jumpPanel"></div>
  <div class="row">
    <button id="btnToc" title="章节目录（Esc 关闭）">目录</button>
    <button id="btnTop" title="回到顶部">↑</button>
  </div>
</div>
<script>{js}</script>
</body>
</html>
"""
    out = decorate(out)
    with open(a.output, "w", encoding="utf-8") as f:
        f.write(out)
    print(f"OK {a.output}  {len(out):,} 字符  章 {len(chapters)}  附 {len(apps)}")


if __name__ == "__main__":
    main()