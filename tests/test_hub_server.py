"""Hub and API tests: synthetic face + audio streams through the whole backend."""

import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synth import audio_frames, closure_series, face_frames, frame_times, roi_means, skin_video
from tracker.devices.desk import ActivityCounter
from tracker.hub import Hub
from tracker.server import create_app
from tracker.storage import Storage


class Clock:
    def __init__(self, t=1_700_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def feed(hub, clock, seconds, bpm=72, f0=150.0, blink_period=4.0, talk=True, start=None, **face_cols):
    """Stream `seconds` of synthetic camera + mic into the hub, ticking once a second."""
    t0 = clock.t if start is None else start
    rng = np.random.default_rng(int(t0) % 1000)
    t = frame_times(seconds, fps=30, t0=t0)
    rgb = roi_means(skin_video(t - t0, bpm, rng=rng))
    blinks = list(t0 + np.arange(1.0, seconds, blink_period))
    closure = closure_series(t, blinks, rng=rng)
    faces = face_frames(t, closure=closure, rgb=rgb, **face_cols)
    ta = np.arange(t0, t0 + seconds, 0.046)
    speech = ((ta - t0) % 6 < 3) if talk else np.zeros(ta.size, bool)
    auds = audio_frames(ta, speech, f0=f0, rng=rng)
    out = None
    for sec in range(int(seconds)):
        lo, hi = (t0 + sec) * 1000, (t0 + sec + 1) * 1000
        hub.add_face([f for f in faces if lo <= f["t"] < hi])
        hub.add_audio([a for a in auds if lo <= a["t"] < hi])
        clock.t = t0 + sec + 1
        out = hub.tick()
    return out


@pytest.fixture
def hub():
    clock = Clock()
    h = Hub(Storage(":memory:"), clock=clock)
    h.desk.counter = ActivityCounter(clock=clock)
    return h, clock


def test_hub_produces_states_from_camera_and_mic(hub):
    h, clock = hub
    st = feed(h, clock, 90, bpm=72, f0=150)
    raw = st["raw"]
    assert raw["camera"] and raw["mic"]
    assert raw["face_present"] == pytest.approx(1.0)
    assert raw["blink_rate"] == pytest.approx(15, abs=2.5)
    assert raw["rppg_bpm"] == pytest.approx(72, abs=4)
    assert raw["f0_hz"] == pytest.approx(150, rel=0.03) or raw["f0_hz"] is None  # None while silent
    est = st["estimates"]
    assert est["attention"]["value"] == pytest.approx(100, abs=1)
    assert est["arousal"]["value"] is not None          # session baseline learned after 60 s
    assert st["session_id"] is not None


def test_hub_flags_higher_pulse_after_baseline(hub):
    h, clock = hub
    feed(h, clock, 120, bpm=66, talk=False)
    st = feed(h, clock, 30, bpm=96, talk=False)
    assert st["raw"]["hr"] == pytest.approx(96, abs=4)
    assert st["z"]["hr"] > 2
    assert st["estimates"]["arousal"]["z"] > 0.5


def test_webcam_pulse_hidden_while_talking_or_moving(hub):
    h, clock = hub
    st = feed(h, clock, 20, talk=False, mo=0.02)
    assert st["raw"]["rppg_ok"] is False and st["raw"]["rppg_hidden_reason"] == "moving"


def test_sessions_and_samples_are_stored_then_closed_after_idle(hub):
    h, clock = hub
    feed(h, clock, 60)
    sid = h.s.session_id
    rows = h.storage.samples(sid)
    assert 10 <= len(rows) <= 13                        # one per 5 s
    clock.t += 200
    h.tick()                                            # no data for > 90 s
    assert h.s.session_id is None
    sess = h.storage.sessions()[0]
    assert sess["ended_at"] is not None and sess["summary"]["n"] == len(h.storage.samples(sid))


def test_calm_calibration_seeds_baseline(hub):
    h, clock = hub
    h.start_calm_calibration()
    feed(h, clock, 125, talk=False)
    ev = list(h.events)
    assert ev and ev[-1]["event"] == "calibration_done"
    assert "blink_rate" in ev[-1]["seeded"]
    assert h.baseline.reference("blink_rate")[1] == "personal"


def test_reaction_test_feeds_fatigue(hub):
    h, clock = hub
    for med in (260, 270, 265):
        h.add_reaction_test([med] * 10, 0)
    r = h.add_reaction_test([420] * 10, 1)
    assert r["median_ms"] == 420 and r["lapses"] == 0
    st = feed(h, clock, 5)
    assert st["raw"]["reaction_ms"] == 420
    assert any(c["key"] == "reaction_ms" for c in st["estimates"]["fatigue"]["contributors"])


def test_lie_meter_runs_and_logs_answers(hub):
    h, clock = hub
    h.set_lie_active(True)
    st = feed(h, clock, 40, f0=150)
    lie = st["lie"]
    assert lie["state"] in ("live", "calibrating")
    st = feed(h, clock, 30, f0=200, lp=0.3)       # higher pitch + lip press
    lie = st["lie"]
    assert lie["state"] == "live"
    assert lie["answers"], "finished utterances should produce answer readings"
    assert lie["answers"][0]["p"]["lie"] > lie["answers"][0]["p"]["truth"]
    # The feed talks 3 s / pauses 3 s: each answer's "pause before" is ~3 s minus the speech hangover.
    assert lie["answers"][0]["latency"] == pytest.approx(2.75, abs=0.4)
    assert lie["t"] == clock.t
    h.reset_lie()
    assert h.tick()["lie"]["state"] in ("calibrating", "no_signal")


def test_desk_counts(hub):
    h, clock = hub
    c = h.desk.counter
    for i in range(120):
        c.add("keys", clock.t - 30 + i * 0.25)
    assert c.per_minute("keys", 60, clock.t) == pytest.approx(120, abs=4)
    c.add("moves", clock.t)
    c.add("moves", clock.t + 0.01)               # throttled
    assert c.per_minute("moves", 60, clock.t + 1) == 1


# ------------------------------------------------------------------- API

@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "t.db", port=8765, tick_s=0.2)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "Cognitive" in r.text
    assert client.get("/static/js/main.js").status_code == 200


def test_rejects_foreign_host(client):
    r = client.get("/api/settings", headers={"host": "evil.example"})
    assert r.status_code == 400


def test_websocket_rejects_foreign_origin(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://evil.example"}) as ws:
            ws.receive_text()


def test_websocket_stream_round_trip(client):
    import json
    import time
    now = time.time()
    t = frame_times(3, fps=30, t0=now - 3)
    with client.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_text(json.dumps({"type": "face", "frames": face_frames(t)}))
        ws.send_text(json.dumps({"type": "lie", "action": "start"}))
        for _ in range(30):
            msg = json.loads(ws.receive_text())
            if msg.get("type") == "state" and msg["raw"].get("camera"):
                break
        assert msg["raw"]["face_present"] == pytest.approx(1.0)
        assert msg["lie"] is not None


def test_settings_history_and_delete(client):
    assert client.get("/api/settings").json()["desk_enabled"] is False
    assert client.post("/api/settings", json={"auto_start": True}).json()["auto_start"] is True
    r = client.post("/api/reaction", json={"rts": [250, 260, 270, 600], "false_starts": 1})
    assert r.status_code == 200 and r.json()["lapses"] == 1
    assert client.post("/api/reaction", json={"rts": [5]}).status_code == 400
    assert len(client.get("/api/reaction").json()) == 1
    assert client.get("/api/sessions").status_code == 200
    assert client.get("/api/days").status_code == 200
    assert client.get("/api/days/2026-12-19").status_code == 200
    assert client.get("/api/days/nope").status_code == 400
    assert client.post("/api/calibration/calm/start").json()["remaining"] > 0
    assert client.post("/api/calibration/calm/cancel").json()["ok"]
    assert client.delete("/api/data").json()["ok"]
    assert client.get("/api/reaction").json() == []


# --------------------------------------------------------- review fixes

def test_cross_site_writes_are_refused(client):
    evil = {"origin": "http://evil.example"}
    assert client.post("/api/settings", json={"desk_enabled": True}, headers=evil).status_code == 403
    assert client.post("/api/baseline/reset", headers=evil).status_code == 403
    assert client.get("/api/settings").json()["desk_enabled"] is False
    ok = {"origin": "http://127.0.0.1:8765"}
    assert client.post("/api/settings", json={"show_preview": False}, headers=ok).status_code == 200


def test_bad_websocket_message_keeps_connection_and_lie_stops_on_close(client):
    import json
    hub = client.app.state.hub
    with client.websocket_connect("ws://127.0.0.1:8765/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
        ws.send_text("not json")
        ws.send_text(json.dumps({"type": "face", "frames": [1, "x", None]}))
        ws.send_text(json.dumps({"type": "lie", "action": "start"}))
        for _ in range(20):
            msg = json.loads(ws.receive_text())
            if msg.get("type") == "state" and hub.s.lie_active:
                break
        assert hub.s.lie_active
    time.sleep(0.3)
    assert hub.s.lie_active is False


def test_no_face_and_silence_do_not_keep_a_session(hub):
    h, clock = hub
    t = frame_times(5, fps=30, t0=clock.t)
    h.add_face(face_frames(t, present=np.zeros(t.size, bool)))
    h.add_audio(audio_frames(t, np.zeros(t.size, bool)))
    clock.t += 5
    h.tick()
    assert h.s.session_id is None
    feed(h, clock, 5)                           # a face appears: session starts
    assert h.s.session_id is not None


def test_stale_desk_activity_does_not_churn_sessions(hub):
    h, clock = hub
    h.desk.enabled = True
    h.desk.counter.add("keys", clock.t)
    clock.t += 1
    h.tick()
    sid = h.s.session_id
    assert sid is not None
    for _ in range(200):                        # idle at the desk-counter level for 200 s
        clock.t += 1
        h.tick()
    assert h.s.session_id is None
    assert len(h.storage.sessions()) == 1       # no new empty sessions every second


def test_csp_blocks_outside_connections_and_telemetry_is_sunk(client):
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    assert "connect-src 'self' ws://127.0.0.1:8765" in csp and "https:" not in csp
    sink = client.post("/mediapipe-telemetry-sink", content=b"\x00\x01", headers={"origin": "http://127.0.0.1:8765"})
    assert sink.status_code == 204


def test_vendored_mediapipe_has_no_google_telemetry_url():
    from pathlib import Path
    bundle = Path(__file__).resolve().parents[1] / "static/vendor/mediapipe/vision_bundle.mjs"
    if not bundle.exists():
        pytest.skip("assets not fetched yet (./scripts/fetch_assets.sh)")
    text = bundle.read_text()
    assert "odml.pa.googleapis.com" not in text and "/mediapipe-telemetry-sink" in text


def test_debug_recent_returns_numbers_only(client):
    d = client.get("/api/debug/recent?seconds=30").json()
    assert set(d) == {"face", "audio"} and "bl" in d["face"] and "db" in d["audio"]
