# sync_skill.ps1 — ocr-lowload 多副本管理（各自独立安装 + 双向回流）
#
# 这台机器上有四份 ocr-lowload，各自是独立实体目录，被不同客户端加载：
#
#   C:\Users\xyh\DoubaoWork\skills\ocr-lowload
#   C:\Users\xyh\.workbuddy\skills\ocr-lowload        （.workbuddy 自身指向 E:\AppData\.workbuddy）
#   C:\Users\xyh\.workbuddy-ai\skills\ocr-lowload
#   C:\Users\xyh\AppData\Roaming\Devin\skills\ocr-lowload
#
# 另有总本（master）：D:\Wu\skills-backup\ocr-lowload
#
# 规则两条，缺一不可：
#   1) **改完任何一份，回写总本**：.\sync_skill.ps1 -Pull -From Devin
#   2) **总本更新了，分发给其余副本**：.\sync_skill.ps1 -Push
#   日常只跑 .\sync_skill.ps1 -Sync 即可：它先看谁更新，新的进总本，再统一发出去。
#
# 参数：
#   -Status            看五处（4 副本 + 总本）的版本、文件数、与总本的差异文件数
#   -Sync              双向对账：新版本进总本 → 再分发；同版本但内容不同则报冲突、不改任何文件
#   -Pull -From <名字> 指定从某副本回写总本（名字见 -Status 表格）
#   -Push              总本 → 全部副本（先给旧副本打 zip 备份；缺失的副本直接重建）
#   -Backup            给总本打快照，保留最近 $Keep 份
#   -List              列出所有 zip（快照 / prepull / prepush）
#
# history.jsonl 特殊处理：四份各写各的历史，每次 -Sync/-Pull/-Push 都会并集去重后回写总本再分发，
# 所以不会丢记录，也不会因为分发把别人的记录覆盖掉。

param(
    [switch]$Status,
    [switch]$Sync,
    [switch]$Pull,
    [string]$From,
    [switch]$Push,
    [switch]$Backup,
    [switch]$List,
    [int]$Keep = 10
)

$ErrorActionPreference = 'Stop'
$Master = 'D:\Wu\skills-backup\ocr-lowload'
$Arch   = 'D:\Wu\skills-backup\_archive'
$Copies = [ordered]@{
    'DoubaoWork'   = 'C:\Users\xyh\DoubaoWork\skills\ocr-lowload'
    'workbuddy'    = 'C:\Users\xyh\.workbuddy\skills\ocr-lowload'
    'workbuddy-ai' = 'C:\Users\xyh\.workbuddy-ai\skills\ocr-lowload'
    'Devin'        = 'C:\Users\xyh\AppData\Roaming\Devin\skills\ocr-lowload'
}

function Get-Ver([string]$root) {
    $p = Join-Path $root 'SKILL.md'
    if (-not (Test-Path -LiteralPath $p)) { return [version]'0.0.0' }
    $m = Select-String -LiteralPath $p -Pattern '^\s*version:\s*"([^"]+)"' | Select-Object -First 1
    if (-not $m) { return [version]'0.0.0' }
    try { return [version]$m.Matches[0].Groups[1].Value } catch { return [version]'0.0.0' }
}

function Get-Manifest([string]$root) {
    $h = @{}
    if (-not (Test-Path -LiteralPath $root)) { return $h }
    Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\__pycache__\\' -and $_.Name -ne 'history.jsonl' } |
        ForEach-Object {
            $rel = $_.FullName.Substring($root.Length).TrimStart('\')
            $h[$rel] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
        }
    return $h
}

function Compare-Manifest($a, $b) {
    # 返回 $b 相对 $a 的差异文件（新增/缺失/内容不同）
    $diff = @()
    foreach ($k in $a.Keys) {
        if (-not $b.ContainsKey($k)) { $diff += "缺 $k" }
        elseif ($a[$k] -ne $b[$k]) { $diff += "异 $k" }
    }
    foreach ($k in $b.Keys) { if (-not $a.ContainsKey($k)) { $diff += "多 $k" } }
    return $diff
}

function Merge-History {
    $seen = [System.Collections.Generic.HashSet[string]]::new()
    $out  = [System.Collections.Generic.List[string]]::new()
    $files = @((Join-Path $Master 'history.jsonl')) + ($Copies.Keys | ForEach-Object { Join-Path $Copies[$_] 'history.jsonl' })
    foreach ($f in $files) {
        if (-not (Test-Path -LiteralPath $f)) { continue }
        foreach ($line in [System.IO.File]::ReadAllLines($f)) {
            if ([string]::IsNullOrWhiteSpace($line)) { continue }
            if ($seen.Add($line.Trim())) { $out.Add($line.Trim()) }
        }
    }
    if ($out.Count -gt 0) {
        [System.IO.File]::WriteAllLines((Join-Path $Master 'history.jsonl'), $out, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host ("  历史合并：{0} 条" -f $out.Count)
    }
}

function Backup-Root([string]$root, [string]$tag) {
    if (-not (Test-Path -LiteralPath $root)) { return }
    New-Item -ItemType Directory -Path $Arch -Force | Out-Null
    $zip = Join-Path $Arch ("{0}-{1}.zip" -f $tag, (Get-Date -Format 'yyyyMMdd-HHmmss'))
    Compress-Archive -LiteralPath $root -DestinationPath $zip -Force -ErrorAction SilentlyContinue
    Write-Host ("  备份 {0} → {1}" -f (Split-Path $root -Leaf), (Split-Path $zip -Leaf))
}

function Copy-Root([string]$src, [string]$dst) {
    if (-not (Test-Path -LiteralPath $dst)) { New-Item -ItemType Directory -Path $dst -Force | Out-Null }
    robocopy $src $dst /MIR /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败（$LASTEXITCODE）：$src → $dst" }
    $global:LASTEXITCODE = 0   # robocopy 用 1~7 表示「有文件被复制」，不是错误；别让它污染脚本退出码
}

function Do-Status {
    Write-Host "`nocr-lowload 五处状态" -ForegroundColor Cyan
    $mf = Get-Manifest $Master
    $mv = Get-Ver $Master
    Write-Host ("  总本 {0}  v{1}  {2} 文件" -f $Master, $mv, $mf.Count)
    Write-Host ""
    Write-Host ("  {0,-13} {1,-8} {2,-6} {3}" -f '副本', '版本', '文件', '与总本差异')
    foreach ($k in $Copies.Keys) {
        $p = $Copies[$k]
        if (-not (Test-Path -LiteralPath $p)) {
            Write-Host ("  {0,-13} {1,-8} {2,-6} 缺失" -f $k, '-', '-') -ForegroundColor Red
            continue
        }
        $cf = Get-Manifest $p
        $d  = Compare-Manifest $mf $cf
        $cv = Get-Ver $p
        $color = if ($d.Count -eq 0) { 'Green' } elseif ($cv -gt $mv) { 'Yellow' } else { 'Yellow' }
        $note = if ($d.Count -eq 0) { '一致' } elseif ($cv -gt $mv) { "更新（$($d.Count) 个文件），跑 -Sync 或 -Pull -From $k" } else { "$($d.Count) 个文件不同" }
        Write-Host ("  {0,-13} v{1,-7} {2,-6} {3}" -f $k, $cv, $cf.Count, $note) -ForegroundColor $color
    }
    Write-Host ""
}

function Do-Pull([string]$name) {
    if (-not $name) { throw "要指定 -From，可选：$($Copies.Keys -join ' / ')" }
    if (-not $Copies.Contains($name)) { throw "没有这个副本：$name" }
    $p = $Copies[$name]
    Write-Host "回写：$name → 总本"
    Backup-Root $Master "prepull"
    Copy-Root $p $Master
    Write-Host ("  总本现为 v{0}" -f (Get-Ver $Master)) -ForegroundColor Green
}

function Do-Push {
    Write-Host "分发：总本 → 四个副本"
    Merge-History
    $mv = Get-Ver $Master
    foreach ($k in $Copies.Keys) {
        $p = $Copies[$k]
        $cf = Get-Manifest $p
        $d  = Compare-Manifest (Get-Manifest $Master) $cf
        if ($d.Count -eq 0) { Write-Host ("  {0,-13} 已最新" -f $k); continue }
        if (Test-Path -LiteralPath $p) { Backup-Root $p "prepush-$k" }
        Copy-Root $Master $p
        Write-Host ("  {0,-13} v{1}  {2} 个文件已更新" -f $k, (Get-Ver $p), $d.Count) -ForegroundColor Green
    }
}

function Do-Sync {
    $mf = Get-Manifest $Master
    $mv = Get-Ver $Master
    $newer = @(); $conflict = @(); $stale = @()
    foreach ($k in $Copies.Keys) {
        $p = $Copies[$k]
        if (-not (Test-Path -LiteralPath $p)) { $stale += $k; continue }
        $cf = Get-Manifest $p
        $d  = Compare-Manifest $mf $cf
        if ($d.Count -eq 0) { continue }
        $cv = Get-Ver $p
        if ($cv -gt $mv) { $newer += $k }
        elseif ($cv -eq $mv) { $conflict += $k }
        else { $stale += $k }
    }
    if ($conflict.Count -gt 0) {
        Write-Host "版本号相同但内容不同，拒绝自动合并：" -ForegroundColor Red
        foreach ($k in $conflict) {
            $d = Compare-Manifest $mf (Get-Manifest $Copies[$k])
            Write-Host ("  {0}：{1}" -f $k, (($d | Select-Object -First 6) -join '，'))
        }
        Write-Host "要么先在其中一方改版本号，要么用 -Pull -From <名字> 明确指定谁覆盖谁。" -ForegroundColor Yellow
        return
    }
    if ($newer.Count -ge 1) {
        if ($newer.Count -gt 1) {
            $first = Get-Manifest $Copies[$newer[0]]
            foreach ($k in $newer[1..($newer.Count - 1)]) {
                if ((Compare-Manifest $first (Get-Manifest $Copies[$k])).Count -gt 0) {
                    Write-Host ("{0} 和 {1} 都改过且内容不同，拒绝自动合并。" -f $newer[0], $k) -ForegroundColor Red
                    return
                }
            }
        }
        Write-Host ("发现更新：{0}，先回写总本" -f ($newer -join ' / ')) -ForegroundColor Cyan
        Do-Pull $newer[0]
    }
    Do-Push
    Do-Status
}

if ($Pull) { Do-Pull $From; Do-Push; Do-Status; return }
if ($Push) { Do-Push; Do-Status; return }
if ($Sync) { Merge-History; Do-Sync; return }
if ($Backup) {
    New-Item -ItemType Directory -Path $Arch -Force | Out-Null
    $zip = Join-Path $Arch ("ocr-lowload-{0}.zip" -f (Get-Date -Format 'yyyyMMdd-HHmm'))
    Compress-Archive -LiteralPath $Master -DestinationPath $zip -Force
    Write-Host ("快照 → {0}  ({1:N0} KB)" -f $zip, ((Get-Item $zip).Length / 1KB)) -ForegroundColor Green
    $old = Get-ChildItem -LiteralPath $Arch -Filter 'ocr-lowload-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -Skip $Keep
    foreach ($f in $old) { Remove-Item -LiteralPath $f.FullName -Force }
    if ($old) { Write-Host ("清理旧快照 {0} 份，保留最近 {1} 份" -f $old.Count, $Keep) }
    return
}
if ($List) {
    Get-ChildItem -LiteralPath $Arch -Filter '*.zip' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object @{n='文件';e={$_.Name}}, @{n='KB';e={[math]::Round($_.Length/1KB)}},
                      @{n='时间';e={$_.LastWriteTime.ToString('MM-dd HH:mm')}} | Format-Table -AutoSize
    return
}
Do-Status