// Webcam -> MediaPipe Face Landmarker -> numeric features. Frames never leave this page:
// only the numbers built by buildFrame() are sent to the local server.
import { FaceLandmarker, FilesetResolver } from "../../vendor/mediapipe/vision_bundle.mjs";
import { buildFrame, faceGeometry, meanSkinRgb, skinRois } from "../lib/facefeatures.js";

export const VIDEO_CONSTRAINTS = { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 }, facingMode: "user" };
const SAMPLE_W = 320; // pixels sampled for the skin colour (downscaled copy of the frame)
const TARGET_FPS = 30;

export class FaceCapture {
  constructor({ onFrame, onStatus }) {
    this.onFrame = onFrame;
    this.onStatus = onStatus || (() => {});
    this.video = document.createElement("video");
    this.video.muted = true;
    this.video.playsInline = true;
    // Kept in the page (invisible) so Chrome keeps its current frame fresh for the preview.
    this.video.style.cssText = "position:fixed;right:0;bottom:0;width:2px;height:2px;opacity:0;pointer-events:none";
    document.body.appendChild(this.video);
    this.canvas = document.createElement("canvas");
    this.ctx = this.canvas.getContext("2d", { willReadFrequently: true });
    this.landmarker = null;
    this.stream = null;
    this.running = false;
    this.prevGeom = null;
    this.lastResult = null;
    this.lastRois = null;
    this.fps = 0;
    this._frames = 0;
    this._fpsT = performance.now();
    this.delegate = null;
  }

  async _createLandmarker() {
    const fileset = await FilesetResolver.forVisionTasks("/static/vendor/mediapipe/wasm");
    const opts = (delegate) => ({
      baseOptions: { modelAssetPath: "/static/models/face_landmarker.task", delegate },
      outputFaceBlendshapes: true,
      outputFacialTransformationMatrixes: true,
      runningMode: "VIDEO",
      numFaces: 1,
    });
    try {
      this.landmarker = await FaceLandmarker.createFromOptions(fileset, opts("GPU"));
      this.delegate = "GPU";
    } catch (e) {
      console.warn("GPU delegate unavailable, using CPU", e);
      this.landmarker = await FaceLandmarker.createFromOptions(fileset, opts("CPU"));
      this.delegate = "CPU";
    }
  }

  /** Start from an already-granted stream (preferred: one permission prompt for camera+mic) or ask itself. */
  start(stream = null) {
    if (this.running) return Promise.resolve();
    if (!this._starting) this._starting = this._start(stream).finally(() => { this._starting = null; });
    return this._starting;
  }

  async _start(stream) {
    this.onStatus({ state: "starting" });
    this.stream = stream || await navigator.mediaDevices.getUserMedia({ video: VIDEO_CONSTRAINTS, audio: false });
    this.video.srcObject = this.stream;
    await this.video.play();
    if (!this.landmarker) await this._createLandmarker();
    this.running = true;
    this.onStatus({ state: "on", delegate: this.delegate });
    // Chrome: read every camera frame straight from the track (no dependence on the
    // <video> element, and not throttled in background tabs). Elsewhere: worker ticks.
    if (typeof MediaStreamTrackProcessor !== "undefined") this._readTrack();
    else this._loop();
  }

  async _readTrack() {
    this.mode = "track";
    const track = this.stream.getVideoTracks()[0];
    const reader = new MediaStreamTrackProcessor({ track, maxBufferSize: 2 }).readable.getReader();
    this.reader = reader;
    try {
      while (this.running && this.reader === reader) {
        const { value, done } = await reader.read();
        if (done) break;
        try {
          if (this.running) this._analyse(value, value.displayWidth, value.displayHeight);
        } finally {
          value.close();
        }
      }
    } catch (e) {
      if (this.running) console.error("camera frame reader stopped", e);
    }
  }

  stop() {
    this.running = false;
    if (this.ticker) this.ticker.postMessage({ fps: 0 });
    if (this.reader) this.reader.cancel().catch(() => {});
    this.reader = null;
    if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.video.srcObject = null;
    this.prevGeom = null;
    this.lastResult = null;
    this.fps = 0;
    this.onStatus({ state: "off" });
  }

  _loop() {
    // Fallback: ticks come from a worker so processing continues while the tab is hidden.
    this.mode = "ticker";
    if (!this.ticker) {
      this.ticker = new Worker("/static/js/capture/ticker-worker.js");
      this.ticker.onmessage = () => this._process();
    }
    this.ticker.postMessage({ fps: TARGET_FPS });
  }

  _process() {
    if (!this.running || this._busy) return;
    const v = this.video;
    // Skip ticks with no new camera frame.
    const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().totalVideoFrames : NaN;
    if (q === this._lastFrameCount && v.currentTime === this._lastTime) return;
    this._lastFrameCount = q;
    this._lastTime = v.currentTime;
    this._busy = true;
    try {
      if (v.readyState >= 2 && v.videoWidth > 0) this._analyse(v, v.videoWidth, v.videoHeight);
    } finally {
      this._busy = false;
    }
  }

  /** Analyse one camera image (a <video> element or a VideoFrame of size w x h). */
  _analyse(src, w, h) {
    try {
      const t = Date.now();
      const result = this.landmarker.detectForVideo(src, performance.now());
      let rgb = null;
      let rois = null;
      const aspect = h / w;
      if (result.faceLandmarks && result.faceLandmarks.length) {
        const lm = result.faceLandmarks[0];
        rois = skinRois(lm, faceGeometry(lm, aspect).width, aspect);
        rgb = this._skinColour(src, aspect, rois);
      }
      const { frame, geom } = buildFrame(t, result, this.prevGeom, rgb, aspect);
      this.lastFrame = frame;
      this.prevGeom = geom;
      this.lastResult = result;
      this.lastRois = rois;
      this.onFrame(frame);
      this._frames++;
      const now = performance.now();
      if (now - this._fpsT >= 1000) {
        this.fps = (this._frames * 1000) / (now - this._fpsT);
        this._frames = 0;
        this._fpsT = now;
      }
    } catch (e) {
      console.error("face processing failed", e);
    }
  }

  _skinColour(src, aspect, rois) {
    const h = Math.round(SAMPLE_W * aspect);
    if (this.canvas.width !== SAMPLE_W || this.canvas.height !== h) {
      this.canvas.width = SAMPLE_W;
      this.canvas.height = h;
    }
    this.ctx.drawImage(src, 0, 0, SAMPLE_W, h);
    // Read only the bounding box of the regions, not the whole frame.
    const xs = rois.flatMap((r) => [r.x, r.x + r.w]);
    const ys = rois.flatMap((r) => [r.y, r.y + r.h]);
    const x0 = Math.max(0, Math.floor(Math.min(...xs) * SAMPLE_W));
    const y0 = Math.max(0, Math.floor(Math.min(...ys) * h));
    const x1 = Math.min(SAMPLE_W, Math.ceil(Math.max(...xs) * SAMPLE_W));
    const y1 = Math.min(h, Math.ceil(Math.max(...ys) * h));
    if (x1 - x0 < 2 || y1 - y0 < 2) return null;
    const img = this.ctx.getImageData(x0, y0, x1 - x0, y1 - y0);
    const local = rois.map((r) => ({
      x: (r.x * SAMPLE_W - x0) / (x1 - x0), y: (r.y * h - y0) / (y1 - y0),
      w: (r.w * SAMPLE_W) / (x1 - x0), h: (r.h * h) / (y1 - y0),
    }));
    return meanSkinRgb(img.data, img.width, img.height, local);
  }

  /** Draw the camera image plus face box and skin regions onto a visible canvas. */
  drawPreview(canvas, { mirror = true } = {}) {
    const v = this.video;
    if (!this.running || v.readyState < 2) return false;
    const w = canvas.clientWidth || 320;
    const h = Math.round((w * v.videoHeight) / v.videoWidth) || 240;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const c = canvas.getContext("2d");
    c.save();
    if (mirror) {
      c.translate(w, 0);
      c.scale(-1, 1);
    }
    c.drawImage(v, 0, 0, w, h);
    const res = this.lastResult;
    if (res && res.faceLandmarks && res.faceLandmarks.length) {
      const lm = res.faceLandmarks[0];
      c.fillStyle = "rgba(120, 220, 255, 0.55)";
      for (let i = 0; i < lm.length; i += 6) c.fillRect(lm[i].x * w - 1, lm[i].y * h - 1, 2, 2);
      if (this.lastRois) {
        c.strokeStyle = "rgba(255, 170, 90, 0.9)";
        c.lineWidth = 1.5;
        for (const r of this.lastRois) c.strokeRect(r.x * w, r.y * h, r.w * w, r.h * h);
      }
    }
    c.restore();
    return true;
  }
}
