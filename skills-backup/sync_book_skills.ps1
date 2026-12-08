param([switch]$Push, [switch]$Pull, [switch]$Backup, [switch]$Status, [switch]$Force)

# 四本技能（book-distill / book-merge / book-audit / book-camp）总本与运行副本的对账。
# 前三个是一套：共享 form-brief.md 与 standard.md，还共用 audit 的四个脚本，
# 所以一起同步，不拆开单放，免得出现"审稿标准是新的、写书愿望是旧的"。
# book-camp 是本套的第四本（主题集训），自带 assets/scripts，不共享文件，
# 但它的五律与 book-distill 同源，跟着同一批走。

$master = 'D:\Wu\skills-backup'
$run = 'C:\Users\xyh\.agents\skills'
$names = 'book-distill', 'book-merge', 'book-audit', 'book-camp'

function Get-Map($root) {
    $m = @{}
    Get-ChildItem $root -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '__pycache__' } |
        ForEach-Object {
            $rel = $_.FullName.Substring($root.Length + 1)
            $m[$rel] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
        }
    return $m
}

if ($Backup) {
    & robocopy $master $master /XD __pycache__ /NFL /NDL /NJH /NJS /NP > $null
    $zip = Join-Path $master ('_archive\book-skills-' + (Get-Date -Format 'yyyyMMdd-HHmm') + '.zip')
    if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
    $tmp = Join-Path $env:TEMP ('bsk-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    foreach ($n in $names) { & robocopy (Join-Path $master $n) (Join-Path $tmp $n) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP > $null }
    Compress-Archive -Path (Join-Path $tmp '*') -DestinationPath $zip
    Remove-Item -LiteralPath $tmp -Recurse -Force
    "备份：$zip"
    return
}

if ($Push -or $Pull) {
    $from, $to = if ($Push) { @($master, $run) } else { @($run, $master) }
    # 镜像会删掉目标侧多出来的文件。2026-12-08 就是这么把新写的 header_scan.py 删掉的：
    # 总本还没收到、就往下推，脚本以为那是多余文件。所以先查一遍，有"只在目标侧"的就停。
    $doomed = @()
    foreach ($n in $names) {
        $a = Get-Map (Join-Path $from $n)
        $b = Get-Map (Join-Path $to $n)
        $doomed += @($b.Keys | Where-Object { -not $a.ContainsKey($_) } | ForEach-Object { "$n/$_" })
    }
    if ($doomed.Count -gt 0 -and -not $Force) {
        "目标侧有 $($doomed.Count) 个文件在来源里不存在，镜像会删掉它们："
        $doomed | Select-Object -First 10 | ForEach-Object { "    $_" }
        "确认要删就加 -Force；如果那是不该丢的新文件，先反向同步（-Push 之前应确认方向）或手工补齐再加 -Force。"
        return
    }
    foreach ($n in $names) {
        & robocopy (Join-Path $from $n) (Join-Path $to $n) /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP > $null
        $code = $LASTEXITCODE
        "{0,-14} {1}" -f $n, $(if ($code -le 7) { '同步完成' } else { "失败（exit $code）" })
    }
    "方向：$(if ($Push) { '总本 → 运行副本' } else { '运行副本 → 总本' })"
    return
}

# 默认：只报告差异
"{0,-14} {1,6} {2,8} {3,8} {4,10}" -f 'skill', '总本', '运行', '只在总本', '内容不同'
foreach ($n in $names) {
    $a = Get-Map (Join-Path $master $n)
    $b = Get-Map (Join-Path $run $n)
    $onlyA = @($a.Keys | Where-Object { -not $b.ContainsKey($_) })
    $onlyB = @($b.Keys | Where-Object { -not $a.ContainsKey($_) })
    $diff = @($a.Keys | Where-Object { $b.ContainsKey($_) -and $a[$_] -ne $b[$_] })
    "{0,-14} {1,6} {2,8} {3,8} {4,10}" -f $n, $a.Count, $b.Count, ($onlyA.Count + $onlyB.Count), $diff.Count
    foreach ($f in ($onlyA | Select-Object -First 3)) { "    只在总本：$f" }
    foreach ($f in ($onlyB | Select-Object -First 3)) { "    只在运行：$f" }
    foreach ($f in ($diff | Select-Object -First 3)) { "    内容不同：$f" }
}
""
"改完任何一边：-Push 推到运行副本，或 -Pull 收回总本。两边都改过就先 -Push 后 -Pull 会互相覆盖，必须先看一眼差异。"