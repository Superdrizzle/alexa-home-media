#!/usr/bin/env python3
"""Procedural branding for Alexa Home Media.

Motif (original mark, no Amazon / Home Assistant logos): house outline,
Echo-style smart-speaker cylinder inside, cyan sound arcs, play triangle.
Palette: deep navy, Alexa cyan, HA blue accent, white.
Regenerates banner/logo/social/brand-board PNGs next to this script.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

OUT = Path(__file__).resolve().parent
NAVY = (5, 18, 38)
NAVY2 = (10, 34, 64)
CYAN = (0, 202, 255)
HA_BLUE = (3, 169, 244)
WHITE = (245, 250, 255)
SILVER = (170, 195, 215)
SS = 3  # supersample

BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(path, size):
    return ImageFont.truetype(path, int(size * SS))


def gradient(w, h, top=NAVY2, bottom=NAVY):
    img = Image.new("RGB", (w * SS, h * SS), bottom)
    d = ImageDraw.Draw(img)
    for y in range(h * SS):
        t = y / max(1, h * SS - 1)
        d.line([(0, y), (w * SS, y)],
               fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img


def glow_dot(base, cx, cy, r, color, alpha=90):
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse([(cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS],
              fill=color + (alpha,))
    base.alpha_composite(layer.filter(ImageFilter.GaussianBlur(30 * SS)))


def emblem(img, cx, cy, size, house=WHITE):
    """Draw house + speaker + arcs centred at (cx, cy), `size` = house width."""
    d = ImageDraw.Draw(img, "RGBA")
    s = size / 400.0  # design units

    def P(x, y):
        return ((cx + (x - 200) * s) * SS, (cy + (y - 200) * s) * SS)

    lw = max(2, int(15 * s * SS))
    # sound arcs (behind house, top right / left)
    for r, a in ((150, 70), (185, 45)):
        box = [P(200 - r, 185 - r), P(200 + r, 185 + r)]
        d.arc(box, start=-55, end=35, fill=CYAN + (a + 90,), width=max(2, int(9 * s * SS)))
        d.arc(box, start=145, end=235, fill=CYAN + (a + 40,), width=max(2, int(9 * s * SS)))
    # house outline: roof + walls, open bottom
    roof = [P(45, 185), P(200, 45), P(355, 185)]
    d.line(roof, fill=house + (255,), width=lw, joint="curve")
    for x in (80, 320):
        d.line([P(x, 155), P(x, 345)], fill=house + (255,), width=lw)
    d.line([P(80, 345), P(150, 345)], fill=house + (255,), width=lw)
    d.line([P(250, 345), P(320, 345)], fill=house + (255,), width=lw)
    # speaker cylinder
    body = [P(150, 190), P(250, 350)]
    d.rounded_rectangle(body, radius=int(26 * s * SS),
                        fill=(16, 42, 74, 255), outline=CYAN + (255,),
                        width=max(2, int(7 * s * SS)))
    # fabric dots
    for row in range(5):
        for col in range(5):
            x, y = 168 + col * 16, 252 + row * 18
            r = 2.6 * s * SS
            px, py = P(x, y)
            d.ellipse([px - r, py - r, px + r, py + r], fill=SILVER + (110,))
    # top light ring
    d.ellipse([P(150, 172), P(250, 208)], fill=(8, 26, 50, 255),
              outline=CYAN + (255,), width=max(2, int(8 * s * SS)))
    d.ellipse([P(182, 182), P(218, 198)], fill=CYAN + (70,))
    # play triangle
    tri = [P(188, 216), P(188, 248), P(218, 232)]
    d.polygon(tri, fill=CYAN + (255,))
    # music note, top-left inside roof
    nx, ny = P(118, 150)
    r = 11 * s * SS
    d.ellipse([nx - r, ny - r * 0.8, nx + r, ny + r * 0.8], fill=HA_BLUE + (255,))
    d.line([(nx + r * 0.85, ny), (nx + r * 0.85, ny - 44 * s * SS)],
           fill=HA_BLUE + (255,), width=max(2, int(7 * s * SS)))
    d.line([(nx + r * 0.85, ny - 44 * s * SS), (nx + 34 * s * SS, ny - 34 * s * SS)],
           fill=HA_BLUE + (255,), width=max(2, int(7 * s * SS)))


def fit_font(draw, text, path, start, max_w):
    size = start
    while size > 10:
        f = font(path, size)
        if draw.textlength(text, font=f) <= max_w * SS:
            return f, size
        size -= 2
    return font(path, size), size


def banner(w, h, name):
    img = gradient(w, h).convert("RGBA")
    glow_dot(img, w * 0.80, h * 0.5, h * 0.42, CYAN, 70)
    glow_dot(img, w * 0.08, h * 0.1, h * 0.3, HA_BLUE, 45)
    emblem(img, w * 0.80, h * 0.52, h * 0.78)
    d = ImageDraw.Draw(img)
    x = w * 0.055
    max_w = w * 0.56
    f, _ = fit_font(d, "ALEXA HOME MEDIA", BOLD, h * 0.115, max_w)
    d.text((x * SS, h * 0.20 * SS), "ALEXA HOME MEDIA", font=f, fill=WHITE)
    d.rectangle([x * SS, h * 0.375 * SS, (x + 120) * SS, (h * 0.375 + 6) * SS], fill=CYAN)
    f2, _ = fit_font(d, "HOME ASSISTANT  ·  BY VOICE", BOLD, h * 0.045, max_w)
    d.text((x * SS, h * 0.43 * SS), "HOME ASSISTANT  ·  BY VOICE", font=f2, fill=CYAN)
    f3, _ = fit_font(d, "Your media. Alexa's voice.", REG, h * 0.062, max_w)
    d.text((x * SS, h * 0.55 * SS), "Your media. Alexa's voice.", font=f3, fill=SILVER)
    f4, _ = fit_font(d, '"Alexa, ask home media to play…"', REG, h * 0.042, max_w)
    d.text((x * SS, h * 0.68 * SS), '"Alexa, ask home media to play…"', font=f4, fill=(130, 160, 185))
    img.convert("RGB").resize((w, h), Image.LANCZOS).save(OUT / name)
    print(name, w, h)


def logo(size=1024, transparent=False, name="logo.png"):
    if transparent:
        img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    else:
        img = gradient(size, size).convert("RGBA")
        glow_dot(img, size * 0.5, size * 0.52, size * 0.34, CYAN, 60)
    emblem(img, size * 0.5, size * 0.52, size * 0.80)
    img.resize((size, size), Image.LANCZOS).save(OUT / name)
    print(name, size)


def brand_board():
    w, h = 1600, 1000
    img = gradient(w, h).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.text((70 * SS, 55 * SS), "ALEXA HOME MEDIA — BRAND BOARD",
           font=font(BOLD, 44), fill=WHITE)
    d.text((70 * SS, 125 * SS), "Your media. Alexa's voice.",
           font=font(REG, 32), fill=CYAN)
    emblem(img, 360, 520, 520)
    # palette
    swatches = [("Deep Navy", "#051226", NAVY), ("Alexa Cyan", "#00CAFF", CYAN),
                ("HA Blue", "#03A9F4", HA_BLUE), ("White", "#F5FAFF", WHITE),
                ("Silver", "#AAC3D7", SILVER)]
    x = 760
    d.text((x * SS, 230 * SS), "PALETTE", font=font(BOLD, 30), fill=WHITE)
    for i, (label, hexv, col) in enumerate(swatches):
        y = 290 + i * 92
        d.rounded_rectangle([x * SS, y * SS, (x + 90) * SS, (y + 62) * SS],
                            radius=12 * SS, fill=col, outline=SILVER, width=2 * SS)
        d.text(((x + 115) * SS, (y + 4) * SS), label, font=font(BOLD, 27), fill=WHITE)
        d.text(((x + 115) * SS, (y + 38) * SS), hexv, font=font(REG, 23), fill=SILVER)
    d.text((70 * SS, 880 * SS),
           "Motif: house outline + speaker cylinder + sound arcs + play triangle. Original mark — no Amazon/HA logos.",
           font=font(REG, 25), fill=SILVER)
    d.text((70 * SS, 925 * SS),
           "Type: clean sans, wide tracking for labels. Cyan = voice/scan accent on navy.",
           font=font(REG, 25), fill=SILVER)
    img.convert("RGB").resize((w, h), Image.LANCZOS).save(OUT / "brand-board.png")
    print("brand-board.png", w, h)


if __name__ == "__main__":
    banner(1600, 640, "banner.png")
    banner(1280, 640, "social-banner.png")
    logo(1024, False, "logo.png")
    logo(1024, True, "logo-transparent.png")
    brand_board()
