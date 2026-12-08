# -*- coding: utf-8 -*-
"""dup_scan.py —— 找重复段：同一本书里复读，还是两本书互相抄。

为什么：校验器只查单本，抓不到"这本书的第二章和第七章说了同一件事"，更抓不到
"两本同题书里有一段几乎一样"。重复是这套流水线最容易长出来的病——同一个人写两本、
同一批底本改两遍，段落就搬过去了。人读到第二遍会以为是自己的错觉，机器不会。

用法：
    python dup_scan.py <a.html> [<b.html> ...] [--min-len 80] [--sim 0.85] [--top 20]

输出两类：
    同书重复（同一文件内两段相似）——读者会觉得作者在凑字数
    跨书重复（不同文件之间相似）——要么是共用底本的正常重合，要么是搬运，必须看一眼
"""
import argparse
import difflib
import html
import os
import re
import sys


def paras(path):
    s = open(path, encoding="utf-8", errors="ignore").read()
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    body = re.sub(r"(?is)<(nav|footer|header)[^>]*>.*?</\1>", " ", s)
    chunks = re.split(r"(?i)</p>|</li>|</h[1-6]>|</blockquote>|</td>", body)
    out = []
    for c in chunks:
        t = html.unescape(re.sub(r"<[^>]+>", "", c))
        t = re.sub(r"\s+", "", t)
        if len(t) >= 40:
            out.append(t)
    return out


def shingles(t, k=6, want=16):
    """全段均匀取样：只取开头几片，段落改了个开头就漏掉。"""
    n = len(t) - k + 1
    if n <= 0:
        return {t}
    step = max(1, n // want)
    return {t[i:i + k] for i in range(0, n, step)}


def main():
    ap = argparse.ArgumentParser(description="同书与跨书重复段扫描")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--min-len", type=int, default=60)
    ap.add_argument("--sim", type=float, default=0.85)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()

    items = []      # (文件, 序号, 文本, shingles)
    for f in a.files:
        for i, t in enumerate(paras(f), 1):
            if len(t) >= a.min_len:
                items.append((os.path.basename(f), i, t, shingles(t)))
    if not items:
        sys.exit("没抽到段落：确认给的是构建出的 HTML")

    index = {}
    for idx, (_, _, _, sh) in enumerate(items):
        for g in list(sh)[:16]:
            index.setdefault(g, []).append(idx)

    pairs, seen = [], set()
    for g, ids in index.items():
        if len(ids) < 2 or len(ids) > 60:
            continue
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                k = (ids[x], ids[y])
                if k in seen:
                    continue
                seen.add(k)
                i, j = k
                inter = len(items[i][3] & items[j][3])
                if inter < 3:
                    continue
                r = difflib.SequenceMatcher(None, items[i][2], items[j][2]).quick_ratio()
                if r < a.sim:
                    continue
                pairs.append((r, i, j))

    same = [p for p in pairs if items[p[1]][0] == items[p[2]][0]]
    cross = [p for p in pairs if items[p[1]][0] != items[p[2]][0]]
    print("段落 %d 段（≥%d 字）  同书重复 %d 对  跨书重复 %d 对"
          % (len(items), a.min_len, len(same), len(cross)))

    for tag, group in (("同书", same), ("跨书", cross)):
        if not group:
            continue
        print("\n== %s重复 ==" % tag)
        for r, i, j in sorted(group, reverse=True)[:a.top]:
            fi, ni, ti, _ = items[i]
            fj, nj, tj, _ = items[j]
            print("\n  %.0f%%  %s#%d  ⇄  %s#%d" % (r * 100, fi, ni, fj, nj))
            print("    A：%s" % ti[:70])
            print("    B：%s" % tj[:70])

    if cross:
        print("\n跨书重复先判性质：共用同一底本的重合是正常的，成段搬运不是。"
              "判完写进意见单，别只报数字。")


if __name__ == "__main__":
    main()