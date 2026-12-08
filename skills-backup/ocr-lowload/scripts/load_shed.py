#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""load_shed.py — 开工前占用摸底与降压分流（只读，不杀进程、不改设置）

每次起大批量 OCR 之前先跑一遍。它回答两件事：
  1. 现在整机占用多少、是谁在占（前若干名进程）；
  2. 哪些能由脚本自动处理（Defender 排除、功耗墙），哪些必须交给用户
     判断或关闭。

原则（与技能红线一致）：
- 只读扫描。本脚本不结束任何进程、不改任何系统设置。
- 系统/防护进程、当前对话客户端不标「可关」。
- 脚本做不了的事（管理员设置、关闭浏览器/其他窗口）列成清单交给用户，
  不擅自替用户决定。

用法：
    python load_shed.py                      # 摸底 + 分流清单
    python load_shed.py --workdir D:\Book\nihaixia   # 顺带核对该目录是否已在 Defender 排除内
"""
import argparse
import os
import subprocess
import sys
import time

import psutil

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 系统内核/外壳进程：不动
SYSTEM_NAMES = {
    "system", "system idle process", "idle", "dwm", "wmiprvse", "wmi prvservice",
    "svchost", "registry", "memory compression", "csrss", "wininit", "services",
    "lsass", "smss", "fontdrvhost", "sihost", "taskhostw", "explorer",
    "startmenu", "searchhost", "runtimebroker", "spoolsv", "lhm",
    "librehardwaremonitor", "powershell", "pwsh", "conhost",
}
# 安全/防护进程：不动
PROTECT_NAMES = {"msmpeng", "windefend", "sangforud", "sangfor", "sangforupdate"}
# 当前对话客户端：不可关
KEEP_NAMES = {"doubao", "doubao.exe"}
# 浏览器/内嵌网页：非必要可由用户关闭
BROWSER_NAMES = {"msedge", "chrome", "firefox", "msedgewebview2", "webview2",
                 "opera", "brave"}


def _norm(name: str) -> str:
    n = (name or "").strip().lower()
    if n.endswith(".exe"):
        n = n[:-4]
    return n


def classify(name: str):
    n = _norm(name)
    if n in PROTECT_NAMES:
        return "protect", "系统防护，不动"
    if n in SYSTEM_NAMES:
        return "system", "系统/外壳，不动"
    if n in KEEP_NAMES:
        return "keep", "当前对话客户端，不可关"
    if n in BROWSER_NAMES:
        return "browser", "浏览器/网页，非必要可由你关闭"
    if "webview2" in n:
        return "other", "客户端内嵌网页，是否关闭由你判断"
    if n in ("python", "pythonw"):
        return "python", "Python 进程，先核对归属（可能是其他项目），勿擅关"
    return "other", "其他进程，是否关闭由你判断"


def snapshot_top(n: int = 8):
    """两次采样取占核前 n。返回 [(name, pid, cpu_percent, kind, note)]。"""
    procs = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            p.cpu_percent(None)
            procs.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    time.sleep(2.0)
    rows = []
    for p in procs:
        try:
            cpu = p.cpu_percent() or 0.0
            name = p.name() or "?"
            kind, note = classify(name)
            rows.append((name, p.pid, cpu, kind, note))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    rows.sort(key=lambda r: r[2], reverse=True)
    return rows[:n]


def defender_check(workdir: str):
    """核对 Defender 排除项；非管理员读不到就如实说明，不臆造。"""
    head("Defender 排除目录")
    p = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "(Get-MpPreference).ExclusionPath"],
        capture_output=True, timeout=20,
    )
    raw = p.stdout or b""
    for enc in ("utf-8", "gbk", "mbcs"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            text = raw.decode("utf-8", "replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines and lines[0].startswith("N/A:"):
        print("  当前非管理员，读不到排除项（系统要求管理员查看）。")
        print("  开工前可执行（需管理员，幂等）：")
        if workdir:
            print(f'    Add-MpPreference -ExclusionPath "{workdir}"')
        return None
    excluded = [os.path.normpath(x).lower().rstrip("\\") for x in lines]
    print(f"  现有排除 {len(lines)} 条：")
    for x in lines:
        print(f"    · {x}")
    if workdir:
        w = os.path.normpath(workdir).lower().rstrip("\\")
        hit = any(w == e or w.startswith(e + "\\") for e in excluded)
        if hit:
            print(f"  ✓ 工作目录已在排除内：{workdir}")
        else:
            print(f"  ⚠ 工作目录未排除：{workdir}")
            print("    建议（需管理员）：")
            print(f'      Add-MpPreference -ExclusionPath "{workdir}"')
    return lines


def head(t):
    print(f"\n── {t} " + "─" * max(0, 50 - len(t)))


def main():
    ap = argparse.ArgumentParser(description="开工前占用摸底与降压分流（只读）")
    ap.add_argument("--workdir", help="本次 OCR 工作目录，核对是否已加 Defender 排除")
    ap.add_argument("--top", type=int, default=8, help="列出占核前几名")
    args = ap.parse_args()

    print("OCR 开工前 · 占用摸底（只读，不结束进程）")
    total = psutil.cpu_percent(interval=2.0)
    print(f"  整机占用 {total:.0f}%")

    head("占核进程")
    rows = snapshot_top(args.top)
    closeable = []
    for name, pid, cpu, kind, note in rows:
        if cpu < 1:
            continue
        print(f"  {cpu:6.0f}%  {name:24s} PID {pid:<7} {note}")
        if kind in ("browser", "other"):
            closeable.append((name, pid, cpu, note))

    defender_check(args.workdir)

    head("分流清单")
    print("【脚本可自动处理（需管理员，命令已备好）】")
    print("  · Defender 排除目录 → defender_exclude.py --add <目录> [--elevate]")
    print("  · 功耗墙限频 80%   → power_limit.py --set 80")
    if closeable:
        print("\n【需要你判断/关闭（本脚本不擅自杀进程）】")
        for name, pid, cpu, note in closeable:
            print(f"  · {name}（PID {pid}，{cpu:.0f}%）— {note}")
    else:
        print("\n【需要你判断/关闭】没有可关的非必要进程。")

    head("结论")
    if total >= 75:
        print("  整机已在闸门暂停线以上，先按上面清单降压再开大批量 OCR；")
        print("  空档期可先用 chill 档小批量试跑，闸门会自行退让。")
    elif total >= 50:
        print("  占用中等，建议 background 及以下档位；留意闸门暂停。")
    else:
        print("  占用空闲，可以按 doctor.py 建议档位开跑。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
