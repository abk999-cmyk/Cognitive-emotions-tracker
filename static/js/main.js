// App wiring: capture -> WebSocket -> views.
import { FaceCapture, VIDEO_CONSTRAINTS } from "./capture/face.js";
import { AUDIO_CONSTRAINTS, VoiceCapture } from "./capture/voice.js";
import { calmBaseline, calmTick, closeModal, reactionTest } from "./ui/calibrate.js";
import { HistoryView } from "./ui/history.js";
import { LieView } from "./ui/lie.js";
import { LiveView } from "./ui/live.js";
import { SettingsView } from "./ui/settings.js";
import { TIPS } from "./ui/texts.js";

const $ = (id) => document.getElementById(id);
const app = { settings: {}, tab: "live", tracking: false, latest: null, camErr: null, micErr: null };
window.__tracker = app; // handy for debugging in the console

// ------------------------------------------------------------------ REST
async function api(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(`${method} ${url}: ${r.status}`);
  return r.json();
}

let toastTimer = null;
function toast(msg, ms = 3500) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
}

// ------------------------------------------------------------- WebSocket
const link = {
  ws: null,
  open: false,
  connect() {
    const ws = new WebSocket(`ws://${location.host}/ws`);
    this.ws = ws;
    ws.onopen = () => {
      this.open = true;
      chip("chip-server", "on");
      if (app.tab === "lie") this.send({ type: "lie", action: "start" });
    };
    ws.onclose = () => {
      this.open = false;
      chip("chip-server", "err");
      setTimeout(() => this.connect(), 1500);
    };
    ws.onmessage = (e) => onMessage(JSON.parse(e.data));
  },
  send(obj) {
    if (this.open && this.ws.readyState === 1) this.ws.send(JSON.stringify(obj));
  },
};

// Frames are batched and sent from the frame callbacks themselves (not from a
// timer), so sending keeps up even when the tab is in the background.
function batcher(type) {
  let buf = [];
  let last = 0;
  return (frame) => {
    buf.push(frame);
    const now = Date.now();
    if (now - last >= 400 || buf.length >= 60) {
      if (link.open) link.send({ type, frames: buf });
      buf = [];
      last = now;
    }
    if (buf.length > 600) buf = buf.slice(-300);
  };
}

// --------------------------------------------------------------- capture
const face = new FaceCapture({
  onFrame: batcher("face"),
  onStatus: (s) => { if (s.state === "off") chip("chip-camera", app.camErr ? "err" : ""); },
});
app.face = face; // exposed for debugging/tests

const voice = new VoiceCapture({
  onFrame: batcher("audio"),
  onStatus: (s) => {
    if (s.state === "off") chip("chip-mic", app.micErr ? "err" : "");
    if (s.state === "needs-gesture") toast("Click anywhere on the page to start the microphone", 8000);
  },
});

// One start at a time: a second click (or auto-start racing a click) reuses the first.
function startTracking() {
  if (app.tracking) return Promise.resolve();
  if (!app.starting) app.starting = doStart().finally(() => { app.starting = null; });
  return app.starting;
}

async function doStart() {
  $("btn-track").disabled = true;
  document.querySelectorAll("[data-action='start']").forEach((b) => { b.disabled = true; });
  app.camErr = app.micErr = null;
  // One request for camera + mic = one permission prompt. If permission takes a
  // while, it's usually a prompt nobody has seen yet: say where to look.
  const hint = setTimeout(() => toast("Waiting for camera/microphone permission. Look for a prompt at the top-left of this window, or a macOS dialog (it can hide behind windows). If nothing appears: System Settings → Privacy & Security → Camera and Microphone → turn on Google Chrome, then reload this page.", 20000), 5000);
  let both = null;
  try {
    both = await navigator.mediaDevices.getUserMedia({ video: VIDEO_CONSTRAINTS, audio: AUDIO_CONSTRAINTS });
  } catch (e) {
    console.warn("camera+mic together failed, trying each alone", e);
  } finally {
    clearTimeout(hint);
  }
  const results = both
    ? await Promise.allSettled([face.start(new MediaStream(both.getVideoTracks())), voice.start(new MediaStream(both.getAudioTracks()))])
    : await Promise.allSettled([face.start(), voice.start()]);
  if (results[0].status === "rejected") {
    app.camErr = results[0].reason;
    chip("chip-camera", "err");
    toast(mediaError("Camera", results[0].reason), 6000);
    console.error(results[0].reason);
  }
  if (results[1].status === "rejected") {
    app.micErr = results[1].reason;
    chip("chip-mic", "err");
    toast(mediaError("Microphone", results[1].reason), 6000);
    console.error(results[1].reason);
  }
  app.tracking = face.running || voice.running;
  $("btn-track").disabled = false;
  document.querySelectorAll("[data-action='start']").forEach((b) => { b.disabled = false; });
  renderTracking();
  // Passive by default: after the very first start, start by itself next time.
  // Offered once only, so turning it off in Settings sticks.
  if (app.tracking && !app.settings.auto_start_offered) {
    app.settings = await api("POST", "/api/settings", { auto_start: true, auto_start_offered: true });
    settingsView.render(app.settings);
    toast("Tracking will now start by itself when you open this page (change in Settings).", 6000);
  }
}

function stopTracking() {
  face.stop();
  voice.stop();
  app.tracking = false;
  renderTracking();
}

function mediaError(what, e) {
  const name = e && e.name;
  if (name === "NotAllowedError") return `${what} permission was denied. Allow it in the browser's site settings for this page.`;
  if (name === "NotFoundError") return `No ${what.toLowerCase()} found.`;
  if (name === "NotReadableError") return `${what} is busy in another app.`;
  return `${what} failed to start: ${e && e.message ? e.message : e}`;
}

function renderTracking() {
  const b = $("btn-track");
  b.textContent = app.tracking ? "Pause tracking" : "Start tracking";
  b.classList.toggle("stop", app.tracking);
  $("first-run").classList.toggle("hidden", app.tracking);
  chip("chip-camera", face.running ? "on" : app.camErr ? "err" : "");
  chip("chip-mic", voice.running ? "on" : app.micErr ? "err" : "");
  if (!face.running) $("chip-camera").querySelector("span").textContent = "Camera";
  $("chip-camera").title = face.running ? `Camera on · ${face.delegate || ""} face tracking` : "Camera off";
}

function chip(id, cls) {
  const el = $(id);
  el.classList.remove("on", "warn", "err");
  if (cls) el.classList.add(cls);
}

// ----------------------------------------------------------------- views
const live = new LiveView();
const lie = new LieView({ onReset: () => link.send({ type: "lie", action: "reset" }) });
const history = new HistoryView(api);
const settingsView = new SettingsView(api, toast, {
  onSettings: (s) => {
    app.settings = s;
    $("preview-panel").classList.toggle("hidden", s.show_preview === false);
    if (s.desk_enabled) setTimeout(() => settingsView.refresh(), 800);
  },
});

function onMessage(msg) {
  if (msg.type === "state") {
    app.latest = msg;
    live.update(msg);
    lie.update(msg.lie, app.tracking);
    if (msg.calibration) calmTick(msg.calibration);
    const s = msg.session_seconds || 0;
    $("session-clock").textContent = msg.session_id
      ? `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : "—";
    const d = msg.desk || {};
    chip("chip-desk", d.enabled ? (d.trusted === false ? "warn" : "on") : "");
    if (app.tab === "settings") settingsView.desk(d);
    if (face.running) $("chip-camera").querySelector("span").textContent = `Camera ${Math.round(face.fps)} fps`;
  } else if (msg.type === "event" && msg.event === "calibration_done") {
    closeModal();
    toast(msg.seeded && msg.seeded.length ? `Calm baseline saved (${msg.seeded.length} signals).` : "Calm baseline: not enough signal (was your face in view?)", 6000);
  }
}

// ------------------------------------------------------------------ tabs
function showTab(tab) {
  const prev = app.tab;
  app.tab = tab;
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === `tab-${tab}`));
  if (tab === "lie" && prev !== "lie") link.send({ type: "lie", action: "start" });
  if (prev === "lie" && tab !== "lie") link.send({ type: "lie", action: "stop" });
  if (tab === "history") history.refresh().catch((e) => console.error(e));
  if (tab === "settings") settingsView.refresh().catch((e) => console.error(e));
  if (tab === "live") live.draw();
  location.hash = tab;
}

document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
document.addEventListener("click", (e) => {
  const go = e.target.closest("[data-goto]");
  if (go) {
    e.preventDefault();
    showTab(go.dataset.goto);
    if (go.dataset.anchor) $(go.dataset.anchor).scrollIntoView({ behavior: "smooth" });
  }
  if (e.target.closest("[data-action='start']")) startTracking();
});
$("btn-track").addEventListener("click", () => (app.tracking ? stopTracking() : startTracking()));
$("btn-calm").addEventListener("click", () => {
  if (!app.tracking) return toast("Start tracking first");
  calmBaseline(api, toast).catch((e) => toast(String(e)));
});
$("btn-rt").addEventListener("click", () => reactionTest(api, toast, (r) => {
  $("rt-last").textContent = `Last test: ${Math.round(r.median_ms)} ms median, ${r.lapses} lapses.`;
}));

// -------------------------------------------------------------- tooltips
const tip = $("tooltip");
document.addEventListener("mouseover", (e) => {
  const t = e.target.closest("[data-tip],[data-tip-text]");
  if (!t) return;
  tip.textContent = t.dataset.tipText || TIPS[t.dataset.tip] || "";
  tip.classList.remove("hidden");
  const r = t.getBoundingClientRect();
  const x = Math.min(window.innerWidth - 340, Math.max(10, r.left - 150));
  tip.style.left = `${x}px`;
  tip.style.top = `${r.bottom + 8}px`;
});
document.addEventListener("mouseout", (e) => {
  if (e.target.closest("[data-tip],[data-tip-text]")) tip.classList.add("hidden");
});

// --------------------------------------------------------------- preview
function previewLoop() {
  if (!document.hidden && face.running) {
    if (app.tab === "live" && app.settings.show_preview !== false) face.drawPreview($("preview"));
    if (app.tab === "lie") face.drawPreview($("lie-preview"));
  }
  requestAnimationFrame(previewLoop);
}

window.addEventListener("resize", () => live.draw());

// ------------------------------------------------------------------ boot
async function boot() {
  link.connect();
  try {
    app.settings = await api("GET", "/api/settings");
    settingsView.render(app.settings);
  } catch (e) {
    chip("chip-server", "err");
  }
  $("preview-panel").classList.toggle("hidden", app.settings.show_preview === false);
  const initial = (location.hash || "#live").slice(1);
  if (["live", "history", "lie", "settings"].includes(initial)) showTab(initial);
  renderTracking();
  previewLoop();
  if (app.settings.auto_start) startTracking();
}

boot();
