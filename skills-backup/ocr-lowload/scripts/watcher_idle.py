"""稳健看守：等待机器上出现空闲窗口后退出，用于串行化批量 OCR。

空闲窗口判定：连续 IDLE_STREAK 次检查都满足
  (1) 没有其他活跃的 ocr_lowload.py 主进程
  (2) 整机占用 < CPU_IDLE_LIMIT
满足后 return 0，由外层命令链启动批量转换。

稳健性：
  - 主循环全程 try/except，任何异常写日志后继续，不因单次异常退出
  - 所有状态写磁盘日志，即使后台 shell 输出丢失也能追踪
  - 最长等待上限防止无限挂起
"""

import os
import sys
import time
import traceback

import psutil

LOG = r"D:/Book/Wanghuning/_ocr_watch.log"
IDLE_STREAK = 6          # 连续 6 次检查都空闲 = 3 分钟（每次 30s）
CHECK_INTERVAL = 30      # 检查间隔（秒）
MAX_WAIT_MIN = 360       # 最长等待 6 小时
CPU_IDLE_LIMIT = 45      # 整机占用低于此值才算空闲


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def other_ocr_pids():
    me = os.getpid()
    found = []
    try:
        for p in psutil.process_iter(["pid", "cmdline"]):
            try:
                if p.info["pid"] == me:
                    continue
                args = p.info["cmdline"] or []
                if any(a.replace("\\", "/").endswith("ocr_lowload.py") for a in args):
                    found.append(p.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
    except Exception as e:
        log("  进程枚举异常: %s" % e)
    return found


def cpu_percent():
    try:
        return psutil.cpu_percent(interval=1)
    except Exception:
        return 100.0


def main():
    log("=== 稳健看守启动 ===")
    log("空闲判定: 连续 %d 次(共 %d 分钟) 无 OCR 进程且占用 < %d%%"
        % (IDLE_STREAK, IDLE_STREAK * CHECK_INTERVAL // 60, CPU_IDLE_LIMIT))
    streak = 0
    ticks = 0
    max_ticks = MAX_WAIT_MIN * 60 // CHECK_INTERVAL
    while ticks < max_ticks:
        try:
            others = other_ocr_pids()
            cpu = cpu_percent()
            if not others and cpu < CPU_IDLE_LIMIT:
                streak += 1
                log("空闲窗口 %d/%d (占用 %.0f%%)" % (streak, IDLE_STREAK, cpu))
                if streak >= IDLE_STREAK:
                    log("连续空闲达标，触发批量转换")
                    return 0
            else:
                if streak or ticks % 10 == 0:
                    log("忙碌: OCR进程=%d 占用=%.0f%% 空闲计数清零" % (len(others), cpu))
                streak = 0
            ticks += 1
        except Exception:
            log("主循环异常，继续:\n" + traceback.format_exc())
            streak = 0
        time.sleep(CHECK_INTERVAL)

    log("达到 %d 分钟等待上限，退出" % MAX_WAIT_MIN)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        log("致命异常:\n" + traceback.format_exc())
        sys.exit(3)
