#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-merge · 稿件校验（v2.1）

用法:
    python check_book.py <稿件目录> --src <底本根目录>
                          [--body 1-8] [--min 5000] [--max 14000] [--share 25]
                          [--density 2] [--min-quotes 6] [--per-book 2]
                          [--judge] [--syn 1] [--open-min 3]

底本根目录下每个子目录一本，子目录里需有 full_text.txt；
可选 name.txt 写中文书名。
稿件目录下可选 底本.txt（一行一个 slug）：写了就按它算"本书用了哪几本"，
零引用的书报错；没写就按 --src 下所有书算，零引用只提醒。

基础五项:
  1 引文回源：中文弯引号内 ≥8 字，须在某本底本中逐字出现
  2 单本占比：任一本被引字数 ≤ --share（默认 25%）；引文总量不足 3,000 字时该判定作废
  3 对撞：每章至少两家底本
  4 题记：全书 ≤3 处，只在正文章
  5 字数：每章 --min ~ --max

v2.1 新增（L-01 / L-02 / L-03）:
  6 引文密度：每千字 ≥ --density 条引文（默认 2）
  7 引文条数：每章 ≥ --min-quotes 条（默认 6），且每本 ≥ --per-book 条（默认 2）
  8 章长极差：(最长－最短)÷平均 ＜ 20% 视为按配额填，报警

编书三项（--judge / --syn）:
  9 判断：00 里有「本书的判断：」一行；对齐表.md ≥5 行
 9b 形态：00 里有「这本书应该是什么：」一行，且五格齐
    （读者与场景／一句话愿景／自由区三条各带括号约束／硬线三条以上且挂牌号／参照一处）
 10 增义：每章 <p class="syn"> 不少于 --syn 处；全书「未决：」不少于 --open-min 处
"""

import argparse
import glob
import os
import re
import sys

STRIP = re.compile(r"[ \t\r\n\u3000“”\"'‘’「」『』…—－·]")
CN_Q = re.compile(r"“([^“”]{8,200})”")
CJK = re.compile(r"[\u4e00-\u9fa5]")
WEN = "矣焉哉兹迄庶奚"
DENOM_FLOOR = 3000

# 内容五律里机器能粗筛的三样：问句入口、回钩、三例。
# 只报提醒：机器认粗信号，判得准的是人；它的作用是"漏了会刺眼"，不是"判对错"。
CALLBACK_RE = re.compile(r"(上一章|前章|上章|上一节|此前|前面说过|第[一二三四五六七八九十\d]+章)")
# 例子只认标记：数"例如"会得到一堆 0，作者写例子时根本不带这个词。
MARK_RE = re.compile(r"〔例")

# 模糊归因：AI 指纹里唯一一条同时违反证据分层的——"专家认为""研究表明"却不给书名页次，
# 等于把〔软〕写成〔硬〕的样子。只报提醒，同句或邻句有出处就放过。
VAGUE_ATTR = re.compile(
    r"(专家(认为|指出|表示|称)|学者(认为|指出)|研究(表明|显示|发现)|"
    r"数据(表明|显示|证明)|业内(认为|指出)|有(人|论者)(认为|指出)|"
    r"普遍(认为|看法)|众所周知|业界(认为|共识))")

# 形态（成书愿景）：判断管内容，这一行管形态。形容词一出现，形态就没人负责了。
FORM_ADJ = ["质感", "高级", "大气", "呼吸感", "爱不释手", "精美", "格调"]
FORM_KEYS = [("读者", "读者与场景"), ("愿景", "一句话愿景"),
             ("自由区", "自由区三条"), ("硬线", "硬线五条"), ("参照", "参照一处")]


def norm(t):
    return STRIP.sub("", t)


def load_sources(root):
    src, names = {}, {}
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d, "full_text.txt")
        if os.path.isfile(p):
            src[d] = norm(open(p, encoding="utf-8").read())
            np_ = os.path.join(root, d, "name.txt")
            names[d] = open(np_, encoding="utf-8").read().strip() if os.path.isfile(np_) else d
    if not src:
        sys.exit("!! 底本根目录下没有 <slug>/full_text.txt")
    return src, names


def declared_books(directory):
    """稿件目录下的 底本.txt：一行一个 slug，写明了就只认这几本。"""
    p = os.path.join(directory, "底本.txt")
    if not os.path.isfile(p):
        return None
    out = [l.strip() for l in open(p, encoding="utf-8") if l.strip() and not l.startswith("#")]
    return out or None


def chapters_of(directory):
    out = []
    for p in sorted(glob.glob(os.path.join(directory, "*.md"))):
        base = os.path.basename(p)
        m = re.match(r"(\d+)", base)
        if not m:  # 对齐表.md 这类辅助文件不是章节
            continue
        out.append((base, int(m.group(1)), open(p, encoding="utf-8").read()))
    return out


def parse_range(text):
    m = re.match(r"^(\d+)\s*-\s*(\d+)$", text.strip())
    if not m:
        sys.exit("!! --body 要写成 1-8 这种形式")
    return int(m.group(1)), int(m.group(2))


def form_page_as_head(path):
    """单独的 00a-form.md 也认：把「一句话愿景」折成形态句，再交给 check_form。

    book-distill 那条线把五格写在独立一页；book-merge 这条线写在 00 号文件里。
    同一本书可能两条线都用过，不该因为放的位置不同就判它没签。
    """
    md = open(path, encoding="utf-8").read()
    vision = ""
    m = re.search(r"^#{1,4}\s+[^\n]*愿景[^\n]*$", md, flags=re.M)
    if m:
        rest = md[m.end():]
        vision = re.split(r"(?m)^#{1,4}\s", rest, maxsplit=1)[0].strip()
    first = next((l.strip() for l in vision.splitlines() if l.strip()), "")
    return "这本书应该是什么：" + first + "\n" + md


def check_form(head, name, errors, warns):
    """形态那一行 + 五格：判断决定值不值得读，形态决定值不值得拿在手里。"""
    m = re.search(r"这本书应该是什么[：:]\s*(.+)", head)
    if not m:
        errors.append(f"{name} 里没有「这本书应该是什么：」这一行——只有判断没有形态，"
                      f"写出来是“说得都对、读起来很累”的书")
        return
    line = m.group(1).strip().splitlines()[0]
    n = len(CJK.findall(line))
    if n < 20:
        warns.append(f"形态句只有 {n} 字，短到约束不了版面")
    if n > 90:
        warns.append(f"形态句 {n} 字，五格塞进一句，收不紧")
    for w in FORM_ADJ:
        if w in line:
            errors.append(f"形态句出现「{w}」：这是愿望，不是愿景")
    if "宁可" not in head:
        warns.append("形态句没写「宁可……也要……」，缺自定的边界，落笔时什么都想保")

    missing = [label for k, label in FORM_KEYS if k not in head]
    if missing:
        errors.append("判断页缺 " + "、".join(missing) + "：五格不齐，必有一格没人负责")

    for w in ("大众读者", "广大读者", "所有读者"):
        if w in head:
            errors.append(f"读者写成「{w}」：这一格要能叫出一个人来，否则章长与例子都没法定")

    if "自由区" in head:
        seg = head.split("自由区", 1)[1]
        seg = seg.split("硬线", 1)[0][:900] if "硬线" in seg else seg[:900]
        its = [l.strip() for l in seg.splitlines()
               if re.match(r"^\s*(?:\d+[.、)]|[-*•])\s*\S", l)]
        paren = re.findall(r"[（(][^）)]{2,}[）)]", seg)
        if len(its) < 3 and len(paren) < 3:
            errors.append(f"自由区只认出 {len(its)} 条、{len(paren)} 个括号约束，"
                          f"要求三条各带一个——没有约束的放手是撒手")
        elif len(its) >= 3:
            for l in its:
                if not re.search(r"[（(][^）)]{2,}[）)]", l):
                    errors.append(f"自由区条目缺括号约束：{l[:24]}")

    ids = re.findall(r"[\[【][^\]】]{1,12}[\]】]", head)
    hit_items = [l for l in head.splitlines()
                 if re.match(r"^\s*(?:\d+[.、)]|[-*•])\s*\S", l)
                 and re.search(r"[\[【][^\]】]{1,12}[\]】]", l)]
    if len(ids) > 5 and not (3 <= len(hit_items) <= 5):
        warns.append(f"硬线挂了 {len(ids)} 个编号，超过五条作者会开始挑着做")
    elif not ids:
        warns.append("硬线没有一条挂判据编号，审稿时无法验收")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--src", required=True)
    ap.add_argument("--body", default="1-8", help="正文章编号区间，默认 1-8")
    ap.add_argument("--min", type=int, default=5000)
    ap.add_argument("--max", type=int, default=14000)
    ap.add_argument("--share", type=float, default=25.0)
    ap.add_argument("--density", type=float, default=2.0, help="每千字引文条数下限，0 关闭")
    ap.add_argument("--min-quotes", type=int, default=6, help="每章引文条数下限，0 关闭")
    ap.add_argument("--per-book", type=int, default=2, help="每本每章引文条数下限，0 关闭")
    ap.add_argument("--density-skip", default="", help="不适用密度与条数下限的章号，逗号分隔，如 08")
    ap.add_argument("--max-avg", type=float, default=28.0, help="句子均长上限（汉字）")
    ap.add_argument("--max-long", type=float, default=8.0, help="超 60 字长句占比上限（百分点，默认 8）")
    ap.add_argument("--max-wen", type=float, default=3.0, help="文言单字每千字上限")
    ap.add_argument("--judge", action="store_true", help="查判断页、对齐表、未决栏")
    ap.add_argument("--syn", type=int, default=0, help="每章最少〔综〕层数，0 为不查")
    ap.add_argument("--open-min", type=int, default=3, help="全书最少「未决」处数")
    ap.add_argument("--no-arc", action="store_true",
                    help="跳过内容五律的粗筛（问句入口／回钩／三例）；旧稿没有回钩时用它")
    a = ap.parse_args()

    lo, hi = parse_range(a.body)
    skip = {int(x) for x in a.density_skip.replace("，", ",").split(",") if x.strip().isdigit()}
    src, names = load_sources(a.src)
    scope = declared_books(a.directory)
    if scope:
        missing = [s for s in scope if s not in src]
        if missing:
            sys.exit("!! 底本.txt 里的这些 slug 找不到全文：" + "、".join(missing))
    chs = chapters_of(a.directory)
    if not chs:
        sys.exit("没有 md")

    total_chars = 0
    book_hits = {k: 0 for k in src}
    book_counts = {k: 0 for k in src}
    total_quote_chars = 0
    errors, warns = [], []
    epi_used = 0
    open_used = 0
    lens = []

    # 例子只认〔例〕标记；全文一处都没有时只报一句，不按章报（按章报会刷出十几条同款提醒）
    arc_marks = sum(len(MARK_RE.findall(b)) for _, _, b in chs) if not a.no_arc else 0
    if not a.no_arc and arc_marks == 0:
        warns.append("全文没有一处〔例〕标记，三例律无法机检：新稿把例子标成〔例1〕〔例2〕〔例3〕")

    for base, k, body in chs:
        cn = CN_Q.findall(body)
        per_book, per_cnt = {}, {}
        for q in cn:
            nq = norm(q)
            if len(nq) < 8:
                continue
            found = [key for key in src if nq in src[key]]
            if not found:
                errors.append(f"{base} 引文查无出处：{q}")
            else:
                per_book[found[0]] = per_book.get(found[0], 0) + len(nq)
                per_cnt[found[0]] = per_cnt.get(found[0], 0) + 1
                book_hits[found[0]] += len(nq)
                book_counts[found[0]] += 1
                total_quote_chars += len(nq)

        plain = re.sub(r"<[^>]+>", "", body)
        hz = len(re.findall(r"[\u4e00-\u9fa5]", plain))
        total_chars += hz
        syn_n = body.count('class="syn"')
        open_used += body.count("未决：")
        valid_q = sum(per_cnt.values())
        density = 1000.0 * valid_q / max(1, hz)

        prose = re.sub(r"^#.*$", "", plain, flags=re.M)
        sents = [s for s in re.split(r"[。！？；]", prose) if len(CJK.findall(s)) >= 4]
        slens = [len(CJK.findall(s)) for s in sents]
        avg = sum(slens) / max(1, len(slens))
        long_pct = 100.0 * sum(1 for x in slens if x > 60) / max(1, len(slens))
        wen = sum(prose.count(c) for c in WEN)
        wen_k = 1000.0 * wen / max(1, hz)

        if lo <= k <= hi:
            lens.append(hz)
            # 模糊归因：把〔软〕写成〔硬〕。同句或邻句带《书名》、年份、页次就放过
            for m in VAGUE_ATTR.finditer(prose):
                seg = prose[max(0, m.start() - 40): m.end() + 60]
                if re.search(r"《|【|\d{4}|第\s*\d+\s*[页章]|参见|引自|转述", seg):
                    continue
                warns.append(f"{base} 模糊归因「{m.group(0)}」：没有出处，补书名页次或降成〔软〕")
            if avg > a.max_avg:
                warns.append(f"{base} 句子均长 {avg:.1f} 字，超过 {a.max_avg}，读起来会喘")
            if long_pct > a.max_long:
                warns.append(f"{base} 六十字以上的长句占 {long_pct:.1f}%，超过 {a.max_long}%")
            if wen_k > a.max_wen:
                warns.append(f"{base} 文言单字 {wen_k:.1f}/千字，超过 {a.max_wen}，不像人话")
            if hz < a.min:
                warns.append(f"{base} 正文仅 {hz} 字，偏薄")
            if hz > a.max:
                warns.append(f"{base} 正文 {hz} 字，偏厚")
            if len(per_cnt) < 2:
                errors.append(f"{base} 只引了 {len(per_cnt)} 本底本，缺对撞")
            if a.density and k not in skip and density < a.density:
                errors.append(f"{base} 引文密度 {density:.2f}/千字，低于 {a.density}（L-01）")
            if a.min_quotes and k not in skip and valid_q < a.min_quotes:
                errors.append(f"{base} 只有 {valid_q} 条引文，少于 {a.min_quotes} 条")
            if a.per_book and scope and k not in skip:
                for key in scope:
                    if per_cnt.get(key, 0) < a.per_book:
                        errors.append(
                            f"{base} 引 {names[key]} 仅 {per_cnt.get(key, 0)} 条，"
                            f"少于每本 {a.per_book} 条")
            if a.syn and syn_n < a.syn:
                errors.append(f"{base} 只有 {syn_n} 处〔综〕，要求 ≥{a.syn}")

        if 'figure class="epi"' in body:
            epi_used += 1
            if not (lo <= k <= hi):
                errors.append(f"{base} 放了题记，但题记只许出现在正文章")

        # 内容五律（v4.1）：问句入口、回钩、三例。只报提醒。
        # 术语、底本、速查这类后置件不参与线的检查：它们本来就不是节点
        if not a.no_arc and not re.search(r"(术语|底本|附录|速查|索引|参考|书目)", base):
            head_plain = re.sub(r"<[^>]+>", "", body[:420])
            if k > 0 and "？" not in head_plain and "?" not in head_plain:
                warns.append(f"{base} 章首没有问句：问题先行，读者才知道要找什么")
            if k > 1 and not CALLBACK_RE.search(head_plain):
                warns.append(f"{base} 开头没回收上一章：缺回钩，线在这里断一次")
            if arc_marks:
                n_ex = len(MARK_RE.findall(body))
                if n_ex < 3:
                    warns.append(f"{base} 只有 {n_ex} 个〔例〕：三例律要三个功能不同的例"
                                 f"（同向／边界／迁移），三本同说只算一个")

        print(f"{base:22s} 字{str(hz).rjust(6)}  引文 {valid_q:2d} 条 {density:4.2f}/千字"
              f" 句均{avg:4.1f} 长句{long_pct:4.1f}%  涉及 "
              + "、".join(f"{kk}:{vv}" for kk, vv in sorted(per_cnt.items(), key=lambda x: -x[1])))

    if epi_used > 3:
        errors.append(f"题记共 {epi_used} 处，全书上限 3 处")

    # L-03 章长极差
    if len(lens) >= 4:
        mean = sum(lens) / len(lens)
        spread = (max(lens) - min(lens)) / max(1, mean)
        if spread < 0.20:
            warns.append(f"章长极差 {spread*100:.0f}%（{min(lens)}–{max(lens)}），"
                         f"过于平均，像按配额填的（L-03）")

    # L-02 零引用
    for key in (scope or src):
        if book_counts.get(key, 0) == 0:
            msg = f"{names[key]} 全书 0 引用（L-02）"
            (errors if scope else warns).append(msg)

    if a.judge:
        zero = [b for b, k, _ in chs if k == 0]
        if not zero:
            errors.append("没有 00 号文件，判断页没地方放")
        else:
            head = next(t for b, k, t in chs if k == 0)
            if not re.search(r"本书的判断[：:]", head):
                errors.append(f"{zero[0]} 里没有「本书的判断：」这一行")
            else:
                m = re.search(r"本书的判断[：:]\s*(.+)", head)
                line = m.group(1).strip().splitlines()[0]
                if len(CJK.findall(line)) > 40:
                    warns.append(f"判断句 {len(CJK.findall(line))} 字，超过四十字，收不紧")

            form_page = os.path.join(a.directory, "00a-form.md")
            if os.path.isfile(form_page):
                check_form(form_page_as_head(form_page), "00a-form.md", errors, warns)
            else:
                check_form(head, zero[0], errors, warns)

        align = os.path.join(a.directory, "对齐表.md")
        if not os.path.isfile(align):
            errors.append("缺 对齐表.md")
        else:
            rows = [l for l in open(align, encoding="utf-8").read().splitlines()
                    if l.strip().startswith("|") and "---" not in l]
            if len(rows) < 6:
                warns.append(f"对齐表只有 {max(0, len(rows) - 1)} 行，少于 5 行，概念还没对齐完")

        if open_used == 0:
            errors.append("全书没有「未决：」，说明对撞被悄悄调和了")
        elif open_used < a.open_min:
            warns.append(f"「未决」只有 {open_used} 处，少于 {a.open_min}，分歧收得太快")

    print("-" * 68)
    if total_quote_chars < DENOM_FLOOR:
        warns.append(f"全书引文仅 {total_quote_chars} 字，占比判定不可靠（L-01）")
    for key in sorted(book_hits):
        n = book_hits[key]
        pct = 100.0 * n / max(1, total_quote_chars)
        flag = ""
        if pct > a.share:
            flag = f"  ← 超 {a.share:.0f}%"
            if total_quote_chars >= DENOM_FLOOR:
                errors.append(f"{names[key]} 引文占比 {pct:.1f}%，超过 {a.share:.0f}% 上限")
        print(f"引文占比 {names[key]:26s} {n:6d} 字 {book_counts[key]:3d} 条  {pct:5.1f}%{flag}")
    print(f"全书正文 {total_chars:,} 字　引文 {total_quote_chars:,} 字"
          f"（{100.0*total_quote_chars/max(1,total_chars):.1f}%）"
          f"　〔综〕{sum(b.count('class=\"syn\"') for _, _, b in chs)} 处　未决 {open_used} 处")

    print("-" * 68)
    for e in errors:
        print("× " + e)
    for w in warns:
        print("! " + w)
    print(f"\n错误 {len(errors)}  提醒 {len(warns)}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()