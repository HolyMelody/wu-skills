# Windows AI Shell 方案（不使用 WSL）

更新日期：2026-12-14

## 目标

让 Windows 上的 AI 编码工具用 PowerShell 7 处理原生 Windows 管理与命令，用 Sill 处理 Bash 语法，并保留 Git Bash 作为兼容工具。Windows 自带 Windows PowerShell 5.1 保留原样，不改名、不覆盖、不从系统目录移除。

## 本机布局

- PowerShell 7：Windows Terminal 默认页签；也适合文件系统、进程、注册表和 PowerShell 脚本。
- Sill 0.6.4：原生 Windows Bash。Codex 通过 MCP 使用它执行 Bash 命令；它不依赖 Git Bash、MSYS2 或 WSL。已安装到 %LOCALAPPDATA%/Programs/sill 并加入用户 PATH。
- Git Bash：保留为可选兼容工具；Git for Windows 本身仍用于 Git。需要 MSYS 专属行为时，使用 C:/Program Files/Git/bin/bash.exe。
- Windows Terminal：PowerShell 7 为默认页签，同时提供 Sill Bash 和 Git Bash 页签。
- Codex：~/.codex/AGENTS.md 放短的全局 shell 约定；两个 skills 分别处理日常使用与环境诊断。Codex MCP 配置由官方 Sill 安装器合并写入，旧文件备份为 config.toml.bak。

## Shell 选择规则

1. Windows 管理、文件系统、注册表、进程、PowerShell cmdlet 和普通 Windows 命令默认用 pwsh。
2. Bash 脚本、Makefile、POSIX shell 语法和 Bash 工具链优先用 Codex 的 Sill MCP 工具；Codex MCP 工具在应用启动时载入，首次配置后需重启 Codex。
3. Sill MCP 不可用时，显式使用 Git Bash 的完整路径。不要靠裸 bash 猜解释器。
4. 不因某个命令失败就换另一个 shell 重跑。先查看错误及部分副作用；只有确认命令尚未执行或可安全重试后才重试。
5. 复杂多行命令保存为临时 .ps1 或 .sh，减少多层引号转义。

## 本机验证

- WinGet：Microsoft.PowerShell 7.7.1.0 已安装；WindowsApps 的 pwsh.exe 输出 7.7.1。Codex 进程也能解析其附带的 PowerShell 7.7.0。
- Windows Terminal：WinGet 安装成功，版本 1.25.3131.0；默认 profile 为 PowerShell 7。
- Git Bash：C:/Program Files/Git/bin/bash.exe，GNU Bash 5.2.15。
- Sill：最新 GitHub Release v0.6.4（2026-11-04）；官方 zip SHA-256 为 450bae8dd6ce4eb12cc9beea0a4cdd830d6457775b047cd0281a497e3448be19，与下载文件一致。bash.exe 与 sill.exe 均输出 0.6.4。
- smoke test：Sill Bash 命令成功；创建并读取中文目录内的中文文件名，PowerShell 回读内容正常。
- Codex：config.toml 可被 Python TOML 解析；codex mcp list 显示 sill enabled。重启桌面应用后才能在新会话中调用 MCP 工具。

## Sill 的适用边界

Sill 项目 README 报告了作者自己的 108 项一致性套件结果和 AI 任务测试。它适合减少 AI 写 Bash 时遇到的 Windows 参数、路径和编码摩擦；这些是项目自测结果，不代表所有 Linux 命令都兼容。Windows 信号语义、coproc、sudo/apt/systemctl 等仍有限或不支持。需要完整 Linux 环境时，这套方案不提供等价物。

## 安装到另一台机器

安装 PowerShell 7 和 Git for Windows，然后从 Sill 官方 Releases 下载对应版本的 Windows zip 和 installer。审阅 installer 与发布校验值后，用 PowerShell 7 执行 installer 并传入 -AddToPath -Mcp codex。安装前备份 Codex config.toml。将本目录的两个 skill 文件复制到 %USERPROFILE%/.codex/skills/，把 AGENTS.md 规则合并到 %USERPROFILE%/.codex/AGENTS.md。重启 Codex 后验证 MCP 工具。

## 安全边界

不设置 Explorer 登录 shell，不更改系统 powershell.exe，不安装或启用 WSL，也不把 Sill 或 Git Bash 描述为完整 Linux。
