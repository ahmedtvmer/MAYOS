"""Generate the #886 raster brand assets from the dumbbell-M geometry.

The geometry matches `assets/brand/mark-red.svg` at the repo root and
`MayosBrandMark` in `lib/src/core/ui/mayos_logo.dart`; no SVG renderer is
needed. Re-running rewrites the icons from the geometry.

Usage (from the repo root):
    python mobile/tool/make_brand_assets.py mobile
    python mobile/tool/make_brand_assets.py mobile --wallpaper   # one-off
    python mobile/tool/make_brand_assets.py mobile --ios         # iOS only
    python mobile/tool/make_brand_assets.py mobile --new-year    # phone icons only

iOS (#918) gets its icon and launch image in `ios/Runner/Assets.xcassets`.

`--new-year` puts snow and a Santa hat on the phone icons (#1273): Android
launcher, home-screen web icons and the landing page's. Revert the commit that
added them to bring the normal icons back.

`--wallpaper` converts the gym photos to black and white. It was run once on
2026-11-27 (see `mobile/assets/ATTRIBUTION.md`); running it again would boost
the contrast a second time, so it is off by default. Afterwards run
`dart run flutter_launcher_icons` in `mobile/` to refresh the Android mipmaps.
"""
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

MOBILE = Path(sys.argv[1])
CHARCOAL = (0x14, 0x14, 0x14)
ICON_RED = (0xB3, 0x00, 0x1B)   # app-icon-charcoal.svg mark colour: the logo red (Thomas, 2026-11-28)
LOGO_RED = (0xB3, 0x00, 0x1B)   # in-app mark
WORD = (0xF5, 0xF5, 0xF4)
SNOW = (0xF5, 0xF7, 0xFA, 0xFF)
HAT = (0xD9, 0x15, 0x2F, 0xFF)
TRIM = (0xC9, 0xC4, 0xBD, 0xFF)
SS = 4  # supersampling

V = [(144, 176), (256, 330), (368, 176)]
HALF = 17
BARS = [((108, 138, 180, 374), 36), ((332, 138, 404, 374), 36), ((60, 192, 100, 320), 20), ((412, 192, 452, 320), 20)]
BOUNDS = (56, 136, 456, 376)  # tight box, 400 x 240


def _offset_line(p, q, d):
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = (dx * dx + dy * dy) ** 0.5
    nx, ny = -dy / n * d, dx / n * d
    return (p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny)


def _intersect(a1, a2, b1, b2):
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a1, a2, b1, b2
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return x1 + t * (x2 - x1), y1 + t * (y2 - y1)


def _v_polygon():
    p0, p1, p2 = V
    l0, l1 = _offset_line(p0, p1, HALF), _offset_line(p1, p2, HALF)
    r0, r1 = _offset_line(p0, p1, -HALF), _offset_line(p1, p2, -HALF)
    return [l0[0], _intersect(*l0, *l1), l1[1], r1[1], _intersect(*r0, *r1), r0[0]]


def draw_mark(img, colour, box):
    """Draw the mark scaled to fit `box` (x0, y0, x1, y1), centred, aspect kept."""
    x0, y0, x1, y1 = box
    bw, bh = BOUNDS[2] - BOUNDS[0], BOUNDS[3] - BOUNDS[1]
    s = min((x1 - x0) / bw, (y1 - y0) / bh)
    ox = x0 + ((x1 - x0) - bw * s) / 2 - BOUNDS[0] * s
    oy = y0 + ((y1 - y0) - bh * s) / 2 - BOUNDS[1] * s
    big = Image.new("L", (img.width * SS, img.height * SS), 0)
    d = ImageDraw.Draw(big)
    def T(x, y):
        return ((ox + x * s) * SS, (oy + y * s) * SS)
    for (a, b, c, e), r in BARS:
        d.rounded_rectangle([T(a, b), T(c, e)], radius=r * s * SS, fill=255)
    d.polygon([T(*pt) for pt in _v_polygon()], fill=255)
    mask = big.resize(img.size, Image.LANCZOS)
    img.paste(Image.new("RGBA", img.size, colour + (255,)), (0, 0), mask)


def _curve(p0, p1, p2, p3, steps=24):
    return [
        tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d
              for a, b, c, d in zip(p0, p1, p2, p3))
        for t in (i / steps for i in range(steps + 1))
    ]


def _snow(left, width, top, depth):
    """Snow resting on a bar: a rounded heap with three drips under it."""
    a, b, base = left - 6, left + width + 6, top + depth * 0.9
    points = _curve((a, base), (a - 7, top - depth * 0.55), (b + 7, top - depth * 0.55), (b, base))
    third = (b - a) / 3
    for i, drip in enumerate((0.75, 0.3, 1.05)):
        x = b - i * third
        low = base + depth * drip * 2 / 3
        points += _curve((x, base), (x - third / 3, low), (x - 2 * third / 3, low), (x - third, base))
    return points


def draw_winter(img, box):
    """Snow and the Santa hat of `FestiveMarkOrnament`, over a mark drawn in `box`."""
    x0, y0, x1, y1 = box
    s = min((x1 - x0) / 400, (y1 - y0) / 240) * SS
    ox = (x0 + x1) / 2 * SS - 256 * s
    oy = (y0 + y1) / 2 * SS - 256 * s
    layer = Image.new("RGBA", (img.width * SS, img.height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def mark(points):
        return [(ox + x * s, oy + y * s) for x, y in points]

    turn, scale = math.radians(12), 0.7018

    def hat(points):
        return mark([
            (371 + scale * (x * math.cos(turn) - y * math.sin(turn)),
             144.4 + scale * (x * math.sin(turn) + y * math.cos(turn)))
            for x, y in points
        ])

    def disc(cx, cy, r):
        return [(cx + r * math.cos(i * math.pi / 32), cy + r * math.sin(i * math.pi / 32)) for i in range(64)]

    def brim(grow):
        r = 24 + grow
        return ([(72 + r * math.cos(a), 4 + r * math.sin(a)) for a in (math.radians(v) for v in range(-90, 91, 6))]
                + [(-72 + r * math.cos(a), 4 + r * math.sin(a)) for a in (math.radians(v) for v in range(90, 271, 6))])

    # The hat covers the top of the fourth bar.
    for left, width, top, depth in ((108, 72, 138, 42), (60, 40, 192, 28), (412, 40, 192, 28)):
        d.polygon(mark(_snow(left, width, top, depth)), fill=SNOW)
    d.polygon(hat(_curve((-80, 0), (-70, -86), (-20, -150), (52, -140))
                  + _curve((52, -140), (112, -132), (142, -92), (138, -46))
                  + _curve((138, -46), (116, -76), (92, -74), (80, 0))), fill=HAT)
    for shape, colour in ((brim(2.5), TRIM), (brim(-2.5), SNOW), (disc(138, -34, 30.5), TRIM), (disc(138, -34, 25.5), SNOW)):
        d.polygon(hat(shape), fill=colour)
    img.alpha_composite(layer.resize(img.size, Image.LANCZOS))


def square(size, bg, frac, colour=ICON_RED, winter=False):
    """Full-bleed square icon; mark width = frac of the side."""
    img = Image.new("RGBA", (size, size), bg + (255,) if bg else (0, 0, 0, 0))
    w = size * frac
    h = w * 240 / 400
    box = ((size - w) / 2, (size - h) / 2, (size + w) / 2, (size + h) / 2)
    draw_mark(img, colour, box)
    if winter:
        draw_winter(img, box)
    return img


def rounded_icon(size, winter=False):
    """The app-icon-charcoal tile: rx 112/512, mark at the SVG's own scale (57%)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    big = Image.new("L", (size * SS, size * SS), 0)
    ImageDraw.Draw(big).rounded_rectangle([0, 0, size * SS - 1, size * SS - 1], radius=112 / 512 * size * SS, fill=255)
    img.paste(Image.new("RGBA", img.size, CHARCOAL + (255,)), (0, 0), big.resize(img.size, Image.LANCZOS))
    w = size * (392 * 0.742 / 512)
    h = w * 240 / 400
    box = ((size - w) / 2, (size - h) / 2, (size + w) / 2, (size + h) / 2)
    draw_mark(img, ICON_RED, box)
    if winter:
        draw_winter(img, box)
    return img


def new_year_icons(mobile):
    """Phone icons with snow and the hat; the browser tab and the logo stay normal."""
    web = mobile / "web"
    rounded_icon(192, True).save(web / "mayos-icon-192.png", optimize=True)
    rounded_icon(512, True).save(web / "mayos-icon-512.png", optimize=True)
    square(512, CHARCOAL, 0.50, winter=True).convert("RGB").save(web / "mayos-icon-512-maskable.png", optimize=True)
    touch = square(180, CHARCOAL, 0.62, winter=True).convert("RGB")
    touch.save(web / "apple-touch-icon.png", optimize=True)
    touch.save(mobile.parent / "web_landing/apple-touch-icon.png", optimize=True)
    tile = rounded_icon(1024, True)
    foreground = square(1024, None, 0.38, winter=True)
    tile.save(mobile / "assets/mayos-android-logo.png", optimize=True)
    foreground.save(mobile / "assets/mayos-android-logo-foreground.png", optimize=True)
    res = mobile / "android/app/src/main/res"
    for density, factor in (("mdpi", 1), ("hdpi", 1.5), ("xhdpi", 2), ("xxhdpi", 3), ("xxxhdpi", 4)):
        tile.resize((int(48 * factor),) * 2, Image.LANCZOS).save(res / f"mipmap-{density}/ic_launcher.png", optimize=True)
        foreground.resize((int(108 * factor),) * 2, Image.LANCZOS).save(
            res / f"drawable-{density}/ic_launcher_foreground.png", optimize=True)


def greyscale_wallpaper(src, dst):
    im = Image.open(src).convert("L")
    im = ImageEnhance.Contrast(im).enhance(1.1)
    im.convert("RGB").save(dst, quality=80, optimize=True, progressive=True)


def lockup_png(dst, height=480, gap=20):
    """The splash lockup exactly as `MayosBrandLockup` lays it out, at 4x.

    The web loading screen shows this image at the splash's lockup height, so
    the hand-off to Flutter must not move anything: same mark height, fixed
    gap (5 at the splash's 120 high, so 20 at 4x), word size 0.36 of the mark,
    line height 1.2 and letter spacing 0.42em between letters, word centred.
    """
    mark_h = (height - gap) / (1 + 0.36 * 1.2)
    size = mark_h * 0.36
    font = ImageFont.truetype(str(MOBILE / "assets/fonts/MayosWordmark-SemiBold.ttf"), round(size))
    spacing = size * 0.42
    letters = "MAYOS"
    advances = [font.getlength(ch) for ch in letters]
    word_w = sum(advances) + spacing * (len(letters) - 1)
    mark_w = mark_h * 400 / 240
    W = int(round(max(mark_w, word_w))) + 2
    img = Image.new("RGBA", (W, int(round(height))), (0, 0, 0, 0))
    draw_mark(img, LOGO_RED, ((W - mark_w) / 2, 0, (W + mark_w) / 2, mark_h))
    d = ImageDraw.Draw(img)
    line_top = mark_h + gap
    baseline_mid = line_top + size * 1.2 / 2
    x = (W - word_w) / 2
    for ch, adv in zip(letters, advances):
        d.text((x, baseline_mid), ch, font=font, fill=WORD + (255,), anchor="lm")
        x += adv + spacing
    img.save(dst, optimize=True)


def ios_assets(mobile):
    """iOS icon and launch image (#918).

    Apple wants one opaque 1024 px icon and rounds the corners itself, so the
    tile is full-bleed charcoal with the mark at the rounded icon's scale. The
    launch image is the splash lockup; the storyboard paints the charcoal.
    """
    assets = mobile / "ios/Runner/Assets.xcassets"
    icons = assets / "AppIcon.appiconset"
    for old in icons.glob("Icon-App-*.png"):
        old.unlink()
    square(1024, CHARCOAL, 392 * 0.742 / 512).convert("RGB").save(icons / "AppIcon-1024.png", optimize=True)
    (icons / "Contents.json").write_text(json.dumps({
        "images": [{"filename": "AppIcon-1024.png", "idiom": "universal", "platform": "ios", "size": "1024x1024"}],
        "info": {"author": "xcode", "version": 1},
    }, indent=2) + chr(10), encoding="utf-8")
    launch = assets / "LaunchImage.imageset"
    master = launch / "_lockup.png"
    lockup_png(master)
    source = Image.open(master)
    for scale, name in ((1, "LaunchImage.png"), (2, "LaunchImage@2x.png"), (3, "LaunchImage@3x.png")):
        height = 120 * scale  # 120 pt tall, like the Android splash lockup
        width = round(source.width * height / source.height)
        source.resize((width, height), Image.LANCZOS).save(launch / name, optimize=True)
    master.unlink()


if __name__ == "__main__":
    if "--ios" in sys.argv[2:]:
        ios_assets(MOBILE)
        print("ios done")
        sys.exit(0)
    if "--new-year" in sys.argv[2:]:
        new_year_icons(MOBILE)
        print("new year icons done")
        sys.exit(0)
    web = MOBILE / "web"
    if "--wallpaper" in sys.argv[2:]:
        greyscale_wallpaper(MOBILE / "assets/images/gym-wallpaper.jpg", MOBILE / "assets/images/gym-wallpaper.jpg")
        greyscale_wallpaper(web / "mayos-loading-wallpaper.jpg", web / "mayos-loading-wallpaper.jpg")
    rounded_icon(192).save(web / "mayos-icon-192.png", optimize=True)
    rounded_icon(512).save(web / "mayos-icon-512.png", optimize=True)
    square(512, CHARCOAL, 0.50).convert("RGB").save(web / "mayos-icon-512-maskable.png", optimize=True)
    square(180, CHARCOAL, 0.62).convert("RGB").save(web / "apple-touch-icon.png", optimize=True)
    square(32, CHARCOAL, 0.80).convert("RGB").save(web / "favicon.png", optimize=True)
    lockup_png(web / "mayos-lockup-white.png")
    # Android launcher sources for flutter_launcher_icons.
    rounded_icon(1024).save(MOBILE / "assets/mayos-android-logo.png", optimize=True)
    # Adaptive foreground: 108dp canvas, mark inside the 66dp safe zone (~38% width).
    square(1024, None, 0.38).save(MOBILE / "assets/mayos-android-logo-foreground.png", optimize=True)
    print("done")
