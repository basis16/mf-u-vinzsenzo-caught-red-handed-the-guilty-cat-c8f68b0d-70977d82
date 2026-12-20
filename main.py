#!/usr/bin/env python3
"""Caught Red-Handed: a dramatically guilty cat beside a knocked-over mug.

Pure Python standard library. A small scanline rasterizer draws the scene at
2x supersampling, box-downsamples it, and encodes a deterministic PNG with
zlib/struct. No fonts, images, network, or third-party packages are used.
"""

import math
import os
import struct
import zlib

W = H = 1024
SS = 2  # supersampling factor for anti-aliased edges

# Palette: deep teal wall makes the orange cat and red mug pop at thumbnail
# size; warm wood and dark coffee carry the story on the table.
INK = (43, 26, 18)
WALL_TOP = (24, 74, 72)
WALL_BOT = (43, 112, 102)
WALL_PANEL = (31, 90, 86)
WOOD_TOP = (176, 116, 64)
WOOD_BOT = (122, 72, 38)
WOOD_LINE = (96, 54, 28)
CAT = (238, 145, 52)
CAT_LIGHT = (250, 178, 92)
CAT_DARK = (196, 102, 34)
CAT_STRIPE = (170, 82, 26)
CREAM = (255, 236, 205)
PINK = (232, 116, 132)
PINK_DARK = (196, 80, 102)
MUG = (204, 42, 42)
MUG_DARK = (150, 26, 30)
MUG_LIGHT = (238, 92, 76)
COFFEE = (62, 32, 16)
COFFEE_LIGHT = (112, 64, 32)
COFFEE_GLOSS = (170, 112, 66)
WHITE = (255, 252, 244)
BUBBLE = (255, 250, 235)
SWEAT = (126, 205, 235)
SHADOW = (88, 52, 28)


def _lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    """RGB canvas drawn in logical 1024-space, stored supersampled."""

    def __init__(self):
        self.w = W * SS
        self.h = H * SS
        self.px = bytearray(self.w * self.h * 3)

    def _row_span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        start = (y * self.w + x0) * 3
        self.px[start:start + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def rect(self, x0, y0, x1, y1, color):
        for y in range(int(y0 * SS), int(y1 * SS) + 1):
            self._row_span(y, int(x0 * SS), int(x1 * SS), color)

    def vgradient(self, x0, y0, x1, y1, top, bottom):
        rows = max(1, int((y1 - y0) * SS))
        for i in range(rows + 1):
            y = int(y0 * SS) + i
            self._row_span(y, int(x0 * SS), int(x1 * SS),
                           _lerp(top, bottom, i / rows))

    def ellipse(self, cx, cy, rx, ry, color):
        cy_s, ry_s = cy * SS, ry * SS
        for y in range(int(cy_s - ry_s), int(cy_s + ry_s) + 1):
            t = (y - cy_s) / ry_s
            if abs(t) > 1:
                continue
            dx = rx * SS * math.sqrt(1 - t * t)
            self._row_span(y, int(cx * SS - dx), int(cx * SS + dx), color)

    def polygon(self, points, color):
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        for y in range(int(min(ys)), int(max(ys)) + 1):
            nodes = []
            for i in range(len(pts)):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % len(pts)]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    nodes.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._row_span(y, int(nodes[i]), int(nodes[i + 1]), color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def thick_line(self, x0, y0, x1, y1, width, color):
        """Round-capped capsule: stamp circles along the segment."""
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(2.0, width * 0.16)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                        width / 2, color)

    def polyline(self, points, width, color):
        for i in range(len(points) - 1):
            self.thick_line(points[i][0], points[i][1],
                            points[i + 1][0], points[i + 1][1], width, color)

    def bezier(self, p0, p1, p2, p3, width, color, steps=42):
        pts = []
        for i in range(steps + 1):
            t = i / steps
            u = 1 - t
            pts.append((
                u**3 * p0[0] + 3 * u * u * t * p1[0] +
                3 * u * t * t * p2[0] + t**3 * p3[0],
                u**3 * p0[1] + 3 * u * u * t * p1[1] +
                3 * u * t * t * p2[1] + t**3 * p3[1],
            ))
        self.polyline(pts, width, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, steps=40):
        pts = [(cx + rx * math.cos(a0 + (a1 - a0) * i / steps),
                cy + ry * math.sin(a0 + (a1 - a0) * i / steps))
               for i in range(steps + 1)]
        self.polyline(pts, width, color)

    def rounded_rect(self, x0, y0, x1, y1, r, color):
        self.rect(x0 + r, y0, x1 - r, y1, color)
        self.rect(x0, y0 + r, x1, y1 - r, color)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.circle(cx, cy, r, color)

    def outlined_ellipse(self, cx, cy, rx, ry, color, outline=INK, ow=7):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        self.ellipse(cx, cy, rx, ry, color)

    def downsample(self):
        out = bytearray(W * H * 3)
        src, sw = self.px, self.w
        for y in range(H):
            row0 = (2 * y) * sw * 3
            row1 = (2 * y + 1) * sw * 3
            dst = y * W * 3
            for x in range(W):
                i0 = row0 + 6 * x
                i1 = row1 + 6 * x
                o = dst + 3 * x
                out[o] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3]) >> 2
                out[o + 1] = (src[i0 + 1] + src[i0 + 4] +
                              src[i1 + 1] + src[i1 + 4]) >> 2
                out[o + 2] = (src[i0 + 2] + src[i0 + 5] +
                              src[i1 + 2] + src[i1 + 5]) >> 2
        return out


# Tiny 5x7 bitmap font, just the glyphs the speech bubble needs.
FONT = {
    "I": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "W": ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", ".#.#."),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "G": (".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."),
    "!": ("..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."),
    " ": (".....",) * 7,
}


def draw_text(c, text, cx, cy, scale, color):
    width = (len(text) * 6 - 1) * scale
    x = cx - width / 2
    y = cy - 7 * scale / 2
    for ch in text:
        glyph = FONT[ch]
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "#":
                    c.rect(x + gx * scale, y + gy * scale,
                           x + (gx + 1) * scale,
                           y + (gy + 1) * scale, color)
        x += 6 * scale


def paw_print(c, cx, cy, s, angle, color=COFFEE):
    """A small coffee paw print: one pad plus four toes."""
    ca, sa = math.cos(angle), math.sin(angle)
    def rot(dx, dy):
        return cx + dx * ca - dy * sa, cy + dx * sa + dy * ca
    px, py = rot(0, 6 * s)
    c.ellipse(px, py, 13 * s, 10 * s, color)
    for dx, dy in ((-16, -6), (-6, -12), (6, -12), (16, -6)):
        tx, ty = rot(dx * s, dy * s)
        c.ellipse(tx, ty, 5.5 * s, 7.5 * s, color)


def draw_scene(c):
    # --- room: teal wall, panel moulding, warm wooden table -------------
    c.vgradient(0, 0, W, 648, WALL_TOP, WALL_BOT)
    for x in (96, 928):  # quiet wall panels either side of the action
        c.rect(x, 210, x + 10, 600, WALL_PANEL)
    c.rect(0, 600, W, 648, WALL_PANEL)
    c.vgradient(0, 648, W, H, WOOD_TOP, WOOD_BOT)
    for i, y in enumerate((724, 812, 906)):  # plank seams
        c.thick_line(0, y, W, y - 14, 5, WOOD_LINE)
    for x, y, ln in ((90, 700, 210), (640, 688, 260), (150, 862, 300),
                     (700, 968, 240), (60, 972, 180)):  # grain streaks
        c.thick_line(x, y, x + ln, y - 6, 4, (150, 94, 50))
    # soft pool of light behind the cat
    c.ellipse(380, 560, 430, 400, (45, 112, 103))
    c.ellipse(380, 560, 335, 310, (52, 122, 112))

    # --- shadows, then the coffee spill ---------------------------------
    c.ellipse(400, 952, 300, 52, SHADOW)
    c.ellipse(815, 862, 190, 40, SHADOW)
    # glossy puddle spreading from the mug toward the viewer and the cat
    for cx, cy, rx, ry in ((800, 898, 262, 78), (640, 878, 150, 52),
                           (930, 852, 120, 44), (760, 946, 200, 52),
                           (540, 902, 92, 34)):
        c.ellipse(cx, cy, rx, ry, COFFEE)
    for cx, cy, rx, ry in ((800, 884, 200, 48), (660, 868, 96, 28)):
        c.ellipse(cx, cy, rx, ry, COFFEE_LIGHT)
    for cx, cy, rx, ry in ((724, 876, 92, 14), (884, 918, 70, 11),
                           (600, 892, 44, 8)):
        c.ellipse(cx, cy, rx, ry, COFFEE_GLOSS)
    # incriminating paw prints trailing away from the puddle
    paw_print(c, 74, 716, 0.95, -0.4)
    paw_print(c, 62, 792, 0.85, -0.8)

    # --- tail: curled defensively around the front, tip in the coffee ---
    c.bezier((190, 830), (96, 920), (210, 992), (392, 978), 62, INK)
    c.bezier((190, 830), (96, 920), (210, 992), (392, 978), 48, CAT)
    c.bezier((392, 978), (470, 970), (520, 940), (548, 908), 48, INK)
    c.bezier((392, 978), (470, 970), (520, 940), (548, 908), 34, CAT_LIGHT)
    for t in (0.18, 0.42, 0.66):  # tail stripes
        x = 150 + 240 * t
        y = 930 + 44 * math.sin(t * 2.4)
        c.thick_line(x, y - 24, x + 16, y + 22, 13, CAT_STRIPE)
    c.circle(552, 904, 20, COFFEE)  # coffee-dipped tail tip

    # --- body ------------------------------------------------------------
    c.outlined_ellipse(150, 842, 104, 128, CAT_DARK)   # haunches
    c.outlined_ellipse(572, 842, 104, 128, CAT_DARK)
    c.outlined_ellipse(362, 748, 238, 252, CAT)
    c.ellipse(362, 806, 138, 168, CREAM)                # belly
    c.ellipse(300, 700, 120, 170, CAT_LIGHT)            # lit flank
    c.ellipse(362, 806, 138, 168, CREAM)
    for x, y, dx in ((168, 690, -34), (180, 772, -40), (556, 690, 34),
                     (544, 772, 40)):                   # side stripes
        c.thick_line(x, y, x + dx, y + 34, 16, CAT_STRIPE)
    # one front leg planted innocently; the other is the guilty one below
    for lx in (232,):
        c.thick_line(lx, 796, lx - 6, 922, 72, INK)
        c.thick_line(lx, 796, lx - 6, 922, 56, CAT)
        c.outlined_ellipse(lx - 6, 940, 52, 30, CREAM, ow=6)
        for dx in (-26, 0, 26):
            c.thick_line(lx - 6 + dx, 922, lx - 6 + dx, 944, 5, CAT_STRIPE)
    # the guilty leg, stretched out toward the mug
    c.bezier((520, 700), (600, 668), (656, 676), (700, 706), 72, INK)
    c.bezier((520, 700), (600, 668), (656, 676), (700, 706), 56, CAT)
    for x, y in ((576, 682), (624, 678)):
        c.thick_line(x, y - 22, x + 8, y + 22, 13, CAT_STRIPE)

    # tail wrapped defensively across the front, tip dipped in coffee
    c.bezier((168, 884), (220, 982), (430, 1000), (560, 930), 58, INK)
    c.bezier((168, 884), (220, 982), (430, 1000), (560, 930), 44, CAT)
    for x, y in ((252, 946), (340, 968), (428, 962), (502, 934)):
        c.thick_line(x, y - 20, x + 14, y + 18, 13, CAT_STRIPE)
    c.circle(566, 924, 21, COFFEE)
    c.circle(558, 916, 7, COFFEE_GLOSS)
    # innocent front paw resting on top of the tail
    c.outlined_ellipse(226, 928, 54, 32, CREAM, ow=6)
    for dx in (-27, 0, 27):
        c.thick_line(226 + dx, 908, 226 + dx, 934, 5, CAT_STRIPE)

    # --- ears: flattened sideways (airplane ears = caught) --------------
    for pts, inner in (
            (((242, 318), (48, 336), (92, 466), (200, 458)),
             ((216, 348), (104, 362), (128, 428))),
            (((482, 318), (676, 336), (632, 466), (524, 458)),
             ((508, 348), (620, 362), (596, 428)))):
        c.polygon(pts, INK)
        cx = sum(p[0] for p in pts) / 4
        cy = sum(p[1] for p in pts) / 4
        c.polygon([(cx + (x - cx) * 0.92, cy + (y - cy) * 0.92)
                   for x, y in pts], CAT)
        c.polygon(inner, PINK)

    # --- head -------------------------------------------------------------
    c.outlined_ellipse(362, 452, 222, 196, CAT, ow=8)
    c.ellipse(292, 400, 130, 120, CAT_LIGHT)
    c.ellipse(362, 452, 222, 196, CAT)
    c.ellipse(362, 548, 128, 86, CREAM)                 # muzzle
    for dx in (-52, 0, 52):                             # forehead stripes
        c.thick_line(362 + dx, 278, 362 + dx * 1.15, 336, 17, CAT_STRIPE)
    for sx, sy, ex, ey in ((168, 500, 214, 522), (176, 556, 220, 566),
                           (556, 500, 510, 522), (548, 556, 504, 566)):
        c.thick_line(sx, sy, ex, ey, 14, CAT_STRIPE)    # cheek stripes

    # raised, slanted guilty brows
    c.thick_line(196, 372, 300, 340, 17, INK)
    c.thick_line(528, 372, 424, 340, 17, INK)

    # big half-lidded eyes, pupils darting away from the mug (to the left)
    for ex in (272, 452):
        c.outlined_ellipse(ex, 448, 62, 70, WHITE, ow=7)
        c.circle(ex - 33, 458, 26, INK)                 # pupil, looking away
        c.circle(ex - 42, 448, 9, WHITE)
        # heavy upper lid pressing down
        c.polygon([(ex - 66, 448), (ex - 58, 384), (ex, 368),
                   (ex + 58, 384), (ex + 66, 448), (ex + 30, 420),
                   (ex - 30, 420)], CAT)
        c.arc(ex, 448, 64, 72, math.pi * 1.08, math.pi * 1.92, 9, INK)

    # nose and a tight, wobbly "who, me?" mouth
    c.polygon([(362 - 26, 522), (362 + 26, 522), (362, 552)], PINK_DARK)
    c.polygon([(362 - 19, 525), (362 + 19, 525), (362, 546)], PINK)
    c.thick_line(362, 552, 362, 568, 7, INK)
    pts = [(300 + i * 8, 584 + (10 if i % 2 else -6)) for i in range(16)]
    c.polyline(pts, 8, INK)
    c.polygon([(398, 592), (414, 592), (406, 616)], WHITE)  # one fang
    c.polyline([(398, 592), (406, 616), (414, 592)], 4, INK)

    # drooping whiskers
    for sx, sy, ex, ey in ((258, 540, 108, 512), (254, 568, 116, 576),
                           (262, 594, 140, 640), (466, 540, 616, 512),
                           (470, 568, 608, 576), (462, 594, 584, 640)):
        c.bezier((sx, sy), ((sx + ex) / 2, sy - 6), ((sx + ex) / 2, ey),
                 (ex, ey), 6, (120, 84, 52))

    # coffee splatter on the cheek and the guilty arm: more evidence
    for x, y, r in ((528, 572, 9), (552, 596, 6), (506, 600, 5),
                    (596, 700, 8), (640, 716, 6)):
        c.circle(x, y, r, COFFEE)

    # a single nervous sweat drop
    c.polygon([(618, 356), (592, 420), (644, 420)], INK)
    c.polygon([(618, 364), (598, 416), (638, 416)], SWEAT)
    c.circle(618, 420, 23, INK)
    c.circle(618, 420, 17, SWEAT)
    c.circle(610, 412, 6, WHITE)

    # --- the knocked-over red mug -----------------------------------------
    # handle sticking up, drawn first so the body overlaps its roots
    c.arc(796, 700, 74, 92, math.pi * 0.95, math.pi * 2.05, 40, INK)
    c.arc(796, 700, 74, 92, math.pi * 0.95, math.pi * 2.05, 26, MUG)
    # cylindrical body lying on its side, opening to the right
    body = [(706, 690), (866, 678), (892, 724), (892, 806),
            (862, 848), (712, 842), (688, 800), (688, 730)]
    c.polygon([(x + (8 if x > 790 else -8), y + (8 if y > 765 else -8))
               for x, y in body], INK)
    c.polygon(body, MUG)
    c.polygon([(706, 690), (866, 678), (884, 716), (700, 728)], MUG_LIGHT)
    c.polygon([(700, 800), (890, 796), (862, 848), (712, 842)], MUG_DARK)
    c.ellipse(706, 766, 30, 76, MUG_DARK)               # base end
    c.ellipse(706, 766, 18, 58, MUG)
    # white paw-print logo on the mug, now sideways
    paw_print(c, 792, 764, 1.5, math.pi / 2, WHITE)
    # open rim with the last of the coffee inside
    c.outlined_ellipse(892, 762, 42, 86, MUG_LIGHT, ow=8)
    c.ellipse(892, 762, 30, 72, COFFEE)
    c.ellipse(884, 724, 16, 34, COFFEE_LIGHT)
    # coffee still pouring out of the rim into the puddle
    c.bezier((906, 816), (950, 852), (944, 886), (918, 916), 38, COFFEE)
    c.bezier((906, 816), (950, 852), (944, 886), (918, 916), 18,
             COFFEE_LIGHT)
    for x, y, r in ((958, 806, 13), (986, 856, 10),
                    (976, 756, 8)):                     # airborne droplets
        c.circle(x, y, r, COFFEE)
        c.circle(x - r // 3, y - r // 3, max(2, r // 3), COFFEE_GLOSS)
    # impact ticks around the mug
    for sx, sy, ex, ey in ((676, 640, 648, 606), (760, 612, 752, 570),
                           (946, 648, 978, 618)):
        c.thick_line(sx, sy, ex, ey, 11, (255, 214, 120))

    # the incriminating paw, still resting on the mug, toes in coffee
    c.outlined_ellipse(700, 712, 56, 42, CREAM, ow=7)
    for dx, dy in ((-34, 18), (-8, 28), (20, 26), (42, 12)):
        c.ellipse(700 + dx, 712 + dy, 15, 12, COFFEE)
    c.ellipse(682, 694, 26, 14, WHITE)

    # --- speech bubble: the whole defence ----------------------------------
    c.polygon([(300, 168), (392, 168), (338, 268)], INK)
    c.polygon([(312, 164), (380, 164), (340, 248)], BUBBLE)
    c.rounded_rect(48, 40, 700, 176, 46, INK)
    c.rounded_rect(58, 50, 690, 166, 40, BUBBLE)
    draw_text(c, "I SAW NOTHING!", 374, 108, 7, INK)


def encode_png(rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            chunk(b"IEND", b""))


def main():
    canvas = Canvas()
    draw_scene(canvas)
    png = encode_png(canvas.downsample())
    out = os.environ.get("ENTRY_OUTPUT", "/output/entry.png")
    directory = os.path.dirname(os.path.abspath(out))
    os.makedirs(directory, exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(png)


if __name__ == "__main__":
    main()
