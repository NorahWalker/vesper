"""Without accents "dừng" (stop), "đúng" (right), "đừng" (don't), "dùng" (use) and "dựng" (edit a film) are the same letters."""

import unicodedata

import pytest
from desk import SILENCE, N, desk, quiet, run, until  # noqa: F401 - desk is a fixture

from vesper import instant

STOPS = ["dừng", "Dừng lại!", "DỪNG LẠI", "dừng ngay", "Vesper ơi, dừng lại", "đứng lại", "thôi, dừng", "thôi đừng", "dung lai", "Dung lại", "stop", "cancel"]
OTHERS = ["Đúng.", "đúng rồi", "ĐÚNG", "Đừng!", "đừng", "Dùng", "dùng lại", "dựng", "Vesper, đúng", "Dũng"]
MID_STOPS = ["dừng lại ngay đừng bấm nữa", "Dừng, đúng rồi dừng lại", "dung lai ngay", "đứng lại đi", "ok dừng lại đã", "stop clicking that", "stop, đúng rồi đó"]
MID_OTHERS = ["Đúng rồi, gửi đi", "Đừng xoá file đó", "Dùng Chrome mở trang này", "dựng video này cho tôi", "ok đúng rồi làm tiếp đi", "Vesper ơi đừng dừng lại", "Dũng ơi qua đây"]


def is_stop(cmd) -> bool:
    return cmd is not None and cmd.action == "stop"


@pytest.mark.parametrize("form", ["NFC", "NFD"])
@pytest.mark.parametrize("said,yes", [(s, True) for s in STOPS] + [(s, False) for s in OTHERS])
def test_a_whole_sentence(said, yes, form):
    said = unicodedata.normalize(form, instant.strip_name(said)[1])
    assert is_stop(instant.match(said)) is yes


@pytest.mark.parametrize("form", ["NFC", "NFD"])
@pytest.mark.parametrize("said,yes", [(s, True) for s in MID_STOPS + STOPS[:4]] + [(s, False) for s in MID_OTHERS + OTHERS])
def test_the_start_of_a_sentence(said, yes, form):
    assert is_stop(instant.early_prefix(unicodedata.normalize(form, said))) is yes


def test_quiet_and_no_longer_listening_are_still_understood():
    assert instant.match("đừng nói nữa").args == {"value": "silent"} and instant.match("đừng nghe nữa").action == "mic"


@pytest.mark.parametrize("said,yes", [("dừng", True), ("dừng gõ", True), ("đừng gõ nữa", True), ("thôi đừng viết nữa", True), ("dung viet nua", True), ("xong rồi", True),
                                      ("Đúng", False), ("Đừng", False), ("Dùng", False), ("dùng lại", False)])
def test_the_end_of_dictation(said, yes):
    assert instant.dictated(said) is yes


@pytest.mark.parametrize("form", ["NFC", "NFD"])
@pytest.mark.parametrize("said,halts,only", [
    ("Dừng", True, True), ("ĐỪNG!", True, True), ("đúng rồi, dừng lại đi", True, True), ("Không, đừng", True, True), ("Vesper ơi, làm ơn dừng lại giùm tôi", True, True),
    ("Làm ơn đừng gửi", True, False), ("sai rồi đừng gửi nữa", True, False), ("Nam ơi đừng gửi", True, False), ("Mở Chrome, rồi dừng video", True, False), ("cái này hỏng dừng lại đi", True, False),
    ("soạn xong đừng gửi nhé", True, False), ("Mày đừng gửi", True, False), ("Vespa đừng gửi", True, False), ("Đã bảo dừng rồi mà", True, False), ("Mày dừng", True, False),
    ("Tôi bảo dừng lại!", True, False), ("không dừng lại", True, True), ("vesper không dừng lại", True, True), ("Bảo nó đừng gửi", True, False), ("Ngừng lại ngay!", True, True), ("thôi ngưng", True, True),
    ("Trước khi gửi thì dừng lại.", True, False), ("khi nãy tôi nói nhầm rồi dừng lại đi", True, False), ("nghe không dừng lại", True, False), ("xoá nó dừng lại ngay", True, False),
    ("bấm nút dừng", True, False), ("video tự dừng lại", True, False), ("phát tới khi tôi nói dừng", True, False),  # false stops, which cost little: each exception has hidden a real one
    ("Đúng", False, False), ("đúng rồi", False, False), ("Dùng", False, False), ("Đúng rồi, dùng cái đó", False, False), ("dung lượng ổ C", False, False), ("Dũng", False, False),
    ("thôi", False, True), ("Cancel!", False, True), ("thôi được", False, False), ("", False, False)])
def test_a_clause_that_begins_with_stop_or_dont(said, halts, only, form):
    said = unicodedata.normalize(form, said)
    assert (instant.halts(said), instant.only_halts(said)) == (halts, only)


def test_her_name_may_stand_before_it():
    assert instant.only_halts("Bé Na, dừng lại", "Bé Na") and not instant.only_halts("Bé Na, dừng lại")


def test_typed_words_stop_as_well(desk):
    async def go():
        d = desk(["> hold shift\n", SILENCE])
        task = d.hear("soạn mail cho Nam hẹn mai gặp")
        await until(lambda: d.held)
        await d.hear("Đừng!")
        await until(lambda: d.held == [] and task.done())
        await quiet()
        assert d.model.let_go == 1 and len(d.model.asked) == 1 and d.said == []
    run(go())


@pytest.mark.parametrize("said,stops", [("Dùng Chrome mở trang này", False), ("Đúng rồi", False), ("Đừng xoá file đó", True), ("Dừng lại", True)])
def test_only_dung_as_in_stop_ends_the_work_in_mid_sentence(desk, said, stops):
    async def go():
        d = desk(["> hold shift\n", SILENCE])
        h = d.host
        h._look_early = lambda: None
        task = d.hear("soạn mail cho Nam hẹn mai gặp")
        await until(lambda: d.held)
        await d.hear("rồi mở nhạc lofi cho tôi nghe")
        h._on_partial(said)
        await quiet()
        assert (len(h.todo), d.held) == ((0, []) if stops else (1, ["shift"])) and h.stopping is stops
        h.stop_all()
        task.cancel()
    run(go())


def test_dung_can_be_dictated(desk):
    async def go():
        d = desk()
        d.host.dictating = True
        await d.hear("Đúng")
        assert d.host.dictating and "".join(s[-1] for s in d.sent if s.startswith("+text")) == "Đúng "
        await d.hear("Dừng lại")
        assert not d.host.dictating
    run(go())
