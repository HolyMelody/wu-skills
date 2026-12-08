# -*- coding: utf-8 -*-
"""preview.py —— 写完一章，立刻看到它印出来的样子。

为什么：改稿最贵的是等待。此前每次都得把全书写完再 build、再截图，一章有问题也要等全量。
这条命令只拿一章出来，配同一套 CSS 渲染并截图，十秒内能看见行长、缩进、小标题层级、
表格是否挤出栏外。写完一段就看一眼，比写完十章再回头改便宜得多。

用法：
    python preview.py <书目录> <章> [--out 图.png] [--width 1280] [--height 3200] [--html 保留的.html]

    <章>  可给 1 / 01 / 章名中的一个片段
    默认输出到 <书目录>/_preview/ch03.png，不碰正式成品。

只接 book-distill 的结构（03-chapters.md 里用 `##` 分章）；book-merge 的分章是一章一个文件，
直接给文件名即可，见 --file。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build_html.py")
CHROME = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
]


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def pick_chapter(md, want):
    """从 03-chapters.md 里切出一章：返回 (标题, 该章 md)。"""
    parts = re.split(r"(?m)^##\s+", md)
    head, body = parts[0], parts[1:]
    if not body:
        sys.exit("03-chapters.md 里没有 `##` 分章")
    hits = []
    for b in body:
        title = re.sub(r"\{#([\w-]+)\}", r"", b.split("\n", 1)[0]).strip()
        num = re.match(r"(\d+)", title)
        score = 0
        if want == title:
            score = 100
        elif num and want.isdigit():
            score = 90 if int(num.group(1)) == int(want) else 0
        elif num and want == num.group(1).zfill(2):
            score = 90
        if not score and not want.isdigit() and want in title:
            score = 50 - len(title)
        if score:
            hits.append((score, title, "## " + b))
    hits.sort(reverse=True)
    if not hits:
        sys.exit("没找到这一章：%s（现有：%s）" % (want, "、".join(b.split("\n", 1)[0].split(" ")[0] for b in body)))
    return hits[0][1], hits[0][2]


def main():
    ap = argparse.ArgumentParser(description="单章热预览：一章 → 一张图")
    ap.add_argument("directory")
    ap.add_argument("chapter")
    ap.add_argument("--out", default="")
    ap.add_argument("--html", default="")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=3200)
    ap.add_argument("--title", default="")
    a = ap.parse_args()

    d = os.path.abspath(a.directory)
    src_ch = os.path.join(d, "03-chapters.md")
    title = a.title
    if not title:
        cm = re.search(r"\|\s*文体\s*\|\s*(.*?)\s*\|", read(os.path.join(d, "00-contract.md")))
        title = "预览"

    tmp = tempfile.mkdtemp(prefix="prev_")
    work = os.path.join(tmp, "book")
    os.makedirs(work)
    for name in os.listdir(d):
        if name.endswith(".md") and os.path.isfile(os.path.join(d, name)):
            shutil.copyfile(os.path.join(d, name), os.path.join(work, name))
    if os.path.exists(src_ch):
        head_md = read(src_ch)
        t, one = pick_chapter(head_md, a.chapter)
        head = re.split(r"(?m)^##\s+", head_md)[0]
        with open(os.path.join(work, "03-chapters.md"), "w", encoding="utf-8") as f:
            f.write(head + one)
    else:
        t = "整本"

    html = a.html or os.path.join(d, "_preview", "preview.html")
    os.makedirs(os.path.dirname(html), exist_ok=True)
    r = subprocess.run([sys.executable, BUILD, work, html, "--title", title],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        sys.exit("build 失败")

    out = a.out or os.path.join(d, "_preview", "ch.png")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    chrome = next((c for c in CHROME if os.path.isfile(c)), "")
    if not chrome:
        print("没找到 Chrome，HTML 已生成：", html)
    else:
        shot = os.path.join(tmp, "shot.png")
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--user-data-dir=" + os.path.join(tmp, "prof"),
                        "--window-size=%d,%d" % (a.width, a.height),
                        "--screenshot=" + shot, "file:///" + os.path.abspath(html).replace("\\", "/")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.isfile(shot):
            shutil.copyfile(shot, out)
            print("OK  %s  ←  %s" % (out, t))
        else:
            print("截图没落盘（Chrome 版本问题），HTML 仍在：", html)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()