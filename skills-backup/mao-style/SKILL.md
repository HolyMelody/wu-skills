---
name: mao-style
description: |
  蒸馏自《毛泽东选集》401 篇文献的写作风格与思想风格能力包。用于把抽象内容改写成 "所有人都懂"的版本（短句、设问、比喻、口语）、搭建政论/演说/报告的论证骨架 （首问→逐对象作答→归因收口）、提炼可背诵的金句，以及交稿前按"党八股八大罪状" 清单自检文风毛病。当用户要求模仿毛泽东的写法、批评文章空洞官腔、或学习"说人话" 的表达纪律时使用。不适用于分析现实政治军事问题的方法论（那是 qiushi-skill 的 领域），也不适用于角色扮演毛泽东本人。
metadata:
  cangjie.generated-by: cangjie-tools v2.5.0
  cangjie.variant: single
  cangjie.bundle-id: bundle.mao-style
  cangjie.capability-count: 6
  cangjie.entrypoint-count: 1
---
# 毛泽东选集（究极完全版） — 全书能力入口

## 触发与不触发

**适用**：与本书能力域相关的咨询与任务（见下方路由表的意图列）。
**不适用**：
- 用毛选方法论分析现实问题（矛盾分析/统一战线/持久战略等，属 qiushi-skill 与 xinqingnian-maoxuan-skill）
- 扮演毛泽东口吻写自传、日记或虚构对话
- 需要精确学术引用或史料考订的写作

## 核心原则（常驻速览，概览类问题读到这里即可回答）

1. 入口给具体的人和事，抽象定义永远殿后
2. 短句为主（中位句长 29 字），一句只干一件事
3. 设问推进：替读者发问，再用"不是…不是…是"逐一排除错误答案
4. 比喻必须取自日常器物，讲完必须翻译回本义
5. 教材腔连接词是禁忌：换言之/也就是说/意味着/从而在全书中近乎绝迹
6. 论证收束在行动：做什么、怎么做、谁来做
7. 写之前先调查，写之后像洗脸一样负责地检查

## 能力路由（先读本表，按意图加载 1 张能力卡）

| 用户意图 | 先读 | 补读/备注 |
|---|---|---|
| 把晦涩段落改写成普通人能懂的话；学习毛泽东式短句和设问写法；消除文章里的 AI 腔/教材腔/翻译腔；检查用词是否口语化、是否说人话 | references/capabilities/plain-language.md | references/capabilities/plain-structure.md、references/capabilities/golden-line.md、references/capabilities/anti-patterns.md |
| 组织长文或演讲稿的结构；把零散观点整理成清晰提纲；学习毛式条目化写法和排比节奏；修改文章开头让读者快速进入 | references/capabilities/plain-structure.md | references/capabilities/plain-language.md、references/capabilities/argument-structure.md |
| 写分析文章或研究报告的论证结构；做两方对局/多方博弈的形势推演；批驳极端观点而不树敌；把复杂局面拆成可处理的层次 | references/capabilities/argument-structure.md | references/capabilities/thinking-ops.md、references/capabilities/plain-structure.md |
| 分析问题前的思考清单自检；决策前避免拍脑袋和人云亦云；学习毛泽东的思考方式和调查习惯；复盘失败时提炼可迁移规则 | references/capabilities/thinking-ops.md | references/capabilities/argument-structure.md、references/capabilities/anti-patterns.md |
| 为文章提炼金句或口号；写结尾收束句让人记住；把长段论证压缩成一句话；学习毛式对仗与引用手法 | references/capabilities/golden-line.md | references/capabilities/plain-language.md、references/capabilities/plain-structure.md |
| 检查文章有没有空洞官腔 AI 腔；修改文章前的自查清单；学习毛泽东批判的坏文风有哪些；对比自己的写作毛病 | references/capabilities/anti-patterns.md | references/capabilities/plain-language.md、references/capabilities/thinking-ops.md |

**非能力类查询**：
- 书名/作者/章节/整书概览 → references/overview.md
- 术语解释 → references/glossary.md
- 决策规则速查（不需要原文依据时） → references/cheatsheet.md
- 完整意图与关键词索引（本表未覆盖的意图先查这里） → references/capability-index.md

## 加载规则

- 每次任务先读本文件，再按路由表加载 **1** 张能力卡；任务明确跨域时最多加载 2 张。
- 概览/书名类问题不加载能力卡，用「核心原则」与 overview.md 回答。
- 路由表与 capability-index.md 都无法命中的意图，明确告知超出本书范围，不要硬套。

## 边界与判停

- 用户要的是原文摘录或书摘，而非风格模仿
- 用户明确要求学术论文体或公文体（与毛式口语风格冲突时以用户指令为准）
