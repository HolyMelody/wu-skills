# ocr-lowload 更新日志

版本史自 v2.6.0 起固化在本文件内（此前散落在会话记忆里，换机会丢——dao-skill 评估指出的规范缺口）。

## 2.8.2 — 四副本改回独立安装，双向回写
- 撤销 2.8.1 的 junction 单点：四个客户端各装独立实体副本，总本在 `D:\Wu\skills-backup\ocr-lowload`。
- `sync_skill.ps1` 重写为双向对账：`-Sync` 先看谁版本高、把那份回写总本，再分发到其余副本；`-Pull -From` 指定覆盖方向；`-Push` 单向分发；`-Backup` 总本快照保留 10 份。
- 冲突处理：同版本号但文件内容不同 → 拒绝合并并列出差异文件，一个文件都不改。版本号是唯一仲裁依据，改内容必须抬版本。
- `history.jsonl` 每次同步做四份并集去重（187 条），分发不会覆盖别的客户端的记录。
- 覆盖前自动备份：总本回写前 `prepull-*.zip`，各副本分发前 `prepush-<副本>-*.zip`。
- 文档：`回写规则.md`、`README-回写规则.md` 改写为「独立安装 + 双向回写」；SKILL.md 红线说明改为回写+抬版本+`-Sync`。

## 2.8.1 — 四副本单点化（同日回退）
- 本机四个客户端（DoubaoWork / .workbuddy / .workbuddy-ai / Devin）改为指向 `D:\Wu\skills-backup\ocr-lowload` 的目录 junction，只保留一份实体。此前四份已分叉到 2.6.1 / 2.7.1。
- 合并四份 `history.jsonl`（41 / 141 / 146 行 → 去重 187 条）。运行时文件从此只有一份，多实例并发追加，单行不撕开。
- `sync_skill.ps1` 改为单点管理：`-Status` 查四个入口、`-Verify` 比哈希、`-Backup` 压快照（保留 10 份）、`-Repair` 把被拷成实体目录的入口改回 junction。`-Snapshot` / `-Deploy` 保留但会说明不再需要。
- 快照存 `D:\Wu\skills-backup\_archive\ocr-lowload-<时间>.zip`（约 140KB）；单点化前的四份实体副本归档在 `prelink-*`，仅作回滚。
- 文档：`回写规则.md` 改写为「单点 + 快照」模型；总目录新增 `README-回写规则.md`。

## 2.8.0 — 识别之后：三层对账 + 资产库 + 多副本同步
- 新增 `structure_check.py`：结构对账（纯文本、零 CPU）。书签标题逐条对成稿、每页汉字数与中位数比找薄页（整页丢失）、页界断段统计、圈码/`[^n]`/页码残留。`--stitch` 出连读合并副本（页码标记保留在段中间）。薄页进 `assess()` 判 fix，触发定点重修；结构缺条不进 bad（那是装配问题，能修）。
- 新增 `crosscheck.py`：双引擎逐句 diff。同一页渲一次图、Tesseract 与 RapidOCR 各识别一次，分「替换 / 只在 A / 只在 B」三类，算分歧率并定位可疑页。认识依据：两引擎错法不重叠，分歧处即高概率错处；「RapidOCR 独有 40 字以上」多半是 Tesseract 整段漏收——本地指标看不见。默认不做，`--crosscheck 12-14` 点名抽查。
- 新增 `qa_scan.py` + `references/形近字对照.md`：词表驱动扫「像字不是字」（自已/问題/鲁讯/钱锤书/深人…），只出带页码候选行，**不自动替换**。表分三层：高精度讹字、形近对（人工复核用）、按扫描源记的坑。
- 新增 `library.py` + `D:/Wu/ocr-library`：资产库。第零步先 `check`（sha256/ISBN/书名），命中 ok 直接复用，省的是整小时烤机；`record` 记页数/引擎/分歧率/耗时/判级；`source` 存按扫描源聚合的版式档案（dpi/psm/分栏/页码偏移）。库放 skill 外，skill 只带 schema 与脚本。
- 新增 `sync_skill.ps1` 与 `D:\Wu\skills-backup\ocr-lowload`：本机四份副本（DoubaoWork / .workbuddy / .workbuddy-ai / Devin）统一回写。`-Snapshot` 当前副本→备份，`-Deploy` 备份→各客户端，`-Status` 查版本与哈希差异。history.jsonl 等运行时文件不参与同步。
- 修正：纯文字层英文书不再误报「拉丁行占比偏高」（原条件未判 ocr_pages）；`library` 的 has_text_layer 改按非空白字符数判，不再用汉字数（英文书会全判 false）。
- SKILL.md：第零步加「先查自己的库」；新增「识别之后：三层对账」章节；工作流扩到 7 步；脚本表与参考文档补齐；红线加 4 条（不整本 crosscheck、不批量替换、不登记残稿、不回写备份）。

## 2.7.1 — 格式穷举 + TXT 抽检
- 「第零步」把"找电子版"从三个格式扩成五档穷举表：A 纯文本（TXT/MD/HTML/TeX/CSV）、A 结构化电子书（EPUB/MOBI/AZW3/AZW/FB2/LIT/PDB/KFX/LRF）、B 办公文档（DOCX/DOC/RTF/ODT/WPS/Pages）、B 带文字层 PDF（强调扩展名不等于文字层，必须抽样验证）、C 可提文字的容器（DjVu/CHM/XPS）、D 纯图片（图片 PDF/JPG/PNG/TIFF/CBZ/CBR）、E 加密私有（DRM，直接跳过）。
- 搜索要求多关键词 + 多 `--ext` 一次带全，别只搜 epub。
- 新增 TXT 抽检三条（字数规模、章节条数、随机翻 5 处查乱码与典型 OCR 错字），任一项不过就当没有。
- 补格式转换兜底：pandoc、calibre `ebook-convert`、7z。

## 2.7.0 — 第零步：先找电子书，别急着 OCR
- SKILL.md 新增「第零步」硬性前置：先查 Z-Library（`zlib search`，域名不通先 `zlib doctor`）与通用搜索，找 EPUB/MOBI/AZW3 或带文字层 PDF；**必须确认能真的拿到文件**才算"有"，搜到条目不算。
- 拿不到才 OCR；下不了就列出书名/格式/出处请用户自己下。
- 版本必须对得上（卷次、版次、出版社），换版本要在 md 头部 `method` 与交付说明里写明。
- 工作流加第 0 步，红线加两条（不许跳过第零步、不许用"搜到条目"冒充"找到电子版"）。
- 来源案例：三卷本 582/671/680 页扫描件原本需约 4 小时 OCR，改用 Z-Library 的 EPUB 后 3 分钟完成，字数 32.3/37.4/37.2 万，零 CPU 占用。

## 2.6.0 — 环境自举 + 工具雷达
- 新增 `scripts/bootstrap.py`：换机第一步，检测缺什么（依赖/引擎/语言包/温度源/指纹），`--fix` 自动装能自动的；需要管理员权限的步骤逐条写给用户，绝不假装成功。
- SKILL.md 新增「工具雷达」四步：同页基准对比 → 实测 CPU 足迹 → 用户确认才装 → 接入后记录。
- 修正：本机 RapidOCR 是 Umi-OCR 附带的 RapidOCR-json.exe 子进程，非 pip 包；tessdata 位置以 config paths 为准。

## 2.5.0 — 换机自适应 + 经验自成长
- 机器指纹校验：换机告警，不静默沿用旧档位曲线。
- 引擎路径兜底：配置路径失效时探测 PATH 与常见位置。
- `doctor.py --calibrate`：实测新机器占用曲线反推档位，只打印不写入，`--write` 才落盘（先备份 .bak）。
- 经验闭环：`references/经验日志.md`，顺利不写、新经验强制标 [未核验]、程序驱动核验；客观指标落 `history.jsonl`。

## 2.4.1 — 多 agent 并行核分区
- 启动时扫描其他 ocr_lowload 实例钉住的核，自动避开（空闲核不足则退回重叠+闸门兜底）。
- 多实例安全的原因澄清：闸门采样整机占用/温度，多实例自发共享 75% 预算。

## 2.4.0 — 正式接入三处并发修复（源自另一 agent 的批量实战）
- `run_pinned` 核号语义修正：原 `cpus[:1]` 把所有 worker 钉同一核，实测慢 2.2 倍。
- 慢引擎队列：深度 `max(16, workers*8)`；`_put_with_retry` 同页重试，用"等待期间是否有新结果"区分慢与真卡死，不丢页。
- dpi 决策 `choose_dpi()`：下限 min_dpi=200（128dpi 中文只出 3 行残句）；宁可超宽不进崩坏区。
- 文档修正：亲和性对 RapidOCR 无效（单进程 16 线程 390% CPU），推翻旧结论。

## 2.3.0 — 无人值守闭环
- `assess()` 四级判级 ok/fix/bad/incomplete（判据可解释）。
- `_repair()` 自修两轮：RapidOCR → dpi400+psm4，修后更差则回滚 jsonl。
- 修两个静默丢正文 bug：`--pages` 复跑被缓存跳过；文字层页不落 jsonl 导致复跑后正文空白。
- 批量：温度源前置检查（不可用自动并发减半）、跨批次总账、OCR_BATCH_REPORT.md 结论置顶。

## 2.2.0 — 目录批量 + 质量分诊
- 闸门/热量/墙钟跨文件延续（否则批量等于连续烧十几个小时）。
- 质量分诊：可疑页定位到文件+页码，给定点复跑命令。

## 2.1.0 — 文档对齐
- 对照 cangjie-skill 结构修正 5 处文档矛盾。

## 2.0.0 — 温度治理
- 起因：三次 Kernel-Power 41 断电（过热保护）。
- `thermal.py`（LHM HTTP 温度源）、`power_limit.py`（80% 功耗墙）、四道闸（温度/占用/负载预算/墙钟）。
- 散热诊断：`thermal_diag.py` 证明散热正常、系功耗墙锁频，推翻"散热退化"误判。

## 1.x — 初版
- `ocr_lowload.py` 主流水线（文字层直取 → 引擎路由 → 低并发 OCR → Markdown）与 `doctor.py` 自检。
