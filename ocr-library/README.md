# OCR 资产库

`catalog.jsonl` 一书一行；`sources/` 是按扫描源聚合的版式档案；`glossary/` 是专名表。

规则：

1. 只有 `ok`（必要时 `fix`）的产物进「可复用」档；`bad` / `incomplete` 只登记、不推荐，避免下次命中残稿。
2. 同一 hash 重复 record 只更新字段，不新增行。
3. 这份库不随 skill 备份走，单独按需备份（体积会很大）。
4. 第零步先 `library.py check`，命中就直接用，不要再 OCR。
