#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""library.py — 本地 OCR 资产库：跑过的书，下次别再跑

为什么要有它：
  本地引擎不学习，跑第 300 本和跑第 1 本一样慢。真正会越用越省事的是
  **记录**：这本书做过没有、哪一版、用什么参数、质量如何、分歧率多少。
  没有这本账，「这本我好像做过」只能靠回忆，回忆失败就重烤一小时机器。

库放在 skill 外面（默认 D:/Wu/ocr-library），skill 只带 schema 和脚本：
  · skill 要保持小而稳定，备份才轻、diff 才看得懂
  · 内容库会一直长，混进 skill 里备份体积会失控

目录：
  catalog.jsonl     一书一行
  sources/*.json    按扫描源/出版社聚合的版式档案（dpi、psm、分栏、页码偏移…）
  glossary/*.txt    专名/术语表，复核时当提示词用（不做自动替换）

用法：
    python library.py init
    python library.py check 书.pdf                 # 第零步：先查有没有
    python library.py record 书.pdf --md 书.md --level ok --minutes 47
    python library.py stats
    python library.py source set --name "某社2020" --dpi 200 --psm 6 --columns 1 --page-offset 11
    python library.py source list
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys

import pymupdf

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
DEFAULT_DIR = "D:/Wu/ocr-library"
ISBN_RE = re.compile(r"(97[89][\d\-\s]{10,17}|\b\d{9}[\dXx]\b)")


def data_dir(cfg=None, override=None):
    if override:
        return override
    if cfg:
        d = (cfg.get("library") or {}).get("dir")
        if d:
            return d
    try:
        with open(os.path.join(SKILL_ROOT, "config", "default.json"), encoding="utf-8") as f:
            return (json.load(f).get("library") or {}).get("dir", DEFAULT_DIR)
    except Exception:
        return DEFAULT_DIR


def catalog_path(d):
    return os.path.join(d, "catalog.jsonl")


def init(d):
    for sub in ("sources", "glossary"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    p = catalog_path(d)
    if not os.path.exists(p):
        open(p, "a", encoding="utf-8").close()
    readme = os.path.join(d, "README.md")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write(
                "# OCR 资产库\n\n"
                "`catalog.jsonl` 一书一行；`sources/` 是按扫描源聚合的版式档案；"
                "`glossary/` 是专名表。\n\n"
                "规则：\n\n"
                "1. 只有 `ok`（必要时 `fix`）的产物进「可复用」档；`bad` / `incomplete`"
                " 只登记、不推荐，避免下次命中残稿。\n"
                "2. 同一 hash 重复 record 只更新字段，不新增行。\n"
                "3. 这份库不随 skill 备份走，单独按需备份（体积会很大）。\n"
                "4. 第零步先 `library.py check`，命中就直接用，不要再 OCR。\n")
    return d


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def norm_title(s):
    return re.sub(r"[\s\u3000《》〈〉:：\-—–_.,，。()（）\[\]]", "", (s or "")).lower()


def _isbn(text):
    for m in ISBN_RE.finditer(text or ""):
        digits = re.sub(r"[^\dXx]", "", m.group(0))
        if len(digits) == 13 and digits.startswith(("978", "979")):
            return digits
        if len(digits) == 10:
            return digits.upper()
    return None


def probe_pdf(pdf):
    """页数、元数据标题、ISBN（前 8 页文字层里找）。都拿不到就留 None。"""
    info = {"pages": None, "title": None, "author": None, "isbn": None,
            "has_text_layer": None}
    try:
        doc = pymupdf.open(pdf)
        info["pages"] = len(doc)
        meta = doc.metadata or {}
        info["title"] = (meta.get("title") or "").strip() or None
        info["author"] = (meta.get("author") or "").strip() or None
        text = ""
        for i in range(min(8, len(doc))):
            text += doc[i].get_text() or ""
        # 判「有没有可用的文字层」看实打实的字符数，不看汉字占比：
        # 英文书 0 个汉字但文字层完全可用，用汉字数判会全判成 false。
        info["has_text_layer"] = len(re.sub(r"\s", "", text)) >= 200
        info["isbn"] = _isbn(text)
        doc.close()
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
    return info


def load(d):
    out = []
    p = catalog_path(d)
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def save_all(d, rows):
    tmp = catalog_path(d) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, catalog_path(d))


def cjk_count(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return len(re.findall(r"[\u4e00-\u9fff]", f.read()))
    except Exception:
        return None


def record(pdf, md=None, level=None, method=None, divergence=None,
           minutes=None, source=None, cfg=None, d=None):
    """登记一本书。同 hash 只更新，不重复占行。"""
    d = init(data_dir(cfg, d))
    info = probe_pdf(pdf)
    sha = sha256_file(pdf) if os.path.exists(pdf) else None
    rows = load(d)
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    row = next((r for r in rows if sha and r.get("sha256") == sha), None)
    fresh = row is None
    if fresh:
        row = {"sha256": sha, "created": now}
        rows.append(row)

    row.update({
        "file": os.path.basename(pdf),
        "size": os.path.getsize(pdf) if os.path.exists(pdf) else None,
        "pages": info["pages"],
        "title": info["title"] or row.get("title"),
        "author": info["author"] or row.get("author"),
        "isbn": info["isbn"] or row.get("isbn"),
        "has_text_layer": info["has_text_layer"],
        "updated": now,
    })
    for k, v in (("level", level), ("method", method), ("source", source),
                 ("divergence", divergence), ("minutes", minutes)):
        if v is not None:
            row[k] = v
    if md:
        row["output"] = os.path.abspath(md)
        row["cjk_chars"] = cjk_count(md)
        if level is None:
            row["level"] = "ok" if (row.get("cjk_chars") or 0) > 1000 else "incomplete"
    save_all(d, rows)
    return row, fresh


def lookup(pdf=None, isbn=None, title=None, d=None):
    d = data_dir(None, d)
    rows = load(d)
    hits, why = [], ""
    if pdf:
        if not os.path.exists(pdf):
            return [], "文件不存在"
        sha = sha256_file(pdf)
        hits = [r for r in rows if r.get("sha256") == sha]
        why = "同一文件（hash 命中）"
        if not hits:
            nt = norm_title(os.path.splitext(os.path.basename(pdf))[0])
            same_title = [r for r in rows
                          if norm_title(r.get("title") or r.get("file") or "") == nt]
            if same_title:
                hits, why = same_title, "同名但 hash 不同（可能是另一版/另一份扫描）"
    elif isbn:
        hits = [r for r in rows if r.get("isbn") == isbn]
        why = "ISBN 命中"
    elif title:
        nt = norm_title(title)
        hits = [r for r in rows if nt and nt in norm_title(r.get("title") or "")]
        why = "书名包含命中"
    return hits, why


def fmt(r):
    lv = r.get("level") or "?"
    bits = [f"{lv}", r.get("created") or "", f"{r.get('pages') or '?'} 页"]
    if r.get("divergence") is not None:
        bits.append(f"分歧 {r['divergence']}%")
    if r.get("minutes"):
        bits.append(f"耗时 {r['minutes']} 分")
    out = r.get("output") or "（无产物）"
    return f"  · {r.get('title') or r.get('file')}　{'，'.join(b for b in bits if b)}\n    {out}"


def cli():
    ap = argparse.ArgumentParser(description="OCR 资产库")
    ap.add_argument("--dir", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init")
    sub.add_parser("stats")

    c = sub.add_parser("check", help="第零步：库里有没有这本书")
    c.add_argument("pdf", nargs="?", default=None)
    c.add_argument("--isbn", default=None)
    c.add_argument("--title", default=None)

    r = sub.add_parser("record")
    r.add_argument("pdf")
    r.add_argument("--md", default=None)
    r.add_argument("--level", default=None, choices=["ok", "fix", "bad", "incomplete"])
    r.add_argument("--method", default=None)
    r.add_argument("--source", default=None, help="扫描源/出版社批次，可对到 sources/ 档案")
    r.add_argument("--divergence", type=float, default=None)
    r.add_argument("--minutes", type=float, default=None)

    s = sub.add_parser("source")
    s.add_argument("action", choices=["list", "set", "show"])
    s.add_argument("--name", default=None)
    s.add_argument("--dpi", type=int, default=None)
    s.add_argument("--psm", type=int, default=None)
    s.add_argument("--columns", type=int, default=None)
    s.add_argument("--vertical", action="store_true", default=None)
    s.add_argument("--page-offset", type=int, default=None,
                   help="原书页码 = PDF 页码 − offset")

    a = ap.parse_args()
    d = init(data_dir(None, a.dir))

    if a.cmd == "init":
        print(f"库就绪：{d}")
        return 0

    if a.cmd == "check":
        hits, why = lookup(a.pdf, a.isbn, a.title, d)
        if not hits:
            print("库里没有。需要 OCR（或去外面找电子版）。")
            return 1
        ok = [h for h in hits if h.get("level") in ("ok", "fix") and h.get("output")
              and os.path.exists(h["output"])]
        print(f"{why}：命中 {len(hits)} 条")
        for h in hits[:6]:
            print(fmt(h))
        if ok:
            m = sum(h.get("minutes") or 0 for h in ok)
            print(f"  → 可直接用，预计省下 {m:.0f} 分钟 OCR（含一次烤机）")
            return 0
        print("  → 命中的都不是可复用产物（残稿/不合格），仍建议重跑")
        return 1

    if a.cmd == "record":
        row, fresh = record(a.pdf, a.md, a.level, a.method, a.divergence,
                            a.minutes, a.source, d=d)
        title = row.get("title") or row.get("file")
        print(("新增" if fresh else "更新") + f"：{title}"
              f"（{row.get('level') or '?'}，{row.get('pages')} 页）")
        print(f"    {row.get('output') or '（无产物）'}")
        return 0

    if a.cmd == "stats":
        rows = load(d)
        by = {}
        for r in rows:
            by[r.get("level") or "?"] = by.get(r.get("level") or "?", 0) + 1
        mins = sum(r.get("minutes") or 0 for r in rows)
        print(f"库 {d}\n  条目 {len(rows)}，累计 OCR {mins:.0f} 分钟")
        for k in ("ok", "fix", "bad", "incomplete", "?"):
            if by.get(k):
                print(f"  {k}: {by[k]}")
        return 0

    if a.cmd == "source":
        sdir = os.path.join(d, "sources")
        if a.action == "list":
            for fn in sorted(os.listdir(sdir)):
                print("  " + fn[:-5] if fn.endswith(".json") else "  " + fn)
            return 0
        if not a.name:
            print("需要 --name")
            return 2
        p = os.path.join(sdir, a.name.replace("/", "_") + ".json")
        if a.action == "show":
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    print(json.dumps(json.load(f), ensure_ascii=False, indent=2))
            else:
                print("没有这份档案")
            return 0
        prof = {}
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                prof = json.load(f)
        for k, v in (("dpi", a.dpi), ("psm", a.psm), ("columns", a.columns),
                     ("vertical", a.vertical), ("page_offset", a.page_offset)):
            if v is not None:
                prof[k] = v
        prof["name"] = a.name
        prof["updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(prof, f, ensure_ascii=False, indent=2)
        print(f"已写 {p}")
        print(json.dumps(prof, ensure_ascii=False))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(cli())