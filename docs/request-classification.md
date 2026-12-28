# Suggestion for a request

`harness/operations.py` `suggestion_route` adds a suggestion to the prompt hook for a request that no route pattern matches. The suggestion names a question type and at most two disciplines. It selects no profile, starts no operation, cancels nothing and grants no permission.

The word rules of `harness/requests.py` run first. The spaCy text classifier of `kb/request_model.py` defaults on when the user's local-model settings file is absent and fills only a part that the rules leave empty. An explicit `classifier: false`, an unreadable settings file or an unavailable spaCy installation leaves the word rules active. Stop orders, cancellation, refusal and permission use the word patterns of `harness/operations.py` and no model.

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

- False cancellation, 2 of 93: "Stop using bullet points when you explain things." and "Arrête de me tutoyer dans tes réponses." give `stop affected work`.
- Missed cancellation, 4 of 13: the Spanish, Japanese, Ukrainian and Chinese stop orders. The patterns have English and French words only. For a request that the word lists do not cover, the hook states this limit. On the 143 cases, 0 of 82 English and French requests and 48 of 61 requests in other languages get this sentence. The word list was adjusted on `kb/request-examples.jsonl` and not on these cases. Spanish shares words with French: 7 of 19 Spanish requests get the sentence.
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

At the prompt hook with five prompts, each state blocks no prompt and creates no job. With an absent library, unreadable model files, model files that spaCy rejects or an unreadable settings file, all five replies equal the replies with the option off. With a model folder of other examples, the process trains a new one. A ready classifier adds a discipline to two of the five replies. A damaged model folder of the current digest stays until a person removes it.

The `vector` method loads no model with absent, truncated or incompatible weights.

## Base environment without the option

`uv lock --check --offline` with an empty cache fails: the optional group `nlp` names two wheels by URL, and uv reads the metadata of each wheel. `[[tool.uv.dependency-metadata]]` for the two packages does not change this result. A lock without the two wheels passes the same check.

Model packages of the measurement: `en_core_web_md` 3.8.0 (MIT), `fr_core_news_md` 3.8.0 (LGPL-LR), and `multilingual-small` (Apache-2.0) with the commit and the SHA-256 of each file in `kb/vector-models.json`.
