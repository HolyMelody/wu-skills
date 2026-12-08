# -*- coding: utf-8 -*-
"""to_pdf.py —— 把单文件 HTML 母版打成可送印/可阅读的 PDF（带页码、目录带页码、带书签）。

为什么要有它：EPUB 解决"在手机上看"，PDF 解决"打印、送审、发给人不怕跑版"。
两件事都不该每次现想，所以各给一条命令。

用法：
    python to_pdf.py <母版.html> <输出.pdf> [--paper A5|A4|16开] [--chrome 路径]
                     [--no-folio] [--folio-from N] [--no-toc-pages] [--no-bookmarks]

分三步：
  1. 注入只对打印生效的 CSS，叫本机 Chrome 无头打印一版（页面布局以这一版为准）；
  2. 用 PyMuPDF 打开这一版，把目录里每条章级锚点定位到实际页码，回填母版目录的 `span.tp`
     （模板里那个位置原本放的是"占几成"的百分比），再打第二版——纸上目录就带页码了；
  3. 在第二版上逐页压页脚页码，并把章级目录写成 PDF 书签。

为什么不用 CSS 的 @page 页码盒：Chrome 的 print-to-pdf 不支持 counter(page)，
页码只能事后压上去。用本机已装的 PyMuPDF，不必再装 WeasyPrint 那套 GTK 依赖。

坑：Chrome 若不带 --user-data-dir，会"成功退出但不落盘"。
坑：路径含 & 或中文时先落到纯 ASCII 临时目录，Chrome 对这类路径不稳。
坑：打印版目录只排章级（li.fold / li.lv2 隐藏）。全排的话一本 12 章 144 节的书，目录要占十页。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

PAPERS = {"A5": ("148mm", "210mm"), "A4": ("210mm", "297mm"), "16开": ("185mm", "260mm")}

PRINT_CSS = """
@page { size: %(w)s %(h)s; margin: 18mm 16mm 20mm 16mm; }
html, body { background: #fff !important; }
.wrap, .cover-in { max-width: none !important; padding: 0 !important; }
body { font-size: 10.5pt !important; line-height: 1.75 !important; }
p { orphans: 2; widows: 2; }
h1, h2, h3 { page-break-after: avoid; }
div.parthead, article.chapter, section.chapter, section.titlepage { page-break-before: always !important; }
header.cover, section.titlepage { page-break-after: always; }
nav.toc { padding: 0 !important; page-break-before: always !important; }
nav.toc ol { margin: 0 !important; }
nav.toc a { color: inherit !important; text-decoration: none !important; padding: 6px 0 !important; font-size: 11pt !important; }
nav.toc .tp { font-variant-numeric: tabular-nums; color: #555 !important; }
nav.toc .tt { flex: 0 1 auto !important; }
nav.toc .td { flex: 1 1 auto !important; transform: none !important; margin: 0 8px 4px !important; }
nav.toc li.fold, nav.toc li.lv2 { display: none !important; }
nav.toc .pp { font-variant-numeric: tabular-nums; color: #444 !important; margin-left: .9em;
              min-width: 2.2em; text-align: right; }
.sechead .num { letter-spacing: 0 !important; }
.titlepage .t3 { max-width: 26em; margin: 0 auto; text-wrap: balance; }
header.cover { display: none !important; }   /* 纸上不重复封面：扉页即首页 */
nav.toc > a[href="#sec-appendix"] { display: none !important; }  /* 附录行由"附1"那条代表，避免两行同页 */
section.titlepage { padding-top: 46mm !important; }
a { color: inherit !important; text-decoration: none !important; }
img { max-width: 100%% !important; height: auto !important; }
footer, #jump, #bar { display: none !important; }
"""

CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

# 书版（trade）追加样式：纸面版专用，不改母版。原则是"线条少、留白多、字号差拉开"，
# 不做色块、不做圆角、不做装饰图标——纸书上那些东西一律显廉。
PRINT_TRADE = """
@page { size: %(w)s %(h)s; margin: 19mm 17mm 17mm 17mm; }
body { font-size: 10.2pt !important; line-height: 1.92 !important; }
p { margin: 0 0 .30em !important; orphans: 3; widows: 3; }
h2.ctitle { font-size: 17pt !important; letter-spacing: .03em !important;
            margin: 0 0 4mm !important; padding-bottom: 3.2mm !important;
            border-bottom: .5pt solid #bfb29a !important; }
h3 { font-size: 11.6pt !important; margin: 6.5mm 0 2.2mm !important; letter-spacing: .02em; }
.sechead { display: block !important; margin: 0 0 6mm !important;
           padding-bottom: 0 !important; border-bottom: 0 !important; }
.sechead .num { display: block !important; font-size: 24pt !important; line-height: 1 !important;
                color: #b6a88c !important; letter-spacing: 0 !important; margin: 0 0 2mm !important; }
.sechead h2 { font-size: 17pt !important; letter-spacing: .03em !important;
              margin: 0 0 4mm !important; padding-bottom: 3.2mm !important;
              border-bottom: .5pt solid #bfb29a !important; }
.sechead .dek { margin: 0 !important; text-align: left !important; }
section.titlepage { padding-top: 62mm !important; }
.titlepage .t1 { font-size: 24pt !important; letter-spacing: .12em !important; }
.titlepage .t2 { font-size: 11pt !important; letter-spacing: .16em !important; }
.titlepage .rule { width: 26mm !important; height: .5pt !important; background: #bfb29a !important; }
.titlepage .t3 { max-width: 21em !important; margin: 0 auto !important; text-align: center !important;
                 font-size: 8.8pt !important; line-height: 1.95 !important;
                 text-wrap: balance; word-break: keep-all; }
nav.toc { border-top: 0 !important; border-bottom: 0 !important; padding-top: 2mm !important; }
nav.toc > b, nav.toc b { font-size: 9pt !important; letter-spacing: .34em !important; color: #8a7b62 !important; }
nav.toc a { font-size: 10.4pt !important; line-height: 2.5 !important; }
nav.toc .tocch { border-top: 0 !important; margin-top: 0 !important; padding-top: 0 !important; }
nav.toc .tocch a { line-height: 2.5 !important; margin-left: 0 !important; }
nav.toc a { padding-left: 0 !important; }
nav.toc .pp { min-width: 2.4em !important; }
nav.toc .td { border-bottom-color: #c9b795 !important; }
blockquote, .quote { margin: 2.2mm 0 2.2mm 2em !important; font-size: 9.6pt !important; }
/* 前言五格的 .frontnote 在屏幕版是上下双线框；纸上双线紧挨章首发丝线，成了重影，撤掉。 */
.frontnote { border: 0 !important; padding: 0 !important; }
.frontnote p { font-size: 10.2pt !important; }
   /* 整段引文：纸面版把"以引号起头、通篇没有别的成分"的段落做成引文块，与作者话分开。
   只是纸面观感，不改 HTML 母版结构。 */
p.qin { text-indent: 0 !important; margin: .7em 0 .7em 1.4em !important;
        font-size: 9.5pt !important; line-height: 1.86 !important; color: #35302a !important; }
"""

TRADE_HEAD_FONT = "china-s"

ANCHOR_RE = re.compile(r'<a href="#([^"]+)"([^>]*)>(.*?)</a>', re.S)
TP_RE = re.compile(r'(<span class="tp">)(.*?)(</span>)', re.S)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def find_chrome(explicit=""):
    if explicit:
        return explicit if os.path.isfile(explicit) else ""
    for c in CANDIDATES:
        if os.path.isfile(c):
            return c
    return ""


def build_html(html, css):
    if "</head>" in html:
        return html.replace("</head>", '<style media="print">%s</style>\n</head>' % css, 1)
    return '<style media="print">%s</style>\n' % css + html


def render(chrome, html, tmpdir, tag):
    src = os.path.join(tmpdir, "in_%s.html" % tag)
    with open(src, "w", encoding="utf-8") as f:
        f.write(html)
    out = os.path.join(tmpdir, "out_%s.pdf" % tag)
    profile = os.path.join(tmpdir, "profile_%s" % tag)
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           "--user-data-dir=" + profile, "--print-to-pdf-no-header",
           "--print-to-pdf=" + out, "file:///" + src.replace("\\", "/")]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
    return out if os.path.isfile(out) else ""


def norm(s):
    return WS_RE.sub("", unicodedata.normalize("NFKC", s))


def toc_entries(html):
    """取 nav.toc 里的 [(锚点id, 显示文本, 层级)]，按文档顺序。

    只认 span.tt 里的标题文本：锚点里还有 span.tp（章次号）与 span.td（引线），
    全取进来会把"01"粘进标题，后面按标题找页就永远找不着。
    """
    m = re.search(r'<nav class="toc".*?</nav>', html, re.S)
    if not m:
        return []
    body = m.group(0)
    out = []
    for am in ANCHOR_RE.finditer(body):
        inner = am.group(3)
        tm = re.search(r'<span class="tt">(.*?)</span>', inner, re.S)
        label = WS_RE.sub(" ", TAG_RE.sub(" ", tm.group(1) if tm else inner)).strip()
        if not label:
            continue
        label = re.sub(r"\s*\d+%\s*$", "", label).strip()   # 目录里的百分比不是标题
        lv = 1 if 'class="lv1"' in body[max(0, am.start() - 120):am.start()] else 2
        out.append((am.group(1), label, lv))
    return out


def locate(doc, entries):
    """条目 → 页码（0 基）。先认出目录占哪几页，再从目录之后按顺序往后找。

    目录页的判断不能用 lv1 标签（模板不一定带），用"这一页命中了几条标题"：
    目录页会同时出现大多数标题，正文页只出现其中一条。
    """
    texts = [norm(p.get_text("text")) for p in doc]
    labels = [norm(l) for _, l, _ in entries if len(norm(l)) >= 3]
    if not labels:
        return {}
    need = max(3, int(len(labels) * 0.4) + 1)
    toc_pages = set()
    for i, t in enumerate(texts[:40]):
        if sum(1 for lb in labels if lb in t) >= need:
            toc_pages.add(i)
    start = (max(toc_pages) + 1) if toc_pages else 0

    found, cursor = {}, start

    def scan(key, lo):
        for i in range(lo, len(texts)):
            if key in texts[i]:
                return i
        return None

    for aid, label, _ in entries:
        key = norm(label)
        if len(key) < 2:
            continue
        p = scan(key, cursor) or scan(key, start)   # 前置锚点（怎么读／附录）会打乱顺序，找不到就从头再扫
        if p is None:   # 退一步：去掉"第X章""01"这类编号再找
            core = norm(re.sub(r"^[\d.、一二三四五六七八九十]+\s*", "", label))
            if len(core) >= 3:
                p = scan(core, cursor) or scan(core, start)
        if p is not None:
            found[aid] = p
            cursor = p
    return found


def inject_toc_pages(html, found, body_start=0):
    """目录右栏：章次号保留，另起一列加页码。

    只往已有的 span.tp 后面追加 span.pp（"怎么读""附录"这两个前置锚点没有 tp，
    不补，补了会变成"怎么读2"这种粘字）。
    """
    m = re.search(r'(<nav class="toc".*?</nav>)', html, re.S)
    if not m:
        return html, 0
    nav = m.group(0)
    changed = [0]

    def repl(am):
        aid, attrs, inner = am.group(1), am.group(2), am.group(3)
        if aid not in found:
            return am.group(0)
        pg = found[aid]
        num = str(pg - body_start + 1) if pg >= body_start else ""
        if not num or 'class="pp"' in inner:
            return am.group(0)
        if TP_RE.search(inner):
            new_inner = TP_RE.sub(lambda t: t.group(1) + t.group(2) + t.group(3)
                                  + '<span class="pp">%s</span>' % num, inner, count=1)
        elif '</span>' not in inner:
            # 前置／后置的单锚点（前言、附录）：补成"标题＋引线＋页码"的同一行
            new_inner = ('<span class="tt">%s</span><span class="td"></span>'
                         '<span class="pp">%s</span>' % (inner, num))
        else:
            return am.group(0)
        changed[0] += 1
        return '<a href="#%s"%s>%s</a>' % (aid, attrs, new_inner)

    return html.replace(nav, ANCHOR_RE.sub(repl, nav), 1), changed[0]


def mark_quotes(html):
    """把"整段就是一个引子"的段落标出来（<p>“...…” 开头、段内没有行内标签）。
    纸面版靠这个把引文和作者话分开；HTML 母版不动。"""
    def repl(m):
        seg = m.group(1)
        body = seg.strip()
        if not body.startswith(("“", "「", '"', "『")) or len(body) < 12:
            return m.group(0)
        if "<" in body or ">" in body:
            return m.group(0)
        return '<p class="qin">%s</p>' % seg
    return re.sub(r"<p>([^<]{12,}?)</p>", repl, html)


def running_heads(doc, items, body_start, book_name=""):
    """页眉：单码（右页）排章名、靠右；双码（左页）排书名、靠左。
    章首页与前置页不排——章首已有大标题，再加页眉是重复。"""
    if not items:
        return
    items = sorted(items, key=lambda x: x[0])
    starts = {p for p, _ in items}
    for i, page in enumerate(doc):
        if i < body_start or i in starts:
            continue
        cur = ""
        for p, label in items:
            if p <= i:
                cur = label
            else:
                break
        recto = (i % 2 == 0)
        text = cur if (recto or not book_name) else book_name
        if not text:
            continue
        w, h = page.rect.width, page.rect.height
        left, right = 17 * 2.835, w - 17 * 2.835
        try:
            page.insert_textbox((left, 10.5 * 2.835, right, 15 * 2.835),
                                text, fontsize=7.6, fontname=TRADE_HEAD_FONT,
                                color=(0.52, 0.48, 0.42), align=(2 if recto else 0))
        except Exception:
            page.insert_text((right - len(text) * 7.6, 13 * 2.835) if recto else (left, 13 * 2.835),
                             text, fontsize=7.6, fontname=TRADE_HEAD_FONT,
                             color=(0.52, 0.48, 0.42))
        page.draw_line((left, 15.4 * 2.835), (right, 15.4 * 2.835),
                       color=(0.82, 0.78, 0.70), width=0.4)


def stamp(doc, folio_from=0, fmt="{n}"):
    """压页脚页码：封面不编号，正文首页算 1。"""
    for i, page in enumerate(doc):
        n = i - folio_from
        if n < 1:
            continue
        txt = fmt.format(n=n, total=len(doc) - folio_from)
        w, h = page.rect.width, page.rect.height
        page.insert_text((w / 2 - len(txt) * 4.6 / 2, h - 34), txt, fontsize=9,
                         color=(0.42, 0.42, 0.42), fontname="helv")


def bookmarks(doc, entries, found):
    items = [(found[aid], label, lv) for aid, label, lv in entries if aid in found]
    items.sort(key=lambda x: x[0])              # 书签按纸上顺序排，前置锚点不会插到章前面
    toc, prev = [], 0
    for pg, label, lv in items:
        lv = min(lv, 3)
        lv = 1 if not toc else min(lv, prev + 1)   # 首条必为 1，且不许跳级
        toc.append([lv, label, pg + 1])
        prev = lv
    if toc:
        doc.set_toc(toc)


def main():
    ap = argparse.ArgumentParser(description="单文件 HTML → 印刷用 PDF（页码 + 目录页码 + 书签）")
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--paper", default="A5", choices=list(PAPERS))
    ap.add_argument("--chrome", default="")
    ap.add_argument("--no-folio", action="store_true", help="不压页码")
    ap.add_argument("--folio-from", type=int, default=0, help="正文第一页算第几页，默认封面之后从 1 起")
    ap.add_argument("--folio-format", default="{n}", help="页码格式，可用 {n} {total}")
    ap.add_argument("--no-toc-pages", action="store_true", help="不往目录里回填页码")
    ap.add_argument("--no-bookmarks", action="store_true", help="不写 PDF 书签")
    ap.add_argument("--design", default="plain", choices=["plain", "trade"],
                    help="plain=原有纸面；trade=书版（章首大号编号、发丝线、页眉章名、收紧字号差）")
    ap.add_argument("--book-name", default="", help="双码页眉排的书名，默认取 HTML 的 <title>")
    a = ap.parse_args()

    chrome = find_chrome(a.chrome)
    if not chrome:
        sys.exit("找不到 Chrome/Edge，用 --chrome 指定路径")

    html = open(a.source, encoding="utf-8").read()
    w, h = PAPERS[a.paper]
    html = build_html(html, PRINT_CSS % {"w": w, "h": h})
    if a.design == "trade":
        html = mark_quotes(html)
        html = build_html(html, PRINT_TRADE % {"w": w, "h": h})
    entries = toc_entries(html)

    tmpdir = tempfile.mkdtemp(prefix="topdf_")
    try:
        out1 = render(chrome, html, tmpdir, "1")
        if not out1:
            sys.exit("打印没落盘：Chrome 版本或参数不对，试 --chrome 指定路径，并确认带 --user-data-dir")

        try:
            import pymupdf as fitz
        except ImportError:
            import fitz  # 老版本 PyMuPDF

        final, found, body_start = out1, {}, 0
        if entries and not a.no_toc_pages:
            doc = fitz.open(out1)
            found = locate(doc, entries)
            body_start = min(found.values()) if found else 0
            n1 = doc.page_count
            doc.close()
            html2, changed = inject_toc_pages(html, found, body_start)
            if changed:
                out2 = render(chrome, html2, tmpdir, "2")
                if out2:
                    doc2 = fitz.open(out2)
                    if doc2.page_count == n1:      # 目录没被撑出新页，回填可信
                        found2 = locate(doc2, entries)
                        body_start = min(found2.values()) if found2 else body_start
                        drift = sum(1 for k in found2 if found.get(k) != found2[k])
                        doc2.close()
                        if drift:
                            html3, _ = inject_toc_pages(html2, found2, body_start)
                            out3 = render(chrome, html3, tmpdir, "3")
                            if out3:
                                final, found = out3, found2
                        else:
                            final = out2
                    else:
                        doc2.close()
            print("目录页码：%d 条定位到页" % len(found))

        doc = fitz.open(final)
        if not a.no_bookmarks:
            bookmarks(doc, entries, found)
        if a.design == "trade":
            heads = [(found[aid], label) for aid, label, _ in entries if aid in found]
            bn = a.book_name
            if not bn:
                m = re.search(r"<title>(.*?)</title>", html, re.S)
                bn = TAG_RE.sub("", m.group(1)).strip() if m else ""
            running_heads(doc, heads, body_start, bn)
        if not a.no_folio:
            start = a.folio_from if a.folio_from else body_start
            stamp(doc, folio_from=start, fmt=a.folio_format)
        os.makedirs(os.path.dirname(os.path.abspath(a.output)) or ".", exist_ok=True)
        doc.save(a.output, garbage=3, deflate=True)
        n = doc.page_count
        doc.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print("OK  %s  %.1f MB  %s  %d 页" % (a.output, os.path.getsize(a.output) / 1048576.0, a.paper, n))


if __name__ == "__main__":
    main()