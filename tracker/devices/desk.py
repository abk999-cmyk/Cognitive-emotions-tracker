"""Optional desk activity: system-wide keyboard and mouse *counts* (never which key).

Off by default. On macOS, listening to keyboard/mouse events needs the app that
runs ``start.sh`` (Terminal, iTerm, VS Code...) to be allowed under
System Settings > Privacy & Security > Accessibility and > Input Monitoring.
The user grants that themselves; this module only reports whether it's allowed.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

log = logging.getLogger(__name__)

KINDS = ("keys", "clicks", "scrolls", "moves")
MOVE_THROTTLE_S = 0.1  # count at most 10 mouse-move events per second


class ActivityCounter:
    """Thread-safe per-second event counts with sliding-window rates."""

    def __init__(self, horizon_s: int = 600, clock=time.time):
        self._lock = threading.Lock()
        self._bins: dict[str, deque] = {k: deque() for k in KINDS}  # (second, count)
        self._horizon = horizon_s
        self._clock = clock
        self._last_move = 0.0

    def add(self, kind: str, t: float | None = None) -> None:
        t = self._clock() if t is None else t
        if kind == "moves":
            if t - self._last_move < MOVE_THROTTLE_S:
                return
            self._last_move = t
        sec = int(t)
        with self._lock:
            q = self._bins[kind]
            if q and q[-1][0] == sec:
                q[-1] = (sec, q[-1][1] + 1)
            else:
                q.append((sec, 1))
            while q and q[0][0] < sec - self._horizon:
                q.popleft()

    def per_minute(self, kind: str, window_s: float = 60.0, now: float | None = None) -> float:
        now = self._clock() if now is None else now
        with self._lock:
            n = sum(c for s, c in self._bins[kind] if now - window_s < s + 1 and s <= now)
        return n * 60.0 / window_s

    def last_event_time(self) -> float | None:
        with self._lock:
            secs = [q[-1][0] for q in self._bins.values() if q]
        return float(max(secs)) if secs else None


class DeskActivity:
    """pynput listeners feeding an ActivityCounter. Never stores key identity."""

    def __init__(self, counter: ActivityCounter | None = None):
        self.counter = counter or ActivityCounter()
        self._kb = None
        self._mouse = None
        self.enabled = False
        self.trusted: bool | None = None
        self.error: str | None = None

    def start(self) -> None:
        if self.enabled:
            return
        try:
            from pynput import keyboard, mouse  # imported lazily: only when the user turns it on
        except Exception as e:  # pragma: no cover - platform specific
            self.error = f"pynput unavailable: {e}"
            return
        c = self.counter
        # Handlers deliberately ignore the key/button arguments. They must never return
        # False: pynput stops a listener whose callback returns False.
        self._kb = keyboard.Listener(on_press=lambda *_: c.add("keys"))
        self._mouse = mouse.Listener(
            on_click=lambda _x, _y, _b, pressed: c.add("clicks") if pressed else None,
            on_scroll=lambda *_: c.add("scrolls"),
            on_move=lambda *_: c.add("moves"),
        )
        self._kb.start()
        self._mouse.start()
        self._kb.wait()
        self.trusted = bool(getattr(self._kb, "IS_TRUSTED", True))
        self.enabled = True
        self.error = None if self.trusted else (
            "macOS hasn't allowed input monitoring for the app running the tracker. "
            "Add it under System Settings > Privacy & Security > Accessibility and Input Monitoring, then restart.")

    def stop(self) -> None:
        for lst in (self._kb, self._mouse):
            if lst is not None:
                lst.stop()
        self._kb = self._mouse = None
        self.enabled = False

    def status(self) -> dict:
        return {"enabled": self.enabled, "trusted": self.trusted, "error": self.error}
