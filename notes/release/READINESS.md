# Release Readiness Report — `macubuntu` / Celina AI OS 4.4.0

**Verdict: BLOCKED** (pending human execution of full toolchain & Ubuntu 26.04 VM verification + `protected_hashes.json` re-pinning).

## Gate Table

| Gate | Command | Result | Evidence File |
| --- | --- | --- | --- |
| `verify_layer.sh` (non-host gates) | `bash macubuntu/ops/bin/verify_layer.sh` | **PASS** (7 PASS, 0 FAIL, 6 SKIP) | `notes/release/baseline-2026-12-01.txt` |
| `health_check.sh --json` | `bash macubuntu/ops/bin/health_check.sh --json` | **RED** (no features installed on sandbox) | `notes/release/baseline-2026-12-01.txt` |
| `protected_hashes.json` pin check | `sha256sum` vs `macubuntu/selfimprove/protected_hashes.json` | **RED** (1 MATCH, 5 MISMATCH pre-existing) | `notes/release/baseline-2026-12-01.txt` |
| `pytest` (Python >=3.12) | `pytest tests/ -q` | **NOT RUN** (not installed in sandbox) | — |
| `ruff` (`0.8.4`) | `ruff check` / `ruff format --check` | **NOT RUN** (not installed in sandbox) | — |
| `mypy --strict` | `mypy --strict --follow-imports=skip features/celina/celina_pkg` | **NOT RUN** (not installed in sandbox) | — |
| `shellcheck -x` | `shellcheck -x ...` | **NOT RUN** (not installed in sandbox) | — |
| `bandit` / `pip-audit` / `detect-secrets` | `bandit` / `pip-audit` / `detect-secrets` | **NOT RUN** (not installed in sandbox) | — |
| Clean Ubuntu 26.04 VM / `.deb` install | `tools/build-deb.sh` + `dpkg -i` + `health_check.sh --json` | **NOT RUN** (no VM/systemd in sandbox) | — |

## L7 Sensitive `tools/` SHA-256 Hashes (for human re-pinning)
- `macubuntu/tools/lib/read_version.sh`: `c394fc90c754c1ee4b69313622ba952d7f87ff449de3b84022a97befe68f7bd8`
- `macubuntu/tools/build-release.sh`: `d7ca772ddaf2c592fe52855d8de44ae28965756146b77ebdbae9c7d68a322e62`
- `macubuntu/tools/build-deb.sh`: `db319a16f12bb368c2841d4f0aa90a6df3c1523cb2961c3b9cabbc1e51818186`

## Exact Commands for Human Execution
```bash
cd macubuntu
pytest tests/ -q
ruff check --select F,E9,B features/celina/celina_pkg/ features/celina/tools/
ruff format --check features/celina/celina_pkg/ features/celina/tools/
mypy --strict --follow-imports=skip features/celina/celina_pkg
shellcheck -x install.sh stages/*.sh core/*.sh features/celina/install.sh tools/*.sh tools/lib/*.sh ops/bin/*.sh
bandit -r features/celina/celina_pkg/ -lll -q
pip-audit -r features/celina/requirements.txt
detect-secrets scan --all-files
```
