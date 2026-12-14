# Windows AI Shell 方案（不使用 WSL）

更新日期：2026-12-14

## 目标

让 Windows 上的 AI 编码工具稳定使用 PowerShell 7，同时保留 Git Bash 供 Bash 脚本和 Unix 风格工具使用。Windows 自带 Windows PowerShell 5.1 保留原样，不改名、不覆盖、不从系统目录移除。

## 本机布局

- PowerShell 7：默认终端和 Windows 自动化 shell。WinGet 显示 Microsoft.PowerShell 7.7.1.0 已安装。
- Git Bash：需要 Bash 语法时显式使用 C:/Program Files/Git/bin/bash.exe。不要使用裸 bash，因为 Windows 可能先解析到系统 WSL 启动器。
- Windows Terminal：统一入口，PowerShell 7 为默认 profile，Git Bash 作为可选 profile。
- Codex：~/.codex/AGENTS.md 放跨项目适用的短规则；两个 skills 分别处理日常使用与环境诊断。
- fastsh：可作为后续可选优化。它只影响经由 fastsh 执行的命令，不替代 Codex 自己的终端配置或全局规则。

## Shell 选择规则

1. Windows 管理、文件系统、注册表、进程、PowerShell cmdlet 和普通 Windows 命令默认用 pwsh。
2. Bash 脚本、#!/usr/bin/env bash、Bash 数组/条件语法等明确依赖 Bash 的任务，用 Git Bash 的 bash.exe。
3. 不因某个命令失败就换另一个 shell 重跑。先查看错误及部分副作用；只有确认命令尚未执行或可安全重试后才重试。
4. 复杂多行命令保存为临时 .ps1 或 .sh，减少多层引号转义。
5. 命令调用要使用所选 shell 的语法、路径格式和转义规则。

## 本机验证

- winget list --id Microsoft.PowerShell --exact：Microsoft.PowerShell 7.7.1.0，winget source。
- 调用 %LOCALAPPDATA%/Microsoft/WindowsApps/pwsh.exe：输出 7.7.1；WindowsApps 别名指向 Microsoft.PowerShell MSIX。
- where.exe pwsh：能找到 Codex 附带的 7.7.0 和 WindowsApps 的 pwsh.exe。Codex 启动进程会优先解析其随附的 7.7.0；它同样是 PowerShell 7。
- Windows Terminal：WinGet 安装成功，版本 1.25.3131.0。
- Git for Windows 已安装；Git Bash 在 C:/Program Files/Git/bin/bash.exe。

## 全局规则与 skills

Codex 的全局 AGENTS.md 只保存跨项目都适用的短约定。windows-shell-use 处理日常 shell 选择；windows-shell-doctor 处理版本、PATH、Git Bash、Windows Terminal 与 Codex 规则的检查和修复。Skills 是按任务触发的流程，不是后台服务，也不会自动接管电脑。

## 安装到另一台机器

将 skills/windows-shell-use 和 skills/windows-shell-doctor 复制到 %USERPROFILE%/.codex/skills/，将本目录 AGENTS.md 的规则合并到 %USERPROFILE%/.codex/AGENTS.md。先备份目标机已有文件；不要覆盖 Windows 系统 PowerShell 5.1。

## 安全边界

不设置 Explorer 登录 shell，不更改系统 powershell.exe，不安装或启用 WSL，也不把 Git Bash 描述为完整 Linux。fastsh 源码改造是单独的后续任务。
