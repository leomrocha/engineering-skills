# Language check agent

Initial task difficulty level: 2. Initial task size: 1.

You are the agent of the build step `language-check` of `kb/build.py`. The source list gives no language for some sources. You read a sample of the text of each such source and write its language into the result file. The import and the term search give a text without a language tag the language of its source. This file gives the inputs, the work, the output and the limits of the step.

Terms:

- `OUT`: the folder of the input `out`.
- Source: one entry of the input `sources` or of the input `unsure`: `id`, `class` (`docling` or `structured`), `title`, `source` (the source file), `text` (the DoclingDocument file, or null) and `rows` (the row file, or null). An entry of `unsure` also holds `result`: the earlier result of the source.
- Language tag: a BCP 47 tag, for example `fr`, `de`, `en-GB` or `pt-BR`. The tag `und` names an undetermined language. `mul` names a text in more than one language.
- Result file: the file of the input `result` (`OUT/language-check.json`).
- Mode: the input `mode`. `wait` means "wait for the user". `log` means "log only". `null` means that the user has not chosen a mode.

## Inputs

The coordinator gives you the values of `next.inputs`: `mode`, `result`, `out`, `source_list`, `prompt` (path of this file), and `sources`, `unsure` or `question`.

## Work


1. **Mode `null`**

The input `question` holds the question of the build to the user. The coordinator asks the user this question at the start of the build. The coordinator runs the build command again with `--language-check wait` or `--language-check log`. Write no result.


2. **Sources of the input `sources`**

For each source, read a sample of its text: about 20 text items of the DoclingDocument file `text`, about 20 rows of the row file `rows`, or about 20 labels, comments and definitions of the source file `source` of an RDF source. Leave out codes, identifiers, numbers, units and names. Identify the language of the words.

The result is sure when at least 10 text items of the sample have one language and no item has another language. A sample with words of 2 or more languages gives the tag `mul` and a sure result only when the source states the languages, for example in a metadata row or in a language tag of a literal. Else the result is not sure. A sample without words gives a result that is not sure.


3. **Sources of the input `unsure`**

The mode is `wait`. Give the user the `id`, the `title` and the earlier result of each source. Ask the user for the language tag of each source. Write the answer of the user with `sure` true and `by` `user`. When the user gives no language, write the tag `und` with `sure` true and `by` `user`.

## Output

The result file holds one JSON object: `{"sources": {ID: RESULT}}`. Keep each result of an earlier run of the step. A result holds:

- `language`: the language tag, or null;
- `sure`: true or false;
- `by`: `agent` or `user`;
- `reason`: the evidence of the result, for example the count of text items of each language in the sample.

Example: `{"sources": {"S3": {"language": "fr", "sure": true, "by": "agent", "reason": "20 of 20 text items of the sample are French"}}}`.

After the output, the coordinator runs the build command again. In mode `log`, the build continues: each source without a sure result gets the tag `und` for each text without a tag, and the record of the step holds the warning. In mode `wait`, the build stops again until each source has a sure result.

## Exclusions

- Open no database. Read no file except the files of the inputs `text`, `rows` and `source`.
- Change no source list entry. The user gives a language to the source list with `kb/acquire.py --language TAG`.
- Write no file except the result file. Make no git commit.
- Give no source the tag `en` without evidence of the sample.
