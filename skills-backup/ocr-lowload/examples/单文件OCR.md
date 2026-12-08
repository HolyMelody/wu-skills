# 示例 1：单文件 OCR（含正文有文字层的书）

**用户**："把 D:/书/深度学习.pdf 转成 Markdown，别把电脑跑热了。"

**agent 期望行为**：

1. 加载本 skill，先跑 `--dry-run` 看方案：

```bash
python ocr_lowload.py "D:/书/深度学习.pdf" "D:/书/深度学习.md" --dry-run
```

2. dry-run 报告显示 320 页中 280 页有文字层 → 方案：文字层直取 + 40 页 Tesseract OCR，预计 3 分钟。**直接跑，不问用户确认**（低占用方案已安全）。
3. 结束打印质量摘要；若出现可疑页，程序自动走自修（RapidOCR → dpi400），修完给判级。
4. 最后报告：完成判级、每页 `<!-- PDF 第 N 页 -->` 可回溯。

**失败信号**：中途温度闸门触发 >5 次、判级为 bad、或 markdown 正文为空——此时按 SKILL.md 排障表查，并在 `references/经验日志.md` 记一条 [未核验] 经验。

**不期望的行为**：绕过脚本裸调 tesseract/RapidOCR-json（PATH 里没有）；把并发调到 5 以上；因文字层多就跳过验收。
