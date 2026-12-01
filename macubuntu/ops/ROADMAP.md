# ROADMAP — integration reading order

A five-phase path through the codebase for an agent (or a new maintainer) that
must change integration behaviour without breaking it. Each phase lists files to
read **in order**; earlier files define contracts later files rely on.

---

## Phase 1 — Entry points & contracts

| # | File | Why |
| --- | --- | --- |
| 1 | `install.sh` (header + arg loop, `:1-200`) | exit-code contract, flag surface, validation rules |
| 2 | `core/common.sh` (`init_defaults`, `run`, `write_user_file`, `apt_*`, `systemctl_*`) | every stage goes through these helpers; `run()` is the dry-run seam |
| 3 | `core/detect.sh` | hardware/OS truth used to pick packages and models |
| 4 | `stages/00-preflight.sh` | the hard gate; what can abort the whole run |
| 5 | `stages/70-feature-celina.sh` | how the Celina subsystem is wired into stages |
| 6 | `features/celina/install.sh` | the only place Python deps are installed; owns the venv + wrappers |
| 7 | `ops/features.registry.json` → `ops/lib/common.sh` → `ops/bin/install_features.sh` | the new feature layer, in dependency order |

**Contract to preserve:** `DRY_RUN=1` is a strict zero-side-effect invariant
(CI asserts it across 3 profiles and 7 flag combinations). Any new code must use
`run`/`do_or_dry`, never a bare command.

## Phase 2 — Core adapters (`features/celina/celina_pkg/`)

| # | File | Why |
| --- | --- | --- |
| 1 | `config.py` | resolves `$HOME`, XDG paths, tier split (`TIER1_AUTO_TOOLS`/`TIER2_APPROVAL_TOOLS`) — imported by everything |
| 2 | `approval.py` | `TOOL_RISK_MAP`, the 7-way parity gate's authority on risk |
| 3 | `tools/__init__.py` | `TOOL_SCHEMAS`, `_AUTO_TOOL_MAP`, `_APPROVAL_TOOL_MAP`; every tool call passes here |
| 4 | `tools/` (auxiliary modules) | the implementations behind the schemas |
| 5 | `embeddings.py` | semantic layer; **external HTTP with no retry (F-11)** |
| 6 | `memory.py` (2 658 lines) | SQLite WAL hybrid memory; 33 tables, FTS + KG |
| 7 | `router.py` | `CelinaRouter.main()` = the `celina` CLI |
| 8 | `dbus_service.py` | `org.macubuntu.Celina` — the actual service surface (not HTTP) |
| 9 | `net_policy.py`, `capabilities.py` | what the process is allowed to reach, enforced at runtime |

## Phase 3 — Configuration & secrets flow

| # | File | Why |
| --- | --- | --- |
| 1 | `features/celina/config/env.template` → `~/.config/celina/env` (0600) | the runtime contract for provider keys |
| 2 | `apps/macubuntu-center/backend.py` | Secret Service keyring access (`org.macubuntu.celina.apikey`) |
| 3 | `config.py` | where env is read; precedence order |
| 4 | `features/celina/config/{neural-schema,mcp-servers,iot-allowlist}.json` | 0600 JSON configs, parity-checked |
| 5 | `ops/AUDIT_SECRETS.md` | which of these must never be committed |

**Rule:** no key in git, no key in `.env` on disk, no key in process argv.

## Phase 4 — Failure paths (retry, timeout, fallback)

| # | File | What to look for |
| --- | --- | --- |
| 1 | `connectors/base.py:380-460` | the bounded-retry HTTP helper that already exists — reuse it |
| 2 | `embeddings.py:281-311, 386-400` | raw `requests` calls without retry (F-11) |
| 3 | `tools/__init__.py` | subprocess calls: all carry `timeout=` (39 occurrences) — keep it that way |
| 4 | `memory.py` | `commit()` sites (7) and WAL handling; crash-consistency |
| 5 | `guardrails.py`, `code_sandbox.py` | what happens when a tool fails mid-action |
| 6 | `stages/40-continuity-audio.sh:115-132` | stage-level silent failure (`\|\| true`, F-10) |

## Phase 5 — Observability

| # | File | What it gives you |
| --- | --- | --- |
| 1 | `evidence.py` | hash-chained ledger; `verify_chain()` |
| 2 | `tools/doctor.sh` (`install.sh --doctor`) | read-only host diagnosis |
| 3 | `stages/99-verify.sh` | the post-install contract (binaries, permissions, units) |
| 4 | `ops/bin/health_check.sh` | feature-level health + drift |
| 5 | `telemetry.py`, `os_events.py` | runtime signal sources |
| 6 | `ops/logs/`, `~/.local/state/macubuntu/install.log` | where to look first when something breaks |

---

## Suggested order of work after this document

1. F-01/F-02 (Celina installer unit path + sed order) — unblocks any real install.
2. F-04 (root CI workflow) — makes every later fix gated.
3. F-05 + `AUDIT_SECRETS.md` — the only irreversible item.
4. F-11 (embeddings retry) — highest-value code change with an existing helper.
5. F-06/F-07/F-08 (unit correctness) — three small, independently testable fixes.
6. F-09 (single switch for features) — prevents the drift this layer was built to stop.
