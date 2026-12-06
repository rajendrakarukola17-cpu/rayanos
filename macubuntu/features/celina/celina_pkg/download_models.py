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
from contextlib import contextmanager
import hashlib
import os
import shutil
import sys
import urllib.error
import urllib.request
import fcntl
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
# Hugging Face host and which carry no pinned SHA-256. Computed from the
# manifest (not hand-listed) so it can never drift out of date again: a
# previous hand-written list named 5 files while all 32 entries were unpinned.
UNVERIFIED_FILENAMES: tuple[str, ...] = tuple(
    name for name, (_repo, _path, pinned, _size) in MANIFEST.items() if pinned is None
)

# Group selectors for --gear0 / --main-brain / --specialists / --all.
# Partition of MANIFEST by section: Gear 0 decision layer (Agent 2),
# main-brain general models, specialist models (Agent 4), and the
# Gear 0.5/voice set (Agent 3, reachable via --all or --only).
_GEAR0 = (
    "bekko-embedding-a8m.onnx",
    "tinybert-l2-msmarco.int8.onnx",
    "arch-router-1.5b-q3_k_m.gguf",
    "gliner2-edge-multi.int8.onnx",
)
_MAIN_BRAIN = (
    "qwen3.5-9b-q4_k_m.gguf",
    "qwen3.5-9b-q6_k.gguf",
    "qwen3.5-32b-q4_k_m.gguf",
)
GROUPS: dict[str, tuple[str, ...]] = {
    "gear0": _GEAR0,
    "main-brain": _MAIN_BRAIN,
    "specialists": tuple(
        name
        for name in MANIFEST
        if name not in _GEAR0
        and name not in _MAIN_BRAIN
        and name
        not in (
            "qwen3.5-0.8b-q5_k_m.gguf",
            "botpsy-0.8b-q4_k_m.gguf",
            "smollm2-135m-q4_k_m.gguf",
            "lfm2.5-1.2b-thinking-q4_k_m.gguf",
            "sensevoice-small-q8_0.gguf",
            "svara-tts-v1.gguf",
        )
    ),
    "all": tuple(MANIFEST),
}


# Network fetches must never hang forever (urlretrieve offered no timeout).
DOWNLOAD_TIMEOUT_SECONDS = 120


class _RestartDownload(Exception):
    """Internal: the partial download is invalid; restart from zero."""


_LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"


@contextmanager
def _download_lock(models_dir: Path):
    """Serialize downloads targeting one model directory across processes.

    The lock lives beside (rather than inside) ``models_dir`` so a fail-closed
    invocation that creates the directory does not leave a visible artifact in
    an otherwise empty models directory.  ``flock`` releases automatically if
    a downloader is killed, so a crash cannot strand a permanent lock.
    """
    resolved = models_dir.resolve()
    lock_name = (
        f".{resolved.name}.{hashlib.sha256(str(resolved).encode()).hexdigest()[:16]}.download.lock"
    )
    lock_path = resolved.parent / lock_name
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _check_format(filename: str, path: Path) -> str | None:
    """Return an error string if the file is not what its name claims.

    Detects Git LFS pointer files (a text stub, not the model), GGUF files
    without the GGUF magic, and ONNX files that do not start with the
    protobuf ir_version field. Never raises.
    """
    try:
        with path.open("rb") as fh:
            head = fh.read(256)
    except OSError as exc:
        return f"unreadable: {exc}"
    if head.startswith(_LFS_POINTER_PREFIX):
        return "file is a Git LFS pointer, not the model (run git lfs pull)"
    lower = filename.lower()
    if lower.endswith(".gguf") and not head.startswith(b"GGUF"):
        return "not a GGUF file (missing GGUF magic)"
    if lower.endswith(".onnx") and not head.startswith(b"\x08"):
        return "not an ONNX file (missing protobuf ir_version field)"
    return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_sums(sums_path: Path) -> dict[str, str]:
    """Existing SHA256SUMS entries as {filename: digest} (tolerant parser)."""
    out: dict[str, str] = {}
    if sums_path.exists():
        for line in sums_path.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2:
                out[parts[1].lstrip("*")] = parts[0]
    return out


def _write_sums(sums_path: Path, entries: dict[str, str]) -> None:
    """Atomically write SHA256SUMS sorted by filename (tmp + os.replace)."""
    tmp = sums_path.with_suffix(sums_path.suffix + ".tmp")
    tmp.write_text(
        "".join(f"{entries[name]}  {name}\n" for name in sorted(entries)),
        encoding="utf-8",
    )
    os.replace(tmp, sums_path)


def _download_all_unlocked(
    models_dir: Path,
    *,
    verify_sha: bool = False,
    allow_unpinned: bool = False,
    only: list[str] | None = None,
) -> int:
    """Download selected manifest entries. Returns 0 on success, 1 on failure.

    Fail-closed rules:
      * By default (CLI with no flags included) any selected entry without a
        pinned SHA-256 is refused (named in the error). Unverified mode is an
        explicit development opt-in via allow_unpinned=True /
        --allow-unpinned and prints a visible warning.
      * Downloads land in a sibling ``.part`` file and are only moved into
        place (os.replace) after size > 0 and, when pinned, SHA-256 match.
        A truncated download can never masquerade as a valid model.
      * SHA256SUMS.gear0 is merged with prior entries, never wiped by a
        partial (--only) run.
    """
    models_dir.mkdir(parents=True, exist_ok=True)
    sums_path = models_dir / "SHA256SUMS.gear0"
    entries = {name: spec for name, spec in MANIFEST.items() if only is None or name in only}
    unknown = [name for name in (only or []) if name not in MANIFEST]
    if unknown:
        print(f"[gear0] FAILED: unknown manifest entries: {', '.join(unknown)}", file=sys.stderr)
        return 1

    if not allow_unpinned:
        unpinned = [name for name, spec in entries.items() if spec[2] is None]
        if unpinned:
            print(
                "[gear0] FAILED: refusing unpinned model(s) by default: "
                f"{', '.join(unpinned)}. Pin a SHA-256 in MANIFEST (see "
                "tools/pin_models.py), or pass --allow-unpinned for explicit "
                "unverified development mode.",
                file=sys.stderr,
            )
            return 1

    if allow_unpinned:
        print(
            "[gear0] WARNING: unverified development mode (--allow-unpinned). "
            "Downloaded hashes are recorded but NOT checked against any trusted "
            "value. Production/release installs must refuse unpinned models.",
            file=sys.stderr,
        )
    failures = 0
    recorded = _read_sums(sums_path)
    for filename, (repo, hf_path, pinned_sha, _approx) in entries.items():
        dest = models_dir / filename
        if not dest.exists():
            url = f"https://huggingface.co/{repo}/resolve/main/{hf_path}"
            part = dest.with_suffix(dest.suffix + ".part")
            print(f"[gear0] downloading {filename} <- {url}")
            if not pinned_sha:
                # Resume is only trustworthy when a pinned SHA-256 (and, once
                # RY-03 lands, a pinned revision) verifies the result.
                # Unpinned entries always restart from zero.
                part.unlink(missing_ok=True)
            downloaded = False
            last_exc: Exception | None = None
            for _attempt in range(2):
                resume_from = part.stat().st_size if (pinned_sha and part.exists()) else 0
                try:
                    # Explicit timeout (urlretrieve has none and can hang
                    # forever) and streaming to the .part file. NOTE:
                    # resolve/main is a mutable upstream ref; the recorded-
                    # hash compare below and pinned SHA-256s are the guards
                    # until a networked host pins real hashes/revisions (RY-03).
                    request = urllib.request.Request(
                        url,
                        headers={"Range": f"bytes={resume_from}-"} if resume_from else {},
                    )
                    resp_cm = urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS)  # nosec B310 — url is the fixed https://huggingface.co/... template above, never caller-supplied
                    with resp_cm as resp:
                        status = getattr(resp, "status", 200)
                        append = False
                        if resume_from and status == 206:
                            headers = getattr(resp, "headers", None) or {}
                            content_range = (
                                headers.get("Content-Range", "") if hasattr(headers, "get") else ""
                            )
                            if not content_range.startswith(f"bytes {resume_from}-"):
                                raise _RestartDownload(
                                    f"Content-Range {content_range!r} does not "
                                    f"continue from {resume_from}"
                                )
                            append = True
                        with part.open("ab" if append else "wb") as fh:
                            shutil.copyfileobj(resp, fh, length=1 << 20)
                    if not part.exists() or part.stat().st_size <= 0:
                        raise OSError("empty download")
                    # Clean-FIN premature EOF: a mid-stream clean TCP close
                    # delivers fewer bytes than Content-Length promised but
                    # raises nothing. Detect it here, before the size check,
                    # so it is treated as transient (the handler below keeps
                    # .part for resume when the entry is pinned) instead of
                    # a size ValueError, which would delete the partial.
                    _headers = getattr(resp, "headers", None) or {}
                    _clen = _headers.get("Content-Length") if hasattr(_headers, "get") else None
                    if _clen is not None:
                        try:
                            _expected = int(_clen)
                        except (TypeError, ValueError):
                            _expected = None
                        _written_before = resume_from if append else 0
                        if (
                            _expected is not None
                            and part.stat().st_size - _written_before < _expected
                        ):
                            raise ConnectionError(
                                f"premature EOF: received "
                                f"{part.stat().st_size - _written_before} of "
                                f"{_expected} bytes (clean close mid-stream)"
                            )
                    if pinned_sha:
                        # Pinned entries carry the exact expected size
                        # (recorded by tools/pin_models.py from the HF tree).
                        if _approx and part.stat().st_size != _approx:
                            raise ValueError(
                                f"size {part.stat().st_size} != pinned expected "
                                f"size {_approx} for {filename}"
                            )
                    elif _approx and part.stat().st_size < _approx // 2:
                        # Unpinned floor: detects gross truncation only. It
                        # cannot detect a same-size substitution, a wrong
                        # but complete file, or upstream drift — only a
                        # pinned SHA-256 (or the recorded-hash compare) can.
                        raise ValueError(
                            f"downloaded size {part.stat().st_size} far below "
                            f"expected ~{_approx} bytes (truncated download?)"
                        )
                    fmt_err = _check_format(filename, part)
                    if fmt_err:
                        raise ValueError(fmt_err)
                    part_digest = _sha256(part)
                    if pinned_sha and part_digest != pinned_sha:
                        raise ValueError(f"sha256 mismatch {part_digest} != {pinned_sha}")
                    prev_recorded = recorded.get(filename)
                    if prev_recorded is not None and prev_recorded != part_digest:
                        raise ValueError(
                            "downloaded file differs from the hash previously "
                            "recorded in SHA256SUMS.gear0; refusing to silently "
                            "replace trust. Delete the file and its SHA256SUMS "
                            "entry to accept a new model."
                        )
                    os.replace(part, dest)
                    downloaded = True
                    break
                except _RestartDownload as exc:
                    # Range invalid (bad Content-Range): drop the partial and
                    # restart from zero on the next attempt.
                    last_exc = exc
                    part.unlink(missing_ok=True)
                    continue
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    if exc.code == 416 and resume_from:
                        # Partial is beyond EOF: drop it and restart from zero.
                        part.unlink(missing_ok=True)
                        continue
                    if not (pinned_sha and exc.code >= 500):
                        part.unlink(missing_ok=True)
                    break
                except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
                    # Transient network error: keep .part for resume only when
                    # a pinned SHA-256 will verify the resumed result.
                    last_exc = exc
                    if not pinned_sha:
                        part.unlink(missing_ok=True)
                    break
                except ValueError as exc:
                    # Hash / format / size failure: the .part is never kept.
                    last_exc = exc
                    part.unlink(missing_ok=True)
                    break
            if not downloaded:
                print(
                    f"[gear0] FAILED {filename}: {last_exc} — substitute a variant "
                    "in MANIFEST and log it in HANDOFF_AGENT2.md",
                    file=sys.stderr,
                )
                failures += 1
                if verify_sha and pinned_sha:
                    print(
                        "[gear0] --verify-sha: aborting on first mismatch (fail-closed)",
                        file=sys.stderr,
                    )
                    return 1
                continue
        digest = _sha256(dest)
        size = dest.stat().st_size
        if size <= 0:
            print(f"[gear0] FAILED {filename}: empty file", file=sys.stderr)
            failures += 1
            continue
        fmt_err = _check_format(filename, dest)
        if fmt_err:
            print(f"[gear0] FAILED {filename}: {fmt_err}", file=sys.stderr)
            failures += 1
            continue
        if pinned_sha and _approx and size != _approx:
            print(
                f"[gear0] FAILED {filename}: size {size} != pinned expected size {_approx}",
                file=sys.stderr,
            )
            failures += 1
            continue
        if not pinned_sha and _approx and size < _approx // 2:
            # Unpinned floor: detects gross truncation only (see download path).
            print(
                f"[gear0] FAILED {filename}: size {size} far below expected "
                f"~{_approx} bytes (truncated file?)",
                file=sys.stderr,
            )
            failures += 1
            continue
        prev_recorded = recorded.get(filename)
        if prev_recorded is not None and prev_recorded != digest:
            print(
                f"[gear0] FAILED {filename}: file changed since its hash was recorded "
                "in SHA256SUMS.gear0 (recorded hash not overwritten). Delete the "
                "file and its SHA256SUMS entry to accept a new model.",
                file=sys.stderr,
            )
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
        if pinned_sha is None:
            print(
                f"[gear0] ok {filename} ({size} bytes, sha256={digest[:16]}...) "
                "UNVERIFIED (no pinned SHA-256; hash recorded for later pinning)"
            )
        else:
            print(f"[gear0] ok {filename} ({size} bytes, sha256={digest[:16]}...)")
        recorded[filename] = digest
    if recorded:
        _write_sums(sums_path, recorded)
    return 1 if failures else 0


def download_all(
    models_dir: Path,
    *,
    verify_sha: bool = False,
    allow_unpinned: bool = False,
    only: list[str] | None = None,
) -> int:
    """Download selected models while serializing concurrent callers."""
    with _download_lock(models_dir):
        return _download_all_unlocked(
            models_dir,
            verify_sha=verify_sha,
            allow_unpinned=allow_unpinned,
            only=only,
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Download + verify Gear 0 models.")
    ap.add_argument(
        "--models-dir",
        default=str(Path(__file__).resolve().parents[4] / "models"),
    )
    ap.add_argument(
        "--all",
        action="store_true",
        help="Fetch every model in the manifest (all groups).",
    )
    ap.add_argument(
        "--gear0",
        action="store_true",
        help="Fetch only the Gear 0 decision-layer models (Agent 2).",
    )
    ap.add_argument(
        "--main-brain",
        action="store_true",
        help="Fetch only the main-brain general models (Agent 4).",
    )
    ap.add_argument(
        "--specialists",
        action="store_true",
        help="Fetch only the specialist models (Agent 4).",
    )
    ap.add_argument(
        "--verify-sha",
        action="store_true",
        help="Abort on the first pinned SHA-256 mismatch (fail-closed). Entries "
        "without a pinned SHA-256 are refused unless --allow-unpinned is given.",
    )
    ap.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="With --verify-sha, accept entries that have no pinned SHA-256. "
        "Their hashes are recorded in SHA256SUMS.gear0 but are NOT verified "
        "against any trusted value.",
    )
    ap.add_argument(
        "--only",
        action="append",
        default=None,
        help="Fetch only this manifest filename (repeatable). Implies a subset of --all.",
    )
    args = ap.parse_args(argv)

    selected: list[str] | None = None
    groups = [
        name
        for flag, name in (
            (args.gear0, "gear0"),
            (args.main_brain, "main-brain"),
            (args.specialists, "specialists"),
            (args.all, "all"),
        )
        if flag
    ]
    if groups:
        wanted: list[str] = []
        for group in groups:
            wanted.extend(n for n in GROUPS[group] if n not in wanted)
        selected = wanted
    if args.only:
        selected = (
            list(args.only) if selected is None else [n for n in selected if n in set(args.only)]
        )
    return download_all(
        Path(args.models_dir),
        verify_sha=bool(args.verify_sha),
        allow_unpinned=bool(args.allow_unpinned),
        only=selected,
    )


if __name__ == "__main__":
    raise SystemExit(main())
