# Screen-understanding benchmark

12 desktop scenes, 57 questions, asked in order in one conversation per scene through the
product's real ask path. Ground truth is in `content/`; questions, expected answers and rubrics
are in `cases.py`; the scoring rules are in `scoring.py`.

```bash
.venv/bin/python -m bench.screen.capture                 # stage + capture (unlocked, idle screen)
.venv/bin/python -m bench.screen.run run NAME --model qwen3.5:9b [--atspi]
.venv/bin/python -m bench.screen.run report baseline-qwen atspi-qwen [--failures]
```

## Results, 2026-12-22 (qwen3.5:9b, 3 repeats, 171 answers per run)

| | screenshot only | + AT-SPI window text |
|---|---|---|
| score | 80% | 93% |
| hallucinated answers | 13% | 6% |
| answered in the wrong language | 8% | 11% |
| 10 scenes with a tree | 79% | 94% |
| 2 Chrome scenes (no tree: control) | 83% | 88% |

The control scenes got identical input in both runs, so about 5 points of difference on that
few answers is noise.

## How far to trust this

- Rubrics are pattern matches. They were corrected after reading the baseline answers and once
  more after the AT-SPI run (one Arabic word form); both runs are scored with the same rubrics.
- Both runs use one capture per scene, large uncluttered windows and short documents.
- `--atspi` replays the tree saved with the screenshot. The live reader was checked separately
  on one PDF window.
- `calculator/t3` is ambiguous (which calculation is "this one"?); low scores there say little.
- A notification was blacked out at the top centre of every capture (`mask` in `meta.json`).

## Step 2: one conversation, several screens (2026-12-22)

`session_cases.py` replays the same fixtures while the screen changes between questions.
`--suite session` was used while tuning; `--suite heldout` was written before the tuning and run
once on the final version. "Before" is the code of step 1, which only sees the current screen.

```bash
.venv/bin/python -m bench.screen.run run NAME --suite heldout --atspi
```

| | session before | session after | held-out before | held-out after |
|---|---|---|---|---|
| all questions | 82% | 97% | 45% | 94% |
| about a screen the user left | 33% | 100% | 0% | 100% |
| about the current screen | 100% | 100% | 88% | 88% |
| hallucinated answers | 6% | 0% | 0% | 0% |
| median first token | 1.6 s | 2.8 s | 1.5 s | 3.0 s |

- `session-2screens` is an earlier version that kept two screens (92%): a third window pushed out
  the one the user still asked about.
- Re-running the step 1 suite gave 90% against 93%, with byte-identical model input on all 57
  questions. Treat differences of about 3 points on that suite as noise.
- The window switches are replayed from fixtures. The window follower was checked live with two
  apps; the whole chain in the real popup was not.

## Step 3: coming back to a window (2026-12-22)

`memory_cases.py` starts new chats hours or days apart. Four suites: `memory` (used while
building), `memory-heldout` and `memory-heldout2` (each unseen until its first run, then used to fix
what it showed) and `memory-empty` (questions about a past that does not exist).

| | before | after |
|---|---|---|
| recall: only the memory has the answer (36 answers) | 4% | 97% |
| harm: outdated, wrong or missing memory (36 answers) | - | 97% |
| step 1 suite, for regressions | 90-93% | 93% |
| step 2 suites, held-out / session | 94% / 97% | 94% / 99% |

First-sight results were lower and led to changes: 75% recall on `memory-heldout` (the model called
a user's note a contradiction because the document did not mention it) and invented decisions in
`memory-heldout2` (3 of 3) and `memory-empty` (6 of 12, `memory-empty-v1`).

- A rule asking for one-sentence acknowledgements halved the length of *all* answers and cost the
  step 1 suite its sums and causes (89%, the wrong invoice approved 3 of 3). It is now sent only
  with messages that are not questions. Re-run the step 1 suite after any prompt change.
- Browsers expose no window name, so nothing is remembered about their pages.

## Step 4: voice and speed (2026-12-22)

Spoken questions are heard *and* answered by `gemma4:e4b`; typed ones by `qwen3.5:9b`.

| | gemma4:e4b | qwen3.5:9b |
|---|---|---|
| step 1 suite with window text | 91% (`atspi-gemma`, 2 repeats) | 94% (`step4-screen`) |
| hallucinated answers | 3% | 5% |

One model per question, because the GPU (8 GB) does not hold both: swapping for every spoken
question took ~10 s, and running gemma on the CPU timed out (> 90 s) while other programs used it.

| first token after asking | before | after |
|---|---|---|
| typed, about 2 s of typing | 1.7 s | 0.2 s |
| typed, several screens | 3.0 s | 1.4 s |
| spoken (from the end of speech) | - | 0.5 s |
| first question after switching between typing and speaking | - | 2-4 s |

The gain comes from reading the screen while the user is still typing or talking
(`--head-start SECONDS`, always on with `--voice`). It depends on the exact length of
`_PLACEHOLDER_QUESTION`; an earlier test of it looked fine only because the same questions had been
asked before. Check it with questions that were never asked.

Spoken questions, synthetic English voices (45 questions each):

| | score | word errors |
|---|---|---|
| `voice-en-us` | 63% | 28% |
| `voice-en-gb` | 70% | 21% |
| the same questions typed | 92% | |

- Most misses are misheard words. espeak-ng is robotic, so this is a lower bound.
- **Arabic speech is not measured.** espeak drops the vowels and gemma then invents a sentence.
  Record real speech with `python -m bench.screen.record`, then run with
  `--voice bench/screen/recordings`.
- Ollama keeps a copy of every screen in RAM, ~180 MB each, up to 8 GB. Limit it with
  `LLAMA_ARG_CACHE_RAM=1000 ollama serve`; the results above were measured with that limit.
