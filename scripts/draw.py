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
            move = k in ("translate", "scale", "rotate")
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

CW, CH, PAD = 412, 400, 26


def caption(title, lines, fill):
    out = text(title, PAD, CH - 62, 23, fill, wght=800, wdth=104, fit=CW - 2 * PAD)
    room, wdth = CW - 2 * PAD, 86
    while max(SG.width(ln, 15, wght=450, wdth=wdth) for ln in lines) > room:
        wdth -= 1
    for i, ln in enumerate(lines):
        out += text(ln, PAD, CH - 40 + i * 19, 15, fill, wght=450, wdth=wdth, fit=room)
    return out


def interview():
    # lines from a job post, the words that give the question away, and the
    # question they lead to: all from the samples on the app's landing page
    stories = [
        (["We deploy several times a day,", "without a QA team."], "without a QA team.", "Behavioral",
         ["Tell me about a bug", "you shipped, and how", "you found out."]),
        (["You’ll look after the service", "that takes our payments."], "takes our payments.", "Technical",
         ["A payment went through", "twice. Walk me through", "your first hour."]),
        (["You’re comfortable asking “why”", "in a planning meeting."], "asking “why”", "Behavioral",
         ["When did you last talk", "someone out of building", "something?"]),
    ]
    each = 5.6
    T = each * len(stories)
    leave = each - .75  # when a card is thrown, counted from the start of its story
    x, y, w, h, tab = PAD, 148, CW - 2 * PAD, 138, 28
    mid, back = "#a9b6f5", "#6f84e8"
    post = {"wght": 650, "wdth": 88}

    def folder(tw):
        """A card with a tab, the shape the app uses for its questions."""
        return (f"M{x} {y - tab + 8}q0-8 8-8h{num(tw - 16)}q8 0 8 8V{y}H{x + w - 8}q8 0 8 8V{y + h - 8}"
                f"q0 8-8 8H{x + 8}q-8 0-8-8z")

    def blank(fill, turn):
        return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
                f'transform="rotate({turn} {x + w / 2} {y + h / 2})"/>')

    fixed = (text("The job post says", PAD, 38, 14.5, "#c9d1ff", wght=500)
             + blank(back, -3.2) + blank(mid, 2.2)
             + caption("Interview Master", ["Turns a job post into the questions you’ll face,",
                                            "then interviews you and scores your answers."], WHITE))

    def clue(sc, n):
        """The line from the post, with a highlighter run over the clue."""
        lines, words, _, _ = stories[n]
        t, out = n * each, ""
        for i, ln in enumerate(lines):
            ly = 67 + i * 27
            if words not in ln:
                out += text(ln, PAD, ly, 20, WHITE, **post)
                continue
            before, after = ln.split(words)
            x1 = PAD + (SG.width(before, 20, **post) if before else 0)
            x2 = PAD + SG.width(before + words, 20, **post)
            out += text(before, PAD, ly, 20, WHITE, **post) if before.strip() else ""
            out += text(after, x2, ly, 20, WHITE, **post) if after.strip() else ""
            on, off = t + .9, t + 1.35
            out += sc.el("rect", {"x": x1 - 4, "y": ly - 18, "height": 25, "rx": 3, "fill": MARIGOLD},
                         {"width": Track(T, [(on, 0, "lin"), (off, x2 - x1 + 8)])})
            out += sc.el("path", {"d": SG.path(words, x1, ly, 20, **post)},
                         {"fill": Track(T, [(on + .1, WHITE, "lin"), (off - .1, INK, "lin")])})
        gone = t + leave + .1
        keys = [(t + .05, 0, "lin"), (t + .4, 1, "lin"), (gone, 1, "lin"), (gone + .3, 0, "lin")]
        return sc.el("g", {}, {"opacity": Track(T, keys)}, out)

    def card(sc, n, first=False, again=False):
        """`first` and `again` are the two halves of the opening card, which has
        to lie over the second card but under the last one."""
        _, _, kind, question = stories[n]
        t = n * each
        up = T + leave - each if again else t + leave - each  # when it reaches the top
        go = t + leave
        cx, cy = x + w / 2, y + h / 2
        tw = SG.width(kind, 14.5, wght=700, wdth=92) + 28
        shape = folder(tw)
        body = sc.el("path", {"d": shape, "stroke": mid, "stroke-width": "1.5"}, {"fill": Track(T, [(0, WHITE, "lin")] if first else
                                                             [(up, mid, "lin"), (up + .35, WHITE, "lin")])})
        body += text(kind, x + 14, y - 6, 14.5, COBALT, wght=700, wdth=92)
        if not again:
            for i, ln in enumerate(question):
                at = t + 1.3 + i * .12
                body += sc.el("g", {}, {"opacity": Track(T, [(at, 0, "lin"), (at + .3, 1, "lin")]),
                                        "translate": Track(T, [(at, (0, 10)), (at + .5, (0, 0), "out")])},
                              text(ln, x + 20, y + 42 + i * 32, 25, INK, wght=750, wdth=92, fit=w - 40))
        if again:
            turn = [(up, (2.2, cx, cy)), (up + .6, (0, cx, cy), "out")]
            slide = [(0, (0, 0), "lin")]
            show = [(0, 0, "lin"), (up - .01, 0, "lin"), (up, 1, "lin")]
        else:
            turn = [] if first else [(up, (2.2, cx, cy)), (up + .6, (0, cx, cy), "out")]
            turn += [(go, (0, cx, cy)), (go + .6, (-14, cx, cy), "in")]
            slide = [(go, (0, 0)), (go + .6, (-CW - 60, 30), "in")]
            show = [] if first else [(0, 0, "lin"), (up - .01, 0, "lin"), (up, 1, "lin")]
            show += [(go + .6, 1, "lin"), (go + .61, 0, "lin")]
        return sc.el("g", {}, {"opacity": Track(T, show), "translate": Track(T, slide)},
                     sc.el("g", {}, {"rotate": Track(T, turn)}, body))

    def draw(sc):
        out = "".join(clue(sc, n) for n in range(len(stories)))
        return (out + card(sc, 0, again=True)
                + "".join(card(sc, n) for n in range(len(stories) - 1, 0, -1)) + card(sc, 0, first=True))

    write("interview-master", CW, CH, COBALT,
          "Interview Master. Turns a job post into the questions you’ll face, then interviews you and scores "
          "your answers. A job post says: we deploy several times a day, without a QA team. The question it leads to: "
          "tell me about a bug you shipped, and how you found out.",
          draw, 3, fixed)


def devtask():
    # The app's own view of a day: stairs from To do to Done, with Waiting on a
    # pad in front. Over one lap every task is carried to the top, the flag there
    # climbs along, and then the next day begins. Tasks are after the app's samples.
    A, B, OX, OY = 71, 30, PAD, 272  # one step to the right and back, and the left corner of the stairs
    THICK, SIDE = 11, .74  # of a block; its side is a share of a step
    T, HOP = 16, .7
    # status: (name, colour, x and z of its left corner, height)
    places = {"done": ("Done", "#3ccf86", 2, 0, 84), "doing": ("Doing", "#5b8dff", 1, 0, 57),
              "todo": ("To do", "#9aa6cc", 0, 0, 30), "waiting": ("Waiting", MARIGOLD, 1.74, 1.32, 28)}
    # title, where it starts, how deep in that stack, and when it hops where
    tasks = [(["Fix the", "sign-in bug"], "doing", 0, [(.9, "done")]),
             (["Review the new", "pull request"], "todo", 2, [(3.2, "doing"), (5, "done")]),
             (["Client to", "send the logo"], "waiting", 0, [(7.3, "done")]),
             (["Prepare slides", "for Monday"], "todo", 1, [(9.8, "doing"), (11.6, "done")])]
    shown = [(15.4, 2.3), (2.5, 6.4), (6.6, 8.9), (9.1, 13.7)]  # when each title is up
    clear = 13.9  # the finished tasks leave
    landed = [hops[-1][0] + HOP for _, _, _, hops in tasks]

    def at(x, y, z):
        return OX + (x + z) * A, OY + (z - x) * B - y

    def box(x, z, side, y, high, r):
        """Outlines of a box with rounded upright edges: all of it, its left side, its front."""
        def corner(cx, cz, dx, dz):
            # the curve round a corner, cut in two halves where the box turns away
            p, c, q = (cx + r * dx[0], cz + r * dx[1]), (cx, cz), (cx + r * dz[0], cz + r * dz[1])
            mix = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            pc, cq = mix(p, c), mix(c, q)
            return p, pc, mix(pc, cq), cq, q
        X, Z = x + side, z + side
        left = corner(x, z, (1, 0), (0, 1))
        near = corner(x, Z, (0, -1), (1, 0))
        right = corner(X, Z, (-1, 0), (0, -1))
        far = corner(X, z, (0, 1), (-1, 0))
        up = lambda p: "{} {}".format(*map(num, at(p[0], y + high, p[1])))
        low = lambda p: "{} {}".format(*map(num, at(p[0], y, p[1])))
        whole = (f"M{up(left[2])}Q{up(left[1])} {up(left[0])}L{up(far[4])}Q{up(far[3])} {up(far[2])}Q{up(far[1])} {up(far[0])}"
                 f"L{up(right[4])}Q{up(right[3])} {up(right[2])}L{low(right[2])}Q{low(right[1])} {low(right[0])}"
                 f"L{low(near[4])}Q{low(near[3])} {low(near[2])}Q{low(near[1])} {low(near[0])}L{low(left[4])}"
                 f"Q{low(left[3])} {low(left[2])}z")
        side_ = (f"M{up(left[2])}Q{up(left[3])} {up(left[4])}L{up(near[0])}Q{up(near[1])} {up(near[2])}L{low(near[2])}"
                 f"Q{low(near[1])} {low(near[0])}L{low(left[4])}Q{low(left[3])} {low(left[2])}z")
        front = (f"M{up(near[2])}Q{up(near[3])} {up(near[4])}L{up(right[0])}Q{up(right[1])} {up(right[2])}L{low(right[2])}"
                 f"Q{low(right[1])} {low(right[0])}L{low(near[4])}Q{low(near[3])} {low(near[2])}z")
        return whole, side_, front

    def spot(status, level):
        """Where a block lies, counted from the block at the corner of the stairs."""
        _, _, x, z, high = places[status]
        x, y = at(x + (1 - SIDE) / 2, high + level * (THICK + 1), z + (1 - SIDE) / 2)
        return x - OX, y - OY

    whole, left, front = box(0, 0, SIDE, 0, THICK, .07)
    block = (f'<path d="{whole}"/><path fill="{INK}" fill-opacity=".14" d="{left}"/>'
             f'<path fill="{INK}" fill-opacity=".3" d="{front}"/>')

    def step(status):
        _, _, x, z, high = places[status]
        whole, left, front = box(x, z, 1, 0, high, 0)
        return f'<path fill="{WHITE}" d="{whole}"/><path fill="#dceff7" d="{left}"/><path fill="#8cc0d8" d="{front}"/>'

    fixed = "".join(step(s) for s in places)
    fixed += caption("DevTask", ["Puts everything you have to do on one board,",
                                  "and reminds you before it’s due."], INK)

    # what lies where, move by move
    count = {"done": [(0, 0)], "doing": [(0, 1)], "todo": [(0, 3)], "waiting": [(0, 1)]}
    routes = []
    for _, start, level, hops in tasks:
        routes.append([(None, start, level)])
    for t, n, to in sorted((t, n, to) for n, task in enumerate(tasks) for t, to in task[3]):
        frm = routes[n][-1][1]
        routes[n].append((t, to, count[to][-1][1]))
        count[frm].append((t + .1, count[frm][-1][1] - 1))
        count[to].append((t + HOP - .1, count[to][-1][1] + 1))
    for status, log in count.items():
        log.append((clear + (.3 if status == "done" else 1.1), log[0][1]))

    def label(sc, status):
        """The name and number of a stack, lying on the front of its step."""
        name, _, x, z, high = places[status]
        long = math.hypot(A, B)
        px, py = at(x, high, z + 1)
        size, look = 14.5, {"wght": 700, "wdth": 70 if status == "waiting" else 80}
        wide = SG.width(name, size, **look)
        u = (long - wide - 5 - SG.width("0", size, **look)) / 2
        out, log = text(name, u, 20, size, INK, **look), count[status]
        for v in sorted({v for _, v in log}):
            keys = [(0, int(log[0][1] == v), "lin")]
            for (_, was), (t, now) in zip(log, log[1:]):
                if was != now and v in (was, now):
                    keys += [(t, int(v == was), "lin"), (t + .15, int(v == now), "lin")]
            out += sc.el("g", {}, {"opacity": Track(T, keys)},
                         text(str(v), u + wide + 5, 20, size, INK, **look))
        return (f'<g transform="matrix({num(A / long, 3)} {num(-B / long, 3)} 0 1 {num(px)} {num(py)})">{out}</g>')

    def task(sc, n, first=0, last=None):
        """One block, for its hops from `first` up to `last`."""
        route = routes[n]
        here = spot(*route[0][1:])
        colour = lambda s: places[s][1]
        back = clear + 1.1 + (len(tasks) - 1 - n) * .15  # it drops in again for the next day, the lowest first
        leave = clear + (len(tasks) - 1 - n) * .1
        moves, fills = [(0, here, "lin")], [(0, colour(route[0][1]), "lin")]
        for (_, frm, _), (t, to, level) in zip(route, route[1:]):
            there = spot(to, level)
            lift = 26
            moves.append((t, here, "lin"))
            for i in range(1, 13):
                u = i / 12
                e = u * u * (3 - 2 * u)
                moves.append((t + HOP * u, (here[0] + (there[0] - here[0]) * e,
                                            here[1] + (there[1] - here[1]) * e - lift * 4 * u * (1 - u)), "lin"))
            fills += [(t + .15, colour(frm), "lin"), (t + HOP - .1, colour(to), "lin")]
            here = there
        home = spot(*route[0][1:])
        moves += [(leave, here, "lin"), (leave + .35, (here[0], here[1] - 26), "in"),
                  (leave + .36, (home[0], home[1] - 40), "lin"), (back, (home[0], home[1] - 40), "lin"), (back + .5, home, "in")]
        fills += [(leave + .35, colour("done"), "lin"), (leave + .36, colour(route[0][1]), "lin")]
        show = [(0, 1, "lin"), (leave, 1, "lin"), (leave + .35, 0, "lin"), (back, 0, "lin"), (back + .25, 1, "lin")]
        if first:
            start = route[first][0]
            show = [(0, 0, "lin"), (start - .01, 0, "lin"), (start, 1, "lin"), (leave, 1, "lin"), (leave + .35, 0, "lin")]
        elif last is not None:
            end = route[last][0]
            show = [(0, 1, "lin"), (end, 1, "lin"), (end + .01, 0, "lin"), (back, 0, "lin"), (back + .25, 1, "lin")]
        return sc.el("g", {}, {"translate": Track(T, moves), "fill": Track(T, fills), "opacity": Track(T, show)}, block)

    def flag(sc):
        """Hangs at the back of the top step and climbs with every finished task."""
        px, py = at(2.93, places["done"][4], .07)
        pole, wide, high = 74, 42, 24
        def cloth(a, b):
            return (f"M0 0C{num(wide / 3)} {num(a)} {num(wide * 2 / 3)} {num(-a)} {wide} {num(b)}V{num(high + b)}"
                    f"C{num(wide * 2 / 3)} {num(high - a)} {num(wide / 3)} {num(high + a)} 0 {high}z")
        wave = Track(2, [(0, cloth(-7, 2)), (1, cloth(7, -2)), (2, cloth(-7, 2))])
        rest = lambda done: (px, py - pole + 3 + (pole - high - 6) * .62 * (1 - done / len(tasks)))
        climb = [(0, rest(0), "lin")]
        for i, t in enumerate(landed):
            climb += [(t, rest(i), "lin"), (t + .6, rest(i + 1), "out")]
        climb += [(clear + .4, rest(len(tasks)), "lin"), (clear + 1.3, rest(0), "io")]
        return (f'<path fill="none" stroke="{INK}" stroke-width="3" stroke-linecap="round" d="M{num(px)} {num(py)}v{-pole}"/>'
                + sc.el("g", {}, {"translate": Track(T, climb)}, sc.el("path", {"fill": COBALT}, {"d": wave})))

    def confetti(sc):
        dice, out = random.Random(7), ""
        colours = [COBALT, MARIGOLD, "#3ccf86", WHITE]
        for i in range(18):
            angle = math.pi * (.08 + .84 * (i + dice.random()) / 18)
            speed = dice.uniform(105, 175)
            moves, show = [], [(0, 0, "lin")]
            for k, t in enumerate(landed):
                x, y = spot("done", k)
                x, y = OX + x + SIDE * A, OY + y - THICK
                for j in range(9):
                    s = 1.2 * j / 8
                    moves.append((t - .05 + s, (x + math.cos(angle) * speed * .75 * s,
                                                y - math.sin(angle) * speed * s + 130 * s * s), "lin"))
                show += [(t - .06, 0, "lin"), (t - .05, 1, "lin"), (t + .75, 1, "lin"), (t + 1.15, 0, "lin")]
            piece = (f'<rect x="-4" y="-2.5" width="8" height="5" rx="1" fill="{colours[i % 4]}" '
                     f'transform="rotate({dice.randrange(180)})"/>')
            out += sc.el("g", {}, {"translate": Track(T, moves), "opacity": Track(T, show)}, piece)
        return out

    def title(sc, n):
        """The task on the move, under the status it has right now."""
        lines, _, _, _ = tasks[n]
        on, off = shown[n]
        out = "".join(text(ln, PAD, 67 + i * 25, 20, INK, wght=750, wdth=86) for i, ln in enumerate(lines))
        route = routes[n]
        for i, (t, status, _) in enumerate(route):
            until = route[i + 1][0] + .2 if i + 1 < len(route) else None
            keys = [(0, int(i == 0), "lin")]
            if i:
                keys += [(t + .32, 0, "lin"), (t + .45, 1, "lin")]
            if until:
                keys += [(until, 1, "lin"), (until + .12, 0, "lin")]
            # back to the first status while the title is hidden
            keys += [(clear + .6, int(not until), "lin"), (clear + .7, int(i == 0), "lin")]
            name, colour = places[status][:2]
            out += sc.el("g", {}, {"opacity": Track(T, keys)},
                         f'<rect x="{PAD}" y="27" width="12" height="12" rx="3" fill="{colour}"/>'
                         + text(name, PAD + 19, 38, 14.5, INK, wght=600, wdth=92))
        if on > off:
            keys = [(0, 1, "lin"), (off, 1, "lin"), (off + .2, 0, "lin"), (on, 0, "lin"), (on + .3, 1, "lin")]
        else:
            keys = [(0, 0, "lin"), (on, 0, "lin"), (on + .3, 1, "lin"), (off, 1, "lin"), (off + .2, 0, "lin")]
        return sc.el("g", {}, {"opacity": Track(T, keys)}, out)

    def draw(sc):
        resting = '<g fill="{}" transform="translate({} {})">{}</g>'.format(
            places["todo"][1], *map(num, spot("todo", 0)), block)  # this one is for tomorrow
        # The last task lies under the second one at first, and over it in the end, so it is drawn twice.
        return (flag(sc) + "".join(label(sc, s) for s in places) + resting + task(sc, 3, last=1)
                + "".join(task(sc, n) for n in range(3)) + task(sc, 3, first=1)
                + confetti(sc) + "".join(title(sc, n) for n in range(len(tasks))))

    write("devtask", CW, CH, SKY,
          "DevTask. Puts everything you have to do on one board, and reminds you before it’s due. "
          "Tasks are blocks on a flight of stairs. They hop from To do to Doing to Done, and a flag at the top "
          "climbs with each one that is finished.",
          draw, 4.4, fixed)


if __name__ == "__main__":
    hero()
    pitch()
    interview()
    devtask()
