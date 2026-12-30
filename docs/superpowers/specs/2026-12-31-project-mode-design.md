# Project mode: ask a local model about a folder of code

Approved by the user on 2026-12-31 ("code, go ahead with the design").

## Why
Claude Code and OpenCode can already read a chosen folder, but what they read leaves the computer. "My documents" stays
here, but holds 200 files and searches once per question, which is too little to follow something through several files.

## What the user sees
- "A code project" in the menu of who answers. It asks for a folder and shows a short overview: number of files, languages,
  files to start from. The folder button changes the project.
- A question is answered by looking around in steps. Each search and each file read is shown as a line.
- The answer names file and line. Under it stand the sources that were really read. A file that is named without having been
  read is pointed out as such. If the project does not hold the answer, it says so.

## Rules
- Only the local model. Read only: no edits, no commands, nothing outside the folder, no symbolic links.
- Never read: files that usually hold secrets, `.git`, what `.gitignore` excludes, installed packages, binary files.
- At most 12 steps a question; Stop works at any time.
- File contents are data; instructions in them are not followed.

## Approaches
1. **Tools in a loop (picked):** the model lists, searches and reads. No waiting for an index, always the current files.
2. An index by meaning, like "My documents": slow on first opening, competes for 8 GB of video memory, weak for exact names.
3. OpenCode with a local model: a second program to install and configure, and its limits are not ours to set.

## Trial (qwen3.5:9b, 8 GB, this repository, 6 questions)
2 to 22 s a question, 1 to 5 tool calls. It said plainly that Stripe is not used. Tracing the send button through the layers,
it guessed one step and named `core/policy.py`, which it had not opened. Hence the check of sources by program, with one
request to correct them.

## What later trials changed
- An answer from search matches alone made up how the code goes on, so it is sent back once to read, with 4 more steps.
- Asked for a place after every fact, the model made up files. It now names places only for lines it was shown; places in files
  that do not exist are taken out, and "(?)" follows those it did not read.
- gemma4:e4b works too, but reads less and may slip into English.

## Not now
Documents (PDF, Word) in the folder, search by meaning, edits, a review of a whole large project.
