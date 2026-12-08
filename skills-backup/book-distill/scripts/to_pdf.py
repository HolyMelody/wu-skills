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
    """取 nav.toc 里的 [(锚点id, 显示文本, 层级)]，按文档顺序。"""
    m = re.search(r'<nav class="toc".*?</nav>', html, re.S)
    if not m:
        return []
    body = m.group(0)
    out = []
    for am in ANCHOR_RE.finditer(body):
        label = WS_RE.sub(" ", TAG_RE.sub(" ", am.group(3))).strip()
        if not label:
            continue
        label = re.sub(r"\s*\d+%\s*$", "", label).strip()   # 目录里的百分比不是标题
        lv = 1 if 'class="lv1"' in body[max(0, am.start() - 120):am.start()] else 2
        out.append((am.group(1), label, lv))
    return out


def locate(doc, entries):
    """章级条目 → 页码（0 基）。先认出目录区，再从目录之后顺序往后找。"""
    texts = [norm(p.get_text("text")) for p in doc]
    # 只用章级标签认目录：正文页里也有节标题，混进来会把目录区认长
    labels = [norm(l) for _, l, lv in entries if lv == 1 and len(norm(l)) >= 3]
    hits = [sum(1 for lb in labels if lb and lb in t) for t in texts[:min(30, len(texts))]]
    toc_pages, i = set(), 0
    while i < len(hits) and hits[i] < 3:
        i += 1
    while i < len(hits) and hits[i] >= 3:
        toc_pages.add(i)
        i += 1
    start = (max(toc_pages) + 1) if toc_pages else 0

    found, cursor = {}, start
    for aid, label, _ in entries:
        key = norm(label)
        if len(key) < 2:
            continue
        p = None
        for i in range(cursor, len(texts)):
            if key in texts[i]:
                p = i
                break
        if p is None:   # 退一步：去掉"第X章""01"这类编号再找
            core = norm(re.sub(r"^[\d.、一二三四五六七八九十]+\s*", "", label))
            if len(core) >= 3:
                for i in range(cursor, len(texts)):
                    if core in texts[i]:
                        p = i
                        break
        if p is not None:
            found[aid] = p
            cursor = p
    return found


def inject_toc_pages(html, found):
    """把 span.tp 里的百分比换成页码。只动 nav.toc 内部。"""
    m = re.search(r'(<nav class="toc".*?</nav>)', html, re.S)
    if not m:
        return html, 0
    nav = m.group(0)
    changed = [0]

    def repl(am):
        aid, attrs, inner = am.group(1), am.group(2), am.group(3)
        if aid not in found:
            return am.group(0)
        # 封面不编号，所以纸上页码就是 0 基页序
        num = str(max(found[aid], 1))
        if TP_RE.search(inner):
            new_inner = TP_RE.sub(lambda t: t.group(1) + num + t.group(3), inner, count=1)
        else:
            new_inner = inner + '<span class="tp">%s</span>' % num
        changed[0] += 1
        return '<a href="#%s"%s>%s</a>' % (aid, attrs, new_inner)

    return html.replace(nav, ANCHOR_RE.sub(repl, nav), 1), changed[0]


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
    toc = [[min(lv, 3), label, found[aid] + 1] for aid, label, lv in entries if aid in found]
    # 书签层级必须从 1 起：母版若把整本目录放在缩进容器里，条目层级会整体偏移，压到 1。
    if toc:
        shift = toc[0][0] - 1
        if shift:
            toc = [[max(1, min(lv - shift, 3)), label, page] for lv, label, page in toc]
        try:
            doc.set_toc(toc)
        except ValueError as e:
            print(f"  书签跳过：{e}")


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
    a = ap.parse_args()

    chrome = find_chrome(a.chrome)
    if not chrome:
        sys.exit("找不到 Chrome/Edge，用 --chrome 指定路径")

    html = open(a.source, encoding="utf-8").read()
    w, h = PAPERS[a.paper]
    html = build_html(html, PRINT_CSS % {"w": w, "h": h})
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

        final, found = out1, {}
        if entries and not a.no_toc_pages:
            doc = fitz.open(out1)
            found = locate(doc, entries)
            n1 = doc.page_count
            doc.close()
            html2, changed = inject_toc_pages(html, found)
            if changed:
                out2 = render(chrome, html2, tmpdir, "2")
                if out2:
                    doc2 = fitz.open(out2)
                    if doc2.page_count == n1:      # 目录没被撑出新页，回填可信
                        found2 = locate(doc2, entries)
                        drift = sum(1 for k in found2 if found.get(k) != found2[k])
                        doc2.close()
                        if drift:
                            html3, _ = inject_toc_pages(html2, found2)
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
        if not a.no_folio:
            stamp(doc, folio_from=a.folio_from, fmt=a.folio_format)
        os.makedirs(os.path.dirname(os.path.abspath(a.output)) or ".", exist_ok=True)
        doc.save(a.output, garbage=3, deflate=True)
        n = doc.page_count
        doc.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    print("OK  %s  %.1f MB  %s  %d 页" % (a.output, os.path.getsize(a.output) / 1048576.0, a.paper, n))


if __name__ == "__main__":
    main()