// Small dependency-free canvas charts.

const GRID = "#232935";
const AXIS = "#5d6575";

export function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

/**
 * Size a canvas to its CSS box at device pixel ratio; returns a 2d context in CSS pixels,
 * or null when the canvas isn't laid out (e.g. on a hidden tab): drawing is skipped then.
 */
export function fit(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return null;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function niceTime(t, spanS) {
  const d = new Date(t * 1000);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (spanS <= 1800) return `${hh}:${mm}:${String(d.getSeconds()).padStart(2, "0")}`.slice(0, 5 + (spanS <= 300 ? 3 : 0));
  return `${hh}:${mm}`;
}

/**
 * Multi-series time chart.
 * series: [{key, label, color}], points: [{t, [key]: value|null}]
 */
export function drawTimeChart(canvas, points, series, opts = {}) {
  const fitted = fit(canvas);
  if (!fitted) return;
  const { ctx, w, h } = fitted;
  const pad = { l: 38, r: 10, t: 8, b: 20 };
  const iw = w - pad.l - pad.r;
  const ih = h - pad.t - pad.b;
  if (!points.length) {
    ctx.fillStyle = AXIS;
    ctx.font = "12px -apple-system, sans-serif";
    ctx.fillText(opts.empty || "No data yet", pad.l + 8, pad.t + ih / 2);
    return;
  }
  const t0 = opts.t0 ?? points[0].t;
  const t1 = opts.t1 ?? points[points.length - 1].t;
  const span = Math.max(1, t1 - t0);
  let yMin = opts.yMin, yMax = opts.yMax;
  if (yMin === undefined || yMax === undefined) {
    const vals = [];
    for (const p of points) for (const s of series) if (p[s.key] != null) vals.push(p[s.key]);
    const lo = vals.length ? Math.min(...vals) : 0, hi = vals.length ? Math.max(...vals) : 1;
    const padY = (hi - lo) * 0.1 || 1;
    yMin = yMin ?? lo - padY;
    yMax = yMax ?? hi + padY;
  }
  const X = (t) => pad.l + ((t - t0) / span) * iw;
  const Y = (v) => pad.t + ih - ((v - yMin) / (yMax - yMin)) * ih;

  // grid + y labels
  ctx.font = "11px -apple-system, sans-serif";
  ctx.lineWidth = 1;
  const ticks = opts.yTicks || 4;
  for (let i = 0; i <= ticks; i++) {
    const v = yMin + ((yMax - yMin) * i) / ticks;
    const y = Math.round(Y(v)) + 0.5;
    ctx.strokeStyle = GRID;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.fillStyle = AXIS;
    ctx.textAlign = "right";
    ctx.fillText(Math.abs(v) >= 100 || Number.isInteger(v) ? Math.round(v) : v.toFixed(1), pad.l - 6, y + 4);
  }
  if (opts.midline !== undefined) {
    ctx.strokeStyle = "#3a4252";
    ctx.setLineDash([4, 4]);
    const y = Math.round(Y(opts.midline)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.setLineDash([]);
    if (opts.midlineLabel) {
      ctx.fillStyle = AXIS; ctx.textAlign = "left";
      ctx.fillText(opts.midlineLabel, pad.l + 4, y - 4);
    }
  }
  // x labels
  ctx.textAlign = "center";
  ctx.fillStyle = AXIS;
  const nx = Math.max(2, Math.floor(iw / 110));
  for (let i = 0; i <= nx; i++) {
    const t = t0 + (span * i) / nx;
    ctx.fillText(niceTime(t, span), Math.min(Math.max(X(t), pad.l + 20), w - pad.r - 20), h - 5);
  }
  // series (break lines across gaps)
  const gap = opts.gapS ?? Math.max(15, span / 80);
  for (const s of series) {
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.width || 1.8;
    ctx.globalAlpha = s.alpha ?? 1;
    ctx.beginPath();
    let prevT = null;
    for (const p of points) {
      const v = p[s.key];
      if (v == null || Number.isNaN(v)) { prevT = null; continue; }
      const x = X(p.t), y = Y(Math.max(yMin, Math.min(yMax, v)));
      if (prevT === null || p.t - prevT > gap) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      prevT = p.t;
    }
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
}

export function legend(el, series) {
  el.innerHTML = series.map((s) => `<span style="--c:${s.color}">${s.label}</span>`).join("");
}

/** Tiny sparkline of values 0..100 with a 50 midline. */
export function drawSpark(canvas, values, color, { mid = 50, min = 0, max = 100 } = {}) {
  const fitted = fit(canvas);
  if (!fitted) return;
  const { ctx, w, h } = fitted;
  const Y = (v) => h - 2 - ((v - min) / (max - min)) * (h - 4);
  if (mid !== null) {
    ctx.strokeStyle = "#2a303c"; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(0, Y(mid)); ctx.lineTo(w, Y(mid)); ctx.stroke();
    ctx.setLineDash([]);
  }
  if (values.length < 2) return;
  ctx.strokeStyle = color; ctx.lineWidth = 1.5;
  ctx.beginPath();
  let started = false;
  values.forEach((v, i) => {
    const x = (i / (values.length - 1)) * w;
    if (v == null) { started = false; return; }
    if (!started) { ctx.moveTo(x, Y(v)); started = true; } else ctx.lineTo(x, Y(v));
  });
  ctx.stroke();
}

/** Arousal (y) vs expression (x) map with a fading trail. zs in [-3, 3]. */
export function drawEmotionMap(canvas, trail) {
  const fitted = fit(canvas);
  if (!fitted) return;
  const { ctx, w, h } = fitted;
  const m = 16;
  const X = (v) => m + ((Math.max(-3, Math.min(3, v)) + 3) / 6) * (w - 2 * m);
  const Y = (v) => h - m - ((Math.max(-3, Math.min(3, v)) + 3) / 6) * (h - 2 * m);
  ctx.fillStyle = "#12161d";
  ctx.fillRect(m, m, w - 2 * m, h - 2 * m);
  ctx.strokeStyle = "#2a303c";
  ctx.beginPath();
  ctx.moveTo(X(0), m); ctx.lineTo(X(0), h - m);
  ctx.moveTo(m, Y(0)); ctx.lineTo(w - m, Y(0));
  ctx.stroke();
  // "usual" zone
  ctx.strokeStyle = "#323a49"; ctx.setLineDash([3, 3]);
  ctx.strokeRect(X(-1), Y(1), X(1) - X(-1), Y(-1) - Y(1));
  ctx.setLineDash([]);
  ctx.font = "11px -apple-system, sans-serif";
  ctx.fillStyle = "#6b7383";
  ctx.textAlign = "left"; ctx.fillText("tense", m + 5, m + 14); ctx.fillText("low", m + 5, h - m - 6);
  ctx.textAlign = "right"; ctx.fillText("excited", w - m - 5, m + 14); ctx.fillText("calm", w - m - 5, h - m - 6);
  ctx.textAlign = "center"; ctx.fillText("usual", X(0), Y(0) + 4 + 18);
  ctx.save(); ctx.translate(9, h / 2); ctx.rotate(-Math.PI / 2); ctx.fillText("arousal →", 0, 0); ctx.restore();
  ctx.fillText("expression →", w / 2, h - 3);
  const pts = trail.filter((p) => p.a != null || p.v != null);
  pts.forEach((p, i) => {
    const age = (i + 1) / pts.length;
    ctx.fillStyle = `rgba(255, 209, 102, ${0.08 + 0.4 * age * age})`;
    ctx.beginPath(); ctx.arc(X(p.v ?? 0), Y(p.a ?? 0), 2.5, 0, Math.PI * 2); ctx.fill();
  });
  const last = pts[pts.length - 1];
  if (last) {
    ctx.fillStyle = "#ffd166";
    ctx.beginPath(); ctx.arc(X(last.v ?? 0), Y(last.a ?? 0), 6, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "rgba(255,209,102,0.35)"; ctx.lineWidth = 6;
    ctx.beginPath(); ctx.arc(X(last.v ?? 0), Y(last.a ?? 0), 10, 0, Math.PI * 2); ctx.stroke();
  }
}

/** Semicircle gauge from Truth (left) through Unclear to Lie (right). pos in [-1, 1]. */
export function drawGauge(canvas, pos, active) {
  const fitted = fit(canvas);
  if (!fitted) return;
  const { ctx, w, h } = fitted;
  const cx = w / 2, cy = h - 18, r = Math.min(w / 2 - 20, h - 34);
  const seg = (a0, a1, color) => {
    ctx.strokeStyle = color; ctx.lineWidth = 16; ctx.lineCap = "butt";
    ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI + a0 * Math.PI, Math.PI + a1 * Math.PI); ctx.stroke();
  };
  seg(0, 0.33, css("--truth"));
  seg(0.335, 0.665, "#4a5263");
  seg(0.67, 1, css("--lie"));
  ctx.fillStyle = "#6b7383"; ctx.font = "11px -apple-system, sans-serif"; ctx.textAlign = "center";
  ctx.fillText("TRUTH", cx - r + 10, cy + 14); ctx.fillText("LIE", cx + r - 10, cy + 14);
  const a = Math.PI + ((Math.max(-1, Math.min(1, pos)) + 1) / 2) * Math.PI;
  ctx.strokeStyle = active ? "#e6e9ef" : "#4a5263"; ctx.lineWidth = 3; ctx.lineCap = "round";
  ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + Math.cos(a) * (r - 12), cy + Math.sin(a) * (r - 12)); ctx.stroke();
  ctx.fillStyle = active ? "#e6e9ef" : "#4a5263";
  ctx.beginPath(); ctx.arc(cx, cy, 6, 0, Math.PI * 2); ctx.fill();
}

/** Rolling strip: one column per second, stacked truth (bottom) / unclear / lie (top). */
export function drawLieStrip(canvas, samples, spanS = 90) {
  const fitted = fit(canvas);
  if (!fitted) return;
  const { ctx, w, h } = fitted;
  if (!samples.length) return;
  const now = samples[samples.length - 1].t;
  const colW = w / spanS;
  const colors = { truth: css("--truth"), unclear: "#4a5263", lie: css("--lie") };
  for (const s of samples) {
    const x = w - (now - s.t + 1) * colW;
    if (x + colW < 0) continue;
    let y = h;
    for (const k of ["truth", "unclear", "lie"]) {
      const hh = s.p[k] * h;
      ctx.fillStyle = colors[k];
      ctx.globalAlpha = s.live ? 1 : 0.35;
      ctx.fillRect(x, y - hh, Math.ceil(colW) + 0.5, hh);
      y -= hh;
    }
  }
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "rgba(14,17,23,0.6)";
  ctx.beginPath(); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.stroke();
}
