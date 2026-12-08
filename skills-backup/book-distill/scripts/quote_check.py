# -*- coding: utf-8 -*-
"""quote_check.py —— 引文对底本：查"引了，但底本里没有这句"。

为什么：check.py 只数引文条数，查不出错引。错引是最伤的一类错——读者信你才照抄，
抄走的是别人的话或者半句话，这本书的可信度就没了。以前这活只能靠人逐条比对，
一本书三四十条，比完眼睛就花了。这条命令把它压到几十秒。

用法：
    python quote_check.py <书目录> --corpus <底本目录或文件> [--min-len 8] [--strict] [--report 报告.md]

    书本目录里的所有 .md 都会被扫；--corpus 可给目录（递归读 .txt/.md）或单文件。

判定三档（按最高连续命中占引文长度的比例）：
    ≥0.85  通过      —— 底本里能找到这段话
    0.50–0.85 部分   —— 找到了大半，多半是省略号跨度太大、或换了语序
    <0.50  未见      —— 底本里找不到：可能错引、可能是转述被当成引文、也可能底本没给全

注意：这是**找证据**，不是判罪。"未见"必须人回查一次再定稿，脚本只能说"这句话在给定底本里没有"。
"""
import argparse
import os
import re
import sys
import unicodedata

QUOTE_RE = re.compile(r"[「『]([^」』]{6,300})[」』]|“([^”]{6,300})”")
STRIP = re.compile(r"[\s\u3000，。、；：？！“”‘’「」『』（）()《》〈〉—…·,.;:?!\"'\-–]")


def norm(s):
    s = unicodedata.normalize("NFKC", s)
    return STRIP.sub("", s).lower()


def load_corpus(path):
    files = []
    if os.path.isdir(path):
        for root, _, fs in os.walk(path):
            for f in fs:
                if f.lower().endswith((".txt", ".md")):
                    files.append(os.path.join(root, f))
    elif os.path.isfile(path):
        files.append(path)
    if not files:
        sys.exit("底本目录里没有 .txt/.md：%s" % path)
    chunks, total = [], 0
    for f in files:
        try:
            t = open(f, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        n = norm(t)
        chunks.append(n)
        total += len(n)
    return "".join(chunks), files, total


def quotes_in(md):
    """返回 [(行号, 引文原文)]。"""
    out = []
    for i, line in enumerate(md.splitlines(), 1):
        for m in QUOTE_RE.finditer(line):
            q = (m.group(1) or m.group(2) or "").strip()
            if len(norm(q)) >= 6:
                out.append((i, q))
    return out


def best_hit(q, corpus, limit=400):
    """在语料里找与引文最长的连续命中，返回 (命中长度, 命中片段)。

    三个锚点各找一遍，每个命中点向前后各自扩展，取最长连续段。
    只认连续段，不做编辑距离——错引要看的是"哪一段对不上"，不是"像不像"。
    """
    n = len(q)
    if n < 6:
        return 0, ""
    best, best_frag = 0, ""
    starts = {0, n // 3, max(0, n - 12)}
    step = max(5, n // 6)
    for p in range(0, max(1, n - 8), step):
        starts.add(p)
    for p in sorted(starts):
        anchor = q[p:p + 10]
        if len(anchor) < 6:
            continue
        start, tries = 0, 0
        while tries < limit:
            k = corpus.find(anchor, start)
            if k < 0:
                break
            tries += 1
            fwd = 0
            while p + fwd < n and k + fwd < len(corpus) and corpus[k + fwd] == q[p + fwd]:
                fwd += 1
            bwd = 0
            while p - bwd - 1 >= 0 and k - bwd - 1 >= 0 and corpus[k - bwd - 1] == q[p - bwd - 1]:
                bwd += 1
            run = fwd + bwd
            if run > best:
                best = run
                best_frag = q[p - bwd:p + fwd]
            start = k + 1
    return best, best_frag


def main():
    ap = argparse.ArgumentParser(description="引文对底本")
    ap.add_argument("directory", help="书目录（扫其中的 .md）")
    ap.add_argument("--corpus", required=True, help="底本目录或单文件")
    ap.add_argument("--min-len", type=int, default=8, help="引文最短字数，默认 8")
    ap.add_argument("--strict", action="store_true", help="出现「未见」时退出码 1")
    ap.add_argument("--report", default="", help="另存一份 markdown 报告")
    ap.add_argument("--keep-labels", action="store_true",
                    help="把引号里的标签、小标题也当引文核（默认跳过）")
    a = ap.parse_args()

    corpus, files, total = load_corpus(a.corpus)
    print("底本 %d 个文件 / 正规化后 %d 字" % (len(files), total))

    rows, ok, part, miss, skipped = [], 0, 0, 0, 0
    for root, _, fs in os.walk(a.directory):
        for f in sorted(fs):
            if not f.endswith(".md"):
                continue
            p = os.path.join(root, f)
            if os.path.basename(p).startswith("00a-form"):
                continue
            md = open(p, encoding="utf-8").read()
            for line, q in quotes_in(md):
                nq = norm(q)
                if len(nq) < a.min_len:
                    continue
                # 引号里不都是引文：带／的档位串、没有句读的短标签，默认跳过
                if not a.keep_labels:
                    labelish = ("／" in q or "/" in q) or (
                        len(nq) <= 12 and not re.search(r"[，。：；、]", q))
                    if labelish:
                        skipped += 1
                        continue
                run, frag = best_hit(nq, corpus)
                ratio = run / float(len(nq))
                if ratio >= 0.85:
                    ok += 1
                    tag = "通过"
                elif ratio >= 0.5:
                    part += 1
                    tag = "部分"
                else:
                    miss += 1
                    tag = "未见"
                rows.append((tag, os.path.relpath(p, a.directory), line, q, frag, ratio))

    rows.sort(key=lambda r: ("未见", "部分", "通过").index(r[0]))
    print("\n引文 %d 条：通过 %d / 部分 %d / 未见 %d（通过率 %.0f%%）"
          % (len(rows), ok, part, miss, 100.0 * ok / max(1, len(rows))))
    if skipped:
        print("另跳过 %d 条引号内容（像标签或小标题，不是引文；要核加 --keep-labels）" % skipped)

    for tag, f, line, q, frag, ratio in rows:
        if tag == "通过":
            continue
        print("\n[%s %.0f%%] %s:%d" % (tag, ratio * 100, f, line))
        print("   引文：%s" % q[:80])
        if frag:
            print("   命中最长片段：%s" % frag[:80])
        else:
            print("   命中最长片段：（无）")

    if a.report:
        with open(a.report, "w", encoding="utf-8", newline="\n") as f:
            f.write("# 引文对底本\n\n共 %d 条：通过 %d / 部分 %d / 未见 %d。\n\n" % (len(rows), ok, part, miss))
            f.write("| 判定 | 位置 | 比例 | 引文 | 命中最长片段 |\n|---|---|---|---|---|\n")
            for tag, fp, line, q, frag, ratio in rows:
                f.write("| %s | %s:%d | %.0f%% | %s | %s |\n"
                        % (tag, fp, line, ratio * 100, q.replace("|", "／")[:60], frag.replace("|", "／")[:40]))
        print("\n报告已存：%s" % a.report)

    if miss:
        print("\n「未见」是要人回查的：可能错引，可能转述被当成引文，也可能底本没给全。")
    sys.exit(1 if (a.strict and miss) else 0)


if __name__ == "__main__":
    main()