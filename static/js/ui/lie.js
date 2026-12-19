// Lie detector tab (for fun): live Lie / Truth / Unclear meter + per-answer readings.
import { drawGauge, drawLieStrip } from "./chart.js";

const $ = (id) => document.getElementById(id);
const pct = (p) => `${Math.round(p * 100)}%`;
const WORD = { lie: "Lie?", truth: "Truth", unclear: "Unclear" };

export class LieView {
  constructor({ onReset }) {
    $("lie-reset").addEventListener("click", () => {
      onReset();
      $("lie-answers").innerHTML = "";
      this.strip = [];
      drawLieStrip($("lie-strip"), []);
    });
    this.pos = 0;
    this.target = 0;
    this.live = false;
    this.strip = [];
    drawGauge($("lie-gauge"), 0, false);
    // Animate the needle smoothly between the once-a-second updates.
    const animate = () => {
      if (Math.abs(this.target - this.pos) > 0.002 && $("tab-lie").classList.contains("active")) {
        this.pos += (this.target - this.pos) * 0.12;
        drawGauge($("lie-gauge"), this.pos, this.live);
      }
      requestAnimationFrame(animate);
    };
    requestAnimationFrame(animate);
  }

  update(lie, tracking) {
    $("lie-off").classList.toggle("hidden", tracking);
    if (!lie) return;
    const cal = $("lie-cal");
    cal.classList.toggle("hidden", lie.state !== "calibrating");
    $("lie-cal-bar").style.width = `${Math.round((lie.progress || 0) * 100)}%`;

    const p = lie.p || { lie: 0, truth: 0, unclear: 1 };
    const live = lie.state === "live";
    const v = $("lie-verdict");
    if (lie.state === "no_signal") {
      v.textContent = "No face";
      v.className = "verdict unclear";
    } else if (lie.state === "calibrating") {
      v.textContent = "Listening…";
      v.className = "verdict unclear";
    } else {
      v.textContent = WORD[lie.verdict] || "—";
      v.className = `verdict ${lie.verdict}`;
    }
    setBar($("lie-bar"), p);
    $("p-truth").textContent = pct(p.truth);
    $("p-unclear").textContent = pct(p.unclear);
    $("p-lie").textContent = pct(p.lie);

    // Needle: lie minus truth (so a big "unclear" share keeps it near the middle).
    this.target = live ? (p.lie - p.truth) : 0;
    this.live = live;
    drawGauge($("lie-gauge"), this.pos, live);

    if (lie.t) this.strip.push({ t: lie.t, p, live });
    while (this.strip.length && this.strip[this.strip.length - 1].t - this.strip[0].t > 90) this.strip.shift();
    drawLieStrip($("lie-strip"), this.strip);

    const cues = $("lie-cues");
    if (!live || !lie.cues || !lie.cues.length) {
      cues.innerHTML = `<li class="muted">${lie.state === "calibrating" ? "Learning this person's normal…" : "Waiting for a face and a voice…"}</li>`;
    } else {
      cues.innerHTML = lie.cues.map((c) => {
        const w = Math.min(50, Math.abs(c.push) * 25);
        const color = c.push > 0 ? "var(--lie)" : "var(--truth)";
        const left = c.push > 0 ? 50 : 50 - w;
        return `<li><span>${c.label}</span><span class="cue-bar"><i style="left:${left}%;width:${w}%;background:${color}"></i></span></li>`;
      }).join("");
    }

    const answers = lie.answers || [];
    $("lie-answers").innerHTML = answers.length ? answers.map((a) => {
      const top = (a.cues || []).filter((c) => c.push > 0.2).slice(0, 2).map((c) => c.label).join(", ");
      return `<li>
        <div class="a-head"><span>Answer ${a.n} · ${a.duration}s${a.latency != null ? ` · ${a.latency}s pause before` : ""} · ${timeOf(a.end)}</span><b class="${a.verdict}">${WORD[a.verdict]} ${pct(a.p[a.verdict])}</b></div>
        <div class="tri-bar">${segs(a.p)}</div>
        ${top ? `<div class="a-cues">${top}</div>` : ""}
      </li>`;
    }).join("") : `<li class="muted small">No answers yet. Ask a question; when they finish talking, the answer gets scored.</li>`;
  }
}

function segs(p) {
  return `<div class="seg truth" style="width:${p.truth * 100}%"></div><div class="seg unclear" style="width:${p.unclear * 100}%"></div><div class="seg lie" style="width:${p.lie * 100}%"></div>`;
}

function setBar(el, p) {
  const [t, u, l] = el.children;
  t.style.width = `${p.truth * 100}%`;
  u.style.width = `${p.unclear * 100}%`;
  l.style.width = `${p.lie * 100}%`;
}

function timeOf(t) {
  const d = new Date(t * 1000);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
