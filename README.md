# DeskPilot

A local desktop assistant for GNOME/Wayland. It opens as a popup, hears your voice, sees your screen and answers, all through local [Ollama](https://ollama.com) models. Nothing leaves the machine, unless you link your phone, search the web or choose an outside agent. Agent mode acts on the computer (click/type), with your approval on every step.

**Status:** MVP (HLD phases P1 + P2) built; see [docs/MVP_SCOPE.md](docs/MVP_SCOPE.md) for what is verified. Current version: see [`VERSION`](VERSION).

## Systems

| | Linux (GNOME/Wayland) | macOS | Windows |
|---|---|---|---|
| Questions about the screen, after permission | yes | yes, new | yes, new and not tried on a real PC yet |
| Exact text of the window | yes | no, the picture only | no, the picture only |
| Voice, documents, Suhail, gauges | yes | yes, without the graphics card | yes, without the graphics card |
| Agent mode and global shortcuts | yes | no | no |

On macOS the permission is *Screen & System Audio Recording* in System Settings; it counts after a restart of DeskPilot.

## Start without a terminal

Open the installer for your system (`python packaging/build.py` makes `DeskPilot.dmg` or `DeskPilot-Setup.exe`; they are not
signed yet, so the system warns once). The first start asks for a companion and a specialty, then downloads what is needed:

| Memory | Answers | Hears | Download |
|---|---|---|---|
| under 8 GB | qwen3.5:2b | no voice | about 4 GB |
| 8 GB | gemma4:e2b | gemma4:e2b | about 6 GB |
| 16 GB | gemma4:e4b | gemma4:e4b | about 8 GB |
| 24 GB and more | qwen3.5:9b | gemma4:e4b | about 14 GB |

The choices are kept in `~/.local/state/deskpilot/profile.json`; values in `config.toml` win over them.

## Quick start for developers

```bash
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -e '.[dev]'
ollama pull qwen3.5:9b                # answers typed questions
ollama pull gemma4:e4b                # hears and answers spoken questions
.venv/bin/deskpilot install-desktop   # gives the portals an app id
.venv/bin/deskpilot doctor            # checks Ollama, model, GStreamer, mic, portals
.venv/bin/deskpilot                   # start the popup (approve the GNOME dialogs once)
```

| Command | What it does |
|---|---|
| `deskpilot kids` | Scratch, Arduino, chemistry and 3D printing missions for children (6–8, 9–11, 12–15), works offline and without a model; [notes for trainers](docs/KIDS.md) |
| `deskpilot` / `deskpilot run` | Popup app. `Super+Alt+Space` toggles, `Super+Alt+Escape` is the kill switch |
| `deskpilot toggle` / `stop` / `quit` | Control the running app (bind `toggle` to a GNOME custom shortcut as a fallback) |
| `deskpilot ask "…" [--image F] [--audio F.wav]` | One question headless, streamed to stdout |
| `deskpilot plan "goal" --image F` | One agent planning step + policy verdict, nothing executed |
| `deskpilot doctor` | Environment checks |

Config: `~/.config/deskpilot/config.toml` (sections `[model]`, `[voice]`, `[memory]`, `[agents]`, `[capture]`, `[agent]`, `[hotkeys]`, `[ui]`). Audit log: `~/.local/state/deskpilot/audit.jsonl` (no images or audio).

### My documents

Drop files on the window, or press the document button and Add: PDF, Word, Excel, PowerPoint, CSV, web pages and any text file. Then ask, in Arabic or English; the file can be in the other language. Each answer lists the file and page it comes from. Removing a document from the list deletes DeskPilot's copy of its text and its vectors (`~/.local/state/deskpilot/library`), not your file.

Scanned PDF pages are read by the chat model in the background, about 6 seconds a page on an 8 GB GPU; a question interrupts this and it goes on afterwards. Check important numbers from a scan against the page.

Passages are found by meaning with a small embedding model that runs locally:

```bash
ollama pull bge-m3
```

Without it the search is by words. Another model can be set as `embed_model` under `[documents]` in the config.

### Sources from the web

"Search the web" in My documents, or a question like "ابحث في الويب عن معايرة DHT22" or "search the web for ...", finds pages and
PDFs and shows up to 8 of them. Only those you tick are downloaded and added to My documents; answers then link to the page
and say when it was fetched. Removing one also deletes its copy (`~/.local/state/deskpilot/web`).

It is off until you set it up in the window. That downloads [SearXNG](https://docs.searxng.org) (about 290 MB) and needs
[Podman](https://podman.io) or Docker. SearXNG answers only this computer, starts with the first search and stops when
DeskPilot quits (after a crash, when DeskPilot starts again). "Update web search" in the settings menu fetches a newer
version and deletes the old one; `[web] port` (47801) changes its port.

What leaves the computer: search phrases that the local model writes from your request alone, which SearXNG passes to search
engines; and an ordinary download from each site you tick, which sees your internet address and that DeskPilot is asking.
Your documents, screen and chats are not part of either.

Limits: some sites refuse programs, and pages that need JavaScript or a login cannot be read; you are told which. Search
engines may refuse for a while after many searches. Menus of some pages end up in the text. Tried on Fedora with Podman
and qwen3.5:9b: 10 of 10 requests, half of them Arabic, brought at least one source, mostly in 8 to 20 seconds; a site that
does not answer adds up to 30. Docker, Windows and
macOS have not been tried. `scripts/web_check.py` repeats this.

### A code project

Choose "A code project" in the menu under the input, then a folder, and ask: "أين يُحفظ سجل التدقيق؟", "how does Stop reach the
agent?". The local model searches and reads in up to 12 steps, shown as it goes, and names file and line; below the answer stand
the places it really read. Nothing leaves the computer and nothing is changed. Files that usually hold secrets, installed
packages and what `.gitignore` leaves out are not read. PDF and Word files belong in "My documents".

Tried with qwen3.5:9b and gemma4:e4b: 5 to 60 seconds a question on an 8 GB GPU. qwen3.5:9b reads more thoroughly. The smaller
models have not been tried. The check of sources shows that a line was read, not that the model understood it.

It is good at "where is" and "how does this work". It sees parts of a project, not all of it at once, so for a review
of a whole large project Claude Code or OpenCode is the better choice.

### This computer

The gauge button shows live dials for processor, memory, graphics and disk. Ask about them ("لماذا جهازي بطيء؟", "what uses my memory?"). It only looks: it never closes or changes anything. NVIDIA cards are read through `nvidia-smi`; other cards are not shown.

While DeskPilot runs, it also warns you once when memory or a disk is nearly full, the battery is almost empty or the computer is very hot. `[computer] alerts = false` in the config turns that off.

### Your phone

"Phones…" in the settings menu lets an Android phone ask the models of this computer over your local network, also without
internet: by text, by voice, about a photo, or about "My documents". Switch it on, then scan the code with the app
([mobile/](mobile/README.md)). It is off until you do.

- The computer has to be awake with DeskPilot running, and both on one network. Networks that keep their devices apart (many
  universities and cafés) do not work; the hotspot of the phone does.
- A phone never sees the screen or the chat on the computer, controls nothing and does not reach Claude Code or OpenCode. One
  question is answered at a time, whoever asks. Remove a phone in the same window.
- The connection is encrypted, and the app accepts only the certificate from the code. Photos and recordings are not stored.
- The port is 47800 (TCP and UDP), `[phone] port` changes it. If a firewall blocks it (Fedora Workstation's does not):

```bash
sudo firewall-cmd --permanent --add-port=47800/tcp --add-port=47800/udp && sudo firewall-cmd --reload
```

`scripts/phone_check.py` asks the way the app does, for testing without a phone.

### Suhail

The falcon chick on the window has a story. Click him, or write "يا سهيل" / "Hey Suhail", then ask for it ("احكِ لي قصتك", "tell me your story"), or about his goggles, his scarf and his friends. Every answered question gives him a feather. `[ui] companion = false` hides him.

### Claude Code and OpenCode

The button under the input picks who answers: the local models (default), Claude Code or OpenCode, each by model. They run as your own installed tools with your own login (`claude`, then `/login`; `opencode auth login`) and billing. Change the lists with `claude_models` and `opencode_models` in `[agents]`.

**What they get leaves your computer**, so a card lists it and waits for your approval: the question, the window's text, earlier messages, and the screenshot only if you tick it. Follow-ups on the same content do not ask again. Password managers and settings are never sent. The agents get read-only file tools, no shell and no web; they see no files unless you choose a folder, and may change files only if you allow it, confirmed every time.

Ollama keeps a copy of every screen it has read in RAM, up to 8 GB. To limit it, start it with `LLAMA_ARG_CACHE_RAM=1000 ollama serve`.

Tests: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest`

| Document | Contents |
|---|---|
| [docs/HLD.md](docs/HLD.md) | High-level design (Arabic) |
| [docs/MVP_SCOPE.md](docs/MVP_SCOPE.md) | MVP checklist and what is verified |
| [docs/ROUTING.md](docs/ROUTING.md) | How build tasks were split between models, and the review log |
| [notes.md](notes.md) | Working notes, measurements, open decisions |
| [CHANGELOG.md](CHANGELOG.md) | Release history |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Versioning, commit and branch rules |

## Setup after cloning

```bash
git config core.hooksPath .githooks
```
