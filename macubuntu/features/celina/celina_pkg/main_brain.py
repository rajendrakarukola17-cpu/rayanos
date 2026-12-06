"""The Main Brain: tier-aware loading of the large reasoning model.

Qwen3.5 at three sizes, chosen by hardware rather than by flag, so the same
binary behaves correctly on a laptop and a workstation with no user
configuration. `detect_ram_tier()` is Agent 1's; this module only decides what
that tier means for *this* model, and owns the honest-failure path when the
GGUF is not on disk.

The rule that matters is in `reason()`: if the model is unavailable it returns
an empty `Response` with a machine-readable error, never a plausible-sounding
sentence. A reasoning layer that fabricates an answer when its model is
missing is worse than one that reports the gap, because the fabrication is
indistinguishable from success.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from . import llama_server, prompts
from .gear05 import Response

log = logging.getLogger(__name__)


class ModelUnavailable(RuntimeError):
    """Raised by the chat transport when the model file cannot be served.

    Distinct from `voice_backends.ModelNotAvailable`, which is a different
    subsystem (ONNX speech models). This one belongs to the GGUF path so
    `main_brain` does not import a voice module to catch its own error.
    """


class MainBrain:
    """Loads and calls the tier-appropriate Main Brain model.

    Tier -> model mapping is deliberately conservative on the low end: an
    8 GB machine gets the 9B at Q4, because the 14B would not fit alongside
    the OS. `keep_alive` encodes the RAM budget too -- on 8 GB the model must
    be unloaded promptly (0), while a 32 GB machine can afford to keep it
    resident forever (-1).
    """

    MODELS = {
        "8GB": "models/qwen3.5-9b-q4_k_m.gguf",
        "16GB": "models/qwen3.5-9b-q6_k.gguf",
        "32GB": "models/qwen3.5-32b-q4_k_m.gguf",
    }
    KEEP_ALIVE = {"8GB": 0, "16GB": 600, "32GB": -1}

    # Resident weight of each tier, in GB, *derived* rather than measured:
    #   GB = params x bits_per_weight / 8
    # 9B at ~4.5 bit (Q4_K_M nominal 4.5) = 9e9 x 4.5 / 8 / 1e9 = 5.06
    # 9B at ~6.5 bit (Q6_K)                 = 9e9 x 6.5 / 8 / 1e9 = 7.31
    # 32B at ~4.5 bit                       = 32e9 x 4.5 / 8 / 1e9 = 18.0
    # Rounded up (conservative for a *reclaim* estimate: understating freed
    # memory is the safe direction, since overstating it is what would let
    # dispatch load a specialist into memory that does not exist).
    # NOT a measurement: no model was loaded in this sandbox. Marked as such
    # in HANDOFF_AGENT4.md rather than presented as observed.
    MODEL_RAM_GB = {"8GB": 5.1, "16GB": 7.4, "32GB": 18.1}

    # Ties and unknown tiers resolve downward. Reported, not silent: see
    # `tier_was_coerced` and `coercion_note`.
    _SAFE_TIER = "8GB"

    def _coerce_tier(self, detected: str) -> str:
        """Map a raw detect_ram_tier() result onto a known tier, loudly."""
        self.tier_was_coerced = detected not in self.MODELS
        self.coercion_note = None
        if self.tier_was_coerced:
            # The brief says "unknown tier defaults to the smaller tier
            # (safer)". Taking the safe branch is right; taking it *silently*
            # is not -- an unrecognised tier usually means detect_ram_tier()
            # returned something new, which an operator needs to know about
            # rather than discover as unexplained slowness.
            self.coercion_note = (
                f"unknown RAM tier {detected!r}; assuming {self._SAFE_TIER} "
                f"(known tiers: {sorted(self.MODELS)})"
            )
            log.warning("MainBrain: %s", self.coercion_note)
            return self._SAFE_TIER
        return detected

    def __init__(self, tier: str | None = None) -> None:
        # An explicitly passed tier is a caller override (tests, config): it
        # must not be re-detected away by refresh_tier().
        self._tier_explicit = tier is not None
        detected = tier or llama_server.detect_ram_tier()
        detected = self._coerce_tier(detected)
        self.tier = detected
        self.model_path = self.MODELS[self.tier]
        self.keep_alive = self.KEEP_ALIVE[self.tier]
        self._loaded = False
        self._slept_by_us = False
        self._server: Any | None = None
        # NEW-04: `sleep` and `wake` are read-modify-write on `_loaded` and
        # `_slept_by_us`, and both are called on request paths. Two dispatch
        # rounds overlapping produce `A:slept B:slept A:woke B:woke` -- the
        # second slept an already-slept brain and the first woke one the second
        # was about to use, so a round could hand a specialist a sleeping Main
        # Brain to fall back to. Per instance, not module-global: two brains in
        # one process are independent and must not serialise against each other.
        self._lifecycle_lock = threading.RLock()

    @property
    def _lock(self) -> Any:
        """The lifecycle lock, created on first use.

        A property rather than plain attribute access so a `MainBrain` built
        without `__init__` (tests use `__new__`) still gets a working lock
        instead of an `AttributeError` from inside a lifecycle call.
        """
        lock = self.__dict__.get("_lifecycle_lock")
        if lock is None:
            lock = threading.RLock()
            self.__dict__["_lifecycle_lock"] = lock
        return lock

    # -- transport -----------------------------------------------------------

    def _transport(self) -> Any:
        """The chat transport, created lazily and cached.

        Lazy because constructing a LlamaServer opens nothing but should not
        happen at import time on a machine with no model; cached because
        `sleep`/`load`/`wake` are per-process state, and a fresh server object
        per call would lose the sleeping flag.
        """
        if self._server is None:
            self._server = llama_server.LlamaServer(port=8082)
        return self._server

    def refresh_tier(self) -> bool:
        """NEW-08: re-evaluate the RAM tier and switch model if it changed.

        `__init__` read the tier once at process start; a VM resize or memory
        hotplug after that left the brain serving the old tier's model forever
        -- e.g. pinned to the 9B on a machine that had grown to 32 GB, or the
        other way round, which is the dangerous direction. Returns True when
        the tier (and therefore model_path/keep_alive) actually changed.
        Serialized with the lifecycle lock so a concurrent sleep/wake cannot
        observe a half-updated tier/model pair. A no-op when the tier was
        passed explicitly to __init__ (that is an override, not a detection).
        """
        with self._lock:
            if self.__dict__.get("_tier_explicit"):
                return False
            detected = self._coerce_tier(llama_server.detect_ram_tier())
            if detected == self.tier:
                return False
            old = self.tier
            self.tier = detected
            self.model_path = self.MODELS[self.tier]
            self.keep_alive = self.KEEP_ALIVE[self.tier]
            log.warning(
                "MainBrain: RAM tier changed %s -> %s (model now %s); the running "
                "server, if any, still holds the previous model until its next "
                "load/wake",
                old,
                self.tier,
                self.model_path,
            )
            return True

    # -- reasoning -----------------------------------------------------------

    def reason(self, briefing: dict, n_ctx: int | None = None) -> Response:
        """Answer a briefing with the Main Brain, or report it unavailable.

        Never raises for an absent model, and never invents text. The empty
        failure shape matches Agent 3's Gear 0.5 contract so the router can
        treat both failures identically.
        """
        # NEW-08: cheap syscall, once per request, so a RAM change on the host
        # is picked up instead of serving a stale tier for the process lifetime.
        self.refresh_tier()
        messages = prompts.assemble(briefing)

        model_file = _resolve_model(self.model_path)
        if model_file is None:
            return self._unavailable("model_file_absent")

        kwargs: dict[str, Any] = {"keep_alive": self.keep_alive}
        if n_ctx is not None:
            kwargs["n_ctx"] = int(n_ctx)

        try:
            server = self._transport()
            if not server.running():
                self._loaded = False
                server.start_ready(model_file)
            self._loaded = True
            try:
                reply = server.chat(messages, **kwargs)
            finally:
                if self.keep_alive == 0:
                    self.unload()
        except ModelUnavailable as exc:
            return self._unavailable(f"model_not_available: {exc}")
        except Exception as exc:  # noqa: BLE001 - transport failure must not crash a reply
            log.warning("main brain chat failed: %s", exc)
            return self._unavailable(f"chat_failed: {type(exc).__name__}")

        text = _extract_text(reply)
        if not text:
            # A 200 with no content is a failure, not an empty answer.
            return self._unavailable("empty_completion")

        return Response(
            text=text,
            resolved_at="L4_mainbrain",
            emotion=_infer_emotion(briefing),
            metadata={"tier": self.tier, "model": self.model_path},
        )

    def _unavailable(self, reason: str) -> Response:
        """The only permitted failure shape: empty text, machine-readable cause."""
        log.warning("main brain unavailable (%s) tier=%s", reason, self.tier)
        return Response(
            text="",
            resolved_at="L4_failed",
            error="model_unavailable",
            metadata={"reason": reason, "tier": self.tier},
        )

    # -- lifecycle -----------------------------------------------------------

    def sleep(self) -> bool:
        """Evict the model from RAM. Returns whether it actually happened.

        The return value is load-bearing. `dispatch.py` sleeps the Main Brain
        for one reason -- to make room for a specialist -- and then adds
        `ram_footprint_gb` back to the free-RAM estimate on the assumption that
        the eviction succeeded. This used to call `sleep()`, throw the answer
        away, and set `_loaded = False` unconditionally, so a transport that
        could not reach the server still produced "unloaded, memory free".

        Now `_loaded` follows the transport's answer, and a failed sleep leaves
        the brain marked loaded -- the honest state, and the one that makes
        dispatch refuse to load a specialist that would not fit.

        Exceptions are still swallowed: this is called from inside dispatch's
        RAM arithmetic, and a lifecycle call must not turn a routing decision
        into a crash. An exception is treated as "did not sleep".
        """
        with self._lock:
            # No "already asleep, skip it" shortcut: `_loaded` is this
            # process's view and a brain constructed fresh while llama-server
            # is already resident starts at False, so skipping would leave the
            # model in RAM while reporting a successful sleep. The lock is what
            # serialises overlapping callers; it is not a reason to skip work.
            try:
                slept = bool(self._transport().sleep())
            except Exception as exc:  # noqa: BLE001 - lifecycle must not raise
                log.warning("main brain sleep failed: %s", exc)
                slept = False
            if slept:
                self._loaded = False
                self._slept_by_us = True
            else:
                log.warning(
                    "main brain sleep was not confirmed; still treating it as resident "
                    "so dispatch does not count memory that was never freed"
                )
            return slept

    def wake(self) -> None:
        """Bring back a model *we* slept. No-op otherwise.

        The transport can start a new process when waking a cold server.
        Only undoing our own `sleep()` keeps those side effects bounded.
        """
        with self._lock:
            if not self._slept_by_us:
                return
            try:
                woke = bool(self._transport().wake())
            except Exception as exc:  # noqa: BLE001
                log.warning("main brain wake failed: %s", exc)
                woke = False
            # `_loaded` used to be left False here. `sleep()` sets it False, so
            # after one sleep/wake cycle a resident brain reported itself
            # unloaded for the rest of the process's life, and dispatch -- which
            # reads is_loaded() to decide whether there is memory to reclaim --
            # permanently took the "nothing to reclaim" branch and refused to
            # load specialists that would have fitted.
            if woke:
                # NEW-08: the tier may have changed while the brain was
                # asleep; a woken server that still serves the OLD model must
                # be reloaded with the current tier's model, otherwise the
                # next answer comes from weights the tier no longer selects.
                server = self._transport()
                served = None
                get_served = getattr(server, "served_model", None)
                if callable(get_served):
                    try:
                        served = get_served()
                    except Exception:  # noqa: BLE001 - diagnosis only
                        served = None
                if served is not None and not llama_server._same_model(served, self.model_path):
                    log.warning(
                        "MainBrain: wake served stale model %r after tier change to %s; "
                        "reloading %s",
                        served,
                        self.tier,
                        self.model_path,
                    )
                    try:
                        server.start_ready(self.model_path)
                        woke = server.running()
                    except Exception as exc:  # noqa: BLE001
                        log.warning("main brain reload after tier change failed: %s", exc)
                        woke = False
                self._loaded = woke
                self._slept_by_us = not woke
            else:
                log.warning(
                    "main brain wake was not confirmed; leaving it marked asleep "
                    "so dispatch does not treat it as resident"
                )

    def unload(self) -> None:
        try:
            if not self._transport().unload():
                return
        except Exception as exc:  # noqa: BLE001
            log.warning("main brain unload failed: %s", exc)
            return
        self._loaded = False
        self._slept_by_us = False

    def is_loaded(self) -> bool:
        return bool(self._loaded and self._transport().running())

    @property
    def ram_footprint_gb(self) -> float:
        """Resident memory this tier occupies while loaded, in GB.

        Derived from parameter count and quantisation (see `MODEL_RAM_GB`);
        a derived figure, not a measured one. Dispatch uses it to decide
        whether sleeping this Main Brain would actually free enough room for a
        specialist -- which is a different question from whether the specialist
        fits in RAM, and the one that gets 8 GB machines into trouble.
        """
        return self.MODEL_RAM_GB[self.tier]


# Git LFS "smudge" replaces a tracked file with a small text pointer when the
# object was never fetched. `*.gguf` and `*.onnx` are both LFS-tracked in
# `.gitattributes`, so a fresh clone without `git lfs pull` (or a `populate_models.sh`
# that was never run) leaves these on disk, ~130 bytes each, and every size check
# that only asks `> 0` treats them as real weights. The spec puts the version line
# first, which is what this matches; a real GGUF starts with the `GGUF` magic.
_LFS_POINTER_MAGIC = b"version https://git-lfs.github.com/spec/v1"
_LFS_POINTER_PROBE = len(_LFS_POINTER_MAGIC)


def _is_git_lfs_pointer(path: Path) -> bool:
    """True when `path` is a Git LFS pointer rather than the model itself.

    Reads only the first line's worth of bytes, so this is cheap enough to call
    on every dispatch decision. Any I/O error answers `False` (not-a-pointer):
    the caller already treats an unreadable file as absent, and swallowing the
    error here would hide the difference between "LFS pointer" and "cannot read"
    that an operator needs to tell apart.
    """
    try:
        with path.open("rb") as handle:
            return handle.read(_LFS_POINTER_PROBE) == _LFS_POINTER_MAGIC
    except OSError:
        return False


def _resolve_model(model_path: str) -> Path | None:
    """Resolve weights on disk that are not an unresolved LFS pointer.

    Deliberately lenient about size (only >0): `dispatch._model_exists` is the
    place that applies the format-aware size floor, because that floor exists to
    stop a *specialist* cold-load. The Main Brain reports `L4_failed` on a
    missing file either way, and being opinionated here as well would mean two
    different thresholds to keep in sync.

    The LFS check is the one exception, and it is not a size policy: a pointer
    file is not a small model, it is *not a model*. Reporting it as present made
    the Main Brain try to load 130 bytes of text as a GGUF and fail deep inside
    llama-server instead of reporting `L4_failed` with a fixable cause.
    """
    for path in llama_server.model_candidates(model_path):
        try:
            if path.is_file() and path.stat().st_size > 0 and not llama_server.is_lfs_pointer(path):
                return path.resolve()
        except OSError:
            continue
    return None


def _model_file_present(model_path: str) -> bool:
    return _resolve_model(model_path) is not None


def _extract_text(reply: dict) -> str:
    """Pull the assistant message out of an OpenAI-shaped response."""
    try:
        choices = reply.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message") or {}
        content = message.get("content")
        return content.strip() if isinstance(content, str) else ""
    except (AttributeError, KeyError, TypeError):
        return ""


def _infer_emotion(briefing: dict) -> str | None:
    """Carry the sensing layer's emotion tag through to the answer.

    Not inferred from the text here: Agent 3 already had real audio prosody to
    work from, and re-guessing from the transcript would be strictly worse
    while looking equally confident.
    """
    emotion = briefing.get("user_emotion")
    return str(emotion) if emotion else None
