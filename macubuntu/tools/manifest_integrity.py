#!/usr/bin/env python3
"""
macubuntu / Celina Manifest Integrity Verifier (P1)

Recomputes the capability-manifest SHA-256 over canonical JSON (manifest
minus its own integrity block, sorted keys, compact separators) and compares
it to the integrity block in the file. Also checks a separately stored raw
SHA-256 digest. A digest detects drift, not authenticity.

Fail-closed: any mismatch aborts with a non-zero exit code. The hash is
computed by this tool at verification time — never hardcoded.

Optional Ed25519 detached-signature verification:
    python tools/manifest_integrity.py --verify --pubkey /etc/macubuntu/update_pub.pem \
        --sig features/celina/config/celina-capabilities.json.sig

Exit codes:
    0 = integrity OK
    1 = integrity violation (hash mismatch, missing block or checksum)
    2 = usage error
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent

MANIFEST = REPO_ROOT / "features" / "celina" / "config" / "celina-capabilities.json"
RAW_CHECKSUM = MANIFEST.with_suffix(".sha256")
VERSION_TOML = REPO_ROOT / "version.toml"


def canonical_hash(obj: Dict[str, Any]) -> str:
    """SHA-256 over canonical JSON: manifest minus integrity block, sorted keys, compact separators."""
    obj_copy = {k: v for k, v in obj.items() if k != "integrity"}
    canonical = json.dumps(obj_copy, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def raw_file_hash(path: Path) -> str:
    """SHA-256 over raw file bytes (for documentation/audit only)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_manifest(
    path: Path, raw: Optional[bytes] = None
) -> Tuple[Optional[Dict[str, Any]], list[str]]:
    """Read a manifest file once (eliminates double-read TOCTOU).

    Returns (obj, errors). obj is None if the file is missing or invalid.
    Explicitly validates that the top-level value is a dict and that
    'integrity' (when present) is also a dict — fail-closed on TypeError.
    """
    errors: list[str] = []
    if not path.is_file():
        errors.append(f"Manifest not found: {path}")
        return None, errors
    if raw is None:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            errors.append(f"Cannot read {path}: {exc}")
            return None, errors
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        errors.append(f"Invalid JSON in {path}: {exc}")
        return None, errors
    if not isinstance(obj, dict):
        errors.append(f"{path}: top-level JSON value is {type(obj).__name__}, expected object")
        return None, errors
    ib = obj.get("integrity")
    if ib is not None and not isinstance(ib, dict):
        errors.append(f"{path}: integrity block is {type(ib).__name__}, expected object")
        return None, errors
    return obj, errors


def _check_integrity_block(label: str, obj: Dict[str, Any], errors: list[str]) -> None:
    ib = obj.get("integrity")
    if ib is None:
        errors.append(f"Manifest {label}: missing 'integrity' block")
        return
    for key in ("sha256", "signed_by", "schema_version", "default_policy"):
        if key not in ib:
            errors.append(f"Manifest {label}: integrity block missing '{key}'")
    if ib.get("default_policy") != "deny":
        errors.append(
            f"Manifest {label}: default_policy is '{ib.get('default_policy')}', expected 'deny'"
        )
    if not ib.get("signed_by", "").strip():
        errors.append(f"Manifest {label}: integrity block 'signed_by' is empty")
    sha = ib.get("sha256", "")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        errors.append(
            f"Manifest {label}: integrity block 'sha256' is not a valid 64-hex SHA-256 digest"
        )


def verify(pubkey: Optional[Path] = None, sig: Optional[Path] = None) -> Tuple[bool, list[str]]:
    """Run all integrity checks. Returns (ok, messages)."""
    messages: list[str] = []
    ok = True

    # Parse and hash the same byte snapshot. This is drift detection, not authentication.
    try:
        raw = MANIFEST.read_bytes()
    except OSError as exc:
        return False, [f"Cannot read manifest {MANIFEST}: {exc}"]
    obj, errors = _load_manifest(MANIFEST, raw)
    if obj is None:
        return False, errors

    _check_integrity_block("canonical", obj, messages)
    ok = not messages
    ib = obj.get("integrity")
    if ib is not None:
        computed = canonical_hash(obj)
        declared = ib.get("sha256", "")
        if computed != declared:
            messages.append(
                f"Manifest canonical hash mismatch — computed={computed}, declared={declared}"
            )
            ok = False
        else:
            messages.append(f"Manifest canonical hash OK ({computed[:16]}...)")

    try:
        checksum = RAW_CHECKSUM.read_text(encoding="ascii")
    except (OSError, UnicodeError) as exc:
        messages.append(f"Cannot read raw checksum {RAW_CHECKSUM}: {exc}")
        ok = False
    else:
        if not re.fullmatch(r"[0-9a-f]{64}\n?", checksum):
            messages.append(f"Malformed raw checksum: {RAW_CHECKSUM}")
            ok = False
        elif hashlib.sha256(raw).hexdigest() != checksum.strip():
            messages.append("Manifest raw checksum mismatch")
            ok = False
        else:
            messages.append("Manifest raw checksum OK")

    # Version fields refer to different sections, not one shared version.
    if VERSION_TOML.is_file():
        try:
            versions = tomllib.loads(VERSION_TOML.read_text(encoding="utf-8"))
            for key, section in (("celina_version", "celina"), ("manifest_version", "manifest")):
                table = versions.get(section)
                expected = table.get("version") if isinstance(table, dict) else None
                if expected:
                    if obj.get(key) and obj[key] != expected:
                        messages.append(
                            f"Manifest: {key}={obj[key]} != version.toml [{section}].version={expected} (version drift — review, not an integrity violation)"
                        )
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            messages.append(
                f"Could not check version.toml: {exc} (review unavailable, not an integrity violation)"
            )

    # Optional Ed25519 detached-signature verification on the canonical manifest
    if pubkey is not None or sig is not None:
        if pubkey is None or sig is None:
            messages.append("--pubkey and --sig must both be provided for signature verification")
            ok = False
        elif not pubkey.is_file():
            messages.append(f"Public key not found: {pubkey}")
            ok = False
        elif not sig.is_file():
            messages.append(f"Signature file not found: {sig}")
            ok = False
        else:
            try:
                import subprocess
                import tempfile

                # Verify the exact bytes already hashed, not a reopened manifest path.
                with tempfile.TemporaryDirectory(prefix="celina-manifest-") as tmp:
                    snapshot = Path(tmp) / "manifest.json"
                    snapshot.write_bytes(raw)
                    result = subprocess.run(
                        [
                            "openssl",
                            "pkeyutl",
                            "-verify",
                            "-pubin",
                            "-inkey",
                            str(pubkey),
                            "-rawin",
                            "-in",
                            str(snapshot),
                            "-sigfile",
                            str(sig),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
                if result.returncode == 0:
                    messages.append(f"Manifest: Ed25519 signature OK (key={pubkey})")
                else:
                    messages.append("Manifest: Ed25519 signature verification FAILED")
                    ok = False
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
                messages.append(f"Manifest: could not verify signature: {exc}")
                ok = False

    return ok, messages


def recompute() -> None:
    """Print the canonical hash; fail closed on a missing or invalid manifest."""
    obj, errors = _load_manifest(MANIFEST)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        sys.exit(1)
    assert obj is not None
    print(f"Manifest ({MANIFEST}): canonical sha256 = {canonical_hash(obj)}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Celina capability manifest integrity (fail-closed).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        default=None,
        help="Verify canonical manifest, raw checksum and integrity block (default if no other mode given)",
    )
    parser.add_argument(
        "--recompute",
        action="store_true",
        help="Print the canonical hash for the manifest",
    )
    parser.add_argument(
        "--pubkey",
        type=Path,
        default=None,
        help="Ed25519 public key PEM for detached-signature verification of the manifest",
    )
    parser.add_argument(
        "--sig",
        type=Path,
        default=None,
        help="Detached Ed25519 signature file for the manifest (requires --pubkey)",
    )
    args = parser.parse_args(argv)

    if args.recompute:
        recompute()
        return 0

    # Default to --verify when no mode is explicitly selected
    do_verify = args.verify if args.verify is not None else not args.recompute
    if not do_verify:
        parser.error("no verification mode selected (use --verify or --recompute)")

    ok, messages = verify(pubkey=args.pubkey, sig=args.sig)
    for m in messages:
        print(m)
    if ok:
        print("\nManifest integrity: OK")
        return 0
    print("\nManifest integrity: FAIL (fail-closed)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
