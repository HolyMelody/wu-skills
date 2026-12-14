# Windows shell defaults for Codex

- On Windows, use PowerShell 7 (pwsh) by default for native Windows commands, files, processes, and PowerShell syntax.
- For Bash scripts, Makefiles, and POSIX shell syntax, prefer the Sill MCP tools when available. If Sill MCP is unavailable, use Git for Windows Bash by its explicit executable path. Do not invoke bare bash because it may resolve to an unrelated launcher.
- Keep Windows PowerShell 5.1 at System32/WindowsPowerShell/v1.0/powershell.exe untouched.
- Do not retry a failed command in a different shell until checking whether it partially ran and whether repeating it is safe.
- For long or heavily quoted commands, write a temporary .ps1 or .sh file and execute it with the intended shell.
- After adding or changing a Codex MCP server, start a new Codex application session before expecting the tool to appear.
