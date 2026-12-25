"""Drawing by hand: curves instead of straight drags and ready-made shapes.

A drawing is a list of strokes in real pixels. They come from curves the AI writes, or from a picture
on one of the screens that is redrawn line by line. The mouse then follows them the way a hand does.
"""
from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter

NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
COUNT = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
DETAIL = {"quick": (260, 0.05), "normal": (420, 0.022), "fine": (640, 0.012)}  # size it is looked at, shortest line worth drawing
SPEED = 1250.0  # pixels a second on a long easy line


# curves the AI writes -----------------------------------------------------
def _bezier(p: list[Any], n: int) -> np.ndarray:
    t = np.linspace(0, 1, n + 1)[1:, None]
    q = [np.asarray(x, float) for x in p]
    while len(q) > 1:
        q = [a + (b - a) * t for a, b in zip(q, q[1:])]
    return q[0]


def _arc(p0: Any, rx: float, ry: float, turn: float, large: bool, sweep: bool, p1: Any) -> np.ndarray:
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or tuple(p0) == tuple(p1):
        return np.array([p1], float)
    f = math.radians(turn)
    c, s = math.cos(f), math.sin(f)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x, y = c * dx + s * dy, -s * dx + c * dy
    k = max(1.0, math.sqrt(x * x / rx / rx + y * y / ry / ry))
    rx, ry = rx * k, ry * k
    top = max(0.0, rx * rx * ry * ry - rx * rx * y * y - ry * ry * x * x)
    k = math.sqrt(top / (rx * rx * y * y + ry * ry * x * x)) * (-1 if large == sweep else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    mx, my = c * cx - s * cy + (p0[0] + p1[0]) / 2, s * cx + c * cy + (p0[1] + p1[1]) / 2
    a0 = math.atan2((y - cy) / ry, (x - cx) / rx)
    a1 = math.atan2((-y - cy) / ry, (-x - cx) / rx)
    d = (a1 - a0) % (2 * math.pi)
    if not sweep:
        d -= 2 * math.pi
    a = a0 + d * np.linspace(0, 1, max(8, int(abs(d) * 12)) + 1)[1:]
    return np.stack([mx + rx * np.cos(a) * c - ry * np.sin(a) * s, my + rx * np.cos(a) * s + ry * np.sin(a) * c], 1)


def curves(path: str) -> list[tuple[np.ndarray, bool]]:
    """SVG path data as rows of points, each with whether it was closed."""
    out: list[tuple[np.ndarray, bool]] = []
    now: list[np.ndarray] = []
    at = start = np.zeros(2)
    last, handle = "", None

    def end(closed: bool = False) -> None:
        nonlocal now
        if now and sum(len(x) for x in now) > 1:
            out.append((np.concatenate(now), closed))
        now = []
    if re.search(r"[^\sMmLlHhVvCcSsQqTtAaZz\d.,eE+-]", path):
        raise ValueError("A path holds only SVG path data, such as M 100 200 C 120 180 160 180 190 210.")
    for m in re.finditer(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)", path):
        kind, rel, need = m[1].upper(), m[1].islower(), COUNT[m[1].upper()]
        if kind == "A":  # its two flags may be written without a space
            v = [float(x) for g in re.findall(r"([-+.\deE]+)[\s,]+([-+.\deE]+)[\s,]+([-+.\deE]+)[\s,]+([01])[\s,]*([01])[\s,]*([-+]?[\d.]+(?:e[-+]?\d+)?)[\s,]*([-+]?[\d.]+(?:e[-+]?\d+)?)", m[2]) for x in g]
        else:
            v = [float(x) for x in NUMBER.findall(m[2])]
        if kind == "Z":
            if now:
                now.append(np.array([start]))
            end(True)
            at, last = start, "Z"
            continue
        if not v or len(v) % need:
            raise ValueError(f"{m[1]} in a path needs {need} numbers at a time.")
        for i in range(0, len(v), need):
            a, base = v[i:i + need], at if rel else np.zeros(2)
            if kind == "M" and not i:
                end()
                at = start = base + a
                now = [np.array([at])]
                last = "M"
                continue
            if not now:
                now = [np.array([at])]
            size = lambda *q: max(6, min(60, int(sum(np.hypot(*(np.asarray(y) - x)) for x, y in zip(q, q[1:])) / 9)))
            if kind in "MLHV":
                p = np.array([base[0] + a[0], at[1]]) if kind == "H" else np.array([at[0], base[1] + a[0]]) if kind == "V" else base + a
                now.append(np.array([p]))
                handle = None
            elif kind in "CS":
                c1 = base + a[:2] if kind == "C" else 2 * at - handle if last in "CS" and handle is not None else at
                handle, p = base + a[-4:-2], base + a[-2:]
                now.append(_bezier([at, c1, handle, p], size(at, c1, handle, p)))
            elif kind in "QT":
                handle = base + a[:2] if kind == "Q" else 2 * at - handle if last in "QT" and handle is not None else at
                p = base + a[-2:]
                now.append(_bezier([at, handle, p], size(at, handle, p)))
            else:
                p = base + a[-2:]
                now.append(_arc(at, a[0], a[1], a[2], bool(a[3]), bool(a[4]), p))
                handle = None
            at, last = p, kind
    end()
    return out


def spaced(p: np.ndarray, step: float) -> np.ndarray:
    """The same line with evenly spaced points."""
    d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    if d[-1] <= 0:
        return p[:1]
    keep = np.concatenate([[True], np.diff(d) > 0])
    d, p = d[keep], p[keep]
    t = np.linspace(0, d[-1], max(2, int(d[-1] / step) + 1))
    return np.stack([np.interp(t, d, p[:, 0]), np.interp(t, d, p[:, 1])], 1)


def shape(p: np.ndarray, closed: bool) -> bool:
    """A plain circle, ellipse or upright box, which is what a drawing should not be put together from."""
    if not closed and np.hypot(*(p[0] - p[-1])) > 0.06 * np.ptp(p, axis=0).max():
        return False
    p = spaced(p, max(np.ptp(p, axis=0).max() / 60, 1e-6))
    w, h = np.ptp(p, axis=0)
    if min(w, h) < 1e-6:
        return False
    u = (p - (p.min(0) + p.max(0)) / 2) / (np.array([w, h]) / 2)
    edge = np.abs(u).max(1)
    c = p - p.mean(0)  # any ellipse, however it is turned, is a circle in its own measure
    try:
        r = np.sqrt(np.einsum("ij,jk,ik->i", c, np.linalg.inv(np.cov(c.T)), c))
    except np.linalg.LinAlgError:
        return False
    return bool(r.std() / r.mean() < 0.035 or edge.min() > 0.93)


# a hand -------------------------------------------------------------------
def _slow(n: int, steps: int, rng: np.random.Generator) -> np.ndarray:
    k = max(2, int(math.ceil(n / steps)) + 2)
    x, knots = np.linspace(0, k - 1.001, n), rng.normal(size=(k + 1, 2))
    i = x.astype(int)
    f = (x - i)[:, None]
    f = f * f * (3 - 2 * f)
    return knots[i] * (1 - f) + knots[i + 1] * f


def hand(p: np.ndarray, size: float, rng: np.random.Generator, loose: float = 1.0) -> np.ndarray:
    """A line as a hand draws it: never quite straight, never the same twice, and it hardly ever meets its own start exactly."""
    p = spaced(p, 2.0)
    long = 2.0 * len(p)
    if len(p) < 4:
        return p
    amount = min(0.0035 * size, 0.02 * long, 2.6) * loose
    p = p + _slow(len(p), 45, rng) * amount + _slow(len(p), 11, rng) * min(0.35, amount * 0.25)
    if np.hypot(*(p[0] - p[-1])) < 4 and long > 60:
        n = int(min(12, len(p) // 8))
        p = np.concatenate([p, p[1:n] + rng.normal(size=2) * amount * 0.8])
    return p


def timing(p: np.ndarray, pace: float = 1.0) -> np.ndarray:
    """When the pen is where. Slower in tight bends and at both ends, like a real wrist."""
    if len(p) < 3:
        return np.linspace(0, 0.03, len(p))
    d = np.hypot(*np.diff(p, axis=0).T)
    k = 4
    a, b = p[np.minimum(np.arange(len(p) - 1) + k, len(p) - 1)] - p[:-1], p[:-1] - p[np.maximum(np.arange(len(p) - 1) - k, 0)]
    bend = np.abs(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1))) / (2 * k)
    v = SPEED * np.clip((0.02 / (bend + 0.02)) ** 0.55, 0.22, 1)
    way = np.cumsum(d)
    v *= np.clip(0.35 + np.minimum(way, way[-1] - way) / 40, 0.35, 1)
    v = np.convolve(np.pad(v, 3, mode="edge"), np.ones(7) / 7, "valid")
    return np.concatenate([[0], np.cumsum(d / (v * pace))])


def scribble(mask: np.ndarray, brush: float, rng: np.random.Generator, angle: float | None = None) -> list[np.ndarray]:
    """Colours an area in with back and forth strokes that stay inside it. mask[y, x] is true where colour belongs."""
    h, w = mask.shape
    f = math.radians(rng.uniform(28, 48) if angle is None else angle)
    along, across = np.array([math.cos(f), -math.sin(f)]), np.array([math.sin(f), math.cos(f)])
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return []
    pts = np.stack([xs, ys], 1).astype(float)
    a, c = pts @ along, pts @ across
    gap, done, live = max(1.0, brush * 0.64), [], []
    t = np.arange(a.min(), a.max() + 1)
    inside = lambda q: (lambda i: (i[:, 0] >= 0) & (i[:, 0] < w) & (i[:, 1] >= 0) & (i[:, 1] < h) & mask[np.clip(i[:, 1], 0, h - 1), np.clip(i[:, 0], 0, w - 1)])(np.rint(q).astype(int))
    for n, off in enumerate(np.arange(c.min() + min(gap / 2, np.ptp(c) / 2), c.max() + 0.01, gap)):
        bow = off + 0.18 * gap * np.sin(t / (11 * gap) + n)
        line = t[:, None] * along + bow[:, None] * across
        on = np.concatenate([[False], inside(line), [False]])
        edges = np.flatnonzero(on[1:] != on[:-1])
        new = []
        for i, j in zip(edges[::2], edges[1::2]):
            if j - i < max(2, brush * 0.35):
                continue
            seg = line[i:j]
            best = next((x for x in live if x["i"] < j and x["j"] > i and not x["used"]), None)
            if best:
                tail = best["p"][-1][-1]
                seg = seg if np.hypot(*(seg[0] - tail)) < np.hypot(*(seg[-1] - tail)) else seg[::-1]
                step = np.linspace(0, 1, 8)[:, None]
                if np.hypot(*(seg[0] - tail)) > 6 * gap or inside(tail + (seg[0] - tail) * step).mean() < 0.7:
                    best = None
            if best:
                best["used"] = True
                best["p"].append(seg)
                new.append({"i": i, "j": j, "used": False, "p": best["p"]})
            else:
                new.append({"i": i, "j": j, "used": False, "p": [seg if n % 2 else seg[::-1]]})
                done.append(new[-1]["p"])
        live = new
    return [np.concatenate(p) for p in done]


# drawing a picture that is on the screen ------------------------------------
def _blur(a: np.ndarray, s: float) -> np.ndarray:
    r = max(1, int(3 * s))
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * s * s))
    k /= k.sum()
    a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 1, a)


def _around(m: np.ndarray) -> list[np.ndarray]:
    """The eight neighbours of every pixel, clockwise from the top."""
    q = np.pad(m, 1)
    return [q[:-2, 1:-1], q[:-2, 2:], q[1:-1, 2:], q[2:, 2:], q[2:, 1:-1], q[2:, :-2], q[1:-1, :-2], q[:-2, :-2]]


def thin(m: np.ndarray, most: int = 60) -> np.ndarray:
    """Down to lines one pixel wide (Zhang and Suen)."""
    m = m.copy()
    for _ in range(most):
        before = m.sum()
        for half in (0, 1):
            n = _around(m)
            total = sum(x.astype(np.uint8) for x in n)
            turns = sum((~n[i] & n[(i + 1) % 8]).astype(np.uint8) for i in range(8))
            a, b = (n[0] & n[2] & n[4], n[2] & n[4] & n[6]) if not half else (n[0] & n[2] & n[6], n[0] & n[4] & n[6])
            m &= ~(m & (total >= 2) & (total <= 6) & (turns == 1) & ~a & ~b)
        if m.sum() == before:
            break
    return m


def grow(m: np.ndarray, r: int) -> np.ndarray:
    for _ in range(r):
        m = np.logical_or.reduce([m, *_around(m)])
    return m


def follow(m: np.ndarray, least: float) -> list[np.ndarray]:
    """Lines one pixel wide as rows of points. At a crossing it goes on as straight as it can, like a pen would."""
    left = {(int(x), int(y)) for y, x in zip(*np.nonzero(m))}
    ways = [(0, -1), (1, 0), (0, 1), (-1, 0), (1, -1), (1, 1), (-1, 1), (-1, -1)]
    near = lambda p: [q for d in ways if (q := (p[0] + d[0], p[1] + d[1])) in left]
    lines = []

    def walk(p: tuple[int, int]) -> list[tuple[int, int]]:
        row = [p]
        left.discard(p)
        while nxt := near(row[-1]):
            if len(row) > 1:
                b = row[max(0, len(row) - 7)]
                d = (row[-1][0] - b[0], row[-1][1] - b[1])
                size = math.hypot(*d) or 1
                nxt.sort(key=lambda q: -((q[0] - row[-1][0]) * d[0] + (q[1] - row[-1][1]) * d[1]) / size / math.hypot(q[0] - row[-1][0], q[1] - row[-1][1]))
                q = nxt[0]
                if len(row) > 6 and ((q[0] - row[-1][0]) * d[0] + (q[1] - row[-1][1]) * d[1]) / size < -0.2:
                    break
            row.append(nxt[0])
            left.discard(nxt[0])
        return row
    ends = [p for p in sorted(left) if len(near(p)) == 1]
    for p in [*ends, *sorted(left)]:
        if p in left:
            row = walk(p)
            back = walk(row[0])[1:] if near(row[0]) else []
            row = back[::-1] + row
            if len(row) >= least:
                lines.append(np.array(row, float))
    return lines


def joined(lines: list[np.ndarray], gap: float) -> list[np.ndarray]:
    """Closes the small gaps a line falls into at corners, and lets a line end where it meets another one."""
    lines = sorted(lines, key=len, reverse=True)
    while True:
        ends = np.array([[p[0], p[-1]] for p in lines]) if lines else np.zeros((0, 2, 2))
        best, pair = gap, None
        for i in range(len(lines)):
            for e in (0, 1):
                d = np.hypot(*(ends[i + 1:] - ends[i, e]).reshape(-1, 2).T)
                if len(d) and d.min() < best:
                    k = int(d.argmin())
                    best, pair = float(d.min()), (i, e, i + 1 + k // 2, k % 2)
        if not pair:
            break
        i, e, j, f = pair
        a, b = lines[i] if e else lines[i][::-1], lines[j][::-1] if f else lines[j]
        n = max(2, int(np.hypot(*(b[0] - a[-1]))))
        lines[i] = np.concatenate([a, a[-1] + (b[0] - a[-1]) * np.linspace(0, 1, n + 1)[1:-1, None], b])
        lines.pop(j)
    every = [(i, p) for i, p in enumerate(lines)]
    for i, p in every:
        for e in (0, -1):
            if np.hypot(*(p[0] - p[-1])) < gap:
                near = [p[-1 if e == 0 else 0]]
            else:
                near = [q[np.hypot(*(q - p[e]).T).argmin()] for j, q in every if j != i]
            if near and 1.5 < (d := min(np.hypot(*(q - p[e])) for q in near)) < gap:
                to = min(near, key=lambda q: np.hypot(*(q - p[e])))
                more = p[e] + (to - p[e]) * np.linspace(0, 1, int(d) + 2)[1:, None]
                p = np.concatenate([more[::-1], p] if e == 0 else [p, more])
        lines[i] = p
    return lines


def soft(p: np.ndarray, s: float = 1.7) -> np.ndarray:
    """Without the stairs of the pixels. Both ends stay where they are."""
    if len(p) < 6:
        return p
    r = int(3 * s)
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * s * s))
    k /= k.sum()
    q = np.concatenate([2 * p[0] - p[min(r, len(p) - 1):0:-1], p, 2 * p[-1] - p[-2:-min(r, len(p) - 1) - 2:-1]])
    pad = (len(q) - len(p)) // 2
    return np.stack([np.convolve(q[:, i], k, "same")[pad:pad + len(p)] for i in (0, 1)], 1)


def _look(rgb: np.ndarray) -> np.ndarray:
    """Colours in a space where equal distances look about equally different."""
    v = rgb / 255.0
    v = np.where(v > 0.04045, ((v + 0.055) / 1.055) ** 2.4, v / 12.92)
    lms = np.cbrt(v @ np.array([[0.4122, 0.2119, 0.0883], [0.5363, 0.6807, 0.2817], [0.0515, 0.1074, 0.6300]]))
    return lms @ np.array([[0.2105, 1.9780, 0.0259], [0.7936, -2.4286, 0.7828], [-0.0041, 0.4506, -0.8087]])


def lines_of(img: Image.Image, least: float) -> list[tuple[np.ndarray, float]]:
    """The lines somebody would draw: dark strokes as one line down their middle, and the edges between areas. Strongest first."""
    rgb = np.asarray(img, float)
    lab = _look(rgb) * [1, 1.6, 1.6]
    size = max(lab.shape)
    grey = Image.fromarray(np.uint8(np.clip(_blur(lab[..., 0], 0.7), 0, 1) * 255))
    r = 2 * max(2, size // 75) + 1
    # what a lighter surrounding closes over is a line. The rim of a dark area is not, however sharp it is
    dark = (np.asarray(grey.filter(ImageFilter.MaxFilter(r)).filter(ImageFilter.MinFilter(r)), float) - np.asarray(grey, float)) / 255
    ink = dark > max(0.09, 0.4 * float(np.quantile(dark, 0.995)))
    ridge = thin(ink, 40)
    c = np.stack([_blur(lab[..., i], 1.5) for i in range(3)], -1)
    gy, gx = np.gradient(c, axis=(0, 1))
    best = np.argmax(gx ** 2 + gy ** 2, -1)[..., None]
    x, y = np.take_along_axis(gx, best, -1)[..., 0], np.take_along_axis(gy, best, -1)[..., 0]
    s = np.sqrt((gx ** 2 + gy ** 2).sum(-1))
    q = np.pad(s, 1)
    d = np.round(np.arctan2(y, x) / (np.pi / 4)).astype(int) % 4
    yy, xx = np.mgrid[1:s.shape[0] + 1, 1:s.shape[1] + 1]
    dx, dy = np.array([1, 1, 0, -1])[d], np.array([0, 1, 1, 1])[d]
    top = (s >= q[yy + dy, xx + dx]) & (s > q[yy - dy, xx - dx])
    high = max(0.022, float(np.quantile(s, 0.90)) * 0.9)
    strong, weak = top & (s > high), top & (s > 0.3 * high)
    for _ in range(80):
        more = weak & grow(strong, 1)
        if (more == strong).all():
            break
        strong = more
    # In rough places, such as leaves or rock, a person draws only the few lines that matter
    rough = np.clip(_blur(strong.astype(float), size / 28) / 0.11, 1, None)
    strong &= (rough < 1.25) | (s > high * 1.3 * rough)
    edge = thin(grow(strong, 1) & ~grow(ink, 2), 8)
    strength = np.maximum(s / (high * 3), np.where(ink, dark / 0.12, 0)) / rough ** 1.5
    found = []
    for m, close in ((ridge, 1.35), (edge, 1.0)):
        for p in joined(follow(m, 4), size / 38):
            if len(p) < least:
                continue
            p = np.clip(p, 0, [s.shape[1] - 1, s.shape[0] - 1])
            i = p.astype(int)
            score = float(len(p) ** 0.8 * min(1.5, strength[i[:, 1], i[:, 0]].mean()) * close)
            if len(p) >= least * min(4.0, float(rough[i[:, 1], i[:, 0]].mean()) ** 2):
                found.append((soft(p), score))
    return sorted(found, key=lambda f: -f[1])


def areas(img: Image.Image, colors: list[str], paper: Any) -> list[tuple[str, np.ndarray]]:
    """Which part of the picture gets which of the colours there are. What looks like the paper stays empty. Biggest first."""
    rgb = np.asarray(img.filter(ImageFilter.MedianFilter(5)), float)
    have = np.array([ImageColor.getrgb(c)[:3] for c in colors] + [paper], float)
    d = ((_look(rgb)[:, :, None] - _look(have)[None, None]) ** 2 * [1, 2.2, 2.2]).sum(-1)
    pick = Image.fromarray(d.argmin(-1).astype(np.uint8)).filter(ImageFilter.ModeFilter(7))
    pick = np.asarray(pick)
    out = []
    for i, c in enumerate(colors):
        m = pick == i
        core = ~grow(~m, 1)  # single thin lines are drawn as lines
        if core.sum() > 0.0006 * m.size:
            out.append((c, grow(core, 1) & m))
    return sorted(out, key=lambda x: -x[1].sum())


def order(lines: list[np.ndarray]) -> list[np.ndarray]:
    """Next comes the line that starts nearest to where the pen is, so the hand does not jump around."""
    rest, out, at = list(lines), [], np.zeros(2)
    while rest:
        n = min(range(len(rest)), key=lambda i: min(np.hypot(*(rest[i][0] - at)), np.hypot(*(rest[i][-1] - at))))
        p = rest.pop(n)
        out.append(p if np.hypot(*(p[0] - at)) <= np.hypot(*(p[-1] - at)) else p[::-1])
        at = out[-1][-1]
    return out


# the whole drawing ----------------------------------------------------------
Stroke = tuple[str, np.ndarray]


def sketch(strokes: list[dict[str, Any]], box: tuple[int, int, int, int], brush: float, rng: np.random.Generator) -> list[Stroke]:
    """Curves on a sheet 1000 wide, laid into the box (left, top, width, height)."""
    left, top, w, h = box
    k, out, plain, big = w / 1000, [], 0, 0
    for s in strokes:
        color, rows = s.get("color") or "", curves(s["path"])
        for p, closed in rows:
            if max(np.ptp(p, axis=0)) > 45:
                big += 1
                plain += shape(p, closed)
        if s.get("fill"):
            layer = Image.new("1", (w, h))
            for p, _ in rows:
                if len(p) > 2:
                    one = Image.new("1", (w, h))
                    ImageDraw.Draw(one).polygon([tuple(x) for x in p * k], fill=1)
                    layer = Image.fromarray(np.asarray(layer) ^ np.asarray(one))
            inner = np.asarray(layer)
            edge = int(brush * 0.45)
            inner = ~grow(~inner, min(edge, 12)) if edge and (~grow(~inner, min(edge, 12))).any() else inner
            out += [(color, hand(p, w, rng, 0.6)) for p in scribble(inner, brush, rng)]
        if s.get("outline", True) or not s.get("fill"):
            out += [(color, hand(p * k, w, rng)) for p, _ in rows]
    if plain >= 3 and plain > big / 3:
        raise ValueError(f"{plain} of these {big} lines are plain circles or boxes, so it would look put together from shapes. Nothing was drawn. Draw it again the way a person does: "
                         "one flowing outline for the whole figure with its bumps and hollows, forms that overlap, and lines for hair, folds and shadow.")
    return [(c, p + [left, top]) for c, p in out]


def redraw(img: Image.Image, box: tuple[int, int, int, int], brush: float, rng: np.random.Generator, *, detail: str = "normal",
           colors: list[str] | None = None, paper: Any = (255, 255, 255), ink: str = "") -> list[Stroke]:
    """A picture drawn again by hand, as large as it fits into the box. Colour first, then the lines on top, the important ones first."""
    left, top, w, h = box
    size, share = DETAIL[detail]
    k = size / max(img.size)
    small = img.convert("RGB").resize((max(8, round(img.width * k)), max(8, round(img.height * k))), Image.Resampling.LANCZOS)
    fit = min(w / small.width, h / small.height)
    x0, y0 = left + (w - small.width * fit) / 2, top + (h - small.height * fit) / 2
    place = lambda p: (p + 0.5) * fit + [x0, y0]
    out: list[Stroke] = []
    masks = areas(small, colors, paper) if colors and len(colors) > 1 else areas(small, [ink or "#111111"], paper) if _lineart(small) else []
    for c, m in masks:
        full = np.asarray(Image.fromarray(m).resize((max(1, round(small.width * fit)), max(1, round(small.height * fit))), Image.Resampling.NEAREST))
        for p in sorted(scribble(full, brush, rng), key=len, reverse=True):
            if len(p) * 1.0 > brush * 1.2:
                out.append((c, hand(p + [x0, y0], max(w, h), rng, 0.5)))
    lines = [p for p, _ in lines_of(small, max(5, share * size))]
    if ink or not masks or not colors or _lineart(small):
        dark = ink or (min(colors, key=lambda c: sum(ImageColor.getrgb(c)[:3])) if colors else "")
        first, rest = lines[:max(6, len(lines) // 4)], lines[max(6, len(lines) // 4):]
        return out + [(dark, hand(place(p), max(w, h), rng, 0.6)) for p in order(first) + order(rest)]
    # over colour a line is a darker shade of what is there, not a black rim
    rgb, have = np.asarray(small.filter(ImageFilter.MinFilter(5)), float), _look(np.array([ImageColor.getrgb(c)[:3] for c in colors], float))
    by: dict[str, list[np.ndarray]] = {}
    for p in lines:
        i = p.astype(int)
        want = np.median(rgb[np.clip(i[:, 1], 0, small.height - 1), np.clip(i[:, 0], 0, small.width - 1)], 0) * 0.5
        d = ((_look(want[None]) - have) ** 2 * [1, 4, 4]).sum(-1)
        by.setdefault(colors[int(d.argmin())], []).append(p)
    for c, ps in by.items():
        out += [(c, hand(place(p), max(w, h), rng, 0.6)) for p in order(ps)]
    return out


def _lineart(img: Image.Image) -> bool:
    """Mostly empty paper: a drawing, not a photo."""
    g = np.asarray(img.convert("L"), int)
    back = np.bincount(g.ravel(), minlength=256)
    return back[max(0, back.argmax() - 8):back.argmax() + 9].sum() > 0.6 * g.size and back.argmax() > 150


def lasts(strokes: list[Stroke], pace: float = 1.0) -> float:
    return sum(timing(p, pace)[-1] + 0.09 for _, p in strokes)


def within(strokes: list[Stroke], seconds: float) -> tuple[list[Stroke], float]:
    """Fits a drawing into the time there is: first a quicker hand, then without the smallest things."""
    need = lasts(strokes)
    if need <= seconds:
        return strokes, 1.0
    pace = min(2.4, need / seconds)
    keep = sorted(range(len(strokes)), key=lambda i: -len(strokes[i][1]))
    times = {i: timing(strokes[i][1], pace)[-1] + 0.09 for i in keep}
    total = sum(times.values())
    while total > seconds and len(keep) > 1:
        total -= times[keep.pop()]
    kept = set(keep)
    return [s for i, s in enumerate(strokes) if i in kept], pace


def paper_of(img: Image.Image) -> tuple[int, int, int]:
    """The colour most of an empty canvas has."""
    a = (np.asarray(img.convert("RGB")) >> 3).reshape(-1, 3).astype(int)
    v = np.bincount(a[:, 0] * 1024 + a[:, 1] * 32 + a[:, 2]).argmax()
    return tuple(int(x) * 8 + 4 if x < 31 else 255 for x in (v >> 10, v >> 5 & 31, v & 31))  # type: ignore[return-value]
