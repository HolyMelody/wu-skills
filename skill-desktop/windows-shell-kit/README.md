# Windows Shell Kit

A reusable, WSL-free Windows setup for AI coding tools. PowerShell 7 is the default for native Windows work; Git Bash remains available for Bash scripts.

## Contents

- WINDOWS-SHELL-PLAN.md: design and this machine's verification notes.
- AGENTS.md: short Codex-wide shell defaults.
- skills/windows-shell-use: choose and use PowerShell 7 or Git Bash.
- skills/windows-shell-doctor: diagnose and repair the Windows shell setup.
- LICENSE: MIT.

## Install the Codex guidance

Run in PowerShell 7 from this folder, after reviewing and backing up any existing global guidance:

    $codex = Join-Path $HOME ".codex"
    New-Item -ItemType Directory -Force -Path (Join-Path $codex "skills/windows-shell-use"), (Join-Path $codex "skills/windows-shell-doctor")
    Copy-Item ./AGENTS.md (Join-Path $codex "AGENTS.md")
    Copy-Item ./skills/windows-shell-use/SKILL.md (Join-Path $codex "skills/windows-shell-use/SKILL.md")
    Copy-Item ./skills/windows-shell-doctor/SKILL.md (Join-Path $codex "skills/windows-shell-doctor/SKILL.md")

If a destination exists, merge the rules instead of replacing unrelated content. Skills are invoked when relevant; they do not run in the background.

See WINDOWS-SHELL-PLAN.md for shell selection, verification, and safety boundaries.
