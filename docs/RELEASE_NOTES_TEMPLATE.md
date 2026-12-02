# Release Notes Template (`rayanos` / `macubuntu`)

Use this template for every tagged release across all three tracks (`0.x` Ops + Installer, `1.0` Celina Core, or `Experimental`). Replace every bracketed placeholder with verified command outputs — never write "should work" or omit unverified items.

---

```markdown
# rayanos vX.Y.Z — <Track Name> (<YYYY-MM-DD>)

- **Track:** `<0.x Ops + Installer (Celina actuation disabled) | 1.0 Celina Core | Experimental>`
- **Git Commit:** `<40-char SHA>`
- **Release Gate Review:** [`docs/RELEASE_READINESS.md`](docs/RELEASE_READINESS.md)
- **Live Status:** [`docs/STATUS.md`](docs/STATUS.md)

## Scope & Honest Feature Status
- **Included & Verified:**
  - <Item 1 — link to evidence run/test>
- **Off by Default / Experimental:**
  - <Item 1 — exact opt-in flag>
- **Explicitly Not Included / Fail-Closed:**
  - <Item 1 — e.g., Celina Tier-2 actuation disabled until out-of-process broker ships>

## Verification Evidence (Recorded on Release Commit)
| Check | Environment | Result | Evidence Link / Run ID |
| --- | --- | --- | --- |
| `pytest tests/` (2x flakiness run) | Python 3.12, Ubuntu 24.04 | `<N passed, M skipped, 0 failed>` | `<CI run URL>` |
| `ops/bin/verify_layer.sh` | Ubuntu 24.04 / 26.04 | `<PASS/FAIL>` | `<CI run URL>` |
| `ruff` + `mypy --strict` + `bandit -ll` | Python 3.12 | `<0 issues>` | `<CI run URL>` |
| `pip-audit` + `gitleaks` (full history) | CI | `<0 vulns, 0 leaks>` | `<CI run URL>` |
| Target host install/upgrade/rollback | Ubuntu 26.04 LTS | `<VERIFIED | NOT VERIFIED>` | `<hardware log / N/A>` |

## Upgrade & Rollback Notes
- **Before upgrading:**
  ```bash
  celina-export ~/celina-pre-upgrade.tar.gz
  ./macubuntu/install.sh --dry-run --upgrade --profile <profile>
  ```
- **Rollback:**
  ```bash
  ./macubuntu/uninstall.sh --dry-run
  ./macubuntu/ops/bin/rollback.sh <feature> --dry-run
  ```

## Known Issues Accepted for This Release
| Issue | Severity | Impact | Workaround |
| --- | --- | --- | --- |
| `#XX` | `<medium/low>` | `<brief impact>` | `<workaround>` |

## Checksums & Signature Verification
```bash
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS
```
```
