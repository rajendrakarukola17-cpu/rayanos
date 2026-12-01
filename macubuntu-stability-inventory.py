#!/usr/bin/env python3
"""Read-only tracked/untracked inventory and basic syntax checks; not a security proof."""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path("/home/user/macubuntu")
OUTPUT = Path("/home/user/macubuntu-stability-inventory.csv")
raw = subprocess.check_output(
    ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
)
paths = sorted(set(raw.decode("utf-8", errors="surrogateescape").split("\0")) - {""})
counts: Counter[tuple[str, str]] = Counter()
failures: list[tuple[str, str]] = []
with OUTPUT.open("w", encoding="utf-8", newline="") as out:
    writer = csv.writer(out)
    writer.writerow(("path", "kind", "size_bytes", "sha256", "check", "result", "detail"))
    for rel in paths:
        path = ROOT / rel
        if path.is_symlink():
            writer.writerow((rel, "symlink", "", "", "target-not-followed", "not_checked", str(path.readlink())))
            counts[("symlink", "not_checked")] += 1
            continue
        if not path.is_file():
            writer.writerow((rel, "missing_or_nonregular", "", "", "file-presence", "failed", "not a regular file"))
            failures.append((rel, "not a regular file"))
            counts[("missing_or_nonregular", "failed")] += 1
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        suffix = path.suffix.lower()
        kind = suffix or "no_extension"
        check, result, detail = "none", "not_checked", ""
        try:
            if suffix == ".py":
                check = "python-compile-in-memory"
                compile(data, str(path), "exec", dont_inherit=True)
                result = "passed"
            elif suffix in {".sh", ".bash"} or (
                data.startswith(b"#!") and b"bash" in data.split(b"\n", 1)[0]
            ):
                check = "bash-parse-only"
                run = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True, timeout=10)
                result = "passed" if run.returncode == 0 else "failed"
                detail = run.stderr.strip()[:600]
            elif suffix == ".json":
                check = "json-parse-only"
                json.loads(data.decode("utf-8-sig"))
                result = "passed"
            elif suffix == ".toml":
                check = "toml-parse-only"
                tomllib.loads(data.decode("utf-8-sig"))
                result = "passed"
            elif suffix == ".xml":
                check = "xml-parse-only"
                ET.fromstring(data)
                result = "passed"
            elif suffix == ".js":
                check = "javascript-module-parse-only"
                run = subprocess.run(["node", "--input-type=module", "--check"], input=data,
                                     capture_output=True, timeout=10)
                result = "passed" if run.returncode == 0 else "failed"
                detail = run.stderr.decode("utf-8", errors="replace").strip()[:600]
        except (SyntaxError, UnicodeError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
            result = "failed"
            detail = f"{type(exc).__name__}: {exc}"[:600]
        if result == "failed":
            failures.append((rel, detail))
        counts[(check, result)] += 1
        writer.writerow((rel, kind, len(data), digest, check, result, detail))
print(f"inventoried={len(paths)} output={OUTPUT}")
for (check, result), count in sorted(counts.items()):
    print(f"{check}: {result}={count}")
for rel, detail in failures:
    print(f"FAIL {rel}: {detail}")
sys.exit(1 if failures else 0)
