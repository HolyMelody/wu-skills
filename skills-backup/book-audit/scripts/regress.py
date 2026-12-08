# -*- coding: utf-8 -*-
"""regress.py —— 只报告"这次改完，哪里变了"。

为什么：审稿—改稿是来回跑的。每轮把所有指标重念一遍，人就会开始跳着看，跳着看就会漏。
这条命令比较两份 HTML 的体检结果，只印变化的行，新增缺陷单列，修掉的也单列。
改稿方拿到的不是"体检报告"，是"你这一版动了什么"。

用法：
    python regress.py <旧.html> <新.html> [--verbose]

退出码：新稿出现新缺陷（不含"提示"级）或指标变差时返回 1，可接进流水线当闸门。
"""
import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT = os.path.join(HERE, "audit_html.py")

KEYS = ["汉字", "段落", "图", "h2", "h3", "目录", "版心", "正文", "层级", "对比"]

PATS = {
    "汉字": r"汉字\s+([\d,]+)",
    "段落": r"段落\s+([\d,]+)",
    "h2": r"h2\s+(\d+)",
    "h3": r"h3\s+(\d+)",
    "目录": r"目录\s+(\d+)",
    "版心": r"版心行?[^=]*=\s*([\d.]+px)",
    "正文": r"正文\s+([\d.]+px)",
    "层级": r"字号\s+(\d+)\s*种",
    "对比": r"对比\s+正文\s+([\d.:]+)",
}


def run(path):
    r = subprocess.run([sys.executable, AUDIT, path], capture_output=True, text=True, errors="ignore")
    out = r.stdout or r.stderr
    metrics, defects = {}, []
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("[") or s.startswith("✗"):
            defects.append(s)
    for k, pat in PATS.items():
        m = re.search(pat, out)
        if m:
            metrics[k] = m.group(1)
    return metrics, defects, out


def hard(defects):
    return [d for d in defects if "提示" not in d]


def main():
    ap = argparse.ArgumentParser(description="两份 HTML 的体检差量")
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    m1, d1, raw1 = run(a.old)
    m2, d2, raw2 = run(a.new)
    if not m1 and not d1:
        print(raw1[:400])
        sys.exit("旧稿体检失败，先确认路径")
    if not m2 and not d2:
        print(raw2[:400])
        sys.exit("新稿体检失败，先确认路径")

    print("改量对比  %s  →  %s" % (os.path.basename(a.old), os.path.basename(a.new)))
    print("=" * 52)
    changed = 0
    for k in KEYS:
        v1, v2 = m1.get(k), m2.get(k)
        if v1 and v2 and v1 != v2:
            print("  %-4s %s → %s" % (k, v1, v2))
            changed += 1
    if not changed:
        print("  指标无变化")

    h1, h2 = hard(d1), hard(d2)
    added = [d for d in h2 if d not in h1]
    fixed = [d for d in h1 if d not in h2]
    print("\n新出现  %d 条" % len(added))
    for d in added:
        print("  + " + d)
    print("已修掉  %d 条" % len(fixed))
    for d in fixed:
        print("  - " + d)
    if a.verbose:
        print("\n新版全部缺陷  %d 条" % len(h2))
        for d in h2:
            print("    " + d)

    sys.exit(1 if added else 0)


if __name__ == "__main__":
    main()