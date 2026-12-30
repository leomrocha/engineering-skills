# Analysis programs

Look here before you write a program for a study or a check.
Run each program from the root of the repository with `uv run python -B`.
Each program reads the DreamOn records of this repository (read only), its code and Git.
Result files go into `--out` (default `tmp/analysis/`). They hold texts of the private log, so no commit takes them.
`--help` shows each option.

- `same_bug.py`: finds two reports of the same bug (equal words from 0.7 in one report or one file).
  Command: `scripts/analysis/same_bug.py [--threshold 0.7] [--list LOW HIGH] [--groups] [--bands] [--any-place]`.
  Input: open findings. Result: printed counts and pairs, `pairs.json`. DreamOn consolidate and this program call the same functions of `harness/dreamon_evidence.py`: `same_bug_pairs` and `joined`.
- `dreamon_stats.py`: counts the records.
  Command: `scripts/analysis/dreamon_stats.py [summary|read|groups|times|text|each|closures|samples|look|sample|fixes|inrun]`.
  Input: findings, runs and passes. Result: largest groups, time of each step, size of the text that an agent reads alone
  and in a group. `text` reads the evidence of each finding and needs some minutes; `--sample 40` reads a part.
- `dreamon_speed.py`: compares seconds before and after a speed change.
  Command: `scripts/analysis/dreamon_speed.py outside|trial|process|start`.
  Input: the code and the committed corrections. Result: printed seconds. `trial` and `process` run tests in a temporary copy.
- `bug_groups.py`: studies groups beyond `work_groups` of `harness/dreamon_evidence.py`.
  Command: `scripts/analysis/bug_groups.py [chain [--wide]|work|reasons|calls]`.
  Input: open findings, code and Git. Result: printed counts, `features.json`, `chain-strict.json` or `chain.json`.
