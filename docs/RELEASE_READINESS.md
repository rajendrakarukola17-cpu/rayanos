# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-01
- **Reviewer:** Agent 5 (Independent Verifier)
- **Baseline Commit Reviewed:** `origin/main` `5613c845508d735065631bf57ece84283b7d88d9`
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence | Gaps Blocking `MET` |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **NOT MET** | - Protected hashes: `python3 tools/update_protected_hashes.py --check` -> **6/6 OK**.<br>- Config schemas: `python3 tools/validate_configs.py` -> **3/3 OK**.<br>- Manifest integrity: `python3 tools/manifest_integrity.py --verify` -> **OK**.<br>- CODEOWNERS: `python3 tools/validate_codeowners.py` -> **OK**.<br>- Dependency audit: `pip-audit --no-deps --disable-pip` across `requirements.txt`, `requirements-optional.txt`, `requirements-dev.txt`, `requirements-tier-b.txt` -> **0 vulnerabilities**.<br>- Secret scan: CI `celina-ci` run `46839411275` (`gitleaks`) -> **success** *(local `gitleaks` `NOT VERIFIED` — binary absent)*. | 1. 8 disabled MCP entries in `features/celina/config/mcp-servers.json` still declare `@latest` and `"integrity": "sha256:placeholder-verify-before-enable"`.<br>2. Open PR [#33](https://github.com/rajendrakarukola17-cpu/rayanos/pull/33) commits ~80 `.log` files + `notes/macubuntu-step1-backup.tar.gz` (must NOT be merged as-is). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **NOT MET** | - GitHub Actions on `5613c84` (Python 3.12): `CI` (`46839411310`), `ops-layer` (`46839411366`), `celina-ci` (`46839411275`) -> all **success**.<br>- `ruff check --select F,E9,B` + `ruff format --check` -> **PASS** (250 files).<br>- `bandit -lll` -> **PASS** (0 High).<br>- Fresh-clone 2x flakiness pytest (`uid=1001`, Python 3.11.2): **3,879 collected — 3,869 passed, 6 failed (all Stage 00 Python >= 3.12 preflight), 4 skipped, 0 errors; 0 flakiness across 2 runs**. | 1. **`bandit -ll` FAILS** (exit 1): 1 Medium `B108` at `features/celina/celina_pkg/plugins/self_heal.py:332` due to misaligned `# nosec B108` ([#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39)).<br>2. `ops/bin/check_imports.py --runtime` is **NOT VERIFIED** (unrun in CI; blocked locally by Python 3.11.2). |
| **G2 — Adversarial Security & Red-Team Acceptance** | **NOT MET** | - Verified **PASSING** defenses (`tests/acceptance/test_agent5_adversarial_verification.py`, 121 passed): production `_trusted_issuer_available() == False` fail-closed; argument/tool swap & expired/subclassed token rejection; 32-thread token replay race allows `<= 1`; symlink & `..` traversal blocked across file tools; EvidenceLedger 20-thread contention + single-byte tamper & deletion fail-closed; concurrent SSRF IP obfuscation checks (decimal/hex/octal/IPv4-mapped IPv6/metadata) blocked. | **3 HIGH + 2 MEDIUM/LOW open findings** (tracked as strict `xfail` in WP2 suite):<br>- [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) **HIGH**: `run_under_landlock`, `SelfHealingExecutor`, and `MCPLoader` leak ambient `os.environ` (secrets + `PYTHONSTARTUP`/`LD_PRELOAD`) to child processes.<br>- [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35) **HIGH**: `connectors/base.py::_http_request` lacks resolved-IP pinning and per-hop redirect SSRF validation when `allow_redirects=True`.<br>- [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) **HIGH**: `ApprovalToken` lacks HMAC/broker binding; in-process forged tokens pass `verify_and_consume()`.<br>- [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36) **MEDIUM**: zero-width & homoglyph evasion of `detect_prompt_injection()`; unescaped `</tool_result>` in `router._sanitize_tool_prompt_content()`.<br>- [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) **LOW**: `read_file('/tmp/a\x00b')` raises unhandled `ValueError`. |
| **G3 — Installer Abuse, Upgrade & Rollback** | **NOT MET** | - Verified **PASSING**: `install.sh --dry-run` rejects malformed `--profile` (`../../etc/passwd`, `; touch ...`, `$(touch ...)`, `nonexistent-profile`) and unknown flags with exit 2; 3x repeated offline dry-runs + read-only HOME cause zero mutations; synthetic v4.3 `--dry-run --upgrade` preserves `0600` secret & SQLite SHA-256; `migrate-memory-v45.py` dry-run makes zero DB writes and first migration succeeds. | 1. [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37) **MEDIUM**: `migrate-memory-v45.py` crashes on 2nd in-place run (`CREATE VIRTUAL TABLE` not idempotent).<br>2. [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) **MEDIUM**: `install.sh` accepts `--profile ''`, shell metacharacters in `TARGET_USER`/`--name`/`--nickname`, and unmatched `--only 999`. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Static unit/mock coverage exists for systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK. | **Not executed on real hardware or Ubuntu 26.04 LTS desktop VM:** live `install.sh --profile macos-only` & `default-8gb`, live `bwrap` isolation (skipped in CI), live Whisper STT, live LibreOffice UNO, live AT-SPI2 clicks, 8 GB `tools/hardware-release-gate.sh` soak, and live rollback verification. |

---

## 2. Go / No-Go Decision by Release Track

| Release Track | Decision | Rationale & Conditions to Flip to GO |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **CONDITIONAL NO-GO** | Core ops scripts, lockfiles, and `macos-only` dry-run/rollback are solid, **but** release is blocked on two small fixes + one host check:<br>1. Fix [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) (`install.sh` empty `--profile`, `TARGET_USER`/`--name` validation, unmatched `--only`) — Agent 1.<br>2. Fix [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) (`bandit -ll` B108 in `self_heal.py:332`) — Agent 4/3.<br>3. Execute one real install -> `--doctor` -> `uninstall.sh` test on Ubuntu 24.04/26.04 LTS desktop (or explicitly accept G4 as `NOT VERIFIED` for `0.1.0-rc1` preview only). |
| **Track 2: `1.0` Celina Core (with live actuation)** | **HARD NO-GO** | **Do not ship `1.0`.** Production actuation is intentionally fail-closed (`_trusted_issuer_available() == False`) with no out-of-process approval broker, AND red-team testing uncovered 3 HIGH security defects ([#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34), [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35), [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41)), 2 MEDIUM defects ([#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36), [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37)), unverified `check_imports.py --runtime`, and unverified G4 hardware/desktop gates. All must be closed and re-verified before `1.0`. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research)** | **LAB-ONLY (OPT-IN, NO SLA)** | Acceptable strictly behind explicit opt-in flags (`observe_only=True` default; `tools/experimental-deep-stack.sh` excluded from `install.sh`; disposable Apple ID guardrail). Never promote to default-on until Track 2 passes. |

---

## 3. Known Issues Requiring Owner Acceptance (Before Any `0.x` Cut)

| Issue / Item | Severity | Owner | Required Action Before `0.1.0` |
| --- | --- | --- | --- |
| [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) Installer argument validation gaps | Medium | Agent 1 | **Must fix** before `0.1.0` |
| [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) `bandit -ll` B108 regression (`self_heal.py:332`) | Medium | Agent 4 / Agent 3 | **Must fix** before `0.1.0` |
| [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34), [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35), [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) High Celina security defects | High | Agent 2 / Agent 3 | Documented as `Celina actuation disabled` for `0.x`; **hard blockers** for `1.0` |
| [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36), [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37), [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) Prompt-injection, DB migration, NUL path | Medium / Low | Agent 1 / 2 / 3 | Document in release notes for `0.x`; **must fix** before `1.0` |
| PR [#33](https://github.com/rajendrakarukola17-cpu/rayanos/pull/33) raw `.log` & `.tar.gz` artifacts | Medium | Agent 4 | **Reject / strip** logs & archives before any merge |
| Stale status files (`macubuntu-pending-work.md`, `notes/release/*`, `FINAL.md`) | Low | Repo Owner / Agent 4 | Archive or delete so `docs/STATUS.md` is the sole status page |
| G4 bare-metal Ubuntu 26.04 LTS & 8 GB hardware gate | High (for GA) | Repo Owner | Run `macubuntu/tools/hardware-release-gate.sh` on real hardware before GA |

---

## 4. Exact Release Cut Commands (Once Go Conditions Are Met)

Run from a **clean, fresh clone** of `main` on Python 3.12 after all blocking issues above are closed and CI is green on the target commit:

```bash
# 1. Verify clean tree and full pre-tag verification
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git rayanos-release
cd rayanos-release
git status --short --branch
cd macubuntu
./ops/bin/verify_layer.sh
python3 ops/bin/check_imports.py --static
python3 ops/bin/check_imports.py --runtime
ruff check --select F,E9,B features/celina/celina_pkg tests/
ruff format --check features/celina/celina_pkg tests/
bandit -r features/celina/celina_pkg -ll -q
PYTHONPATH=features/celina pytest -q tests/
PYTHONPATH=features/celina pytest -q tests/   # 2nd run: verify zero flakiness
python3 tools/update_protected_hashes.py --check
python3 tools/validate_configs.py
python3 tools/manifest_integrity.py --verify
gitleaks detect --source .. --redact --verbose

# 2. Build deterministic release tarball + Debian package (outside git working tree)
VERSION="0.1.0-rc1"   # Replace with approved release tag (0.x or 1.0.0)
./tools/build-release.sh
./tools/build-deb.sh

# 3. Generate SHA-256 checksums and detached GPG signature
cd releases
sha256sum macubuntu-*.tar.gz macubuntu_*.deb > SHA256SUMS
gpg --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS

# 4. Create signed annotated git tag and push ONLY after verification passes
cd ../..
git tag -s "v${VERSION}" -m "Release v${VERSION} (see docs/RELEASE_READINESS.md)"
git push origin "v${VERSION}"

# 5. Create GitHub Release with release notes from docs/RELEASE_NOTES_TEMPLATE.md
gh release create "v${VERSION}" \
  macubuntu/releases/macubuntu-*.tar.gz \
  macubuntu/releases/macubuntu_*.deb \
  macubuntu/releases/SHA256SUMS \
  macubuntu/releases/SHA256SUMS.asc \
  --title "rayanos v${VERSION}" \
  --notes-file /path/to/filled-release-notes.md \
  --prerelease   # Remove --prerelease only when Track passes full G0-G4 GA
```
