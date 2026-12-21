# Task routing rules

How MVP work is split between models. The orchestrating model (Opus) owns the contracts,
reviews every result, and fixes what fails.

## Rules

A task goes to the **first** row whose conditions all hold.

| Route | Conditions | Examples |
|---|---|---|
| **Opus (me)** | Defines a contract other tasks import; **or** talks to D-Bus / xdg-desktop-portal / PipeWire; **or** wires the whole app together; **or** a task that failed review twice | `events.py`, `core/schemas.py`, `platform/base.py`, `platform/gnome_wayland/*`, `__main__.py` |
| **Haiku** | One module (+ its test file); pure logic or trivial stdlib I/O (files, a Unix socket); complete spec in the brief; no async coordination between components; ≲ 200 lines | `config.py`, `audit.py`, `core/coords.py`, `core/prompts.py`, `core/policy.py`, `ipc.py` |
| **Sonnet** | Async or concurrent behaviour, an external protocol (HTTP streaming), a GUI toolkit, hardware I/O, or a state machine that coordinates several components; tested against fakes | `models/gateway.py`, `core/orchestrator.py`, `ui/popup.py`, `audio/capture.py` |

Every brief contains: the exact file paths the agent owns (and nothing else), the interfaces to
import, the behaviour spec, and the exact `pytest` command that must pass.

## Review and escalation

1. The agent's diff is read in full by Opus, and its tests are re-run by Opus.
2. **Pass:** tests green and the code matches the spec/HLD → done.
3. **Small defect:** Opus fixes it directly.
4. **Large defect:** one re-brief to the same model with the review notes. A second failure →
   Opus takes the task (Haiku → Sonnet is skipped to save a round trip).

## Log

| Task | Model | Review | Fixed by |
|---|---|---|---|
| Contracts: `events.py`, `core/schemas.py`, `core/ports.py`, `platform/base.py`, `pyproject.toml` | Opus | — | — |
| `config.py` + `audit.py` (47 tests) | Haiku | Pass | — |
| `core/coords.py` (14 tests) | Haiku | Pass | — |
| `core/prompts.py` (27 tests) | Haiku | Pass | Opus later switched pointer actions to `box_2d` after measuring the model |
| `core/policy.py` (120 tests) | Haiku | Pass | — |
| `ipc.py` (13 tests) | Haiku | Pass, small defect | Opus: socket bound under umask 077 (agent flagged a chmod race) |
| Tests for `platform/gnome_wayland` (53 tests) | Haiku | Pass; found a real bug in Opus's code | Opus: hidden `.desktop` entries matched by exact id |
| `models/gateway.py` (38 tests) | Sonnet | Pass, small defect | Opus: reuse `prompts.build_transcribe_messages`; retry `ReadError`; `box_2d` adapter |
| `audio/capture.py` (17 tests) | Sonnet | Pass, small defect | Opus: stream closed while holding the lock the PortAudio callback waits on (deadlock risk) |
| `ui/popup.py` + widgets (28 tests) | Sonnet | Pass | — |
| `core/orchestrator.py` (42 tests) | Sonnet | Pass | Opus: `attach_platform()`, click the field before `type` |
| `platform/gnome_wayland/*` (portal, capture, input, shortcuts) | Opus | Live D-Bus check | Opus: `BindShortcuts` signature, `.desktop` Exec path, locked-screen detection |
| `__main__.py`, `app.py`, `headless.py` (wiring, CLI, doctor) | Opus | Live runs | Opus: cancel background tasks before closing the gateway |
| Review fixes: hide popup around actions, refuse clicks under it, lazy portal re-request, click preview crop (`core`, `app.py`) | Opus | 4 new tests | — |
| Popup: preview image, `hide_for_action` / `restore_after_action` without focus (41 tests) | Sonnet | Pass | — |
| Live executor run + fixes (pipe hang, Name-vs-GenericName), `read_target` for the policy (5 tests) | Opus | Live run | — |
| Hotkey push-to-talk (repeat filtering, release detection) + 4 tests | Opus | Live run | — |
| frames_differ small-change detection, open_app wait, prompt 'done' rule + 3 tests | Opus | Live agent run 3/3 | Opus (Haiku's coords.py) |
| Active window via AT-SPI + policy rule + orchestrator hook + 15 tests | Opus | Live: Settings window → deny | — |

No task failed review outright, so no re-brief or escalation was needed.
