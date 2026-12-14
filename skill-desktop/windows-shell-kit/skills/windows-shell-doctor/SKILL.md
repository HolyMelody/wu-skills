---
name: windows-shell-doctor
description: Diagnose and repair PowerShell 7, Sill Bash, Git Bash, PATH, Windows Terminal, or Codex global shell setup on Windows.
---

# Windows shell doctor

Inspect first, then make the smallest change that fixes the reported problem.

1. Check where.exe pwsh, pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()', winget list --id Microsoft.PowerShell --exact, and the explicit Git Bash executable.
2. Check %LOCALAPPDATA%/Programs/sill/bash.exe and sill.exe --version. For Codex integration, parse ~/.codex/config.toml and confirm mcp_servers.sill points to bash.exe with args ["--mcp"]. Check codex mcp list when available.
3. Check the user's PATH includes the Sill directory and inspect Windows Terminal settings before changing profiles. Back up settings before editing and preserve other profiles/preferences.
4. Check %USERPROFILE%/.codex/AGENTS.md and the installed Windows shell skills. Back up existing files and merge only the shell rules; never replace unrelated global guidance.
5. If Sill is absent and the user wants it installed, verify the selected official release and its asset checksum before running its installer. If installation or checksum verification fails, stop and report the exact result.
6. Verify changes in a fresh process. Restart Codex after changing MCP settings, then confirm the Sill tools appear in the new session.
7. Never overwrite, rename, or remove C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe. Do not launch WSL when the requested Bash implementation is Sill or Git Bash.

Explain which settings changed, how they were backed up, the executable and version observed, and any remaining limitation.
