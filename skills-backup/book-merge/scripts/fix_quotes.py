# -*- coding: utf-8 -*-
"""
两件事，顺序执行：
  1 把含汉字的半角直引号对转成中文弯引号（“…”）；
  2 只把"带出处的引用块"里没包引号的原文包上“”。

三种算"带出处"：
  a 块的最后一行本身是 ——《书名》（出处写在块内）
  b 块后的第一个非空行是 ——《书名》
  c 某一行结尾带 ——《书名》（只包出处之前的部分）
自造例句的 > 块一律不动：那是作者自己的话，包上引号会让校验器
当成引文去查源，反而报"查无出处"。

用法：python fix_quotes.py <稿件目录>
"""
import glob
import io
import os
import re
import sys

STRAIGHT = re.compile(r'"([^"\n]{1,300})"')
CJK = re.compile(r"[\u4e00-\u9fa5]")
BQ = re.compile(r"^(\s*>+\s*)(.*)$")
CITE_LINE = re.compile(r"^\s*[—\-－]{1,2}\s*.*《.+》")
CITE_TAIL = re.compile(r"^(.+?)\s*[—\-－]{1,2}\s*《[^》]+》\s*$")


def conv(text):
    def f(m):
        s = m.group(1)
        return "“" + s + "”" if CJK.search(s) else m.group(0)
    return STRAIGHT.sub(f, text)


def hz(s):
    return len(CJK.findall(re.sub(r"<[^>]+>", "", s)))


def wrap_one(mark, body):
    body = body.strip()
    if body and hz(body) >= 8 and "“" not in body and "”" not in body:
        return f"{mark}“{body}”"
    return None


def wrap_cited(text):
    lines = text.split("\n")
    out = list(lines)
    n = len(lines)
    i = 0
    while i < n:
        if not BQ.match(lines[i]):
            i += 1
            continue
        j = i
        while j + 1 < n and BQ.match(lines[j + 1]):
            j += 1
        k = j + 1
        while k < n and not lines[k].strip():
            k += 1

        body_lines = list(range(i, j + 1))
        cited = False
        # a 出处写在块内最后一行
        if CITE_LINE.match(BQ.match(lines[j]).group(2)):
            cited = True
            body_lines = list(range(i, j))
        # b 出处写在块后
        elif k < n and CITE_LINE.match(lines[k]):
            cited = True
        # c 出处跟在某行行尾
        tails = []
        for t in range(i, j + 1):
            mm = CITE_TAIL.match(BQ.match(lines[t]).group(2).strip())
            if mm and hz(mm.group(1)) >= 8:
                tails.append((t, mm.group(1)))

        if cited:
            if len(body_lines) >= 2:
                seg = [BQ.match(out[t]).group(2).strip() for t in body_lines]
                if all("“" not in s and "”" not in s for s in seg) and hz("".join(seg)) >= 8:
                    first, last = body_lines[0], body_lines[-1]
                    m1, m2 = BQ.match(out[first]), BQ.match(out[last])
                    out[first] = f"{m1.group(1)}“{m1.group(2).strip()}"
                    out[last] = f"{m2.group(1)}{m2.group(2).strip()}”"
            else:
                for t in body_lines:
                    mm = BQ.match(out[t])
                    w = wrap_one(mm.group(1), mm.group(2))
                    if w:
                        out[t] = w
        for t, body in tails:
            mm = BQ.match(out[t])
            w = wrap_one(mm.group(1), body)
            if w:
                out[t] = w
        i = j + 1
    return "\n".join(out)


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "."
    files = sorted(glob.glob(os.path.join(d, "*.md")))
    if not files:
        sys.exit(f"没有 md：{d}")
    n = 0
    for p in files:
        t = io.open(p, encoding="utf-8").read()
        t2 = wrap_cited(conv(t))
        if t2 != t:
            io.open(p, "w", encoding="utf-8").write(t2)
            n += 1
            print("fixed", os.path.basename(p))
    print("done", n)


main()