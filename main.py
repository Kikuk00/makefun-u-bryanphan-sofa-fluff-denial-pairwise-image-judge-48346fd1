#!/usr/bin/env python3
"""Sofa Fluff Denial - procedural editorial-cartoon illustration.

Stdlib only. Renders at 2x supersampling with a small scanline rasterizer
(slice-filled spans, so it stays fast in pure Python), box-downsamples to
1024x1024 for anti-aliasing, and writes a PNG with a hand-rolled encoder
(zlib + struct) to /output/entry.png.
"""
import math
import os
import random
import struct
import zlib

SS = 2                 # supersampling factor
SIZE = 1024
W = H = SIZE * SS

# ---------------------------------------------------------------- palette
OUTLINE = (92, 50, 30)        # warm dark brown cartoon outline
DARK_TEAL = (27, 58, 58)
WALL_TOP = (252, 226, 188)
WALL_BOT = (243, 201, 158)
FLOOR_TOP = (196, 134, 84)
FLOOR_BOT = (158, 100, 60)
PLANK_LINE = (132, 80, 48)
RUG_RED = (186, 82, 60)
RUG_CREAM = (236, 204, 158)
RUG_TEAL = (56, 126, 120)
SOFA_DARK = (34, 88, 86)
SOFA = (50, 122, 116)
SOFA_LIGHT = (74, 152, 142)
SOFA_SEAT = (62, 138, 130)
FOAM = (252, 216, 122)
FOAM_DARK = (238, 188, 88)
GOLD_LIGHT = (244, 192, 104)
GOLD = (228, 158, 74)
GOLD_DARK = (198, 118, 48)
EAR = (178, 102, 42)
EAR_INNER = (214, 144, 78)
CREAM = (255, 240, 208)
MUZZLE = (255, 246, 222)
NOSE = (62, 36, 30)
FLUFF = (255, 253, 246)
FLUFF_SHADE = (250, 241, 224)
FLUFF_SHADOW = (224, 231, 235)
RED = (198, 52, 52)
PINK = (249, 183, 154)
PAD = (196, 110, 96)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    # -- low level ------------------------------------------------------
    def span(self, y, x1, x2, color):
        """Fill horizontal span on supersampled row y, x1..x2 inclusive."""
        if y < 0 or y >= H:
            return
        if x1 < 0:
            x1 = 0
        if x2 >= W:
            x2 = W - 1
        if x2 < x1:
            return
        start = (y * W + x1) * 3
        n = x2 - x1 + 1
        self.buf[start:start + n * 3] = bytes(color) * n

    # -- primitives (all coords in 1024-space) --------------------------
    def rect(self, x, y, w, h, color):
        x1, x2 = int(round(x * SS)), int(round((x + w) * SS)) - 1
        for yy in range(int(round(y * SS)), int(round((y + h) * SS))):
            self.span(yy, x1, x2, color)

    def rect_grad(self, x, y, w, h, top, bottom):
        x1, x2 = int(round(x * SS)), int(round((x + w) * SS)) - 1
        y1, y2 = int(round(y * SS)), int(round((y + h) * SS))
        for yy in range(y1, y2):
            t = (yy - y1) / max(1, y2 - y1 - 1)
            self.span(yy, x1, x2, lerp(top, bottom, t))

    def ellipse(self, cx, cy, rx, ry, color, angle=0.0, grad=None):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        a = math.radians(angle)
        c, s = math.cos(a), math.sin(a)
        y_ext = math.sqrt((rx * s) ** 2 + (ry * c) ** 2)
        qa = (c / rx) ** 2 + (s / ry) ** 2
        for yy in range(int(math.floor(cy - y_ext)), int(math.ceil(cy + y_ext)) + 1):
            dy = yy + 0.5 - cy
            qb = 2.0 * dy * c * s * (1.0 / rx ** 2 - 1.0 / ry ** 2)
            qc = dy * dy * ((s / rx) ** 2 + (c / ry) ** 2) - 1.0
            disc = qb * qb - 4.0 * qa * qc
            if disc < 0:
                continue
            root = math.sqrt(disc)
            dx1 = (-qb - root) / (2.0 * qa)
            dx2 = (-qb + root) / (2.0 * qa)
            col = color
            if grad is not None:
                t = min(1.0, max(0.0, (yy - (cy - y_ext)) / (2.0 * y_ext)))
                col = lerp(grad[0], grad[1], t)
            self.span(yy, int(math.ceil(cx + dx1)), int(math.floor(cx + dx2)), col)

    def ellipse_o(self, cx, cy, rx, ry, color, angle=0.0, outline=OUTLINE,
                  ow=4.0, grad=None):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline, angle)
        self.ellipse(cx, cy, rx, ry, color, angle, grad=grad)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def polygon(self, pts, color):
        p = [(x * SS, y * SS) for x, y in pts]
        ys = [q[1] for q in p]
        n = len(p)
        for yy in range(int(math.floor(min(ys))), int(math.ceil(max(ys))) + 1):
            yc = yy + 0.5
            xs = []
            for i in range(n):
                x1, y1 = p[i]
                x2, y2 = p[(i + 1) % n]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, int(math.ceil(xs[i])), int(math.floor(xs[i + 1])), color)

    def thick_line(self, p1, p2, width, color):
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        self.polygon([(p1[0] + nx, p1[1] + ny), (p2[0] + nx, p2[1] + ny),
                      (p2[0] - nx, p2[1] - ny), (p1[0] - nx, p1[1] - ny)], color)
        self.circle(p1[0], p1[1], width / 2.0, color)
        self.circle(p2[0], p2[1], width / 2.0, color)

    def polyline(self, pts, width, color, closed=False):
        seq = list(pts) + ([pts[0]] if closed else [])
        for i in range(len(seq) - 1):
            self.thick_line(seq[i], seq[i + 1], width, color)

    def polygon_o(self, pts, color, outline=OUTLINE, ow=5.0):
        self.polygon(pts, color)
        self.polyline(pts, ow, outline, closed=True)

    def arc(self, cx, cy, rx, ry, a1, a2, width, color, steps=28):
        pts = []
        for i in range(steps + 1):
            a = math.radians(a1 + (a2 - a1) * i / steps)
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.polyline(pts, width, color)

    def rounded_rect(self, x, y, w, h, r, color):
        self.rect(x + r, y, w - 2 * r, h, color)
        self.rect(x, y + r, w, h - 2 * r, color)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, color)

    def rounded_rect_o(self, x, y, w, h, r, color, outline=OUTLINE, ow=4.0):
        self.rounded_rect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, outline)
        self.rounded_rect(x, y, w, h, r, color)


def rot_pts(cx, cy, w, h, angle):
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)
    out = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        out.append((cx + dx * c - dy * s, cy + dx * s + dy * c))
    return out


def fluff(cv, cx, cy, scale, seed, blobs=9):
    """One soft stuffing puff: shadow layer, white body, cream highlights."""
    rng = random.Random(seed)
    parts = [(0.0, 0.0, 1.0)]
    for _ in range(blobs - 1):
        ang = rng.uniform(0, 2 * math.pi)
        dist = rng.uniform(0.45, 0.95)
        parts.append((math.cos(ang) * dist * 1.25, math.sin(ang) * dist * 0.72,
                      rng.uniform(0.5, 0.85)))
    for dx, dy, r in parts:      # soft blue-grey shadow, dropped down
        cv.ellipse(cx + dx * scale, cy + dy * scale + scale * 0.20,
                   r * scale * 1.04, r * scale * 0.92, FLUFF_SHADOW)
    for dx, dy, r in parts:      # white body
        cv.ellipse(cx + dx * scale, cy + dy * scale, r * scale, r * scale * 0.88, FLUFF)
    for dx, dy, r in parts[::2]:  # soft crescents, not spots: shade low, light high
        cv.ellipse(cx + dx * scale, cy + dy * scale + r * scale * 0.52,
                   r * scale * 0.78, r * scale * 0.34, FLUFF_SHADE)
        cv.ellipse(cx + dx * scale - r * scale * 0.22, cy + dy * scale - r * scale * 0.42,
                   r * scale * 0.52, r * scale * 0.26, (255, 255, 255))


def fluff_pile(cv, cx, cy, w, seed, count=7, scale=34):
    rng = random.Random(seed * 7919 + 13)
    for i in range(count):
        t = i / max(1, count - 1)
        x = cx - w / 2 + w * t + rng.uniform(-14, 14)
        y = cy + rng.uniform(-12, 12) - math.sin(t * math.pi) * 16
        fluff(cv, x, y, scale * rng.uniform(0.8, 1.2), seed * 100 + i)


# ------------------------------------------------------------------- scene
def draw_room(cv):
    cv.rect_grad(0, 0, SIZE, 712, WALL_TOP, WALL_BOT)
    # faint wall panelling
    for x in (128, 384, 640, 896):
        cv.rect(x, 24, 5, 640, (238, 208, 168))
    cv.rect(0, 664, SIZE, 16, (226, 186, 140))          # skirting board
    cv.rect(0, 680, SIZE, 8, (204, 162, 116))
    # floorboards
    cv.rect_grad(0, 688, SIZE, SIZE - 688, FLOOR_TOP, FLOOR_BOT)
    for i, y in enumerate(range(724, SIZE, 52)):
        cv.rect(0, y, SIZE, 4, PLANK_LINE)
        for x in range((i * 173) % 340, SIZE, 340):
            cv.rect(x, y - 48, 4, 48, PLANK_LINE)
    # rug: layered rings with a dotted border
    cv.ellipse(512, 884, 452, 138, OUTLINE)
    cv.ellipse(512, 884, 446, 132, RUG_RED)
    cv.ellipse(512, 884, 396, 110, RUG_CREAM)
    cv.ellipse(512, 884, 348, 92, RUG_TEAL)
    cv.ellipse(512, 884, 288, 70, (70, 142, 134))
    for i in range(28):
        a = i / 28 * 2 * math.pi
        cv.circle(512 + 420 * math.cos(a), 884 + 120 * math.sin(a), 7, RUG_CREAM)


def draw_window(cv):
    # warm light patch spilling onto wall/floor
    cv.polygon([(96, 356), (300, 356), (470, 700), (180, 700)], (250, 228, 178))
    cv.rounded_rect_o(64, 56, 216, 300, 10, (255, 250, 238), outline=(150, 96, 58), ow=5)
    cv.rect_grad(82, 74, 180, 264, (168, 216, 238), (226, 242, 240))
    cv.circle(216, 132, 34, (255, 214, 92))              # sun
    cv.circle(216, 132, 44, (255, 230, 150))
    cv.circle(216, 132, 34, (255, 214, 92))
    cv.polygon([(82, 338), (82, 302), (138, 274), (196, 306), (262, 288),
                (262, 338)], (140, 196, 138))            # hills, clipped to pane
    cv.polygon([(82, 338), (150, 306), (216, 330), (262, 314), (262, 338)],
               (112, 178, 118))
    for cx, cy, r in ((126, 120, 26), (152, 112, 20), (104, 112, 18)):
        cv.circle(cx, cy, r, (255, 255, 255))            # cloud
    cv.rect(166, 74, 10, 264, (255, 250, 238))           # muntins
    cv.rect(82, 196, 180, 10, (255, 250, 238))
    # curtains
    cv.polygon_o([(58, 48), (118, 48), (104, 200), (122, 356), (66, 356), (78, 200)],
                 (204, 96, 70), outline=(150, 62, 44), ow=4)
    cv.polygon_o([(226, 48), (288, 48), (272, 200), (286, 356), (232, 356), (244, 200)],
                 (204, 96, 70), outline=(150, 62, 44), ow=4)
    for x in (88, 258):
        cv.thick_line((x, 70), (x - 4, 330), 6, (176, 74, 52))
    cv.rect(48, 350, 248, 14, (170, 112, 68))            # sill


def draw_wall_decor(cv):
    # clock, centre top
    cv.circle(512, 104, 52, OUTLINE)
    cv.circle(512, 104, 47, (255, 248, 232))
    for i in range(12):
        a = i / 12 * 2 * math.pi
        cv.circle(512 + 38 * math.cos(a), 104 + 38 * math.sin(a), 3.5, (150, 96, 58))
    cv.thick_line((512, 104), (512, 74), 7, OUTLINE)
    cv.thick_line((512, 104), (538, 116), 7, OUTLINE)
    cv.circle(512, 104, 6, RED)
    # picture frame, knocked askew (storytelling)
    cv.polygon_o(rot_pts(832, 158, 216, 158, 9), (146, 92, 54), ow=5)
    cv.polygon(rot_pts(832, 158, 184, 126, 9), (240, 232, 206))
    inner = rot_pts(832, 176, 150, 66, 9)
    cv.polygon(inner, (150, 200, 150))
    cv.circle(786, 128, 20, (255, 206, 92))
    cv.polygon_o([(800, 196), (832, 150), (866, 196)], (196, 96, 70), ow=4)
    cv.rect(820, 178, 26, 22, (255, 244, 220))


def draw_sofa(cv):
    cv.ellipse(512, 806, 470, 54, (120, 76, 46))         # ground shadow
    # backrest
    cv.rounded_rect_o(104, 352, 816, 318, 64, SOFA, outline=DARK_TEAL, ow=5)
    cv.rounded_rect(128, 372, 768, 120, 48, SOFA_LIGHT)
    cv.rounded_rect(128, 372, 768, 70, 36, (88, 166, 156))
    # back cushions
    cv.rounded_rect_o(146, 392, 336, 228, 42, SOFA_LIGHT, outline=DARK_TEAL, ow=4)
    cv.rounded_rect_o(542, 392, 336, 228, 42, SOFA_LIGHT, outline=DARK_TEAL, ow=4)
    for cx in (230, 398, 626, 794):                      # tuft buttons
        for cy in (452, 548):
            cv.circle(cx, cy, 8, SOFA_DARK)
            cv.circle(cx - 2, cy - 2, 3, (110, 190, 178))
    # seat cushions
    cv.rounded_rect_o(140, 600, 352, 104, 34, SOFA_SEAT, outline=DARK_TEAL, ow=4)
    cv.rounded_rect_o(532, 600, 352, 104, 34, SOFA_SEAT, outline=DARK_TEAL, ow=4)
    # base + legs
    cv.rounded_rect_o(120, 686, 784, 104, 26, SOFA_DARK, outline=DARK_TEAL, ow=5)
    for x in (168, 820):
        cv.polygon_o([(x, 786), (x + 34, 786), (x + 28, 826), (x + 6, 826)],
                     (120, 76, 46), ow=4)
    # arms with rolled tops
    for x in (58, 836):
        cv.rounded_rect_o(x, 478, 132, 312, 44, SOFA, outline=DARK_TEAL, ow=5)
        cv.ellipse_o(x + 66, 486, 72, 46, SOFA_LIGHT, outline=DARK_TEAL, ow=4)
        cv.ellipse(x + 66, 478, 46, 28, (96, 176, 164))
    # scratch marks on the right arm
    for i in range(3):
        cv.thick_line((884 + i * 22, 560), (872 + i * 22, 640), 6, (150, 214, 200))

    # ---- torn left cushion: ripped hole, foam, springs, fabric flap
    hole = [(158, 448), (212, 420), (272, 436), (304, 490), (282, 556),
            (216, 586), (164, 556), (140, 498)]
    cv.polygon_o(hole, (36, 52, 50), outline=DARK_TEAL, ow=5)
    foam = [(182, 464), (232, 446), (276, 468), (286, 514), (250, 556),
            (198, 552), (170, 510)]
    cv.polygon(foam, FOAM)
    cv.polygon([(200, 500), (250, 486), (262, 522), (220, 542), (196, 524)], FOAM_DARK)
    for sx, sy in ((196, 468), (240, 460), (218, 518)):  # exposed springs
        pts = [(sx + (15 if i % 2 else -15), sy + i * 14) for i in range(6)]
        cv.polyline(pts, 9, (104, 114, 122))
        cv.polyline([(x - 2, y - 2) for x, y in pts], 4, (220, 230, 236))
    cv.polygon_o([(158, 448), (122, 522), (140, 614), (190, 562), (176, 500)],
                 SOFA_DARK, outline=DARK_TEAL, ow=4)     # hanging fabric flap
    # chewed right seat-cushion corner: scalloped foam bite
    for cx, cy, r in ((858, 618, 26), (884, 642, 24), (862, 664, 22), (838, 640, 20)):
        cv.circle(cx, cy, r, FOAM)
        cv.circle(cx - 5, cy - 6, r * 0.55, (255, 232, 160))


def draw_tail(cv):
    pts = [(372, 806), (268, 838), (176, 824), (132, 764)]
    cv.polyline(pts, 86, OUTLINE)
    cv.polyline(pts, 70, GOLD_DARK)
    cv.polyline([(300, 832), (206, 822), (150, 776)], 40, GOLD)
    fluff(cv, 138, 748, 30, 4242, blobs=7)               # cream tail tip in fluff
    cv.ellipse(140, 756, 40, 30, CREAM, angle=-38)
    for r in (58, 92):                                   # wag motion arcs
        cv.arc(150, 740, r, r * 0.8, 150, 232, 7, (170, 110, 66))


def draw_dog(cv):
    # haunches + chest
    cv.ellipse_o(512, 748, 228, 188, GOLD, ow=5, grad=(GOLD, GOLD_DARK))
    cv.ellipse(392, 668, 76, 158, GOLD_DARK, angle=14)   # side shading
    cv.ellipse(632, 668, 76, 158, GOLD_DARK, angle=-14)
    cv.ellipse(512, 630, 172, 216, GOLD, grad=(GOLD_LIGHT, GOLD))
    cv.ellipse(512, 706, 110, 148, CREAM, grad=(MUZZLE, CREAM))   # belly
    # chest fur zigzag
    zig = [(440, 560), (470, 606), (494, 562), (518, 612), (542, 562),
           (568, 606), (590, 558), (560, 530), (466, 530)]
    cv.polygon(zig, CREAM)
    for sx, sy, ex, ey in ((398, 640, 424, 700), (626, 640, 600, 700),
                           (410, 730, 436, 782), (614, 730, 588, 782)):
        cv.thick_line((sx, sy), (ex, ey), 7, GOLD_DARK)  # fur strokes

    # hind legs + splayed paws
    cv.ellipse_o(336, 818, 118, 72, GOLD, angle=-18, ow=5)
    cv.ellipse_o(688, 818, 118, 72, GOLD, angle=18, ow=5)
    cv.ellipse_o(282, 888, 86, 38, GOLD_LIGHT, angle=-8, ow=5)
    cv.ellipse_o(742, 888, 86, 38, GOLD_LIGHT, angle=8, ow=5)
    for cx in (282, 742):
        cv.ellipse(cx, 896, 52, 22, CREAM)               # pale paw front
        for dx in (-34, 0, 34):
            cv.arc(cx + dx, 884, 15, 20, 200, 340, 6, OUTLINE)  # toe curves

    # front leg planted (viewer left), chest-out stance
    cv.thick_line((428, 648), (412, 856), 100, OUTLINE)
    cv.thick_line((428, 648), (412, 856), 84, GOLD)
    cv.thick_line((406, 680), (398, 830), 30, GOLD_LIGHT)
    cv.ellipse_o(408, 888, 64, 38, GOLD_LIGHT, ow=5)
    for dx in (-30, 0, 30):
        cv.thick_line((408 + dx, 862), (408 + dx, 888), 6, OUTLINE)

    # raised paw (viewer right): "I swear, it wasn't me"
    cv.thick_line((606, 636), (698, 596), 98, OUTLINE)
    cv.thick_line((606, 636), (698, 596), 82, GOLD)
    cv.thick_line((698, 596), (724, 492), 92, OUTLINE)
    cv.thick_line((698, 596), (724, 492), 76, GOLD)
    cv.thick_line((706, 580), (726, 500), 28, GOLD_LIGHT)

    # ears behind head
    cv.ellipse_o(340, 402, 74, 152, EAR, angle=16, ow=5)
    cv.ellipse_o(684, 402, 74, 152, EAR, angle=-16, ow=5)
    cv.ellipse(352, 420, 42, 112, EAR_INNER, angle=16)
    cv.ellipse(672, 420, 42, 112, EAR_INNER, angle=-16)
    for sx, sy in ((322, 330), (316, 420), (702, 330), (708, 420)):
        cv.thick_line((sx, sy), (sx + (10 if sx < 512 else -10), sy + 62), 7, (146, 80, 34))

    # head
    cv.ellipse_o(512, 368, 194, 174, GOLD, ow=5, grad=(GOLD_LIGHT, GOLD))
    cv.ellipse(512, 292, 132, 92, (250, 208, 128))       # forehead light
    # cheek fur tufts
    cv.polygon_o([(336, 430), (296, 486), (348, 492), (322, 540), (392, 520), (372, 452)],
                 GOLD, ow=4)
    cv.polygon_o([(688, 430), (728, 486), (676, 492), (702, 540), (632, 520), (652, 452)],
                 GOLD, ow=4)
    # top tuft: low, swept, retriever-like (not cat ears)
    cv.polygon_o([(446, 222), (478, 186), (500, 214), (528, 184), (552, 216),
                  (580, 196), (574, 234), (520, 212), (472, 236)], GOLD, ow=4)

    # collar + tag (over neck, under chin)
    cv.arc(512, 470, 128, 96, 18, 162, 36, OUTLINE)
    cv.arc(512, 470, 128, 96, 18, 162, 26, RED)
    cv.circle(512, 574, 27, OUTLINE)
    cv.circle(512, 574, 22, (250, 202, 84))
    cv.polygon([(512, 560), (518, 570), (528, 570), (520, 577), (523, 588),
                (512, 581), (501, 588), (504, 577), (496, 570), (506, 570)], (214, 150, 40))

    # muzzle + nose
    cv.ellipse_o(512, 456, 114, 80, MUZZLE, ow=4)
    cv.ellipse(512, 486, 78, 44, CREAM)
    cv.ellipse_o(512, 422, 48, 31, NOSE, ow=4)
    cv.ellipse(494, 410, 16, 9, (255, 255, 255), angle=-24)
    cv.circle(492, 430, 6, (30, 18, 16))
    cv.circle(532, 430, 6, (30, 18, 16))
    for dx, dy in ((-72, 448), (-52, 462), (72, 448), (52, 462)):
        cv.circle(512 + dx, dy, 3.5, (190, 140, 96))     # whisker dots
    # guilty smirk: down from nose, sweeping up to one side
    cv.thick_line((512, 450), (512, 472), 7, OUTLINE)
    cv.arc(540, 448, 34, 30, 40, 128, 8, OUTLINE)
    cv.arc(484, 452, 26, 24, 52, 118, 7, OUTLINE)
    cv.ellipse_o(584, 486, 20, 13, (244, 140, 148), angle=28, ow=3)  # tongue tip
    cv.ellipse(392, 452, 34, 20, PINK, angle=-12)        # blush
    cv.ellipse(632, 452, 34, 20, PINK, angle=12)

    # eyes: big, side-eye glancing at the torn cushion (viewer left)
    for cx in (438, 586):
        cv.ellipse_o(cx, 352, 40, 47, (255, 255, 255), ow=5)
        cv.circle(cx - 19, 360, 21, (122, 72, 36))       # iris, hard side-eye left
        cv.circle(cx - 20, 361, 11, (34, 20, 16))        # pupil
        cv.circle(cx - 27, 351, 7, (255, 255, 255))      # highlights
        cv.circle(cx - 12, 370, 3.5, (255, 255, 255))
        cv.arc(cx, 344, 42, 48, 196, 344, 9, OUTLINE)    # upper lid line
    # raised, asymmetric innocent eyebrows
    cv.arc(438, 300, 52, 30, 198, 332, 11, (146, 80, 34))
    cv.arc(586, 292, 52, 30, 208, 342, 11, (146, 80, 34))

    # raised paw pad, in front of the ear
    cv.ellipse_o(728, 448, 54, 64, GOLD_LIGHT, ow=5)
    cv.ellipse(728, 468, 27, 21, PAD)                    # main pad
    for dx, dy in ((-32, 424), (0, 412), (32, 424)):
        cv.ellipse(728 + dx, dy, 13, 16, PAD)            # toe beans
    cv.ellipse(712, 430, 12, 20, CREAM, angle=-20)


def draw_fluff_and_props(cv):
    # burst spilling from the torn cushion's lower lip (hole/springs stay visible)
    fluff(cv, 238, 592, 40, 101, blobs=9)
    fluff(cv, 318, 540, 34, 102)
    fluff(cv, 356, 600, 36, 103)
    fluff_pile(cv, 250, 660, 300, 104, count=6, scale=36)
    fluff_pile(cv, 782, 656, 280, 105, count=6, scale=34)
    fluff(cv, 852, 560, 40, 106)
    fluff(cv, 132, 640, 42, 107)
    fluff(cv, 896, 700, 46, 108)

    # toppled mug + coffee spill (viewer left floor)
    cv.ellipse(168, 938, 86, 24, (110, 64, 40))
    cv.ellipse(150, 932, 58, 16, (140, 88, 52))
    cv.polygon_o([(108, 884), (178, 868), (192, 918), (122, 934)], RED, ow=5)
    cv.ellipse(186, 893, 14, 26, (140, 36, 36), angle=14)
    cv.arc(112, 908, 26, 24, 96, 268, 10, RED)
    cv.arc(112, 908, 26, 24, 96, 268, 5, (140, 36, 36))
    # fallen book (viewer right floor)
    cv.polygon_o(rot_pts(862, 928, 150, 104, -12), (62, 96, 160), ow=5)
    cv.polygon(rot_pts(856, 922, 128, 84, -12), (255, 248, 230))
    for i in range(3):
        cv.thick_line((812, 904 + i * 20), (892, 888 + i * 20), 5, (170, 178, 190))
    # chewed cushion chunk on the floor
    cv.polygon_o([(706, 952), (782, 936), (800, 984), (722, 998)], SOFA, outline=DARK_TEAL, ow=4)
    for cx, cy in ((742, 958), (770, 972), (724, 978)):
        cv.circle(cx, cy, 13, FOAM)

    # foreground fluff drifts (over paws' edges, not hiding the dog)
    fluff_pile(cv, 210, 972, 380, 201, count=7, scale=42)
    fluff_pile(cv, 820, 976, 360, 202, count=7, scale=42)
    fluff_pile(cv, 512, 1006, 420, 203, count=6, scale=38)
    fluff(cv, 356, 918, 34, 204)
    fluff(cv, 664, 922, 34, 205)
    fluff(cv, 512, 946, 30, 206)
    # paw prints pressed into the foreground fluff
    for cx, cy, ang in ((252, 962, -18), (392, 990, 12), (646, 984, -10), (788, 958, 16)):
        cv.ellipse(cx, cy, 24, 18, FLUFF_SHADOW, angle=ang)
        for dx, dy in ((-26, -20), (-9, -28), (9, -28), (26, -20)):
            cv.ellipse(cx + dx, cy + dy, 8, 10, FLUFF_SHADOW, angle=ang)

    # fluff ON the dog: head, ear, nose, chest
    fluff(cv, 414, 214, 36, 301)
    fluff(cv, 612, 226, 26, 302)
    fluff(cv, 322, 512, 28, 303)
    fluff(cv, 548, 398, 15, 304, blobs=6)                # on the nose bridge
    fluff(cv, 448, 640, 24, 305)
    fluff(cv, 612, 724, 22, 306)
    # floating puffs in the air, with drift dots
    for i, (cx, cy, s) in enumerate(((168, 300, 30), (330, 150, 24), (700, 150, 28),
                                     (884, 330, 32), (120, 452, 24), (916, 500, 26),
                                     (452, 104, 18), (806, 252, 18), (238, 238, 16))):
        fluff(cv, cx, cy, s, 400 + i, blobs=7)
        for dx, dy in ((-s * 1.9, 6), (s * 1.8, -4), (0, s * 1.5)):
            cv.circle(cx + dx, cy + dy, 5, FLUFF_SHADE)


# ------------------------------------------------------------------- output
def downsample(buf):
    """2x2 box average from supersampled RGB to 1024x1024 RGB bytes."""
    out = bytearray(SIZE * SIZE * 3)
    stride = W * 3
    o = 0
    for y in range(SIZE):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        for x in range(SIZE):
            i0 = r0 + x * 6
            i1 = r1 + x * 6
            out[o] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2
            out[o + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1] + buf[i1 + 4]) >> 2
            out[o + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2] + buf[i1 + 5]) >> 2
            o += 3
    return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    row = SIZE * 3
    for y in range(SIZE):
        raw.append(0)                                    # filter: none
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def main():
    cv = Canvas()
    draw_room(cv)
    draw_window(cv)
    draw_wall_decor(cv)
    draw_sofa(cv)
    # fluff bursting behind the dog before the dog sits in front of it
    fluff(cv, 330, 402, 34, 99, blobs=8)
    fluff(cv, 724, 430, 40, 98)
    draw_tail(cv)
    draw_dog(cv)
    draw_fluff_and_props(cv)
    os.makedirs("/output", exist_ok=True)
    write_png("/output/entry.png", downsample(cv.buf))


if __name__ == "__main__":
    main()
