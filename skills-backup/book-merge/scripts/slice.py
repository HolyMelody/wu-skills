# -*- coding: utf-8 -*-
"""Slice: python slice.py <book> <start_kw> <chars> [offset]"""
import sys, os

W = os.path.join(os.environ.get("BOOK_MERGE_ROOT") or os.getcwd(), ".work")
book, kw = sys.argv[1], sys.argv[2]
n = int(sys.argv[3])
off = int(sys.argv[4]) if len(sys.argv) > 4 else 0
t = open(os.path.join(W, book, "full_text.txt"), encoding="utf-8").read()
j = t.find(kw)
if j < 0:
    print("NO HIT", kw)
    sys.exit(0)
print(t[j + off: j + off + n])