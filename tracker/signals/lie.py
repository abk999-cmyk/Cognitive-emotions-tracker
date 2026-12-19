"""The "for fun" lie meter: live Lie / Truth / Unclear probabilities from audio and video cues.

Built to the owner's spec: "simply take the audio video input live
and have a section on screen indicating probability of a lie or truth or
unclear. it doesnt have to be accurate this is just a fun project".

How it works:
1. For the first ~20 s with a face in view it learns the speaker's own
   baseline for each cue (so it works on friends too: "New person" resets it).
2. Each second it takes the last 5 s of cues and z-scores them against that
   baseline. Cues are the classic "nervous liar" folklore plus the few with
   small lab effects (pitch up, lip pressing; DePaulo et al. 2003): pitch,
   hesitation, slow answers (silence before speaking), speech-rate change,
   pitch wobble, loudness change, blink-rate change, gaze aversion, lip
   press, facial tension, fidgeting and webcam pulse.
3. The signed cue z-scores are combined into one score S (standardised, ~N(0,1)
   when nothing unusual is happening) and turned into three probabilities with
   a softmax. "Unclear" wins when S is near zero or signal quality is poor.

It measures "acting different from your baseline", which nerves, effort,
embarrassment or a hard question also cause. Real lie detection from
video/voice sits near chance on new data (Guo 2024: 54-59%).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .baseline import EwmaStat

# key, label, mode, weight, needs
#   mode "up":  higher than baseline reads as lie-ward, lower as truth-ward
#   mode "abs": any change reads as lie-ward (|z| beyond what's typical)
CUES: list[tuple[str, str, str, float, str]] = [
    ("f0_st", "Voice pitch up", "up", 1.0, "voice"),
    ("pause_ratio", "Hesitation / pauses", "up", 0.7, "voice"),
    ("latency", "Slow to answer", "up", 0.6, "voice"),
    ("rate", "Speech-rate change", "abs", 0.5, "voice"),
    ("f0_var_st", "Pitch wobble", "abs", 0.4, "voice"),
    ("loudness", "Loudness change", "abs", 0.3, "voice"),
    ("blink_rate", "Blink-rate change", "abs", 0.6, "face"),
    ("off_screen", "Gaze aversion", "up", 0.6, "face"),
    ("lip_press", "Lip press", "up", 0.6, "face"),
    ("tension", "Facial tension", "up", 0.5, "face"),
    ("head_motion", "Fidgeting", "up", 0.5, "face"),
    ("hr", "Pulse up", "up", 0.8, "pulse"),
]
SD_FLOOR = {"f0_st": 0.6, "pause_ratio": 0.06, "latency": 0.4, "rate": 0.4, "f0_var_st": 0.3, "loudness": 2.0, "blink_rate": 4.0,
            "off_screen": 0.06, "lip_press": 0.03, "tension": 0.04, "head_motion": 0.002, "hr": 3.0}
ABS_EXPECTED = math.sqrt(2.0 / math.pi)  # E|z| for z ~ N(0,1)
CALIBRATION_TICKS = 20
HALF_LIFE_TICKS = 180.0
GAIN = 1.3
UNCLEAR_BIAS = 0.7
SMOOTH = 0.35


def probabilities(score: float | None, quality: float) -> dict[str, float]:
    """Softmax over lie / truth / unclear. score ~N(0,1) under "nothing unusual"."""
    if score is None:
        return {"lie": 0.0, "truth": 0.0, "unclear": 1.0}
    q = max(0.0, min(1.0, quality))
    logits = {"lie": GAIN * score, "truth": -GAIN * score, "unclear": UNCLEAR_BIAS + 2.5 * (1.0 - q)}
    m = max(logits.values())
    ex = {k: math.exp(v - m) for k, v in logits.items()}
    s = sum(ex.values())
    return {k: v / s for k, v in ex.items()}


@dataclass
class LieMeter:
    baseline: dict[str, EwmaStat] = field(default_factory=lambda: {c[0]: EwmaStat(HALF_LIFE_TICKS) for c in CUES})
    ticks: int = 0
    smoothed: dict[str, float] = field(default_factory=lambda: {"lie": 0.0, "truth": 0.0, "unclear": 1.0})

    def reset(self) -> None:
        self.baseline = {c[0]: EwmaStat(HALF_LIFE_TICKS) for c in CUES}
        self.ticks = 0
        self.smoothed = {"lie": 0.0, "truth": 0.0, "unclear": 1.0}

    @property
    def calibrated(self) -> bool:
        return self.ticks >= CALIBRATION_TICKS

    def _z(self, key: str, x: float | None) -> float | None:
        st = self.baseline[key]
        if x is None or not math.isfinite(x) or st.n < 5:
            return None
        return max(-4.0, min(4.0, (x - st.mean) / max(st.sd, SD_FLOOR[key])))

    def score(self, cues: dict[str, float | None], quality: dict[str, float]) -> tuple[float | None, float, list[dict]]:
        """Combine cue z-scores. Returns (score, overall quality 0..1, per-cue breakdown)."""
        num = 0.0
        wsq = 0.0
        w_all = sum(c[3] for c in CUES)
        w_used = 0.0
        breakdown = []
        for key, label, mode, w, needs in CUES:
            z = self._z(key, cues.get(key))
            q = quality.get(needs, 0.0)
            if z is None or q <= 0.05:
                continue
            s = z if mode == "up" else abs(z) - ABS_EXPECTED
            we = w * q
            num += we * s
            wsq += we * we
            w_used += w * q
            breakdown.append({"key": key, "label": label, "z": round(z, 2), "push": round(we * s, 2)})
        if wsq == 0:
            return None, 0.0, []
        breakdown.sort(key=lambda b: -b["push"])
        return num / math.sqrt(wsq), w_used / w_all, breakdown

    def tick(self, cues: dict[str, float | None], quality: dict[str, float]) -> dict:
        """One live update (call once per second with the last ~5 s of cues)."""
        has_face = quality.get("face", 0.0) > 0.3
        if not has_face and quality.get("voice", 0.0) <= 0.05:
            out = self._out("no_signal", None, 0.0, [], probabilities(None, 0.0))
            self.smoothed = out["p"]
            return out
        score, q, breakdown = self.score(cues, quality) if self.calibrated else (None, 0.0, [])
        # Learn the baseline after scoring so the current moment isn't compared to itself.
        for key, *_ in CUES:
            x = cues.get(key)
            if x is not None and math.isfinite(x):
                st = self.baseline[key]
                if st.n >= 5:
                    lim = 4.0 * max(st.sd, SD_FLOOR[key])
                    x = max(st.mean - lim, min(st.mean + lim, x))
                st.update(x)
        if has_face:
            self.ticks += 1
        if not self.calibrated:
            return self._out("calibrating", None, 0.0, [], probabilities(None, 0.0))
        p = probabilities(score, q)
        self.smoothed = {k: (1 - SMOOTH) * self.smoothed[k] + SMOOTH * p[k] for k in p}
        tot = sum(self.smoothed.values())
        self.smoothed = {k: v / tot for k, v in self.smoothed.items()}
        return self._out("live", score, q, breakdown, self.smoothed)

    def reading(self, cues: dict[str, float | None], quality: dict[str, float]) -> dict | None:
        """One-off reading for a finished answer (doesn't touch the baseline or smoothing)."""
        if not self.calibrated:
            return None
        score, q, breakdown = self.score(cues, quality)
        return self._out("answer", score, q, breakdown, probabilities(score, q))

    def _out(self, state, score, q, breakdown, p) -> dict:
        verdict = max(p, key=p.get)
        return {"state": state, "progress": min(1.0, self.ticks / CALIBRATION_TICKS),
                "score": None if score is None else round(score, 2), "quality": round(q, 2),
                "p": {k: round(v, 3) for k, v in p.items()}, "verdict": verdict,
                "cues": breakdown[:6]}
