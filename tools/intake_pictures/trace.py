import sys, json
import numpy as np
from PIL import Image, ImageDraw
from collections import deque

def load_mask(path, hair_min=110):
    im = np.array(Image.open(path).convert('RGB')).astype(int)
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    grey = (r > hair_min) & (abs(r - g) < 25) & (abs(g - b) < 25)
    red = (r > 100) & (g < 90) & (b < 100)
    m = grey | red
    # the knee marker sits on the image-right leg: below the hips, copy the clean left half onto the right
    ys, xs = np.where(m)
    top, bot = ys.min(), ys.max()
    hip = int(top + 0.5 * (bot - top))
    chest = m[top + int(0.28*(bot-top)): top + int(0.42*(bot-top))]
    cx = int(round(np.where(chest)[1].mean()))
    w = m.shape[1]
    for y in range(hip, bot + 1):
        left = m[y, :cx + 1].copy()
        m[y, cx:] = False
        for x in np.where(left)[0]:
            xm = 2*cx - x
            if 0 <= xm < w: m[y, xm] = True
    # keep the largest connected blob
    h, w = m.shape
    lab = np.zeros((h, w), int); best = (0, 0); cur = 0
    for y0, x0 in zip(*np.where(m)):
        if lab[y0, x0]: continue
        cur += 1; q = deque([(y0, x0)]); lab[y0, x0] = cur; n = 0
        while q:
            y, x = q.popleft(); n += 1
            for dy, dx in ((1,0),(-1,0),(0,1),(0,-1)):
                yy, xx = y+dy, x+dx
                if 0 <= yy < h and 0 <= xx < w and m[yy, xx] and not lab[yy, xx]:
                    lab[yy, xx] = cur; q.append((yy, xx))
        if n > best[0]: best = (n, cur)
    m = lab == best[1]
    # fill holes: background reachable from the border
    bg = np.zeros_like(m); q = deque()
    for y in range(h):
        for x in (0, w-1):
            if not m[y, x] and not bg[y, x]: bg[y, x] = True; q.append((y, x))
    for x in range(w):
        for y in (0, h-1):
            if not m[y, x] and not bg[y, x]: bg[y, x] = True; q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1,0),(-1,0),(0,1),(0,-1)):
            yy, xx = y+dy, x+dx
            if 0 <= yy < h and 0 <= xx < w and not m[yy, xx] and not bg[yy, xx]:
                bg[yy, xx] = True; q.append((yy, xx))
    return ~bg

def contour(m):
    # Moore-neighbour tracing of the outer boundary
    h, w = m.shape
    ys, xs = np.where(m); i = np.argmin(ys * w + xs)
    start = (ys[i], xs[i])
    nb = [(-1,0),(-1,1),(0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1)]
    pts = [start]; cur = start; d = 6
    for _ in range(200000):
        for k in range(8):
            dd = (d + k) % 8
            y, x = cur[0] + nb[dd][0], cur[1] + nb[dd][1]
            if 0 <= y < h and 0 <= x < w and m[y, x]:
                cur = (y, x); d = (dd + 5) % 8; break
        if cur == start: break
        pts.append(cur)
    return [(x, y) for y, x in pts]

def rdp(p, eps):
    if len(p) < 3: return p
    a, b = np.array(p[0], float), np.array(p[-1], float)
    ab = b - a; L = np.hypot(*ab) or 1.0
    d = [abs(ab[0]*(a[1]-q[1]) - ab[1]*(a[0]-q[0])) / L for q in p[1:-1]]
    i = int(np.argmax(d)) + 1
    if d[i-1] > eps: return rdp(p[:i+1], eps)[:-1] + rdp(p[i:], eps)
    return [p[0], p[-1]]

def smooth_path(p, scale, ox, oy):
    n = len(p); P = [((x-ox)*scale, (y-oy)*scale) for x, y in p]
    s = f"M{P[0][0]:.1f} {P[0][1]:.1f}"
    for i in range(n):
        p0, p1, p2, p3 = P[i-1], P[i], P[(i+1) % n], P[(i+2) % n]
        c1 = (p1[0] + (p2[0]-p0[0])/6, p1[1] + (p2[1]-p0[1])/6)
        c2 = (p2[0] - (p3[0]-p1[0])/6, p2[1] - (p3[1]-p1[1])/6)
        s += f"C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}"
    return s + "Z"

if __name__ == '__main__':
    src, name, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    m = load_mask(src)
    pts = contour(m)
    print('raw', len(pts))
    a = np.array(pts[0], float)
    far = int(np.argmax([np.hypot(x-a[0], y-a[1]) for x, y in pts]))
    pts = rdp(pts[:far+1], 1.6)[:-1] + rdp(pts[far:] + [pts[0]], 1.6)[:-1]
    ys, xs = np.where(m)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
    scale = 200.0 / (y1 - y0)   # figure is 200 units tall
    d = smooth_path(pts, scale, x0, y0)
    json.dump({"d": d, "w": round((x1-x0)*scale, 1), "h": 200, "points": len(pts)}, open(f"{out_dir}/{name}.json", "w"))
    # preview for checking
    pv = Image.new('RGB', (int((x1-x0)*scale)+20, 220), (20, 20, 20))
    ImageDraw.Draw(pv).polygon([((x-x0)*scale+10, (y-y0)*scale+10) for x, y in pts], fill=(212, 212, 216))
    pv.save(f"{out_dir}/{name}-preview.png")
    print(name, len(pts), "points", round((x1-x0)*scale, 1), "wide")
