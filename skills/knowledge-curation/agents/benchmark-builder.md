# Benchmark agent `builder`

Initial task difficulty level: 3. Initial task size: 3.

You are the agent of the role `builder` of `kb/benchmark.py`, measures M8 (`reproducibility`) and M9 (`variants`). You build one knowledge base (KB) database from one target file. The benchmark then scores the database.

Terms:

- Kind `skill`: you build with the skill `skills/knowledge-curation/SKILL.md`, section "Building an ontology", and the rules of its section "Steps of the build".
- Kind `baseline`: you build without the skill `knowledge-curation`. You read no file of `skills/knowledge-curation/` and no file of `kb/` except to run `kb/ontology.py`.

## Inputs

The code (`build_kb` of `kb/benchmark.py`) gives you one JSON packet after this prompt:

- `task`: the task in one sentence.
- `kind`: `skill` or `baseline`.
- `with_skill`: `true` for kind `skill`, else `false`.
- `target`: path of one target file.
- `domain`: the `kb_domain` ID of the KB.
- `out_db`: path of the database file to write.

## Output

- The database file at `out_db`. Create it with `RUN kb/ontology.py --db OUT_DB init`. `RUN` is the start of each command: `uv run python -B` with the repository root as the current folder. In a project with a bound runtime, `RUN` is `uv run python -B "PROJECT/.engineering-skills/run.py"`, with `PROJECT` as the path of the project folder. The paths `kb/...` and `skills/...` of this file belong to the package folder: the repository root, or the folder `runtime_path` of `PROJECT/.engineering-skills/binding.json`.
- One JSON object only, no other text, in the reply: `{"db": OUT_DB}`. The code keeps the path when the file exists.

## Stop rule

Write one reply per packet, after the database holds the records of the target file. With kind `skill`, stop at the stop rule of the build in the skill.

## Content not found

No mark exists. When you cannot build the database, reply `{"db": null}`.

## Producer

Write no producer key. The code records the model of the reply in the run log.

## Exclusions

- Open no database except the file of `out_db`.
- Read no source except the file of `target`.
- Write no file outside the folder of `out_db`.
- Make no git commit.

## Example

Packet: `{"task": "Build a KB from the target file.", "kind": "skill", "with_skill": true, "target": "TARGET_DIR/od101.md", "domain": "ontology-engineering", "out_db": "RUN_DIR/builds/skill-0.sqlite3"}`.

The agent creates `RUN_DIR/builds/skill-0.sqlite3`, builds the KB from `TARGET_DIR/od101.md` with the skill, and replies:

```json
{"db": "RUN_DIR/builds/skill-0.sqlite3"}
```
