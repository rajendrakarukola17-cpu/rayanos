"""Exercise the release workflow's artifact handoff with disposable builder outputs."""

import subprocess
from pathlib import Path

import yaml


def test_release_workflow_upload_contains_both_verified_artifacts(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / ".github/workflows/release.yml").read_text())
    steps = workflow["jobs"]["build-rc"]["steps"]
    macubuntu = tmp_path / "macubuntu"
    tools = macubuntu / "tools"
    tools.mkdir(parents=True)
    for script, option, artifact in (
        ("build-deb.sh", "--out", "macubuntu_4.4.0_all.deb"),
        ("build-release.sh", "--output-dir", "macubuntu-v4.4.0.tar.gz"),
    ):
        (tools / script).write_text(
            "out=releases\n"
            f"if [[ ${{1:-}} == {option} ]]; then out=$2; fi\n"
            'mkdir -p "$out"\n'
            f'echo fixture > "$out/{artifact}"\n'
            '(cd "$out"; shopt -s nullglob; sha256sum *.deb *.tar.gz > SHA256SUMS)\n',
            encoding="utf-8",
        )

    build_start = next(
        i for i, step in enumerate(steps) if step.get("name", "").startswith("Build .deb")
    )
    upload_index = next(
        i for i, step in enumerate(steps) if "actions/upload-artifact@" in step.get("uses", "")
    )
    for step in steps[build_start:upload_index]:
        subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
            cwd=tmp_path / step.get("working-directory", "macubuntu"),
            check=True,
        )
    upload = tmp_path / steps[upload_index]["with"]["path"].rstrip("/")
    assert {p.name for p in upload.iterdir()} == {
        "macubuntu-v4.4.0.tar.gz",
        "macubuntu_4.4.0_all.deb",
        "SHA256SUMS",
    }
    subprocess.run(["sha256sum", "--strict", "-c", "SHA256SUMS"], cwd=upload, check=True)
