# Controlled language for engineering text

For an agent-initiated report of failed, blocked or stopped work, including a short chat notice, use the [interruption report template](../skills/engineering-format/templates/interruption-report.md).

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

**On this page** — [Select Writing, Discussion or Format](#select-writing-discussion-or-format) · [Review a reply and resolve an ambiguous term](#review-a-reply-and-resolve-an-ambiguous-term) · [Audit a release document](#audit-a-release-document) · [Read a sentence with a versioned language](#read-a-sentence-with-a-versioned-language) · [English imperative sentence fixture](#english-imperative-sentence-fixture) · [French infinitive instruction fixture](#french-infinitive-instruction-fixture) · [German key-press directive fixtures](#german-key-press-directive-fixtures) · [Resolve and pin a writing brief](#resolve-and-pin-a-writing-brief)

## Select Writing, Discussion or Format

1. Invoke `engineering-writing` by skill ID when asking for a technical draft, revision, explanation or report. Example request with fixture log row 2 supplied: “Use Engineering Writing. What pressure did the fixture gauge indicate at the test port?” Example answer: “The fixture gauge indicated 8 kPa at the test port.”
2. Invoke `engineering-discussion` by skill ID when asking an engineering persona to interpret evidence or give an engineering judgment. Example request: “Use Engineering Discussion as mechanical engineer. The gauge indicated 8 kPa at the test port with the outlet closed. What does the reading establish about outlet flow?” Example answer: “The gauge indicated 8 kPa with the outlet closed. Determining outlet flow requires a flow measurement with the outlet open.”
3. For an ordinary engineering question with a selected persona, use the project's discussion route. A persona-only request loads the role and waits. From any project subdirectory, set `PROJECT_ROOT` to the absolute path of the project containing the installed helper. The local route and skill resolution commands are:

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py route mechanical-engineer --mode discussion
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-writing
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-discussion
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" scripts/package.py resolve engineering-controlled-language
   ```

4. Invoke `engineering-format` directly for a template. Set `SKILL_DIR` to the installed directory of the skill, for example `$PROJECT_ROOT/.agents/skills/engineering-format` in a Codex CLI project. Render an execution status record from the directory containing `record.json`:

   ```sh
   uv run python -B "$SKILL_DIR/render.py" execution-status record.json
   ```

   ```json
   {
     "result": "Gauge inspection complete.",
     "component": "Fixture gauge",
     "detail": "Closed",
     "classification": "observed fact",
     "conditions": "8 kPa at the test port",
     "claim": "8 kPa",
     "issuer": "Fixture log",
     "locator": "row 2",
     "task_id": "B6",
     "what": "Reading of one gauge",
     "action": "Read gauge",
     "todo": "-",
     "problems": "-",
     "model": "Synthetic fixture",
     "state": "DONE"
   }
   ```

   The renderer returns the heading `Execution Status`, five numbered fields and one table with the columns `Task ID`, `Name`, `What it is`, `Work done`, `Work todo`, `Problems`, `Model` and `Status`. The record field `language` with the value `fr` selects French column names. A missing table cell shows `-`. The missing-field section names each absent field and its location. Other absent fields show `(not supplied)`. The JSON record remains unchanged. The skill [Engineering format](../skills/engineering-format/SKILL.md) defines the columns and status words.

5. The outer skill performs one bounded review of the final wording and requested structure. Direct Format owns the review of its rendered revision. Format used inside Writing or Discussion supplies checks to the existing owner. The review record, when retained by the caller, identifies the request, review owner, exact output revision and disposition. It is an operator record. The drafting workflow has no automatic review log.

## Review a reply and resolve an ambiguous term

1. For a routine answer, compare the draft with the request and supplied evidence in context. Verify the component, claim, units, conditions and requested structure before returning the answer.
2. Use the local checker for a formatted draft or a consequential unresolved term. For example, the fixture drawing identifies the fastener at the test port. A scoped lookup resolves `sample clip` to the noun sense at `fixture/S1`. The verb sense refers to securing the sample. Supply those evidence pins with the original request and draft on standard input.

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/check.py < reply.json
   ```

   ```json
   {
     "request_id": "b6-term",
     "owner": "engineering-writing",
     "original_request": "Name the fixture fastener shown at the test port.",
     "text": "The sample clip is at the test port.",
     "evidence": {
       "fixture-drawing": {"record": "The drawing identifies the fixture fastener at the test port."},
       "selected-sense": {"record": "Sample clip is a fixture fastener.", "snapshot": "<selected digest>", "locator": "fixture/S1"}
     }
   }
   ```

3. Inspect the JSON `inventory`, `checks` and `handoff`. The checker locates spans and preserves the original request in the handoff. Each wording check names its searched forms in `reason` and its expression in `pattern`. The check `project.quantity_anchor` lists each quantity in digits that no evidence text and no request text holds. A match is a text comparison and proves no meaning. Without evidence, this check reports `did_not_run` and names the quantities. It compares no digits in code, in a quotation, in protected text or in a word such as `M8`, and its reason says so. The drafting agent decides the meaning from the drawing and selected noun sense. The answer is “The sample clip is at the test port.” Exit 2 reports invalid input. Check execution and findings are recorded separately in the JSON.
4. If the project binding is unavailable, the installed helper exits 3 with `project runtime binding unavailable`. Writing and Discussion can use their embedded drafting procedure and the supplied project evidence. With a fixture drawing explicitly identifying the sample clip, the answer can still name the sample clip. Describe the unavailable dependency when local assurance is part of the request.

## Verify an authorized revision through the installed checker

Run the following from the disposable project used above. Set `PROJECT_ROOT` to its absolute path. The Python block constructs a confirmation for this example after comparing the stated fact and the instructions. The candidate must preserve the fixture identifier and requested subject. In an actual review the owner supplies the judgment and reason for each candidate.

```sh
uv run python -B - <<'EXAMPLE'
import hashlib, json
from pathlib import Path

def sha(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

request = {"request_id": "guide-revision", "owner": "engineering-writing",
           "original_request": "Name the fixture component.", "text": "The fixture uses `AX`.",
           "mode": "answer", "amendments": [], "pins": {"policy": "fixture-v1"},
           "evidence": {"drawing": "The fixture uses AX."}}
candidate = "The fixture component is `AX`."
before = json.dumps(request, ensure_ascii=False)
Path("original-review.json").write_text(before)
basis = sha(["revision-v2", request, hashlib.sha256(candidate.encode()).hexdigest()])
proposal = {"request_id": request["request_id"], "owner": request["owner"], "text": candidate,
            "confirmation": {"basis": basis, "reviewer": request["owner"],
                "reason": "The drawing names AX and the candidate retains that literal.",
                "facts_scope_order_conditions_preserved": True, "request_answered": True}}
submission = {**request, "operation": "verify_revision", "proposal": proposal}
Path("verified-proposal.json").write_text(json.dumps(submission))
submission["amendments"] = ["Also identify the drawing revision."]
Path("stale-proposal.json").write_text(json.dumps(submission))
EXAMPLE
uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/check.py < verified-proposal.json
uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/check.py < stale-proposal.json
```

The first invocation returns `verified_revision` with `recheck_can_correct: false`. The second returns `unresolved` with `revision_receipt_required`. Both replies hold `guards`: the negation words, the forms of a quantity and the number words that the checker compares between the two texts, and the limit of this comparison. `cannot` and a short form with `n't` count as `not`. Both read stdin and leave `original-review.json` unchanged. The basis covers the full original request object except the transport fields `operation` and `proposal`, plus the digest of the proposed UTF-8 bytes.

## Build, select, retrieve and roll back a private snapshot

1. The project owner provisions `.engineering-skills/private/` with mode 0700 and `issue9-access.json` with mode 0600 under the local OS account. The access record contains `project`, `uid`, `curator`, `recipient`, `purpose`, `policy`, `glossary` and `grants`. Each grant pins `operation`, `edition`, `recipient`, `purpose`, `evidence`, `representations` and `inventories`. An expiry timestamp includes a time zone. For import, promotion and rollback, the caller runs as the configured OS UID and sends the configured recipient, which must equal the configured curator. For lookup, send the configured recipient and purpose and use a lookup grant. Isolate recipients at the OS account level when they must have different file access.
2. Prepare a candidate seed and a separately reconciled source inventory. The seed contains `edition`, `track`, `representations`, `policy`, `glossary` and `units`. Each unit uses the IDs, kind, source locator, parent, physical-page key, references and typed fields required by the runtime. The inventory includes `edition`, `track`, `representations`, per-unit SHA-256 digests in `units`, and `counts` for all kinds and approval categories. Compute JSON digests with UTF-8 bytes, sorted keys, compact separators and literal Unicode. The [authored fixture and inventory generator](../tests/test_controlled_language_import.py) provide the seed and inventory shapes. A candidate-derived inventory exercises the synthetic structure. A publisher source needs independent inventory and operation-specific permission.
3. Save a build request as `build-a.json` with `project`, `recipient`, `purpose`, `edition`, `seed`, `inventory` and `inventory_digest`. The project and edition must match the grant. Use `build-b.json` for a second candidate. In the synthetic example, candidate B retains candidate A and adds one fixture page. The build writes each snapshot into the one file `issue9-snapshots.sqlite3`, where a row that several snapshots hold stands once. It returns the `snapshot` digest of the rows, and each read tests this digest. A file `DIGEST.sqlite3` of an earlier build stays readable. Use that digest in the selection requests.

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py build < build-a.json
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py promote < promote-a.json
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py build < build-b.json > build-b-result.json
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py promote < promote-b.json
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py rollback < rollback-a.json
   ```

   Keep `project`, `recipient`, `purpose` and `edition` in all three selection requests. Set `snapshot` and `previous` to A and null for initial promotion, B and A for the second promotion, and A and B for rollback. A and B are the respective SHA-256 digests. The helper validates the grant, checks retention on promotion and changes the selection pointer atomically. A stale `previous` returns `selection_changed`.
4. Read the selected digest from the private `issue9-selection.json`. Send its edition and snapshot with the project, recipient and purpose. Supply `locale`, `request_id` and `items`. Each item carries `id`, `role`, `domain`, `context` and exactly one of `unit` or `term`.

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py lookup < lookup-selected.json
   ```

   ```json
   {
     "project": "b6-synthetic",
     "edition": "fixture-9",
     "recipient": "fixture-curator",
     "purpose": "qualification",
     "snapshot": "<candidate A digest>",
     "locale": "en",
     "request_id": "case",
     "items": [
       {"id": "sense", "unit": "S1", "role": "caption", "domain": "fixture", "context": "Sample clip at the test port."},
       {"id": "terms", "term": "sample clip", "role": "caption", "domain": "fixture", "context": "Sample clip at the test port."}
     ]
   }
   ```

5. The selected candidate A returns the fixture fastener sense and locator `fixture/S1`. After rollback, the curator can inspect B without changing the selection. The lookup grant must cover B's representation and inventory digests. In this disposable project, create `issue9-candidate.json` from the saved build response and use the same lookup shape with B's digest.

   ```sh
   uv run python -B - "$PROJECT_ROOT" <<'EXAMPLE'
   import json
   import os
   from pathlib import Path
   import sys

   private = Path(sys.argv[1]) / ".engineering-skills" / "private"
   candidate = json.loads(Path("build-b-result.json").read_bytes())
   candidate.pop("counts")
   candidate["rights_record"] = "issue9-access.json"
   pointer = private / "issue9-candidate.json"
   with open(pointer, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
       json.dump(candidate, file)
   query = json.loads(Path("lookup-selected.json").read_bytes())
   query["snapshot"] = candidate["snapshot"]
   Path("inspect-b.json").write_text(json.dumps(query))
   EXAMPLE
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py inspect-candidate < inspect-b.json
   ```

   The result includes `review_candidate: true`, B's digest and the fixture sense. The selection still points to A. For a separately named immutable file, the candidate pointer uses its database basename under `file`. To select that named file later, map its verified digest to its basename in `issue9-access.json` under `snapshot_files` and keep this file for retention checks and rollback. Qualification marked `pending` permits candidate inspection and blocks promotion and ordinary lookup.
6. In the disposable project, remove the lookup grant and repeat the same selected lookup and candidate inspection. Both exit 2 and return `{"diagnostic":"permission_missing","status":"unavailable"}`. Keep private access records, snapshots and retrieved content inside the authorized project.

## Audit a release document

1. Put the complete Markdown text in `text`. Include `request_id`, `owner`, `original_request`, `track`, `authorized_reviewers`, `evidence`, `rule_inventory` and `pins`. Each rule has `id`, `locator` and `namespace`. The pins name `snapshot`, `policy`, `glossary`, `recipient` and `source_inventory`, the canonical JSON digest of the rule array. The evidence register maps stable IDs to the applicable source records. Add applicable `term_evidence` with entry IDs, snapshot and locator, and `required_sections` if known. Each explicit `protected` range includes UTF-8 byte `start`, exclusive `end`, SHA-256 `digest` and `reason`.
2. Run the first read-only call to inventory the requested review. The fixture Markdown is the value of `text` in the input below. Protect the UTF-8 byte interval `start: 18`, `end: 23` with reason `component ID`. The drawing identifies a coil spring and the glossary approves only the season sense.

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/audit.py < audit-inventory.json
   ```

   ```json
   {
     "request_id": "b6-release",
     "owner": "release-owner",
     "original_request": "Audit the fixture caption.",
     "text": "Caption: spring. `AX-12`\n",
     "track": "synthetic",
     "authorized_reviewers": [
       "fixture-reviewer"
     ],
     "rule_inventory": [
       {
         "id": "fixture.sense",
         "locator": "fixture/caption-rule",
         "namespace": "synthetic"
       }
     ],
     "pins": {
       "snapshot": "<candidate A digest>",
       "policy": "policy-1",
       "glossary": "glossary-1",
       "recipient": "fixture-reviewer",
       "source_inventory": "d2c40358f3c074bf7b254d16a908f50a64460f246857bcd41ffa896237436213"
     },
     "protected": [
       {
         "start": 18,
         "end": 23,
         "digest": "e5b625ddfcb4ca55fd64e9cac6aef7bc99bb4d9c8786175c8d67db5b39e7df94",
         "reason": "component ID"
       }
     ],
     "evidence": {
       "drawing": {
         "record": "Caption refers to a coil spring. AX-12 is the component ID."
       },
       "glossary": {
         "record": "The fixture glossary approves spring only for the season."
       }
     },
     "term_evidence": {
       "fixture-caption": {
         "snapshot": "<candidate A digest>",
         "locator": "fixture/caption"
       },
       "fixture-spring": {
         "snapshot": "<candidate A digest>",
         "locator": "fixture/season"
       }
     }
   }
   ```

3. Have an authorized reviewer reconcile every coverage row. Add a `receipts` array to the unchanged request and save it as `audit-reconciled.json`. Each receipt uses the row `key`, initial `review_basis` as `basis`, `reviewer`, `state`, `reason` and evidence IDs under `evidence`. Approved lexical states need an `entry` with pinned term evidence. For the fixture, the word `spring` receives `violation` with the drawing and glossary as evidence. The ID receives `fixed_literal`. Review the caption rule and document-wide coverage with the same inputs.

   ```sh
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/audit.py < audit-reconciled.json
   ```

4. Compare the returned artifact digest with the input Markdown SHA-256 and compare the `review_basis` and coverage keys across both calls. The fixture moves from `incomplete` to `findings` with `coverage_complete: true`, a confirmed wrong-sense caption and identical Markdown bytes. Read `coverage`, `gaps`, `errors`, `local_checks` and `verdict_digest` together. Unsupported rendering and missing receipts leave gaps. A changed input invalidates prior receipts. The release owner records a separate disposition. The audit returns `publication_authorized: false`. The synthetic audit covers the fixture declared in the request.

5. To audit against ASD-STE100 Issue 9, use the same installed command in a project with an authorized selection marked `source_reconciled`.
   1. Set `track` to `issue9`. Supply `source_scope` with `project`, `edition` and `purpose`. Set `pins.snapshot`, `pins.policy` and `pins.glossary` from the selection. Use the authorized lookup recipient in `pins.recipient` and the selected corpus inventory digest in `pins.edition_inventory`.
   2. Supply all 53 writing rule IDs and their source locators under `rule_inventory` with namespace `issue9`. Use the canonical JSON digest of that array for `pins.source_inventory`. The two inventory pins identify different inputs.
   3. Use a selected sense ID or a governed form ID with its sense ID for lexical approval. Pin each term's locator and snapshot. Supply the applicable project domain for technical terms. The reviewer determines which meaning applies to the passage.
   4. Use the pinned lookup recipient for reviewer dispositions. Record separate project dispositions for adjectives and list punctuation for every region. An unavailable source lookup produces `source_lookup_unavailable`. Missing or mismatched Issue 9 rules produce `edition_rule_inventory_conflict`. Both leave coverage incomplete.

## Optional host hook

1. Writing, Discussion, Format and the explicit helper commands operate with hooks disabled. The installer configures project skill discovery. A supported installer target identifies a skill discovery route.
2. A future hook requires a host with a supported hook interface, an implemented adapter for that interface, a verified project binding and explicit owner opt-in for the project. Its scope is diagnostic only. Disable an enabled adapter using its verified host-specific procedure, then repeat the same explicit invocation and check that the host emits no hook diagnostics.
3. This release has no hook adapter or hook enable/disable command. Keep the host hook configuration absent to use the hook-disabled route. An installer host ID outside the supported list receives an invalid-choice error and exits 2 before creating a setup stage. Project setup and project disable commands concern the installed skills and runtime.

## Audit bounded sections

1. On the audit JSON add `"grouping":{"action":"index"}`. Send it through the same installed audit.py command. The index returns section IDs and half-open byte ranges in the original document. Four optional inputs of `grouping` limit one call: `max_sections` (default 2000), `max_bytes` of one section (default 100000), `time_ms` (default 60000) and `max_rows`. The default of `max_rows` follows from `max_bytes` and the count of rules, so a section within the byte limit stays within the row limit. The value `null` removes a limit. A call that reaches a limit returns incomplete coverage with the finished part, `total_sections`, the `setting`, its `limit` and the `needed` value.
2. For each section use `"grouping":{"action":"section","section":"section-1"}` with the full original document and evidence. Only that section's rows, character mapping and checks are returned. Add `source_byte_base` to a local span offset to locate its original byte. Attach the receipts for a section under `grouping.section_receipts["section-1"]`. The section review basis includes the document basis; editing another section invalidates the receipt.
3. For final reconciliation set `grouping.action` to `reconcile` and include the keyed raw section receipts. The tool verifies one section at a time and returns its digest, status and byte range. Submit a cross-section review with `basis` from `cross_section_basis`, ordered `sections`, authorized `reviewer`, `state` (pass or violation), `reason` and evidence IDs. Relay terminology conflicts across sections in that review. The output remains incomplete for missing receipts, a missing cross-section judgment or budget exhaustion. Count and layout constraints that require a whole-document check explicitly fall back to the flat audit.
4. For a batched role-based corpus request, include an item with its own ID, role, domain, context and `"rules_for_role":true` alongside ordinary term requests. Only matching curated rule roles are selected. An unindexed role returns absent. An ambiguous term still returns all senses for judgment. A curator encodes the role labels in each applicable rule's data.roles array. The role query refuses a result larger than 64 rule IDs.

## Read a sentence with a versioned language

`kb/grammar.py` reads a text with a selected language. It gives the tree, each field with its byte range, and typed records. A grammar verdict proves the tested syntax only. The value of a field is a reading of the text and no confirmed fact, so each record has the status `candidate`. The program writes no file, starts no model and gives no permission.

GBNF means GGML Backus-Naur Form. A language definition is one file with the name `NAME.language.json`. It names the grammar files, the fields and the records.

```sh
uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/grammar.py languages
uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/grammar.py read --language minimum-dimension-en@2 --text "The minimum bar diameter is 8 mm."
```

In a source checkout, run `python -B kb/grammar.py`. The second command gives this record and further keys:

```json
{"field": "bar_diameter", "op": "ge", "type": "number", "value": 8, "unit": "mm"}
```

| Command | Reply |
| --- | --- |
| `languages` | Each known language with its digests, each unreadable definition with the reason, and each conflict |
| `read --language ID@REVISION` | `syntax`, `tree`, `fields`, `records`, `problems`. The text comes from `--text`, `--file` or standard input |
| `check --language ID@REVISION --case FILE` | The reply of `read`, nine `checks`, and `open` with the names of the checks that have no `PASS` and no `NOT_APPLICABLE` |
| `test --language ID@REVISION` | The problems of the grammar and the result of each case of the definition |
| `compare --old ID@REVISION --new ID@REVISION` | The difference of two revisions on the same texts. `--texts FILE` names a JSON list of texts |
| `compose --language ID@REVISION` | The joined grammar text of all components and its digest |

Each reply is one JSON object with exit code 0, also for a rejected text. A refusal is one line on standard error with exit code 2.

### Packaged languages

- `instruction-en@1` and `instruction-fr@1`: an instruction with one action and one object. *Check the page.* and *Vérifier la page.* give one equal record.
- `minimum-dimension-en@1` and `minimum-dimension-en@2`: a minimum dimension. Revision 1 reads the fixture with the fixed unit `mm`. Revision 2 reads the unit from the sentence.
- `resource-check@1`: the checks of `kb/resource_model.py`, for example `margin >= 0.1 1 and owner is present as text`. A unit with a space stands in quotation marks.
- `rule-filter@1`: the filters of a rule, for example `?t <= 80 degC`.
- `evidence-review-en@1`: the evidence instruction and the prohibition of the two fixtures below. Its reader is an agent.

### Definition of a language

A project keeps its definitions in `engineering-languages/` of the current folder. `--definition FILE` names a further file, also of an imported library. The program reads no imported library without this argument.

```json
{"format_version": 1, "id": "supply-voltage", "revision": 1, "layer": "user", "tag": "en",
 "components": [{"path": "supply.gbnf"}],
 "files": {"supply.gbnf": "SHA-256 of the file"},
 "fields": {"part": {"rule": "part", "type": "text", "values": {"the relay": "relay_voltage"}},
            "value": {"rule": "number", "type": "number"}, "unit": {"rule": "unit", "type": "unit"}},
 "records": [{"rule": "root", "record": {"field": "$part", "op": "le", "type": "number", "value": "$value", "unit": "$unit"}}],
 "statement": "claim",
 "cases": [{"text": "The supply voltage of the relay is at most 24 V.", "accepted": true}]}
```

- The definition needs `format_version`, `id`, `revision` and `components`. The reply lists an absent `layer`, `tag`, `files` or `cases` in `absent`, and an unknown key in `unknown_fields`. An unknown key has no effect.
- `layer` is `user`, `expression`, `procedure` or `interface`. `statement` is `instruction`, `claim`, `observation`, `inference` or `decision`.
- `type` of a field is `text`, `number`, `integer`, `boolean`, `unit` or `string`. `values` maps the text to the value of the record. `decimal` is `.` or `,`. With `"optional": true`, an absent field removes its key from the record. In a list, its place holds `null`.
- A text `$NAME` in a record takes the value of the field. `$$` at the start stands for one `$`. The program makes one record for each node of the rule. A field belongs to the nearest record around it that uses the field.
- `names` checks names inside one text: `{"declare": "RULE", "use": ["RULE"]}`. Each declared name occurs one time, and each use needs an earlier declaration.
- Give a changed meaning a new `revision` and a new file. The old file stays, so a stored text stays readable. `ID` without a revision selects the only known revision. With several revisions the command refuses and names them.
- Two files with one `ID@REVISION` and different content stop this language. The refusal names both files. The other languages stay usable.

### Composition

The components join their rules, and the first one holds `root`. Two different definitions of one rule stop the language, and the problem names both files and lines. Two equal definitions count as one. With `"as": "evidence"`, the rule `root` of a component becomes `evidence`, and each other rule `NAME` becomes `evidence-NAME`. So a language uses a grammar with its own `root` without a change of the file.

The reader takes literals, character classes, `.`, groups, `|`, `*`, `+`, `?`, `{m}`, `{m,}`, `{m,n}` and comments. `test` names each other form with its file and line. A rule that starts with itself and an unlimited repetition of an empty item stop the language.

### Problems of a text

Each problem has `stage`, `kind`, the byte range `start` and `end`, `line` and `column`. The kinds of the syntax are `unexpected_end`, `trailing_text` and `unexpected_text`, with the `expected` text. A wrong byte gives `invalid_encoding`. Two different trees give `ambiguous`: `readings` holds two of them, and the program selects none. A wrong value (`wrong_type`, `unknown_value`, `several_values`) or a wrong name (`repeated_name`, `unknown_reference`) leaves the verdict `accepted`. The record then names the field in `missing`, and each other record stays usable.

The time limit of one text is 600 s. `--seconds N` sets another limit, and `--seconds 0` sets none. After the limit the verdict is `not_run`, and the problem `time_limit` names the reached byte. The time grows with the square of the length when a rule repeats through its own last item, for example `list ::= item list?`. Write `item+` for a long text.

`--native PROGRAM` or `GBNF_VALIDATOR` names `test-gbnf-validator` of llama.cpp. `native` then compares its verdict and its position with the parser. Without a program, `native.state` is `did_not_run`.

### Checks apart from the syntax

`check` reads one JSON object from `--case FILE`. Each key is optional. A missing item gives `UNKNOWN` for the check that needs it, and the text names the item and the consequence.

```json
{"scope": "footing", "as_of": "2018-05-01", "facts": {"bar_diameter": {"value": 1, "unit": "cm"}},
 "quantities": {"bar_diameter": "mm"},
 "statement": {"id": "S1", "kind": "claim", "scope": "footing", "valid_from": "2015-01-01"},
 "evidence": [{"id": "E1", "path": "note.txt", "sha256": "SHA-256 of the file", "quote": "at least 8 mm", "start": 29}],
 "premises": [{"id": "P1", "scope": "footing", "record": {"field": "bar_diameter", "op": "le", "type": "number", "value": 2, "unit": "cm"}}],
 "authority": [{"id": "A1", "kind": "instruction", "scope": "footing"}]}
```

- `syntax`: the verdict of the parser. After a `FAIL` each other check is `UNDETERMINED`.
- `units`: `kb/units.py` holds the unit of each number.
- `dimensions`: the unit of the text and the unit in `quantities` have one dimension.
- `expressions`: an order has a number, a tolerance is not below 0, and the bounds of one field have a common value.
- `evidence`: the file has the stated digest, and the quotation stands at the byte `start`. The check does not prove that the quotation supports the statement.
- `premises`: two bounds of one field in one scope have a common value. A `CONFLICT` names both sources. `not_compared` names each premise of another scope.
- `applicability`: the statement and the case have one scope. `validity` compares the dates with `as_of` and does not change the result.
- `authority`: an instruction and a decision need a row of the same kind and scope. A `PASS` runs nothing.
- `facts`: `kb/resource_model.py` compares the records with the facts.

Each check gives the [three flags](harness.md) result, information and validity. No reply gives one result for all checks.

`uv run --offline --no-sync python -B benchmarks/grammar_reading.py` in the source checkout shows 16 examples from software, mechanical and electrical engineering.

## English imperative sentence fixture

The [GBNF grammar](../kb/controlled-language/en-imperative.gbnf) describes one English sentence pattern. The writing skill and the audit keep their existing entry points.

| Evidence | Scope |
| --- | --- |
| Observed project usage | The [meanings procedure](../skills/knowledge-curation/agents/meanings.md) uses “Read the page.” and “Read the page of the reference work.” The [illustrative committed-cost record](../kb/engineering/markdown/R-SEH-NTRS-DETAIL-ILLUSTRATIVE-COMMITTED-v1.md) uses “Check the denominator.” |
| Writing recommendation | The controlled-language [competency question CQ-CL-18](../tests/controlled-language/controlled_language_competency_questions.md) records the use of the imperative in procedural text and cites the ASD-STE100 FAQ, lines 373 and 380. |
| Formal grammar references | The [source register](../kb/controlled-language/sources.jsonl) identifies Kaljurand and Kuhn's 2013 study of multilingual controlled English as `CL-1-ACE-GF-WIKI` and the Attempto grammar repository as `CL-1-ACE-IN-GF`. Both references concern Grammatical Framework. This fixture uses its own GBNF rules. |
| Profile choice | The root accepts one capitalized base-form verb, the definite article, a singular noun phrase and a period. The noun *page* can take the modifier *of the reference work*. The noun *denominator* occurs alone in this profile. Both verbs can take either form of *page*, giving six sentences in total. “Check the page of the reference work.” is a generated example. The fixture assigns no engineering meaning to a combination. |

From the repository root, run `python -B -m unittest discover -s tests -p test_english_imperative_gbnf.py`. The test expands every alternative in this finite grammar and checks the complete sentence set.

## French infinitive instruction fixture

[Richard Ryan’s 2009 study](https://shs.hal.science/halshs-00598892v1) describes the use of the present infinitive to give a command in GIFAS Rationalized French maintenance instructions. The rule appears on PDF page 10, numbered page 9, in the list for GIFAS maintenance manuals, under *verbes*. The [source register](../kb/controlled-language/sources.jsonl) identifies the edition and licence under `CL-2-FR-RYAN-LANGUES-CONTROLEES-2009`. The inspected PDF matches its registered SHA-256, `c025f0c7aa06aa2b388d6035194659d6965cbb2d3b4f2ee0fe708a42dafdd6d7`.

The [French fixture](../kb/controlled-language/fr-infinitive-instruction.gbnf) selects two present infinitives and two singular objects. The object rule pairs each noun with its article. The four sentences are original test examples. Ryan supplies the reported usage of the infinitive. The fixture supplies the vocabulary, article choices, capitalization, spaces and final period. It tests sentence structure only.

The [native test cases](../tests/test_instruction_gbnf_native.py) include four accepted French sentences, eight rejected French inputs, and the original ten English regression cases. The validator gives its verdict on the first output line and returns exit code zero for both verdicts. The test checks the line as bytes so UTF-8 diagnostic rendering cannot change a verdict.

Verification used the [llama.cpp validator source](https://github.com/ggml-org/llama.cpp/blob/0528f5a21c8410eeccc66fa0b998c06f1f02d169/tests/test-gbnf-validator.cpp) at commit `0528f5a21c8410eeccc66fa0b998c06f1f02d169`. Set `GBNF_VALIDATOR` to the absolute path of the built executable. From the repository root run `python -B -m unittest discover -s tests -p '*gbnf*.py'`. With the validator set, both tests passed, including all 22 native verdicts. Without it, unittest reports the native check as skipped.

## French present indicative statement fixture

Richard Ryan lists the present indicative among the verb forms used in GIFAS Rationalized French maintenance manuals. He also lists the future indicative. The source is PDF page 10, numbered page 9, under *verbes*, in [Ryan, 2009](https://shs.hal.science/halshs-00598892v1). The preceding section identifies the exact PDF revision.

French present indicative verbs agree with their subject in person and number. The [statement fixture](../kb/controlled-language/fr-present-statement.gbnf) tests third-person singular and plural forms of *vérifier* with the corresponding forms of *le lecteur*. Each subject and verb pair takes either of the two objects from the infinitive fixture. These four sentences are original examples. The fixture selects affirmative statements in the present tense. A future-tense sentence can follow ordinary French grammar and still fall outside this fixture.

Use the statement grammar as its own GBNF entry point. The [native cases](../tests/test_instruction_gbnf_native.py) check all four accepted statements and ten rejections, including subject–verb disagreement, article–noun disagreement, the future indicative, and an infinitive instruction. The same validator command also checks the 12 French instruction cases and the original ten English instruction cases.

## French future indicative statement fixture

The same *verbes* list on PDF page 10, numbered page 9, includes the future indicative in Ryan’s account of GIFAS maintenance language. [Ryan, 2009, HAL version 1](https://shs.hal.science/halshs-00598892v1).

The [future statement grammar](../kb/controlled-language/fr-future-statement.gbnf) selects the simple future of *vérifier*. The third-person forms are *vérifiera* for the singular subject and *vérifieront* for the plural subject. The fixture reuses the two subjects and two objects from the present statement grammar. The sentences are original examples. A French speaker can also express a future action with *aller* and an infinitive. This entry point checks only the simple future.

The [native cases](../tests/test_instruction_gbnf_native.py) cover all four accepted future statements and eight rejections. The rejections include subject–verb disagreement, a present form, a conditional form, and a future construction with *aller*. Run the validator command in the French infinitive section for all four grammar entry points.

## French instruction with coordinated objects

Ryan reports a GIFAS recommendation against coordinating a noun phrase with a verbal clause in the same sentence. His list of maintenance writing rules gives this recommendation immediately after the entry on verb forms. [Ryan, 2009, PDF page 10, numbered page 9](https://shs.hal.science/halshs-00598892v1).

The [coordinated-object grammar](../kb/controlled-language/fr-coordinated-objects.gbnf) selects one construction consistent with that recommendation. A single infinitive, *Vérifier*, takes two noun phrases joined by *et*. The fixture uses *la page* and *le dénominateur* once each, in either order. These restrictions on vocabulary, repetition and word order are profile choices. Ryan supplies the coordination recommendation. The fixture supplies both example sentences.

The [native cases](../tests/test_instruction_gbnf_native.py) check both orders, mixed noun-phrase and clause inputs, the repeated object, the article, the conjunction and accented letters. The grammar takes literal UTF-8 input with precomposed accents. Its Unicode normalization choice applies to the fixture only.

The five current entry points accept distinct sentence sets. The native test also submits each of their 20 accepted sentences to the other four grammars. It expects 80 rejections. This checks the boundaries between the existing fixtures. Future profiles can deliberately overlap and must state which sentences they share.

The finite-grammar coverage test independently expands the literals, alternatives and rule references in each of the five fixtures. It compares each complete expansion with that fixture’s accepted examples. It checks six English imperatives, four French infinitive instructions, four French present statements, four French future statements and two French coordinated-object instructions. This check detects a new unlisted sentence or a duplicate derivation even when every existing native test case still receives its expected verdict.

Each grammar root consumes one complete sentence. The native boundary check joins every ordered pair of accepted sentences from the same fixture with one space. It includes a sentence followed by itself. All 88 two-sentence inputs receive an invalid verdict: 36 for English, 16 for each of the three French fixtures with four sentences, and four for the coordinated-object fixture. This limit applies to one grammar invocation. It places no limit on the number of sentences in an English or French document.

The English procedure supplies *Read the page.* The French instruction fixture supplies *Lire la page.* as an original profile example of the command infinitive that Ryan describes. A native test exchanges the verbs between these examples. Both entry points reject *Read la page.* and *Lire the page.* This checks the lexical boundary of these two monolingual fixtures.

## English instructions with a before clause

The European Commission uses **before + subject + finite verb** in the heading “Think before you write” (Hint 1, p. 3). The ASD-STE100 FAQ uses **before + an -ing form** in “before doing the work step” (archived HTML, line 365). The [source register](../kb/controlled-language/sources.jsonl) records the verified revisions under `CL-1-EC-CLEAR-EN` and `CL-1-STE100-FAQ`. These publications illustrate the two constructions separately. [European Commission, *How to write clearly*](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-en) · [ASD-STE100 FAQ](https://www.asd-ste100.org/STE_faq.html)

The [discussion procedure](../skills/engineering-discussion/SKILL.md) uses “Read the target lines before you repeat a finding of an agent.” The [search procedure](../skills/knowledge-search/SKILL.md) uses “Read the scope before selecting one.” In each instruction the reader performs both actions.

The separate [before-clause entry point](../kb/controlled-language/en-before-instruction.gbnf) accepts these two project sentences and two constructed counterparts: *before repeating a finding of an agent* and *before you select one*. Its four negative controls use either a bare verb without the subject or an explicit *you* followed directly by the -ing form. The fixture checks only these two instructions, each with the addressed reader as the actor in both actions.

## French instruction with avant de

The European Commission uses *avant de rédiger* in Conseil n° 3 on PDF page 5. Luxembourg’s accessibility guide uses *avant de le publier* on PDF page 11. Both instructions address the person who carries out the two actions. The [source register](../kb/controlled-language/sources.jsonl) pins the editions as `CL-1-EC-CLEAR-FR` and `CL-2-FR-LU-OSAPS-LANGAGE-CLAIR-2025`. [European Commission guide](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-fr) · [Luxembourg accessibility service](https://accessibilite-produits-services.public.lu/)

The separate [avant de entry point](../kb/controlled-language/fr-avant-de-instruction.gbnf) accepts the constructed sentence *Vérifier la page avant de la publier.* The established instruction fixture supplies *Vérifier la page*. The temporal group places the object pronoun *la* before the infinitive *publier*. The grammar checks this exact wording. It performs no actor identification.

The [native controls](../tests/test_instruction_gbnf_native.py) reject omission of *de*, the finite form *publie* in the infinitive position, and the bare baseline instruction. The valid French comparison *Vérifier la page avant que le responsable ne la publie* also falls outside this entry point. Warnier and Condamines use a finite *avant que* clause in their research prose on PDF page 4. Ryan reports that the GIFAS maintenance profile excludes the subjunctive on PDF page 10. These references establish separate uses. [Warnier and Condamines](https://shs.hal.science/halshs-01379542v1) · [Ryan](https://shs.hal.science/halshs-00598892v1)

## German key-press directive fixtures

The [formal-address grammar](../kb/controlled-language/de-sie-keypress.gbnf) selects a verb-first directive with explicit *Sie*. The [infinitive grammar](../kb/controlled-language/de-infinitive-keypress.gbnf) places the key before *drücken* and leaves the addressee implicit. IDS describes the formal *Distanzform* under “Aufforderungsformen”. The HHU entry “Direktiv:S.inf” describes the directive infinitive. The two fixtures select their own vocabulary and punctuation. They check syntax and make no inference about who presses the key. [IDS grammis](https://grammis.ids-mannheim.de/systematische-grammatik/290) · [HHU Constructicon](https://gsw.phil.hhu.de/constructicon/construction?id=1147)

The composed pair is *Drücken Sie die Eingabetaste.* and *Bitte die Eingabetaste drücken.* Each entry point also accepts one exact German catalogue value. For formal address, the GIMP entry for `Press ENTER to commit the transform` adds the purpose phrase *zur Ausführung der Transformation* and has no final period (German `gimp30.mo`, Debian `gimp-data` version `3.0.4-3+deb13u11`). For the infinitive, the GnuPG entry for `Push ACK button on card/token.` uses *Bestätigungstaste des Tokens* and a final period (German `gnupg2.mo`, Debian `gnupg-l10n` version `2.4.7-21+deb13u1`). This infinitive fixture selects *Bitte* for its two sentences. The valid informal directive *Drück die Eingabetaste.* falls outside both fixtures.

## German data-entry instructions with a separable verb

The [data-entry grammar](../kb/controlled-language/de-sie-input.gbnf) covers two formal-address prompts. Each places *Geben* first, *Sie* second, the object next and the particle *ein* last. The audit’s [IDS formal-address reference](https://grammis.ids-mannheim.de/systematische-grammatik/290) supports the explicit *Sie* construction. The following technical prompts supply evidence for the placement of *ein* in this fixture:

| Installed German catalogue | Source message | Exact translated prompt |
| --- | --- | --- |
| GIMP, `gimp30.mo` | `Enter a description for the marker` | `Geben Sie eine Beschreibung für die Markierung ein` |
| GTK, `gtk30.mo` | `Type name of new folder` | `Geben Sie den neuen Ordnernamen ein` |

Both catalogue entries omit terminal punctuation. The fixture follows those two prompts. Its controls move the particle before the object or leave it attached to the opening verb. Its vocabulary covers only the two observed objects. The [HHU directive infinitive entry](https://gsw.phil.hhu.de/constructicon/construction?id=1147) describes a separate construction.

## English technical prohibitions

The [prohibition fixture](../kb/controlled-language/en-prohibition.gbnf) accepts two project instructions verbatim. The [engineering format procedure](../skills/engineering-format/SKILL.md) says “Do not claim acceptance from a calculation.” The [systems review procedure](../skills/knowledge-search/references/systems-review.md) says “Do not infer project acceptance from the count of passing items.”

The European Commission’s *How to write clearly* uses the uncontracted negative imperative in the phrase “so do not complain unless” and the contracted form in the instruction “Don’t bury important information in the middle of the sentence.” Both appear on PDF page 7 of source `CL-1-EC-CLEAR-EN` in the [source register](../kb/controlled-language/sources.jsonl). The project fixture selects *Do not* followed by a base-form verb and the remainder of the corresponding project instruction. Its exclusion of contractions is a fixture choice. It checks wording only. [Commission writing guide](https://op.europa.eu/en/publication-detail/-/publication/c2dab20c-0414-408d-87b5-dd3c6e5dd9a5/language-en)

## English condition-first evidence instructions

The ASD-STE100 FAQ recommends stating a condition first when a reader needs to know it before acting. The pinned HTML gives this guidance at line 365, source record `CL-1-STE100-FAQ`. The comma, uppercase status and request wording in this fixture follow the project examples. [ASD-STE100 FAQ](https://www.asd-ste100.org/STE_faq.html)

The [knowledge-search procedure](../skills/knowledge-search/SKILL.md) gives two instructions in its ITS review and Table 7-2 equipment examples. One begins *If the method record is missing* and requests the observation. The other begins *If assignment evidence is missing* and requests it. Both direct the reader to report UNKNOWN.

The separate [condition-first grammar](../kb/controlled-language/en-conditional-evidence.gbnf) combines an explicit finite condition with a comma and a common two-part imperative. Each condition has its own permitted request objects. The method branch accepts *the observation*, *the method record* or *it*. The assignment branch accepts *assignment evidence* or *it*. In either branch the condition explicitly names the missing item before the pronoun can occur. The [native test](../tests/test_instruction_gbnf_native.py) checks the two source sentences and three constructed variants absent from that procedure. Acceptance checks the wording only. The project review must establish whether a record is missing and whether the status applies.

These sentences address an agent. `UNKNOWN` is a result word of a check, and it is correct in a record between two programs. A person cannot see from the sentence which check has this result and which decision it stops. The grammar also permits *the observation* as the request for a missing method record, and these are two items. For a person, name the missing fact and the consequence in prose: *The method record is missing. The trace check gives no result. The request to the review owner is the method record.* This finding also applies to the two-sentence evidence review procedure below.

## English minimum dimensions in millimetres

In its footing reinforcement example, the European Commission Joint Research Centre gives a minimum bar diameter of 8 mm. It compares a clear distance of 98 mm between bars with a minimum of 25 mm. The locator is JRC89037 (2014), §4.2.1.2, PDF page 122, printed page 110. The inspected PDF has SHA-256 `06f6106355fb737bee2cb98870d2f3b7d80c3cded5b37400c8eb81dfbbbe954a`. [JRC publisher record](https://publications.jrc.ec.europa.eu/repository/handle/JRC89037)

The [minimum-dimension grammar](../kb/controlled-language/en-minimum-dimension.gbnf) uses the authored wording *The minimum … is … mm.* Two test sentences restate the source bounds: *The minimum bar diameter is 8 mm.* and *The minimum clear distance between bars is 25 mm.* The test uses *The minimum guard clearance is 25 mm.* as a held-out writing example. The JRC example supplies no guard-clearance requirement.

The grammar accepts unsigned ASCII numbers. The integer part is `0` or one to three digits with a nonzero first digit. An optional decimal point takes one or two following digits. For example, the authored sentence *The minimum guard clearance is 12.5 mm.* follows the fixture. These digit limits define a writing profile. The [engineering format procedure](../skills/engineering-format/SKILL.md) calls for explicit units. It requires the lower-bound word *minimum*, one space before lowercase `mm` and a final period. Its [native controls](../tests/test_instruction_gbnf_native.py) check the comparator, unit and number spelling. Acceptance checks wording. A project must supply its own applicable limit and measurement to assess compliance.

## Two-sentence evidence review procedure

The [procedure grammar](../kb/controlled-language/en-evidence-review-procedure.gbnf) places a condition-first evidence instruction before an acceptance prohibition. It uses the productions of the two standalone English fixtures and separates the complete sentences with one space. The [knowledge-search procedure](../skills/knowledge-search/SKILL.md) supplies the missing-evidence response. The [systems review procedure](../skills/knowledge-search/references/systems-review.md) and [engineering format procedure](../skills/engineering-format/SKILL.md) supply the two prohibitions. Their pairing is a fixture choice. The grammar checks the text, and the reviewer checks the evidence.

Example composed passage: *If assignment evidence is missing, report UNKNOWN and request it. Do not infer project acceptance from the count of passing items.*

The targeted test compares the complete document language against the five evidence sentences paired with the two prohibitions. It checks each combination with the native validator and checks the reported character position of a verb-form error in the second sentence.

## Two-sentence dimension check

The [dimension-check passage](../kb/controlled-language/en-dimension-check-passage.gbnf) asks the reader to check one dimension, then states a minimum for the same dimension. It takes the *Check the* wording from the English imperative fixture and the dimension names, millimetre notation and number spelling from the minimum-dimension fixture. The two choices are *bar diameter* and *clear distance between bars*. For example: *Check the bar diameter. The minimum bar diameter is 8 mm.* This is an authored passage using the footing example in JRC89037, §4.2.1.2, PDF page 122 (printed page 110). [JRC publisher record](https://publications.jrc.ec.europa.eu/repository/handle/JRC89037)

The fixture repeats the same dimension name across the sentence boundary. Its one-to-three-digit integer part and optional one- or two-digit fractional part are local spelling limits. A reviewer supplies the actual measurement and the applicable minimum before making a compliance decision.

## English requirement and recommendation wording

NASA-STD-8739.8B defines its modal convention on PDF page 6, immediately before §1.2: *shall* marks a mandatory action within the standard; *should* marks recommended good practice. Section 1.2 separately defines applicability. The engineering [source register](../kb/engineering/sources.jsonl) records the inspected edition (8 September 2022) as `ENG-2-NASA-STD-8739-8B`, SHA-256 `7f8924651c7ef1fedc3e5ee285830dfd34fdf286ffd436fb8a0c8ea44310c2b9`. [NASA standard record](https://standards.nasa.gov/standard/NASA/NASA-STD-87398)

The [shall entry point](../kb/controlled-language/en-shall-record.gbnf) and the [should entry point](../kb/controlled-language/en-should-record.gbnf) use the same authored subject and action: *The project manager shall maintain the classification records.* and *The project manager should maintain the classification records.* The action draws on the longer recordkeeping example in the standard's software requirements table, row 3.5.2, SWE-176. The second sentence changes only the modal for comparison. Neither authored sentence serves as a quotation or substitute for the source requirement. The native checks identify the selected word. Legal force, applicability, obligation and compliance require separate review.

## Modal wording for a footing lower bound

The [shall lower-bound profile](../kb/controlled-language/en-shall-minimum-footing.gbnf) and [should lower-bound profile](../kb/controlled-language/en-should-minimum-footing.gbnf) accept parallel authored sentences. Both require *be at least*, the unit *mm*, and one of two dimension–value pairs: *bar diameter* with *8*, or *clear distance between bars* with *25*. For example, the former accepts *The bar diameter shall be at least 8 mm.* The latter uses *should* in the same position.

JRC89037, §4.2.1.2, printed page 110 (PDF page 122), supplies the two minima for its worked footing. The example's clear distance is 98 mm. NASA-STD-8739.8B, PDF page 6, supplies the modal-writing convention for its own standard. The paired sentences are fixture examples. A successful parse establishes neither adoption of a structural requirement nor compliance of a footing. [JRC worked example](https://publications.jrc.ec.europa.eu/repository/handle/JRC89037) · [NASA software assurance standard](https://standards.nasa.gov/standard/NASA/NASA-STD-87398)

## Footing check with a stated lower-bound requirement

The [two-sentence profile](../kb/controlled-language/en-footing-check-requirement.gbnf) pairs the instruction from the dimension-check passage with the matching *shall be at least* sentence from the footing profile. Example: *Check the bar diameter. The bar diameter shall be at least 8 mm.* Its other passage checks the clear distance between bars and states the 25 mm bound. The [native test](../tests/test_instruction_gbnf_native.py) compares the complete passage set with those earlier rules. The profile preserves the two JRC worked-example dimension–value pairs. It checks that the wording uses the same dimension twice. Assessing applicability and the actual measurement remains the reviewer’s task.

## Resolve and pin a writing brief

Use the installed runtime command in [Engineering Writing](../skills/engineering-writing/SKILL.md). The `defaults` operation reads both defaults. Use `set-default global PROFILE` to choose a global profile. Use `set-default project PROFILE` to select a project profile, or `set-default project global` to inherit the global value.

The runtime currently supplies the `common` and `engineering-english` writing profiles. `engineering-english` applies to English. A language without a matching profile uses the common checks. The brief records its scope, profile, revision, review steps, controlled-language lookup and the operations available to the caller. It records an unavailable explicit profile or a formal check that the brief could not run.

Pass the first response with `--pin FILE` to reuse a document brief. Changes to the global or project default affect the next document. Changes to the pinned skill or knowledge records require a new brief. The writing agent performs the listed review steps and records what it checked.
