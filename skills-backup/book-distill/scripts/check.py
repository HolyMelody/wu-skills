#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-distill v3 · 契约驱动的自检

用法:
    python check.py <distill目录>

先读 00-contract.md 与 00a-form.md，再按这本的文体与段落律检查。
只报两类：错误（L1 / 结构缺失）、提醒（L2 偏差，可自行决定）。
不检查配额、不检查徽章颜色比例、不要求案例四向齐全（要的是三例律：按功能取同向/边界/迁移，不按方位凑）。
"""

import os
import re
import sys

CORE = {
    "contract": ["00-contract.md"],
    "problem": ["01-problem.md"],
    "map": ["02-map.md", "00-roadmap.md"],
    "chapters": ["03-chapters.md", "02-chapters.md"],
    "verdict": ["04-verdict.md"],
    "terms": ["05-terms.md", "03-glossary.md"],
    "appendix": ["06-appendix.md", "04-methods.md"],
}
OPTIONAL = {"terms", "appendix"}

BANNED = ["意味着", "表明", "从而", "换言之", "也就是说", "不难看出", "综上所述"]

# 元话语：关于"这份稿子怎么做"的话，不给读者看
META = ["本稿", "旧版", "新版", "这一版", "契约拆解", "本 skill"]
# 工艺语言：字数、档位名、配额。只许留在契约的"不发布"段里
CRAFT = ["叙事档", "机制档", "教学档", "这一档", "配额"]
CRAFT_RE = re.compile(r"\d{2,4}\s*字")
PRIVATE_RE = re.compile(r"^##\s*.*(不发布|工艺参数)", re.M)

# 模糊归因：AI 指纹里唯一一条同时违反证据分层的——"专家认为""研究表明"却不给书名页次，
# 等于把〔软〕写成〔硬〕。只报提醒，不改判；同句或邻句有出处就放过。
VAGUE_ATTR = re.compile(
    r"(专家(认为|指出|表示|称)|学者(认为|指出)|研究(表明|显示|发现)|"
    r"数据(表明|显示|证明)|业内(认为|指出)|有(人|论者)(认为|指出)|"
    r"普遍(认为|看法)|众所周知|业界(认为|共识))")

CONTRACT_FIELDS = ["文体", "作者在跟谁吵", "论证的主武器", "段落律", "判定对象", "篇幅预算"]

# 内容五律里机器能粗筛的三样：线、钩、例。
# 机器只认粗信号，判得准的是人；这里的作用是"漏掉时会刺眼"，不是"判对错"。
LINE_RE = re.compile(r"(主线|主要矛盾)")
CALLBACK_RE = re.compile(r"(上一章|前章|上章|上一节|此前|前面说过|第[一二三四五六七八九十\d]+章)")
# 例子只认标记，不认"例如"二字。数"例如"会得到一堆 0：作者写例子时根本不带这个词。
# 〔例1〕〔例2〕〔例3〕 是本 skill 的约定标记，和 〔硬〕〔软〕〔综〕同一族。
MARK_RE = re.compile(r"〔例")
FRONT_RE = re.compile(r"(自序|序言|小序|前言|导言|引言|后论|结语|尾声|跋|附录)")

# 成书愿景（00a-form.md）：五格 + 反品味黑名单
FORM_FILE = "00a-form.md"
FORM_FIELDS = ["读者与场景", "愿景", "自由区", "硬线", "参照"]
FORM_ADJ = ["质感", "高级", "大气", "呼吸感", "爱不释手", "精美", "格调"]
FORM_VAGUE_READER = ["大众读者", "广大读者", "所有读者", "各位读者", "对历史感兴趣"]
CJK_CN = re.compile(r"[\u4e00-\u9fa5]")

SEG = {"叙事档": 260, "机制档": 200, "教学档": 95}

errors, warns = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warns.append(msg)


def read(p):
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def find(d, key):
    for name in CORE[key]:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def split_chapters(md):
    parts = re.split(r"^##\s+(.*)$", md, flags=re.M)
    out = []
    for k in range(1, len(parts), 2):
        title = parts[k]
        body = parts[k + 1] if k + 1 < len(parts) else ""
        out.append((title.strip(), body))
    return out


def check_arc(files, chs):
    """内容五律的机器粗筛：一根线、钩子与回收、三例律。

    三样都是"内容"的判断，机器只数粗信号：主线在不在、章首有没有问句、
    下一章有没有回召、例子够不够三个。宁可误报，也不放过通篇没有回收的稿子——
    那种稿子逐章看都合格，合起来不像一本书。
    """
    mp = files.get("map", "")
    if mp:
        if not LINE_RE.search(mp):
            err("02-map 里没有「主线」：一本书没有主要矛盾，章节就会各自为政。"
                "写一句可被违背的话，再把骨架章按顺序列成节点")
        else:
            for l in mp.splitlines():
                if LINE_RE.search(l) and len(re.sub(r"^[#>\-*\s|]+", "", l)) > 80:
                    warn("主线那一行超过 80 字：一句压不住的线，写的时候会两头将就")
                    break

    # 例子只认〔例〕标记。全文一处都没有时只报一句，不按章报——
    # 按章报会得到十几条同样的提醒，提醒一多，读者就开始整片跳过。
    marks = sum(len(MARK_RE.findall(b)) for _, b in chs)
    if marks == 0:
        warn("全文没有一处〔例〕标记，三例律无法机检。新稿请把例子标成〔例1〕〔例2〕〔例3〕，"
             "功能不同的三个才算数")

    for i, (title, body) in enumerate(chs):
        name = re.sub(r"\{#[\w\-]+\}", "", title).strip()
        if FRONT_RE.search(name):
            continue
        head_plain = re.sub(r"<[^>]+>", "", body[:420])
        if "？" not in head_plain and "?" not in head_plain:
            warn(f"「{name}」章首没有问句：问题先行的章，读者才知道要找什么")
        prev = re.sub(r"\{#[\w\-]+\}", "", chs[i - 1][0]).strip() if i else ""
        if i and prev and not FRONT_RE.search(prev) and not CALLBACK_RE.search(head_plain):
            warn(f"「{name}」开头没回收「{prev}」：缺回钩，线在这里断一次")
        if marks:
            n_ex = len(MARK_RE.findall(body))
            if n_ex < 3:
                warn(f"「{name}」只有 {n_ex} 个〔例〕：三例律要求三个，且功能不同"
                     f"（同向／边界／迁移），同向的三个只算一个")
        if mp and name and name not in mp and len(body) > 1400:
            warn(f"「{name}」没出现在 02-map 的节点里：这一章可能不在线上")


def main():
    args = sys.argv[1:]
    source = None
    if "--source" in args:
        i = args.index("--source")
        if i + 1 >= len(args):
            sys.exit("--source 后面要跟全文文件路径")
        source = args[i + 1]
        del args[i:i + 2]
    if not args:
        sys.exit("用法: python check.py <distill目录> [--source 全文.txt]")
    d = args[0]
    if not os.path.isdir(d):
        sys.exit(f"目录不存在: {d}")

    files = {}
    # book-merge 的布局（00-怎么读.md）不是 distilled 七件套，缺文件不代表缺内容
    merge_layout = (not os.path.exists(os.path.join(d, "00-contract.md"))
                    and os.path.exists(os.path.join(d, "00-怎么读.md")))
    for key in CORE:
        p = find(d, key)
        if p:
            files[key] = read(p)
        elif key not in OPTIONAL and not merge_layout:
            err(f"缺文件：{CORE[key][0]}")
    if merge_layout:
        warn("这是 book-merge 的布局（00-怎么读.md），章节与引文请用 check_book.py 查；"
             "本脚本对它只查成书愿景")

    # 1 契约
    cfg_limit = None
    if "contract" in files:
        c = files["contract"]
        for f in CONTRACT_FIELDS:
            if f not in c:
                err(f"契约缺字段「{f}」")
        m = re.search(r"(叙事档|机制档|教学档)", c)
        if m:
            cfg_limit = SEG[m.group(1)]
        else:
            warn("契约未写段落律档位（叙事档/机制档/教学档），按 260 字提醒")
            cfg_limit = 260
        if "判定对象" in c and not re.search(r"经验判断|理论框架|当下类比|价值主张", c):
            warn("契约的判定对象未落到具体类型，判定表容易混判")

    # 2 章节结构
    ch_titles, ch_anchors = [], []
    chs_all = []
    if "chapters" in files:
        chs = chs_all = split_chapters(files["chapters"])
        if not chs:
            err("分章文件里没有二级标题章节")
        for title, body in chs:
            name = re.sub(r"\{#[\w\-]+\}", "", title).strip()
            ch_titles.append(name)
            am = re.search(r"\{#([\w\-]+)\}", title)
            if am:
                ch_anchors.append(am.group(1))
            skeleton = ('class="wtag">骨架' in body[:400]) or (len(body) > 1400)
            if skeleton:
                for need in ["机制", "自测", "收敛"]:
                    if need not in body:
                        err(f"骨架章「{name}」缺「{need}」")
                if "原文" not in body and ">" not in body:
                    warn(f"骨架章「{name}」没有一句原文直引")
                if "最脆弱" not in body:
                    warn(f"骨架章「{name}」没写最脆弱处（v3 建议项）")
            elif len(body) > 2600:
                warn(f"「{name}」标为肌理却写了 {len(body)} 字，考虑升为骨架或压缩")

        # 自测答案折叠
        q_blocks = len(re.findall(r"^###\s*自测", files["chapters"], flags=re.M))
        details = files["chapters"].count("<details")
        if q_blocks and details == 0:
            err("有自测题但没有 <details> 折叠答案，答案与题目同屏")
        elif q_blocks and details < q_blocks:
            warn(f"{q_blocks} 处自测，只有 {details} 处折叠，检查是否漏折")

        # 锚点
        for m in re.finditer(r"\]\(#(ch-[\w\-]+)\)", files["chapters"] + files.get("verdict", "")):
            if m.group(1) not in ch_anchors and ch_anchors:
                err(f"锚点 #{m.group(1)} 找不到对应章节")
        if not ch_anchors:
            warn("章节标题未加 {#ch-N} 锚点，正文里的跨章跳转会失效")

    # 2.5 内容五律的机器粗筛（v3.4）
    if chs_all:
        check_arc(files, chs_all)

    # 3 判定
    if "verdict" in files:
        v = files["verdict"]
        if not re.search(r"事实层|事实判断", v):
            err("判定缺事实层")
        if not re.search(r"框架层|框架判断", v):
            err("判定缺框架层（v3 要求至少两层分表）")
        if "接受史" not in v:
            err("判定缺接受史：没有反方的判定表不算判定")
        elif not re.search(r"〔硬〕|〔软〕|〔理〕", v):
            warn("接受史没有证据标注〔硬〕/〔软〕/〔理〕")
        if "带走的问题" not in v and "带走" not in v:
            warn("判定没写「带走的问题」，读者少一个出口")
        statuses = re.findall(
            r"\|\s*(成立|局部成立|存疑|被推翻|仍有效|局部有效|已被替代|适用|待观察|不适用)\s*\|", v
        )
        if len(statuses) < 3:
            warn(f"判定表里只认出 {len(statuses)} 条状态，可能表格格式不对或只写了一个论点")

    # 4 问题文件
    if "problem" in files:
        p = files["problem"]
        if "跟谁" not in p and "对手" not in p:
            warn("作者三问里没点名对手")
        if "没说" not in p:
            warn("作者三问里缺「他没说什么」——这是判定表的种子")

    # 5 禁用词与段落
    for key, txt in files.items():
        for w in BANNED:
            n = txt.count(w)
            if n:
                warn(f"{CORE[key][0]} 出现禁用词「{w}」{n} 处")
        for w in META:
            n = txt.count(w)
            if n:
                warn(f"{CORE[key][0]} 出现元话语「{w}」{n} 处：读者不关心这稿是怎么做的")
        # 模糊归因：把〔软〕写成〔硬〕的样子。"专家认为"后面没有书名、年份、机构，机器就能判
        for m in VAGUE_ATTR.finditer(txt):
            line = m.group(0).strip()
            seg = txt[max(0, m.start() - 40): m.end() + 60]
            if re.search(r"《|【|\d{4}|第\s*\d+\s*[页章]|参见|引自|转述", seg):
                continue
            warn(f"{CORE[key][0]} 模糊归因「{line}」：同一句里没有出处，"
                 f"要么补书名页次，要么降成〔软〕")
        # 工艺语言只许留在契约的"不发布"段里，且不许进正文
        pub = txt
        if key == "contract":
            m = PRIVATE_RE.search(txt)
            pub = txt[: m.start()] if m else txt
        for w in CRAFT:
            if w in pub:
                warn(f"{CORE[key][0]} 出现工艺语言「{w}」：字数与档位是写给作者看的，读者读不懂")
        if CRAFT_RE.search(pub):
            warn(f"{CORE[key][0]} 出现字数指令「{CRAFT_RE.search(pub).group(0)}」：读者不关心段落该多长")
        if cfg_limit:
            for para in re.split(r"\n\s*\n", txt):
                p = para.strip()
                if not p or p.startswith("#") or p.startswith("|") or p.startswith(">"):
                    continue
                if p.startswith("-") or re.match(r"^\d+\.", p):
                    continue
                if len(p) > cfg_limit * 1.45:
                    warn(f"{CORE[key][0]} 有一段 {len(p)} 字，超出契约档位（{cfg_limit}）×1.45")

    # 6 引文回源
    check_quotes(files, source)

    # 7 经验账本
    check_ledger()

    # 13 成书愿景（v3.2 新增）
    check_form(d)

    # 输出
    print(f"\n目录: {d}")
    print(f"章节: {len(ch_titles)}  " + " / ".join(ch_titles[:3]) + (" …" if len(ch_titles) > 3 else ""))
    print(f"\n错误 {len(errors)} 条")
    for e in errors:
        print("  ✗ " + e)
    print(f"提醒 {len(warns)} 条")
    for w in warns:
        print("  ! " + w)
    if not errors and not warns:
        print("  ✓ 通过")
    print()


def norm(t):
    """只抹掉空白与引号，保留标点与数字，避免误判。"""
    return re.sub(r"[\s\u3000“”\"'‘’「」『』]", "", t)


def check_quotes(files, source_path):
    """引文回源：稿中每一处引号内 ≥12 字的串，必须能在全文里逐字找到。

    这是唯一能自动抓出"我记得书里大概这么说"的检查。定位不到就报错，
    因为一句对不上的漂亮话，足以毁掉整份稿的可信度。
    """
    if not source_path:
        return
    if not os.path.exists(source_path):
        err(f"--source 指向的文件不存在：{source_path}")
        return
    src = norm(read(source_path))
    seen = {}
    for key in ("chapters", "verdict", "map", "problem", "appendix", "terms"):
        for m in re.finditer(r"[“「]([^”」]{12,})[”」]", files.get(key, "")):
            q = m.group(1)
            if re.search(r"本章|我们|本书将|下文", q):
                continue
            nq = norm(q)
            if not nq or len(nq) < 10:
                continue
            if nq in src:
                continue
            # 找最长可对上的前缀，指出从第几个字开始对不上
            lo = 0
            for k in range(len(nq), 9, -1):
                if nq[:k] in src:
                    lo = k
                    break
            frag = q[:lo] if lo else "（一字都对不上）"
            seen.setdefault(nq, f"疑似伪引或改写：{q}" + (f"｜只对上「{frag}」，之后对不上" if lo else ""))
    for v in seen.values():
        err(v)


def section(md, key):
    """取某一格的正文：从含 key 的小标题起，到下一个小标题止。取不到返回 None。

    同一关键词可能出现在多处标题里（文档标题「成书愿景」也含「愿景」），
    取标题文字最短的那一处——它最具体，不会误取整章。
    """
    lines = md.splitlines()
    cands = []
    for i, l in enumerate(lines):
        m = re.match(r"^#{1,4}\s+(\S.*)$", l)
        if not m:
            continue
        head = m.group(1).strip()
        if key in head and "成书愿景" not in head:
            cands.append((len(head), i))
    if not cands:
        return None
    start = min(cands)[1] + 1
    out = []
    for l in lines[start:]:
        if re.match(r"^#{1,4}\s+\S", l):
            break
        out.append(l)
    return "\n".join(out)


def items_of(block):
    return [l.strip() for l in (block or "").splitlines()
            if re.match(r"^\s*(?:\d+[.、)]|[-*•])\s*\S", l)]


def check_form(d):
    """成书愿景：五格齐、自由区有约束、硬线可数、愿景没有形容词。

    这一页是上限，判据是下限。没有它，稿子会处处合规、处处平庸——
    所有力气都用来满足清单，没有一处是为一句话做的取舍。
    """
    p = os.path.join(d, FORM_FILE)
    if not os.path.exists(p):
        err(f"缺 {FORM_FILE}（成书愿景五格）。先按 references/form-brief.md 签一页再 build；"
            f"旧稿补签即可，正文不必动")
        return
    md = read(p)
    for f in FORM_FIELDS:
        if f not in md:
            err(f"成书愿景缺「{f}」一格：五格不齐，必有一格没人负责")

    vision = section(md, "愿景")
    if vision is not None:
        for w in FORM_ADJ:
            if w in vision:
                err(f"愿景里出现「{w}」：这是愿望，不是愿景，重写这一格")
        if not ("宁可" in vision and "也要" in vision):
            warn("愿景没写「宁可……也要……」，缺自定的边界，落笔时什么都想保")
        if len(CJK_CN.findall(vision)) < 20:
            warn("愿景句不足二十字，短到约束不了任何东西")

    reader = section(md, "读者")
    if reader is not None:
        for w in FORM_VAGUE_READER:
            if w in reader:
                err(f"读者写成「{w}」：这一格要能叫出一个人来")
        if not re.search(r"读|看|翻|通勤|地铁|工位|桌|床上|路上", reader):
            warn("读者一格没写在哪读、一次读多久，等于没限定场景")

    free = section(md, "自由区")
    if free is not None:
        its = items_of(free)
        if len(its) < 3:
            err(f"自由区只认出 {len(its)} 条，要求三条：少于三条等于什么都没授权")
        for l in its:
            if not re.search(r"[（(][^）)]{2,}[）)]", l):
                err(f"自由区条目没有括号约束：{l[:26]}——没有约束的放手是撒手")

    hard = section(md, "硬线")
    if hard is not None:
        its = items_of(hard)
        if len(its) > 5:
            warn(f"硬线写了 {len(its)} 条，超过五条作者会开始挑着做")
        if len(its) < 3:
            warn(f"硬线只有 {len(its)} 条，下限守不住")
        if its and not any(has_judge_id(l) for l in its):
            warn("硬线没有一条挂判据编号，审稿时无法验收")

    ref = section(md, "参照")
    if ref is not None and ref.strip():
        if not re.search(r"[A-Za-z]|《|》|[0-9]", ref):
            warn("参照没给具体样本（书名／人名／数字都不给）：只写“参考经典排版”等于没写")


def has_judge_id(line):
    return bool(re.search(r"[\[【][^\]】]{1,12}[\]】]", line))


def check_ledger():
    """账本是硬预算，不是收集箱：超过 9 条即报错，缺栏的条目不算入账。"""
    skill_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(skill_dir, "references", "lessons.md")
    if not os.path.exists(path):
        return
    text = read(path)
    blocks = re.split(r"(?m)^###\s*L-", text)[1:]
    if len(blocks) > 9:
        err(f"经验账本 {len(blocks)} 条，超预算 9 条：先合并或退役一条，不许扩表")
    for b in blocks:
        title = b.split("\n", 1)[0].strip() or "(无标题)"
        for field in ("规则", "来源", "替代", "反测", "状态"):
            if f"- {field}" not in b:
                warn(f"账本条目「{title}」缺「{field}」栏，按规矩不算入账")
        if "- 状态" in b and not re.search(r"状态：\s*(accepted|provisional|quarantined)", b):
            warn(f"账本条目「{title}」状态值不合规（只认 accepted／provisional／quarantined）")


if __name__ == "__main__":
    main()