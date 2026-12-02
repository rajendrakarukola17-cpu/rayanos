# Release Readiness State (`macubuntu` / Celina AI OS 4.4.0)

| Gate | Status | Count / Detail | Owner |
| --- | --- | --- | --- |
| `verify_layer.sh` (non-host gates) | GREEN | 7 PASS, 0 FAIL, 6 SKIP (host/tool) | agent |
| `pytest` (full suite, Python >=3.12) | NOT RUN | `pytest` & Python 3.12 not in sandbox | human / CI |
| `ruff` (`0.8.4`) | NOT RUN | not installed in sandbox | human / CI |
| `mypy --strict` | NOT RUN | not installed in sandbox | human / CI |
| `shellcheck -x` | NOT RUN | not installed in sandbox | human / CI |
| `bandit` / `pip-audit` / `detect-secrets` | NOT RUN | not installed in sandbox | human / CI |
| `protected_hashes.json` pin check | RED | 1 MATCH (`landlock_policy.py`), 5 MISMATCH (pre-existing on `main`, human re-pinning only) | human |
| `health_check.sh --json` | RED | 1 FAIL (no features installed on sandbox) | target host |
| Clean 26.04 VM / `.deb` install | NOT RUN | no VM/systemd in sandbox | human |
