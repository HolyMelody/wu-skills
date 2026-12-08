# -*- coding: utf-8 -*-
"""探测 LibreHardwareMonitorLib 能否直接读到 CPU 温度/功耗/频率。

两条运行时分支：netfx（对应 .NET Framework 4.x 版）、coreclr（对应 .NET 10 版）。
先跑 netfx，失败再跑 coreclr。
"""
import os
import sys

LHM_DIR = r"C:\Users\xyh\Desktop\LibreHardwareMonitor"
DLL = os.path.join(LHM_DIR, "LibreHardwareMonitorLib.dll")

runtime = os.environ.get("LHM_RUNTIME", "netfx")
os.environ["PYTHONNET_RUNTIME"] = runtime

print(f"运行时: {runtime}  DLL: {DLL}")
print(f"DLL 存在: {os.path.exists(DLL)}")

if os.path.exists(LHM_DIR):
    try:
        os.add_dll_directory(LHM_DIR)
    except Exception as e:
        print(f"add_dll_directory 失败: {e}")

try:
    import clr
    clr.AddReference(DLL)
except Exception as e:
    print(f"[失败] AddReference: {type(e).__name__}: {e}")
    sys.exit(2)

try:
    from LibreHardwareMonitor.Hardware import (Computer, HardwareType,
                                               SensorType)
except Exception as e:
    print(f"[失败] import 命名空间: {type(e).__name__}: {e}")
    sys.exit(3)

print("[OK] 程序集加载成功")

c = Computer()
c.IsCpuEnabled = True
c.IsMotherboardEnabled = True
c.IsControllerEnabled = True
c.IsMemoryEnabled = False
c.IsGpuEnabled = False
c.IsStorageEnabled = False
c.IsNetworkEnabled = False

try:
    c.Open()
except Exception as e:
    print(f"[失败] Computer.Open(): {type(e).__name__}: {e}")
    sys.exit(4)

print("[OK] Computer.Open() 成功\n")

found = 0
for hw in c.Hardware:
    if hw.HardwareType != HardwareType.Cpu:
        continue
    hw.Update()
    print(f"== {hw.Name} ==")
    for s in hw.Sensors:
        try:
            if s.Value is None:
                continue
        except Exception:
            continue
        st = str(s.SensorType)
        if st in ("Temperature", "Power", "Clock", "Load"):
            found += 1
            print(f"   {st:12s} {s.Name:34s} {s.Value:8.2f}")
    subs = getattr(hw, "SubHardware", None)
    if subs:
        for sh in subs:
            sh.Update()
            for s in sh.Sensors:
                try:
                    if s.Value is None:
                        continue
                except Exception:
                    continue
                st = str(s.SensorType)
                if st in ("Temperature", "Power", "Clock"):
                    found += 1
                    print(f"   [子] {st:10s} {s.Name:30s} {s.Value:8.2f}")

c.Close()

print(f"\n有效传感器条目: {found}")
if found == 0:
    print("→ 0 条说明驱动没有加载成功（多半是缺少管理员权限）")
    sys.exit(5)
