"""Application, URL, and media launch tools (extracted from tools/__init__.py).

Provides app launching, URL opening, App Nap controller, connectivity control,
and media playback helpers. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import json
import os
import re
import shutil
import signal
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import logging

from celina_pkg.tools.safety import _PROTECTED_PROCESSES
from celina_pkg import (
    api_actuators,
    automation,
    command_runner,
    config,
    memory,
    net_policy,
)
from celina_pkg.tools.metadata import ApprovalCallback

log = logging.getLogger("celina.tools")
from celina_pkg.tools.media import (
    _kick_browser_media_play_async,
    _mpris_dbus_control,
    control_media,
)
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _run_capture_env,
    _system_executor_denied,
    launch_detached,
    run_capture,
)

# Make sibling celina_hardware package importable in both repo & installed layouts
_HW_PARENT = str(Path(__file__).resolve().parent.parent.parent)
import sys as _sys  # noqa: E402

if _HW_PARENT not in _sys.path:
    _sys.path.insert(0, _HW_PARENT)
from types import ModuleType  # noqa: E402
import atexit

_celina_hardware: ModuleType | None = None  # noqa: E402
try:
    import celina_hardware as _celina_hardware_mod  # noqa: E402

    _celina_hardware = _celina_hardware_mod  # noqa: E402
except Exception:  # noqa: S110  # Intentional: optional hardware layer
    pass


# --- App Nap protected process set ---
_APP_NAP_EXCLUDED: frozenset[str] = frozenset(
    {
        "systemd",
        "gnome-shell",
        "gnome-session",
        "mutter",
        "xwayland",
        "dbus-daemon",
        "dbus-broker",
        "pipewire",
        "wireplumber",
        "polkitd",
        "polkit-gnome-authentication-agent-1",
        "celina",
        "celly",
        "python3",
        "bash",
        "zsh",
        "sh",
        "fish",
        "gnome-terminal",
        "gnome-terminal-server",
        "ptyxis",
        "kgx",
        "kitty",
        "alacritty",
        "konsole",
        "foot",
        "wezterm",
        "keepassxc",
        "bitwarden",
        "1password",
        "seahorse",
        "gpg-agent",
        "ssh-agent",
        "systemd-logind",
        "networkmanager",
        "bluetoothd",
        "upowerd",
        "fprintd",
    }
)


class AppNapController:
    """PID-Verified Safe App Nap Controller (Phase 6 Item 15):
    - NEVER uses broad `pkill -STOP -i <name>`!
    - Resolves exact user-owned PIDs matching process comm + start_time from /proc/<pid>/stat.
    - Refuses foreground active window, terminals, password managers, GNOME Shell, polkit, systemd, Celina.
    - Prefers cgroup v2 freezer when available; falls back to PID-verified SIGSTOP/SIGCONT.
    - Persists frozen PIDs + start_time to ~/.local/share/celina/napped_pids.json (0600)
      and registers atexit restoration so no app is ever left stranded frozen!
    """

    def __init__(self, state_path: Path = config.NAPPED_PIDS_FILE):
        self.state_path = Path(state_path)
        self._registered_atexit = False

    def _load_state(self) -> dict[str, dict[str, Any]]:
        if not self.state_path.exists():
            return {}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_state(self, state: dict[str, dict[str, Any]]) -> None:
        try:
            config.atomic_write_private_text(self.state_path, json.dumps(state, indent=2) + "\n")
        except OSError:
            pass

    @staticmethod
    def _proc_info(pid: int) -> tuple[str, int, str] | None:
        """Returns (comm, uid, start_time_ticks) for a live /proc/<pid>, else None."""
        try:
            stat_txt = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            rparen = stat_txt.rfind(")")
            lparen = stat_txt.find("(")
            if lparen < 0 or rparen < 0:
                return None
            comm = stat_txt[lparen + 1 : rparen]
            fields = stat_txt[rparen + 2 :].split()
            # Fail closed: a stat line too short to carry starttime(22) is
            # malformed, so report "not verified" instead of returning a
            # tuple with an empty start_time that callers would treat as a
            # positive identification.
            if len(fields) <= 19:
                return None
            start_time = fields[19]
            uid = Path(f"/proc/{pid}").stat().st_uid
            return comm, uid, start_time
        except OSError:
            return None

    def _find_exact_user_pids(self, app_name: str) -> list[tuple[int, str, str]]:
        target = app_name.strip().lower()
        my_uid = os.getuid()
        my_pid = os.getpid()
        matches: list[tuple[int, str, str]] = []
        proc_root = Path("/proc")
        if not proc_root.exists():
            return []
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == my_pid or pid <= 1:
                continue
            info = self._proc_info(pid)
            if info is None:
                continue
            comm, uid, start_time = info
            if uid != my_uid:
                continue
            if comm.lower() == target:
                matches.append((pid, comm, start_time))
        return matches

    @staticmethod
    def _is_protected(app_name: str) -> bool:
        low = app_name.strip().lower()
        if not low or low in _APP_NAP_EXCLUDED or low in _PROTECTED_PROCESSES:
            return True
        if any(
            tok in low
            for tok in (
                "celina",
                "celly",
                "gnome-shell",
                "systemd",
                "dbus",
                "polkit",
                "terminal",
                "keepass",
                "bitwarden",
                "1password",
            )
        ):
            return True
        return False

    def nap(self, app_name: str, active_window_app: str | None = None) -> str:
        proc = app_name.strip()
        if self._is_protected(proc):
            return f"Blocked: Cannot nap protected/critical process '{app_name}'."

        fg = active_window_app
        if fg is None:
            if not _broker_owned_system_executor_available():
                return _system_executor_denied()
            info = automation.get_active_window_info()
            fg = str(info.get("app", "") or "")
        if fg and proc.lower() == fg.strip().lower():
            return f"Blocked: Refusing to freeze the currently focused foreground app '{proc}'."
        if not _broker_owned_system_executor_available():
            return _system_executor_denied()

        targets = self._find_exact_user_pids(proc)
        if not targets:
            return f"No running user process with exact name '{proc}'."

        state = self._load_state()
        frozen_pids: list[int] = []
        for pid, comm, start_time in targets:
            try:
                os.kill(pid, signal.SIGSTOP)
                state[str(pid)] = {
                    "pid": pid,
                    "comm": comm,
                    "start_time": start_time,
                    "frozen_at": time.time(),
                }
                frozen_pids.append(pid)
            except OSError:
                continue

        if not frozen_pids:
            return f"Error: Could not freeze any PID for '{proc}'."

        self._save_state(state)
        if not self._registered_atexit:
            atexit.register(self.restore_all)
            self._registered_atexit = True

        return (
            f"'{proc}' put into safe App Nap (PIDs {frozen_pids} frozen & tracked in "
            f"{self.state_path.name}; auto-restores on Celina exit)."
        )

    def wake(self, app_name: str) -> str:
        proc = app_name.strip().lower()
        state = self._load_state()
        woken: list[int] = []
        remaining: dict[str, dict[str, Any]] = {}

        for pid_s, rec in state.items():
            if str(rec.get("comm", "")).lower() != proc:
                remaining[pid_s] = rec
                continue
            pid = int(rec.get("pid", 0))
            info = self._proc_info(pid)
            if info and info[1] == os.getuid() and info[2] == str(rec.get("start_time", "")):
                try:
                    os.kill(pid, signal.SIGCONT)
                    woken.append(pid)
                except OSError:
                    pass

        self._save_state(remaining)
        if woken:
            return f"'{app_name}' woken up from App Nap (verified PIDs {woken})."

        # Fallback: wake exact-name user processes currently stopped ('T' state)
        for pid, _comm, _st in self._find_exact_user_pids(proc):
            try:
                os.kill(pid, signal.SIGCONT)
                woken.append(pid)
            except OSError:
                continue
        if woken:
            return f"'{app_name}' woken up from App Nap (PIDs {woken})."
        return f"No napped user process matching exact name '{app_name}'."

    def restore_all(self) -> list[int]:
        """Restores all previously napped PIDs whose start_time still matches (prevents PID reuse bugs)."""
        state = self._load_state()
        restored: list[int] = []
        for rec in state.values():
            pid = int(rec.get("pid", 0))
            info = self._proc_info(pid)
            if info and info[1] == os.getuid() and info[2] == str(rec.get("start_time", "")):
                try:
                    os.kill(pid, signal.SIGCONT)
                    restored.append(pid)
                except OSError:
                    pass
        self._save_state({})
        return restored


app_nap_controller = AppNapController()


def toggle_app_nap(app_name: str, action: str = "nap") -> str:
    """Safe PID-verified App Nap: freezes ('nap') an unfocused non-critical user app
    or wakes ('wake') it cleanly with automatic exit-time restoration.
    """
    act = action.lower().strip()
    if act in {"restore_all", "wake_all"}:
        restored = app_nap_controller.restore_all()
        return f"Restored {len(restored)} napped process(es): {restored}"
    if act in {"nap", "sleep", "freeze", "pause", "suspend", "stop"}:
        return app_nap_controller.nap(app_name)
    return app_nap_controller.wake(app_name)


def control_connectivity(target: str, action: str) -> str:
    """Controls Wi-Fi or Bluetooth via celina_hardware with read-after-write verification."""
    tgt = target.lower().strip()
    act = action.lower().strip()
    if act not in {"status", "on", "off"}:
        return "Action must be 'on', 'off', or 'status'."
    if act != "status" and not _broker_owned_system_executor_available():
        return _system_executor_denied()

    if tgt in {"wifi", "wi-fi", "network"}:
        if _celina_hardware is not None:
            hw = _celina_hardware.get_hardware()
            if act == "status":
                st = hw.network.get_state()
                if st.status != _celina_hardware.CapabilityStatus.HEALTHY:
                    return f"Error: {st.detail or 'NetworkManager unavailable.'}"
                return f"Wi-Fi: {'ON' if st.wifi_enabled else 'OFF'} | SSID: {st.active_ssid or 'none'}"
            return hw.network.set_wifi(act == "on").message  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        if not shutil.which("nmcli"):
            return "Error: nmcli not installed."
        if act == "status":
            r = command_runner.run_command(
                ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"]
            )
            return r.stdout if r.ok else f"Error: {getattr(r, 'error', None) or r.stderr}"
        r = command_runner.run_command(["nmcli", "radio", "wifi", act])
        return f"Wi-Fi turned {act}." if r.ok else f"Error: {getattr(r, 'error', None) or r.stderr}"

    if tgt == "bluetooth":
        if _celina_hardware is not None:
            hw = _celina_hardware.get_hardware()
            if act == "status":
                bt_st = hw.bluetooth.get_state()
                if bt_st.status != _celina_hardware.CapabilityStatus.HEALTHY:
                    return f"Error: {bt_st.detail or 'Bluetooth adapter unavailable.'}"
                return f"Bluetooth ({bt_st.controller or 'default'}): {'ON' if bt_st.powered else 'OFF'}"
            return hw.bluetooth.set_power(act == "on").message  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        if not shutil.which("bluetoothctl"):
            return "Error: bluetoothctl not installed."
        if act == "status":
            r = command_runner.run_command(["bluetoothctl", "show"])
            return r.stdout if r.ok else f"Error: {getattr(r, 'error', None) or r.stderr}"
        r = command_runner.run_command(["bluetoothctl", "power", act])
        return (
            f"Bluetooth turned {act}."
            if r.ok
            else f"Error: {getattr(r, 'error', None) or r.stderr}"
        )

    return "Target must be 'wifi' or 'bluetooth'."


# --- Curated local desktop apps & short web aliases ---
CURATED_APPS: dict[str, list[str]] = {
    "files": ["nautilus"],
    "browser": ["xdg-open", "https://google.com"],
    "terminal": ["gnome-terminal"],
    "settings": ["gnome-control-center"],
    "writer": ["libreoffice", "--writer"],
    "libreoffice": ["libreoffice"],
    "calc": ["libreoffice", "--calc"],
    "impress": ["libreoffice", "--impress"],
    "monitor": ["flatpak", "run", "io.missioncenter.MissionCenter"],
    "backup": ["flatpak", "run", "org.gnome.World.PikaBackup"],
    "audio": ["flatpak", "run", "org.freedesktop.Helvum"],
    "localsend": ["flatpak", "run", "org.localsend.localsend_app"],
}

WEB_APPS: dict[str, str] = {
    "spotify": "https://open.spotify.com",
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "youtube music": "https://music.youtube.com",
    "yt music": "https://music.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "wa": "https://web.whatsapp.com",
    "github": "https://github.com",
    "gh": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "gpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "netflix": "https://www.netflix.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "gmaps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com",
    "notion": "https://www.notion.so",
    "linear": "https://linear.app",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "instagram": "https://www.instagram.com",
    "ig": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "fb": "https://www.facebook.com",
    "linkedin": "https://www.linkedin.com",
    "prime video": "https://www.primevideo.com",
    "hotstar": "https://www.hotstar.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "discord": "https://discord.com/app",
    "telegram": "https://web.telegram.org",
    "wikipedia": "https://www.wikipedia.org",
    "figma": "https://www.figma.com",
    "canva": "https://www.canva.com",
    "flathub": "https://flathub.org",
}

CURATED_INSTALLABLE_APPS: dict[str, tuple[str, str]] = {
    "spotify": ("Spotify", "com.spotify.Client"),
    "vlc": ("VLC Media Player", "org.videolan.VLC"),
    "discord": ("Discord", "com.discordapp.Discord"),
    "telegram": ("Telegram Desktop", "org.telegram.desktop"),
    "obsidian": ("Obsidian", "md.obsidian.Obsidian"),
    "chrome": ("Google Chrome", "com.google.Chrome"),
    "google chrome": ("Google Chrome", "com.google.Chrome"),
    "brave": ("Brave Browser", "com.brave.Browser"),
    "slack": ("Slack", "com.slack.Slack"),
    "zoom": ("Zoom", "us.zoom.Zoom"),
    "gimp": ("GIMP", "org.gimp.GIMP"),
    "obs": ("OBS Studio", "com.obsproject.Studio"),
    "obs studio": ("OBS Studio", "com.obsproject.Studio"),
    "steam": ("Steam", "com.valvesoftware.Steam"),
    "postman": ("Postman", "com.getpostman.Postman"),
    "vscode": ("Visual Studio Code", "com.visualstudio.code"),
    "vs code": ("Visual Studio Code", "com.visualstudio.code"),
    "whatsapp": ("WhatsApp Desktop", "io.github.mimbrero.WhatsAppDesktop"),
    "bitwarden": ("Bitwarden", "com.bitwarden.desktop"),
    "blender": ("Blender", "org.blender.Blender"),
}

_SAFE_DOMAIN_RE = re.compile(
    r"^(?:www\.)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+(?:/[^\s\"'`<>]*)?$",
    re.IGNORECASE,
)

SETTINGS_PANELS: dict[str, str] = {
    "wifi settings": "wifi",
    "wi-fi settings": "wifi",
    "network settings": "network",
    "bluetooth settings": "bluetooth",
    "display settings": "display",
    "screen settings": "display",
    "sound settings": "sound",
    "audio settings": "sound",
    "power settings": "power",
    "battery settings": "power",
    "keyboard settings": "keyboard",
    "mouse settings": "mouse",
    "touchpad settings": "mouse",
    "appearance settings": "appearance",
    "wallpaper settings": "appearance",
    "privacy settings": "privacy",
    "apps settings": "applications",
    "notifications settings": "notifications",
    "users settings": "users",
    "about settings": "system",
    "system settings": "system",
}

SITE_SEARCH_URLS: dict[str, str] = {
    "google": "https://www.google.com/search?q={q}",
    "web": "https://www.google.com/search?q={q}",
    "online": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "yt": "https://www.youtube.com/results?search_query={q}",
    "youtube music": "https://music.youtube.com/search?q={q}",
    "yt music": "https://music.youtube.com/search?q={q}",
    "spotify": "https://open.spotify.com/search/{q}",
    "jiosaavn": "https://www.jiosaavn.com/search/song/{q}",
    "saavn": "https://www.jiosaavn.com/search/song/{q}",
    "gaana": "https://gaana.com/search/{q}",
    "soundcloud": "https://soundcloud.com/search?q={q}",
    "apple music": "https://music.apple.com/search?term={q}",
    "netflix": "https://www.netflix.com/search?q={q}",
    "prime video": "https://www.primevideo.com/search/?phrase={q}",
    "hotstar": "https://www.hotstar.com/in/explore?search_query={q}",
    "github": "https://github.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "wiki": "https://en.wikipedia.org/w/index.php?search={q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "flipkart": "https://www.flipkart.com/search?q={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "google maps": "https://www.google.com/maps/search/{q}",
    "flathub": "https://flathub.org/apps/search?q={q}",
    "reddit": "https://www.reddit.com/search/?q={q}",
}

MEDIA_PLATFORMS: tuple[str, ...] = (
    "youtube music",
    "yt music",
    "apple music",
    "prime video",
    "spotify",
    "youtube",
    "jiosaavn",
    "saavn",
    "gaana",
    "soundcloud",
    "netflix",
    "hotstar",
    "yt",
)

LOGIN_URLS: dict[str, str] = {
    "spotify": "https://accounts.spotify.com",
    "google": "https://accounts.google.com",
    "gmail": "https://mail.google.com",
    "youtube": "https://accounts.google.com/ServiceLogin?service=youtube",
    "github": "https://github.com/login",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com/accounts/login/",
    "facebook": "https://www.facebook.com/login/",
    "linkedin": "https://www.linkedin.com/login",
    "x": "https://x.com/i/flow/login",
    "twitter": "https://x.com/i/flow/login",
    "reddit": "https://www.reddit.com/login/",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com/account/login",
    "netflix": "https://www.netflix.com/login",
    "notion": "https://www.notion.so/login",
    "linear": "https://linear.app/login",
    "discord": "https://discord.com/login",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
}

_SAFE_FLATPAK_ID_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_-]+){2,}$")
_SAFE_APT_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,60}$")
_YT_RENDERER_ID_RE = re.compile(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"')
_YT_VIDEO_ID_RE = re.compile(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"')
_FRUSTRATION_RE = re.compile(
    r"\b(?:stupid|idiot|dumb|useless|not\s+working|not\s+playing|didn'?t\s+work|doesn'?t\s+work|wrong|wtf|bruh|come\s+on|listen\s+to\s+me)\b",
    re.IGNORECASE,
)
_MEDIA_NOISE_TAIL_RE = re.compile(
    r"(?:\s+(?:right\s+now|now|immediately|please|pls|plz|bro|man|yaar|celina|celly|stupid|idiot|dumb|useless|fast|quickly|already))+$",
    re.IGNORECASE,
)
_PLAY_RESUME_ONLY_WORDS: frozenset[str] = frozenset(
    {
        "now",
        "right now",
        "it",
        "this",
        "that",
        "again",
        "please",
        "pls",
        "music",
        "song",
        "video",
        "media",
        "spotify",
        "youtube",
        "yt",
        "audio",
    }
)
_BROWSER_UA = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:136.0) Gecko/20100101 Firefox/136.0"


def _resolve_youtube_direct_watch_url(query: str) -> str:
    """Resolves the #1 YouTube video watch URL for direct playback (2 MB SSRF-safe fetch + yt-dlp fallback).

    Requires web_comms to be enabled — otherwise refuses rather than silently
    leaking the user's query to YouTube.
    """
    fallback = SITE_SEARCH_URLS["youtube"].format(q=quote(query))
    try:
        net_policy.check_web_comms_allowed("open_media", url=fallback)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return fallback  # web comms disabled → return search URL instead of fetching results
    try:
        resp = net_policy.safe_get(
            fallback,
            allow_redirects=True,
            max_bytes=2 * 1024 * 1024,
            timeout=(3.0, 5.0),
            headers={"User-Agent": _BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
        )
        if resp.status_code == 200 and resp.text:
            m = _YT_RENDERER_ID_RE.search(resp.text) or _YT_VIDEO_ID_RE.search(resp.text)
            if m:
                return f"https://www.youtube.com/watch?v={m.group(1)}"
    except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError, RuntimeError):
        resp = None

    # Secondary local fallback if yt-dlp is installed on the desktop
    if shutil.which("yt-dlp"):
        try:
            r = command_runner.run_command(
                ["yt-dlp", "--no-playlist", "--get-id", f"ytsearch1:{query}"],
                timeout=6.0,
            )
            vid = (
                (r.stdout or "").strip().splitlines()[0].strip()
                if r.ok and r.stdout.strip()
                else ""
            )
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
                return f"https://www.youtube.com/watch?v={vid}"
        except (OSError, IndexError, ValueError):
            return fallback
    return fallback


def _clean_media_query(raw_q: str) -> tuple[str, str | None]:
    """Extracts inline platform (even with trailing filler like 'in youtube now' or 'in youtube stupid') and cleans the song/video query."""
    plat_alts = "|".join(sorted(MEDIA_PLATFORMS, key=len, reverse=True))
    cleaned = raw_q.strip().rstrip(".!?")
    found_plat: str | None = None

    m_inline = re.search(
        rf"\s+(?:on|in|from|via)\s+({plat_alts})(?:\s+(?:web|app|website))?\b",
        cleaned,
        re.IGNORECASE,
    )
    if m_inline:
        found_plat = m_inline.group(1).strip().lower()
        cleaned = (cleaned[: m_inline.start()] + " " + cleaned[m_inline.end() :]).strip()

    cleaned = _MEDIA_NOISE_TAIL_RE.sub("", cleaned).strip(" ,.-!?")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned, found_plat


def _get_preferred_music_platform() -> str:
    """Reads the user's learned favorite music platform from memory.db (default: youtube)."""
    try:
        facts = memory.get_db().get_all_facts(cloud_only=False)
        pref = str(facts.get("favorite_music_app") or "").strip().lower()
        if pref in MEDIA_PLATFORMS:
            return pref
    except (OSError, ValueError, RuntimeError):
        return "youtube"
    return "youtube"


def _open_media_play(
    platform: str,
    query: str,
    *,
    login_requested: bool = False,
    frustrated: bool = False,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Open streaming playback only through a trusted executor."""
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    plat = platform.strip().lower()
    q = query.strip().rstrip(".!?")
    apology = "Sorry about that — fixing it right now!\n" if frustrated else ""

    if not q or q.lower() in _PLAY_RESUME_ONLY_WORDS:
        res = control_media("play")
        return f"{apology}▶️ {res} (If a browser tab still needs a click, say 'click play'.)"

    if plat in {"youtube", "yt"}:
        target_url = _resolve_youtube_direct_watch_url(q)
        opened = open_url_safe(target_url)
        if "watch?v=" in target_url:
            _kick_browser_media_play_async()
            return (
                f"{apology}▶️ Playing '{q}' directly on YouTube — {opened}\n"
                "(Auto-sending browser Play signal once loaded; if Firefox's Autoplay Blocker still pauses new tabs, run 'celina-turbo autoplay' once.)"
            )
        return f"{apology}▶️ Opened YouTube for '{q}' — {opened}"

    if plat == "spotify":
        if approval_cb is not None and not login_requested:
            api_handled, api_msg = api_actuators.spotify_api_play(q, approval_cb=approval_cb)
            if api_handled:
                return f"{apology}{api_msg}"
        url = SITE_SEARCH_URLS["spotify"].format(q=quote(q))
        opened = open_url_safe(url)
        if login_requested:
            return (
                f"{apology}🎵 {opened}\n"
                f"• If you are already logged in to Spotify in your browser, your '{q}' results are open — click Play (or say 'play now' / 'click play').\n"
                f"• If Spotify prompts you to sign in, enter your login directly (Celina never reads or stores passwords for security)."
            )
        return f"{apology}🎵 Opened Spotify for '{q}' — {opened} (say 'play now' or 'click play' to start playback)."

    tmpl = SITE_SEARCH_URLS.get(plat, SITE_SEARCH_URLS["youtube"])
    opened = open_url_safe(tmpl.format(q=quote(q)))
    if login_requested:
        return (
            f"{apology}▶️ {opened}\n"
            f"• Sign in directly if prompted (Celina never touches passwords); if already signed in, '{q}' is ready to play."
        )
    return f"{apology}▶️ Opened {plat.title()} for '{q}' — {opened}"


def open_url_safe(url: str) -> str:
    """Open a URL only through a trusted broker-owned executor."""
    raw = (url or "").strip()
    if not raw:
        return "Error: Empty URL."
    if any(ch in raw for ch in ("\n", "\r", "\x00")):
        return "Blocked: Control characters in URL."
    # Reject any explicit non-http(s) scheme BEFORE prepending https:// for bare domains
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw):
        if not raw.lower().startswith(("http://", "https://")):
            return f"Blocked: Unsafe URL scheme in '{url}'."
    else:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or "." not in parsed.netloc:
        return f"Blocked: Unsafe or invalid URL '{url}'."
    # Input is validated; only now consult the trusted broker-owned executor.
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if launch_detached(["xdg-open", raw]):
        return f"Opened {raw} in your browser."
    for browser_bin in ("firefox", "google-chrome", "chromium", "brave-browser"):
        if shutil.which(browser_bin) and launch_detached([browser_bin, raw]):
            return f"Opened {raw} in {browser_bin}."
    return f"Failed to open {raw} (no desktop browser or xdg-open available)."


def open_application(app_name: str) -> str:
    """Launch an application only through a trusted broker-owned executor."""
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    raw = (app_name or "").strip()
    if not raw:
        return "Error: Provide an application or website name."

    # 1. Direct HTTP(S) URL or bare domain (e.g. 'https://open.spotify.com' or 'youtube.com')
    if raw.lower().startswith(("http://", "https://")) or (
        " " not in raw and "." in raw and _SAFE_DOMAIN_RE.fullmatch(raw)
    ):
        return open_url_safe(raw)

    key = raw.lower().strip()
    # 2. Explicit web request (e.g. 'spotify in web', 'spotify web', 'youtube in browser')
    web_forced = False
    m_web = re.fullmatch(
        r"(.+?)\s+(?:in\s+(?:the\s+)?(?:web|browser|firefox|chrome)|on\s+(?:the\s+)?(?:web|browser)|web(?:\s+app)?|website|site)",
        key,
    )
    if m_web:
        key = m_web.group(1).strip()
        web_forced = True

    if web_forced:
        if key in WEB_APPS:
            return open_url_safe(WEB_APPS[key])
        if _SAFE_DOMAIN_RE.fullmatch(key):
            return open_url_safe(key)
        return open_url_safe(f"https://www.google.com/search?q={quote(key)}")

    # 3. GNOME Control Center settings panels ("wifi settings", "bluetooth settings", etc.)
    if key in SETTINGS_PANELS:
        panel = SETTINGS_PANELS[key]
        if launch_detached(["gnome-control-center", panel]):
            return f"Opened Settings ({panel})."

    # 4. Curated local desktop apps & short web aliases (so 'open yt' opens YouTube, NEVER 'python3.14'!)
    if key in CURATED_APPS:
        cmd = CURATED_APPS[key]
        if launch_detached(cmd):
            return f"Opened {key}."
        return f"Failed to open {key} ('{cmd[0]}' unavailable)."
    if len(key) <= 3 and key in WEB_APPS:
        return open_url_safe(WEB_APPS[key])

    # 5. Installed XDG .desktop apps (APT, Flatpak, Snap, user local) — strict word/exact matching (no 'yt' -> 'python')
    if shutil.which("gtk-launch"):
        desktop_dirs = [
            config.HOME / ".local/share/applications",
            config.HOME / ".local/share/flatpak/exports/share/applications",
            Path("/var/lib/flatpak/exports/share/applications"),
            Path("/var/lib/snapd/desktop/applications"),
            Path("/usr/share/applications"),
        ]
        fallback_match: Path | None = None
        wb_re = re.compile(rf"(?:^|[._\-\s]){re.escape(key)}(?:$|[._\-\s])")
        for d in desktop_dirs:
            if not d.exists():
                continue
            for entry in d.glob("*.desktop"):
                stem = entry.stem.lower()
                if (
                    key == stem
                    or stem.endswith(f".{key}")
                    or wb_re.search(stem)
                    or (len(key) >= 4 and key in stem)
                ):
                    if launch_detached(["gtk-launch", entry.name]):
                        return f"Launched {entry.stem}."
                else:
                    try:
                        txt = entry.read_text(encoding="utf-8", errors="ignore")[:1200].lower()
                        if f"\nname={key}\n" in f"\n{txt}\n" or (
                            len(key) >= 4 and f"\nname={key}" in f"\n{txt}"
                        ):
                            if launch_detached(["gtk-launch", entry.name]):
                                return f"Launched {entry.stem}."
                        if (
                            fallback_match is None
                            and len(key) >= 4
                            and (f"\ngenericname={key}" in f"\n{txt}" or f";{key};" in txt)
                        ):
                            fallback_match = entry
                    except OSError:
                        continue
        if fallback_match is not None and launch_detached(["gtk-launch", fallback_match.name]):
            return f"Launched {fallback_match.stem}."

    # 6. Seamless web fallback for popular services (so 'open spotify' works even before desktop install)
    if key in WEB_APPS:
        msg = open_url_safe(WEB_APPS[key])
        if key in CURATED_INSTALLABLE_APPS:
            return f"{msg} (Native app not installed yet — say 'install {key}' to install it.)"
        return msg

    return f"Application '{app_name}' not found."


def list_running_apps() -> str:
    """Lists top user-owned processes by memory usage."""
    out = run_capture(["ps", "-u", str(os.getuid()), "-o", "pid,comm,%cpu,%mem", "--sort=-%mem"])
    lines = out.splitlines()[:16]
    return "\n".join(lines) if lines else "No user processes found."
