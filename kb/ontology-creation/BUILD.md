# Build of the ontology of ontology creation

This file lists the build scripts, the passage maps, the variables, the tools and the commands of iterations 1 to 3.
Iteration 4 of `_local/implementation/impl-workflow-plan.md` moved these files into the repository (point 16).


## Folders

- `build/`: the build scripts. `build/paths.py` gives every path to the other scripts.
- `build/gen/`: iteration 1. `build.py` writes `seed.json`, `records.json`, `occurrences.json` and the database of this folder.
- `build/it2/`: iteration 2. `build.py` writes `WORK_DIR/it2/records_it2.json`. `maps.py` writes `WORK_DIR/it2/maps/` and `WORK_DIR/it2/spans/`. `pipeline.py` builds `WORK_DIR/it2/candidate.sqlite3`.
- `build/bin/`: iteration 3. `mkmaps.py` writes the passage maps. `triage.py`, `classify.py`, `build.py`, `run.sh` and `merge.py` write the iteration 3 records.
- `build/it3/`: `mkmap.py` prints the passage map of one source.
- `build/tools/`: `h2t.py` prints the text of an HTML file. `owlparse.py` prints the classes of an RDF/XML file as JSON.
- `build/extract/`: `extract.sh` writes the text extracts of the PDF sources.
- `maps/`: one passage map per source (`S001.json` to `S039.json`) and `_index.json`. A map links each span key of `kb/passages.py cut` to a passage ID of the database.


## Variables

- `SOURCE_DIR`: folder of the source files. Value: `/Users/lrocha/projects/engineering-skills/_local/sources/`. Each file name starts with the source ID, for example `OC-S013.html`. `SOURCE_DIR/REGISTER.md` lists the files. Every script reads sources only from `SOURCE_DIR`. A script stops with a message when `SOURCE_DIR` is not set. No script fetches a URL.
- `WORK_DIR`: folder of the work files. Default: `tmp/build-it3` of the repository.
- `MAP_DIR`: folder of the passage maps that the scripts read and write. Default: `WORK_DIR/maps`.
- `OUT_DIR`: output folder of `build/extract/extract.sh`. Default: `WORK_DIR`.
- `DB`: database of `build/it3/mkmap.py`. Default: `kb/ontology-creation/ontology-creation.sqlite3`.
- `AS_OF`: as-of date (YYYY-MM-DD) of the current views of `kb/ontology.sql` and of `reason` (point 18). When `AS_OF` is not set, the key `as_of` of `kb/ontology-creation/checks.json` gives the date. Else `build/paths.py` gives `2026-12-07`, the date of `reason --as-of` of the builds of iterations 1 to 3. A script stops with a message when the value is no date.

`build/paths.py` finds the repository root above its own file. A script holds no local path.

`paths.AS_OF` gives the as-of date to the scripts. `gen/build.py`, `it2/pipeline.py`, `bin/find.py` and `bin/run.sh` pass it to `--as-of` of `kb/passages.py find`, `kb/ontology.py reason`, `closure`, `coverage` and `structure`. `bin/forms.py`, `bin/build.py` and `it2/pipeline.py` read the current views through `paths.connect(DB)`. `paths.connect` registers the SQL function `as_of_date()` on the connection (`kb/ontology.py` function `use_as_of`). On a database that stores other views than `kb/ontology.sql`, the connection reads the views of `kb/ontology.sql` as temporary views (`kb/ontology.py` function `schema_views`). The database file stays unchanged.

An entry of `maps/_index.json` names its file with two fields: `root` (`SOURCE_DIR` or `WORK_DIR`) and `file` (the path below that root). `paths.index_path(entry)` gives the full path.


## Two destinations

- `tmp/build-it3/` holds the work copy. It is git-ignored. The scripts write their work files there.
- `kb/ontology-creation/` holds the committed copy of the scripts, the maps and this file.

After a change of a script or a map in one destination, copy the file to the other destination.


## Tools

The build of 2026-12-08 used these versions:

- Python 3.13.5, with the `sqlite3` module on SQLite 3.49.1. The scripts use the Python standard library only.
- Poppler 26.06.0: `pdftotext`, `pdftoppm`.
- Tesseract 5.5.2 with Leptonica 1.87.0, language `eng`.
- git 2.54.0: `run.sh` and `extract.sh` find the repository root with `git rev-parse --show-toplevel`.


## Commands

Set the variable first:

    export SOURCE_DIR=/Users/lrocha/projects/engineering-skills/_local/sources/

Text extracts of the PDF sources S024, S025, S026 and S030. The script writes `WORK_DIR/txt/` and `WORK_DIR/ocr/`:

    kb/ontology-creation/build/extract/extract.sh

The command writes `ontology101`, `methontology-1997`, `gruninger-fox-1995` and `bfo2-reference`, each as `.txt` (`pdftotext`) and `.layout.txt` (`pdftotext -layout`). S026 holds page images. `pdftoppm -r 300 -gray` writes one image per page, and `tesseract` reads each image. The command joins the pages into `gruninger-fox-1995.ocr.txt`. On 2026-12-08 the 9 extracts were equal byte for byte to the extracts of iteration 3.

Passage maps from a database:

    python3 -B kb/ontology-creation/build/bin/mkmaps.py kb/ontology-creation/ontology-creation.sqlite3

The command reads `SOURCE_DIR`, the extracts of `WORK_DIR/txt/` and the passages of the database. It writes `MAP_DIR/S001.json` to `MAP_DIR/S039.json` and `MAP_DIR/_index.json`. On 2026-12-08 the command ran on a copy of the committed database, and the 40 files were equal byte for byte to the files of `maps/`.

Passage map of one source:

    python3 -B kb/ontology-creation/build/it3/mkmap.py S024 WORK_DIR/txt/ontology101.layout.txt text

Iteration 1. The command overwrites `seed.json`, `records.json`, `occurrences.json` and `ontology-creation.sqlite3` of `kb/ontology-creation/`:

    cd kb/ontology-creation/build/gen && python3 -B build.py

Iteration 2. `maps.py` writes the maps and spans that `build.py` reads. `pipeline.py` imports `build.py`, so the last command runs `build.py` too:

    cd kb/ontology-creation/build/it2 && python3 -B maps.py DB && python3 -B pipeline.py

Iteration 3. `DB` is the database at the start of the step. `forms.py` writes the form list that `classify.py` and `build.py` read. `triage.py` writes `work/cand.json`. `build.py` writes `work/rec_it3.json` and `work/withdraw2_it3.json`, which `run.sh` loads:

    python3 -B kb/ontology-creation/build/bin/forms.py DB WORK_DIR/work/forms.json
    python3 -B kb/ontology-creation/build/bin/triage.py DB
    python3 -B kb/ontology-creation/build/bin/classify.py
    python3 -B kb/ontology-creation/build/bin/build.py DB
    kb/ontology-creation/build/bin/run.sh
    python3 -B kb/ontology-creation/build/bin/merge.py

`merge.py` writes `WORK_DIR/out/records.json` and `WORK_DIR/out/occurrences.json`. Copy both files to `kb/ontology-creation/`.

Rebuild of the database from the committed records (`kb/ONTOLOGY.md`, section "Commands"):

    python3 -B kb/knowledge.py --db candidate.sqlite3 build --seed kb/ontology-creation/seed.json
    python3 -B kb/ontology.py --db candidate.sqlite3 init
    python3 -B kb/ontology.py --db candidate.sqlite3 load-owl2rl
    python3 -B kb/ontology.py --db candidate.sqlite3 load kb/ontology-creation/records.json
    python3 -B kb/ontology.py --db candidate.sqlite3 load kb/ontology-creation/occurrences.json
    python3 -B kb/ontology.py --db candidate.sqlite3 reason --as-of DATE

`DATE` is the value of `AS_OF`.


## Checks after a build

The workflow script runs these two commands. No agent runs them. Both commands use the Python version of the section "Tools".

Verification of each text extract (point 15). The command reads one extract file of `WORK_DIR/txt/` or one source file of `SOURCE_DIR`:

    python3 -B kb/ontology.py --db kb/ontology-creation/ontology-creation.sqlite3 verify-extraction FILE [--edition ID] [--on DATE]

The command computes `text_sha256` of the file bytes and the span count of the file. It sets `span_count` and `verified_on` of each extraction record with that digest. `--edition` limits the records to one edition. `--on` gives the date of `verified_on`; the default is the date of today. The command stops with an error when no extraction record holds the digest of the file. On 2026-12-09 the committed database held 0 extraction records. The load of the extraction records comes before this command. `kb/ONTOLOGY.md`, section "Records", item 16, gives the options.

Check list of the knowledge base (point 6):

    python3 -B kb/ontology.py --db kb/ontology-creation/ontology-creation.sqlite3 gate

`gate` reads `kb/ontology-creation/checks.json` and stops with an error when that file is absent. `gate` writes `tmp/gate/gate.json` in the current directory. The rebuild check of `gate` runs `export-records` on the database. Then it runs `knowledge.py build` with the seed of the key `rebuild.seed`, `init`, `load-owl2rl` and `load` of both exported files, and compares `rows_sha256` of both databases. `kb/ONTOLOGY.md`, section "Gate", gives the keys of `checks.json` and the fields of the output.


## Work inputs

The scripts of iterations 2 and 3 read work files of `WORK_DIR`. No script of `build/` writes these files:

- Iteration 2: `it1.sqlite3`, `parser_terms.json`, `text/`, `it2/iao.json`, `it2/bfo.json`, `it2/iao_defs.txt`, `it2/new_terms.txt`, `it2/xsd_terms.txt`, `it2/rewrites.json`, `it2/summaries.json`, `it2/summary_rewrites.json`.
- Iteration 3: `work/agg.json`, `work/inhead.json`, `work/keep.json`, `work/manual.json`, `work/cand.sqlite3`, `work/fix_it3.json`, `work/withdraw_it3.json`, `work/extra_summaries.json`, `work/extra_*.json`.
- Iteration 1: `oc/bfo.json` and `oc/iao.json` (`build/gen/data_upper.py`).

The extracts of iteration 2 in `WORK_DIR/text/` use other file names than `extract.sh`, for example `methontology-1997.ocr.txt` and `bfo2.txt`.

The text extracts and the work inputs stay in `tmp/`. They hold text of the sources, and `seed.json` states that the source copies are not redistributed.


## Files of the work copy outside the committed copy

These folders of `tmp/build-it3/` hold work files of reviews and patches. They build no record, and they stay in `tmp/`:

- `rev/`, `it3rev/`, `fable_op/`, `it4-opinions/`: review queries and review copies.
- `it3patch/`: the scripts that changed `kb/passages.py`, `kb/ontology.py`, `kb/ONTOLOGY.md` and `skills/knowledge-curation/SKILL.md`. The commits of iteration 3 hold these changes.
