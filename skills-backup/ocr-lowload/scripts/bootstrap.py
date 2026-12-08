# -*- coding: utf-8 -*-
"""环境自举：换机后把 OCR 运行环境补齐。

设计原则（每条都有出处）：
- 默认只检测、出方案；加 --fix 才动手。环境改动必须显式。
- 能全自动的（pip 依赖、LHM 下载解压）自动做；需要管理员权限或
  GUI 一次确认的（LHM Web Server 开关、开机自启计划任务），绝不
  假装成功——把步骤逐条写给用户。
- 下载：GitHub 官方 release 直连失败换 ghfast.top 镜像（实测代理
  环境下直连 502、镜像可用，见 references/踩坑清单.md）。
- 机器指纹不一致时先提醒校准（doctor --calibrate），bootstrap 只
  负责把工具补齐，不替代标定。
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PY = sys.executable

# LibreHardwareMonitor：绿色免安装，net472 包直接解压可用。
LHM_VERSION = "0.9.6"
LHM_URLS = [
    f"https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/"
    f"download/v{LHM_VERSION}/LibreHardwareMonitor-net472.zip",
    f"https://ghfast.top/https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/"
    f"releases/download/v{LHM_VERSION}/LibreHardwareMonitor-net472.zip",
]

TESSDATA_URLS = [
    "https://github.com/tesseract-ocr/tessdata_fast/raw/main/{lang}.traineddata",
    "https://ghfast.top/https://github.com/tesseract-ocr/tessdata_fast/raw/main/{lang}.traineddata",
]

DESKTOP = os.path.join(os.environ.get("USERPROFILE", ""), "Desktop")


def head(t):
    print(f"\n── {t} " + "─" * max(0, 52 - len(t)))


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def cfg_load():
    p = os.path.join(os.path.dirname(HERE), "config", "default.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"读配置失败：{e}")
        return {}


def download(urls, dest, min_bytes=500_000):
    """依次尝试镜像列表，字节下限做基本完整性校验。返回 True/False。"""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    for url in urls:
        try:
            print(f"    ↓ {url[:80]}...")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r, \
                 open(dest, "wb") as f:
                n = 0
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    n += len(chunk)
            if n < min_bytes:
                print(f"      ✗ 只有 {n} 字节，可疑，试下一个镜像")
                continue
            print(f"      ✓ {n // 1024} KB")
            return True
        except Exception as e:
            print(f"      ✗ {type(e).__name__}: {e}")
    return False


# ──────────────────────────────── 各项检查与修复

def check_python_deps(fix=False):
    head("Python 依赖")
    need = {"pymupdf": "PyMuPDF", "cv2": "opencv-python-headless",
            "numpy": "numpy", "psutil": "psutil"}
    missing = [pkg for mod, pkg in need.items()
               if __import__("importlib").util.find_spec(mod) is None]
    if not missing:
        print("  ✓ 全部就位")
        return True
    if fix:
        print(f"  安装缺失：{' '.join(missing)}")
        r = subprocess.run([PY, "-m", "pip", "install", *missing,
                            "-q", "--disable-pip-version-check"])
        print(f"  {'✓ pip 安装完成' if r.returncode == 0 else '✗ pip 安装失败，看上面报错'}")
        return r.returncode == 0
    print(f"  ✗ 缺 {', '.join(missing)}")
    print(f"    自动方案：\"{PY}\" -m pip install {' '.join(missing)}")
    return False


def check_rapidocr(cfg, fix=False):
    """本机架构：RapidOCR 不是 pip 包，是 Umi-OCR 附带的 RapidOCR-json.exe 子进程。

    所以这里查的是 paths.rapidocr 的 exe 存在性；换机后 pip 装个新
    RapidOCR 也行，但那是「工具雷达」流程的事，要先过基准测试。
    """
    head("RapidOCR 引擎（Umi-OCR 附带）")
    p = (cfg.get("paths") or {}).get("rapidocr", "")
    if p and os.path.exists(p):
        print(f"  ✓ {p}")
        return True
    print(f"  ✗ 配置路径失效：{p}")
    print("    手动方案：下载 Umi-OCR（https://github.com/hiroi-sora/Umi-OCR/releases），")
    print("    把 RapidOCR-json.exe 的完整路径写进 config → paths.rapidocr")
    print("    注意：换新 OCR 引擎属于「工具雷达」流程——先跑基准测试页对比质量，")
    print("    再实测 CPU 足迹，通过后才接入（见 SKILL.md 工具雷达一节）。")
    return False


def check_tesseract(cfg, fix=False):
    head("Tesseract 引擎")
    p = (cfg.get("paths") or {}).get("tesseract", "")
    exe = p if p and os.path.exists(p) else shutil.which("tesseract")
    if not exe:
        if fix:
            print("  尝试 winget 安装（UB-Mannheim 构建，含中文包向导外默认英文）...")
            r = subprocess.run(["winget", "install", "-e", "--id",
                                "UB-Mannheim.TesseractOCR", "--silent",
                                "--accept-package-agreements",
                                "--accept-source-agreements"])
            if r.returncode == 0:
                # winget 装完 PATH 不在当前进程，按已知默认位置探测
                for cand in (
                        rf"C:\Program Files\Tesseract-OCR\tesseract.exe",
                        os.path.expandvars(
                            r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
                    if os.path.exists(cand):
                        exe = cand
                        break
        if not exe:
            print("  ✗ 未安装")
            print("    自动方案：winget install -e --id UB-Mannheim.TesseractOCR")
            print("    手动方案：https://github.com/UB-Mannheim/tesseract/wiki 下载安装器")
            print("    装完把 tesseract.exe 路径写进 config/default.json → paths.tesseract")
            return False
    print(f"  ✓ {exe}")
    # 语言包：中文书必须有 chi_sim（tessdata_fast 体积小，精度够打底）
    tessdata = (cfg.get("paths") or {}).get("tessdata", "") \
        or os.path.join(os.path.dirname(exe), "tessdata")
    have = set()
    if os.path.isdir(tessdata):
        have = {f[:-len(".traineddata")] for f in os.listdir(tessdata)
                if f.endswith(".traineddata")}
    miss = {"chi_sim", "eng"} - have
    if not miss:
        print("  ✓ 语言包 chi_sim + eng")
        return True
    print(f"  {'…' if fix else '✗'} 语言包缺 {miss}")
    if fix:
        for lang in sorted(miss):
            dest = os.path.join(tessdata, f"{lang}.traineddata")
            urls = [t.format(lang=lang) for t in TESSDATA_URLS]
            if download(urls, dest, min_bytes=200_000):
                print(f"  ✓ {lang}.traineddata 已就位")
            else:
                print(f"  ✗ {lang} 下载失败（两个镜像都不通），手动下载放到 {tessdata}")
                return False
        return True
    urls = [t.format(lang="chi_sim") for t in TESSDATA_URLS]
    print(f"    自动方案（bootstrap --fix 会下载）：{urls[1]}")
    return False


def check_lhm(cfg, fix=False):
    """温度源：LHM 绿色版。下载解压全自动，Web Server 开关和自启要用户。"""
    head("温度源（LibreHardwareMonitor + Web Server）")
    cfg_url = (cfg.get("thermal") or {}).get("lhm_url", "")
    # 1) 服务在不在
    try:
        import urllib.error
        with urllib.request.urlopen("http://127.0.0.1:8085/data.json", timeout=3) as r:
            if r.status == 200:
                print("  ✓ Web Server 已在运行（127.0.0.1:8085）")
                return True
    except Exception:
        pass
    # 2) 程序在不在
    lhm_dir = None
    for d in (os.path.join(DESKTOP, "LibreHardwareMonitor"),
              os.path.join(os.environ.get("USERPROFILE", ""), "LibreHardwareMonitor")):
        if os.path.isdir(d):
            lhm_dir = d
            break
    if lhm_dir and not fix:
        print(f"  △ 程序已在 {lhm_dir} 但 Web Server 没开（或没启动）")
        print("    需要你做（管理员权限的事，脚本不假装能代劳）：")
        print("      1. 右键 LibreHardwareMonitor.exe → 以管理员身份运行")
        print("      2. Options → Web Server → 勾选启用，端口 8085")
        print("      3.（可选）注册开机自启，见下面的 schtasks 命令")
        return False
    if not lhm_dir:
        dest_zip = os.path.join(DESKTOP, "LibreHardwareMonitor.zip")
        if fix:
            print(f"  下载 LHM v{LHM_VERSION} 到桌面并解压...")
            if not download(LHM_URLS, dest_zip):
                print("  ✗ 下载失败。手动下载上面的地址，解压到桌面 LibreHardwareMonitor\\ 文件夹")
                return False
            lhm_dir = os.path.join(DESKTOP, "LibreHardwareMonitor")
            with zipfile.ZipFile(dest_zip) as z:
                z.extractall(lhm_dir)
            os.remove(dest_zip)
            print(f"  ✓ 已解压到 {lhm_dir}")
        else:
            print(f"  ✗ 未安装（含 Web Server 的温度源是本 skill 的安全前提）")
            print(f"    自动方案：bootstrap --fix 会下载 v{LHM_VERSION} 到桌面并解压")
            print(f"    手动方案：LHM_URLS[0] 下载，解压到桌面")
    # 无论刚装还是已有，运行与配置都需要管理员 + GUI 一次确认
    print("    剩下两步必须你来（需要管理员权限，脚本能做的不 Guess）：")
    print("      1. 右键 LibreHardwareMonitor.exe → 以管理员身份运行")
    print("      2. Options → Web Server → 启用，端口 8085（与 config 的 lhm_url 一致）")
    print("      3. 开机自启（管理员 PowerShell 执行）：")
    print("         schtasks /Create /TN LibreHardwareMonitorWeb /TR "
          f"\"{os.path.join(lhm_dir or DESKTOP, 'LibreHardwareMonitor.exe')}\" "
          "/SC ONLOGON /RL HIGHEST /F")
    return False


def check_fingerprint(cfg):
    """机器变了先提醒校准——工具补齐了不等于档位曲线还能用。"""
    head("机器指纹")
    try:
        import ocr_lowload as L
        if L.check_machine_fingerprint(cfg):
            print("  ✓ 与 config 记录一致，档位曲线可直接沿用")
            return
        print("  △ 机器变了。档位曲线是旧机器实测的，直接跑有风险。")
        print("    下一步：先跑 bootstrap --fix 把工具补齐，再跑 doctor --calibrate 重新标定")
    except Exception as e:
        print(f"  ! 指纹检查不可用（{e}）")


def main():
    ap = argparse.ArgumentParser(description="OCR skill 环境自举")
    ap.add_argument("--fix", action="store_true",
                    help="自动安装可自动的部分（pip 依赖、语言包、LHM 下载解压、winget）")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    cfg = cfg_load()
    print("OCR 低占用流水线 · 环境自举"
          + ("（--fix 模式：将实际安装）" if args.fix else "（仅检测，加 --fix 才安装）"))
    print(f"  管理员权限：{'有' if is_admin() else '无'}")

    check_fingerprint(cfg)
    check_python_deps(args.fix)
    check_tesseract(cfg, args.fix)
    check_rapidocr(cfg, args.fix)
    check_lhm(cfg, args.fix)

    print("\n结论：能自动的都做完/列清了。需要你动手的只有带『需要你做』字样的条目，")
    print("做完重跑一次本脚本（不带 --fix）确认全部 ✓。")


if __name__ == "__main__":
    main()
