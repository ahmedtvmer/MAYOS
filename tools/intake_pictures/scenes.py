"""All 16 intake pictures from the poseable figure, plus a small rasteriser to check them."""
import math, re, json, sys
from PIL import Image, ImageDraw
sys.path.insert(0, __file__.rsplit('\\', 1)[0].rsplit('/', 1)[0])
from rig import figure, arms_down, arms_up, arm_watch, legs_wide, tf, svg_polys, capsule, ellipse, BUILD, scene_lift, scene_watch, scene_bed

BG = '<circle cx="120" cy="95" r="80" fill="#1C1C1E"></circle>'
RED, AMB, GRY, DK, LT = '#B3001B', '#F5A524', '#85858E', '#3D3D44', '#D4D4D8'

def person(g, ox, oy, sx=0.72, arms=None, legs=None):
    return svg_polys(tf(figure(g, arms or arms_down(g), legs), sx=sx, ox=ox, oy=oy))

def rect(x, y, w, h, fill, rx=3, cls=''):
    c = f' class="{cls}"' if cls else ''
    return f'<rect{c} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"></rect>'

def circ(cx, cy, r, fill, cls=''):
    c = f' class="{cls}"' if cls else ''
    return f'<circle{c} cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{fill}"></circle>'

def dumbbell(cx, cy, w=22, vertical=False):
    if vertical:
        return rect(cx - 1.5, cy - w / 2, 3, w, GRY, 1.5) + rect(cx - 5, cy - w / 2, 10, 5, RED, 2) + rect(cx - 5, cy + w / 2 - 5, 10, 5, RED, 2)
    return rect(cx - w / 2, cy - 1.5, w, 3, GRY, 1.5) + rect(cx - w / 2, cy - 5, 5, 10, RED, 2) + rect(cx + w / 2 - 5, cy - 5, 5, 10, RED, 2)

def gender(_):
    return BG + person('m', 96, 24) + person('f', 146, 24)

def age(g):
    cal = rect(136, 52, 58, 56, DK, 6) + rect(136, 52, 58, 15, RED, 6) + rect(136, 60, 58, 7, RED, 0)
    cal += ''.join(rect(144 + c * 16, 75 + r * 11, 10, 6, GRY, 2) for r in range(3) for c in range(3))
    cal += rect(148, 46, 4, 12, GRY, 2) + rect(178, 46, 4, 12, GRY, 2)
    cal += rect(170, 84, 14, 14, RED, 3)  # the birthday, marked on the calendar
    cake = rect(134, 140, 40, 22, '#B3B3BA', 4) + rect(134, 140, 40, 7, RED, 3) + rect(152, 128, 4, 12, AMB, 1.5)
    cake += f'<path class="tw" d="M154 118 Q159 124 154 128 Q149 124 154 118 Z" fill="{AMB}"></path>'
    return BG + person(g, 88, 24) + cal + cake

def height(g):
    oy = 26
    ruler = rect(150, 22, 16, 148, DK, 3) + ''.join(rect(150, 30 + i * 12, 8 if i % 2 else 12, 2, GRY, 1) for i in range(12))
    mark = f'<path d="M146 {oy:.1f} L136 {oy-5:.1f} L136 {oy+5:.1f} Z" fill="{RED}"></path>' + rect(108, oy - 1, 30, 2, RED, 1)
    return BG + person(g, 112, oy) + ruler + mark

def weight(g, flag=False):
    s = BG + person(g, 120 if not flag else 104, 22, 0.7) + rect((120 if not flag else 104) - 30, 162, 60, 10, GRY, 4) + rect((120 if not flag else 104) - 8, 164, 16, 5, RED, 2)
    if flag:
        s += rect(166, 70, 3, 92, GRY, 1.5) + f'<path class="wave" d="M169 72 L196 81 L169 90 Z" fill="{RED}"></path>' + rect(156, 160, 24, 4, GRY, 2)
    return s

def target(g):
    return weight(g, flag=True)

def experience(g):
    steps = rect(56, 146, 40, 20, DK, 3) + rect(94, 128, 40, 38, DK, 3) + rect(132, 110, 40, 56, RED, 3)
    return BG + steps + person(g, 152, 110 - 0.42 * 200, 0.42)

def days(g):
    grid = ''
    on = {0, 2, 4, 5}
    for i in range(7):
        r, c = divmod(i, 4)
        grid += rect(126 + c * 19, 70 + r * 22, 15, 15, RED if i in on else DK, 3)
    return BG + person(g, 82, 24) + grid

def equipment(g):
    s = BUILD[g]['sh'] - 2; sx, ox, oy = 0.72, 92, 22
    arms = [((-s, 44), (-s - 4, 76), (-s - 5, 104)), ((s, 44), (s + 6, 76), (s + 14, 50))]
    wx, wy = ox + (s + 14) * sx, oy + 50 * sx
    bench = rect(146, 132, 50, 8, GRY, 3) + rect(152, 140, 5, 26, DK, 2) + rect(185, 140, 5, 26, DK, 2)
    return BG + bench + dumbbell(171, 122, 30) + person(g, ox, oy, sx, arms) + dumbbell(wx, wy - 2, 22)

def injury(g):
    sx, ox, oy = 0.74, 120, 20
    kx, ky = ox + 10 * sx, oy + 150 * sx
    return BG + person(g, ox, oy, sx) + f'<circle class="pulse" cx="{kx:.1f}" cy="{ky:.1f}" r="7" fill="none" stroke="{RED}" stroke-width="2.5"></circle>' + circ(kx, ky, 4, RED)

def stress(g):
    s = BUILD[g]['sh'] - 2
    arms = [((-s, 44), (-s - 14, 24), (-8, 6)), ((s, 44), (s + 14, 24), (8, 6))]
    zz = ''.join(f'<path class="tw" d="{d}" fill="none" stroke="{RED}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"></path>'
                 for d in ('M82 40 L90 34 L88 44 L96 38', 'M144 38 L152 44 L150 34 L158 40', 'M112 20 L118 14 L120 24 L126 18'))
    return BG + person(g, 120, 32, 0.7, arms) + zz

def skip(g):
    sign = (f'<circle cx="166" cy="80" r="30" fill="none" stroke="{RED}" stroke-width="7"></circle>' + dumbbell(166, 80, 30)
            + f'<path d="M145 59 L187 101" stroke="{RED}" stroke-width="7" stroke-linecap="round"></path>')
    return BG + person(g, 84, 24) + sign

def reps(g):
    s = BUILD[g]['sh'] - 2; sx, ox, oy = 0.72, 86, 24
    arms = [((-s, 44), (-s - 4, 76), (-s - 5, 104)), ((s, 44), (s + 6, 76), (s + 14, 50))]
    wx, wy = ox + (s + 14) * sx, oy + 50 * sx
    loop = (f'<path class="spin" d="M166 52 A26 26 0 1 1 140 78" fill="none" stroke="{AMB}" stroke-width="6" stroke-linecap="round"></path>'
            f'<path class="spin" d="M131 72 L140 86 L149 72 Z" fill="{AMB}"></path>')
    return BG + person(g, ox, oy, sx, arms) + dumbbell(wx, wy - 2, 20) + loop

def weak(g):
    sx, ox, oy = 0.74, 120, 20
    s = BUILD[g]['sh'] - 2; a0, a1, a2 = BUILD[g]['arm']
    red = []
    for (sh, el, wr) in arms_down(g):
        red += [capsule(sh, el, a0, a1)]
    hi = svg_polys(tf(red, sx=sx, ox=ox, oy=oy), fill=RED)
    hi += svg_polys(tf([ellipse(-s + 1, 45, 7.5, 6.5), ellipse(s - 1, 45, 7.5, 6.5)], sx=sx, ox=ox, oy=oy), fill=RED)
    return BG + person(g, ox, oy, sx) + f'<g class="tw">{hi}</g>'

def goal(g): return scene_lift(g)[0]
def session(g): return scene_watch(g)[0]
def sleep(g): return scene_bed(g)[0]

QUESTIONS = [
    ('gender', 'Are you a man or a woman?', gender), ('age', 'When is your birthday?', age), ('height', 'How tall are you?', height),
    ('weight', 'How much do you weigh?', weight), ('target', 'Target weight', target), ('goal', 'What are you training for?', goal),
    ('experience', 'How long have you been training?', experience), ('days', 'How many days a week?', days),
    ('session', 'How long is one workout?', session), ('equipment', 'What equipment do you have?', equipment),
    ('injury', 'Any injury or pain?', injury), ('stress', 'How is your stress?', stress), ('sleep', 'How much do you sleep?', sleep),
    ('skip', 'Exercises to skip', skip), ('weak', 'Weak points', weak),
]

# ---------- rasteriser for checking (handles only what these scenes use) ----------
def col(h):
    h = h.lstrip('#'); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def raster(svg, S=3):
    im = Image.new('RGB', (240 * S, 180 * S), (20, 20, 20)); d = ImageDraw.Draw(im)
    for m in re.finditer(r'<(path|rect|circle)\b([^>]*)>', svg):
        tag, a = m.group(1), dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(2)))
        fill, stroke = a.get('fill'), a.get('stroke')
        if tag == 'rect':
            x, y, w, h = (float(a[k]) for k in ('x', 'y', 'width', 'height'))
            d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], radius=float(a.get('rx', 0)) * S, fill=col(fill))
        elif tag == 'circle':
            cx, cy, r = float(a['cx']), float(a['cy']), float(a['r'])
            box = [(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S]
            if fill and fill != 'none':
                d.ellipse(box, fill=col(fill))
            if stroke:
                wdt = int(float(a.get('stroke-width', 1)) * S); da = a.get('stroke-dasharray')
                if da:
                    v = [float(t) for t in da.split()]; C = 2 * math.pi * r
                    st, ln = (0, v[0]) if len(v) == 2 else (v[1], v[2])
                    d.arc(box, -90 + st / C * 360, -90 + (st + ln) / C * 360, fill=col(stroke), width=wdt)
                else:
                    d.ellipse(box, outline=col(stroke), width=wdt)
        elif tag == 'path':
            dd = a['d']
            if 'A' in dd or not fill or fill == 'none':
                pts = [(float(x), float(y)) for x, y in re.findall(r'(-?[\d.]+)[ ,](-?[\d.]+)', dd)]
                if 'A' in dd:  # draw the arc as an approximate circle segment
                    d.arc([140 * S, 52 * S, 192 * S, 104 * S], 90, 360, fill=col(stroke), width=int(float(a['stroke-width']) * S))
                elif stroke:
                    d.line([(x * S, y * S) for x, y in pts], fill=col(stroke), width=int(float(a.get('stroke-width', 1)) * S), joint='curve')
            else:
                pts = [(float(x) * S, float(y) * S) for x, y in re.findall(r'(-?[\d.]+) (-?[\d.]+)', dd)]
                if len(pts) > 2: d.polygon(pts, fill=col(fill))
    return im.resize((240 * 2, 180 * 2), Image.LANCZOS)

if __name__ == '__main__':
    out = sys.argv[1]; res = {}
    tiles = []
    for key, label, fn in QUESTIONS:
        for g in (('m', 'f') if key != 'gender' else ('m',)):
            svg = fn(g); res[f'{key}-{g}'] = svg; tiles.append(raster(svg))
    json.dump(res, open(f'{out}/all.json', 'w'))
    cols = 6; rows = math.ceil(len(tiles) / cols)
    sheet = Image.new('RGB', (cols * 480, rows * 360))
    for i, t in enumerate(tiles): sheet.paste(t, ((i % cols) * 480, (i // cols) * 360))
    sheet.resize((cols * 240, rows * 180)).save(f'{out}/all-sheet.png')
    print(len(res), 'pictures')
