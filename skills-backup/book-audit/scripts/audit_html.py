#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""书稿体检：静态分析单文件 HTML 书稿，输出可判定的指标与缺陷清单。

用法:
    py audit_html.py 书.html
    py audit_html.py 书.html --json
    py audit_html.py 书.html --sample 8

只做静态可判的事。凡静态拿不到的（实际渲染宽、真实截图观感）标 NOT RUN，不猜。
判定口径见 references/standard.md 与 references/checklist.md。
"""
import argparse
import json
import os
import re
import sys

TH = {
    "line_ok": (25, 42), "line_good": (28, 38), "line_veto": 45,
    "font_ok": (16, 19), "font_good": (17, 18),
    "lh_ok": (1.6, 2.0), "lh_good": (1.7, 1.9),
    "indent_em": 2.0,
    "sizes_max": 8, "sizes_veto": 10,
    "families_max": 2,
    "ct_body": 7.0, "ct_aux": 4.5,
}

META_WORDS = ["本文将", "本节将", "本章将", "综上所述", "综上", "笔者认为", "作者认为",
              "值得注意的是", "不难发现", "众所周知", "如上所述", "下面我们", "接下来我们"]
AI_WORDS = ["在当今", "随着.{0,10}的发展", "不仅仅是.{0,12}更是", "赋能", "闭环", "底层逻辑",
            "抓手", "某种程度上", "无疑是", "具有重要意义", "发挥重要作用"]
NOTE_WORDS = ["笔记", "文集", "手稿", "诗稿", "讲稿", "日记", "札记", "文稿"]
NOTE_OK = {"工作", "读书", "学习", "研究", "考察", "调研", "管理", "野外", "阅读", "课堂",
           "会议", "实验", "教学", "听课", "地质", "田野", "采访", "备课", "本篇", "全篇",
           "通篇", "这本", "那本", "该", "本", "这些", "那些", "部分", "一些", "全部",
           "整理", "摘录", "翻阅", "厚厚的", "旧", "几本", "两本", "一本", "多本"}


def read(path):
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    raise SystemExit("无法解码文件")


def strip_code(html):
    x = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.I)
    x = re.sub(r"<style[\s\S]*?</style>", " ", x, flags=re.I)
    return re.sub(r"<!--[\s\S]*?-->", " ", x)


def plain(html):
    x = re.sub(r"<[^>]+>", "\n", strip_code(html))
    return re.sub(r"&nbsp;", " ", x)


def parse_css(html):
    """返回 [(selector, prop, value, order, media_tuple)]，正确处理 @media 嵌套。"""
    out, order = [], 0
    for block in re.findall(r"<style[^>]*>([\s\S]*?)</style>", html, flags=re.I):
        block = re.sub(r"/\*[\s\S]*?\*/", " ", block)
        i, buf, stack = 0, "", []
        while i < len(block):
            c = block[i]
            if c == "{":
                sel = buf.strip()
                buf = ""
                if sel.startswith("@"):
                    stack.append(sel)
                else:
                    j = block.find("}", i)
                    if j < 0:
                        break
                    body = block[i + 1:j]
                    order += 1
                    for decl in body.split(";"):
                        if ":" not in decl:
                            continue
                        p, v = decl.split(":", 1)
                        p, v = p.strip().lower(), v.strip()
                        if p and v:
                            out.append((sel, p, v, order, tuple(stack)))
                    i = j
            elif c == "}":
                if stack:
                    stack.pop()
                buf = ""
            else:
                buf += c
            i += 1
    return out


def base(css):
    """只取不在任何 @media 里的规则，作为桌面基准。全在媒体查询里时退回全集。"""
    b = [r for r in css if not r[4]]
    return b or css


def is_print(media):
    return any("print" in m for m in media)


def _pad_tokens(v):
    vals = []
    for t in v.replace(",", " ").split():
        if re.fullmatch(r"0(\.0+)?", t):
            vals.append(0.0)
            continue
        q = px(t)
        vals.append(q)
    return vals


def px(val, root=16.0):
    m = re.match(r"\s*(-?[\d.]+)\s*(px|rem|em|pt|%)?\s*$", val)
    if not m:
        return None
    n, u = float(m.group(1)), (m.group(2) or "px")
    if u == "px":
        return n
    if u in ("rem", "em"):
        return n * root
    if u == "pt":
        return n * 4 / 3
    return None


def layout(css):
    """返回 (容器宽, 容器选择器, 左右内边距)。只在非媒体查询规则里取。

    取"正文栏"那一条 max-width，不取最大的那一条：封面、满幅图、横幅常比版心宽，
    按最大值取会把 660px 的封面提要当成正文版心，行长跟着算错。
    """
    rules = base(css)
    cands = []
    for s, p, v, _, m in rules:
        if p != "max-width":
            continue
        x = px(v)
        if not x or not (300 <= x <= 1700):
            continue
        sel = s.strip()
        if re.search(r"cover|hero|banner|figure|img|table|nav|footer|header", sel):
            continue
        sc = 3 if re.search(r"(^|[ >])(\.wrap|\.content|\.prose|\.sheet|\.page|\.main|\.ch-body|main|article|#content)([ ,>]|$)", sel) else 1
        cands.append((sc, x, sel))
    if cands:
        top = max(c[0] for c in cands)
        w, sel = max([c for c in cands if c[0] == top], key=lambda c: c[1])[1:]
    else:
        return None, None, 0.0
    pad = _pad_of(rules, sel)
    if pad is None:
        for cand in (".sheet", ".content", ".body", ".prose", ".page", ".main", "article", "main", ".ch-body"):
            pad = _pad_of(rules, cand)
            if pad is not None:
                break
    return w, sel, (pad or 0.0)


def _pad_of(rules, sel):
    for s, p, v, _, m in rules:
        if s.strip() != sel:
            continue
        if p == "padding":
            vals = [x for x in _pad_tokens(v)]
            if not vals or None in vals:
                continue
            if len(vals) == 1:
                return vals[0]
            if len(vals) in (2, 3):
                return vals[1]
            return vals[1]
        if p in ("padding-left", "padding-inline"):
            x = px(v)
            if x is not None:
                return x
    return None


def side_px(css, html):
    if not re.search(r'class="[^"]*\bside\b', html) and not re.search(r'id="side', html):
        return 0.0, None
    for s, p, v, _, m in base(css):
        if not re.search(r"\bside\b|sidebar", s):
            continue
        if p in ("width", "flex-basis"):
            x = px(v)
            if x and x >= 120:
                return x, s.strip()
    return 0.0, None


def body_metrics(css):
    """返回 (字号, 行距, 来源选择器)。优先 body / 正文段落选择器。"""
    fs, lh, src = None, None, None
    for s, p, v, _, m in base(css):
        st = s.strip()
        hit = (st in ("body", "html")
               or st == "p"
               or re.search(r"(\.body|\.content|\.prose|\.sheet|\.wrap|main|article)\s+p$", st))
        if not hit:
            continue
        if p == "font-size":
            x = px(v)
            if x:
                fs, src = x, st
        elif p == "font":
            mm = re.search(r"(\d+(?:\.\d+)?)(px|pt|rem|em)\s*(?:/\s*([\d.]+))?", v)
            if mm:
                fs, src = px(mm.group(1) + mm.group(2)), st
                if mm.group(3):
                    lh = float(mm.group(3))
        elif p == "line-height":
            if re.fullmatch(r"[\d.]+", v):
                lh = float(v)
            else:
                q = px(v)
                if q and fs:
                    lh = round(q / fs, 2)
    if fs is None:
        fs, src = 16.0, "未声明，按 16px 计"
    return fs, lh, src


def indent(css):
    """只认正文段落选择器上的缩进，排除引用/列表/表格/图注的归零规则。

    选择器列表里只要有一部分落在"正文段落"，就算候选；但整条规则若在给
    某个子元素（图注、题记、表格、编号）归零，不算正文缩进——否则
    `.body figure.epi p{text-indent:0}` 会把正文的 2em 盖掉。
    """
    best, best_score = None, -1
    for s, p, v, _, m in base(css):
        if p != "text-indent":
            continue
        score = -1
        for part in [x.strip() for x in s.split(",")]:
            if re.search(r"blockquote|\bli\b|\btd\b|\bth\b|figcaption|figure|summary|details|caption"
                         r"|\.tw\b|\.q\b|\.num\b|\.k\b|\.it\b|\.td\b|\.tn\b", part):
                continue
            if part == "p":
                score = max(score, 3)
            elif re.search(r"(\s|>|\+|~)p$", part):
                score = max(score, 2)
            elif re.search(r"^(\.body|\.content|\.prose|\.sheet|article|main)$", part):
                score = max(score, 1)
        if score > best_score:
            best, best_score = (s.strip(), v.strip()), score
    return best


def hex_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return None
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def lum(rgb):
    def f(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 1)


def colors(html):
    m = re.search(r":root\s*\{([^}]*)\}", html)
    vars = {}
    if m:
        for d in m.group(1).split(";"):
            if ":" in d:
                k, v = d.split(":", 1)
                if k.strip().startswith("--") and v.strip().startswith("#"):
                    vars[k.strip()] = v.strip()
    pick = lambda *keys: next((vars[k] for k in vars if any(x in k for x in keys)), None)
    return {"ink": pick("--ink"), "paper": pick("--paper", "--bg"), "aux": pick("--ink2", "--muted", "--soft")}


class Doc:
    def __init__(self, html):
        body = strip_code(html)
        self.body = body
        self.h = [(int(l), re.sub(r"<[^>]+>", "", t).strip())
                  for l, t in re.findall(r"<h([1-6])\b[^>]*>([\s\S]*?)</h\1>", body, flags=re.I)]
        self.imgs = re.findall(r"<img\b[^>]*>", body, flags=re.I)
        self.ids = re.findall(r'\sid\s*=\s*"([^"]+)"', body)
        self.hrefs = re.findall(r'href\s*=\s*"#([^"]+)"', body)

    def count(self, n):
        return sum(1 for l, _ in self.h if l == n)

    def skip_levels(self):
        lv = [l for l, _ in self.h]
        return [f"h{a}→h{b}" for a, b in zip(lv, lv[1:]) if b - a > 1]

    def broken(self):
        s = set(self.ids)
        return sorted({h for h in self.hrefs if h not in s and h.strip()})

    def dup_ids(self):
        seen, dup = set(), set()
        for i in self.ids:
            (dup if i in seen else seen).add(i)
        return sorted(dup)

    def paragraphs(self):
        out = []
        for p in re.findall(r"<p\b[^>]*>([\s\S]*?)</p>", self.body, flags=re.I):
            t = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", p))
            if t:
                out.append(t)
        return out


def alt_state(tag):
    m = re.search(r'alt\s*=\s*"([^"]*)"', tag, flags=re.I)
    if not m:
        return "missing", ""
    a = m.group(1).strip()
    if not a:
        return "empty", ""
    if re.fullmatch(r"(图板|图|图片|插图|fig\.?|figure|img|image|plate)?\s*[pP]?\.?\d{1,5}[\.\-_]?\d*", a):
        return "bare", a
    return "ok", a


def note_candidates(text, topn=15):
    """页眉碎片候选：靠稀有度，不靠词表。正常搭配全文反复出现，碎片只出现一次。"""
    from collections import Counter
    c4 = Counter(text[i:i + 4] for i in range(max(0, len(text) - 3)))
    c2 = Counter(text[i:i + 2] for i in range(max(0, len(text) - 1)))
    pat = "(" + "|".join(NOTE_WORDS) + ")"
    out, seen = [], set()
    for m in re.finditer(pat, text):
        w, s = m.group(0), m.start()
        if s < 2:
            continue
        pre = text[s - 2:s]
        if any(ch in "。，、；：！？“”‘’（）《》〈〉…—\n " for ch in pre):
            continue
        if pre in NOTE_OK:
            continue
        g = pre + w
        f4, f2 = c4.get(g, 0), c2.get(pre, 0)
        if f4 > 2 or f2 >= 4 or g in seen:
            continue
        seen.add(g)
        out.append((f4, f2, g, text[max(0, s - 10):m.end() + 10]))
    out.sort(key=lambda t: (t[0], t[1]))
    return [{"串": g, "全文出现": f4, "前二字出现": f2, "上下文": ctx} for f4, f2, g, ctx in out[:topn]]


def dup_paras(ps, win=20):
    seen, dup = {}, []
    for i, p in enumerate(ps):
        if len(p) < win + 10 or re.match(r"^[（\[(【\d]", p):
            continue
        k = p[:win]
        if k in seen:
            dup.append((seen[k] + 1, i + 1, k))
        else:
            seen[k] = i
    return dup


def dir_diff(book_dir, parent_dir):
    a, b = os.path.join(book_dir, "assets"), os.path.join(parent_dir, "assets")
    if not (os.path.isdir(a) and os.path.isdir(b)):
        return None
    na = {f for _, _, fs in os.walk(a) for f in fs}
    nb = {f for _, _, fs in os.walk(b) for f in fs}
    if not na or not nb:
        return None
    return len(na), len(nb), sorted(na ^ nb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sample", type=int, default=6)
    a = ap.parse_args()

    path = os.path.abspath(a.path)
    html = read(path)
    css = parse_css(html)
    d = Doc(html)
    text = plain(html)
    ps = d.paragraphs()
    han = len(re.findall(r"[\u4e00-\u9fa5]", text))

    w, wsel, pad = layout(css)
    sw, swsel = side_px(css, html)
    content = (w - sw - 2 * pad) if w else None
    fs, lh, fsel = body_metrics(css)
    line_chars = round(content / fs, 1) if content else None
    ind = indent(css)

    col = colors(html)
    ct = {}
    for k, v in (("正文", "ink"), ("辅助", "aux")):
        if col.get(v) and col.get("paper"):
            x, y = hex_rgb(col[v]), hex_rgb(col["paper"])
            if x and y:
                ct[k] = contrast(x, y)

    scr = [r for r in css if not is_print(r[4])]
    sizes = sorted({round(px(v), 1) for _, p, v, _, m in scr if p == "font-size" and px(v)})
    fams = {v.strip() for _, p, v, _, m in scr if p == "font-family"}
    weights = sorted({v.strip() for _, p, v, _, m in scr if p == "font-weight"})

    alt = {"ok": 0, "bare": 0, "missing": 0, "empty": 0}
    alt_bad, missing_img = [], []
    here = os.path.dirname(path)
    for tag in d.imgs:
        s, v = alt_state(tag)
        alt[s] += 1
        if s in ("bare", "missing") and len(alt_bad) < a.sample:
            alt_bad.append(v or "(无 alt)")
        src = re.search(r'src\s*=\s*"([^"]+)"', tag, flags=re.I)
        if src and not re.match(r"^https?:|^data:", src.group(1)):
            if not os.path.exists(os.path.normpath(os.path.join(here, src.group(1)))):
                missing_img.append(src.group(1))

    frag = note_candidates(text, max(a.sample * 3, 12))
    dupes = dup_paras(ps)
    meta = [(x, text.count(x)) for x in META_WORDS if x in text]
    ai = [(x, len(re.findall(x, text))) for x in AI_WORDS if re.search(x, text)]

    radius = [(s, v) for s, p, v, _, m in base(css) if p == "border-radius"]
    shadow = [(s, v) for s, p, v, _, m in base(css) if p == "box-shadow"]
    CARD_SEL = r"(sheet|\.page|\.card|\.plate|figure|\.wrap|\.content|\.book|\.body)"

    def _card(x):
        s, v = x
        if not re.search(CARD_SEL, s):
            return False
        if re.search(r"code|pre\b|blockquote|chip|badge|tag\b|btn|button|summary|\.vd\b|input|\.q\b|\.a\b|\.n\b|\.d\b|\.num\b|\.meta\b|\.sub\b|\.k\b|\.kicker|\.by\b|\.stamp|\.ev\b|\.star|footer|\.toc", s):
            return False
        return True

    cardlike = [x for x in radius + shadow if _card(x)]
    plate_card = [x for x in radius + shadow if re.search(r"plate|figure", x[0])]

    dd = dir_diff(here, os.path.dirname(here))
    # 目录条目：先找 nav/带 toc 字样的容器里的锚点，再退回全书的章级锚点。
    # 只认某本书的私有类名（如 .it）会把其它书的目录一律数成 0。
    toc = 0
    tocblk = ""
    for blk in re.findall(r'<(?:nav|div|section)[^>]*class="[^"]*toc[^"]*"[^>]*>.*?</(?:nav|div|section)>',
                          html, flags=re.S | re.I):
        toc += len(re.findall(r'<a\s[^>]*href="#', blk))
        tocblk += blk
    if not toc:
        toc = len(re.findall(r'<a\s[^>]*href="#(?:ch|sec)-', html))
    ext = re.findall(r'<(?:link|script)[^>]+(?:href|src)\s*=\s*"(?!data:|https?:)([^"]+)"', html, flags=re.I)

    out = []

    def add(sev, code, msg, where=""):
        out.append({"严重度": sev, "代码": code, "问题": msg, "位置": where})

    if line_chars and line_chars > TH["line_veto"]:
        add("否决", "V5", f"行长 {line_chars} 字，超上限 {TH['line_veto']}",
            f"{wsel} {w:.0f}px − 侧栏 {sw:.0f} − 内边距 {pad:.0f}×2 = {content:.0f}px ÷ {fs:.0f}px")
    elif line_chars and not (TH["line_ok"][0] <= line_chars <= TH["line_ok"][1]):
        add("合格线", "D1", f"行长 {line_chars} 字，超出 25–42", "")
    if d.broken():
        add("否决", "V4", f"锚点断链 {len(d.broken())} 处", ", ".join("#" + x for x in d.broken()[:5]))
    if d.dup_ids():
        add("缺陷", "C6", f"重复 id {len(d.dup_ids())} 个", ", ".join(d.dup_ids()[:5]))
    if missing_img:
        add("否决", "V4", f"图片路径不可解析 {len(missing_img)} 张", ", ".join(missing_img[:3]))
    if dd and dd[2]:
        add("缺陷", "F4", f"双目录文件名差集 {len(dd[2])} 个", ", ".join(dd[2][:4]))
    # 目录右栏写什么：章次（04·2）是读者复述位置用的，百分比是构建器的位移量，没用。
    # 两处都要查：右栏百分比、把节藏进折叠。
    if tocblk:
        pcts = re.findall(r'>\s*\d{1,3}(?:\.\d)?\s*%', tocblk)
        if pcts:
            add("缺陷", "F5", f"目录右栏用百分比 {len(pcts)} 处",
                "读者复述位置要章次号（04·2），不要占全书几成")
        folds = re.findall(r"<summary[^>]*>(.*?)</summary>", tocblk, flags=re.S | re.I)
        if folds:
            hid = sum(1 for s in folds if re.search(r"展开\s*\d+\s*节", plain(s)))
            add("缺陷", "F6", f"目录折叠 {len(folds)} 处，其中写明藏了几节 {hid} 处",
                ("、".join(plain(s).strip()[:12] for s in folds[:3])))
    if ind:
        sel, val = ind
        if not re.fullmatch(r"2(\.0)?em", val):
            add("缺陷", "D3", f"首行缩进 {val}，应为 2em", sel)
    else:
        add("合格线", "D3", "正文首行缩进未声明（网页体例或漏设）", "")
    if len(sizes) > TH["sizes_veto"]:
        add("否决", "E4", f"字号 {len(sizes)} 种（> {TH['sizes_veto']}）", ", ".join(f"{s:g}" for s in sizes))
    elif len(sizes) > TH["sizes_max"]:
        add("合格线", "E4", f"字号 {len(sizes)} 种，建议 ≤ {TH['sizes_max']}", "")
    if len(fams) > TH["families_max"]:
        add("缺陷", "E4", f"字体族 {len(fams)} 组", " | ".join(sorted(fams))[:100])
    if ct.get("辅助") and ct["辅助"] < TH["ct_aux"]:
        add("缺陷", "D8", f"辅助文字对比 {ct['辅助']}:1 < 4.5", col.get("aux", ""))
    if d.skip_levels():
        add("缺陷", "D6", "标题跳级", ", ".join(d.skip_levels()[:5]))
    if alt["bare"] or alt["missing"]:
        add("缺陷", "D7", f"替代文本：纯编号 {alt['bare']}、缺失 {alt['missing']}", "；".join(alt_bad[:3]))
    if cardlike:
        add("缺陷", "E8", f"卡片化：纸面/图版带圆角或投影 {len(cardlike)} 处",
            "；".join(f"{s}{{{v[:26]}}}" for s, v in cardlike[:3]))
    if plate_card:
        add("缺陷", "E8", f"图版卡片化 {len(plate_card)} 处在 figure/plate 上", "")
    if frag:
        add("提示", "B2", f"页眉碎片候选 {len(frag)} 处（回查，非判决）",
            "；".join(f"{f['串']}×{f['全文出现']}" for f in frag[:5]))
    if dupes:
        add("缺陷", "B5", f"重复段 {len(dupes)} 处", "；".join(f"P{x}≈P{y}" for x, y, _ in dupes[:4]))
    if meta:
        add("缺陷", "V6", f"元话语 {sum(n for _, n in meta)} 处", "、".join(f"{x}×{n}" for x, n in meta[:5]))
    if ai:
        add("提示", "A12", f"AI 腔信号 {len(ai)} 类", "、".join(f"{x}×{n}" for x, n in ai[:4]))
    if ext:
        add("缺陷", "F1", f"外链资源 {len(ext)} 个（非单文件）", ", ".join(sorted(set(ext))[:4]))
    if not re.search(r"<html[^>]+lang=", html, re.I):
        add("缺陷", "F2", "缺 lang 声明", "")
    if not re.search(r'name="viewport"', html, re.I):
        add("缺陷", "F2", "缺 viewport", "")

    rep = {
        "文件": path,
        "体量": {"汉字": han, "段落": len(ps), "图": len(d.imgs),
                 "h2": d.count(2), "h3": d.count(3), "目录条目": toc},
        "版式": {"容器": w, "容器选择器": wsel, "侧栏": sw, "内边距": pad, "版心": content,
                 "字号": fs, "字号来源": fsel, "行距": lh, "行长": line_chars,
                 "缩进": ind[1] if ind else None, "字号种类": len(sizes),
                 "字体族": len(fams), "字重": weights},
        "颜色": {"ink": col.get("ink"), "paper": col.get("paper"), "aux": col.get("aux"),
                 "对比": ct},
        "alt": alt, "双目录": dd,
        "缺陷": out,
        "页眉碎片候选": frag,
    }
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return

    W = sys.stdout.write
    W(f"\n书稿体检  {os.path.basename(path)}\n" + "=" * 64 + "\n")
    W(f"汉字 {han:,}   段落 {len(ps):,}   图 {len(d.imgs)}   "
      f"h2 {d.count(2)}   h3 {d.count(3)}   目录 {toc}\n\n")
    if w:
        W(f"版心  {wsel} {w:.0f}px − 侧栏 {sw:.0f} − 内边距 {pad:.0f}×2 = {content:.0f}px\n")
    else:
        W("版心  NOT RUN（未找到 max-width 容器，行长为估算下限）\n")
    W(f"正文  {fs:.0f}px / 行距 {lh if lh else '—'} / 行长 {line_chars if line_chars else '—'} 字"
      f"    缩进 {ind[1] if ind else '未声明'}\n")
    W(f"层级  字号 {len(sizes)} 种（{' '.join(f'{s:g}' for s in sizes)}）  字体族 {len(fams)}  字重 {len(weights)}\n")
    if ct:
        W("对比  " + "  ".join(f"{k} {v}:1" for k, v in ct.items()) + "\n")
    W("\n缺陷\n")
    if not out:
        W("  无\n")
    for x in out:
        W(f"  [{x['严重度']:<3}] {x['代码']:<3} {x['问题']}\n")
        if x["位置"]:
            W(f"          {x['位置'][:150]}\n")
    W("\n")


if __name__ == "__main__":
    main()