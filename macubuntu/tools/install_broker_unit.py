#!/usr/bin/env python3
"""Install the celina-approval-broker user unit with the session UID bound.

The broker unit (PR #138) carries a literal ``SUBSTITUTE_SESSION_UID``
placeholder in its ``--expected-uid`` argument: the broker must compare
SO_PEERCRED peers against the *desktop session* UID, and baking a UID
into the shipped unit would be wrong on every other host.

This installer-side step is the only place the placeholder is resolved:

* the real UID comes from ``--uid``, else ``$CELINA_SESSION_UID``.
  There is deliberately NO implicit fallback (in particular, never an
  ``os.getuid()`` guess): an installer running as the wrong user must
  not silently bind the broker to that user's UID;
* if the UID is unset or not usable, or the unit text still
  contains the placeholder after substitution, installation REFUSES
  (exit 2) and nothing is written or enabled;
* with ``--enable`` it runs ``systemctl --user enable --now`` only
  after a placeholder-free unit has been written;
* ``--dry-run`` prints exactly what would happen and writes nothing.

It never runs the broker and never edits the shipped unit in the repo:
it renders an installed copy under the destination directory.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

PLACEHOLDER = "SUBSTITUTE_SESSION_UID"
UNIT_NAME = "celina-approval-broker.service"
DEFAULT_SOURCE = Path(__file__).resolve().parent.parent / "system" / "systemd" / UNIT_NAME


class InstallRefused(Exception):
    """The unit must not be installed/enabled as requested."""


def resolve_uid(cli_uid: str | None, env: dict[str, str] | None = None) -> int:
    """Return the session UID to bind, or raise InstallRefused."""
    env = os.environ if env is None else env
    raw = cli_uid if cli_uid is not None else env.get("CELINA_SESSION_UID")
    if raw is None or str(raw).strip() == "":
        raise InstallRefused(
            "session UID is unset: pass --uid or set CELINA_SESSION_UID; "
            "refusing to enable a broker without a bound --expected-uid"
        )
    raw = str(raw).strip()
    if raw == PLACEHOLDER or not raw.isdigit():
        raise InstallRefused(
            f"session UID is unset or not numeric ({raw!r}); refusing to enable "
            "a broker that cannot bind --expected-uid to the desktop session"
        )
    return int(raw)


def _exec_start_value(text: str) -> str | None:
    """Return the --expected-uid value from the real ExecStart line only.

    Comment lines (starting with '#') and other directives are ignored:
    the unit's own header mentions --expected-uid in prose, and reading
    that first occurrence once made this installer refuse the very unit
    it exists to install. Backslash line-continuations are joined so a
    wrapped ExecStart is read as one logical line.
    """
    logical: list[str] = []
    buf = ""
    for raw in text.splitlines():
        buf = f"{buf} {raw.strip()}" if buf else raw.strip()
        if buf.endswith("\\"):
            buf = buf[:-1].rstrip()
            continue
        logical.append(buf)
        buf = ""
    if buf:
        logical.append(buf)
    for line in logical:
        if line.startswith("#") or not line.startswith("ExecStart="):
            continue
        tokens = line.split()
        for i, tok in enumerate(tokens):
            if tok == "--expected-uid":
                return tokens[i + 1] if i + 1 < len(tokens) else ""
    return None


def render_unit(source_text: str, uid: int) -> str:
    """Substitute the placeholder; refuse if anything unbound remains."""
    rendered = source_text.replace(PLACEHOLDER, str(uid))
    if PLACEHOLDER in rendered:
        raise InstallRefused("placeholder survived substitution; refusing")
    if "--expected-uid" in rendered:
        value = _exec_start_value(rendered)
        if value is None:
            raise InstallRefused(
                "no ExecStart line carries --expected-uid; refusing to "
                "install a broker unit whose session binding is unverifiable"
            )
        if not value.isdigit():
            raise InstallRefused(
                f"--expected-uid is not bound to a numeric UID ({value!r}); refusing"
            )
    return rendered


def install(
    *,
    source: Path,
    dest_dir: Path,
    uid: int,
    enable: bool,
    dry_run: bool,
    runner=subprocess.run,
) -> Path:
    """Render + install the unit. Returns the destination path."""
    rendered = render_unit(source.read_text(encoding="utf-8"), uid)
    dest = dest_dir / UNIT_NAME
    if dry_run:
        print(f"[dry-run] would write {dest} with --expected-uid {uid}")
        if enable:
            print(f"[dry-run] would run: systemctl --user enable --now {UNIT_NAME}")
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest.write_text(rendered, encoding="utf-8")
    print(f"wrote {dest} with --expected-uid {uid}")
    if enable:
        result = runner(
            ["systemctl", "--user", "enable", "--now", UNIT_NAME],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise InstallRefused(
                f"systemctl enable failed (rc={result.returncode}); unit written but NOT enabled"
            )
        print(f"enabled {UNIT_NAME}")
    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument(
        "--dest-dir",
        type=Path,
        default=Path.home() / ".config" / "systemd" / "user",
    )
    ap.add_argument(
        "--uid", default=None, help="session UID (default: $CELINA_SESSION_UID or own uid)"
    )
    ap.add_argument(
        "--enable", action="store_true", help="systemctl --user enable --now after writing"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="print only; write nothing, enable nothing"
    )
    args = ap.parse_args(argv)
    try:
        uid = resolve_uid(args.uid)
        install(
            source=args.source,
            dest_dir=args.dest_dir,
            uid=uid,
            enable=args.enable,
            dry_run=args.dry_run,
        )
    except InstallRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
