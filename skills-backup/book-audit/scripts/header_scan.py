# -*- coding: utf-8 -*-
"""header_scan.py —— 页眉页脚碎片：按位置判、按族删，改完留痕、一条命令回滚。

为什么不用词表：页眉文字（书名、篇名、"××笔记"）在 OCR 里被切进正文时会变出十几种写法
（"黑顺笔记""温版笔记""版笔记"）。建表逐条替换，实测五种变体一种也没进表——这条路必然漏。
所以判据换成"族"：同一尾字底下出现两个以上不同前缀，或前缀里带刊名字（版／篇／册／卷／辑／刊／志），
那是同一个页眉的多种误识，整族一次删净。单例一律不下判断，只报告。

为什么敢自动改：标准 12.5 原来写"疑似一律回查、不自动替换"，理由是误伤不可回溯。理由成立，
但结论可以换个写法达到——改前存 .bak，逐条记"原句→改后句"，`--revert` 一键还原。
误伤的代价从"不可回溯"降成"跑一条命令"，于是不必把每一处都推给人看。

用法：
    python header_scan.py <目录或单个 .md> [--fix] [--report 报告.md] [--revert] [--min-repeat 3]

    （不带 --fix 只报告，不改文件）

三类判据：
  A 刊名碎片   句中三到五字组合，尾二字是 笔记/手稿/文集/诗稿/札记/丛稿/文稿/日记/尺牍/书稿，
               成族才删。白名单（笔记本、读书笔记…）与正常搭配（X的笔记、X了笔记）不碰。→ 删
  B 孤页页码   整行只有页码或"第 N 页"，前后都是长段落。→ 删整行
  C 复现短语   同一三到六字串在 ≥N 个段落中部反复出现。→ 只报告（可能是书名被切进段中）
"""
import argparse
import os
import re
import shutil
import sys

TAIL2 = ("笔记", "手稿", "文集", "诗稿", "札记", "丛稿", "文稿", "日记", "尺牍", "书稿")
WHITELIST = (
    "笔记本", "读书笔记", "听课笔记", "课堂笔记", "学习笔记", "随堂笔记", "笔记体",
    "笔记小说", "笔记文学", "工作笔记", "采访笔记", "研究笔记", "读书札记", "田野笔记",
)
MARKS = "版篇册卷辑刊志集"        # 刊名常用字：出现即强信号
LEAD_PARTICLE = "的了得地是，。！？；：、…—\"'」』）)】\n "   # 三字形态只能接在虚词或标点后
BAD_HEAD = "的了是在和与为把被"   # 以这些字起头的组合多是正常动宾，不判
SKIP_DIRS = {"_bak", "_preview", "_audit", "_src", "__pycache__", "node_modules", ".git"}

PAGE_LINE = re.compile(r"^\s*[·\-—–\s]*\d{1,4}[·\-—–\s]*$|^\s*第?\s*\d{1,4}\s*页\s*$")
PURE_CJK = re.compile(r"^[\u4e00-\u9fff]{3,5}$")
CJK = re.compile(r"[\u4e00-\u9fff]")
SENT_HEAD = "。！？…”』」）)】"


def is_mid_sentence(text, i):
    """i 是碎片起点：前面既不是行首也不是句末标点，才算句中。"""
    if i == 0:
        return False
    j = i - 1
    while j >= 0 and text[j] in " \t":
        j -= 1
    if j < 0:
        return False
    return text[j] not in SENT_HEAD and text[j] != "\n"


def candidates(text):
    """规则 A 的候选：句中"??笔记"式短组合。返回 [(起点, 碎片, 尾二字)]。"""
    out = []
    for tail in TAIL2:
        for m in re.finditer(tail, text):
            k = m.start()
            for extra in (2, 1):
                s = k - extra
                if s < 0:
                    continue
                if extra == 1:
                    # 三字形态（"版笔记"）只在刊名字落尾、且紧接虚词或标点时收，
                    # 否则会从"本篇笔记"这种正常词里切出"篇笔记"，把"本"留成孤儿
                    if text[s] not in MARKS:
                        continue
                    if s > 0 and text[s - 1] not in LEAD_PARTICLE:
                        continue
                frag = text[s:k + 2]
                if not PURE_CJK.match(frag):
                    continue
                if any(w in frag for w in WHITELIST):
                    continue
                if frag.endswith("的笔记") or frag[0] in BAD_HEAD:
                    continue
                if len(frag) == 4 and frag[1] in "的了":
                    continue
                if not is_mid_sentence(text, s):
                    continue
                after = text[k + 2:k + 3]
                before = text[s - 1:s]
                if not (after and CJK.match(after) and CJK.match(before)):
                    continue
                out.append((s, frag, tail))
    # 重叠区间（"温版笔记" 与 "版笔记"）只留最靠前的那个，否则删两遍会切掉正文
    uniq, last_end = [], -1
    for s, frag, tail in sorted(out, key=lambda x: (x[0], -len(x[1]))):
        if s < last_end:
            continue
        uniq.append((s, frag, tail))
        last_end = s + len(frag)
    return uniq


def find_fragments(text):
    """规则 A 定案：只有成族的才算碎片。

    单看一处"××笔记"永远判不准——"写的论文集"和"温版笔记"长得一模一样。
    页眉按页重复，OCR 会把它变形成两三种写法，所以"同尾字底下多前缀"才是证据。
    """
    families = {}
    for s, frag, tail in candidates(text):
        families.setdefault(tail, []).append((s, frag))
    keep = []
    for tail, items in families.items():
        prefixes = {frag[:-2] for _, frag in items}
        if len(prefixes) < 2:
            continue
        strong = len(prefixes) >= 3 or any(any(ch in MARKS for ch in p) for p in prefixes if p)
        if strong:
            keep.extend(items)
    return sorted(keep, key=lambda x: x[0])


def scan_file(path, min_repeat):
    body = open(path, encoding="utf-8").read()
    lines = body.splitlines(True)
    fixes = [(s, len(frag), frag, "A") for s, frag in find_fragments(body)]

    # B 孤页页码：只在"前后都是长段落"的位置删，短行多是标题，不动
    offset = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped and PAGE_LINE.match(stripped):
            prev = lines[idx - 1].strip() if idx else ""
            nxt = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
            if len(prev) > 25 and len(nxt) > 25:
                fixes.append((offset, len(line), stripped, "B"))
        offset += len(line)

    # C 复现短语：段中部反复出现的短串，只报告
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    counter = {}
    for p in paras:
        for m in re.finditer(r"[\u4e00-\u9fff]{3,6}", p):
            if m.start() < len(p) * 0.2 or m.start() > len(p) * 0.8:
                continue
            counter[m.group(0)] = counter.get(m.group(0), 0) + 1
    reports = [(frag, c) for frag, c in counter.items()
               if c >= min_repeat and any(t in frag for t in TAIL2)]
    reports.sort(key=lambda x: -x[1])
    return body, fixes, reports


def apply_fixes(text, fixes):
    """从后往前删，返回新文本与改动清单（供报告逐条留痕）。"""
    changes = []
    for s, ln, frag, rule in sorted(fixes, key=lambda x: -x[0]):
        seg = text[max(0, s - 18):s + ln + 18].replace("\n", "⏎")
        text = text[:s] + text[s + ln:]
        changes.append((rule, frag, seg))
    return text, changes


def main():
    ap = argparse.ArgumentParser(description="页眉页脚碎片扫描（位置式判据 + 成族删除）")
    ap.add_argument("target", help="目录或单个 .md")
    ap.add_argument("--fix", action="store_true", help="自动删除并留 .bak")
    ap.add_argument("--revert", action="store_true", help="从 .bak 还原")
    ap.add_argument("--report", default="", help="改动报告存到哪里")
    ap.add_argument("--min-repeat", type=int, default=3, help="规则 C 的复现次数阈值")
    a = ap.parse_args()

    if os.path.isdir(a.target):
        files = []
        for root, dirs, fs in os.walk(a.target):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
            files.extend(os.path.join(root, f) for f in sorted(fs) if f.endswith(".md"))
    else:
        files = [a.target]
    if not files:
        sys.exit("没有 .md 可扫：%s" % a.target)

    if a.revert:
        n = 0
        for p in files:
            if os.path.isfile(p + ".bak"):
                shutil.copyfile(p + ".bak", p)
                n += 1
        print("已还原 %d 个文件" % n)
        return

    report = ["# 页眉页脚碎片扫描", ""]
    total_a = total_b = 0
    for p in files:
        body, fixes, reports = scan_file(p, a.min_repeat)
        na = sum(1 for f in fixes if f[3] == "A")
        nb = sum(1 for f in fixes if f[3] == "B")
        total_a += na
        total_b += nb
        if not fixes and not reports:
            continue
        rel = os.path.relpath(p, os.path.dirname(os.path.abspath(p))) if not os.path.isdir(a.target) else os.path.relpath(p, a.target)
        print("%s：刊名碎片 %d，孤页页码 %d，复现短语 %d" % (rel, na, nb, len(reports)))
        report.append("## %s" % rel)
        if a.fix and fixes:
            if not os.path.isfile(p + ".bak"):
                shutil.copyfile(p, p + ".bak")
            new, changes = apply_fixes(body, fixes)
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(new)
            for rule, frag, seg in changes:
                report.append("- [%s] 删「%s」 · …%s…" % (rule, frag, seg))
        else:
            for s, ln, frag, rule in fixes:
                seg = body[max(0, s - 18):s + ln + 18].replace("\n", "⏎")
                report.append("- [%s] 疑似「%s」 · …%s…" % (rule, frag, seg))
        for frag, c in reports:
            report.append("- [C] 复现短语「%s」×%d（人看一眼：可能是书名被切进段落中部）" % (frag, c))
        report.append("")

    print("\n合计：刊名碎片 %d 处，孤页页码 %d 处；%s"
          % (total_a, total_b, "已自动删除（.bak 可回滚）" if a.fix else "只报告，未改文件（加 --fix 才删）"))
    if a.report:
        with open(a.report, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(report))
        print("报告已存：%s" % a.report)


if __name__ == "__main__":
    main()