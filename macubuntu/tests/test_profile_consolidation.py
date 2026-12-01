"""Profile tests execute parsing and dry runs only, never host changes."""
import os
from pathlib import Path
import re
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(script, home, **extra):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
           "REPO_DIR": str(ROOT), "DRY_RUN": "1", "PYTHONDONTWRITEBYTECODE": "1", **extra}
    return subprocess.run(["bash", "-c", script], cwd=ROOT, env=env,
                          text=True, capture_output=True, timeout=30)


def test_single_canonical_8gb_profile_has_both_sections_without_duplicates():
    assert not (ROOT / "profiles/default-8gb.env").exists()
    text = (ROOT / "profiles/8gb.env").read_text(encoding="utf-8")
    keys = re.findall(r"^([A-Z_][A-Z0-9_]*)=", text, re.M)
    assert len(keys) == len(set(keys))
    assert {"ENABLE_CELINA", "DOCK_CHOICE", "ENABLE_CPU_MITIGATIONS_OFF",
            "ZRAM_SIZE_EXPR", "SWAPPINESS", "CELINA_SLICE_MAX"} <= set(keys)
    assert re.search(r'^ENABLE_CPU_MITIGATIONS_OFF="?false"?(?:\s|$)', text, re.M)


@pytest.mark.parametrize("profile", ["default-8gb", "macos-only", "power-user"])
def test_installer_profiles_default_to_mitigations_enabled(tmp_path, profile):
    script = ('source core/common.sh; init_defaults; '
              'printf "%s|%s|%s\\n" "$ENABLE_CPU_MITIGATIONS_OFF" "$ENABLE_CELINA" "${ZRAM_SIZE_EXPR-unset}"')
    result = _run(script, tmp_path, PROFILE=profile)
    assert result.returncode == 0, result.stderr
    cpu, celina, zram = result.stdout.strip().split("|")
    assert cpu == "false"
    assert celina == ("false" if profile == "macos-only" else "true")
    assert zram == "unset", "installer selection must not export 8 GB hardware settings"


def test_explicit_environment_overrides_still_win_for_installer(tmp_path):
    script = ('source core/common.sh; init_defaults; '
              'printf "%s|%s\\n" "$ENABLE_CPU_MITIGATIONS_OFF" "$ENABLE_CELINA"')
    result = _run(script, tmp_path, PROFILE="default-8gb", ENABLE_CPU_MITIGATIONS_OFF="true", ENABLE_CELINA="false")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "true|false"


def test_fallback_default_is_also_opt_in(tmp_path):
    empty = tmp_path / "empty.env"
    empty.write_text("# intentionally empty\n")
    result = _run('source core/common.sh; init_defaults; printf "%s\\n" "$ENABLE_CPU_MITIGATIONS_OFF"',
                  tmp_path, PROFILE=str(empty))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "false"


@pytest.mark.parametrize(("profile", "swappiness"), [("8gb", "160"), ("16gb", "100")])
def test_hardware_load_changes_only_hardware_keys_and_overwrites_them(tmp_path, profile, swappiness):
    script = ('source core/common.sh; export ENABLE_CELINA=false ENABLE_CPU_MITIGATIONS_OFF=false SWAPPINESS=999; '
              f'load_hardware_profile "profiles/{profile}.env" || exit $?; '
              'printf "%s|%s|%s\\n" "$ENABLE_CELINA" "$ENABLE_CPU_MITIGATIONS_OFF" "$SWAPPINESS"')
    result = _run(script, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"false|false|{swappiness}"


def test_hardware_loader_rejects_shell_expansion_without_execution(tmp_path):
    marker = tmp_path / "executed"
    evil = tmp_path / "bad.env"
    evil.write_text(f'SWAPPINESS="$(touch {marker})"\n', encoding="utf-8")
    result = _run(f'source core/common.sh; load_hardware_profile "{evil}"', tmp_path)
    assert result.returncode != 0
    assert "unsafe value" in result.stderr
    assert not marker.exists()


@pytest.mark.parametrize(("override", "expected"), [("false", "skipped"), ("true", "would add mitigations=off")])
def test_stage49_only_previews_explicit_choice(tmp_path, override, expected):
    result = _run('bash stages/49-cpu-mitigations-off.sh', tmp_path,
                  PROFILE="default-8gb", ENABLE_CPU_MITIGATIONS_OFF=override)
    assert result.returncode == 0, result.stderr
    assert expected in result.stdout
    assert not list(tmp_path.iterdir())

def test_hardware_stages_use_scoped_parser_not_shell_source():
    expected = {
        "35-memory-zram.sh": ('load_hardware_profile "$PROFILE_FILE"', 'load_hardware_profile "$REPO_DIR/profiles/8gb.env"'),
        "70-feature-celina.sh": ('load_hardware_profile "$REPO_DIR/profiles/${HW_TIER}.env"',),
        "99-verify.sh": ('load_hardware_profile "$REPO_DIR/profiles/${HW_RAM_TIER}.env"',),
    }
    for name, fragments in expected.items():
        text = (ROOT / "stages" / name).read_text()
        for fragment in fragments:
            assert fragment in text
        assert not re.search(r'^\s*source\s+.*(?:PROFILE_FILE|profiles/)', text, re.M)


def test_key_classification_matches_both_8gb_sections(tmp_path):
    text = (ROOT / "profiles/8gb.env").read_text(encoding="utf-8")
    hardware, installer = text.split("# Installer feature defaults", 1)
    pattern = r"^([A-Z_][A-Z0-9_]*)="
    hw_keys = re.findall(pattern, hardware, re.M)
    installer_keys = re.findall(pattern, installer, re.M)
    assert len(hw_keys) == 30 and len(installer_keys) == 59
    script = ('source core/common.sh; for key in "$@"; do '
              'if _is_hardware_profile_key "$key"; then echo "$key=hardware"; '
              'else echo "$key=installer"; fi; done')
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path), "REPO_DIR": str(ROOT)}
    result = subprocess.run(["bash", "-c", script, "profile-test", *hw_keys, *installer_keys],
                            cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    got = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert all(got[key] == "hardware" for key in hw_keys)
    assert all(got[key] == "installer" for key in installer_keys)


def test_hardware_loader_does_not_set_unset_feature_values(tmp_path):
    result = _run('source core/common.sh; load_hardware_profile profiles/8gb.env; '
                  'printf "%s|%s\\n" "${ENABLE_CELINA-unset}" "${ENABLE_CPU_MITIGATIONS_OFF-unset}"', tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "unset|unset"


def test_hardware_loader_validates_even_skipped_feature_lines(tmp_path):
    evil = tmp_path / "bad-feature.env"
    evil.write_text('SWAPPINESS=160\nENABLE_CELINA="$(id)"\n', encoding="utf-8")
    result = _run(f'source core/common.sh; load_hardware_profile "{evil}"', tmp_path)
    assert result.returncode != 0
    assert "unsafe value" in result.stderr


def test_stage49_default_is_disabled_in_dry_run(tmp_path):
    result = _run('bash stages/49-cpu-mitigations-off.sh', tmp_path, PROFILE="default-8gb")
    assert result.returncode == 0, result.stderr
    assert "skipped" in result.stdout
    assert "would add mitigations=off" not in result.stdout
    assert not list(tmp_path.iterdir())
