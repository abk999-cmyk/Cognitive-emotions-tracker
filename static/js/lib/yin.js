// YIN pitch estimation (de Cheveigné & Kawahara 2002) and RMS level.
// Pure functions: no DOM, runnable in node for tests.

/** Root-mean-square level in dBFS of a Float32Array (or array). */
export function rmsDb(x) {
  let s = 0;
  for (let i = 0; i < x.length; i++) s += x[i] * x[i];
  const rms = Math.sqrt(s / Math.max(1, x.length));
  return rms > 0 ? 20 * Math.log10(rms) : -120;
}

/** Halve the sample rate with a 2-tap average (cheap anti-aliasing is enough for pitch). */
export function decimate2(x) {
  const out = new Float32Array(Math.floor(x.length / 2));
  for (let i = 0; i < out.length; i++) out[i] = 0.5 * (x[2 * i] + x[2 * i + 1]);
  return out;
}

/**
 * YIN fundamental frequency.
 * @param {Float32Array} x frame (needs >= 2 periods of the lowest pitch)
 * @param {number} sampleRate
 * @param {{fmin?:number,fmax?:number,threshold?:number}} opts
 * @returns {{f0:number, clarity:number}} f0 in Hz (0 if unvoiced), clarity = 1 - aperiodicity
 */
export function yin(x, sampleRate, opts = {}) {
  const fmin = opts.fmin ?? 60;
  const fmax = opts.fmax ?? 500;
  const threshold = opts.threshold ?? 0.15;
  const tauMin = Math.max(2, Math.floor(sampleRate / fmax));
  const tauMax = Math.min(Math.floor(sampleRate / fmin), Math.floor(x.length / 2));
  const w = x.length - tauMax;
  if (w <= 0 || tauMax <= tauMin) return { f0: 0, clarity: 0 };

  // Difference function and cumulative-mean-normalised difference.
  const d = new Float32Array(tauMax + 1);
  for (let tau = 1; tau <= tauMax; tau++) {
    let s = 0;
    for (let j = 0; j < w; j++) {
      const diff = x[j] - x[j + tau];
      s += diff * diff;
    }
    d[tau] = s;
  }
  const cmnd = new Float32Array(tauMax + 1);
  cmnd[0] = 1;
  let running = 0;
  for (let tau = 1; tau <= tauMax; tau++) {
    running += d[tau];
    cmnd[tau] = running > 0 ? (d[tau] * tau) / running : 1;
  }

  // First dip below threshold, then walk to its local minimum.
  let tau = -1;
  for (let t = tauMin; t <= tauMax; t++) {
    if (cmnd[t] < threshold) {
      while (t + 1 <= tauMax && cmnd[t + 1] < cmnd[t]) t++;
      tau = t;
      break;
    }
  }
  if (tau < 0) {
    // No confident period: report the global minimum's clarity but no pitch.
    let best = tauMin;
    for (let t = tauMin; t <= tauMax; t++) if (cmnd[t] < cmnd[best]) best = t;
    return { f0: 0, clarity: Math.max(0, 1 - cmnd[best]) };
  }
  // Parabolic interpolation for sub-sample accuracy.
  let betterTau = tau;
  if (tau > 1 && tau < tauMax) {
    const s0 = cmnd[tau - 1], s1 = cmnd[tau], s2 = cmnd[tau + 1];
    const denom = 2 * (2 * s1 - s2 - s0);
    if (denom !== 0) betterTau = tau + (s2 - s0) / denom;
  }
  return { f0: sampleRate / betterTau, clarity: Math.max(0, Math.min(1, 1 - cmnd[tau])) };
}
