import numpy as np
import pytest

from tracker.signals.baseline import EwmaStat, FeatureSpec, PersonalBaseline


def test_ewma_learns_mean_and_sd():
    rng = np.random.default_rng(0)
    st = EwmaStat(half_life=600)
    for x in rng.normal(70, 4, 3000):
        st.update(x)
    assert st.mean == pytest.approx(70, abs=0.6)
    assert st.sd == pytest.approx(4, rel=0.15)


def test_ewma_early_samples_are_a_plain_mean():
    st = EwmaStat(half_life=10_000)
    for x in (60, 70, 80):
        st.update(x)
    assert st.mean == pytest.approx(70)
    assert st.n == 3


def test_ewma_tracks_a_level_shift_at_its_half_life():
    st = EwmaStat(half_life=100)
    for _ in range(2000):
        st.update(0.0)
    for _ in range(100):
        st.update(10.0)
    assert st.mean == pytest.approx(5.0, abs=0.3)   # halfway after one half-life


def specs():
    return {"hr": FeatureSpec("hr", sd_floor=1.0, min_long=600, min_session=60)}


def test_z_score_uses_session_then_personal_baseline():
    rng = np.random.default_rng(1)
    b = PersonalBaseline(specs())
    assert b.z("hr", 80) is None                       # nothing learned yet
    first = rng.normal(70, 5, 100)
    for x in first:
        b.update("hr", x)
    assert b.reference("hr")[1] == "session"
    # While young, the baseline is exactly the sample mean/SD of what it has seen.
    assert b.z("hr", 80) == pytest.approx((80 - first.mean()) / first.std(), rel=1e-6)
    for x in rng.normal(70, 5, 600):
        b.update("hr", x)
    assert b.reference("hr")[1] == "personal"
    assert b.z("hr", 60) == pytest.approx(-2.0, abs=0.4)
    assert b.z("hr", 70) == pytest.approx(0.0, abs=0.3)


def test_new_session_keeps_personal_baseline():
    b = PersonalBaseline(specs())
    for x in np.random.default_rng(2).normal(65, 3, 700):
        b.update("hr", x)
    b.new_session()
    assert b.reference("hr")[1] == "personal"
    assert b.session["hr"].n == 0


def test_sd_floor_and_clipping():
    b = PersonalBaseline(specs())
    for _ in range(100):
        b.update("hr", 70.0)                       # zero variance
    assert b.z("hr", 71.0) == pytest.approx(1.0)  # sd floor = 1 bpm
    assert b.z("hr", 200.0) == 4.0                # clipped


def test_artefacts_are_winsorised():
    b = PersonalBaseline(specs())
    rng = np.random.default_rng(3)
    for x in rng.normal(70, 3, 200):
        b.update("hr", x)
    before = b.session["hr"].mean
    b.update("hr", 400.0)                          # a glitch
    assert b.session["hr"].mean - before < 0.3


def test_seed_from_calm_recording_makes_baseline_ready():
    b = PersonalBaseline(specs())
    b.seed("hr", list(np.random.default_rng(4).normal(62, 2, 120)))
    ref, kind = b.reference("hr")
    assert kind == "personal" and ref.mean == pytest.approx(62, abs=0.6)


def test_persistence_round_trip():
    b = PersonalBaseline(specs())
    for x in (60, 62, 64):
        b.update("hr", x)
    c = PersonalBaseline(specs())
    c.load_dict(b.to_dict())
    assert c.long["hr"].mean == pytest.approx(b.long["hr"].mean)
    assert c.long["hr"].n == 3
