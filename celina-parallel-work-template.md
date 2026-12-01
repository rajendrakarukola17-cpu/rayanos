# Celina deployment — collaboration template

Fill in what you know and share the answers here. This is a planning file, not an installer; no passwords, API keys, tokens, private documents, or database files are needed.

## Your track: target and product decisions

- First target Ubuntu version:
- GNOME Shell version and session (Wayland or X11):
- RAM, CPU and graphics model:
- Test device: spare computer / disposable VM / main computer:
- Repository links you would like assessed:
- First-release features that are essential (e.g. desktop, text chat, voice, file search):
- Languages for voice and chat:
- Local-only, cloud optional, or both:
- First-release actions Celina should perform, if any:
- Features that can wait:
- Design references/screenshots (optional):

On the intended Linux test machine, these read-only commands can help you collect system details. Do not include command output containing anything you would rather keep private. No sudo is required.

```bash
cat /etc/os-release
gnome-shell --version 2>/dev/null || echo 'GNOME Shell not detected'
printf 'Session: %s\n' "${XDG_SESSION_TYPE:-unknown}"
free -h
lscpu | grep -E 'Model name|Architecture|^CPU\(s\):' || true
lspci 2>/dev/null | grep -Ei 'vga|3d|display' || true
```

If using Windows, macOS or a phone now, simply write the planned target details instead. Do not run project install/uninstall scripts, modify GRUB, enable services, edit security policy, change hash pins, or move databases as part of this task.

## Assistant track: repository and release gate

1. Classify test failures using existing logs and focused disposable tests; distinguish environment errors, outdated expectations and actual defects without weakening safety.
2. Inspect installer, recovery, desktop integration and Celina paths; fix scoped issues with tests in disposable copies.
3. Compare proposed upstream repositories and licensing; recommend keep/replace/defer per component.
4. Produce a prioritized pilot/deployment checklist, evidence and updated estimate. Do not claim production readiness until target-machine testing and security/data gates pass.

## Coordination

We do not need to edit the same source files in parallel. Share answers or an edited copy of this template; the assistant will review before making coordinated code changes. When offering new code, include the repository/path and describe your intended behavior. The assistant only works while a request is being processed; do not assume unattended background progress between messages.
