"""Questions from a linked phone: apart from the desktop's chat, and never about its screen."""

from __future__ import annotations

import asyncio
import base64
import io
import struct
import zlib

import pytest
from PIL import Image

from deskpilot.core.formulas import readable
from deskpilot.core.phone import BadPhoto, PhoneEvent, PhoneQuestion, build_phone_messages, open_photo
from deskpilot.core.ports import ModelMissing, OllamaUnavailable
from deskpilot.events import AnswerDone, ErrorEvent, PhoneActivity, StopIntent, TextIntent
from tests.unit.test_documents import added, core
from tests.unit.test_orchestrator import FakeModel, make
from tests.unit.test_voice import silence, tone, wav


class SlowModel(FakeModel):
    """Writes one word, then waits for ``go``."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.started, self.go, self.cancelled = asyncio.Event(), asyncio.Event(), False

    async def chat_stream(self, messages, voice=False, temperature=None):
        self.chat_messages.append(messages)
        yield "Hel"
        self.started.set()
        try:
            await self.go.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        yield "lo"


async def ask(h, text="what is this?", **kw) -> list[PhoneEvent]:
    told: list[PhoneEvent] = []
    async with asyncio.timeout(10):
        await h.orch.ask_from_phone(PhoneQuestion(text, **kw), told.append)
    return told


def types(told):
    return [event.type for event in told]


def picture(size=(400, 300), kind="JPEG", orientation=0) -> bytes:
    out = io.BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    Image.new("RGB", size, (200, 180, 90)).save(out, kind, exif=exif)
    return out.getvalue()


def huge_png() -> bytes:
    """A few bytes that claim to be 60000x60000 pixels."""
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


# ---------------------------------------------------------------- apart from the desktop

async def test_a_phone_question_never_looks_at_the_screen():
    h = make()
    grabs = []
    grab = h.screen.grab
    h.screen.grab = lambda: grabs.append(1) or grab()
    await ask(h, "what is on my screen?")
    assert grabs == []
    assert all("images" not in message for message in h.model.chat_messages[0])
    assert h.events == [PhoneActivity(True), PhoneActivity(False)]


async def test_the_phone_gets_the_answer_in_parts():
    told = await ask(make())
    assert types(told) == ["thinking", "chunk", "chunk", "done"]
    assert [event.text for event in told[1:]] == ["Hel", "lo", "Hello"]


async def test_the_phone_hears_only_its_own_answer():
    h = make()
    told = await ask(h)
    before = len(told)
    await h.run(TextIntent("a secret of the desktop"))
    assert h.of(AnswerDone) and len(told) == before


async def test_formulas_are_readable_in_the_whole_answer():
    chunks = ("It is $\\frac{1}", "{2}$ of $x^2$.")
    told = await ask(make(model=FakeModel(chunks=chunks)))
    assert told[-1].text == readable("".join(chunks)) != "".join(chunks)


async def test_the_chats_stay_apart():
    h = make(model=FakeModel(chunks=("PHONE-ANSWER",)))
    await ask(h, "PHONE-QUESTION")
    h.model.chunks = ["DESK-ANSWER"]
    await h.run(TextIntent("DESK-QUESTION"))
    assert "PHONE" not in str(h.model.chat_messages[1])
    await ask(h, "again", history=tuple((f"q{n}", f"a{n}") for n in range(9)))
    sent = str(h.model.chat_messages[2])
    assert "DESK" not in sent and "q2" not in sent and "q3" in sent and "a8" in sent


async def test_the_audit_gets_nothing_from_a_phone():
    h = make(model=FakeModel(stream_error=OllamaUnavailable("down")))
    await ask(h)
    assert h.audit.records == []


# ---------------------------------------------------------------- one at a time, and stopping

async def test_a_busy_desktop_is_told_to_the_phone_only():
    h = make(model=SlowModel())
    await h.orch.handle(TextIntent("desktop"))
    await h.model.started.wait()
    told = await ask(h)
    assert [(event.type, event.kind) for event in told] == [("error", "busy")]
    assert h.errors() == [] and h.of(PhoneActivity) == []
    await h.orch.stop_phone()  # not the phone's to stop
    h.model.go.set()
    await h.orch.wait_idle()
    assert h.of(AnswerDone) == [AnswerDone("Hello")]


async def test_a_busy_phone_is_told_to_the_desktop_only():
    h = make(model=SlowModel())
    told: list[PhoneEvent] = []
    asking = asyncio.create_task(h.orch.ask_from_phone(PhoneQuestion("phone"), told.append))
    await h.model.started.wait()
    await h.orch.handle(TextIntent("desktop"))
    assert [type(event) for event in h.events] == [PhoneActivity, ErrorEvent]
    h.model.go.set()
    await asking
    assert types(told) == ["thinking", "chunk", "chunk", "done"]


@pytest.mark.parametrize("stop", [lambda orch: orch.handle(StopIntent()), lambda orch: orch.stop_phone()])
@pytest.mark.parametrize("early", [False, True])
async def test_a_phone_question_can_be_stopped(stop, early):
    h = make(model=SlowModel())
    told: list[PhoneEvent] = []
    asking = asyncio.create_task(h.orch.ask_from_phone(PhoneQuestion("phone"), told.append))
    await (asyncio.sleep(0) if early else h.model.started.wait())
    await stop(h.orch)
    await asking
    assert (told[-1].type, told[-1].kind) == ("error", "stopped")
    assert h.events == [PhoneActivity(True), PhoneActivity(False)]


async def test_cancelling_the_caller_stops_the_question():
    h = make(model=SlowModel())
    asking = asyncio.create_task(h.orch.ask_from_phone(PhoneQuestion("phone"), lambda event: None))
    await h.model.started.wait()
    asking.cancel()
    await asyncio.gather(asking, return_exceptions=True)
    assert asking.cancelled() and h.model.cancelled
    assert h.events[-1] == PhoneActivity(False)
    h.model.go.set()
    await h.run(TextIntent("the desktop can ask"))
    assert h.of(AnswerDone)


@pytest.mark.parametrize("error,kind", [(OllamaUnavailable("down"), "ollama_down"), (ModelMissing("gone"), "model_missing"),
                                        (RuntimeError("odd"), "other")])
async def test_failures_have_a_kind(error, kind):
    told = await ask(make(model=FakeModel(stream_error=error)))
    assert (told[-1].type, told[-1].kind) == ("error", kind) and str(error) in told[-1].text


# ---------------------------------------------------------------- documents and voice

async def test_documents_answer_with_sources(tmp_path):
    h = core()
    (tmp_path / "rules.txt").write_text("Records are kept seven years.")
    await added(h, tmp_path / "rules.txt")
    assert h.orch.document_names() == ("rules.txt",)
    told = await ask(h, "How long?", documents=True, history=(("before?", "yes"),))
    assert types(told) == ["thinking", "chunk", "chunk", "sources", "done"]
    assert told[3].sources == (("A", "rules.txt", None),)
    assert "before?" in str(h.model.chat_messages[0]) and h.orch._readings == []


async def test_without_documents_the_phone_is_told():
    told = await ask(core(), "How long?", documents=True)
    assert (told[-1].type, told[-1].kind) == ("error", "no_documents")


async def test_a_spoken_question_is_heard_first():
    h = make()
    told = await ask(h, "", wav=wav(tone(1)))
    assert types(told) == ["thinking", "heard", "chunk", "chunk", "done"]
    assert told[1].text == "what is this?" and h.model.answered_by_voice


async def test_silence_is_not_a_question():
    told = await ask(make(), "", wav=wav(silence(1)))
    assert (told[-1].type, told[-1].kind) == ("error", "no_speech")


async def test_a_recording_that_was_not_understood():
    told = await ask(make(model=FakeModel(transcript=" ")), "", wav=wav(tone(1)))
    assert (told[-1].type, told[-1].kind) == ("error", "bad_audio")


# ---------------------------------------------------------------- photos

def test_photos_stand_upright_and_are_made_smaller():
    encoded, size = open_photo(picture((4000, 3000), orientation=6))
    assert size == (1200, 1600)
    assert Image.open(io.BytesIO(base64.b64decode(encoded))).size == size


@pytest.mark.parametrize("data", [b"", b"no picture", huge_png(), picture()[:200]])
async def test_what_is_no_photo_is_refused(data):
    with pytest.raises(BadPhoto):
        open_photo(data)
    told = await ask(make(), photo=data)
    assert (told[-1].type, told[-1].kind) == ("error", "bad_photo")


async def test_a_question_about_a_photo():
    h = make()
    told = await ask(h, "How much?", photo=picture(), history=(("before?", "yes"),))
    assert told[-1].type == "done"
    messages = h.model.chat_messages[0]
    assert "photo" in messages[0]["content"] and "screenshot" not in messages[0]["content"]
    assert len(messages[-1]["images"]) == 1 and "400x300" in messages[-1]["content"]
    assert [m["content"] for m in messages[1:3]] == ["before?", "yes"]


def test_photo_messages_keep_the_question():
    messages = build_phone_messages("كم المبلغ؟", "AAAA", (10, 20), ())
    assert "كم المبلغ؟" in messages[-1]["content"] and messages[-1]["images"] == ["AAAA"]


@pytest.mark.parametrize("question", ["why?", "I leave at five"])
def test_a_question_without_a_photo_speaks_of_no_screen(question):
    messages = build_phone_messages(question, None, None, (), spoken=True)
    assert question in messages[-1]["content"]
    assert "screen" not in str(messages) and "images" not in messages[-1]
