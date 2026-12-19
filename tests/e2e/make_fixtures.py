"""Build the end-to-end fixtures: a synthetic face video (.y4m) and a voice-like audio loop (.wav).

The face is drawn procedurally (no real person). The clip carries a known
"pulse" (75 bpm colour change on the skin, with the blood-volume colour
signature POS looks for) and three blinks per 8-second loop, so the end-to-end
test can check the webcam pulse, blink detection and face tracking against
known values. Chrome plays these through --use-file-for-fake-video-capture and
--use-file-for-fake-audio-capture, so no real camera or microphone is touched.

    python tests/e2e/make_fixtures.py  [out_dir]
"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS, SECONDS = 640, 480, 30, 8
PULSE_BPM = 75.0              # 1.25 Hz: exactly 10 cycles per 8-s loop, so the loop is seamless
BLINKS_S = (1.0, 3.7, 6.2)
BLINK_FRAMES = 5
PBV = np.array([0.33, 0.77, 0.53])
SR = 48000

# Geometry of the drawn face (pixels).
CX, CY = W // 2, 230
FACE_RX, FACE_RY = 118, 150
EYE_Y, EYE_DX, EYE_RX, EYE_RY = CY - 22, 50, 25, 12
SKIN = (205, 152, 124)


def _radial_shade(h, w, cx, cy, rx, ry):
    yy, xx = np.mgrid[0:h, 0:w]
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    return np.clip(1.08 - 0.32 * d, 0.55, 1.1)


def draw_face(eye_open: float = 1.0) -> tuple[Image.Image, np.ndarray]:
    """Return (RGB image, boolean skin mask). eye_open in [0, 1]."""
    img = Image.new("RGB", (W, H))
    # Background: soft wall gradient.
    yy, xx = np.mgrid[0:H, 0:W]
    bg = np.stack([96 + 30 * yy / H, 104 + 24 * yy / H, 116 + 10 * xx / W], axis=-1)
    img = Image.fromarray(bg.astype(np.uint8))
    d = ImageDraw.Draw(img)
    skin_layer = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(skin_layer)

    # Shoulders/shirt and neck.
    d.ellipse([CX - 260, CY + 210, CX + 260, CY + 520], fill=(48, 58, 82))
    d.rectangle([CX - 48, CY + 110, CX + 48, CY + 230], fill=SKIN)
    sd.rectangle([CX - 48, CY + 110, CX + 48, CY + 230], fill=255)
    # Ears.
    for sx in (-1, 1):
        box = [CX + sx * FACE_RX - 20, CY - 30, CX + sx * FACE_RX + 20, CY + 35]
        d.ellipse(box, fill=(196, 140, 114))
        sd.ellipse(box, fill=255)
    # Head.
    head = [CX - FACE_RX, CY - FACE_RY, CX + FACE_RX, CY + FACE_RY]
    d.ellipse(head, fill=SKIN)
    sd.ellipse(head, fill=255)
    # Hair.
    d.chord([CX - FACE_RX - 8, CY - FACE_RY - 14, CX + FACE_RX + 8, CY - 10], 180, 360, fill=(52, 36, 28))
    d.ellipse([CX - FACE_RX + 10, CY - FACE_RY + 22, CX + FACE_RX - 10, CY - FACE_RY + 95], fill=SKIN)
    sd.chord([CX - FACE_RX - 8, CY - FACE_RY - 14, CX + FACE_RX + 8, CY - 10], 180, 360, fill=0)
    sd.ellipse([CX - FACE_RX + 10, CY - FACE_RY + 22, CX + FACE_RX - 10, CY - FACE_RY + 95], fill=255)

    # Shading on the skin.
    arr = np.asarray(img).astype(float)
    shade = _radial_shade(H, W, CX, CY + 10, FACE_RX * 1.05, FACE_RY * 1.05)
    m = np.asarray(skin_layer) > 0
    arr[m] *= shade[m][:, None]
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)

    # Eyebrows.
    for sx in (-1, 1):
        x0 = CX + sx * EYE_DX
        d.arc([x0 - 32, EYE_Y - 36, x0 + 32, EYE_Y - 4], 200 if sx < 0 else 210, 330 if sx < 0 else 340,
              fill=(58, 40, 30), width=7)
    # Eyes.
    for sx in (-1, 1):
        ex = CX + sx * EYE_DX
        # socket shadow
        d.ellipse([ex - EYE_RX - 6, EYE_Y - EYE_RY - 7, ex + EYE_RX + 6, EYE_Y + EYE_RY + 6], fill=(170, 118, 96))
        if eye_open > 0.15:
            ry = max(2, int(EYE_RY * eye_open))
            d.ellipse([ex - EYE_RX, EYE_Y - ry, ex + EYE_RX, EYE_Y + ry], fill=(236, 232, 226))
            ir = min(10, ry + 1)
            d.ellipse([ex - 10, EYE_Y - ir, ex + 10, EYE_Y + ir], fill=(88, 62, 40))
            pr = min(4, max(1, ry - 4))
            d.ellipse([ex - 4, EYE_Y - pr, ex + 4, EYE_Y + pr], fill=(12, 10, 10))
            d.ellipse([ex + 2, EYE_Y - 5, ex + 5, EYE_Y - 2], fill=(250, 250, 250))
            d.arc([ex - EYE_RX, EYE_Y - ry - 1, ex + EYE_RX, EYE_Y + ry + 1], 180, 360, fill=(40, 26, 22), width=3)
        else:
            # closed lid: skin with a lash line
            d.ellipse([ex - EYE_RX, EYE_Y - EYE_RY, ex + EYE_RX, EYE_Y + EYE_RY], fill=(186, 132, 108))
            d.arc([ex - EYE_RX, EYE_Y - 8, ex + EYE_RX, EYE_Y + 8], 0, 180, fill=(40, 26, 22), width=3)
    # Nose.
    d.line([CX - 6, EYE_Y + 10, CX - 12, CY + 48], fill=(176, 122, 98), width=4)
    d.ellipse([CX - 22, CY + 42, CX + 22, CY + 62], fill=(190, 134, 108))
    d.ellipse([CX - 16, CY + 52, CX - 6, CY + 60], fill=(110, 66, 54))
    d.ellipse([CX + 6, CY + 52, CX + 16, CY + 60], fill=(110, 66, 54))
    d.ellipse([CX - 6, CY + 40, CX + 6, CY + 48], fill=(222, 176, 150))
    # Mouth.
    d.chord([CX - 38, CY + 78, CX + 38, CY + 112], 0, 180, fill=(160, 82, 78))
    d.chord([CX - 34, CY + 72, CX + 34, CY + 96], 180, 360, fill=(170, 92, 86))
    d.line([CX - 38, CY + 94, CX + 38, CY + 94], fill=(96, 44, 44), width=3)
    img = img.filter(ImageFilter.GaussianBlur(1.3))
    skin = np.asarray(skin_layer.filter(ImageFilter.MinFilter(9))) > 0
    return img, skin


def rgb_to_yuv420(rgb: np.ndarray) -> bytes:
    r, g, b = (rgb[..., i].astype(float) for i in range(3))
    y = 0.257 * r + 0.504 * g + 0.098 * b + 16
    u = -0.148 * r - 0.291 * g + 0.439 * b + 128
    v = 0.439 * r - 0.368 * g - 0.071 * b + 128
    sub = lambda c: c.reshape(H // 2, 2, W // 2, 2).mean(axis=(1, 3))
    planes = [np.clip(np.round(p), 0, 255).astype(np.uint8) for p in (y, sub(u), sub(v))]
    return b"".join(p.tobytes() for p in planes)


def make_video(path: Path, amp: float = 0.012, seed: int = 0) -> None:
    rng = np.random.default_rng(seed)
    open_img, skin = draw_face(1.0)
    half_img, _ = draw_face(0.45)
    closed_img, _ = draw_face(0.0)
    base = {1.0: np.asarray(open_img).astype(float), 0.45: np.asarray(half_img).astype(float),
            0.0: np.asarray(closed_img).astype(float)}
    n = FPS * SECONDS
    blink_frames = {}
    for b in BLINKS_S:
        f0 = int(b * FPS)
        for k, lvl in enumerate((0.45, 0.0, 0.0, 0.0, 0.45)[:BLINK_FRAMES]):
            blink_frames[f0 + k] = lvl
    f = PULSE_BPM / 60.0
    gain = (PBV / PBV.mean())[None, :]
    with open(path, "wb") as fh:
        fh.write(f"YUV4MPEG2 W{W} H{H} F{FPS}:1 Ip A1:1 C420jpeg\n".encode())
        for i in range(n):
            t = i / FPS
            frame = base[blink_frames.get(i, 1.0)].copy()
            pulse = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t + 0.6)
            frame[skin] *= 1.0 + amp * gain * pulse
            frame += rng.normal(0, 1.2, frame.shape)
            fh.write(b"FRAME\n")
            fh.write(rgb_to_yuv420(np.clip(frame, 0, 255)))


def make_audio(path: Path, seed: int = 1) -> None:
    """Two 'answers' (2.3 s at ~140 Hz, 2.2 s at ~170 Hz) separated by silences, looped."""
    rng = np.random.default_rng(seed)
    n = SR * SECONDS
    t = np.arange(n) / SR
    x = rng.normal(0, 10 ** (-66 / 20), n)  # room noise ~ -66 dBFS
    for (a, b, f0) in ((0.3, 2.6, 140.0), (4.2, 6.4, 170.0)):
        m = (t >= a) & (t < b)
        tt = t[m] - a
        f = f0 * (1 + 0.03 * np.sin(2 * np.pi * 5 * tt)) * (1 - 0.06 * tt / (b - a))
        phase = 2 * np.pi * np.cumsum(f) / SR
        voice = sum((1.0 / h ** 1.1) * np.sin(h * phase) * (1.6 if 3 <= h <= 6 else 1.0) for h in range(1, 16))
        # syllable-like amplitude envelope (~4 Hz) with attack/decay
        env = (0.55 + 0.45 * np.abs(np.sin(2 * np.pi * 2.0 * tt))) * np.minimum(1, tt / 0.05) * np.minimum(1, (b - a - tt) / 0.08)
        x[m] += 0.06 * voice * env
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def build(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"video": out_dir / "face.y4m", "audio": out_dir / "voice.wav", "still": out_dir / "face.png"}
    if not paths["still"].exists():
        draw_face(1.0)[0].save(paths["still"])
    if not paths["video"].exists():
        make_video(paths["video"])
    if not paths["audio"].exists():
        make_audio(paths["audio"])
    return paths


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "fixtures"
    print(build(out))
