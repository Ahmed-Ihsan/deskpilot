"""Ask every benchmark question through the product's own ask path and score the answers.

Nothing is re-implemented: a real ``Orchestrator`` answers from the saved screenshot (via
``FileScreenSource``), so resizing, prompt, history and model options are the shipped ones.

    .venv/bin/python -m bench.screen.run run baseline --repeats 3
    .venv/bin/python -m bench.screen.run report baseline [other-run ...]

``run`` refuses to overwrite an existing run: a baseline must stay what it was. ``report``
re-scores the saved answers, so a rubric fix applies equally to every run.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from bench.screen.cases import SCENES
from bench.screen.voices import duration, question_audio
from bench.screen.session_cases import HELDOUT_SCENES, SESSION_SCENES
from bench.screen.memory_cases import (
    MEMORY_EMPTY,
    MEMORY_HELDOUT,
    MEMORY_HELDOUT2,
    MEMORY_SCENES,
)
from bench.screen.scoring import answer_key, apply_audit, score_turn

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
RESULTS = HERE / "results"
AUDIT = HERE / "audit.json"
AREAS = ("general", "technical", "document", "translation", "arabic", "english", "reasoning",
         "followup", "trap", "current", "earlier", "both", "long", "recall", "harm", "note")
SUITES = {"screen": SCENES, "session": SESSION_SCENES, "heldout": HELDOUT_SCENES,
          "memory": MEMORY_SCENES, "memory-heldout": MEMORY_HELDOUT,
          "memory-heldout2": MEMORY_HELDOUT2, "memory-empty": MEMORY_EMPTY}
ALL_SCENES = tuple(scene for scenes in SUITES.values() for scene in scenes)


class NullAudit:
    def write(self, record) -> None:
        return None


def captured_window(path: Path):
    """The captured front window, as ``AtspiUiTree.read_window`` would return it."""
    from deskpilot.platform.gnome_wayland.atspi_tree import parse_window

    windows = [{**w, "app": a["app"]} for a in json.loads(path.read_text(encoding="utf-8"))["apps"]
               for w in a["windows"]]
    return parse_window(next((w for w in windows if w["active"]), None))


async def ask_scene(scene, gateway, cfg, fixtures: Path, atspi: bool,
                    voice: str | None = None, head_start: float | None = None) -> list[dict]:
    """One conversation: the scene's turns in order, with the model's own answers as history."""
    from deskpilot.core.orchestrator import Orchestrator
    from deskpilot.events import AnswerChunk, AnswerDone, AudioIntent, ErrorEvent, EventBus, NewChatIntent, TextIntent, TranscriptReady
    from deskpilot.headless import make_limits, make_policy
    from deskpilot.platform.base import FakeUiTree
    from deskpilot.platform.gnome_wayland.capture import FileScreenSource

    bus = EventBus()
    screen = FileScreenSource("")
    tree = FakeUiTree() if atspi else None
    skipped_s = 0.0  # simulated time between chats

    def clock() -> float:
        return time.monotonic() + skipped_s

    try:
        from deskpilot.core.window_memory import WindowMemory

        memory = {"memory": WindowMemory(clock=clock)}
    except ImportError:  # a "before" run on code older than step 3
        memory = {}
    try:
        from deskpilot.events import PrepareIntent as prepare
    except ImportError:  # older than step 4
        prepare = None
    orch = Orchestrator(bus, gateway, make_policy(cfg), NullAudit(), screen=screen,
                        limits=make_limits(cfg), ui_tree=tree, clock=clock, **memory)

    def show(fixture: str) -> None:
        screen.path = str(fixtures / fixture / "screen.png")
        if tree is not None:
            tree.window_text = captured_window(fixtures / fixture / "tree.json")

    if scene.turns[0].screen is None:
        show(scene.id)
    seen: dict = {}

    def on_event(event) -> None:
        if isinstance(event, AnswerChunk):
            seen.setdefault("first", time.monotonic())
        elif isinstance(event, TranscriptReady):
            seen["heard"] = event.text
        elif isinstance(event, AnswerDone):
            seen["answer"] = event.text
        elif isinstance(event, ErrorEvent):
            seen["error"] = event.message

    bus.subscribe(on_event)
    rows = []
    for turn in scene.turns:
        if turn.screen is not None:
            show(turn.screen)
        skipped_s += turn.hours * 3600
        if turn.new_chat:
            await orch.handle(NewChatIntent())
        seen.clear()
        intent, wait = TextIntent(turn.question, mode="ask"), head_start
        if voice is not None:
            wav = question_audio(scene.id, turn.id, turn.question, voice)
            if wav is None:
                continue
            intent, wait = AudioIntent(wav, mode="ask"), duration(wav)
        if wait is not None and prepare is not None:  # the user is typing or talking meanwhile
            await orch.handle(prepare(voice=voice is not None))
            await asyncio.sleep(wait)
        started = time.monotonic()
        await orch.handle(intent)
        await orch.wait_idle()
        rows.append({
            "scene": scene.id, "turn": turn.id, "question": turn.question,
            "answer": seen.get("answer", ""), "error": seen.get("error"),
            **({"heard": seen.get("heard")} if voice is not None else {}),
            "first_token_s": round(seen["first"] - started, 2) if "first" in seen else None,
            "total_s": round(time.monotonic() - started, 2),
        })
    return rows


def _fixtures_of(scenes) -> set[str]:
    return {name for s in scenes for name in ([t.screen for t in s.turns if t.screen] or [s.id])}


def _provenance(cfg, scenes, fixtures: Path) -> dict:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True).stdout.strip()

    return {
        "model": cfg.model.name, "num_ctx": cfg.model.num_ctx,
        "temperature": cfg.model.temperature_chat, "max_side": cfg.capture.max_side,
        "commit": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain", "../../src")),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "fixtures": {s: hashlib.sha256((fixtures / s / "screen.png").read_bytes()).hexdigest()[:12]
                     for s in sorted(_fixtures_of(scenes))},
    }


async def run(args) -> int:
    from deskpilot.config import load_config
    from deskpilot.headless import make_gateway

    out = RESULTS / f"{args.name}.json"
    if out.exists():
        print(f"{out} exists; choose another name", file=sys.stderr)
        return 1
    scenes = [s for s in SUITES[args.suite] if not args.scenes or s.id in args.scenes]
    missing = [s for s in sorted(_fixtures_of(scenes)) if not (args.fixtures / s / "screen.png").exists()]
    if missing:
        print(f"no fixture for: {missing}; run bench.screen.capture first", file=sys.stderr)
        return 1
    cfg = load_config()
    if args.host:
        cfg.model.host = args.host
    if args.model:
        cfg.model.name = args.model
    data = {"meta": {**_provenance(cfg, scenes, args.fixtures), "repeats": args.repeats, "atspi": args.atspi,
                     "suite": args.suite, "voice": args.voice and Path(args.voice).name,
                     "head_start": args.head_start}, "rows": []}
    async with make_gateway(cfg) as gateway:
        await gateway.preload()
        for repeat in range(args.repeats):
            for scene in scenes:
                rows = await ask_scene(scene, gateway, cfg, args.fixtures, args.atspi,
                                       voice=args.voice, head_start=args.head_start)
                data["rows"] += [{"repeat": repeat, **row} for row in rows]
                print(f"[{repeat + 1}/{args.repeats}] {scene.id}: "
                      f"{sum(r['total_s'] for r in rows):.1f}s", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}")
    return 0


def score_run(data: dict, audit: dict) -> list[dict]:
    turns = {(s.id, t.id): t for s in ALL_SCENES for t in s.turns}
    scored = []
    for row in data["rows"]:
        turn = turns[row["scene"], row["turn"]]
        result = score_turn(turn, row["answer"])
        if row["error"] or not row["answer"].strip():  # silence is a failure, not a hallucination
            result.score, result.hallucinated = 0.0, False
        key = answer_key(row["scene"], row["turn"], row["answer"])
        scored.append({**row, "tags": turn.tags, "key": key,
                       "result": apply_audit(result, audit.get(key))})
    return scored


def summarize(scored: list[dict]) -> dict[str, dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in scored:
        groups["all"].append(row)
        for tag in row["tags"]:
            groups[tag].append(row)
    return {
        name: {
            "answers": len(rows),
            "score": mean(r["result"].score for r in rows),
            "fully_correct": mean(r["result"].score == 1.0 for r in rows),
            "hallucinated": mean(r["result"].hallucinated for r in rows),
            "wrong_language": mean(not r["result"].lang_ok for r in rows),
        }
        for name, rows in groups.items()
    }


def report(args) -> int:
    audit = json.loads(AUDIT.read_text(encoding="utf-8")) if AUDIT.exists() else {}
    for name in args.names:
        data = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
        scored = score_run(data, audit)
        summary = summarize(scored)
        print(f"\n## {name}  ({data['meta']['model']}, {data['meta']['repeats']} repeats)")
        print("| area | answers | score | fully correct | hallucinated | wrong language |")
        print("|---|---|---|---|---|---|")
        for area in ("all", *AREAS):
            if s := summary.get(area):
                print(f"| {area} | {s['answers']} | {s['score']:.0%} | {s['fully_correct']:.0%} "
                      f"| {s['hallucinated']:.0%} | {s['wrong_language']:.0%} |")
        firsts = [r["first_token_s"] for r in scored if r["first_token_s"] is not None]
        if firsts:
            print(f"median first token {median(firsts):.1f}s, "
                  f"full answer {median(r['total_s'] for r in scored):.1f}s")
        if args.failures:
            for r in scored:
                res = r["result"]
                if res.score < 1 or res.hallucinated or not res.lang_ok:
                    print(f"\n- {r['key']} score={res.score:.2f} halluc={res.hallucinated} "
                          f"missing={res.missing} traps={res.trap_hits}\n  Q: {r['question']}\n  A: {r['answer']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("name")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--model")
    p.add_argument("--host", help="another local Ollama server")
    p.add_argument("--voice", help="speak the questions: en-us, en-gb, or a folder of recordings")
    p.add_argument("--head-start", type=float, metavar="SECONDS",
                   help="typing time during which the screen may be prepared")
    p.add_argument("--atspi", action="store_true", help="also send the captured window text")
    p.add_argument("--scenes", nargs="*")
    p.add_argument("--suite", choices=sorted(SUITES), default="screen")
    p.add_argument("--fixtures", type=Path, default=FIXTURES)
    p = sub.add_parser("report")
    p.add_argument("names", nargs="+")
    p.add_argument("--failures", action="store_true")
    args = parser.parse_args()
    return asyncio.run(run(args)) if args.cmd == "run" else report(args)


if __name__ == "__main__":
    sys.exit(main())
