# Benchmark pages and publication

The benchmark writes its pages from the saved evidence of a run. `eng_sk benchmark --render RUN` writes them again. The pages need no Jekyll, no JavaScript and no external service.

## Pages of a run

| File of the run directory | Content |
|---|---|
| `README.md` | Question, result, largest benefit, largest regression, quality trade-off and incomplete coverage |
| `comparison.md` | Baseline and candidate values, charts with their tables, failures, computer, knowledge bases and method |
| `failures.md`, `system.md`, `methodology.md`, `metrics.md`, `cases.md`, `sources.md`, `reproduce.md`, `kb/summary.md` | One subject each |
| `charts/*.svg` | Charts. Each has a title, a description with its values and a table on the comparison page. |
| `public/` | Jekyll source, charts and data files of the public projection. It mirrors `docs/benchmarks/runs/<run name>/`. |

The runner writes `comparisons.csv` and `BIBLIOGRAPHY.md`.

## Public projection

`harness/benchmark/render/view.py` lists each field that the public pages and data files hold. A field without a list entry stays in the run directory. A suite with a private extension or with a case outside the cohort `public` stays out. The page states the count and names nothing. Raw outputs and evidence files stay in the run directory. The knowledge base statistics pass the public projection of `eng_sk kb-stats`.

## Export a run

```sh
python -B -m harness.benchmark.render.export RUN
python -B -m harness.benchmark.render.export RUN --apply
python -B -m harness.benchmark.render.export RUN --apply --reference
```

Run the command in a checkout with the project interpreter. The first form checks the run and lists the files. It writes nothing. `--apply` writes `runs/<run name>/`, `runs.json` and `index.html` below `docs/benchmarks/`. `--reference` shows the run on the entry page. Review the change with `git diff` before a commit. A benchmark run never calls this step.

The step writes nothing and exits with code 2 in these conditions:

- The verification of the run fails.
- The run holds a private suite or case.
- `public/` holds a file that no renderer made.
- The scan finds a path, an email address, a network address, a secret, document metadata, a name of the computer or of its user, or a private label.
- An exported run of the same name has other content.
- `--reference` names a run that is not complete, or a run of the profile `quick`.

A person can accept one reviewed finding with `--allow TEXT`, and add a text to refuse with `--private-term TEXT`. An exported run keeps its folder and its address when another run becomes the reference run.

The scan reads text only. It cannot find a private fact that has none of these forms. Read the pages before a publication.

## Checks of the site

`tests/test_benchmark_pages.py` renders the front matter, `relative_url` and the layout with a small static renderer of the tests. It is not Jekyll. A Jekyll build checks the site before a publication.
