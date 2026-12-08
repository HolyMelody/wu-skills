#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""defender_exclude.py — 把 OCR 工作目录加入 Defender 实时扫描白名单

为什么需要这一步：Defender 实时扫描会盯着 OCR 目录里刚渲染的临时图、
jsonl 缓存和批量产出的 HTML/MD，多进程反复读盘扫盘，把整机占用顶在
闸门暂停线以上，OCR 一直被压住落不出页。把「书库/工作目录」加进
**排除路径**后，Defender 不再扫这一处；其他文件照常防护。

边界（红线）：
- 只做「目录排除」这一项可逆的白名单，不关实时保护、不禁用/卸载 Defender。
- 排除目录重启后不会丢；临时关实时保护重启会被系统自动恢复成开启，所以长期
  优化一律走排除，不靠反复关开关。
- 修改排除项需要管理员权限；非管理员绝不假装成功，只打印可复制的提权命令。

用法：
    python defender_exclude.py --list                      # 看当前排除路径
    python defender_exclude.py --add "D:\\Book\\nihaixia" # 加排除（需管理员）
    python defender_exclude.py --add D:\A D:\B            # 一次多个
    python defender_exclude.py --remove "D:\\Book\\nihaixia"  # 撤销排除
    python defender_exclude.py --add D:\Book --elevate    # 缺权限时弹 UAC 自提权重跑
"""
import argparse
import ctypes
import os
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PS = ["powershell", "-NoProfile", "-NonInteractive"]


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _ps(script, timeout=20):
    """跑一段 PowerShell，返回 (rc, 文本)。中文系统输出按 UTF-8 优先、GBK 兜底。"""
    p = subprocess.run(PS + ["-Command", script], capture_output=True, timeout=timeout)
    raw = p.stdout or b""
    for enc in ("utf-8", "gbk", "mbcs"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            text = raw.decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace").strip()
    return p.returncode, text.strip(), err


def list_exclusions():
    rc, text, err = _ps("(Get-MpPreference).ExclusionPath")
    if rc != 0:
        return None, f"读取失败 rc={rc}: {err or text}"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # 非管理员时 Get-MpPreference 会返回 N/A 提示，不是路径列表
    if lines and lines[0].startswith("N/A:"):
        return None, "当前非管理员，读不到排除项（系统要求管理员查看）。"
    return lines, ""


def _norm(p):
    return os.path.normpath(p).rstrip("\\").lower()


def add_exclusions(paths):
    if not is_admin():
        print("需要管理员权限才能修改 Defender 排除项。")
        print("请在「以管理员身份运行」的 PowerShell 里执行：")
        for p in paths:
            print(f'  Add-MpPreference -ExclusionPath "{p}"')
        print("或带 --elevate 由本脚本弹 UAC 重新提权执行。")
        return 2
    existing, why = list_exclusions()
    if existing is None:
        existing = []
    existing_norm = {_norm(p) for p in existing}
    added, skipped = [], []
    for p in paths:
        if not os.path.isdir(p):
            print(f"⚠ 路径不存在，跳过：{p}")
            skipped.append(p)
            continue
        if _norm(p) in existing_norm:
            skipped.append(p)
            continue
        rc, text, err = _ps(f'Add-MpPreference -ExclusionPath "{p}"')
        if rc != 0:
            print(f"失败：{p}\n  {err or text}")
            return 1
        added.append(p)
    if added:
        print("已加入白名单：")
        for p in added:
            print(f"  + {p}")
    if skipped:
        print("已在白名单（幂等跳过）/ 路径无效：")
        for p in skipped:
            print(f"  = {p}")
    return 0


def remove_exclusions(paths):
    if not is_admin():
        print("需要管理员权限才能修改 Defender 排除项。")
        print("请在「以管理员身份运行」的 PowerShell 里执行：")
        for p in paths:
            print(f'  Remove-MpPreference -ExclusionPath "{p}"')
        return 2
    existing, _ = list_exclusions()
    existing_norm = {(_norm(p), p) for p in (existing or [])}
    removed, missing = [], []
    for p in paths:
        hit = next((orig for n, orig in existing_norm if n == _norm(p)), None)
        if hit is None:
            missing.append(p)
            continue
        rc, text, err = _ps(f'Remove-MpPreference -ExclusionPath "{hit}"')
        if rc != 0:
            print(f"失败：{hit}\n  {err or text}")
            return 1
        removed.append(hit)
    if removed:
        print("已从白名单移除：")
        for p in removed:
            print(f"  - {p}")
    if missing:
        print("不在白名单：")
        for p in missing:
            print(f"  ? {p}")
    return 0


def _elevate():
    """缺管理员时弹 UAC，用 runas 提权重跑本脚本（参数原样带上，去掉 --elevate）。"""
    args = [a for a in sys.argv[1:] if a != "--elevate"]
    arg_str = " ".join(f'"{a}"' for a in args)
    # ShellExecuteW 的 runas verb 会弹 UAC；确认后以管理员重启本脚本
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, arg_str, None, 1
    )
    if rc <= 32:
        print(f"提权启动失败（ShellExecuteW 返回 {rc}）。可手动在管理员 PowerShell 执行：")
        print("  Add-MpPreference / Remove-MpPreference -ExclusionPath <路径>")
    return rc


def main():
    ap = argparse.ArgumentParser(description="管理 OCR 目录的 Defender 扫描排除项")
    ap.add_argument("--add", nargs="+", metavar="PATH", help="加入排除路径（可多个）")
    ap.add_argument("--remove", nargs="+", metavar="PATH", help="移除排除路径（可多个）")
    ap.add_argument("--list", action="store_true", help="列出当前排除路径")
    ap.add_argument("--elevate", action="store_true",
                    help="当前非管理员时弹 UAC 提权重跑（需在 UAC 弹窗点确认）")
    args = ap.parse_args()

    if not (args.add or args.remove or args.list):
        ap.print_help()
        return 2

    if args.list:
        items, why = list_exclusions()
        if items is None:
            print(why)
            return 1
        if not items:
            print("当前没有排除路径。")
        else:
            print("当前 Defender 排除路径：")
            for p in items:
                print(f"  · {p}")
        return 0

    if args.add:
        if not is_admin() and args.elevate:
            _elevate()
            return 0
        return add_exclusions(args.add)
    if args.remove:
        if not is_admin() and args.elevate:
            _elevate()
            return 0
        return remove_exclusions(args.remove)
    return 0


if __name__ == "__main__":
    sys.exit(main())
