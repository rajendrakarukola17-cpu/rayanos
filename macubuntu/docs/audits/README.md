# Audits

Read-only investigations. No behaviour changed by any document here.

| Audit | Scope | Headline finding |
|---|---|---|
| [`AUDIT_L0_CACHE.md`](AUDIT_L0_CACHE.md) | `l0_cache.py`, the reflex fast path | The **exact-match tier is global** — keyed on prompt text alone, so it ignores conversation entirely. Conversation scoping does not cover it. Plus unbounded on-disk growth: no TTL, no eviction. |
| [`AUDIT_SQLITE.md`](AUDIT_SQLITE.md) | 64 `sqlite3.connect()` sites | **Seven modules open SQLite without WAL** and with no `timeout=`, so lock contention is possible under the thread fan-out used by the provider ensemble. |
| [`AUDIT_AUTONOMY.md`](AUDIT_AUTONOMY.md) | `celina_pkg/autonomy/` | **Zero `events.emit` in the whole package.** `engine.py:347` calls `route_for_autonomy` directly, bypassing `ask()`, so no request id is ever minted. |

## How these relate to request-ID work

`macubuntu/docs/RY06_COVERAGE_AUDIT.md` records that RY-06 is **FIXED for
pipeline events** and **PARTIAL** for telemetry, receipts, subprocesses,
autonomy and SQLite. These three audits are the detail behind three of those
PARTIAL rows:

- autonomy → `AUDIT_AUTONOMY.md` §1–2
- SQLite → `AUDIT_SQLITE.md` §3
- L0 cache → `AUDIT_L0_CACHE.md` §4 (the `req_id`/`trace_id` confusion)

## Findings worth acting on regardless

1. **`router.py:2180`** built `req_id` from `trace.trace_id` — the *telemetry*
   id — and passed it as `request_id=`. Request telemetry was labelled with an
   id that could never match the event stream. **Fixed**; the request id now
   wins and the telemetry id is kept as a separate `telemetry_trace_id` field.
2. **`l0_cache.check()`** caches arbitrary user turns keyed on prompt text
   alone. The pattern and math tiers are correct; the exact tier is one
   row-key away from showing conversation B an answer generated in
   conversation A.
3. **`autonomy/supervisor.py:336`** catches `except Exception`, so a
   cancellation leaves a job `status="running"` forever with no `finished_at`
   and no commit — the same class of bug RY-06 fixed for stages with a
   `finally`.
