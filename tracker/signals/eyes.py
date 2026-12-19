"""Eye closure, blinks, PERCLOS, yawns and head drops from per-frame face features.

Input series come from MediaPipe Face Landmarker blendshapes in the browser:
``eyeBlinkLeft/Right`` (0 open .. 1 closed) and ``jawOpen``, plus head pitch
from the facial transformation matrix. Frames arrive at an irregular 15-30 fps,
so everything here is computed from timestamps (seconds), never frame counts.

Blendshape eye-closure scores differ a lot between people and camera angles.
On a real laptop webcam (first live test) the score rested at ~0.5 (looking
down at the screen) and a blink was only a 0.1-0.3 spike, never a full-range jump.
So:

* **Blinks** are short upward spikes above a rolling 1.5-s baseline (local
  median), with a threshold set from the person's own noise level (robust SD).
* **Sustained closure** (long blinks, eyes-closed episodes, PERCLOS) uses the
  closure normalised between the person's open level (median) and closed level
  (top of the range). PERCLOS = share of time >= 80% closed (Abe 2023 review;
  validated on research camera systems, not webcams).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import find_peaks, peak_widths

BLINK_ON = 0.5        # normalised closure that starts a closure event
BLINK_OFF = 0.35      # ... and ends it (hysteresis)
PERCLOS_LEVEL = 0.8   # "eyes at least 80% closed"
MAX_BLINK_S = 0.5     # longer closures are "long blinks"
MAX_LONG_BLINK_S = 2.0  # longer still: eyes-closed episode
MAX_FRAME_GAP_S = 0.25  # gaps longer than this (face lost) aren't counted as time
BLINK_BASELINE_S = 1.5  # rolling-median window for the local baseline
BLINK_MIN_THR = 0.07    # smallest spike that can count as a blink
BLINK_K = 2.5           # ... or this many robust SDs of the person's own noise
MIN_BLINK_S = 0.06      # spikes narrower than ~2 frames are noise, not blinks


@dataclass
class ClosureEvent:
    start: float
    end: float
    peak: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def closure_levels(closure: np.ndarray) -> tuple[float, float]:
    """Estimate this person's open and closed levels from a raw closure series."""
    c = np.asarray(closure, dtype=float)
    c = c[np.isfinite(c)]
    if c.size < 10:
        return 0.1, 0.75
    open_level = float(np.median(c))
    closed_level = float(np.percentile(c, 99.0))
    # If there were no full blinks in the window, fall back to a typical closed level.
    closed_level = max(closed_level, open_level + 0.3, 0.45)
    return open_level, min(closed_level, 1.0)


def normalise_closure(closure: np.ndarray, open_level: float, closed_level: float) -> np.ndarray:
    span = max(closed_level - open_level, 1e-3)
    return np.clip((np.asarray(closure, dtype=float) - open_level) / span, 0.0, 1.2)


def _frame_weights(t: np.ndarray) -> np.ndarray:
    """Duration each frame represents (time to next frame), dropping long gaps."""
    if t.size == 0:
        return t
    dt = np.diff(t, append=t[-1] + (np.median(np.diff(t)) if t.size > 1 else 1 / 30))
    dt[dt > MAX_FRAME_GAP_S] = 0.0
    return np.clip(dt, 0.0, None)


def closure_events(t: np.ndarray, cn: np.ndarray) -> list[ClosureEvent]:
    """Hysteresis detection of eye-closure events on a normalised closure series."""
    events: list[ClosureEvent] = []
    in_ev = False
    start = peak = 0.0
    prev_t = None
    for ti, ci in zip(t, cn):
        if prev_t is not None and ti - prev_t > MAX_FRAME_GAP_S and in_ev:
            in_ev = False  # face lost mid-event: drop it
        if not in_ev and ci >= BLINK_ON:
            in_ev, start, peak = True, ti, ci
        elif in_ev:
            peak = max(peak, ci)
            if ci < BLINK_OFF:
                events.append(ClosureEvent(start, ti, peak))
                in_ev = False
        prev_t = ti
    return events


def blink_spikes(t: np.ndarray, closure: np.ndarray) -> list[tuple[float, float]]:
    """Blinks as short upward spikes above a rolling local baseline.

    Returns (peak time s, duration s at half height) for spikes of at most 0.5 s.
    """
    t = np.asarray(t, dtype=float)
    c = np.asarray(closure, dtype=float)
    if t.size < 10:
        return []
    dt = float(np.median(np.diff(t)))
    if dt <= 0:
        return []
    fps = 1.0 / dt
    w = max(3, int(round(BLINK_BASELINE_S * fps)) | 1)
    hp = c - median_filter(c, size=w, mode="nearest")
    mad = float(np.median(np.abs(hp - np.median(hp))))
    thr = max(BLINK_MIN_THR, BLINK_K * 1.4826 * mad)
    peaks, _ = find_peaks(hp, height=thr, prominence=thr, distance=max(1, int(round(0.2 * fps))))
    if peaks.size == 0:
        return []
    widths = peak_widths(hp, peaks, rel_height=0.5)[0] * dt
    return [(float(t[p]), float(wd)) for p, wd in zip(peaks, widths) if MIN_BLINK_S <= wd <= MAX_BLINK_S]


@dataclass
class EyeStats:
    blink_rate: float | None      # blinks / min
    blink_dur: float | None       # mean blink duration, ms
    perclos: float | None         # % of time >=80% closed
    long_blinks: int              # closures of 0.5-2 s
    closed_episodes: int          # closures > 2 s
    covered_s: float              # seconds of face data in the window
    open_level: float
    closed_level: float


def eye_stats(t: np.ndarray, closure: np.ndarray, levels: tuple[float, float] | None = None,
              min_cover_s: float = 20.0) -> EyeStats:
    """Blink rate, mean blink duration and PERCLOS over the given frames.

    ``t`` in seconds (sorted), ``closure`` raw (0..1) eye closure per frame.
    Returns None-valued rates when there is less than ``min_cover_s`` of face data.
    """
    t = np.asarray(t, dtype=float)
    c = np.asarray(closure, dtype=float)
    ok = np.isfinite(t) & np.isfinite(c)
    t, c = t[ok], c[ok]
    if t.size < 2:
        return EyeStats(None, None, None, 0, 0, 0.0, 0.1, 0.75)
    open_l, closed_l = levels or closure_levels(c)
    cn = normalise_closure(c, open_l, closed_l)
    w = _frame_weights(t)
    covered = float(w.sum())
    events = closure_events(t, cn)
    longs = [e for e in events if MAX_BLINK_S < e.duration <= MAX_LONG_BLINK_S]
    closed = [e for e in events if e.duration > MAX_LONG_BLINK_S]
    # Spikes at the edges of a sustained closure aren't separate blinks.
    sustained = [e for e in events if e.duration > MAX_BLINK_S]
    blinks = [(bt, bd) for bt, bd in blink_spikes(t, c)
              if not any(e.start - 0.3 <= bt <= e.end + 0.3 for e in sustained)]
    if covered < min_cover_s:
        return EyeStats(None, None, None, len(longs), len(closed), covered, open_l, closed_l)
    rate = len(blinks) / covered * 60.0
    dur = float(np.mean([bd for _, bd in blinks]) * 1000.0) if blinks else None
    perclos = float((w * (cn >= PERCLOS_LEVEL)).sum() / covered * 100.0)
    return EyeStats(rate, dur, perclos, len(longs), len(closed), covered, open_l, closed_l)


def blink_times(t: np.ndarray, closure: np.ndarray, levels: tuple[float, float] | None = None) -> list[float]:
    """Peak times of normal blinks (used for windowed blink counts)."""
    return [bt for bt, _ in blink_spikes(t, closure)]


def count_sustained(t: np.ndarray, x: np.ndarray, threshold: float, min_s: float,
                    max_s: float = float("inf"), mask: np.ndarray | None = None) -> int:
    """Count episodes where x stays >= threshold for between min_s and max_s seconds.

    Used for yawns (jawOpen high for >=1.5 s while not speaking). ``mask`` False
    frames (e.g. speech) break an episode.
    """
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    on = (x >= threshold)
    if mask is not None:
        on &= np.asarray(mask, dtype=bool)
    n = 0
    start = None
    prev = None
    for ti, oi in zip(t, on):
        if start is not None and prev is not None and ti - prev > MAX_FRAME_GAP_S * 2:
            start = None
        if oi and start is None:
            start = ti
        elif not oi and start is not None:
            if min_s <= prev - start <= max_s:
                n += 1
            start = None
        prev = ti
    if start is not None and prev is not None and min_s <= prev - start <= max_s:
        n += 1
    return n


def count_head_drops(t: np.ndarray, pitch_deg: np.ndarray, threshold_deg: float = 15.0,
                     min_s: float = 0.25, max_s: float = 2.5) -> int:
    """Head drops/nods: pitch leaves the person's typical pose by > threshold and comes back quickly.

    Direction-agnostic (camera placement changes the sign); sustained changes
    (e.g. looking down at a keyboard for a while) are excluded by ``max_s``.
    """
    t = np.asarray(t, dtype=float)
    p = np.asarray(pitch_deg, dtype=float)
    ok = np.isfinite(p)
    if ok.sum() < 10:
        return 0
    t, p = t[ok], p[ok]
    dev = np.abs(p - np.median(p))
    return count_sustained(t, dev, threshold_deg, min_s, max_s)
