"""No installer mutation may fail silently while reporting success.

WP1(b) of the Agent 3 charter: "Fix `|| true` patterns that swallow errors (see
ops/FIXES.md F-10 for the `apt_install_each` precedent). Every swallowed failure
must instead record a visible result in the run summary."

F-10's real mechanism was *not* a wrong exit code -- install.sh:524 already exits
1 on ``$FAILED_FILE``. The defect was that a call site suppressed the failure and
then printed an unconditional success line, so the operator saw

    ✅ AppArmor bwrap profile deployed: /etc/apparmor.d/bwrap-celina

even when ``apparmor_parser`` had rejected the profile. The exit code was right;
the *report* was a lie, and for security-relevant steps a lie is worse than a
loud failure.

These tests guard that defect class directly rather than by file-specific
allowlists, so it cannot reappear in a stage nobody has written yet.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent

# Directories that make up the installer pipeline (Agent 3 owned paths).
SCAN_GLOBS = (
    "stages/*.sh",
    "core/*.sh",
    "lib/*.sh",
    "libexec/*",
    "ops/bin/*.sh",
    "ops/lib/*.sh",
    "scripts/*.sh",
    "install.sh",
    "uninstall.sh",
    "setup-ab-install.sh",
)

# A command that changes the machine. Read-only probes (test -f, grep, getent)
# are deliberately excluded: suppressing those is how a script asks a question.
MUTATING = re.compile(
    r"^(?:sudo|run|run_as_user|systemctl|systemctl_enable|dconf|gsettings|"
    r"gnome-extensions|apt|apt-get|dpkg|install|cp|mv|rm|mkdir|chmod|chown|ln|"
    r"touch|udevadm|modprobe|chattr|zramctl|snap|ollama|locale-gen|fc-cache|"
    r"glib-compile-schemas|mokutil|usermod|groupadd|apparmor_parser|"
    r"update-desktop-database|ldconfig|python3|bash)\b"
)

# An unconditional claim that the preceding step worked.
SUCCESS_CLAIM = re.compile(r"✅|\b(?:deployed|installed|configured|enabled|applied)\b")


def _iter_scripts():
    seen = []
    for pattern in SCAN_GLOBS:
        for path in sorted(MACUBUNTU_DIR.glob(pattern)):
            if path.is_file() and path not in seen:
                seen.append(path)
    return seen


def _suppressed_then_claimed(path):
    """Yield (lineno, command, claim_lineno, claim) for silent-failure-then-brag."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for idx, raw in enumerate(lines):
        if "||" not in raw or "true" not in raw:
            continue
        stripped = raw.strip()
        if stripped.startswith("#"):
            continue
        head, _, tail = stripped.partition("||")
        # Only the literal `|| true` (optionally with redirection) suppresses.
        if not re.match(r"^\s*true\s*(?:$|2>/dev/null|>|2>&1)", tail.strip()):
            continue
        # `X="$(cmd || true)"` is a value probe, not an unchecked mutation.
        if re.search(r"\$\([^)]*\|\|\s*true", stripped):
            continue
        command = head.strip()
        if not command or not MUTATING.match(command):
            continue
        for ahead in range(idx + 1, min(idx + 4, len(lines))):
            nxt = lines[ahead].strip()
            if not nxt or nxt.startswith("#"):
                continue
            if nxt.startswith("echo") and SUCCESS_CLAIM.search(nxt):
                yield (idx + 1, command, ahead + 1, nxt)
            break


class TestNoSilentMutationFailures(unittest.TestCase):
    def test_no_mutation_is_suppressed_then_reported_as_success(self):
        violations = []
        for path in _iter_scripts():
            for lineno, cmd, claim_no, claim in _suppressed_then_claimed(path):
                rel = path.relative_to(MACUBUNTU_DIR).as_posix()
                violations.append(
                    f"{rel}:{lineno} suppresses failure of `{cmd}` "
                    f"then claims success at :{claim_no} -> {claim}"
                )
        self.assertEqual(
            violations,
            [],
            "Suppressed mutation followed by an unconditional success claim:\n  "
            + "\n  ".join(violations),
        )

    def test_apparmor_profile_load_is_not_suppressed(self):
        """The bwrap AppArmor profile is security-relevant: a rejected profile
        must not be reported as deployed."""
        text = (MACUBUNTU_DIR / "stages/55-security-biometrics.sh").read_text(encoding="utf-8")
        self.assertNotIn(
            "apparmor_parser -r \"$APPARMOR_DST\" 2>/dev/null || true",
            text,
            "apparmor_parser failure is still suppressed",
        )

    def _run_stage55_with_failing_apparmor(self):
        """Run the real stage 55 with a stub PATH whose apparmor_parser always
        rejects the profile. Returns (combined_output, warn_file_contents)."""
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for name, body in {
                "apparmor_parser": '#!/usr/bin/env bash\necho "AppArmor parser error: rejected" >&2\nexit 1\n',
                "sudo": '#!/usr/bin/env bash\n"$@"\n',
                "findmnt": '#!/usr/bin/env bash\nexit 0\n',
                "apt-get": '#!/usr/bin/env bash\nexit 0\n',
                "dpkg": '#!/usr/bin/env bash\nexit 0\n',
                "apt-cache": '#!/usr/bin/env bash\nexit 0\n',
            }.items():
                p = bin_dir / name
                p.write_text(body, encoding="utf-8")
                p.chmod(0o755)

            warn_file = Path(tmp) / "warn.list"
            script = f"""
set -uo pipefail
export PATH="{bin_dir}:/usr/bin:/bin"
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export WORKDIR="{tmp}"
export HOME="{tmp}"
export WARN_FILE="{warn_file}"
export FAILED_FILE="{tmp}/failed.list"
export MANUAL_FILE="{tmp}/manual.list"
export ENABLE_BIOMETRICS=false
export ENABLE_PARENTAL_CONTROLS=false
export ENABLE_DNS_FILTER=false
export ENABLE_VAULT_AUDIT=false
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
copy_root_file() {{ :; }}
source "{MACUBUNTU_DIR}/stages/55-security-biometrics.sh"
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            warns = warn_file.read_text(encoding="utf-8") if warn_file.exists() else ""
            return proc.stdout + proc.stderr, warns

    def test_stage_reports_warn_when_apparmor_parser_rejects_profile(self):
        """Runtime proof: with a failing apparmor_parser the stage must record a
        visible warning, must not print the ✅ deployment line, and must not
        record a hard failure (an unloaded optional profile is not fatal)."""
        out, warns = self._run_stage55_with_failing_apparmor()
        self.assertIn(
            "AppArmor bwrap profile",
            out,
            f"stage 55 did not reach the AppArmor step; output was:\n{out}",
        )
        self.assertNotIn(
            "✅ AppArmor bwrap profile deployed",
            out,
            "stage claims the profile deployed after apparmor_parser rejected it",
        )
        self.assertIn("AppArmor", warns, f"no warning recorded; WARN_FILE was {warns!r}")


if __name__ == "__main__":
    unittest.main()
