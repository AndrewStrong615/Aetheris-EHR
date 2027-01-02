"""The eye pictures of the public demo. Every one is DRAWN BY THIS PROGRAM: no photo of a real eye is in them, so they belong to nobody.
Run it only to change them (numpy, scipy, Pillow, pydicom):  python make.py [name ...]  -> *.webp beside this file, sizes in mm in scans.json.
The sizes are true for what is drawn: a retina drawn 344 µm thick measures 344 µm in the viewer. Vessels are the same in every picture of one eye (`seed`),
so that two days can be laid beside each other."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, map_coordinates

HERE = Path(__file__).parent
N, PX = 1000, 11.6          # fundus photo: 1000 pixels, 11.6 µm each at the retina (about 45 degrees)
DD = 1750 / PX              # a disc of 1.75 mm, in pixels


def noise(rng, shape, s):
    a = gaussian_filter(rng.standard_normal(shape), s, mode="wrap")
    return a / a.std()


def blob(yy, xx, y, x, ry, rx=None, soft=1.0, turn=0.0):
    """1 inside an ellipse, 0 outside, with a soft edge (`soft` pixels)."""
    rx = rx or ry
    c, s = np.cos(turn), np.sin(turn)
    u, v = ((xx - x) * c + (yy - y) * s) / rx, (-(xx - x) * s + (yy - y) * c) / ry
    r = np.sqrt(u * u + v * v)
    return 1 / (1 + np.exp(np.clip((r - 1) * min(rx, ry) / soft, -30, 30)))


def vessels(seed, disc, fovea):
    """Two drawings (arteries, veins): how much vessel lies on each pixel. Drawn at double size for smooth edges."""
    rng = np.random.default_rng(seed)
    K = 2
    pictures = [Image.new("L", (N * K, N * K)) for _ in range(2)]
    pens = [ImageDraw.Draw(x) for x in pictures]
    out = np.sign(disc[0] - fovea[0])                     # which side of the picture the nose is on

    def line(pen, pts, w0, w1):
        for i in range(len(pts) - 1):
            w = (w0 + (w1 - w0) * i / len(pts)) * K
            (x, y), (u, v) = pts[i] * K, pts[i + 1] * K
            pens[pen].line([x, y, u, v], fill=255, width=max(1, round(w)))
            pens[pen].ellipse([u - w / 2, v - w / 2, u + w / 2, v + w / 2], fill=255)

    def branches(pen, pts, w0, w1, depth, sides=(-1, 1), every=(55, 120)):
        """Smaller vessels that leave this one, each thinner and more bent than the last."""
        at = rng.uniform(40, 90)
        side = rng.choice(sides)
        while at / 5 < len(pts) - 3:
            i = int(at / 5)
            a = np.arctan2(*(pts[i + 1] - pts[i])[::-1])
            w = (w0 + (w1 - w0) * i / len(pts))
            side = -side if len(sides) > 1 else side
            grow(pen, pts[i], a + side * rng.uniform(0.45, 0.85), w * rng.uniform(0.42, 0.62), rng.uniform(0.35, 0.75) * (len(pts) - i) * 5 + 40, depth + 1, -side)
            at += rng.uniform(*every)

    def grow(pen, p, a, w, left, depth, turn):
        if w < 1.05 or left < 40 or depth > 3:
            return
        pts, wob, curve = [np.array(p, float)], 0.0, turn * rng.uniform(0.001, 0.006)
        for _ in range(int(left / 5)):
            wob = 0.88 * wob + rng.normal(0, 0.030)
            a += 0.5 * wob + curve
            q = pts[-1] + 5 * np.array([np.cos(a), np.sin(a)])
            if np.hypot(*(q - fovea)) < 0.36 * DD or np.hypot(*(q - N / 2)) > 0.53 * N:
                break
            pts.append(q)
        line(pen, pts, w, max(0.8, w * 0.55))
        branches(pen, pts, w, w * 0.55, depth, every=(60, 150))

    for up in (-1, 1):                                    # -1 = above the macula
        for pen, w, wide in ((1, 11.0, 1.0), (0, 7.8, 0.86)):
            # the big pair around the macula: up from the disc, over it, and slowly together behind it
            t = np.linspace(0, 1, 190)
            j, far = rng.uniform(0.92, 1.1), rng.uniform(0.7, 1.3)
            x = disc[0] - out * DD * (0.02 + 0.10 * (1 - np.exp(-20 * t)) + 5.3 * t ** 1.25)
            y = disc[1] + up * DD * (2.05 * wide * j * (1 - np.exp(-7.5 * t)) - far * 0.9 * t ** 2 + 0.05) + 0.3 * DD * t
            sway = gaussian_filter(rng.standard_normal(190), 9)
            y = y + sway / sway.std() * 5 * np.minimum(1, t * 6)
            pts = np.stack([x, y], 1)
            steps = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
            s = np.arange(0, steps[-1], 5)
            pts = np.stack([np.interp(s, steps, pts[:, 0]), np.interp(s, steps, pts[:, 1])], 1)
            pts = pts[np.hypot(*(pts - N / 2).T) < 0.53 * N]
            line(pen, pts, w, w * 0.45)
            branches(pen, pts, w, w * 0.45, 0, every=(85, 170))
            # towards the nose
            a = (0 if out > 0 else np.pi) + up * out * rng.uniform(0.62, 0.95) * (1 if pen else 0.8)
            start = disc + np.array([out * 3, up * 6.0])
            grow(pen, start, a, w * 0.66, 520, 1, -up * out)
        for k in range(2):                                # small ones straight to the macula
            grow(k, disc + np.array([-out * (14 + 8 * k), up * (16 + 12 * k)]), (np.pi if out > 0 else 0) - up * out * rng.uniform(0.18, 0.5), 2.7, 330, 3, up * out)
    return [np.asarray(x.resize((N, N), Image.LANCZOS), float) / 255 for x in pictures]


def fundus(seed, eye, cup=0.4, cup_v=None, drusen=0, bleeds=0, exudates=0, bleed_disc=None, notch=0.0, at="macula", tone=0.0, shift=(0, 0), take=0, look="colour", ga=0):
    """seed = the eye (its vessels, its spots); take = this photo of it (noise, light). shift: the camera stood a little elsewhere that day."""
    rng, shot = np.random.default_rng(seed + 1000), np.random.default_rng(seed * 100 + take)
    yy, xx = np.mgrid[0:N, 0:N].astype(float)
    side = 1 if eye == "OD" else -1
    mid = N / 2
    fovea = np.array([mid, mid + 8]) if at == "macula" else np.array([mid - side * 2.55 * DD, mid + 0.35 * DD])
    disc = fovea + np.array([side * 2.55 * DD, -0.3 * DD])
    art, vein = vessels(seed, disc, fovea)
    # the ground: brighter around the disc, darker and redder in the macula
    far = np.hypot(xx - mid, yy - mid) / mid
    base = 0.80 - 0.20 * far ** 2 + 0.035 * noise(rng, (N, N), 90) + 0.014 * noise(rng, (N, N), 14) + 0.010 * noise(rng, (N, N), 5)
    d_f, d_d = np.hypot(xx - fovea[0], yy - fovea[1]) / DD, np.hypot((xx - disc[0]), (yy - disc[1])) / DD
    base += 0.05 * np.exp(-(d_d / 1.5) ** 2)
    macula = 0.30 * np.exp(-(d_f / 0.55) ** 2) + 0.10 * np.exp(-(d_f / 1.1) ** 2)
    R, G, B = base * (0.96 + tone * 0.1) + 0.05, base * (0.525 + tone * 0.1) - 0.015, base * 0.27 - 0.01
    R, G, B = R * (1 - 0.32 * macula), G * (1 - 0.95 * macula), B * (1 - 0.9 * macula)
    spark = 0.10 * np.exp(-(d_f / 0.045) ** 2)            # the light reflected by the very middle
    R, G, B = R + spark, G + spark, B + 0.7 * spark
    # choroid: faint orange streaks behind the retina
    ch = noise(rng, (N, N), 9)
    ch = gaussian_filter(np.abs(ch) < 0.22, 2.2).astype(float) * np.clip(far - 0.15, 0, 1)
    R, G, B = R + 0.045 * ch, G + 0.045 * ch, B + 0.012 * ch
    # nerve fibres: a fine sheen that runs out of the disc
    ang = np.arctan2(yy - disc[1], xx - disc[0])
    lines = noise(rng, (1, 1400), (0, 2.0))[0]
    sheen = lines[((ang + np.pi) / (2 * np.pi) * 1399).astype(int)] * np.exp(-((d_d - 0.8) / 0.8) ** 2) * (np.abs(np.sin(ang)) ** 0.7)
    sheen = gaussian_filter(sheen, 1.5)
    R, G, B = R + 0.010 * sheen, G + 0.014 * sheen, B + 0.008 * sheen
    dark = np.zeros((N, N))
    gray = {"ground": base * (1 - 0.55 * np.exp(-(d_f / 0.5) ** 2)) * 0.62, "glow": np.zeros((N, N)), "hole": np.zeros((N, N))}
    # drusen: soft yellow spots, most of them near the middle
    for _ in range(drusen):
        r, a = abs(rng.normal(0.15, 0.62)), rng.uniform(0, 2 * np.pi)
        x, y, s = fovea[0] + r * DD * np.cos(a), fovea[1] + r * DD * np.sin(a), rng.choice([2.3, 3.2, 4.5, 6.5, 8.5], p=[.3, .3, .2, .13, .07])
        m = blob(yy, xx, y, x, s, s * rng.uniform(0.8, 1.25), soft=1.5 + s * 0.16, turn=rng.uniform(0, 3)) * rng.uniform(0.4, 0.85)
        R, G, B = R + (0.98 - R) * m * 0.55, G + (0.74 - G) * m * 0.62, B + (0.32 - B) * m * 0.5
        gray["glow"] += m * rng.uniform(-0.05, 0.28)
    if ga:                                                # a patch without pigment (shown dark in autofluorescence)
        m = blob(yy, xx, fovea[1] + 30, fovea[0] + side * 42, ga, ga * 1.3, soft=2.5)
        wob = gaussian_filter(rng.standard_normal((N, N)), 7)
        m = np.clip(m + wob / wob.std() * 0.16 * (m > 0.02) * (m < 0.98), 0, 1)
        gray["hole"] = m
        gray["glow"] += 0.20 * np.clip(gaussian_filter(m, 9) - m, 0, 1)
        R, G, B = R + (0.93 - R) * m * 0.35, G + (0.62 - G) * m * 0.45, B + (0.36 - B) * m * 0.4
    # vessels: shadow beside them, then the blood; a bright line on the arteries
    av = np.clip(art + vein, 0, 1)
    soft = gaussian_filter(av, 3.0)
    R, G, B = R * (1 - 0.05 * soft), G * (1 - 0.12 * soft), B * (1 - 0.10 * soft)
    a1, v1 = gaussian_filter(art, 0.9), gaussian_filter(vein, 0.9)
    R, G, B = R * (1 - 0.17 * a1), G * (1 - 0.46 * a1), B * (1 - 0.34 * a1)
    R, G, B = R * (1 - 0.36 * v1), G * (1 - 0.64 * v1), B * (1 - 0.42 * v1)
    core = np.clip(gaussian_filter(art, 2.2) - 0.62, 0, 1) * 1.6
    R, G, B = R + 0.16 * core, G + 0.13 * core, B + 0.05 * core
    # blood and hard exudates of diabetes
    for k in range(bleeds):
        r, a = rng.uniform(0.7, 2.6), rng.uniform(0, 2 * np.pi)
        x, y, s = fovea[0] + r * DD * np.cos(a), fovea[1] + r * DD * np.sin(a), rng.choice([1.7, 2.4, 4.2, 7.5], p=[.45, .25, .2, .1])
        if np.hypot(x - disc[0], y - disc[1]) < 0.75 * DD:
            continue
        dark = np.maximum(dark, blob(yy, xx, y, x, s, s * rng.uniform(0.8, 1.6), soft=1.0 + s * .12, turn=rng.uniform(0, 3)) * rng.uniform(.75, 1))
    if exudates:
        cx, cy = fovea[0] - side * 0.95 * DD, fovea[1] - 0.5 * DD
        for _ in range(exudates):
            a, r = rng.uniform(0, 2 * np.pi), rng.normal(0.36, 0.07) * DD
            m = blob(yy, xx, cy + r * np.sin(a), cx + r * np.cos(a), rng.uniform(1.4, 3.8), soft=0.9) * 0.9
            R, G, B = R + (1.0 - R) * m, G + (0.86 - G) * m, B + (0.48 - B) * m
    # the disc: pink rim, pale cup, vessels over it
    w = blob(yy, xx, disc[1], disc[0], DD / 2 * 1.06, DD / 2 * 0.97, soft=1.8)
    ring = blob(yy, xx, disc[1], disc[0], DD / 2 * 1.14, DD / 2 * 1.07, soft=3) - w
    R, G, B = R + 0.04 * ring, G + 0.08 * ring, B + 0.04 * ring
    cv = cup_v or cup
    cx, cy = disc[0] - side * 0.05 * DD, disc[1] + notch * 0.5 * DD
    c = blob(yy, xx, cy, cx, DD / 2 * 1.06 * (cv + notch), DD / 2 * 0.97 * cup, soft=4.0)
    tex = 1 + 0.02 * noise(rng, (N, N), 3)
    pale = [(0.99, 0.70, 0.42), (1.0, 0.91, 0.72)]
    for i, ch_ in enumerate((R, G, B)):
        rim = (pale[0][i] * (1 - c) + pale[1][i] * c) * tex * (0.97 - 0.05 * side * (xx - disc[0]) / DD)
        ch_[:] = ch_ * (1 - w) + w * rim * (1 - (0.14, 0.34, 0.30)[i] * np.clip(a1 + 0, 0, 1) * (1 - .35 * c)) * (1 - (0.26, 0.46, 0.36)[i] * v1 * (1 - .35 * c))
    if bleed_disc is not None:                            # a splinter bleed at the edge of the disc
        a = np.deg2rad(bleed_disc)
        x, y = disc[0] + 0.56 * DD * np.cos(a), disc[1] + 0.6 * DD * np.sin(a)
        dark = np.maximum(dark, blob(yy, xx, y, x, 3.0, 17, soft=1.4, turn=a) * 0.95)
    R, G, B = R * (1 - 0.42 * dark), G * (1 - 0.80 * dark), B * (1 - 0.66 * dark)
    if look == "fluorescence":                            # autofluorescence: vessels and disc dark, drusen a little bright
        g = gray["ground"] + 0.13 * gray["glow"] * 2
        g = g * (1 - 0.72 * np.clip(a1 + v1, 0, 1)) * (1 - 0.86 * w) * (1 - 0.84 * gray["hole"])
        g += 0.030 * shot.standard_normal((N, N)) * (0.5 + g)
        R = G = B = g
    img = np.stack([R, G, B], -1)
    if any(shift):
        img = np.stack([map_coordinates(img[..., i], [yy + shift[1], xx + shift[0]], order=1, mode="nearest") for i in range(3)], -1)
    light = 1 - 0.18 * far ** 3 + 0.05 * (xx - mid) / N * shot.choice([-1, 1])
    img = img * light[..., None]
    img = np.stack([gaussian_filter(img[..., i], 0.75) for i in range(3)], -1)
    if look == "colour":
        grain = gaussian_filter(shot.standard_normal((N, N)), 0.6) * 0.016
        img += grain[..., None] + shot.standard_normal(img.shape) * 0.006
    hole = blob(yy, xx, mid, mid, mid * 0.985, soft=1.2)
    img = np.clip(img, 0, 1) ** 1.06 * hole[..., None]
    return Image.fromarray((img * 255).astype(np.uint8))


W, H, AX = 1024, 496, 3.9          # OCT: 6 mm wide, 3.9 µm a pixel down


def oct_(seed, eye, center=265, srf=0, cysts=0, drusen=0, ped=0, take=0):
    """One line scan through the middle of the macula. center: µm from the inner surface to the pigment layer in the middle; srf: µm of fluid under the retina."""
    eyes, shot = np.random.default_rng(seed + 2000), np.random.default_rng(seed * 100 + take + 50)
    x = np.linspace(-3, 3, W)                              # mm
    nose = x if eye == "OD" else -x
    um = lambda v: np.asarray(v, float) / AX               # noqa: E731
    wave = gaussian_filter(eyes.standard_normal(W), 90) * 30
    bump = np.zeros(W)
    for _ in range(drusen):
        c, s, h = eyes.normal(0, 1.1), eyes.uniform(0.045, 0.13), eyes.uniform(18, 58)
        bump = np.maximum(bump, h * np.exp(-((x - c) / s) ** 2))
    raised = ped * np.exp(-((x - 0.35) / 0.42) ** 4)
    bm = 345 + 14 * (x / 3) ** 2 * -1 + wave               # the lower edge of the pigment layer, without what lifts it
    rpe = bm - um(bump + raised)
    fluid = um(srf * np.clip(1 - ((x + 0.1) / 1.25) ** 2, 0, None) ** 0.75)
    ez = rpe - um(26) - fluid
    pit = np.exp(-(x / 0.42) ** 2)
    wide = np.exp(-(x / 1.0) ** 2)
    nfl = um(14 + 34 * np.clip((nose + 0.6) / 3.6, 0, 1) ** 1.3 + 10 * np.clip(-nose / 3, 0, 1)) * (1 - pit)
    gcl = um(92 * np.exp(-((np.abs(x) - 1.05) / 0.95) ** 2) + 26) * (1 - np.exp(-(x / 0.50) ** 2))
    inl = um(38) * (1 - 0.96 * np.exp(-(x / 0.40) ** 2))
    opl = um(26) * (1 - 0.55 * np.exp(-(x / 0.36) ** 2))
    onl = um(66 + 34 * wide)
    elm_gap = um(34)
    o3 = gaussian_filter(np.minimum(ez, gaussian_filter(ez, 30) + 2), 15) - elm_gap      # outer limiting membrane: passes over small bumps
    i0 = W // 2
    # the middle is made exactly as thick as asked for: from the inner surface down to the line under the pigment layer
    need = center / AX - (bm[i0] + um(16) - o3[i0]) - (nfl + gcl + inl + opl + onl)[i0]
    swell = need * np.exp(-(np.abs(x) / (1.0 if cysts else 0.62)) ** 2.2)
    o2 = o3 - onl - swell * 0.55
    o1 = o2 - opl
    o0 = o1 - inl - swell * 0.45
    g0 = o0 - gcl
    top = g0 - nfl
    yy = np.arange(H)[:, None].astype(float)
    a = np.full((H, W), 0.045)
    edge = lambda up, down, s=1.1: 1 / (1 + np.exp(-(yy - up) / s)) * (1 / (1 + np.exp((yy - down) / s)))      # noqa: E731
    col = lambda f, **k: f(**k)                            # noqa: E731,F841
    tex = lambda s, k: 1 + k * noise(eyes, (H, W), s)      # noqa: E731
    a += 0.80 * edge(top, g0) * tex((1, 9), .09)
    a += 0.44 * edge(g0, o0) * tex((1, 12), .08)
    a += 0.215 * edge(o0, o1) * tex((1, 10), .10)
    a += 0.46 * edge(o1, o2) * tex((1, 10), .10)
    a += 0.135 * edge(o2, ez - 1) * tex((1, 12), .10)
    a += 0.24 * np.exp(-((yy - o3) / 1.1) ** 2)           # the thin line above the receptors
    weak = 1 - 0.55 * np.clip(fluid / 12, 0, 1)
    a += 0.66 * edge(ez - 1.5, ez + um(13)) * weak * tex((1, 14), .10)
    a += 0.20 * edge(ez + um(13), ez + um(26)) * 1.0
    a = np.where((yy > ez + um(26)) & (yy < rpe - 0.5), 0.05, a)
    a += 1.05 * edge(rpe - 0.5, rpe + um(17)) * tex((1, 12), .07)
    under = (yy > rpe + um(16)) & (yy < bm + um(16))
    a = np.where(under, 0.30, a)                           # drusen and the lifted pigment layer are filled, evenly grey
    a += 0.35 * np.exp(-((yy - bm - um(16)) / 1.0) ** 2) * (bm - rpe > 2)
    depth = (yy - bm - um(18)) * AX
    ch = np.clip(0.37 * np.exp(-np.clip(depth, 0, None) / 190), 0, 1)
    ves = noise(eyes, (H, W), (7, 13))
    ch = ch * (1 - 0.62 / (1 + np.exp(-(ves - 0.35) * 5)) * (depth > 25)) * (1 + 0.10 * noise(eyes, (H, W), (2, 3)))
    a = np.where(depth > 0, ch + 0.03, a)
    for _ in range(cysts):                                 # round dark spaces in the swollen layers
        c = eyes.normal(0, 0.42)
        i = int(np.clip((c + 3) / 6 * W, 0, W - 1))
        r = eyes.uniform(13, 30) * np.exp(-(c / 0.7) ** 2) * (0.45 + 0.55 * np.clip(need * AX / 110, 0, 1.3))
        y = eyes.uniform(o1[i] - 2, o2[i] + 18)
        r = min(r, (o3[i] - y) * 0.9, (y - top[i]) * 0.7)
        if r > 2.5:
            xx = np.arange(W)[None, :]
            m = blob(yy, xx, y, i, r, r * eyes.uniform(1.1, 1.7), soft=1.3)
            a = a * (1 - 0.92 * m) + 0.05 * m
            a += 0.14 * np.clip(blob(yy, xx, y, i, r + 2, r * 1.5 + 3, soft=1) - m, 0, 1)
    for _ in range(9):                                     # vessels of the retina: a bright cap and a shadow
        c = eyes.uniform(-2.9, 2.9)
        if abs(c) < 0.6:
            continue
        i, s = int((c + 3) / 6 * W), eyes.uniform(2.2, 5.5)
        shade = np.exp(-((np.arange(W) - i) / s) ** 2)[None, :]
        a *= 1 - 0.42 * shade * (yy > g0[i] + 6)
        a += 0.28 * blob(yy, np.arange(W)[None, :], g0[i] + 4, i, 5, s, soft=1.5)
    a = gaussian_filter(a, (0.6, 0.8))
    speck = gaussian_filter(shot.gamma(1.5, 1 / 1.5, (H, W)), (0.55, 0.95))
    speck = 1 + (speck - 1) * 0.95
    a = np.clip(a, 0, 1.2) * np.clip(speck, 0.05, 3) + np.abs(shot.normal(0, 0.028, (H, W)))
    a *= 1 - 0.14 * (x / 3)[None, :] ** 2
    a = np.clip(a * 1.02, 0, 1) ** 0.74
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L").convert("RGB")


def field(eye, loss, md, psd, p_md, p_psd, vfi, ght):
    """A visual field as the machine's file would hold it, drawn by the EHR's own code (app/visual_field.py). loss(x, y) = dB lost at a point, x counted away from the nose."""
    sys.path.insert(0, str(HERE.parents[1] / "backend"))
    from pydicom.dataset import Dataset
    from app import visual_field

    def ds_(**kw):
        d = Dataset()
        for k, v in kw.items():
            setattr(d, k, v)
        return d

    code = lambda name: ds_(CodeValue="1", CodingSchemeDesignator="99EX", CodeMeaning=name)      # noqa: E731
    rows = {21: 2, 15: 3, 9: 4, 3: 4, -3: 4, -9: 4, -15: 3, -21: 2}
    grid = [(x, y) for y, n in rows.items() for x in range(-6 * n + 3, 6 * n, 6)]
    grid += [(-27, 3), (-27, -3)]                          # the two points far on the side of the nose; x is counted towards the ear here
    points = []
    for x, y in grid:
        d = -float(loss(x, y))
        p = 0.5 if d < -8 else 1.0 if d < -6 else 2.0 if d < -5 else 5.0 if d < -4 else 50.0
        points.append(ds_(VisualFieldTestPointXCoordinate=float(x if eye == "OD" else -x), VisualFieldTestPointYCoordinate=float(y),
                          SensitivityValue=max(0.0, round(31 - 0.18 * (abs(x) + abs(y)) / 2 + d)), StimulusResults="SEEN" if 30 + d > 0 else "NOT SEEN",
                          VisualFieldTestPointNormalsSequence=[ds_(GeneralizedDefectCorrectedSensitivityDeviationFlag="YES", GeneralizedDefectCorrectedSensitivityDeviationValue=round(d, 1),
                                                                   GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue=p)]))
    ds = ds_(Modality="OPV", MeasurementLaterality="R" if eye == "OD" else "L", PerformedProtocolCodeSequence=[code("Visual Field 24-2 Test Pattern"), code("SITA Standard Test Strategy")],
             ResultsNormalsSequence=[ds_(GlobalDeviationFromNormal=md, LocalizedDeviationFromNormal=psd,
                                         **({"GlobalDeviationProbabilitySequence": [ds_(GlobalDeviationProbability=p_md)]} if p_md else {}), **({"LocalizedDeviationProbabilitySequence": [ds_(LocalizedDeviationProbability=p_psd)]} if p_psd else {}))],
             VisualFieldGlobalResultsIndexSequence=[
                 ds_(DataObservationSequence=[ds_(ConceptNameCodeSequence=[code("Visual Field Index")], NumericValue=str(vfi), MeasurementUnitsCodeSequence=[ds_(CodeValue="%", CodingSchemeDesignator="UCUM", CodeMeaning="percent")])]),
                 ds_(DataObservationSequence=[ds_(ConceptNameCodeSequence=[code("Glaucoma Hemifield Test")], ConceptCodeSequence=[code(ght)])])],
             FixationSequence=[ds_(FixationCheckedQuantity=14, PatientNotProperlyFixatedQuantity=1)], VisualFieldTestPointSequence=points)
    import io
    return Image.open(io.BytesIO(visual_field.draw(ds, {"OD": "R", "OS": "L"}[eye], None, ""))).convert("RGB"), visual_field.line(ds)


def mild(x, y):
    return 11 if x < -10 and 2 < y < 16 else 6.5 if x < -4 and 8 < y < 22 else 1.2 if (x * 7 + y * 3) % 4 > 2 else 0.3


def healthy(x, y):
    return 1.4 if (x * 5 + y * 7) % 11 > 7 else 0.2 if (x + y) % 4 > 1 else -0.9


# The days and the patients are in lib/demo_scans.ts.
PICTURES = {
    "omar-oct-od-1": lambda: oct_(9, "OD", 431, srf=95, cysts=9, ped=90, take=1),
    "omar-oct-od-2": lambda: oct_(9, "OD", 344, srf=0, cysts=7, ped=80, take=2),
    "omar-oct-od-3": lambda: oct_(9, "OD", 291, srf=0, cysts=3, ped=70, take=3),
    "omar-oct-os-1": lambda: oct_(19, "OS", 262, drusen=14, take=1),
    "omar-oct-os-2": lambda: oct_(19, "OS", 263, drusen=14, take=2),
    "omar-photo-os-1": lambda: fundus(19, "OS", cup=.35, drusen=60, take=1),
    "omar-faf-os-1": lambda: fundus(19, "OS", cup=.35, drusen=60, take=2, look="fluorescence"),
    "ben-oct-os-1": lambda: oct_(31, "OS", 356, srf=60, cysts=5, ped=60, take=1),
    "ben-oct-os-2": lambda: oct_(31, "OS", 312, srf=26, cysts=1, ped=55, take=2),
    "ada-disc-od-1": lambda: fundus(5, "OD", cup=.58, cup_v=.60, at="disc", take=1),
    "ada-disc-od-2": lambda: fundus(5, "OD", cup=.58, cup_v=.60, at="disc", take=2, shift=(9, -6)),
    "ada-disc-os-1": lambda: fundus(6, "OS", cup=.61, cup_v=.65, at="disc", take=1),
    "ada-disc-os-2": lambda: fundus(6, "OS", cup=.61, cup_v=.65, at="disc", take=2, shift=(-7, 5)),
    "ada-field-od-1": lambda: field("OD", healthy, -0.8, 1.6, 0, 0, 99, "Within normal limits"),
    "ada-field-os-1": lambda: field("OS", mild, -2.9, 3.4, 5.0, 1.0, 94, "Outside normal limits"),
    "cleo-photo-od-1": lambda: fundus(2, "OD", cup=.3, bleeds=5, take=1),
    "cleo-photo-od-2": lambda: fundus(2, "OD", cup=.3, bleeds=15, take=2, shift=(6, 4)),
    "cleo-photo-os-1": lambda: fundus(3, "OS", cup=.3, take=1),
    "cleo-photo-os-2": lambda: fundus(3, "OS", cup=.3, bleeds=3, take=2, shift=(-5, 3)),
    "ivy-field-od-1": lambda: field("OD", lambda x, y: healthy(y, x), -0.4, 1.4, 0, 0, 99, "Within normal limits"),
    "ivy-field-os-1": lambda: field("OS", healthy, -0.9, 1.7, 0, 0, 98, "Within normal limits"),
}


def one(name):
    made, words = PICTURES[name](), None
    if isinstance(made, tuple):
        made, words = made
    made.save(HERE / f"{name}.webp", quality=92 if words else 84, method=6)
    # mm down and across of one pixel, as a machine's file states it. A visual field is a drawing of numbers: nothing on it can be measured.
    size = None if words else [AX / 1000, 6 / (W - 1)] if "-oct-" in name else [PX / 1000, PX / 1000]
    return name, {"width": made.width, "height": made.height, **({"mm": [round(v, 7) for v in size]} if size else {}), **({"nominal": True} if size and "-oct-" not in name else {}), **({"words": words} if words else {})}


if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor
    listed = HERE / "scans.json"
    known = json.loads(listed.read_text()) if listed.exists() else {}
    with ProcessPoolExecutor() as pool:
        known |= dict(pool.map(one, sys.argv[1:] or PICTURES))
    listed.write_text(json.dumps({k: known[k] for k in PICTURES if k in known}, indent=1) + "\n")
