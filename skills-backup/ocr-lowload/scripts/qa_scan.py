#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qa_scan.py — 成稿的讹字与残留扫描（零 CPU）

三个指标（拉丁行占比、纯拉丁行、汉字夹空格）抓的是「版面被啃坏」，
抓不到「像字不是字」：心室充盈→心室充伪、自己→自已、鲁迅→鲁讯。
后者只能拿词表去撞。

这里只做「候选行清单」，**不自动改**。理由很简单：这类错没有上下文
判不了，自动改会把对的改成错的，比不纠更糟。人（或多模态模型）看
带页码的候选行，比从头翻一遍快一个量级。

误→正 对照表在 references/形近字对照.md 的表格里，改表即改行为。

用法：
    python qa_scan.py 书.md
    python qa_scan.py 书.md --json --limit 40
    python qa_scan.py 书.md --rare        # 追加生僻字候选（低置信）
"""
import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
TABLE_MD = os.path.join(SKILL_ROOT, "references", "形近字对照.md")

PAGE_MARK_RE = re.compile(r"<!--\s*PDF 第\s*(\d+)\s*页\s*-->")
CIRCLED_RE = re.compile(r"[\u2460-\u2473]")
PAGENUM_RE = re.compile(r"^(?:[·•\-—–]\s*)?\d{1,4}(?:\s*[·•\-—–])?$|^第\s*\d+\s*页$")
RARE_CHARS = "巳曰祟戊戌丏亳乜亘"

# 兜底：references 表缺失时也能跑（只保留最高频的一批）
FALLBACK = {
    "自已": "自己", "问題": "问题", "鲁讯": "鲁迅", "钱锤书": "钱锺书",
    "內": "内", "幷": "并", "髙": "高", "囯": "国",
}


def load_pairs(path=TABLE_MD):
    """从 md 表格读 误→正。表格三列：| 误 | 正 | 备注 |"""
    pairs = dict(FALLBACK)
    if not os.path.exists(path):
        return pairs, "（表缺失，用内置高频表）"
    n = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and cells[1] \
                    and not cells[0].startswith("-") and cells[0] != "误" \
                    and "http" not in cells[0]:
                pairs[cells[0]] = cells[1]
                n += 1
    return pairs, f"（词表 {n} 条）"


def scan(md_path, pairs, rare=False, limit=60):
    hits, resid, circ = [], [], []
    page = 0
    with open(md_path, encoding="utf-8", errors="replace") as f:
        for ln, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            m = PAGE_MARK_RE.search(line)
            if m:
                page = int(m.group(1))
                continue
            if not line.strip():
                continue

            found = [(w, r) for w, r in pairs.items() if w in line]
            if found:
                hits.append({"page": page, "line": ln, "text": line.strip()[:90],
                             "found": [{"误": w, "正": r} for w, r in found]})
            if CIRCLED_RE.search(line):
                circ.append({"page": page, "line": ln, "text": line.strip()[:60]})
            if PAGENUM_RE.match(line.strip()):
                resid.append({"page": page, "line": ln, "text": line.strip()[:30]})
            if rare:
                r = [c for c in RARE_CHARS if c in line]
                if r:
                    hits.append({"page": page, "line": ln, "text": line.strip()[:90],
                                 "found": [{"误": "".join(r), "正": "见上下文（低置信）"}]})

    return {"md": os.path.basename(md_path), "pairs": len(pairs),
            "hits": hits[:limit], "hit_total": len(hits),
            "circled": circ[:limit], "circled_total": len(circ),
            "residual_pagenums": resid[:limit], "residual_total": len(resid)}


def report(res, limit=15):
    print(f"讹字扫描：{res['md']} 词表 {res['pairs']} 条")
    if not res["hit_total"]:
        print("  ✓ 词表内没有命中")
    else:
        print(f"  ⚠ 命中 {res['hit_total']} 行（下列前 {min(limit, len(res['hits']))} 行，"
              f"逐行回原书核对，不要批量替换）")
        for h in res["hits"][:limit]:
            pairs = " ".join(f"{x['误']}→{x['正']}" for x in h["found"])
            print(f"    p{h['page']:>4} L{h['line']:<6} [{pairs}]  {h['text']}")
    if res["circled_total"]:
        print(f"  ⚠ 圈码残留 {res['circled_total']} 行，例 p{res['circled'][0]['page']}"
              f"「{res['circled'][0]['text']}」")
    if res["residual_total"]:
        print(f"  ⚠ 页眉页码残留 {res['residual_total']} 行，例 p{res['residual_pagenums'][0]['page']}"
              f"「{res['residual_pagenums'][0]['text']}」")


def main():
    ap = argparse.ArgumentParser(description="讹字与残留扫描（零 CPU）")
    ap.add_argument("md")
    ap.add_argument("--table", default=TABLE_MD)
    ap.add_argument("--rare", action="store_true", help="追加生僻字候选（低置信）")
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    pairs, note = load_pairs(a.table)
    res = scan(a.md, pairs, rare=a.rare, limit=a.limit)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        report(res, limit=min(a.limit, 20))
        if note.startswith("（表缺失"):
            print("  " + note)
    return 0


if __name__ == "__main__":
    sys.exit(main())