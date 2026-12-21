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
