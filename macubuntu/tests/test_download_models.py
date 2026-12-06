"""Issue #105: download_models must fail closed, download atomically, and
never let a partial run wipe SHA256SUMS.gear0."""

from __future__ import annotations

import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "features" / "celina"))

from celina_pkg import download_models  # noqa: E402


@pytest.fixture()
def one_entry(tmp_path, monkeypatch):
    """A one-entry manifest whose file is already present (no network)."""
    name = "bekko-embedding-a8m.onnx"
    (tmp_path / name).write_bytes(b"\x08\x01fake model bytes")
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})
    return tmp_path, name


def test_verify_sha_refuses_unpinned(one_entry):
    models_dir, _name = one_entry
    rc = download_models.download_all(models_dir, verify_sha=True)
    assert rc == 1


def test_verify_sha_unpinned_error_names_model(one_entry, capsys):
    models_dir, name = one_entry
    download_models.download_all(models_dir, verify_sha=True)
    assert name in capsys.readouterr().err


def test_allow_unpinned_opts_in(one_entry):
    models_dir, name = one_entry
    rc = download_models.download_all(models_dir, verify_sha=True, allow_unpinned=True)
    assert rc == 0
    sums = (models_dir / "SHA256SUMS.gear0").read_text(encoding="utf-8")
    assert name in sums


def test_verify_sha_pinned_match_and_mismatch(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    data = b"\x08\x01pinned bytes"
    (tmp_path / name).write_bytes(data)
    import hashlib

    good = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, good, len(data))}
    )
    assert download_models.download_all(tmp_path, verify_sha=True) == 0
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, "0" * 64, len(data))}
    )
    assert download_models.download_all(tmp_path, verify_sha=True) == 1


def test_failed_download_leaves_no_part_or_dest(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})

    def boom(url, *a, **k):
        raise OSError("network died")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    rc = download_models.download_all(tmp_path, allow_unpinned=True)
    assert rc == 1
    assert not (tmp_path / name).exists(), "truncated download masquerading as model"
    assert not (tmp_path / (name + ".part")).exists(), ".part left behind"


def test_successful_download_is_atomic(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})

    class _Resp:
        def __init__(self, data: bytes):
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            data, self._data = self._data, b""
            return data

    def fake_fetch(url, *a, **k):
        return _Resp(b"\x08\x01complete model")

    monkeypatch.setattr(urllib.request, "urlopen", fake_fetch)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 0
    assert (tmp_path / name).read_bytes() == b"\x08\x01complete model"
    assert not (tmp_path / (name + ".part")).exists()


def test_concurrent_downloads_share_one_transaction_lock(tmp_path, monkeypatch):
    """Concurrent callers must not write the same .part file together."""
    name = "bekko-embedding-a8m.onnx"
    payload = b"\x08\x01concurrent model"
    monkeypatch.setattr(
        download_models,
        "MANIFEST",
        {name: ("example/repo", name, None, len(payload))},
    )
    calls = 0
    active = 0
    peak_active = 0
    state_lock = threading.Lock()

    class _Resp:
        status = 200
        headers = {"Content-Length": str(len(payload))}

        def __init__(self):
            self._data = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _n=-1):
            data, self._data = self._data, b""
            return data

    def fake_fetch(url, *args, **kwargs):
        nonlocal calls, active, peak_active
        with state_lock:
            calls += 1
            active += 1
            peak_active = max(peak_active, active)
        time.sleep(0.05)
        with state_lock:
            active -= 1
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_fetch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _unused: download_models.download_all(tmp_path, allow_unpinned=True),
                range(2),
            )
        )

    assert results == [0, 0]
    assert calls == 1
    assert peak_active == 1
    assert (tmp_path / name).read_bytes() == payload


def test_unverified_filenames_complete():
    expected = {n for n, spec in download_models.MANIFEST.items() if spec[2] is None}
    assert set(download_models.UNVERIFIED_FILENAMES) == expected
    # All Agent 4 models are currently unpinned and must be counted.
    assert len(expected) >= 22


def test_groups_partition_manifest():
    gear0 = set(download_models.GROUPS["gear0"])
    main_brain = set(download_models.GROUPS["main-brain"])
    specialists = set(download_models.GROUPS["specialists"])
    assert not (gear0 & main_brain or gear0 & specialists or main_brain & specialists)
    assert set(download_models.GROUPS["all"]) == set(download_models.MANIFEST)
    assert gear0 | main_brain | specialists < set(
        download_models.MANIFEST
    )  # Agent 3 set only in --all


def test_only_preserves_prior_sums(tmp_path, monkeypatch):
    name_a, name_b = "bekko-embedding-a8m.onnx", "tinybert-l2-msmarco.int8.onnx"
    (tmp_path / name_a).write_bytes(b"model a")
    (tmp_path / name_b).write_bytes(b"\x08model b")
    (tmp_path / "SHA256SUMS.gear0").write_text(f"{'a' * 64}  {name_a}\n", encoding="utf-8")
    monkeypatch.setattr(
        download_models,
        "MANIFEST",
        {name_a: ("example/repo", name_a, None, 8), name_b: ("example/repo", name_b, None, 8)},
    )
    rc = download_models.download_all(tmp_path, only=[name_b], allow_unpinned=True)
    assert rc == 0
    lines = (tmp_path / "SHA256SUMS.gear0").read_text(encoding="utf-8").splitlines()
    names = [line.split()[1] for line in lines]
    assert name_a in names, "--only wiped a prior SHA256SUMS entry"
    assert name_b in names
    assert names == sorted(names), "SHA256SUMS must be deterministically sorted"


def test_cli_group_selector(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        download_models,
        "download_all",
        lambda models_dir, verify_sha=False, allow_unpinned=False, only=None: (
            seen.update(only=only, verify_sha=verify_sha, allow_unpinned=allow_unpinned) or 0
        ),
    )
    rc = download_models.main(["--gear0", "--verify-sha", "--allow-unpinned"])
    assert rc == 0
    assert set(seen["only"]) == set(download_models.GROUPS["gear0"])
    assert seen["verify_sha"] is True and seen["allow_unpinned"] is True


# --- NEW-06: recorded-hash compare, explicit timeout, size sanity -------------


def test_existing_file_changed_since_recorded_fails_closed(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    (tmp_path / name).write_bytes(b"\x08\x01tampered or truncated")
    (tmp_path / "SHA256SUMS.gear0").write_text(f"{'a' * 64}  {name}\n", encoding="utf-8")
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})
    rc = download_models.download_all(tmp_path, allow_unpinned=True)
    assert rc == 1, "existing file differing from its recorded hash must fail closed"
    sums = (tmp_path / "SHA256SUMS.gear0").read_text(encoding="utf-8")
    assert "a" * 64 in sums, "recorded hash must not be silently overwritten"


def test_download_uses_explicit_timeout(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 100)})
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            return b""

    def fake_urlopen(url, timeout=None, **k):
        seen["timeout"] = timeout
        raise OSError("no network in test")

    monkeypatch.setattr(download_models.urllib.request, "urlopen", fake_urlopen)
    download_models.download_all(tmp_path, allow_unpinned=True)
    assert seen.get("timeout"), "download must pass an explicit timeout, not hang forever"


def test_truncated_download_below_size_floor_fails(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, None, 10_000_000)}
    )

    class _Resp:
        def __init__(self):
            self._chunks = [b"\x08tiny", b""]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            return self._chunks.pop(0) if self._chunks else b""

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, **k: _Resp())
    rc = download_models.download_all(tmp_path, allow_unpinned=True)
    assert rc == 1
    assert not (tmp_path / name).exists()


def test_lfs_pointer_is_rejected(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    (tmp_path / name).write_bytes(
        b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 123\n"
    )
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})
    assert download_models.download_all(tmp_path) == 1
    assert not (tmp_path / "SHA256SUMS.gear0").exists()


def test_gguf_magic_enforced(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    (tmp_path / name).write_bytes(b"NOTGGUF at all........")
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})
    assert download_models.download_all(tmp_path) == 1


def test_resume_appends_with_range_header(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    monkeypatch.setattr(
        download_models,
        "MANIFEST",
        {name: ("example/repo", name, _sha(b"GGUF-part"), 9)},
    )
    part = tmp_path / (name + ".part")
    part.write_bytes(b"GGUF-part")
    seen = {}

    class _Resp:
        status = 206
        # A real 206 always carries Content-Range; without it the client
        # must restart from zero (see test_206_missing_content_range_*).
        headers = {"Content-Range": "bytes 9-8/9"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            return b""

    def fake_urlopen(request, timeout=None, **k):
        seen["range"] = request.headers.get("Range")
        seen["timeout"] = timeout
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 0
    assert seen["range"] == "bytes=9-"
    assert (tmp_path / name).read_bytes().startswith(b"GGUF-part")


# --- Review round 2: default fail-closed, resume rules, exact size -----------

import hashlib as _hashlib
import urllib.error as _urlerr


def _sha(data: bytes) -> str:
    return _hashlib.sha256(data).hexdigest()


def test_main_no_flags_refuses_unpinned(tmp_path, monkeypatch, capsys):
    name = "bekko-embedding-a8m.onnx"
    (tmp_path / name).write_bytes(b"\x08\x01fake model bytes")
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 16)})
    rc = download_models.main(["--models-dir", str(tmp_path)])
    assert rc == 1, "CLI with no flags must refuse unpinned entries by default"
    assert name in capsys.readouterr().err
    rc = download_models.main(["--models-dir", str(tmp_path), "--allow-unpinned"])
    assert rc == 0


def test_download_all_default_refuses_unpinned(one_entry):
    models_dir, _name = one_entry
    assert download_models.download_all(models_dir) == 1
    assert download_models.download_all(models_dir, allow_unpinned=True) == 0


class _FailingResp:
    status = 200
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, _n=-1):
        raise ConnectionResetError("dropped mid-stream")


def test_transient_error_keeps_part_only_when_pinned(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    part = tmp_path / (name + ".part")
    part.write_bytes(b"GGUF-partial")

    def drop(url, *a, **k):
        raise _urlerr.URLError("connection dropped")

    monkeypatch.setattr(urllib.request, "urlopen", drop)
    pinned = _sha(b"whatever the full file would be")
    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, pinned, 100)})
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 1
    assert part.exists(), "pinned entry: .part must survive a transient error for resume"

    monkeypatch.setattr(download_models, "MANIFEST", {name: ("example/repo", name, None, 100)})
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 1
    assert not part.exists(), "unpinned entry: .part must be deleted, restart from zero"


def test_hash_failure_deletes_part(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    monkeypatch.setattr(
        download_models,
        "MANIFEST",
        {name: ("example/repo", name, _sha(b"the real model"), 100)},
    )

    class _Resp:
        status = 200
        headers: dict = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            data, self._data = getattr(self, "_data", b"GGUF-wrong-content"), b""
            return data

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, **k: _Resp())
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 1
    assert not (tmp_path / (name + ".part")).exists()
    assert not (tmp_path / name).exists()


def _full_resp(data: bytes, status: int = 200, headers: dict | None = None):
    class _Resp:
        def __init__(self):
            self.status = status
            self.headers = headers or {}
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, _n=-1):
            data, self._data = self._data, b""
            return data

    return _Resp()


def test_content_range_mismatch_restarts_from_zero(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    full = b"GGUF" + b"x" * 60
    (tmp_path / (name + ".part")).write_bytes(b"GGUF-part")  # 9 bytes
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, _sha(full), len(full))}
    )
    calls = []

    def fake_urlopen(request, timeout=None, **k):
        calls.append(request.headers.get("Range"))
        if len(calls) == 1:
            return _full_resp(b"", status=206, headers={"Content-Range": "bytes 999-1063/1064"})
        return _full_resp(full, status=200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 0
    assert calls[0] == "bytes=9-" and calls[1] is None, "bad Content-Range must restart from zero"
    assert (tmp_path / name).read_bytes() == full


def test_416_restarts_from_zero(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    full = b"GGUF" + b"y" * 60
    (tmp_path / (name + ".part")).write_bytes(b"GGUF-beyond-eof-part")
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, _sha(full), len(full))}
    )
    calls = []

    def fake_urlopen(request, timeout=None, **k):
        calls.append(1)
        if len(calls) == 1:
            raise _urlerr.HTTPError("https://example", 416, "range not satisfiable", None, None)
        return _full_resp(full, status=200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 0
    assert len(calls) == 2
    assert (tmp_path / name).read_bytes() == full


def test_pinned_exact_size_enforced(tmp_path, monkeypatch):
    name = "bekko-embedding-a8m.onnx"
    data = b"\x08\x01exact-size-model"
    (tmp_path / name).write_bytes(data)
    monkeypatch.setattr(
        download_models,
        "MANIFEST",
        {name: ("example/repo", name, _sha(data), len(data) + 10)},
    )
    assert download_models.download_all(tmp_path) == 1, (
        "pinned entry: size must match the pinned expected size exactly"
    )


def test_206_missing_content_range_restarts_from_zero(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    full = b"GGUF" + b"y" * 60
    (tmp_path / (name + ".part")).write_bytes(b"GGUF-part")  # 9 bytes
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, _sha(full), len(full))}
    )
    calls = []

    def fake_urlopen(request, timeout=None, **k):
        calls.append(request.headers.get("Range"))
        if len(calls) == 1:
            return _full_resp(b"", status=206, headers={})  # no Content-Range
        return _full_resp(full, status=200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 0
    assert len(calls) == 2
    assert (tmp_path / name).read_bytes() == full


def test_clean_fin_premature_eof_keeps_part_when_pinned(tmp_path, monkeypatch):
    name = "arch-router-1.5b-q3_k_m.gguf"
    full = b"GGUF" + b"z" * 60
    partial = full[:20]
    monkeypatch.setattr(
        download_models, "MANIFEST", {name: ("example/repo", name, _sha(full), len(full))}
    )

    def fake_urlopen(request, timeout=None, **k):
        # Clean TCP close after 20 of 64 bytes: Content-Length promises more.
        return _full_resp(partial, status=200, headers={"Content-Length": str(len(full))})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert download_models.download_all(tmp_path, allow_unpinned=True) == 1
    part = tmp_path / (name + ".part")
    assert part.exists() and part.read_bytes() == partial, (
        "premature EOF on a pinned download must preserve .part for resume"
    )
    assert not (tmp_path / name).exists()
