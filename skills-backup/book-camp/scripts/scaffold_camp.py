#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-camp · 开营脚手架

用法:
    python scaffold_camp.py <集训目录> --topic "怎么不被诡辩骗" [--stages 20]
                            [--lead "主线那一句"] [--books 29] [--force]

生成:
    00-路线.md            主线／地板／分裂点／节点表／时间表（全是〔填〕）
    01-第01关.md … NN    每关五段骨架，例子槽位已按〔例1〕〔例2〕〔例3〕摆好
    a1-底本与索引.md      处置表骨架

故意不填内容：空着的地方 check_camp.py 会报，逼你签完再写。
"""

import argparse
import os
import sys

ROUTE = """# {topic} · 路线

## 线清单

| # | 线（一句可被违背的话） | 谁在反对（书名） | 能撑几关 | 需新增重读 |
|---|---|---|---|---|
| 1 | 〔填〕 | 〔填〕 | 〔填〕 | 〔填〕 |
| 2 | 〔填〕 | 〔填〕 | 〔填〕 | 〔填〕 |

谁在反对空着，这条就不是线，是地板。能撑不满六关、或新增重读少于三本，不单独开营，做成续关。

## 这一册走哪条

主线：〔填〕一句可被违背的话，不超过六十个字。

地板：〔填〕这批书都同意的那一句，一句话带过，不展开。

分裂点：
- 〔填〕
- 〔填〕
- 〔填〕

## 这批书怎么走

| 节点 | 关卡 | 一句话 |
|---|---|---|
| 一 | 01–{a} | 〔填〕 |
| 二 | {b}–{c} | 〔填〕 |
| 三 | {d}–{n} | 〔填〕 |

## 今天的时间表

- 约 {w} 千字正文，{n} 关。
- 每关：读 {r} 分钟，答 3 分钟，对答案 2 分钟。
- 纸书慢读：每关"读"段标出的那几页，合计约 {p} 千字。

## 怎么用这本

先做关，再看答案。答案折叠着，翻早了，这一关就白做。

答错的关，回"读"段标出的那一处重读，不要直接看下一关——下一关要用这一关的答案。
"""

STAGE = """# 第 {k:02d} 关 · 〔填〕一句判断，不是名词短语

## 问

〔填〕一句问句，问判断不问记忆。

A. 〔填〕正确项
B. 〔填〕似是而非，错在一个限定词
C. 〔填〕似是而非，错在另一个限定词
D. 〔填〕多数人的直觉，方向相反

你的选择：＿＿　理由（一句）：＿＿

## 读

**〔书名〕**，第 〔N〕 章，约 〔X〕 千字。（纸书第 〔N〕 页）

盯住：〔填〕读的时候注意哪一处，一句话。

## 判

<details class="ans"><summary>答案与判断</summary>

正确项：〔A〕。为什么：〔填〕两三句，必须咬住那个限定词。

B 错在〔限定词一〕；C 错在〔限定词二〕；D 是相反的直觉，它在〔条件〕下才对。

〔例1〕同向：〔填〕它常发生。

〔例2〕边界：〔填〕它在这里失效。

〔例3〕迁移：〔填〕换一个领域仍成立。

</details>

## 接

下一关要问的是：〔填〕一句问句。它取决于你刚才选的那一个。
"""

INDEX = """# 底本与索引

## 处置表

| # | 书 | 线 | 处置 | 理由 | 进索引的判断 |
|---|---|---|---|---|---|
| 1 | 〔填〕 | 一 | 读 | 〔填〕 | — |
| 2 | 〔填〕 | 一 | 摘 | 〔填〕 | 〔填〕 |
| 3 | 〔填〕 | 一 | 跳 | 〔填〕 | — |

## 没答完的问题

- 〔填〕——下一批去哪类书里找答案。

## 下一次的钩子

〔填〕如果下一批还是这个主题，先补哪一块。
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--topic", default="未命名主题")
    ap.add_argument("--stages", type=int, default=20)
    ap.add_argument("--lead", default="")
    ap.add_argument("--books", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    n = max(6, min(24, a.stages))
    d = a.directory
    os.makedirs(d, exist_ok=True)

    def write(name, text):
        p = os.path.join(d, name)
        if os.path.exists(p) and not a.force:
            print(f"跳过已存在：{name}（要覆盖加 --force）")
            return
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"写入 {name}")

    a1 = max(1, n // 3)
    b, c = a1 + 1, max(a1 + 1, (2 * n) // 3)
    dd = c + 1 if c < n else c
    route = ROUTE.format(topic=a.topic, n=n, a=a1, b=b, c=c, d=dd,
                         w=round(n * 4.2), r=12, p=round(n * 1.2))
    if a.lead:
        route = route.replace("主线：〔填〕一句可被违背的话，不超过六十个字。",
                              f"主线：{a.lead}")
    write("00-路线.md", route)

    for k in range(1, n + 1):
        write(f"{k:02d}-第{k:02d}关.md", STAGE.format(k=k))

    write("a1-底本与索引.md", INDEX)
    print(f"\n开好了：{d}　{n} 关。主线没填之前不要动笔——check_camp.py 会一直报。")


if __name__ == "__main__":
    main()