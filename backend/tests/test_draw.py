"""Drawing by hand, and seeing every screen."""
import asyncio
import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

from omnihub import draw
from omnihub.computer import Desktop, RealIO
from .conftest import FakeIO
from .test_agent import call, script

HERE = {"mode": "overlay", "role": "omni"}
CANVAS = {"x": 100, "y": 100, "width": 600, "height": 400}
WAVE = "M 100 300 C 250 100 400 500 600 300 S 850 200 900 350"


class TwoScreens(FakeIO):
    """The main screen is the right one here, so that nothing works by accident."""
    def __init__(self):
        super().__init__()
        self.main = Image.new("RGB", (1200, 700), "#ffffff")
        self.side = Image.new("RGB", (1000, 600), "#ffffff")
        d = ImageDraw.Draw(self.side)
        d.ellipse((400, 200, 600, 400), fill="#d02020")
        d.line((300, 450, 700, 450), fill="#000000", width=4)
        self.pos, self.down, self.lines, self.clicks = (0, 0), False, [], []

    def monitors(self):
        return [{"left": 0, "top": 0, "width": 1200, "height": 700}, {"left": -1000, "top": 0, "width": 1000, "height": 600}]

    def screens(self):
        return 2

    def grab(self, monitor):
        return (self.side.copy(), -1000, 0) if monitor == 2 else (self.main.copy(), 0, 0)

    def where(self):
        return self.pos

    def corner(self):
        return False

    def move(self, x, y):
        self.pos = (x, y)
        if self.down:
            self.lines[-1].append(self.pos)

    def button(self, name, down):
        super().button(name, down)
        self.down = down
        if down:
            self.lines.append([self.pos])


@pytest.fixture
def two(kit):
    kit.io = TwoScreens()
    return kit


def shown(req):
    return [p for m in req.messages for p in m["parts"] if p["type"] == "tool_result"]


def test_curves_follow_the_path_data():
    (p, closed), = draw.curves("M10 10 h80 v40 c0 20 -20 30 -40 30 q-30 0 -40-30 z")
    assert closed and tuple(p[0]) == tuple(p[-1]) == (10, 10) and p[:, 0].max() == 90
    ring, = draw.curves("M 0 50 a 50 50 0 1 0 100 0 a50 50 0 10-100 0")
    r = np.hypot(ring[0][:, 0] - 50, ring[0][:, 1] - 50)
    assert np.allclose(r, 50, atol=0.5)
    assert len(draw.curves("M0 0 L5 5 M9 9 L20 20")) == 2
    for bad in ("M 1 2 C 3 4", "hello", "M 1 2 <script>"):
        with pytest.raises(ValueError):
            draw.curves(bad)


def test_a_hand_is_never_exact_but_stays_close():
    straight = np.array([[0.0, 0.0], [500.0, 0.0]])
    a, b = (draw.hand(straight, 600, np.random.default_rng(s)) for s in (1, 2))
    assert 0.3 < np.abs(a[:, 1]).max() < 9 and not np.allclose(a, b)
    corner = np.concatenate([np.linspace((0, 0), (200, 0), 100), np.linspace((200, 0), (200, 200), 100)[1:]])
    t = draw.timing(corner)
    v = 2 / np.diff(t)
    assert (np.diff(t) > 0).all() and v[95:103].min() < 0.6 * v[40]  # slower round the corner


def test_colouring_in_covers_the_area_and_stays_inside():
    m = Image.new("1", (300, 200))
    ImageDraw.Draw(m).ellipse((40, 30, 260, 170), fill=1)
    m = np.asarray(m)
    strokes = draw.scribble(m, 8, np.random.default_rng(1))
    done = Image.new("1", (300, 200))
    for p in strokes:
        ImageDraw.Draw(done).line([tuple(x) for x in p], fill=1, width=8)
    done = np.asarray(done)
    assert (done & m).sum() / m.sum() > 0.93 and (done & ~draw.grow(m, 6)).sum() < 40 and len(strokes) < 6


def test_shapes_are_refused_and_curves_are_not():
    rng = np.random.default_rng(1)
    circle = lambda x: {"path": f"M{x} 300 a60 60 0 1 0 120 0 a60 60 0 1 0 -120 0"}
    with pytest.raises(ValueError, match="shapes"):
        draw.sketch([circle(100), circle(300), {"path": "M500 200 H700 V400 H500 Z"}], (0, 0, 600, 400), 5, rng)
    assert draw.sketch([circle(100), circle(300), *[{"path": WAVE}] * 6], (0, 0, 600, 400), 5, rng)  # a car may have two wheels
    assert draw.sketch([{"path": "M330 620 C290 560 285 470 320 400 C318 340 322 290 338 248 C372 268 402 298 424 330 C598 300 712 470 668 618 C640 660 412 690 330 620 Z"}] * 3, (0, 0, 600, 400), 5, rng)


def test_time_that_is_short_keeps_the_long_lines():
    rows = [("", np.linspace((0, 0), (n, 0), n)) for n in (900, 20, 700, 15, 30, 800)]
    kept, pace = draw.within(rows, 2.0)
    assert pace > 1 and {len(p) for _, p in kept} >= {900} and len(kept) < 6 and draw.lasts(kept, pace) <= 2.01
    assert draw.within(rows, 100) == (rows, 1.0)


async def test_all_screens_are_seen_at_once_and_the_main_one_is_worked_on(two):
    await two.boot(script(call("screenshot"), call("screenshot", screen=2), call("computer", actions=[{"action": "click", "x": 50, "y": 60}]),
                          call("screenshot", screen=2, work_here=True), call("computer", actions=[{"action": "click", "x": 50, "y": 60}]), "ok"))
    await two.settle(await two.chat(**HERE))
    r = shown(two.mock.requests[-1])
    assert [c["type"] for c in r[0]["content"]] == ["text", "image", "text", "image"]
    assert "the main screen. This is where your mouse works" in r[0]["content"][0]["text"] and "to the left of the main screen" in r[0]["content"][2]["text"]
    assert len(r[1]["content"]) == 2 and "only to look at" in r[1]["content"][0]["text"]
    first, second = two.io.lines
    assert first[0] == (50, 60) and second[0] == (-950, 60)


async def test_it_draws_a_picture_from_the_other_screen_in_this_one(two):
    pal = [{"color": "#000000", "x": 20, "y": 20}, {"color": "#d02020", "x": 40, "y": 20}, {"color": "#2020d0", "x": 60, "y": 20}]
    app = await two.boot(script(call("screenshot"), call("draw", canvas=CANVAS, palette=pal, brush=8, copy={"screen": 2, "x": 250, "y": 150, "width": 500, "height": 350}), "ok"))
    await two.settle(await two.chat("draw this", **HERE), 60)
    r = shown(two.mock.requests[-1])[1]
    assert not r["is_error"] and "Drew all" in r["content"][0]["text"] and [c["type"] for c in r["content"]] == ["text", "image", "text", "image"]
    clicks, lines = [x[0] for x in two.io.lines if len(set(x)) == 1], [x for x in two.io.lines if len(set(x)) > 1]
    assert (40, 20) in clicks and (20, 20) in clicks and (60, 20) not in clicks
    pts = np.array([p for x in lines for p in x])
    assert pts[:, 0].min() >= 100 and pts[:, 0].max() < 700 and pts[:, 1].min() >= 100 and pts[:, 1].max() < 500
    red = np.array([p for x in lines[:3] for p in x])  # the ball is a fifth from the left of where it was
    assert abs(red[:, 0].mean() - 400) < 45 and abs(red[:, 1].mean() - 271) < 45
    assert max(math.dist(a, b) for x in lines for a, b in zip(x, x[1:])) < 60
    assert app.desktop.active == []


async def test_a_word_from_the_user_pauses_the_drawing_and_it_can_go_on(two):
    app = await two.boot(script(call("screenshot"), call("draw", canvas=CANVAS, strokes=[{"path": WAVE}] * 30), call("draw", go_on=True), "ok"))
    run = await two.chat(**HERE)
    async with asyncio.timeout(10):
        while len(two.io.lines) < 3:
            await asyncio.sleep(0.01)
    await app.runs.send("t1", "make it a bit bigger", [])
    await two.settle(run, 60)
    a, b = (shown(two.mock.requests[-1])[i]["content"][0]["text"] for i in (1, 2))
    assert "go_on draws the rest" in a and "Drew all" in b and len(two.io.lines) == 30


async def test_drawing_mistakes_are_explained(two):
    await two.boot(script(call("screenshot"), call("draw", canvas=CANVAS), call("draw", go_on=True), call("draw", canvas=CANVAS, strokes=[{"path": "M 1 2 C 3"}]),
                          call("draw", canvas=CANVAS, copy={"screen": 2, "x": 0, "y": 0, "width": 5, "height": 5}), "ok"))
    await two.settle(await two.chat(**HERE))
    assert all(r["is_error"] for r in shown(two.mock.requests[-1])[1:]) and not two.io.lines


async def test_the_pen_is_lifted_while_the_user_has_the_mouse(two):
    d = Desktop(two.io)
    lease = d.acquire("r", polite=True)
    await d.screenshot(lease)
    line = np.linspace((100, 100), (1000, 100), 450)
    job = asyncio.create_task(d.draw(lease, [("", line)], {}, (0, 0, 1200, 700)))
    async with asyncio.timeout(5):
        while not (two.io.lines and len(two.io.lines[0]) > 20):
            await asyncio.sleep(0.005)
    d._touch(0.4)
    assert await asyncio.wait_for(job, 10) == 1
    a, b = two.io.lines
    assert abs(a[-1][0] - b[0][0]) <= 4 and b[-1] == (1000, 100)


def test_the_real_main_screen_comes_first():
    mons = RealIO().monitors()
    assert (mons[0]["left"], mons[0]["top"]) == (0, 0)
