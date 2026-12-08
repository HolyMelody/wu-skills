#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cite_check.py — 意见单引文溯源核对

用途
    防止"张冠李戴"：同一批书同引擎、同结构、附录同名，意见里引的原文很容易
    是从 A 书取的却写在 B 书名下。本脚本把意见单里每一段被引原文，回五本书
    （以及各书 00a-form.md 形态契约）里逐一检索，报出它到底出自哪一本。

用法
    py cite_check.py 意见单.md 书1.html 书2.html ... [--form 契约.md ...]

    默认自动在每本书所在目录下找 `*.distill*/00a-form.md` 作为契约来源。
    发现"声明书与实际出处不符"时退出码 1，可直接当提交前闸门。

判读
    OK          片段确实在声明书里
    张冠李戴     片段只在别的书里 —— 改书锚点或改片段
    契约        片段出自 00a-form.md（愿景原文引用），允许
    多书共有     片段在多本书里都有（模板句、同一底本引文），提示但不算错
    未见        五本书与契约里都搜不到 —— 可能被改写、截断，或来自外部资料

作者：审稿线工具，供 book-audit 第 9 步（成稿后自检）使用。
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys

QUOTE_PATTERNS = [
    re.compile(r"\u300c([^\u300d]{2,120})\u300d"),          # 「」
    re.compile(r"\u201c([^\u201d]{2,120})\u201d"),          # “”
    re.compile(r"`([^`]{2,160})`"),                          # `code`
]

SKIP_HINTS = (".py", ".md", ".html", "--", "http", "px", "\\", "/", "()", "{}", "=", "<", ">", "·", "…")


def norm(text: str) -> str:
    """去掉标签、markdown 强调与全部空白，便于逐字检索。"""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("*", "").replace("`", "")
    text = re.sub(r"[\s\u3000\u00a0]+", "", text)
    return text


def parts_of(frag: str) -> list[str]:
    """按省略号切段：节引只要求其中至少一段逐字命中。"""
    segs = [s for s in re.split(r"\u2026+|\.{3,}", frag) if norm(s)]
    return segs or [frag]


def book_name(path: str) -> str:
    base = os.path.basename(path)
    for cut in (".distill", ".html", ".htm"):
        base = base.split(cut)[0]
    return base


def discover_forms(book_path: str) -> list[str]:
    root = os.path.dirname(book_path)
    cands = []
    for pat in ("*.distill*/00a-form.md", "*/*.distill*/00a-form.md"):
        cands += glob.glob(os.path.join(root, pat))
    return sorted(set(cands))


def load_sources(books: list[str], forms: list[str]):
    src = {}
    for b in books:
        with open(b, encoding="utf-8", errors="ignore") as f:
            src[book_name(b)] = norm(f.read())
    fsrc = {}
    for f in forms:
        with open(f, encoding="utf-8", errors="ignore") as fh:
            fsrc[os.path.basename(os.path.dirname(f))] = norm(fh.read())
    return src, fsrc


def current_book(line: str, names: list[str]) -> str | None:
    hits = [n for n in names if n in line]
    return max(hits, key=len) if hits else None


def main() -> int:
    ap = argparse.ArgumentParser(description="意见单引文溯源核对")
    ap.add_argument("opinion", help="意见单 markdown")
    ap.add_argument("books", nargs="+", help="书稿 html（可多本）")
    ap.add_argument("--form", action="append", default=[], help="形态契约 md（可多次）")
    ap.add_argument("--head-width", type=int, default=34, help="片段列宽度")
    args = ap.parse_args()

    forms = list(args.form)
    if not forms:
        for b in args.books:
            forms += discover_forms(b)

    src, fsrc = load_sources(args.books, forms)
    names = sorted(src, key=len, reverse=True)

    rows = []
    declared = None
    with open(args.opinion, encoding="utf-8") as f:
        lines = f.read().splitlines()

    for ln, line in enumerate(lines, 1):
        if line.startswith("#"):
            got = current_book(line, names)
            if got:
                declared = got
            continue
        got = current_book(line, names)
        if got and len(line) < 40:          # 行内首次点名书名，更新锚点
            declared = got

        for pat in QUOTE_PATTERNS:
            for m in pat.finditer(line):
                frag = m.group(1).strip()
                if len(norm(frag)) < 6:
                    continue
                if any(h in frag for h in SKIP_HINTS):
                    continue
                if not re.search(r"[\u4e00-\u9fff]", frag):   # 纯拉丁（CSS 属性、路径）不核
                    continue
                segs = parts_of(frag)
                hit, fhit = [], []
                for b, t in src.items():
                    if any(norm(s) in t for s in segs):
                        hit.append(b)
                for b, t in fsrc.items():
                    if any(norm(s) in t for s in segs):
                        fhit.append(b)

                if declared and declared in hit:
                    verdict = "OK"
                elif len(hit) > 1:
                    verdict = "多书共有"
                elif len(hit) == 1:
                    verdict = "张冠李戴" if declared else "单书命中"
                elif fhit:
                    verdict = "契约"
                else:
                    verdict = "未见"
                rows.append((ln, frag, declared or "-", ",".join(hit) or ("契约" if fhit else "-"), verdict))

    w = args.head_width
    print("=" * 96)
    print("引文溯源核对 · %s" % os.path.basename(args.opinion))
    print("=" * 96)
    print("%-5s %-*s %-10s %-12s %s" % ("行", w, "片段", "声明书", "实际出处", "结论"))
    print("-" * 96)
    for ln, frag, dec, hit, verdict in rows:
        flag = "" if verdict in ("OK", "契约", "多书共有") else "  <<<"
        print("%-5d %-*s %-10s %-12s %s%s" % (ln, w, frag[:w], dec, hit[:12], verdict, flag))

    bad = [r for r in rows if r[-1] == "张冠李戴"]
    none = [r for r in rows if r[-1] == "未见"]
    print("-" * 96)
    print("片段 %d 条 · OK %d · 契约 %d · 多书共有 %d · 未见 %d · 张冠李戴 %d"
          % (len(rows), sum(1 for r in rows if r[-1] == "OK"),
             sum(1 for r in rows if r[-1] == "契约"),
             sum(1 for r in rows if r[-1] == "多书共有"),
             len(none), len(bad)))
    if bad:
        print("张冠李戴 %d 条：书锚点与片段不符，改锚点或改片段后重跑。" % len(bad))
    if none:
        print("未见 %d 条：外部资料、改写或截断，人工确认后再交。" % len(none))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())