# book 四件套：回写规则

`book-distill`（拆书）、`book-merge`（合书）、`book-audit`（审稿）是一套，不是三个独立技能：
`book-audit` 的 `references/standard.md` 就是判据主文件，`references/form-brief.md` 同时被写书两边引用，
`audit_html.py`／`visual_scan.py`／`regress.py`／`dup_scan.py` 是三个技能共用的验收工具。
所以**一起同步、一起提交**，不许单放一份——单放的后果是"审稿用新标准、写书用旧愿望"，五本书那个月就是这么坏掉的。

`book-camp`（主题集训）是第四本：把一天的一批同主题书编成十二到二十四关的答题手册。它自带 `assets/` 与 `scripts/`，不与其他三本共享文件，但五律与 `book-distill` 同源，所以跟着同一个脚本、同一次提交走——单放它会漏掉五律的同步。

## 两处位置

| 角色 | 路径 |
| --- | --- |
| 总本（这个仓库） | `D:\Wu\skills-backup\{book-distill,book-merge,book-audit,book-camp}` |
| 运行副本（豆包本地技能根） | `C:\Users\xyh\.agents\skills\{book-distill,book-merge,book-audit,book-camp}` |

## 四条命令

```powershell
$s = "D:\Wu\skills-backup\sync_book_skills.ps1"
& $s            # 只报告：文件数、只在总本的、只在运行的、内容不同的
& $s -Push      # 总本 → 运行副本（镜像，会删掉运行副本里多出来的文件）
& $s -Pull      # 运行副本 → 总本
& $s -Backup    # 三个技能打一个 zip 进 _archive，文件名带时间
& $s -Push -Force   # 明知目标侧有该删的文件，强行镜像
```

**方向先想清，再按回车。** `-Push`/`-Pull` 都是镜像，会删掉目标侧多出来的文件。2026-12-08 就踩过一次：新写的 `header_scan.py` 只在运行副本里，总本还没收到就 `-Push`，脚本把它当多余文件删了，只好重写一遍。现在脚本会先查"只在目标侧"的文件，有就停下并列出清单——**看到这条拦截不要直接加 `-Force`**，先想清楚那是新文件还是真该删。

**铁律：改完运行副本要 `-Pull` 收回总本；改完总本要 `-Push` 发出去。只往下发不往回写，总本会退化成没人用的旧备份。两边都动过，先跑一次不带参数的对账，看清差异再决定方向。**

## 这个仓库里还管着什么

- `references/standard.md` 是 `D:\Book\history&&eco\书稿质量标准.md` 的副本，**主文件在书稿那一侧**。改判据先改主文件，改完 `Copy-Item` 覆盖过来，再 `-Push`。
- `references/form-brief.md` 主文件在 `book-audit\references\`，两份副本在 `book-distill\references\` 与 `book-merge\references\`，三份必须同源。
- `build_html.py`（拆书模板）与 `assets\style.css` + `assets\build_book.py`（合书模板）共用同一组版式数字，见标准 16.5；改一边必须改另一边。
- 派生脚本 `to_epub.py`／`to_pdf.py`／`quote_check.py` 在两个技能里各存一份，同源，改一处要同步另一处。

## 提交习惯

一次提交只做一件事，提交信息写清"改了什么 + 为什么"，例如：

```
book-audit: 新增 regress.py / dup_scan.py，审稿从全量改为差量
book-distill: 模板按标准 5.x 收口（版心由行长反推、字号 8 级、目录块级）
```
## 未决（2026-12-08 收尾时登记，别忘）

1. **版式数字要定唯一一套**。五个成品现在是 566/568/596 + 容器 600、字号 6–7 种（另一套构建器生成的）；本书技能模板是 527 版心 / 583 容器 / 8 级字号（由 17px × 31 字反推）。两套都在合格线内，但不能并存——否则今天重建一个样、明天另一个样，审稿也说不清按哪套判。定了以后五本统一重建一次。
2. **`visual_scan.py` 的目录判据**：块级目录仍被报"行内连排、页码 False"，因为 HTML 母版不排页码。两条路选一：把章序号认作页码占位，或在标准里写明"页码只存在于派生 PDF，母版不判页码"。
3. **合书的引文体例**：《日常论证》662 处引号里只有 5 处带可核查出处（《逻辑学要义》571 处 / 3 处）。`header_scan`、`quote_check` 都已按这个现状调好口径，但"要不要给关键引文补到「作者《书名》」一级"是内容决策，尚未定。
4. **页眉碎片规则只有合成样本验证过**（4 处删对、4 种正常搭配不动、三本真稿 0 误报）。真实 OCR 脏稿第一次遇到时，先不带 `--fix` 跑一遍看报告，再决定删。
