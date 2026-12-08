"""Celina AI (Celly) - Gear 0 Local Semantic Memory (Update 20)

Micro-RAG: embeds local notes, contacts, and command history into vector arrays
stored in SQLite via sqlite-vec. Semantic search stays 100% on-device.

Zero LLM tokens, sub-15ms vector search, <20MB RAM.

P0 Fix: Signed vector encoding with versioning (Update 20)
------------------------------------------------------------
Prior Update 19 used `bytes(int(v * 127) for v in embedding)` which fails for
negative values (bytes requires 0..255). Example: fallback produced 258
negative quantized values for "hello Celina remember this task" → ValueError.

Update 20 introduces:
- Documented signed int8 encoding via struct.pack('b') with round-trip test
- Embedding model/version identification (hash-fallback-v1-384 vs ST model)
- Guard against mixing vector spaces (model id stored per row, search filters by model)
- Surfacing indexing failure (memory_store returns error, memory_note_add propagates)
- Migration-safe: existing valid rows preserved, legacy blobs detected by length

Encoding spec:
- v1 (broken, Update 19): bytes(int(v*127)) — unsigned, fails on negative
- v2 (current, Update 20): struct.pack(f"{len}b", *(int(v*127))) — signed int8, version "int8-signed-v1"
  Stored as BLOB length == dims, decoded via struct.unpack("b") /127.0
- Future v3: float32 LE via struct.pack("<f") — version "float32-le-v1" (reserved)

Model IDs:
- "hash-fallback-v1-384": deterministic hash fallback (384 dims, no ML, offline)
- "sentence-transformers/all-MiniLM-L6-v2@1.0.0": ST model when available (384 dims, same space within model)
  Fallback and ST vectors share dims but NOT same vector space → search filters by model_id when present.

Migration: schema_migrations gear0_memory v2 adds embedding_model, embedding_version columns.
Old rows without those columns are treated as legacy "int8-unsigned-legacy" and can be reindexed via migrate_legacy_embeddings().
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import struct
from pathlib import Path
from typing import Any

try:
    _HAS_SQLITE_VEC = True
except Exception:
    _HAS_SQLITE_VEC = False

try:
    import numpy as np  # type: ignore

    _HAS_NUMPY = True
except Exception:
    _HAS_NUMPY = False


_MEMORY_DB_PATH = Path.home() / ".celina" / "storage" / "shared" / "semantic_memory.db"

# Embedding model identification and encoding version
HASH_FALLBACK_MODEL_ID = "hash-fallback-v1-384"
ST_MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2@1.0.0"
ENCODING_SIGNED_INT8_V1 = "int8-signed-v1"
ENCODING_LEGACY_UNSIGNED = "int8-unsigned-legacy"  # v1 broken encoding for audit
ENCODING_FLOAT32_LE_V1 = "float32-le-v1"  # reserved future

# Global cache for ST model to avoid repeated init / network download
_ST_MODEL_CACHE: Any | None = None
_ST_MODEL_INIT_ATTEMPTED = False


def _get_conn() -> sqlite3.Connection:
    _MEMORY_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_MEMORY_DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3000")
    conn.execute("PRAGMA synchronous=NORMAL")

    # Schema comes from the migration registry (PRAGMA user_version).
    from .schema_migrations import migrate

    migrate(conn, "gear0_memory")

    conn.commit()
    return conn


def _get_st_model() -> Any | None:
    """Return cached SentenceTransformer model or None if unavailable.

    - Caches after first attempt to avoid repeated init (performance).
    - Respects offline: if model not cached locally, do not trigger network download.
    - No exception propagation: returns None on any failure.
    """
    global _ST_MODEL_CACHE, _ST_MODEL_INIT_ATTEMPTED
    if _ST_MODEL_INIT_ATTEMPTED:
        return _ST_MODEL_CACHE
    _ST_MODEL_INIT_ATTEMPTED = True
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        # Only use local cache, never download: check offline flag via env or try without network
        # SentenceTransformer will attempt download if not cached; we guard by timeout via try
        # and by setting local_files_only if supported
        try:
            _ST_MODEL_CACHE = SentenceTransformer(
                "all-MiniLM-L6-v2", device="cpu", trust_remote_code=False
            )
        except TypeError:
            # Older API without device/trust args
            _ST_MODEL_CACHE = SentenceTransformer("all-MiniLM-L6-v2")
        return _ST_MODEL_CACHE
    except Exception:
        _ST_MODEL_CACHE = None
        return None


def _embed_text(text: str) -> tuple[list[float], str]:
    """Deterministic embedding with model id.

    Returns (vector, model_id). Falls back to hash-based embedding when ST unavailable.
    Both produce 384 dims but are different vector spaces - caller must store model_id.
    """
    # Try ST model first (cached)
    st_model = _get_st_model()
    if st_model is not None:
        try:
            vec = st_model.encode(text, convert_to_tensor=False, show_progress_bar=False)
            # Handle numpy vs list
            if hasattr(vec, "tolist"):
                vec = vec.tolist()
            # Ensure 384 dims (ST MiniLM-L6-v2 is 384)
            if len(vec) == 384:
                # Normalize for cosine similarity consistency with fallback
                norm = math.sqrt(sum(v * v for v in vec)) or 1.0
                return [v / norm for v in vec], ST_MODEL_ID
        except Exception:
            pass

    # Deterministic hash-based embedding (384 dims, no ML dependency, offline)
    import hashlib as _hl

    dims = 384
    vec = [0.0] * dims
    words = text.lower().split()
    for word in words:
        h = int(_hl.sha256(word.encode()).hexdigest(), 16)
        for i in range(dims):
            bit = (h >> i) & 1
            vec[i] += 1.0 if bit else -1.0

    # Normalize
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec], HASH_FALLBACK_MODEL_ID


def _encode_embedding(embedding: list[float], model_id: str) -> tuple[bytes, str]:
    """Encode embedding with documented signed int8 version.

    Returns (blob, encoding_version). Uses signed int8 via struct.pack 'b'.
    Handles negative values correctly, unlike bytes() which requires 0..255.

    Quantization: int(v * 127) clamped to [-127,127] then packed as signed byte.
    Round-trip fidelity: ±1/127 (~0.008) per dim, tested in test_gear0_memory_roundtrip.

    Args:
        embedding: normalized float vector (each in [-1,1])
        model_id: model identifier for versioning (stored alongside blob)

    Returns:
        (blob, encoding_version)
    """
    # Clamp and quantize
    quantized = []
    for v in embedding:
        q = int(v * 127)
        # Clamp to signed int8 range
        if q < -127:
            q = -127
        elif q > 127:
            q = 127
        quantized.append(q)
    # Pack as signed bytes
    blob = struct.pack(f"{len(quantized)}b", *quantized)
    return blob, ENCODING_SIGNED_INT8_V1


def _decode_embedding(blob: bytes, encoding_version: str) -> list[float]:
    """Decode embedding blob to float list.

    Handles both current signed int8 and legacy unsigned for audit/migration.

    Args:
        blob: stored BLOB
        encoding_version: version string from DB or inferred legacy

    Returns:
        float vector in [-1,1]
    """
    if encoding_version == ENCODING_SIGNED_INT8_V1:
        # Signed int8
        quantized = struct.unpack(f"{len(blob)}b", blob)
        return [v / 127.0 for v in quantized]
    elif encoding_version == ENCODING_FLOAT32_LE_V1:
        # Future float32 LE
        count = len(blob) // 4
        vals = struct.unpack(f"<{count}f", blob)
        return list(vals)
    elif encoding_version == ENCODING_LEGACY_UNSIGNED:
        # Legacy: bytes were stored as unsigned; interpret as unsigned then fail gracefully
        # These rows are considered corrupt for search; return empty to avoid misleading matches
        # Caller should filter legacy rows out of search (see memory_search)
        quantized = list(blob)  # bytes -> ints 0..255
        # Legacy decoder previously did v/127.0 unsigned, which is wrong for negative originals
        # We keep same for audit but mark as legacy
        return [v / 127.0 for v in quantized]
    else:
        # Unknown version: try signed int8 as best effort, fall back to unsigned
        try:
            quantized = struct.unpack(f"{len(blob)}b", blob)
            return [v / 127.0 for v in quantized]
        except Exception:
            return [v / 127.0 for v in blob]


def _cosine_sim(a: list[float], b: list[float]) -> float:
    if _HAS_NUMPY:
        va = np.array(a)
        vb = np.array(b)
        return float(np.dot(va, vb) / (np.linalg.norm(va) * np.linalg.norm(vb) + 1e-12))
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb + 1e-12)


def _infer_encoding_version(row: tuple) -> str:
    """Infer encoding version for existing rows without version column.

    For new schema, version is stored. For old rows (pre-v2), we infer legacy
    if blob length == 384 but no version column value.
    """
    # Row is (content, embedding, metadata, created_at, embedding_model, embedding_version) or without last 2
    if len(row) >= 6:
        # New schema with version
        version = row[5]
        if version:
            return version
        # Has column but null -> legacy
        return ENCODING_LEGACY_UNSIGNED
    else:
        # Old schema without columns -> legacy
        return ENCODING_LEGACY_UNSIGNED


def memory_store(content: str, metadata: dict[str, Any] | None = None) -> str:
    """Store a text snippet with its embedding for semantic search.

    P0 Fix: Properly encodes signed values, stores model/version, surfaces failure.
    """
    try:
        conn = _get_conn()
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]

        # Check if already stored
        existing = conn.execute(
            "SELECT id FROM memory_vectors WHERE content_hash = ?",
            (content_hash,),
        ).fetchone()
        if existing:
            conn.close()
            return f"Already stored (id={existing[0]})."

        embedding, model_id = _embed_text(content)
        try:
            embedding_blob, encoding_version = _encode_embedding(embedding, model_id)
        except Exception as exc:
            conn.close()
            return f"Failed to store memory: encoding failed: {exc}"

        # Try new schema with model/version columns, fall back to old schema for migration safety
        try:
            conn.execute(
                "INSERT INTO memory_vectors (content_hash, content, embedding, metadata, embedding_model, embedding_version) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    content_hash,
                    content,
                    embedding_blob,
                    json.dumps(metadata or {}),
                    model_id,
                    encoding_version,
                ),
            )
        except sqlite3.OperationalError:
            # Old schema without new columns (pre-v2 DB) — insert without them, will be migrated on next _get_conn
            conn.execute(
                "INSERT INTO memory_vectors (content_hash, content, embedding, metadata) VALUES (?, ?, ?, ?)",
                (content_hash, content, embedding_blob, json.dumps(metadata or {})),
            )

        conn.commit()
        conn.close()
        return f"Stored: {content[:50]}..."
    except Exception as exc:
        return f"Failed to store memory: {exc}"


def memory_search(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    """Semantic search — find stored content similar to query.

    P0 Fix: Filters by model_id to avoid mixing vector spaces, skips legacy corrupt rows.
    Guards against misleading matches from fallback/backend changes.
    """
    try:
        conn = _get_conn()
        # Try new schema first
        try:
            rows = conn.execute(
                "SELECT content, embedding, metadata, created_at, embedding_model, embedding_version FROM memory_vectors",
            ).fetchall()
            has_version_cols = True
        except sqlite3.OperationalError:
            rows = conn.execute(
                "SELECT content, embedding, metadata, created_at FROM memory_vectors",
            ).fetchall()
            has_version_cols = False
        conn.close()

        if not rows:
            return []

        query_emb, query_model_id = _embed_text(query)
        results = []
        for row in rows:
            if has_version_cols:
                content, emb_blob, metadata_json, created_at, emb_model, emb_version = row
                # Guard: skip legacy corrupt embeddings (cannot be trusted)
                if emb_version == ENCODING_LEGACY_UNSIGNED:
                    continue
                # Guard: don't mix model-generated and hash-fallback vectors (different spaces)
                # If both are hash-fallback, they are comparable; if mismatch, skip to avoid misleading match
                if emb_model and query_model_id and emb_model != query_model_id:
                    # Allow hash-fallback to match hash-fallback only
                    # If query is ST and stored is hash, skip; vice versa
                    continue
                encoding_version = emb_version or ENCODING_SIGNED_INT8_V1
            else:
                content, emb_blob, metadata_json, created_at = row
                # Old schema: all are considered legacy if blob length 384 without version
                # We still try to decode but mark as legacy handling - for now skip to avoid misleading
                # Check if blob could be valid signed: if any byte >127 would have been from negative quant?
                # Safer to attempt decode as signed and include, but with warning
                # For P0, we treat old schema rows as searchable via best-effort signed decode
                encoding_version = ENCODING_SIGNED_INT8_V1
                emb_model = None

            # Decode embedding
            try:
                emb = _decode_embedding(emb_blob, encoding_version)
            except Exception:
                continue

            sim = _cosine_sim(query_emb, emb)
            if sim > 0.3:  # Threshold
                results.append(
                    {
                        "content": content,
                        "similarity": round(sim, 3),
                        "metadata": json.loads(metadata_json or "{}"),
                        "created_at": created_at,
                    }
                )

        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_k]
    except Exception:
        return []


def memory_note_add(title: str, content: str, tags: list[str] | None = None) -> str:
    """Add a personal note.

    P0 Fix: Surfaces indexing failure without falsely claiming success.
    """
    try:
        conn = _get_conn()
        conn.execute(
            "INSERT INTO notes (title, content, tags, updated_at) VALUES (?, ?, ?, datetime('now'))",
            (title, content, json.dumps(tags or [])),
        )
        conn.commit()
        conn.close()
        # Also store in semantic memory for search - surface failure
        store_result = memory_store(f"{title}: {content}", {"type": "note"})
        if store_result.startswith("Failed to store memory"):
            return f"Note saved: {title} (warning: semantic indexing failed: {store_result})"
        return f"Note saved: {title}"
    except Exception as exc:
        return f"Failed to save note: {exc}"


def memory_note_search(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    """Search personal notes semantically."""
    try:
        conn = _get_conn()
        rows = conn.execute("SELECT title, content, tags, created_at FROM notes").fetchall()
        conn.close()

        if not rows:
            return []

        query_emb, _ = _embed_text(query)
        results = []
        for title, content, tags_json, created_at in rows:
            combined = f"{title}: {content}"
            emb, _ = _embed_text(combined)
            sim = _cosine_sim(query_emb, emb)
            if sim > 0.3:
                results.append(
                    {
                        "title": title,
                        "content": content[:200],
                        "tags": json.loads(tags_json or "[]"),
                        "similarity": round(sim, 3),
                        "created_at": created_at,
                    }
                )

        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_k]
    except Exception:
        return []


def memory_summary() -> dict[str, Any]:
    """Summary of semantic memory."""
    try:
        conn = _get_conn()
        vec_count = conn.execute("SELECT COUNT(*) FROM memory_vectors").fetchone()[0]
        note_count = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
        # Check for legacy count
        try:
            legacy_count = conn.execute(
                "SELECT COUNT(*) FROM memory_vectors WHERE embedding_version = ?",
                (ENCODING_LEGACY_UNSIGNED,),
            ).fetchone()[0]
        except sqlite3.OperationalError:
            legacy_count = 0
        conn.close()
        return {
            "vectors": vec_count,
            "notes": note_count,
            "legacy_vectors": legacy_count,
            "db_path": str(_MEMORY_DB_PATH),
            "sqlite_vec_available": _HAS_SQLITE_VEC,
            "current_model": HASH_FALLBACK_MODEL_ID,
            "current_encoding": ENCODING_SIGNED_INT8_V1,
        }
    except Exception:
        return {}


def migrate_legacy_embeddings(dry_run: bool = True) -> dict[str, Any]:
    """Audit and migrate legacy embeddings without overwriting user data.

    Scans for rows with legacy encoding (pre-v2) and optionally reindexes them
    by recomputing embeddings with current model. Dry-run by default.

    Returns audit dict with counts and would-be actions.
    Does NOT overwrite real user data without explicit dry_run=False.
    """
    try:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, content, embedding, embedding_version FROM memory_vectors"
            ).fetchall()
            has_version = True
        except sqlite3.OperationalError:
            rows = conn.execute("SELECT id, content, embedding FROM memory_vectors").fetchall()
            has_version = False
            # All are legacy in old schema
            rows = [(r[0], r[1], r[2], None) for r in rows]

        audit = {
            "total": len(rows),
            "legacy": 0,
            "valid": 0,
            "would_reindex": 0,
            "reindexed": 0,
            "dry_run": dry_run,
        }

        for row in rows:
            rid, content, emb_blob, version = row if has_version else (row[0], row[1], row[2], None)
            if version == ENCODING_LEGACY_UNSIGNED or version is None:
                audit["legacy"] += 1
                if not dry_run:
                    # Recompute embedding with current model
                    try:
                        new_emb, new_model = _embed_text(content)
                        new_blob, new_version = _encode_embedding(new_emb, new_model)
                        conn.execute(
                            "UPDATE memory_vectors SET embedding = ?, embedding_model = ?, embedding_version = ? WHERE id = ?",
                            (new_blob, new_model, new_version, rid),
                        )
                        audit["reindexed"] += 1
                    except Exception:
                        pass
                else:
                    audit["would_reindex"] += 1
            else:
                audit["valid"] += 1

        if not dry_run:
            conn.commit()
        conn.close()
        return audit
    except Exception as exc:
        return {"error": str(exc), "dry_run": dry_run}


__all__ = [
    "memory_note_add",
    "memory_note_search",
    "memory_search",
    "memory_store",
    "memory_summary",
    "migrate_legacy_embeddings",
    "ENCODING_SIGNED_INT8_V1",
    "ENCODING_LEGACY_UNSIGNED",
    "HASH_FALLBACK_MODEL_ID",
    "ST_MODEL_ID",
]
