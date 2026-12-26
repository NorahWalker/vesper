"""Vesper's fast play against small pretend games (see arcade.py)."""

import random
import threading
import time

import numpy as np
import pytest
from arcade import COLOURS, H, W, Game2048, Numbers, Range, Sequence, font
from PIL import Image, ImageDraw

from vesper import demo, instant
from vesper.games import play, sight, solver
from vesper.games.play import GameError, Gamer, Spec
from vesper.win.inputs import Stopped, Takeover


@pytest.fixture(autouse=True)
def no_hooks(monkeypatch):
    monkeypatch.setattr(demo, "Listener", type("L", (), {"__init__": lambda s, *a: None, "start": lambda s: None, "stop": lambda s: None}))


def run(world, game, more=lambda: True, **k):
    g = Gamer(world, lambda: None, lambda: 0, world.grabber)
    return g.play(Spec(game, (0, 0, W, H), **k), more), g


# -- 2048 ----------------------------------------------------------------
def test_the_solver_knows_the_rules():
    assert solver.unpack(solver.pack([2, 4, 0, 2048] + [0] * 12)) == [2, 4, 0, 2048] + [0] * 12
    assert dict(solver._moves(solver.pack([2, 2, 2, 2] + [0] * 12)))[0] == solver.pack([4, 4, 0, 0] + [0] * 12)
    assert dict(solver._moves(solver.pack([0, 2, 2, 4] + [0] * 12)))[1] == solver.pack([0, 0, 4, 4] + [0] * 12)
    assert solver.best([2, 4, 2, 4, 4, 2, 4, 2] * 2) is None
    key, after = solver.best([1024, 1024] + [0] * 14)
    assert key in ("left", "right") and 2048 in after


@pytest.mark.parametrize("slide,grow", [(0.0, 0.0), (0.1, 0.2)])
def test_2048_keeps_the_same_board_as_the_game(slide, grow):
    w = Game2048(3, slide, grow)
    r, g = run(w, "2048", seconds=4)
    assert r.moves == len(w.keys) >= (60 if not slide else 7) and not r.over
    assert r.notes["tiles"] == w.tiles


def test_2048_from_the_middle_and_to_its_goal():
    w = Game2048(4, 0.02, 0.02, [2, 4, 8, 16, 1024, 512, 256, 128, 0, 0, 64, 64, 0, 0, 0, 2])
    r, _ = run(w, "2048")
    assert r.over and max(w.tiles) == 2048 and "2048" in r.said


def test_2048_is_over_when_no_move_is_left():
    w = Game2048(5, 0, 0, [2, 4, 8, 16, 32, 64, 128, 256, 2, 4, 8, 16, 32, 64, 128, 128])
    r, _ = run(w, "2048", seconds=2.5)
    assert r.moves >= 1 and (not r.over or solver.best(w.tiles) is None)


def test_no_board_no_game():
    with pytest.raises(GameError, match="no 2048 board"):
        run(Range(), "2048")


def test_a_board_that_does_not_answer():
    class Dead(Game2048):
        def pressed(self, key, t): pass
    with pytest.raises(GameError, match="does not react"):
        run(Dead(6, 0, 0), "2048")


# -- things to hit -------------------------------------------------------
def test_targets_by_colour():
    w = Range()
    r, _ = run(w, "targets", colour="red", seconds=2.5)
    assert w.hits >= 15 and w.misses <= 1


def test_targets_without_a_colour_ignore_the_writing():
    w = Range(live=3)
    run(w, "targets", seconds=3)
    assert w.hits >= 15 and w.misses <= 0.25 * w.hits


def test_moving_targets_and_nothing_else():
    w = Range(live=3, speed=300, decoys=2)
    run(w, "targets", colour="red", seconds=3)
    assert w.hits >= 20 and w.misses <= 0.3 * w.hits and w.wrong == 0


def test_a_number_of_clicks_and_a_colour_to_avoid():
    w = Range(live=2, decoys=2)
    r, _ = run(w, "targets", avoid="green", count=12)
    assert r.notes["clicks"] == 12 and w.wrong == 0


def test_overlapping_targets_are_told_apart():
    mask = np.zeros((100, 200), bool)
    mask[20:60, 20:60] = mask[20:60, 50:95] = True
    s = sight.blobs(mask)[0]
    assert play._inside(s, mask, [(40, 40)], 0)[0] < 50 and play._inside(s, mask, [(40, 40)], 1)[0] > 65


# -- order ---------------------------------------------------------------
def test_sequence():
    w = Sequence(0.12, 0.06, 9, 5)
    r, _ = run(w, "sequence", count=5)
    assert w.round == 5 and not w.lost


def test_sequence_with_the_same_tile_twice():
    w = Sequence(0.12, 0.08, 1, 4)
    w.row = [4, 4]
    w._next(time.perf_counter() + 0.6)
    run(w, "sequence", count=2)
    assert w.round == 2 and not w.lost


def test_numbers_in_order():
    w = Numbers(20)
    r, _ = run(w, "numbers")
    assert w.next == 21 and w.wrong == 0 and w.taps[-1][0] - w.taps[0][0] < 1.6


def test_numbers_round_after_round():
    w = Numbers(4, True, 4, 8, "segoeui")
    r, _ = run(w, "numbers")
    assert w.round == 4 and w.wrong == 0 and r.notes["rounds"] == 4


def test_one_misread_number_is_worked_out():
    img = Image.new("RGB", (700, 200), "white")
    d = ImageDraw.Draw(img)
    for i, v in enumerate((3, 1, 4, 2, 5)):
        d.text((70 + i * 130, 100), str(v), fill="black", font=font(60), anchor="mm")
    assert [v for v, _, _ in play.in_order(np.asarray(img))] == [1, 2, 3, 4, 5]


# -- ending and speed ----------------------------------------------------
def test_stop_takeover_and_other_wishes():
    w = Range()
    threading.Timer(0.5, lambda: setattr(w, "stopped", True)).start()
    with pytest.raises(Stopped):
        run(w, "targets", colour="red")
    w2 = Range()
    g = Gamer(w2, lambda: None, lambda: 0, w2.grabber)
    threading.Timer(0.5, lambda: setattr(g, "taken", True)).start()
    with pytest.raises(Takeover):
        g.play(Spec("targets", (0, 0, W, H), "red"))
    asked = time.perf_counter() + 0.5
    r, _ = run(Range(), "targets", lambda: time.perf_counter() < asked, colour="red")
    assert r.seconds < 1.5


def test_the_gate_is_asked_all_the_time():
    seen = []

    def front():
        seen.append(1)
        if len(seen) > 2:
            raise ValueError("not in this window")
    w = Range()
    with pytest.raises(ValueError):
        Gamer(w, front, lambda: 0, w.grabber).play(Spec("targets", (0, 0, W, H), "red"))
    assert len(w.taps) < 60


def test_never_clicks_into_another_window():
    w = Range(live=9)
    Gamer(w, lambda: None, lambda: 0, w.grabber, under=lambda x, y: 1 if x < 401 else 2).play(Spec("targets", (0, 0, W, H), "red", seconds=1.5))
    assert w.taps and all(x < 401 for _, x, _ in w.taps)


def test_slower_and_faster_while_it_plays():
    w = Range()
    g = Gamer(w, lambda: None, lambda: 0, w.grabber)
    threading.Timer(0.7, lambda: g.faster(-9)).start()
    t = time.perf_counter()
    g.play(Spec("targets", (0, 0, W, H), "red", seconds=2.6))
    early, late = sum(a - t < 0.7 for a, _, _ in w.taps), sum(a - t > 0.9 for a, _, _ in w.taps)
    assert early >= 3 and late <= 3 and g.faster(9) and not g.faster(1)


@pytest.mark.parametrize("said,by", [("nhanh hơn", 1), ("nhanh lên nữa đi", 1), ("go faster", 1), ("even faster", 1), ("as fast as you can", 9),
                                     ("chạy nhanh hết cỡ đi", 9), ("chậm lại chút", -1), ("slow down", -1), ("xuất video nhanh hơn", 0), ("nhanh", 0)])
def test_words_for_speed(said, by):
    assert instant.pace(said) == by


@pytest.mark.parametrize("said,yes", [("chơi 2048 nhanh đi", True), ("play 2048 as fast as you can", True), ("chơi game 2048 với tốc độ nhanh giúp tôi", True),
                                      ("mở game 2048", False), ("chơi 2048 rồi ghi điểm lại", False), ("chơi nhạc đi", False)])
def test_words_for_2048(said, yes):
    assert (instant.game(said) is not None) is yes


# -- eyes ----------------------------------------------------------------
def test_a_board_with_shaded_cells_is_found():
    img = Image.new("RGB", (640, 640), "#faf8ef")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((60, 60, 560, 560), 10, fill="#9c8878")
    for i in range(16):
        x, y = 72 + i % 4 * 121, 72 + i // 4 * 121
        for k in range(107):  # light from above
            d.line((x, y + k, x + 107, y + k), fill=(189 + k // 4, 172 + k // 4, 151 + k // 4))
    cells = sight.grid(np.asarray(img))
    assert cells and len(cells) == 16 and abs(cells[5][0] - 193) < 4 and abs(cells[5][1] - 193) < 4


def test_digits_of_common_fonts():
    r = random.Random(2)
    right = total = 0
    for name in ("arial", "segoeuib", "verdana", "calibri"):
        img = Image.new("RGB", (800, 300), "#2b87d1")
        d = ImageDraw.Draw(img)
        want = r.sample(range(1, 100), 10)
        for i, v in enumerate(want):
            d.text((80 + i % 5 * 150, 80 + i // 5 * 140), str(v), fill="white", font=font(44, name), anchor="mm")
        got = {(n.centre[0] // 150, n.centre[1] // 150): n.value for n in sight.numbers(np.asarray(img))}
        right += sum(got.get((i % 5, i // 5)) == v for i, v in enumerate(want))
        total += 10
    assert right >= total - 1


def test_tile_colours_of_the_original_are_told_apart():
    vals = sorted(COLOURS)
    rgb = [np.array([int(COLOURS[v][i:i + 2], 16) for i in (1, 3, 5)]) for v in vals]
    assert min(np.abs(a - b).max() for i, a in enumerate(rgb) for b in rgb[:i]) >= 7
