"""End-to-end: real server + installed Google Chrome with a FAKE camera and microphone.

Chrome plays tests/e2e/fixtures/face.y4m (a drawn face with a 75 bpm skin-colour
pulse and 3 blinks per 8 s) as the webcam and voice.wav (two spoken-like
"answers" per 8 s at ~140 and ~170 Hz) as the mic. No real device is opened.

Run:  RUN_E2E=1 .venv/bin/python -m pytest tests/e2e -s
Screenshots land in tests/e2e/artifacts/.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("RUN_E2E") != "1", reason="set RUN_E2E=1 to run the browser test")

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ART = HERE / "artifacts"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = free_port()
    db = tmp_path_factory.mktemp("db") / "e2e.db"
    log = open(tmp_path_factory.mktemp("log") / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "tracker", "--port", str(port), "--db", str(db),
                             "--log-level", "warning"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            urllib.request.urlopen(url + "/api/settings", timeout=1)
            break
        except OSError:
            time.sleep(0.25)
    else:
        proc.kill()
        pytest.fail("server did not start")
    yield url
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def page(server):
    if not Path(CHROME).exists():
        pytest.skip("Google Chrome not installed")
    sys.path.insert(0, str(HERE))
    from make_fixtures import build
    fx = build(HERE / "fixtures")
    from playwright.sync_api import sync_playwright
    ART.mkdir(exist_ok=True)
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True, args=[
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-video-capture={fx['video']}",
        f"--use-file-for-fake-audio-capture={fx['audio']}",
    ])
    ctx = browser.new_context(viewport={"width": 1480, "height": 1000}, device_scale_factor=1)
    pg = ctx.new_page()
    pg.errors, pg.external = [], []
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("request", lambda r: None if r.url.startswith((server, "data:", "blob:")) else pg.external.append(r.url))
    pg.goto(server)
    yield pg
    ctx.close()
    browser.close()
    pw.stop()


def state(pg) -> dict:
    return pg.evaluate("window.__tracker.latest") or {}


CAPTURE_JS = """() => { const f = window.__tracker.face; const v = f.video;
  const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().totalVideoFrames : null;
  return {mode: f.mode, delegate: f.delegate, fps: f.fps, video_frames: q, last_frame: f.lastFrame}; }"""


def wait_for(pg, pred, timeout=60, every=1.0, what="condition"):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = state(pg)
        if last and pred(last):
            return last
        time.sleep(every)
    cap = pg.evaluate(CAPTURE_JS)
    raise AssertionError(f"timed out waiting for {what}; capture={json.dumps(cap)[:500]}; "
                         f"last raw={json.dumps((last or {}).get('raw'))[:800]}")


def shot(pg, name):
    pg.screenshot(path=str(ART / f"{name}.png"), full_page=True)


def test_whole_app_with_fake_camera_and_mic(page, server):
    pg = page
    report = {}

    # ---- 1. start tracking from the first-run banner
    pg.click("#first-run [data-action='start']")
    st = wait_for(pg, lambda s: s["raw"].get("camera") and s["raw"].get("mic"), 30, what="camera+mic frames")
    assert pg.evaluate("window.__tracker.tracking") is True
    cap = pg.evaluate(CAPTURE_JS)
    report["capture"] = {k: cap[k] for k in ("mode", "delegate")}

    # ---- 2. face, blinks, pulse and voice against the fixture's known values
    st = wait_for(pg, lambda s: s["raw"].get("blink_rate") is not None and s["raw"].get("rppg_bpm") is not None,
                  60, what="blink rate + webcam pulse")
    raw = st["raw"]
    report["face_present"] = raw["face_present"]
    assert raw["face_present"] > 0.9
    report["blink_rate"] = raw["blink_rate"]
    assert 12 <= raw["blink_rate"] <= 32, raw["blink_rate"]       # fixture: 3 blinks / 8 s = 22.5/min
    report["rppg_bpm"], report["rppg_quality"] = raw["rppg_bpm"], raw["rppg_quality"]
    assert abs(raw["rppg_bpm"] - 75) <= 5, raw["rppg_bpm"]
    st = wait_for(pg, lambda s: s["raw"].get("f0_hz") is not None, 20, what="voice pitch")
    report["f0_hz"], report["speaking"] = st["raw"]["f0_hz"], st["raw"]["speaking"]
    assert 125 <= st["raw"]["f0_hz"] <= 185

    # ---- 3. estimates appear once the session baseline has a minute of data
    early = state(pg)["estimates"]
    report["levels_before_baseline"] = {k: early[k]["level"] for k in ("arousal", "effort", "fatigue", "valence")}
    st = wait_for(pg, lambda s: all(s["estimates"][k]["value"] is not None
                                    for k in ("arousal", "effort", "fatigue", "attention", "valence")),
                  120, every=2.0, what="all five estimates (session baseline needs ~1 min)")
    time.sleep(3)
    levels = pg.eval_on_selector_all("#cards .card .level", "els => els.map(e => e.textContent)")
    report["card_levels"] = levels
    assert all(l not in ("—", "", "no signal", "learning") for l in levels), levels
    report["readout"] = pg.inner_text("#emotion-label")
    assert report["readout"] not in ("—", "")
    shot(pg, "1-live")

    # ---- 4. keeps tracking while the tab is in the background
    other = pg.context.new_page()
    other.goto(server + "/api/settings")
    other.bring_to_front()
    report["visibility_when_backgrounded"] = pg.evaluate("document.visibilityState")
    t_before = state(pg)["t"]
    time.sleep(12)
    status = json.loads(urllib.request.urlopen(server + "/api/status").read())
    report["bg_face_present"] = status["latest"]["raw"].get("face_present")
    assert status["latest"]["t"] > t_before + 8
    # Frames from the last 5 s mean capture kept running while the page was in the background.
    assert status["latest"]["raw"]["camera"] is True and status["latest"]["raw"]["mic"] is True
    other.close()
    pg.bring_to_front()

    # ---- 5. lie detector: calibrates, goes live, scores answers
    pg.click(".tabs button[data-tab='lie']")
    st = wait_for(pg, lambda s: s.get("lie") and s["lie"]["state"] == "live", 60, what="lie meter live")
    p = st["lie"]["p"]
    assert abs(sum(p.values()) - 1) < 0.01
    st = wait_for(pg, lambda s: len(s["lie"].get("answers") or []) >= 2, 40, what="two scored answers")
    report["lie_live"] = st["lie"]["p"]
    report["lie_answers"] = [(a["duration"], a["verdict"]) for a in st["lie"]["answers"]]
    assert all(1.5 <= a["duration"] <= 3.0 for a in st["lie"]["answers"])   # fixture answers are ~2.2-2.3 s
    time.sleep(1.5)
    assert pg.inner_text("#lie-verdict") in ("Lie?", "Truth", "Unclear")
    assert pg.locator("#lie-answers li").count() >= 2
    shot(pg, "2-lie")
    pg.click("#lie-reset")
    st = wait_for(pg, lambda s: s["lie"]["state"] == "calibrating", 10, what="lie reset")

    # ---- 6. reaction test (60 s) through the real UI
    pg.click(".tabs button[data-tab='live']")
    pg.click("#btn-rt")
    pg.keyboard.press("Space")
    end = time.time() + 64
    while time.time() < end and pg.locator("#rt-close").count() == 0:
        if pg.locator(".rt-dot").count():
            time.sleep(0.25)        # a plausible human reaction time
            pg.keyboard.press("Space")
        time.sleep(0.05)
    assert pg.locator("#rt-close").count() == 1, "reaction test did not finish"
    report["reaction_result"] = pg.inner_text("#modal-box h2")
    shot(pg, "3-reaction")
    pg.click("#rt-close")
    rts = json.loads(urllib.request.urlopen(server + "/api/reaction").read())
    assert len(rts) == 1 and 200 <= rts[0]["median_ms"] <= 400

    # ---- 7. calm-baseline modal counts down and can be cancelled
    pg.click("#btn-calm")
    pg.wait_for_selector("#calm-left")
    first = pg.inner_text("#calm-left")
    time.sleep(2.5)
    assert pg.inner_text("#calm-left") != first
    pg.click("#calm-cancel")

    # ---- 8. history: today's data, a session row, drawn charts
    pg.click(".tabs button[data-tab='history']")
    pg.wait_for_selector("#day-list li[data-day]", timeout=10_000)
    pg.wait_for_selector("#session-table tbody tr.clickable", timeout=10_000)
    pg.click("#session-table tbody tr.clickable")
    time.sleep(1)
    ink = pg.evaluate("""() => { const c = document.getElementById('hist-states');
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0;
        for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; }""")
    report["history_chart_pixels"] = ink
    assert ink > 2000
    report["history_summary"] = pg.inner_text("#hist-summary")[:200]
    shot(pg, "4-history")

    # ---- 9. settings: preview toggle works (desk activity is NOT touched: it needs a macOS permission)
    pg.click(".tabs button[data-tab='settings']")
    pg.wait_for_selector("#about-body h4")
    hidden = "document.getElementById('preview-panel').classList.contains('hidden')"
    pg.click("label:has(#set-preview)")
    time.sleep(0.5)
    assert pg.evaluate(hidden) is True
    pg.click("label:has(#set-preview)")
    time.sleep(0.5)
    assert pg.evaluate(hidden) is False
    assert pg.is_checked("#set-auto")          # set automatically after the first start
    shot(pg, "5-settings")

    # ---- 10. auto-start on reload (passive use)
    pg.reload()
    wait_for(pg, lambda s: True, 10)
    pg.wait_for_function("window.__tracker && window.__tracker.tracking === true", timeout=20_000)
    st = wait_for(pg, lambda s: s["raw"].get("camera"), 20, what="camera after auto-start")
    time.sleep(4)
    report["mic_after_autostart"] = state(pg)["raw"].get("mic")

    # ---- 11. hygiene: no page errors, nothing fetched from the internet
    benign = ("favicon", "INFO: Created TensorFlow Lite")  # MediaPipe prints its info logs as console errors
    errors = [e for e in pg.errors if not any(b in e for b in benign)]
    report["console_errors"] = errors
    report["external_requests"] = pg.external
    print("\nE2E REPORT\n" + json.dumps(report, indent=2))
    (ART / "report.json").write_text(json.dumps(report, indent=2))
    assert not pg.external, pg.external
    assert not errors, errors
