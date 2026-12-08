#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ocr_lowload.py — 低占用 OCR 流水线（本机专属）

设计目标只有一个：**任何时刻都不把 CPU 长期顶到 80% 以上**。
为此叠了三层限制，任何一层单独失效都不会烧机器：

  1. 硬上限   —— 进程 CPU 亲和性，物理上占不到某些核
  2. 软闸门   —— 采样整机占用，超阈值就整体暂停，降回来再继续
  3. 占空比   —— 跑 burst 页强制歇 cooldown 秒，压住热量累积

用法：
    python ocr_lowload.py 输入.pdf 输出.md
    python ocr_lowload.py 输入.pdf 输出.md --profile background
    python ocr_lowload.py 输入.pdf --dry-run
    python ocr_lowload.py --self-test
"""
import argparse
import copy
import datetime
import glob
import json
import multiprocessing as mp
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time

import cv2
import numpy as np
import psutil
import pymupdf

try:
    import thermal
except ImportError:             # 单独拷走本脚本时不该因此崩掉
    thermal = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
DEFAULT_CFG = os.path.join(SKILL_ROOT, "config", "default.json")

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")

# 明显是页眉页脚/水印/页码的行
BAD_LINE_RE = re.compile(
    r"(更多电子书资源|仅供内部|https?://|www\.|公众号|扫码关注)"
    r"|(^\s*\d{1,4}\s*$)"
    r"|(^[-—–]\s*\d+\s*[-—–]$)"
    r"|(^第\s*\d+\s*页$)"
    r"|(^\s*目\s*录\s*$)"
)
LIST_START_RE = re.compile(
    r"^(\d+\s*[\.、．]|[（(]\s*\d+\s*[）)]|[①②③④⑤⑥⑦⑧⑨⑩]"
    r"|[-•*·]|[一二三四五六七八九十]+\s*[、．])"
)
HEADING_START_RE = re.compile(r"^第[一二三四五六七八九十百零〇\d]{1,6}[章节篇部]")
SENT_END_RE = re.compile(r"[。！？；：…”’）】》!?;:]\s*$")


# ─────────────────────────────────────── 基础工具


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_config(path=None):
    with open(path or DEFAULT_CFG, encoding="utf-8") as f:
        return json.load(f)


# ── 换机自适应
#
# config 里的档位是按一台具体机器实测出来的，不是普适参数。
# 换了机器还照跑，等于拿着旧地图走新路。所以启动时先对指纹，
# 对不上就明说，并指引去校准，而不是静默沿用旧数字。


def machine_fingerprint():
    """当前机器的可比指纹：逻辑核数、物理核数、内存 GB。"""
    vm = psutil.virtual_memory()
    return {
        "cores_logical": psutil.cpu_count(logical=True) or 0,
        "cores_physical": psutil.cpu_count(logical=False) or 0,
        "ram_gb": round(vm.total / 1024 ** 3),
    }


def check_machine_fingerprint(cfg):
    """对比 config 记录的机器与当前机器。不一致返回 False 并写明差距。"""
    rec = cfg.get("machine") or {}
    now = machine_fingerprint()
    diffs = []
    if rec.get("cores_logical") and int(rec["cores_logical"]) != now["cores_logical"]:
        diffs.append(f"逻辑核 {rec['cores_logical']} → {now['cores_logical']}")
    if rec.get("ram_gb") and abs(int(rec["ram_gb"]) - now["ram_gb"]) >= 4:
        diffs.append(f"内存 {rec['ram_gb']}GB → {now['ram_gb']}GB")
    if diffs:
        log(f"⚠ 这台机器和 config 记录的不是同一台（{'；'.join(diffs)}）")
        log("  档位曲线是旧机器实测的，直接跑有风险。先执行：")
        log("  python doctor.py --calibrate        # 标定新机器，生成建议")
        log("  python doctor.py --calibrate --write  # 确认无误后写回 config")
        return False
    return True


def resolve_paths(cfg):
    """引擎路径兜底。config 写的是本机绝对路径，换机会失效。

    找得到替代就临时改用并警告（不悄悄改回 config——写回是
    --calibrate --write 的事）；找不到就保留原值，让报错信息完整。
    """
    import shutil
    p = cfg.setdefault("paths", {})
    if not os.path.exists(p.get("tesseract", "")):
        alt = shutil.which("tesseract")
        if not alt:
            cand = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            alt = cand if os.path.exists(cand) else None
        if alt:
            log(f"⚠ 配置里的 tesseract 不存在，本次改用 {alt}")
            log("  换机后请跑 doctor.py --calibrate --write 固化新路径")
            p["tesseract"] = alt
        else:
            log(f"⚠ tesseract 既不在配置路径也不在 PATH，"
                f"tesseract 引擎将不可用：{p.get('tesseract')}")
    return cfg


# ── 自成长：经验闭环
#
# 经验只有经过核验才允许进文档。新经验先标 [未核验]，每次运行开头
# 在这里被打出来对照实测；核验通过改状态，推翻了直接删——不沉淀
# 错误结论，skill 才能越用越准，而不是越用越歪。

LESSONS_MD = os.path.join(SKILL_ROOT, "references", "经验日志.md")
HISTORY_JSONL = os.path.join(SKILL_ROOT, "history.jsonl")


def pending_lessons(limit=5, path=None):
    """读出所有标了 [未核验] 的经验，供运行开头提示。"""
    try:
        with open(path or LESSONS_MD, encoding="utf-8") as f:
            blocks = f.read().split("\n### ")
    except Exception:
        return []
    out = []
    for b in blocks:
        lines = b.splitlines()
        first = lines[0].strip() if lines else ""
        if "[未核验]" not in first:
            continue
        sym = next((l.strip()[len("- 症状："):] for l in lines
                    if l.strip().startswith("- 症状：")), "")
        out.append((first, sym))
    return out[:limit]


def show_pending_lessons():
    items = pending_lessons()
    if not items:
        return
    log(f"备忘：{len(items)} 条待核验经验，本次运行请留意是否复现：")
    for head_line, sym in items:
        log(f"  · {head_line}  {sym}")
    log("  复现或推翻后，更新 references/经验日志.md 的核验栏")


def nudge_lessons(why):
    """顺利不打扰；出现异常指标才提醒留一条经验。"""
    log(f"⏳ 本次有值得记的东西（{why}）。")
    log("   按 SKILL.md「经验日志」模板在 references/经验日志.md 追加一条，标 [未核验]；")
    log("   下次运行开头会自动提示核验。顺利的话什么都不用写。")


def record_history(rec):
    """跨次运行的客观指标流水，供经验核验对照。只存数字，不存正文。"""
    try:
        with open(HISTORY_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(
                {"t": datetime.datetime.now().isoformat(timespec="seconds"),
                 "machine": machine_fingerprint(), **rec},
                ensure_ascii=False) + "\n")
    except Exception:
        pass


def partition_cpus(total, n, peers):
    """多实例核分区：别的 OCR 实例已占的核让出去，自己拿剩下的。

    没有 peers 时行为与旧版一致（取前 n 个核）。空闲核不足 2 个时不
    硬挤——退回全核重叠，靠整机闸门相互退让，安全第一。
    返回 (核列表, 是否分区)。
    """
    free = [c for c in range(total) if c not in peers]
    if peers and len(free) >= 2:
        return free[:max(1, min(n, len(free)))], True
    return list(range(max(1, min(n, total)))), False


def _peer_ocr_cores():
    """扫描其他 ocr_lowload 实例当前钉住的核。

    多个 agent 同时跑 OCR 是常态用法。不分区的话每个实例都钉前 n 个
    核，同一批核被叠着压，另一些核闲着——闸门能兜住安全，但效率差。
    """
    peers = set()
    me = os.getpid()
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            if p.info["pid"] == me:
                continue
            cl = p.info.get("cmdline") or []
            if not any("ocr_lowload" in (c or "") for c in cl):
                continue
            peers.update(p.cpu_affinity())
        except Exception:
            continue
    return peers


def apply_affinity(n_cpus):
    """把当前进程钉在一组逻辑核上。子进程会继承这个掩码。

    有其他 OCR 实例在跑时自动避开它们占的核；避不开（空闲核不足）
    就退回前 n 个核并写日志，靠整机闸门协调。
    """
    total = psutil.cpu_count(logical=True) or 1
    peers = _peer_ocr_cores()
    cpus, split = partition_cpus(total, n_cpus, peers)
    if split:
        log(f"检测到其他 OCR 实例占用了核 {sorted(peers)}，"
            f"本实例改用核 {cpus}")
    elif peers:
        log(f"警告：其他 OCR 实例占用 {len(peers)} 个核后空闲核不足，"
            f"退回核 {cpus}（与它们重叠），靠闸门相互退让")
    try:
        psutil.Process().cpu_affinity(cpus)
        return cpus
    except Exception as e:
        log(f"警告：亲和性设置失败（{e}），硬上限失效，只剩软闸门保护")
        return list(range(total))


def lower_priority():
    """降到 BelowNormal，保证前台操作（打字、滚动）不被 OCR 拖慢。"""
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


def _affinity_mask(cpus):
    """把「这个 worker 该用哪个核」归一成 psutil 要的列表。

    整数 = 独占该核；列表 = 取第一个核。worker 必须传整数，否则
    所有子进程会挤到同一个核上排队，并行度归零。
    """
    if isinstance(cpus, int):
        return [cpus]
    return list(cpus[:1]) if cpus else []


def run_pinned(cmd, cpus, env=None, timeout=None):
    """执行子进程，钉到指定核。

    亲和性对单线程的 Tesseract 确实有效；对 RapidOCR 无效——它的
    onnxruntime 内部有 16 线程线程池，实测进程亲和性压不住（单进程
    仍占 390% CPU）。所以 RapidOCR 不能靠这道门限流，只能靠闸门
    与负载预算，或者干脆不用它做批量。
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)
    try:
        mask = _affinity_mask(cpus)
        if mask:
            psutil.Process(proc.pid).cpu_affinity(mask)
    except Exception:
        pass
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    return proc.returncode, out or b"", err or b""


def _put_with_retry(task_q, pno, state, max_stalls=6, wait_s=5, timeout_s=20,
                    hard_deadline_s=300):
    """把一页放进队列；慢引擎下不因单次队满就中止整条流水线，也不丢页。

    关键是区分「慢」和「真卡死」：等待期间有新结果进来（state["n"] 增长），
    说明 worker 还在干活，只是这一页耗时久；只有队满且长时间没有任何新
    结果，才算 worker 真死了。原版一次 10 秒超时就中止，是误判。
    """
    started = time.time()
    stalls = 0
    seen = state["n"]
    while True:
        try:
            task_q.put(pno, timeout=timeout_s)
            return True
        except queue.Full:
            if state["n"] > seen:
                stalls = 0              # 有新结果 = worker 活着，只是慢
            else:
                stalls += 1
            seen = state["n"]
            if stalls >= max_stalls:
                log("  ! 队列持续满且无新结果，判定 worker 卡死，停止派发")
                return False
            if time.time() - started > hard_deadline_s:
                log("  ! 单页派发超过 5 分钟，停止派发")
                return False
            log(f"  ! 队列满（{stalls}/{max_stalls}），等待 {wait_s}s")
            time.sleep(wait_s)


# ─────────────────────────────────────── CPU 闸门


class Governor(threading.Thread):
    """热闸门：温度优先，占用率兜底，另加两道时间闸。

    判定顺序（先命中先办）：
      1. 温度 ≥ stop_c       → 直接停止整条流水线，不是暂停
      2. 温度 ≥ pause_c      → 暂停，回落到 resume_c 以下并稳住才继续
      3. 墙钟超过 max_minutes → 优雅停止，已完成页都已落盘
      4. 高负载累计到点       → 强制长休 long_rest_s
      5. 占用 ≥ high 持续 3s → 暂停（没有温度源时的主闸门）

    温度源只认真实读数（HWiNFO 的 CSV）。读不到就明说「已降级」，
    绝不假装有温度保护——这比没有保护更危险。
    """

    def __init__(self, cfg, paused_evt, factor_val, log_path=None, batch_state=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.t = cfg["thresholds"]
        self.th = cfg.get("thermal", {}) or {}
        self.bd = cfg.get("budget", {}) or {}
        self.paused = paused_evt
        self.factor = factor_val          # 冷却倍率，自适应调整
        self.stop_evt = threading.Event()
        self.abort_evt = threading.Event()
        self.log_path = log_path
        self.pauses = 0
        self.long_rests = 0
        self.peak = 0.0
        self.temp_now = None
        self.temp_peak = 0.0
        self.temp_ok = False
        self.temp_why = ""
        # 批量模式下，累计热量与墙钟必须跨文件延续。
        # 否则 235 个文件每个都重置 60 分钟，等于把时限取消了。
        self._batch = batch_state
        self._hot_local = 0.0
        self.started = batch_state["t_start"] if batch_state else time.time()
        self.abort_reason = ""
        self._hot = 0
        self._cool = 0
        self._hot_max = 0.0
        self._rest_until = 0.0
        self._temp_tick = 0
        self._temp_miss = 0
        self.temp_source = ""

    # 累计高负载秒数：批量时挂在共享字典上，单文件时存在实例里
    @property
    def hot_accum(self):
        return self._batch["hot_s"] if self._batch is not None else self._hot_local

    @hot_accum.setter
    def hot_accum(self, v):
        if self._batch is not None:
            self._batch["hot_s"] = v
        else:
            self._hot_local = v

    def _say(self, msg):
        line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
        print(line, flush=True)
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    # ── 温度源
    def _init_temp(self):
        if thermal is None:
            self.temp_why = "thermal.py 未找到"
            return
        if not self.th.get("enabled", True):
            self.temp_why = "配置里 thermal.enabled = false"
            return
        r = thermal.probe(self.th)
        if not r["ok"]:
            self.temp_why = r["why"]
            return
        self.temp_source = r["source"]
        self.temp_ok, self.temp_now = True, r["temp"]
        self.temp_peak = r["temp"]

    def _poll_temp(self):
        """每 2 个采样周期读一次，别让采集本身变成负载。

        读不到不立刻判定失联——LHM 的 HTTP 偶尔会慢一拍，
        连续 3 次取不到才认为真的没了。
        """
        if not self.temp_ok:
            return None
        self._temp_tick += 1
        if self._temp_tick % 2:
            return self.temp_now

        r = thermal.probe(self.th)
        if not r["ok"]:
            self._temp_miss += 1
            if self._temp_miss >= 3:
                # 数据源没了还继续信任旧读数，等于没有保护
                self.temp_ok = False
                self._say(f"⚠ 温度源失联（{r['why']}），降级为占用率模式")
                return None
            return self.temp_now

        self._temp_miss = 0
        t = r["temp"]
        self.temp_now = t
        self.temp_peak = max(self.temp_peak, t)
        return self.temp_now

    # ── 三种干预
    def _pause(self, reason):
        self.paused.set()
        self.pauses += 1
        self._hot = self._cool = 0
        self._hot_max = 0.0
        # 越热越保守：冷却时间最多放大到 3 倍
        self.factor.value = min(3.0, self.factor.value * 1.5)
        self._say(f"⏸ 暂停：{reason}，冷却倍率 → {self.factor.value:.2f}")

    def _long_rest(self, secs, why):
        if secs <= 0:
            self.hot_accum = 0.0
            return
        self.paused.set()
        self.long_rests += 1
        self._rest_until = time.time() + secs
        self.hot_accum = 0.0
        self._say(f"🛌 强制长休 {secs:.0f}s（{why}）。"
                  f"这是为了打断热量累积，不是故障。")

    def _abort(self, reason):
        self.abort_reason = reason
        self.abort_evt.set()
        self.paused.clear()      # 让 worker 把手头那页跑完再走，不强杀
        self._say(f"⛔ 停止：{reason}。已完成的页都落盘了，重跑会接着做。")

    def run(self):
        hi, lo, crit = self.t["high"], self.t["resume"], self.t["critical"]
        iv = self.t["sample_interval_s"]
        need_hot = max(1, int(self.t["high_sustain_s"] / iv))
        need_cool = max(1, int(self.t["resume_sustain_s"] / iv))
        max_min = float(self.bd.get("max_minutes", 0) or 0)
        hot_need_s = float(self.bd.get("hot_minutes_before_rest", 0) or 0) * 60
        hot_thr = float(self.bd.get("hot_threshold_pct", 60))
        rest_s = float(self.bd.get("long_rest_s", 0) or 0)
        pause_c = float(self.th.get("pause_c", 0) or 0)
        stop_c = float(self.th.get("stop_c", 0) or 0)
        resume_c = float(self.th.get("resume_c", 0) or 0)

        self._init_temp()
        if self.temp_ok:
            src = "LibreHardwareMonitor" if self.temp_source == "lhm" else "HWiNFO 日志"
            self._say(f"温度源就绪：{src}，当前 {self.temp_now:.0f}℃"
                      f"（暂停 {pause_c:.0f} / 停止 {stop_c:.0f}）")
        else:
            self._say(f"温度源不可用：{self.temp_why}")
            self._say("已降级为「占用率 + 负载预算」模式。想看住真实温度，"
                      "双击桌面的「启动硬件监控.bat」，在 Options 里勾上 Web Server。")

        psutil.cpu_percent(interval=0.2)     # 丢弃首个无效样本

        while not self.stop_evt.is_set():
            load = psutil.cpu_percent(interval=iv)
            self.peak = max(self.peak, load)
            elapsed = time.time() - self.started

            # 3) 墙钟上限。跑一整天是最危险的用法，这里直接封死。
            if max_min and elapsed > max_min * 60:
                self._abort(f"已达单次时长上限 {max_min:.0f} 分钟")
                return

            # 4) 高负载累计 = 热量的代理。占用率是瞬时值，热量是时间积分。
            # 长休期间不累计：否则歇完那一刻已经又攒够了，会立刻再歇，永远休不完。
            if load >= hot_thr and not self._rest_until:
                self.hot_accum += iv
            if hot_need_s and self.hot_accum >= hot_need_s and not self.paused.is_set():
                self._long_rest(rest_s,
                                f"累计高负载 {self.hot_accum/60:.0f} 分钟")
                continue

            temp = self._poll_temp()

            # 1) 温度撞停止线，不再犹豫
            if temp is not None and stop_c and temp >= stop_c:
                self._abort(f"温度 {temp:.0f}℃ ≥ {stop_c:.0f}℃")
                return

            # 长休中：不看负荷，只等时间
            if self._rest_until:
                if time.time() < self._rest_until:
                    continue
                self._rest_until = 0.0
                self.paused.clear()
                self._hot = self._cool = 0
                self._say("▶ 长休结束，继续")
                continue

            if self.paused.is_set():
                # 恢复条件：占用降下来，且温度（若有）也降下来，并持续足够久
                ok_temp = temp is None or not resume_c or temp < resume_c
                self._cool = self._cool + 1 if (load <= lo and ok_temp) else 0
                if self._cool >= need_cool:
                    self.paused.clear()
                    self._cool = self._hot = 0
                    extra = f"，温度 {temp:.0f}℃" if temp is not None else ""
                    self._say(f"▶ 恢复：占用 {load:.0f}%{extra}")
                continue

            # 2) 温度撞暂停线
            if temp is not None and pause_c and temp >= pause_c:
                self._pause(f"温度 {temp:.0f}℃ ≥ {pause_c:.0f}℃")
                continue

            # 5) 占用闸门（无温度源时这就是主闸门）
            if load >= crit:
                self._hot = need_hot
            else:
                self._hot = self._hot + 1 if load >= hi else 0
            if load >= hi:
                self._hot_max = max(self._hot_max, load)
            if self._hot >= need_hot:
                self._pause(f"占用峰值 {self._hot_max:.0f}% ≥ {hi}%")
            elif load <= 45 and self.pauses:
                self.factor.value = max(0.5, self.factor.value * 0.92)

    def stop(self):
        self.stop_evt.set()
        self.join(timeout=3)


# ─────────────────────────────────────── 探测与判定


def score_text_layer(text, min_chars):
    """判断内嵌文字层能不能直接用。

    只判"非空"是不够的——扫描件常带几行可复制的页眉，看着有字，正文全无。
    所以看长度，再看结构是否像正常中文。
    """
    t = text.strip()
    if len(t) < min_chars:
        return False, f"字符数 {len(t)} < {min_chars}"
    cjk = len(CJK_RE.findall(t))
    total = len(re.sub(r"\s", "", t))
    if total == 0:
        return False, "空"
    if cjk and cjk / total < 0.15:
        return False, f"汉字占比仅 {cjk/total:.0%}"
    return True, "ok"


def probe(doc, min_chars):
    """逐页判断：可直接取文字层 / 必须 OCR。"""
    plan = []
    for i, page in enumerate(doc):
        try:
            text = page.get_text()
        except Exception:
            text = ""
        ok, why = score_text_layer(text, min_chars)
        plan.append({"page": i, "usable": ok, "reason": why, "text": text if ok else ""})
    return plan


def page_pixel_width(doc, pno, dpi):
    r = doc[pno].rect
    return int(max(r.width, r.height) * dpi / 72)


def choose_dpi(width_at, rc):
    """按宽度上限降 dpi，但绝不降到 min_dpi 以下。

    本机实测：这批中文竖排扫描件在 128dpi 时只出 3 行残句（40 字），
    200dpi 出 25 行 510 字，300dpi 没有额外收益。所以宽度预算不能
    靠无限压 dpi 来满足——宁可这一页超宽，也不能把正文识别没。

    返回 (dpi, over)：over=True 表示即便降到下限仍超宽，调用方要写日志。
    """
    dpi = int(rc["dpi"])
    floor = int(rc.get("min_dpi", 200))
    while dpi > floor and width_at(dpi) > rc["max_pixel_width"]:
        dpi = int(dpi * 0.8)
    return max(dpi, floor), width_at(max(dpi, floor)) > rc["max_pixel_width"]


def render_page(doc, pno, cfg):
    """渲染成灰度图并按需预处理。返回临时 PNG 路径。

    默认不做二值化：老扫描件二值化会吃掉细笔画，整段字塌成块，
    这是踩过的坑里代价最大的一条。
    """
    rc = cfg["render"]
    dpi, over = choose_dpi(lambda d: page_pixel_width(doc, pno, d), rc)
    if over:
        log(f"  ! 第 {pno + 1} 页在 {dpi}dpi 仍宽于 {rc['max_pixel_width']}px，"
            f"按 min_dpi 保识别质量，不再压 dpi")
    pix = doc[pno].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)

    if rc["denoise"]:
        img = cv2.medianBlur(img, 3)
    if rc["binarize"]:
        _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    else:
        lo, hi = np.percentile(img, (2, 98))
        if hi - lo > 1:
            img = np.clip((img.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)

    fd, path = tempfile.mkstemp(suffix=".png", prefix=f"ocrl_{os.getpid()}_{pno}_")
    os.close(fd)
    cv2.imwrite(path, img)
    return path, dpi


# ─────────────────────────────────────── 识别引擎


def ocr_tesseract(png, cfg, cpus):
    ocr = cfg["ocr"]
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"        # Tesseract 内部走 OpenMP，必须限死
    env["OMP_WAIT_POLICY"] = "passive"   # 同步点休眠而非忙等，读数不再虚高
    cmd = [cfg["paths"]["tesseract"], png, "stdout", "-l", ocr["lang"], "--psm", str(ocr["psm"])]
    rc, out, err = run_pinned(cmd, cpus, env, ocr["page_timeout_s"])
    # 必须按字节收、自己用 utf-8 解：text=True 会按 GBK 解码，中文直接被吞
    text = out.decode("utf-8", "replace")
    if rc != 0 and not text.strip():
        raise RuntimeError(f"tesseract rc={rc} {(err or b'').decode('utf-8','replace')[:120]}")
    return text


def ocr_rapidocr(png, cfg, cpus):
    ocr = cfg["ocr"]
    exe = cfg["paths"]["rapidocr"]
    models = os.path.join(os.path.dirname(exe), "models")
    cmd = [exe, "--models", models, f"--image_path={png}",
           "--ensureAscii=1",                # 不加它中文全变问号
           "--det=ch_PP-OCRv4_det_infer.onnx",
           "--cls=ch_ppocr_mobile_v2.0_cls_infer.onnx",
           "--rec=rec_ch_PP-OCRv4_infer.onnx",
           "--keys=ppocr_keys_v1.txt",
           "--numThread=1", "--maxSideLen=736"]
    rc, out, err = run_pinned(cmd, cpus, os.environ.copy(), ocr["page_timeout_s"])
    raw = out.decode("utf-8", "replace")
    # 输出前面有 "RapidOCR-json v1.1.0" 和 "OCR init completed." 两行，取最后一行 JSON
    payload = ""
    for line in reversed(raw.splitlines()):
        if line.strip().startswith("{"):
            payload = line
            break
    if not payload:
        raise RuntimeError(f"无 JSON 输出 rc={rc} {raw[:120]}")
    obj = json.loads(payload)
    if obj.get("code") != 100:
        raise RuntimeError(f"code={obj.get('code')}")
    return "\n".join(it.get("text", "") for it in obj.get("data", []))


ENGINES = {"tesseract": ocr_tesseract, "rapidocr": ocr_rapidocr}


# ─────────────────────────────────────── 工作进程


def worker_loop(task_q, res_q, paused_evt, cfg, worker_index=0):
    """工作进程主体。

    进入时自己再设一遍亲和性与优先级——Windows 的 spawn 不保证继承，
    而这道硬上限是整个方案的地基，不能靠运气。

    工作进程本身仍被限制在 profile 的核集合内；它启动的 OCR 子进程
    则按 worker 序号各占一个核。若所有 worker 的子进程都钉同一个核，
    N 路并发就退化成排队，实测快 2.2 倍的那个差距就在这里。
    """
    all_cpus = apply_affinity(cfg["profile"]["affinity_cpus"])
    cpus = all_cpus[worker_index % len(all_cpus)]
    lower_priority()
    cv2.setNumThreads(1)                 # 否则 cv2 自己做并行，悄悄多占核
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "1"

    doc = None
    try:
        while True:
            try:
                pno = task_q.get(timeout=1.0)
            except queue.Empty:
                continue
            if pno is None:
                break
            # 协作式暂停：处理完当前页才停，不强杀进程
            while paused_evt.is_set():
                time.sleep(0.5)
            if doc is None:
                doc = pymupdf.open(cfg["_pdf"])
            t0 = time.time()
            png = None
            try:
                png, dpi = render_page(doc, pno, cfg)
                text = ENGINES[cfg["ocr"]["engine"]](png, cfg, cpus)
                res_q.put({"page": pno, "method": "ocr", "text": text,
                           "dpi": dpi, "elapsed": round(time.time() - t0, 2), "error": None})
            except Exception as e:
                res_q.put({"page": pno, "method": "ocr", "text": "",
                           "dpi": None, "elapsed": round(time.time() - t0, 2),
                           "error": f"{type(e).__name__}: {e}"})
            finally:
                if png and os.path.exists(png):
                    os.unlink(png)
    finally:
        if doc is not None:
            doc.close()


# ─────────────────────────────────────── 后处理


def clean_page(text):
    """去噪声行 + 合并被排版拆断的段落。"""
    lines = []
    for raw in text.splitlines():
        line = raw.replace("\u3000", " ").replace("\xa0", " ").strip()
        if not line or BAD_LINE_RE.search(line):
            continue
        # 汉字之间被 OCR 插进来的空格
        line = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", line)
        line = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[，。！？；：、）】》])", "", line)
        line = re.sub(r"[ \t]{2,}", " ", line)
        lines.append(line)

    out, buf = [], ""
    for line in lines:
        if not buf:
            buf = line
            continue
        # 标题式短行：本身很短、没有句末标点，下一行却明显更长 —— 断开
        looks_like_heading = (
            len(buf) <= 25
            and not SENT_END_RE.search(buf)
            and len(line) > max(30, len(buf) * 2)
        )
        if (SENT_END_RE.search(buf) or LIST_START_RE.match(line)
                or HEADING_START_RE.match(line) or looks_like_heading):
            out.append(buf)
            buf = line
        else:
            sep = " " if (buf[-1].isascii() and buf[-1].isalnum()
                          and line[0].isascii() and line[0].isalnum()) else ""
            buf += sep + line
    if buf:
        out.append(buf)
    return out


def drop_running_heads(pages, n_pages):
    """跨页高频短行 = 页眉页脚。比按位置猜稳。"""
    freq = {}
    for paras in pages:
        for p in set(paras):
            if 0 < len(p) <= 30:
                freq[p] = freq.get(p, 0) + 1
    thresh = max(6, int(n_pages * 0.15))
    bad = {p for p, c in freq.items() if c >= thresh}
    return [[p for p in paras if p not in bad] for paras in pages]


def compress_ranges(nums):
    """[12,13,14,20] → '12-14,20'"""
    if not nums:
        return ""
    nums = sorted(nums)
    out, a, b = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == b + 1:
            b = n
            continue
        out.append(f"{a}-{b}" if b > a else str(a))
        a = b = n
    out.append(f"{a}-{b}" if b > a else str(a))
    return ",".join(out)


def suspect_pages(pages, min_lines=4, latin_ratio=30.0, pure_latin=3):
    """挑出「很可能是版式被啃坏」的页，用来定点重识别。

    判据来自实测：整页被识别成拉丁字母，通常是分栏、表格、底纹导致的，
    跟全局占比无关——所以必须逐页算，不能只看文档整体那个百分比。
    """
    bad = []
    for i, paras in enumerate(pages, 1):
        if len(paras) < min_lines:
            continue
        m = quality_metrics([paras])
        if (m["拉丁多于汉字的行占比"] > latin_ratio
                or m["纯拉丁乱码行"] >= pure_latin):
            bad.append(i)
    return bad


def quality_metrics(pages):
    """量化质量，不靠"看起来不错"验收。"""
    lines = [p for paras in pages for p in paras]
    n = max(len(lines), 1)
    latin_heavy = sum(1 for l in lines
                      if len(LATIN_RE.findall(l)) > len(CJK_RE.findall(l)))
    pure_latin = sum(1 for l in lines
                     if not CJK_RE.search(l) and len(LATIN_RE.findall(l)) > 6)
    spaced = sum(1 for l in lines
                 if re.search(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", l))
    return {
        "有效行": len(lines),
        "拉丁多于汉字的行占比": round(latin_heavy / n * 100, 1),
        "纯拉丁乱码行": pure_latin,
        "汉字夹空格": spaced,
    }


def assemble(doc_meta, pages, toc_map, cfg, stats):
    n_pages = len(pages)
    pages = drop_running_heads(pages, n_pages)

    if stats["peak"] > 0:
        cpu_line = (f"> 占用控制：{stats['profile']} 档，峰值 {stats['peak']:.0f}%，"
                    f"暂停 {stats['pauses']} 次  ")
    else:
        cpu_line = "> 占用控制：本次全部命中已有结果，未重新识别  "

    # 温度这一行必须如实写：有就说温度，没有就说没有，不能含糊
    if stats.get("temp_ok"):
        src = "LibreHardwareMonitor" if stats.get("temp_source") == "lhm" else "HWiNFO 日志"
        heat_line = (f"> 热控制：温度源 {src}，峰值 {stats['temp_peak']:.0f}℃，"
                     f"强制长休 {stats['long_rests']} 次  ")
    elif stats.get("temp_ok") is False:
        heat_line = (f"> 热控制：温度源不可用（{stats['temp_why']}），"
                     f"仅按占用率与负载预算限流  ")
    else:
        heat_line = ""

    md = [f"# {doc_meta['title']}", "",
          f"> 来源文件：`{doc_meta['file']}`  ",
          f"> PDF 页数：{n_pages}  ",
          f"> 生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M}  ",
          f"> 文本来源：文字层 {stats['text_pages']} 页 / OCR {stats['ocr_pages']} 页  ",
          f"> OCR 引擎：{stats['engine']}（{cfg['ocr']['lang']}, psm {cfg['ocr']['psm']}, "
          f"{cfg['render']['dpi']}dpi）  ",
          cpu_line]
    # 有才加，不加空串：引用块中间夹空行会断开，渲染出来是两段
    if heat_line:
        md.append(heat_line)
    if stats.get("abort"):
        md.append(f"> ⛔ 本次提前停止：{stats['abort']}"
                  f"（已完成页已落盘，重跑会接着做）  ")
    md += ["> 说明：OCR 结果仅可当索引与初读用；剂量、数字、专有名词请回原书核对。",
           "", "---", ""]

    pending = set(stats.get("pending") or [])
    for i, paras in enumerate(pages):
        pno = i + 1
        for level, title in toc_map.get(pno, []):
            md.append(f"{'#' * min(max(level + 1, 2), 4)} {title}")
            md.append("")
        md.append(f"<!-- PDF 第 {pno} 页 -->")
        if pno in pending:
            md.append("[本次未处理：中途停止或超时，重跑会自动补上]")
            md.append("")
        elif paras:
            for p in paras:
                md.append(p)
                md.append("")
        else:
            md.append("[本页未识别出文字，可能为空白页、插图页或扫描质量过差]")
            md.append("")
    return "\n".join(md)


# ─────────────────────────────────────── 主流程


def build_toc_map(doc):
    toc_map = {}
    try:
        for level, title, page in doc.get_toc():
            if page >= 1:
                toc_map.setdefault(page, []).append((level, title))
    except Exception:
        pass
    return toc_map


def run(pdf, out, cfg, args):
    t_start = time.time()
    doc = pymupdf.open(pdf)
    n_pages = len(doc)

    wanted = list(range(n_pages))
    if args.pages:
        wanted = parse_pages(args.pages, n_pages)
    log(f"打开 {os.path.basename(pdf)}：{n_pages} 页，本次处理 {len(wanted)} 页")

    toc_map = build_toc_map(doc)
    plan = probe(doc, cfg["ocr"]["text_layer_min_chars"])

    if args.force_ocr:
        for p in plan:
            p["usable"], p["reason"], p["text"] = False, "force-ocr", ""

    # 文字层按全文档统计：--pages 只决定"这次处理哪几页"，不能让产物
    # 里其他页的文字层凭空消失。ocr_pages 才是"本次要跑 OCR 的页"。
    text_pages = [p for p in plan if p["usable"]]
    ocr_pages = [p["page"] for p in plan if p["page"] in wanted and not p["usable"]]

    widths = [page_pixel_width(doc, p, cfg["render"]["dpi"]) for p in ocr_pages[:20]]
    if widths:
        log(f"待 OCR {len(ocr_pages)} 页，文字层可用 {len(text_pages)} 页，"
            f"渲染宽约 {max(widths)}px")
    est = len(ocr_pages) * args.est_sec / cfg["profile"]["workers"]
    if ocr_pages:
        log(f"粗估耗时 {est/60:.0f} 分钟（按 {args.est_sec:.1f}s/页 ÷ "
            f"{cfg['profile']['workers']} 并发，含冷却会更久）")

    if args.dry_run:
        for p in plan[:20]:
            tag = "文字层" if p["usable"] else "需OCR"
            log(f"  p{p['page']+1:>4} {tag}  {p['reason']}")
        doc.close()
        return None

    # 1) 文字层直接取，零成本零误差
    pages_text = {p["page"]: p["text"] for p in text_pages}

    # 2) 断点续跑
    work_dir = os.path.dirname(os.path.abspath(out))
    jsonl = os.path.join(work_dir, os.path.basename(out) + ".pages.jsonl")
    done = {}
    if args.resume and os.path.exists(jsonl):
        with open(jsonl, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("text") or rec.get("error"):
                    done[rec["page"]] = rec
        # 续跑的页必须回填正文，否则装配出来是空的
        for pno, rec in done.items():
            if rec.get("text"):
                pages_text[pno] = rec["text"]
        log(f"断点续跑：已有 {len(done)} 页结果，跳过")

    # 显式点名某几页 = 明确要求重做这几页，不能让缓存挡住。
    # 少了这一步，定点复跑会静默跳过全部目标页，什么也没修。
    if args.pages:
        cleared = [p for p in wanted
                   if p in done and done[p].get("method") == "ocr"]
        for p in cleared:
            done.pop(p, None)
            pages_text.pop(p, None)
        if cleared:
            log(f"显式指定页：作废 {len(cleared)} 页缓存，重新识别")

    # 文字层也落进 jsonl。否则任何一次 --pages 复跑，产物里其余文字层页
    # 都会变成空白——正文静默丢失，比直接报错难查得多。
    fresh_text = [p for p in text_pages if p["page"] not in done]
    if fresh_text:
        with open(jsonl, "a", encoding="utf-8") as f:
            for p in fresh_text:
                rec = {"page": p["page"], "method": "text", "text": p["text"],
                       "dpi": None, "elapsed": 0.0, "error": None}
                done[p["page"]] = rec
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    todo = [p for p in ocr_pages if p not in done]
    peak = 0.0
    pauses = 0
    temp_ok = temp_peak = None      # None = 本次没跑 OCR，无从判断
    temp_why, long_rests, abort_reason = "", 0, ""
    temp_source = ""

    if todo:
        cfg_run = dict(cfg)
        cfg_run["_pdf"] = os.path.abspath(pdf)

        paused_evt = mp.Event()
        factor = mp.Value("d", 1.0)
        gov = Governor(cfg, paused_evt, factor,
                       log_path=os.path.join(work_dir, "cpu_guard.log"),
                       batch_state=cfg.get("_batch"))
        gov.start()

        # 慢引擎（RapidOCR 单页近 9 秒）需要更深的缓冲：原版 workers*2
        # 只有 4 个槽位，闸门一暂停 worker 停消费，队列瞬间填满。
        task_q = mp.Queue(maxsize=max(16, cfg["profile"]["workers"] * 8))
        res_q = mp.Queue()
        procs = []
        try:
            for wi in range(cfg["profile"]["workers"]):
                p = mp.Process(target=worker_loop,
                               args=(task_q, res_q, paused_evt, cfg_run, wi),
                               daemon=True)
                p.start()
                procs.append(p)

            jsonl_f = open(jsonl, "a", encoding="utf-8")
            state = {"n": 0, "dispatched": 0, "sealed": False}

            def collector():
                while True:
                    # 只等「已派发」的页数，不等 todo 全量——中途停止时
                    # 未派发的页本来就不会有结果，硬等会永久挂住
                    if state["sealed"] and state["n"] >= state["dispatched"]:
                        return
                    try:
                        rec = res_q.get(timeout=1.0)
                    except queue.Empty:
                        # worker 全死了就别傻等，收摊
                        if state["sealed"] and procs and not any(p.is_alive() for p in procs):
                            log("  ! 所有 worker 已退出，停止收集")
                            return
                        continue
                    state["n"] += 1
                    n = state["n"]
                    pages_text[rec["page"]] = rec["text"]
                    done[rec["page"]] = rec
                    jsonl_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    jsonl_f.flush()
                    if rec["error"]:
                        log(f"  ✗ p{rec['page']+1} 失败：{rec['error']}")
                    if n % 10 == 0 or n == len(todo):
                        t = f"  温度 {gov.temp_now:.0f}℃" if gov.temp_ok else ""
                        log(f"进度 {n}/{len(todo)} 页  占用峰值 {gov.peak:.0f}%{t}  "
                            f"暂停 {gov.pauses} 次")

            ct = threading.Thread(target=collector, daemon=True)
            ct.start()

            # 派发 + 占空比：冷却时主进程睡，worker 空转，热量才有机会散掉
            burst = cfg["profile"]["burst_pages"]
            cooldown = cfg["profile"]["cooldown_s"]
            interrupted = False
            for i, pno in enumerate(todo):
                if gov.abort_evt.is_set():
                    interrupted = True
                    break
                while paused_evt.is_set() and not gov.abort_evt.is_set():
                    time.sleep(0.5)
                if gov.abort_evt.is_set():
                    interrupted = True
                    break
                if not _put_with_retry(task_q, pno, state):
                    interrupted = True
                    break
                state["dispatched"] += 1
                if (i + 1) % burst == 0:
                    wait = cooldown * factor.value
                    if wait >= 1:
                        log(f"冷却 {wait:.0f}s（burst {burst} 页）")
                        end = time.time() + wait
                        while (time.time() < end and not paused_evt.is_set()
                               and not gov.abort_evt.is_set()):
                            time.sleep(0.3)

            state["sealed"] = True
            ct.join(timeout=max(60, len(todo) * cfg["ocr"]["page_timeout_s"]))
            jsonl_f.close()
            peak, pauses = gov.peak, gov.pauses
            temp_ok, temp_peak = gov.temp_ok, gov.temp_peak
            temp_why, long_rests = gov.temp_why, gov.long_rests
            temp_source = gov.temp_source
            abort_reason = gov.abort_reason
            if interrupted and not abort_reason:
                abort_reason = "派发中断"
        finally:
            for _ in procs:
                task_q.put(None)
            for p in procs:
                p.join(timeout=5)
                if p.is_alive():
                    p.terminate()
            gov.stop()

    # 4) 装配
    pages = []
    for i in range(n_pages):
        t = pages_text.get(i, "")
        pages.append(clean_page(t) if t else [])

    stats = {
        "text_pages": sum(1 for p in plan if p["usable"]),
        "ocr_pages": len(ocr_pages),
        "engine": cfg["ocr"]["engine"],
        "profile": args.profile,
        "peak": peak,
        "pauses": pauses,
        "temp_ok": temp_ok,
        "temp_peak": temp_peak,
        "temp_why": temp_why,
        "temp_source": temp_source,
        "long_rests": long_rests,
        "abort": abort_reason,
        "pending": [p + 1 for p in todo if p not in done],
    }
    meta = {"title": os.path.splitext(os.path.basename(pdf))[0], "file": os.path.basename(pdf)}
    md = assemble(meta, pages, toc_map, cfg, stats)

    os.makedirs(work_dir, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)

    q = quality_metrics(pages)
    wall = time.time() - t_start

    # 验收要用的原始计数。assess() 只读这些，不再猜。
    pending_set = set(stats.get("pending") or [])
    empty_pages = [i + 1 for i, paras in enumerate(pages)
                   if not paras and (i + 1) not in pending_set]
    error_pages = sorted(p + 1 for p, rec in done.items() if rec.get("error"))
    cjk_total = sum(len(CJK_RE.findall(t)) for t in pages_text.values())

    summary = {
        "pdf": os.path.basename(pdf), "pages": n_pages,
        "text_pages": stats["text_pages"], "ocr_pages": stats["ocr_pages"],
        "wall_s": round(wall, 1), "peak_cpu": round(stats["peak"], 1),
        "pauses": pauses, "quality": q,
        "empty_pages": empty_pages, "error_pages": error_pages,
        "cjk_chars": cjk_total, "engine": stats["engine"],
        "temp_peak": round(stats["temp_peak"], 1) if stats.get("temp_ok") else None,
        "temp_source": stats.get("temp_ok"),
        "long_rests": stats["long_rests"],
        "aborted": stats.get("abort") or None,
        "pending_pages": stats.get("pending") or [],
        "elapsed_avg_s": round(sum(d["elapsed"] for d in done.values() if d.get("elapsed"))
                               / max(len(done), 1), 2) if done else None,
    }
    doc.close()

    log(f"完成 → {out}")
    heat = f"，温度峰值 {stats['temp_peak']:.0f}℃" if stats.get("temp_ok") else ""
    log(f"耗时 {wall/60:.1f} 分钟，占用峰值 {stats['peak']:.0f}%，"
        f"暂停 {pauses} 次，长休 {stats['long_rests']} 次{heat}")
    if stats.get("abort"):
        log(f"⛔ 提前停止：{stats['abort']}")
        if stats.get("pending"):
            log(f"   未处理 {len(stats['pending'])} 页，重跑同一条命令会继续")
    for k, v in q.items():
        log(f"  {k}: {v}")

    # 质量分诊：把「哪几页有问题」直接算出来，并拼成能复制的命令。
    # 只报一个百分比等于把判断留给用户，那一步不该让人做。
    suspects = []
    if "chi" in cfg["ocr"]["lang"] and stats["ocr_pages"]:
        suspects = suspect_pages(pages)
    if suspects:
        spec = compress_ranges(suspects)
        log(f"  ⚠ 可疑页 {len(suspects)} 页：{spec}")
        log("    这些页整页被识别成拉丁字母，多为分栏/表格/底纹。定点重识别：")
        log(f'    "$PY" -X utf8 ocr_lowload.py "{os.path.basename(pdf)}" '
            f'--pages {spec} --engine rapidocr --profile chill')
    elif (q["拉丁多于汉字的行占比"] > 5 and "chi" in cfg["ocr"]["lang"]
          and stats["ocr_pages"]):
        # 纯文字层的英文书整本都是拉丁行，那是正常的，不该报
        log("  ⚠ 拉丁行占比偏高但没定位到具体页，可能分散在多页，建议翻看开头几页")

    summary["suspect_pages"] = suspects

    # 结构对账：纯文本，秒级，不占 CPU。抓的是「整块丢失」——页没进队列、
    # 标题被漏收、跨页断段没缝、圈码脚注还留在正文。这些在任何基于字形的
    # 指标里都正常（字够、拉丁行不多），只能拿 PDF 的书签和页序对账。
    if cfg.get("verify", {}).get("structure", True) and getattr(args, "structure", True):
        try:
            import structure_check
            st = structure_check.check(pdf, out, cfg)
            summary["structure"] = st
            structure_check.report(st)
            if st["thin_pages"]:
                summary["suspect_pages"] = sorted(set(suspects + st["thin_pages"]))
                log(f"  → 先按 --pages {compress_ranges(st['thin_pages'][:12])} "
                    f"渲原页核对这几页是不是真丢")
            if st["missing_titles"]:
                log("  → 缺的标题要照 PDF 书签补回，别当成书里本来没有")
        except Exception as e:
            log(f"  结构检查跳过（不影响产物）：{type(e).__name__}: {e}")

    record_history({k: summary.get(k) for k in
                    ("pdf", "pages", "ocr_pages", "peak_cpu", "pauses",
                     "temp_peak", "empty_pages", "error_pages",
                     "suspect_pages", "aborted")})
    bits = []
    if suspects:
        bits.append(f"{len(suspects)} 页可疑")
    if summary["error_pages"]:
        bits.append(f"{len(summary['error_pages'])} 页报错")
    if pauses > 5:
        bits.append(f"暂停 {pauses} 次")
    if summary.get("aborted"):
        bits.append("提前停止")
    if bits:
        nudge_lessons("、".join(bits))
    return summary


# ─────────────────────────────────────── 验收
#
# 「这个文件跑干净了没有」必须由程序回答。只要还得靠人看一眼才能决定
# 下一个，批量就等于要人守着——那批量就没意义了。
# 所以这里把「干净」写成可执行的判据，而不是一句主观评价。


def assess(s, cfg):
    """判一个文件的产出：ok / fix / incomplete / bad。

    每条判据都对应一种实测见过的坏法，不用加权分数糊弄：
      incomplete  pending 没跑完，或被闸门提前停下
      bad         字密度过低、空页超四分之一 —— 整本性毛病，定点修没用
      fix         有具体页可换引擎重来：报错页、整页拉丁乱码、孤立空页
      ok          以上都没有
    """
    if not s:
        return {"level": "bad", "why": ["没有产出"], "pages": []}

    if s.get("aborted"):
        return {"level": "incomplete",
                "why": [f"提前停止：{s['aborted']}"], "pages": []}

    n = max(s.get("pages") or 1, 1)
    err = s.get("error_pages") or []
    susp = s.get("suspect_pages") or []
    empty = s.get("empty_pages") or []
    per_page = (s.get("cjk_chars") or 0) / n

    # 整本性毛病：换引擎也救不回来，别再耗电重试
    if s.get("ocr_pages") and "chi" in cfg["ocr"]["lang"] and per_page < 40:
        return {"level": "bad",
                "why": [f"平均每页 {per_page:.0f} 个汉字，密度过低"
                        f"（引擎 {s.get('engine')}，多半是语言包或扫描质量）"],
                "pages": []}
    if len(empty) > max(3, int(n * 0.25)):
        return {"level": "bad",
                "why": [f"{len(empty)}/{n} 页无字，超过四分之一"],
                "pages": []}

    # 结构对账抓到的「薄页」：有字，但只有中位数的三成不到。整页丢失、
    # 整页被当插图跳过，都会长成这样——字形指标看不出来，因为它们正常。
    thin = ((s.get("structure") or {}).get("thin_pages") or [])

    why, pages = [], []
    if err:
        why.append(f"{len(err)} 页识别报错")
        pages += err
    if susp:
        why.append(f"{len(susp)} 页整页拉丁乱码（分栏/表格/底纹）")
        pages += susp
    if empty:
        why.append(f"{len(empty)} 页无字")
        pages += empty
    if thin:
        why.append(f"{len(thin)} 页字数远低于中位数（疑似整页丢失）")
        pages += thin

    if not why:
        return {"level": "ok", "why": [], "pages": []}
    return {"level": "fix", "why": why, "pages": sorted(set(pages))}


def _score(s):
    """粗略比两轮产出谁更好。一页正文按 500 个汉字折算。"""
    if not s:
        return -10 ** 9
    bad = len(s.get("error_pages") or []) + len(s.get("suspect_pages") or [])
    return (s.get("cjk_chars") or 0) - 500 * bad


def _record_library(pdf, out, cfg, args, v, s):
    """把这本书登记进资产库，下次第零步先查这里。

    登记失败绝不打断 OCR：账本丢了可以重记，跑到一半的活不能白费。
    只记事实（页数、引擎、分歧率、耗时、判级），不记主观评价。
    """
    if not getattr(args, "library", True):
        return
    if not (cfg.get("library") or {}).get("enabled", True):
        return
    try:
        import library
        library.record(
            pdf, out, level=(v or {}).get("level"),
            method=f"{s.get('engine')} {cfg['ocr']['lang']}",
            divergence=(s.get("crosscheck") or {}).get("divergence_avg"),
            minutes=round((s.get("wall_s") or 0) / 60, 1), cfg=cfg)
        log("  已登记资产库；下次先跑 library.py check 再决定要不要 OCR")
    except Exception as e:
        log(f"  资产库登记失败（不影响产物）：{type(e).__name__}: {e}")


# ─────────────────────────────────────── 批量

INCOMPLETE_MARKS = ("本次未处理", "本次提前停止")

# 自修轮次：先换 RapidOCR（对分栏和表格更稳），再提 dpi 换 psm。
# 两轮之后还修不动，就是书本身的问题，给人留一行结论即可。
FIX_ROUNDS = [
    {"engine": "rapidocr", "dpi": None, "psm": None,
     "note": "换 RapidOCR 重识别"},
    {"engine": "tesseract", "dpi": 400, "psm": 4,
     "note": "提 dpi 到 400、psm 4 按单列重识别"},
]


def _with_over(cfg, **kv):
    """浅拷贝配置树，保住 _batch 引用。

    用 deepcopy 会把跨文件共享的热量字典一起复制走，累计就断了，
    等于每个文件重新开始算时长——安全设计白做。
    """
    c = dict(cfg)
    for k in ("ocr", "render", "profile", "thermal", "budget"):
        if k in c:
            c[k] = dict(c[k])
    for k, v in kv.items():
        if v is None:          # None = 这一项不动，不是把它设成 None
            continue
        if k in ("engine", "psm", "lang"):
            c["ocr"][k] = v
        elif k == "dpi":
            c["render"]["dpi"] = v
    return c


def _repair(pdf, out, cfg, args, s, v):
    """对一个判为 fix 的文件自己换招修，最多两轮。

    修完比修前更差就回滚——换招不是稳赚的事，不留退路等于拿正文赌运气。
    """
    jsonl = out + ".pages.jsonl"
    best_s, best_score = s, _score(s)

    for i, fx in enumerate(FIX_ROUNDS, 1):
        if v["level"] != "fix" or not v["pages"]:
            break
        spec = compress_ranges(v["pages"])
        log(f"  自修 {i}/{len(FIX_ROUNDS)}：第 {spec} 页 → {fx['note']}")

        bak = None
        if os.path.exists(jsonl):
            with open(jsonl, "rb") as f:
                bak = f.read()

        a = copy.copy(args)
        a.pages = spec
        c = _with_over(cfg, engine=fx["engine"], dpi=fx["dpi"], psm=fx["psm"])

        try:
            s2 = run(pdf, out, c, a)
        except Exception as e:
            log(f"  ✗ 自修失败：{type(e).__name__}: {e}")
            s2 = None

        sc = _score(s2)
        if s2 is None or sc < best_score:
            log(f"  自修反而更差（{sc} < {best_score}），回滚到修前")
            if bak is not None:
                with open(jsonl, "wb") as f:
                    f.write(bak)
            # 用修前结果重装配：全命中缓存，不重新识别，只重写 md
            a2 = copy.copy(args)
            a2.pages = None
            c2 = _with_over(cfg, engine=best_s.get("engine") or cfg["ocr"]["engine"],
                            dpi=None, psm=None)
            try:
                run(pdf, out, c2, a2)
            except Exception:
                pass
            break

        best_s, best_score = s2, sc
        v = assess(s2, cfg)
        log(f"  自修后：{v['level']}"
            + (f"，仍剩第 {compress_ranges(v['pages'])} 页" if v["pages"] else ""))

    return best_s, v


def _is_finished(out_path):
    """判断某个输出是不是已经跑完整了。中断过的 md 里有标记，要重跑。"""
    if not (os.path.exists(out_path) and os.path.getsize(out_path) > 200):
        return False
    try:
        with open(out_path, encoding="utf-8") as f:
            head = f.read(6000)
    except Exception:
        return False
    return not any(m in head for m in INCOMPLETE_MARKS)


def collect_inputs(target, recursive=False):
    """目录、通配符、单个文件都收。"""
    if os.path.isdir(target):
        pat = "**/*.pdf" if recursive else "*.pdf"
        return sorted(glob.glob(os.path.join(target, pat), recursive=recursive))
    if any(c in target for c in "*?["):
        return sorted(glob.glob(target, recursive=recursive))
    return [target]


def _load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st.get("files"), dict):
            return st
    except Exception:
        pass
    return {"files": {}, "profile": "", "runs": 0}


def _write_report(path, st, cfg, args):
    """批次报告。用户回来看的只有这一个文件，所以结论必须写在最前面。"""
    files = st["files"]
    ok = [k for k, v in files.items() if v.get("verdict") == "ok"]
    fix = [k for k, v in files.items() if v.get("verdict") == "fix"]
    bad = [k for k, v in files.items() if v.get("verdict") == "bad"]
    inc = [k for k, v in files.items() if v.get("verdict") == "incomplete"]
    fail = [k for k, v in files.items() if v.get("verdict") == "failed"]

    mins = sum(v.get("min") or 0 for v in files.values())
    peaks = [v["peak"] for v in files.values() if v.get("peak")]
    temps = [v["temp"] for v in files.values() if v.get("temp")]

    L = ["# OCR 批次报告", ""]
    head = (f"**{len(files)} 个文件：{len(ok)} 个通过自检"
            + (f"，{len(inc)} 个没跑完" if inc else "")
            + (f"，{len(fix) + len(bad)} 个需要你看一眼" if (fix or bad) else "")
            + (f"，{len(fail)} 个失败" if fail else "")
            + "。**")
    L += [head, ""]
    L += [f"- 累计识别耗时 {mins:.0f} 分钟，共跑 {st.get('runs', 1)} 次"
          + (f"；占用峰值 {max(peaks):.0f}%" if peaks else "")
          + (f"；温度峰值 {max(temps):.0f}℃" if temps else ""),
          f"- 档位 {args.profile}；报告更新于 {datetime.datetime.now():%Y-%m-%d %H:%M}",
          ""]

    if not (fix or bad or inc or fail):
        L += ["没有需要你处理的东西，其余都是干净的。", ""]

    if fix or bad:
        L += ["## 需要你看一眼", "",
              "这些是自修两轮（换引擎、提 dpi 改 psm）之后仍有残留页的文件。"
              "程序已经试过能试的手段，剩下的多半是原书问题：", "",
              "| 文件 | 结果 | 残留页 | 原因 |", "|---|---|---|---|"]
        for k in fix + bad:
            v = files[k]
            pgs = compress_ranges(v.get("left_pages") or []) or "—"
            L.append(f"| {k} | {v.get('verdict')} | {pgs} | "
                     f"{'；'.join(v.get('why') or [])} |")
        L.append("")

    if inc:
        L += ["## 没跑完", "",
              "被墙钟或温度闸门停下，已完成的页都在。重跑同一条命令会接着做：", ""]
        for k in inc:
            L.append(f"- {k}：{'; '.join(files[k].get('why') or [])}")
        L += ["", "```bash",
              f'python ocr_lowload.py "<目录>" --outdir "<输出目录>" '
              f'--profile {args.profile}',
              "```", ""]

    if fail:
        L += ["## 失败", ""]
        for k in fail:
            L.append(f"- {k}：{files[k].get('why', [''])[0]}")
        L.append("")

    L += ["## 全部结果", "",
          "| 文件 | 页 | 结果 | 耗时 | 占用峰值 | 温度峰值 | 引擎 |",
          "|---|---|---|---|---|---|---|"]
    for k in sorted(files):
        v = files[k]
        t = f"{v['temp']:.0f}℃" if v.get("temp") else "—"
        pk = f"{v['peak']:.0f}%" if v.get("peak") else "—"
        L.append(f"| {k} | {v.get('pages', '—')} | {v.get('verdict', '—')} | "
                 f"{v.get('min', 0):.1f} 分 | {pk} | {t} | {v.get('engine', '—')} |")
    L += ["", "---", "",
          "说明：`ok` = 通过自检；`fix` = 修过仍有残留页；`bad` = 整本性不合格；"
          "`incomplete` = 没跑完；`跳过` = 此前已完成。", ""]

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def run_batch(files, cfg, args):
    """一个接一个跑，闸门、热量预算、墙钟全部跨文件延续。

    这是批量模式的全部要点：如果每个文件都重置 60 分钟上限和 22 分钟
    热量预算，235 个文件就等于连续烧十几个小时，安全设计形同虚设。
    """
    t0 = time.time()
    state = {"t_start": t0, "hot_s": 0.0}
    cfg = dict(cfg)
    cfg["_batch"] = state
    max_min = float(cfg.get("budget", {}).get("max_minutes", 0) or 0)
    auto = getattr(args, "auto", True)

    total = len(files)
    first_dir = args.outdir or os.path.dirname(os.path.abspath(files[0]))
    os.makedirs(first_dir, exist_ok=True)
    st_path = os.path.join(first_dir, "_ocr_batch_state.json")
    rep_path = os.path.join(first_dir, "OCR_BATCH_REPORT.md")
    st = _load_state(st_path)
    st["runs"] = int(st.get("runs") or 0) + 1
    st["profile"] = args.profile

    log(f"批量模式：{total} 个文件，档位 {args.profile}"
        + (f"，总时长上限 {max_min:.0f} 分钟" if max_min else "，总时长不限"))
    log("热量预算与墙钟跨文件累计，不会每个文件重新计时")
    if auto:
        log("无人值守：每个文件跑完自己验收，不达标就换引擎重修")

    # 温度源前置检查。无人值守时「温度保护静默降级」是最危险的状态：
    # 跑了八小时才发现只有占用率兜底，那八小时就白赌了。宁可直接降档。
    if auto and cfg.get("thermal", {}).get("enabled", True):
        ok_t, why_t, src_t = False, "thermal.py 不在", ""
        if thermal is not None:
            r = thermal.probe(cfg["thermal"])
            ok_t, why_t, src_t = r["ok"], r.get("why", ""), r.get("source", "")
        if ok_t:
            log(f"温度源 {src_t} 就绪，四道闸全开")
        else:
            old_w = cfg["profile"]["workers"]
            cfg["profile"]["workers"] = max(1, old_w // 2)
            log(f"⚠ 温度源不可用（{why_t}）")
            log(f"  没有温度闸门还敢无人值守太冒险：并发 {old_w} → "
                f"{cfg['profile']['workers']}，只按 75% 占用率守")

    rows, skipped, failed = [], 0, 0
    for i, pdf in enumerate(files, 1):
        base = os.path.splitext(os.path.basename(pdf))[0]
        out = os.path.join(first_dir, base + ".md")

        if not args.force and _is_finished(out):
            skipped += 1
            log(f"[{i}/{total}] 已完成，跳过  {base}")
            prev = st["files"].get(base) or {}
            if prev.get("verdict") not in ("fix", "bad"):
                st["files"][base] = dict(prev, verdict="ok", status="跳过")
            continue

        used_min = (time.time() - state["t_start"]) / 60
        if max_min and used_min > max_min:
            log(f"⏹ 批次已跑 {used_min:.0f} 分钟，达上限 {max_min:.0f} 分钟。"
                f"还剩 {total - i + 1} 个文件未做，重跑同一条命令会接着做。")
            break

        log("")
        log("=" * 62)
        log(f"[{i}/{total}] {base}   （批次已用 {used_min:.0f} 分钟）")
        log("=" * 62)

        rec = {"file": base, "status": "失败", "why": [], "pages": 0,
               "min": 0, "peak": None, "temp": None, "engine": None}
        try:
            s = run(pdf, out, cfg, args)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            failed += 1
            log(f"✗ 这个文件失败：{type(e).__name__}: {e}（跳过，继续下一个）")
            rec.update(verdict="failed", why=[f"{type(e).__name__}: {e}"])
            rows.append(rec)
            st["files"][base] = rec
            with open(st_path, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
            continue

        if not s:
            rows.append({"file": base, "status": "仅方案", "verdict": "failed",
                         "why": ["dry-run 未产出"], "pages": 0, "min": 0})
            continue

        v = assess(s, cfg)
        if auto and v["level"] == "fix":
            s, v = _repair(pdf, out, cfg, args, s, v)
        elif auto and v["level"] == "incomplete":
            # 不是墙钟到点就再试一把：resume 会从断处接着做
            wall_out = max_min and used_min >= max_min
            if not wall_out and "墙钟" not in (s.get("aborted") or ""):
                log("  续跑一次（上次是中断，不是到点）")
                s2 = run(pdf, out, cfg, args)
                if s2:
                    s, v = s2, assess(s2, cfg)

        verdict = v["level"]
        _record_library(pdf, out, cfg, args, v, s)
        status = {"ok": "完成", "fix": "需复核", "bad": "不合格",
                  "incomplete": "部分"}.get(verdict, verdict)
        if verdict == "incomplete":
            left = s.get("pending_pages") or []
        else:
            left = v["pages"] if verdict == "fix" else []

        rec.update({
            "file": base, "status": status, "verdict": verdict,
            "why": v["why"], "left_pages": left,
            "pages": s["pages"], "ocr": s["ocr_pages"],
            "min": round(s["wall_s"] / 60, 1), "peak": s["peak_cpu"],
            "temp": s.get("temp_peak"), "engine": s.get("engine"),
            "cjk": s.get("cjk_chars"), "detail": s.get("aborted") or "",
        })
        rows.append(rec)
        st["files"][base] = rec
        # 每完成一个就落盘：断电重启后不至于全丢
        with open(st_path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)

        if verdict == "ok":
            log("  ✓ 自检通过")
        elif verdict == "fix":
            log(f"  ⚠ 修过仍有第 {compress_ranges(left)} 页有问题")
        elif verdict == "bad":
            log(f"  ✗ 不合格：{'；'.join(v['why'])}")

    # ── 汇总（用合并后的记录，跨多次运行都算）
    allrec = list(st["files"].values())
    log("")
    log("=" * 62)
    log("批次汇总")
    log("=" * 62)
    for r in allrec:
        if r.get("pages"):
            t = f"{r['temp']:>3.0f}℃" if r.get("temp") else "   —"
            pk = f"峰值{r['peak']:>3.0f}%" if r.get("peak") else "全文字层"
            log(f"  {r.get('status', ''):<4}{r['file'][:36]:<38}"
                f"{r['pages']:>4}页 {r.get('min', 0):>6.1f}分 {pk} {t}")
        else:
            log(f"  {r.get('status', ''):<4}{r['file'][:36]:<38} "
                f"{'；'.join(r.get('why') or [])}")

    total_min = (time.time() - t0) / 60
    n_ok = sum(1 for r in allrec if r.get("verdict") == "ok")
    n_need = sum(1 for r in allrec if r.get("verdict") in ("fix", "bad"))
    n_inc = sum(1 for r in allrec if r.get("verdict") == "incomplete")
    n_bad = sum(1 for r in allrec if r.get("verdict") == "failed")
    log("")
    log(f"累计 {len(allrec)} 个：自检通过 {n_ok}，需复核 {n_need}，"
        f"未跑完 {n_inc}，失败 {n_bad}；本次耗时 {total_min:.1f} 分钟")

    if auto:
        _write_report(rep_path, st, cfg, args)
        log(f"报告 → {rep_path}")
        if n_need or n_inc or n_bad:
            log("需要你处理的就是报告前两节列出的那几个，其余不用管。")
        else:
            log("全部通过自检，没有需要你处理的东西。")

    if args.json:
        print(json.dumps({
            "total": total, "ok": n_ok, "need_review": n_need,
            "incomplete": n_inc, "failed": n_bad,
            "minutes": round(total_min, 1), "report": rep_path,
            "rows": allrec,
        }, ensure_ascii=False, indent=2))
    record_history({"batch": total, "ok": n_ok, "need_review": n_need,
                    "incomplete": n_inc, "failed": n_bad,
                    "minutes": round(total_min, 1)})
    if auto and (n_need or n_inc or n_bad):
        nudge_lessons(f"{n_need} 个需复核、{n_inc} 个未跑完、{n_bad} 个失败中至少一项")
    return 0


def parse_pages(spec, n):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a) - 1, min(int(b), n)))
        else:
            out.append(int(part) - 1)
    return [p for p in out if 0 <= p < n]


def main():
    ap = argparse.ArgumentParser(description="低占用 OCR 流水线")
    ap.add_argument("pdf", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--profile", default=None,
                    help="chill / background / balanced / max")
    ap.add_argument("--workers", type=int, default=None, help="覆盖档位里的并发数")
    ap.add_argument("--affinity", type=int, default=None, help="覆盖亲和性核数（硬上限）")
    ap.add_argument("--engine", default=None, choices=["tesseract", "rapidocr"])
    ap.add_argument("--lang", default=None, help="默认 chi_sim；中英混排用 chi_sim+eng")
    ap.add_argument("--dpi", type=int, default=None)
    ap.add_argument("--pages", default=None, help="如 1-20,35,40-45")
    ap.add_argument("--force-ocr", action="store_true", help="忽略文字层全量 OCR")
    ap.add_argument("--no-resume", dest="resume", action="store_false")
    ap.add_argument("--dry-run", action="store_true", help="只出方案不跑")
    ap.add_argument("--est-sec", type=float, default=1.5, help="单页粗估秒数")
    ap.add_argument("--max-minutes", type=float, default=None,
                    help="单次运行墙钟上限，0 表示不限；默认取配置（60）")
    ap.add_argument("--no-thermal", dest="thermal", action="store_false",
                    help="不读温度，只按占用率限流")
    ap.add_argument("--config", default=None)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", action="store_true", help="只输出汇总 JSON")
    ap.add_argument("--outdir", default=None, help="批量模式下输出到哪个目录")
    ap.add_argument("--recursive", action="store_true", help="批量模式下递归子目录")
    ap.add_argument("--force", action="store_true",
                    help="批量模式下重跑已经完成的文件")
    ap.add_argument("--auto", dest="auto", action="store_true", default=True,
                    help="无人值守：自动验收、不达标自动换引擎重修、结束出报告（默认开）")
    ap.add_argument("--no-auto", dest="auto", action="store_false",
                    help="关闭自动验收与自修，跑完一个就直接下一个")
    ap.add_argument("--no-structure", dest="structure", action="store_false",
                    help="跳过结构对账（标题/整页丢失/断段/圈码）")
    ap.add_argument("--crosscheck", default=None, metavar="PAGES",
                    help="跑完对指定页做双引擎交叉验证，如 12-14,88")
    ap.add_argument("--crosscheck-out", default=None,
                    help="交叉验证结果写到哪个 JSON")
    ap.add_argument("--no-library", dest="library", action="store_false",
                    help="不把产物登记进资产库")
    ap.add_argument("--library-dir", default=None,
                    help="临时指定资产库目录（默认取 config.library.dir）")
    args = ap.parse_args()

    if args.self_test:
        return self_test(args)
    if not args.pdf:
        ap.error("需要输入 PDF")

    cfg = load_config(args.config)
    check_machine_fingerprint(cfg)
    resolve_paths(cfg)
    show_pending_lessons()
    prof_name = args.profile or cfg["default_profile"]
    prof = dict(cfg["profiles"][prof_name])
    if args.workers:
        prof["workers"] = args.workers
    if args.affinity:
        prof["affinity_cpus"] = args.affinity
    cfg["profile"] = prof
    args.profile = prof_name

    if args.engine:
        cfg["ocr"]["engine"] = args.engine
    if args.lang:
        cfg["ocr"]["lang"] = args.lang
    if args.dpi:
        cfg["render"]["dpi"] = args.dpi
    if args.dpi and args.dpi * 1.4 < cfg["render"]["max_pixel_width"]:
        cfg["render"]["max_pixel_width"] = max(cfg["render"]["max_pixel_width"], args.dpi * 15)

    if args.max_minutes is not None:
        cfg["budget"]["max_minutes"] = args.max_minutes
    if not args.thermal:
        cfg["thermal"]["enabled"] = False
    if args.library_dir:
        cfg.setdefault("library", {})["dir"] = args.library_dir

    cpus = apply_affinity(prof["affinity_cpus"])
    lower_priority()
    log(f"档位 {prof_name}：{prof['workers']} 并发 / 钉在 {len(cpus)} 核 / "
        f"burst {prof['burst_pages']} 页 后冷却 {prof['cooldown_s']}s")

    bd = cfg.get("budget", {})
    if bd.get("max_minutes"):
        log(f"时长上限 {bd['max_minutes']:.0f} 分钟；累计高负载 "
            f"{bd.get('hot_minutes_before_rest', 0):.0f} 分钟强制长休 "
            f"{bd.get('long_rest_s', 0):.0f}s")
    else:
        log("时长不限（--max-minutes 0）。长时间挂机请自己盯温度。")

    # dry-run 不启动闸门，这里补一次提示；正常运行由 Governor 自己报，
    # 两处都打会变成重复的两行
    if args.dry_run:
        if cfg.get("thermal", {}).get("enabled"):
            if thermal is None:
                log("温度源不可用：thermal.py 缺失，仅按占用率限流")
            else:
                ok, msg = thermal.describe(cfg["thermal"])
                log(("温度源：" if ok else "温度源不可用：") + msg)
        else:
            log("温度源已关闭（--no-thermal），仅按占用率限流")

    out = args.out or (os.path.splitext(args.pdf)[0] + ".md")

    # 目录 / 通配符 → 批量。一个接一个跑，闸门与预算跨文件延续。
    files = collect_inputs(args.pdf, recursive=args.recursive)
    if len(files) != 1 or os.path.isdir(args.pdf):
        if not files:
            log(f"没找到 PDF：{args.pdf}")
            return 2
        if args.out and not args.outdir:
            log("批量模式下第二个位置参数会被忽略，请用 --outdir 指定输出目录")
        if args.pages:
            log("注意：--pages 会应用到批次里每一个文件")
        return run_batch(files, cfg, args)

    summary = run(args.pdf, out, cfg, args)
    if summary and args.crosscheck:
        # 交叉验证是「抽查」，不是「重跑」：只对点名页跑两引擎，比完把分歧率
        # 记下来。它贵，所以默认不做；做完也不改产物，裁决仍然交给人。
        try:
            import crosscheck
            res = crosscheck.scan(args.pdf,
                                  parse_pages(args.crosscheck, summary["pages"]),
                                  cfg, out_path=args.crosscheck_out)
            summary["crosscheck"] = {
                "pages_checked": res["pages_checked"],
                "divergence_avg": res["divergence_avg"],
                "suspect_pages": res["suspect_pages"],
            }
        except Exception as e:
            log(f"交叉验证失败（不影响产物）：{type(e).__name__}: {e}")

    v = None
    if args.auto and summary:
        # 单文件也走同一套验收：自检不过就自己换招修，不把判断甩给人
        v = assess(summary, cfg)
        if v["level"] == "fix":
            log(f"自检发现第 {compress_ranges(v['pages'])} 页有问题，自动重修")
            summary, v = _repair(args.pdf, out, cfg, args, summary, v)
        level_cn = {"ok": "✓ 通过", "fix": "⚠ 修过仍有残留页",
                    "bad": "✗ 不合格", "incomplete": "⏸ 未跑完"}
        log(f"自检：{level_cn.get(v['level'], v['level'])}"
            + (f"（{'；'.join(v['why'])}）" if v["why"] else ""))
    if summary:
        # 判级给资产库用；没开 --auto 时也要有个结论，别把 ok/fix 混成未登记
        _record_library(args.pdf, out, cfg, args, v or assess(summary, cfg), summary)
    if args.json and summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def self_test(args):
    """造一份 6 页的假 PDF（2 页文字层 + 4 页纯图），跑通全链路。"""
    tmpd = tempfile.mkdtemp(prefix="ocrl_selftest_")
    pdf = os.path.join(tmpd, "selftest.pdf")
    doc = pymupdf.open()

    for i in range(2):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Text Layer Page {i+1}", fontsize=14)
        y = 140
        for k in range(6):
            page.insert_text(
                (72, y),
                f"Line {k+1}: this page carries a real embedded text layer, "
                f"so the pipeline must extract it directly without OCR.",
                fontsize=11)
            y += 22

    png = os.path.join(tmpd, "img.png")
    img = np.full((1600, 1200), 255, np.uint8)
    for k in range(8):
        cv2.putText(img, f"SCAN LINE {k+1}", (80, 180 + k * 150),
                    cv2.FONT_HERSHEY_SIMPLEX, 2.0, 0, 5)
    cv2.imwrite(png, img)
    for _ in range(4):
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, filename=png)

    doc.save(pdf)
    doc.close()
    log(f"自检 PDF: {pdf}")

    args.pages = None
    args.force_ocr = False
    args.dry_run = False
    args.resume = False
    args.json = False
    args.est_sec = 1.5
    args.profile = args.profile or "background"

    cfg = load_config(args.config)
    prof = dict(cfg["profiles"][args.profile])
    cfg["profile"] = prof
    apply_affinity(prof["affinity_cpus"])
    lower_priority()

    out = os.path.join(tmpd, "selftest.md")
    s = run(pdf, out, cfg, args)
    ok = s and s["peak_cpu"] < 80 and s["ocr_pages"] == 4 and s["text_pages"] == 2
    log(f"自检{'通过' if ok else '未通过'}：峰值 {s['peak_cpu'] if s else '?'}% ，"
        f"文字层 {s['text_pages'] if s else '?'} 页，OCR {s['ocr_pages'] if s else '?'} 页")
    return 0 if ok else 1


if __name__ == "__main__":
    import multiprocessing as mp
    mp.freeze_support()
    sys.exit(main() or 0)
