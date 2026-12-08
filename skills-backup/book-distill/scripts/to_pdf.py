# -*- coding: utf-8 -*-
"""to_pdf.py —— 把单文件 HTML 母版打成可送印/可阅读的 PDF。

为什么要有它：EPUB 解决"在手机上看"，PDF 解决"打印、送审、发给人不怕跑版"。
两件事都不该每次现想，所以各给一条命令。

用法：
    python to_pdf.py <母版.html> <输出.pdf> [--paper A5|A4|16开] [--chrome 路径]

做法：注入一段只对打印生效的 CSS，再叫本机 Chrome 无头打印。
注入的六条是这套母版落在纸上的关键：
  1. @page 定开本与天头地脚（A5：18mm × 16mm，接近中文书的舒适区）；
  2. 每章另起一页（h2/chapter 前强制分页），否则章会从页中间开始，像文档不像书；
  3. 封面单独一页，扉页单独一页，目录单独一页——书的三件套在纸上要各占一页；
  4. 正文按 pt 给字号（10.5pt ≈ 五号），屏幕上 17px 直接印会偏大；
  5. 链接不上色、不带下划线（纸上的蓝字是文档味）；
  6. 图不超出页宽。
坑：Chrome 若不带 --user-data-dir，会"成功退出但不落盘"。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

PAPERS = {"A5": ("148mm", "210mm"), "A4": ("210mm", "297mm"), "16开": ("185mm", "260mm")}

PRINT_CSS = """
@page { size: %(w)s %(h)s; margin: 18mm 16mm 20mm 16mm; }
html, body { background: #fff !important; }
.wrap, .cover-in { max-width: none !important; padding: 0 !important; }
body { font-size: 10.5pt !important; line-height: 1.75 !important; }
p { orphans: 2; widows: 2; }
h1, h2, h3 { page-break-after: avoid; }
article.chapter, section.sec, section.titlepage { page-break-before: always; }
header.cover, section.titlepage, nav.toc { page-break-after: always; }
nav.toc a { color: inherit !important; text-decoration: none !important; }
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


def main():
    ap = argparse.ArgumentParser(description="单文件 HTML → 印刷用 PDF")
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--paper", default="A5", choices=list(PAPERS))
    ap.add_argument("--chrome", default="")
    a = ap.parse_args()

    chrome = a.chrome
    if not chrome:
        for c in CANDIDATES:
            if os.path.isfile(c):
                chrome = c
                break
    if not chrome or not os.path.isfile(chrome):
        sys.exit("找不到 Chrome/Edge，用 --chrome 指定路径")

    html = open(a.source, encoding="utf-8").read()
    w, h = PAPERS[a.paper]
    css = PRINT_CSS % {"w": w, "h": h}
    if "</head>" in html:
        html = html.replace("</head>", "<style media=\"print\">%s</style>\n</head>" % css, 1)
    else:
        html = "<style media=\"print\">%s</style>\n" % css + html

    # Chrome 对含非 ASCII / & 的路径不友好，先落到纯 ASCII 临时目录
    tmpdir = tempfile.mkdtemp(prefix="topdf_")
    src = os.path.join(tmpdir, "in.html")
    with open(src, "w", encoding="utf-8") as f:
        f.write(html)
    out = os.path.join(tmpdir, "out.pdf")
    profile = os.path.join(tmpdir, "profile")

    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           "--user-data-dir=" + profile, "--print-to-pdf-no-header",
           "--print-to-pdf=" + out, "file:///" + src.replace("\\", "/")]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)

    if not os.path.isfile(out):
        shutil.rmtree(tmpdir, ignore_errors=True)
        sys.exit("打印没落盘：Chrome 版本或参数不对，试 --chrome 指定路径，并确认带 --user-data-dir")

    os.makedirs(os.path.dirname(os.path.abspath(a.output)) or ".", exist_ok=True)
    shutil.copyfile(out, a.output)
    shutil.rmtree(tmpdir, ignore_errors=True)
    print("OK  %s  %.1f MB  %s" % (a.output, os.path.getsize(a.output) / 1048576.0, a.paper))


if __name__ == "__main__":
    main()