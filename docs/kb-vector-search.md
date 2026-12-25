# Search by meaning with local vectors

Vector search is OFF until the operator turns it on. It finds records that have no word of the query, for example an English page for a French question. The word search stays active and gives its rows to the joined result.

## Turn it on and off

```sh
eng_sk /eng_sk_vectors on
python -B kb/vector_index.py build --db PATH_TO_KNOWLEDGE_BASE.sqlite3
eng_sk /eng_sk_vectors status
eng_sk /eng_sk_vectors off
```

`on` downloads the selected model once, from a fixed commit, and compares each file with the SHA-256 of `kb/vector-models.json`. The search itself uses no network. The settings belong to the user of the computer: `~/.config/engineering-skills/local-models.json`.

The build adds only absent vectors. A stopped build continues at the next call. Its status is `ready`, `partial` after a stop, or `incomplete` when records of a kind that the build did not read have no vector of the model; `kinds_to_build` then names the kinds. `--seconds N` stops a build after N seconds. The build reads the records in parts of 50,000, so a large knowledge base needs little memory. `--facts text` gives a vector only to the facts with a language, for example names and definitions, and uses their text alone. The word search still finds the other facts. The cache file keeps this choice for the next build, and `--facts all` ends it. The build writes a cache file in `~/.cache/engineering-skills/kb-vectors/` and reads the knowledge base only.

The name of the cache file comes from the path of the knowledge base. After a move of the knowledge base, `rename` keeps the vectors:

```sh
python -B kb/vector_index.py models --db PATH
python -B kb/vector_index.py rename --from FILE --db PATH
```

`models --db` shows the model of the knowledge base, its absent files, the state, and each vector file with its bytes, its rows, its open passes and the count of vectors without a row. It also lists the vector files whose knowledge base does not exist at the earlier path. When the state of the knowledge base changed after the build, `rename` removes the marks of a complete build, and the next `build` encodes only the texts without a vector. `rename` changes no file when the knowledge base of the vector file still exists at its earlier path. A vector file without this path gets the new name, and the reply says that the program did not check the earlier path.

## Models and sizes

`kb/vector-models.json` names the models. `eng_sk /eng_sk_vectors model NAME` selects one. The table `embedding` of the cache file has a column `size`, so one text can have vectors of several sizes and of several models.

A search has two steps. The first step compares the query with the small size of all records. The second step compares all records again with the larger size, and its values give the order. While the larger size loads, the small size answers, and `full_size` of the state is empty. No step leaves a record out. `eng_sk /eng_sk_vectors size N` sets the first size, `eng_sk /eng_sk_vectors full size N` sets the second one, and `full size 0` removes the second step. A new size needs a new build: `--size 256 --size 384`.

## A model for one knowledge base

The project that owns a knowledge base can name its vector model. The key `vectors` of the file `kb.json` beside the database holds the path of a definition file, relative to the folder of `kb.json`:

```json
{"domain": "bridges", "domain_label": "Bridges", "vectors": "../../_local/vectors/definition.json"}
```

An object names one definition for each file of the folder: `{"vectors": {"bridges.sqlite3": "a.json", "roads.sqlite3": "b.json"}}`. A file that the object does not name has no choice.

A definition describes one model. All names and digests of this example are invented:

```json
{
 "version": 1,
 "name": "demo-bridge-encoder",
 "repository": "example-org/demo-bridge-encoder",
 "commit": "1111111111111111111111111111111111111111",
 "license": "Example-1.0",
 "languages": "French, English",
 "type": "transformer",
 "pooling": "cls",
 "max_tokens": 64,
 "lowercase": true,
 "part_characters": 240,
 "query_prefix": "",
 "passage_prefix": "",
 "dense": "projection.safetensors",
 "sizes": [128, 256, 512],
 "size": 256,
 "full_size": null,
 "files": [
  {"path": "config.json", "bytes": 700, "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
  {"path": "tokenizer.json", "bytes": 17000000, "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
   "repository": "example-org/demo-tokenizer", "commit": "2222222222222222222222222222222222222222"},
  {"path": "model.safetensors", "bytes": 1100000000, "sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
  {"path": "projection.safetensors", "bytes": 2400000, "sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd", "local": true}
 ]
}
```

- `part_characters` (1,200 without the field) is the length of one text part, and `lowercase` changes each text and each question to lower case.
- `local` names a file beside the definition file. A file can have its own `repository` and `commit`.
- `full_size: null` removes the second step of the search.
- `type` is `transformer`, `static` or `image_text`. `static` needs `weights`, `tensor` and `tokenizer`, and `image_text` needs `image_side`, in place of `pooling` and `max_tokens`. An unknown field is an error, and the message names the first fault.

The short form names a model of `kb/vector-models.json`: `{"version": 1, "model": "multilingual-large", "size": 256, "full_size": null}`. Absent sizes come from the registry.

```sh
python -B kb/vector_index.py models --db PATH
python -B kb/vector_index.py get-model --db PATH
python -B kb/vector_index.py build --db PATH
python -B kb/vector_index.py build --db PATH --model FILE.json
```

These commands use the choice in `kb.json` first, then the settings of the user, then the default of the registry. A faulty choice ends the command with its reason, and no other model takes its place. `search_kbs` and `find_rules` use the same order. With a faulty choice they answer with the word search and name the reason.

Only `get-model` downloads. It first prints the repository, the commit, the license, the sizes and the folder. It makes a link to an equal file of another model folder and downloads only the other files. A second `get-model` for the same folder waits for the first one and uses its files. Only `build` writes vectors.

Each choice has its own vector file. A build for a choice changes no vector of the settings. A changed field that changes a vector gives the choice a new vector file and needs a new build. A changed `license`, `languages`, `name` or `sizes` keeps the vectors; a size without vectors needs a new build. A changed entry of `kb/vector-models.json` needs a new name.

## Search modes

When the option is ON, `search_kbs` uses the joined search (`hybrid`), with `page_size` and without it, for a query of three words or more that names no mode. A knowledge base with a choice in `kb.json` also gets it for a query of one or two words. A knowledge base without a choice keeps the word search for them. In a knowledge base with a choice, a query that is one identifier or code, for example `PX20.7` or `r-change-impact`, keeps the order of its word matches, and the records that only the vectors find follow. A code is one text without a space that holds a digit, `:` or `_`, or `-`, `/` or `.` between two letters, or only capital letters. A query of one or two words in quotation marks keeps the word search. `mode="semantic"` uses the vectors only. `mode="auto"` and the other word modes use no vector. A row found by its vector has the field `similarity`. `language`, `subject` and `annotation_filters` apply to the word search only, so a query with one of them gets no vector rank. A source without vectors gives the rows of the word search, and its state `semantic` names the reason.

The state `semantic` of a source names `model`, `size`, `count`, `total` and `index`:

- `ready`: the vectors gave the rank.
- `semantic-loading`: the process loads the model or the vectors, or the comparison needs more time than the search has for it. The limit is 3 seconds, and at most half of the time that the source has left. Repeat the query. When the word search used all of the time, `reason` names the time limit of the source and the argument `time_limit`.
- `semantic-files`: the model has no local files. The reason names the files and `get-model --db`.
- `semantic-missing`: the knowledge base has no complete vectors of this model and size. The reason names the build.
- `semantic-definition`: the definition or the key `vectors` has a fault. The reason names the first fault.
- `semantic-unavailable`: the process gave another fault.

One search can use a different model for each knowledge base. The server compares no `similarity` of two models. The sources alternate by the rank in each source.

The vectors of one source give the 500,000 nearest records. When a source has more, `count` is smaller than `total`, and the field `action` names the call for every record. `vector_limit` sets another count from 1, with no upper limit.

The joined search adds `1/(60+rank)` for the vector rank and `0.3/(60+rank)` for the word rank. Equal scores sort by kind, ID and revision. The joined list holds the records of the vectors and every match of the word search, and the pages of `search_kbs` reach each one.

`similarity` orders records. It is no probability, and a low value does not prove that the knowledge base has no answer.

## Measurement

The numbers are recall@1 and recall@10: the share of the questions with the correct page in the first place and in the first ten places. The corpus has 8,198 pages of the software engineering knowledge base. 99 of its pages have one English and one French question; an independent writer wrote each question from the page. The development part selected the settings. The held-out part has 98 questions.

Held-out part, questions in English and in French, recall@1 and recall@10:

- Words only, BM25 of any subject word: English 0.66 and 0.85, French 0.26 and 0.49.
- `multilingual-small`, size 256: English 0.61 and 0.91, French 0.47 and 0.76.
- `multilingual-small`, size 256 and then 384: English 0.60 and 0.95, French 0.48 and 0.86. The full search with 384 gives the same numbers.
- The joined search, vectors and 0.3 of the word rank: English 0.67 and 0.96, French 0.49 and 0.89.

Complete knowledge base, 197,000 records, `multilingual-small` with 256 and then 384. 50 English and 50 French questions of the held-out part, one correct page each, recall@1, recall@10 and recall@100. Every correct page is in the knowledge base.

- `exact`: English 0 and 0.02 and 0.02, French 0 and 0 and 0.
- `auto`, all kinds: English 0.54, 0.66, 0.80, French 0.08, 0.26, 0.46. One English and 12 French pages have no word of the match.
- `auto`, `kinds=["discovery"]`: English 0.54, 0.72, 0.84, French 0.08, 0.38, 0.52.
- `semantic`, all kinds: English 0.38, 0.74, 1.00, French 0.22, 0.48, 0.78.
- `hybrid`, all kinds: English 0.44, 0.80, 1.00, French 0.22, 0.52, 0.82.
- `hybrid`, `kinds=["discovery"]`: English 0.46, 0.86, 1.00, French 0.26, 0.60, 0.90.

In the vector modes every correct page is a match, so each question without its page in the first rows is a ranking error. On 100 questions of the development part, word weights from 0.15 to 1 changed recall@10 of all kinds by at most 0.06, and 0.3 and 1 gave the highest value in English.

Median time of the first page: `auto` 0.7 to 1.2 seconds, `hybrid` 1.0 to 1.4 seconds, the next page 0.02 seconds. For `auto` with French questions, the next page takes 0.85 seconds. The resident process needs 10 to 16 seconds to load and had 2.1 GB of resident memory with this knowledge base.

Six languages, a question against 98 passages in the same language, recall@1 for English, French, Spanish, Japanese, Ukrainian and Chinese:

- `multilingual-large`, size 256: 0.94, 0.92, 0.92, 0.90, 0.83, 0.95.
- `multilingual-small`, size 256: 0.90, 0.83, 0.86, 0.82, 0.76, 0.92.
- `text-image`, size 256: 0.79, 0.74, 0.83, 0.79, 0.59, 0.78.
- `multilingual-static`, size 256: 0.72, 0.68, 0.69, 0.70, 0.64, 0.77.
- `english-small`, size 256: 0.91, 0.77, 0.68, 0.29, 0.29, 0.38. This model knows English only.
- Word vectors of the spaCy packages `*_md`, mean of 300 values: 0.48, 0.41, 0.42, 0.47, 0.21, 0.45. Each spaCy package has its own vector space, so a question in one language finds no page in another one. The Japanese, Chinese and Ukrainian texts used a simple word split, because the word splitters of these packages are not installed.

Figures, 100 questions among 700 figures, recall@10: the title with `multilingual-small` 0.82 in English and 0.77 in French, the picture with `text-image` 0.57 and 0.58. The title and the picture together reach 0.83 and 0.82, and lose in the first place.

Encoding speed on a laptop with 32 GB beside other work: `multilingual-static` 2,200 parts each second, `multilingual-small` 50 to 64, `multilingual-large` 16.

The translations of the questions and passages come from a language model, and no second reader checked them.

## Comparison of the retrieval methods

`benchmarks/retrieval_methods.py` asks the knowledge server the same ten requests with each method. The records are invented. One small set gives an example of each kind of request and no general rate.

```sh
uv run --offline --no-sync python -B benchmarks/retrieval_methods.py
uv run --offline --no-sync python -B benchmarks/retrieval_methods.py --vectors
```

Without `--vectors` the program loads no model. It runs each method two times and compares the order. Nine requests have a relevant record, with ten relevant records in total. Five restrictions must reach the caller. Requests with the relevant record first, recall, relevant rows of all rows, and missed restrictions:

- exact (`mode="exact"`): 1 of 9, 1 of 10, 1 of 1, 5 of 5. It finds an identifier or an alias only.
- lexical (`mode="auto"`): 8 of 9, 9 of 10, 9 of 16, 3 of 5. It misses the request in another language.
- linked (lexical and the stored links): 8 of 9, 9 of 10, 9 of 26, 1 of 5. The link gives the restriction that shares no word with the request.
- parser (one lexical search for each clause): 8 of 9, 9 of 10, 9 of 14, 3 of 5.
- vector (`mode="semantic"`): 8 of 9, 10 of 10, 10 of 130, 0 of 5. It orders every record, also for a request on another subject.
- combined (`mode="hybrid"`): 9 of 9, 10 of 10, 10 of 130, 0 of 5.

The methods without a model give the same order in each run. The vector methods need a model load of 11 seconds in this run.

## Rank for each sentence

A long task holds several subjects. `sentence_points` in `kb/catalog_ranking.py` ranks the records for the whole task and for each sentence. A record keeps its best text plus half of its points for the whole task, with `1/(20+place)`. 20 tasks that did not choose this formula, 125 expected rules among 12,131 rules, share of the expected rules in the first 20 and 100:

- Words and vectors, whole task: 0.42 and 0.66. With each sentence: 0.70 and 0.86. 16 tasks are better, 1 is worse and 3 are equal.
- Words only, whole task: 0.49 and 0.64. With each sentence: 0.53 and 0.74. 8 tasks are better, 4 are worse and 8 are equal.

`search_kbs` with `kinds=["rule"]` uses the vectors of the rules when the option is ON. The model is the choice of the knowledge base, then the model of the settings. `kb/rule_search.py --build-vectors` writes one file for each choice. The field `vectors` of the source state gives `on` or the reason for an order from words only. This measurement covers rules. Records and pages keep one rank for the whole request.

## Pictures

`text-image` puts texts and pictures in one vector space. A build with `--images FOLDER` gives each media record one more vector, from the picture file that `metadata_json.image_file` names below the folder.
