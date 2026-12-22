"""Record the benchmark questions in your own voice (synthetic Arabic is not usable).

    .venv/bin/python -m bench.screen.record              # 12 Arabic questions, about 3 minutes
    .venv/bin/python -m bench.screen.record --lang en
    .venv/bin/python -m bench.screen.run run voice-me --atspi --voice bench/screen/recordings

Recordings stay on this machine: ``*.wav`` is git-ignored. Delete the folder when you are done.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bench.screen.cases import SCENES
from bench.screen.voices import duration
from deskpilot.audio.capture import MicUnavailable, PushToTalkRecorder
from deskpilot.core.speech import trim_to_speech

FOLDER = Path(__file__).resolve().parent / "recordings"


def questions(lang: str) -> list[tuple[str, str]]:
    return [(f"{s.id}-{t.id}", t.question) for s in SCENES for t in s.turns
            if t.question.isascii() == (lang == "en")]


def record_one(name: str, question: str, folder: Path) -> str:
    """Returns "saved", "skipped", "again" or "quit"."""
    print(f"\n{question}")
    choice = input("  Enter: start   s: skip   q: quit > ").strip().lower()
    if choice in ("s", "q"):
        return "skipped" if choice == "s" else "quit"
    recorder = PushToTalkRecorder()
    recorder.start()
    input("  Speaking... Enter: stop > ")
    wav = trim_to_speech(recorder.stop() or b"")
    if not wav:
        print("  no speech heard, try again")
        return "again"
    (folder / f"{name}.wav").write_bytes(wav)
    print(f"  saved ({duration(wav):.1f} s)")
    return "saved"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", choices=("ar", "en"), default="ar")
    parser.add_argument("--folder", type=Path, default=FOLDER)
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    todo = [(n, q) for n, q in questions(args.lang) if not (args.folder / f"{n}.wav").exists()]
    print(f"{len(todo)} questions to record. Say each one the way you would ask it.")
    for name, question in todo:
        try:
            while (result := record_one(name, question, args.folder)) == "again":
                pass
        except MicUnavailable as exc:
            print(f"microphone unavailable: {exc}", file=sys.stderr)
            return 1
        except (KeyboardInterrupt, EOFError):
            break
        if result == "quit":
            break
    print(f"\n{len(list(args.folder.glob('*.wav')))} recordings in {args.folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
