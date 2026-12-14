---
name: windows-shell-doctor
description: Diagnose and repair PowerShell 7, Git Bash, PATH, Windows Terminal, or Codex global shell setup on Windows.
---

# Windows shell doctor

Inspect first, then make the smallest change that fixes the reported problem.

1. Check where.exe pwsh, pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()', winget list --id Microsoft.PowerShell --exact, and where.exe bash.
2. Resolve Git Bash explicitly from Git for Windows, commonly C:/Program Files/Git/bin/bash.exe; validate it with --version.
3. Check Windows Terminal with Get-Command wt -ErrorAction SilentlyContinue and inspect the user's settings before changing profiles. Back up settings before editing and preserve other profiles and preferences.
4. Check %USERPROFILE%/.codex/AGENTS.md and the installed windows-shell-use skill. Back up existing files and merge only the Windows shell rules; never replace unrelated global guidance.
5. If PowerShell 7 is absent and WinGet is available, install Microsoft.PowerShell from the winget source. If installation reports a failure, stop and report its exact output before trying another installer.
6. Verify each change in a fresh process. Distinguish the installed PowerShell executable from a tool-bundled runtime on PATH.
7. Never overwrite, rename, or remove C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe. Do not launch WSL when the requested shell is Git Bash.

Explain which settings changed, how they were backed up, the executable and version observed, and any remaining limitation.
