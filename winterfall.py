#!/usr/bin/env python3
"""
Winterfall (cozy edition) - a snowy pine forest at night, drawn in coloured text.
(A recreation of the clip. The fire simulation follows the code visible in
the video; everything else is built to match how it looks.)

Run:       python winterfall.py
Snapshot:  python winterfall.py --snapshot out.png --time 10 [--help-screen]

Keys (press H in the app for this list):
  Left / Right   wind  - / +          Up / Down   snow + / -
  [ / ]          fire  - / +          , / .       fireflies - / +
  - / =          speed - / +          G glow   M moon   SPACE pause
  R new forest   H help               ESC quit
"""
import argparse
import math
import os
import random

import numpy as np

COLS, ROWS = 150, 66
CELL_W, CELL_H = 6, 12
H = ROWS - 1                       # scene rows; the last row is the status bar
ASPECT = CELL_W / CELL_H           # column distance -> row distance
HOR = 36                           # row where the snowy ground begins
CX = COLS // 2
FIRE_W, FIRE_H = 14, 14
FIRE_X, FIRE_Y = CX, 60            # centre column and bottom row of the fire
FIRE_SPEED = 0.6                   # 1.0 = lively fire, lower = slower and calmer
CAT_X = FIRE_X + 19                # where the sleeping cat curls up

YY, XX = np.mgrid[0:ROWS, 0:COLS]


def arr(s):
    return np.array([ord(x) for x in s])


def n1(x, seed=0):
    """Smooth 1-D value noise in 0..1."""
    i = math.floor(x)
    f = x - i
    f = f * f * (3 - 2 * f)

    def h(k):
        k = (k * 374761393 + seed * 668265263) & 0xFFFFFFFF
        k = ((k ^ (k >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((k ^ (k >> 16)) & 0xFFFF) / 65535.0

    return h(i) * (1 - f) + h(i + 1) * f


def blur(a, k):
    for axis in (1, 0):
        out = np.zeros_like(a)
        for s in range(-k, k + 1):
            out += np.roll(a, s, axis=axis)
        a = out / (2 * k + 1)
    return a


# ------------------------------------------------------------------ forest
PAL = ["^A^A.", "Am^#A.mA", "H#%@8mAH"]               # foliage characters: far, mid, near
TONE = [(0.20, 0.31, 0.38), (0.30, 0.44, 0.46), (0.34, 0.48, 0.47)]
HWK = [0.30, 0.30, 0.33]                              # half width / height
TIER_H = [2.6, 3.4, 4.5]                              # rows per branch tier


class Forest:
    """Everything that never changes: sky objects, ground, path, trees, fire pit."""

    def __init__(self, seed):
        r = np.random.default_rng(seed)
        self.noise = r.random((ROWS, COLS)).astype(np.float32)
        self.hsh = r.integers(0, 1 << 16, (ROWS, COLS))
        self.rimr = r.random((ROWS, COLS)).astype(np.float32)
        self.ch = np.full((ROWS, COLS), 32)
        self.col = np.zeros((ROWS, COLS, 3), np.float32)
        self.occ = np.zeros((ROWS, COLS), bool)            # cell covered by a tree
        self.rimid = np.full((ROWS, COLS), -1, np.int32)   # branch tier whose edge is here
        self.tiers = []                                    # (x, tip row, half width, layer)
        self._ground(r)
        self.lights, self.lamps, self.windows = [], [], []
        self._trees(r)
        self._cabin()
        self._lanterns()
        self._sky(r)
        self._fire_pit()
        self._cat()
        self.tx = np.array([t[0] for t in self.tiers], np.float32)
        self.ty = np.array([t[1] for t in self.tiers], np.float32)
        self.thw = np.array([t[2] for t in self.tiers], np.float32)
        self.tl = np.array([t[3] for t in self.tiers], np.int32)
        self.snowch = np.array([42, 35, 64, 42])[self.hsh % 4]
        yy = np.linspace(0, 1, ROWS)[:, None, None]
        self.soft = ((1 - yy) * np.array([0.004, 0.008, 0.020])
                     + yy * np.array([0.020, 0.030, 0.060])) * np.ones((1, COLS, 1))
        self.soft = self.soft.astype(np.float32)
        # drifting fog texture: wide, smooth noise
        fr = np.random.default_rng(seed + 5)
        tex = blur(fr.random((H, COLS * 3)), 3)
        tex = (tex - tex.min()) / (tex.max() - tex.min())
        self.fogtex = tex.astype(np.float32)

    # ground, snow and a flagstone path leading to the fire
    def _ground(self, r):
        ch, col = self.ch, self.col
        gm = YY >= HOR
        d = np.clip((YY - HOR) / (H - HOR), 0, 1)
        ch[gm] = arr(".,:'`.,;")[self.hsh % 8][gm]
        col[gm] = (np.array([0.50, 0.58, 0.76]) * (0.4 + 0.7 * self.noise)[..., None]
                   * (0.7 + 0.5 * d)[..., None])[gm]
        for y in range(HOR + 3, H):
            hw = int(4 + (y - HOR) * 0.55)
            x0, x1 = CX - hw, CX + hw
            ch[y, x0:x1 + 1] = ord(".")
            col[y, x0:x1 + 1] = (0.20, 0.18, 0.15)
            if y % 2 == 0:                                  # a row of flagstones
                pos = x0 - int(r.integers(0, 12))
                while pos <= x1:
                    length = int(r.integers(6, 18))
                    a, b = max(pos, x0), min(pos + length - 2, x1)
                    if b >= a:
                        ch[y, a:b + 1] = ord("=")
                        col[y, a:b + 1] = np.array([0.78, 0.70, 0.55]) * r.uniform(0.6, 1.0)
                    pos += length
            else:                                           # the shadow under it
                ch[y, x0:x1 + 1] = ord("_")
                col[y, x0:x1 + 1] = (0.30, 0.27, 0.22)

    def _trees(self, r):
        specs = []

        def place(n, hrange, base_rng, layer, xs=None):
            for i in range(n):
                for _ in range(30):
                    h = int(r.integers(*hrange))
                    base = int(r.integers(*base_rng))
                    x = int(r.integers(-4, COLS + 5)) if xs is None else xs[i] + int(r.integers(-3, 4))
                    if xs is not None or abs(x - CX) > max(4 + (base - HOR) * 0.55, 13 if layer == 0 else 0) + h * HWK[layer] * 0.55:
                        specs.append((base, x, h, layer))
                        break

        place(110, (12, 22), (HOR + 1, HOR + 10), 0)
        place(40, (24, 36), (HOR + 11, HOR + 24), 1)
        place(6, (50, 62), (H - 5, H), 2, xs=[2, 16, 30, COLS - 3, COLS - 17, COLS - 31])
        for base, x0, h, layer in sorted(specs):
            self._draw_tree(x0, base, h, layer)

    def _draw_tree(self, x0, base, h, layer):
        ch, col = self.ch, self.col
        ytop = base - h
        nt = max(4, int(h / TIER_H[layer]))
        th = h / nt
        hw_max = h * HWK[layer]
        gid0 = len(self.tiers)
        for ti in range(nt):
            self.tiers.append((x0, ytop + (ti + 1) * th, hw_max * (0.16 + 0.84 * (ti + 1) / nt), layer))
        pal = arr(PAL[layer])
        tone = np.array(TONE[layer])
        for y in range(max(ytop, 0), min(base, H)):
            ti = min(int((y - ytop) / th), nt - 1)
            f = min(((y - ytop) - ti * th + 1) / th, 1.0)
            hw_bot = hw_max * (0.16 + 0.84 * (ti + 1) / nt)
            hw_top = hw_max * (0.16 + 0.84 * ti / nt) * 0.78
            hw = hw_top + (hw_bot - hw_top) * f
            xl, xr = int(round(x0 - hw)), int(round(x0 + hw))
            xs = np.arange(max(xl, 0), min(xr, COLS - 1) + 1)
            if len(xs) == 0:
                continue
            chars = pal[self.hsh[y, xs] % len(pal)]
            if f >= 1.0:
                chars = np.where(chars == ord("."), chars, ord("_"))     # skirt of the tier
            chars = np.where(xs == xl, ord("/"), np.where(xs == xr, ord("\\"), chars))
            lit = 0.80 + 0.35 * np.clip((xs - x0) / max(hw, 1), -1, 1)   # moon is on the right
            shade = (0.7 + 0.6 * self.noise[y, xs]) * lit * (1.05 - 0.3 * f)
            ch[y, xs] = chars
            col[y, xs] = tone * shade[:, None]
            self.occ[y, xs] = True
            self.rimid[y, xs] = -1
            rim = ((xs - xl) < 2) | ((xr - xs) < 2)
            self.rimid[y, xs[rim]] = gid0 + ti
        if layer > 0:                                                    # trunk
            for y in range(base, min(base + 3, H)):
                w = 1 if layer == 1 else 2
                xs = np.arange(max(x0 - w, 0), min(x0 + w, COLS - 1) + 1)
                ch[y, xs] = ord("|") if layer == 1 else ord("H")
                col[y, xs] = (0.34, 0.21, 0.12)
                self.occ[y, xs] = True
                self.rimid[y, xs] = -1

    def _sky(self, r):
        cand = np.argwhere(~self.occ & (YY < HOR - 4))
        self.star_rc = cand[r.choice(len(cand), 80, replace=False)]
        self.star_ph = r.uniform(0, 6.28, 80)
        mx, my, mr = int(COLS * 0.80), 9, 3.6
        dx, dy = (XX - mx) * ASPECT, YY - my
        d = np.hypot(dx, dy)
        inside = (d < mr) & ~self.occ
        light = np.clip(0.55 - 0.40 * dx / mr - 0.30 * dy / mr + 0.5 * np.sqrt(np.clip(1 - (d / mr) ** 2, 0, 1)), 0, 1)
        rc = np.argwhere(inside)
        self.moon_rc = rc
        self.moon_ch = arr(".:oO0@")[np.clip((light * 5.99).astype(int), 0, 5)][inside]
        self.moon_col = (np.array([0.98, 0.96, 0.82]) * (0.55 + 0.6 * light)[..., None])[inside]
        self.moon_halo = np.exp(-(d / (mr * 2.2)) ** 2).astype(np.float32)

    def _fire_pit(self):
        fx, fy = FIRE_X, FIRE_Y
        self.ch[fy + 1, fx - 8:fx + 9] = ord("=")
        self.col[fy + 1, fx - 8:fx + 9] = (0.45, 0.28, 0.14)
        self.ch[fy + 1, fx - 9], self.ch[fy + 1, fx + 9] = ord("["), ord("]")
        self.col[fy + 1, fx - 9], self.col[fy + 1, fx + 9] = (0.5, 0.32, 0.16), (0.5, 0.32, 0.16)
        for k, x in enumerate(range(fx - 10, fx + 11)):
            self.ch[fy + 2, x] = ord("oO"[k % 2])
            self.col[fy + 2, x] = np.array([0.5, 0.5, 0.56]) * (0.7 + 0.5 * self.noise[fy + 2, x])
        self.ch[fy, fx - 9], self.ch[fy, fx + 9] = ord("O"), ord("O")
        self.col[fy, fx - 9], self.col[fy, fx + 9] = (0.5, 0.5, 0.56), (0.5, 0.5, 0.56)


    # a little log cabin at the end of the path, with a smoking chimney
    def _cabin(self):
        ch, col, occ = self.ch, self.col, self.occ
        yb = HOR + 2
        wood = np.array([0.50, 0.31, 0.17])
        for k, y in enumerate(range(yb - 4, yb + 1)):
            xs = slice(CX - 7, CX + 8)
            ch[y, xs] = ord("=" if k % 2 == 0 else "_")
            col[y, xs] = wood * (0.8 + 0.4 * self.noise[y, xs])[:, None]
            occ[y, xs] = True
        for k in range(5):                                       # snowy roof
            y, half = yb - 9 + k, 2 * k + 1
            xs = slice(CX - half, CX + half + 1)
            ch[y, xs] = ord("#")
            col[y, xs] = np.array([0.34, 0.19, 0.12]) * (0.8 + 0.4 * self.noise[y, xs])[:, None]
            ch[y, CX - half], ch[y, CX + half] = ord("/"), ord("\\")
            col[y, CX - half] = col[y, CX + half] = (0.9, 0.95, 1.1)
            occ[y, xs] = True
        ch[yb - 9, CX - 1:CX + 2] = ord("*")
        col[yb - 9, CX - 1:CX + 2] = (0.9, 0.95, 1.1)
        for y in range(yb - 11, yb - 6):                         # chimney
            ch[y, CX + 4:CX + 6] = ord("#")
            col[y, CX + 4:CX + 6] = (0.42, 0.38, 0.40)
            occ[y, CX + 4:CX + 6] = True
        ch[yb - 12, CX + 4:CX + 6] = ord("=")
        col[yb - 12, CX + 4:CX + 6] = (0.9, 0.95, 1.1)
        ch[yb - 2:yb + 1, CX - 1:CX + 2] = ord("|")              # door
        col[yb - 2:yb + 1, CX - 1:CX + 2] = (0.26, 0.15, 0.09)
        ch[yb - 1, CX + 1], col[yb - 1, CX + 1] = ord("o"), (0.9, 0.75, 0.3)
        for wy in (yb - 3, yb - 2):                              # glowing windows (drawn live)
            for wx in list(range(CX - 5, CX - 2)) + list(range(CX + 3, CX + 6)):
                self.windows.append((wy, wx, wx in (CX - 4, CX + 4)))
        self.rimid[yb - 12:yb + 1, CX - 9:CX + 10] = -1
        self.lights += [(CX - 4, yb - 2, 6.0, (1.0, 0.72, 0.30), 0.85, 1.0),
                        (CX + 4, yb - 2, 6.0, (1.0, 0.72, 0.30), 0.85, 3.0)]

    # two lanterns on posts beside the path
    def _lanterns(self):
        ch, col = self.ch, self.col
        for x in (CX - 16, CX + 16):
            ch[48:54, x] = ord("|")
            col[48:54, x] = (0.30, 0.18, 0.10)
            ch[47, x - 1], ch[47, x + 1] = ord("["), ord("]")
            col[47, x - 1] = col[47, x + 1] = (0.35, 0.22, 0.12)
            ch[46, x], col[46, x] = ord("^"), (0.35, 0.22, 0.12)
            self.lamps.append((47, x))
            self.lights.append((x, 47, 7.0, (1.0, 0.75, 0.35), 0.8, x * 0.37))

    # a tabby curled up asleep by the fire
    def _cat(self):
        ch, col = self.ch, self.col
        bx = CAT_X
        body = (((XX - bx) / 6.0) ** 2 + ((YY - 62.0) / 1.7) ** 2) < 1
        head = (((XX - (bx - 6)) / 3.2) ** 2 + ((YY - 62.2) / 1.6) ** 2) < 1
        cat = body | head
        stripe = ((XX + YY * 2) % 5) < 1
        orange = np.array([0.98, 0.62, 0.24]) * (0.75 + 0.45 * self.noise)[..., None]
        fur = np.where(stripe[..., None], orange * 0.62, orange)
        ch[cat] = arr("%#@&")[self.hsh % 4][cat]
        col[cat] = fur[cat]
        for x in (bx - 8, bx - 5):                               # ears
            ch[60, x], col[60, x] = ord("^"), (0.98, 0.62, 0.24)
        for x in (bx - 7, bx - 5):                               # sleepy closed eyes
            ch[62, x], col[62, x] = ord("-"), (0.25, 0.12, 0.05)
        ch[63, bx - 4:bx - 1] = ord("o")                         # cream paws
        col[63, bx - 4:bx - 1] = (1.0, 0.93, 0.8)
        ch[63, bx + 5:bx + 10] = ord("~")                        # tail curled round
        col[63, bx + 5:bx + 10] = (0.98, 0.62, 0.24)


def add_glow(light, soft, cx, cy, R, color, amp):
    """Warm pool of light centred on (cx, cy), added to the light map."""
    r0, r1 = max(0, int(cy - 3 * R)), min(ROWS, int(cy + 3 * R) + 1)
    c0, c1 = max(0, int(cx - 3 * R / ASPECT)), min(COLS, int(cx + 3 * R / ASPECT) + 1)
    dx, dy = (XX[r0:r1, c0:c1] - cx) * ASPECT, YY[r0:r1, c0:c1] - cy
    g = np.exp(-(dx * dx + dy * dy * 1.6) / (2 * R * R)) * amp
    light[r0:r1, c0:c1] += (g[..., None] * np.array(color)).astype(np.float32)
    soft[r0:r1, c0:c1] += ((g * 0.05)[..., None] * np.array(color)).astype(np.float32)


def draw_shooting_star(ch, col, soft, t):
    period, offset, dur = 13.0, 4.0, 1.1
    k = int((t + offset) // period)
    local = (t + offset) - k * period
    if local > dur:
        return
    r = np.random.default_rng(900 + k)
    sx, sy = r.uniform(10, COLS - 50), r.uniform(1, 9)
    vx, vy = r.uniform(55, 80), r.uniform(8, 16)
    if r.random() < 0.5:
        sx, vx = COLS - sx, -vx
    fade = min(1.0, local / 0.1, (dur - local) / 0.3)
    for i in range(24):
        tt = local - i * 0.011
        if tt < 0:
            break
        x, y = int(sx + vx * tt), int(sy + vy * tt)
        if not (0 <= x < COLS and 0 <= y < HOR - 8):
            continue
        f = i / 24
        ch[y, x] = ord("*" if i == 0 else "+" if i < 3 else "=" if i < 8 else "-" if i < 14 else ".")
        col[y, x] = (np.array([1.0, 0.95, 0.8]) * (1 - f) + np.array([0.5, 0.65, 1.0]) * f) \
            * (0.3 + 0.7 * (1 - f) ** 1.4 * fade)
        if i < 3:
            soft[max(y - 1, 0):y + 2, max(x - 2, 0):x + 3] += 0.08 * fade


# ------------------------------------------------------------------- world
class World:
    def __init__(self, seed=7):
        self.rng = random.Random(seed)
        self.nprng = np.random.default_rng(seed + 1)
        self.speed, self.wind, self.snow, self.fire, self.flies = 1.0, 1.4, 1.6, 1.7, 2.4
        self.glow = self.moon = True
        self.paused = self.help = False
        self.fps = 30.0
        self.t = 0.0
        self.wind_now = self.wind_target = 0.0
        self.wind_t = 0.0
        self.set_forest(Forest(seed))

        n = 2000
        g = self.nprng
        self.fx, self.fy = g.uniform(0, COLS, n), g.uniform(0, H, n)
        self.fd = g.choice(3, n, p=[0.35, 0.35, 0.30])
        self.fvy = np.array([3.2, 5.6, 8.8])[self.fd] * g.uniform(0.8, 1.2, n)
        self.fph = g.uniform(0, 6.28, n)
        self.fch = np.where(self.fd == 0, ord("."),
                            np.where(self.fd == 1, arr("'*")[g.integers(0, 2, n)], arr("*oO")[g.integers(0, 3, n)]))

        m = 60
        self.lx, self.ly = g.uniform(8, COLS - 8, m), g.uniform(28, 58, m)
        self.la, self.lph, self.lw = g.uniform(0, 6.28, m), g.uniform(0, 6.28, m), g.uniform(0.8, 2.2, m)

        self.heat = [0.0] * (FIRE_W * FIRE_H)
        self.hs = [0.0] * (FIRE_W * FIRE_H)
        self.fire_acc = 0.0
        self.puffs, self.sparks, self.smoke = [], [], []
        self.chimney, self.zzz, self.zzz_t = [], [], 1.0
        self.fog_t = 0.0
        self.update_fog()
        for _ in range(60):                       # let the fire catch before the first frame
            self.step_fire()
        self.hs = list(self.heat)

    def set_forest(self, forest):
        self.f = forest
        self.tsnow = np.array([self.rng.uniform(0.1, 0.6) for _ in forest.tiers])

    # ---------------------------------------------------------- simulation
    def update(self, dt):
        rng = self.rng
        self.t += dt
        t = self.t

        self.wind_t -= dt
        if self.wind_t <= 0:
            self.wind_t = rng.uniform(3, 8)
            self.wind_target = rng.uniform(-1, 1) * self.wind
        self.wind_now += (self.wind_target - self.wind_now) * min(1.0, dt * 0.6)

        # snow flakes
        self.fx = (self.fx + (self.wind_now * 3.0 * (0.6 + 0.4 * self.fd) + np.sin(t * 0.9 + self.fph) * 1.2) * dt) % COLS
        self.fy += self.fvy * dt
        self.fy = np.where(self.fy >= H, self.fy - H, self.fy)

        # snow settles on the branches and slides off in clumps
        self.tsnow = np.minimum(self.tsnow + dt * 0.012 * self.snow, 1.0)
        for _ in range(2):
            if rng.random() < dt * (0.8 + 0.5 * abs(self.wind_now)):
                gid = rng.randrange(len(self.tsnow))
                if self.f.tl[gid] >= 1 and self.tsnow[gid] > 0.3:
                    self.tsnow[gid] = rng.uniform(0.1, 0.25)
                    side = rng.choice((-1, 1))
                    bx = self.f.tx[gid] + side * self.f.thw[gid] * 0.85
                    by = self.f.ty[gid]
                    for _ in range(rng.randint(7, 14)):
                        self.puffs.append([bx + rng.uniform(-2, 2), by + rng.uniform(-1, 1),
                                           rng.uniform(0, 2), rng.uniform(-1, 1), rng.uniform(1.0, 2.0)])
        for p in self.puffs:
            p[2] += 10 * dt
            p[1] += p[2] * dt
            p[0] += (p[3] + self.wind_now * 1.5) * dt
            p[4] -= dt
        self.puffs = [p for p in self.puffs if p[4] > 0 and p[1] < H - 1]

        # fog is refreshed four times a second
        self.fog_t -= dt
        if self.fog_t <= 0:
            self.fog_t = 0.25
            self.update_fog()

        # fire simulation at a fixed 22 Hz, independent of frame rate
        self.fire_acc += dt * 22.0 * FIRE_SPEED
        while self.fire_acc >= 1.0:
            self.fire_acc -= 1.0
            self.step_fire()
        k = min(1.0, dt * 18 * FIRE_SPEED)
        self.hs = [a + (b - a) * k for a, b in zip(self.hs, self.heat)]

        # sparks and smoke rising from the flames
        top = FIRE_Y - FIRE_H + 3
        if rng.random() < dt * 9 * self.fire * FIRE_SPEED:
            self.sparks.append([FIRE_X + rng.uniform(-3, 3), top + rng.uniform(0, 3),
                                rng.uniform(-1.5, 1.5), -rng.uniform(5, 10) * FIRE_SPEED, rng.uniform(0.8, 1.8) / FIRE_SPEED])
        if rng.random() < dt * 5 * self.fire * FIRE_SPEED:
            self.smoke.append([FIRE_X + rng.uniform(-2, 2), top - 1, 0.0, -rng.uniform(2, 3.5) * FIRE_SPEED, 0.0])
        for s in self.sparks:
            s[0] += (s[2] + self.wind_now * 1.5) * dt
            s[1] += s[3] * dt
            s[4] -= dt
        self.sparks = [s for s in self.sparks if s[4] > 0 and s[1] > 0]
        for s in self.smoke:
            s[0] += (self.wind_now * 2.0 + math.sin(t * 2 + s[1])) * dt
            s[1] += s[3] * dt
            s[4] += dt
        self.smoke = [s for s in self.smoke if s[4] < 3.5 and s[1] > 0]

        # chimney smoke drifting off the cabin, and the sleeping cat's dreams
        if rng.random() < dt * 3.0:
            self.chimney.append([CX + 4.5 + rng.uniform(-0.5, 0.5), HOR + 2 - 13, 0.0, -rng.uniform(1.2, 2.0), 0.0])
        for sm in self.chimney:
            sm[0] += (self.wind_now * 2.0 + math.sin(t * 1.3 + sm[1] * 0.4) * 0.8) * dt
            sm[1] += sm[3] * dt
            sm[4] += dt
        self.chimney = [sm for sm in self.chimney if sm[4] < 6.0 and sm[1] > 0]
        self.zzz_t -= dt
        if self.zzz_t <= 0:
            self.zzz_t = rng.uniform(1.6, 2.6)
            self.zzz.append([CAT_X - 9, 59.0, 0.0])
        for z in self.zzz:
            z[0] += (0.9 + math.sin(t * 2 + z[2]) * 0.5) * dt
            z[1] -= 1.5 * dt
            z[2] += dt
        self.zzz = [z for z in self.zzz if z[2] < 4.0]

        # fireflies wander between the trees
        a = self.la + self.nprng.normal(0, 2.0, len(self.la)) * dt
        self.lx += np.cos(a) * 3.0 * dt
        self.ly += np.sin(a) * 1.5 * dt
        out = (self.lx < 4) | (self.lx > COLS - 4) | (self.ly < 26) | (self.ly > 58)
        a = np.where(out, np.arctan2(42 - self.ly, CX - self.lx), a)
        self.la = a

    def step_fire(self):
        Fw, Fh, heat, rng, t, inten = FIRE_W, FIRE_H, self.heat, self.rng, self.t, self.fire
        cen = (Fw - 1) / 2.0
        for x in range(Fw):
            d = abs(x - cen) / (Fw / 2.0)
            prof = max(0.0, 1 - d ** 1.8)
            gate = 0.45 + 1.1 * n1(t * 4.0 * FIRE_SPEED + x * 0.8, 23)
            heat[(Fh - 1) * Fw + x] = min(1.5, prof * inten * gate * (0.8 + 0.4 * rng.random()))
        lean = 1 if self.wind_now > 0.8 else (-1 if self.wind_now < -0.8 else 0)
        dec = 1.0 / Fh / (inten ** 0.6)
        for y in range(Fh - 1):
            row, below = y * Fw, (y + 1) * Fw
            for x in range(Fw):
                r = rng.random()
                sx = x + (-1 if r < 0.28 else (1 if r > 0.72 else 0))
                if lean and rng.random() < 0.35:
                    sx += lean
                sx = 0 if sx < 0 else (Fw - 1 if sx >= Fw else sx)
                v = heat[below + sx] - dec * (0.45 + rng.random()) - 0.02 * abs(x - cen)
                heat[row + x] = v if v > 0 else 0.0

    def update_fog(self):
        rows = np.arange(int(H * 0.35), int(H * 0.88))
        prof = np.exp(-((rows - H * 0.64) / (H * 0.14)) ** 2)
        ox = int(self.t * 1.3) % COLS
        br = 0.85 + 0.25 * math.sin(self.t * 0.27)
        self.fog_rows = rows
        self.fog_val = self.f.fogtex[rows][:, ox:ox + COLS] * prof[:, None] * br

    # ------------------------------------------------------------ drawing
    def put_text(self, ch, col, row, c0, text, color):
        for i, c in enumerate(text):
            if 0 <= c0 + i < COLS:
                ch[row, c0 + i] = ord(c)
                col[row, c0 + i] = color

    def render(self, atlas):
        f, t = self.f, self.t
        ch, col, soft = f.ch.copy(), f.col.copy(), f.soft.copy()

        # snow clinging to the branch edges
        cover = (f.rimid >= 0) & (f.rimr < self.tsnow[np.maximum(f.rimid, 0)])
        ch[cover] = f.snowch[cover]
        col[cover] = (np.array([1.0, 1.05, 1.2]) * (0.8 + 0.4 * f.noise)[..., None])[cover]

        # drifting fog in the empty gaps between trees
        rows, val = self.fog_rows, self.fog_val
        m = (val > 0.40) & (ch[rows] == 32)
        fch = np.where(val > 0.58, ord("~"), np.where(val > 0.48, ord(":"), ord(".")))
        ch[rows] = np.where(m, fch, ch[rows])
        col[rows] = np.where(m[..., None], np.array([0.42, 0.48, 0.62]) * (0.4 + val[..., None]), col[rows])

        # lighting: soft moonlight everywhere, warm glow from the fire, cabin and lanterns
        amb = np.array([0.85, 0.95, 1.10] if self.moon else [0.55, 0.65, 0.88])
        light = np.broadcast_to(amb, (ROWS, COLS, 3)).copy()
        flick = 0.8 + 0.3 * n1(t * 7.0 * FIRE_SPEED, 5) + 0.15 * n1(t * 2.3 * FIRE_SPEED, 9)
        if self.glow:
            add_glow(light, soft, FIRE_X, FIRE_Y - 3, 6.0 + 3.0 * self.fire,
                     (1.1, 0.55, 0.20), flick * (0.45 + 0.5 * self.fire))
            for lx, ly, R, colr, amp, ph in f.lights:
                add_glow(light, soft, lx, ly, R, colr, amp * (0.9 + 0.14 * n1(t * 0.9 + ph, 41)))
        col = np.clip(col * light, 0, 1.3)

        # moon and stars
        if self.moon:
            ch[f.moon_rc[:, 0], f.moon_rc[:, 1]] = f.moon_ch
            col[f.moon_rc[:, 0], f.moon_rc[:, 1]] = f.moon_col
            soft += f.moon_halo[..., None] * np.array([0.05, 0.06, 0.09], np.float32)
        sr, sc = f.star_rc[:, 0], f.star_rc[:, 1]
        tw = 0.25 + 0.75 * (0.5 + 0.5 * np.sin(t * 1.3 + f.star_ph))
        free = ch[sr, sc] == 32
        ch[sr[free], sc[free]] = ord(".")
        col[sr[free], sc[free]] = (np.array([0.8, 0.85, 1.0]) * tw[:, None])[free]

        draw_shooting_star(ch, col, soft, t)

        # lit windows and lantern flames
        wf = 0.82 + 0.18 * n1(t * 0.9, 31)
        for wy, wx, mid in f.windows:
            ch[wy, wx] = ord("+" if mid else "#")
            col[wy, wx] = np.array([1.0, 0.76, 0.34]) * wf * (0.55 if mid else 1.0)
        for ly_, lx_ in f.lamps:
            ch[ly_, lx_] = ord("O")
            col[ly_, lx_] = np.array([1.0, 0.8, 0.4]) * (0.8 + 0.2 * n1(t * 1.7 + lx_, 33))

        # the fire itself
        top, left = FIRE_Y - FIRE_H + 1, FIRE_X - FIRE_W // 2
        for y in range(FIRE_H):
            for x in range(FIRE_W):
                v = self.hs[y * FIRE_W + x]
                if v < 0.12:
                    continue
                if v >= 1.0:
                    c, k = "@", (1.0, 0.96, 0.65)
                elif v >= 0.75:
                    c, k = "X", (1.0, 0.86, 0.28)
                elif v >= 0.5:
                    c, k = "*", (1.0, 0.55, 0.12)
                elif v >= 0.3:
                    c, k = "^", (0.95, 0.32, 0.08)
                else:
                    c, k = "'", (0.6, 0.15, 0.05)
                ch[top + y, left + x] = ord(c)
                col[top + y, left + x] = k

        for s in self.smoke:
            y, x = int(s[1]), int(s[0])
            if 0 <= y < H and 0 <= x < COLS:
                a = max(0.0, 1 - s[4] / 3.5)
                ch[y, x] = ord("~" if s[4] < 1.2 else ":" if s[4] < 2.4 else ".")
                col[y, x] = np.array([0.45, 0.43, 0.48]) * a
        for s in self.sparks:
            y, x = int(s[1]), int(s[0])
            if 0 <= y < H and 0 <= x < COLS:
                a = min(1.0, s[4])
                ch[y, x] = ord("*" if a > 0.6 else ".")
                col[y, x] = np.array([1.0, 0.65, 0.2]) * (0.4 + 0.6 * a)

        for sm in self.chimney:
            y, x = int(sm[1]), int(sm[0])
            if 0 <= y < H and 0 <= x < COLS:
                ch[y, x] = ord("~" if sm[4] < 2 else ":" if sm[4] < 4 else ".")
                col[y, x] = np.array([0.55, 0.52, 0.58]) * max(0.0, 1 - sm[4] / 6.0)
        for z in self.zzz:
            y, x = int(z[1]), int(z[0])
            if 0 <= y < H and 0 <= x < COLS:
                ch[y, x] = ord("z" if z[2] < 1.4 else "Z" if z[2] < 2.8 else "z")
                col[y, x] = np.array([0.85, 0.9, 1.0]) * (0.3 + 0.7 * max(0.0, 1 - z[2] / 4.0))

        # fireflies
        n = int(self.flies * 12)
        if n > 0:
            b = np.clip(np.sin(t * self.lw[:n] + self.lph[:n]), 0, 1) ** 2
            on = b > 0.15
            iy = np.clip(self.ly[:n].astype(int), 0, H - 1)[on]
            ix = np.clip(self.lx[:n].astype(int), 0, COLS - 1)[on]
            bb = b[on]
            ch[iy, ix] = np.where(bb > 0.6, ord("+"), ord("."))
            col[iy, ix] = np.array([1.0, 0.92, 0.35]) * (0.4 + 0.8 * bb)[:, None]
            for oy, ox, w in ((0, 0, 0.18), (0, 1, 0.07), (0, -1, 0.07), (1, 0, 0.07), (-1, 0, 0.07)):
                soft[np.clip(iy + oy, 0, H - 1), np.clip(ix + ox, 0, COLS - 1)] += \
                    (np.array([1.0, 0.9, 0.3]) * bb[:, None] * w).astype(np.float32)

        # snow clumps falling off the branches
        for p in self.puffs:
            y, x = int(p[1]), int(p[0])
            if 0 <= y < H and 0 <= x < COLS:
                ch[y, x] = ord("*" if p[4] > 0.5 else ".")
                col[y, x] = (0.95, 0.97, 1.0)

        # falling snow, in front of everything
        n = int(self.snow * 650)
        if n > 0:
            iy = np.clip(self.fy[:n].astype(int), 0, H - 1)
            ix = self.fx[:n].astype(int) % COLS
            ch[iy, ix] = self.fch[:n]
            col[iy, ix] = np.array([0.9, 0.95, 1.0]) * np.array([0.5, 0.75, 1.0])[self.fd[:n]][:, None]

        # status bar
        soft[H] = (0.020, 0.020, 0.035)
        ch[H], col[H] = 32, 0
        state = "PAUSED" if self.paused else f"{self.fps:.0f} fps"
        parts = [("WINTER NIGHT", (1.0, 1.0, 1.0)),
                 (f"speed {self.speed:.2f}", None), (f"wind {self.wind:.1f}", None),
                 (f"snow {self.snow:.1f}", None), (f"fire {self.fire:.1f}", None),
                 (f"flies {self.flies:.1f}", None),
                 (f"glow {'on' if self.glow else 'off'}", None),
                 (f"moon {'on' if self.moon else 'off'}", None),
                 (state, None), ("[H]elp", (0.95, 0.85, 0.45))]
        c0 = 1
        for i, (txt, color) in enumerate(parts):
            if i:
                self.put_text(ch, col, H, c0, "| ", (0.4, 0.45, 0.55))
                c0 += 2
            self.put_text(ch, col, H, c0, txt, color or (0.62, 0.72, 0.92))
            c0 += len(txt) + 1

        if self.help:
            lines = ["WINTER NIGHT - controls", "",
                     "Left / Right   wind      - / +", "Up / Down      snow      + / -",
                     "[ / ]          fire      - / +", ", / .          fireflies - / +",
                     "- / =          speed     - / +", "",
                     "G  fire glow     M  moon     SPACE  pause",
                     "R  new forest    H  close    ESC    quit"]
            w, h = 50, len(lines) + 2
            r0, c0 = (H - h) // 2, (COLS - w) // 2
            soft[r0:r0 + h, c0:c0 + w] = (0.012, 0.018, 0.035)
            ch[r0:r0 + h, c0:c0 + w] = 32
            ch[r0, c0:c0 + w] = ch[r0 + h - 1, c0:c0 + w] = ord("-")
            col[r0, c0:c0 + w] = col[r0 + h - 1, c0:c0 + w] = (0.4, 0.5, 0.7)
            for i, line in enumerate(lines):
                self.put_text(ch, col, r0 + 1 + i, c0 + 3, line, (1.0, 0.95, 0.7) if i == 0 else (0.8, 0.88, 1.0))

        col = col.astype(np.float32)
        soft = soft.astype(np.float32)
        g = atlas[np.clip(ch, 32, 126) - 32]
        img = g[..., None] * col[:, :, None, None, :] + soft[:, :, None, None, :]
        img = img.transpose(0, 2, 1, 3, 4).reshape(ROWS * CELL_H, COLS * CELL_W, 3)
        return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def build_atlas(pygame):
    path = pygame.font.match_font("dejavusansmono,liberationmono,consolas,couriernew,monospace", bold=True)
    font = pygame.font.Font(path, 10)
    atlas = np.zeros((95, CELL_H, CELL_W), np.float32)
    for i in range(1, 95):
        a = pygame.surfarray.array_alpha(font.render(chr(32 + i), True, (255, 255, 255))).T / 255.0
        h, w = a.shape
        hh, ww = min(h, CELL_H), min(w, CELL_W)
        sy, sx = (h - hh) // 2, (w - ww) // 2
        dy, dx = (CELL_H - hh) // 2, (CELL_W - ww) // 2
        atlas[i, dy:dy + hh, dx:dx + ww] = a[sy:sy + hh, sx:sx + ww]
    return np.clip(atlas ** 0.8 * 1.3, 0, 1)


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", help="save one frame to this PNG and exit")
    ap.add_argument("--time", type=float, default=10.0, help="seconds to simulate before the snapshot")
    ap.add_argument("--help-screen", action="store_true", help="show the help box in the snapshot")
    args = ap.parse_args()
    if args.snapshot:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

    import pygame
    pygame.init()
    atlas = build_atlas(pygame)
    world = World()

    if args.snapshot:
        for _ in range(int(args.time * 30)):
            world.update(1 / 30)
        world.help = args.help_screen
        img = world.render(atlas)
        pygame.image.save(pygame.surfarray.make_surface(img.swapaxes(0, 1)), args.snapshot)
        print("saved", args.snapshot)
        return

    screen = pygame.display.set_mode((COLS * CELL_W, ROWS * CELL_H))
    pygame.display.set_caption("Winterfall")
    pygame.key.set_repeat(250, 60)
    clock = pygame.time.Clock()
    running = True
    while running:
        dt = min(clock.tick(30) / 1000.0, 0.05)
        world.fps += (clock.get_fps() - world.fps) * 0.1 if clock.get_fps() else 0
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                k = e.key
                if k == pygame.K_ESCAPE:
                    running = False
                elif k == pygame.K_LEFT:
                    world.wind = clamp(round(world.wind - 0.2, 1), 0, 6); world.wind_t = 0
                elif k == pygame.K_RIGHT:
                    world.wind = clamp(round(world.wind + 0.2, 1), 0, 6); world.wind_t = 0
                elif k == pygame.K_UP:
                    world.snow = clamp(round(world.snow + 0.2, 1), 0, 3)
                elif k == pygame.K_DOWN:
                    world.snow = clamp(round(world.snow - 0.2, 1), 0, 3)
                elif k == pygame.K_LEFTBRACKET:
                    world.fire = clamp(round(world.fire - 0.1, 1), 0.3, 3)
                elif k == pygame.K_RIGHTBRACKET:
                    world.fire = clamp(round(world.fire + 0.1, 1), 0.3, 3)
                elif k == pygame.K_COMMA:
                    world.flies = clamp(round(world.flies - 0.2, 1), 0, 5)
                elif k == pygame.K_PERIOD:
                    world.flies = clamp(round(world.flies + 0.2, 1), 0, 5)
                elif k == pygame.K_MINUS:
                    world.speed = clamp(round(world.speed - 0.05, 2), 0.1, 3)
                elif k == pygame.K_EQUALS:
                    world.speed = clamp(round(world.speed + 0.05, 2), 0.1, 3)
                elif k == pygame.K_g:
                    world.glow = not world.glow
                elif k == pygame.K_m:
                    world.moon = not world.moon
                elif k == pygame.K_h:
                    world.help = not world.help
                elif k == pygame.K_SPACE:
                    world.paused = not world.paused
                elif k == pygame.K_r:
                    world.set_forest(Forest(random.randrange(1 << 30)))
        if not world.paused:
            world.update(dt * world.speed)
        pygame.surfarray.blit_array(screen, world.render(atlas).swapaxes(0, 1))
        pygame.display.flip()
    pygame.quit()


if __name__ == "__main__":
    main()
