// Optional one-click calibrations: 2-min calm baseline and a 1-min reaction test.

const $ = (id) => document.getElementById(id);

function openModal(html) {
  $("modal-box").innerHTML = html;
  $("modal").classList.remove("hidden");
}

export function closeModal() {
  $("modal").classList.add("hidden");
  $("modal-box").innerHTML = "";
}

/** Calm baseline: the server collects 2 minutes of signals and seeds your baseline with them. */
export async function calmBaseline(api, toast) {
  const st = await api("POST", "/api/calibration/calm/start");
  openModal(`<h2>Calm baseline</h2>
    <p>Sit comfortably, face the screen and breathe normally. Talking isn't needed.</p>
    <div class="countdown" id="calm-left">${fmtS(st.remaining)}</div>
    <div class="modal-actions"><button class="btn" id="calm-cancel">Cancel</button></div>`);
  $("calm-cancel").onclick = async () => {
    await api("POST", "/api/calibration/calm/cancel");
    closeModal();
    toast("Calm baseline cancelled");
  };
}

/** Called with each server state while the calm baseline is running. */
export function calmTick(calibration) {
  const el = $("calm-left");
  if (el && calibration) el.textContent = fmtS(calibration.remaining);
}

function fmtS(s) {
  return `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
}

/** 60-second psychomotor-vigilance-style reaction test. */
export function reactionTest(api, toast, onDone) {
  const DURATION = 60_000;
  openModal(`<h2>1-minute reaction test</h2>
    <p>Press <b>space</b> (or click the box) as soon as the red dot appears. Don't press early.</p>
    <div class="rt-stage" id="rt-stage"><span class="muted">Press space to begin</span></div>
    <div class="muted small" id="rt-info"></div>
    <div class="modal-actions"><button class="btn" id="rt-cancel">Cancel</button></div>`);
  const stage = $("rt-stage");
  const rts = [];
  let falseStarts = 0;
  let started = false;
  let shownAt = null;
  let timer = null;
  let endAt = 0;

  const info = () => { $("rt-info").textContent = `${rts.length} responses · ${falseStarts} early presses`; };
  const schedule = () => {
    stage.innerHTML = "";
    shownAt = null;
    if (performance.now() >= endAt) return finish();
    timer = setTimeout(() => {
      stage.innerHTML = '<div class="rt-dot"></div>';
      shownAt = performance.now();
    }, 2000 + Math.random() * 4000);
  };
  const press = () => {
    if (!started) {
      started = true;
      endAt = performance.now() + DURATION;
      schedule();
      return;
    }
    if (shownAt === null) {
      falseStarts++;
      clearTimeout(timer);
      stage.innerHTML = '<span class="muted">Too early</span>';
      info();
      setTimeout(schedule, 700);
      return;
    }
    rts.push(performance.now() - shownAt);
    stage.innerHTML = `<span>${Math.round(rts[rts.length - 1])} ms</span>`;
    shownAt = null;
    info();
    setTimeout(schedule, 400);
  };
  const onKey = (e) => {
    if (e.code === "Space") { e.preventDefault(); press(); }
  };
  const cleanup = () => {
    clearTimeout(timer);
    document.removeEventListener("keydown", onKey);
  };
  async function finish() {
    cleanup();
    try {
      const r = await api("POST", "/api/reaction", { rts, false_starts: falseStarts });
      const vs = r.z_vs_usual == null ? "First test: this starts your reaction-time baseline."
        : r.z_vs_usual > 1 ? "Slower than your usual." : r.z_vs_usual < -1 ? "Faster than your usual." : "About your usual.";
      openModal(`<h2>${Math.round(r.median_ms)} ms</h2><p>Median reaction time · ${r.lapses} lapses (≥500 ms) · ${r.false_starts} early presses</p>
        <p>${vs} It feeds the fatigue estimate for the next 30 minutes.</p>
        <div class="modal-actions"><button class="btn primary" id="rt-close">Done</button></div>`);
      $("rt-close").onclick = closeModal;
      onDone && onDone(r);
    } catch (e) {
      closeModal();
      toast("Not enough responses to score the test");
    }
  }
  stage.addEventListener("mousedown", press);
  document.addEventListener("keydown", onKey);
  $("rt-cancel").onclick = () => { cleanup(); closeModal(); };
}
