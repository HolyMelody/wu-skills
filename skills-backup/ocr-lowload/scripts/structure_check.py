#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""structure_check.py — 结构完整性检查（纯文本，零 OCR，秒级）

OCR 最难查的错不是「字认错了」，而是「整块没了」：

  · 整页丢失        —— 扫描件某页没进队列、或识别成空
  · 标题漏收        —— PDF 书签里有，md 里没有
  · 跨页断段没缝    —— 上一页末句断在半截，下一页另起一段
  · 圈码脚注残留    —— ①②③ 本该转成注文，还留在正文里
  · 页眉页码没删净  —— · 029 ·、第 29 页

这五类在任何「基于字形」的指标里都正常：字数够、拉丁行占比低、没有
汉字夹空格，但书已经残了。只能拿 PDF 自身的结构（书签、页序）跟 md 对账。

用法：
    python structure_check.py 书.pdf 书.md
    python structure_check.py 书.pdf 书.md --json
    python structure_check.py 书.pdf 书.md --strict   # 有问题返回 1
"""
import argparse
import json
import os
import re
import statistics
import sys

import pymupdf

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE_MARK_RE = re.compile(r"<!--\s*PDF 第\s*(\d+)\s*页\s*-->")
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
CIRCLED_RE = re.compile(r"[\u2460-\u2473]")
PLACEHOLDER_RE = re.compile(r"^\[(本页未识别|本次未处理|本次提前停止)")
SENT_END = re.compile(r"[。！？；：…”’）】》!?;:]\s*$")
PAGENUM_RE = re.compile(r"^(?:[·•\-—–]\s*)?\d{1,4}(?:\s*[·•\-—–])?$|^第\s*\d+\s*页$")
LIST_START = re.compile(r"^(\d+\s*[\.、．]|[（(]\s*\d+\s*[）)]|[①②③④⑤⑥⑦⑧⑨⑩]"
                        r"|[-•*·]|[一二三四五六七八九十]+\s*[、．])")
NORM_STRIP = re.compile(r"[\s\u3000·、，。：；！？（）()《》〈〉“”\"'\-—–]")


def _norm(s):
    """比对标题用：去掉空白和标点，避免「名作 细读」与「名作细读」判成两条。"""
    return NORM_STRIP.sub("", s or "")


def _is_body(line):
    """正文行：不是标题、不是页码标记、不是占位符。"""
    return bool(line.strip()) and not HEADING_RE.match(line) \
        and not PAGE_MARK_RE.search(line) and not PLACEHOLDER_RE.match(line)


def check(pdf, md_path, cfg=None):
    """返回结构对账结果。任何一项读不到都写进 errors，不抛异常。"""
    st = {"pdf": os.path.basename(pdf), "md": os.path.basename(md_path),
          "pages": 0, "toc_count": 0, "heading_count": 0,
          "missing_titles": [], "thin_pages": [], "zero_pages": [],
          "page_chars_median": 0, "stitch": [], "circled": {"count": 0, "samples": []},
          "footnote_refs": 0, "residual_pagenums": [],
          "markers_ok": True, "missing_markers": [], "errors": []}

    try:
        doc = pymupdf.open(pdf)
        st["pages"] = len(doc)
        toc = []
        try:
            toc = [(lv, t.strip(), pg) for lv, t, pg in doc.get_toc() if t and t.strip()]
        except Exception as e:
            st["errors"].append(f"读书签失败：{e}")
        doc.close()
    except Exception as e:
        st["errors"].append(f"打不开 PDF：{e}")
        return st

    st["toc_count"] = len(toc)

    try:
        with open(md_path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception as e:
        st["errors"].append(f"读 md 失败：{e}")
        return st

    # ── 按页切块
    blocks, order, cur = {}, [], None
    for line in lines:
        m = PAGE_MARK_RE.search(line)
        if m:
            cur = int(m.group(1))
            order.append(cur)
            blocks[cur] = []
            continue
        if cur is not None:
            blocks[cur].append(line)

    st["heading_count"] = sum(1 for l in lines if HEADING_RE.match(l))

    # ── 页码标记完整性
    expected = list(range(1, st["pages"] + 1))
    st["missing_markers"] = [p for p in expected if p not in blocks]
    st["markers_ok"] = not st["missing_markers"]

    # ── 每页汉字数
    chars = {}
    for pno, ls in blocks.items():
        chars[pno] = sum(len(re.findall(r"[\u4e00-\u9fff]", l)) for l in ls if _is_body(l))
    body = [c for c in chars.values() if c > 0]
    med = int(statistics.median(body)) if body else 0
    st["page_chars_median"] = med
    if med >= 80:
        # 「薄页」才是丢失信号；整页 0 字的另有 empty_pages 判据，这里只登记
        st["thin_pages"] = sorted(p for p, c in chars.items() if 0 < c < med * 0.3)
    st["zero_pages"] = sorted(p for p, c in chars.items() if c == 0)

    # ── 标题完整性：拿书签逐条在 md 里找
    full = _norm("".join(lines))
    for _, title, _pg in toc:
        nt = _norm(title)
        if len(nt) >= 2 and nt not in full:
            st["missing_titles"].append(title)

    # ── 跨页断段
    #
    # 注意这不是「错误」：纸质书本来就有大量段落跨页。真正的问题是装配后
    # 页界变成了段落边界，连读时被切成两段。所以这里只统计「可合并的边界」，
    # 不列为告警；需要合并时用 --stitch 出一份副本（保留页码标记）。
    for pno in order:
        if pno + 1 not in blocks:
            continue
        tail = next((l.strip() for l in reversed(blocks[pno]) if _is_body(l)), "")
        head = next((l.strip() for l in blocks[pno + 1] if _is_body(l)), "")
        if not tail or not head:
            continue
        if len(tail) < 20 or SENT_END.search(tail) or tail.endswith(("：", "——", "…")):
            continue
        if HEADING_RE.match(head) or LIST_START.match(head) or head[0].isdigit():
            continue
        if not re.match(r"[\u4e00-\u9fffA-Za-z“”『「（(]", head[0]):
            continue
        st["stitch"].append({"page": pno, "tail": tail[-16:],
                             "next_head": head[:16]})

    # ── 圈码 / 编号脚注 / 页眉页码残留
    circ = 0
    for pno in order:
        for l in blocks[pno]:
            hits = CIRCLED_RE.findall(l)
            if hits:
                circ += len(hits)
                if len(st["circled"]["samples"]) < 5:
                    st["circled"]["samples"].append({"page": pno, "line": l.strip()[:40]})
    st["circled"]["count"] = circ
    st["footnote_refs"] = sum(l.count("[^") for l in lines)
    for pno in order:
        for l in blocks[pno]:
            if PAGENUM_RE.match(l.strip()):
                st["residual_pagenums"].append({"page": pno, "line": l.strip()[:20]})
    return st


def blocking(st):
    """会改变验收结论的问题：整页丢失、标题缺条、页码标记缺口。"""
    out = []
    if st["thin_pages"]:
        out.append(f"{len(st['thin_pages'])} 页字数远低于中位数（疑似整页丢失）")
    if st["missing_titles"]:
        out.append(f"缺 {len(st['missing_titles'])} 条书签标题")
    if not st["markers_ok"]:
        out.append(f"缺 {len(st['missing_markers'])} 个页码标记")
    return out


def warnings(st):
    out = []
    if st["circled"]["count"]:
        out.append(f"{st['circled']['count']} 个圈码残留")
    if st["footnote_refs"]:
        out.append(f"{st['footnote_refs']} 个 [^n] 编号脚注")
    if st["residual_pagenums"]:
        out.append(f"{len(st['residual_pagenums'])} 行页眉页码没删净")
    return out


def stitch(md_path, st, out_path):
    """把页界断段合并成一段，页码标记保留在段中间（HTML 注释不打断段落）。

    只动「确认可合并」的边界；其余一个字不碰。
    """
    need = {x["page"] + 1 for x in st["stitch"]}
    with open(md_path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()

    out, skip_blank = [], False
    for line in lines:
        m = PAGE_MARK_RE.search(line)
        if m and int(m.group(1)) in need:
            while out and not out[-1].strip():
                out.pop()
            out.append(line)
            skip_blank = True
            continue
        if skip_blank:
            if not line.strip():
                continue
            skip_blank = False
        out.append(line)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return len(need)


def report(st, quiet=False):
    """打给人和程序都能看的一小段。"""
    if st["errors"]:
        for e in st["errors"]:
            print(f"结构检查失败：{e}")
        return
    if quiet:
        return
    print(f"结构检查：{st['pages']} 页 / 书签 {st['toc_count']} 条 / "
          f"标题 {st['heading_count']} 条 / 每页汉字中位数 {st['page_chars_median']}")
    if not st["toc_count"]:
        print("  · 无书签，标题完整性无法核对（不代表没问题）")
    if st["missing_titles"]:
        sample = "、".join(f"《{t}》" for t in st["missing_titles"][:5])
        more = "" if len(st["missing_titles"]) <= 5 else f" 等 {len(st['missing_titles'])} 条"
        print(f"  ✗ 书签里有、成稿里找不到：{sample}{more}")
    if st["thin_pages"]:
        print(f"  ✗ 疑似整页丢失 {len(st['thin_pages'])} 页："
              f"{','.join(map(str, st['thin_pages'][:12]))}")
    if not st["markers_ok"]:
        print(f"  ✗ 页码标记缺口：{','.join(map(str, st['missing_markers'][:12]))}")
    if st["stitch"]:
        pairs = "、".join(f"p{x['page']}→{x['page']+1}" for x in st["stitch"][:6])
        print(f"  · 页界断段 {len(st['stitch'])} 处（正常排版，连读可合并）：{pairs}")
    if st["circled"]["count"]:
        s = st["circled"]["samples"][0]
        print(f"  ⚠ 圈码残留 {st['circled']['count']} 个，例 p{s['page']}「{s['line']}」")
    if st["footnote_refs"]:
        print(f"  ⚠ [^n] 编号脚注 {st['footnote_refs']} 个（本书约定是行内注）")
    if st["residual_pagenums"]:
        s = st["residual_pagenums"][0]
        print(f"  ⚠ 页眉页码未删净 {len(st['residual_pagenums'])} 行，例 p{s['page']}「{s['line']}」")
    if not (st["missing_titles"] or st["thin_pages"] or st["stitch"]
            or st["circled"]["count"] or st["residual_pagenums"] or not st["markers_ok"]):
        print("  ✓ 结构对账通过")


def main():
    ap = argparse.ArgumentParser(description="结构完整性检查（零 OCR）")
    ap.add_argument("pdf")
    ap.add_argument("md")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    ap.add_argument("--strict", action="store_true", help="有阻塞项时返回 1")
    ap.add_argument("--out", default=None, help="把 JSON 写到文件")
    ap.add_argument("--stitch", action="store_true",
                    help="把可合并的页界断段合并，另存 <md>.stitched.md")
    ap.add_argument("--stitch-out", default=None)
    a = ap.parse_args()

    st = check(a.pdf, a.md)
    if a.stitch:
        outp = a.stitch_out or (os.path.splitext(a.md)[0] + ".stitched.md")
        n = stitch(a.md, st, outp)
        print(f"已合并 {n} 处页界断段 → {outp}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    if a.json:
        print(json.dumps(st, ensure_ascii=False, indent=2))
    else:
        report(st)
    return 1 if (a.strict and blocking(st)) else 0


if __name__ == "__main__":
    sys.exit(main())