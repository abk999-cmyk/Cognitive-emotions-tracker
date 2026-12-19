# Cognitive Emotions Tracker v2

A passive, local-only personal tracker. Leave it open and it estimates your
**arousal/stress, mental effort, fatigue, attention and facial expression**
from your webcam, microphone and (optionally) keyboard/mouse activity, each
compared with **your own baseline**. It also has a **lie detector tab, just for
fun**: a live Lie / Truth / Unclear meter.

- **No check-ins.** Nothing to fill in. Two optional one-click calibrations: a
  2-minute calm baseline and a 1-minute reaction test.
- **Everything stays on this Mac.** The camera and mic are analysed inside the
  browser page. Only numbers (blink rate, pitch, head pose, skin colour
  averages…) go to a small Python server on `127.0.0.1`. No video or audio is
  recorded, nothing is sent to any API, and no CDN is used at runtime.
- **No AI models of feelings.** It uses face landmarks (MediaPipe), classic
  signal processing (webcam pulse, blink and pitch tracking) and your own
  running statistics.

v1 (Flask + DeepFace + Wav2Vec2 + GPT chat) is on the `main` branch; its docs
are kept in `docs/v1/`.

## Start

```bash
./start.sh
```

The first run creates `.venv`, installs the Python packages, and downloads the
face-tracking files (~18 MB, hash-checked) into `static/vendor` and
`static/models`. It then opens the dashboard in its own Chrome window at
<http://127.0.0.1:8765>. Press **Start tracking** once. After that, tracking
starts by itself every time the page opens.

Keep the window open; it can sit behind other windows. Processing continues in
the background. A session ends after 90 seconds without your face in view,
speech or desk activity, and the next one starts when you are back.

Options: `PORT=9000 ./start.sh`, `NO_BROWSER=1 ./start.sh`.

Needs Python 3.11+ (uses `uv` if installed) and Google Chrome (other Chromium
browsers should work; Safari is untested).

## Permissions (all yours to grant)

| What | Where | Needed for |
|---|---|---|
| Camera | Chrome asks on first **Start tracking** | face, blinks, expression, webcam pulse |
| Microphone | Chrome asks on first **Start tracking** | pitch, loudness, speaking, lie meter |
| Accessibility + Input Monitoring for the app that runs `start.sh` (Terminal, iTerm, VS Code…) | System Settings → Privacy & Security | **Optional** desk activity (keystroke/click *counts*, never which keys). Off by default; turn it on in Settings, grant it, then restart `./start.sh`. |

If Chrome itself has no camera access at the macOS level, allow it under
System Settings → Privacy & Security → Camera / Microphone.

**Camera never turns on, with no error?** Quit Chrome completely (Cmd+Q) and
run `./start.sh` again. If Chrome was first started from a terminal (by running
its binary directly), macOS sends its camera and microphone requests on the
terminal's behalf and they can hang with no prompt. `start.sh` opens Chrome
through `open` to avoid this.

## What you see

**Live**
- Five cards, each 0–100 where **50 = your usual**, with a level (typical /
  elevated / high / below usual), three confidence dots and the signals
  pushing it: Arousal/stress, Mental effort, Fatigue, Attention (absolute: % of
  time facing the screen), Expression.
- A one-word **readout** (tense/stressed-looking, excited, content/calm,
  low/flat, frustrated-looking, tired…) on an arousal × expression map. It
  describes how you look, not what you feel.
- The raw signals: webcam pulse (with quality; hidden while you move or talk),
  blinks/min, blink duration, PERCLOS, long blinks, yawns, head drops, face in
  view, looking away, head movement, voice pitch, loudness, speaking time,
  AU-like expression measures and, if enabled, keystrokes/clicks per minute.

**History**: per-day and per-session timelines, summaries, CSV export, delete.

**Lie detector (for fun)**: learns how the person normally talks and looks
(~20 s), then shows live Lie / Truth / Unclear probabilities, which cues are
driving it, and a reading for each finished answer. **New person** resets it.
Nothing from this tab is saved. It reacts to nerves, effort and speaking
style, not to lies.

**Settings**: auto-start, camera preview, desk activity, baseline reset,
delete all data, and how each estimate is computed.

## How it works

```
browser page                                       python (127.0.0.1)
 camera -> MediaPipe Face Landmarker (WASM, local) ->  face frames: blendshapes,   -> hub: windows, baselines,
           + mean skin RGB of forehead/cheeks           head pose, skin RGB             estimates, lie meter
 mic    -> AudioWorklet -> YIN pitch + level       ->  audio frames: dB, f0       -> SQLite (5-s averages)
                                                       <- state once per second  <- desk counts (pynput, optional)
```

- `tracker/signals/` holds the pure signal code: `eyes.py` (blinks, PERCLOS,
  yawns, head drops), `rppg.py` (POS webcam pulse), `voice.py` (speech,
  pitch, pauses), `baseline.py` (personal EWMA baselines and z-scores),
  `states.py` (estimates and readout) and `lie.py` (the fun meter).
- `tracker/hub.py` buffers frames and computes everything once a second.
  `tracker/server.py` is the FastAPI app. `tracker/storage.py` is SQLite.
- `static/` holds the dashboard: plain ES modules, no build step.

The estimate formulas and their limits are summarised in the app under
Settings → How the estimates are computed, and in the module docstrings.

## Data

`data/tracker.db` (git-ignored) holds sessions, 5-second averages of the
numbers shown, reaction tests and your baseline. Delete single sessions in
History, or everything in Settings.

## Tests

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest              # signal processing, estimates, lie meter, hub, API
node --test tests/js/                   # YIN pitch, head pose, frame packing
RUN_E2E=1 .venv/bin/python -m pytest tests/e2e -s   # full app in headless Chrome
```

The end-to-end test builds a synthetic face video (a drawn face, not a real
person, with a known 75 bpm skin pulse and blinks) and a voice-like audio loop,
and feeds them to Chrome as a fake camera and microphone. No real device is
used. Screenshots go to `tests/e2e/artifacts/`.

## Limits, briefly

- Estimates compare you with yourself. They are not validated against how you
  feel, and named emotions can't be read reliably from faces or heartbeats.
- Webcam pulse: published errors of ~6–17 bpm, worse with movement, talking,
  darker skin and poor light. Never used for HRV.
- PERCLOS is validated on research camera systems, not laptop webcams.
- The lie meter is entertainment. Video/voice lie detection sits near chance
  on new data.
