# skills-backup 说明（最终版：四份独立 + 双向回写）

这个文件夹是**总本**所在地，不是唯一的运行副本。

## ocr-lowload

规则文件：`D:\Wu\skills-backup\ocr-lowload\回写规则.md`

五处位置：

| 角色 | 路径 |
| --- | --- |
| 总本 | `D:\Wu\skills-backup\ocr-lowload` |
| DoubaoWork | `C:\Users\xyh\DoubaoWork\skills\ocr-lowload` |
| workbuddy | `C:\Users\xyh\.workbuddy\skills\ocr-lowload` |
| workbuddy-ai | `C:\Users\xyh\.workbuddy-ai\skills\ocr-lowload` |
| Devin | `C:\Users\xyh\AppData\Roaming\Devin\skills\ocr-lowload` |

```powershell
$s = "D:\Wu\skills-backup\ocr-lowload\scripts\sync_skill.ps1"
& $s                     # 五处状态（版本 / 文件数 / 与总本差异）
& $s -Sync               # 双向对账：新的进总本，再分发；同版本不同内容报冲突
& $s -Pull -From Devin   # 指定某份覆盖总本，再分发
& $s -Push               # 总本覆盖四份
& $s -Backup             # 总本快照，保留 10 份
& $s -List               # 现有 zip
```

**铁律：改完任何一份都要 `-Sync` 或 `-Pull -From <名字>`；总本改了要 `-Push`。只往下发、不往回写，总本会退化成没人用的旧备份。**

## 其它 skill

本目录下其它文件夹（`zlib-main`、`self-study` 等）仍是各自项目的备份副本。新增 skill 时照 ocr-lowload 的做法办：

1. 定一处总本（`D:\Wu\skills-backup\<skill-name>\`）；
2. 各客户端装独立实体副本；
3. 写一份 `<skill-name>\回写规则.md`：总本在哪、四份在哪、冲突怎么解；
4. 复制一份 `ocr-lowload\scripts\sync_skill.ps1` 改路径表，改名 `sync_skill.ps1` 放进该 skill 的 `scripts\`；
5. 定期 `-Backup`。

不要靠「多份副本互相备份」当同步机制——副本不会告诉你它落后了，只会静默分叉。