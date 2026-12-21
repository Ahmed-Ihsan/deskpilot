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
