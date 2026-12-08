# -*- coding: utf-8 -*-
"""Extract plain text from epub/pdf into .work/<slug>/full_text.txt plus per-part files."""
import os, re, sys, zipfile, html, json, hashlib

ROOT = os.environ.get("BOOK_MERGE_ROOT") or os.getcwd()
SRC = os.path.join(ROOT, "底本")
WORK = os.path.join(ROOT, ".work")

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"[ \t\u3000]+")


def clean_html(raw):
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|blockquote)>", "\n", raw)
    raw = TAG.sub("", raw)
    raw = html.unescape(raw)
    lines = [WS.sub(" ", l).strip() for l in raw.splitlines()]
    out = [l for l in lines if l]
    return "\n".join(out)


def epub_text(path, outdir):
    parts = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        opf = [n for n in names if n.lower().endswith(".opf")]
        order = []
        if opf:
            meta = z.read(opf[0]).decode("utf-8", "ignore")
            base = os.path.dirname(opf[0])
            idmap = dict(re.findall(r'<item\s+id="([^"]+)"[^>]*href="([^"]+)"', meta))
            for idref in re.findall(r'<itemref\s+idref="([^"]+)"', meta):
                href = idmap.get(idref)
                if href:
                    order.append(os.path.normpath(os.path.join(base, href)).replace("\\", "/"))
        if not order:
            order = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
        for n in order:
            if n not in names:
                continue
            txt = clean_html(z.read(n).decode("utf-8", "ignore"))
            if txt:
                parts.append((n, txt))
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "full_text.txt"), "w", encoding="utf-8") as f:
        for n, t in parts:
            f.write("\n\n<<<PART %s>>>\n\n" % n)
            f.write(t)
    return parts


def pdf_text(path, outdir):
    from pypdf import PdfReader
    r = PdfReader(path)
    parts = []
    for i, p in enumerate(r.pages, 1):
        try:
            t = p.extract_text() or ""
        except Exception as e:
            t = ""
        t = "\n".join(l.strip() for l in t.splitlines() if l.strip())
        parts.append(("page-%04d" % i, t))
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "full_text.txt"), "w", encoding="utf-8") as f:
        for n, t in parts:
            f.write("\n\n<<<PART %s>>>\n\n" % n)
            f.write(t)
    return parts


def main():
    for fn in sorted(os.listdir(SRC)):
        p = os.path.join(SRC, fn)
        if not os.path.isfile(p):
            continue
        stem, ext = os.path.splitext(fn)
        ext = ext.lower()
        if ext not in (".epub", ".pdf"):
            continue
        slug = re.sub(r"\s+", "", stem)
        slug = slug.replace("（", "(").replace("）", ")").replace("：", "-").replace("，", ",")
        outdir = os.path.join(WORK, slug)
        if ext == ".epub":
            parts = epub_text(p, outdir)
        else:
            parts = pdf_text(p, outdir)
        total = sum(len(t) for _, t in parts)
        empties = sum(1 for _, t in parts if len(t) < 50)
        print("%-50s parts=%-4d chars=%-8d short=%d" % (slug, len(parts), total, empties))


if __name__ == "__main__":
    main()