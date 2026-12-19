import numpy as np
import pytest

from synth import SKIN, frame_times, roi_means, skin_video
from tracker.signals import rppg


@pytest.mark.parametrize("bpm", [52, 72, 95, 128])
def test_pos_recovers_heart_rate_from_synthetic_pulsing_face_video(bpm):
    rng = np.random.default_rng(bpm)
    t = frame_times(12, fps=30, jitter=0.3, rng=rng)
    frames = skin_video(t, bpm, rng=rng)
    est = rppg.estimate_pulse(t, roi_means(frames))
    assert est.bpm == pytest.approx(bpm, abs=3.0)
    assert est.quality > 0.8


def test_low_frame_rate_browser_still_works():
    rng = np.random.default_rng(7)
    t = frame_times(12, fps=15, jitter=0.4, rng=rng)
    est = rppg.estimate_pulse(t, roi_means(skin_video(t, 80, rng=rng)))
    assert est.bpm == pytest.approx(80, abs=3.0)


def test_noise_only_video_is_flagged_low_quality():
    rng = np.random.default_rng(9)
    t = frame_times(12, fps=30)
    frames = skin_video(t, 70, amp=0.0, rng=rng)       # no pulse at all
    est = rppg.estimate_pulse(t, roi_means(frames))
    assert est.quality < 0.5


def test_pos_ignores_pure_brightness_flicker():
    """POS projects out the intensity direction: a brightness change of all channels
    together (e.g. a monitor flicker) must not look like a pulse."""
    t = np.arange(0, 10, 1 / 30)
    flicker = 1 + 0.05 * np.sin(2 * np.pi * 1.3 * t)
    rgb = SKIN[None, :] * flicker[:, None]
    h = rppg.pos(rgb)
    assert np.abs(h).max() < 1e-9


def test_needs_enough_signal():
    t = frame_times(3, fps=30)
    est = rppg.estimate_pulse(t, roi_means(skin_video(t, 70)))
    assert est.bpm is None and est.quality == 0.0


def test_uses_latest_continuous_stretch_after_face_loss():
    rng = np.random.default_rng(4)
    t1 = frame_times(8, fps=30)
    t2 = frame_times(10, fps=30, t0=20.0)
    rgb = np.concatenate([roi_means(skin_video(t1, 120, rng=rng)), roi_means(skin_video(t2, 65, rng=rng))])
    est = rppg.estimate_pulse(np.concatenate([t1, t2]), rgb)
    assert est.bpm == pytest.approx(65, abs=3.0)
    assert est.seconds == pytest.approx(10, abs=0.2)
