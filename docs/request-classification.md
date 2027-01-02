# Suggestion for a request

`harness/operations.py` `suggestion_route` adds a suggestion to the prompt hook for a request that no route pattern matches. The suggestion can name a question type and multiple disciplines. It selects no profile, starts no operation, cancels nothing and grants no permission.

For suggestion classification, the optional classifier examines the full prompt after client-block removal first; the suggestion word rules examine all active clauses second. The hook passes task context separately and reuses one classifier result during correction retries. The classifier defaults on when the user's local-model settings file is absent. An explicit `classifier: false`, an unreadable settings file, missing weights or a worker failure leaves the word rules active. The worker loads matching cached weights and does not train a model on a cache miss. Deterministic route rules handle stop orders, cancellation, refusal and permission before classification. A model score grants no permission.

The request reader recognizes a final `No edits.` restriction after whitespace even when the preceding text has no sentence separator. The reader accepts capitalization and whitespace variations, and treats `there are no edits` as a description. The reader masks quoted text before it checks that restriction. The reader retains an independent edit request alongside the refusal.

## Retain discipline keyword matches

For routed and unmatched requests, the hook records eligible keyword matches in `classification.word_discipline_matches` inside the private `message_interpretation`. The matcher uses active clauses, excludes source quotations, fenced data and explicit scope restrictions, and stores each distinct normalized term under the discipline ID and its `strong` or `weak` match tier. The scorer removes weak terms that occur within strong terms for the same discipline. It ranks the remaining terms using two points for a strong match and one point for a weak match. `classification.word_disciplines` contains rows that score at least two points. The suggestion applies its ordinary-language rules and display preference to its candidate list. `suggest(..., complete=True)` returns every candidate that survives those rules.

For example, `The motor appears in the film.` records the weak term `motor` for the mechanical and electrical engineering disciplines. Neither discipline reaches two points. A live hook can publish `message_access` without a suggestion or writer response. Follow `message_access.expand` through `eng_sk recall` under the same project, actor and session. When a record spans several pages, follow each `next.arguments.after` until the last page. The public hook reply omits the match inventory.

If the owner refuses storage, the hook reports `refused`. If private storage fails, the hook reports `unavailable`. Both states omit the continuation handle and preserve the advice and writer guidance that fit the host limit. Resubmit the same eligible request with the current permissions to regenerate the inventory. If the original request is unavailable, its keyword evidence remains unavailable.

## Read classifier coverage and settings

`local_models.classify_detailed` returns inference version 2, the state and cause, each batch's scores and weight identity, the worker revision, elapsed time, examined character range and a continuation pinned to the text, context, worker revision and known weight identity. It sends context separately. The worker classifies the context as a separate JSON text with the same cached pipelines and returns its scores as advisory context evidence. A context error leaves the request scores available; context scores grant no authority. The worker keeps a whole term together when the transport envelope allows it. When a term exceeds the envelope, `split_terms` identifies the model's incomplete term context. The hook keeps every score, contradiction, coverage span and continuation in the scoped version 1 `message_interpretation` when storage is permitted; the visible `message_access` field gives the continuation command when private storage works. An unavailable or refused access status leaves the exact interpretation unavailable for an affected action.

`local-models.json` accepts positive integers for `discipline_results` and `template_results` (default 3 each), `input_characters` (default 40000) and `timeout_ms` (default 250). Invalid values fall back individually and `invalid_settings` identifies each one. `discipline_results` limits visible suggestion names and classifier scores while the scoped interpretation keeps every score. A whole term can extend beyond the configured batch size when it fits the worker envelope.

For example, `classify_detailed("Why does the pump overheat?")` returns `state: success` with batch scores when the cached classifier answers. A first call can return `loading` while the worker loads the cache. Retain the returned batches and pass `coverage.continuation` as `continuation` with the same text and context to retry. For `missing` or `failure`, restore a matching cache or use the word-rule result; no request trains a replacement. A changed input or worker revision requires a new classification.

## Compare the methods

```sh
python -B tools/evaluation/request_comparison.py --work FOLDER
python -B tools/evaluation/request_comparison.py --work FOLDER --states
```

The first command writes `results.json`: one row for each case, each method and each measure, the resources, the package versions, the licences, the thresholds and the digests of the corpus. The second command writes `states.json`: the prompt hook with the classifier in each state.

`tools/evaluation/request-cases.jsonl` has 143 invented cases: 37 with split `dev` and 106 with split `heldout`. Only the `dev` cases set a threshold or justify a change of a rule. One author wrote the cases and the changes, and the author knew the rules. No second reader checked the translations.

Methods:

- `rules`: the word rules.
- `parser`: a linear model over the features of the dependency parser of `en_core_web_md` or `fr_core_news_md`, trained on `kb/request-examples.jsonl`. English and French only.
- `classifier`: the text classifier of `kb/request_model.py`.
- `vector`: the nearest example of `kb/request-examples.jsonl` by the first 256 values of `multilingual-small`.
- `rules+classifier`, `rules+vector`, `all`: a later method fills a part that an earlier method leaves empty.

An answer is right when the question type is equal and the first discipline is permitted, or both give no discipline. Every method reads the clauses that `active_clauses` keeps: quoted text and negated clauses are absent.

## Held-out result

The following measurements describe the earlier rules-first implementation. They do not measure the current classifier-first hook.

Right answers, of 106: `rules` 59, `parser` 41, `classifier` 41, `vector` 53, `rules+classifier` 59, `rules+vector` 58, `all` 60. A method that answers nothing scores the cases that expect nothing.

Error kinds for `rules+classifier`, the method of the product, and for `rules+vector`:

- Question type correct, of 32: 12 and 24. Wrong, of 106: 1 and 18.
- First discipline correct, of 65: 22 and 43. Wrong discipline, of 65: 0 and 10.
- A suggestion for a request without an engineering subject, of 41: 2 and 9.
- No suggestion for an engineering request, of 65: 37 and 10.

The top two disciplines give the same numbers as the first discipline.

Right answers by language for `rules+classifier` and `rules+vector`: English 21 and 16 of 30, French 19 and 17 of 28, Spanish 6 and 7 of 12, Japanese 4 and 5 of 12, Ukrainian 5 and 7 of 12, Chinese 4 and 6 of 12.

The product uses no vector. `vector` has the threshold 0.55 from the `dev` cases. The `dev` cases select the threshold 0.65 for `rules+vector`, with 22 of 37 against 21 for `rules`. At 0.65 the held-out cases give 62 right answers against 59 for `rules`, 9 wrong question types against 1 and 9 wrong disciplines against 0.

## Stop orders

The patterns give the same stop decision for every method. On the held-out cases:

- False cancellation, 2 of 93: "Stop using bullet points when you explain things." and "Arrête de me tutoyer dans tes réponses." gave `stop affected work` in the earlier comparison. The present hook treats these as presentation corrections.
- Missed cancellation, 4 of 13: the Spanish, Japanese, Ukrainian and Chinese stop orders in the earlier comparison. The present deterministic stop rules cover unambiguous work and task cancellation in those languages. A regression check of the same 143 known cases through the normal hook found no control mismatch. This check is not a new held-out evaluation. Language coverage notices remain advisory for other requests.
- Wrong scope of a stop order, 0 of 13.

## Resources

Apple M4, 10 processors, 32 GB, macOS 27.3, Python 3.12.11, spaCy 3.8.21 (MIT), torch 2.16.0, transformers 5.27.1. Each method ran in its own process over 143 cases, beside other work (load average 15 to 30). The cold time includes the imports, the load, a build and the first answer.

| Method | Cold time, s | Warm median, ms | Peak memory, MB | Index, bytes | Build, s |
|---|---|---|---|---|---|
| `rules` | 0.2 to 0.4 | 0.3 | 65 | 0 | 0 |
| `classifier`, first start with training | 20 to 30 | 0.6 to 0.8 | 190 to 360 | 19,052,828 | in the cold time |
| `classifier`, trained model in the cache | 2.2 | 0.8 | 190 | 19,052,828 | 0 |
| `parser` | 7 to 16 | 2 to 4 | 876 | 942,336 | 3 to 7 |
| `vector` | 10 to 22 | 14 to 60 | 1,280 | 614,400 | 4 to 7 |

`rules` calls no model. The classifier gets one call for each prompt that reaches `suggestion_route` with an empty part: 106 of the 117 cases that reach it. A suggestion adds 415 to 520 bytes to the context. No measure of manual overrides exists, because the cases have no user.

## Classifier states

The earlier five-prompt measurement found that each tested state blocked no prompt and created no job. The earlier worker trained a new model when its cache did not match. The current worker uses matching cached weights only; the earlier measurements do not establish its current results.

The `vector` method loads no model with absent, truncated or incompatible weights.

## Base environment without the option

`uv lock --check --offline` with an empty cache fails: the optional group `nlp` names two wheels by URL, and uv reads the metadata of each wheel. `[[tool.uv.dependency-metadata]]` for the two packages does not change this result. A lock without the two wheels passes the same check.

Model packages of the measurement: `en_core_web_md` 3.8.0 (MIT), `fr_core_news_md` 3.8.0 (LGPL-LR), and `multilingual-small` (Apache-2.0) with the commit and the SHA-256 of each file in `kb/vector-models.json`.
