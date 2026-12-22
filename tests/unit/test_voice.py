"""The voice path and the head start: what is heard, prepared, reused and dropped."""

import asyncio
import io
import wave

import numpy as np
import pytest
from PIL import Image
from test_orchestrator import FakeModel, make

from deskpilot.core.prompts import ASK_SPOKEN_RULE, TRANSCRIBE_PROMPT
from deskpilot.core.speech import is_prompt_echo, screen_names, trim_to_speech
from deskpilot.events import AudioIntent, ErrorEvent, PrepareIntent, StopIntent, TextIntent
from deskpilot.platform.base import FakeScreenSource, FakeUiTree, WindowNode, WindowText

RATE = 16000


def wav(samples) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(np.asarray(samples, dtype="<i2").tobytes())
    return out.getvalue()


def tone(seconds, level=4000):
    """A hum that swells and fades three times a second, the way syllables do."""
    t = np.arange(int(seconds * RATE)) / RATE
    return level * np.abs(np.sin(2 * np.pi * 1.5 * t)) * np.sin(2 * np.pi * 220 * t)


def silence(seconds):
    return np.zeros(int(seconds * RATE))


NOISE = np.random.default_rng(0)


# ---------------------------------------------------------------- speech checks

@pytest.mark.parametrize("samples", [
    silence(2), NOISE.normal(0, 40, 2 * RATE), NOISE.normal(0, 1500, 2 * RATE),
    np.concatenate([silence(1), tone(0.05), silence(1)]),  # a click
])
def test_recordings_without_speech_are_rejected(samples):
    assert trim_to_speech(wav(samples)) is None


def test_silent_ends_are_cut_but_the_speech_is_kept():
    trimmed = trim_to_speech(wav(np.concatenate([silence(2), tone(1), silence(3)])))
    with wave.open(io.BytesIO(trimmed)) as reader:
        assert 1.0 <= reader.getnframes() / RATE <= 1.6


def test_quiet_speech_over_noise_is_kept():
    background = NOISE.normal(0, 30, 3 * RATE)
    background[RATE : 2 * RATE] += tone(1, level=400)
    assert trim_to_speech(wav(background)) is not None


def test_unknown_audio_is_left_to_the_model():
    assert trim_to_speech(b"RIFFfake") == b"RIFFfake"


def test_prompt_echo_is_recognized():
    assert is_prompt_echo(TRANSCRIBE_PROMPT[:200], TRANSCRIBE_PROMPT)
    assert not is_prompt_echo("What error is shown on my screen?", TRANSCRIBE_PROMPT)


def test_screen_names_are_the_unusual_words():
    names = screen_names("Text:\nthe payments-svc failed in stock.json with KeyError on Northwind\nControls: Save.As")
    assert names == ("payments-svc", "stock.json", "KeyError", "Northwind")


# ---------------------------------------------------------------- orchestrator

class HeadStartModel(FakeModel):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.prefilled = []
        self.prefill_cancelled = False
        self.hold = None

    async def preload_voice(self):
        self.calls.append("preload_voice")

    async def prefill(self, messages, voice=False):
        self.prefill_voice = voice
        self.prefilled.append(messages)
        try:
            if self.hold is not None:
                await self.hold.wait()
        except asyncio.CancelledError:
            self.prefill_cancelled = True
            raise


def screens(*colors):
    return FakeScreenSource([Image.new("RGB", (320, 180), c) for c in colors])


def desk(*colors, text="error in payments-svc", **kw):
    ui = FakeUiTree()
    ui.window_text = WindowText("editor", "a.log", (WindowNode("text", text=text),))
    model = HeadStartModel(**kw)
    return make(model=model, screen=screens(*colors), ui_tree=ui), model, ui


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_voice_question_uses_screen_names_and_says_it_was_spoken():
    h, model, _ = desk("black", transcript="is payment s b c down?")
    await h.run(AudioIntent(wav(tone(1))))
    assert model.names == ("a.log", "payments-svc")
    assert ASK_SPOKEN_RULE in model.chat_messages[0][-1]["content"]
    assert model.answered_by_voice


async def test_silence_never_reaches_the_model():
    h, model, _ = desk("black")
    await h.run(AudioIntent(wav(silence(2))))
    assert model.calls == []
    assert h.errors() == [ErrorEvent("other", "no speech heard / لم أسمع كلاماً")]


async def test_an_echoed_prompt_is_not_asked():
    h, model, _ = desk("black", transcript=TRANSCRIBE_PROMPT)
    await h.run(AudioIntent(wav(tone(1))))
    assert model.calls == ["transcribe"] * 2 and h.errors()  # once more without the names


async def test_prepared_prompt_is_a_prefix_of_the_real_one():
    h, model, _ = desk("black", "black")
    await h.orch.handle(PrepareIntent(voice=True))
    await settle()
    assert model.prefill_voice
    await h.run(TextIntent("what failed?"))
    assert not model.answered_by_voice
    ahead, asked = model.prefilled[0], model.chat_messages[0]
    assert ahead[:-1] == asked[:-1]
    assert ahead[-1]["images"] == asked[-1]["images"]
    assert asked[-1]["content"].startswith(ahead[-1]["content"].split("Question: ")[0] + "Question: ")


async def test_preparing_leaves_no_trace_in_the_conversation():
    h, model, ui = desk("black", "white", "white")
    await h.orch.handle(PrepareIntent())
    await settle()
    ui.window_text = WindowText("viewer", "b.pdf", (WindowNode("text", text="other"),))
    await h.run(TextIntent("what is this?"))
    content = model.chat_messages[0][-1]["content"]
    assert "other" in content and "payments-svc" not in str(model.chat_messages[0])
    assert "SCREEN" not in content  # the prepared screen was never asked about


async def test_a_stale_head_start_is_cancelled_when_the_screen_changed():
    h, model, ui = desk("black", "white")
    model.hold = asyncio.Event()
    await h.orch.handle(PrepareIntent())
    await settle()
    await h.run(TextIntent("what is this?"))
    await settle()
    assert model.prefill_cancelled
    assert model.chat_messages[0][-1]["images"] != model.prefilled[0][-1]["images"]


async def test_stop_cancels_the_head_start_and_agent_mode_only_loads_the_voice():
    h, model, _ = desk("black")
    model.hold = asyncio.Event()
    await h.orch.handle(PrepareIntent(voice=True, screen=False))
    await settle()
    assert model.prefilled == [] and model.calls == ["preload_voice"]
    await h.orch.handle(PrepareIntent())
    await settle()
    await h.orch.handle(StopIntent())
    await settle()
    assert model.prefill_cancelled
