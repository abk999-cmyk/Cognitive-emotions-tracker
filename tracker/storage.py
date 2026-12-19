"""SQLite storage: sessions, 5-second samples, baselines, reaction tests, settings.

Only numbers are stored: no video, no audio, no keystroke content, and no lie
meter readings. Everything lives in ``data/tracker.db`` next to the app.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    ended_at REAL,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    t REAL NOT NULL,
    arousal REAL, effort REAL, fatigue REAL, attention REAL, valence REAL,
    emotion TEXT,
    hr REAL, blink_rate REAL, perclos REAL, f0_hz REAL, loudness REAL, speaking REAL,
    keys_pm REAL, head_motion REAL, off_screen REAL,
    data TEXT
);
CREATE INDEX IF NOT EXISTS samples_session_t ON samples(session_id, t);
CREATE TABLE IF NOT EXISTS baselines (key TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at REAL);
CREATE TABLE IF NOT EXISTS reaction_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    t REAL NOT NULL, session_id INTEGER,
    median_ms REAL, mean_ms REAL, lapses INTEGER, false_starts INTEGER, n INTEGER,
    data TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

SAMPLE_COLS = ["arousal", "effort", "fatigue", "attention", "valence", "emotion", "hr", "blink_rate",
               "perclos", "f0_hz", "loudness", "speaking", "keys_pm", "head_motion", "off_screen"]

DEFAULT_SETTINGS = {"auto_start": False, "auto_start_offered": False, "desk_enabled": False, "show_preview": True}


class Storage:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(SCHEMA)
            self._db.commit()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def _query(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- sessions ---------------------------------------------------------
    def start_session(self, t: float | None = None) -> int:
        return int(self._exec("INSERT INTO sessions(started_at) VALUES (?)", (t or time.time(),)).lastrowid)

    def end_session(self, sid: int, t: float | None = None) -> dict:
        summary = self.session_summary(sid)
        self._exec("UPDATE sessions SET ended_at=?, summary=? WHERE id=?",
                   (t or time.time(), json.dumps(summary), sid))
        return summary

    def close_open_sessions(self) -> None:
        """On startup: close sessions left open by a crash at their last sample."""
        for row in self._query("SELECT id, started_at FROM sessions WHERE ended_at IS NULL"):
            last = self._query("SELECT MAX(t) AS t FROM samples WHERE session_id=?", (row["id"],))[0]["t"]
            self.end_session(row["id"], last or row["started_at"])

    def add_sample(self, sid: int, t: float, values: dict, extra: dict | None = None) -> None:
        cols = ",".join(SAMPLE_COLS)
        marks = ",".join("?" for _ in SAMPLE_COLS)
        self._exec(f"INSERT INTO samples(session_id, t, {cols}, data) VALUES (?, ?, {marks}, ?)",
                   (sid, t, *[values.get(c) for c in SAMPLE_COLS], json.dumps(extra or {})))

    def sessions(self, limit: int = 200) -> list[dict]:
        rows = self._query("SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,))
        for r in rows:
            r["summary"] = json.loads(r["summary"]) if r["summary"] else self.session_summary(r["id"])
        return rows

    def samples(self, sid: int) -> list[dict]:
        rows = self._query("SELECT * FROM samples WHERE session_id=? ORDER BY t", (sid,))
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else {}
        return rows

    def samples_between(self, t0: float, t1: float) -> list[dict]:
        rows = self._query("SELECT * FROM samples WHERE t>=? AND t<? ORDER BY t", (t0, t1))
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else {}
        return rows

    def session_summary(self, sid: int) -> dict:
        rows = self._query("SELECT * FROM samples WHERE session_id=? ORDER BY t", (sid,))
        if not rows:
            return {"n": 0}
        return summarise_samples(rows)

    def delete_session(self, sid: int) -> None:
        self._exec("DELETE FROM samples WHERE session_id=?", (sid,))
        self._exec("DELETE FROM sessions WHERE id=?", (sid,))

    def delete_all(self) -> None:
        for table in ("samples", "sessions", "reaction_tests", "baselines"):
            self._exec(f"DELETE FROM {table}")

    def days(self, limit: int = 60) -> list[dict]:
        return self._query(
            "SELECT date(t, 'unixepoch', 'localtime') AS day, COUNT(*) AS n, MIN(t) AS t0, MAX(t) AS t1, "
            "AVG(arousal) AS arousal, AVG(effort) AS effort, AVG(fatigue) AS fatigue, "
            "AVG(attention) AS attention, AVG(valence) AS valence, AVG(hr) AS hr, AVG(perclos) AS perclos, "
            "AVG(blink_rate) AS blink_rate FROM samples GROUP BY day ORDER BY day DESC LIMIT ?", (limit,))

    # ---- baselines --------------------------------------------------------
    def save_baselines(self, d: dict) -> None:
        now = time.time()
        with self._lock:
            self._db.executemany("INSERT OR REPLACE INTO baselines(key, data, updated_at) VALUES (?,?,?)",
                                 [(k, json.dumps(v), now) for k, v in d.items()])
            self._db.commit()

    def load_baselines(self) -> dict:
        return {r["key"]: json.loads(r["data"]) for r in self._query("SELECT key, data FROM baselines")}

    def clear_baselines(self) -> None:
        self._exec("DELETE FROM baselines")

    # ---- reaction tests ---------------------------------------------------
    def add_reaction_test(self, sid: int | None, result: dict) -> int:
        return int(self._exec(
            "INSERT INTO reaction_tests(t, session_id, median_ms, mean_ms, lapses, false_starts, n, data) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (result["t"], sid, result["median_ms"], result["mean_ms"], result["lapses"],
             result["false_starts"], result["n"], json.dumps(result.get("rts", [])))).lastrowid)

    def reaction_tests(self, limit: int = 100) -> list[dict]:
        return self._query("SELECT id, t, session_id, median_ms, mean_ms, lapses, false_starts, n "
                           "FROM reaction_tests ORDER BY t DESC LIMIT ?", (limit,))

    # ---- settings ---------------------------------------------------------
    def get_settings(self) -> dict:
        out = dict(DEFAULT_SETTINGS)
        for r in self._query("SELECT key, value FROM settings"):
            out[r["key"]] = json.loads(r["value"])
        return out

    def set_settings(self, values: dict) -> dict:
        for k, v in values.items():
            if k in DEFAULT_SETTINGS:
                self._exec("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, json.dumps(v)))
        return self.get_settings()

    def db_size_bytes(self) -> int:
        if self.path == ":memory:":
            return 0
        p = Path(self.path)
        return sum(f.stat().st_size for f in p.parent.glob(p.name + "*") if f.exists())


def summarise_samples(rows: list[dict]) -> dict:
    """Session summary: duration, means, time in elevated states, most common readout."""
    def mean(col):
        v = [r[col] for r in rows if r.get(col) is not None]
        return round(sum(v) / len(v), 1) if v else None

    def share(col, thr):
        v = [r[col] for r in rows if r.get(col) is not None]
        return round(100.0 * sum(1 for x in v if x >= thr) / len(v), 1) if v else None

    emotions: dict[str, int] = {}
    for r in rows:
        if r.get("emotion"):
            emotions[r["emotion"]] = emotions.get(r["emotion"], 0) + 1
    top = sorted(emotions.items(), key=lambda kv: -kv[1])[:3]
    n = len(rows)
    return {
        "n": n,
        "t0": rows[0]["t"], "t1": rows[-1]["t"],
        "minutes": round((rows[-1]["t"] - rows[0]["t"]) / 60.0 + 5 / 60.0, 1),
        "arousal": mean("arousal"), "effort": mean("effort"), "fatigue": mean("fatigue"),
        "attention": mean("attention"), "valence": mean("valence"),
        "hr": mean("hr"), "blink_rate": mean("blink_rate"), "perclos": mean("perclos"),
        "arousal_elevated_pct": share("arousal", 73.1),   # composite z >= 1
        "fatigue_elevated_pct": share("fatigue", 73.1),
        "top_readouts": [{"label": k, "pct": round(100.0 * c / n, 1)} for k, c in top],
    }
