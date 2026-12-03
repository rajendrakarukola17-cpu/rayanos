"""Celina AI CLI entry point (zipapp-compatible).

Invokes CelinaRouter.main() from router.py.
Usage: python3 -m celina_pkg or ./celina.pyz
"""

from __future__ import annotations

import sys


def _log_backend_status() -> None:
    """One telemetry line recording which Gear 0 backends are real vs fallback.

    Ensures downstream agents' handoffs reflect what was actually exercised.
    Never raises (telemetry must not break startup).
    """
    try:
        from . import gear0, telemetry

        status = gear0.backend_status()
        telemetry.log_event(
            "backend_status",
            {
                "gear0": {
                    name: ("real" if value in ("onnx", "gguf") else "fallback")
                    for name, value in status.items()
                },
                "frozen": False,
            },
        )
    except Exception:
        pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "tail":
        from .tail import main as tail_main

        tail_main(sys.argv[2:])
    else:
        from .router import main

        _log_backend_status()
        main()
