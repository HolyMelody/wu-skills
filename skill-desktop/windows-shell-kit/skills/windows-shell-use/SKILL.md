---
name: windows-shell-use
description: Choose and use PowerShell 7 or Sill Bash for Windows command-line tasks, scripts, paths, quoting, and command troubleshooting.
---

# Windows shell use

Choose the shell from the command's language and the tools it needs.

- Use PowerShell 7 (pwsh) for native Windows administration, PowerShell syntax, Windows paths, and ordinary Windows commands.
- Use Sill's Codex MCP tools for Bash scripts, Makefiles, POSIX shell syntax, and Unix-style tool chains. Chain dependent commands in one MCP call; separate calls are not ordered relative to one another.
- If Sill MCP is unavailable, use Git Bash from the installed Git for Windows directory. Do not assume a bare bash command chooses the right interpreter.
- Keep each command in one shell. Do not translate or retry a failed command in another shell until checking the failure and any partial side effects.
- Match quoting, environment-variable syntax, pipelines, and paths to the selected shell. For long commands, use a temporary .ps1 or .sh file.
- Before installing, changing PATH, or editing global settings, inspect existing state and preserve unrelated configuration.
- Report the selected executable when the choice affects correctness.
