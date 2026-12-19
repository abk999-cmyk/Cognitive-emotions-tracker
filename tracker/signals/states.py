"""State estimates: each a weighted combination of z-scores vs your own baseline.

Every estimate returns a 0-100 value where 50 means "your usual", a level word,
a confidence (how many of its signals are present, their quality, and how
established your baseline is), and the list of contributors so the UI can show
*why*. The weights are hand-set from the evidence summary in
``outputs/measurement-options.md``; nothing here is a validated classifier.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# (feature, sign, weight). sign=+1: higher than usual pushes the estimate up.
AROUSAL = [("hr", +1, 1.0), ("f0_st", +1, 0.5), ("loudness", +1, 0.3),
           ("head_motion", +1, 0.4), ("blink_rate", +1, 0.3), ("brow_lower", +1, 0.2),
           ("keys_pm", +1, 0.2)]
EFFORT = [("blink_rate", -1, 0.7), ("off_screen", -1, 0.6), ("head_motion", -1, 0.4),
          ("keys_pm", +1, 0.5), ("hr", +1, 0.3), ("brow_lower", +1, 0.3)]
FATIGUE = [("perclos", +1, 1.0), ("long_blinks", +1, 0.7), ("blink_dur", +1, 0.5),
           ("yawns", +1, 0.6), ("nods", +1, 0.6), ("reaction_ms", +1, 1.0)]
VALENCE_POS = [("smile", +1, 1.0), ("cheek", +1, 0.5)]
VALENCE_NEG = [("brow_lower", +1, 0.7), ("lip_press", +1, 0.5), ("frown", +1, 0.6),
               ("sneer", +1, 0.4), ("squint", +1, 0.2)]

LABELS = {
    "hr": "Pulse (webcam)", "f0_st": "Voice pitch", "loudness": "Voice loudness",
    "head_motion": "Head movement", "blink_rate": "Blink rate", "brow_lower": "Brow lowering",
    "keys_pm": "Typing", "off_screen": "Looking away", "perclos": "Eye closure (PERCLOS)",
    "long_blinks": "Long blinks", "blink_dur": "Blink duration", "yawns": "Yawns",
    "nods": "Head drops", "reaction_ms": "Reaction time", "smile": "Smile (AU12-like)",
    "cheek": "Cheek raise (AU6-like)", "lip_press": "Lip press (AU24-like)",
    "frown": "Lip-corner pull down (AU15-like)", "sneer": "Nose wrinkle (AU9-like)",
    "squint": "Eye squint (AU7-like)",
}


@dataclass
class Estimate:
    key: str
    value: float | None            # 0..100, 50 = your usual
    z: float | None
    level: str
    confidence: float              # 0..1
    contributors: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"key": self.key, "value": None if self.value is None else round(self.value, 1),
                "z": None if self.z is None else round(self.z, 2), "level": self.level,
                "confidence": round(self.confidence, 2), "contributors": self.contributors}


def z_to_value(z: float) -> float:
    """Map a composite z to 0..100 with 50 = usual (logistic, z=+2 -> ~88)."""
    return 100.0 / (1.0 + math.exp(-z))


def level_word(z: float | None) -> str:
    if z is None:
        return "learning"
    if z >= 2.0:
        return "high"
    if z >= 1.0:
        return "elevated"
    if z <= -1.0:
        return "below usual"
    return "typical"


def combine(spec: list[tuple[str, int, float]], zs: dict[str, float | None],
            quality: dict[str, float], maturity: dict[str, float]) -> tuple[float | None, float, list[dict]]:
    """Weighted mean of the available signed z-scores ("on average, how many SDs
    above your usual are the signals behind this estimate"), plus a confidence."""
    num = 0.0
    wq = 0.0
    wsum_avail = 0.0
    wsum_all = sum(w for _, _, w in spec)
    qual_acc = 0.0
    contrib = []
    for key, sign, w in spec:
        z = zs.get(key)
        q = quality.get(key, 1.0)
        if z is None or q <= 0.05:
            continue
        we = w * q
        num += we * sign * z
        wq += we
        wsum_avail += w
        qual_acc += w * q * maturity.get(key, 1.0)
        contrib.append({"key": key, "label": LABELS.get(key, key), "z": round(z, 2),
                        "push": round(sign * z * we, 2)})
    if wq == 0:
        return None, 0.0, []
    comp = num / wq
    # Shrink when only a small share of the evidence is present.
    coverage = wsum_avail / wsum_all
    conf = coverage * (qual_acc / wsum_avail)
    contrib.sort(key=lambda c: -abs(c["push"]))
    return comp, conf, contrib


def _missing(key: str, spec, present: set[str] | None) -> Estimate:
    """No z-scores: either the signals are absent, or they're measured but the
    baseline to compare them with isn't ready yet ("learning")."""
    learning = bool(present) and any(k in present for k, _, _ in spec)
    return Estimate(key, None, None, "learning" if learning else "no signal", 0.0, [])


def estimate(key: str, spec, zs, quality, maturity, present: set[str] | None = None) -> Estimate:
    comp, conf, contrib = combine(spec, zs, quality, maturity)
    if comp is None:
        return _missing(key, spec, present)
    comp = max(-4.0, min(4.0, comp))
    return Estimate(key, z_to_value(comp), comp, level_word(comp), conf, contrib)


def attention_estimate(face_present: float | None, off_screen: float | None) -> Estimate:
    """Attention is absolute, not baseline-relative: share of time your face is
    in view and oriented to the screen over the last 10 s."""
    if face_present is None:
        return Estimate("attention", None, None, "no signal", 0.0, [])
    on = face_present * (1.0 - (off_screen or 0.0))
    level = "on screen" if on >= 0.75 else "partly away" if on >= 0.4 else "away"
    contrib = [{"key": "face_present", "label": "Face in view", "z": None, "push": round(face_present, 2)},
               {"key": "off_screen", "label": "Looking away", "z": None, "push": round(off_screen or 0.0, 2)}]
    return Estimate("attention", on * 100.0, None, level, 0.9 if face_present > 0 else 0.3, contrib)


def valence_level(v: float) -> str:
    return "more positive" if v >= 1.0 else "more negative" if v <= -1.0 else "neutral"


class EstimateSmoother:
    """Exponential smoothing of each composite z (alpha 0.12 per 1-s tick, ~8 s time
    constant). Voice cues only exist while you talk, so without this the cards would
    jump every time you start or stop speaking."""

    def __init__(self, alpha: float = 0.12):
        self.alpha = alpha
        self.z: dict[str, float] = {}

    def apply(self, est: Estimate) -> Estimate:
        if est.z is None:
            self.z.pop(est.key, None)
            return est
        prev = self.z.get(est.key)
        z = est.z if prev is None else prev + self.alpha * (est.z - prev)
        self.z[est.key] = z
        level = valence_level(z) if est.key == "valence" else level_word(z)
        return Estimate(est.key, z_to_value(z), z, level, est.confidence, est.contributors)


def valence_estimate(zs, quality, maturity, present: set[str] | None = None) -> Estimate:
    pos, cpos, cp = combine(VALENCE_POS, zs, quality, maturity)
    neg, cneg, cn = combine(VALENCE_NEG, zs, quality, maturity)
    if pos is None and neg is None:
        return _missing("valence", VALENCE_POS + VALENCE_NEG, present)
    v = max(-4.0, min(4.0, (pos or 0.0) - (neg or 0.0)))
    conf = min(c for c in (cpos, cneg) if c is not None) if pos is not None and neg is not None else 0.5 * max(cpos, cneg)
    level = valence_level(v)
    contrib = sorted(cp + [{**c, "push": -c["push"]} for c in cn], key=lambda c: -abs(c["push"]))
    return Estimate("valence", z_to_value(v), v, level, conf, contrib)


EMOTION_HELP = {
    "Tense / stressed-looking": "Arousal above your usual with a negative-leaning expression.",
    "Frustrated-looking": "Arousal up with brow lowering or lip pressing above your usual.",
    "Excited / animated": "Arousal above your usual with a positive-leaning expression.",
    "Content / calm": "Arousal at or below usual with a positive-leaning expression.",
    "Low / flat": "Arousal below usual with a negative-leaning expression.",
    "Tired": "Eye-closure and drowsiness signs above your usual.",
    "Keyed up": "Arousal above your usual; expression near neutral.",
    "Pleased-looking": "Expression more positive than your usual.",
    "Displeased-looking": "Expression more negative than your usual.",
    "Neutral / steady": "Signals close to your usual.",
    "Not enough signal": "Need your face in view (and a minute or two to learn your baseline).",
}


def emotion_readout(arousal: Estimate, valence: Estimate, fatigue: Estimate, zs: dict) -> dict:
    """Combine expression with arousal into one readable word. A readout, not a feeling."""
    a, v, f = arousal.z, valence.z, fatigue.z
    if v is None and a is None and (f is None or f < 1.5):
        label = "Not enough signal"
        conf = 0.0
    elif v is None and a is None:
        label = "Tired"
        conf = fatigue.confidence
    else:
        a = a or 0.0
        v = v or 0.0
        frustr = max(zs.get("brow_lower") or 0.0, zs.get("lip_press") or 0.0)
        if f is not None and f >= 1.5 and a < 1.0:
            label = "Tired"
        elif a >= 1.0 and v <= -0.5:
            label = "Frustrated-looking" if frustr >= 1.0 else "Tense / stressed-looking"
        elif a >= 1.0 and v >= 0.5:
            label = "Excited / animated"
        elif a <= 0.3 and v >= 0.75:
            label = "Content / calm"
        elif a <= -0.75 and v <= -0.5:
            label = "Low / flat"
        elif a >= 1.0:
            label = "Keyed up"
        elif v >= 1.0:
            label = "Pleased-looking"
        elif v <= -1.0:
            label = "Displeased-looking"
        else:
            label = "Neutral / steady"
        confs = [c for c in (arousal.confidence if arousal.z is not None else None,
                             valence.confidence if valence.z is not None else None) if c is not None]
        conf = min(confs) if confs else 0.0
    return {"label": label, "help": EMOTION_HELP[label], "confidence": round(conf, 2),
            "arousal_z": None if arousal.z is None else round(arousal.z, 2),
            "valence_z": None if valence.z is None else round(valence.z, 2)}


def all_estimates(zs: dict[str, float | None], quality: dict[str, float], maturity: dict[str, float],
                  face_present: float | None, off_screen: float | None,
                  present: set[str] | None = None, smoother: EstimateSmoother | None = None) -> dict:
    """``present``: features measured this tick (used to say "learning" rather than "no signal").
    ``smoother``: optional EstimateSmoother carried between ticks (the live hub uses one)."""
    arousal = estimate("arousal", AROUSAL, zs, quality, maturity, present)
    effort = estimate("effort", EFFORT, zs, quality, maturity, present)
    fatigue = estimate("fatigue", FATIGUE, zs, quality, maturity, present)
    attention = attention_estimate(face_present, off_screen)
    valence = valence_estimate(zs, quality, maturity, present)
    if smoother is not None:
        arousal, effort, fatigue, valence = (smoother.apply(e) for e in (arousal, effort, fatigue, valence))
    return {
        "arousal": arousal.to_dict(),
        "effort": effort.to_dict(),
        "fatigue": fatigue.to_dict(),
        "attention": attention.to_dict(),
        "valence": valence.to_dict(),
        "emotion": emotion_readout(arousal, valence, fatigue, zs),
    }
