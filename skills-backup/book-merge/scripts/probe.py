# -*- coding: utf-8 -*-
"""Probe: python probe.py <book> <keyword> [--n 400] [--max 3]"""
import sys, re, os

W = os.path.join(os.environ.get("BOOK_MERGE_ROOT") or os.getcwd(), ".work")


def norm(t):
    return re.sub(r"[ \t\u3000]+", "", t)


def main():
    book, kw = sys.argv[1], sys.argv[2]
    n = 400
    mx = 3
    args = sys.argv[3:]
    for i, a in enumerate(args):
        if a == "--n":
            n = int(args[i + 1])
        if a == "--max":
            mx = int(args[i + 1])
    p = os.path.join(W, book, "full_text.txt")
    t = open(p, encoding="utf-8").read()
    idx = 0
    hits = 0
    while hits < mx:
        j = t.find(kw, idx)
        if j < 0:
            break
        s = max(0, j - n // 2)
        print("--- %s @%d" % (book, j))
        print(t[s:j + n // 2].replace("\n", " / "))
        idx = j + len(kw)
        hits += 1
    if hits == 0:
        print("NO HIT:", book, kw)


main()