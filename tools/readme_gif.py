# SPDX-License-Identifier: MIT
"""Render an asciicast v2 recording (readme_gif_record.py) to a GIF: pyte plays the terminal, PIL draws
each frame, ffmpeg makes the palette and the GIF.

  python3 tools/readme_gif.py run.cast out.gif [--max-gap 1.2] [--speed 1.0] [--fps 10]

Needs pyte, pillow and ffmpeg.

Long waits (the model thinking, the build) are cut to --max-gap seconds, so the GIF shows
everything that happened, faster than it happened. Nothing is added or reordered."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"
BOLD = "/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf"
BG, FG = (24, 24, 28), (220, 220, 214)
COLORS = {"black": (40, 40, 46), "red": (224, 108, 117), "green": (152, 195, 121),
          "brown": (229, 192, 123), "yellow": (229, 192, 123), "blue": (97, 175, 239),
          "magenta": (198, 120, 221), "cyan": (86, 182, 194), "white": (220, 220, 214)}


def events(path):
    lines = Path(path).read_text().splitlines()
    head = json.loads(lines[0])
    return head["width"], head["height"], [json.loads(l) for l in lines[1:] if l.strip()]


def squeeze(evs, max_gap, speed):
    """[(t, data)] with gaps capped and the whole sped up."""
    out, t, last = [], 0.0, 0.0
    for at, kind, data in evs:
        if kind != "o":
            continue
        t += min(at - last, max_gap) / speed
        last = at
        out.append((t, data))
    return out


def draw(screen, font, bold, cw, ch, pad):
    img = Image.new("RGB", (screen.columns * cw + 2 * pad, screen.lines * ch + 2 * pad), BG)
    d = ImageDraw.Draw(img)
    for y in range(screen.lines):
        row = screen.buffer[y]
        for x in range(screen.columns):
            c = row[x]
            if c.data == " " and c.bg == "default":
                continue
            fg = COLORS.get(c.fg, FG) if c.fg != "default" else FG
            if c.bg != "default":
                d.rectangle([pad + x * cw, pad + y * ch, pad + (x + 1) * cw, pad + (y + 1) * ch],
                            fill=COLORS.get(c.bg, BG))
            d.text((pad + x * cw, pad + y * ch), c.data, font=bold if c.bold else font, fill=fg)
    cx, cy = screen.cursor.x, screen.cursor.y
    d.rectangle([pad + cx * cw, pad + cy * ch + ch - 3, pad + (cx + 1) * cw, pad + cy * ch + ch - 1], fill=FG)
    return img


def render(cast, out, max_gap=1.2, speed=1.0, fps=10, size=15, hold=3.0):
    w, h, evs = events(cast)
    screen = pyte.Screen(w, h)
    stream = pyte.Stream(screen)
    font, bold = ImageFont.truetype(FONT, size), ImageFont.truetype(BOLD, size)
    cw = round(font.getlength("M"))
    ch = size + 5
    timeline = squeeze(evs, max_gap, speed)
    end = (timeline[-1][0] if timeline else 0) + hold
    with tempfile.TemporaryDirectory() as tmp:
        i, n, frame = 0, int(end * fps) + 1, None
        for k in range(n):
            t = k / fps
            changed = False
            while i < len(timeline) and timeline[i][0] <= t:
                stream.feed(timeline[i][1])
                i += 1
                changed = True
            if changed or frame is None:
                frame = draw(screen, font, bold, cw, ch, 12)
            frame.save(f"{tmp}/f{k:06d}.png")
        pal = f"{tmp}/pal.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(fps), "-i", f"{tmp}/f%06d.png",
                        "-vf", "palettegen=max_colors=32:stats_mode=diff", pal], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(fps), "-i", f"{tmp}/f%06d.png",
                        "-i", pal, "-lavfi", "paletteuse=dither=none:diff_mode=rectangle", out], check=True)
    return n / fps


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cast")
    ap.add_argument("out")
    ap.add_argument("--max-gap", type=float, default=1.2)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--fps", type=int, default=10)
    a = ap.parse_args()
    secs = render(a.cast, a.out, a.max_gap, a.speed, a.fps)
    print(f"{a.out}: {secs:.1f} s, {Path(a.out).stat().st_size // 1024} KB")
