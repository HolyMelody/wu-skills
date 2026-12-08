#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""power_limit.py — 限制「最大处理器状态」，从源头压低功耗墙

为什么必须做这一步：i5-11300H 是 35W 标压 U，塞在 14 寸薄机身里。
最大处理器状态 100% 意味着短时睿频能冲到 60W（PL2），温度直接撞 100℃；
而 EC 的断电阈值就在那之上。限制到 80% 后功耗墙落到 28W 左右，
温度降 5~8℃，代价是 OCR 慢一成多。

这一项是软件层面唯一能真正改变发热量的开关。并发数只改变「占用几个核」，
功耗上限改变「每个核最多吃多少电」——后者对温度更直接。

用法（改设置需要管理员）：
    python power_limit.py            # 只看当前值
    python power_limit.py --set 80   # 设成 80%
    python power_limit.py --reset    # 恢复 100%

没管理员权限时不会静默失败，会打印可直接复制的提权命令。
"""
import argparse
import ctypes
import re
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HEX_RE = re.compile(r"0x([0-9a-fA-F]{1,8})")


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def _powercfg(args):
    """跑 powercfg 并尽量正确解码。中文系统输出是 GBK，英文是 UTF-8/ASCII。"""
    p = subprocess.run(["powercfg"] + args, capture_output=True, timeout=20)
    raw = p.stdout or b""
    for enc in ("gbk", "utf-8", "mbcs"):
        try:
            return p.returncode, raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return p.returncode, raw.decode("utf-8", "replace")


def read_state():
    """返回 (交流%, 直流%, 说明)。"""
    rc, text = _powercfg(["/query", "SCHEME_CURRENT", "SUB_PROCESSOR", "PROCTHROTTLEMAX"])
    if rc != 0:
        return None, None, f"powercfg 查询失败 rc={rc}"
    # 不能按顺序抓 0x：输出里前面还有 "可能的设置最小值/max值" 两组 hex，
    # 直接取前两个会拿到 0 和 100。必须按行认「当前…设置索引」。
    ac = dc = None
    for line in text.splitlines():
        low = line.lower()
        hit = None
        if "交流" in line or "current ac" in low:
            hit = "ac"
        elif "直流" in line or "current dc" in low:
            hit = "dc"
        if not hit:
            continue
        m = HEX_RE.search(line)
        if not m:
            continue
        v = int(m.group(1), 16)
        if hit == "ac":
            ac = v
        else:
            dc = v
    if ac is None or dc is None:
        return None, None, "没解析到当前设置索引"
    return ac, dc, ""


def set_state(pct):
    if not is_admin():
        print("需要管理员权限才能修改电源方案。")
        print("请在「以管理员身份运行」的 PowerShell 里执行：")
        print(f"  powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX {pct}")
        print(f"  powercfg /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX {pct}")
        print("  powercfg /setactive SCHEME_CURRENT")
        return 2
    for args in (
        ["/setacvalueindex", "SCHEME_CURRENT", "SUB_PROCESSOR", "PROCTHROTTLEMAX", str(pct)],
        ["/setdcvalueindex", "SCHEME_CURRENT", "SUB_PROCESSOR", "PROCTHROTTLEMAX", str(pct)],
        ["/setactive", "SCHEME_CURRENT"],
    ):
        rc, text = _powercfg(args)
        if rc != 0:
            print(f"失败：powercfg {' '.join(args)}\n{text.strip()}")
            return 1
    ac, dc, _ = read_state()
    print(f"已设置：交流 {ac}% / 直流 {dc}%")
    return 0


def main():
    ap = argparse.ArgumentParser(description="限制 CPU 最大处理器状态")
    ap.add_argument("--set", type=int, metavar="PCT", help="设为百分比，建议 80")
    ap.add_argument("--reset", action="store_true", help="恢复 100%")
    args = ap.parse_args()

    if args.set is not None:
        if not 50 <= args.set <= 100:
            print("范围 50~100。低于 50 会让机器慢到没法用，不建议。")
            return 2
        return set_state(args.set)
    if args.reset:
        return set_state(100)

    ac, dc, why = read_state()
    if ac is None:
        print(f"读取失败：{why}")
        return 1
    print(f"最大处理器状态：交流 {ac}% / 直流 {dc}%")
    if ac >= 100:
        print("  ↑ 100% 意味着睿频不设限，短时可冲 60W。建议 --set 80。")
    elif ac <= 85:
        print("  ↑ 已限频，功耗墙被压住了。")
    if not is_admin():
        print("  （当前非管理员，只能读不能改）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
