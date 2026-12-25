#!/usr/bin/env python3
"""Draws the animated SVGs used in README.md.

    pip install fonttools uharfbuzz
    python scripts/draw.py            # writes assets/*.svg

GitHub shows README images without scripts or external files, so all text is
converted to outlines and all motion is SMIL. Each drawing also carries a still
version, shown when the visitor has "reduce motion" switched on.

Fonts (SIL Open Font License): Science Gothic, Anek Devanagari. They are
downloaded once into scripts/.fonts, or read from $FONT_DIR.
"""
import math
import os
import random
import re
import urllib.request
from collections import Counter
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.basePen import BasePen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "assets"
FONT_DIR = Path(os.environ.get("FONT_DIR", HERE / ".fonts"))
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
FONT_FILES = {
    "ScienceGothic": "sciencegothic/ScienceGothic%5BCTRS,slnt,wdth,wght%5D.ttf",
    "AnekDevanagari": "anekdevanagari/AnekDevanagari%5Bwdth,wght%5D.ttf",
}

INK = "#14130f"
WHITE = "#ffffff"
MARIGOLD = "#ffb01f"
PITCH = "#0b6343"
COBALT = "#2743d2"
NEWSPRINT = "#e6e6e3"
CRIMSON = "#c8193c"
SKY = "#bfe0ee"
G = 3  # clear margin left and right, so neighbouring cards do not touch


# --------------------------------------------------------------- numbers, type

def num(v, places=1):
    s = f"{v:.{places}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s.replace("0.", ".", 1) if s.startswith(("0.", "-0.")) else s


class PathPen(BasePen):
    """Writes compact path data. Command order never depends on coordinates,
    so two widths of the same letter can be morphed into each other."""

    def __init__(self, glyphs, dx, dy, scale, places=2, relative=True):
        super().__init__(glyphs)
        self.dx, self.dy, self.k = dx, dy, scale
        self.places, self.relative = places, relative
        self.at, self.out = (0.0, 0.0), []

    def _pts(self, *pts):
        vals = []
        base = self.at
        for x, y in pts:
            x = round(self.dx + x * self.k, self.places)
            y = round(self.dy - y * self.k, self.places)
            vals += [x - base[0], y - base[1]] if self.relative else [x, y]
            last = (x, y)
        self.at = last
        s = ""
        for v in vals:
            n = num(v, self.places)
            s += n if not s or n.startswith("-") else " " + n
        return s

    def _cmd(self, c):
        return c.lower() if self.relative else c

    def _moveTo(self, p):
        self.out.append(self._cmd("M") + self._pts(p))
        self.start = self.at

    def _lineTo(self, p):
        self.out.append(self._cmd("L") + self._pts(p))

    def _qCurveToOne(self, a, b):
        self.out.append(self._cmd("Q") + self._pts(a, b))

    def _curveToOne(self, a, b, c):
        self.out.append(self._cmd("C") + self._pts(a, b, c))

    def _closePath(self):
        self.out.append(self._cmd("Z"))
        self.at = self.start

    def d(self):
        return "".join(self.out)


class Face:
    def __init__(self, name):
        path = FONT_DIR / f"{name}.ttf"
        if not path.exists():
            FONT_DIR.mkdir(parents=True, exist_ok=True)
            print("downloading", name)
            part = path.with_suffix(".part")
            urllib.request.urlretrieve(FONT_URL + FONT_FILES[name], part)
            part.rename(path)
        self.tt = TTFont(path)
        self.hbface = hb.Face(path.read_bytes())
        self.upem = self.tt["head"].unitsPerEm
        self.order = self.tt.getGlyphOrder()
        self._sets = {}

    def glyphs(self, **axes):
        key = tuple(sorted(axes.items()))
        if key not in self._sets:
            self._sets[key] = self.tt.getGlyphSet(location=axes)
        return self._sets[key]

    def shape(self, text, **axes):
        font = hb.Font(self.hbface)
        font.set_variations(axes)
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(font, buf, {"kern": True, "liga": True})
        return [(self.order[i.codepoint], p)
                for i, p in zip(buf.glyph_infos, buf.glyph_positions)]

    def width(self, text, size, **axes):
        return sum(p.x_advance for _, p in self.shape(text, **axes)) * size / self.upem

    def path(self, text, x, y, size, anchor="start", **axes):
        k = size / self.upem
        run = self.shape(text, **axes)
        w = sum(p.x_advance for _, p in run) * k
        x -= {"start": 0, "middle": w / 2, "end": w}[anchor]
        gs, out = self.glyphs(**axes), []
        for name, p in run:
            pen = PathPen(gs, x + p.x_offset * k, y - p.y_offset * k, k, relative=False)
            pen.relative = True
            gs[name].draw(pen)
            if pen.out:
                # each glyph starts from the origin, so make its first move absolute
                out.append("M" + pen.d()[1:])
            x += p.x_advance * k
        return "".join(out)


SG = Face("ScienceGothic")
AD = Face("AnekDevanagari")


def text(s, x, y, size, fill=INK, wght=500, wdth=100, anchor="start", face=None, extra="", fit=None):
    """`fit` is the room available: the letters get narrower until they fit it."""
    face = face or SG
    while fit and face.width(s, size, wght=wght, wdth=wdth) > fit:
        wdth -= 1
        if wdth < 68:
            raise ValueError(f"too long for {fit}px: {s!r}")
    d = face.path(s, x, y, size, anchor, wght=wght, wdth=wdth)
    return f'<path fill="{fill}" d="{d}"{extra}/>'


# --------------------------------------------------------------------- motion

EASE = {"lin": (0, 0, 1, 1), "io": (.65, 0, .35, 1), "out": (.16, 1, .3, 1), "in": (.5, 0, .75, 0)}


class Track:
    """Keyframes for one attribute: [(seconds, value, easing into it), ...]"""

    def __init__(self, dur, keys):
        self.dur = dur
        keys = [(k + ("io",))[:3] for k in keys]
        if keys[0][0] > 0:
            keys.insert(0, (0, keys[0][1], "lin"))
        if keys[-1][0] < dur:
            keys.append((dur, keys[-1][1], "lin"))
        times = [k[0] for k in keys]
        if times != sorted(times) or times[-1] > dur + 1e-6:
            raise ValueError(f"keyframes out of order or past the end: {times}")
        self.keys = keys

    @staticmethod
    def fmt(v):
        if isinstance(v, str):
            return v
        if isinstance(v, (tuple, list)):
            return " ".join(num(c) for c in v)
        return num(v, 2)

    def at(self, t):
        """Value at a moment where the track is resting."""
        val = self.keys[0][1]
        for kt, v, _ in self.keys:
            if kt <= t:
                val = v
        return self.fmt(val)

    def markup(self, attr, transform=None, lead=0):
        ts = ";".join(num(t / self.dur, 4) for t, _, _ in self.keys)
        vs = ";".join(self.fmt(v) for _, v, _ in self.keys)
        eases = [e for _, _, e in self.keys[1:]]
        if all(e == "lin" for e in eases):
            mode = ""
        else:
            mode = ' calcMode="spline" keySplines="%s"' % ";".join(
                " ".join(num(c, 2) for c in EASE[e]) for e in eases)
        tag = "animateTransform" if transform else "animate"
        kind = f' type="{transform}"' if transform else ""
        begin = f' begin="-{num(lead)}s"' if lead else ""
        return (f'<{tag} attributeName="{attr}"{kind}{begin} dur="{num(self.dur)}s" '
                f'repeatCount="indefinite" keyTimes="{ts}" values="{vs}"{mode}/>')


class Scene:
    """Builds elements either moving, or frozen `at` some second. A moving
    scene starts at that second too, so no card opens on an empty frame."""

    def __init__(self, at=0, moving=True):
        self.when, self.moving = at, moving

    def el(self, tag, attrs=None, tracks=None, body=""):
        parts, kids = [], body
        for k, v in (attrs or {}).items():
            parts.append(f'{k}="{v if isinstance(v, str) else num(v, 2)}"')
        for k, tr in (tracks or {}).items():
            move = k in ("translate", "scale")
            attr = "transform" if move else k
            v = tr.at(self.when)
            if self.moving:
                kids += tr.markup(attr, k if move else None, self.when)
            parts.append(f'{attr}="{k}({v})"' if move else f'{attr}="{v}"')
        head = " ".join([tag] + parts)
        return f"<{head}>{kids}</{tag}>" if kids else f"<{head}/>"


def share(svg):
    """Keep one copy of any outline that is drawn more than once."""
    counts = Counter(re.findall(r'<path [^<>]{150,}/>', svg))
    defs = ""
    for n, el in enumerate(e for e, c in counts.items() if c > 1):
        defs += el.replace("<path ", f'<path id="p{n}" ', 1)
        svg = svg.replace(el, f'<use href="#p{n}"/>')
    return svg.replace('<clipPath id="c">', f'<defs>{defs}</defs><clipPath id="c">', 1) if defs else svg


def write(name, w, h, bg, label, draw, at, fixed="", over=""):
    """draw(scene) returns the moving layer; `fixed` never moves and
    sits behind it, `over` never moves and sits in front. `at` is the
    second the loop opens on, and the frame shown when motion is reduced."""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-{G} 0 {w + 2 * G} {h}" width="{w + 2 * G}" height="{h}" '
        f'role="img" aria-label="{label}">'
        "<style>.s{display:none}@media(prefers-reduced-motion:reduce){.m{display:none}.s{display:inline}}</style>"
        f'<clipPath id="c"><rect width="{w}" height="{h}" rx="8"/></clipPath>'
        f'<g clip-path="url(#c)"><rect width="{w}" height="{h}" fill="{bg}"/>{fixed}'
        f'<g class="m">{draw(Scene(at))}</g><g class="s">{draw(Scene(at, moving=False))}</g>{over}</g></svg>\n'
    )
    svg = share(svg)
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}.svg").write_text(svg, encoding="utf-8")
    print(f"{name}.svg  {len(svg) / 1024:.0f} KB")


# ----------------------------------------------------------------------- hero

def hero():
    W, H, M = 846, 330, 24
    span = W - 2 * M
    glyphs = SG.tt.getBestCmap()

    AIR = 2.5

    def advance(ch, wdth):
        return SG.glyphs(wdth=wdth, wght=900)[glyphs[ord(ch)]].width / SG.upem

    def sides(ch, wdth):
        """Blank space left and right of a letter, so ink can meet the margin."""
        gs = SG.glyphs(wdth=wdth, wght=900)
        g = gs[glyphs[ord(ch)]]
        pen = BoundsPen(gs)
        g.draw(pen)
        return pen.bounds[0] / SG.upem, (g.width - pen.bounds[2]) / SG.upem

    def widths(word, focus, size):
        """Give the focused letter the room and squeeze the rest until the
        line is exactly `span` wide."""
        def spread(s):
            return [round(min(200, 50 + s * math.exp(-((i - focus) / .8) ** 2)), 2)
                    for i in range(len(word))]
        lo, hi = 0, 5000
        for _ in range(50):
            mid = (lo + hi) / 2
            ws = spread(mid)
            total = sum(advance(c, w) for c, w in zip(word, ws)) * size + AIR * (len(word) - 1)
            total -= (sides(word[0], ws[0])[0] + sides(word[-1], ws[-1])[1]) * size
            lo, hi = (mid, hi) if total < span else (lo, mid)
        return spread(lo)

    def row(sc, word, y, size, order, dur, offset):
        step = dur / len(order)
        frames = []
        for focus in order:
            ws, ds = widths(word, focus, size), []
            x = M - sides(word[0], ws[0])[0] * size
            for ch, wd in zip(word, ws):
                gs = SG.glyphs(wdth=wd, wght=900)
                pen = PathPen(gs, x, y, size / SG.upem, places=1, relative=False)
                gs[glyphs[ord(ch)]].draw(pen)
                ds.append(pen.d())
                x += advance(ch, wd) * size + AIR
            frames.append(ds)
        out = ""
        for i in range(len(word)):
            keys = [(0, frames[0][i], "lin")]
            for n in range(len(order)):
                nxt = frames[(n + 1) % len(order)][i]
                start = n * step + offset
                keys.append((start, frames[n][i], "lin"))
                keys.append((start + step * .62, nxt, "io"))
            out += sc.el("path", {"fill": INK}, {"d": Track(dur, keys)})
        return out

    fixed = (
        text("राजेश थापा", M, 43, 25, wght=700, wdth=100, face=AD)
        + text("Full-stack developer, Nepal", W - M, 42, 17, wght=600, wdth=105, anchor="end")
    )

    def draw(sc):
        return (row(sc, "RAJESH", 180, 163, [0, 2, 5, 3, 1, 4], 13.2, .5)
                + row(sc, "THAPA", 306, 163, [4, 1, 3, 0, 2], 13.2, .95))

    write("hero", W, H, MARIGOLD, "Rajesh Thapa, full-stack developer, Nepal", draw, 0, fixed)


# ---------------------------------------------------------------------- pitch

def pitch():
    W, H, T = 846, 482, 16.0
    L, R, TOP, BOT, CY = 26, 794, 26, 456, 241
    # number: (name, home x, home y)
    team = {
        1: ("Git", 66, CY),
        3: ("Python", 226, 90), 4: ("MongoDB", 196, 190), 5: ("Express", 196, 296), 2: ("Node.js", 226, 384),
        8: ("TypeScript", 408, 122), 6: ("JavaScript", 372, CY), 10: ("Next.js", 408, 362),
        11: ("Redux", 586, 98), 9: ("React", 632, CY), 7: ("Tailwind", 586, 372),
    }
    # who has it, how long they keep it, how long the pass away from them takes
    moves = [(1, .7, .6), (4, .35, .5), (5, .5, .55), (2, .6, .7), (6, .3, .5),
             (8, .45, .65), (11, .8, .75), (9, .28, .42)]
    goal = (R + 17, CY - 16)

    marks = []
    t = .8
    for who, hold, flight in moves:
        marks.append((who, t, t + hold, t + hold + flight))
        t += hold + flight
    scored = t

    def ease(u):
        return 1 - (1 - u) ** 2.2

    # Play the move out on a clock. The side shuffles towards the ball together,
    # each player with a little drift of their own.
    dt = 1 / 60
    pos = {n: [x, y] for n, (_, x, y) in team.items()}
    ball, passes = [66 + 20, CY + 13], {}
    log_p, log_b = {n: [] for n in team}, []
    steps = round(T / dt)
    for lap in range(3):
        for i in range(steps):
            now = i * dt
            for n, (_, hx, hy) in team.items():
                pull = .05 if n == 1 else .15
                a = 2 * math.pi * now / T
                tx = hx + pull * (ball[0] - 400) + (0 if n == 1 else 9 * math.sin(2 * a + n * 1.7))
                ty = hy + pull * (ball[1] - CY) + 8 * math.sin(3 * a + n * 2.3)
                pos[n][0] += (tx - pos[n][0]) * dt / .55
                pos[n][1] += (ty - pos[n][1]) * dt / .55
            feet = lambda n: (pos[n][0] + 20, pos[n][1] + 13)
            if now < marks[0][1] or now > scored + 1.7:
                ball = list(feet(1))
            elif now >= scored:
                ball = list(goal)
            else:
                for m, (who, got, left, there) in enumerate(marks):
                    if got <= now < left:
                        ball = list(feet(who))
                        passes[m] = [tuple(ball), None]
                    elif left <= now < there:
                        a = passes[m][0]
                        b = goal if m == len(marks) - 1 else feet(marks[m + 1][0])
                        u = ease((now - left) / (there - left))
                        ball = [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]
                        passes[m][1] = tuple(b)
            if lap == 2:
                for n in team:
                    log_p[n].append(tuple(pos[n]))
                log_b.append(tuple(ball))

    def sampled(log, every):
        keys = [(i * dt, log[i], "lin") for i in range(0, steps, every)]
        return Track(T, keys + [(T, log[0], "lin")])

    line = f'fill="none" stroke="{WHITE}" stroke-opacity=".4" stroke-width="2"'
    fixed = "".join(
        f'<path fill="#fff" fill-opacity=".045" d="M{L + i * 96} {TOP}h96V{BOT}h-96z"/>' for i in range(0, 8, 2))
    mid = (L + R) / 2
    fixed += (
        f'<g {line}><path d="M{L} {TOP}H{R}V{BOT}H{L}zM{mid} {TOP}V{BOT}'
        f'M{L} {CY - 104}h112v208h-112M{R} {CY - 104}h-112v208h112'
        f'M{L} {CY - 50}h40v100h-40M{R} {CY - 50}h-40v100h40'
        f'M{L + 112} {CY - 38}a52 52 0 0 1 0 76M{R - 112} {CY - 38}a52 52 0 0 0 0 76"/>'
        f'<circle cx="{mid}" cy="{CY}" r="62"/></g>'
        f'<circle cx="{mid}" cy="{CY}" r="3.5" fill="#fff" fill-opacity=".55"/>'
    )

    def draw(sc):
        out = ""
        # net, which bulges when the ball goes in
        def net(push):
            top, bot, back = CY - 38, CY + 38, R + 28
            d = f"M{R} {top}L{back} {top + 4}Q{back + push} {CY - 16} {back} {bot - 4}L{R} {bot}"
            for k in (1, 2, 3, 4):
                y = top + 76 * k / 5
                d += f"M{R} {num(y)}Q{num(R + 16 + push * .6)} {num(y)} {num(back + push * .42)} {num(y)}"
            for k in (1, 2):
                x = R + 28 * k / 3
                d += f"M{num(x)} {num(top + 1)}Q{num(x + push * .7)} {CY - 16} {num(x)} {num(bot - 1)}"
            return d
        out += sc.el("path", {"fill": "none", "stroke": "#fff", "stroke-width": "1.3", "stroke-opacity": ".8"},
                     {"d": Track(T, [(scored - .03, net(0)), (scored + .1, net(20), "out"),
                                     (scored + .45, net(4)), (scored + .75, net(9)), (scored + 1.2, net(0))])})
        out += sc.el("path", {"d": SG.path("prod", R + 14, CY - 50, 15, "middle", wght=800, wdth=80)},
                     {"fill": Track(T, [(scored, "#ffffff", "lin"), (scored + .1, MARIGOLD, "lin"),
                                        (scored + 1.6, MARIGOLD, "lin"), (scored + 2, "#ffffff", "lin")])})
        # passing lanes
        for m, (who, got, left, there) in enumerate(marks):
            (x1, y1), (x2, y2) = passes[m]
            size = math.hypot(x2 - x1, y2 - y1)
            out += sc.el("path", {"d": f"M{num(x1)} {num(y1)}L{num(x2)} {num(y2)}", "stroke": MARIGOLD,
                                  "stroke-width": "3", "stroke-linecap": "round", "stroke-dasharray": size + 6},
                         {"stroke-dashoffset": Track(T, [(left, size + 6, "lin"), (there, 0, "out")]),
                          "stroke-opacity": Track(T, [(0, 0, "lin"), (left, 0, "lin"), (left + .02, .9, "lin"),
                                                      (there + .3, .75, "lin"), (there + 2.2, 0, "lin")])})
        for n, (name, _, _) in team.items():
            spells = [(got, left) for who, got, left, _ in marks if who == n]
            fill, ring_r, ring_o = [(0, "#ffffff", "lin")], [(0, 18, "lin")], [(0, 0, "lin")]
            for got, left in spells:
                fill += [(got, "#ffffff", "lin"), (got + .08, MARIGOLD, "lin"),
                         (left + .15, MARIGOLD, "lin"), (left + .6, "#ffffff", "lin")]
                ring_r += [(got, 18, "lin"), (got + .7, 36, "out"), (got + .72, 18, "lin")]
                ring_o += [(got, 0, "lin"), (got + .02, .9, "lin"), (got + .7, 0, "lin")]
            body = ""
            if spells:
                body += sc.el("circle", {"fill": "none", "stroke": MARIGOLD, "stroke-width": "2.5"},
                              {"r": Track(T, ring_r), "stroke-opacity": Track(T, ring_o)})
                body += sc.el("circle", {"r": 18}, {"fill": Track(T, fill)})
            else:
                body += '<circle r="18" fill="#fff"/>'
            body += text(str(n), 0, 6.3, 18, wght=850, wdth=80, anchor="middle")
            body += text(name, 0, 38, 15.5, WHITE, wght=650, wdth=90, anchor="middle",
                         extra=f' stroke="{PITCH}" stroke-width="5" stroke-linejoin="round" paint-order="stroke"')
            out += sc.el("g", {}, {"translate": sampled(log_p[n], 24)}, body)
        out += sc.el("g", {}, {"translate": sampled(log_b, 4)},
                     sc.el("circle", {"r": 7, "fill": "#fff", "stroke": INK, "stroke-width": "2.5"},
                           {"opacity": Track(T, [(scored + 1.3, 1, "lin"), (scored + 1.6, 0, "lin"),
                                                 (scored + 1.8, 0, "lin"), (scored + 2.2, 1, "lin")])}))
        return out

    label = ("My stack as a football team in a 4-3-3: Git in goal; Python, MongoDB, Express and Node.js in defence; "
             "TypeScript, JavaScript and Next.js in midfield; Redux, React and Tailwind up front")
    write("stack", W, H, PITCH, label, draw, 0, fixed)


# ---------------------------------------------------------------------- cards

CW, CH, PAD = 412, 300, 26


def caption(title, lines, fill):
    out = text(title, PAD, 238, 23, fill, wght=800, wdth=104, fit=CW - 2 * PAD)
    room, wdth = CW - 2 * PAD, 86
    while max(SG.width(ln, 15, wght=450, wdth=wdth) for ln in lines) > room:
        wdth -= 1
    for i, ln in enumerate(lines):
        out += text(ln, PAD, 260 + i * 19, 15, fill, wght=450, wdth=wdth, fit=room)
    return out


def interview():
    T = 9.0
    cv = ["React", "Node.js", "MongoDB", "JavaScript"]
    job = ["Node.js", "Docker", "JavaScript", "React"]
    y0, dy, x1, x2 = 78, 30, 150, 264
    ys = [y0 + i * dy for i in range(5)]
    fixed = (text("Your CV", PAD, 44, 14.5, "#c9d1ff", wght=500) + text("The job", x2 + 16, 44, 14.5, "#c9d1ff", wght=500)
             + "".join(text(s, PAD, y, 19, WHITE, wght=700, wdth=86, fit=x1 - PAD - 10) for s, y in zip(cv, ys))
             + "".join(text(s, x2 + 16, y, 19, WHITE, wght=700, wdth=86, fit=CW - PAD - x2 - 16) for s, y in zip(job, ys) if s != "Docker")
             + caption("Interview Master", ["Reads your CV against a job post, finds the gaps",
                                            "and drafts the questions you should expect."], WHITE))

    def draw(sc):
        out, end = "", T - .9
        pairs = [(cv.index(s), job.index(s)) for s in ("React", "Node.js", "JavaScript")]
        for n, (a, b) in enumerate(pairs):
            ya, yb, t = ys[a] - 6.5, ys[b] - 6.5, .5 + n * .75
            d = f"M{x1} {num(ya)}C{x1 + 55} {num(ya)} {x2 - 55} {num(yb)} {x2} {num(yb)}"
            out += sc.el("path", {"d": d, "fill": "none", "stroke": WHITE, "stroke-width": "2.5",
                                  "pathLength": "1", "stroke-dasharray": "1 1.1"},
                         {"stroke-dashoffset": Track(T, [(t, 1.04), (t + .7, 0), (end, 0), (end + .6, -1.04)])})
            for x, y, when in ((x1, ya, t), (x2, yb, t + .6)):
                out += sc.el("circle", {"cx": x, "cy": y, "fill": WHITE},
                             {"r": Track(T, [(when, 0), (when + .25, 4.5, "out"), (end + .2, 4.5), (end + .6, 0)])})
        # Docker is not on the CV
        gy, t = ys[1] - 6.5, 3.1
        slot = ys[4] - 6.5
        out += sc.el("path", {"d": SG.path("Docker", x2 + 16, ys[1], 19, wght=700, wdth=86)},
                     {"fill": Track(T, [(t, WHITE, "lin"), (t + .3, MARIGOLD, "lin"),
                                        (end, MARIGOLD, "lin"), (end + .5, WHITE, "lin")])})
        out += sc.el("circle", {"cx": x2, "cy": gy, "fill": MARIGOLD},
                     {"r": Track(T, [(t, 0), (t + .25, 4.5, "out"), (end + .2, 4.5), (end + .6, 0)])})
        out += sc.el("path", {"d": f"M{x2} {num(gy)}C{x2 - 55} {num(gy)} {x1 + 75} {num(slot)} {x1} {num(slot)}",
                              "fill": "none", "stroke": MARIGOLD, "stroke-width": "2.5",
                              "pathLength": "1", "stroke-dasharray": "1 1.1"},
                     {"stroke-dashoffset": Track(T, [(t + .1, 1.04), (t + .9, 0), (end, 0), (end + .6, -1.04)])})
        chip = (f'<rect x="{PAD}" y="{ys[4] - 22}" width="{x1 - PAD}" height="29" rx="4" fill="{MARIGOLD}"/>'
                + text("Gap: Docker", PAD + 9, ys[4] - 2, 16, INK, wght=700, wdth=80, fit=x1 - PAD - 16))
        out += sc.el("g", {}, {"opacity": Track(T, [(0, 0), (t + .75, 0), (t + 1, 1), (end, 1), (end + .4, 0)])}, chip)
        return out

    write("interview-master", CW, CH, COBALT,
          "Interview Master. Reads your CV against a job post, finds the gaps and drafts the questions you should expect.",
          draw, 5, fixed)


def news():
    sections = ["अर्थ वाणिज्य", "विचार", "देश", "खेलकुद", "मनोरञ्जन", "प्रवास",
                "साहित्य", "सूचना प्रविधि", "स्वास्थ्य", "विश्व"]
    # headlines and their sections, from the project's own dataset
    stories = [
        ("सगरमाथा आधार शिविरमा वाइफाइ", "Wi-Fi at Everest base camp", 7),
        ("थ्रीस्टार र मनाङ सेमिफाइनलमा", "Three Star and Manang into the semi-final", 3),
        ("विश्व कविता महोत्सवमा तुलसी", "Tulasi at the world poetry festival", 6),
    ]
    each = 4.0
    T = each * len(stories)
    size, x, y, boxes = 17, PAD, 128, []
    for s in sections:
        w = AD.width(s, size, wght=600, wdth=100) + 18
        if x + w > CW - PAD + 4:
            x, y = PAD, y + 32
        boxes.append((x, y, w))
        x += w + 6
    fixed = caption("Nepali news classifier", ["Reads a Nepali headline and files it under one of",
                                               "ten newspaper sections, learned from 8,000 articles."], INK)

    def draw(sc):
        out = ""
        stops = []
        for n, (_, _, right) in enumerate(stories):
            t = n * each
            wrong = [i for i in ((right + 4) % 10, (right + 7) % 10)]
            stops += [(t + 1.0, wrong[0]), (t + 1.35, wrong[1]), (t + 1.7, right)]
        out += "".join(
            f'<rect x="{num(bx)}" y="{num(by - 19.5)}" width="{num(w)}" height="27" rx="4" fill="none" '
            f'stroke="{INK}" stroke-opacity=".25" stroke-width="1.5"/>' for bx, by, w in boxes)
        rect = {}
        for idx, (attr, off) in enumerate((("x", 0), ("y", -19.5), ("width", 0))):
            home = boxes[stories[-1][2]][idx] + off
            keys = [(0, home, "lin")]
            for t, i in stops:
                keys += [(t, keys[-1][1], "lin"), (t + .28, boxes[i][idx] + off, "io")]
            rect[attr] = Track(T, keys)
        rect["fill-opacity"] = Track(T, [k for n in range(len(stories)) for k in (
            (n * each, 0, "lin"), (n * each + .95, 0, "lin"), (n * each + 1.1, 1, "lin"),
            (n * each + 3.6, 1, "lin"), (n * each + 3.85, 0, "lin"))])
        out += sc.el("rect", {"height": 27, "rx": 4, "fill": CRIMSON}, rect)
        for i, (s, (bx, by, _)) in enumerate(zip(sections, boxes)):
            keys = [(0, INK, "lin")]
            for n, (_, _, right) in enumerate(stories):
                if right == i:
                    t = n * each
                    keys += [(t + 1.8, INK, "lin"), (t + 1.95, WHITE, "lin"),
                             (t + 3.6, WHITE, "lin"), (t + 3.85, INK, "lin")]
            d = AD.path(s, bx + 9, by, size, wght=600, wdth=100)
            out += (sc.el("path", {"d": d}, {"fill": Track(T, keys)}) if len(keys) > 1
                    else f'<path fill="{INK}" d="{d}"/>')
        for n, (head, english, _) in enumerate(stories):
            t = n * each
            show = [(t, 0, "lin"), (t + .35, 1, "lin"), (t + 3.6, 1, "lin"), (t + 3.85, 0, "lin")]
            slide = [(t, (0, 16)), (t + .6, (0, 0), "out")]
            if n:
                show.insert(0, (0, 0, "lin"))
                slide.insert(0, (0, (0, 16), "lin"))
            body = (text(head, PAD, 56, 26, INK, wght=750, wdth=92, face=AD)
                    + text(english, PAD, 80, 14.5, "#55534c", wght=450, wdth=96))
            out += sc.el("g", {}, {"opacity": Track(T, show)},
                         sc.el("g", {}, {"translate": Track(T, slide)}, body))
        return out

    write("news-classifier", CW, CH, NEWSPRINT,
          "Nepali news classifier. Reads a Nepali headline and files it under one of ten newspaper sections.",
          draw, 2.6, fixed)


def sentiment():
    # share of each label in the dataset, one dot per percent
    piles = [("Negative", 45), ("Neutral", 8), ("Positive", 47)]
    T, cols, gap, floor = 11.0, 8, 13, 164
    rng = random.Random(7)
    queue = [p for p, (_, n) in enumerate(piles) for _ in range(n)]
    rng.shuffle(queue)
    xs = [PAD, PAD + 126, PAD + 252]
    fixed = "".join(
        text(name, x, 190, 14, WHITE, wght=600, wdth=76, fit=62)
        + text(f"{n}%", x + cols * gap - 2, 190, 14, WHITE, wght=600, wdth=76, anchor="end")
        + f'<path d="M{x} {floor + 7.5}h{cols * gap - 2}" stroke="#fff" stroke-width="2"/>'
        for (name, n), x in zip(piles, xs))
    fixed += caption("Nepali sentiment analysis", ["92,561 comments and a naive Bayes written from",
                                                   "scratch in NumPy. It ties with scikit-learn’s."], WHITE)

    # the dots drop out behind the caption
    cover = f'<path fill="{CRIMSON}" d="M0 {floor + 8}h{CW}V{CH}H0z"/>'

    def draw(sc):
        out, seen = "", [0, 0, 0]
        for i, p in enumerate(queue):
            k = seen[p]
            seen[p] += 1
            x = xs[p] + (k % cols) * gap + 5.5
            y = floor - (k // cols) * gap
            t = .2 + i * .055
            fall = .55
            leave = T - 1.3 + (k // cols) * .05 + p * .08
            out += sc.el("circle", {"cx": x, "r": 5.2, "fill": WHITE},
                         {"cy": Track(T, [(t, -10, "lin"), (t + fall, y, "in"), (leave, y, "lin"),
                                          (leave + .55, CH + 12, "in")])})
        return out

    write("sentiment", CW, CH, CRIMSON,
          "Nepali sentiment analysis. 92,561 comments and a naive Bayes classifier written from scratch in NumPy. "
          "45% negative, 8% neutral, 47% positive.", draw, 8, over=cover + fixed)


def jobs():
    T = 9.0
    cols = [("Applied", PAD), ("Interview", PAD + 124), ("Offer", PAD + 248)]
    cw, ch, top, gap = 112, 36, 62, 44
    slot = lambda c, r: (cols[c][1], top + r * gap)
    fixed = "".join(text(n, x, 44, 15.5, INK, wght=700, wdth=100)
                    + f'<path d="M{x} 52h{cw}" stroke="{INK}" stroke-width="2"/>' for n, x in cols)
    fixed += caption("Job Tracker", ["Keeps every application and its status in one place.",
                                     "Saves in the browser, no account needed."], INK)

    def card(sc, moves, fade=None, fill=None):
        body = sc.el("rect", {"width": cw, "height": ch, "rx": 4}, {"fill": Track(T, fill or [(0, WHITE, "lin")])})
        body += f'<path d="M12 13.5h62M12 23.5h36" stroke="{INK}" stroke-width="4" stroke-linecap="round"/>'
        tracks = {"translate": Track(T, moves)}
        if fade:
            tracks["opacity"] = Track(T, fade)
        return sc.el("g", {}, tracks, body)

    def draw(sc):
        # Everyone moves up one place per lap, so the last frame equals the first.
        out = card(sc, [(1.0, slot(1, 0)), (1.8, slot(2, 0)), (T, slot(2, 0), "lin")],
                   [(7.6, 1, "lin"), (8.2, 0, "lin"), (T, 0, "lin")],
                   [(1.7, WHITE, "lin"), (2.0, MARIGOLD, "lin"), (T, MARIGOLD, "lin")])
        out += card(sc, [(2.8, slot(0, 0)), (3.6, slot(1, 0))])
        out += card(sc, [(3.6, slot(0, 1)), (4.2, slot(0, 0))])
        out += card(sc, [(3.75, slot(0, 2)), (4.35, slot(0, 1))])
        x, y = slot(0, 2)
        out += card(sc, [(5.0, (x, y + 24)), (5.6, (x, y), "out")],
                    [(0, 0, "lin"), (5.0, 0, "lin"), (5.4, 1, "lin")])
        return out

    write("job-tracker", CW, CH, SKY,
          "Job Tracker. Keeps every job application and its status in one place, saved in the browser.",
          draw, 6.4, fixed)


if __name__ == "__main__":
    hero()
    pitch()
    interview()
    news()
    sentiment()
    jobs()
