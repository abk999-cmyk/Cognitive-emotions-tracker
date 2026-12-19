import numpy as np
import pytest

from synth import closure_series, frame_times
from tracker.signals import eyes


def blinks_every(seconds, period, start=1.0, rng=None):
    rng = rng or np.random.default_rng(5)
    out, t = [], start
    while t < seconds - 1:
        out.append(t)
        t += period * rng.uniform(0.7, 1.3)
    return out


def test_blink_rate_and_duration_regular_frames():
    t = frame_times(120, fps=30)
    bt = blinks_every(120, 4.0)              # ~15 blinks/min
    c = closure_series(t, bt, blink_dur=0.15)
    s = eyes.eye_stats(t, c)
    expected = len(bt) / 120 * 60
    assert s.blink_rate == pytest.approx(expected, abs=1.0)
    assert 60 <= s.blink_dur <= 200
    assert s.perclos < 3.0
    assert s.long_blinks == 0 and s.closed_episodes == 0


def test_blinks_survive_irregular_low_frame_rate():
    rng = np.random.default_rng(11)
    t = frame_times(120, fps=18, jitter=0.4, rng=rng)
    bt = blinks_every(120, 3.0, rng=rng)
    c = closure_series(t, bt, blink_dur=0.2, rng=rng)
    s = eyes.eye_stats(t, c)
    assert s.blink_rate == pytest.approx(len(bt) / 120 * 60, rel=0.1)


def test_weak_blendshape_person_is_normalised():
    """Someone whose eyeBlink score only reaches 0.45 when closed still gets blinks counted."""
    t = frame_times(90, fps=30)
    bt = blinks_every(90, 5.0)
    c = closure_series(t, bt, open_level=0.15, closed_level=0.45, noise=0.015)
    s = eyes.eye_stats(t, c)
    assert s.blink_rate == pytest.approx(len(bt) / 90 * 60, abs=1.0)


def test_perclos_counts_sustained_closure():
    t = frame_times(60, fps=30)
    bt = blinks_every(60, 4.0)
    closures = [(10.0, 1.0), (25.0, 1.2), (40.0, 3.0)]   # 5.2 s of closure out of 60 s (~8.7%)
    c = closure_series(t, bt, closures=closures)
    s = eyes.eye_stats(t, c)
    assert s.perclos == pytest.approx(5.2 / 60 * 100, abs=2.0)
    assert s.long_blinks == 2
    assert s.closed_episodes == 1


def test_no_face_data_returns_none():
    t = frame_times(10, fps=30)
    c = closure_series(t, [2.0])
    s = eyes.eye_stats(t, c)          # only 10 s < 20 s minimum
    assert s.blink_rate is None and s.perclos is None


def test_gap_in_face_data_not_counted_as_time():
    t1 = frame_times(30, fps=30)
    t2 = frame_times(30, fps=30, t0=90.0)    # 60 s gap (face lost)
    t = np.concatenate([t1, t2])
    bt = blinks_every(30, 3.0) + [90 + b for b in blinks_every(30, 3.0)]
    c = closure_series(t, bt)
    s = eyes.eye_stats(t, c)
    assert s.covered_s == pytest.approx(60, abs=1)
    assert s.blink_rate == pytest.approx(len(bt), abs=1.5)   # len(bt) blinks over 1 min of data


def test_yawn_counting_respects_speech_mask():
    t = frame_times(60, fps=30)
    jaw = np.full(t.size, 0.05)
    for a in (10, 30, 45):
        jaw[(t >= a) & (t <= a + 3)] = 0.7
    speaking = (t >= 44) & (t <= 49)        # third "yawn" is actually talking
    assert eyes.count_sustained(t, jaw, 0.5, 1.5, 8.0) == 3
    assert eyes.count_sustained(t, jaw, 0.5, 1.5, 8.0, ~speaking) == 2


def test_head_drops():
    t = frame_times(60, fps=30)
    pitch = np.random.default_rng(3).normal(0, 1.5, t.size)
    for a in (12, 30):
        pitch[(t >= a) & (t <= a + 0.8)] += 22    # quick drops
    pitch[(t >= 40) & (t <= 48)] += 25            # looking down at keyboard for 8 s: not a nod
    assert eyes.count_head_drops(t, pitch) == 2


def test_real_webcam_style_blinks_small_spikes_on_a_high_baseline():
    """Shaped like real laptop-camera data from the first live test: eye closure resting
    around 0.5 with slow drift and noise, and blinks as only 0.12-0.25 spikes."""
    rng = np.random.default_rng(21)
    t = frame_times(120, fps=30)
    drift = 0.49 + 0.06 * np.sin(2 * np.pi * t / 37.0)
    c = drift + rng.normal(0, 0.025, t.size)
    bt = blinks_every(120, 5.0, rng=rng)                # ~12/min
    for b in bt:
        amp = rng.uniform(0.12, 0.25)
        c += amp * np.clip(1 - np.abs(t - b) / 0.12, 0, 1)
    s = eyes.eye_stats(t, c)
    assert s.blink_rate == pytest.approx(len(bt) / 2, abs=2.0)
    assert s.closed_episodes == 0 and s.perclos < 2
