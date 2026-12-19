"""Webcam pulse (remote photoplethysmography) with the POS algorithm.

Wang, den Brinker, Stuijk & de Haan (2017), "Algorithmic principles of remote
PPG", IEEE TBME 64(7). The browser sends the mean R, G, B of forehead and
cheek skin for every frame; nothing else about the image leaves the page.

POS: in short overlapping windows, normalise each colour channel by its mean,
project onto the plane orthogonal to skin tone, ``S1 = G - B``,
``S2 = -2R + G + B``, combine ``h = S1 + (sd(S1)/sd(S2)) S2`` and overlap-add.
Heart rate is the spectral peak in 42-180 bpm; quality is the SNR of de Haan &
Jeanne (2013): power near the peak and its first harmonic vs the rest of the band.

Evidence: tested on phone video, not webcams, errors of ~6-17 bpm depending
on skin tone and motion (Tang 2023, MMPD). It is shown only with a quality
flag, hidden while moving or talking, and never used for HRV.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import butter, filtfilt

FS = 30.0            # resampling rate (Hz)
MIN_BPM, MAX_BPM = 42.0, 180.0
POS_WINDOW_S = 1.6
SNR_OK_DB = 0.0      # above this the estimate is called usable (see tests for the calibration)


@dataclass
class PulseEstimate:
    bpm: float | None
    snr_db: float | None
    quality: float        # 0..1
    seconds: float        # length of usable signal used


def resample_uniform(t_s: np.ndarray, x: np.ndarray, fs: float = FS) -> tuple[np.ndarray, np.ndarray]:
    """Linear-interpolate an irregularly sampled (N,) or (N,k) signal onto a uniform grid."""
    t_s = np.asarray(t_s, dtype=float)
    x = np.asarray(x, dtype=float)
    if t_s.size < 2:
        return t_s, x
    grid = np.arange(t_s[0], t_s[-1], 1.0 / fs)
    if x.ndim == 1:
        return grid, np.interp(grid, t_s, x)
    return grid, np.stack([np.interp(grid, t_s, x[:, k]) for k in range(x.shape[1])], axis=1)


def pos(rgb: np.ndarray, fs: float = FS, window_s: float = POS_WINDOW_S) -> np.ndarray:
    """POS pulse signal from a uniformly sampled (N, 3) RGB trace."""
    rgb = np.asarray(rgb, dtype=float)
    n = rgb.shape[0]
    l = max(2, int(round(window_s * fs)))
    h = np.zeros(n)
    if n < l:
        return h
    proj = np.array([[0.0, 1.0, -1.0], [-2.0, 1.0, 1.0]])
    for start in range(0, n - l + 1):
        c = rgb[start:start + l].T                    # (3, l)
        mu = c.mean(axis=1, keepdims=True)
        if np.any(mu <= 0):
            continue
        s = proj @ (c / mu)                           # (2, l)
        sd1 = s[1].std()
        alpha = s[0].std() / sd1 if sd1 > 1e-12 else 0.0
        p = s[0] + alpha * s[1]
        h[start:start + l] += p - p.mean()
    return h


def bandpass(x: np.ndarray, fs: float = FS, lo_hz: float = 0.7, hi_hz: float = 3.5, order: int = 3) -> np.ndarray:
    if x.size < 3 * (order + 1) * 3:
        return x - x.mean() if x.size else x
    b, a = butter(order, [lo_hz / (fs / 2), hi_hz / (fs / 2)], btype="band")
    return filtfilt(b, a, x, padlen=min(3 * max(len(a), len(b)), x.size - 1))


def spectral_hr(pulse: np.ndarray, fs: float = FS) -> tuple[float | None, float | None]:
    """(bpm, SNR dB) from the dominant frequency of the pulse signal."""
    n = pulse.size
    if n < fs * 4:
        return None, None
    x = (pulse - pulse.mean()) * np.hanning(n)
    nfft = max(4096, 1 << int(np.ceil(np.log2(n * 4))))
    spec = np.abs(np.fft.rfft(x, nfft)) ** 2
    freqs = np.fft.rfftfreq(nfft, 1.0 / fs)
    band = (freqs >= MIN_BPM / 60.0) & (freqs <= MAX_BPM / 60.0)
    if not band.any() or spec[band].sum() <= 0:
        return None, None
    f_peak = freqs[band][np.argmax(spec[band])]
    wide = (freqs >= 0.5) & (freqs <= 4.0)
    sig = (np.abs(freqs - f_peak) <= 0.1) | (np.abs(freqs - 2 * f_peak) <= 0.2)
    s_pow = spec[wide & sig].sum()
    n_pow = spec[wide & ~sig].sum()
    snr = 10.0 * np.log10(s_pow / n_pow) if n_pow > 0 and s_pow > 0 else None
    return float(f_peak * 60.0), (float(snr) if snr is not None else None)


def snr_quality(snr_db: float | None) -> float:
    if snr_db is None:
        return 0.0
    return float(1.0 / (1.0 + np.exp(-(snr_db - SNR_OK_DB) / 1.5)))


def estimate_pulse(t_s: np.ndarray, rgb: np.ndarray, min_seconds: float = 6.0) -> PulseEstimate:
    """Heart rate from an irregular (N,) time vector (s) and (N,3) skin RGB means."""
    t_s = np.asarray(t_s, dtype=float)
    rgb = np.asarray(rgb, dtype=float)
    ok = np.isfinite(t_s) & np.all(np.isfinite(rgb), axis=1) & np.all(rgb > 1.0, axis=1)
    t_s, rgb = t_s[ok], rgb[ok]
    if t_s.size < 20:
        return PulseEstimate(None, None, 0.0, 0.0)
    # Use only the most recent continuous stretch (face lost -> restart).
    gaps = np.where(np.diff(t_s) > 0.5)[0]
    if gaps.size:
        t_s, rgb = t_s[gaps[-1] + 1:], rgb[gaps[-1] + 1:]
    seconds = float(t_s[-1] - t_s[0]) if t_s.size else 0.0
    fps = (t_s.size - 1) / seconds if seconds > 0 else 0.0
    if seconds < min_seconds or fps < 8.0:
        return PulseEstimate(None, None, 0.0, seconds)
    _, u = resample_uniform(t_s, rgb, FS)
    pulse = bandpass(pos(u, FS), FS)
    bpm, snr = spectral_hr(pulse, FS)
    return PulseEstimate(bpm, snr, snr_quality(snr), seconds)
