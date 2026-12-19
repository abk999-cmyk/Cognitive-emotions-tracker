"""Voice activity, pitch and loudness summaries from per-frame audio features.

The browser runs YIN pitch tracking and an RMS level meter on ~46 ms frames and
sends only ``(t, dBFS, f0 Hz, clarity)`` per frame. No audio is kept anywhere.
Speech is detected here: frames well above the adaptive noise floor, with a
short hangover so syllable gaps don't split an utterance.

Pitch is summarised in semitones (12*log2(f0/100 Hz)), which makes changes
comparable across voices. Evidence for pitch as an arousal cue is weak: it
rises under stress in lab studies but the effect isn't robust after correcting
for publication bias (Veiga 2025). It is one minor input, never a label.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

SPEECH_DB_ABOVE_FLOOR = 10.0
VOICED_CLARITY = 0.6
F0_MIN, F0_MAX = 60.0, 500.0
HANGOVER_S = 0.25
FLOOR_PERCENTILE = 10.0
ABS_SILENCE_DB = -70.0   # never call anything quieter than this speech


def semitones(f0_hz: np.ndarray | float) -> np.ndarray | float:
    return 12.0 * np.log2(np.asarray(f0_hz, dtype=float) / 100.0)


def noise_floor(db: np.ndarray) -> float:
    db = np.asarray(db, dtype=float)
    db = db[np.isfinite(db)]
    if db.size == 0:
        return -90.0
    return float(np.percentile(db, FLOOR_PERCENTILE))


def speech_mask(t: np.ndarray, db: np.ndarray, floor_db: float) -> np.ndarray:
    """Boolean speech mask with a hangover after each loud frame."""
    t = np.asarray(t, dtype=float)
    db = np.asarray(db, dtype=float)
    loud = (db >= floor_db + SPEECH_DB_ABOVE_FLOOR) & (db > ABS_SILENCE_DB)
    mask = loud.copy()
    last_loud = -np.inf
    for i in range(t.size):
        if loud[i]:
            last_loud = t[i]
        elif t[i] - last_loud <= HANGOVER_S:
            mask[i] = True
    return mask


def voiced_mask(f0: np.ndarray, clarity: np.ndarray, speech: np.ndarray) -> np.ndarray:
    f0 = np.asarray(f0, dtype=float)
    clarity = np.asarray(clarity, dtype=float)
    return speech & (clarity >= VOICED_CLARITY) & (f0 >= F0_MIN) & (f0 <= F0_MAX)


def segment_utterances(t: np.ndarray, speech: np.ndarray, min_speech_s: float = 0.8,
                       max_gap_s: float = 0.9) -> list[tuple[float, float]]:
    """Join speech frames into utterances: gaps up to ``max_gap_s`` are pauses inside one."""
    t = np.asarray(t, dtype=float)
    segs: list[list[float]] = []
    for ti, si in zip(t, speech):
        if not si:
            continue
        if segs and ti - segs[-1][1] <= max_gap_s:
            segs[-1][1] = ti
        else:
            segs.append([ti, ti])
    return [(a, b) for a, b in segs if b - a >= min_speech_s]


@dataclass
class VoiceSummary:
    speaking: float              # fraction of the window with speech
    voiced_s: float              # seconds of voiced (pitched) speech
    f0_hz: float | None          # median pitch of voiced speech
    f0_st: float | None          # same, semitones re 100 Hz
    f0_var_st: float | None      # pitch variability (SD, semitones)
    loudness: float | None       # mean dBFS of speech frames
    pause_ratio: float | None    # share of silent time inside utterances
    floor_db: float
    rate: float | None = None    # syllable-like loudness peaks per second of speech (speech-rate proxy)


def speech_rate(t: np.ndarray, db: np.ndarray, speech: np.ndarray, min_speech_s: float = 1.0) -> float | None:
    """Speech-rate proxy: loudness peaks (syllable nuclei) per second of speech.

    Counts local maxima of the dB envelope inside speech with >= 3 dB prominence,
    at least 0.1 s apart. Crude (no phoneme model), but tracks talking faster or slower.
    """
    t = np.asarray(t, dtype=float)
    db = np.asarray(db, dtype=float)
    if t.size < 5:
        return None
    frame_s = float(np.median(np.diff(t)))
    speech_s = float(speech.sum() * frame_s)
    if speech_s < min_speech_s:
        return None
    peaks, _ = find_peaks(db, prominence=3.0, distance=max(1, int(round(0.1 / frame_s))))
    n = int(np.sum(speech[peaks])) if peaks.size else 0
    return n / speech_s


def summarise(t: np.ndarray, db: np.ndarray, f0: np.ndarray, clarity: np.ndarray,
              floor_db: float | None = None, min_voiced_s: float = 0.5) -> VoiceSummary:
    t = np.asarray(t, dtype=float)
    db = np.asarray(db, dtype=float)
    f0 = np.asarray(f0, dtype=float)
    clarity = np.asarray(clarity, dtype=float)
    if t.size < 3:
        return VoiceSummary(0.0, 0.0, None, None, None, None, None, floor_db if floor_db is not None else -90.0, None)
    floor_db = noise_floor(db) if floor_db is None else floor_db
    frame_s = float(np.median(np.diff(t)))
    speech = speech_mask(t, db, floor_db)
    voiced = voiced_mask(f0, clarity, speech)
    span = max(float(t[-1] - t[0]) + frame_s, frame_s)
    speaking = float(speech.sum() * frame_s / span)
    voiced_s = float(voiced.sum() * frame_s)
    f0_hz = f0_st = f0_var = None
    if voiced_s >= min_voiced_s:
        st = semitones(f0[voiced])
        f0_st = float(np.median(st))
        f0_hz = float(100.0 * 2 ** (f0_st / 12.0))
        f0_var = float(np.std(st))
    loud = float(np.mean(db[speech])) if speech.any() else None
    pause = None
    utts = segment_utterances(t, speech, min_speech_s=0.5)
    if utts:
        inside = np.zeros_like(speech)
        for a, b in utts:
            inside |= (t >= a) & (t <= b)
        if inside.sum() > 0:
            pause = float(1.0 - (speech & inside).sum() / inside.sum())
    return VoiceSummary(speaking, voiced_s, f0_hz, f0_st, f0_var, loud, pause, floor_db, speech_rate(t, db, speech))
