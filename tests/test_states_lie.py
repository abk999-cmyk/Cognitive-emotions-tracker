import numpy as np
import pytest

from tracker.signals import lie as liemod
from tracker.signals.lie import LieMeter, probabilities
from tracker.signals.states import all_estimates, z_to_value


def run(zs, quality=None, maturity=None, face=1.0, off=0.0):
    return all_estimates(zs, quality or {}, maturity or {}, face, off)


def test_value_scale_50_is_usual():
    assert z_to_value(0) == 50
    assert z_to_value(2) == pytest.approx(88.1, abs=0.1)


def test_arousal_rises_with_pulse_and_pitch():
    e = run({"hr": 2.0, "f0_st": 2.0, "head_motion": 1.5})
    assert e["arousal"]["level"] in ("elevated", "high")
    assert e["arousal"]["value"] > 80
    assert e["arousal"]["contributors"][0]["key"] in ("hr", "f0_st")


def test_missing_signals_lower_confidence_not_value():
    full = run({"hr": 1.0, "f0_st": 1.0, "loudness": 1.0, "head_motion": 1.0, "blink_rate": 1.0,
                "brow_lower": 1.0, "keys_pm": 1.0})
    sparse = run({"head_motion": 1.0})
    assert full["arousal"]["z"] == pytest.approx(sparse["arousal"]["z"])
    assert sparse["arousal"]["confidence"] < 0.2 < full["arousal"]["confidence"]


def test_low_quality_pulse_counts_less():
    a = run({"hr": 3.0, "head_motion": 0.0}, quality={"hr": 1.0})
    b = run({"hr": 3.0, "head_motion": 0.0}, quality={"hr": 0.2})
    assert a["arousal"]["z"] > b["arousal"]["z"]


def test_no_signal_reports_learning_or_none():
    e = run({}, face=None)
    assert e["arousal"]["value"] is None and e["arousal"]["level"] == "no signal"
    assert e["emotion"]["label"] == "Not enough signal"


def test_fatigue_from_perclos_and_long_blinks():
    e = run({"perclos": 2.5, "long_blinks": 2.0, "yawns": 1.5})
    assert e["fatigue"]["level"] == "high"
    assert e["emotion"]["label"] == "Tired"


def test_effort_is_blink_suppression_and_steady_gaze():
    e = run({"blink_rate": -1.8, "off_screen": -1.0, "head_motion": -1.0, "keys_pm": 1.5})
    assert e["effort"]["level"] in ("elevated", "high")


@pytest.mark.parametrize("zs,label", [
    ({"hr": 2, "f0_st": 2, "smile": -1, "brow_lower": 0.5, "frown": 1.5}, "Tense / stressed-looking"),
    ({"hr": 2, "f0_st": 2, "brow_lower": 2.5, "lip_press": 2}, "Frustrated-looking"),
    ({"hr": 2, "f0_st": 2, "smile": 2.5, "cheek": 2}, "Excited / animated"),
    ({"hr": -0.5, "smile": 2, "cheek": 1.5}, "Content / calm"),
    ({"hr": -1.5, "f0_st": -1.5, "head_motion": -1, "frown": 1.5, "smile": -1}, "Low / flat"),
    ({"hr": 0.1, "smile": 0.1}, "Neutral / steady"),
])
def test_emotion_readout_quadrants(zs, label):
    assert run(zs)["emotion"]["label"] == label


def test_attention_is_absolute_share_on_screen():
    assert run({}, face=1.0, off=0.0)["attention"]["value"] == pytest.approx(100)
    e = run({}, face=0.5, off=0.5)
    assert e["attention"]["value"] == pytest.approx(25)
    assert e["attention"]["level"] == "away"


# ---------------------------------------------------------------- lie meter

def test_probabilities_sum_to_one_and_unclear_when_neutral():
    p = probabilities(0.0, 1.0)
    assert sum(p.values()) == pytest.approx(1.0)
    assert p["unclear"] > p["lie"] == pytest.approx(p["truth"])
    assert probabilities(2.0, 1.0)["lie"] > 0.8
    assert probabilities(-2.0, 1.0)["truth"] > 0.8
    assert probabilities(2.0, 0.1)["unclear"] > probabilities(2.0, 1.0)["unclear"]


NEUTRAL = {"f0_st": 5.0, "pause_ratio": 0.15, "f0_var_st": 1.5, "loudness": -32.0, "blink_rate": 18.0,
           "off_screen": 0.1, "lip_press": 0.08, "tension": 0.15, "head_motion": 0.003, "hr": 72.0}
FULL_Q = {"face": 1.0, "voice": 1.0, "pulse": 1.0}


def calibrated_meter(rng):
    m = LieMeter()
    for _ in range(liemod.CALIBRATION_TICKS + 10):
        m.tick(jitter(NEUTRAL, rng), FULL_Q)
    return m


def jitter(cues, rng, scale=0.05):
    return {k: v * (1 + rng.normal(0, scale)) if v else v for k, v in cues.items()}


def test_lie_meter_calibrates_first():
    m = LieMeter()
    out = m.tick(NEUTRAL, FULL_Q)
    assert out["state"] == "calibrating" and out["p"]["unclear"] == 1.0


def test_lie_meter_neutral_reads_unclear():
    rng = np.random.default_rng(0)
    m = calibrated_meter(rng)
    outs = [m.tick(jitter(NEUTRAL, rng), FULL_Q) for _ in range(20)]
    assert np.mean([o["p"]["unclear"] for o in outs]) > 0.4
    assert all(o["state"] == "live" for o in outs)


def test_lie_meter_nervous_cues_read_lie():
    rng = np.random.default_rng(1)
    m = calibrated_meter(rng)
    nervous = dict(NEUTRAL, f0_st=7.5, pause_ratio=0.4, lip_press=0.25, off_screen=0.5, hr=88.0, head_motion=0.009)
    outs = [m.tick(jitter(nervous, rng, 0.02), FULL_Q) for _ in range(6)]
    assert outs[-1]["verdict"] == "lie"
    assert outs[-1]["p"]["lie"] > 0.6
    assert {c["key"] for c in outs[-1]["cues"][:3]} & {"f0_st", "pause_ratio", "off_screen", "hr", "lip_press"}


def test_lie_meter_relaxed_cues_read_truth():
    rng = np.random.default_rng(2)
    m = calibrated_meter(rng)
    calm = dict(NEUTRAL, f0_st=3.0, pause_ratio=0.02, lip_press=0.0, off_screen=0.0, hr=64.0, head_motion=0.001,
                tension=0.05)
    outs = [m.tick(jitter(calm, rng, 0.02), FULL_Q) for _ in range(6)]
    assert outs[-1]["verdict"] == "truth"


def test_lie_meter_without_face_or_voice_says_no_signal():
    m = LieMeter()
    out = m.tick({}, {"face": 0.0, "voice": 0.0, "pulse": 0.0})
    assert out["state"] == "no_signal" and out["verdict"] == "unclear"


def test_answer_reading_does_not_move_baseline():
    rng = np.random.default_rng(3)
    m = calibrated_meter(rng)
    before = m.baseline["f0_st"].mean
    r = m.reading(dict(NEUTRAL, f0_st=9.0), FULL_Q)
    assert r["state"] == "answer" and r["p"]["lie"] > r["p"]["truth"]
    assert m.baseline["f0_st"].mean == before


def test_reset_for_a_new_person():
    rng = np.random.default_rng(4)
    m = calibrated_meter(rng)
    m.reset()
    assert not m.calibrated and m.baseline["f0_st"].n == 0


def test_slow_answers_and_rate_change_push_toward_lie():
    rng = np.random.default_rng(5)
    m = LieMeter()
    base = dict(NEUTRAL, latency=1.2, rate=4.0)
    for _ in range(liemod.CALIBRATION_TICKS + 15):
        m.tick(jitter(base, rng), FULL_Q)
    slow = dict(base, latency=4.5, rate=2.5)
    r = m.reading(slow, FULL_Q)
    keys = [c["key"] for c in r["cues"][:2]]
    assert "latency" in keys and r["p"]["lie"] > r["p"]["truth"]


def test_measured_but_baseline_not_ready_says_learning():
    e = all_estimates({}, {}, {}, 1.0, 0.0, present={"blink_rate", "smile"})
    assert e["effort"]["level"] == "learning"
    assert e["valence"]["level"] == "learning"
    assert all_estimates({}, {}, {}, None, None, present=set())["effort"]["level"] == "no signal"


def test_smoother_damps_cues_that_come_and_go():
    from tracker.signals.states import EstimateSmoother
    sm = EstimateSmoother()
    vals = []
    for i in range(30):                         # voice cue on/off every 3 s
        zs = {"head_motion": 0.0, "f0_st": 2.0 if (i // 3) % 2 == 0 else None}
        vals.append(all_estimates(zs, {}, {}, 1.0, 0.0, smoother=sm)["arousal"]["z"])
    raw = [all_estimates({"head_motion": 0.0, "f0_st": 2.0 if (i // 3) % 2 == 0 else None}, {}, {}, 1.0, 0.0)["arousal"]["z"]
           for i in range(30)]
    jump = lambda xs: max(abs(a - b) for a, b in zip(xs[10:], xs[11:]))
    assert jump(vals) < 0.5 * jump(raw)
