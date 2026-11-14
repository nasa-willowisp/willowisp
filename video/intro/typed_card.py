"""Typewriter text on black: writes PNG frames (30 fps) and a matching WAV (low drone + key ticks).

usage: python typed_card.py OUTDIR DURATION_S [overlay]
  default: opaque black card, lines centred vertically (LINES)
  overlay: transparent RGBA frames, text top-left over a dark left-side gradient, to sit on footage (LINES_OVERLAY)
Each line: (start_s, chars_per_s, text, size, colour). Lines stay on screen once typed.
"""
import sys, wave, pathlib
import numpy as np
from PIL import Image, ImageDraw, ImageFont

LINES = [
    (0.25, 60, '23 FEBRUARY 1997  ·  MIR SPACE STATION', 34, '#ff5a4a'),
    (0.95, 55, 'An oxygen candle catches fire in Kvant-1.', 52, '#ffffff'),
    (1.90, 55, 'Smoke fills the station in seconds.', 52, '#ffffff'),
    (2.75, 55, 'The way to one Soyuz escape ship is cut off.', 52, '#ffffff'),
]
# overlay timing: types while the voice plays (times relative to the start of the overlay)
LINES_OVERLAY = [
    (0.10, 70, '23 FEBRUARY 1997  ·  MIR SPACE STATION', 30, '#ff5a4a'),
    (0.70, 60, 'An oxygen candle catches fire in Kvant-1.', 44, '#ffffff'),
    (1.75, 60, 'Smoke fills the station in seconds.', 44, '#ffffff'),
    (2.70, 60, 'The way to one Soyuz escape ship is cut off.', 44, '#ffffff'),
]
W, H, FPS, SR = 1920, 1080, 30, 48000
FONT = '/System/Library/Fonts/Menlo.ttc'


def main(out, dur, overlay=False):
    global LINES
    if overlay: LINES = LINES_OVERLAY
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    grad = None
    if overlay:   # dark gradient from the left so the text reads over footage
        g = np.zeros((H, W, 4), np.uint8)
        g[..., 3] = (200 * np.clip(1 - np.arange(W) / (W * 0.62), 0, 1) ** 1.3).astype(np.uint8)[None, :]
        grad = Image.fromarray(g, 'RGBA')
    fonts = {s: ImageFont.truetype(FONT, s) for s in {l[3] for l in LINES}}
    x0, gap = (150, 26) if overlay else (190, 34)
    ys, y = [], 0
    for _, _, _, s, _ in LINES:
        ys.append(y); y += int(s * 1.25) + (gap if s < 40 else 8)
    top = 120 if overlay else (H - y) // 2
    ticks = []
    n = int(round(dur * FPS))
    for i in range(n):
        t = i / FPS
        img = grad.copy() if overlay else Image.new('RGB', (W, H), (4, 5, 8))
        d = ImageDraw.Draw(img)
        shown_any = False
        for (st, cps, txt, s, col), yy in zip(LINES, ys):
            k = int(max(0.0, t - st) * cps)
            if k <= 0: continue
            shown_any = True
            part = txt[:min(k, len(txt))]
            d.text((x0, top + yy), part, font=fonts[s], fill=col)
            if k < len(txt) and (i // 8) % 2 == 0:   # cursor while typing
                bw = d.textlength(part, font=fonts[s])
                d.rectangle([x0 + bw + 4, top + yy + 4, x0 + bw + 4 + s * 0.55, top + yy + s * 1.1], fill=col)
        if shown_any:
            d.rectangle([x0 - 44, top, x0 - 38, top + y - gap], fill='#c0392b')   # red accent bar
        img.save(out / f'f{i:04d}.png')
    # audio: quiet drone + one tick per typed character
    ts = np.arange(int(dur * SR)) / SR
    a = (0.02 if overlay else 0.05) * np.sin(2 * np.pi * 55 * ts) + 0.03 * np.sin(2 * np.pi * 82.5 * ts)
    a *= np.clip(ts / 0.6, 0, 1) * np.clip((dur - ts) / 0.4, 0, 1)
    rng = np.random.default_rng(3)
    for st, cps, txt, _, _ in LINES:
        for j, ch in enumerate(txt):
            if ch == ' ': continue
            t0 = st + j / cps; i0 = int(t0 * SR); m = int(0.012 * SR)
            if i0 + m >= len(a): break
            env = np.exp(-np.arange(m) / (0.002 * SR))
            a[i0:i0 + m] += (0.05 if overlay else 0.10) * env * rng.uniform(-1, 1, m)
    pcm = (np.clip(a, -1, 1) * 32767).astype('<i2')
    with wave.open(str(out / 'typed.wav'), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())


if __name__ == '__main__':
    main(sys.argv[1], float(sys.argv[2]), len(sys.argv) > 3 and sys.argv[3] == 'overlay')
