// Live tab: estimate cards, readout + map, signals list, 10-minute timeline.
import { drawEmotionMap, drawSpark, drawTimeChart, legend } from "./chart.js";
import { ESTIMATES, RAW_ROWS } from "./texts.js";

const $ = (id) => document.getElementById(id);
const HISTORY_S = 600;
const fmt = (v, nd = 0) => (v == null || Number.isNaN(v) ? "—" : Number(v).toFixed(nd));

export class LiveView {
  constructor() {
    this.history = [];   // {t, arousal, effort, fatigue, attention, valence, a, v}
    this.cards = {};
    this._buildCards();
    legend($("live-legend"), ESTIMATES.map((e) => ({ label: e.label, color: e.hex })));
    this.draw();
  }

  _buildCards() {
    const root = $("cards");
    root.innerHTML = "";
    for (const e of ESTIMATES) {
      const el = document.createElement("div");
      el.className = "card nosignal";
      el.dataset.key = e.key;
      el.style.setProperty("--c", e.color);
      el.innerHTML = `
        <div class="card-head"><span>${e.label}</span><button class="info" data-tip-text="${e.tip.replace(/"/g, "&quot;")}">i</button></div>
        <div class="card-value"><span class="level">—</span><span class="num"></span></div>
        <div class="meter"><div class="meter-mid"></div><div class="meter-fill"></div></div>
        <div class="card-foot"><span class="dots" title="confidence"><i></i><i></i><i></i></span><span class="why"></span></div>
        <canvas class="spark"></canvas>`;
      root.appendChild(el);
      this.cards[e.key] = el;
    }
  }

  update(state) {
    const est = state.estimates || {};
    const row = { t: state.t };
    for (const e of ESTIMATES) {
      const d = est[e.key];
      row[e.key] = d ? d.value : null;
      this._card(e, d);
    }
    row.a = est.emotion ? est.emotion.arousal_z : null;
    row.v = est.emotion ? est.emotion.valence_z : null;
    this.history.push(row);
    while (this.history.length && state.t - this.history[0].t > HISTORY_S) this.history.shift();

    const em = est.emotion || {};
    $("emotion-label").textContent = em.label || "—";
    $("emotion-help").textContent = em.help || "";
    $("emotion-conf").innerHTML = em.label && em.label !== "Not enough signal"
      ? `${dots(em.confidence)} <span>confidence ${confWord(em.confidence)}</span>` : "";
    this._raw(state);
    this._baseline(state.baseline);
    this.draw();
  }

  _card(e, d) {
    const el = this.cards[e.key];
    const has = d && d.value != null;
    el.classList.toggle("nosignal", !has);
    el.querySelector(".level").textContent = d ? d.level : "—";
    el.querySelector(".num").textContent = has ? Math.round(d.value) : "";
    const fill = el.querySelector(".meter-fill");
    if (!has) {
      fill.style.left = "50%"; fill.style.width = "0";
    } else if (e.key === "attention") {
      fill.style.left = "0"; fill.style.width = `${d.value}%`;
    } else {
      const v = Math.max(0, Math.min(100, d.value));
      fill.style.left = `${Math.min(50, v)}%`;
      fill.style.width = `${Math.max(1, Math.abs(v - 50))}%`;
    }
    el.querySelector(".dots").innerHTML = dotsInner(d ? d.confidence : 0);
    const why = (d && d.contributors ? d.contributors : [])
      .filter((c) => c.z != null && Math.abs(c.z) >= 0.8).slice(0, 2)
      .map((c) => `${c.label} ${c.z > 0 ? "↑" : "↓"}`).join(", ");
    el.querySelector(".why").textContent = has ? (why || "near your usual") : (d && d.level === "learning" ? "learning your baseline" : "no signal");
  }

  _raw(state) {
    const raw = state.raw || {};
    const z = state.z || {};
    const desk = state.desk && state.desk.enabled;
    const html = [];
    for (const r of RAW_ROWS) {
      if (r.desk && !desk) continue;
      if (r.sep) { html.push('<div class="sep"></div>'); continue; }
      let v = raw[r.key];
      let txt;
      let na = v == null;
      if (r.key === "hr") {
        if (raw.hr != null) txt = `${fmt(raw.hr)} bpm`;
        else if (raw.rppg_bpm != null && raw.rppg_hidden_reason) { txt = `hidden: ${raw.rppg_hidden_reason}`; na = true; }
        else txt = raw.camera ? "warming up" : "—";
      } else if (r.bar) {
        txt = v == null ? "—" : `<span class="au-bar"><i style="width:${Math.min(100, v * 100)}%"></i></span>${fmt(v, 2)}`;
      } else {
        txt = v == null ? "—" : `${fmt(v * (r.scale || 1), r.nd)}${r.unit ? " " + r.unit : ""}`;
      }
      const zz = r.z ? z[r.z] : null;
      const zTxt = zz == null ? "" : `${zz > 0 ? "+" : ""}${zz.toFixed(1)}σ`;
      const zCls = zz == null ? "" : zz >= 1 ? "up" : zz <= -1 ? "down" : "";
      html.push(`<dt>${r.label}</dt><dd class="${na ? "na" : ""}">${txt}<span class="z ${zCls}">${zTxt}</span></dd>`);
    }
    if (raw.reaction_ms != null) html.push(`<div class="sep"></div><dt>Last reaction test</dt><dd>${fmt(raw.reaction_ms)} ms</dd>`);
    $("raw-list").innerHTML = html.join("");
    const fs = $("face-status");
    if (!raw.camera) fs.textContent = "Camera off";
    else if (raw.face_present == null || raw.face_present < 0.2) fs.textContent = "No face in view";
    else fs.textContent = `Face tracked · pulse ${raw.rppg_quality != null ? `quality ${Math.round(raw.rppg_quality * 100)}%` : "warming up"}`;
  }

  _baseline(b) {
    if (!b) return;
    const kinds = Object.values(b.refs || {});
    const personal = kinds.filter((k) => k === "personal").length;
    const session = kinds.filter((k) => k === "session").length;
    const pct = Math.round((b.maturity || 0) * 100);
    $("baseline-status").textContent = personal >= kinds.length / 2
      ? `Personal baseline ready (${pct}% established).`
      : session ? `Using this session's first minutes while your personal baseline builds (${pct}%).`
        : `Learning your baseline… keep the app open for a few minutes (${pct}%).`;
  }

  draw() {
    if (!document.getElementById("tab-live").classList.contains("active")) return;
    const series = ESTIMATES.map((e) => ({ key: e.key, label: e.label, color: e.hex }));
    const now = this.history.length ? this.history[this.history.length - 1].t : Date.now() / 1000;
    drawTimeChart($("live-chart"), this.history, series, {
      yMin: 0, yMax: 100, midline: 50, midlineLabel: "your usual", t0: now - HISTORY_S, t1: now, gapS: 5,
      empty: "Start tracking to see your timeline",
    });
    for (const e of ESTIMATES) {
      const vals = this.history.slice(-300).map((r) => r[e.key]);
      drawSpark(this.cards[e.key].querySelector(".spark"), vals, e.hex, { mid: e.key === "attention" ? null : 50 });
    }
    drawEmotionMap($("emotion-map"), this.history.slice(-90));
  }
}

function confWord(c) {
  return c >= 0.6 ? "high" : c >= 0.3 ? "medium" : "low";
}

function dotsInner(c) {
  const n = c >= 0.6 ? 3 : c >= 0.3 ? 2 : c > 0.05 ? 1 : 0;
  return [0, 1, 2].map((i) => `<i class="${i < n ? "on" : ""}"></i>`).join("");
}

function dots(c) {
  return `<span class="dots" style="--c: var(--valence)">${dotsInner(c)}</span>`;
}
