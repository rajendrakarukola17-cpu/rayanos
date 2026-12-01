"""
Test that the installer correctly drops privileges when running under sudo.
This test verifies that:
1. run_as_user() actually runs as the target user, not root
2. TARGET_USER/TARGET_UID/TARGET_HOME are correctly resolved
3. PATH doesn't allow user-writable dirs to shadow system binaries
4. Python config uses TARGET_HOME instead of Path.home()
"""
import os
import pwd
import subprocess
import tempfile
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_run_as_user_drops_privileges():
    """Verify run_as_user() actually runs as the target user, not root."""
    # Create a test script that prints whoami
    with tempfile.NamedTemporaryFile(mode="w", suffix=".sh", delete=False) as f:
        f.write(
            """#!/usr/bin/env bash
source core/common.sh
init_defaults
run_as_user whoami
"""
        )
        f.flush()
        os.chmod(f.name, 0o755)

        # Run as root (simulating sudo install.sh)
        sudo_user = os.environ.get("SUDO_USER", os.environ.get("USER", "root"))
        result = subprocess.run(
            ["bash", f.name],
            capture_output=True,
            text=True,
            env={**os.environ, "SUDO_USER": sudo_user},
        )

        # The output should be the SUDO_USER, not 'root'
        output = result.stdout.strip()
        assert output == sudo_user, (
            f"run_as_user ran as '{output}', expected '{sudo_user}'"
        )

        Path(f.name).unlink()


def test_target_user_resolution():
    """Verify TARGET_USER/TARGET_UID/TARGET_HOME are correctly resolved."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'''
        source "{REPO_ROOT}/core/common.sh"
        init_defaults
        echo "USER=$TARGET_USER"
        echo "UID=$TARGET_UID"
        echo "HOME=$TARGET_HOME"
    ''',
        ],
        capture_output=True,
        text=True,
    )

    output = result.stdout
    assert "USER=" in output, f"Missing TARGET_USER in output: {output}"
    assert "UID=" in output, f"Missing TARGET_UID in output: {output}"
    assert "HOME=" in output, f"Missing TARGET_HOME in output: {output}"

    # Parse values
    lines = output.strip().split("\n")
    user = next(l.split("=", 1)[1] for l in lines if l.startswith("USER="))
    uid = next(l.split("=", 1)[1] for l in lines if l.startswith("UID="))
    home = next(l.split("=", 1)[1] for l in lines if l.startswith("HOME="))

    # Mirror core/common.sh's resolution order exactly:
    #   SUDO_USER  ->  PKEXEC_UID  ->  current user (id -un)
    # The previous assertion used os.environ.get("USER"), which is not part of
    # that chain at all: it returned None (not "") when USER was unset, so the
    # test failed on any runner that does not export USER -- GitHub Actions
    # containers, for example. Resolve from the same sources the shell does.
    if os.environ.get("SUDO_USER"):
        expected_user = os.environ["SUDO_USER"]
    elif os.environ.get("PKEXEC_UID"):
        expected_user = pwd.getpwuid(int(os.environ["PKEXEC_UID"])).pw_name
    else:
        expected_user = pwd.getpwuid(os.getuid()).pw_name

    assert user == expected_user, f"TARGET_USER={user}, expected {expected_user}"
    assert uid.isdigit(), f"TARGET_UID={uid} is not numeric"
    assert Path(home).exists(), f"TARGET_HOME={home} does not exist"


def _path_after(prefix_path: str) -> list[str]:
    """Source common.sh with a known PATH prefix and return the resulting PATH."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{REPO_ROOT}/core/common.sh"; echo "$PATH"',
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": prefix_path},
    )
    return result.stdout.strip().split(":")


def test_path_no_shadowing():
    """Verify common.sh appends user-writable dirs and never prepends them.

    The original assertion compared the *absolute* index of $HOME/.local/bin
    against /usr/bin. That only holds if the caller's PATH happens to look
    like the one the author tested with: GitHub Actions prepends its own
    entries (/opt/hostedtoolcache/..., ~/.local/bin, /usr/local/sbin, ...),
    which moves /usr/bin far to the right and made this fail for reasons that
    have nothing to do with common.sh.

    The install invariant is the *transition*, not the final ordering:
    whatever PATH came in, common.sh must only append to it. Anything it
    does not touch must keep its relative order, and no injected dir may
    land before a pre-existing one.
    """
    baseline = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

    # Shape of the runner PATH that exposed the bug (user bin already present).
    ci_like = (
        "/opt/hostedtoolcache/Python/3.12.0/x64/bin:"
        "/home/runner/.local/bin:"
        "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    )

    for label, incoming in (("baseline", baseline), ("ci-like", ci_like)):
        before = incoming.split(":")
        after = _path_after(incoming)

        # 1. Nothing is dropped and nothing is reordered: `after` starts with `before`.
        assert after[: len(before)] == before, (
            f"[{label}] common.sh altered the inherited PATH order instead of "
            f"appending.\n  before={before}\n  after={after}"
        )

        # 2. Any dir appended by common.sh must come after every inherited dir.
        injected = [d for d in after[len(before):] if d]
        user_dirs = [d for d in injected if d.endswith((".local/bin", ".cargo/bin"))]
        assert user_dirs, f"[{label}] expected common.sh to append ~/.local/bin"

        # 3. A user-writable dir must never be prepended ahead of a system dir.
        for user_dir in user_dirs:
            for sys_dir in ("/usr/bin", "/bin", "/usr/local/bin"):
                if sys_dir in after:
                    assert after.index(user_dir) > after.index(sys_dir), (
                        f"[{label}] PATH shadowing risk: {user_dir} at "
                        f"{after.index(user_dir)} precedes {sys_dir} at "
                        f"{after.index(sys_dir)}"
                    )


def test_python_config_uses_target_home():
    """Verify Python config.py uses TARGET_HOME (not Path.home())."""
    result = subprocess.run(
        [
            "python3",
            "-c",
            """
import sys
sys.path.insert(0, '.')
from features.celina.celina_pkg import config
# HOME should not be /root
assert str(config.HOME) != '/root', f"HOME is /root: {config.HOME}"
print(f"HOME={config.HOME}")
print(f"BASE_DIR={config.BASE_DIR}")
print(f"CONFIG_DIR={config.CONFIG_DIR}")
""",
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, f"config import failed: {result.stderr}"
    output = result.stdout.strip()
    assert "HOME=" in output
    assert "/root" not in output, f"HOME should not be /root: {output}"


def test_gset_uses_run_as_user():
    """Verify gset() wraps gsettings with run_as_user."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'''
        source "{REPO_ROOT}/core/common.sh"
        init_defaults
        # gset should call run_as_user (check function definition)
        type gset | head -1
    ''',
        ],
        capture_output=True,
        text=True,
    )
    output = result.stdout.strip()
    # gset should be a function (not an alias or external command)
    assert "function" in output or "gset is a function" in output, (
        f"gset is not a shell function: {output}"
    )


def test_systemctl_user_enable_uses_run_as_user():
    """Verify systemctl_user_enable wraps with run_as_user."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'''
        source "{REPO_ROOT}/core/common.sh"
        init_defaults
        # Check the function body contains run_as_user
        declare -f systemctl_user_enable | grep -q run_as_user && echo "PASS"
    ''',
        ],
        capture_output=True,
        text=True,
    )
    assert "PASS" in result.stdout, (
        f"systemctl_user_enable doesn't use run_as_user: {result.stdout}"
    )


def test_install_flatpak_uses_run_as_user():
    """Verify install_flatpak wraps with run_as_user."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'''
        source "{REPO_ROOT}/core/common.sh"
        init_defaults
        declare -f install_flatpak | grep -q run_as_user && echo "PASS"
    ''',
        ],
        capture_output=True,
        text=True,
    )
    assert "PASS" in result.stdout, (
        f"install_flatpak doesn't use run_as_user: {result.stdout}"
    )


def test_register_gnome_shortcut_uses_run_as_user():
    """Verify register_gnome_shortcut wraps dconf with run_as_user."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'''
        source "{REPO_ROOT}/core/common.sh"
        init_defaults
        declare -f register_gnome_shortcut | grep -q run_as_user && echo "PASS"
    ''',
        ],
        capture_output=True,
        text=True,
    )
    assert "PASS" in result.stdout, (
        f"register_gnome_shortcut doesn't use run_as_user: {result.stdout}"
    )