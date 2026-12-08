#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-camp · 体检

用法:
    python check_camp.py <集训目录> [--src 底本目录] [--limit 100000]

查十三件事：主线／关数／五段／四选项／折叠答案／三例与三种功能／原书锚点／
下一关／回钩／总字数／禁用词／元话语／模糊归因。给 --src 时另查引文回源。

错误即停：有错误不要出册。
"""

import argparse
import glob
import os
import re
import sys

CJK = re.compile(r"[\u4e00-\u9fff]")
NUM = re.compile(r"^\s*(\d+)-")
MARK = re.compile(r"〔例\s*([1-9])〕")
ANCHOR = re.compile(r"第\s*[0-9一二三四五六七八九十百]+\s*[章页節节]|§\s*\d|[Pp]\.\s*\d+|纸书第")
CALLBACK = re.compile(r"上一关|前一关|上关|上一節|上一节")
NEXT = re.compile(r"下一关|下一節|下一节|接下来要问")
DETAIL = re.compile(r"<details[^>]*class=\"ans\"")
OPT = re.compile(r"^\s*([A-D])[\.．、]\s*\S", re.M)

BANNED = ["意味着", "表明", "从而", "换言之", "也就是说", "不难看出", "综上所述"]
META = ["本稿", "旧版", "这一版", "该版", "字数", "配额", "这一档", "本skill", "本 skill"]
VAGUE = re.compile(r"(专家认为|学者认为|研究表明|数据显示|有研究指出)")
SOURCE_HINT = re.compile(r"《[^》]+》|(19|20)\d{2}\s*年|第\s*\d+\s*页")
QUOTE = re.compile(r"[“「]([^”」]{12,})[”」]")


def cjk_len(s):
    return len(CJK.findall(s))


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--src", default="")
    ap.add_argument("--limit", type=int, default=100000)
    a = ap.parse_args()

    d = a.directory
    errs, warns = [], []

    files = sorted(glob.glob(os.path.join(d, "*.md")), key=os.path.basename)
    if not files:
        print(f"错误 1 条\n- 目录里没有 .md：{d}")
        return 1

    front = [f for f in files if os.path.basename(f).startswith("00")]
    stages = []
    for f in files:
        m = NUM.match(os.path.basename(f))
        if m and 1 <= int(m.group(1)) <= 99:
            stages.append((int(m.group(1)), f))
    stages.sort()

    # 1 主线
    lead = ""
    if not front:
        errs.append("没有 00-路线.md，读者进门看不到这一批在争什么")
    else:
        ft = read(front[0])
        m = re.search(r"^主线[：:]\s*(.+)$", ft, re.M)
        if not m:
            errs.append("00-路线.md 缺「主线：」。没有一根线，后面的关就是把书摊成清单")
        else:
            lead = m.group(1).strip()
            if "〔填〕" in lead:
                errs.append("主线还是槽位，没填")
            elif cjk_len(lead) > 60:
                warns.append(f"主线 {cjk_len(lead)} 字，超过 60。一句顶一万句，长句子通常藏了两个判断")
            if re.search(r"[？?]$|^(如何|怎么|怎样|为什么)", lead):
                warns.append("主线是问句。问句不能被违背，也就推不出关卡——把它改成一句可被反驳的判断")
        for key in ("地板", "分裂点"):
            if not re.search(rf"^{key}", ft, re.M):
                warns.append(f"00-路线.md 缺「{key}：」。地板写一句就够，但不写会让人以为这批书没有共识")

        # 2 线清单：一批书有几种走法，先列再选
        lm = re.search(r"^#+\s*线清单.*$", ft, re.M)
        if not lm:
            warns.append("00-路线.md 没有「线清单」。不列清单就开营，等于没判过这批书有几种走法")
        else:
            rows = []
            for line in ft[lm.end():].split("\n"):
                s = line.strip()
                if s.startswith("|"):
                    cells = [c.strip() for c in s.strip("|").split("|")]
                    if len(cells) >= 5 and cells[0] != "#" and not re.match(r"^[-: ]+$", cells[0]):
                        rows.append(cells)
                elif rows:
                    break
            if len(rows) < 2:
                warns.append("线清单只有一条线。至少列两种走法再选，否则不知道选中的是不是唯一可走")
            for c in rows:
                name = re.sub(r"[`*]", "", c[1])
                if name and lead and (name[:10] in lead or lead[:10] in name):
                    if c[2] in ("", "无", "—", "-", "没有"):
                        warns.append(f"主线对应线清单第 {c[0]} 条，但没人反对它——这是地板，不是线")
                    nums = re.findall(r"\d+", c[4])
                    if nums and int(nums[0]) < 3:
                        warns.append(f"主线需新增重读只有 {nums[0]} 本，撑不起一册，应写成续关")

    # 2 关数
    n = len(stages)
    if n < 6:
        errs.append(f"只有 {n} 关。八本以下拉不出线，先回去分诊")
    elif n < 10:
        warns.append(f"{n} 关偏少。三小时的量约 10–12 关，少于 10 关通常是有节点没拆开")
    elif n > 24:
        errs.append(f"{n} 关超过 24。一天走不完，关卡会退化成摘要")

    total = cjk_len(read(front[0])) if front else 0

    for i, (k, f) in enumerate(stages):
        base = os.path.basename(f)
        txt = read(f)
        this_len = cjk_len(txt)
        total += this_len
        body = re.sub(r"^# .*$", "", txt, count=1, flags=re.M)
        if "〔填〕" in txt:
            errs.append(f"{base} 还有〔填〕槽位没填")
        if this_len < 1500:
            warns.append(f"{base} 只有 {this_len} 字。这是摘要的厚度，不是关卡的厚度（过渡关也要 1500 起）")

        # 3 五段
        for sec in ("问", "读", "判", "接"):
            if not re.search(rf"^##\s*{sec}\s*$", txt, re.M):
                errs.append(f"{base} 缺「## {sec}」段。五段缺一段，这关就不成立")
        if "你的选择" not in txt:
            errs.append(f"{base} 缺答题位（你的选择／理由）。没有作答，这关只是阅读")

        # 4 四选项
        opts = OPT.findall(txt)
        if len(set(opts)) < 4:
            errs.append(f"{base} 只有 {len(set(opts))} 个选项，要 A–D 四个")

        # 5 折叠答案
        if not DETAIL.search(txt):
            errs.append(f"{base} 答案没折叠。答案与题同屏，这一关就白做")

        # 6 三例与三种功能
        marks = sorted({int(x) for x in MARK.findall(txt)})
        if len(marks) < 3:
            warns.append(f"{base} 只有 {len(marks)} 个〔例〕标记，三例律要求三个")
        for fn in ("同向", "边界", "迁移"):
            if fn not in txt:
                warns.append(f"{base} 没有「{fn}」的例子。三个同向例子只算一个")

        # 7 原书锚点
        if not ANCHOR.search(txt):
            errs.append(f"{base} 没有原书锚点（第N章／第N页）。没有坐标，读者只能读你的转述")

        # 8 下一关
        if i < len(stages) - 1 and not NEXT.search(txt):
            warns.append(f"{base} 没有指下一关。台阶断了，读者会停在这里")

        # 9 回钩
        if i > 0 and not CALLBACK.search(body[:400]):
            warns.append(f"{base} 开头没回收上一关。逐关合格，整本仍可能不成路")

        # 11 禁用词
        for w in BANNED:
            if w in txt:
                warns.append(f"{base} 出现「{w}」——把话说到位，别用连接词代替论证")

        # 12 元话语
        for w in META:
            if w in txt:
                warns.append(f"{base} 出现「{w}」——工艺语言出册，读者不该看见")

        # 13 模糊归因
        for sent in re.split(r"[。！？\n]", txt):
            if VAGUE.search(sent) and not SOURCE_HINT.search(sent):
                warns.append(f"{base} 模糊归因：「{sent.strip()[:24]}…」缺书名、年份或页次")

        # 引文回源
        if a.src:
            corpus = ""
            for sp in glob.glob(os.path.join(a.src, "**", "*.txt"), recursive=True):
                try:
                    corpus += read(sp)
                except Exception:
                    pass
            for q in QUOTE.findall(txt):
                q2 = re.sub(r"\s+", "", q)
                if q2 and q2 not in re.sub(r"\s+", "", corpus):
                    warns.append(f"{base} 引文查无出处：「{q[:18]}…」")

    # 10 总字数
    if total > a.limit:
        errs.append(f"正文合计 {total} 字，超过上限 {a.limit}。砍关，别压例子")

    print(f"关数 {n}　正文 {total} 字")
    print(f"错误 {len(errs)} 条")
    for e in errs:
        print(f"- {e}")
    print(f"提醒 {len(warns)} 条")
    for w in warns:
        print(f"- {w}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())