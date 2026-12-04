# Agent 7 — session 2 handoff

## Status

- **Priority 1 — PASS (registry foundation):** `features/celina/models/models.yaml`
  contains 29 specialists and three Main Brain tier descriptions. The registry
  loads a validated YAML snapshot at import; missing/invalid YAML (or missing
  PyYAML) uses a deep-copied hardcoded fallback. `reload_registry()` returns a
  new snapshot and does not activate it; the caller owns synchronization and
  swapping. `save_registry()` validates conflicts and atomically replaces the
  YAML while preserving Main Brain entries. Enabled specialists are filtered
  from the normal execution candidate list. The installer copies the file on
  first install but preserves existing edits on reinstall. PyYAML is a pinned
  runtime dependency. Main Brain tier configuration is **descriptive only**:
  the Main Brain loader still uses its hardcoded values. Changing YAML does
  not hot-reload any active consumers or implement model switching.
- **Priority 2 — PARTIAL:** Added Gear 0.5 start/finish and escalation-target
  emissions alongside existing events, plus a best-effort JSONL mirror and
  `celina tail [-f] [--filter stage=escalation]`. A background thread writes
  a bounded queue to `$XDG_DATA_HOME/celina/events.jsonl` (default
  `~/.local/share/celina/events.jsonl`), rolling at 10 MiB to `.1`. The CLI
  follows that file across processes and reopens it after rotation; it is
  not a socket. It polls approximately every 200 ms. The queue can drop events,
  filesystem errors are ignored, shutdown may lose buffered records, and the
  mirror is designed for one daemon writer (multiple processes can race at
  rotation). A slow follower can miss records across multiple rotations.
  Only non-sensitive metadata should be emitted; arbitrary route labels are
  reduced to known labels in the disk mirror, but other event types remain the
  publisher's responsibility. Completion is not yet emitted on every early
  return; the existing L0 stage denotes the tier-0 reflex, not the separate
  L0 cache lookup. This is **not** a complete request-correlated stage trace.
- **Priority 3 — PASS with schema limitation:** `get_trend()` reads the existing
  request_log database read-only and returns UTC daily series, confidence
  buckets, and mean latency by recorded resolver. Empty databases return
  `days` zero-valued daily points (the acceptance check requires seven dates),
  not empty date lists. `escalation_reasons` is empty because request_log does
  not record reasons; no reasons are invented. Local resolution and quality
  deliberately use the same definitions as `weekly_rollup()`. The known
  incomplete router telemetry remains Agent 6's work.
- **Priority 4 — SKIP:** No API scaffold because Priority 2 is partial and the
  full acceptance requirements for 1–3 were not all met. No GTK panels.

## Verification

- Focused tests: 26 passed including cross-process CLI, rotation, fallback,
  atomic replace, asymmetric conflicts, and trend gaps.
- Full suite: 5,196 passed, 12 skipped, 2 subtests passed, using a temporary
  Python 3.11 venv with the Celina source installed through a `.pth` file.
  An earlier run without that environment had 22 failures from missing
  subprocess imports and installer dependencies.
- `ruff check --select F,E9,B features/celina/celina_pkg tools`: pass.
- `ruff format --check features/celina/celina_pkg tools`: fails only on
  `tools/unit_hardening_review.py`, an unchanged pre-existing file; all
  Celina package files pass. It was intentionally not reformatted.
- Regenerated module classification manifest and documentation for new modules.

## Coordination and remaining scope

No edits were made to `voice.py`, `control.py`, `briefing.py`, `main_brain.py`
or `dispatch.py`. Router changes are additive event emissions; no telemetry
logging seams were changed. This checkout did not contain Agent 6's new edits;
no rebase or pull was performed. Future merges must retain both sets of
router changes and should re-test stage semantics and telemetry.

Still missing: complete correlated pipeline events, safe activation and
persistence controls, authentication/authorization for a future API, model
load/unload/switch and benchmark lifecycle, model-health SQLite caching, the
API and all GTK control-centre panels. The production model-signing key remains
unprovisioned; local checksum drift detection is not upstream authenticity.

## Session 2.5 — rebase + emit coverage

### Rebase and coordination

Agent 6 PR #119 was merged as `ff4e28b`. The initial rebase encountered
spurious add/add conflicts because this checkout was shallow; it was aborted.
After deepening history, `ac595316` was confirmed to be an ancestor of
`ff4e28b` and the rebase fast-forwarded with **zero conflict hunks**. There is
therefore no conflict-resolution diff to paste: Agent 6's existing
`_log_resolved()` calls and the Agent 7 emissions were both already in the
merged base. This session does not change `_log_resolved()` or its call sites,
L0/emotion/telemetry behavior, or `voice.py`, `briefing.py`, `main_brain.py`,
`dispatch.py`, `control.py`, or `gear05.py`.

### Event sites and coverage

`tests/test_events_emit_coverage.py` exercises:

1. `pipeline.start` and `pipeline.complete` for normal, early-return and
   exception paths (`test_l0_hit_emits_pipeline_start_and_l0_and_complete`,
   `test_early_return_emits_completion`, `test_exception_emits_error_completion`).
2. Actual L0 cache hit/miss with latency and source (L0 and L1 tests). The old
   reflex event is now named `reflex`, rather than incorrectly reporting a
   second L0 cache result (`test_reflex_hit_reports_reflex_not_cache`).
3. L1 hit/miss with latency (`test_l1_hit_emits_pipeline_start_and_l0miss_and_l1hit_and_complete`,
   `test_gear05_hit_emits_ordered_start_finish`).
4. Route decision metadata (`test_gear05_hit_emits_ordered_start_finish`,
   `test_escalation_emits_route_and_escalation_and_l4_finish`).
5. Gear 0.5 micro and SmolLM L3 start/finish with latency and outcome
   (`test_gear05_hit_emits_ordered_start_finish`,
   `test_smollm_start_finish_after_micro_miss`).
6. Escalation decisions from actual briefings for specialist, Main Brain and
   orchestrator, with reason and confidence (`test_escalation_emits_route_and_escalation_and_l4_finish`,
   `test_specialist_escalation_includes_specialist_name_in_emit`,
   `test_orchestrator_emits_decision_and_finish`).
7. L4 completion with specialist name and latency for each of those paths
   (the same three escalation tests).
8. End-to-end JSONL reader sequence (`test_jsonl_tail_shows_escalation_path`).
   Separate local/cloud tier start/finish events are covered by the
   orchestrator test. Existing verified-completion metadata is retained where
   `_finalize_reply` was called.

Every one of the 23 router `events.emit()` call sites was individually replaced
with `None`; the event-coverage test module failed for each mutation. The file
was then restored byte-identically (SHA-256 comparison). The tests use stubbed
model/dispatch backends, not real inference.

### JSONL tail transcript

The following was produced by the real `celina_pkg.tail` reader from a test
request with a stubbed Main Brain, not a production inference:

```text
18:35:57.876  pipeline.start  {"input_len": 29}
18:35:57.877  pipeline.stage  {"stage": "L0", "hit": false, "source": null, "latency_ms": 0.0012560000186567777}
18:35:57.877  pipeline.stage  {"stage": "reflex", "hit": false, "latency_ms": 0.0017479999314673478}
18:35:57.877  pipeline.stage  {"stage": "L1", "hit": false, "latency_ms": 0.0018389999922874267}
18:35:57.878  pipeline.route  {"intent": "coder", "task_shape": "coding", "confidence": 0.3}
18:35:57.878  pipeline.stage  {"stage": "L3", "phase": "start", "backend": "micro"}
18:35:57.878  pipeline.stage  {"stage": "L3", "phase": "finish", "backend": "micro", "hit": false, "resolved_at": null, "latency_ms": 0.0012630000583158107}
18:35:57.878  pipeline.escalation  {"reason": "low_confidence", "target": "specialist", "confidence": 0.3}
18:35:57.878  pipeline.escalation  {"reason": "low_confidence", "target": "main_brain", "confidence": 0.3}
18:35:57.878  pipeline.stage  {"stage": "L4", "phase": "finish", "specialist": null, "latency_ms": 0.0009469999895372894}
18:35:57.881  pipeline.complete  {"resolved_at": "main_brain_preempt", "latency_ms": 4.9658049999834475, "verified": true}
```

### Verification and remaining limitations

- Full test suite: **5,259 passed, 12 skipped, 2 subtests passed** using a
  temporary Python 3.11 venv. From `macubuntu/features/celina`, both
  `ruff check --select F,E9,B celina_pkg/ tools/` and
  `ruff format --check celina_pkg/ tools/` pass. A broader check of
  `macubuntu/tools` still flags the unchanged pre-existing
  `macubuntu/tools/unit_hardening_review.py`.
- Events remain best-effort: bounded queues and the JSONL writer can drop
  records, and the stream has no request identifier, so concurrent requests
  cannot be reliably correlated. A stage that raises may emit the enclosing
  error completion without its own finish event. Commands that return before
  routing emit start/complete only. The transcript above does not prove real
  model availability or reliable delivery.
- Agent 6's request-log changes are untouched. Model signing remains a
  separate infrastructure issue; this session does not implement the API or UI.
