// Turn one MediaPipe Face Landmarker result into the compact numeric frame the
// server expects. Pure functions: runnable in node for tests.

const RAD = 180 / Math.PI;

/**
 * Head pose (degrees) from MediaPipe's 4x4 facial transformation matrix
 * (column-major Float32Array of 16). Only changes relative to the person's own
 * typical pose are used downstream, so the sign convention doesn't matter.
 */
export function poseFromMatrix(m) {
  // Rotation part R[row][col] = m[col * 4 + row]
  const r00 = m[0], r10 = m[1], r20 = m[2];
  const r21 = m[6], r22 = m[10];
  const yaw = Math.asin(Math.max(-1, Math.min(1, -r20))) * RAD;
  const pitch = Math.atan2(r21, r22) * RAD;
  const roll = Math.atan2(r10, r00) * RAD;
  return { yaw, pitch, roll };
}

/** {categoryName: score} from a blendshape Classifications entry. */
export function blendshapeMap(classifications) {
  const out = {};
  if (!classifications || !classifications.categories) return out;
  for (const c of classifications.categories) out[c.categoryName] = c.score;
  return out;
}

const avg = (a, b) => ((a ?? 0) + (b ?? 0)) / 2;
const r3 = (v) => Math.round(v * 1000) / 1000;

// Landmark indices (MediaPipe 478-point face mesh).
export const LM = { forehead: 151, cheekL: 50, cheekR: 280, edgeL: 234, edgeR: 454, nose: 1 };

// Landmark x is a fraction of image width and y of image height; `aspect` (height/width)
// converts y to width units so distances are true pixel proportions.

/** Face width (in image-width units) and centre from landmarks. */
export function faceGeometry(lm, aspect = 1) {
  const l = lm[LM.edgeL], r = lm[LM.edgeR];
  const width = Math.hypot(r.x - l.x, (r.y - l.y) * aspect);
  const cx = (l.x + r.x) / 2, cy = (l.y + r.y) / 2;
  return { width, cx, cy };
}

/** Skin regions (normalised x, y, w, h) for the webcam pulse: forehead + both cheeks. */
export function skinRois(lm, width, aspect = 1) {
  const box = (p, w, h) => ({ x: p.x - w / 2, y: p.y - h / aspect / 2, w, h: h / aspect });
  return [
    box(lm[LM.forehead], width * 0.32, width * 0.12),
    box(lm[LM.cheekL], width * 0.14, width * 0.12),
    box(lm[LM.cheekR], width * 0.14, width * 0.12),
  ];
}

/**
 * Build one face frame.
 * @param {number} t epoch ms
 * @param {object|null} result FaceLandmarkerResult (null/empty = no face)
 * @param {{cx:number, cy:number, t:number}|null} prev previous geometry for motion
 * @param {number[]|null} rgb mean skin R,G,B or null
 * @param {number} aspect video height / width
 */
export function buildFrame(t, result, prev, rgb, aspect = 1) {
  if (!result || !result.faceLandmarks || result.faceLandmarks.length === 0) {
    return { frame: { t, f: 0 }, geom: null };
  }
  const lm = result.faceLandmarks[0];
  const bs = blendshapeMap(result.faceBlendshapes && result.faceBlendshapes[0]);
  const mat = result.facialTransformationMatrixes && result.facialTransformationMatrixes[0];
  const pose = mat ? poseFromMatrix(mat.data) : { yaw: NaN, pitch: NaN, roll: NaN };
  const g = faceGeometry(lm, aspect);
  let mo = 0;
  if (prev && t > prev.t) {
    const dt = Math.min(0.2, (t - prev.t) / 1000);
    // Displacement per 1/30 s, in face widths: independent of frame rate and distance.
    const d = Math.hypot(g.cx - prev.cx, (g.cy - prev.cy) * aspect);
    mo = (d / Math.max(g.width, 1e-3)) * (1 / 30) / Math.max(dt, 1e-3);
  }
  const frame = {
    t,
    f: 1,
    bl: r3(bs.eyeBlinkLeft ?? 0),
    br: r3(bs.eyeBlinkRight ?? 0),
    jo: r3(bs.jawOpen ?? 0),
    sm: r3(avg(bs.mouthSmileLeft, bs.mouthSmileRight)),
    cs: r3(avg(bs.cheekSquintLeft, bs.cheekSquintRight)),
    bd: r3(avg(bs.browDownLeft, bs.browDownRight)),
    bi: r3(bs.browInnerUp ?? 0),
    lp: r3(avg(bs.mouthPressLeft, bs.mouthPressRight)),
    fr: r3(avg(bs.mouthFrownLeft, bs.mouthFrownRight)),
    sn: r3(avg(bs.noseSneerLeft, bs.noseSneerRight)),
    sq: r3(avg(bs.eyeSquintLeft, bs.eyeSquintRight)),
    yaw: r3(pose.yaw),
    pit: r3(pose.pitch),
    rol: r3(pose.roll),
    // Eye direction from the eyeLook blendshapes: + = towards the subject's left / up.
    gh: r3(avg(bs.eyeLookOutLeft, bs.eyeLookInRight) - avg(bs.eyeLookInLeft, bs.eyeLookOutRight)),
    gv: r3(avg(bs.eyeLookUpLeft, bs.eyeLookUpRight) - avg(bs.eyeLookDownLeft, bs.eyeLookDownRight)),
    mo: Math.round(mo * 1e5) / 1e5,
  };
  if (rgb) {
    frame.r = Math.round(rgb[0] * 100) / 100;
    frame.g = Math.round(rgb[1] * 100) / 100;
    frame.b = Math.round(rgb[2] * 100) / 100;
  }
  return { frame, geom: { cx: g.cx, cy: g.cy, width: g.width, t } };
}

/**
 * Mean RGB over several rectangles of an RGBA pixel buffer, skipping pixels that
 * are too dark/bright or not skin-like (hair, glasses rims, highlights).
 */
export function meanSkinRgb(pixels, imgW, imgH, rects) {
  let r = 0, g = 0, b = 0, n = 0;
  for (const rc of rects) {
    const x0 = Math.max(0, Math.floor(rc.x * imgW)), y0 = Math.max(0, Math.floor(rc.y * imgH));
    const x1 = Math.min(imgW, Math.ceil((rc.x + rc.w) * imgW)), y1 = Math.min(imgH, Math.ceil((rc.y + rc.h) * imgH));
    for (let y = y0; y < y1; y++) {
      for (let x = x0; x < x1; x++) {
        const i = (y * imgW + x) * 4;
        const R = pixels[i], G = pixels[i + 1], B = pixels[i + 2];
        const sum = R + G + B;
        if (sum < 60 || sum > 720 || R < G * 0.85 || R < B) continue;
        r += R; g += G; b += B; n++;
      }
    }
  }
  return n >= 20 ? [r / n, g / n, b / n] : null;
}
