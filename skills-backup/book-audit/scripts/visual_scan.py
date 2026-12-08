#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""visual_scan.py — 看图审：渲染截图 + 十七节十二处扫描的机器项

用法:
    py visual_scan.py <book.html>              # 出图 + 扫描
    py visual_scan.py <book.html> --no-render  # 只扫描，不出图
    py visual_scan.py <book.html> --out DIR    # 指定输出目录（默认 <html 所在目录>/_audit）
    py visual_scan.py <book.html> --json       # 机器可读

依赖: Chrome（渲染）、Pillow（派生子图）。audit_html.py 必须同目录。

它做的事只到"能测的那部分"：数值与结构性事实。第 17 节的 3、9、10 三项仍需人眼在图上确认，
脚本给出的是"这里值得你去看一眼"的坐标，不是判决。
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

RE_C = re.compile(r"/\*.*?\*/", re.S)

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Users\%s\AppData\Local\Google\Chrome\Application\chrome.exe" % os.environ.get("USERNAME", ""),
    "/usr/bin/google-chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


# ---------- 文本与 CSS ----------

def strip_tags(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", h)
    return re.sub(r"(?s)<[^>]+>", "", h)


def parse_css(css):
    css = RE_C.sub("", css)
    rules, stack, buf, i = [], [], "", 0
    while i < len(css):
        c = css[i]
        if c == "{":
            sel = buf.strip()
            buf = ""
            if sel.startswith("@media") or sel.startswith("@supports"):
                stack.append(sel)
            else:
                j = css.find("}", i)
                if j < 0:
                    break
                rules.append(("\n".join(stack), sel, css[i + 1:j]))
                i = j
        elif c == "}":
            if stack:
                stack.pop()
            buf = ""
        else:
            buf += c
        i += 1
    return rules


def decl(block, prop):
    m = re.search(r"(?:^|[;\s])" + re.escape(prop) + r"\s*:\s*([^;]+)", block)
    return m.group(1).strip() if m else None


def px(v):
    if not v:
        return None
    m = re.search(r"(-?\d+(?:\.\d+)?)px", v)
    return float(m.group(1)) if m else None


def pick(rules, *keys, desktop_only=True):
    """返回第一条选择器命中关键字的桌面档规则声明。"""
    for media, sel, blk in rules:
        if desktop_only and "print" in media:
            continue
        if any(k in sel.lower() for k in keys):
            return sel, blk
    return None, None


def all_blocks(rules, key):
    out = []
    for media, sel, blk in rules:
        if "print" in media:
            continue
        if key in sel.lower():
            out.append(blk)
    return out


# ---------- 扫描项 ----------

def find_toc(html):
    """目录容器：含 >=5 个锚点、类名/id 带 toc|目录|catalog|menu|nav 的块，或 <nav>。"""
    best = None
    for m in re.finditer(r"(?is)<(nav|div|section|ul|ol|aside)\b([^>]*)>(.*?)</\1>", html):
        tag, attrs, inner = m.group(1), m.group(2), m.group(3)
        n = len(re.findall(r"<a\b[^>]*href\s*=\s*[\"']#", inner))
        if n < 5:
            continue
        score = n
        if re.search(r"toc|目录|catalog|catalog|menu|nav|sidebar|mulu", (tag + " " + attrs).lower()):
            score += 50
        if re.search(r"toc|目录|catalog|menu|nav|sidebar|mulu", inner[:2000].lower()):
            score += 20
        if best is None or score > best[0]:
            best = (score, attrs, inner)
    return best


def toc_report(html, h2n, h3n):
    r = {"存在": False}
    found = find_toc(html)
    if not found:
        return r
    _, attrs, inner = found
    items = re.findall(r"(?is)<a\b[^>]*href\s*=\s*[\"']#([^\"']*)[\"'][^>]*>(.*?)</a>", inner)
    texts = [re.sub(r"\s+", " ", strip_tags(t)).strip() for _, t in items]
    texts = [t for t in texts if t]
    r["存在"] = True
    r["条目数"] = len(texts)
    r["覆盖 h2"] = round(len(texts) / h2n, 2) if h2n else None
    # 单行 vs 流水：条目之间是否存在块级分隔
    between = re.sub(r"(?is)<a\b[^>]*>.*?</a>", "@@A@@", inner)
    block_sep = len(re.findall(r"(?is)<(li|div|p|tr|dt|dd)\b", between))
    r["块级分隔数"] = block_sep
    r["疑似行内连排"] = block_sep < max(1, len(texts) - 1)
    r["平均条目标题字数"] = round(sum(len(t) for t in texts) / len(texts), 1) if texts else 0
    # 页码/引导线
    r["含页码"] = bool(re.search(r"(?is)(class\s*=\s*[\"'][^\"']*(page|pg|num|pn)[^\"']*[\"']|·{2,}|\.{3,}|\d+\s*页)", inner))
    r["含前缀编号"] = any(re.match(r"^(\d{1,3}|[一二三四五六七八九十]+)\s*[、.．]\s*\S", t) for t in texts)
    r["样例"] = texts[:3]
    return r


def cover_report(html, rules):
    sel, blk = pick(rules, "cover", "hero", "titlepage", "bookcover", "masthead")
    r = {"选择器": sel}
    if blk:
        pad = decl(blk, "padding") or ""
        nums = [px(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:px|rem|em)", pad)]
        r["padding"] = pad.strip()
        r["min-height"] = decl(blk, "min-height") or decl(blk, "height")
    m = re.search(r"(?is)<(header|section|div)[^>]*(?:class\s*=\s*[\"'][^\"']*(?:cover|hero|titlepage|bookcover)[^\"']*[\"'])[^>]*>(.*?)</\1>", html)
    if m:
        t = re.sub(r"\s+", " ", strip_tags(m.group(2))).strip()
        r["文案"] = t[:120]
        r["含出版信息"] = bool(re.search(r"出版社|版次|ISBN|底本|编者|译|校订|出版", t))
        r["含副题分隔"] = bool(re.search(r"·|—|：", t))
    else:
        r["文案"] = None
        r["含出版信息"] = False
    return r


def transition_report(html):
    """封面之后紧邻的元素是不是一个过渡层（扉页/题记/版本页）。"""
    m = re.search(r"(?is)<(header|section|div)[^>]*class\s*=\s*[\"'][^\"']*(?:cover|hero|titlepage|bookcover)[^\"']*[\"'][^>]*>", html)
    if not m:
        return {"有过渡层": None, "依据": "未找到封面元素"}
    tail = html[m.end():m.end() + 1500]
    ok = bool(re.search(r"titlepage|epigraph|扉页|题记|colophon|版本页|凡例|halftitle", tail.lower()))
    return {"有过渡层": ok, "依据": re.sub(r"\s+", " ", tail[:90])}


def typography_report(rules, html):
    r = {}
    just = [b for b in all_blocks(rules, "body") + all_blocks(rules, "p") if (decl(b, "text-align") or "").lower() == "justify"]
    r["justify"] = bool(just)
    r["inter-ideograph"] = bool(re.search(r"text-justify\s*:\s*(inter-ideograph|distribute)", "\n".join(all_blocks(rules, "p") + all_blocks(rules, "body"))))
    r["text-indent"] = (decl(all_blocks(rules, "p")[0], "text-indent") if all_blocks(rules, "p") else None)
    # 段落长度
    ps = [re.sub(r"\s+", "", strip_tags(x)) for x in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", html)]
    ps = [p for p in ps if len(p) > 20]
    if ps:
        r["最长段字数"] = max(len(p) for p in ps)
        r["超 300 字段数"] = sum(1 for p in ps if len(p) > 300)
        r["段落数"] = len(ps)
    return r


def numbering_report(html):
    heads = [re.sub(r"\s+", " ", strip_tags(x)).strip() for x in re.findall(r"(?is)<h2\b[^>]*>(.*?)</h2>", html)]
    kinds = {"阿拉伯两位": 0, "中文顿号": 0, "中文空格": 0, "第X章": 0, "无编号": 0}
    for h in heads:
        h = h.strip()
        if re.match(r"^\d{2}\b", h):
            kinds["阿拉伯两位"] += 1
        elif re.match(r"^[一二三四五六七八九十]+\s*[、．.]", h):
            kinds["中文顿号"] += 1
        elif re.match(r"^[一二三四五六七八九十]+\s+\S", h):
            kinds["中文空格"] += 1
        elif re.match(r"^第[一二三四五六七八九十\d]+[章部节]", h):
            kinds["第X章"] += 1
        else:
            kinds["无编号"] += 1
    used = [k for k, v in kinds.items() if v > 0]
    return {"分布": kinds, "并存体例": used, "混用": len([k for k in used if k != "无编号"]) > 1}


def table_report(rules, html):
    n = len(re.findall(r"(?is)<table\b", html))
    pads = []
    for b in all_blocks(rules, "td") + all_blocks(rules, "th"):
        v = decl(b, "padding") or decl(b, "padding-left")
        if v:
            pads.append(v.strip())
    # 表格容器是否有独立左右内边距
    wrap = None
    for key in ("table", "figure.table", ".tbl"):
        s, b = pick(rules, key)
        if b and (decl(b, "padding") or decl(b, "margin")):
            wrap = (s, (decl(b, "padding") or ""), (decl(b, "margin") or ""))
            break
    radius = [b for b in all_blocks(rules, "td") + all_blocks(rules, "table") if "border-radius" in b]
    shadow = [b for b in all_blocks(rules, "table") if "box-shadow" in b]
    return {"表格数": n, "单元格内边距": list(dict.fromkeys(pads))[:4], "表容器": wrap,
            "圆角": bool(radius), "阴影": bool(shadow)}


def figure_report(rules, html, 版心):
    n = len(re.findall(r"(?is)<img\b", html))
    r = {"图数": n}
    _, fblk = pick(rules, "figure", "plate", "fig")
    if fblk:
        mw = decl(fblk, "max-width") or decl(fblk, "width")
        r["图容器宽"] = mw
        v = px(mw)
        if v and 版心:
            r["占版心比"] = round(v / 版心, 2)
        r["圆角"] = "border-radius" in fblk
        r["阴影"] = "box-shadow" in fblk
        r["白底"] = bool(re.search(r"background\s*:\s*#?(fff|ffffff|f[0-9a-f]{2})", fblk))
    _, cblk = pick(rules, "figcaption")
    if cblk:
        r["图注对齐"] = decl(cblk, "text-align")
        r["图注缩进"] = decl(cblk, "text-indent")
    r["图密度"] = round(n / max(1, len(re.findall(r"[\u4e00-\u9fa5]", strip_tags(html)))) * 1000, 2)
    return r


def decor_report(rules, html):
    css = "\n".join(b for _, _, b in rules)
    return {
        "svg": len(re.findall(r"(?is)<svg\b", html)),
        "circle": len(re.findall(r"(?is)<circle\b", html)),
        "渐变": len(re.findall(r"(?i)(linear|radial|conic)-gradient", css)),
        "阴影声明": len(re.findall(r"(?i)box-shadow\s*:", css)),
        "圆角声明": len(re.findall(r"(?i)border-radius\s*:", css)),
        "背景装饰图": len(re.findall(r"(?i)background-image\s*:\s*url", css)),
    }


def ending_report(html):
    t = re.sub(r"\s+", " ", strip_tags(html))
    tail = t[-600:]
    return {
        "尾部": tail[-160:],
        "有来源/底本": bool(re.search(r"底本|来源|版本|据.*版|原书", tail)),
        "有工具署名/AI 痕迹": bool(re.search(r"生成|AI|助手|整理者|本文由|编辑：", tail)),
        "有回顶": bool(re.search(r"回顶|回到顶部|↑", tail)),
    }


def citation_report(html):
    """引文回查：引号引文数 vs 可回查的出处标记数。C5。"""
    body = strip_tags(html)
    quotes = body.count("\u201c")
    marks = len(re.findall(r"第\s*\d+\s*页|pp?\.\s?\d+|\[\d{1,3}\]|〔\d+〕|（\d{4}）\s*第", body))
    return {"引文数": quotes, "出处标记数": marks,
            "回查率": round(marks / quotes, 2) if quotes else None}


def heading_density(html):
    """标题密度：每多少个字一个标题。E10 说 1200–1800 字一个停顿，< 400 就是标题碎。"""
    n = len(re.findall(r"[\u4e00-\u9fa5]", strip_tags(html)))
    k = len(re.findall(r"(?is)<h[23]\b", html))
    return {"汉字": n, "标题数": k, "字/标题": round(n / k, 0) if k else None}


def micro_diff(rules):
    """0.5px 级字号微差：排序后相邻差 < 1.5px 的对数。6.4 第 9 条。"""
    sizes = set()
    for _, _, b in rules:
        v = decl(b, "font-size") or ""
        for m in re.findall(r"(?<![\w.])(\d{1,2}(?:\.\d+)?)px", v):
            f = float(m)
            if 9 <= f <= 60:
                sizes.add(f)
        fs = decl(b, "font") or ""
        m2 = re.match(r"\s*(\d{1,2}(?:\.\d+)?)px", fs)
        if m2:
            sizes.add(float(m2.group(1)))
    s = sorted(sizes)
    pairs = [(a, b) for a, b in zip(s, s[1:]) if b - a < 1.5]
    return {"字号": s, "微差对数": len(pairs), "微差": pairs[:6]}


def decor_nofunc(html):
    """装饰是否承担功能：无 text / 无 title / 无 aria 的 svg，按纯装饰计。"""
    svgs = re.findall(r"(?is)<svg\b[^>]*>(.*?)</svg>", html)
    dead = 0
    for inner in svgs:
        if not re.search(r"(?is)<text\b|<title\b|aria-label", inner):
            dead += 1
    return {"svg": len(svgs), "纯装饰 svg": dead,
            "circle": len(re.findall(r"(?is)<circle\b", html))}


def spacing_report(rules, base_px=16.0):
    """标题与正文的留白比：标题上留白应大于下留白，章前应大于段距。"""
    def to_px(v):
        if not v:
            return None
        m = re.search(r"(-?\d+(?:\.\d+)?)(px|rem|em)?", v)
        if not m:
            return None
        n = float(m.group(1))
        u = m.group(2) or "px"
        return n * (base_px if u in ("rem", "em") else 1)

    def collect(keys, prop):
        vals = []
        for k in keys:
            for _, sel, b in rules:
                if k in sel.lower():
                    v = decl(b, prop)
                    if v:
                        f = to_px(v)
                        if f:
                            vals.append(f)
        return max(vals) if vals else None

    h2t = collect(["h2"], "margin-top") or collect(["h2"], "margin")
    h2b = collect(["h2"], "margin-bottom")
    pm = collect(["p"], "margin-bottom")
    r = {"h2上": h2t, "h2下": h2b, "段距": pm}
    if h2t and pm and abs(h2t - pm) > 0.5:
        r["章前/段距"] = round(h2t / pm, 1)
    return r


def toc_contrast(rules, html=""):
    """目录容器/卡片底色与纸色亮度差（>3% 即在纸上浮起一张卡）。"""
    def lum(h):
        h = h.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        R, G, B = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

        def f(c):
            return c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
        return .2126 * f(R) + .7152 * f(G) + .0722 * f(B)

    def bg(keys):
        for k in keys:
            for _, sel, b in rules:
                if k in sel.lower():
                    v = decl(b, "background") or decl(b, "background-color")
                    if v:
                        m = re.search(r"#([0-9a-fA-F]{3,6})", v)
                        if m:
                            return "#" + m.group(1)
        return None

    paper = bg(["body", ":root", "html"])
    toc = bg(["toc", "目录", "catalog", "sidebar", "nav", "menu", ".card"])
    r = {"纸色": paper, "目录色": toc}
    # 白底 + 圆角 = 卡片候选
    cards = []
    for _, sel, b in rules:
        v = (decl(b, "background") or decl(b, "background-color") or "")
        if re.search(r"#fff\b|#ffffff|white", v) and (decl(b, "border-radius") or ""):
            cards.append(sel.strip()[:44])
    r["白底圆角卡"] = cards[:4]
    if paper and toc:
        d = abs(lum(paper) - lum(toc))
        r["亮度差"] = round(d, 3)
        r["浮起"] = d > 0.03
    return r


def responsive_report(html, rules):
    """窄屏是否能活：有 max-width 媒体查询 / 容器是否写死 px 宽。"""
    has_mq = bool(re.search(r"@media[^{]*max-width", html))
    fixed = []
    for _, sel, b in rules:
        w = decl(b, "width")
        if w and px(w) and px(w) > 700 and not decl(b, "max-width"):
            fixed.append((sel.strip()[:40], w))
    return {"有窄屏媒体查询": has_mq, "写死宽度": fixed[:3],
            "疑似溢出": (not has_mq) or bool(fixed)}


def table_indent(rules):
    """表格左边界相对正文左边界的内缩：看 table 自身的 margin/padding，不看单元格内边距。"""
    def pad(keys, props=("padding-left", "padding")):
        for k in keys:
            for _, sel, b in rules:
                for p in props:
                    v = decl(b, p)
                    if v:
                        nums = [px(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:px|rem|em)", v)]
                        nums = [x for x in nums if x is not None]
                        return nums[-1] if len(nums) > 1 else (nums[0] if nums else None)
        return None
    body_pad = pad(["body", ".wrap", ".container", ".sheet", "main"])
    tbl = pad(["table"], props=("margin-left", "margin", "padding-left"))
    r = {"正文左内边距": body_pad, "表体左偏移": tbl}
    if tbl is not None and body_pad is not None:
        r["差"] = round(abs(tbl - body_pad), 1)
    return r


# ---------- 渲染 ----------

def find_chrome():
    for p in CHROME_CANDIDATES:
        if p and os.path.exists(p):
            return p
    return shutil.which("chrome") or shutil.which("google-chrome")


def render(html_path, outdir, height=7000, width=1280):
    """出一条长图 + 切片 + 缩略图 + 灰度 + 窄屏。返回 {名: 路径}。"""
    chrome = find_chrome()
    if not chrome:
        return {"错误": "未找到 Chrome，跳过渲染"}
    os.makedirs(outdir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="ba_")
    local = os.path.join(work, "book.html")
    shutil.copyfile(html_path, local)
    url = "file:///" + local.replace("\\", "/")
    tall = os.path.join(outdir, "00_full.png")
    prof = os.path.join(work, "prof")
    cmd = [chrome, "--headless=new", "--user-data-dir=" + prof, "--no-first-run",
           "--no-default-browser-check", "--disable-extensions", "--disable-gpu",
           "--hide-scrollbars", "--force-device-scale-factor=1",
           "--window-size=%d,%d" % (width, height),
           "--screenshot=" + tall, url]
    subprocess.run(cmd, capture_output=True, timeout=180)
    out = {}
    if not os.path.exists(tall):
        return {"错误": "截图未落盘（检查 Chrome 是否带 --user-data-dir）"}
    out["00_full"] = tall
    try:
        from PIL import Image
    except ImportError:
        out["提示"] = "无 Pillow，只出长图"
        return out
    im = Image.open(tall)
    W, H = im.size
    slice_h = 1800
    for i in range(min(5, max(1, H // slice_h + (1 if H % slice_h else 0)))):
        top = i * slice_h
        if top >= H:
            break
        box = (0, top, W, min(H, top + slice_h))
        p = os.path.join(outdir, "%02d_slice.png" % (i + 1))
        im.crop(box).save(p)
        out["%02d_slice" % (i + 1)] = p
    # 缩略图（200px 宽，测封面）
    th = im.crop((0, 0, W, min(H, 1800)))
    tw = 200
    th = th.resize((tw, int(th.size[1] * tw / th.size[0])), Image.LANCZOS)
    p = os.path.join(outdir, "90_thumb200.png")
    th.save(p)
    out["90_thumb200"] = p
    # 灰度（测层级是否靠颜色撑着）
    g = im.crop((0, 0, W, min(H, 1800))).convert("L")
    p = os.path.join(outdir, "91_gray.png")
    g.save(p)
    out["91_gray"] = p
    # 窄屏
    narrow = os.path.join(outdir, "92_narrow390.png")
    subprocess.run([chrome, "--headless=new", "--user-data-dir=" + prof, "--no-first-run",
                    "--disable-gpu", "--hide-scrollbars", "--window-size=390,1400",
                    "--screenshot=" + narrow, url], capture_output=True, timeout=180)
    if os.path.exists(narrow):
        out["92_narrow390"] = narrow
    return out


# ---------- 汇总 ----------

def judge(v, ok, bad, name):
    if v is None:
        return ("—", name + "：无法测量")
    return ("过" if ok(v) else "不过", "%s：%s" % (name, v))


def run(html_path, outdir=None, do_render=True):
    here = os.path.dirname(os.path.abspath(__file__))
    audit = os.path.join(here, "audit_html.py")
    base = {}
    if os.path.exists(audit):
        try:
            p = subprocess.run([sys.executable, audit, html_path, "--json"],
                               capture_output=True, text=True, timeout=300)
            base = json.loads(p.stdout)
        except Exception as e:
            base = {"错误": "audit_html 未取到：%s" % e}
    html = open(html_path, encoding="utf-8", errors="ignore").read()
    css = "\n".join(re.findall(r"(?is)<style[^>]*>(.*?)</style>", html))
    rules = parse_css(css)
    版 = base.get("版式", {}) or {}
    版心 = 版.get("版心") or 0
    h2n = len(re.findall(r"(?is)<h2\b", html))
    h3n = len(re.findall(r"(?is)<h3\b", html))

    rows = []
    toc = toc_report(html, h2n, h3n)
    行 = 版.get("行长")
    rows.append(judge(行, lambda v: 25 <= v <= 42, None, "4 栏宽（字/行）"))
    typo = typography_report(rules, html)
    rows.append(("—", "5 行整齐：justify=%s，inter-ideograph=%s → %s" % (
        typo["justify"], typo["inter-ideograph"],
        "需人眼看行尾" if typo["justify"] and not typo["inter-ideograph"] else "可信")))
    rows.append(judge(typo.get("最长段字数"), lambda v: v <= 600, None, "6 最长段字数"))
    rows.append(("不过" if toc.get("疑似行内连排") else "过" if toc.get("存在") else "—",
                 "3 目录：%s 条目 / 覆盖 h2 %.0f%% / 块级分隔 %s / 页码 %s → %s" % (
                     toc.get("条目数"), (toc.get("覆盖 h2") or 0) * 100,
                     toc.get("块级分隔数"), toc.get("含页码"),
                     "疑似行内连排：" + " ".join(toc.get("样例", [])) if toc.get("疑似行内连排") else "形态可")))
    cov = cover_report(html, rules)
    rows.append(("不过" if cov.get("选择器") and not cov.get("含出版信息") else "—",
                 "1 封面：%s / 出版信息 %s / 文案 %s" % (cov.get("选择器"), cov.get("含出版信息"), (cov.get("文案") or "")[:40])))
    tr = transition_report(html)
    rows.append(("—", "2 封面接口：%s" % ("有过渡层" if tr["有过渡层"] else "未见扉页/题记，疑似硬切")))
    num = numbering_report(html)
    rows.append(("不过" if num["混用"] else "过", "7 编号体例：%s → %s" % (num["分布"], "混用：" + "/".join(num["并存体例"]) if num["混用"] else "统一")))
    tab = table_report(rules, html)
    rows.append(("—", "8 表：%s 张 / 单元格内边距 %s / 表容器 %s / 圆角 %s" % (
        tab["表格数"], tab["单元格内边距"], tab["表容器"], tab["圆角"])))
    fig = figure_report(rules, html, 版心)
    rows.append(("不过" if fig.get("占版心比") and fig["占版心比"] < 0.9 else "—",
                 "9 图：%s 张 / 容器宽 %s / 占版心 %s / 圆角 %s / 阴影 %s" % (
                     fig.get("图数"), fig.get("图容器宽"), fig.get("占版心比"), fig.get("圆角"), fig.get("阴影"))))
    dec = decor_report(rules, html)
    rows.append(("—", "10 装饰：svg %s / circle %s / 渐变 %s / 阴影 %s / 圆角 %s" % (
        dec["svg"], dec["circle"], dec["渐变"], dec["阴影声明"], dec["圆角声明"])))
    end = ending_report(html)
    rows.append(("不过" if end["有工具署名/AI 痕迹"] else "过", "12 收尾：底本/来源 %s / 工具署名 %s / 回顶 %s" % (
        end["有来源/底本"], end["有工具署名/AI 痕迹"], end["有回顶"])))

    cit = citation_report(html)
    rows.append(("过" if (cit["回查率"] or 0) >= 0.8 else "不过" if cit["引文数"] else "—",
                 "[C5] 引文回查：引号 %s 处 / 出处标记 %s / 回查率 %s" % (
                     cit["引文数"], cit["出处标记数"], cit["回查率"])))
    den = heading_density(html)
    rows.append(("不过" if (den["字/标题"] or 9999) < 400 else "过",
                 "[E10] 标题密度：%s 字 / %s 个标题 = %s 字一节" % (
                     den["汉字"], den["标题数"], den["字/标题"])))
    md = micro_diff(rules)
    rows.append(("—" if not md["字号"] else ("不过" if md["微差对数"] else "过"),
                 "[6.4#9] 字号 %s 种，0.5px 级微差 %s 对 %s" % (
                     len(md["字号"]) or "未取到", md["微差对数"], md["微差"])))
    df = decor_nofunc(html)
    rows.append(("不过" if df["纯装饰 svg"] else "—",
                 "[E8] 装饰：svg %s 个，其中无 text/title/aria 的纯装饰 %s 个，circle %s 个" % (
                     df["svg"], df["纯装饰 svg"], df["circle"])))
    sp = spacing_report(rules, 版.get("字号") or 16)
    rows.append(("不过" if (sp.get("章前/段距") or 99) < 2 else "过" if sp.get("章前/段距") else "—",
                 "[E3] 留白：h2 上 %s / h2 下 %s / 段距 %s → 章前/段距 %s" % (
                     sp.get("h2上"), sp.get("h2下"), sp.get("段距"), sp.get("章前/段距"))))
    tc = toc_contrast(rules, html)
    rows.append(("不过" if tc.get("浮起") else "—",
                 "[5.6] 目录底色 %s vs 纸色 %s，亮度差 %s → %s" % (
                     tc.get("目录色"), tc.get("纸色"), tc.get("亮度差"),
                     "浮起一张卡" if tc.get("浮起") else "同纸或未取到")))
    rows.append(("不过" if tc.get("白底圆角卡") else "—",
                 "[E8] 白底圆角卡：%s（图版与容器都在此列，逐项看图确认是否该有）" % (
                     tc.get("白底圆角卡") or "无")))
    rs = responsive_report(html, rules)
    rows.append(("不过" if not rs["有窄屏媒体查询"] else "—",
                 "[5.7] 窄屏：媒体查询 %s / 写死宽度 %s → %s" % (
                     rs["有窄屏媒体查询"], rs["写死宽度"] or "无",
                     "有查询，是否真不溢出以 92_narrow390 图为准" if rs["有窄屏媒体查询"] else "无查询，几乎必溢出")))
    ti = table_indent(rules)
    rows.append(("不过" if (ti.get("差") or 0) > 8 else "—",
                 "[5.5] 表左边界：正文 %s / 表体偏移 %s / 差 %s（差 > 8px 即悬空）" % (
                     ti.get("正文左内边距"), ti.get("表体左偏移"), ti.get("差"))))

    result = {"文件": html_path, "机器项": base, "看图项": rows,
              "目录": toc, "封面": cov, "编号": num, "表": tab, "图": fig, "装饰": dec, "收尾": end,
              "排版": typo, "引文": cit, "标题密度": den, "字号微差": md,
              "装饰功能": df, "留白": sp, "目录底色": tc, "响应式": rs, "表内缩": ti}
    if do_render:
        od = outdir or os.path.join(os.path.dirname(os.path.abspath(html_path)), "_audit")
        result["截图"] = render(html_path, od)
    return result


def main():
    args = [a for a in sys.argv[1:]]
    if not args or args[0].startswith("-"):
        print(__doc__)
        return
    path = args[0]
    outdir = None
    if "--out" in args:
        outdir = args[args.index("--out") + 1]
    r = run(path, outdir, do_render="--no-render" not in args)
    if "--json" in args:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return
    print("=" * 66)
    print("看图审 ·", os.path.basename(path))
    print("=" * 66)
    for k, v in r.get("机器项", {}).get("版式", {}).items():
        pass
    版 = r.get("机器项", {}).get("版式", {}) or {}
    print("版心 %s / 容器 %s / 字号 %s / 行距 %s / 字号种类 %s" % (
        版.get("版心"), 版.get("容器"), 版.get("字号"), 版.get("行距"), 版.get("字号种类")))
    print("-" * 66)
    for mark, text in r["看图项"]:
        print("[%s] %s" % (mark, text))
    print("-" * 66)
    if isinstance(r.get("截图"), dict):
        for k, v in r["截图"].items():
            print("  图 %-14s %s" % (k, v))
    print("-" * 66)
    for d in (r.get("机器项", {}).get("缺陷") or []):
        print("  %s %s：%s（%s）" % (d.get("严重度"), d.get("代码"), d.get("问题"), d.get("位置")))
    print("=" * 66)
    print("机器项测不出 3/9/10 的形态与功能，必须打开图逐张确认；未看图不得出 E 域判决。")


if __name__ == "__main__":
    main()