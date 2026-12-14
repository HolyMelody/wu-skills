# Windows shell defaults for Codex

- On Windows, use PowerShell 7 (pwsh) by default for native Windows commands, files, processes, and PowerShell syntax.
- Use Git for Windows Bash only when the task or script explicitly requires Bash syntax. Resolve its executable from Git for Windows; do not invoke bare bash, which may resolve to the WSL launcher.
- Keep Windows PowerShell 5.1 at System32/WindowsPowerShell/v1.0/powershell.exe untouched.
- Do not retry a failed command in a different shell until checking whether it partially ran and whether repeating it is safe.
- For long or heavily quoted commands, write a temporary .ps1 or .sh file and execute it with the intended shell.
- When shell choice matters, state which engine will run the command and validate the executable/version when changing machine configuration.
