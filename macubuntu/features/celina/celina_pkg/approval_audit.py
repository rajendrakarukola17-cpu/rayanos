"""Append-only, hash-chained audit log for approval-broker decisions (WP2).

Integrity model: every record embeds ``prev_hash`` (the SHA-256 of the previous
record's canonical encoding) and its own ``hash`` over the canonical encoding
of everything before the ``hash`` field. Genesis uses ``"0" * 64``. Deleting,
reordering, inserting or editing any earlier record breaks verification at the
first altered position. The chain detects tampering; it does not prevent it
(anyone with write access to the file can rewrite history wholesale — for real
immutability use an external WORM sink, which is a host/deployment concern).

Guarantees this module makes:
- only append happens; there is deliberately no update/delete API;
- records are flushed and fsync'd before the call returns (durability);
- files are created with mode 0600 and opened O_NOFOLLOW + O_APPEND;
- verification recomputes the whole chain and returns every problem found;
- an empty log verifies clean (genesis state).

Guarantees this module does NOT make:
- no external anchoring (no witnessed/timestamped notarization);
- no protection against total replacement of the file by the file's owner;
- no secrecy: records are integrity-protected, not encrypted. Do not log raw
  secrets, payloads' secret fields, or bearer handles (log SHA-256 of a
  handle, never the handle).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any

_GENESIS = "0" * 64
_HASH_KEYS = ("prev_hash", "hash")


class AuditError(Exception):
    """The audit log could not be appended to or verified."""


def _canonical(obj: dict[str, Any]) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


class ApprovalAudit:
    """Single-writer append-only hash-chained JSONL audit log."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = os.fspath(path)
        self._lock = threading.Lock()
        if os.path.islink(self._path):
            raise AuditError(f"audit path is a symlink: {self._path}")
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.close(fd)
        except OSError as exc:  # pragma: no cover - close failure is not actionable
            raise AuditError(f"cannot open audit log: {exc}") from exc

    @property
    def path(self) -> str:
        return self._path

    def _read_last(self) -> tuple[int, str]:
        """Return (seq, hash) of the last record; (-1, genesis) for an empty log."""
        try:
            with open(self._path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            raise AuditError(f"cannot read audit log: {exc}") from exc
        if not data.strip():
            return -1, _GENESIS
        last = data.rstrip(b"\n").split(b"\n")[-1]
        try:
            record = json.loads(last)
        except ValueError as exc:
            raise AuditError(f"last audit record is not JSON: {exc}") from exc
        if type(record) is not dict or "seq" not in record or "hash" not in record:
            raise AuditError("last audit record is malformed")
        return int(record["seq"]), str(record["hash"])

    def append(self, kind: str, **fields: Any) -> dict[str, Any]:
        """Append one event. Raises AuditError; callers must fail closed."""
        if type(kind) is not str or not kind or len(kind) > 64:
            raise AuditError("invalid audit event kind")
        record = {k: v for k, v in fields.items() if v is not None}
        record["kind"] = kind
        with self._lock:
            seq, prev = self._read_last()
            seq += 1
            record["seq"] = seq
            record["prev_hash"] = prev
            body = _canonical({k: v for k, v in record.items() if k != "hash"})
            record["hash"] = hashlib.sha256(body).hexdigest()
            line = _canonical(record) + b"\n"
            fd = os.open(
                self._path,
                os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0),
            )
            try:
                os.write(fd, line)
                os.fsync(fd)
            except OSError as exc:
                raise AuditError(f"audit append failed: {exc}") from exc
            finally:
                os.close(fd)
            return record

    def verify(self) -> list[str]:
        """Return a list of integrity problems; empty means the chain is intact."""
        problems: list[str] = []
        try:
            with open(self._path, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            return [f"cannot read audit log: {exc}"]
        if not raw.strip():
            return []
        prev = _GENESIS
        expected_seq = 0
        for i, line in enumerate(raw.rstrip(b"\n").split(b"\n")):
            where = f"record {i}"
            try:
                record = json.loads(line)
            except ValueError as exc:
                problems.append(f"{where}: not JSON ({exc})")
                return problems
            if type(record) is not dict:
                problems.append(f"{where}: not an object")
                return problems
            if record.get("seq") != expected_seq:
                problems.append(
                    f"{where}: seq is {record.get('seq')!r}, expected {expected_seq} (deleted/inserted records)"
                )
            if record.get("prev_hash") != prev:
                problems.append(f"{where}: prev_hash does not match previous record (chain broken)")
            body = _canonical({k: v for k, v in record.items() if k != "hash"})
            digest = hashlib.sha256(body).hexdigest()
            if record.get("hash") != digest:
                problems.append(f"{where}: hash mismatch (record altered)")
            if problems:
                return problems
            prev = digest
            expected_seq += 1
        return problems

    def head(self) -> str:
        """SHA-256 chain head (genesis constant for an empty log)."""
        return self._read_last()[1]
