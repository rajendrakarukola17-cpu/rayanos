"""User control layer — change Celina behaviour without touching code.

    python -m celina_pkg.control list              # every setting + value
    python -m celina_pkg.control get  CELINA_L1_THRESHOLD
    python -m celina_pkg.control set  CELINA_L1_THRESHOLD 0.85
    python -m celina_pkg.control validate          # audit the env file
    python -m celina_pkg.control doctor            # health + backend status

Settings live in ~/.config/celina/env (mode 0600), the same file config.py
already loads with precedence: process env > env file > defaults. Writes go
through config.set_env_pairs (locked, atomic, sanitized). Only allowlisted
keys can be set; values are type/range/enum validated; *_API_KEY values are
accepted but never echoed back. Security boundaries are NOT settings:
approval/broker behaviour, protected hashes and sandbox policy have no
control keys by design and still require code + owner review.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

# key -> (kind, rule, description). kind: bool|int|float|enum|str|secret
SCHEMA: dict[str, tuple[str, Any, str]] = {
    "CELINA_NAME": ("str", r"^[A-Za-z0-9 .'-]{1,64}$", "Assistant display name"),
    "CELINA_NICKNAME": ("str", r"^[A-Za-z0-9 .'-]{1,64}$", "Assistant nickname"),
    "CELINA_STRICT_PRIVACY": ("bool", None, "Refuse cloud paths that could leak local data"),
    "CELINA_CACHE_ENABLED": ("bool", None, "Enable L0/L1 response caching"),
    "CELINA_LITE_MODE": ("bool", None, "Reduce model/RAM footprint"),
    "CELINA_LOCAL_MODEL": ("str", r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$", "Local model tag"),
    "CELINA_CLOUD_MODEL": (
        "str",
        r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$",
        "Cloud model id (when cloud is enabled)",
    ),
    "CELINA_PROVIDER_ORDER": (
        "str",
        r"^[a-z0-9, -]{0,256}$",
        "Comma-separated cloud provider preference",
    ),
    "CELINA_OLLAMA_KEEP_ALIVE": (
        "str",
        r"^[0-9]+[smh]$",
        "How long the local model stays loaded (e.g. 45s)",
    ),
    "CELINA_OLLAMA_NUM_CTX": ("int", (512, 32768), "Local model context window (tokens)"),
    "CELINA_L1_THRESHOLD": ("float", (0.50, 0.99), "Gear 0 L1 semantic-cache match threshold"),
    "CELINA_L1_RECENT_LIMIT": ("int", (50, 5000), "Gear 0 L1 rows scanned per lookup"),
    "CELINA_ROUTE_CONFIDENCE": (
        "float",
        (0.50, 0.99),
        "Router confidence gate (quiet-brain / second-thought)",
    ),
    "CELINA_WEB_COMMS_ENABLED": ("bool", None, "Runtime toggle: web communications features"),
    "CELINA_AUTONOMY_OBSERVE_ONLY": (
        "bool",
        None,
        "Runtime toggle: autonomy observes but never actuates",
    ),
}

_SECRET_SUFFIX = "_API_KEY"


def _is_secret(key: str) -> bool:
    return key.endswith(_SECRET_SUFFIX)


def validate_value(key: str, value: str) -> str:
    """Return the normalized value, or raise ValueError with the reason."""
    if _is_secret(key):
        if not value or len(value) > 512 or any(c in value for c in "\r\n\"'`;$"):
            raise ValueError("secret must be 1-512 chars without shell metacharacters")
        return value
    if key not in SCHEMA:
        raise ValueError(f"unknown setting {key!r} (see: control list)")
    kind, rule, _desc = SCHEMA[key]
    if kind == "bool":
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return "1"
        if low in ("0", "false", "no", "off"):
            return "0"
        raise ValueError("expected a boolean (1/0, true/false, yes/no, on/off)")
    if kind == "int":
        lo, hi = rule
        try:
            num = int(value)
        except ValueError:
            raise ValueError(f"expected an integer in [{lo}, {hi}]") from None
        if not lo <= num <= hi:
            raise ValueError(f"expected an integer in [{lo}, {hi}]")
        return str(num)
    if kind == "float":
        lo, hi = rule
        try:
            num = float(value)
        except ValueError:
            raise ValueError(f"expected a number in [{lo}, {hi}]") from None
        if not lo <= num <= hi:
            raise ValueError(f"expected a number in [{lo}, {hi}]")
        return str(num)
    if not re.fullmatch(rule, value or ""):
        raise ValueError(f"value does not match allowed pattern {rule}")
    return value


def effective_value(key: str) -> str:
    """Process env wins, then the env file, exactly like config._get_setting."""
    val = os.environ.get(key)
    if val:
        return val.strip()
    try:
        from . import config

        return str(config.ENV.get(key, "") or "")
    except Exception:
        return ""


def _display(key: str, value: str) -> str:
    if _is_secret(key):
        return "(set)" if value else "(not set)"
    return value if value else "(default)"


def cmd_list(_args: argparse.Namespace) -> int:
    for key, (kind, _rule, desc) in sorted(SCHEMA.items()):
        print(f"{key:28} {kind:6} {_display(key, effective_value(key)):14} {desc}")
    print(f"{'*_API_KEY':28} {'secret':6} (per-provider, masked)  Cloud provider credentials")
    return 0


def cmd_get(args: argparse.Namespace) -> int:
    key = args.key.strip().upper()
    if key not in SCHEMA and not _is_secret(key):
        print(f"unknown setting {key!r}", file=sys.stderr)
        return 2
    print(_display(key, effective_value(key)))
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    key = args.key.strip().upper()
    try:
        value = validate_value(key, args.value)
    except ValueError as exc:
        print(f"❌ Invalid value for {key}: {exc}", file=sys.stderr)
        return 2
    from . import config

    config.set_env_pairs({key: value})
    os.environ[key] = value  # reflect immediately in this process too
    print(
        f"✅ {key} set (takes effect on next Celina start; running processes keep their loaded config)"
    )
    return 0


def cmd_validate(_args: argparse.Namespace) -> int:
    from . import config

    current = config.load_env(config.ENV_FILE)  # fresh read, not the import-time cache
    problems: list[str] = []
    for key, raw in sorted(current.items()):
        if key in SCHEMA or _is_secret(key):
            try:
                validate_value(key, str(raw))
            except ValueError as exc:
                problems.append(f"{key}: {exc}")
        else:
            problems.append(f"{key}: unknown setting (ignored by Celina; typo?)")
    if problems:
        print("env file problems:")
        for item in problems:
            print(f"  - {item}")
        return 1
    print(f"✅ env file OK ({config.ENV_FILE})")
    return 0


def _reconfigure_path() -> Path:
    # celina_pkg -> celina -> features -> macubuntu / tools
    return Path(__file__).resolve().parents[3] / "tools" / "macubuntu-reconfigure"


def cmd_profile(args: argparse.Namespace) -> int:
    """Hardware profile via tools/macubuntu-reconfigure (its own CLI stays
    the single implementation; this is a discoverable front door)."""
    import subprocess

    script = _reconfigure_path()
    if not script.exists():
        print(f"macubuntu-reconfigure not found at {script}", file=sys.stderr)
        return 1
    if args.action == "show":
        hw = Path("/etc/macubuntu/hardware.json")
        if hw.exists():
            print(hw.read_text(encoding="utf-8", errors="replace"))
            return 0
        print("no /etc/macubuntu/hardware.json (macubuntu not installed on this host)")
        return 0
    cmd = ["bash", str(script), f"--profile={args.action}"]
    if args.dry_run:
        cmd.append("--dry-run")
    print("running:", " ".join(cmd))
    # Rewrites a handful of config files under /etc plus two daemon-reloads; no
    # network, no downloads. A dry run takes ~0.1s. 180s is the ceiling used
    # elsewhere in this package for a subprocess that does real work (voice
    # synthesis), and it is enough for slow sudo prompts without letting a
    # genuinely stuck reconfigure hang the CLI for ten minutes.
    try:
        return int(subprocess.run(cmd, check=False, timeout=180).returncode)
    except subprocess.TimeoutExpired:
        print(f"reconfigure timed out after 180s: {' '.join(cmd)}", file=sys.stderr)
        return 1


def cmd_export(_args: argparse.Namespace) -> int:
    """Machine-readable settings dump (values masked) — the contract a GUI
    settings page should consume instead of parsing the env file itself."""
    data = {
        key: {
            "kind": kind,
            "rule": rule,
            "description": desc,
            "value": _display(key, effective_value(key)),
        }
        for key, (kind, rule, desc) in sorted(SCHEMA.items())
    }
    print(json.dumps({"settings": data, "secrets": "masked"}, indent=2, default=str))
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    report: dict[str, Any] = {}
    try:
        from . import doctor

        report["doctor"] = doctor.run_doctor()
    except Exception as exc:  # doctor must never crash the control CLI
        report["doctor"] = f"unavailable: {exc}"
    try:
        from . import gear0

        report["gear0_backends"] = gear0.backend_status()
    except Exception as exc:
        report["gear0_backends"] = f"unavailable: {exc}"
    print(json.dumps(report, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="celina-control", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    get_p = sub.add_parser("get")
    get_p.add_argument("key")
    get_p.set_defaults(fn=cmd_get)
    set_p = sub.add_parser("set")
    set_p.add_argument("key")
    set_p.add_argument("value")
    set_p.set_defaults(fn=cmd_set)
    sub.add_parser("validate").set_defaults(fn=cmd_validate)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    sub.add_parser("export").set_defaults(fn=cmd_export)
    prof = sub.add_parser("profile", help="hardware profile (macubuntu-reconfigure)")
    prof.add_argument("action", choices=["show", "8gb", "16gb", "32gb"])
    prof.add_argument("--dry-run", action="store_true")
    prof.set_defaults(fn=cmd_profile)
    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
