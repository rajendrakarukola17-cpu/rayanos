"""WP3: systemd units must analyse clean and carry a justified hardening baseline.

`systemd-analyze verify` reports every ExecStart target absent from the checking
host, which on a checkout means all of them. `systemd-analyze security` scores
user units as if they were root-owned system units. Both produce a real signal
buried in expected noise, so tools/unit_hardening_review.py classifies findings
and these tests assert the classification is honest:

  * it must FAIL on an unexplained finding (proven by injecting one),
  * it must NOT fail on the expected categories (absent binary, user-unit-scored-
    as-system, D-Bus activation file),
  * Celina-owned units must all carry the hardening baseline.
"""

import json
import shutil
from unittest.mock import patch
import subprocess
import sys
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
TOOL = MACUBUNTU_DIR / "tools" / "unit_hardening_review.py"
SYSTEMD = MACUBUNTU_DIR / "system"


def _review(*args):
    return subprocess.run(
        [__import__("sys").executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        cwd=str(MACUBUNTU_DIR),
    )


class TestReviewGate(unittest.TestCase):
    def test_gate_passes_on_the_current_tree(self):
        r = _review("--gate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("No unexplained unit findings", r.stdout)

    def test_gate_fails_when_systemcallarchitectures_is_removed(self):
        """Regression for the PR #131 gap: a unit carrying the whole user
        baseline EXCEPT SystemCallArchitectures=native must fail the gate,
        named. (Removing the directive from celina-approval-broker.service
        was verified manually to flip --gate to exit 1 as well.)"""
        probe = SYSTEMD / "zz-gate-arch-selftest.service"
        probe.write_text(
            "[Unit]\n"
            "Description=gate arch self-test (created and removed by the test suite)\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            "ExecStart=/bin/true\n"
            "NoNewPrivileges=true\n"
            "RestrictSUIDSGID=true\n"
            "RestrictRealtime=true\n"
            "LockPersonality=true\n"
            "\n"
            "[Install]\n"
            "WantedBy=default.target\n",
            encoding="utf-8",
        )
        try:
            r = _review("--gate")
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("zz-gate-arch-selftest.service", r.stdout)
            self.assertIn("SystemCallArchitectures", r.stdout)
        finally:
            probe.unlink(missing_ok=True)

    def test_gate_fails_on_an_injected_unhardened_unit(self):
        """The gate must not be decorative: a new unit with no hardening and a
        broken directive has to fail it."""
        probe = SYSTEMD / "zz-gate-selftest.service"
        probe.write_text(
            "[Unit]\n"
            "Description=gate self-test (created and removed by the test suite)\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            "ExecStart=/bin/true\n"
            "ThisIsNotADirective=1\n"
            "\n"
            "[Install]\n"
            "WantedBy=default.target\n",
            encoding="utf-8",
        )
        try:
            r = _review("--gate")
            self.assertNotEqual(r.returncode, 0, "gate passed an unhardened unit:\n" + r.stdout)
            self.assertIn("zz-gate-selftest.service", r.stdout)
            self.assertIn("NoNewPrivileges", r.stdout)
        finally:
            probe.unlink()

    def test_gate_passes_again_after_the_probe_is_removed(self):
        self.assertFalse((SYSTEMD / "zz-gate-selftest.service").exists())
        r = _review("--gate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestCelinaUnitsHardened(unittest.TestCase):
    """Every unit macubuntu ships and owns carries the baseline. Third-party
    units are reported but not edited."""

    THIRD_PARTY = {
        "deskflow-user.service",
        "shairport-sync-user.service",
        "uxplay-user.service",
        "ydotoold.service",
        "org.macubuntu.Celina.service",
    }

    def test_owned_services_carry_the_baseline(self):
        data = json.loads(_review("--json").stdout)
        # Only HARDENING gaps are this test's business. VERIFY gaps are covered
        # by TestVerifyHasNoParseErrors; conflating them made this test fail for
        # a reason unrelated to hardening when the runner's systemd differed.
        offenders = [
            u["unit"]
            for u in data
            if any(g.startswith("HARDENING:") for g in u["gaps"])
            and u["unit"] not in self.THIRD_PARTY
            and not u["unit"].startswith(("deskflow", "shairport", "uxplay", "ydotool"))
        ]
        self.assertEqual(offenders, [], f"owned units with hardening gaps: {offenders}")

    def test_user_units_do_not_use_system_only_directives(self):
        """CapabilityBoundingSet/RemoveIPC are rejected by --user systemd; adding
        them would make the unit refuse to load rather than harden anything."""
        data = json.loads(_review("--json").stdout)
        for u in data:
            if u["scope"] != "user":
                continue
            text = (MACUBUNTU_DIR / u["path"]).read_text(encoding="utf-8")
            self.assertNotIn(
                "CapabilityBoundingSet=",
                text,
                f"{u['unit']} is a user unit but sets CapabilityBoundingSet",
            )


class TestWebWatchStaysOptIn(unittest.TestCase):
    """Charter: 'The web-watch template timer must stay opt-in.'"""

    def test_timer_is_not_enabled_by_any_installer(self):
        timer = "celina-web-watch@.timer"
        for pattern in ("stages/*.sh", "core/*.sh", "install.sh", "features/celina/install.sh"):
            for path in MACUBUNTU_DIR.glob(pattern):
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines():
                    if "systemctl" in line and "enable" in line and "web-watch" in line:
                        self.fail(f"{path.name} enables the opt-in timer: {line.strip()}")
        self.assertIn(timer, (SYSTEMD / "systemd" / timer).name)

    def test_timer_targets_its_own_service(self):
        text = (SYSTEMD / "systemd" / "celina-web-watch@.timer").read_text(encoding="utf-8")
        self.assertIn("Unit=celina-web-watch@%i.service", text)


class TestVerifyHasNoParseErrors(unittest.TestCase):
    def test_no_unexpected_verify_output(self):
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze not available")
        r = _review("--json")
        data = json.loads(r.stdout)
        verify_gaps = [
            (u["unit"], g) for u in data for g in u["gaps"] if g.startswith("VERIFY:")
        ]
        self.assertEqual(verify_gaps, [], f"unexpected verify findings: {verify_gaps}")


class TestBaselineIsScopeAware(unittest.TestCase):
    """The one scope exemption must be narrow and must not weaken system units."""

    def test_keyringmode_is_the_only_exemption(self):
        sys.path.insert(0, str(MACUBUNTU_DIR / "tools"))
        import importlib
        m = importlib.import_module("unit_hardening_review")
        self.assertEqual(set(m.BASELINE_SYSTEM_ONLY), {"KeyringMode"})
        # Every exempted directive must still be part of the required baseline,
        # i.e. it is *conditionally* required, never optional.
        for d in m.BASELINE_SYSTEM_ONLY:
            self.assertIn(d, m.BASELINE_REQUIRED)

    def _gaps_for(self, scope):
        sys.path.insert(0, str(MACUBUNTU_DIR / "tools"))
        import importlib

        m = importlib.import_module("unit_hardening_review")
        unit = m.Unit(
            path=Path(f"{scope}.service"),
            text="[Service]\nExecStart=/bin/true\n",
            scope=scope,
            kind="service",
        )
        unit.gaps = []
        m.baseline_gaps(unit)
        return unit.gaps

    def test_system_unit_still_requires_keyringmode(self):
        gaps = self._gaps_for("system")
        self.assertTrue(
            any("KeyringMode" in g for g in gaps),
            f"system unit missing KeyringMode was not flagged: {gaps}",
        )

    def test_user_unit_does_not_require_keyringmode(self):
        gaps = self._gaps_for("user")
        self.assertFalse(
            any("KeyringMode" in g for g in gaps),
            f"user unit should be exempt from KeyringMode: {gaps}",
        )
        # ...but the exemption must not extend to the rest of the baseline.
        self.assertTrue(any("NoNewPrivileges" in g for g in gaps))
        self.assertTrue(any("RestrictRealtime" in g for g in gaps))


class TestCrossAgentRequestsStayVisible(unittest.TestCase):
    """A cross-agent gap is recorded, never silenced.

    The tempting shortcut -- dropping an unowned unit from the review, or
    lowering the baseline -- would make two agents' gates agree by measuring
    less. These tests pin that the exemption is per-unit, named, and printed.
    """

    def _mod(self):
        sys.path.insert(0, str(MACUBUNTU_DIR / "tools"))
        import importlib

        return importlib.import_module("unit_hardening_review")

    def test_exemptions_name_an_owner_and_a_directive(self):
        m = self._mod()
        for unit_name, (exact_gap, note) in m.CROSS_AGENT_PENDING.items():
            self.assertTrue(unit_name.endswith((".service", ".timer", ".socket")))
            self.assertTrue(
                exact_gap.startswith("HARDENING: "),
                f"{unit_name} exemption must name one exact hardening gap, got {exact_gap!r}",
            )
            self.assertTrue(note.strip(), f"{unit_name} has an empty justification")

    def test_the_baseline_is_not_lowered_to_achieve_the_pass(self):
        m = self._mod()
        # The directive the exempted broker lacks must still be required.
        self.assertIn("SystemCallArchitectures", m.BASELINE_REQUIRED)

    def test_exempted_gap_is_moved_not_deleted(self):
        """Fixture-based: the mechanism must work independent of the live
        CROSS_AGENT_PENDING contents (which are empty now that the one real
        entry -- the approval broker -- is fixed in this tree)."""
        m = self._mod()
        fixture = {
            "fixture-unit.service": (
                "HARDENING: missing SystemCallArchitectures=native",
                "Agent N (fixture): lacks SystemCallArchitectures=native; fixture note",
            )
        }
        unit = m.Unit(
            path=Path("fixture-unit.service"),
            text="[Service]\n",
            scope="user",
            kind="service",
        )
        unit.gaps = ["HARDENING: missing SystemCallArchitectures=native"]
        with patch.dict(m.CROSS_AGENT_PENDING, fixture):
            m._apply_cross_agent_exemptions([unit])
        self.assertEqual(unit.gaps, [], "gap should leave the gate-failing list")
        self.assertEqual(
            unit.cross_agent, ["HARDENING: missing SystemCallArchitectures=native"],
            "gap must be preserved for the report, not discarded",
        )
        self.assertIn("fixture", unit.cross_agent_note)

    def test_exemption_matches_one_exact_gap_only(self):
        """An exemption must not wave through a *different* hardening gap on
        the same unit: only the named gap moves, the rest still fail."""
        m = self._mod()
        fixture = {
            "fixture-unit.service": (
                "HARDENING: missing SystemCallArchitectures=native",
                "Agent N (fixture): one exact gap only",
            )
        }
        unit = m.Unit(
            path=Path("fixture-unit.service"),
            text="[Service]\n",
            scope="user",
            kind="service",
        )
        unit.gaps = [
            "HARDENING: missing SystemCallArchitectures=native",
            "HARDENING: missing NoNewPrivileges=True",
        ]
        with patch.dict(m.CROSS_AGENT_PENDING, fixture):
            m._apply_cross_agent_exemptions([unit])
        self.assertEqual(
            unit.gaps, ["HARDENING: missing NoNewPrivileges=True"],
            "a different hardening gap must remain gate-failing",
        )
        self.assertEqual(
            unit.cross_agent, ["HARDENING: missing SystemCallArchitectures=native"]
        )

    def test_non_cross_agent_units_are_untouched(self):
        m = self._mod()
        unit = m.Unit(path=Path("some-other.service"), text="[Service]\n", scope="system", kind="service")
        unit.gaps = ["HARDENING: missing NoNewPrivileges=True"]
        m._apply_cross_agent_exemptions([unit])
        self.assertEqual(unit.gaps, ["HARDENING: missing NoNewPrivileges=True"])
        self.assertEqual(unit.cross_agent, [])


if __name__ == "__main__":
    unittest.main()
