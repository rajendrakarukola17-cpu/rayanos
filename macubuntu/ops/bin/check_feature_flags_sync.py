#!/usr/bin/env python3
"""Verify that ENABLE_* defaults in core/common.sh match ops/features.registry.json."""
import json
import re
import sys
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parents[2]


def check_sync(macubuntu_dir: Path = MACUBUNTU_DIR) -> list[str]:
    registry = json.loads((macubuntu_dir / "ops/features.registry.json").read_text(encoding="utf-8"))
    common_sh = (macubuntu_dir / "core/common.sh").read_text(encoding="utf-8")
    errors: list[str] = []
    for feat_name, feat in registry.items():
        if feat_name.startswith("_") or not isinstance(feat, dict):
            continue
        flag = feat.get("enable_flag")
        default = feat.get("default_enabled")
        if not flag or default is None:
            continue
        pattern = rf'export\s+{re.escape(flag)}="\$\{{{re.escape(flag)}:-([^}}]+)\}}"'
        m = re.search(pattern, common_sh)
        if not m:
            errors.append(f"{feat_name}: {flag} default not found in core/common.sh")
        elif m.group(1) != str(default):
            errors.append(
                f"{feat_name}: {flag} drift — registry={default!r} vs core/common.sh={m.group(1)!r}"
            )
    return errors


if __name__ == "__main__":
    errs = check_sync()
    if errs:
        for e in errs:
            print(f"DRIFT: {e}", file=sys.stderr)
        sys.exit(1)
    print("feature_flags_sync: OK")
