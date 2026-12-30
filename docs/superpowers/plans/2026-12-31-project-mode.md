# Project mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Answer questions about a folder of code with the local model, which searches and reads in steps.

**Architecture:** `core/project.py` is the read-only view of a folder. `core/project_agent.py` runs the loop and checks the
sources. The gateway gets one call with tools; orchestrator and popup add a mode next to documents and computer.

**Tech Stack:** Python 3.13, Ollama `/api/chat` tools, PySide6. No new dependency.

**Spec:** docs/superpowers/specs/2026-12-31-project-mode-design.md

## Global Constraints
Read only; at most 12 steps; no symbolic links; secrets, `.git` and ignored files are never read; texts in Arabic and English.

## Review Focus
- A search pattern that would hang a regular expression engine: answered at once (Task 1).
- `../../etc/passwd`, absolute paths and links out of the folder: refused (Task 1).
- `.gitignore` with negation, nested files, and a chosen subfolder of a repository (Task 1).
- The model repeats the same call or never stops: ends with an answer after 12 steps (Task 2).
- Long files fill the context: the oldest results are dropped, the question stays (Task 2).

### Task 1: The folder
Files: `core/secret_files.py`, `core/project.py`, `platform/read_documents.py` (shares the secret rule), `tests/unit/test_project.py`
- [x] Tests, then `holds_secrets(name: str) -> bool`; `Project(folder)` with `files`, `overview()`, `folder_map()`,
  `list_files(path)`, `search(text, path)`, `read(path, start)`; each returns `Found(text, count, lines)`, where `lines` are the
  shown lines by path
- [x] Commit

### Task 2: The loop
Files: `core/project_agent.py`, `core/ports.py`, `models/gateway.py`, `tests/unit/test_project_agent.py`, `tests/contract/test_gateway.py`
- [x] Tests, then `ModelClient.chat_with_tools(messages, tools) -> Message` and
  `answer_about(project, question, history, model, tell) -> ProjectAnswer(text, checked, unchecked)`
- [x] Commit

### Task 3: The mode
Files: `events.py`, `core/orchestrator.py`, `ui/popup.py`, `ui/strings.py`, tests of both, `README.md`, `CHANGELOG.md`
- [x] Tests, then `OpenProjectIntent`, `ProjectOpened`, `ProjectStep`, `ProjectSources`, `project` on the text and audio intents
- [x] Commit

### Task 4: Check
- [x] All tests, a real run with qwen3.5:9b, a picture of the window
