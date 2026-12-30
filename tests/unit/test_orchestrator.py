"""Orchestrator state machine and agent loop, driven entirely by fakes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from deskpilot.core.orchestrator import LoopLimits, Orchestrator
from deskpilot.core.policy import SafetyPolicy
from deskpilot.core.ports import (
    InvalidModelOutput,
    Message,
    ModelMissing,
    OllamaUnavailable,
)
from deskpilot.core.schemas import Action, Step
from deskpilot.events import (
    ActionExecuted,
    ActionProposed,
    AgentState,
    AnswerChunk,
    AnswerDone,
    ApprovalIntent,
    AudioIntent,
    Decision,
    ErrorEvent,
    EventBus,
    StateChanged,
    StopIntent,
    TaskFinished,
    TextIntent,
    TranscriptReady,
)
from deskpilot.platform.base import (
    FakeInputSink,
    FakeScreenSource,
    FakeUiTree,
    FakeWindowSource,
    PermissionDenied,
    PlatformError,
    RawFrame,
    ScreenSource,
    UiElement,
    UiSnapshot,
    WindowInfo,
)

S = AgentState


# ------------------------------------------------------------------ fakes

class FakeModel:
    """ModelClient fake. ``steps`` is a queue of Steps or exceptions for plan_step."""

    model = "fake"

    def __init__(
        self,
        *,
        transcript: str = "what is this?",
        chunks: Sequence[str] = ("Hel", "lo"),
        steps: Sequence[Step | Exception] = (),
        repeat_last: bool = False,
        stream_error: Exception | None = None,
        preload_error: Exception | None = None,
    ) -> None:
        self.transcript = transcript
        self.chunks = list(chunks)
        self.steps = list(steps)
        self.repeat_last = repeat_last
        self.stream_error = stream_error
        self.preload_error = preload_error
        self.calls: list[str] = []
        self.chat_messages: list[list[Message]] = []
        self.plan_messages: list[list[Message]] = []
        self.gate: asyncio.Event | None = None
        self.plan_started = asyncio.Event()
        self.plan_cancelled = False

    async def health(self) -> None:
        return None

    async def preload(self) -> None:
        self.calls.append("preload")
        if self.preload_error is not None:
            raise self.preload_error

    async def supports_audio(self) -> bool:
        return True

    async def embed(self, texts: Sequence[str], many: bool = False) -> list[list[float]]:
        """Not there unless a test gives ``embedder``: text -> vector."""
        embedder = getattr(self, "embedder", None)
        if embedder is None:
            raise ModelMissing("no embedding model")
        self.embedded = [*getattr(self, "embedded", []), (len(texts), many)]
        return [embedder(text) for text in texts]

    async def release_embedder(self) -> None:
        self.calls.append("release_embedder")

    async def read_page(self, png: bytes, prompt: str) -> str:
        return await self.reader(png)

    async def transcribe(self, wav: bytes, names: Sequence[str] = ()) -> str:
        self.calls.append("transcribe")
        self.names = tuple(names)
        return self.transcript

    async def complete(self, messages: list[Message], schema: dict[str, Any], voice: bool = False,
                       max_tokens: int = 300) -> str:
        self.calls.append("complete")
        self.word_messages = messages
        return getattr(self, "words", "{}")

    async def chat_stream(self, messages: list[Message], voice: bool = False,
                          temperature: float | None = None) -> AsyncIterator[str]:
        self.calls.append("chat")
        self.answered_by_voice = voice
        self.chat_messages.append(messages)
        if self.stream_error is not None:
            raise self.stream_error
        for chunk in self.chunks:
            yield chunk

    async def plan_step(self, messages: list[Message], image_size: tuple[int, int]) -> Step:
        self.calls.append("plan")
        self.plan_messages.append(messages)
        self.plan_started.set()
        if self.gate is not None:
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                self.plan_cancelled = True
                raise
        item = self._next_step()
        if isinstance(item, Exception):
            raise item
        return item

    def _next_step(self) -> Step | Exception:
        if len(self.steps) > 1 or (self.steps and not self.repeat_last):
            return self.steps.pop(0)
        if self.steps:
            return self.steps[0]
        raise AssertionError("FakeModel ran out of steps")


class ListAudit:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def write(self, record: dict[str, Any]) -> None:
        self.records.append(record)


class FailingInput(FakeInputSink):
    async def click(self, x, y, button="left", count=1):
        raise PlatformError("portal went away")


class DeniedScreen(ScreenSource):
    async def start(self) -> None:
        raise PermissionDenied("no")

    async def grab(self) -> RawFrame:
        raise PermissionDenied("screen capture denied")


class BrokenScreen(ScreenSource):
    async def start(self) -> None:
        return None

    async def grab(self) -> RawFrame:
        raise PlatformError("pipewire died")


async def no_sleep(_seconds: float) -> None:
    return None


class FakeClock:
    """Advances ``tick`` seconds on every reading."""

    def __init__(self, tick: float) -> None:
        self.now = 0.0
        self.tick = tick

    def __call__(self) -> float:
        value = self.now
        self.now += self.tick
        return value


# ---------------------------------------------------------------- helpers

def click(x: int = 100, y: int = 100, thought: str = "click it") -> Step:
    return Step(thought=thought, action=Action(type="click", x=x, y=y))


def act(kind: str, **fields: Any) -> Step:
    return Step(thought=f"do {kind}", action=Action(type=kind, **fields))


def changing_screens(count: int = 40, size: tuple[int, int] = (320, 180)) -> list[Image.Image]:
    """Alternating dark/light solid frames, so every grab differs from the previous one."""
    shades = [(30, 30, 30), (210, 210, 210)]
    return [Image.new("RGB", size, shades[i % 2]) for i in range(count)]


@dataclass
class Harness:
    orch: Orchestrator
    model: FakeModel
    audit: ListAudit
    events: list[Any] = field(default_factory=list)
    screen: ScreenSource | None = None
    sink: FakeInputSink | None = None
    _helpers: list[asyncio.Task[None]] = field(default_factory=list)

    def of(self, kind: type) -> list[Any]:
        return [e for e in self.events if isinstance(e, kind)]

    def states(self) -> list[AgentState]:
        return [e.state for e in self.of(StateChanged)]

    def finished(self) -> list[TaskFinished]:
        return self.of(TaskFinished)

    def errors(self) -> list[ErrorEvent]:
        return self.of(ErrorEvent)

    async def wait_state(self, state: AgentState) -> None:
        async with asyncio.timeout(5):
            while state not in self.states():
                await asyncio.sleep(0)

    def respond_to_approvals(self, *answers: bool) -> None:
        """Answer each AWAITING_APPROVAL state in turn through a helper task."""
        pending = list(answers)

        async def respond() -> None:
            await self.orch.handle(ApprovalIntent(pending.pop(0)))

        def on_event(event: Any) -> None:
            if isinstance(event, StateChanged) and event.state is S.AWAITING_APPROVAL and pending:
                self._helpers.append(asyncio.get_running_loop().create_task(respond()))

        self.orch._bus.subscribe(on_event)

    async def run(self, intent: Any) -> None:
        async with asyncio.timeout(10):
            await self.orch.handle(intent)
            await self.orch.wait_idle()


def make(
    *,
    model: FakeModel | None = None,
    approve_every_step: bool = True,
    screen: ScreenSource | None | str = "default",
    sink: FakeInputSink | None | str = "default",
    limits: LoopLimits | None = None,
    clock: Any = None,
    windows: Any = None,
    ui_tree: Any = None,
) -> Harness:
    bus = EventBus()
    model = model or FakeModel()
    audit = ListAudit()
    if screen == "default":
        screen = FakeScreenSource(changing_screens())
    if sink == "default":
        sink = FakeInputSink()
    kwargs: dict[str, Any] = {}
    if clock is not None:
        kwargs["clock"] = clock
    if windows is not None:
        kwargs["windows"] = windows
    if ui_tree is not None:
        kwargs["ui_tree"] = ui_tree
    orch = Orchestrator(
        bus,
        model,
        SafetyPolicy(approve_every_step=approve_every_step),
        audit,
        screen=screen,  # type: ignore[arg-type]
        input_sink=sink,  # type: ignore[arg-type]
        limits=limits or LoopLimits(),
        sleep=no_sleep,
        **kwargs,
    )
    harness = Harness(orch, model, audit, screen=screen, sink=sink)  # type: ignore[arg-type]
    bus.subscribe(harness.events.append)
    return harness


def agent(text: str = "do the thing") -> TextIntent:
    return TextIntent(text, mode="agent")


# ------------------------------------------------------------- ask mode

async def test_ask_streams_chunks_then_answer_done_and_states():
    h = make()
    await h.run(TextIntent("what is this?"))

    assert [c.text for c in h.of(AnswerChunk)] == ["Hel", "lo"]
    assert h.of(AnswerDone) == [AnswerDone("Hello")]
    assert h.states() == [S.THINKING, S.ANSWERING, S.IDLE]
    assert h.finished() == []
    assert h.orch.state is S.IDLE
    # the screenshot was attached to the final user message
    assert h.model.chat_messages[0][-1]["images"]


async def test_ask_without_screen_is_text_only():
    h = make(screen=None)
    await h.run(TextIntent("hi"))

    messages = h.model.chat_messages[0]
    assert all("images" not in m for m in messages)
    assert h.of(AnswerDone) == [AnswerDone("Hello")]
    assert h.errors() == []


async def test_ask_survives_capture_failure():
    h = make(screen=BrokenScreen())
    await h.run(TextIntent("hi"))

    assert all("images" not in m for m in h.model.chat_messages[0])
    assert h.of(AnswerDone) == [AnswerDone("Hello")]


async def test_ask_history_is_text_only_while_the_screen_stays_the_same():
    h = make(screen=FakeScreenSource(changing_screens()[:1]))
    await h.run(TextIntent("first"))
    await h.run(TextIntent("second"))

    messages = h.model.chat_messages[1]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[1]["content"] == "first"
    assert messages[2]["content"] == "Hello"
    assert all("images" not in m for m in messages[:-1])
    assert messages[-1]["images"]


async def test_voice_transcribes_before_chat():
    h = make(model=FakeModel(transcript="what is this error?"))
    await h.run(AudioIntent(b"RIFFfake"))

    assert h.model.calls == ["transcribe", "chat"]
    assert h.of(TranscriptReady) == [TranscriptReady("what is this error?")]
    assert h.of(AnswerDone) == [AnswerDone("Hello")]
    assert h.states() == [S.THINKING, S.ANSWERING, S.IDLE]
    # the transcript is what was asked
    assert "what is this error?" in h.model.chat_messages[0][-1]["content"]


async def test_voice_empty_transcript_is_an_error():
    h = make(model=FakeModel(transcript="   "))
    await h.run(AudioIntent(b"RIFFfake"))

    assert h.model.calls == ["transcribe"]
    assert h.errors() == [ErrorEvent("other", "could not understand the audio / لم أفهم التسجيل")]
    assert [f.reason for f in h.finished()] == ["error"]
    assert h.of(TranscriptReady) == []
    assert h.orch.state is S.IDLE


async def test_voice_in_agent_mode_uses_transcript_as_goal():
    h = make(model=FakeModel(transcript="open firefox", steps=[act("done", text="ok")]))
    await h.run(AudioIntent(b"RIFFfake", mode="agent"))

    assert h.model.calls == ["transcribe", "plan"]
    assert "Goal: open firefox" in h.model.plan_messages[0][-1]["content"]


# ------------------------------------------------------------ agent: approval

async def test_agent_click_with_approval_executes_at_logical_coords():
    screen = FakeScreenSource(changing_screens(10, size=(2880, 1620)), logical_size=(1920, 1080))
    model = FakeModel(steps=[click(640, 360), act("done", text="finished")])
    h = make(model=model, screen=screen)
    h.respond_to_approvals(True)

    await h.run(agent("click the thing"))

    # the model was told the sent image is 1280x720
    assert "1280x720" in model.plan_messages[0][-1]["content"]
    assert h.sink.calls == [("click", 960, 540, "left", 1)]
    proposed = h.of(ActionProposed)[0]
    assert proposed.decision is Decision.CONFIRM
    assert proposed.screen_xy == (960, 540)
    assert [e.ok for e in h.of(ActionExecuted)] == [True]
    assert h.finished() == [TaskFinished("done", "finished")]
    assert S.AWAITING_APPROVAL in h.states() and S.ACTING in h.states() and S.VERIFYING in h.states()
    assert h.orch.state is S.IDLE


async def test_agent_rejection_finishes_rejected_without_input():
    h = make(model=FakeModel(steps=[click()]))
    h.respond_to_approvals(False)

    await h.run(agent())

    assert h.sink.calls == []
    assert h.finished() == [TaskFinished("rejected", "Step rejected")]
    assert h.orch.state is S.IDLE
    assert [r["event"] for r in h.audit.records] == ["proposed", "rejected", "finished"]


async def test_agent_deny_never_touches_input():
    step = act("type", text="sudo rm -rf /")
    h = make(model=FakeModel(steps=[step]))

    await h.run(agent())

    assert h.sink.calls == []
    assert S.AWAITING_APPROVAL not in h.states()
    [finish] = h.finished()
    assert finish.reason == "ask_user"
    assert "I can't do this step myself" in finish.summary
    assert h.of(ActionProposed)[0].decision is Decision.DENY


async def test_agent_auto_path_executes_without_waiting():
    model = FakeModel(steps=[click(160, 90), act("type", text="hello"), act("done")])
    h = make(model=model, approve_every_step=False)

    await h.run(agent())

    assert S.AWAITING_APPROVAL not in h.states()
    assert h.sink.calls == [("click", 160, 90, "left", 1), ("type", "hello")]
    assert h.finished() == [TaskFinished("done", "Done")]


async def test_agent_executes_every_action_type():
    steps = [
        act("double_click", x=32, y=18),
        act("right_click", x=32, y=18),
        act("key", keys="ctrl+l"),
        act("scroll", direction="up"),
        act("scroll"),
        act("open_app", app="firefox"),
        act("wait"),
        act("done"),
    ]
    h = make(model=FakeModel(steps=steps), approve_every_step=False)

    await h.run(agent())

    assert h.sink.calls == [
        ("click", 32, 18, "left", 2),
        ("click", 32, 18, "right", 1),
        ("key", "ctrl+l"),
        ("scroll", "up"),
        ("scroll", "down"),
        ("open_app", "firefox"),
    ]
    assert h.finished() == [TaskFinished("done", "Done")]


# ---------------------------------------------------------- agent: terminals

async def test_agent_done_terminal():
    h = make(model=FakeModel(steps=[act("done", text="All set")]))
    await h.run(agent())
    assert h.finished() == [TaskFinished("done", "All set")]
    assert h.of(ActionProposed) == []


async def test_agent_answer_terminal_publishes_answer_done():
    h = make(model=FakeModel(steps=[act("answer", text="It is 42")]))
    await h.run(agent())
    assert h.of(AnswerDone) == [AnswerDone("It is 42")]
    assert h.finished() == [TaskFinished("done", "It is 42")]


async def test_agent_ask_user_terminal():
    h = make(model=FakeModel(steps=[act("ask_user", text="Which account?")]))
    await h.run(agent())
    assert h.finished() == [TaskFinished("ask_user", "Which account?")]
    assert h.sink.calls == []


async def test_agent_invalid_model_output():
    h = make(model=FakeModel(steps=[InvalidModelOutput("bad json")]))
    await h.run(agent())
    assert h.errors() == [ErrorEvent("model_output", "bad json")]
    assert h.finished() == [TaskFinished("ask_user", "The model did not return a valid step / لم يقترح الموديل خطوة صالحة")]
    assert h.orch.state is S.IDLE


# ------------------------------------------------------------- agent: limits

async def test_agent_step_limit():
    model = FakeModel(steps=[click(10, 10)], repeat_last=True)
    h = make(model=model, approve_every_step=False, limits=LoopLimits(max_steps=2))

    await h.run(agent())

    assert len(h.sink.calls) == 2
    assert h.finished() == [TaskFinished("limit", "step limit reached")]
    assert h.orch.state is S.IDLE


async def test_agent_time_limit_with_fake_clock():
    model = FakeModel(steps=[click(10, 10)], repeat_last=True)
    # started=0, step1 check=100, step2 check=200, step3 check=300 > 250
    h = make(
        model=model,
        approve_every_step=False,
        limits=LoopLimits(max_seconds=250),
        clock=FakeClock(tick=100),
    )

    await h.run(agent())

    assert len(h.sink.calls) == 2
    assert h.finished() == [TaskFinished("limit", "time limit reached")]


async def test_agent_unchanged_screen_asks_user_after_retries():
    screen = FakeScreenSource([Image.new("RGB", (320, 180), (50, 50, 50))])
    model = FakeModel(steps=[click(10, 10)], repeat_last=True)
    h = make(
        model=model,
        screen=screen,
        approve_every_step=False,
        limits=LoopLimits(verify_retries=2),
    )

    await h.run(agent())

    assert len(h.sink.calls) == 3  # verify_retries + 1 unchanged steps
    assert h.finished() == [TaskFinished("ask_user", "The screen did not change after the action")]
    # the model was told about the unchanged screen in its history
    history = model.plan_messages[-1][-1]["content"]
    assert "the screen did not change" in history


async def test_agent_wait_and_scroll_are_not_checked_for_screen_change():
    screen = FakeScreenSource([Image.new("RGB", (320, 180), (50, 50, 50))])
    steps = [act("wait")] * 5 + [act("done")]
    h = make(model=FakeModel(steps=steps), screen=screen, approve_every_step=False)
    await h.run(agent())
    assert h.finished() == [TaskFinished("done", "Done")]


async def test_agent_three_input_failures_finish_with_error():
    sink = FailingInput()
    model = FakeModel(steps=[click(10, 10)], repeat_last=True)
    h = make(model=model, sink=sink, approve_every_step=False)

    await h.run(agent())

    executed = h.of(ActionExecuted)
    assert [e.ok for e in executed] == [False, False, False]
    assert "portal went away" in executed[0].detail
    assert h.finished() == [TaskFinished("error", "too many failed steps")]
    assert len(model.plan_messages) == 3
    # failures are shown to the model on the next step
    assert "failed: portal went away" in model.plan_messages[-1][-1]["content"]


async def test_agent_failure_counter_resets_after_success():
    class FlakyInput(FakeInputSink):
        def __init__(self) -> None:
            super().__init__()
            self.fail_next = [True, True, False, True, True, False]

        async def click(self, x, y, button="left", count=1):
            if self.fail_next.pop(0):
                raise OSError("flaky")
            await super().click(x, y, button, count)

    steps = [click(10, 10)] * 6 + [act("done")]
    h = make(model=FakeModel(steps=steps), sink=FlakyInput(), approve_every_step=False)
    await h.run(agent())
    assert h.finished() == [TaskFinished("done", "Done")]


# -------------------------------------------------------------- kill switch

async def test_kill_switch_during_approval():
    h = make(model=FakeModel(steps=[click()]))
    await h.orch.handle(agent())
    await h.wait_state(S.AWAITING_APPROVAL)

    await h.orch.handle(StopIntent())

    assert h.sink.calls == []
    assert h.finished() == [TaskFinished("stopped", "Stopped")]
    assert h.orch.state is S.IDLE
    assert h.states()[-1] is S.IDLE
    await h.orch.wait_idle()
    assert len(h.finished()) == 1


async def test_kill_switch_cancels_slow_plan():
    model = FakeModel(steps=[click()])
    model.gate = asyncio.Event()  # never set: plan_step hangs
    h = make(model=model)
    await h.orch.handle(agent())
    async with asyncio.timeout(5):
        await model.plan_started.wait()

    await h.orch.stop()

    assert model.plan_cancelled
    assert h.finished() == [TaskFinished("stopped", "Stopped")]
    assert h.orch.state is S.IDLE
    assert h.sink.calls == []


async def test_stop_when_idle_is_harmless():
    h = make()
    await h.orch.handle(StopIntent())
    assert h.orch.state is S.IDLE
    assert h.finished() == []


async def test_stop_immediately_after_start_still_finishes_once():
    h = make()
    await h.orch.handle(TextIntent("hi"))
    await h.orch.stop()  # the task has not had a chance to run yet
    assert h.finished() == [TaskFinished("stopped", "Stopped")]
    assert h.orch.state is S.IDLE


async def test_new_task_can_start_after_stop():
    model = FakeModel(steps=[click()])
    model.gate = asyncio.Event()
    h = make(model=model)
    await h.orch.handle(agent())
    await model.plan_started.wait()
    await h.orch.stop()

    await h.run(TextIntent("hello"))
    assert h.of(AnswerDone) == [AnswerDone("Hello")]


async def test_approval_without_pending_request_is_ignored():
    h = make()
    await h.orch.handle(ApprovalIntent(True))
    assert h.events == []


# ------------------------------------------------------------------- busy

async def test_busy_rejection():
    model = FakeModel(steps=[act("done")])
    model.gate = asyncio.Event()
    h = make(model=model)
    await h.orch.handle(agent())
    await model.plan_started.wait()

    await h.orch.handle(TextIntent("another"))

    [error] = h.errors()
    assert error.kind == "other" and error.message.startswith("busy")
    assert model.calls.count("plan") == 1 and "chat" not in model.calls

    model.gate.set()
    await h.orch.wait_idle()
    assert h.finished() == [TaskFinished("done", "Done")]


# ------------------------------------------------------------ error mapping

async def test_ollama_unavailable_in_ask_mode():
    h = make(model=FakeModel(stream_error=OllamaUnavailable("connection refused")))
    await h.run(TextIntent("hi"))
    assert h.errors() == [ErrorEvent("ollama_down", "connection refused")]
    assert h.finished() == [TaskFinished("error", "connection refused")]
    assert h.orch.state is S.IDLE


async def test_ollama_unavailable_in_agent_mode():
    h = make(model=FakeModel(steps=[OllamaUnavailable("down")]))
    await h.run(agent())
    assert h.errors() == [ErrorEvent("ollama_down", "down")]
    assert h.finished() == [TaskFinished("error", "down")]


async def test_model_missing_maps_to_model_missing():
    h = make(model=FakeModel(steps=[ModelMissing("ollama pull x")]))
    await h.run(agent())
    assert h.errors() == [ErrorEvent("model_missing", "ollama pull x")]


async def test_permission_denied_maps_to_portal_denied():
    h = make(screen=DeniedScreen())
    await h.run(agent())
    assert [e.kind for e in h.errors()] == ["portal_denied"]
    assert [f.reason for f in h.finished()] == ["error"]


async def test_other_platform_error_maps_to_other():
    h = make(screen=BrokenScreen())
    await h.run(agent())
    assert [e.kind for e in h.errors()] == ["other"]
    assert [f.reason for f in h.finished()] == ["error"]


async def test_unexpected_exception_still_ends_idle():
    h = make(model=FakeModel(steps=[RuntimeError("boom")]))
    await h.run(agent())
    assert [e.kind for e in h.errors()] == ["other"]
    assert [f.reason for f in h.finished()] == ["error"]
    assert h.orch.state is S.IDLE


async def test_agent_without_input_sink_is_portal_denied():
    h = make(sink=None)
    await h.run(agent())
    assert h.errors() == [ErrorEvent("portal_denied", "Agent mode needs screen capture and input permission / التحكم بالجهاز يحتاج إذن رؤية الشاشة والتحكم بها")]
    assert [f.reason for f in h.finished()] == ["error"]
    assert h.model.calls == []


async def test_agent_without_screen_is_portal_denied():
    h = make(screen=None)
    await h.run(agent())
    assert [e.kind for e in h.errors()] == ["portal_denied"]


async def test_preload_maps_errors_and_never_raises():
    h = make(model=FakeModel(preload_error=OllamaUnavailable("down")))
    await h.orch.preload()
    assert h.errors() == [ErrorEvent("ollama_down", "down")]

    ok = make()
    await ok.orch.preload()
    assert ok.errors() == [] and ok.model.calls == ["preload"]


# --------------------------------------------------------------------- audit

async def test_audit_records_have_decision_and_no_images():
    model = FakeModel(steps=[click(160, 90), act("done", text="fin")])
    h = make(model=model)
    h.respond_to_approvals(True)

    await h.run(agent("my goal"))

    records = h.audit.records
    assert [r["event"] for r in records] == ["proposed", "executed", "finished"]
    proposed = records[0]
    assert proposed["goal"] == "my goal"
    assert proposed["n"] == 1
    assert proposed["action"] == {"type": "click", "x": 160, "y": 90}
    assert proposed["decision"] == "confirm"
    assert proposed["thought"] and proposed["reason"]
    assert records[1]["ok"] is True
    assert records[2] == {"event": "finished", "reason": "done", "summary": "fin"}

    dumped = json.dumps(records)
    assert "images" not in dumped
    assert "iVBOR" not in dumped  # base64 PNG header


async def test_agent_prompts_carry_text_history_and_one_image():
    model = FakeModel(steps=[click(10, 10), click(20, 20), act("done")])
    h = make(model=model, approve_every_step=False)

    await h.run(agent("go"))

    assert len(model.plan_messages) == 3
    for messages in model.plan_messages:
        assert "images" not in messages[0]
        assert len(messages[-1]["images"]) == 1
    second = model.plan_messages[1][-1]["content"]
    assert "1. click x=10 y=10" in second and "→ ok" in second
    assert "Previous steps: none" in model.plan_messages[0][-1]["content"]


async def test_verify_frame_is_reused_for_next_observation():
    """Each step grabs exactly one frame to observe (first) plus one to verify."""

    class CountingScreen(FakeScreenSource):
        grabs = 0

        async def grab(self):
            type(self).grabs += 1
            return await super().grab()

    screen = CountingScreen(changing_screens())
    model = FakeModel(steps=[click(10, 10), click(20, 20), act("done")])
    h = make(model=model, screen=screen, approve_every_step=False)

    await h.run(agent())

    # observe(1) + verify(2) for two actions, terminal step reuses the last verify frame
    assert CountingScreen.grabs == 1 + 2


async def test_agent_type_with_point_clicks_the_field_first():
    screen = FakeScreenSource(changing_screens(10, size=(2880, 1620)), logical_size=(1920, 1080))
    model = FakeModel(steps=[act("type", text="weather in Baghdad", x=640, y=360), act("done", text="ok")])
    h = make(model=model, screen=screen)
    h.respond_to_approvals(True)

    await h.run(agent("search"))

    assert h.sink.calls == [("click", 960, 540, "left", 1), ("type", "weather in Baghdad")]


# ------------------------------------------- live-desktop safeguards (review fixes)

async def test_popup_hidden_around_each_action():
    calls: list[str] = []
    h = make(model=FakeModel(steps=[click(), act("done", text="ok")]), approve_every_step=False)

    async def before() -> None:
        calls.append("hide")

    async def after() -> None:
        calls.append("show")

    h.orch._before_act, h.orch._after_act = before, after
    original_click = h.sink.click

    async def recording_click(*args, **kwargs):
        calls.append("click")
        await original_click(*args, **kwargs)

    h.sink.click = recording_click  # type: ignore[method-assign]
    await h.run(agent())

    assert calls == ["hide", "click", "show"]


async def test_click_under_own_window_is_refused():
    from deskpilot.platform.base import Rect

    h = make(model=FakeModel(steps=[click(100, 100)] * 3), approve_every_step=False)
    h.orch._exclusion = lambda: [Rect(50, 50, 200, 200)]  # covers logical (100, 100)

    await h.run(agent())

    assert h.sink.calls == []
    assert all(not e.ok and "DeskPilot window" in e.detail for e in h.of(ActionExecuted))
    assert h.finished()[-1].reason == "error"


async def test_agent_requests_platform_lazily():
    h = make(model=FakeModel(steps=[act("done", text="ok")]), screen=None, sink=None)
    screen, sink = FakeScreenSource(changing_screens()), FakeInputSink()

    async def ensure() -> None:
        h.orch.attach_platform(screen, sink)

    h.orch._ensure_platform = ensure
    await h.run(agent())

    assert h.finished() == [TaskFinished("done", "ok")]


async def test_proposal_carries_a_marked_preview_png():
    h = make(model=FakeModel(steps=[click(), act("done", text="ok")]))
    h.respond_to_approvals(True)

    await h.run(agent())

    png = h.of(ActionProposed)[0].preview_png
    assert png is not None and png.startswith(b"\x89PNG")


# ------------------------------------- policy context from the text under the point

class ReadingModel(FakeModel):
    def __init__(self, target: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.target = target
        self.read_calls = 0

    async def read_target(self, marked_png: bytes) -> str:
        assert marked_png.startswith(b"\x89PNG")
        self.read_calls += 1
        return self.target


async def test_risky_button_text_requires_approval_even_without_every_step():
    model = ReadingModel("Send", steps=[click(), act("done", text="ok")])
    h = make(model=model, approve_every_step=False)
    h.respond_to_approvals(False)

    await h.run(agent())

    proposed = h.of(ActionProposed)[0]
    assert proposed.decision is Decision.CONFIRM and "send" in proposed.reason.lower()
    assert h.sink.calls == [] and model.read_calls == 1
    assert h.audit.records[0]["target_text"] == "Send"


async def test_typing_into_password_field_is_denied():
    model = ReadingModel("password field: Password", steps=[act("type", text="hunter2", x=50, y=50)])
    h = make(model=model, approve_every_step=False)

    await h.run(agent())

    assert h.of(ActionProposed)[0].decision is Decision.DENY
    assert h.sink.calls == [] and h.finished()[-1].reason == "ask_user"


async def test_agent_open_app_waits_for_the_window_before_judging():
    """A slow app start (screen changes only on the 4th look) is not 'unchanged'."""
    grey = Image.new("RGB", (320, 180), (50, 50, 50))
    white = Image.new("RGB", (320, 180), (250, 250, 250))

    class SlowAppScreen(FakeScreenSource):
        def __init__(self) -> None:
            super().__init__([grey])
            self.looks = 0

        async def grab(self):  # type: ignore[override]
            self.looks += 1
            raw = await super().grab()
            if self.looks >= 5:  # observe + 3 unchanged looks, then the window appears
                raw.image = white
            return raw

    steps = [act("open_app", app="calculator"), act("done")]
    model = FakeModel(steps=steps)
    h = make(model=model, screen=SlowAppScreen(), approve_every_step=False)
    await h.run(agent())
    assert h.finished() == [TaskFinished("done", "Done")]
    assert "the screen did not change" not in model.plan_messages[-1][-1]["content"]


async def test_agent_denies_input_inside_a_settings_window():
    from deskpilot.platform.base import FakeWindowSource, WindowInfo

    windows = FakeWindowSource(WindowInfo("gnome-control-center", "Wi-Fi"))
    h = make(model=FakeModel(steps=[click()]), windows=windows)

    await h.run(agent())

    assert h.sink.calls == []
    assert h.of(ActionProposed)[0].decision is Decision.DENY
    assert h.audit.records[0]["window"] == "gnome-control-center: Wi-Fi"


async def test_agent_window_source_failure_falls_back_to_unknown_window():
    from deskpilot.platform.base import WindowSource

    class Broken(WindowSource):
        async def active_window(self):
            raise RuntimeError("at-spi bus gone")

    h = make(model=FakeModel(steps=[click()]), windows=Broken())
    h.respond_to_approvals(False)
    await h.run(agent())
    assert h.of(ActionProposed)[0].decision is Decision.CONFIRM


# ----------------------------------------------------- UI elements (AT-SPI)

def calc_ui(app: str = "gnome-calculator") -> UiSnapshot:
    def el(n: int, role: str, name: str, **kw: Any) -> UiElement:
        return UiElement(n, role, name, app, 42, (0, n), **kw)
    return UiSnapshot(app, "Calculator", (
        el(1, "text", "", editable=True, text=""),
        el(2, "button", "7", actions=("click",)),
        el(3, "button", "Delete all", actions=("click",)),
        el(4, "password text", "Password", editable=True),
    ))


async def test_agent_prompt_lists_ui_elements_and_press_runs_on_the_tree():
    tree = FakeUiTree(calc_ui())
    h = make(model=FakeModel(steps=[act("press", element=2), act("done", text="ok")]), ui_tree=tree)
    h.respond_to_approvals(True)
    await h.run(agent("press 7"))

    content = h.model.plan_messages[0][-1]["content"]
    assert "UI ELEMENTS" in content and '[2] button "7"' in content
    assert tree.calls == [("press", 2)]
    assert h.sink.calls == []  # no pointer input at all
    proposed = h.of(ActionProposed)[0]
    assert proposed.target == 'button "7" in gnome-calculator'
    assert proposed.preview_png is None
    assert h.finished()[-1].reason == "done"


async def test_set_text_runs_on_the_tree_and_does_not_need_a_screen_change():
    tree = FakeUiTree(calc_ui())
    still = Image.new("RGB", (320, 180), (40, 40, 40))
    h = make(
        model=FakeModel(steps=[act("set_text", element=1, text="12*3"), act("done", text="ok")]),
        ui_tree=tree, screen=FakeScreenSource([still]),
    )
    h.respond_to_approvals(True)
    await h.run(agent("enter 12*3"))

    assert tree.calls == [("set_text", 1, "12*3")]
    assert h.finished()[-1].reason == "done"


async def test_click_with_only_an_element_id_becomes_press():
    tree = FakeUiTree(calc_ui())
    h = make(model=FakeModel(steps=[act("click", element=2), act("done", text="ok")]), ui_tree=tree)
    h.respond_to_approvals(True)
    await h.run(agent())

    assert tree.calls == [("press", 2)]


async def test_unknown_element_id_is_denied():
    tree = FakeUiTree(calc_ui())
    h = make(model=FakeModel(steps=[act("press", element=99)]), ui_tree=tree)
    await h.run(agent())

    assert tree.calls == []
    assert h.of(ActionProposed)[0].decision is Decision.DENY


async def test_stale_element_counts_as_a_failed_step():
    tree = FakeUiTree(calc_ui(), fail="the window changed; the element no longer matches")
    h = make(
        model=FakeModel(steps=[act("press", element=2)], repeat_last=True),
        ui_tree=tree, approve_every_step=False,
    )
    await h.run(agent())

    failed = [e for e in h.of(ActionExecuted) if not e.ok]
    assert failed and "no longer matches" in failed[0].detail
    assert h.finished()[-1].summary == "too many failed steps"


async def test_open_app_becomes_the_hint_for_the_next_snapshot():
    tree = FakeUiTree(None)
    h = make(
        model=FakeModel(steps=[act("open_app", app="calculator"), act("done", text="ok")]),
        ui_tree=tree, approve_every_step=False,
    )
    await h.run(agent())

    assert tree.hints == [None, "calculator"]


async def test_no_tree_means_no_ui_block():
    h = make(model=FakeModel(steps=[act("done", text="ok")]), ui_tree=FakeUiTree(None))
    await h.run(agent())

    assert "UI ELEMENTS" not in h.model.plan_messages[0][-1]["content"]


async def test_settings_element_is_denied_even_when_another_window_has_focus():
    tree = FakeUiTree(calc_ui(app="gnome-control-center"))
    windows = FakeWindowSource(WindowInfo("org.gnome.TextEditor", "notes"))
    h = make(model=FakeModel(steps=[act("press", element=2)]), ui_tree=tree, windows=windows)
    await h.run(agent())

    assert h.of(ActionProposed)[0].decision is Decision.DENY
    assert tree.calls == []


async def test_type_on_an_empty_field_becomes_set_text_but_not_on_a_filled_one():
    filled = UiSnapshot("gedit", "doc", (UiElement(1, "text", "", "gedit", 5, (0,), editable=True, text="my notes"),))
    tree = FakeUiTree(calc_ui())
    h = make(model=FakeModel(steps=[act("type", element=1, text="12"), act("done", text="ok")]), ui_tree=tree)
    h.respond_to_approvals(True)
    await h.run(agent())
    assert tree.calls == [("set_text", 1, "12")]

    tree = FakeUiTree(filled)
    h = make(model=FakeModel(steps=[act("type", element=1, text="x"), act("done", text="ok")]), ui_tree=tree)
    h.respond_to_approvals(True)
    await h.run(agent())
    assert tree.calls == []  # stays a plain type (insert), never a silent replace
    assert h.sink.calls == [("type", "x")]


async def test_set_text_card_shows_what_it_replaces():
    filled = UiSnapshot("app", "w", (UiElement(1, "text", "Title", "app", 5, (0,), editable=True, text="Old title"),))
    h = make(model=FakeModel(steps=[act("set_text", element=1, text="New")]), ui_tree=FakeUiTree(filled),
             approve_every_step=False)
    h.respond_to_approvals(False)
    await h.run(agent())

    proposed = h.of(ActionProposed)[0]
    assert proposed.decision is Decision.CONFIRM
    assert proposed.target == 'text "Title" in app (replaces "Old title")'


async def test_window_hint_is_used_for_the_first_snapshot():
    tree = FakeUiTree(None)
    h = make(model=FakeModel(steps=[act("done", text="ok")]), ui_tree=tree)
    h.orch.set_window_hint("org.gnome.TextEditor")
    await h.run(agent())

    assert tree.hints == ["org.gnome.TextEditor"]


async def test_ask_sends_front_window_text_with_the_screenshot():
    from deskpilot.platform.base import FakeUiTree, WindowNode, WindowText

    tree = FakeUiTree()
    tree.window_text = WindowText("editor", "notes", (WindowNode("text", text="exact words"),))
    h = make(model=FakeModel(), ui_tree=tree)
    h.orch.set_window_hint("editor")
    await h.run(TextIntent("what is this?"))
    assert "exact words" in h.model.chat_messages[0][-1]["content"]
    assert tree.hints == ["editor"]


# ------------------------------------------------------------------ what a step would really reach

async def proposed(step: Step, **kw: Any) -> ActionProposed:
    h = make(model=FakeModel(steps=[step]), **kw)
    h.orch.set_window_hint("gnome-control-center", "Users")
    await h.orch.handle(TextIntent("go", mode="agent"))
    while not h.of(ActionProposed):
        await asyncio.sleep(0)
    await h.orch.stop()
    return h.of(ActionProposed)[0]


async def test_while_the_popup_has_focus_the_window_behind_it_is_judged():
    step = Step(thought="t", action=Action(type="key", keys="Return"))
    for own in ("mutter-x11-frames", "DeskPilot"):
        event = await proposed(step, windows=FakeWindowSource(WindowInfo(own, "")))
        assert event.decision is Decision.DENY and "gnome-control-center" in event.reason
    event = await proposed(step, windows=FakeWindowSource(WindowInfo("gedit", "a.txt")))
    assert event.decision is Decision.CONFIRM


async def test_open_app_is_judged_by_the_resolved_application():
    class Localized(FakeInputSink):
        def app_id(self, app: str) -> str | None:
            return {"الإعدادات": "org.gnome.Settings"}.get(app)

    step = Step(thought="t", action=Action(type="open_app", app="الإعدادات"))
    assert (await proposed(step, sink=Localized())).decision is Decision.DENY
