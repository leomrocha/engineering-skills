# Controlled language for engineering text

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

4. Invoke `engineering-format` directly for a template. For a Codex CLI project, render an execution status record from the directory containing `record.json`:

   ```sh
   uv run python -B "$PROJECT_ROOT/.agents/skills/engineering-format/render.py" execution-status record.json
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
     "wave": "B6",
     "action": "Read gauge",
     "model": "Synthetic fixture",
     "state": "DONE"
   }
   ```

   The renderer returns the heading `Execution Status`, five numbered fields and a table with the columns `Vague`, `Nom`, `Tâches exécutées ici`, `Modèle` and `Statut`. The table row contains `B6`, `Fixture gauge`, `Read gauge`, `Synthetic fixture` and `DONE`. The JSON record is preserved.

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

3. Inspect the JSON `inventory`, `checks` and `handoff`. The checker locates spans and preserves the original request in the handoff. The drafting agent decides the meaning from the drawing and selected noun sense. The answer is “The sample clip is at the test port.” Exit 2 reports invalid input. Check execution and findings are recorded separately in the JSON.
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

The first invocation returns `verified_revision` with `recheck_can_correct: false`. The second returns `unresolved` with `revision_receipt_required`. Both read stdin and leave `original-review.json` unchanged. The basis covers the full original request object except the transport fields `operation` and `proposal`, plus the digest of the proposed UTF-8 bytes.

## Build, select, retrieve and roll back a private snapshot

1. The project owner provisions `.engineering-skills/private/` with mode 0700 and `issue9-access.json` with mode 0600 under the local OS account. The access record contains `project`, `uid`, `curator`, `recipient`, `purpose`, `policy`, `glossary` and `grants`. Each grant pins `operation`, `edition`, `recipient`, `purpose`, `evidence`, `representations` and `inventories`. An expiry timestamp includes a time zone. For import, promotion and rollback, the caller runs as the configured OS UID and sends the configured recipient, which must equal the configured curator. For lookup, send the configured recipient and purpose and use a lookup grant. Isolate recipients at the OS account level when they must have different file access.
2. Prepare a candidate seed and a separately reconciled source inventory. The seed contains `edition`, `track`, `representations`, `policy`, `glossary` and `units`. Each unit uses the IDs, kind, source locator, parent, physical-page key, references and typed fields required by the runtime. The inventory includes `edition`, `track`, `representations`, per-unit SHA-256 digests in `units`, and `counts` for all kinds and approval categories. Compute JSON digests with UTF-8 bytes, sorted keys, compact separators and literal Unicode. The [authored fixture and inventory generator](../tests/test_controlled_language_import.py) provide the seed and inventory shapes. A candidate-derived inventory exercises the synthetic structure. A publisher source needs independent inventory and operation-specific permission.
3. Save a build request as `build-a.json` with `project`, `recipient`, `purpose`, `edition`, `seed`, `inventory` and `inventory_digest`. The project and edition must match the grant. Use `build-b.json` for a second candidate. In the synthetic example, candidate B retains candidate A and adds one fixture page. The build returns the immutable `snapshot` digest. Use that digest in the selection requests.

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
   candidate["file"] = candidate["snapshot"] + ".sqlite3"
   pointer = private / "issue9-candidate.json"
   with open(pointer, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
       json.dump(candidate, file)
   query = json.loads(Path("lookup-selected.json").read_bytes())
   query["snapshot"] = candidate["snapshot"]
   Path("inspect-b.json").write_text(json.dumps(query))
   EXAMPLE
   uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/controlled_language.py inspect-candidate < inspect-b.json
   ```

   The result includes `review_candidate: true`, B's digest and the fixture sense. The selection still points to A. For a separately named immutable file, the candidate pointer uses its database basename under `file`. To select that named file later, map its verified digest to its basename in `issue9-access.json` under `snapshot_files` and retain the digest-named copy for retention checks and rollback. Qualification marked `pending` permits candidate inspection and blocks promotion and ordinary lookup.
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

1. On the audit JSON add `"grouping":{"action":"index","max_sections":128,"max_bytes":8192,"max_rows":12000,"time_ms":5000}`. Send it through the same installed audit.py command. The index returns section IDs and half-open byte ranges in the original document. Limits are per-invocation operator inputs. Exceeding a limit returns incomplete coverage with the affected section or progress count.
2. For each section use `"grouping":{"action":"section","section":"section-1"}` with the full original document and evidence. Only that section's rows, character mapping and checks are returned. Add `source_byte_base` to a local span offset to locate its original byte. Attach the receipts for a section under `grouping.section_receipts["section-1"]`. The section review basis includes the document basis; editing another section invalidates the receipt.
3. For final reconciliation set `grouping.action` to `reconcile` and include the keyed raw section receipts. The tool verifies one section at a time and returns its digest, status and byte range. Submit a cross-section review with `basis` from `cross_section_basis`, ordered `sections`, authorized `reviewer`, `state` (pass or violation), `reason` and evidence IDs. Relay terminology conflicts across sections in that review. The output remains incomplete for missing receipts, a missing cross-section judgment or budget exhaustion. Count and layout constraints that require a whole-document check explicitly fall back to the flat audit.
4. For a batched role-based corpus request, include an item with its own ID, role, domain, context and `"rules_for_role":true` alongside ordinary term requests. Only matching curated rule roles are selected. An unindexed role returns absent. An ambiguous term still returns all senses for judgment. A curator encodes the role labels in each applicable rule's data.roles array. The role query refuses a result larger than 64 rule IDs.
