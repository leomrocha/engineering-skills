# Check an engineering report

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

[Preserve technical notation and cite each source](report-evidence-and-wording.md)

The local operator runs `uv run --offline --no-sync python -B scripts/eng_sk.py report --view markdown` in the package checkout to render supplied records as Markdown. The command reads one JSON object from standard input. The default `--view json` returns the full structured report result, including section errors and draft-review checks. The [launcher](harness.md) selects the report role and drafting skills before rendering. The operator supplies source records, or names project records, and the request. The reporter reads project policy and settings, reads no knowledge database, retrieves no source implicitly and grants no action authority.

For a report guided by a [prompt hook response](harness.md#writer-instructions-and-previous-answers), supply the applicable entry from `writer_instructions.responses` as `writer_response` beside `sections`. The command maps `writer_response.writing_context` into `response_context` for presentation. For example, test results can select the `inspection` view when all supplied sections support it. An explicit `view` controls the report. When explicit context and hook context differ, the report keeps the explicit field and records a gap for that field. The command still evaluates all applicable evidence, policy, visibility and readback checks.

**On this page** — [Report execution status](#report-execution-status) · [Report an engineering decision](#report-an-engineering-decision) · [Render typed report views](#render-typed-report-views) · [Apply report visibility settings](#apply-report-visibility-settings) · [Supply required lookup evidence](#supply-required-lookup-evidence) · [Report a multi-source investigation](#report-a-multi-source-investigation) · [Deliver accepted occurrence records](#deliver-accepted-occurrence-records) · [Read report results and exit status](#read-report-results-and-exit-status) · [Pipeline example](#pipeline-example) · [Section records](#section-records) · [Result and scope](#result-and-scope) · [Compare two reports from one work revision](#compare-two-reports-from-one-work-revision)

## Report execution status

Use the requested period to select all applicable tasks from the verified plan or independent task list, including shared duties and known errors. Preserve wording such as `for yesterday`, `for January 2026` or `from 2026-01-03 to 2026-01-07`. A named plan or task selects the subject. Use the current session when the request supplies no period. If the hook marks a period gap, retain the requested wording and verify the missing boundaries from applicable records. If the records cannot establish those boundaries, name the gap and preserve independently supported work. Check the execution receipts against the task IDs, report scope, period and inventory revision. Use one row per task and keep check outcomes in completed work or problems. Apply the same check to a task table within an answer such as an explanation of goal closure.

Run `uv run --offline --no-sync python -B skills/engineering-format/render.py execution-status RECORD.json` in the package checkout. The [Engineering Format procedure](../skills/engineering-format/SKILL.md#check-and-deliver-execution-status) defines the record and the [worked example](../skills/engineering-format/examples/execution-status.md#checked-execution-status) shows the Markdown. The renderer writes one table to standard output and writes diagnostics to standard error. Review the diagnostics before sending the table. The task row shows `UNKNOWN` when the work state lacks evidence. If the inventory source fails verification, the report states the period and marks task coverage as unknown. Restore the current inventory or affected receipt and rerun the check. Keep each supported row and any independent explanation.

## Report an engineering decision

Give each item its subject, intended check and conclusion before its evidence. For a physical check, pin the quantity, units, method, operating conditions, procedure identifier and revision. Give the relevant reference frame, dates and tolerances. Identify each source and its locator. Compare the observation with an independent limit. For software, match the actual caller and full test inventory to owner records. A missing execution leaves the check unknown. The renderer filters restricted children before it prepares JSON, Markdown or drafting input. Inspect the permitted original when the report lacks evidence.

Use `eng_sk report --view markdown < request.json`. Set `request_id`, `original_request` and `engineering_review` in the input. The [reviewer](../harness/engineering_review.py) compares independent obligations with supplied decisions before [the writer](../harness/decision_report.py) renders them. No second writer or provider call supports this path. The operator supplies authorized project knowledge, templates and history. A report never launches research or approves an action.

This example deliberately omits one decision. The report names the transfer controller first, explains the purpose of the check and identifies the evidence gap for gate travel.

```json
{
  "request_id": "gate-clearance",
  "original_request": "Check the stop clearance.",
  "engineering_review": {
    "subject": "Transfer controller",
    "intention": "Check the stop clearance.",
    "purpose": "audit",
    "audience": "reviewer",
    "inventory": [
      {"id": "r1", "subject": "Gate travel", "discipline": "mechanical",
       "requirement": "Keep the stop clear.", "required": ["calculation"]}
    ],
    "items": []
  }
}
```

Supply one `items` entry for each decision. Keep the same `id`, `subject`, `discipline` and `requirement` as the inventory. Name each obligation in `required`. Restore a missing item from the original evidence before checking the affected decision again. The report keeps independent results. The JSON view gives the first missing item per decision and the rendering coverage in `engineering_review`. A heading can identify a missing decision. Count the method results separately from rendered headings.

| Input | Meaning |
|---|---|
| `software` or `physical` | Give [software checks](software-checks.md) and [physical limits](discipline-checks.md) separate entries. A numerical comparison supplies neither physical validation nor owner acceptance. |
| `evidence` | Give each statement a `kind` and `text`. Distinguish `measurement`, `source-claim`, `observation`, `assumption`, `calculation`, `inference`, `counterevidence`, `decision` and `owner-decision`. Name the `source` of each source claim and the `basis` of each calculation or inference. |
| `sources` | List source IDs on the item. In the review, give each source an `id`, `name`, `locator` and any `author`, `year`, `edition`, `url` and validity dates. The writer places citations beside evidence and the bibliography last. |
| `reasoning`, `alternatives`, `conclusion`, `verification` | State the reason, list the alternatives and give the conclusion and check. Add a `proposition` or `keep_reason`. Supply `resolution` for contrary evidence in `counterevidence`. |
| `calculation` | Supply `inputs`, `method`, `result`, `unit` and any formula, uncertainty and conditions. The report puts calculations in an annex. |
| `illustrations` | Each relevant picture needs `relevant` equal to `true`, a `role` of `overview`, `location` or `detail`, a caption, a local PNG or JPEG file name in `path` and a lowercase SHA-256 digest in `sha256` or the review’s `images` map. The writer checks the filename and digest format. The caller verifies the file. |

For a delivery check, set `method` to `event-delivery` in the inventory and the item. Give both the same `delivery_scope` with `project`, `revision`, `event` and `consumer`. Give each observation in `receipts` the same four fields, an evidence `locator` and a Boolean `delivered`. No matching acknowledgment leaves delivery unknown. A matching negative acknowledgment establishes failed delivery. An event receipt cannot verify software changes or physical limits.

Use `history` for earlier findings with `subject`, `text` and source IDs in `sources`. Mark unrelated records with `applicable` equal to `false`. A project can supply `templates` with an `id`, `layout` and optional source ID in `source`. Match `project`, `purpose`, `discipline` and `revision` exactly when present. The writer compares `audience` labels without case distinctions. Exclude private and withdrawn material before delivery. A conflict between matching templates leaves the choice open and keeps the evidence available.

The `evidence` layout puts the supporting checks before the recommendation. The `decision` layout gives the reasoning and recommendation first. The `brief` layout keeps the decision under its subject and moves the checks to a separate evidence section. Without a project template, audits and inspections use the evidence layout, owner and management summaries use the brief layout, and other reviews use the decision layout.

## Render typed report views

A typed report request contains `request_id`, `original_request`, `view`, `sections`, and optional `report_id`, `requested_fields` and `visibility`. The `view` selects `result`, `progress`, `decision`, `inspection` or `diagnostic`. Each section contains a supported `kind` and structured `data`. The reporter validates every supplied field against that view and reports the section locator for an unknown field, enum value, missing required value or invalid source pointer.

| View | Section kinds | Required fields |
|---|---|---|
| `result` | `measurement`, `result` | Measurement `object`, finite `quantity`, `unit` and pinned `source`. |
| `progress` | `progress` | `receipt_id`, `stage` and `stage_state`. |
| `decision` | `decision` | `alternatives`; each option has an `id` and may include a description and supporting or competing evidence pointers. |
| `inspection` | `inspection` | `observed`, `expected` and `scope`; each observation has a value, unit and pinned source. |
| `diagnostic` | `diagnostic` | `affected_input`, `failure_code` and pinned `recovery_reference`. |

Every source pointer has `kind`, `id`, `locator`, and either a nonnegative `revision` or a SHA-256 `digest`. Progress fields use registered stage states. Measurement `assessment.status` accepts `OPEN`, `PASS`, `FAIL`, `UNKNOWN` or `NOT_APPLICABLE`; `tolerance.status` accepts `UNDEFINED`, `DEFINED` or `NOT_APPLICABLE`. A `DEFINED` tolerance needs a numeric value and unit.

The following input uses a synthetic fixture pointer. Its `OPEN` assessment and `UNDEFINED` tolerance stay hidden by default. The result view emits the measured relationship with its conditions:

```json
{
  "request_id": "measurement-1",
  "original_request": "Report the nominal support-position difference.",
  "view": "result",
  "sections": [{
    "kind": "measurement",
    "data": {
      "object": "Four roof support contacts",
      "quantity": 0.576,
      "unit": "mm",
      "relationship": "differ by",
      "source": {"kind": "fixture", "id": "support-check", "revision": "R1", "locator": "fixture:case-1"},
      "conditions": "nominal model",
      "assessment": {"status": "OPEN"},
      "tolerance": {"status": "UNDEFINED"}
    }
  }]
}
```

The typed result says: `Four roof support contacts differ by 0.576 mm (nominal model).` The next line names the source. This sentence reports the measurement and operating condition. It does not report physical acceptability.

`relationship` holds the words between the object and the value. A size needs no `relationship`: the text then says `Bore A is 20.03 mm (20 degC).` A difference needs `"relationship": "differ by"`. A scalar tolerance applies to a difference only. A measurement with a scalar tolerance and without `relationship` gives an open point that names the field, because the record does not state the kind of the value.

A record without a required field keeps its section. The text shows the supplied values and names each absent field, for example `The record states no unit.`, and the status is `REVIEW`. A wrong value, for example a source pointer without an ID, still blocks its section.

`observed` and `expected` of an inspection can hold `uncertainty`, `tolerance`, `samples`, `datum`, `edition`, `issued`, `grade`, `grade_basis`, `scope` and `conditions`. The text shows each one beside the value. The same fields apply to both sides of a `comparison`, to a typed claim of an investigation and to the provision of an answer.

## Apply report visibility settings

The operator can provide visibility rules in the request's `visibility` array, the project file `.engineering-skills/report-visibility.json`, or the owner file `$XDG_CONFIG_HOME/engineering-skills/report-visibility.json` (default `~/.config/engineering-skills/report-visibility.json`). Each file uses `{"version":1,"visibility":[]}`. The project file can also contain `reports`, a map from `report_id` to an object with `visibility`.

The reporter applies rules in this order: global owner rules, project rules, the selected report's rules, and request rules. A later layer takes precedence. A rule names a registered field or group, uses `show` or `hide`, and can include `when` with a registered enum field and exact value. Within one layer, an exact leaf rule takes precedence over a group rule; the last rule at equal specificity takes precedence. The renderer hides an empty assessment group when `assessment.status` is `OPEN` and an empty tolerance group when `tolerance.status` is `UNDEFINED`. An explicit request for a registered field restores it. The renderer keeps fields required to interpret the requested conclusion, including applicable scope, units, source evidence and material uncertainty.

When a decision report hides `alternatives`, the reporter retains each evidence-backed option ID with its supporting and competing source IDs, but omits option descriptions and options without evidence. An explicit request for `alternatives` restores the full supplied alternatives.

```json
{
  "version": 1,
  "visibility": [
    {"field": "assessment.status", "action": "show"},
    {"field": "tolerance", "when": {"field": "tolerance.status", "equals": "UNDEFINED"}, "action": "show"}
  ]
}
```

The `show` rules expose the supplied status values. They do not create an assessment or tolerance. A physical verdict needs a matching numeric result, applicable tolerance, matching applicability fields, matching units and pinned evidence. Assessment evidence needs an accepted assessment source such as an engineering assessment, inspection report, test report or a named owner decision. Tolerance evidence needs an accepted source such as a standard, code, drawing, specification or named owner decision. An owner decision needs an identified owner. When a source supplies `claim_type`, the type must match the assessment or tolerance claim. The reporter returns an evidence gap when a source, scope, unit, value or reported verdict fails those checks. A measurement record alone supplies the numeric result; it does not establish physical acceptability.

## Supply required lookup evidence

A section can declare `required_lookup` with a required `source` identity and optional supplied `evidence` pointer. The reporter accepts supplied evidence only when its identity matches the required source. When evidence is absent, the reporter marks that section `BLOCKED` with the required source and preserves independent sections. The reporter performs no implicit catalog query. The caller retrieves the source through an authorized Knowledge Search workflow and resubmits the pinned provision.

```json
{
  "kind": "measurement",
  "required_lookup": {
    "source": {"kind": "standard", "id": "LIMIT-1", "revision": 2, "locator": "section 4.1"},
    "evidence": {"kind": "standard", "id": "LIMIT-1", "revision": 2, "locator": "section 4.1"}
  },
  "data": {"object": "fixture", "quantity": 0.2, "unit": "mm", "source": {"kind": "fixture", "id": "measurement-1", "revision": 1, "locator": "fixture:measurement"}}
}
```

## Report a multi-source investigation

An operation can store a parent `investigation` beside its required evidence. The report keeps each child question and evidence group, then displays the stored parent disposition, typed values, applicability, conflicts, missing groups and affected actions. The report does not recompute the operation's comparison. A required group with no evidence remains missing even when another group passed.

The comparison helper accepts numeric claims with a named quantity, unit, scope, conditions and pinned source. It compares two values only when the quantity, the dimension of the unit, the scope, the conditions and an optional `datum` match. It converts units of one dimension for the comparison and keeps the value and the unit of each source. [`kb/units.py`](../kb/units.py) holds the list of units with their exact factors. A unit outside this list matches only the same unit. A different numeric value on one basis produces a conflict with both claim IDs and source pins. A different basis produces an applicability gap, and the report retains both claims. The gap names the fields that differ in `differs`, each unit outside the list in `unknown_units`, and both in the sentence `detail`. Text wording alone remains a visible interpretation gap and does not establish a physical contradiction.

The optional `uncertainty` is a half range in the unit of the claim. Two values agree when their ranges meet. `differences` then names both values, and the text states the difference and the uncertainties. A claim without an uncertainty keeps this field empty. The comparison uses its value without a range, `uncertainty_unknown` lists the claim, and the text names it.

An answer with two sources compares the claims in the same way: 5 mm and 5.0 mm agree, and 10 mm and 1 cm agree. The text shows the notation of each source. For claims that disagree, or where one claim states no unit, the text names each value with its edition and locator, also without an investigation. `independent_source_count` counts original publications. Repeated pins, a passage and its original provision, two revisions and two editions count once. `repeated_sources` then names the claims with one original, the reasons and `uncertain`. The comparison reads these fields of a source: `kb`, `kind` and `id`, `document_id`, `sha256`, `title` with `issuer` or `author`, and `derived_from` (the ID or the title of the original, or a list of them). `publication` can hold `document_id`, `title` and `issuer` beside a pin.

A mark such as `2nd Edn`, `2019 edition`, `2. Auflage` or `2e édition` at the end of a title is no part of the title. These records count once with `uncertain: true`: the same title without an issuer or author to compare, one title and issuer with two `document_id` values, two IDs without another edition or two test runs, and titles that differ only in an end such as `V8`, `(2024)` or `student edition`. Read these records before you use the count. State `derived_from` for a translation, a reprint or an edition with a new title: the comparison does not read the publication. `corroboration` of a question result uses the same count.

The harness gives each statement that it reads from a knowledge base its `publication`: `document_id`, `title` and `issuer`, as far as the record states them. Two editions of one document then count as one source. `lineage_unknown` names each pin or claim without a publication when the count is above one. Compare the documents of these pins before you call them independent.

A caller can add `decision_type` to select `factual`, `documentary`, `comparative`, `reconstruction`, `failure` or `design` research. Factual retrieval uses one required evidence group; comparative research requires at least two groups. Each typed claim declares `use` as `numeric` or `method_only` and names one exact `permitted_use` from its evidence group. Numeric claims transfer only when evidence is complete, applicable and nonconflicting. Method-only claims retain their original text and pinned source, never enter numeric comparison, and transfer only when their evidence is complete and consistent. Different method statements remain visible as an interpretation conflict. The report names both transfer states so an unresolved numeric condition does not erase a supported method, and method evidence cannot supply a numeric result. Claims without `decision_type` retain the legacy numeric path.

Each typed investigation carries `evidence_handoff` entries that connect the child `question_id` to its evidence group, claim IDs, coverage state, rejected reasons and available `next_lookup`. The handoff references claim IDs; it does not copy claim text or values. Documentary research routes to claim and contrary evidence tracing, reconstruction routes to target evidence reconciliation, failure investigation routes to expected and observed effect comparison, and design investigation routes to feasible alternative comparison. Those routes define the handoff focus only. They use the declared groups and supplied `affects` values and add no universal evidence prerequisites.

When a passage carries an existing `provision_pin`, the comparison counts that linked provision as its underlying source. Multiple passages linked to the same pinned provision do not increase the independent source count. The report preserves each passage locator and the linked source pin.

The parent disposition reports `PASS`, `UNKNOWN` or `CONFLICT`. A conflict remains visible alongside any missing coverage. Each missing group names its reason, affected action and available next lookup. The operation retains the same disposition for its action checks; the report presents that stored result and the original child evidence.

The `decision` section reads `decisions`, a list of records with `id`, `statement`, `owner`, `reasons`, `uses` and `sequence`. It prints the owner and the reasons, or `not recorded`. `uses` names tool receipts of the field `items` of the same data or of a `capabilities` section. For each one the section gives the order `before the action`, `after the action` or `unknown`. An absent `sequence` gives `unknown`, and the section is then not complete.

For a stored job, the reply holds `decisions` with the number of recorded decisions, the command of the complete chain and each open point in `warnings`. The Markdown repeats the command and the open points. [Follow the decisions of a request to each source](harness.md#follow-the-decisions-of-a-request-to-each-source)

## Deliver accepted occurrence records

The caller can supply a `delivery` array to `report()` alongside report sections. Each record names `id`, `subject`, `function`, `scope`, `scope_role`, `verdict`, `evidence_status`, `action`, `identity`, `conditions` and `evidence`. Each evidence item names its `source`, `locator` and `claim`. The reporter retains every occurrence and its evidence links. The reporter groups records only when every supplied fact except `id` matches, including function, evidence, uncertainty, conflicts, missing facts, recovery and correction details. A changed function or action therefore separates that occurrence from the shared analysis. The reporter performs no knowledge-base query and does not infer owner acceptance.

An absent field does not remove an occurrence. The text of the item names each absent field, an evidence item without `source`, `locator` or `claim`, and an item without a source. The reporter keeps such an evidence item in `incomplete_evidence` and uses it for no proposal. The reporter refuses a record with a wrong type, a line break in a required field or an ID that an earlier record uses. `delivery.refused` and the text name the record, the field and the reason, and the other records stay. A no-break space, as French text uses it before a colon, is valid text. `request_id` and `report_id` accept a normal space only.

`delivery.open_items` lists each target item with the verdict `UNKNOWN`, `OPEN`, `CONFLICT`, `INCONCLUSIVE` or `UNDETERMINED`, or with an `evidence_status` other than `complete`. One sentence of the item says so, and the status is `REVIEW`. An excluded or deferred item does not change the status.

The report names each supplied field that it does not place, for example `safety_factor: 2.1 (Bracket A)`, under **Supplied fields without a place in this report** and in `unplaced`. A value with a private path or an access value, for example `api_token=...`, shows as `[withheld]` in the text. The status is then `REVIEW`. This check covers occurrence records, the data of a section, the observations of an inspection and an investigation. The text leaves these known fields out by design: `id`, `identity`, `evidence_status`, `administration`, `verdict`, `scope_role`, `point_verdict`, `permitted_operations`, `question`, `question_type` and `reference_requirements` of an occurrence, `claim_id`, `permitted_use`, `reference` and `unit` of an evidence item, `next_action` of a missing fact, and the claim IDs, `calculated_detail`, `travel`, `feasible` and `supported` of an alternative. The JSON view holds all of them.

The reporter distinguishes permission to recommend changes from permission to perform them. Supply `region`, `scope_source` and `permitted_operations` per occurrence. Identify the source with a locator and revision or digest. Include both `analyze` and `advise` to request recommendations, even for a protected boundary. An explicit scope without both operations suppresses recommendations. For older records without either `permitted_operations` or `scope_source`, only `scope_role` equal to `target` permits recommendations. Reporting never changes the reviewed object.

A proposal requires a defect (`FAIL`), complete evidence, at least one source item, no unresolved `conflict` and no `missing_facts`. Supply `requirement`, observed `deviation`, `consequence`, `method`, affected `interfaces` and `check`. The reporter emits one proposal per equivalent group. If the record lacks a method or supporting evidence, the reporter names the gap and preserves the finding. The recommendation prints the `method`, `reason` and `limit` of the recommended alternative. When its record states `feasible: false`, the report says so and adds a gap; the recommendation stays visible. Supply each missing `fact`, affected `decision` and `impact`, plus any `recovery` procedure. The JSON retains the verdict. The Markdown explains the outcome under the subject's name.

```json
{
  "request_id": "occurrence-review",
  "original_request": "Deliver the supplied findings by occurrence.",
  "delivery": [{
    "id": "O-1",
    "subject": "Roof contact A",
    "function": "support contact",
    "scope": "roof model",
    "scope_role": "target",
    "verdict": "PASS",
    "evidence_status": "complete",
    "action": "retain",
    "identity": "contact-A/R2",
    "conditions": "nominal model",
    "evidence": [{"source": "inspection-R2", "locator": "View 4", "claim": "The contact passes."}]
  }]
}
```

## Read report results and exit status

`report --view markdown` writes successful section text once to standard output and section errors to standard error. The text repeats each gap under **Open points**. When a reason holds a private path, the text refers to the field `gaps` of the JSON view. Standard error names the place of a gap: `Section 3 (claim)`, `Delivery`, `Investigation`, `Wording`, `Figure` or `Request`. A failed section with an absent field also lists the supplied fields. It returns exit status `0` for `RENDERED` or `REVIEW`, and `1` for `BLOCKED`; valid independent sections remain in the Markdown output when one section fails. Invalid input or visibility settings return exit status `2`. The default JSON view returns the structured report, section gaps and draft review on standard output and keeps legacy JSON behavior. Use the `harness.reporting.emit_markdown` output as a display view; retain the structured report when a caller needs review checks or section diagnostics.

`REVIEW` covers an unresolved question, an open item of a delivery, incomplete evidence, a field without a place, a figure that the report cannot show, an absent field, a claim with a partial lookup or an uncertain contradiction, a plan with competing or absent conditions or a failed edit, and a wording gap. `BLOCKED` covers a section, an occurrence record or an investigation that the reporter cannot read, and a request without any content.

A report without `request_id` or `original_request` still gives its result. The text names the absent field, and `draft` is empty because the language review needs both.

A record can call an item provisional. The report keeps the sentence with its numbers and says `is still open` in place of these words. The gap `wording` holds the original sentence in `sentence`. A quotation, also in straight quotation marks, and the request of the user keep their words.

## Pipeline example

This synthetic example counts files once per stage. The input supplies two matches for file A and one for B. The denominator contains three distinct files.

```json
{
  "request_id": "progress",
  "original_request": "Show file registration progress.",
  "sections": [
    {
      "kind": "pipeline",
      "data": {
        "steps": [
          {
            "operation": "Register files",
            "location": "sources.jsonl",
            "unit": "files",
            "done": ["A", "A", "B"],
            "population": ["A", "B", "C"],
            "denominator": "files on disk"
          }
        ]
      }
    }
  ]
}
```

The report shows `2 / 3` and `66.7%`. Use a separate stage for proposed statements and imported facts. Supply `null` for an unknown population. The renderer prints a dash for an unknown ratio and for a percentage with a zero denominator.

For each known population, the report lists each identifier absent from `done` once under `Pending`, in population order. For example, `population: [a, b, c]` and `done: [a, b]` produce `Pending: c`. The JSON result also returns them in each pipeline section's `pending` array with the operation, unit, count, identifiers and the JSON locator of the population field. The percentage shows `100.0%` only for a complete count and `0.0%` only for an empty one. Other values that round to these numbers show `>99.9%` and `<0.1%`. A `null` population produces no pending list because its membership is unknown. A duplicate completion counts once.

## Section records

Each section supplies a `kind` and a `data` object. A section can name a JSON file of the project in the place of `data`:

```json
{"kind": "pipeline", "record": {"path": "evidence/stages.json", "sha256": "OPTIONAL_DIGEST"}}
```

The reporter reads the file and renders its content as `data`. `path` is relative to the project. The reply then holds `evidence`, one row for each file that the reporter read: `section`, `path`, `sha256` and `bytes`. An absent file, a link, a path out of the project, malformed JSON, a digest that differs from `sha256`, or a section with both `data` and `record` gives a gap of that section. The other sections stay. The digest identifies the bytes that the reporter read; it does not prove that the record is correct.

A section can replace words in its prose. Give the map in `vocabulary`, for example `{"roof support": "roof bearing"}`. In a section without a view, the prose is the `consequence` of a `comparison` and the `answer` of a `claim` that is no passage. A quotation inside the prose keeps its words. Each other field keeps its words: terms, quoted passages, locators, names, values and units. The section of the reply then holds `vocabulary`: `applied` gives each replacement with `field`, `from` and `to`, and `kept` gives each literal field that holds a word of the map.

A section can name the images that it links: `"images": [{"path": "views/front.png", "sha256": "OPTIONAL_DIGEST"}]`. The reporter opens each file and compares its first bytes with the PNG and JPEG signatures, its name and its digest. The reply holds `image_links`, one row for each image: `section`, `path`, `state` (`verified` or `failed`), `format`, `sha256`, `bytes` and `reason`. A failed link gives a gap and the status `REVIEW`; the text of the section stays. The check does not decode the picture and does not compare it with the text.

The [fixture suite](../tests/test_reporting.py) gives input examples and the [renderer](../harness/reporting.py) defines each check.

| Kind | Input and operation |
|---|---|
| `dictionary` | Map each term to one definition in `terms`. Place this section before dependent tables. |
| `receipts` | Join the receipts of one identity. Each row of `receipts` gives `identity`, `writer` and `state`, and can give `digest`, `locator` and `sequence`. `conflict` is true for two writers or two digests. `recovery` is the last receipt with the state `complete` after a receipt with another state; it needs a `sequence` in each receipt. `authority` is `NONE`: a receipt gives no permission for a transfer. |
| `inventory` | Supply file types by path, register IDs, media target paths, URL references, SQLite row counts and byte counts. The renderer distinguishes references from unique files and prints missing paths separately. |
| `cache` | Identify the project, input database, cache path, actor, trigger and lifetime. Keep filesystem creation and refresh evidence separate. List keyword and range observations individually. |
| `bibliography` | Retain the author, year, title, edition, document language, passage language, path, pages and pending operation. Supply the original passage and source for each translation. |
| `answer` | Pair one question with one answer and locator. |
| `capabilities` | Reconcile the requested inventory with the names, owners, inputs, operations, outputs, reuse types and evidence of the supplied items. |
| `comparison` | Identify both routes and match their input, operation, format, stage, property, unit and conditions. Give each observed value and source, then state the consequence. |
| `action` | Compare recorded effects with operator intent and permissions. When applicable, check trace order, revision preservation, private destination, delegation or acquisition scope. |
| `claim` | Link a conclusion to its evidence class and locator. Supply source excerpts for quotations. Attach applicable drawing observations, lookup history, helper receipt or checker findings. The text shows the scope and status of the lookup, its fallback and original when it is not complete, and each contradiction with its resolution. |
| `planning` | Supply a planning request. The text compares the routes and names each condition with different values, each condition without a value, each unavailable route and a failed route edit. |
| `completion` | Give each task a list of required checks. Supply result codes by check name and the task names that define the requested endpoint. Only `PASS` satisfies a dependency. |

## Result and scope

The JSON view returns `markdown`, individual sections, input gaps and the complete local draft review. `RENDERED` records output generation. `REVIEW` identifies an open endpoint. `BLOCKED` reports a failed section with exit status 1 and preserves independent sections in the Markdown view. Invalid requests return exit status 2. A reviewer checks the returned wording signals, actor, domain, assumptions, original sources, translation meaning and engineering consequences. The operator establishes the provenance and completeness of the input records. A receipt hash checks byte consistency only.

For a legacy comparison whose compatibility fields differ, the report body names every differing field with left and right values and available source locators. It also names both observed values, units, stages and locators. Structured gaps retain each differing field with its left and right value. The section remains failed, `gaps` retains the section error, and Markdown CLI output also writes the technical error to standard error. Private absolute paths and `file:` locators do not appear in rendered diagnostics. Compatible sections remain visible. Typed inspection views identify each differing unit, scope or condition and suppress the supplied finding when those facts are incompatible.

Completion reports return `open_checks`, `missing_outputs`, `pending` and `complete`. The existing table distinguishes a missing check record from a recorded non-passing value and names endpoint tasks with no task record. Structured completion fields retain the same reasons. Only an explicit `PASS` completes a prerequisite. Pipeline reports leave pending work unknown when the population is `null`.

## Compare two reports from one work revision

The project caller can run its usual writer and a comparison report concurrently.
The ordinary writer keeps its own inputs and controls its own output. It does
not need to prepare JSON or use the renderer. The caller supplies the report
request from the investigation, before either report has been written.

For example, in the bound runtime a project adapter can call the following
function with an existing private revision directory, an authorized store,
and a callback for the ordinary writer.

```python
from harness.comparison import compare_reports, verify_document

receipt = compare_reports(
    report_request, directory / "README.md", write_current,
    revision="R2", store=store, on_ready=show_result,
)
```

1. The caller's `write_current(path, revision)` writes the ordinary report
   and returns the revision it used. It must preserve owner edits. The pipeline
   saves `result.json` before rendering `README.pipeline.md`. The two files
   reuse identical bytes and reject different existing content. Use a fresh
   directory for a changed revision. Keep the JSON private because it retains
   hidden fields. The standalone `eng_sk report` command remains read-only.
2. The caller's `show_result(name, receipt)` receives each finished path or
   error. Deliver available output immediately. Show the **Current agent report**
   and **Writing pipeline report** links together for manual comparison when
   both succeed. Check the revision and call `verify_document` on each path's
   receipt before presenting saved output again. This checks file integrity.
   The owner judges the conclusions and wording.
3. If a branch returns `error`, correct that input or choose an unused path.
   Keep the other file. A partial renderer result retains its section gaps.
   The receipt records elapsed seconds across both writers, each start and
   finish relative to launch, the saved input size in bytes and file digests.
   A caller can retain this receipt in its existing private project record.
   Timing and input bytes do not establish token counts or owner acceptance.

### Optional drafting and visibility

The renderer groups equal records before selecting fields. A rule such as
`{"field":"identity","action":"hide","when":{"field":"verdict","equals":"FAIL"}}`
hides the internal identity on failed occurrences. Global, project, named
report and request rules apply in that order. An explicit field request can
restore the identity. Conditions, verdicts, conflicts, essential evidence,
missing facts, consequences and checks remain available. A known defect
without a method cannot qualify as a complete proposal.

The caller can pass a trusted local `writer` callback to `compare_reports`.
This release includes no live provider selection. Keep the callback unset
for template output. Before connecting any model, disclose the model,
provider, purpose, input and call conditions. Check owner authorization,
permissions, privacy and spending limits. Never pass model configuration
or executable callbacks through report JSON.

The callback receives one batch of selected IDs, observations, reasons and consequences
with writing instructions and an optional approved terminology mapping.
Return a mapping of IDs to explanations composed from the supplied clauses.
For an observation the callback can instead return `{"order":"evidence_first"}` or `{"order":"impact_first"}` for its ID. The renderer composes the section from the exact observation and explanation. The renderer rejects new claims and falls back per section. It never retries.
Persist `receipt["pipeline"]["writing"]["cache"]` privately and pass it as
`cache` for the next revision. The renderer rechecks cached clauses against
the selected text and instructions. The receipt gives writer calls, input
bytes, reuse count, mode and fallback IDs.

When delivery records already describe the individual decisions, hide
`investigation_details` to omit the repeated investigation trace. Different
measurement scopes still carry a comparison warning. Conflicts, missing
groups and other interpretation gaps keep the full trace.

### Run one investigation and compare both reports

Use a fresh output directory for each revision. For example, an audit of a measured clearance can supply a pinned observation, maximum and available adjustment travel. For a measured 0.8 mm against a maximum of 0.6 mm the required reduction is 0.2 mm. The example uses synthetic values. A correction requires a compatible, supported method. With unknown travel, keep the failure and report the missing adjustment evidence.

Call `harness.comparison.investigate_and_compare(request, path, investigate, write_current, revision=revision)` in a report-producing application. The investigation callback returns the same request ID, work revision and findings. Supply delivery records or assessments with an investigation or independent investigations. The ordinary callback takes the path, revision and its own findings snapshot. It writes the report and returns the revision. The pipeline saves result.json and renders the sibling .pipeline.md. The read-only report command remains unchanged.

Review each branch separately. Preserve edits and retry in a new directory after a failure. The receipt measures elapsed seconds including investigation and worker overlap. Literal omissions can include paraphrases. Check them manually. Reported reuse and intervention counts come from supplied measurements. Missing counters remain unknown.

Survey records can supply units, frame_definition, assumptions, exclude, hits_definition, assembly_sequence and images keyed by local PNG or JPEG filenames with SHA-256 values. The renderer places a matching `figure` at its first finding and links the same file at later findings. It lists other supplied references separately. A `hide` rule for `survey` suppresses the entire survey. Use `images` to hide just the images or `figure` for an occurrence. Verify file contents, revision, location and permission at the project caller. The renderer checks the reference syntax only: letters, digits, `_` and `-`, the extension `.png`, `.jpg` or `.jpeg` in lower or upper case, no folder, and a SHA-256 digest in `images`. The text names each other figure with its caption and the reason, and `gaps` holds its file name. A scope statement and the result open an occurrence report. The renderer keeps internal identity, evidence status and administration in the work record unless a display rule or field request selects them.

### Select a report for the reader

Pass `report_use` in the task when the project has several report conventions. Supply the project, reader, purpose and medium. Include stage, domain, report ID and revisions for source, procedure and disclosure rights when they affect the choice. The application supplies current project decisions and an optional authorized lookup. For example, a commissioning project can use a field issue log for the crew and a turnover index for the operator.

```python
request["report_use"] = dict(project="plant", reader="crew", purpose="field issue",
                             medium="markdown", source_revision="R7")
request["expected_checks"] = [
    dict(id="alarm", target="panel 4", criterion="Trip the alarm at panel 4")
]
receipt = investigate_and_compare(
    request, directory / "field.md", investigate, write_current, revision="R7",
    decisions=project_decisions, lookup=read_reporting_examples, on_ready=show_result,
)
```

The caller applies an explicit `instruction` or a single adopted decision matching the entire scope. The reader label tolerates case and equivalent Unicode spellings. Project, purpose, medium and revisions must match exactly. Check current rights and revision at the project entry point. Mark a withdrawn decision or source with `permitted=False` or `current=False` to exclude it. A malformed or out-of-scope example leaves other candidates available. Two competing decisions require arbitration. Otherwise the project lookup receives just the scope. It searches permitted collections and inspects original examples. Return `status` and `examples` with an ID, permission, currency, source, revision, locator, benefit, evidence required, limits and cost. A complete lookup can suggest a trial with `preferred` and `rationale` when the owner delegates the choice. Keep the decision in the existing project records. A trial never changes a project default. A failed lookup leaves the original request in force.

A request instruction, adopted decision or selected example can include `section_order`. Give the exact list of section IDs in the order the reader needs. Each section must occur once. For example, an operator might need the action before test details. Supply an explicit `overview_image` and `overview_caption` when the selected report needs orientation. The renderer uses only a registered image in the visible survey. It does not infer a view from a project name.

A factual answer lists distinct source locations and counts a passage linked to the original provision only once. The structured answer preserves the individual references. A malformed second reference requires review even when the first is valid. For instance, an indexed passage and its cited manual supply one original. An independent test record can supply a second.

If an observation belongs to an incomplete evidence group, recover the missing evidence before assessing that limit. An unrelated passing characteristic keeps its own result. For adjustments, compare available travel on the same measurement basis and cite the separate constraint that the change must preserve.

For a list of defects and unresolved checks, set `result_table=True` in the selected presentation when the reader needs consequences and next steps at a glance. The table uses an action only for a supported proposal. It uses the next check when the method is unresolved. Leave the option unset for other uses.

An occurrence can name one `figure` or provide an ordered list such as `[{"name":"location.png","caption":"Location on the test stand"},{"name":"detail.png","caption":"Pressure taps at the inlet"}]`. Register each filename and digest in the survey. A captioned illustration includes a full-size link. A second occurrence can link the first illustration. Check labels, scale and viewpoint against the actual source with the project reviewer.

For a fixed requirement such as a displayed unit, supply `required_literals=["5 bar"]` on the expected check. For an illustration use `required_images={"panel.png": image_sha256}` with an approved local filename and its digest. Use `evidence_revision` to check a specific source revision against the performed record. After independent notifications the caller reads both saved documents and checks the declared values and inline image references. See each branch's `publication_gaps`. A missing value, missing illustration, changed file or unresolved project choice prevents comparison. These checks cover simple Markdown syntax and file integrity. For technical interpretation, visual content or another medium, pass `review_document(path, revision, scope)` returning a list of issues. Leave free prose to that review so an equivalent paraphrase can pass.

For a short request, load the applicable project duties independently of the investigator. Pass them to `investigate_and_compare` as `scope_baseline=dict(request_id=request["request_id"], work_revision=revision, source_revision="procedure-7", expected_checks=duties)`. Supply a nonempty list in the same format as the request checks. The caller must verify the procedure revision and access rights before use. The comparison combines these duties with explicit checks before investigation. It rejects a different request or work revision, duplicate IDs within a list and differing definitions for one ID. Correct the inputs and retry. Without a baseline only the supplied checks apply.

The receipt gives the baseline digest and source revision. The pipeline groups reasons by check identity and criterion and includes the required evidence when supplied as text. Inspect `coverage_gaps` in the saved findings for each individual reason.

The caller records `expected_checks` before inspection. The investigation returns the same ID, target, criterion, work revision and supporting evidence for each check. A defect counts as a completed check. A missing measurement leaves the affected decision open. For example, an alarm test can run successfully and show that the alarm failed to trip.

```python
request["expected_checks"][0].update(source_revision="spec-4", conditions="normal supply")
check = dict(id="alarm", target="panel 4", criterion="Trip the alarm at panel 4",
             revision="R7", execution="ran", verdict="FAIL", evidence_status="complete",
             evidence=["Event log entry 19 records no trip"], source_revision="spec-4",
             conditions="normal supply")
# The investigation callback returns this record in check_results.
```

Set `finding_id` on a criterion that requires a particular finding. When the criterion specifies both `region` and `scope_source`, the delivered `identity` must match the criterion's `target`. Set `finding_identity` to specify a different recipient or to require identity on another criterion. Only the independent criterion can supply `identity_aliases`, a list of alternate names for the same recipient. A finding cannot approve its own alias. Pin the check and finding evidence separately with `evidence_digest` and `finding_evidence_digest` from independent observations. Matching two writer inputs alone cannot establish geometry. Set `recommendation_required=True` when a defect needs a method, action and verification. Pin the applicable occurrence, reference, region, conditions, units, limits and evidence revision as needed. The caller checks each pin against the actual record. A supplied `evidence_digest` must match the canonical JSON digest of the evidence. The caller cannot independently establish whether a producer invented its source data. Keep original observations available for review.

Pass a project procedure as `procedure=contract` to prepare functional questions before the callback. Inspect `task["functional_context"]` and return the actual `required_evidence` rows and provision pins. The caller retains the original duties even if the callback drops a question. The receipt separates `question_groups`, `check_outcomes`, `incomplete_checks` and each writer’s `publication_gaps`. Missing procedure evidence affects the corresponding question. Both writers still receive the other results.

Read `comparable` for file comparison and `coverage_complete` for the supplied work list. The latter returns null without independent criteria. It returns false for gaps or legacy records without explicit execution, evidence status or a source pin. Check `unverified` on each outcome. The caller cannot establish the completeness of an omitted requirement list. A literal omission alone does not establish a missing claim. Review paraphrases against their meaning.

Use `investigation_input="prepared"` on the request for a replay of earlier work. The callback timer measures only the current invocation. Keep each attempt in a separate directory. Use `verify_document(receipt["current"], directory=archive)` to check the original file in a relocated attempt. A later report at the previous path cannot verify an archived attempt.

For confidential material, restrict the inputs in the project caller first. Use `withhold_fields` for additional exact field names at any depth in the investigation snapshot. Remove private free text and restrict attachment access at the source. Keep mandatory facts in every permitted version. Display settings control presentation only. The ordinary callback in `compare_reports` owns its separate project inputs. It must enforce the same limits. The pipeline omits links to the private JSON. If the project needs a fixed form or another medium, its ordinary writer can still deliver it. The pipeline reports the unsupported medium independently.

## Write findings for the intended reader

For occurrence reports, supply the report `subject`, `purpose` and `conclusion` at the top level. For example, a release review might identify the tabular importer, check whether it preserves submitted records, then explain that a tab stops the reader before the final record. The report uses the selected purpose or original request when you omit `purpose`. When a table covers several defects and the caller supplies no conclusion, the introduction counts the findings with defects and the questions that lack a decision. A count cannot explain the effect on the entire system. Give the overall conclusion when the evidence supports it.

Each finding names the subject and explains its function before the outcome and possible remedy. Supply applicable `technique`, `rationale`, `alternatives`, `retain` and verification details. For each alternative, include its name, method, feasibility and reason. A project can select a linked table with `result_table`. Other reports can omit the table. Use `calculations` for decisive results and `calculation_annex` for supporting steps that need a separate linked section. Keep units, assumptions, evidence and limits beside each calculation.

Include an evidence item's `origin` or `use` to distinguish an observation, measurement, assumption, calculation, inference, `rationale`, `recommendation`, owner decision (`owner_decision`), `effect`, quotation, paraphrase, translation, source claim (`source`) or method precedent (`method_only`). The report shows another origin as `Unclassified` with its text. An item without an origin shows `Origin not stated`. Give the original wording of a paraphrase, a translation or a value in `quotation`. Give the scope and the conditions of the source statement in `applicability`: the report shows each one that differs from the finding. An entry under **Sources** names an earlier entry with the same original. Give the exact claim, its locator, any warning, the reasoning and the applicable limits. For example, keep a source's original unit spelling in a quotation and give the proposed interpretation in a separate inference. The renderer preserves conflicting revisions. It links each claim to the relevant locator under **Sources** after the report and annexes.

Give each reference a title, author or issuer, edition or revision, date and permitted link where available. Use a top-level `sources` list for additional material such as figure credits. Each entry can supply the same metadata, `locator` and a brief `use`. The renderer also accepts existing text references. Supply only permitted material. The reporter cannot recover missing fields from the original documents. Check each attribution against the original before publication.

When rendering a stored job without explicit questions, the report uses its prepared functional questions and distinct follow-up questions. It checks each against the job's evidence receipts. If a required receipt lacks evidence, inspect the affected question and retrieve the source through the authorized investigation before rendering again.

### Choose navigation, terminology and correction detail

For a project that forbids HTML anchors, set `markdown_only=True` in the selected presentation. The renderer keeps subject names in the result table, links numbered citations to **Sources** and links each calculation reference to **Calculations**. Other presentations retain direct links to individual findings and locators. Review user-supplied Markdown separately. The option controls the anchors the renderer generates.

Give each occurrence its applicable terms and operations. For example, a maintenance report can include the following details.

```python
row["terms"] = [dict(original="Dichtung", translation="seal", source="Parts list, item 7")]
row["correction_steps"] = [
    dict(operation="Inspect the seat", reason="Debris can prevent contact.",
         check="Check the entire perimeter for debris."),
    dict(operation="Fit the seal", reason="The seal closes the leak path."),
]
```

Include `transliteration` when the reader needs it. Supply the translation reference in `sources` or the finding evidence too. The writer copies the supplied language. It never infers a translation. The renderer shows numbered operations only for a supported proposal within the permitted scope. Missing evidence, a conflicting observation or a restriction on advice prevents the proposal. Each optional list needs printable text in all required fields. For an invalid list, inspect the affected occurrence in `gaps`, repair the input and rerun. The report retains the original records and other findings.


### Check evidence where the reader needs it

For a project with an agreed heading, add `required_sections=[dict(heading="Pressure test", literals=["25 kPa", "inlet"])]` to an independent criterion before investigation. The check looks for one exact Markdown heading and the specified text beneath it, including subordinate headings. Another section, a link destination, a fenced code example or a comment cannot supply the evidence. Use the project review callback to evaluate meaning or allow different wording. Inspect each writer's `publication_gaps` and the common `shared_publication_gaps` before trusting agreement. Correct the missing evidence at its source and publish to a new revision directory.

The pipeline records drafting and publication durations separately. The comparison records review time and the overlap between writers in seconds. Use total elapsed time for wall time. These intervals include nested operations.

Pin `subject` on a criterion when the finding must preserve a specific subject. Supply `finding_evidence_digest` from the independent reviewed evidence list using `harness.state.digest` to detect substitution in the finding itself. The check record and the finding can carry different evidence sets. Review each against its own source. A missing finding cannot satisfy either pin.

For repeated observations with an identical procedure, select `shared_method=True` to print the function, requirement, common verification and explicit scope once before the observations. A different condition, scope, permission, source or check restores local descriptions. Each observation keeps its own subject, result and evidence.

### Reconcile the investigation with the project inventory

For direct library comparisons, use the same project and session for publication and `workflow-usage`. Supply the session's `store` for a named session. Without it, the comparison uses the current project and the default session for capture only. With capture enabled, an in-project destination and an identifier in `request_id`, each writer records one attempt with a start and a terminal event. Match `attempt_id`, `event_ids` and the output digest to each branch. A return proves the writer produced bytes. Check publication gaps and the recipient's review separately. A `capture_gap` means a transition was unavailable. The two durations can overlap.

When a caller supplies `scope_baseline`, keep its full investigation before passing the results to the comparison. The comparison records each duty's origin in `duty_sources`. It isolates duplicate identities and records outside the combined inventory. Empty nested placeholders supply no evidence. It also isolates a finding if its region, role, source or permitted operations differ from any bound duty. Both writers receive the remaining rows and a scope warning. The receipt identifies each isolated record by collection, position, digest and reason. Verify the scope change against the project instructions before creating a new revision. A discovered hazard warrants a separate review even when the current request excludes action.

Use separate check IDs for distinct observations. Several checks may identify one shared finding via `finding_id`. Each check must agree with the shared finding. If one duty needs different findings, record distinct checks for each interface under the same source and occurrence. An added finding never expands authority. Without a project baseline the comparison retains the existing partial-list behavior.

The pipeline excludes its own generated coverage warnings when it checks required report text. A warning that names a missing subject cannot replace the finding.

## Read DreamOn iteration and cumulative reports

Use `eng_sk /eng_sk_dreamon report` to read Markdown or JSON statistics from DreamOn's stored stage observations. The command renders the existing ledger without running a stage. After DreamOn runs a stage or iteration, the local results index at `tmp/architecture-results/README.md` links to the DreamOn index, individual iterations and cumulative Markdown and JSON. If writing the report fails, use the read command to recover the view from saved stage observations.

```mermaid
flowchart LR
  A[DreamOn stage caller] --> B[(Saved stage observations)]
  B --> C[DreamOn report renderer]
  C --> D[Iteration and cumulative Markdown and JSON]
  D --> E[Local results index]
```

The report starts with the work area, review purpose, stop condition and pending work. Consolidation can find zero new input revisions while the queue still contains pending work. An older receipt with no usable counter shows unavailable. Each analysed observation can show the evidence status, prior remedy, responsible component availability and the fact needed before the next action. Use the private observation for the component and exact source text when the report refers to it. A disposition gives no implementation authority.

The CLI, Markdown and JSON use the same counters. For example, an older report can show four stage attempts, one partial stage, one readiness stop, zero execution errors and zero verified effects. The old implementation stage entered the readiness check and stopped before the patch path. New runs stop at the readiness check before recording an implementation stage. Compare the selected iteration with `iteration_summary` and the cumulative or selected stage ledger with `summary`.

| Counter | Counted items |
|---|---|
| Source observations | Observations in analysed source groups. The report counts a linked journal revision once across attempts. It shows how many source groups supply counts and leaves unavailable counts unknown. |
| Stage attempts | Distinct recorded stage invocations, including a partial invocation in an older receipt. |
| Readiness stops | Distinct iteration receipts in which an open proposal stopped implementation. |
| Execution errors | Distinct stage attempts that recorded an exception or an error status. Reported gaps and readiness diagnostics have their own counters. |
| Verified effects | Distinct commits that applied implementation receipts identify. Recovering a receipt for the same commit adds no effect. |

The report shows failed and interrupted attempts, outcomes, and measurement coverage. Stage durations sum the recorded attempts and can overlap. Wall coverage merges overlapping intervals only within the same clock. Peak memory reports the highest observed peak in KiB. Input, output and cached token classes have independent coverage. Charges retain currency, rate version and billing or estimate basis. Missing measurements appear as unavailable.

For a caller that supplies observations, pass the ordered run ledger to `kb.dreamon_report.render(root, runs, persist=False)`. Each iteration has an `id`, `area`, `revision`, `stop` and `stages`. Use stable IDs across repeated delivery. Stages accept `seconds`, `cpu_seconds`, `peak_kib`, `inputs`, `outputs`, `records` and optional resource counters. Supply `started_at`, `finished_at` and a shared `clock` only for intervals with the same time basis. Use `kind="measurement"`, `work="ordinary"` and a stable attempt ID for ordinary work recorded inside a DreamOn stage. Use `kind="goal_outcome"`, a stable record ID, `goal_id`, `eligible` and `verified` for independently verified goal outcomes. Add `requested_at`, `verified_at` and `clock` when their time basis agrees.

Pass public-safe IDs, model names and evidence locators. The renderer projects allowlisted fields and keeps record payloads out of Markdown and JSON. It reports conflicting identities and excludes those observations from aggregate values. An absent observation remains unknown. Review affected records in the saved ledger and render again after correction. The renderer does not determine lastingly improved work from technical checks or partial resource records.

During analysis, the normal caller collects linked ordinary-work observations from the current project's authorized incident, journal, operation and managed dispatch records through `harness.dreamon_usage.observations(store, finding)`. Stable attempt references let cumulative reports count repeated observations once. Route duration and response size remain separate from operation duration and stage byte counters. The adapter excludes conflicting event identities. An absent model, counter or charge leaves that measurement unavailable.

### Account for goals in ordinary work

The `workflow-usage` report and DreamOn read the same operation and dispatch evidence. Inspect `goal_accounting.goals` for current project, actor and session goals. A name of a rate or a model stays complete, and `goal_accounting.warnings` names each field that can hold a private value. Each entry identifies the goal revision, check counts, operation attempts, retries, evidence references and linked dispatch attempts. The reader counts a retry transition and its matching dispatch retry once. Provider wait measures the synchronous call in seconds. It overlaps operation time. Do not add these times together.

The reader counts a verified success only when the saved goal and completion incident agree on the checks and targets for the same revision, every check passes and each completion check tests a value. A presence check alone cannot establish correctness. Earlier records without this evidence leave the outcome unknown. A failed result can have a complete trace. A successful result can lack the request, attempt or output evidence needed to retrace it.

The `goal_accounting.comparison` fields separate the mean time from a unique submission to verified success from the mean duration across all eligible goals, including failures. Missing starts or end times prevent a complete mean. Conflicting incident IDs, invalid retry links and partial request scopes prevent a complete comparison.

Managed cost per verified success divides settled dispatch charges across eligible goals by the number of verified successes. It includes failed attempts and counts a shared dispatch once. Every charge needs a known owner in scope, billing unit and rate version. The reader keeps separate charge groups when the units or rates differ. It leaves the ratio unavailable for mixed groups, incomplete attribution or zero successes. Managed dispatch charges exclude unrecorded host costs.

The host submission hook records the active goal revision when the current request receipt matches the saved request and the current owner goal names that request. A submission shared by several goals does not establish a separate start time for any one goal. The cumulative report reconciles compatible updates to ordinary goals and managed dispatch attempts. A later verified result or settled charge can complete an earlier partial record. Conflicting known results or settled charges remain visible as conflicts and do not enter aggregate totals.

The runner measures logical input and output sizes from canonical JSON payloads in bytes. These values do not measure disk or network traffic. It records process CPU time including completed children and the largest process peak in KiB. Stage durations exclude final report rendering. The budget tracks growth of the private working database. Capture counts project events between reader positions and the log entries it actually appends. Its byte counts cover the consumed source interval and the logical entries. The reader omits unavailable input and byte counters from early capture records. Consolidation counts distinct current records. The ledger reports unavailable counters separately.

For comparable ordinary work, `seconds_to_first_verified_success` measures each successful goal from request through first independent verification. A faster result requires equal cost and success rate. A lower cost per verified success requires equal success rate. A higher success fraction requires equal time or cost per exposure. DreamOn includes failed exposures in effort and cost per verified success. Without any success the denominator vanishes and the measure stays unavailable. An ordinary exposure duration alone cannot establish time to first verified success.

The ordinary-work comparison reports the baseline and later exposure counts, verified success fractions, recurrence after the correction, and comparable time and cost per exposure. Each comparison retains its finding ID and input revision. The projection reports missing evidence and the count of excluded observations. It keeps exposure identifiers, free-text causes, and exclusion details in the original records.

### Compare a declared group of original tasks

Run `eng_sk workflow-usage --cohort NAME --cohort-digest SHA256` for the caller's declared comparison. The input files are `workflow-cohorts/NAME.cohort.json` and optional `workflow-cohorts/NAME.observations.json` inside the project owner's private harness state directory. The reader verifies the declaration's digest and project, actor and session. The files need owner-only permissions and cannot be links. Use a simple ID for each file name. The read returns the existing usage counters and a separate `declared_comparison`; task and goal filters cannot change a declared population.

Use declaration version 2 for verified comparisons. Pin the ID, project, actor, session, declaration time, immutable cutoff, before and after windows, treatment revisions, charge horizons and matching dimensions. Pin the original goal revisions, decision obligations, restrictions, task eligibility and tolerances before the first exposure. The owner-private proof policy names authorized source owners and each independent reviewer's exact cases and observation kinds. The reader retains version 1 observations as legacy reports and leaves their unsupported verification and cost-per-verified values unknown.

Store an exact proof under `workflow-cohorts/NAME.proofs/OWNER/ID.REVISION.json` and the referenced bytes under `workflow-cohorts/NAME.proofs/OWNER/ARTIFACT.artifact`. The proof includes version 1, project, actor, session, cohort digest, owner, ID, revision, full observation with its source pin omitted and the artifact name and SHA-256. The cohort pins tolerance and case declarations from `OWNER/ID.REVISION.declaration.json`. A declaration file has the same project, actor, session, owner, ID and revision fields plus a `declaration` object. Use `kind: "tolerances"` with the exact `tolerances`, or `kind: "eligibility"` with the full `case` omitting its eligibility source pin. The reader checks the declaration and proof bytes and the separate artifact digest before accepting any version 2 proof. A typed source reference or reviewer name alone supplies no independent check.

Record each observation's occurrence, proof availability and recording time and its receipt revision. A separate consumer receipt records actual delivery with its own time and identity when available. Use ISO timestamps with offsets. The reader partitions by the outcome cutoff before resolving repeats and conflicts. The later view distinguishes a duplicate, a conflicting observation at the same revision, a new revision and a distinct event. Later outcome records leave the cutoff outcome intact. The comparison reports separate digests for cutoff evidence, charge evidence and the full observation ledger. Case receipts state the exact treatment revision. An independent effect audit states the covered interval and forbidden effects.

Each original goal needs a qualifying proof. A route can list original goals and map one or more projected goals to them. A split needs separate evidence for both subgoals. A merge retains each original goal's check. For `same`, `split` and `combined`, each mapping supplies `evidence` IDs of qualified goal checks that name the same `projection` and their `projected_goals`. The report lists omitted, superseded and extra goals separately. Only the original goal checks count toward the fixed original denominator. A decision trace retains its reason and evidence IDs. It covers the decision when those observations belong to the same admitted task and cutoff.

Each producer attempt has one identity and multiple exact case, goal, treatment and downstream consumer links. Record usage with its amount, unit, basis and status. Repeated receipts count the attempt once. Conflicting receipts leave that amount unresolved. A complete independent census names the exact attempts and its eligible charge horizon. The rate includes observed failed work and remediation through that horizon, including qualifying costs recorded after the outcome cutoff. Reconcile additive arm allocations to the producer amount. Report peak memory as a high-water level and keep overlap non-additive. The full-cost rate needs the complete applicable census, comparable measured expenditure and a positive verified-task count. The managed and partial amount views keep their own coverage.

The producer keeps monotonic stage-duration sums, the union of Unix stage intervals, CPU sums, the runner's Unix interval, the terminal dispatch duration and the reservation runner-to-completion interval as separate measurements. A missing interval remains unknown. The structured stage counters count encoded inputs and outputs. The capture counters name event-log bytes examined. The memory counter records the maximum reported process or child high-water mark. The report leaves host memory and operating-system disk I/O unknown unless their own instruments supply measurements. Owner acceptance remains a separate record.

### Offer a scoped recovery read

Use `eng_sk workflow-feedback --goal-id GOAL --request-id REQUEST` while a current active goal still owns the pinned request. The command returns an offer only when the stored request has a material functional evidence gap. It identifies the gap and offers the scoped `status REQUEST --detail task` read. It never grants repair authority. One notice is recorded for the same goal revision, request and evidence gaps. A repeated call returns the notice ID without showing the advice again.

The authorized receiver may add `--notice-id NOTICE --stage STAGE --evidence-id EVIDENCE` to acknowledge `shown`, `understood`, `used`, `rejected`, `corrected` or `verified` separately. The command return records an offer, while these receipts record the receiver's own observations. A claim of independent verification stays pending until the relevant proof and reviewer can be established. A late acknowledgment preserves whether its original goal and request were still current. Captured notice content excludes the question, source body and prompt.

### Read every finding attempt in a DreamOn batch

Use `eng_sk /eng_sk_dreamon report BATCH_ID` with the `batch_id` from the run. The report returns every retained attempt in order, including attempts after the detailed iteration reporting threshold. It records the finding revision, operation, outcome, proposal decision and iteration ID where one exists. A later queue update leaves the earlier attempt intact. Use `report ITERATION_ID` for the detailed iteration report.

The helper decision table shows what DreamOn offered and why it deferred other requests. Host events and answer receipts appear when the protocol records them. A dash identifies missing evidence. Read the original packet with the assignment review command when the receiver needs its question or sources. Older passes can supply summary counts without individual attempt records.

### Selecting a writing procedure

The prompt interpretation can carry `writing_context` from a validated current-task receipt. A subjectless request for results uses that context only when the receipt identifies one current task. The context names the expected content and a suggested typed writer view. A caller can pass that context as `response_context` to `report`; an explicit `view` takes precedence. The writer uses only supplied records and reports missing fields. A missing required postmortem guide leaves the incident facts available and adds a template gap.

Document requests can return local template candidates and exclusions. The selector checks the guide's template and companion SHA-256 pins, records the compared properties and denominators, and retains candidates beyond the displayed count. The request names an explicit template before an applicable project decision or revision continuity. A recommendation grants no authority and does not create a document.
