# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- "Search the web" in My documents: finds pages and PDFs for a request through SearXNG on this computer, shows them, and adds
  those you tick to the documents. Answers link to the page and the day it was fetched. Off until set up; only search phrases
  and the downloads you tick leave the computer. Web pages, also your own HTML files, are read without their menus, footers and side columns.
- "Phones…" in the settings menu: link an Android phone by QR code and ask the models of this computer from it over the local
  network, without internet, by text, voice or photo, or about "My documents". Off until switched on. A phone never sees the
  screen or the chat, and controls nothing.
- "A code project" in the menu of who answers: choose a folder and ask about its code. The local model searches and reads in
  up to 12 steps, each shown, and names file and line. Places it names without having read them are pointed out. It
  changes nothing, runs nothing, and never sees secrets or what `.gitignore` leaves out.
- The text of the window can be made larger or smaller, from 80% to 200%: Ctrl and +, - or 0, or "Text size" in the
  settings menu. Buttons, icons and the width of the window follow, the chat stays, and the size is kept.
- The window can be resized by dragging its sides, its bottom edge or a lower corner. A chosen size is kept: long answers
  scroll inside it. "Original size" in the settings menu brings back the size that follows the answer.
- Answers are easier to read: headings in two sizes, tables that follow the direction of their language, quotes with a bar,
  lists whose marks have a column of their own, code with its language and a copy button, and one line for each source.
  Web links open in the browser and show their real address first. While an answer arrives, unfinished marks stay hidden,
  and the chat no longer jumps to the end when you have scrolled up.
- An eye in the window's header turns the look at the screen off and on. While it is off, no picture is taken, no window
  text is read, desktop control is hidden, and GNOME no longer shows the screen as shared. The choice is kept.
- `deskpilot kids`: a window for children of the Little Engineer courses. They choose Luna or Leo, how to be addressed and
  one of three age groups, then follow four courses in order: Scratch, Arduino, chemistry and 3D printing. Safety comes
  before the goal, and experiments ask the child to confirm that a grown-up is there. Help comes in steps and never gives the whole
  solution. It needs no model, account or internet and keeps only the choices and finished missions. The missions are
  drafts until a teacher has reviewed them.
- For everyone, not only for people who write software: the first start asks who keeps you company, how to address you and
  what to specialise in, looks at the memory and disk, and downloads the engine (Ollama) and fitting models with one
  button. The engine comes from Ollama's own releases and must match its published SHA-256.
- Two companions: Luna and her brother Leo, each with a colour, a sky, a name and a story. Arabic addresses a woman or a man.
- Specialties: studying, code and security, writing, office work. Each brings an outfit, four actions, a way of answering and,
  on computers with enough memory, a model of its own. For another field the local model writes a pack, which only changes
  words, and the user sees it before it is used.
- Tools: sum up a lecture (document or recording), be taught step by step and tested, translate, simplify, proofread, rephrase,
  draft a reply, and check whether a message is a scam. Copied text is read only when a tool is pressed and stays here.
- `packaging/`: a .dmg for macOS and an installer for Windows (not signed yet), and a workflow that builds them by hand.
- An off button in the window's header closes DeskPilot completely, next to the button that only hides it.
- macOS and Windows: DeskPilot asks for permission to see the screen, then answers about it. The gauges read the computer
  there too, and an icon in the menu bar or tray shows, hides and quits it. Controlling the desktop, exact window text
  and global shortcuts stay on GNOME.
- The window shows Suhail's sky: his wind tower and star over the dunes, with the horizon in the colour of the state. An empty
  chat offers what to ask about, questions and code have panels, the strained gauge is the largest, files have a tile
  with their kind, and approval cards are amber. The reasons on the card are in the window's language.
  El Messiri and IBM Plex Sans Arabic come with the app (SIL Open Font License, `src/deskpilot/ui/fonts`).
- New popup design: a semi-transparent window that can be dragged by its header and stays where it was
  left (double-click moves it back). It starts small and grows with the answer, shows a picture of the
  screens an answer uses, formats bold, code and lists, and speaks one language, English or Arabic
  (right to left). `[ui] opacity` (0.6 to 1.0) and `[ui] language` change the defaults.
- A falcon chick with flying goggles perches on the window. Its scarf has the colour of the current
  state, it moves with the loudness of your voice, opens its beak with the answer, and waves, hops,
  preens or dozes off while idle. `[ui] companion = false` turns it off.
- The chick is Suhail, and he can be talked with: click him, pick him in the menu, or call him by name.
  He tells his story in seven written chapters, in Arabic or English, answers questions about it in
  character, notices how you feel, and shows his own feelings. He speaks through the local voice
  model, never sees the screen, and keeps only two counts (feathers and chapter), never what is said.
- My documents are searched by meaning, with vectors from a local model (bge-m3) kept in one SQLite file.
  Without that model the search is by words, as before.
- My documents: scanned PDF pages are read by the vision model in the background; Excel, PowerPoint and CSV
  files; tables keep their column names; headings from the PDF outline; repeated headers and footers are dropped.
- My documents: drop PDF, Word, web or text files on the window and ask about them, in Arabic or English
  whatever the language of the file. Answers name the file and page they come from, and say so when the
  answer is not there. The text is kept on this computer only, in a folder that only you can read.
- Early warnings: Suhail tells you once, before it hurts, when memory or a disk is nearly full, the battery
  is almost empty or the computer is very hot; as a desktop notification while the window is hidden.
  `[computer] alerts = false` turns them off.
- Computer mode: live dials for processor, memory, graphics card, video memory and disk, with heat, the
  busiest programs and what is under strain. Ask "why is my computer slow?" there or from anywhere; the
  answer comes from the readings, not the screen. Command lines are never read into answers, a graphics
  card that is powered down is not woken, and nothing is read while the dials are hidden.
- Ask mode sends the front window's exact text (AT-SPI) next to the screenshot.
- Screen-understanding benchmark (`bench/screen`): 12 scenes, 57 questions, scored on accuracy,
  hallucination and language. With qwen3.5:9b: 80% from the screenshot alone, 93% with window text.
- Ask mode remembers up to three screens per chat, so follow-up questions still work after switching
  windows. The popup shows which screens an answer can use, and "New chat" forgets them. They stay
  in memory only and expire after 10 minutes without a question.
- Claude Code and OpenCode can answer instead of the local models, by the model you pick (`haiku`,
  `sonnet`, `glm-5.3-flash`, ...). Nothing is sent before you approve the list of what goes out. They run
  with read-only file tools, no shell, no web and no MCP servers; editing files is opt-in per folder.
- Voice works again next to the qwen default: `[voice] model` (`gemma4:e4b`) hears and answers spoken
  questions. It is told the names on the screen, and recordings without speech are rejected instead of
  being turned into an invented sentence. The Up key brings back a misheard question for editing.
- The screen is read while you type or talk, so answers start in about 0.2-0.5 s instead of 1.7 s.
- `bench.screen.record` records benchmark questions in your own voice; recordings are git-ignored.
- Window memory: questions and answers are remembered per window and application, and come back in a
  new chat about the same window. Text only, never the screen; password managers and settings are
  skipped. The Memory menu forgets one window or everything, or pauses it. Notes are kept in memory;
  `[memory] persist = true` also keeps them on disk for 30 days (owner-only file, not encrypted).
- Agent actions on UI elements by id (`press` / `set_text`) through AT-SPI.

### Changed
- The default context is 16k tokens (was 8k), to fit several screens.
- The default model is `qwen3.5:9b` (was `gemma4:e4b`).

### Fixed
- The paper button in the header opens "My documents"; it did nothing before.
- Code that directly follows a table no longer covers its last row, and a heading there keeps its distance.
- Formulas in answers are readable (1/x₁ + x² instead of LaTeX marks) and keep their direction inside Arabic.
- Arabic lists no longer run out of the window, which also moved the bubble away from its question.
- `deskpilot kids` begins with the companion and form of address chosen in DeskPilot, and keeps every choice at once; closing
  the window before beginning lost them.
- `deskpilot kids`: the answers of the last question come in a different order each time (the right one was nearly always
  first), a wrong answer no longer speaks of a program where there is none, and reading aloud works with conda's Python.
- Closing the setup early keeps the companion, form of address, language and specialty chosen so far; they were lost.
- Recordings can be read when DeskPilot runs with conda's Python on Linux; before, every one of them failed to open.
- Errors in the window are sentences for people, in its language, and are told once. Technical details go to the log.
- Damaged Office files are reported and no longer stop the files after them.
- Files such as `id_card.pdf` can be added; only private SSH keys are refused.
- Vectors of text that is gone are deleted from the disk too.
- A screen session that failed to start can be started again without restarting the app.
- A missing `--image` or `--audio` file and a config file that is not UTF-8 give a message instead of a traceback.
- Preloading the model on opening the popup had no effect: the first question loaded it again (~5 s).
- Switching windows while the popup is open no longer pairs the new screenshot with the text of the
  window the user left.

### Security
- Requests to Ollama ignore `HTTP_PROXY`, so screenshots cannot leave the computer through a proxy.
- Answers about password managers and settings are not sent to outside agents as chat history, and are
  not saved as notes about other windows.
- macOS and Windows: DeskPilot keeps track of the application in front also while its window is hidden, so
  opening it from its icon does not leave the name of an earlier application in place of a password manager.
  The name is kept in memory only.
- Every different screenshot needs its own consent, and it is not pre-ticked for an unknown window.
- The approval card shows all of a long text, never renders markup, and shows hidden characters as codes.
- The safety policy looks at the application that really opens and at the window behind the popup, and knows more
  spellings of dangerous commands. Enter after `set_text` asks for approval.
- The kill switch ends helpers that are already running and releases the mouse button.
- A small Excel file can no longer fill the memory. Pillow 13 or newer is required.

## [0.3.0-alpha.1] - 2026-12-21

### Added
- MVP of HLD phases P1 and P2 (`src/deskpilot`):
  - Popup UI (PySide6 + qasync) with conversation, push-to-talk mic, agent mode, approve/reject/stop.
  - Agent orchestrator: state machine, Observe → Plan → Act → Verify loop, limits, kill switch.
  - Deterministic safety policy (auto / confirm / deny), approval on every step by default.
  - Ollama gateway: streaming, preload, capability/health checks, structured step output, retries,
    per-model coordinate adapter (`box_2d` for gemma4, 0–1000 grid for Qwen).
  - GNOME/Wayland platform: combined RemoteDesktop + ScreenCast portal session with restore token,
    PipeWire frame capture via system GStreamer, pointer/keyboard injection, clipboard typing,
    `gtk-launch`, GlobalShortcuts.
  - Push-to-talk recording, TOML config, JSONL audit log, Unix-socket control CLI.
  - Headless commands `ask`, `plan`, `doctor`, `install-desktop`.
- The model reads the label under each click point so the risky-button and password rules fire.
- Hotkey push-to-talk: the toggle shortcut opens the popup and records; release or a second press sends.
- Agent: screen-change check sees small windows; open_app waits up to 4 s for the window; the model stops with `done` once the goal is visible.
- Policy: no clicks, typing or keys while a settings or security app is the focused window (AT-SPI).
- 443 unit and contract tests, plus `scripts/live_check.py` for the live portal path.
- Default shortcuts are `Super+Alt+Space` / `Super+Alt+Escape` (GNOME reserves the HLD's `Super+Space` / `Super+Escape`).
- Approval preview with a marked crop of the click target; the popup hides while the agent acts.
- `docs/MVP_SCOPE.md` and `docs/ROUTING.md`.

## [0.1.0] - 2026-12-21

### Added
- High-level design (`docs/HLD.md`) for a local voice-and-vision desktop assistant built on Ollama.
- Working notes (`notes.md`) with environment facts and model test results.
- Versioning and contribution rules: SemVer, Conventional Commits, branch model (`CONTRIBUTING.md`).
- `commit-msg` hook that enforces Conventional Commits (`.githooks/`).

[Unreleased]: ../../compare/v0.3.0-alpha.1...HEAD
[0.3.0-alpha.1]: ../../compare/v0.1.0...v0.3.0-alpha.1
[0.1.0]: ../../releases/tag/v0.1.0
