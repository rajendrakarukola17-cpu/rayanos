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
    # --- Gear 0.5 execution-layer + voice senses (Agent 3) -------------------
    #
    # Every URL below is UNVERIFIED. Hugging Face is unreachable from the build
    # sandbox (huggingface.co and hf-mirror.com both probe 000), so none of
    # these repos could be opened, and no file could be fetched to compute a
    # real SHA-256. They are the nearest plausible upstream names, recorded so
    # `populate_models.sh` has something to act on and so the mismatches are
    # explicit rather than silent. `HANDOFF_AGENT3.md` lists each one with its
    # status; a networked host must confirm liveness and then pin the hash
    # (see `pin_verified_hashes` below).
    "qwen3.5-0.8b-q5_k_m.gguf": (
        "unsloth/Qwen3.5-0.8B-GGUF",  # UNVERIFIED
        "qwen3.5-0.8b-q5_k_m.gguf",  # UNVERIFIED
        None,
        650 * 1024 * 1024,
    ),
    "botpsy-0.8b-q4_k_m.gguf": (
        "botpsy/BotPsy-0.8B-GGUF",  # UNVERIFIED
        "botpsy-0.8b-q4_k_m.gguf",  # UNVERIFIED
        None,
        530 * 1024 * 1024,
    ),
    "smollm2-135m-q4_k_m.gguf": (
        "bartowski/SmolLM2-135M-Instruct-GGUF",
        "SmolLM2-135M-Instruct-Q4_K_M.gguf",
        None,
        101 * 1024 * 1024,
    ),
    "lfm2.5-1.2b-thinking-q4_k_m.gguf": (
        "LiquidAI/LFM2.5-1.2B-Thinking-GGUF",  # UNVERIFIED
        "LFM2.5-1.2B-Thinking-Q4_K_M.gguf",  # UNVERIFIED
        None,
        1024 * 1024 * 1024,
    ),
    "sensevoice-small-q8_0.gguf": (
        "lovemefan/SenseVoice-gguf",  # UNVERIFIED
        "sensevoice-small-q8_0.gguf",  # UNVERIFIED
        None,
        254 * 1024 * 1024,
    ),
    "svara-tts-v1.gguf": (
        "svara/svara-tts-v1-gguf",  # UNVERIFIED
        "svara-tts-v1.gguf",  # UNVERIFIED
        None,
        500 * 1024 * 1024,
    ),
    # === AGENT 4: MAIN BRAIN + SPECIALIST MODELS ===
    # Every repo/path below is derived from the upstream naming convention
    # and is UNVERIFIED: huggingface.co was unreachable from the build
    # sandbox, so no URL was fetched and no file was hashed. pinned_sha is
    # None (never a guess) so the downloader records the computed hash in
    # models/SHA256SUMS.gear0 instead of failing closed on a wrong pin.
    # Verify each on a networked host before trusting it.

    # UNVERIFIED URL
    "qwen3.5-9b-q4_k_m.gguf": (
        "Qwen/Qwen3.5-9B-GGUF",
        "qwen3.5-9b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        5486000000,
    ),
    # UNVERIFIED URL
    "qwen3.5-9b-q6_k.gguf": (
        "Qwen/Qwen3.5-9B-GGUF",
        "qwen3.5-9b-q6_k.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        7848000000,
    ),
    # UNVERIFIED URL
    "qwen3.5-32b-q4_k_m.gguf": (
        "Qwen/Qwen3.5-32B-GGUF",
        "qwen3.5-32b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        19440000000,
    ),
    # UNVERIFIED URL
    "qwen3.5-coder-7b-q4.gguf": (
        "Qwen/Qwen3.5-Coder-7B-GGUF",
        "qwen3.5-coder-7b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        4724000000,
    ),
    # UNVERIFIED URL
    "phi-4-mini-3.8b-q4.gguf": (
        "microsoft/Phi-4-mini-instruct-GGUF",
        "Phi-4-mini-instruct-Q4_K_M.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2684000000,
    ),
    # UNVERIFIED URL
    "qwen2.5-coder-3b-q4.gguf": (
        "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
        "qwen2.5-coder-3b-instruct-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1930000000,
    ),
    # UNVERIFIED URL
    "skywork-or1-math-7b-q4.gguf": (
        "Skywork/Skywork-OR1-Math-7B-GGUF",
        "skywork-or1-math-7b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        5046000000,
    ),
    # UNVERIFIED URL
    "llama-3.2-3b-sql-instruct-q4.gguf": (
        "brittlewis12/Llama-3.2-3B-Instruct-GGUF",
        "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2019000000,
    ),
    # UNVERIFIED URL
    "tablegpt2-7b-q4.gguf": (
        "TableGPT/TableGPT2-7B-GGUF",
        "tablegpt2-7b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        4724000000,
    ),
    # UNVERIFIED URL
    "nuextract-1.5-q4.gguf": (
        "numind/NuExtract-1.5-GGUF",
        "nuextract-1.5-Q4_K_M.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2470000000,
    ),
    # UNVERIFIED URL
    "qwen3.5-2b-vision-q4.gguf": (
        "Qwen/Qwen3.5-VL-2B-GGUF",
        "qwen3.5-vl-2b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2040000000,
    ),
    # UNVERIFIED URL
    "paddleocr-vl-0.9b-q4.gguf": (
        "PaddlePaddle/PaddleOCR-VL-GGUF",
        "paddleocr-vl-0.9b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1074000000,
    ),
    # UNVERIFIED URL
    "lfm2.5-vl-3b-q4.gguf": (
        "LiquidAI/LFM2.5-VL-3B-GGUF",
        "LFM2.5-VL-3B-Q4_K_M.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2147000000,
    ),
    # UNVERIFIED URL
    "yolov11-nano.onnx": (
        "ultralytics/yolo11",
        "yolo11n.onnx",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        6400000,
    ),
    # UNVERIFIED URL
    "speechbrain-ecapa.onnx": (
        "speechbrain/spkrec-ecapa-voxceleb",
        "ecapa-tdnn.onnx",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        85000000,
    ),
    # UNVERIFIED URL
    "hy-mt3-1.8b-q5_k_m.gguf": (
        "Tencent-Hunyuan/HY-MT3-1.8B-GGUF",
        "hy-mt3-1.8b-q5_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1503000000,
    ),
    # UNVERIFIED URL
    "granite-4.2-8b-q4.gguf": (
        "ibm-granite/granite-4.2-8b-GGUF",
        "granite-4.2-8b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        5369000000,
    ),
    # UNVERIFIED URL
    "readerlm-v2-1.5b-q5.gguf": (
        "jinaai/ReaderLM-v2-GGUF",
        "readerlm-v2-q5_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1288000000,
    ),
    # UNVERIFIED URL
    "llama-guard-3-1b-q4.gguf": (
        "meta-llama/Llama-Guard-3-1B-GGUF",
        "Llama-Guard-3-1B-Q4_K_M.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1026000000,
    ),
    # UNVERIFIED URL
    "graft-1b-agentic-q6.gguf": (
        "graft/Graft-1B-Agentic-GGUF",
        "graft-1b-agentic-q6_k.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        1042000000,
    ),
    # UNVERIFIED URL
    "granite-4.2-3b-q4.gguf": (
        "ibm-granite/granite-4.2-3b-GGUF",
        "granite-4.2-3b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        2405000000,
    ),
    # UNVERIFIED URL
    "knowledge-moe-32b-q4.gguf": (
        "knowledge/moe-32b-GGUF",
        "knowledge-moe-32b-q4_k_m.gguf",
        None,  # TODO: pin SHA-256 after verifying on a networked host
        21475000000,
    ),

    # === END AGENT 4 ===
}

# Manifest entries whose upstream URL/repo has NOT been confirmed against a live
# Hugging Face host. Kept explicit so "unverified" is a queryable property
# rather than a comment someone has to notice.
UNVERIFIED_FILENAMES: tuple[str, ...] = (
    "qwen3.5-0.8b-q5_k_m.gguf",
    "botpsy-0.8b-q4_k_m.gguf",
    "lfm2.5-1.2b-thinking-q4_k_m.gguf",
    "sensevoice-small-q8_0.gguf",
    "svara-tts-v1.gguf",
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_all(
    models_dir: Path, *, verify_sha: bool = False, only: list[str] | None = None
) -> int:
    models_dir.mkdir(parents=True, exist_ok=True)
    sums_path = models_dir / "SHA256SUMS.gear0"
    failures = 0
    lines: list[str] = []
    entries = {name: spec for name, spec in MANIFEST.items() if only is None or name in only}
    for filename, (repo, hf_path, pinned_sha, _approx) in entries.items():
        dest = models_dir / filename
        if not dest.exists():
            url = f"https://huggingface.co/{repo}/resolve/main/{hf_path}"
            print(f"[gear0] downloading {filename} <- {url}")
            try:
                urllib.request.urlretrieve(url, dest)  # nosec B310 — url is the fixed https://huggingface.co/... template two lines above, never caller-supplied
            except Exception as exc:  # network/HF unavailable: fail closed, log it
                print(
                    f"[gear0] FAILED {filename}: {exc} — substitute a variant in "
                    "MANIFEST and log it in HANDOFF_AGENT2.md",
                    file=sys.stderr,
                )
                failures += 1
                continue
        digest = _sha256(dest)
        size = dest.stat().st_size
        if size <= 0:
            print(f"[gear0] FAILED {filename}: empty file", file=sys.stderr)
            failures += 1
            continue
        if pinned_sha and digest != pinned_sha:
            print(
                f"[gear0] FAILED {filename}: sha256 mismatch {digest} != {pinned_sha}",
                file=sys.stderr,
            )
            failures += 1
            if verify_sha:
                print(
                    "[gear0] --verify-sha: aborting on first mismatch (fail-closed)",
                    file=sys.stderr,
                )
                return 1
            continue
        print(f"[gear0] ok {filename} ({size} bytes, sha256={digest[:16]}...)")
        lines.append(f"{digest}  {filename}")
    if lines:
        sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Download + verify Gear 0 models.")
    ap.add_argument(
        "--models-dir",
        default=str(Path(__file__).resolve().parents[4] / "models"),
    )
    ap.add_argument(
        "--all",
        action="store_true",
        help="Fetch every model in the Gear 0 manifest (models/README.md Gear 0 section).",
    )
    ap.add_argument(
        "--verify-sha",
        action="store_true",
        help="Abort on the first pinned SHA-256 mismatch (fail-closed).",
    )
    ap.add_argument(
        "--only",
        action="append",
        default=None,
        help="Fetch only this manifest filename (repeatable). Implies a subset of --all.",
    )
    args = ap.parse_args(argv)
    return download_all(Path(args.models_dir), verify_sha=bool(args.verify_sha), only=args.only)


if __name__ == "__main__":
    raise SystemExit(main())
