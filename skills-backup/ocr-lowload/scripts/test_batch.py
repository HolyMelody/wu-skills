#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_batch.py — 批量模式的确定性测试，不需要 PDF。

验四件事：
  1. 闸门的墙钟读的是批次起点，不是本文件起点（否则 235 个文件等于无上限）
  2. 累计高负载秒数挂在共享字典上，跨文件延续
  3. 中断过的 md 会被识别为「没跑完」，重跑不会误跳过
  4. 目录收集只认 .pdf

跑法：python test_batch.py
"""
import json
import multiprocessing as mp
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ocr_lowload as L  # noqa: E402


def base_cfg():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "config", "default.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["thermal"] = {"enabled": False}          # 测试不依赖真实硬件
    cfg["budget"] = dict(cfg["budget"])
    cfg["profile"] = dict(cfg["profiles"]["background"])
    return cfg


def make_gov(cfg, batch_state=None):
    return L.Governor(cfg, mp.Event(), mp.Value("d", 1.0),
                      log_path=None, batch_state=batch_state)


def t_wall_clock_shared():
    cfg = base_cfg()
    cfg["budget"]["max_minutes"] = 1
    # 假装批次 10 分钟前就开始了
    st = {"t_start": time.time() - 600, "hot_s": 0.0}
    g = make_gov(cfg, st)
    assert g.started == st["t_start"], "闸门没用批次起点"

    g.start()
    for _ in range(40):                 # 最多等 4 秒
        if g.abort_reason:
            break
        time.sleep(0.1)
    g.stop()
    assert "时长上限" in g.abort_reason, f"没按批次墙钟中止，实际：{g.abort_reason!r}"
    return "批次墙钟累计生效：一开始就判定已超时"


def t_hot_shared():
    cfg = base_cfg()
    cfg["budget"].update({"hot_minutes_before_rest": 1, "long_rest_s": 60,
                          "hot_threshold_pct": 0, "max_minutes": 0})
    st = {"t_start": time.time(), "hot_s": 120.0}   # 已累计 2 分钟高负载
    g = make_gov(cfg, st)
    assert g.hot_accum == 120.0, "读不到共享的热量累计"

    g.start()
    for _ in range(50):
        if g.long_rests:
            break
        time.sleep(0.1)
    g.stop()
    assert g.long_rests >= 1, "共享热量已超阈值却没触发长休"
    assert st["hot_s"] < 120.0, f"长休后没把共享计时清零（还是 {st['hot_s']:.0f}）"
    return "热量预算跨文件延续，长休后正确清零"


def t_single_mode_isolated():
    """不传 batch_state 时必须还是每文件独立，不能互相污染。"""
    cfg = base_cfg()
    g = make_gov(cfg, None)
    g.hot_accum += 5
    assert g.hot_accum == 5.0
    g2 = make_gov(cfg, None)
    assert g2.hot_accum == 0.0, "单文件模式被污染了"
    return "单文件模式仍然各自独立"


def t_incomplete_detection():
    d = tempfile.mkdtemp(prefix="ocrbatch_")
    good = os.path.join(d, "a.md")
    bad = os.path.join(d, "b.md")
    with open(good, "w", encoding="utf-8") as f:
        f.write("# 正常\n> 文本来源：文字层 10 页\n" + "正文" * 200)
    with open(bad, "w", encoding="utf-8") as f:
        f.write("# 中断\n> ⛔ 本次提前停止：温度 95℃ ≥ 94℃\n" + "正文" * 200)
    assert L._is_finished(good) is True, "正常的 md 被误判为未完成"
    assert L._is_finished(bad) is False, "中断的 md 被误判为已完成"
    assert L._is_finished(os.path.join(d, "nope.md")) is False
    return "中断的产物能识别出来，重跑不会误跳过"


def t_collect_inputs():
    d = tempfile.mkdtemp(prefix="ocrbatch_")
    for name in ("x.pdf", "y.PDF", "z.txt"):
        open(os.path.join(d, name), "w").close()
    got = [os.path.basename(p) for p in L.collect_inputs(d)]
    assert "x.pdf" in got, "漏了 pdf"
    assert "z.txt" not in got, "收进了 txt"
    # Windows 的 glob 不区分大小写，.PDF 也会收进来，这是想要的行为
    assert "y.PDF" in got, f"大写扩展名被漏掉：{got}"
    assert len(got) == 2, f"收多或收少了：{got}"
    return "目录收集只认 PDF，大小写都认"


def t_suspect_pages():
    good = ["第一节 计算机网络体系结构",
            "计算机网络是将地理位置不同的具有独立功能的多台计算机，通过通信设备连接起来。",
            "从组成上看，计算机网络由硬件、软件和协议三部分组成，缺一不可。",
            "按照覆盖范围可以分为局域网、城域网和广域网三类。",
            "分层设计的好处是每一层只关心自己的职责，层与层之间通过接口交互。"]
    bad = ["LARA BERR MRA NODE", "ADDR PORT SRC DST TABLE",
           "ROW COL 88 99 XY", "SRC DST 12 34 56 78"]
    got = L.suspect_pages([good, bad])
    assert got == [2], f"分诊结果不对：{got}"
    # 页数太少的不该被判死（短页本来就没几行）
    assert L.suspect_pages([bad[:2]]) == [], "短页被误判"
    return "能挑出坏页，短页不误判"


def t_compress_ranges():
    assert L.compress_ranges([12, 13, 14, 20]) == "12-14,20"
    assert L.compress_ranges([5]) == "5"
    assert L.compress_ranges([3, 1, 2]) == "1-3"
    assert L.compress_ranges([]) == ""
    return "页码压缩正确（1,2,3 → 1-3）"


def t_assess():
    cfg = {"ocr": {"lang": "chi_sim"}}
    base = dict(pages=100, ocr_pages=100, cjk_chars=50000, engine="tesseract",
                error_pages=[], suspect_pages=[], empty_pages=[], aborted=None)
    assert L.assess(None, cfg)["level"] == "bad"
    assert L.assess(dict(base, aborted="墙钟到点"), cfg)["level"] == "incomplete"
    # 每页 10 个汉字：整本性密度过低，判 bad，不再浪费电重试
    assert L.assess(dict(base, cjk_chars=1000), cfg)["level"] == "bad"
    # 少量空页/可疑页：可定点修，判 fix 并给出页码
    v = L.assess(dict(base, suspect_pages=[3, 7, 8], empty_pages=[2]), cfg)
    assert v["level"] == "fix" and v["pages"] == [2, 3, 7, 8], v
    # 空页超过四分之一：整本性问题，判 bad
    assert L.assess(dict(base, empty_pages=list(range(1, 30))), cfg)["level"] == "bad"
    # 干净 → ok
    assert L.assess(base, cfg)["level"] == "ok"
    return "验收分级判据正确（bad/fix/ok/incomplete）"


def t_affinity_mask():
    # 整数 = 独占该核；这是 worker 的正确传法
    assert L._affinity_mask(3) == [3]
    # 列表 = 取第一个（兼容旧的进程级用法）
    assert L._affinity_mask([0, 1, 2]) == [0]
    assert L._affinity_mask([]) == []
    # 曾经的 bug：所有 worker 都传 list 走 cpus[:1]，N 路并发挤一个核，
    # 实测比分核慢 2.2 倍。worker 现在必须传整数核号。
    return "核号归一：整数独占，列表取首核"


def t_choose_dpi():
    rc = {"dpi": 300, "min_dpi": 200, "max_pixel_width": 4000}
    # 页面正常：不降
    dpi, over = L.choose_dpi(lambda d: 1600, rc)
    assert (dpi, over) == (300, False), (dpi, over)
    # 稍宽：300dpi 4200px 超限，240dpi 3360px 达标 → 停在 240
    dpi, over = L.choose_dpi(lambda d: 14 * d, rc)
    assert dpi == 240 and not over, (dpi, over)
    # 超宽页：降到下限 200 仍超宽 → 不得越过 200，宁可超宽
    dpi, over = L.choose_dpi(lambda d: 9999, rc)
    assert dpi == 200 and over, (dpi, over)
    # 没配 min_dpi 的旧配置：默认下限也是 200
    dpi, over = L.choose_dpi(lambda d: 9999, {"dpi": 300, "max_pixel_width": 4000})
    assert dpi == 200, dpi
    return "dpi 下限 200，宁可超宽不进崩坏区"


class _FlakyQ:
    """假队列：前 fail_times 次 put 抛 Full，之后成功；max_full=True 则永远满。"""

    def __init__(self, fail_times=0, max_full=False):
        self.fail_times = fail_times
        self.max_full = max_full
        self.puts = 0

    def put(self, item, timeout=None):
        self.puts += 1
        if self.max_full:
            raise L.queue.Full()
        if self.fail_times > 0:
            self.fail_times -= 1
            raise L.queue.Full()


def t_put_with_retry():
    state = {"n": 0, "dispatched": 0, "sealed": False}
    # 场景 A：慢引擎偶发队满（3 次以内）→ 同一页重试，不丢页
    q = _FlakyQ(fail_times=3)
    ok = L._put_with_retry(q, 7, state, max_stalls=6, wait_s=0, timeout_s=0.01,
                           hard_deadline_s=5)
    assert ok, "偶发队满不该判死"
    assert q.puts == 4, q.puts
    # 场景 A2：每次队满期间都有新结果 → 永远重置计数，直到塞进去
    q2 = _FlakyQ(fail_times=2)
    state2 = {"n": 0, "dispatched": 0, "sealed": False}
    import threading as _th

    def bump():
        for v in (1, 2, 3):
            _th.Event().wait(0.02)
            state2["n"] = v

    t = _th.Thread(target=bump, daemon=True)
    t.start()
    ok2 = L._put_with_retry(q2, 8, state2, max_stalls=6, wait_s=0.01,
                            timeout_s=0.01, hard_deadline_s=5)
    assert ok2, "有新结果就不该判死"
    # 场景 B：队列永远满且无新结果 → 判卡死返回 False
    q3 = _FlakyQ(max_full=True)
    state3 = {"n": 0, "dispatched": 0, "sealed": False}
    ok3 = L._put_with_retry(q3, 9, state3, max_stalls=4, wait_s=0,
                            timeout_s=0.01, hard_deadline_s=60)
    assert not ok3, "真卡死必须返回 False"
    return "慢引擎不误判卡死、不丢页；真卡死会停"


def t_partition_cpus():
    # 没有 peers：行为与旧版一致，取前 n 个核
    assert L.partition_cpus(8, 4, set()) == ([0, 1, 2, 3], False)
    # 另一实例占了前 4 核：自动拿后 4 核
    assert L.partition_cpus(8, 4, {0, 1, 2, 3}) == ([4, 5, 6, 7], True)
    # 部分占用：从空闲核里取
    assert L.partition_cpus(8, 4, {0, 1}) == ([2, 3, 4, 5], True)
    # 空闲核不足 2 个：不硬挤，退回全核重叠、靠闸门退让
    assert L.partition_cpus(8, 4, {0, 1, 2, 3, 4, 5, 6}) == ([0, 1, 2, 3], False)
    # 分区后核数也不会超过档位申请
    assert L.partition_cpus(8, 5, {0}) == ([1, 2, 3, 4, 5], True)
    return "多实例自动分区：避开已被占的核，空闲不足则退回闸门兜底"


def t_pending_lessons():
    import tempfile, os as _os
    md = """# 经验日志

### 2026-12-05 | 某书 | [未核验]
- 症状：整页只出 3 行
- 原因：dpi 掉进崩坏区
- 处理：提 min_dpi
- 核验：

### 2026-12-05 | 另一书 | [已核验 2026-12-06]
- 症状：不该被挑出来
- 处理：无
"""
    fd, p = tempfile.mkstemp(suffix=".md")
    with _os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(md)
    try:
        items = L.pending_lessons(path=p)
        assert len(items) == 1, items            # 已核验的不算
        head_line, sym = items[0]
        assert "[未核验]" in head_line and head_line.startswith("2026-12-05"), head_line
        assert "3 行" in sym, sym
    finally:
        _os.unlink(p)
    return "待核验经验能被解析，已核验不误报"


def main():
    tests = [t_wall_clock_shared, t_hot_shared, t_single_mode_isolated,
             t_incomplete_detection, t_collect_inputs,
             t_suspect_pages, t_compress_ranges, t_assess,
             t_affinity_mask, t_choose_dpi, t_put_with_retry,
             t_partition_cpus, t_pending_lessons]
    fails = 0
    for t in tests:
        try:
            msg = t()
            print(f"  ✓ {t.__name__:<26} {msg}")
        except AssertionError as e:
            fails += 1
            print(f"  ✗ {t.__name__:<26} {e}")
    print()
    print("全部通过" if not fails else f"{fails} 项失败")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
