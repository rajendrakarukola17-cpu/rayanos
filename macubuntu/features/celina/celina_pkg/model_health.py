"""Read-only model inventory and integrity diagnostics.

Approximate download sizes are not exact integrity metadata. A recorded local
SHA256SUMS.gear0 detects drift but is not a trusted signature or proof of origin.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
import time

from .download_models import MANIFEST
from .gear05 import WORKER_MODELS
from .main_brain import MainBrain
from .model_integrity import ModelIntegrityError, _hash_regular, _signed_digests
from .specialist_registry import SPECIALISTS

ROOT = Path(__file__).resolve().parents[4]


@dataclass
class HealthResult:
    name: str
    path: str
    status: str
    sha_ok: bool | None
    size_ok: bool | None
    load_ok: bool | None
    tokens_per_sec: float | None
    last_checked: float
    error_message: str | None = None
    sha256: str | None = None
    digest_source: str | None = None
    size_bytes: int | None = None


def inventory() -> dict[str, str]:
    models = {
        name: entry["model_path"] for name, entry in SPECIALISTS.items() if entry["model_path"]
    }
    models.update({f"main_brain_{tier}": path for tier, path in MainBrain.MODELS.items()})
    models.update({f"worker_{name}": f"models/{name}" for name in WORKER_MODELS})
    models.update(
        {f"gear0_{name}": f"models/{name}" for name in MANIFEST if name not in WORKER_MODELS}
    )
    return models


def _recorded_sums(root: Path) -> dict[str, str]:
    try:
        lines = (root / "models" / "SHA256SUMS.gear0").read_text().splitlines()
    except OSError:
        return {}
    result = {}
    for line in lines:
        parts = line.split(maxsplit=1)
        if (
            len(parts) == 2
            and len(parts[0]) == 64
            and all(c in "0123456789abcdefABCDEF" for c in parts[0])
        ):
            result[parts[1].lstrip("*")] = parts[0].lower()
    return result


def check_model(name: str, benchmark: bool = False) -> HealthResult:
    paths = inventory()
    if name not in paths:
        raise KeyError(name)
    root = Path(os.environ.get("CELINA_MODEL_ROOT", str(ROOT))).expanduser()
    path = Path(paths[name]).expanduser()
    if not path.is_absolute():
        path = root / path
    result = HealthResult(name, str(path), "unavailable", None, None, None, None, time.time())
    try:
        if not path.exists():
            result.status, result.error_message = "missing", "Model file not found"
            return result
        result.size_bytes = path.stat().st_size
        result.size_ok = result.size_bytes > 0
        if not result.size_ok:
            result.status, result.error_message = "corrupt", "Empty model file"
            return result
        result.sha256 = _hash_regular(path)
        # Only compare signed entries when explicitly keyed by filename; local
        # download records can detect drift but do not establish authenticity.
        try:
            signed = _signed_digests()
        except ModelIntegrityError:
            signed = {}
        pinned = MANIFEST.get(path.name, (None, None, None, 0))[2]
        expected = signed.get(path.name) or pinned or _recorded_sums(root).get(path.name)
        result.digest_source = (
            "signed manifest"
            if signed.get(path.name)
            else "download manifest"
            if pinned
            else "local drift record"
            if expected
            else None
        )
        if expected:
            result.sha_ok = result.sha256 == expected
            if not result.sha_ok:
                result.status, result.error_message = "corrupt", "SHA-256 mismatch"
                return result
        if benchmark:
            result.error_message = "Load/benchmark not implemented; integrity check only"
        elif not expected:
            result.error_message = "No expected SHA-256; integrity unverified"
        elif result.digest_source == "local drift record":
            result.error_message = "Local digest detects drift only; not authenticated"
        result.status = (
            "ok"
            if result.sha_ok and result.digest_source != "local drift record" and not benchmark
            else "unavailable"
        )
        return result
    except (OSError, ModelIntegrityError) as exc:
        result.error_message = str(exc)
        return result


def check_all(benchmark: bool = False) -> dict[str, HealthResult]:
    results: dict[str, HealthResult] = {}
    by_path: dict[str, HealthResult] = {}
    for name, path in inventory().items():
        if path not in by_path:
            by_path[path] = check_model(name, benchmark)
        results[name] = replace(by_path[path], name=name)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--benchmark", action="store_true", help="Request a load/benchmark (not yet implemented)"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    results = check_all(args.benchmark)
    if args.json:
        print(json.dumps({name: asdict(result) for name, result in results.items()}, indent=2))
    else:
        for r in results.values():
            print(
                f"{r.name:48} {r.status:12} {r.path}"
                + (f" ({r.error_message})" if r.error_message else "")
            )
    return int(any(r.status != "ok" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
