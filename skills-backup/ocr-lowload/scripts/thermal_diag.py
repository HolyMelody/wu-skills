#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""散热诊断：跑一段可控满载，看「温度 / 功耗 / 频率」三者的稳态组合。

判断依据不是温度本身，而是三者的关系：
  温度低 + 功耗高 + 频率高  → 散热正常
  温度高 + 功耗低 + 频率低  → 热量传不出去（积灰/硅脂干），清灰收益最大

这才是判断要不要拆机的客观依据，比手摸键盘靠谱。

安全设计：
  - 温度 ≥ 92℃ 立即中断（低于 EC 断电阈值，留足余量）
  - 最长 100 秒，绝不长时间烧
  - 结束立即终止全部负载进程
"""
import json
import os
import statistics
import subprocess
import sys
import time

import psutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thermal  # noqa: E402

# 子进程干的活：纯浮点运算，不碰内存和磁盘，最大化 CPU 功耗
BURN = r"""
import time
t_end = time.time() + 999
x = 1.0001
while time.time() < t_end:
    for _ in range(200000):
        x = x * 1.0000001 + 0.0000001
        if x > 2.0:
            x = 1.0001
"""


def load_cfg():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "default.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    seconds = 90
    for i, a in enumerate(argv):
        if a in ("--seconds", "-s") and i + 1 < len(argv):
            seconds = int(argv[i + 1])
    hard_stop_c = 92.0

    cfg = load_cfg()
    th = dict(cfg.get("thermal", {}))
    th["http_timeout"] = 6.0      # 满载时 LHM 也被抢 CPU，默认超时不够

    r = thermal.probe(th)
    if not r["ok"]:
        print("✗ 读不到温度，诊断无法进行。先让 LibreHardwareMonitor 跑起来（Web Server 开着）。")
        print("  原因：", r.get("error") or r.get("source"))
        return 2

    idle_t, idle_p, idle_f = r["temp"], r["data"]["power"], r["data"]["clock_mhz"]
    print("=" * 64)
    print("散热诊断")
    print("=" * 64)
    print(f"空载基线：{idle_t:.0f}℃  {idle_p:.1f}W  {idle_f:.0f}MHz")
    print(f"计划：{os.cpu_count()} 进程满载 {seconds} 秒，温度 ≥{hard_stop_c:.0f}℃ 立即中断")
    print()

    py = sys.executable
    procs = []
    samples = []          # (t, temp, power, clock)
    hard_hit = False
    t0 = time.time()

    try:
        for _ in range(os.cpu_count()):
            procs.append(subprocess.Popen(
                [py, "-c", BURN],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
        print(f"已启动 {len(procs)} 个负载进程，开始采样…（可随时 Ctrl+C 中断）")
        print()
        print(f"{'秒':>4}  {'温度':>6}  {'功耗':>7}  {'频率':>9}  {'整机负载':>8}")
        print("-" * 48)

        fails = 0
        next_print = 0
        psutil.cpu_percent(interval=None)
        while time.time() - t0 < seconds:
            el = time.time() - t0
            alive = sum(1 for p in procs if p.poll() is None)
            thermal._CACHE["t"] = 0        # 绕开缓存，每轮都发真实请求
            r = thermal.probe(th)
            if r["ok"]:
                d = r["data"]
                samples.append((el, r["temp"], d["power"], d["clock_mhz"]))
                if el >= next_print:
                    load = psutil.cpu_percent(interval=None)
                    print(f"{el:>4.0f}  {r['temp']:>5.0f}℃  {d['power']:>6.1f}W  "
                          f"{d['clock_mhz']:>8.0f}MHz  {load:>6.0f}%   ({alive} 进程)")
                    next_print = el + 10
                if r["temp"] >= hard_stop_c:
                    print(f"\n⛔ 达到 {r['temp']:.0f}℃，硬停。散热状况很不乐观。")
                    hard_hit = True
                    break
            else:
                fails += 1
                if fails <= 3:
                    print(f"{el:>4.0f}    读取失败：{r.get('error') or '?'}")
            if alive == 0:
                print("\n! 负载进程全部退出，中止。")
                break
            time.sleep(2.0)

    except KeyboardInterrupt:
        print("\n用户中断。")
    finally:
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=5)
            except Exception:
                pass

    if len(samples) < 5:
        print("\n样本太少，无法判断。")
        return 1

    # 稳态 = 后半段（热量已积满，进入热平衡）的中位数，避开起始爬升
    tail = samples[len(samples) // 2:]
    st_t = statistics.median(s[1] for s in tail)
    st_p = statistics.median(s[2] for s in tail)
    st_f = statistics.median(s[3] for s in tail)
    pk_t = max(s[1] for s in samples)

    # 标称基频，用来判断当前频率是否贴着电源上限
    max_mhz = 3110.0
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        max_mhz = float(winreg.QueryValueEx(k, "~MHz")[0]) or max_mhz
    except Exception:
        pass
    cap_ratio = st_f / max_mhz if max_mhz else 1.0

    print()
    print("=" * 64)
    print("结果（稳态取后半段中位数）")
    print("=" * 64)
    print(f"  稳态温度      {st_t:>6.0f} ℃      （峰值 {pk_t:.0f}℃）")
    print(f"  稳态功耗      {st_p:>6.1f} W")
    print(f"  稳态全核频率   {st_f:>6.0f} MHz     （基频 {max_mhz:.0f}MHz 的 {cap_ratio*100:.0f}%）")
    print(f"  相对空载升温   {st_t - idle_t:>6.0f} ℃")
    if st_p > 3:
        print(f"  热阻          {(st_t - idle_t) / st_p:>6.2f} ℃/W     （越低越好，0.5~0.8 属良好）")
    print()

    # 判定思路：功耗低有两种完全相反的原因，必须分清。
    #   A. 频率被电源上限锁住（PROCTHROTTLEMAX < 100%）→ 功耗自然就低，温度低是好事
    #   B. 温度撞墙被动降频 → 温度高、频率低，这才是散热退化
    # 只看功耗会得出相反结论，所以先看频率是否贴着上限。
    pinned = cap_ratio < 0.88 and st_t < 70        # 频率被封 + 温度不高 = 功耗墙在起作用

    verdict, advice = [], []
    if hard_hit:
        verdict.append("温度撞到硬停阈值，散热严重不足")
        advice.append("立即停止长任务，清灰换硅脂")
    elif pinned:
        verdict.append("散热正常，功耗墙在起作用")
        advice.append(f"频率被锁在 {st_f:.0f}MHz（约 {cap_ratio*100:.0f}% 上限），"
                      f"满载才 {st_t:.0f}℃，这是好结果，不是故障")
        advice.append("真正保护你的是那个 80% 上限，别把它改回 100%")
        advice.append("此次测不出散热上限（被墙封住了），不必急着拆机")
    elif st_t >= 88 and st_p < 20:
        verdict.append("温度高、功耗上不去 → 热量传不出去")
        advice.append("清灰换硅脂，收益最直接")
    elif st_t >= 88:
        verdict.append("满载温度偏高但功耗正常")
        advice.append("先垫高机身、清后台；持续如此再清灰")
    elif st_p >= 20 and st_t <= 88:
        verdict.append("散热正常")
        advice.append("不必拆机")
    else:
        verdict.append("介于正常与退化之间")
        advice.append("垫高机身 + 抽风散热底座，零成本先试")

    print("  判断：" + "；".join(verdict))
    for a in advice:
        print("  建议：" + a)
    print()
    print("  参考（限 80% 上限时）：")
    print("    正常     满载 50~62℃ / 功耗 13~18W / 频率贴着上限不动")
    print("    退化     满载 88℃+ / 频率跌到 1.5GHz 以下 / 功耗掉到 10W 级")
    print("  注：上限压得越低，这个测试越测不出散热极限——那正是它安全的原因。")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
