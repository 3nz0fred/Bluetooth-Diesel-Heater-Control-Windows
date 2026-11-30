"""Draw the Bluetooth Diesel Heater Control app icon -> assets/icon.ico and assets/icon.png.

Run from the project root:  .\.venv\Scripts\python.exe tools\make_icon.py
"""
import math
import os
import sys

from PIL import Image, ImageDraw

BIG = 1024
SIZES = [16, 24, 32, 48, 64, 128, 256]


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def hexc(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def vgradient(size, stops, y0=0, y1=None):
    """Vertical gradient layer. stops: list of (pos 0..1, (r,g,b))."""
    w, h = size
    y1 = h if y1 is None else y1
    layer = Image.new("RGB", size)
    d = ImageDraw.Draw(layer)
    for y in range(h):
        t = min(1.0, max(0.0, (y - y0) / max(1, (y1 - y0))))
        for i in range(len(stops) - 1):
            p0, c0 = stops[i]
            p1, c1 = stops[i + 1]
            if t <= p1 or i == len(stops) - 2:
                tt = min(1.0, max(0.0, (t - p0) / (p1 - p0)))
                d.line([(0, y), (w, y)], fill=lerp(c0, c1, tt))
                break
    return layer


def flame_points(cx, top, bottom, half_w, lean=0.10, curl=0.07, n=200):
    """Closed teardrop-like flame outline: pointed tip at top, round belly."""
    h = bottom - top
    pts = []
    # Parametrise by v: 0 at tip -> 1 at bottom. Width profile: sharp tip,
    # fullest around 70%, rounded base.
    def width(v):
        base = math.sin(math.pi * min(1.0, v) ** 0.62 * 0.5 + 0.0)  # grows fast
        # round the bottom
        if v > 0.7:
            u = (v - 0.7) / 0.3
            base = math.sqrt(max(0.0, 1 - u * u)) * 1.0
            base = base * 0.98 + 0.0
            base = max(base, 0.0)
        else:
            base = math.sin((v / 0.7) ** 1.05 * math.pi / 2) ** 1.25
        return base * half_w

    def offset(v):
        # lean/curl of the centre line: tip bends sideways in an S-curve
        return h * (lean * (1 - v) ** 2 - curl * math.sin(v * math.pi) * 0.0) + \
            h * curl * math.sin((1 - v) * math.pi * 1.0) * 0.6

    right, left = [], []
    m = n // 2
    for i in range(m + 1):
        v = i / m
        y = top + v * h
        c = cx + offset(v)
        w = width(v)
        # asymmetry: left side a touch fuller
        right.append((c + w * 0.94, y))
        left.append((c - w * 1.04, y))
    return right + left[::-1][1:-1]


def build_master():
    S = BIG
    # --- background rounded square with gradient ---
    bg = vgradient((S, S), [(0, hexc("#1d2230")), (1, hexc("#0e1118"))])
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), mask)

    # --- outer flame ---
    cx = S * 0.50
    top, bottom = S * 0.15, S * 0.85
    outer = flame_points(cx, top, bottom, S * 0.255, lean=0.20)
    fmask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(fmask).polygon(outer, fill=255)
    grad = vgradient((S, S),
                     [(0, hexc("#ffb347")), (0.5, hexc("#ff5e3a")),
                      (1, hexc("#e8344a"))],
                     y0=int(top), y1=int(bottom))
    icon.paste(grad, (0, 0), fmask)

    # --- inner flame ---
    itop, ibottom = S * 0.46, S * 0.795
    inner = flame_points(cx + S * 0.004, itop, ibottom, S * 0.125, lean=0.12)
    imask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(imask).polygon(inner, fill=255)
    igrad = vgradient((S, S),
                      [(0, hexc("#fff3c8")), (1, hexc("#ffdf8a"))],
                      y0=int(itop), y1=int(ibottom))
    icon.paste(igrad, (0, 0), imask)
    return icon


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "assets")
    os.makedirs(out, exist_ok=True)
    master = build_master()
    png = master.resize((256, 256), Image.LANCZOS)
    png.save(os.path.join(out, "icon.png"))
    frames = [master.resize((s, s), Image.LANCZOS) for s in SIZES]
    frames[-1].save(os.path.join(out, "icon.ico"), format="ICO",
                    sizes=[(s, s) for s in SIZES], append_images=frames[:-1])
    if len(sys.argv) > 1:  # optional: dump preview sizes to a directory
        for s in (32, 16):
            master.resize((s, s), Image.LANCZOS).save(
                os.path.join(sys.argv[1], f"prev{s}.png"))
    print("wrote", out)


if __name__ == "__main__":
    main()
