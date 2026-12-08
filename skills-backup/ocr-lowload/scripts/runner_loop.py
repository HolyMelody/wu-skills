"""自循环接管：等当前批量实例退出后，反复续跑直到 7 本全部完成。

配合 watch_and_batch.py 复用其日志/检测/完成判定。由计划任务托管。
"""

import subprocess
import sys
import time

sys.path.insert(0, r"C:/Users/xyh/.workbuddy/skills/ocr-lowload/scripts")
import watch_and_batch as wb  # noqa: E402

LIMIT_HOURS = 8
CREATE_NO_WINDOW = 0x08000000


def main():
    wb.log("=== runner 自循环接管启动 ===")
    limit = time.time() + LIMIT_HOURS * 3600
    rounds = 0
    while time.time() < limit:
        # 等已有批量实例（含其 tesseract 子进程）退出
        waited = 0
        while wb.other_ocr_pids() and time.time() < limit:
            waited += 1
            if waited == 1 or waited % 10 == 0:
                wb.log("runner: 等待现有批量实例退出(pid %s)" % wb.other_ocr_pids())
            time.sleep(60)
        if time.time() >= limit:
            break

        if not wb.batch_incomplete():
            wb.log("runner: 检查发现已全部完成，无需再跑")
            with open(wb.DONE, "w", encoding="utf-8") as f:
                f.write("done=%s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            return 0

        rounds += 1
        cmd = [wb.PY, "-X", "utf8", wb.SCRIPTS + "/ocr_lowload.py",
               wb.SRC, "--profile", "background"]
        wb.log("runner: 第 %d 轮批量启动" % rounds)
        with open(wb.LOG, "a", encoding="utf-8") as lf:
            p = subprocess.Popen(cmd, cwd=wb.SCRIPTS, stdout=lf,
                                 stderr=subprocess.STDOUT,
                                 creationflags=CREATE_NO_WINDOW)
            wb.log("runner: 批量 pid=%d" % p.pid)
            rc = p.wait()
        wb.log("runner: 第 %d 轮批量结束 rc=%d" % (rounds, rc))

        if not wb.batch_incomplete():
            wb.log("runner: 7 本 md 全部齐且无未完成标记，任务完成")
            with open(wb.DONE, "w", encoding="utf-8") as f:
                f.write("done=%s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            return 0
        time.sleep(60)

    wb.log("runner: 到时限退出，仍有未完成页")
    return 2


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as exc:
        wb.log("runner 致命异常: %r" % (exc,))
        rc = 3
    wb.log("runner 进程退出 rc=%d" % rc)
    sys.exit(rc)
