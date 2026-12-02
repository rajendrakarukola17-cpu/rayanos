"""WP5: a failed update build must not leave a plausible-looking artifact.

scripts/pack-update.sh writes the bundle straight to the caller's output path.
When the tar step fails (zstd missing, disk full, interrupted) it exits nonzero
but leaves a 0-byte <out.mubundle> behind. Anything that tests "does the file
exist" — a CI glob, a release uploader, a human `ls` — then treats a broken
bundle as a built one, and the bundle is the artifact that carries the update
signature.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
PACK = MACUBUNTU_DIR / "scripts" / "pack-update.sh"


class TestPackUpdateLeavesNoHalfBuiltBundle(unittest.TestCase):
    def _run_with_failing_tar(self, tmp: Path):
        """Run pack-update.sh with a `tar` that fails, so the build cannot finish."""
        stub_bin = tmp / "bin"
        stub_bin.mkdir()
        stub = stub_bin / "tar"
        # Mimic real `tar`: it OPENS/creates the output file before it fails,
        # which is what leaves a 0-byte bundle behind. A stub that exits without
        # creating the file would not reproduce the defect at all.
        stub.write_text(
            '#!/usr/bin/env bash\n'
            '# find -cf <out> and create it empty, then fail like a broken zstd pipe\n'
            'out=""\n'
            'prev=""\n'
            'for a in "$@"; do\n'
            '    if [[ "$prev" == "-cf" ]]; then out="$a"; fi\n'
            '    prev="$a"\n'
            'done\n'
            '[[ -n "$out" ]] && : > "$out"\n'
            'echo "tar: Error is not recoverable: exiting now" >&2\n'
            'exit 2\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)
        payload = tmp / "payload"
        payload.mkdir()
        (payload / "f.txt").write_text("x", encoding="utf-8")
        key = tmp / "priv.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)],
            capture_output=True,
            timeout=60,
        )
        out = tmp / "out.mubundle"
        env = os.environ.copy()
        env["PATH"] = f"{stub_bin}:{env.get('PATH', '')}"
        proc = subprocess.run(
            ["bash", str(PACK), "1.0.0", "00-preflight", str(payload), str(key), str(out)],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        return proc, out

    def test_failed_build_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, _ = self._run_with_failing_tar(Path(tmp))
            self.assertNotEqual(proc.returncode, 0, "pack-update.sh claimed success with a failing tar")

    def test_failed_build_leaves_no_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, out = self._run_with_failing_tar(Path(tmp))
            self.assertFalse(
                out.exists(),
                f"a failed build left {out} ({out.stat().st_size if out.exists() else 0} bytes) "
                "behind; a 0-byte bundle is indistinguishable from a built one to a "
                "file-existence check",
            )

    def test_failed_build_reports_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc, _ = self._run_with_failing_tar(Path(tmp))
            combined = proc.stdout + proc.stderr
            self.assertTrue(
                "failed" in combined.lower() or "error" in combined.lower(),
                f"failure was silent; output was {combined!r}",
            )


class TestPackUpdateHappyPath(unittest.TestCase):
    """The success path must still produce a bundle whose checksums and signature
    verify independently -- atomicity must not have cost us the integrity check.

    zstd is unavailable in some environments, so it is satisfied with a
    passthrough compressor on PATH. That is honest for this test's purpose: we
    are verifying the bundle's manifest/signature plumbing, not zstd itself.
    """

    def test_successful_build_produces_a_verifiable_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            zstd = bin_dir / "zstd"
            zstd.write_text("#!/usr/bin/env bash\ncat\n", encoding="utf-8")
            zstd.chmod(0o755)

            payload = tmp / "payload"
            (payload / "usr/bin").mkdir(parents=True)
            (payload / "usr/bin/test-cmd").write_text("#!/bin/sh\n", encoding="utf-8")
            key = tmp / "priv.pem"
            pub = tmp / "pub.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)],
                           capture_output=True, timeout=60)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)],
                           capture_output=True, timeout=60)

            out = tmp / "out.mubundle"
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
            proc = subprocess.run(
                ["bash", str(PACK), "1.0.0", "00-preflight,99-verify", str(payload), str(key), str(out)],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(out.exists() and out.stat().st_size > 0)
            self.assertFalse(list(tmp.glob(".mubundle.*")), "temp bundle left behind")

            extracted = tmp / "extracted"
            extracted.mkdir()
            r = subprocess.run(["tar", "--zstd", "-xf", str(out), "-C", str(extracted)],
                               capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)

            for required in ("SHA256SUMS", "SHA256SUMS.sig", "update_manifest.json"):
                self.assertTrue((extracted / required).exists(), f"bundle is missing {required}")

            chk = subprocess.run(["sha256sum", "-c", "SHA256SUMS", "--strict"],
                                 cwd=str(extracted), capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

            sig = subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pub), "-rawin",
                 "-in", str(extracted / "SHA256SUMS"), "-sigfile", str(extracted / "SHA256SUMS.sig")],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(sig.returncode, 0, f"signature did not verify: {sig.stdout}{sig.stderr}")

    def test_tampered_payload_fails_the_bundle_checksum(self):
        """Integrity must actually bite: modify a payload file after packing and
        the bundle's own SHA256SUMS must fail."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            (bin_dir / "zstd").write_text("#!/usr/bin/env bash\ncat\n", encoding="utf-8")
            (bin_dir / "zstd").chmod(0o755)
            payload = tmp / "payload"
            payload.mkdir()
            (payload / "data.txt").write_text("original", encoding="utf-8")
            key = tmp / "priv.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)],
                           capture_output=True, timeout=60)
            out = tmp / "out.mubundle"
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
            subprocess.run(["bash", str(PACK), "1.0.0", "x", str(payload), str(key), str(out)],
                           capture_output=True, text=True, env=env, timeout=120)
            extracted = tmp / "extracted"
            extracted.mkdir()
            subprocess.run(["tar", "--zstd", "-xf", str(out), "-C", str(extracted)],
                           capture_output=True, text=True, env=env, timeout=60)
            (extracted / "payload/data.txt").write_text("tampered", encoding="utf-8")
            chk = subprocess.run(["sha256sum", "-c", "SHA256SUMS", "--strict", "--status"],
                                 cwd=str(extracted), capture_output=True, text=True)
            self.assertNotEqual(chk.returncode, 0, "tampered payload passed checksum verification")


if __name__ == "__main__":
    unittest.main()
