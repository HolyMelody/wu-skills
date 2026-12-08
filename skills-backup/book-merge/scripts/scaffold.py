# -*- coding: utf-8 -*-
"""scaffold.py（合书线）—— 多底本合书，一条命令把十几件套摆好。

合书与拆书不一样：拆书是"读完一本再讲"，合书是"几本底本对着一张对齐表拼成一本"。
所以骨架里除章节外，必须有底本清单、对齐表、底本.txt 三样——它们是合书能立起来的地基，
过去每次都要手打，打完还要被 check_book.py 追问一遍字段。

用法：
    python scaffold.py <新书目录> --title "书名" --volumes "书名甲,书名乙,书名丙" --chapters 8

生成（已存在一律不覆盖）：
    00-怎么读.md   卷首：这本书想教什么、按什么顺序读
    00a-form.md    成书愿景五格（故意留空，check.py 不通过）
    01..08-x.md    正文章（`# ` 章名，`## ` 小节，引文随文标说话人）
    09-速查.md     一页速查表
    10-术语.md     术语表
    11-底本.md     每本底本的分工与取舍
    对齐表.md      同一问题，几本底本各怎么说
    底本.txt       底本清单（一行一本，供 extract.py / check_book.py 用）
"""
import argparse
import os

FORM = """# 成书愿景（不发布）

> 照抄模板等于没签。五格都要写成这一本自己的话。

## 愿景

〔填一句：这本书宁可____，也要____。〕

## 读者与场景

〔填一个人：在哪读、一次读多久、读到哪一页会放下〕

## 自由区

- 〔填一处放手的地方〕（约束：〔填〕）
- 〔填第二处〕（约束：〔填〕）
- 〔填第三处〕（约束：〔填〕）

## 硬线

- 〔填一条不能破的，挂判据编号〕
- 〔填第二条〕

## 参照

〔填具体样本：哪本书、哪个版本、哪张图〕
"""

FRONT = """# 怎么读这一本

〔300–500 字：这本书把哪几本底本摆在一起、为什么值得摆在一起、按什么顺序读、哪几章可以跳。〕

## 这本书只想教会一件事

〔一句话。〕

## 三条读法

- 快读：〔〕
- 通读：〔〕
- 查证：〔〕
"""

CH = """# 第 {n} 章 〔章名〕

> 本章要回答：〔一句话问题〕。底本分工：〔哪本给框架、哪本给例子、哪本给反例〕。

## 一、〔小节名〕

〔机制：为什么是这样，拆到能被反驳。〕

### 〔例〕

〔一个具体到人名、年份的例子。引文随文标说话人，不加引号转述与作者判断分开。〕

## 二、〔小节名〕

〔展开。〕

### 〔误〕

〔常见错说法是什么，错在哪。标〔误〕处是供对照，不是主张。〕

## 三、这一章的判断

〔一句可带走的话，回到全书主线。〕
"""

QUICK = """# 速查

| 情形 | 怎么判断 | 常见错法 |
|---|---|---|
| 〔〕 | 〔〕 | 〔〕 |
"""

TERMS = """# 术语

| 术语 | 一句人话 | 易混成 |
|---|---|---|
| 〔〕 | 〔〕 | 〔〕 |
"""

SRC = """# 底本

## 分工

| 底本 | 作者 | 在本书里管什么 | 不采用的部分 |
|---|---|---|---|
| 〔〕 | 〔〕 | 〔〕 | 〔〕 |

## 取舍

〔为什么是这几本，为什么不是那几本更全的。三句以内。〕
"""

ALIGN = """# 对齐表

> 同一问题，几本底本各怎么说。差异不调和，摆出来。

| 问题 | {v1} | {v2} | 本书取谁 | 理由 |
|---|---|---|---|---|
| 〔〕 | 〔〕 | 〔〕 | 〔〕 | 〔〕 |
"""


def w(path, text):
    if os.path.exists(path):
        print("跳过（已存在）:", os.path.basename(path))
        return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def main():
    ap = argparse.ArgumentParser(description="合书骨架")
    ap.add_argument("directory")
    ap.add_argument("--title", default="〔书名〕")
    ap.add_argument("--volumes", default="〔底本甲〕,〔底本乙〕")
    ap.add_argument("--chapters", type=int, default=8)
    ap.add_argument("--skeleton", type=int, default=3, help="前几章给完整三段式，其余给简式")
    a = ap.parse_args()

    vols = [v.strip() for v in a.volumes.split(",") if v.strip()]
    d = a.directory
    os.makedirs(d, exist_ok=True)
    made = []

    if w(os.path.join(d, "00a-form.md"), FORM):
        made.append("00a-form.md")
    if w(os.path.join(d, "00-怎么读.md"), FRONT):
        made.append("00-怎么读.md")

    for i in range(1, a.chapters + 1):
        name = "%02d-〔章名〕.md" % i
        body = CH.format(n=i) if i <= a.skeleton else (
            "# 第 %d 章 〔章名〕\n\n## 一、〔小节名〕\n\n〔机制一句，例子一个。〕\n\n## 二、这一章的判断\n\n〔一句可带走的话。〕\n" % i)
        if w(os.path.join(d, name), body):
            made.append(name)

    for name, text in (("09-速查.md", QUICK), ("10-术语.md", TERMS), ("11-底本.md", SRC)):
        if w(os.path.join(d, name), text):
            made.append(name)
    if w(os.path.join(d, "对齐表.md"), ALIGN.format(
            v1=vols[0], v2=vols[1] if len(vols) > 1 else "〔底本乙〕")):
        made.append("对齐表.md")
    if w(os.path.join(d, "底本.txt"), "\n".join(vols) + "\n"):
        made.append("底本.txt")

    print("建好 %d 件 → %s" % (len(made), d))
    print("下一步：填 00a-form.md → python assets/build_book.py \"%s\" out.html --title \"%s\" "
          "--subtitle \"副题\" --edition \"底本：%s\"" % (d, a.title, "、".join(vols)))


if __name__ == "__main__":
    main()