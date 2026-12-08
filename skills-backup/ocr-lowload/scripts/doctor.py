#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doctor.py — 装机自检

在跑任何一本大书之前先跑一遍。它会告诉你：工具链齐不齐、这台机器
现在多热、该用哪个并发档。改过硬件、重装过环境、或发现占用异常时，
用 --stress 重新标定本机曲线，别再用别人机器上的数字。
"""
import argparse
import os
import subprocess
import sys
import time

import psutil

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# 本机实测：N 个独立进程打满 → 整机占用读数
REFERENCE_CURVE = {1: 17.9, 2: 29.3, 3: 42.3, 4: 57.0, 5: 69.6, 6: 82.0}


def head(t):
    print(f"\n── {t} " + "─" * max(0, 52 - len(t)))


def check_tool_chain(cfg):
    ok = True
    head("工具链")
    paths = cfg.get("paths", {})
    for name in ("tesseract", "rapidocr"):
        p = paths.get(name, "")
        exists = bool(p) and os.path.exists(p)
        print(f"  {'✓' if exists else '✗'} {name:11s} {p if exists else '缺失：' + p}")
        ok &= exists

    tessdata = paths.get("tessdata", "")
    if os.path.isdir(tessdata):
        langs = sorted(f[:-len(".traineddata")] for f in os.listdir(tessdata)
                       if f.endswith(".traineddata"))
        need = {"chi_sim", "eng"}
        print(f"  {'✓' if need <= set(langs) else '✗'} 语言包      {', '.join(langs) or '无'}")
        if not need <= set(langs):
            print(f"      缺 {need - set(langs)} —— 中文书必须装 chi_sim")
            ok = False
    else:
        print(f"  ✗ tessdata 目录不存在：{tessdata}")
        ok = False

    exe = paths.get("tesseract")
    if exe and os.path.exists(exe):
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, timeout=15)
            print(f"  · tesseract  {out.stdout.decode('utf-8', 'replace').splitlines()[0]}")
        except Exception as e:
            print(f"  ! 无法调用 tesseract：{e}")
    return ok


def check_python_deps():
    head("Python 依赖")
    ok = True
    for mod, minv in (("pymupdf", None), ("cv2", None), ("numpy", None), ("psutil", None)):
        try:
            m = __import__(mod)
            print(f"  ✓ {mod:10s} {getattr(m, '__version__', '?')}")
        except Exception as e:
            print(f"  ✗ {mod:10s} 缺失（{e}）")
            ok = False
    return ok


def show_machine(cfg):
    head("本机")
    cpu = psutil.cpu_count(logical=False)
    log = psutil.cpu_count(logical=True)
    vm = psutil.virtual_memory()
    print(f"  CPU       {cfg.get('machine', {}).get('cpu', '?')}")
    print(f"  核心      {cpu} 物理 / {log} 逻辑")
    print(f"  内存      {vm.total/1024**3:.1f} GB（空闲 {vm.available/1024**3:.1f} GB）")
    try:
        print(f"  逻辑核频率 {psutil.cpu_freq().current:.0f} MHz")
    except Exception:
        pass

    b = psutil.sensors_battery()
    if b:
        state = "外接电源" if b.power_plugged else "电池供电"
        print(f"  供电      {state}，电量 {b.percent:.0f}%")
        if not b.power_plugged:
            print("            ⚠ 电池供电时功率上限更低，建议插电跑，或降到 chill 档")

    # 电源方案叫什么名字不重要，「最大处理器状态」才决定功耗墙。
    # 本机实测：方案已经是「平衡」，但这一项还是 100%，等于睿频照旧不设限。
    power_pct = None
    try:
        import power_limit
        ac, dc, _ = power_limit.read_state()
        if ac is not None:
            power_pct = ac
            print(f"  最大处理器状态 交流 {ac}% / 直流 {dc}%")
            if ac >= 100:
                print("            ⚠ 100% = 睿频不设限，短时可冲到 60W，温度直接撞 100℃")
                print("              跑长任务前执行（需管理员）：python power_limit.py --set 80")
                print("              这一项对温度的影响比并发数更大")
            elif ac <= 85:
                print("            ✓ 已限频，功耗墙被压住了")
    except Exception as e:
        print(f"  最大处理器状态  读取失败（{e}）")

    idle = []
    for _ in range(3):
        idle.append(psutil.cpu_percent(interval=1.0))
    base = sum(idle) / len(idle)
    print(f"  空载占用  {base:.0f}%（{idle[0]:.0f}/{idle[1]:.0f}/{idle[2]:.0f}）")
    if base > 25:
        print("            ⚠ 空载就偏高，先关掉别的东西再跑 OCR，否则闸门会频繁暂停")
    return base, power_pct


def check_thermal(cfg):
    """温度源能不能读到，比任何参数都重要——读不到就等于没有温度保护。"""
    head("温度源")
    th = cfg.get("thermal", {})
    if not th.get("enabled", True):
        print("  已关闭（thermal.enabled = false），只按占用率限流")
        return None
    try:
        import thermal
        r = thermal.probe(th)
    except Exception as e:
        print(f"  ✗ thermal.py 不可用：{e}")
        return None

    if r["ok"]:
        src = "LibreHardwareMonitor" if r["source"] == "lhm" else "HWiNFO 日志"
        print(f"  ✓ {src}  当前 {r['temp']:.0f}℃"
              f"（暂停 {th.get('pause_c')} / 停止 {th.get('stop_c')}）")
        d = r.get("data") or {}
        if d:
            print(f"    功耗 {d.get('power') or 0:.1f}W"
                  f" / 频率 {d.get('clock_mhz') or 0:.0f}MHz"
                  f" / 负载 {d.get('load') or 0:.0f}%")
        elif r.get("path"):
            print(f"    日志 {os.path.basename(r['path'])}，{r['age_s']:.0f}s 前")
        return r["temp"]

    print(f"  ✗ {r['why']}")
    print("    温度要读 CPU 的 MSR 寄存器，读 MSR 要内核驱动，加载驱动要管理员权限。")
    print("    本机三条死路已实测，别再试：")
    print("      · MSAcpi_ThermalZoneTemperature → 拒绝访问")
    print("      · BatteryTemperature            → 无该实例")
    print("      · Win32_Processor.CurrentClockSpeed → 恒等于 3110，判断不了降频")
    print("    正确做法（A 优先）：")
    print("      A. 双击桌面「启动硬件监控.bat」→ UAC 点是 →")
    print("         菜单 Options 里勾 Enable Web Server（默认端口 8085）")
    print("      B. HWiNFO → Sensors 窗口 → 底部 Logging Start → 存成 CSV，")
    print("         再把路径填进 config 的 thermal.log_path")
    return None


def recommend(base, power_pct=None, curve=None):
    """按「整机占用不超过 55%」反推档位。

    这里刻意比 80% 保守：占用率只是温度的代理指标，真正让机器断电的
    是热量累积。留 25 个百分点给季节、灰尘、后台程序这些变量。
    """
    curve = curve or REFERENCE_CURVE
    head("档位建议")
    print("  依据本机实测曲线：")
    for k, v in curve.items():
        mark = "  ← 已越过 80%" if v >= 80 else ""
        print(f"    {k} 并发 → {v:.0f}%{mark}")

    target = 55
    pick = 1
    for k, v in curve.items():
        if v <= target:
            pick = k
    pick = min(pick, 3)              # 默认不超过 balanced

    limited = power_pct is not None and power_pct <= 85
    if not limited:
        pick = min(pick, 2)          # 没限频就再压一档

    name = {1: "chill", 2: "background", 3: "balanced", 4: "max"}.get(pick, "background")
    print(f"\n  空载 {base:.0f}%，按「整机不超过 {target}%」反推：")
    print(f"  建议档位：{name}（{pick} 并发，预期约 {curve.get(pick, 50):.0f}%）")
    if not limited:
        print("  最大处理器状态还没限制，所以这里刻意压了一档。")
        print("  设成 80% 之后，balanced 可以放心用。")
    return name


def calibrate(write=False, config_path=None):
    """换机自适应：标定当前机器的占用曲线，生成 config 建议块。

    默认只打印建议（人看过再定）；加 --write 才写回 config，
    写之前把原文件备份成 .bak。档位由实测曲线反推，不是公式硬算。
    """
    import json
    import platform
    import datetime

    curve = stress()
    total = psutil.cpu_count(logical=True) or 1
    vm = psutil.virtual_memory()

    safe = [n for n, v in curve.items() if v < 75]
    cap = min(max(safe) if safe else 1, 4)   # 与红线一致：任何情况不超过 4 并发

    def prof(workers):
        return {
            "workers": workers,
            "affinity_cpus": min(workers + 2, max(2, total - 2)),
            "burst_pages": 8 + workers * 2,
            "cooldown_s": max(3, 12 - workers * 2),
        }

    machine = {
        "cpu": platform.processor() or "未知",
        "cores_physical": psutil.cpu_count(logical=False) or 0,
        "cores_logical": total,
        "ram_gb": round(vm.total / 1024 ** 3),
        "curve": {str(k): v for k, v in curve.items()},
        "calibrated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    profs = {
        "chill": prof(1),
        "background": prof(min(2, cap)),
        "balanced": prof(min(3, cap)),
        "max": prof(cap),
    }
    profs["max"]["use"] = "上限档，只在已限频且愿意盯着温度时用"
    profs["balanced"]["use"] = "已限频且温度源正常，离开电脑时跑"
    profs["background"]["use"] = "默认档。没限频或温度源读不到时用这档"
    profs["chill"]["use"] = "一边用电脑一边跑，几乎无感"

    print("\n── 生成的 config 建议 " + "─" * 28)
    block = {"machine": machine,
             "default_profile": "background" if cap >= 2 else "chill",
             "profiles": profs}
    print(json.dumps(block, ensure_ascii=False, indent=2))

    if not write:
        print("\n（以上未写入。确认没问题后加 --write 落盘；会先备份原 config。）")
        return

    p = config_path or os.path.join(os.path.dirname(HERE), "config", "default.json")
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    import shutil
    bak = p + ".bak"
    shutil.copy2(p, bak)
    cfg["machine"] = machine
    cfg["profiles"] = profs
    cfg["default_profile"] = block["default_profile"]
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"\n✓ 已写回 {p}（原文件备份在 {bak}）")


def stress(n_max=6):
    """重新标定本机：N 进程打满 → 读数多少。会真的占满 CPU，约 1 分钟。"""
    import multiprocessing as mp

    def burn(d):
        end = time.time() + d
        x = 0
        while time.time() < end:
            x += sum(i * i for i in range(20000))

    head(f"本机曲线标定（{n_max} 档，每档约 4 秒）")
    print("  并发 | 实测%  | 理论%")
    curve = {}
    for n in range(1, n_max + 1):
        ps = [mp.Process(target=burn, args=(6,)) for _ in range(n)]
        for p in ps:
            p.start()
        time.sleep(1.5)
        psutil.cpu_percent(interval=0.5)
        samples = [psutil.cpu_percent(interval=1.0) for _ in range(3)]
        for p in ps:
            p.terminate()
        for p in ps:
            p.join()
        time.sleep(1.5)
        avg = sum(samples) / len(samples)
        curve[n] = round(avg, 1)
        theory = n / (psutil.cpu_count(logical=True) or 1) * 100
        print(f"  {n:4d} | {avg:5.1f} | {theory:5.1f}")

    safe = [n for n, v in curve.items() if v < 75]
    if safe:
        print(f"\n  安全并发数（<75%）：最多 {max(safe)}")
    print("  把这张表换成 doctor.py 里的 REFERENCE_CURVE，档位建议就会跟着变。")
    return curve


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stress", action="store_true", help="重新标定本机占用曲线")
    ap.add_argument("--calibrate", action="store_true",
                    help="换机自适应：标定曲线并生成 config 建议（--write 才落盘）")
    ap.add_argument("--write", action="store_true",
                    help="配合 --calibrate：把建议写回 config（先备份）")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    cfg = {}
    try:
        import json
        p = args.config or os.path.join(os.path.dirname(HERE), "config", "default.json")
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as e:
        print(f"读配置失败：{e}")

    print("OCR 低占用流水线 · 装机自检")
    a = check_tool_chain(cfg)
    b = check_python_deps()
    base, power_pct = show_machine(cfg)
    tsrc = check_thermal(cfg)

    if args.calibrate:
        calibrate(write=args.write, config_path=args.config)
        return 0

    recommend(base, power_pct)

    if args.stress:
        stress()

    head("结论")
    if a and b:
        print("  工具链齐全，可以开跑。")
        if tsrc is None:
            print("  但温度源缺失：闸门只能按占用率猜。装 HWiNFO 是当前最划算的一步。")
        if power_pct is not None and power_pct >= 100:
            print("  建议先以管理员跑一次：python power_limit.py --set 80")
        print("  然后 --dry-run 看一眼分页方案，再小批量试 20 页。")
    else:
        print("  有缺项，先补齐上面标 ✗ 的部分。")
    return 0 if (a and b) else 1


if __name__ == "__main__":
    import multiprocessing as mp
    mp.freeze_support()
    sys.exit(main())
