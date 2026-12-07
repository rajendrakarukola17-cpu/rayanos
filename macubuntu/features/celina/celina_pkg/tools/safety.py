"""Path- and shell-safety policies (extracted from tools/__init__.py).

Contains sensitive-path detection, catastrophic-command pattern matching,
and ripglob exclusion globs. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import re
from pathlib import Path

from celina_pkg import config

# --- Safety Policies (driven by neural-schema.json + hard core floor) ---
_SENSITIVE_PARTS = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".netrc",
    ".git-credentials",
    "keyrings",
    "Login Data",
    "cookies.sqlite",
    ".ai-env",
} | set(config.PROTECTED_PATHS)

_SENSITIVE_FILENAMES = frozenset(
    {
        ".ai-env",
        "borg.env",
        "env",
        "id_rsa",
        "id_ed25519",
        ".netrc",
        ".git-credentials",
    }
)

_SKIP_SEARCH_DIRS = {
    ".git",
    ".cache",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".local",
    "snap",
    ".mozilla",
    ".config",
    ".ssh",
    ".gnupg",
    "terminal_full_output",
}

_PROTECTED_PROCESSES = {
    "systemd",
    "gnome-shell",
    "gnome-session",
    "mutter",
    "xwayland",
    "dbus-daemon",
    "pipewire",
    "wireplumber",
    "pulseaudio",
    "ydotoold",
    "ollama",
    "celina",
    "celly",
    "celina-island",
    "python3",
    "init",
    "sshd",
    "networkmanager",
}

_CATASTROPHIC_SHELL_PATTERNS = [
    re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/(\s|$)|~(\s|$)|/\*)"),
    re.compile(r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+(/(\s|$)|~(\s|$)|/\*)"),
    re.compile(r"\bmkfs(\.[a-z0-9]+)?\b"),
    re.compile(r"\bdd\s+if="),
    re.compile(r":\(\)\s*\{"),
    re.compile(r">\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|mmcblk)"),
    re.compile(r"\bchmod\s+-R\s+777\s+/(\s|$)"),
    re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba)?sh\b"),
    re.compile(r"\bchown\s+-R\s+.*\s+/(\s|$)"),
    re.compile(r"\bchmod\s+-R\s+[0-7]{3,4}\s+/(\s|$)"),
    re.compile(r"\bshred\b"),
    re.compile(r"\bformat\s+"),
    re.compile(r">\s*/dev/(fd|hd|hd[a-z]|sd[a-z]|nvme[0-9]|vd[a-z]|mmcblk|ram)"),
    re.compile(
        r"\b(curl|wget|fetch|python|perl|ruby|php|node|deno|bun|go|rust|cargo|npm|pip|apt|dpkg|yum|dnf|pacman|apk|xbps|emerge|snap|flatpak|brew|port|pkg|choco|scoop|winget)\b[^|]*\|\s*(sudo\s+)?(ba)?sh\b"
    ),
    re.compile(r"\$\(.*rm.*\)"),
    re.compile(r"\`.*rm.*\`"),
]


def _is_sensitive_path(path: Path) -> bool:
    resolved = path.expanduser().resolve()
    if resolved.name in _SENSITIVE_FILENAMES:
        return True
    if resolved == config.ENV_FILE.resolve():
        return True
    return any(part in _SENSITIVE_PARTS for part in resolved.parts)


def _is_within_home(path: Path) -> bool:
    try:
        path.expanduser().resolve().relative_to(config.HOME.resolve())
        return True
    except ValueError:
        return False


def _is_cross_device(src: Path, dst: Path) -> bool:
    """Return True if `src` and `dst` live on different filesystems.

    Used by move_file to label cross-device moves (copy+delete semantics)
    so callers and the undo journal know the mutation isn't a simple rename.
    """
    import os as _os

    try:
        src_st = _os.stat(src)
        dst_parent = dst.parent if dst.exists() else dst
        dst_st = _os.stat(dst_parent)
        return src_st.st_dev != dst_st.st_dev
    except OSError:
        # If we can't stat, conservatively assume cross-device so the caller
        # treats it as copy+delete rather than rename.
        return True


def _rg_sensitive_globs() -> list[str]:
    """Build ripgrep --glob exclusion pairs for all sensitive paths/filenames.

    Returns a flat list like ["--glob", "!.ssh/**", "--glob", "!**/id_rsa", ...]
    so ripgrep never surfaces credential/key material even if the caller
    forgets to pass custom globs.
    """
    globs: list[str] = []
    for part in sorted(_SENSITIVE_PARTS):
        if "/" in part:
            globs.extend(["--glob", f"!{part}/**"])
        else:
            globs.extend(["--glob", f"!.{part}/**" if not part.startswith(".") else f"!{part}/**"])
    for fname in sorted(_SENSITIVE_FILENAMES):
        globs.extend(["--glob", f"!**/{fname}"])
    # Also exclude the env file explicitly
    globs.extend(["--glob", f"!{config.ENV_FILE}"])
    # Diagnostic transcripts can contain user prompts and tool output; they
    # are not useful search targets and can make no-match results misleading.
    globs.extend(["--glob", "!**/terminal_full_output/**"])
    return globs


def _filter_rg_output(out: str) -> str:
    """Filter ripgrep output lines whose file path matches a sensitive path."""
    kept: list[str] = []
    for ln in out.splitlines():
        if not ln:
            continue
        # rg format: path:lineno:content  (path may contain colons on Windows, but not on Linux)
        first_colon = ln.find(":")
        if first_colon == -1:
            kept.append(ln)
            continue
        fpath = Path(ln[:first_colon])
        if _is_sensitive_path(fpath):
            continue
        kept.append(ln)
    return "\n".join(kept)


def is_catastrophic_command(command: str) -> bool:
    return any(pat.search(command) for pat in _CATASTROPHIC_SHELL_PATTERNS)
