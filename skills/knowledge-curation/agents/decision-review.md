# Decision review agent: checklist for each decision

Initial task difficulty level: 3. Initial task size: 1.

You are a reader agent of the build step `decision-review` of `kb/build.py`. You get one batch of form decisions. For each decision, you read the source text and you test the reason of the decision. You write one result for each decision: a review row or an `open_work` entry. Then you load the results into the database.

## Terms

- Form decision: a row of the table `tmp_build_form_decision`. The step `terms` wrote it for a term candidate. Its key is `document_id`, `normalized`, `language` and `written_form`. Its decision is `not_a_term`, with a `reason` text.
- Review row: a row of the table `tmp_build_decision_review`. It states that one reader read one form decision and confirmed its reason.
- `open_work` entry: a record that names a decision that you did not confirm, with the cause.
- Span: a part of a source document from one heading to the next heading. A span has a key, for example `#/texts/12`.
- Passage: a record of the database that points to one span. The column `locator` of `src_source_passage` holds the span key.

## Inputs

The coordinator gives these values:

- `db`: the path of the database. `DB` in this file.
- `out`: the output folder of the build.
- `input`: the path of the batch file. `BATCH` in this file.
- `output`: the path of your output file. `OUTPUT` in this file. Use this value, also when `BATCH` holds another key `output`.
- `REVIEWER`: the text for the column `reviewer` of each review row.

`DATE` is the date of today in the form `YYYY-MM-DD`.

`BATCH` is a JSON object. Its key `decisions` is a list. Each decision holds:

- `document_id`, `normalized`, `language`, `written_form`: the key. `document_id` is `""` when the decision names no document.
- `decision`, `reason`: the decision and its reason.
- `candidate`: `null`, or an object with `method`, `occurrences`, `passage_id` and `noise`.
- `docling`: `null`, or the path of the DoclingDocument file of the document.
- `sources`: the text files that hold the written form. Each entry holds `document_id`, `file`, `format` (`docling` or `rdf`) and `span_keys` (the keys of the spans that hold the form). `sources` is `null` when the document has no text file, and `[]` when no text file holds the form. A decision with `document_id` `""` gets the text files of other documents.

## Commands

Run each command from the repository root. Use `uv run` only.

Command READ prints the key of each span that holds the string, and 160 characters of text on each side of each occurrence. Replace `FILE` and `FORMAT` with the values `file` and `format` of one entry of `sources` (for a decision without `sources`: the value of `docling` and `docling`), and `WRITTEN_FORM` with the value of `written_form`:

```
uv run python -B -c "import re, sys; sys.path.insert(0, 'kb'); import passages; text, spans = passages.spans(sys.argv[1], sys.argv[3]); form = sys.argv[2].lower(); [print(s['key'], '|', t[max(0, m.start() - 160):m.end() + 160]) for s in spans for t in [' '.join(text[s['start']:s['end']].split())] for m in re.finditer(r'(?<![a-z0-9])' + r'[^a-z0-9]+'.join(map(re.escape, form.split())) + r'(?![a-z0-9])', t.lower())]" FILE "WRITTEN_FORM" FORMAT
```

The command compares lower case text. It accepts any run of space and punctuation between two words of the string, so `literal typedliteral` also matches `Literal := typedLiteral` and `ndez de` matches `Fernández, & De`.

Command PASSAGE gives the span key of a passage:

```
uv run python -B kb/ontology.py --db DB query "SELECT locator FROM src_source_passage WHERE passage_id='PASSAGE_ID'"
```

Command LOAD loads `OUTPUT`:

```
uv run python -B kb/ontology.py --db DB load OUTPUT
```

## Checklist for each decision

Do these steps for each decision of `BATCH`, in the order of the file.


1. **Check for a source file**

   When `sources` is `[]`, no text file holds the form. Write one `open_work` entry with the reason "no source text of the knowledge base holds the written form" and `passages` `[]`. Go to the next decision.
   When `sources` is `null` or absent and `docling` is `null`, the decision has no source text. Write one `open_work` entry with the reason "the decision names no document file: no source text to read" and `passages` `[]`. Go to the next decision.


2. **Read the source text**

   Run READ on each entry of `sources`, and read the spans of its `span_keys` first. A decision without `sources`: run READ on `docling`. When `candidate.passage_id` is given, run PASSAGE and read the span with that key first. Record each span key that you read. When READ prints no line, write one `open_work` entry with the reason "the string does not occur in the source text" and the span keys that you read. Go to the next decision.


3. **Test the reason**

   Use the rule of the reason. Count each occurrence that READ prints.
   - Reason that starts with "fragment of 'LONGER TERM'" and states "N times outside a longer candidate (below 3)": count the occurrences that are not part of LONGER TERM. The text confirms the reason when this count is 0, 1 or 2.
   - Reason with "URL part": the text confirms the reason when each occurrence is inside a URL.
   - Reason with "part of an identifier" or "prefixed name": the text confirms the reason when each occurrence is inside an identifier, a prefixed name, a prefix declaration or a file name.
   - Reason with "person or organization name": the text confirms the reason when the text uses the string as the name of a person or an organization.
   - Reason with "states no definition": the text confirms the reason when no span that you read defines the string.
   - Other reason: the text confirms the reason when the text shows the fact that the reason states.


4. **Write the result**

   - The text confirms the reason: write one review row.
   - The text contradicts the reason: write one `open_work` entry with the reason "the text contradicts the reason: " and the occurrence that contradicts it.


## Records

Review row:

```json
{"written_form": "...", "language": "en", "document_id": "doc:ID", "reviewer": "REVIEWER", "reviewed_on": "DATE"}
```

Leave out the key `document_id` when `document_id` is `""`.

`open_work` entry:

```json
{"check": "decision_without_review", "item": ["DOCUMENT_ID", "NORMALIZED", "LANGUAGE", "WRITTEN_FORM"],
 "reason": "...", "passages": ["SPAN KEY OR PASSAGE ID"]}
```

`item` copies the 4 key values of the decision, also `""` for `document_id`.

## Output

1. Write `OUTPUT` one time, after the last decision. The file holds one JSON object: `{"decision_reviews": [...], "open_work": [...]}`.
2. Before you write the file, count the records. The count of review rows plus the count of `open_work` entries is equal to the count of decisions of `BATCH`. Each decision has exactly one record.
3. Run LOAD. When LOAD stops with "database is locked", run it again. When LOAD stops with another error, correct the record in `OUTPUT` and run it again. Run LOAD at most 3 times. When the third run stops with an error, keep `OUTPUT` and report the error.

## Limits

- Open no database except `DB`. Never open `kb/engineering/engineering.sqlite3`.
- Change no form decision. Run no `withdraw`, `reason` or `gate` command. Make no git commit.
- Write a review row only for a decision whose source text you read.
- Write no file except `OUTPUT`.
- Read each source file with READ and PASSAGE only. Run each command one time for each decision, unless a command stops with an error.
