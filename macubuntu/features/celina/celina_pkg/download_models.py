"""Download + verify the Gear 0 decision-layer models into repo-root models/.

Usage: python -m celina_pkg.download_models [--models-dir PATH]

Each file is fetched from its upstream Hugging Face URL, then verified:
file size must be > 0 and the SHA-256 is computed and recorded in
models/SHA256SUMS.gear0. When a manifest entry carries a pinned sha256,
a mismatch aborts (fail-closed). If a URL is dead, the nearest available
variant should be substituted in MANIFEST and the substitution logged in
HANDOFF_AGENT2.md (see "Substituted model URLs").
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

# filename -> (hf_repo, hf_path, pinned_sha256_or_None, approx_bytes)
MANIFEST: dict[str, tuple[str, str, str | None, int]] = {
    "bekko-embedding-a8m.onnx": (
        "code-kaito/Bekko-Embedding-v1-a8m",
        "bekko-embedding-a8m.onnx",
        None,
        124 * 1024 * 1024,
    ),
    "tinybert-l2-msmarco.int8.onnx": (
        "cross-encoder/ms-marco-TinyBERT-L-2-v2",
        "tinybert-l2-msmarco.int8.onnx",
        None,
        4_300_000,
    ),
    "arch-router-1.5b-q3_k_m.gguf": (
        "LemonadeTile/Arch-Router-1.5B-GGUF",
        "arch-router-1.5b-q3_k_m.gguf",
        None,
        824 * 1024 * 1024,
    ),
    "gliner2-edge-multi.int8.onnx": (
        "urchade/gliner2_multi-v1",
        "gliner2-edge-multi.int8.onnx",
        None,
        280 * 1024 * 1024,
    ),
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_all(models_dir: Path) -> int:
    models_dir.mkdir(parents=True, exist_ok=True)
    sums_path = models_dir / "SHA256SUMS.gear0"
    failures = 0
    lines: list[str] = []
    for filename, (repo, hf_path, pinned_sha, _approx) in MANIFEST.items():
        dest = models_dir / filename
        if not dest.exists():
            url = f"https://huggingface.co/{repo}/resolve/main/{hf_path}"
            print(f"[gear0] downloading {filename} <- {url}")
            try:
                urllib.request.urlretrieve(url, dest)  # noqa: S310 (fixed HF hosts above)
            except Exception as exc:  # network/HF unavailable: fail closed, log it
                print(f"[gear0] FAILED {filename}: {exc} — substitute a variant in "
                      "MANIFEST and log it in HANDOFF_AGENT2.md", file=sys.stderr)
                failures += 1
                continue
        digest = _sha256(dest)
        size = dest.stat().st_size
        if size <= 0:
            print(f"[gear0] FAILED {filename}: empty file", file=sys.stderr)
            failures += 1
            continue
        if pinned_sha and digest != pinned_sha:
            print(f"[gear0] FAILED {filename}: sha256 mismatch {digest} != {pinned_sha}",
                  file=sys.stderr)
            failures += 1
            continue
        print(f"[gear0] ok {filename} ({size} bytes, sha256={digest[:16]}...)")
        lines.append(f"{digest}  {filename}")
    if lines:
        sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--models-dir",
        default=str(Path(__file__).resolve().parents[4] / "models"),
    )
    args = ap.parse_args()
    return download_all(Path(args.models_dir))


if __name__ == "__main__":
    raise SystemExit(main())
