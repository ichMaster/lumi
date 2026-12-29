"""Stop on SIGTERM exactly as on Ctrl+C (v2.6) — for every long-running Lumi process under systemd or Docker.

``systemctl stop`` and ``docker stop`` send SIGTERM, whose default kills the process outright: no ``finally``, no
"stopped" line, exit 143 — the unit ends ``failed``. Handled as SIGINT, it becomes the ``KeyboardInterrupt`` each process
already turns into a clean stop (the server closes her session; the Telegram daemons close the bot session).

v5.10: it goes to whoever handles Ctrl+C at that moment. ``asyncio.run`` cancels its main task on Ctrl+C and raises only
after the loop is done; an exception raised here instead lands anywhere inside the loop, and now and then it took a task's
wake-up with it, so the process never ended.
"""

from __future__ import annotations

import signal
from types import FrameType


def _as_ctrl_c(signum: int, frame: FrameType | None) -> None:
    handler = signal.getsignal(signal.SIGINT)
    (handler if callable(handler) else signal.default_int_handler)(signum, frame)  # ignored Ctrl+C: still a stop


def sigterm_as_interrupt() -> None:
    """Make SIGTERM end the process like Ctrl+C: ``KeyboardInterrupt`` in the main thread (call it from there)."""
    signal.signal(signal.SIGTERM, _as_ctrl_c)
