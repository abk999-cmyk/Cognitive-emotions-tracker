"""Personal baselines and z-scoring.

Every estimate in the app is "you now vs your usual". Each feature keeps two
exponentially weighted running statistics:

* ``long``    - your personal baseline across sessions (half-life of hours of
                tracked data). Persisted in SQLite.
* ``session`` - this session only (half-life of minutes), reset each session.

z-scores use the long baseline once it has seen enough data, otherwise the
current session's baseline (so the first minutes of each new session double as
calibration). Before either is ready the feature reports ``None`` and the UI
says "learning your baseline".
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class EwmaStat:
    """Exponentially weighted mean/variance with bias-corrected warm-up.

    ``half_life`` is in samples (one sample per tick). During warm-up
    (n < half-life-equivalent) it behaves like a plain running mean so early
    values are not dominated by the initial zero state.
    """

    half_life: float
    mean: float = 0.0
    var: float = 0.0
    n: float = 0.0  # total weight seen (used for "is the baseline ready yet")

    def update(self, x: float, weight: float = 1.0) -> None:
        if x is None or not math.isfinite(x) or weight <= 0:
            return
        self.n += weight
        # Plain running mean while young (weight/n), EWMA once older than the half-life.
        a = min(1.0, max(1.0 - 2.0 ** (-weight / self.half_life), weight / self.n))
        d = x - self.mean
        self.mean += a * d
        self.var = (1.0 - a) * (self.var + a * d * d)

    @property
    def sd(self) -> float:
        return math.sqrt(max(self.var, 0.0))

    def to_dict(self) -> dict:
        return {"half_life": self.half_life, "mean": self.mean, "var": self.var, "n": self.n}

    @classmethod
    def from_dict(cls, d: dict) -> "EwmaStat":
        return cls(half_life=float(d["half_life"]), mean=float(d["mean"]), var=float(d["var"]), n=float(d["n"]))


@dataclass
class FeatureSpec:
    name: str
    sd_floor: float          # minimum SD so tiny variance can't explode z
    min_long: int = 900      # samples (s) before the long baseline is trusted (15 min)
    min_session: int = 60    # samples before the session baseline is trusted (1 min)


# sd floors are in the feature's own units.
FEATURES: dict[str, FeatureSpec] = {f.name: f for f in [
    FeatureSpec("hr", 3.0),             # bpm (webcam pulse)
    FeatureSpec("blink_rate", 2.0),     # blinks/min
    FeatureSpec("perclos", 1.0),        # % of time eyes >=80% closed
    FeatureSpec("blink_dur", 20.0),     # ms
    FeatureSpec("long_blinks", 0.5),    # per 5 min
    FeatureSpec("yawns", 0.3),          # per 5 min
    FeatureSpec("nods", 0.3),           # per 5 min
    FeatureSpec("head_motion", 0.002),  # normalised displacement per frame
    FeatureSpec("off_screen", 0.03),    # fraction of time looking away
    FeatureSpec("smile", 0.03),
    FeatureSpec("cheek", 0.03),
    FeatureSpec("brow_lower", 0.03),
    FeatureSpec("brow_raise", 0.03),
    FeatureSpec("lip_press", 0.03),
    FeatureSpec("frown", 0.02),
    FeatureSpec("sneer", 0.02),
    FeatureSpec("squint", 0.03),
    FeatureSpec("jaw_open", 0.03),
    FeatureSpec("f0_st", 0.5, min_long=300, min_session=20),       # semitones; only speech ticks count
    FeatureSpec("f0_var_st", 0.3, min_long=300, min_session=20),
    FeatureSpec("loudness", 1.5, min_long=300, min_session=20),    # dBFS of speech frames
    FeatureSpec("pause_ratio", 0.05, min_long=300, min_session=20),
    FeatureSpec("keys_pm", 5.0),
    FeatureSpec("clicks_pm", 2.0),
    FeatureSpec("reaction_ms", 15.0, min_long=3, min_session=1),   # one sample per reaction test
]}

LONG_HALF_LIFE = 4 * 3600.0   # 4 hours of tracked data
SESSION_HALF_LIFE = 15 * 60.0  # 15 minutes
Z_CLIP = 4.0


class PersonalBaseline:
    """Long + session baselines for every feature in ``FEATURES``."""

    def __init__(self, specs: dict[str, FeatureSpec] | None = None):
        self.specs = specs or FEATURES
        self.long: dict[str, EwmaStat] = {k: EwmaStat(LONG_HALF_LIFE) for k in self.specs}
        self.session: dict[str, EwmaStat] = {k: EwmaStat(SESSION_HALF_LIFE) for k in self.specs}

    # ---- lifecycle -------------------------------------------------------
    def new_session(self) -> None:
        self.session = {k: EwmaStat(SESSION_HALF_LIFE) for k in self.specs}

    def reset(self) -> None:
        self.long = {k: EwmaStat(LONG_HALF_LIFE) for k in self.specs}
        self.new_session()

    # ---- reference selection --------------------------------------------
    def reference(self, key: str) -> tuple[EwmaStat | None, str]:
        spec = self.specs[key]
        lg, ss = self.long[key], self.session[key]
        if lg.n >= spec.min_long:
            return lg, "personal"
        if ss.n >= spec.min_session:
            return ss, "session"
        return None, "learning"

    def maturity(self, key: str) -> float:
        """0..1: how established the baseline for this feature is."""
        spec = self.specs[key]
        return max(min(1.0, self.long[key].n / spec.min_long),
                   0.6 * min(1.0, self.session[key].n / spec.min_session))

    def z(self, key: str, x: float | None) -> float | None:
        if x is None or key not in self.specs or not math.isfinite(x):
            return None
        ref, _ = self.reference(key)
        if ref is None:
            return None
        sd = max(ref.sd, self.specs[key].sd_floor)
        return max(-Z_CLIP, min(Z_CLIP, (x - ref.mean) / sd))

    # ---- learning ---------------------------------------------------------
    def update(self, key: str, x: float | None, weight: float = 1.0) -> None:
        if x is None or key not in self.specs or not math.isfinite(x):
            return
        # Winsorise against the current reference so one artefact can't drag the baseline.
        ref, _ = self.reference(key)
        if ref is not None:
            sd = max(ref.sd, self.specs[key].sd_floor)
            x = max(ref.mean - Z_CLIP * sd, min(ref.mean + Z_CLIP * sd, x))
        self.long[key].update(x, weight)
        self.session[key].update(x, weight)

    def seed(self, key: str, values: list[float]) -> None:
        """Seed the long baseline from a calibration recording (e.g. 2 min calm)."""
        vals = [v for v in values if v is not None and math.isfinite(v)]
        if len(vals) < 5 or key not in self.specs:
            return
        m = sum(vals) / len(vals)
        v = sum((x - m) ** 2 for x in vals) / (len(vals) - 1)
        lg = self.long[key]
        spec = self.specs[key]
        if lg.n >= spec.min_long:
            lg.mean = 0.5 * lg.mean + 0.5 * m
            lg.var = max(lg.var, v)
        else:
            lg.mean, lg.var = m, max(v, spec.sd_floor ** 2)
            lg.n = float(spec.min_long)

    # ---- persistence ------------------------------------------------------
    def to_dict(self) -> dict:
        return {k: s.to_dict() for k, s in self.long.items()}

    def load_dict(self, d: dict) -> None:
        for k, v in d.items():
            if k in self.long:
                try:
                    self.long[k] = EwmaStat.from_dict(v)
                except (KeyError, TypeError, ValueError):
                    pass
