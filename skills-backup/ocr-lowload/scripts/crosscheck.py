#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""crosscheck.py — 双引擎交叉验证：只审分歧，不重跑全书

为什么不是「再跑一遍换引擎」：
  `--engine rapidocr` 重跑一页，是拿第二个结果**替换**第一个，然后再用
  「字数 − 错误页×500」去猜谁更好。代价是整页的算力，信息却只剩一个总数。
  而两种引擎的错法是不重叠的：Tesseract 容易漏行、丢标点，RapidOCR 容易
  把分栏读串、把生僻字形补成常用字。**两份结果一比，错的地方自己跳出来**，
  而且能定位到句子。

所以这里做的是：
  1. 同一页渲一次图，两引擎各识别一次（串行，不并发，闸门照旧）
  2. 按句切分后逐句 diff，分成三类：
       替换    —— 两边都有，但内容不同（多半至少一边错）
       只在 A  —— Tesseract 有、RapidOCR 没有（漏段 / 幻觉）
       只在 B  —— 反之
  3. 算「分歧率」= 不一致句数 / 较长一侧句数，作为这本书的可信度指标
  4. 只把分歧大的页列出来，交给人或多模态模型裁决；渲染原页 300dpi

代价：一页约等于「Tesseract + RapidOCR 各跑一次」，比单引擎贵，但比
「整本重跑」便宜一个数量级。适合抽查，不适合全书。

用法：
    python crosscheck.py 书.pdf --pages 12-14,88
    python crosscheck.py 书.pdf --pages 12-14 --json --out 书.crosscheck.json
"""
import argparse
import difflib
import json
import os
import re
import sys
import time

import pymupdf

import ocr_lowload as base

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SENT_SPLIT = re.compile(r"(?<=[。！？；!?;])")
SENT_SPLIT_LATIN = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])")
MIN_SENT = 4          # 太短的句子不参与（页码、单字行）


def _sentences(text):
    """按句切分。diff 粒度到句，比到行稳：换行位置两引擎本来就不一致。"""
    out = []
    for para in base.clean_page(text or ""):
        chunks = []
        for s in SENT_SPLIT.split(para):
            chunks += SENT_SPLIT_LATIN.split(s) if re.search(r"[A-Za-z]", s) else [s]
        for s in chunks:
            s = re.sub(r"\s+", "", s).strip()
            if len(s) >= MIN_SENT:
                out.append(s)
    return out


def diff_page(a_text, b_text):
    """a=Tesseract, b=RapidOCR。返回分歧明细。"""
    a, b = _sentences(a_text), _sentences(b_text)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    replaced, only_a, only_b = [], [], []
    same = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            same += max(i2 - i1, j2 - j1)
        elif tag == "replace":
            for k in range(max(i2 - i1, j2 - j1)):
                sa = a[i1 + k] if i1 + k < i2 else ""
                sb = b[j1 + k] if j1 + k < j2 else ""
                ratio = difflib.SequenceMatcher(None, sa, sb).ratio() if sa and sb else 0
                replaced.append({"a": sa[:80], "b": sb[:80], "sim": round(ratio, 2)})
        elif tag == "delete":
            only_a += a[i1:i2]
        elif tag == "insert":
            only_b += b[j1:j2]

    changed = len(replaced) + len(only_a) + len(only_b)
    total = max(len(a), len(b), 1)
    return {
        "sent_a": len(a), "sent_b": len(b),
        "same": same, "changed": changed,
        "divergence": round(changed / total * 100, 1),
        "replaced": replaced[:8], "only_a": only_a[:6], "only_b": only_b[:6],
        "only_a_chars": sum(len(s) for s in only_a),
        "only_b_chars": sum(len(s) for s in only_b),
    }


def suspect(d):
    """哪些页值得花一次 300dpi 渲染去裁决。"""
    if d["divergence"] >= 10:
        return True
    if d["only_b_chars"] >= 40 or d["only_a_chars"] >= 40:
        return True
    return False


def scan(pdf, pages, cfg, out_path=None, verbose=True):
    """逐页串行跑两引擎并比对。闸门全程开着，热了就停。"""
    base.apply_affinity(cfg["profile"]["affinity_cpus"])
    base.lower_priority()
    cpus = base.apply_affinity(cfg["profile"]["affinity_cpus"])[:1]

    doc = pymupdf.open(pdf)
    n = len(doc)
    pages = [p for p in pages if 0 <= p < n]

    paused = base.mp.Event()
    factor = base.mp.Value("d", 1.0)
    gov = base.Governor(cfg, paused, factor)
    gov.start()

    rows, t0 = [], time.time()
    try:
        for pno in pages:
            if gov.abort_evt.is_set():
                break
            while paused.is_set() and not gov.abort_evt.is_set():
                time.sleep(0.5)
            png = None
            try:
                png, dpi = base.render_page(doc, pno, cfg)
                a = base.ocr_tesseract(png, cfg, cpus)
                b = base.ocr_rapidocr(png, cfg, cpus)
                d = diff_page(a, b)
                d.update({"page": pno + 1, "dpi": dpi, "suspect": suspect(d)})
            except Exception as e:
                d = {"page": pno + 1, "error": f"{type(e).__name__}: {e}",
                     "divergence": None, "suspect": True}
            finally:
                if png and os.path.exists(png):
                    os.unlink(png)
            rows.append(d)
            if verbose:
                if d.get("error"):
                    print(f"  p{d['page']} 交叉验证失败：{d['error']}")
                else:
                    flag = "⚠" if d["suspect"] else " "
                    print(f"  {flag} p{d['page']:>4} 分歧 {d['divergence']:>5}%  "
                          f"仅Tess {d['only_a_chars']:>4}字 / 仅Rapid {d['only_b_chars']:>4}字")
            time.sleep(1.0)          # 串行留一点间隔，别把两引擎的热叠在一起
    finally:
        gov.stop()
        doc.close()

    ok = [r for r in rows if r.get("divergence") is not None]
    avg = round(sum(r["divergence"] for r in ok) / len(ok), 1) if ok else None
    res = {
        "pdf": os.path.basename(pdf), "pages_checked": len(rows),
        "divergence_avg": avg,
        "suspect_pages": [r["page"] for r in rows if r.get("suspect")],
        "aborted": gov.abort_reason or None,
        "temp_peak": round(gov.temp_peak, 1) if gov.temp_ok else None,
        "seconds": round(time.time() - t0, 1),
        "rows": rows,
    }
    if verbose:
        print(f"交叉验证 {len(rows)} 页：平均分歧 {avg}%，"
              f"{len(res['suspect_pages'])} 页值得复核，耗时 {res['seconds']:.0f}s")
        if res["suspect_pages"]:
            spec = base.compress_ranges(res["suspect_pages"])
            print(f"  建议对这 {spec} 页渲原页裁决（300dpi）：")
            print(f'    python -c "import pymupdf;d=pymupdf.open(\'{os.path.basename(pdf)}\');'
                  f'[d[p-1].get_pixmap(dpi=300).save(f\'probe/p{{p}}.png\') for p in '
                  f'[{",".join(map(str, res["suspect_pages"][:8]))}]]"')
        if res["aborted"]:
            print(f"  ⛔ 提前停止：{res['aborted']}")

    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        if verbose:
            print(f"  → {out_path}")
    return res


def main():
    ap = argparse.ArgumentParser(description="双引擎交叉验证（抽查用）")
    ap.add_argument("pdf")
    ap.add_argument("--pages", required=True, help="如 12-14,88")
    ap.add_argument("--profile", default="chill", help="默认 chill：抽查不需要高档位")
    ap.add_argument("--config", default=None)
    ap.add_argument("--out", default=None, help="结果 JSON 路径")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cfg = base.load_config(a.config)
    base.check_machine_fingerprint(cfg)
    base.resolve_paths(cfg)
    prof = dict(cfg["profiles"][a.profile])
    cfg["profile"] = prof

    doc = pymupdf.open(a.pdf)
    n = len(doc)
    doc.close()
    pages = base.parse_pages(a.pages, n)
    if len(pages) > 40:
        print(f"注意：本次 {len(pages)} 页。交叉验证是抽查手段，整本请走云端，"
              f"本机串行跑两引擎会很慢。")

    res = scan(a.pdf, pages, cfg, out_path=a.out,
               verbose=not a.json)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())