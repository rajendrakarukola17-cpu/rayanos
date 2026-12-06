"""TASK 4 (Agent 1): voice.py must not leak TTS/player subprocesses.

Defect class: `Popen.wait(timeout=...)` and `Popen.communicate(timeout=...)`
raise TimeoutExpired, but the stdlib does NOT kill the child on timeout. The
call sites in voice.py swallow the exception (`except Exception: pass`) without
killing, so a hung player/synth stays alive forever and remains registered in
_ACTIVE_TTS_PROCS (is_speaking() stuck True).

These tests fail on main (bde26a5) and pass after the reaping fix. They use a
real child process (`/bin/sleep`) whose wait()/communicate() is made to raise
TimeoutExpired, which is exactly the stdlib behaviour on a hung player.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import voice  # noqa: E402

_REAL_POPEN = subprocess.Popen  # captured before any patching


class _TimeoutPopen:
    """Factory: real /bin/sleep child whose wait()/communicate() time out."""

    def __init__(self) -> None:
        self.procs: list[subprocess.Popen] = []

    def __call__(self, args, **kwargs):  # noqa: ANN001, ANN202
        proc = _REAL_POPEN(
            ["/bin/sleep", "60"], **{k: v for k, v in kwargs.items() if k != "input"}
        )
        real_wait = proc.wait
        real_communicate = proc.communicate
        state = {"waited": False, "communicated": False}

        def wait(timeout=None, **kw):  # noqa: ANN001, ANN202
            if not state["waited"]:
                state["waited"] = True
                raise subprocess.TimeoutExpired(args, timeout)
            return real_wait(timeout=timeout, **kw)

        def communicate(input=None, timeout=None, **kw):  # noqa: ANN001, ANN202
            if not state["communicated"]:
                state["communicated"] = True
                raise subprocess.TimeoutExpired(args, timeout)
            return real_communicate(input=input, timeout=timeout, **kw)

        proc.wait = wait  # type: ignore[method-assign]
        proc.communicate = communicate  # type: ignore[method-assign]
        self.procs.append(proc)
        return proc

    def all_dead(self) -> bool:
        return all(p.poll() is not None for p in self.procs)


class TestVoiceSubprocessReaping(unittest.TestCase):
    def setUp(self) -> None:
        voice._ACTIVE_TTS_PROCS.clear()
        self._gen = voice._TTS_GEN

    def tearDown(self) -> None:
        voice.stop_speaking()
        for p in list(voice._ACTIVE_TTS_PROCS):
            if p.poll() is None:
                p.kill()
        voice._ACTIVE_TTS_PROCS.clear()

    def test_espeak_proc_killed_on_wait_timeout(self) -> None:
        factory = _TimeoutPopen()
        with (
            patch.object(voice.subprocess, "Popen", side_effect=factory),
            patch.object(voice.shutil, "which", return_value="/usr/bin/espeak-ng"),
            patch.object(voice.config, "get_espeak_for_lang", return_value="en"),
            patch.object(voice, "_find_piper_cmd", return_value=None),
            patch.object(voice, "_try_speak_kokoro", return_value=False),
            patch.object(voice, "_try_speak_svara", return_value=False),
        ):
            voice._speak_segment("en", "hello", self._gen)
        self.assertTrue(factory.procs, "expected a subprocess to have been started")
        self.assertTrue(
            factory.all_dead(),
            f"{sum(p.poll() is None for p in factory.procs)} child(ren) leaked after wait() timeout",
        )

    def test_piper_player_killed_on_wait_timeout(self) -> None:
        factory = _TimeoutPopen()
        import tempfile

        with (
            tempfile.NamedTemporaryFile(suffix=".onnx") as model,
            tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav,
        ):
            Path(wav.name).write_bytes(b"\0" * 100)
            # synth succeeds instantly, player hangs
            synth_proc_holder: list[subprocess.Popen] = []

            def popen(args, **kwargs):  # noqa: ANN001, ANN202
                if "piper" in str(args[0]):
                    proc = _REAL_POPEN(["/bin/true"])  # synth exits immediately
                else:
                    proc = _REAL_POPEN(["/bin/sleep", "60"])
                real_wait = proc.wait
                state = {"waited": False}

                def wait(timeout=None, **kw):  # noqa: ANN001, ANN202
                    if not state["waited"]:
                        state["waited"] = True
                        raise subprocess.TimeoutExpired(args, timeout)
                    return real_wait(timeout=timeout, **kw)

                if "piper" in str(args[0]):
                    # synth: communicate succeeds and reaps (returncode 0)
                    real_comm = proc.communicate
                    proc.communicate = lambda input=None, timeout=None: real_comm(
                        input=input, timeout=timeout
                    )  # type: ignore[method-assign]
                    synth_proc_holder.append(proc)
                else:
                    # player: wait times out once, then really waits
                    proc.wait = wait  # type: ignore[method-assign]
                factory.procs.append(proc)
                return proc

            with (
                patch.object(voice.subprocess, "Popen", side_effect=popen),
                patch.object(voice, "_find_piper_cmd", return_value=["/bin/piper"]),
                patch.object(voice, "_piper_model_for_lang", return_value=Path(model.name)),
                patch.object(voice, "_find_audio_player", return_value=["/bin/aplay"]),
                patch.object(voice.os.path, "exists", return_value=True),
                patch.object(voice.os.path, "getsize", return_value=100),
                patch.object(voice, "_try_speak_kokoro", return_value=False),
                patch.object(voice, "_try_speak_svara", return_value=False),
            ):
                voice._speak_segment("en", "hello", self._gen)
        leaked = [p for p in factory.procs if p.poll() is None]
        self.assertEqual(leaked, [], f"{len(leaked)} child(ren) leaked after player wait() timeout")

    def test_piper_synth_killed_on_communicate_timeout(self) -> None:
        factory = _TimeoutPopen()
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".onnx") as model:
            with (
                patch.object(voice.subprocess, "Popen", side_effect=factory),
                patch.object(voice, "_find_piper_cmd", return_value=["/bin/piper"]),
                patch.object(voice, "_piper_model_for_lang", return_value=Path(model.name)),
                patch.object(voice, "_try_speak_kokoro", return_value=False),
                patch.object(voice, "_try_speak_svara", return_value=False),
            ):
                voice._speak_segment("en", "hello", self._gen)
        self.assertTrue(factory.procs, "expected the synth subprocess to have been started")
        self.assertTrue(
            factory.all_dead(),
            "synth leaked after communicate() timeout (stdlib does not kill on timeout)",
        )

    def test_wait_and_reap_helper_kills_on_timeout(self) -> None:
        factory = _TimeoutPopen()
        proc = factory(["/bin/sleep", "60"])
        # Before the fix there is no reaping helper and the child stays alive.
        voice._wait_and_reap(proc, timeout=45)
        self.assertIsNotNone(proc.poll(), "child must be reaped after wait() timeout")


if __name__ == "__main__":
    unittest.main()
