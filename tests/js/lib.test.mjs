// node --test tests/js/
import { test } from "node:test";
import assert from "node:assert/strict";
import { yin, rmsDb, decimate2 } from "../../static/js/lib/yin.js";
import { poseFromMatrix, buildFrame, meanSkinRgb } from "../../static/js/lib/facefeatures.js";

function tone(f0, sr, n, harmonics = 5, noise = 0) {
  const x = new Float32Array(n);
  let seed = 1;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5;
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let h = 1; h <= harmonics; h++) s += Math.sin((2 * Math.PI * f0 * h * i) / sr) / h;
    x[i] = 0.2 * s + noise * rand();
  }
  return x;
}

test("YIN finds the pitch of voiced harmonic tones", () => {
  for (const f0 of [85, 120, 150, 220, 310]) {
    const x = decimate2(tone(f0, 48000, 2048, 5, 0.02));
    const r = yin(x, 24000);
    assert.ok(Math.abs(r.f0 - f0) / f0 < 0.02, `f0 ${f0} -> ${r.f0}`);
    assert.ok(r.clarity > 0.8);
  }
});

test("YIN reports noise as unvoiced", () => {
  const x = new Float32Array(1024);
  let seed = 7;
  for (let i = 0; i < x.length; i++) x[i] = ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5;
  const r = yin(x, 24000);
  assert.equal(r.f0, 0);
});

test("rmsDb of a full-scale sine is about -3 dBFS", () => {
  const x = tone(440, 48000, 4800, 1);
  assert.ok(Math.abs(rmsDb(x.map((v) => v / 0.2)) + 3.01) < 0.1);
  assert.equal(rmsDb(new Float32Array(10)), -120);
});

test("pose from an identity matrix is zero, and a yaw rotation is recovered", () => {
  const id = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  const p = poseFromMatrix(id);
  assert.ok(Math.abs(p.yaw) < 1e-9 && Math.abs(p.pitch) < 1e-9 && Math.abs(p.roll) < 1e-9);
  const a = (30 * Math.PI) / 180;
  // Rotation about y (column-major): R = [[c,0,s],[0,1,0],[-s,0,c]]
  const ry = [Math.cos(a), 0, -Math.sin(a), 0, 0, 1, 0, 0, Math.sin(a), 0, Math.cos(a), 0, 0, 0, 0, 1];
  assert.ok(Math.abs(poseFromMatrix(ry).yaw - 30) < 1e-6);
});

test("buildFrame packs blendshapes and motion; no face gives f=0", () => {
  assert.deepEqual(buildFrame(1000, { faceLandmarks: [] }, null, null).frame, { t: 1000, f: 0 });
  const lm = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5, z: 0 }));
  lm[234] = { x: 0.4, y: 0.5 };
  lm[454] = { x: 0.6, y: 0.5 };
  const cats = [
    { categoryName: "eyeBlinkLeft", score: 0.6 }, { categoryName: "eyeBlinkRight", score: 0.8 },
    { categoryName: "mouthSmileLeft", score: 0.4 }, { categoryName: "mouthSmileRight", score: 0.2 },
  ];
  const res = { faceLandmarks: [lm], faceBlendshapes: [{ categories: cats }],
    facialTransformationMatrixes: [{ data: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] }] };
  const prev = { cx: 0.49, cy: 0.5, width: 0.2, t: 967 };
  const { frame, geom } = buildFrame(1000, res, prev, [180, 120, 100]);
  assert.equal(frame.f, 1);
  assert.equal(frame.bl, 0.6);
  assert.equal(frame.sm, 0.3);
  assert.ok(Math.abs(frame.mo - 0.05) < 0.002, `motion ${frame.mo}`); // 0.01 / 0.2 width per ~1/30 s
  assert.equal(frame.r, 180);
  assert.equal(geom.width.toFixed(3), "0.200");
});

test("meanSkinRgb skips non-skin pixels", () => {
  const w = 10, h = 10;
  const px = new Uint8ClampedArray(w * h * 4);
  for (let i = 0; i < w * h; i++) {
    const skin = i % 2 === 0;
    px.set(skin ? [180, 120, 100, 255] : [20, 20, 30, 255], i * 4);
  }
  const m = meanSkinRgb(px, w, h, [{ x: 0, y: 0, w: 1, h: 1 }]);
  assert.deepEqual(m.map(Math.round), [180, 120, 100]);
});

test("motion and skin boxes respect the video aspect ratio", () => {
  const lm = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5, z: 0 }));
  lm[234] = { x: 0.4, y: 0.5 };
  lm[454] = { x: 0.6, y: 0.5 };
  const res = { faceLandmarks: [lm], faceBlendshapes: [{ categories: [] }] };
  // Move down by 0.01 of the image height on a 4:3 video = 0.0075 width units = 0.0375 face widths.
  const prev = { cx: 0.5, cy: 0.49, width: 0.2, t: 967 };
  const { frame } = buildFrame(1000, res, prev, null, 0.75);
  assert.ok(Math.abs(frame.mo - 0.0375) < 0.002, `motion ${frame.mo}`);
});
