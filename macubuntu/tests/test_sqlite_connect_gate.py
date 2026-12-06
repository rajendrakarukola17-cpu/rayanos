"""T3 gate: in-lane modules must not open a write-path SQLite connection with
raw sqlite3.connect lacking a busy timeout, and must not bypass the shared
sqlite_utils helper where WAL applies.

Rule enforced per source line containing ``sqlite3.connect(`` in the covered
files: the line must either
  - be a read-only URI (``mode=ro``), which cannot take WAL, or
  - pass ``timeout=`` explicitly (busy-lock handling), or
  - not exist because the module routes through ``init_production_db``.

l4/store.py intentionally keeps journal_mode=DELETE (its _sqlite_guard
rejects WAL sidecars), so there the gate only requires the timeout.
"""

from __future__ import annotations

import pathlib
import re
import unittest

CELINA_PKG = pathlib.Path(__file__).resolve().parents[1] / "features" / "celina" / "celina_pkg"

COVERED = [
    "gear0.py",
    "l0_cache.py",
    "memory.py",
    "state_ops.py",
    "selfimprove/l4/store.py",
    "app_intents.py",
    "db_migration.py",
]

_CONNECT_RE = re.compile(r"sqlite3\.connect\(")


class TestSqliteConnectGate(unittest.TestCase):
    def test_no_bare_write_connect_in_covered_modules(self) -> None:
        violations: list[str] = []
        for rel in COVERED:
            path = CELINA_PKG / rel
            if not path.is_file():
                violations.append(f"{rel}: file missing")
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _CONNECT_RE.search(line):
                    if "mode=ro" in line:
                        continue  # read-only URI cannot take WAL; documented exception
                    if "timeout=" in line:
                        continue  # explicit busy-lock handling
                    violations.append(f"{rel}:{lineno}: {line.strip()}")
        self.assertEqual(
            violations, [], "raw sqlite3.connect without timeout/ro-mode:\n" + "\n".join(violations)
        )

    def test_write_modules_use_shared_helper(self) -> None:
        for rel in ("gear0.py", "l0_cache.py"):
            src = (CELINA_PKG / rel).read_text(encoding="utf-8")
            self.assertIn(
                "init_production_db", src, f"{rel} must route writes through sqlite_utils"
            )


if __name__ == "__main__":
    unittest.main()
