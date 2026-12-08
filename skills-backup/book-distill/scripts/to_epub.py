# -*- coding: utf-8 -*-
"""to_epub.py —— 把 build_html.py / build_book.py 出的单文件 HTML 转成 EPUB3。

为什么要它：标准第 13 节要求交付 HTML 母版 + 派生 EPUB，但此前只有判据没有脚本，
每本书都要重想一遍目录怎么来、分章怎么切、图片怎么打包，于是派生永远排在最后，
最后就没人做。钉成一条命令，派生就不再是"额外工作"。

用法：
    python to_epub.py <母版.html> <输出.epub> [--title 书名] [--author 作者] [--lang zh-CN]

切块规则（母版的块关系固定，但嵌套层级不保证一样）：
    <section class="sec"> 可能只包一层标题（如"04 分章精读"），里面再放 <article class="chapter">。
    所以按标签树切，不按正则猜：
      · 每个 <article class="chapter"> → 一个 xhtml
      · 每个不包含 chapter 的 <section class="sec"> → 一个 xhtml（读法、地图、判定、术语、附录）
      · 只包着 chapter 的 sec → 不单独成篇，它的标题在目录里当分组名，锚点落到第一个章节
图片三种来源（data: / 相对路径 / 绝对路径）统一落成 OEBPS/images/ 文件，正文改相对路径——
EPUB 里留本地绝对路径，在阅读器上就是空白框。
不嵌字体：中文一个字重十几兆，交给阅读器用系统宋体。
"""
import argparse
import base64
import hashlib
import html
import os
import re
import shutil
import sys
import uuid
import zipfile

TAG_RE = re.compile(r"<(/?)(article|section)\b([^>]*)>", re.S)
ATTR_CLS = re.compile(r'class="([^"]*)"')
ATTR_ID = re.compile(r'id="([^"]*)"')


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


class Node(object):
    def __init__(self, tag, cls, nid, start):
        self.tag, self.cls, self.id = tag, cls, nid
        self.start = start
        self.body = None
        self.end = None
        self.children = []


def parse_tree(src):
    roots, stack = [], []
    for m in TAG_RE.finditer(src):
        closing, tag, attrs = m.group(1), m.group(2), m.group(3)
        if closing:
            if stack and stack[-1].tag == tag:
                node = stack.pop()
                node.end = m.start()
                (stack[-1].children if stack else roots).append(node)
            continue
        cls = ATTR_CLS.search(attrs)
        nid = ATTR_ID.search(attrs)
        node = Node(tag, cls.group(1) if cls else "", nid.group(1) if nid else "", m.start())
        node.body = m.end()
        stack.append(node)
    while stack:
        node = stack.pop()
        node.end = len(src)
        (stack[-1].children if stack else roots).append(node)
    return roots


def walk(nodes):
    for n in nodes:
        yield n
        for c in walk(n.children):
            yield c


def main():
    ap = argparse.ArgumentParser(description="单文件 HTML → EPUB3")
    ap.add_argument("source")
    ap.add_argument("output")
    ap.add_argument("--title", default="")
    ap.add_argument("--author", default="")
    ap.add_argument("--lang", default="zh-CN")
    a = ap.parse_args()

    src = read(a.source)
    base_dir = os.path.dirname(os.path.abspath(a.source))
    mt = re.search(r"<title>(.*?)</title>", src, re.S)
    title = a.title or (strip_tags(mt.group(1)) if mt else "未命名")

    style = ""
    ms = re.search(r"<style>(.*?)</style>", src, re.S)
    if ms:
        style = ms.group(1)
    mc = re.search(r'<header class="cover">[\s\S]*?</header>', src)
    cover_html = mc.group(0) if mc else ""
    mn = re.search(r'<nav class="toc">[\s\S]*?</nav>', src)
    nav_items = []
    if mn:
        for href, text in re.findall(r'<a href="#([^"]+)"[^>]*>(.*?)</a>', mn.group(0)):
            t = strip_tags(text)
            if t:
                nav_items.append((href, t))

    nodes = list(walk(parse_tree(src)))
    chapters = [n for n in nodes if "chapter" in n.cls.split()]
    secs = [n for n in nodes if "sec" in n.cls.split()]
    units = list(chapters)
    for s in secs:
        if not any("chapter" in c.cls.split() for c in walk(s.children)):
            units.append(s)
    units.sort(key=lambda n: n.start)
    if not units:
        sys.exit("没找到章节块：母版不是 build_html.py / build_book.py 生成的？")

    group_of = {}
    for s in secs:
        kids = [c for c in walk(s.children) if "chapter" in c.cls.split()]
        if kids and s.id:
            group_of[s.id] = kids[0].id

    tmp = a.output + ".d"
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    for d in ("META-INF", "OEBPS/text", "OEBPS/images"):
        os.makedirs(os.path.join(tmp, d))
    imgs = []

    def collect(frag):
        def rep(m):
            tag = m.group(0)
            sm = re.search(r'src="([^"]+)"', tag)
            if not sm:
                return tag
            s = sm.group(1)
            if s.startswith("data:"):
                head, b64 = s.split(",", 1)
                ext = "jpg" if ("jpeg" in head or "jpg" in head) else "png"
                name = "img%03d.%s" % (len(imgs) + 1, ext)
                with open(os.path.join(tmp, "OEBPS/images", name), "wb") as f:
                    f.write(base64.b64decode(b64))
            else:
                raw = s[8:] if s.startswith("file:///") else s
                cand = raw if os.path.isabs(raw) else os.path.join(base_dir, raw)
                if not os.path.isfile(cand):
                    return tag
                name = "img%03d%s" % (len(imgs) + 1, os.path.splitext(cand)[1] or ".png")
                with open(os.path.join(tmp, "OEBPS/images", name), "wb") as f:
                    f.write(open(cand, "rb").read())
            imgs.append(name)
            return tag.replace(s, "../images/" + name)
        return re.sub(r"<img[^>]*>", rep, frag)

    files = []
    for i, n in enumerate(units, 1):
        frag = src[n.start:n.end]
        h2 = re.search(r"<h2[^>]*>(.*?)</h2>", frag, re.S)
        t = strip_tags(h2.group(1)) if h2 else "第 %d 节" % i
        name = "ch%03d.xhtml" % i
        files.append((name, t, n.start, n.end or len(src)))
        body = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="%s">\n<head>\n'
                '<meta charset="utf-8"/>\n<title>%s</title>\n'
                '<link rel="stylesheet" type="text/css" href="../style.css"/>\n</head>\n'
                '<body>\n%s\n</body>\n</html>\n' % (a.lang, html.escape(t), collect(frag)))
        with open(os.path.join(tmp, "OEBPS/text", name), "w", encoding="utf-8") as f:
            f.write(body)

    cover_name = ""
    if cover_html:
        cover_name = "cover.xhtml"
        with open(os.path.join(tmp, "OEBPS/text", cover_name), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                    '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="%s">\n<head>'
                    '<meta charset="utf-8"/><title>封面</title>'
                    '<link rel="stylesheet" type="text/css" href="../style.css"/></head>'
                    '<body class="epub-cover">%s</body></html>\n' % (a.lang, collect(cover_html)))

    with open(os.path.join(tmp, "OEBPS/style.css"), "w", encoding="utf-8") as f:
        f.write(style + "\n/* EPUB 流式补充：母版行长与版心固定，阅读器里放开 */\n"
                ".wrap{max-width:none!important;padding:0!important}\n"
                "body.epub-cover{padding:0;margin:0}\n")

    def innermost(pos):
        best = None
        for item in files:
            name, t, st, en = item
            if st <= pos < en and (best is None or en - st < best[3] - best[2]):
                best = item
        return best

    lis, miss = [], []
    for hid, text in nav_items:
        mm = re.search(r'id="%s"' % re.escape(group_of.get(hid, hid)), src)
        hit = innermost(mm.start()) if mm else None
        if hit:
            lis.append('<li><a href="text/%s">%s</a></li>' % (hit[0], html.escape(text)))
        else:
            miss.append(text)

    with open(os.path.join(tmp, "OEBPS/nav.xhtml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
                ' xml:lang="%s">\n<head><meta charset="utf-8"/><title>目录</title></head>\n'
                '<body><nav epub:type="toc" id="toc"><h1>目录</h1><ol>%s</ol></nav></body></html>\n'
                % (a.lang, "".join(lis)))

    uid = "urn:uuid:%s" % uuid.UUID(hashlib.md5((title + a.author).encode("utf-8")).hexdigest())
    items = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
             '<item id="css" href="style.css" media-type="text/css"/>']
    spine = []
    if cover_name:
        items.append('<item id="cover" href="text/%s" media-type="application/xhtml+xml"/>' % cover_name)
        spine.append('<itemref idref="cover"/>')
    for i, (name, t, _, _) in enumerate(files, 1):
        items.append('<item id="c%d" href="text/%s" media-type="application/xhtml+xml"/>' % (i, name))
        spine.append('<itemref idref="c%d"/>' % i)
    for i, n in enumerate(imgs, 1):
        k = "image/jpeg" if n.endswith((".jpg", ".jpeg")) else "image/png"
        items.append('<item id="i%d" href="images/%s" media-type="%s"/>' % (i, n, k))
    with open(os.path.join(tmp, "OEBPS/content.opf"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">\n'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
                '<dc:identifier id="pub-id">%s</dc:identifier>\n<dc:title>%s</dc:title>\n'
                '<dc:language>%s</dc:language>\n'
                '%s<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>\n'
                '</metadata>\n<manifest>%s</manifest>\n<spine>%s</spine>\n</package>\n'
                % (uid, html.escape(title), a.lang,
                   ('<dc:creator>%s</dc:creator>\n' % html.escape(a.author)) if a.author else "",
                   "".join(items), "".join(spine)))

    with open(os.path.join(tmp, "META-INF/container.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
                '<rootfiles><rootfile full-path="OEBPS/content.opf"'
                ' media-type="application/oebps-package+xml"/></rootfiles></container>\n')

    with zipfile.ZipFile(a.output, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
        for root, _, fs in os.walk(tmp):
            for name in fs:
                full = os.path.join(root, name)
                z.write(full, os.path.relpath(full, tmp).replace("\\", "/"), zipfile.ZIP_DEFLATED)
    shutil.rmtree(tmp)

    print("OK  %s  %.1f KB  篇章 %d  图 %d  目录 %d 条"
          % (a.output, os.path.getsize(a.output) / 1024, len(files), len(imgs), len(lis)))
    if miss:
        print("注意：目录里 %d 条锚点找不到落点：%s" % (len(miss), "、".join(miss[:5])))


if __name__ == "__main__":
    main()