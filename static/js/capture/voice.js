// Microphone -> level (dBFS) + YIN pitch per ~43 ms frame. Audio is never recorded or
// sent anywhere: only (t, dB, f0, clarity) numbers go to the local server.
import { decimate2, rmsDb, yin } from "../lib/yin.js";

// The browser's voice processing is off: AGC would flatten loudness and noise
// suppression can distort pitch.
export const AUDIO_CONSTRAINTS = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 };

export class VoiceCapture {
  constructor({ onFrame, onStatus }) {
    this.onFrame = onFrame;
    this.onStatus = onStatus || (() => {});
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this.level = -120;
    this.pitch = 0;
  }

  get running() {
    return !!this.node;
  }

  start(stream = null) {
    if (this.node) return Promise.resolve();
    if (!this._starting) this._starting = this._start(stream).finally(() => { this._starting = null; });
    return this._starting;
  }

  async _start(stream) {
    this.onStatus({ state: "starting" });
    this.stream = stream || await navigator.mediaDevices.getUserMedia({ audio: AUDIO_CONSTRAINTS, video: false });
    this.ctx = new AudioContext();
    await this.ctx.audioWorklet.addModule("/static/js/capture/mic-worklet.js");
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.ctx, "mic-frames", { numberOfInputs: 1, numberOfOutputs: 0 });
    this.node.port.onmessage = (e) => this._frame(e.data);
    src.connect(this.node);
    // Without a click on the page (auto-start), Chrome may keep the AudioContext
    // suspended until the first user gesture.
    await Promise.race([this.ctx.resume(), new Promise((r) => setTimeout(r, 400))]);
    if (this.ctx.state !== "running") {
      this.onStatus({ state: "needs-gesture" });
      const resume = () => {
        if (this.ctx) this.ctx.resume();
        document.removeEventListener("pointerdown", resume);
        document.removeEventListener("keydown", resume);
      };
      document.addEventListener("pointerdown", resume);
      document.addEventListener("keydown", resume);
    }
    this.onStatus({ state: "on", sampleRate: this.ctx.sampleRate });
  }

  stop() {
    if (this.node) this.node.port.onmessage = null;
    this.node = null;
    if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
    this.stream = null;
    if (this.ctx) this.ctx.close();
    this.ctx = null;
    this.level = -120;
    this.pitch = 0;
    this.onStatus({ state: "off" });
  }

  _frame(buf) {
    const db = rmsDb(buf);
    let f0 = 0;
    let clarity = 0;
    if (db > -65) {
      const p = yin(decimate2(buf), this.ctx.sampleRate / 2);
      f0 = p.f0;
      clarity = p.clarity;
    }
    this.level = db;
    this.pitch = f0;
    this.onFrame({ t: Date.now(), db: Math.round(db * 10) / 10, f0: Math.round(f0 * 10) / 10,
      cl: Math.round(clarity * 100) / 100 });
  }
}
