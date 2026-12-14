# Windows Shell Kit

A reusable, WSL-free Windows setup for AI coding tools. PowerShell 7 is the default for native Windows work; Sill provides a Bash-compatible execution path for agents.

## Contents

- WINDOWS-SHELL-PLAN.md: design and this machine's verification notes.
- AGENTS.md: short Codex-wide shell defaults.
- skills/windows-shell-use: choose and use PowerShell 7 or Sill Bash.
- skills/windows-shell-doctor: diagnose and repair the Windows shell setup.
- LICENSE: MIT.

## Install the Codex guidance

Run in PowerShell 7 from this folder after reviewing and backing up any existing global guidance. Copy the AGENTS.md rules into %USERPROFILE%/.codex/AGENTS.md and the two skill folders into %USERPROFILE%/.codex/skills/. Merge existing files instead of replacing unrelated guidance.

## Sill

The Sill upstream installer supports Windows x64, a user PATH entry, and Codex MCP registration. Verify the release and published SHA-256 before installing. Its MCP tools become available after restarting Codex. Keep PowerShell 7 as the native Windows shell and use Sill for Bash syntax.

Sill project: github.com/lemonadesaltbagel/sill

See WINDOWS-SHELL-PLAN.md for shell selection, local verification, and safety boundaries.
