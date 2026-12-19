"""The signal hub: buffers incoming features, computes them once a second, keeps
baselines, sessions and the lie meter, and produces the state pushed to the UI.

Time is epoch seconds everywhere (the browser sends Date.now() milliseconds;
browser and server share the Mac's clock).
"""

from __future__ import annotations

import logging
import math
import statistics
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .devices.desk import ActivityCounter, DeskActivity
from .signals import eyes, rppg, voice
from .signals.baseline import FEATURES, PersonalBaseline
from .signals.lie import LieMeter
from .signals.states import EstimateSmoother, all_estimates
from .storage import Storage

log = logging.getLogger(__name__)

FACE_COLS = ["t", "f", "bl", "br", "jo", "sm", "cs", "bd", "bi", "lp", "fr", "sn", "sq",
             "yaw", "pit", "rol", "gh", "gv", "mo", "r", "g", "b"]
AUDIO_COLS = ["t", "db", "f0", "cl"]
BUFFER_S = 330.0
SESSION_IDLE_S = 90.0
SPEECH_TOUCH_DB = -45.0    # audio this loud counts as "someone's here"
STORE_EVERY_S = 5.0
CALM_CALIBRATION_S = 120.0
REACTION_VALID_S = 30 * 60.0
OFF_SCREEN_DEG = 20.0
OFF_SCREEN_GAZE = 0.45     # eye direction this far from your usual counts as looking away
RPPG_MAX_MOTION = 0.006
RPPG_MIN_QUALITY = 0.5


class Ring:
    """Time-ordered, column-oriented ring buffer of float rows."""

    def __init__(self, cols: list[str], capacity: int):
        self.cols = {c: i for i, c in enumerate(cols)}
        self.buf = np.full((capacity, len(cols)), np.nan)
        self.n = 0
        self.start = 0
        self.cap = capacity

    def append(self, rows: np.ndarray) -> None:
        for row in rows:
            if self.n and row[0] <= self.last_t():
                continue  # drop out-of-order / duplicate timestamps
            idx = (self.start + self.n) % self.cap
            self.buf[idx] = row
            if self.n < self.cap:
                self.n += 1
            else:
                self.start = (self.start + 1) % self.cap

    def last_t(self) -> float:
        return float(self.buf[(self.start + self.n - 1) % self.cap, 0]) if self.n else -math.inf

    def ordered(self) -> np.ndarray:
        if self.n == 0:
            return self.buf[:0]
        idx = (self.start + np.arange(self.n)) % self.cap
        return self.buf[idx]

    def window(self, t0: float, t1: float) -> np.ndarray:
        data = self.ordered()
        if data.size == 0:
            return data
        t = data[:, 0]
        return data[(t > t0) & (t <= t1)]

    def col(self, data: np.ndarray, name: str) -> np.ndarray:
        return data[:, self.cols[name]]

    def clear(self) -> None:
        self.n = 0
        self.start = 0


def _rows_from_dicts(frames: list[dict], cols: list[str]) -> np.ndarray:
    frames = [fr for fr in frames if isinstance(fr, dict)]
    out = np.full((len(frames), len(cols)), np.nan)
    for i, fr in enumerate(frames):
        for j, c in enumerate(cols):
            v = fr.get(c)
            if isinstance(v, (int, float)) and math.isfinite(v):
                out[i, j] = float(v)
    out[:, 0] /= 1000.0  # ms -> s
    return out[np.isfinite(out[:, 0])]


def _r(x, nd=2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), nd)


@dataclass
class HubState:
    session_id: int | None = None
    session_started: float | None = None
    last_data: float = 0.0
    last_store: float = 0.0
    last_baseline_save: float = 0.0
    calib_until: float | None = None
    calib_values: dict = field(default_factory=dict)
    lie_active: bool = False
    last_reaction: tuple[float, float] | None = None  # (t, median ms)
    hr_hist: deque = field(default_factory=lambda: deque(maxlen=8))   # (t, bpm) of good webcam-pulse estimates
    pose_ref: tuple[float, float, float, float] | None = None   # yaw, pitch, gaze h, gaze v
    pose_ref_t: float = 0.0
    eye_levels: tuple[float, float] | None = None
    eye_levels_t: float = 0.0
    last_utt_end: float = 0.0
    lie_answers: deque = field(default_factory=lambda: deque(maxlen=30))
    tick_rows: list = field(default_factory=list)


class Hub:
    def __init__(self, storage: Storage, desk: DeskActivity | None = None, clock=time.time):
        self.storage = storage
        self.clock = clock
        self.desk = desk or DeskActivity(ActivityCounter(clock=clock))
        self.face = Ring(FACE_COLS, int(BUFFER_S * 35))
        self.audio = Ring(AUDIO_COLS, int(BUFFER_S * 30))
        self.baseline = PersonalBaseline()
        self.baseline.load_dict(storage.load_baselines())
        self.lie = LieMeter()
        self.smoother = EstimateSmoother()
        self.s = HubState()
        self.latest: dict = {}
        self.events: deque = deque(maxlen=50)   # one-off messages for the UI (calibration done, answers...)

    # ------------------------------------------------------------------ input
    # A session means "you're at the desk": only frames with your face in view,
    # speech-level sound or recent desk activity keep one going (or start one).
    def add_face(self, frames: list[dict]) -> int:
        rows = _rows_from_dicts(frames, FACE_COLS)
        self.face.append(rows)
        present = rows[rows[:, self.face.cols["f"]] > 0.5] if len(rows) else rows
        if len(present):
            self._touch(float(present[-1, 0]))
        return len(rows)

    def add_audio(self, frames: list[dict]) -> int:
        rows = _rows_from_dicts(frames, AUDIO_COLS)
        self.audio.append(rows)
        loud = rows[rows[:, self.audio.cols["db"]] > SPEECH_TOUCH_DB] if len(rows) else rows
        if len(loud):
            self._touch(float(loud[-1, 0]))
        return len(rows)

    def _touch(self, t: float) -> None:
        now = self.clock()
        if now - t > SESSION_IDLE_S:
            return  # old activity can't start or extend a session
        self.s.last_data = max(self.s.last_data, min(t, now))
        if self.s.session_id is None:
            self.s.session_id = self.storage.start_session(now)
            self.s.session_started = now
            self.baseline.new_session()
            log.info("session %s started", self.s.session_id)

    # --------------------------------------------------------------- features
    def _pose_reference(self, now: float, face: np.ndarray) -> tuple[float, float] | None:
        if self.s.pose_ref is None or now - self.s.pose_ref_t > 10:
            present = face[self.face.col(face, "f") > 0.5]
            if len(present) >= 30:
                cols = [self.face.col(present, c) for c in ("yaw", "pit", "gh", "gv")]
                if np.isfinite(cols[0]).any():
                    self.s.pose_ref = tuple(float(np.nanmedian(x)) if np.isfinite(x).any() else 0.0 for x in cols)
                    self.s.pose_ref_t = now
        return self.s.pose_ref

    def _eye_levels(self, now: float, face: np.ndarray) -> tuple[float, float] | None:
        if self.s.eye_levels is None or now - self.s.eye_levels_t > 10:
            present = face[self.face.col(face, "f") > 0.5]
            if len(present) >= 150:
                c = (self.face.col(present, "bl") + self.face.col(present, "br")) / 2.0
                self.s.eye_levels = eyes.closure_levels(c[np.isfinite(c)])
                self.s.eye_levels_t = now
        return self.s.eye_levels

    def _off_screen(self, present: np.ndarray, ref) -> np.ndarray:
        """Per-frame 'looking away' flag: head turned >20 deg from your usual pose, or eyes
        far from your usual direction. Both are relative: a camera above the screen makes
        "looking at the screen" read as looking down."""
        yaw = self.face.col(present, "yaw")
        pit = self.face.col(present, "pit")
        gh = self.face.col(present, "gh")
        gv = self.face.col(present, "gv")
        y0, p0, h0, v0 = ref if ref else (0.0, 0.0, 0.0, 0.0)
        away = (np.abs(np.nan_to_num(yaw - y0)) > OFF_SCREEN_DEG) | (np.abs(np.nan_to_num(pit - p0)) > OFF_SCREEN_DEG)
        away |= (np.abs(np.nan_to_num(gh - h0)) > OFF_SCREEN_GAZE) | (np.abs(np.nan_to_num(gv - v0)) > OFF_SCREEN_GAZE)
        return away

    def window_features(self, t0: float, t1: float, all_face: np.ndarray | None = None) -> dict:
        """Face/voice features over an arbitrary window (used for the live meter and answers)."""
        out: dict = {}
        face = self.face.window(t0, t1)
        all_face = self.face.window(t1 - BUFFER_S, t1) if all_face is None else all_face
        if len(face):
            fpres = self.face.col(face, "f") > 0.5
            out["face_present"] = float(fpres.mean())
            present = face[fpres]
            if len(present) >= 5:
                ref = self._pose_reference(t1, all_face)
                out["off_screen"] = float(self._off_screen(present, ref).mean())
                out["head_motion"] = float(np.nanmean(self.face.col(present, "mo")))
                for key, cols in (("smile", ["sm"]), ("cheek", ["cs"]), ("brow_lower", ["bd"]),
                                  ("brow_raise", ["bi"]), ("lip_press", ["lp"]), ("frown", ["fr"]),
                                  ("sneer", ["sn"]), ("squint", ["sq"]), ("jaw_open", ["jo"])):
                    out[key] = float(np.nanmean(self.face.col(present, cols[0])))
                out["tension"] = out["brow_lower"] + out["squint"]
                # Blink rate in this window, with eye levels learned over the longer buffer.
                levels = self._eye_levels(t1, all_face)
                ctx = all_face[(self.face.col(all_face, "f") > 0.5) & (self.face.col(all_face, "t") > t0 - 2)]
                ct = self.face.col(ctx, "t")
                cc = (self.face.col(ctx, "bl") + self.face.col(ctx, "br")) / 2.0
                starts = eyes.blink_times(ct, cc, levels)
                covered = float(eyes._frame_weights(self.face.col(present, "t")).sum())
                if covered >= 3.0:
                    out["blink_rate"] = sum(1 for s in starts if t0 < s <= t1) / covered * 60.0
        else:
            out["face_present"] = None
        aud = self.audio.window(t0, t1)
        if len(aud) >= 5:
            floor_ctx = self.audio.window(t1 - 60, t1)
            floor = voice.noise_floor(self.audio.col(floor_ctx, "db"))
            vs = voice.summarise(self.audio.col(aud, "t"), self.audio.col(aud, "db"),
                                 self.audio.col(aud, "f0"), self.audio.col(aud, "cl"), floor_db=floor)
            out.update({"speaking": vs.speaking, "voiced_s": vs.voiced_s, "f0_hz": vs.f0_hz, "f0_st": vs.f0_st,
                        "f0_var_st": vs.f0_var_st, "loudness": vs.loudness, "pause_ratio": vs.pause_ratio,
                        "rate": vs.rate})
        return out

    def compute_features(self, now: float) -> tuple[dict, dict]:
        """All per-second features + per-feature quality (0..1)."""
        q: dict[str, float] = {}
        all_face = self.face.window(now - BUFFER_S, now)
        f: dict = {}
        # Short-window face and voice features.
        f.update({k: v for k, v in self.window_features(now - 5, now, all_face).items()
                  if k not in ("speaking", "voiced_s", "f0_hz", "f0_st", "f0_var_st", "loudness", "pause_ratio",
                               "rate", "blink_rate")})
        f10 = self.window_features(now - 10, now, all_face)
        for k in ("off_screen", "head_motion", "speaking", "voiced_s", "f0_hz", "f0_st", "f0_var_st", "loudness",
                  "pause_ratio", "rate"):
            if k in f10:
                f[k] = f10[k]
        camera_on = len(self.face.window(now - 5, now)) > 0
        f["camera"] = camera_on
        f["mic"] = len(self.audio.window(now - 5, now)) > 0

        # Eyes over 60 s (rates) and 5 min (event counts).
        present = all_face[self.face.col(all_face, "f") > 0.5] if len(all_face) else all_face
        if len(present):
            levels = self._eye_levels(now, all_face)
            t = self.face.col(present, "t")
            c = (self.face.col(present, "bl") + self.face.col(present, "br")) / 2.0
            m60 = t > now - 60
            es = eyes.eye_stats(t[m60], c[m60], levels)
            f["blink_rate"], f["blink_dur"], f["perclos"] = es.blink_rate, es.blink_dur, es.perclos
            f["eye_closure"] = float(np.nanmean(c[t > now - 1])) if (t > now - 1).any() else None
            es300 = eyes.eye_stats(t, c, levels, min_cover_s=60.0)
            if es300.blink_rate is not None:
                scale = 300.0 / es300.covered_s
                f["long_blinks"] = es300.long_blinks * scale
                speaking = self._speaking_at(t)
                f["yawns"] = eyes.count_sustained(t, self.face.col(present, "jo"), 0.5, 1.5, 8.0, ~speaking) * scale
                f["nods"] = eyes.count_head_drops(t, self.face.col(present, "pit")) * scale
            # Webcam pulse over the last 12 s.
            m12 = t > now - 12
            rgb = present[m12][:, [self.face.cols["r"], self.face.cols["g"], self.face.cols["b"]]]
            pe = rppg.estimate_pulse(t[m12], rgb)
            motion = f.get("head_motion") or 0.0
            talking = (f.get("speaking") or 0.0) > 0.25
            ok = (pe.bpm is not None and pe.quality >= RPPG_MIN_QUALITY and motion <= RPPG_MAX_MOTION and not talking)
            f["rppg_bpm"], f["rppg_snr"], f["rppg_quality"] = _r(pe.bpm, 1), _r(pe.snr_db, 1), round(pe.quality, 2)
            f["rppg_ok"] = bool(ok)
            f["rppg_hidden_reason"] = (None if ok else "moving" if motion > RPPG_MAX_MOTION else "talking" if talking
                                       else "weak signal" if pe.bpm is not None else "warming up")
            if ok:
                self.s.hr_hist.append((now, pe.bpm))
        recent = [b for (tt, b) in self.s.hr_hist if now - tt <= 15]
        f["hr"] = statistics.median(recent) if len(recent) >= 2 else None
        q["hr"] = min(1.0, len(recent) / 4.0) if f["hr"] is not None else 0.0

        # Desk activity (only if enabled).
        if self.desk.enabled:
            ctr = self.desk.counter
            f["keys_pm"] = ctr.per_minute("keys", 60, now)
            f["clicks_pm"] = ctr.per_minute("clicks", 60, now)
            f["moves_pm"] = ctr.per_minute("moves", 60, now)
            last = ctr.last_event_time()
            if last is not None and now - last <= 5.0:
                self._touch(last)
        # Reaction test (counts for fatigue for 30 min).
        if self.s.last_reaction and now - self.s.last_reaction[0] <= REACTION_VALID_S:
            f["reaction_ms"] = self.s.last_reaction[1]
        # Voice features only mean something while you speak.
        if (f.get("speaking") or 0.0) < 0.2:
            for k in ("f0_st", "f0_var_st", "loudness", "pause_ratio", "rate"):
                f[k] = None
        return f, q

    def _speaking_at(self, t_face: np.ndarray) -> np.ndarray:
        aud = self.audio.window(t_face[0] - 1, t_face[-1] + 1) if len(t_face) else self.audio.window(0, 0)
        if len(aud) < 5:
            return np.zeros(len(t_face), dtype=bool)
        at = self.audio.col(aud, "t")
        sp = voice.speech_mask(at, self.audio.col(aud, "db"), voice.noise_floor(self.audio.col(aud, "db")))
        idx = np.clip(np.searchsorted(at, t_face), 0, len(at) - 1)
        return sp[idx]

    # ------------------------------------------------------------------- tick
    def tick(self, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        f, q = self.compute_features(now)
        zs = {k: self.baseline.z(k, f.get(k)) for k in FEATURES}
        maturity = {k: self.baseline.maturity(k) for k in FEATURES}
        present = {k for k in FEATURES if f.get(k) is not None}
        est = all_estimates(zs, q, maturity, f.get("face_present"), f.get("off_screen"), present, self.smoother)

        # Learn after scoring.
        for k in FEATURES:
            if k == "reaction_ms":
                continue
            v = f.get(k)
            if v is not None and (k != "hr" or f.get("rppg_ok")):
                self.baseline.update(k, v)

        self._calibration_step(now, f)
        lie = self._lie_step(now) if self.s.lie_active else None

        # Sessions: end after a quiet spell; store 5-s samples while active.
        if self.s.session_id is not None:
            if now - self.s.last_data > SESSION_IDLE_S:
                self.end_session(now)
            else:
                self.s.tick_rows.append((est, f))
                if now - self.s.last_store >= STORE_EVERY_S:
                    self._store(now)
        if now - self.s.last_baseline_save > 60:
            self.storage.save_baselines(self.baseline.to_dict())
            self.s.last_baseline_save = now

        raw = {k: _r(v, 3) if isinstance(v, float) else v for k, v in f.items()}
        self.latest = {
            "type": "state", "t": now, "session_id": self.s.session_id,
            "session_seconds": round(now - self.s.session_started) if self.s.session_started and self.s.session_id else 0,
            "estimates": est, "raw": raw,
            "z": {k: _r(v) for k, v in zs.items() if v is not None},
            "baseline": self._baseline_status(),
            "desk": self.desk.status(),
            "calibration": self._calibration_status(now),
            "lie": lie,
        }
        return self.latest

    def _baseline_status(self) -> dict:
        keys = ["blink_rate", "perclos", "smile", "brow_lower", "head_motion", "hr", "f0_st"]
        refs = {k: self.baseline.reference(k)[1] for k in keys}
        mat = sum(self.baseline.maturity(k) for k in keys) / len(keys)
        return {"maturity": round(mat, 2), "refs": refs}

    def _store(self, now: float) -> None:
        rows = self.s.tick_rows
        self.s.tick_rows = []
        self.s.last_store = now
        if not rows or self.s.session_id is None:
            return

        def avg(vals):
            v = [x for x in vals if x is not None]
            return sum(v) / len(v) if v else None
        vals = {k: avg([e[k]["value"] for e, _ in rows]) for k in ("arousal", "effort", "fatigue", "attention", "valence")}
        labels = [e["emotion"]["label"] for e, _ in rows if e["emotion"]["label"] != "Not enough signal"]
        vals["emotion"] = max(set(labels), key=labels.count) if labels else None
        for k in ("hr", "blink_rate", "perclos", "f0_hz", "loudness", "speaking", "keys_pm", "head_motion", "off_screen"):
            vals[k] = avg([fv.get(k) for _, fv in rows])
        extra = {k: avg([fv.get(k) for _, fv in rows]) for k in
                 ("blink_dur", "long_blinks", "yawns", "nods", "smile", "brow_lower", "lip_press", "face_present",
                  "rppg_quality", "clicks_pm")}
        self.storage.add_sample(self.s.session_id, now, vals, {k: v for k, v in extra.items() if v is not None})

    def end_session(self, now: float | None = None) -> None:
        if self.s.session_id is None:
            return
        now = self.clock() if now is None else now
        self._store(now)
        self.storage.end_session(self.s.session_id, min(now, self.s.last_data or now))
        self.storage.save_baselines(self.baseline.to_dict())
        log.info("session %s ended", self.s.session_id)
        self.s.session_id = None
        self.s.session_started = None
        self.s.hr_hist.clear()

    # ------------------------------------------------------------ calibration
    def start_calm_calibration(self) -> dict:
        self.s.calib_until = self.clock() + CALM_CALIBRATION_S
        self.s.calib_values = {}
        return self._calibration_status(self.clock())

    def cancel_calibration(self) -> None:
        self.s.calib_until = None
        self.s.calib_values = {}

    def _calibration_step(self, now: float, f: dict) -> None:
        if self.s.calib_until is None:
            return
        for k in FEATURES:
            v = f.get(k)
            if v is not None and k != "reaction_ms" and (k != "hr" or f.get("rppg_ok")):
                self.s.calib_values.setdefault(k, []).append(v)
        if now >= self.s.calib_until:
            seeded = []
            for k, vals in self.s.calib_values.items():
                if len(vals) >= 30:
                    self.baseline.seed(k, vals)
                    seeded.append(k)
            self.storage.save_baselines(self.baseline.to_dict())
            self.events.append({"type": "event", "event": "calibration_done", "seeded": seeded})
            self.s.calib_until = None
            self.s.calib_values = {}

    def _calibration_status(self, now: float) -> dict | None:
        if self.s.calib_until is None:
            return None
        return {"remaining": max(0, round(self.s.calib_until - now)), "total": CALM_CALIBRATION_S}

    def add_reaction_test(self, rts_ms: list[float], false_starts: int) -> dict:
        rts = [float(x) for x in rts_ms if 100 <= float(x) <= 3000]
        if len(rts) < 3:
            raise ValueError("need at least 3 valid responses")
        now = self.clock()
        med = statistics.median(rts)
        z = self.baseline.z("reaction_ms", med)
        result = {"t": now, "median_ms": round(med, 1), "mean_ms": round(statistics.fmean(rts), 1),
                  "lapses": sum(1 for x in rts if x >= 500), "false_starts": int(false_starts), "n": len(rts),
                  "rts": [round(x, 1) for x in rts], "z_vs_usual": _r(z)}
        self.storage.add_reaction_test(self.s.session_id, result)
        self.baseline.update("reaction_ms", med)
        self.storage.save_baselines(self.baseline.to_dict())
        self.s.last_reaction = (now, med)
        return result

    # ------------------------------------------------------------- lie meter
    def set_lie_active(self, active: bool) -> None:
        self.s.lie_active = active
        if active:
            self.s.last_utt_end = self.clock()

    def reset_lie(self) -> None:
        self.lie.reset()
        self.s.lie_answers.clear()
        self.s.last_utt_end = self.clock()

    def _lie_pulse(self) -> tuple[float | None, float]:
        """The lie meter uses the webcam pulse even while you talk (unlike the tracker),
        weighted by its signal quality; it is still dropped while you move a lot."""
        raw = (self.latest or {}).get("raw") or {}
        bpm, qual = raw.get("rppg_bpm"), raw.get("rppg_quality") or 0.0
        if bpm is None or qual < RPPG_MIN_QUALITY or raw.get("rppg_hidden_reason") == "moving":
            return None, 0.0
        return bpm, qual

    def _lie_quality(self, w: dict) -> dict:
        face = w.get("face_present") or 0.0
        voiced = w.get("voiced_s") or 0.0
        return {"face": face, "voice": min(1.0, voiced / 1.0), "pulse": self._lie_pulse()[1] * face}

    def _lie_cues(self, w: dict, latency: float | None = None) -> dict:
        cues = {k: w.get(k) for k in ("f0_st", "pause_ratio", "rate", "f0_var_st", "loudness", "blink_rate",
                                      "off_screen", "lip_press", "tension", "head_motion")}
        cues["hr"] = self._lie_pulse()[0]
        cues["latency"] = latency
        return cues

    def _utterances(self, now: float) -> list[tuple[float, float, float | None]]:
        """Speech stretches in the last 30 s as (start, end, silence before it).

        The silence before a stretch is its "response latency" (None when no earlier
        speech is in view or the gap is over 10 s, e.g. a new topic)."""
        aud = self.audio.window(now - 30, now)
        if len(aud) < 10:
            return []
        at = self.audio.col(aud, "t")
        floor = voice.noise_floor(self.audio.col(self.audio.window(now - 60, now), "db"))
        sp = voice.speech_mask(at, self.audio.col(aud, "db"), floor)
        out = []
        prev_end = None
        for a, b in voice.segment_utterances(at, sp, min_speech_s=0.3):
            gap = a - prev_end if prev_end is not None and a - prev_end <= 10.0 else None
            out.append((a, b, gap))
            prev_end = b
        return out

    def _lie_step(self, now: float) -> dict:
        utts = self._utterances(now)
        # While someone is answering (and a few seconds after they start), the
        # silence before their answer counts as a live cue.
        live_latency = utts[-1][2] if utts and now - utts[-1][0] <= 8.0 else None
        w = self.window_features(now - 5, now)
        out = self.lie.tick(self._lie_cues(w, live_latency), self._lie_quality(w))
        # Answer detection: a finished stretch of speech (>=1 s, followed by 1.2 s of silence).
        for a, b, gap in utts:
            if b - a >= 1.0 and b > self.s.last_utt_end and now - b >= 1.2:
                self.s.last_utt_end = b
                wa = self.window_features(a - 0.5, b + 0.5)
                reading = self.lie.reading(self._lie_cues(wa, gap), self._lie_quality(wa))
                if reading:
                    reading.update({"start": a, "end": b, "duration": round(b - a, 1),
                                    "latency": None if gap is None else round(gap, 1),
                                    "n": len(self.s.lie_answers) + 1})
                    self.s.lie_answers.append(reading)
        out["answers"] = list(self.s.lie_answers)[-10:][::-1]
        out["t"] = now
        return out
