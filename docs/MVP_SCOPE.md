# MVP scope

The MVP is HLD phases **P1** (ask about your screen) and **P2** (agent with approval), built to the
structure in HLD §10. P0 spikes are throwaway and replaced by the real implementation here.

## Decisions taken for the open HLD questions (§13)

| Question | MVP choice |
|---|---|
| Popup: XWayland or Shell extension | XWayland (`QT_QPA_PLATFORM=xcb`) + `WindowStaysOnTopHint` |
| TTS in P1 | Off (not built) |
| P2 autonomy | Approval on **every** non-read step (`approve_every_step = true`) |

## Checklist

Legend: ✅ verified live on this machine · 🧪 verified by unit/contract tests only.
The live portal checks ran on 2026-12-21 after the screen was unlocked and the GNOME dialog approved
(`scripts/live_check.py`).

### P1 — ask about your screen
- ✅ `deskpilot` starts the popup (PySide6 + qasync); core separated from UI by an event bus
- ✅ Popup under XWayland: Mutter sets `_NET_WM_STATE_ABOVE`, placed top-centre (700, 72)
- ✅ Toggle/stop/quit via CLI over a Unix socket (`deskpilot toggle`, `deskpilot stop`, `deskpilot quit`)
- ✅ Toggle/stop via GlobalShortcuts portal (`Super+Alt+Space`, `Super+Alt+Escape`): pressed live, the popup hid/showed and the kill switch fired. These are the HLD's keys (§5.1); the first draft's `Super+Space` is GNOME's input-source switch.
- ✅ Text question + screenshot → streamed answer (real gemma4, `deskpilot ask --image`)
- ✅ Voice → intent text (call 1) → text + screenshot (call 2): 0.75 s warm end to end (S2 target < 4 s)
- ✅ Push-to-talk recording, 16 kHz mono WAV in memory (live: real mic recording sent and transcribed via the shortcut)
- ✅ Model gateway: preload with `keep_alive`, `num_ctx` always set, capability check, health check, 60 s timeout + 1 retry
- ✅ Screen capture: combined RemoteDesktop + ScreenCast portal session (one dialog), restore token (next start 0.03 s, no dialog), frames in 0.06–0.11 s, 1920×1200 → 1280×800; real-screen question answered in 4.1 s

### P2 — agent with approval
- ✅ Action schema (pydantic) sent as `format`; invalid JSON → 1 retry → `ask_user` (`deskpilot plan`, 1.4–1.8 s per step)
- ✅ Orchestrator state machine from HLD §4.7 with limits (25 steps, 5 min, 3 failures): full loop on real gemma4 with recorded input, 6 steps in 15.4 s (S3 < 6 s per step)
- ✅ Deterministic safety policy (auto / confirm / deny) per HLD §4.8 (live: every step `confirm`, clicks rejected, target label read; deny rules unit-tested only)
- ✅ Executor via RemoteDesktop portal, all live: `open_app` (gtk-launch), click, Arabic text by clipboard paste, ASCII by keysyms, key combos. The live run found and fixed a hang (wl-copy / launched apps kept our stderr pipe open) and a wrong app match (GenericName beat Name).
- ✅ Coordinates mapped image → stream logical size; gemma4 grounding via `box_2d` (see notes.md)
- ✅ Verify step: re-capture, retry if screen unchanged (max 2); waits up to 4 s after `open_app` (live)
- ✅ Kill switch cancels the in-flight request and pending action (live: stop while thinking and while awaiting approval → idle in ≤0.8 s, nothing executed; `deskpilot stop` over the socket)
- ✅ Approval preview shows a marked crop around the click target (live frame, ring on target) · ✅ portal permission re-requested on demand (live: with no saved token the portal waits on GNOME's permission dialog; cancelling it leaves the saved permission working, restored in 0.04 s. Approving a fresh grant is the user's step.)
- ✅ Audit log `~/.local/state/deskpilot/audit.jsonl` without images or audio (42 live entries checked)

### Headless check path
- ✅ `deskpilot ask "..." [--image f.png] [--audio f.wav]`, `deskpilot plan "goal" --image f.png`, `deskpilot doctor`

- ✅ Live agent task on the desktop: "Open the Calculator app" → `open_app` approved → window detected → `done`, 3/3 runs, ~3.1 s each. Run on a blank screen: when the goal text is visible (e.g. in a chat window), gemma4 tends to click it, and the approval step catches that.

## Known deviations and limits
- **Policy context:** before each click (or a type step that first clicks a field) the model reads the
  label under the point from a marked crop (`read_target`, ~0.3 s), and that text feeds the
  risky-button and password-field rules (live: the test image's "Send" button was read as `Send`).
  The **focused window** comes from AT-SPI (a helper under the system Python, ~0.1 s): clicks,
  typing and keys inside Settings, Passwords, Disks, Firewall or System Monitor are denied, and the
  window title also feeds the password rule ✅ live (a click in a freshly opened Settings window → deny).
  Electron/Chromium apps do not register with AT-SPI; for them the window stays unknown and the
  other rules still apply.
- **Hotkey push-to-talk (HLD §5.1):** pressing `Super+Alt+Space` opens the popup and starts listening; releasing after ≥0.4 s sends the audio, and a second press also sends it ✅ Live: held 2.0 s → one recording, sent on release. GNOME 50 sends no `Deactivated` and repeats `Activated` while held, so the app ignores repeats and detects the release when they stop (thresholds from GNOME's key-repeat delay).
- **While acting** the popup hides (so it keeps no focus and never receives the click) and comes back
  without taking focus. A click whose target lies under the popup is refused. While it is hidden,
  Esc in the popup cannot be used: use `Super+Alt+Escape` or `deskpilot stop`.
- **Click accuracy** is ~45–60 px mean error at 1280×720 (notes.md). Every click is shown as a
  marked crop of the screen before approval.
- **Capture** spawns one GStreamer pipeline per frame (simple, ~0.1–0.3 s); a persistent pipeline is
  an optimisation for later.

## First live run (user)
```bash
cd deskpilot && .venv/bin/deskpilot install-desktop   # once: portal app id
.venv/bin/deskpilot doctor
.venv/bin/deskpilot                                   # approve the GNOME dialogs once
```
Then check: popup stays on top · `Super+Alt+Space` toggles · a question about the screen · agent mode
(toggle **Agent**) with "open the text editor" · Approve/Reject · `Super+Alt+Escape` stops.
GNOME remembers the shortcut keys per app; change them in Settings → Apps → DeskPilot.

## Deferred (named, not built)
Silero VAD / hands-free, faster-whisper STT, Piper TTS, AT-SPI element tree (only the focused window is used now), crop & zoom, 2 s countdown mode,
`debug_capture`, golden replay set, button-text extraction call for the policy (policy accepts the
text, the extra model call is P3), GNOME Shell extension, multi-monitor (first stream only).
