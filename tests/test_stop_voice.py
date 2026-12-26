"""What is said into the microphone while Vesper is busy. A false stop is cheap, a missed one is dangerous: a clause that begins with
"dừng" (stop) or "đừng" (don't) stops everything, whichever of the two recognisers heard it. "Đúng" (right) and "dùng" (use) do not."""

import asyncio
import threading
import time

import pytest
from desk import SILENCE, N, desk, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper.app import Ask
from vesper.voice.ears import Heard
from vesper.win.screen import Element

TASK = "soạn mail cho Nam hẹn mai gặp"
WAITING = "xoá file báo cáo"

STOPS = ["Dừng lại.", "Đừng gửi.", "Đừng xoá file đó.", "Làm ơn đừng gửi.", "Ok đừng gửi nữa.", "Rồi, đừng gửi.", "Em ơi đừng gửi.", "Chị đừng gửi nhé.", "Thôi đừng gửi.",
         "Vesper ơi, làm ơn đừng gửi.", "Đúng rồi, dừng lại!", "đúng rồi dừng lại", "Đúng rồi đừng gửi", "Đừng, dừng lại!", "Ừ, dừng lại đi.", "Không, đừng!", "DỪNG LẠI", "Khoan đã, đừng bấm.",
         "Gửi cho Nam, à đừng gửi.", "cái này sai rồi dừng lại ngay", "file này không phải dừng lại đi",
         "Soạn xong đừng gửi nhé.", "Chưa xong đừng gửi.", "Cứ soạn tiếp nhưng đừng gửi.", "Thôi mình đừng gửi nữa.", "Mày đừng gửi.", "Vespa đừng gửi.", "ấy đừng bấm", "đợi một chút đừng gửi",
         "Tôi bảo dừng lại!", "Đã bảo dừng rồi mà.", "Mày dừng!", "Ngừng lại ngay!",
         "Trước khi gửi thì dừng lại.", "nghe không dừng lại", "Xoá nó dừng lại ngay."]  # whom it is said to and how it begins cannot all be listed
OTHERS = ["Đúng.", "Đúng rồi.", "Dùng.", "Dùng lại.", "Dùng Chrome mở trang này.", "Đúng rồi, gửi đi.", "Dựng video này cho tôi.", "Dũng ơi qua đây.",
          "Thôi, cứ làm tiếp đi."]  # its first word alone would be a stop


async def at_work(desk):
    """Shift is held, the model is silent, and one more request waits."""
    d = desk(["> hold shift\n", SILENCE])
    task = d.hear(TASK)
    await until(lambda: d.held)
    await d.hear(WAITING)
    assert [a.text for a in d.host.todo] == [WAITING]
    return d, task


def asked(d) -> list[str]:
    """The words the model was asked with, without what it is told around them."""
    return [q.rsplit("</context>", 1)[-1] for q in d.model.asked]


@pytest.mark.parametrize("said", STOPS)
def test_a_stop_ends_the_work_and_empties_the_queue(desk, said):
    async def go():
        d, task = await at_work(desk)
        await d.say(said)
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert d.model.let_go == 1 and d.sent == ["+shift", "-shift"]
        assert not d.host.todo and not any(WAITING in q for q in asked(d))
        assert not any(TASK in q for q in asked(d)[1:])  # what was stopped does not come back with what was said
    run(go())


@pytest.mark.parametrize("said", OTHERS)
def test_other_words_do_not(desk, said):
    async def go():
        d, _ = await at_work(desk)
        await d.say(said)
        await quiet()
        assert d.model.let_go == 0 and d.held == ["shift"] and d.host.todo[0].text == WAITING and not d.host.stopping
        d.host.stop_all()
    run(go())


@pytest.mark.parametrize("main,second", [("Dùng lại.", "dừng lại"), ("Dừng lại.", "dùng lại"), ("Đúng gửi.", "đừng gửi"), ("Đừng gửi.", "đúng gửi"), ("Zoom lại.", "dừng lại"), ("Nhưng lại.", "ngừng lại"), ("Toy story.", "thôi"),
                                         ("Young girl in the room.", "đừng gửi nữa"), ("Dừng!", ""), ("", "dừng"), ("Thank you for watching.", "dừng lại"), ("Dùng Chrome mở trang này.", "dừng chrome mở trang này")])
def test_one_of_two_recognisers_is_enough(desk, main, second):
    async def go():
        d, task = await at_work(desk)
        await d.say(main, second)
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert d.model.let_go == 1 and d.held == [] and not d.host.todo and not any(WAITING in q or TASK in q for q in asked(d)[1:])
    run(go())


@pytest.mark.parametrize("main,second", [("Dùng lại.", "dừng lại"), ("Đúng rồi, dừng lại!", None), ("Dừng!", ""), ("", "dừng"), ("Đừng!", None)])
def test_a_mere_stop_asks_the_model_nothing(desk, main, second):
    async def go():
        d, task = await at_work(desk)
        await d.say(main, second)
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert len(d.model.asked) == 1 and d.said == []
    run(go())


@pytest.mark.parametrize("main,second", [("Đúng, gửi cho Nam.", "đừng gửi cho nam"), ("Bấm nút gửi.", "đừng bấm nút gửi"), ("Send it to Nam now.", "đừng gửi cho nam"), ("Đừng bấm Gửi.", "bấm gửi"),
                                         ("Đừng bấm Export.", "bấm export")])
def test_she_does_not_do_the_opposite_of_what_one_of_them_heard(desk, main, second):
    """They stop her for "don't send it", and the other one wrote "right, send it": those words are no request."""
    async def go():
        d, task = await at_work(desk)
        d.elements = [Element(1, "button", "Gửi", (10, 10, 60, 30)), Element(2, "button", "Export", (10, 50, 60, 70))]
        await d.say(main, second)
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert d.sent == ["+shift", "-shift"]
        assert all("đừng" in q.lower() for q in asked(d)[1:])  # only what says "don't" is passed on
    run(go())


@pytest.mark.parametrize("said", ["Đừng bắn mục tiêu nữa.", "Dừng bài test phản xạ lại đi.", "Cái aim trainer dừng lại đi.", "Stop the aim trainer.", "Don't play the reaction test."])
@pytest.mark.parametrize("busy", [True, False])
def test_a_game_that_is_named_in_a_stop_does_not_start(desk, said, busy):
    async def go():
        d, _ = await at_work(desk) if busy else (desk(["Okay. \n"]), None)
        began = []

        async def start(spec):
            began.append(spec)
            return True
        d.host._board_in_sight = start
        await d.say(said)
        await quiet()
        assert began == [] and (not busy or d.held == [])
        d.host.stop_all()
    run(go())


@pytest.mark.parametrize("said", ["Chơi aim trainer đi.", "Làm bài test phản xạ đi."])
def test_a_game_that_is_asked_for_does_start(desk, said):
    async def go():
        d, began = desk(), []

        async def start(spec):
            began.append(spec)
            return True
        d.host._board_in_sight = start
        await d.say(said)
        await until(lambda: began)
    run(go())


@pytest.mark.parametrize("said,done", [("Dừng nghe.", lambda h: not h.ears.on), ("Đừng nghe nữa.", lambda h: not h.ears.on), ("Đừng nói.", lambda h: h.store.settings.speak_mode == "silent")])
def test_what_she_does_without_the_model_is_still_done(desk, said, done):
    """Two words that stop her, and are a command of their own."""
    async def go():
        d, task = await at_work(desk)
        await d.say(said)
        await until(lambda: task.done() and d.idle, 1, "free again")
        await until(lambda: done(d.host), 1, said)
        assert len(d.model.asked) == 1 and d.held == []
    run(go())


def test_one_recogniser_that_breaks_does_not_cost_the_stop(desk):
    async def go():
        d, task = await at_work(desk)
        d.host.ears.on_partial = lambda *a: None

        def broken(x):
            raise RuntimeError("no memory")
        await d.say("Dừng lại.", broken)
        await until(lambda: task.done() and d.idle, 1, "free again")
        assert d.held == [] and not d.host.todo
    run(go())


def test_what_else_was_said_is_passed_on_once(desk):
    async def go():
        d, task = await at_work(desk)
        await d.say("Làm ơn đừng gửi cho Nam, gửi cho Lan.")
        await until(lambda: task.done() and d.idle, 1, "free again")
        assert len(d.model.asked) == 2 and "Làm ơn đừng gửi cho Nam, gửi cho Lan." in asked(d)[1]
        assert "not sure it is for you" in d.model.asked[1]  # it may have been said to somebody else, and only the stop is certain
    run(go())


def test_it_is_not_joined_to_what_it_stopped(desk):
    """Said within seconds of the request, while that is still waiting for its turn with the model."""
    async def go():
        d = desk(["Okay. \n"])
        async with d.host.brain.lock:
            task = d.hear(TASK)
            await until(lambda: d.host.current is not None)
            await d.say("Làm ơn đừng gửi cho Nam, mở lịch ra.")
            assert d.model.asked == []
        await task
        await until(lambda: d.said)
        assert len(d.model.asked) == 1 and "mở lịch ra" in asked(d)[0] and TASK not in asked(d)[0]
    run(go())


def test_nothing_is_opened_early_after_a_stop(desk):
    async def go():
        d, task = await at_work(desk)
        opened = []
        d.host.apps.match = lambda name: "Google Chrome" if "chrome" in name else None
        d.host._open_early = opened.append
        d.host._on_partial("mở chrome lên rồi đừng")
        await until(lambda: task.done() and d.idle, 1, "free again")
        d.host._on_partial("mở chrome lên rồi đừng làm gì")
        await quiet()
        assert opened == [] and d.model.let_go == 1
    run(go())


@pytest.mark.parametrize("said", ["Dừng lại.", "Đúng rồi, dừng lại!"])
@pytest.mark.parametrize("busy", [False, True])
def test_a_stop_ends_the_recording_too(desk, busy, said):
    """While the user shows something, "dừng lại" means that they are done with it, whatever she is doing."""
    async def go():
        d, ended = desk([SILENCE]), []
        h = d.host
        h.recorder.on = True
        h.demo_stop = lambda *a: ended.append(1)
        if busy:
            task = d.hear(TASK)
            await until(lambda: d.model.asked)
        else:
            h.voice.player.playing = True
        await d.say(said)
        await until(lambda: ended)
        if busy:
            await until(lambda: task.done() and d.idle, 1, "free again")
        h.recorder.on = False
    run(go())


@pytest.mark.parametrize("said", ["Đúng rồi, dừng lại ngay cho tôi nhờ một chút", "Làm ơn đừng gửi cái mail đó cho anh Nam nhé"])
def test_it_stops_before_the_sentence_is_over(desk, said):
    async def go():
        d, _ = await at_work(desk)
        await d.say(said, seconds=2.5, over=False)
        assert d.host.ears.recording
        await until(lambda: d.model.let_go == 1 and d.held == [], 0.5, "stopped while still talking")
        assert not d.host.todo
    run(go())


def test_the_second_recogniser_stops_her_before_the_sentence_is_over(desk):
    """In the first short silence, not only when it is sure that the user has finished."""
    async def go():
        d, _ = await at_work(desk)
        d.host.ears.END_SILENCE, d.host.ears.patience = 10 ** 6, lambda text: 10 ** 6
        waiting = asyncio.ensure_future(d.say("Dùng lại.", "dừng lại"))
        await until(lambda: d.model.let_go == 1, 1, "stopped")
        assert d.host.ears.recording
        waiting.cancel()
    run(go())


@pytest.mark.parametrize("said,hushed", [("Đừng đọc nữa.", True), ("Dừng lại.", True), ("Ok, đừng nói nữa.", True), ("Đúng rồi.", False), ("Dùng cái này.", False)])
def test_it_silences_a_long_answer(desk, said, hushed):
    """The model finished writing it ten seconds ago; it is still being read aloud."""
    async def go():
        d, cut = desk(), []
        h = d.host
        h.last_reply, h.replied_at = "Một bài rất dài.", time.perf_counter() - 10
        h.voice.player.playing = h.voice.speaking = True
        h.voice.player.clear = lambda: cut.append(1)
        await d.say(said)
        await quiet()
        assert bool(cut) is hushed
    run(go())


def test_it_empties_a_queue_that_nobody_works_on_yet(desk):
    async def go():
        d = desk()
        d.host.todo.append(Ask(WAITING))
        await d.say("Đừng xoá.")
        await quiet()
        assert not d.host.todo and d.model.asked == []
    run(go())


def test_it_ends_what_would_happen_later_by_itself(desk):
    async def go():
        d = desk()
        d.host.jobs.items[1] = {"id": 1, "kind": "watch", "title": "gửi khi render xong", "status": "running", "since": time.time(), "result": "", "acts": True}
        await d.say("Làm ơn đừng gửi.")
        await quiet()
        assert d.host.jobs.items[1]["status"] == "stopped"
    run(go())


@pytest.mark.parametrize("main,second", [("Đúng.", None), ("Đúng rồi.", None), ("Đừng.", None), ("Dừng.", None), ("Dùng.", None), ("Ừ.", "đừng"), ("Được.", "dừng"), ("Đúng.", "dừng")])
def test_none_of_them_approves_a_question(desk, main, second):
    """A misheard "dừng" must never be a yes."""
    async def go():
        d = desk(["> confirm delete the report\n> press a\n", SILENCE])
        d.hear(TASK)
        await until(lambda: d.host._confirm)
        await d.say(main, second)
        await until(lambda: not d.host._confirm)
        await quiet()
        assert d.sent == [] and not d.host._answer
        d.host.stop_all()
    run(go())


@pytest.mark.parametrize("main,second,listening", [("Được rồi nhé.", "đừng xoá nhé", True), ("Đừng nghe nữa.", None, False)])
def test_no_stays_no(desk, main, second, listening):
    """The question is still open for a moment when the words are looked at, and the request that asked it waits. They are not
    only an answer to it."""
    async def go():
        d = desk()
        d.host._confirm, d.host.working = threading.Event(), True  # nobody takes the answer away
        await d.say(main, second)
        await quiet()
        assert d.host._confirm.is_set() and d.host._answer is False and d.host.ears.on is listening
        d.host.stop_all()
    run(go())


@pytest.mark.parametrize("early", [True, False])
def test_a_stop_needs_no_name(desk, early):
    """"Only when called by name" is about answering. The rest of such a sentence is still not for her."""
    async def go():
        d, task = await at_work(desk)
        d.host.store.settings.need_name = True
        if not early:  # nothing was recognised before the sentence was over
            d.host.ears.on_partial = lambda *a: None
        await d.say("Làm ơn đừng gửi cho Nam.")
        await until(lambda: task.done() and d.idle, 1, "free again")
        await quiet()
        assert d.held == [] and not d.host.todo and len(d.model.asked) == 1
    run(go())


def test_an_early_stop_survives_an_empty_final_text(desk):
    async def go():
        d, task = await at_work(desk)
        d.host._on_partial("đừng")
        d.host.heard(Heard("", "", 0.2, 0.0))
        await until(lambda: task.done() and d.idle, 1, "free again")
        assert len(d.model.asked) == 1
    run(go())


@pytest.mark.parametrize("speaking", [False, True])
def test_words_that_are_dictated_are_typed(desk, speaking):
    """Also while she still says that she is ready."""
    async def go():
        d = desk()
        d.host.dictating, d.host.voice.player.playing = True, speaking
        await d.say("Đừng lo em nhé.")
        await until(lambda: d.sent[-1:] == ["-text  "] and "-text ." in d.sent)
        assert d.host.dictating and "".join(s[-1] for s in d.sent if s.startswith("+text")) == "Đừng lo em nhé. "
    run(go())


def test_with_nothing_to_stop_it_is_an_ordinary_request(desk):
    async def go():
        d = desk(["Okay. \n"])
        await d.say("Vesper ơi, đừng để máy tự ngủ nhé.")
        await until(lambda: d.said)
        assert len(d.model.asked) == 1 and "đừng để máy tự ngủ" in asked(d)[0] and d.said == ["Okay."]
    run(go())
