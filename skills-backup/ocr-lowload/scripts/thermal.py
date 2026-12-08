#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""thermal.py — 温度源探测（本机专属）

本机实测的四条路，按可用性排序记在这里，免得以后又去试一遍：

  1. LibreHardwareMonitor HTTP   → ✅ 首选。管理员常驻 + 开 Web Server 后，
     普通权限进程用 http://127.0.0.1:8085/data.json 就能拿到温度和功耗。
  2. HWiNFO CSV 日志             → 备选。需要手动点 Logging Start，数据是文件形式。
  3. MSAcpi_ThermalZoneTemperature → 拒绝访问，普通权限读不到
  4. BatteryTemperature / Win32_Processor.CurrentClockSpeed
                                  → 前者无实例；后者恒等于 MaxClockSpeed(3110)，
                                    不能用来判断降频，psutil.cpu_freq() 同样不可靠

温度和功耗都必须读 CPU 的 MSR 寄存器，而读 MSR 需要加载内核驱动，
加载驱动需要管理员权限。所以本模块**自己不需要管理员**——它靠一个
以管理员身份常驻的采集进程（LHM）把数字搬出来。

数据取不到时一律返回 None 并说明原因，绝不猜一个数字出来。
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

DEFAULT_LHM_URL = "http://127.0.0.1:8085/data.json"

# HWiNFO CSV 的列名形如：CPU [#0]: 11th Gen Intel Core i5-11300H: CPU Package [°C]
TEMP_KEYS = ("CPU Package", "Core Max", "CPU (Tctl/Tdie)", "CPU [#0]")

# 短缓存：闸门每秒读一次，偶尔同一秒内会被读两次，省掉重复的 HTTP 和 JSON 解析
_CACHE = {"t": 0.0, "data": None}
_CACHE_TTL = 0.4


# --------------------------------------------------------------------------
# 一、LibreHardwareMonitor（首选）
# --------------------------------------------------------------------------

def _http_json(url, timeout=1.5):
    """取 JSON。显式绕过系统代理——本机装了 Clash，不绕过会把 127.0.0.1 也塞进代理。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _flatten(node, group=None, out=None):
    """把 LHM 的树压平成 (分组名, 传感器名, 原始值) 三元组。

    LHM 的 JSON 结构是 根 → 计算机 → 部件 → 分组(Temperatures/Powers/...) → 传感器。
    分组名就是传感器的父节点名，用它区分「Core Max 温度」和「Core Max 负载」。
    """
    if out is None:
        out = []
    text = str(node.get("Text") or "")
    kids = node.get("Children") or []
    val = node.get("Value")
    if kids:
        for k in kids:
            _flatten(k, text, out)
    elif val is not None:
        out.append((group or "", text, str(val)))
    return out


def _num(s):
    m = NUM_RE.search(s or "")
    if not m:
        return None
    try:
        return float(m.group())
    except ValueError:
        return None


def _pick(rows, group, name):
    """在指定分组里按传感器名精确取数。"""
    for g, n, v in rows:
        if g == group and n == name:
            return _num(v)
    return None


def read_lhm(cfg):
    """从 LHM 的 HTTP 接口读一组 CPU 数据。

    返回 (dict, 说明)。dict 里键缺失表示该项没取到。
    """
    url = (cfg or {}).get("lhm_url") or DEFAULT_LHM_URL

    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["t"] < _CACHE_TTL:
        return _CACHE["data"], ""

    try:
        # 满载时 LHM 自己也被抢 CPU，默认 1.5s 会超时；诊断场景可放宽
        raw = _http_json(url, timeout=(cfg or {}).get("http_timeout", 1.5))
    except (urllib.error.URLError, OSError, ValueError) as e:
        why = f"连不上 LHM（{type(e).__name__}）"
        if isinstance(e, urllib.error.URLError):
            why = "LHM 没在运行，或 Web Server 没开"
        return {}, why

    rows = _flatten(raw)

    temp = _pick(rows, "Temperatures", "CPU Package")
    if temp is None:                       # 个别机型没有 Package，退到 Core Max
        temp = _pick(rows, "Temperatures", "Core Max")
    if temp is None or not (10.0 <= temp <= 115.0):
        return {}, "LHM 连上了但拿不到 CPU 温度（驱动可能没加载）"

    data = {
        "temp": temp,
        "power": _pick(rows, "Powers", "CPU Package"),
        "load": _pick(rows, "Load", "CPU Total"),
        "tjmax_dist": _pick(rows, "Temperatures", "CPU Core #1 Distance to TjMax"),
    }

    # 四个核心频率取平均；有的机器只报一个 "CPU Core"
    clocks = [v for g, n, v in rows if g == "Clocks" and n.startswith("CPU Core")]
    if not clocks:
        clocks = [v for g, n, v in rows if g == "Clocks" and n == "Bus Speed"]
    vals = [x for x in (_num(c) for c in clocks) if x and x > 100]
    data["clock_mhz"] = round(sum(vals) / len(vals), 0) if vals else None

    _CACHE["t"], _CACHE["data"] = now, data
    return data, ""


# --------------------------------------------------------------------------
# 二、HWiNFO CSV（备选）
# --------------------------------------------------------------------------

def _scan(dirs, maxdepth=2):
    """在给定目录下找 HWiNFO 日志。限制深度，避免把整个 Documents 翻一遍。"""
    found = []
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        base = os.path.abspath(root)
        for cur, subdirs, files in os.walk(base):
            depth = os.path.relpath(cur, base).count(os.sep)
            if depth >= maxdepth:
                subdirs[:] = []
            for fn in files:
                low = fn.lower()
                if low.endswith(".csv") and "hwinfo" in low:
                    found.append(os.path.join(cur, fn))
    return found


def find_log(cfg):
    """定位最新的 HWiNFO 日志。返回 (路径, 说明)；路径为 None 时说明是失败原因。"""
    explicit = (cfg or {}).get("log_path")
    if explicit:
        if os.path.exists(explicit):
            return explicit, ""
        return None, f"配置里的 log_path 不存在：{explicit}"

    cands = _scan((cfg or {}).get("search_dirs", []))
    if not cands:
        return None, "没找到 HWiNFO 日志"
    cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return cands[0], ""


def read_csv_temp(path):
    """读日志最后一行的 CPU 温度。返回 (摄氏度, 说明)。"""
    import csv as _csv

    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            rows = f.readlines()
    except OSError as e:
        return None, f"打不开日志：{e}"
    if len(rows) < 2:
        return None, "日志还没写入数据行"

    header, hidx = None, -1
    for i, line in enumerate(rows[:5]):
        if "°C" in line or "C]" in line:
            header, hidx = next(_csv.reader([line])), i
            break
    if header is None:
        return None, "日志格式不认识（前 5 行没有温度列）"

    col = -1
    for key in TEMP_KEYS:
        for j, name in enumerate(header):
            if key in name and "°C" in name:
                col = j
                break
        if col >= 0:
            break
    if col < 0:
        return None, "日志里没有 CPU 温度列"

    for line in reversed(rows[hidx + 1:][-80:]):
        try:
            parts = next(_csv.reader([line]))
        except (StopIteration, _csv.Error):
            continue
        if len(parts) <= col:
            continue
        m = NUM_RE.search(parts[col])
        if not m:
            continue
        try:
            v = float(m.group())
        except ValueError:
            continue
        if 20.0 <= v <= 110.0:
            return v, ""
    return None, "最近的数据行里没有有效温度值"


# --------------------------------------------------------------------------
# 三、统一入口
# --------------------------------------------------------------------------

def probe(cfg):
    """一次性探测：优先 LHM，失败退到 HWiNFO CSV。返回结构化结果。"""
    cfg = cfg or {}
    res = {"source": None, "ok": False, "temp": None, "why": "",
           "path": None, "age_s": None, "data": {}}

    if cfg.get("source", "lhm") != "csv":
        data, why = read_lhm(cfg)
        if data:
            res.update(source="lhm", ok=True, temp=data["temp"], data=data)
            return res
        res["why"] = why

    path, why2 = find_log(cfg)
    if not path:
        res["why"] = res["why"] or why2
        return res

    res["path"] = path
    try:
        res["age_s"] = round(time.time() - os.path.getmtime(path), 1)
    except OSError:
        pass
    fresh = cfg.get("fresh_s", 20)
    if res["age_s"] is not None and res["age_s"] > fresh:
        res["why"] = f"日志 {res['age_s']:.0f}s 没更新，HWiNFO 可能没在记录"
        return res

    t, why3 = read_csv_temp(path)
    if t is None:
        res["why"] = why3
        return res

    res.update(source="csv", ok=True, temp=t)
    return res


def read_temp(cfg):
    """闸门用的轻量接口：只要温度。拿不到返回 None。"""
    r = probe(cfg)
    return r["temp"] if r["ok"] else None


def describe(cfg):
    """给 doctor 输出一行人类可读的结论。"""
    r = probe(cfg)
    if not r["ok"]:
        return False, r["why"] or "没有可用的温度源"
    d = r.get("data") or {}
    temp = r["temp"]
    if r["source"] == "lhm":
        extra = []
        if d.get("power") is not None:
            extra.append(f"{d['power']:.1f}W")
        if d.get("clock_mhz"):
            extra.append(f"{d['clock_mhz']:.0f}MHz")
        if d.get("load") is not None:
            extra.append(f"负载 {d['load']:.0f}%")
        tail = ("，" + " / ".join(extra)) if extra else ""
        return True, f"{temp:.0f}℃{tail}（LibreHardwareMonitor）"
    return True, f"{temp:.0f}℃（HWiNFO {os.path.basename(r['path'])}，{r['age_s']:.0f}s 前）"
