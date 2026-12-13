"""Poseable flat figure in the injury-pair style. Writes SVG fragments and PNG previews."""
import math, json, sys
from PIL import Image, ImageDraw

FIG = (212, 212, 216)

def capsule(a, b, ra, rb, n=10):
    ax, ay = a; bx, by = b
    dx, dy = bx - ax, by - ay; L = math.hypot(dx, dy) or 1
    ang = math.atan2(dy, dx)
    pts = []
    for i in range(n + 1):  # back half-circle around a
        t = ang + math.pi / 2 + math.pi * i / n
        pts.append((ax + ra * math.cos(t), ay + ra * math.sin(t)))
    for i in range(n + 1):  # front half-circle around b
        t = ang - math.pi / 2 + math.pi * i / n
        pts.append((bx + rb * math.cos(t), by + rb * math.sin(t)))
    return pts

def ellipse(cx, cy, rx, ry, rot=0, n=28):
    c, s = math.cos(rot), math.sin(rot)
    return [(cx + rx * math.cos(t) * c - ry * math.sin(t) * s, cy + rx * math.cos(t) * s + ry * math.sin(t) * c)
            for t in (2 * math.pi * i / n for i in range(n))]

def smooth(points, steps=6):
    out = []; n = len(points)
    for i in range(n):
        p0, p1, p2, p3 = points[i - 1], points[i], points[(i + 1) % n], points[(i + 2) % n]
        for k in range(steps):
            t = k / steps; t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2 + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    return out

BUILD = {
    'm': dict(sh=23, waist=16, hip=18, arm=(6.2, 4.6, 3.6), leg=(11, 7.5, 4.6), head=(10, 12.5), neck=5, hand=4.4),
    'f': dict(sh=19, waist=13, hip=19, arm=(5.0, 3.8, 3.0), leg=(10.5, 7.0, 4.2), head=(9.2, 11.8), neck=4.2, hand=3.8),
}

def figure(g, arms, legs=None):
    """arms/legs: lists of joint chains in body space (y down, feet at 200). Returns list of polygons."""
    B = BUILD[g]; P = []
    hx, hy = B['head']
    P.append(ellipse(0, 15, hx, hy))
    if g == 'f':  # ponytail
        P.append(smooth([(4, 5), (11, 4), (15, 12), (15, 26), (12, 36), (9, 26), (7, 14)]))
    P.append(capsule((0, 24), (0, 40), B['neck'], B['neck']))
    sh, w, hp = B['sh'], B['waist'], B['hip']
    torso = [(-sh, 42), (-sh + 3, 38), (0, 36), (sh - 3, 38), (sh, 42), (w + 2, 64), (w, 82), (hp, 98), (hp - 2, 106), (0, 108),
             (-hp + 2, 106), (-hp, 98), (-w, 82), (-w - 2, 64)]
    if g == 'f':
        torso[5] = (w + 4, 60); torso[13] = (-w - 4, 60)
    P.append(smooth(torso))
    a0, a1, a2 = B['arm']
    for chain in arms:
        (s, e, wr) = chain
        P.append(capsule(s, e, a0, a1)); P.append(capsule(e, wr, a1, a2))
        P.append(ellipse(wr[0], wr[1], B['hand'], B['hand'] * 1.15))
    l0, l1, l2 = B['leg']
    legs = legs or [((-9, 102), (-10, 150), (-10, 192)), ((9, 102), (10, 150), (10, 192))]
    for (h, k, an) in legs:
        P.append(capsule(h, k, l0, l1)); P.append(capsule(k, an, l1, l2))
        side = -1 if h[0] < 0 else 1
        P.append(ellipse(an[0] + side * 2, an[1] + 4, 6, 3.6))
    return P

def arms_down(g):
    s = BUILD[g]['sh'] - 2
    return [((-s, 44), (-s - 4, 76), (-s - 5, 104)), ((s, 44), (s + 4, 76), (s + 5, 104))]

def arms_up(g):
    s = BUILD[g]['sh'] - 2
    return [((-s, 44), (-s - 13, 22), (-s - 8, -6)), ((s, 44), (s + 13, 22), (s + 8, -6))]

def arm_watch(g):
    s = BUILD[g]['sh'] - 2
    return [((-s, 44), (-s - 4, 76), (-s - 5, 104)), ((s, 44), (s + 16, 62), (s + 7, 30))]

def legs_wide():
    return [((-9, 102), (-16, 150), (-20, 192)), ((9, 102), (16, 150), (20, 192))]

def tf(P, sx=1, ox=0, oy=0, rot=0):
    c, s_ = math.cos(rot), math.sin(rot)
    return [[(ox + sx * (x * c - y * s_), oy + sx * (x * s_ + y * c)) for x, y in poly] for poly in P]

def svg_polys(P, fill='#D4D4D8'):
    return ''.join('<path d="M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in poly) + f'Z" fill="{fill}"></path>' for poly in P)

# ---------- scenes (viewBox 240x180) ----------
BG = '<circle cx="120" cy="95" r="80" fill="#1C1C1E"></circle>'

def scene_lift(g):
    P = tf(figure(g, arms_up(g), legs_wide()), sx=0.62, ox=120, oy=46)
    s = BUILD[g]['sh'] - 2 + 8
    by = 46 + 0.62 * -6
    bar = f'<rect class="lift" x="58" y="{by-2.2:.1f}" width="124" height="4.4" rx="2.2" fill="#85858E"></rect>'
    plates = ''.join(f'<rect class="lift" x="{x}" y="{by-h/2:.1f}" width="7" height="{h}" rx="2.5" fill="#B3001B"></rect>' for x, h in ((62, 30), (70, 24), (163, 24), (171, 30)))
    body = f'<g class="lift">{svg_polys(P)}</g>'
    return BG + body + bar + plates, P, [('rect', 58, by - 2.2, 124, 4.4, (133, 133, 142))] + [('rect', x, by - h / 2, 7, h, (179, 0, 27)) for x, h in ((62, 30), (70, 24), (163, 24), (171, 30))]

def scene_watch(g):
    P = tf(figure(g, arm_watch(g)), sx=0.74, ox=86, oy=24)
    s = BUILD[g]['sh'] - 2
    wx, wy = 86 + 0.74 * (s + 7), 24 + 0.74 * 33
    band = f'<rect x="{wx-4.5:.1f}" y="{wy-3:.1f}" width="9" height="6" rx="1.5" fill="#B3001B"></rect>'
    ring = ('<rect x="160" y="34" width="14" height="8" rx="2.5" fill="#85858E"></rect>'
            '<circle cx="167" cy="82" r="36" fill="none" stroke="#2B2B30" stroke-width="10"></circle>'
            '<circle class="arc" cx="167" cy="82" r="36" fill="none" stroke="#B3001B" stroke-width="10" stroke-dasharray="136 226" transform="rotate(-90 167 82)"></circle>'
            '<circle class="arc2" cx="167" cy="82" r="36" fill="none" stroke="#F5A524" stroke-width="10" stroke-dasharray="0 136 90 226" transform="rotate(-90 167 82)"></circle>')
    return BG + ring + svg_polys(P) + band, P, [('ring', 167, 82, 36), ('rect', wx - 4.5, wy - 3, 9, 6, (179, 0, 27))]

def scene_bed(g):
    P = tf(figure(g, arms_down(g)), sx=0.58, ox=68, oy=99, rot=-math.pi / 2)
    G = (133, 133, 142)
    rects = [(50, 82, 8, 50, G), (184, 98, 8, 34, G), (50, 116, 142, 9, G), (58, 104, 126, 13, (61, 61, 68)), (58, 91, 26, 15, (90, 90, 98))]
    bed = ''.join(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{min(w, h) / 2.5:.1f}" fill="#{c[0]:02X}{c[1]:02X}{c[2]:02X}"></rect>' for x, y, w, h, c in rects)
    blanket_pts = smooth([(92, 112), (90, 98), (98, 87), (114, 84), (150, 85), (178, 86), (186, 93), (186, 112)], 8)
    blanket = '<path d="M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in blanket_pts) + 'Z" fill="#B3001B"></path>'
    moon = ('<circle cx="156" cy="48" r="18" fill="#F5A524"></circle><circle cx="163" cy="43" r="14.5" fill="#1C1C1E"></circle>'
            '<circle class="tw" cx="124" cy="42" r="2.5" fill="#D4D4D8"></circle><circle class="tw" cx="184" cy="66" r="2" fill="#D4D4D8" style="animation-delay:.8s"></circle>')
    ex = [('rect', x, y, w, h, c) for x, y, w, h, c in rects] + [('poly', blanket_pts, (179, 0, 27))]
    return BG + moon + bed + svg_polys(P) + blanket, P, ex

def preview(P, extras, path, bg_extra=None):
    S = 4; im = Image.new('RGB', (240 * S, 180 * S), (20, 20, 20)); d = ImageDraw.Draw(im)
    d.ellipse([(40) * S, 15 * S, 200 * S, 175 * S], fill=(28, 28, 30))
    for e in extras:
        if e[0] == 'ring':
            _, cx, cy, r = e; d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], outline=(179, 0, 27), width=10 * S)
    bedlike = any(e[0] == 'poly' for e in extras)
    if bedlike:
        for e in extras:
            if e[0] == 'rect':
                _, x, y, w, h, col = e; d.rectangle([x * S, y * S, (x + w) * S, (y + h) * S], fill=col)
    for poly in P:
        d.polygon([(x * S, y * S) for x, y in poly], fill=FIG)
    for e in extras:
        if e[0] == 'poly':
            d.polygon([(x * S, y * S) for x, y in e[1]], fill=e[2])
        if e[0] == 'rect' and not bedlike:
            _, x, y, w, h, col = e; d.rectangle([x * S, y * S, (x + w) * S, (y + h) * S], fill=col)
    im.resize((480, 360), Image.LANCZOS).save(path)

if __name__ == '__main__':
    out = sys.argv[1]; res = {}
    for name, fn in (('lift', scene_lift), ('watch', scene_watch), ('bed', scene_bed)):
        for g in ('m', 'f'):
            svg, P, ex = fn(g)
            res[f'{name}-{g}'] = svg
            preview(P, ex, f'{out}/{name}-{g}.png')
    json.dump(res, open(f'{out}/scenes.json', 'w'))
    print('ok', len(res))
