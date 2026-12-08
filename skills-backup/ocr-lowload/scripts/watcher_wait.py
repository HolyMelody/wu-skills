"""等待机器上所有其他 OCR 任务结束后退出，用于串行化批量 OCR。

判定口径：命令行参数中出现以 ocr_lowload.py 结尾的脚本路径的进程，
且不是本脚本自身。这样本看守脚本的命令行（... watcher_wait.py）不会被误判。
"""

import os
import sys
import time

import psutil

MAX_WAIT_MIN = 120      # 最长等待 2 小时，防止无限挂起
CHECK_INTERVAL = 30     # 每 30 秒查一次
QUIET_AFTER = 40        # 打印前 40 次，之后每 10 次打一次


def other_ocr_pids():
    me = os.getpid()
    found = []
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            if p.info["pid"] == me:
                continue
            args = p.info["cmdline"] or []
            if any(a.replace("\\", "/").endswith("ocr_lowload.py") for a in args):
                found.append(p.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return found


def main():
    ticks = 0
    max_ticks = MAX_WAIT_MIN * 60 // CHECK_INTERVAL
    while ticks < max_ticks:
        others = other_ocr_pids()
        if not others:
            print("[watcher] 检测到所有其他 OCR 任务已结束，可开始批量转换", flush=True)
            return 0
        if ticks < QUIET_AFTER or ticks % 10 == 0:
            mins = ticks * CHECK_INTERVAL / 60
            print(
                f"[watcher] 仍有 {len(others)} 个 OCR 任务在运行 "
                f"(pid {others})，已等待 {mins:.1f} 分钟",
                flush=True,
            )
        ticks += 1
        time.sleep(CHECK_INTERVAL)

    print("[watcher] 达到等待上限，放弃等待，直接退出", flush=True)
    return 2


if __name__ == "__main__":
    sys.exit(main())
