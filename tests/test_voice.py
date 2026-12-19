import numpy as np
import pytest

from synth import audio_frames
from tracker.signals import voice


def arrays(frames):
    return (np.array([f["t"] / 1000 for f in frames]), np.array([f["db"] for f in frames]),
            np.array([f["f0"] for f in frames]), np.array([f["cl"] for f in frames]))


def test_speaking_fraction_pitch_and_loudness():
    t = np.arange(0, 10, 0.046)
    speech = (t % 4) < 2                       # on 0-2, 4-6, 8-10 s: 60% of the time
    s = voice.summarise(*arrays(audio_frames(t, speech, f0=180.0)))
    assert s.speaking == pytest.approx(0.6, abs=0.07)   # + a 0.25 s hangover after each stretch
    assert s.f0_hz == pytest.approx(180, rel=0.02)
    assert s.f0_st == pytest.approx(12 * np.log2(1.8), abs=0.1)
    assert s.loudness == pytest.approx(-30, abs=4)


def test_silence_has_no_pitch():
    t = np.arange(0, 10, 0.046)
    s = voice.summarise(*arrays(audio_frames(t, np.zeros(t.size, bool))))
    assert s.speaking < 0.05
    assert s.f0_hz is None and s.loudness is None


def test_utterance_segmentation_joins_short_pauses():
    t = np.arange(0, 12, 0.05)
    speech = ((t > 1) & (t < 3)) | ((t > 3.5) & (t < 5)) | ((t > 8) & (t < 10))
    segs = voice.segment_utterances(t, speech)
    assert len(segs) == 2
    assert segs[0][0] == pytest.approx(1.0, abs=0.06) and segs[0][1] == pytest.approx(5.0, abs=0.06)


def test_pause_ratio_rises_with_hesitation():
    t = np.arange(0, 10, 0.046)
    fluent = (t > 1) & (t < 8)
    halting = fluent & ~(((t > 2) & (t < 2.7)) | ((t > 4) & (t < 4.8)) | ((t > 6) & (t < 6.7)))
    a = voice.summarise(*arrays(audio_frames(t, fluent)))
    b = voice.summarise(*arrays(audio_frames(t, halting)))
    assert b.pause_ratio > a.pause_ratio + 0.1


def syllable_db(t, rate_hz, speech):
    """dB envelope with one loudness peak per syllable while speaking."""
    db = np.full(t.size, -62.0)
    db[speech] = -34 + 6 * np.abs(np.sin(np.pi * rate_hz * t[speech]))
    return db


def test_speech_rate_proxy_tracks_syllable_rate():
    t = np.arange(0, 8, 0.023)
    speech = (t > 0.5) & (t < 7.5)
    slow = voice.speech_rate(t, syllable_db(t, 3.0, speech), speech)
    fast = voice.speech_rate(t, syllable_db(t, 5.5, speech), speech)
    assert slow == pytest.approx(3.0, abs=0.6)
    assert fast == pytest.approx(5.5, abs=0.8)
    assert voice.speech_rate(t, syllable_db(t, 4, speech), np.zeros(t.size, bool)) is None
