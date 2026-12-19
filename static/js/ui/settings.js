// Settings tab.
import { ABOUT } from "./texts.js";

const $ = (id) => document.getElementById(id);

export class SettingsView {
  constructor(api, toast, { onSettings }) {
    this.api = api;
    this.toast = toast;
    this.onSettings = onSettings;
    $("about-body").innerHTML = ABOUT.map(([h, p]) => `<div><h4>${h}</h4><p>${p}</p></div>`).join("");
    const bind = (id, key) => $(id).addEventListener("change", async (e) => {
      const s = await api("POST", "/api/settings", { [key]: e.target.checked });
      this.render(s);
      onSettings(s);
    });
    bind("set-auto", "auto_start");
    bind("set-preview", "show_preview");
    bind("set-desk", "desk_enabled");
    $("btn-reset-baseline").addEventListener("click", async () => {
      if (!confirm("Forget your learned baseline? Estimates will re-learn from scratch.")) return;
      await api("POST", "/api/baseline/reset");
      toast("Baseline reset");
    });
    $("btn-delete-all").addEventListener("click", async () => {
      if (!confirm("Delete ALL tracked data, reaction tests and your baseline? This can't be undone.")) return;
      await api("DELETE", "/api/data");
      toast("All data deleted");
      this.refresh();
    });
  }

  render(s) {
    $("set-auto").checked = !!s.auto_start;
    $("set-preview").checked = !!s.show_preview;
    $("set-desk").checked = !!s.desk_enabled;
  }

  async refresh() {
    const st = await this.api("GET", "/api/status");
    this.render(st.settings);
    $("db-size").textContent = `Database size: ${(st.db_bytes / 1e6).toFixed(2)} MB`;
    this.desk(st.desk);
    const b = st.latest && st.latest.baseline;
    if (b) $("set-baseline").textContent = `Baseline ${Math.round(b.maturity * 100)}% established.`;
  }

  desk(d) {
    const el = $("desk-status");
    if (!d) return;
    if (!d.enabled) el.textContent = "Off.";
    else if (d.trusted === false || d.error) el.innerHTML = `<span style="color:var(--warn)">${d.error || "Not permitted by macOS yet."}</span>`;
    else el.textContent = "On: counting keystrokes and clicks (counts only).";
  }
}
