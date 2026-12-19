"""Synthetic signals for the tests (and the end-to-end fixtures)."""

from __future__ import annotations

import numpy as np

# Pulsatile signature of blood volume in normalised R, G, B (de Haan & van Leest 2014, approx.)
PBV = np.array([0.33, 0.77, 0.53])
SKIN = np.array([182.0, 128.0, 106.0])


def frame_times(seconds: float, fps: float = 30.0, jitter: float = 0.0, rng=None, t0: float = 0.0) -> np.ndarray:
    rng = rng or np.random.default_rng(0)
    n = int(seconds * fps)
    t = t0 + np.arange(n) / fps
    if jitter:
        t = t + rng.uniform(-jitter, jitter, n) / fps
        t.sort()
    return t


def closure_series(t: np.ndarray, blink_times: list[float], blink_dur: float = 0.15, open_level: float = 0.08,
                   closed_level: float = 0.8, noise: float = 0.02, closures: list[tuple[float, float]] = (),
                   rng=None) -> np.ndarray:
    """Raw eye-closure (blendshape-like) series with triangular blinks and sustained closures."""
    rng = rng or np.random.default_rng(1)
    c = np.full(t.size, open_level) + rng.normal(0, noise, t.size)
    for b in blink_times:
        x = 1.0 - np.abs(t - (b + blink_dur / 2)) / (blink_dur / 2)
        c = np.maximum(c, open_level + (closed_level - open_level) * np.clip(x * 1.6, 0, 1))
    for a, d in closures:
        m = (t >= a) & (t <= a + d)
        c[m] = closed_level + rng.normal(0, noise, m.sum())
    return np.clip(c, 0, 1)


def skin_video(t: np.ndarray, bpm: float, amp: float = 0.006, size: int = 32, noise_sd: float = 3.0,
               drift: float = 0.03, rng=None) -> np.ndarray:
    """(N, size, size, 3) uint8 frames of a skin patch with a blood-volume pulse."""
    rng = rng or np.random.default_rng(2)
    f = bpm / 60.0
    pulse = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t + 0.6)
    light = 1.0 + drift * np.sin(2 * np.pi * 0.07 * t)            # slow illumination change
    frames = np.empty((t.size, size, size, 3), dtype=np.uint8)
    yy, xx = np.mgrid[0:size, 0:size]
    shade = 1.0 - 0.15 * ((xx - size / 2) ** 2 + (yy - size / 2) ** 2) / (size / 2) ** 2
    for i in range(t.size):
        col = SKIN * light[i] * (1.0 + amp * PBV / PBV.mean() * pulse[i])
        img = shade[..., None] * col[None, None, :] + rng.normal(0, noise_sd, (size, size, 3))
        frames[i] = np.clip(img, 0, 255).astype(np.uint8)
    return frames


def roi_means(frames: np.ndarray) -> np.ndarray:
    """What the browser sends: mean R, G, B of the skin region per frame."""
    return frames.reshape(frames.shape[0], -1, 3).mean(axis=1)


def face_frames(t: np.ndarray, closure: np.ndarray | None = None, present: np.ndarray | None = None,
                rgb: np.ndarray | None = None, **cols) -> list[dict]:
    """Browser-style face feature frames (t in ms)."""
    out = []
    n = t.size
    closure = np.full(n, 0.08) if closure is None else closure
    present = np.ones(n, dtype=bool) if present is None else present
    for i in range(n):
        if not present[i]:
            out.append({"t": t[i] * 1000.0, "f": 0})
            continue
        fr = {"t": t[i] * 1000.0, "f": 1, "bl": closure[i], "br": closure[i], "jo": 0.02, "sm": 0.05, "cs": 0.05,
              "bd": 0.05, "bi": 0.05, "lp": 0.05, "fr": 0.01, "sn": 0.01, "sq": 0.1, "yaw": 0.0, "pit": 0.0,
              "rol": 0.0, "gh": 0.0, "gv": 0.0, "mo": 0.001}
        if rgb is not None:
            fr["r"], fr["g"], fr["b"] = (float(v) for v in rgb[i])
        for k, v in cols.items():
            fr[k] = float(v[i]) if hasattr(v, "__len__") else v
        out.append(fr)
    return out


def audio_frames(t: np.ndarray, speech: np.ndarray, f0: float | np.ndarray = 150.0, speech_db: float = -30.0,
                 floor_db: float = -62.0, rng=None) -> list[dict]:
    rng = rng or np.random.default_rng(3)
    f0 = np.broadcast_to(np.asarray(f0, dtype=float), t.shape)
    out = []
    for i in range(t.size):
        if speech[i]:
            out.append({"t": t[i] * 1000.0, "db": speech_db + rng.normal(0, 2), "f0": f0[i] * (1 + rng.normal(0, 0.01)),
                        "cl": 0.9})
        else:
            out.append({"t": t[i] * 1000.0, "db": floor_db + rng.normal(0, 1.5), "f0": 0.0, "cl": 0.1})
    return out
