// History tab: days, sessions, timelines and summaries from SQLite.
import { drawTimeChart, legend } from "./chart.js";
import { ESTIMATES } from "./texts.js";

const $ = (id) => document.getElementById(id);
const RAW_SERIES = [
  { key: "hr", label: "Pulse (bpm)", color: "#ff8a5b" },
  { key: "blink_rate", label: "Blinks/min", color: "#7aa2ff" },
  { key: "perclos", label: "PERCLOS %", color: "#b08cff" },
  { key: "f0_hz_s", label: "Pitch (Hz/10)", color: "#ffd166" },
];
const fmt = (v, nd = 0) => (v == null ? "—" : Number(v).toFixed(nd));

export class HistoryView {
  constructor(api) {
    this.api = api;
    this.selected = null;
    legend($("hist-legend"), ESTIMATES.map((e) => ({ label: e.label, color: e.hex })));
    legend($("hist-raw-legend"), RAW_SERIES);
    window.addEventListener("resize", () => this.points && this._draw());
  }

  async refresh() {
    const [days, sessions, rts] = await Promise.all([
      this.api("GET", "/api/days"), this.api("GET", "/api/sessions"), this.api("GET", "/api/reaction"),
    ]);
    this.sessions = sessions;
    this._days(days);
    this._sessions(sessions);
    this._rts(rts);
    if (!this.selected && days.length) await this.showDay(days[0].day);
    else if (this.selected) await (this.selected.kind === "day" ? this.showDay(this.selected.id) : this.showSession(this.selected.id));
    else this._empty();
  }

  _days(days) {
    const ul = $("day-list");
    if (!days.length) {
      ul.innerHTML = `<li class="muted">Nothing yet: history fills in while you track.</li>`;
      return;
    }
    ul.innerHTML = days.map((d) => `<li data-day="${d.day}" class="${this.selected && this.selected.id === d.day ? "active" : ""}">
      <span>${dayLabel(d.day)}</span><span class="muted">${Math.round((d.n * 5) / 60)} min</span></li>`).join("");
    ul.querySelectorAll("li[data-day]").forEach((li) => li.addEventListener("click", () => this.showDay(li.dataset.day)));
  }

  _sessions(sessions) {
    const tb = $("session-table").querySelector("tbody");
    if (!sessions.length) {
      tb.innerHTML = `<tr><td colspan="8" class="muted">No sessions yet.</td></tr>`;
      return;
    }
    tb.innerHTML = sessions.map((s) => {
      const m = s.summary || {};
      const top = (m.top_readouts || [])[0];
      return `<tr class="clickable ${this.selected && this.selected.kind === "session" && this.selected.id === s.id ? "active" : ""}" data-id="${s.id}">
        <td>${new Date(s.started_at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}${s.ended_at ? "" : " <span class=\"tag\">live</span>"}</td>
        <td>${m.minutes != null ? `${m.minutes} min` : "—"}</td>
        <td>${fmt(m.arousal)}</td><td>${fmt(m.effort)}</td><td>${fmt(m.fatigue)}</td><td>${m.attention != null ? fmt(m.attention) + "%" : "—"}</td>
        <td>${top ? `${top.label} (${Math.round(top.pct)}%)` : "—"}</td>
        <td><a class="btn" href="/api/sessions/${s.id}/export.csv" download>CSV</a> <button class="btn danger" data-del="${s.id}">Delete</button></td>
      </tr>`;
    }).join("");
    tb.querySelectorAll("tr.clickable").forEach((tr) => tr.addEventListener("click", (e) => {
      if (e.target.closest("[data-del]") || e.target.closest("a")) return;
      this.showSession(Number(tr.dataset.id));
    }));
    tb.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Delete this session's data? This can't be undone.")) return;
      await this.api("DELETE", `/api/sessions/${b.dataset.del}`);
      if (this.selected && this.selected.id === Number(b.dataset.del)) this.selected = null;
      this.refresh();
    }));
  }

  _rts(rts) {
    $("rt-list").innerHTML = rts.length ? rts.slice(0, 15).map((r) => `<li><span>${new Date(r.t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</span>
      <span>${fmt(r.median_ms)} ms${r.lapses ? ` · ${r.lapses} lapse${r.lapses > 1 ? "s" : ""}` : ""}</span></li>`).join("")
      : `<li class="muted">None yet (optional: Live → 1-min reaction test).</li>`;
  }

  async showDay(day) {
    this.selected = { kind: "day", id: day };
    const d = await this.api("GET", `/api/days/${day}`);
    $("hist-title").textContent = dayLabel(day);
    this._show(d.samples, summarise(d.samples));
    document.querySelectorAll("#day-list li").forEach((li) => li.classList.toggle("active", li.dataset.day === day));
    document.querySelectorAll("#session-table tr").forEach((tr) => tr.classList.remove("active"));
  }

  async showSession(id) {
    this.selected = { kind: "session", id };
    const d = await this.api("GET", `/api/sessions/${id}`);
    const s = (this.sessions || []).find((x) => x.id === id);
    $("hist-title").textContent = s ? `Session · ${new Date(s.started_at * 1000).toLocaleString()}` : `Session ${id}`;
    this._show(d.samples, d.summary);
    document.querySelectorAll("#session-table tr").forEach((tr) => tr.classList.toggle("active", Number(tr.dataset.id) === id));
    document.querySelectorAll("#day-list li").forEach((li) => li.classList.remove("active"));
  }

  _show(samples, summary) {
    this.points = samples.map((r) => ({ ...r, f0_hz_s: r.f0_hz != null ? r.f0_hz / 10 : null }));
    const m = summary || {};
    const stat = (v, label) => `<div class="stat"><b>${v}</b><span>${label}</span></div>`;
    $("hist-summary").innerHTML = m.n ? [
      stat(`${m.minutes} min`, "tracked"),
      stat(fmt(m.arousal), "avg arousal (50 = usual)"),
      stat(m.arousal_elevated_pct != null ? `${Math.round(m.arousal_elevated_pct)}%` : "—", "time with elevated arousal"),
      stat(fmt(m.fatigue), "avg fatigue"),
      stat(m.fatigue_elevated_pct != null ? `${Math.round(m.fatigue_elevated_pct)}%` : "—", "time with elevated fatigue"),
      stat(m.attention != null ? `${Math.round(m.attention)}%` : "—", "facing the screen"),
      stat(fmt(m.hr), "avg webcam pulse"),
      stat(fmt(m.blink_rate), "avg blinks/min"),
      stat(m.top_readouts && m.top_readouts[0] ? m.top_readouts[0].label : "—", "most common readout"),
    ].join("") : `<div class="muted">No samples.</div>`;
    this._draw();
  }

  _draw() {
    const pts = this.points || [];
    drawTimeChart($("hist-states"), pts, ESTIMATES.map((e) => ({ key: e.key, label: e.label, color: e.hex })),
      { yMin: 0, yMax: 100, midline: 50, midlineLabel: "your usual", gapS: 30, empty: "No data for this selection" });
    drawTimeChart($("hist-raw"), pts, RAW_SERIES, { gapS: 30, empty: "No data for this selection" });
  }

  _empty() {
    $("hist-title").textContent = "Nothing tracked yet";
    $("hist-summary").innerHTML = "";
    this.points = [];
    this._draw();
  }
}

function dayLabel(day) {
  const d = new Date(`${day}T12:00:00`);
  const today = new Date();
  const y = new Date(Date.now() - 86400000);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

function summarise(rows) {
  if (!rows.length) return { n: 0 };
  const mean = (k) => { const v = rows.map((r) => r[k]).filter((x) => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const share = (k) => { const v = rows.map((r) => r[k]).filter((x) => x != null); return v.length ? (100 * v.filter((x) => x >= 73.1).length) / v.length : null; };
  const counts = {};
  rows.forEach((r) => { if (r.emotion) counts[r.emotion] = (counts[r.emotion] || 0) + 1; });
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([label, c]) => ({ label, pct: (100 * c) / rows.length }));
  return { n: rows.length, minutes: Math.round((rows.length * 5) / 6) / 10, arousal: mean("arousal"), effort: mean("effort"),
    fatigue: mean("fatigue"), attention: mean("attention"), hr: mean("hr"), blink_rate: mean("blink_rate"),
    arousal_elevated_pct: share("arousal"), fatigue_elevated_pct: share("fatigue"), top_readouts: top };
}
