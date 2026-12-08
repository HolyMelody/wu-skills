"""过夜版：等空闲窗口 → 反复跑批量直到 7 本全部完成或到晨间截止。

由 Windows 计划任务托管（pythonw 无窗口运行），脱离一切会话。
  阶段1  等空闲：连续 IDLE_STREAK 次(共 2.5 分钟)无活跃 OCR 进程且占用 < 45%
  阶段2  批量循环：跑一轮(内部 60 分钟封顶)→ 检查完成度 → 未完则等空闲再跑
  完成   7 本 md 齐且无"未处理"标记 → 写 _ocr_done.flag
  心跳   等待期每 5 分钟必有一条日志，任何退出路径都留痕
"""

import glob
import os
import subprocess
import sys
import time
import traceback

import psutil

SCRIPTS = r"C:/Users/xyh/.workbuddy/skills/ocr-lowload/scripts"
PYW = r"C:/Users/xyh/AppData/Local/Programs/Python/Python313/pythonw.exe"
PY = r"C:/Users/xyh/AppData/Local/Programs/Python/Python313/python.exe"
SRC = r"D:/Book/Wanghuning"
LOG = SRC + "/_ocr_watch.log"
DONE = SRC + "/_ocr_done.flag"
LOCK = SRC + "/_ocr_watch.lock"

IDLE_STREAK = 5          # 连续 5 次 × 30 秒 = 2.5 分钟
CHECK_INTERVAL = 30
START_TS = time.time()                 # 以进程启动时刻为基准的动态时限
IDLE_WAIT_LIMIT_TS = START_TS + 2 * 3600   # 最多等 2 小时空闲
RUN_LIMIT_TS = START_TS + 8 * 3600         # 批量循环硬截止 8 小时
CREATE_NO_WINDOW = 0x08000000


def log(msg):
    line = "[%s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def deadline(ts):
    return time.time() >= ts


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
        log("进程枚举异常: %s" % e)
    return found


def idle_ok():
    try:
        cpu = psutil.cpu_percent(interval=1)
    except Exception:
        cpu = 100.0
    return (not other_ocr_pids()) and cpu < 45


def batch_incomplete():
    """7 本 md 是否齐、是否残留'未处理'标记。True=未完成。"""
    pdfs = sorted(glob.glob(SRC + "/*.pdf"))
    for pdf in pdfs:
        md = pdf[:-4] + ".md"
        if not os.path.exists(md):
            return True
        try:
            with open(md, encoding="utf-8", errors="ignore") as f:
                body = f.read()
            if "本次提前停止" in body or "本次未处理" in body:
                return True
        except Exception:
            return True
    return False


def main():
    if os.path.exists(LOCK):
        log("锁文件存在，视为已有实例，退出 rc=1")
        return 1
    with open(LOCK, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        log("=== 看守启动(动态时限: 等空闲2h/批量8h) ===")
        # ---- 阶段1：等空闲 ----
        streak = 0
        last_hb = 0.0
        triggered = False
        while not deadline(IDLE_WAIT_LIMIT_TS):
            try:
                if idle_ok():
                    streak += 1
                    if streak >= IDLE_STREAK:
                        log("空闲达标(%d 次)，进入批量循环" % streak)
                        triggered = True
                        break
                    if streak == 1:
                        log("开始累计空闲窗口 1/%d" % IDLE_STREAK)
                else:
                    if streak:
                        log("空闲被打断，计数清零")
                    streak = 0
                now = time.time()
                if now - last_hb >= 300:          # 心跳：每 5 分钟一条
                    log("心跳：等待中(空闲计数 %d/%d)" % (streak, IDLE_STREAK))
                    last_hb = now
            except Exception:
                log("等待循环异常，继续:\n" + traceback.format_exc())
                streak = 0
            time.sleep(CHECK_INTERVAL)

        if not triggered:
            log("等空闲超时(2小时)，退出 rc=2")
            return 2

        # ---- 阶段2：批量循环 ----
        attempt = 0
        while not deadline(RUN_LIMIT_TS):
            # 每一轮开始前都要重新确认空闲（别人又开始干活就让路）
            re_streak = 0
            while not deadline(RUN_LIMIT_TS):
                if idle_ok():
                    re_streak += 1
                    if re_streak >= 2:            # 1 分钟空闲即可开跑
                        break
                else:
                    re_streak = 0
                time.sleep(CHECK_INTERVAL)
            if deadline(RUN_LIMIT_TS):
                break

            attempt += 1
            cmd = [PY, "-X", "utf8", SCRIPTS + "/ocr_lowload.py", SRC,
                   "--profile", "background"]
            log("第 %d 轮批量启动" % attempt)
            with open(LOG, "a", encoding="utf-8") as lf:
                p = subprocess.Popen(cmd, cwd=SCRIPTS, stdout=lf,
                                     stderr=subprocess.STDOUT,
                                     creationflags=CREATE_NO_WINDOW)
                log("批量 pid=%d" % p.pid)
                rc = p.wait()
            log("第 %d 轮批量结束 rc=%d" % (attempt, rc))

            if not batch_incomplete():
                log("7 本 md 全部齐且无未完成标记，任务完成")
                with open(DONE, "w", encoding="utf-8") as f:
                    f.write("done=%s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
                return 0
            log("尚未完成，60 秒后重新等空闲再跑")
            time.sleep(60)

        log("批量循环到 8 小时截止，仍有未完成页，退出 rc=2")
        return 2
    finally:
        try:
            os.remove(LOCK)
        except Exception:
            pass


if __name__ == "__main__":
    try:
        rc = main()
    except Exception:
        log("致命异常:\n" + traceback.format_exc())
        rc = 3
    log("进程退出 rc=%d" % rc)
    sys.exit(rc)
