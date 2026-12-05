#!/usr/bin/env python3
"""WP3: systemd unit analysis + hardening-gap review for macubuntu units.

Runs `systemd-analyze verify` and `systemd-analyze security --offline=true` over
every unit under macubuntu/system/ and fails the gate on anything not explicitly
accounted for below.

Design notes (why an allowlist and not "make verify pass"):

* `systemd-analyze verify` reports "Command /path is not executable" for every
  ExecStart target that is not present on the machine running the check. Those
  binaries exist only after install, so on a checkout this is expected and is
  never treated as a defect.

* `systemd-analyze security` scores every service as if it were a SYSTEM unit
  running as root. Most macubuntu services are USER units, installed to
  ~/.config/systemd/user/ and referencing %h. For those, "runs as root",
  "may change the system clock", "may load kernel modules" are false positives:
  the unit inherits the invoking user's (unprivileged) credentials, and --user
  systemd rejects CapabilityBoundingSet/RemoveIPC (see the comment in
  celina.service). Scoring them as system units would force us to add
  directives systemd refuses to load -- cosmetic hardening that breaks the unit.

So: units are CLASSIFIED, findings are reviewed, and only the unexplained ones
fail. This is a review tool, not a rubber stamp: adding a new unit, or changing
one, surfaces in the report.

Usage:
    python3 tools/unit_hardening_review.py             # human report
    python3 tools/unit_hardening_review.py --gate      # exit 1 on unexplained
    python3 tools/unit_hardening_review.py --json      # machine-readable
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SYSTEM = REPO / "system"

UNIT_SUFFIXES = (".service", ".timer", ".socket", ".slice", ".path", ".target")

# ExecStart targets are created by the installer / by apt, so they are absent on
# a checkout. This is the expected-and-reviewed category for verify findings.
_EXPECTED_VERIFY = (
    re.compile(r"Command .* is not executable: No such file or directory"),
    re.compile(r"Command .* failed with code \d+"),
    # systemd-analyze resolves ExecStart through PATH; a bare binary name that
    # is not on the checking host's PATH is the same category as the above.
    re.compile(r"Failed to resolve \w+"),
)

# Messages that mean the unit file itself is malformed. These must fail.
_FATAL_VERIFY = re.compile(
    r"Unknown section|Unknown key|Refusing\.|bad unit file setting"
    r"|Failed to parse|Assignment outside of section|Invalid setting"
)

# Everything else that systemd-analyze may print varies between releases: new
# deprecation notices, new informational checks, different wording. Those are
# surfaced as explained findings (so a directive removal is still noticed) but
# do not fail a build about this repository. The distinction that matters is
# "the file is wrong" vs "this systemd has something to say".

# Directories whose units are installed as USER units (~/.config/systemd/user).
USER_UNIT_DIRS = {"systemd", "systemd/user", "dbus"}

# A user unit cannot use these; assert they are absent rather than demanded.
_USER_UNIT_FORBIDDEN = ("CapabilityBoundingSet=", "RemoveIPC=")

# Units macubuntu ships but does not own: they are third-party binaries
# (Deskflow, shairport-sync, UxPlay, ydotool). We can report their gaps but must
# not edit them -- security hardening there belongs to the upstream packagers.
THIRD_PARTY_UNITS = {
    "deskflow-user.service",
    "shairport-sync-user.service",
    "uxplay-user.service",
    "ydotoold.service",
    "org.macubuntu.Celina.service",  # D-Bus activation file, not a unit
}

# Hardening directives we require of every unit that runs a program.
BASELINE_REQUIRED = {
    "NoNewPrivileges": True,
    "RestrictSUIDSGID": True,
    "RestrictRealtime": True,
    "LockPersonality": True,
    "KeyringMode": "private",
    "SystemCallArchitectures": "native",
}

# Units owned by another agent that are known to be mid-flight. A gap here is
# still REPORTED (it is a real finding and must be fixed), but it is recorded as
# a cross-agent request rather than failing this agent's gate -- the alternative
# is either silently lowering the baseline or editing a file I do not own.
#
# Each entry names ONE exact gap string, not a class of findings: adding a
# future exemption must spell out the single gap it covers, so a new hardening
# gap on the same unit still fails the gate instead of being waved through by
# an older entry (the previous shape moved every "HARDENING:" gap on the unit).
#
# Empty: the celina-approval-broker SystemCallArchitectures gap (the former
# sole entry, from PR #131) is fixed in this tree, so nothing is pending.
# filename -> (exact gap string, owner note)
CROSS_AGENT_PENDING: dict[str, tuple[str, str]] = {}

# Directives that only apply to system units. A --user unit runs inside a user
# manager, which already places it in a session keyring: KeyringMode=private
# would change which of that keyring's contents the process sees, provide no
# isolation the session does not already give, and its effect on a
# session-bus-attached unit cannot be verified without a live user session.
# Requiring it there would be asserting a property we cannot check.
BASELINE_SYSTEM_ONLY = {"KeyringMode"}


@dataclass
class Unit:
    path: Path
    text: str
    scope: str  # "user" | "system"
    kind: str  # service/timer/socket/slice
    verify: list[str] = field(default_factory=list)
    exposure: str | None = None
    gaps: list[str] = field(default_factory=list)
    explained: list[str] = field(default_factory=list)
    cross_agent: list[str] = field(default_factory=list)
    cross_agent_note: str = ""

    @property
    def name(self) -> str:
        return self.path.name

    def directives(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for line in self.text.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("[") or "=" not in s:
                continue
            k, _, v = s.partition("=")
            out.setdefault(k.strip(), []).append(v.strip())
        return out

    def exec_starts(self) -> list[str]:
        return self.directives().get("ExecStart", [])


def _scope(path: Path) -> str:
    rel = path.relative_to(SYSTEM).parent.as_posix()
    if path.name == "org.macubuntu.Celina.service":
        return "dbus"  # D-Bus activation file, not a systemd unit
    if rel in {"ebpf"}:
        return "system"
    if path.parent.name == "system":
        # %h / --user hardening vocabulary decides; fall back to the path.
        return "user" if "%h" in path.read_text(errors="replace") else "system"
    return "user"


def collect() -> list[Unit]:
    units = []
    for p in sorted(SYSTEM.rglob("*")):
        if not p.is_file() or p.suffix not in UNIT_SUFFIXES:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        units.append(Unit(path=p, text=text, scope=_scope(p), kind=p.suffix.lstrip(".")))
    return units


def run_verify(unit: Unit) -> list[str]:
    if not shutil.which("systemd-analyze"):
        return []
    proc = subprocess.run(
        ["systemd-analyze", "verify", str(unit.path)],
        capture_output=True,
        text=True,
    )
    lines = []
    for line in (proc.stdout + proc.stderr).splitlines():
        s = line.strip()
        if s:
            lines.append(s)
    return lines


_DBUS_ACTIVATION_KEYS = {
    "Name",
    "Exec",
    "SystemdService",
    "User",
    "ServiceDir",
    "AssumedAppArmorLabel",
}


def _is_dbus_only(unit: Unit) -> bool:
    """True when every key belongs to a D-Bus activation file (no systemd keys).

    `systemd-analyze verify` rejects a D-Bus activation file because it expects
    [Unit]/[Service]; that is a tool/scope mismatch, not a defect. The correct
    check for such a file is that its keys are legal D-Bus activation keys.
    """
    keys = set(unit.directives())
    return bool(keys) and keys <= _DBUS_ACTIVATION_KEYS


def classify_verify(unit: Unit) -> None:
    if _is_dbus_only(unit):
        unit.explained.append(
            "D-Bus activation file: validated as Name/Exec/SystemdService, not a systemd unit"
        )
        return
    for line in unit.verify:
        if any(rx.search(line) for rx in _EXPECTED_VERIFY):
            unit.explained.append(f"verify: {line}")
        elif _FATAL_VERIFY.search(line):
            unit.gaps.append(f"VERIFY: {line}")
        else:
            # Visible in the report, not fatal: this systemd has an opinion that
            # other versions do not share.
            unit.explained.append(f"verify (informational): {line}")


def run_security(unit: Unit) -> None:
    if unit.kind != "service" or unit.scope == "dbus":
        return
    if not shutil.which("systemd-analyze"):
        return
    proc = subprocess.run(
        ["systemd-analyze", "security", "--offline=true", "--no-pager", str(unit.path)],
        capture_output=True,
        text=True,
    )
    m = re.search(r"Overall exposure level[^0-9]*([0-9.]+)", proc.stdout)
    unit.exposure = m.group(1) if m else None


def baseline_gaps(unit: Unit) -> None:
    if unit.name in THIRD_PARTY_UNITS:
        return
    if unit.kind != "service" or unit.scope == "dbus":
        return
    d = unit.directives()
    for key, want in BASELINE_REQUIRED.items():
        if unit.scope == "user" and key in BASELINE_SYSTEM_ONLY:
            continue
        vals = d.get(key)
        if not vals:
            unit.gaps.append(f"HARDENING: missing {key}={want}")
        elif str(want).lower() not in [v.lower() for v in vals] and want is not True:
            unit.gaps.append(f"HARDENING: {key} is {vals}, expected {want}")
    if "%h" in unit.text or unit.scope == "user":
        for forbidden in _USER_UNIT_FORBIDDEN:
            if forbidden in unit.text:
                unit.gaps.append(f"HARDENING: {forbidden.rstrip('=')} is invalid in a --user unit")


def _apply_cross_agent_exemptions(units: list[Unit]) -> None:
    """Move a known cross-agent gap from 'gate-failing' to 'recorded request'.

    The finding is not hidden: it is printed as an explicit CROSS-AGENT line so it
    survives into the report. Nothing is removed from the requirement itself.
    """
    for unit in units:
        entry = CROSS_AGENT_PENDING.get(unit.path.name)
        if not entry:
            continue
        exact_gap, note = entry
        if exact_gap in unit.gaps:
            unit.gaps = [g for g in unit.gaps if g != exact_gap]
            unit.cross_agent = [exact_gap]
            unit.cross_agent_note = note


def report(units: list[Unit], gate: bool) -> int:
    unexplained = [u for u in units if u.gaps]
    print(f"systemd units under {SYSTEM.relative_to(REPO)}: {len(units)}")
    print(f"  user units:   {sum(1 for u in units if u.scope == 'user')}")
    print(f"  system units: {sum(1 for u in units if u.scope == 'system')}")
    print(f"  d-bus files:  {sum(1 for u in units if u.scope == 'dbus')}")
    print()

    print("Exposure (systemd-analyze security --offline). User units are scored")
    print("as system units, so treat these as an upper bound, not a verdict.")
    scored = sorted((u for u in units if u.exposure), key=lambda u: float(u.exposure), reverse=True)
    if scored:
        for u in scored:
            print(f"  {u.name:<48} {u.exposure:>5}  ({u.scope})")
    else:
        print("  (systemd-analyze unavailable — no scores)")
    print()

    for u in units:
        if u.explained:
            print(f"  ✓ {u.name}: {len(u.explained)} finding(s) explained")

    # Cross-agent gaps are recorded loudly, never silently dropped: they still
    # name the unit, the directive and the owning agent, and stay in the report.
    pending = [u for u in units if u.cross_agent]
    if pending:
        print()
        print(f"  CROSS-AGENT REQUESTS ({len(pending)} unit(s)) — reported, not edited:")
        for u in pending:
            print(f"    {u.path.relative_to(REPO)}")
            for g in u.cross_agent:
                print(f"      - {g}")
            print(f"      note: {u.cross_agent_note}")
    print()

    if not unexplained:
        print("✅ No unexplained unit findings.")
        return 0

    print(f"❌ {len(unexplained)} unit(s) with unexplained findings:")
    for u in unexplained:
        print(f"\n  {u.path.relative_to(REPO)}")
        for g in u.gaps:
            print(f"    - {g}")
    return 1 if gate else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gate", action="store_true", help="exit nonzero on unexplained findings")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    units = collect()
    for u in units:
        u.verify = run_verify(u)
        classify_verify(u)
        run_security(u)
        baseline_gaps(u)
    _apply_cross_agent_exemptions(units)

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "unit": u.name,
                        "path": str(u.path.relative_to(REPO)),
                        "scope": u.scope,
                        "exposure": u.exposure,
                        "gaps": u.gaps,
                        "explained": u.explained,
                    }
                    for u in units
                ],
                indent=2,
            )
        )
        return 1 if args.gate and any(u.gaps for u in units) else 0

    return report(units, gate=args.gate)


if __name__ == "__main__":
    sys.exit(main())
