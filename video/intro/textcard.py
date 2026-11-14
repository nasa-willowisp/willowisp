"""Render text to a transparent 1920x1080 PNG (this ffmpeg build has no drawtext filter).

Overlay the PNG on video with ffmpeg:
  ffmpeg -i in.mp4 -loop 1 -t 3 -i card.png -filter_complex "[1]format=rgba,fade=in:st=0:d=0.3:alpha=1[t];[0][t]overlay=0:0:enable='between(t,1,4)'" out.mp4

usage:
  python textcard.py out.png "Line one" ["Line two" ...] [--size 64] [--font sans|mono|condensed|serif]
       [--pos center|lower-left|lower-third|top-left] [--color '#ffffff'] [--box] [--sub "small grey line"] [--bg '#000000']
  --bg makes an opaque full-frame card instead of a transparent one.
  --typewriter N  writes N extra PNGs out_000.png ... revealing the text character by character
"""
import argparse
from PIL import Image, ImageDraw, ImageFont

FONTS = {
    'sans': ('/System/Library/Fonts/HelveticaNeue.ttc', 0),
    'bold': ('/System/Library/Fonts/HelveticaNeue.ttc', 1),
    'condensed': ('/System/Library/Fonts/Avenir Next Condensed.ttc', 2),
    'mono': ('/System/Library/Fonts/Menlo.ttc', 0),
    'serif': ('/System/Library/Fonts/Supplemental/Georgia.ttf', 0),
}
W, H = 1920, 1080


def font(name, size):
    path, idx = FONTS[name]
    try:
        return ImageFont.truetype(path, size, index=idx)
    except OSError:
        return ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', size)


def render(lines, a, upto=None):
    img = Image.new('RGBA', (W, H), a.bg if a.bg else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f, fs = font(a.font, a.size), font('sans', int(a.size * 0.45))
    text = '\n'.join(lines)
    if upto is not None:
        text = text[:upto]
    bb = d.multiline_textbbox((0, 0), '\n'.join(lines), font=f, spacing=int(a.size * 0.3))
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    if a.pos == 'center':
        x, y = (W - tw) // 2, (H - th) // 2
    elif a.pos == 'lower-left':
        x, y = 110, H - 150 - th
    elif a.pos == 'lower-third':
        x, y = 110, int(H * 0.72)
    else:
        x, y = 110, 100
    if a.box:
        pad = int(a.size * 0.35)
        d.rectangle([x - pad, y - pad, x + tw + pad, y + th + pad + (int(a.size * 0.8) if a.sub else 0)], fill=(0, 0, 0, 170))
    d.multiline_text((x + 2, y + 3), text, font=f, fill=(0, 0, 0, 160), spacing=int(a.size * 0.3))
    d.multiline_text((x, y), text, font=f, fill=a.color, spacing=int(a.size * 0.3), align='center' if a.pos == 'center' else 'left')
    if a.sub and upto is None:
        d.text((x, y + th + int(a.size * 0.35)), a.sub, font=fs, fill='#b8c2cc')
    return img


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out'); p.add_argument('lines', nargs='+')
    p.add_argument('--size', type=int, default=64); p.add_argument('--font', default='sans')
    p.add_argument('--pos', default='center'); p.add_argument('--color', default='#ffffff')
    p.add_argument('--box', action='store_true'); p.add_argument('--sub'); p.add_argument('--bg')
    p.add_argument('--typewriter', type=int, default=0)
    a = p.parse_args()
    render(a.lines, a).save(a.out)
    if a.typewriter:
        n = len('\n'.join(a.lines))
        for i in range(a.typewriter):
            render(a.lines, a, upto=round(n * (i + 1) / a.typewriter)).save(a.out.replace('.png', f'_{i:03d}.png'))


if __name__ == '__main__':
    main()
