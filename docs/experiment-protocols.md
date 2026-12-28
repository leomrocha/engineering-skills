# Investigation and experiment records

An ordinary `eng_sk plan` request can carry an `investigation` object. Supply the discipline, subject, exact baseline reference, measurement or operating conditions, unresolved duties and reviewer's prior exposure to the proposed solution. The packet supplies discipline-specific factual questions for mechanism, reason, location, interaction or a proposed change. Select `purpose`, `physical_mechanism` or `history` for the reason duty when it matters. The packet keeps constraints, decision criteria and contrary evidence visible. It omits the preferred solution. A reviewer who knows the proposal declares that exposure. The packet leaves independent review unestablished.

For local source research, add the decision, permitted source origins, quality criteria, maximum read count, required independent origins and actual returned records. Each record names the duty, assertion, claim, side, applicable conditions and an exact source with document identity, edition, date, locator and revision pin. The result groups original sources across editions and copies separately for `for` and `against` claims. It reports `CONFLICT` when both sides supply applicable evidence for the same assertion. Opposition alone leaves the question open unless `rejection_answers` explicitly lists that duty and assertion and enough independent opposing sources meet the conditions. In that case the result records the assertion as `REJECTED`. A question with both supported and rejected assertions records `RESOLVED` when every assertion has an answer. Missing evidence leaves its own duty open. The reader reports sufficient evidence, exhausted scope or budget, or open questions. The reader records a caller’s no-new-leads statement separately. It checks each named local source without starting a search. Supply the project-relative `source.path`, the file SHA-256 in `source.pin.digest` and either `whole source` or a `locator` object with inclusive `start_byte` and exclusive `end_byte`. The reader compares the UTF-8 passage with the exact claim. It keeps unverifiable claims in `reported_claims` and continues independent questions. The match establishes the source wording. The caller reports method quality and applicability. Physical validation requires an independent check.

For a diagnosis, specify the original failure condition and an independent unaffected function. State why each competing explanation fits or conflicts with evidence and what observation would distinguish it. The cause comparison keeps the unnamed cause open. Predictions that do not distinguish any named causes yield no next test.

## Freeze a protocol before exposure

Send a JSON record to `eng_sk decide` and confirm it at the local terminal. An `experiment_draft` holds an `event_id` and a `protocol` with the following fields.

| Part | Fields |
|---|---|
| Identity | `id`, `revision`, `question_id`, `test_id`, `discipline` and `purpose` |
| Comparison | `hypothesis`, `comparison`, exact `baseline` pin, `specimen`, `run` and `predictions` |
| Procedure | `variables`, exact `method` and `instrument` pins, optional source-pinned `instrument_range`, `controls`, `conditions`, `quantity` and `unit` |
| Sample | `uncertainty_method`, `sample_rationale` and `minimum_observations` |
| Decision and protection | `criterion`, `protective_limits` and `stop_criteria` |

A pin contains `id`, `revision` and a SHA-256 `digest` of the exact source record. A bound gives the `side` (`min` or `max`), finite value, inclusive rule and source pin. Bounds use the protocol unit and measurement conditions. Supply `instrument_range` as a list with one bound per known side from the instrument's calibration or range record. Adding or changing a range requires a new protocol revision once the owner has authorized the current draft. An older protocol without `instrument_range` can still compare readings under its original fields. Its result supplies no instrument-range check. Predictions map cause IDs to `PASS` or `FAIL` at the fixed criterion. Choose `confirmatory`, `exploratory` or `feasibility` according to the purpose. Exploratory and feasibility results stay outside a confirmatory comparison.

Additional records name the exact protocol pin returned by the draft.

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Authorized: confirm the exact revision
    Authorized --> Exposed: record exposure
    Authorized --> Stopped: owner stop
    Exposed --> Stopped: protective limit, unverified protection or owner stop
    Exposed --> Reviewed: freeze the comparison
    Stopped --> Reviewed: record incomplete comparison
    Reviewed --> Draft: new revision and predecessor pin
```

1. `experiment_authorize` authorizes the latest draft. `experiment_expose` records the owner-authorized exposure and returns its identity and recorded time. The owner performs any real exposure through the discipline's authorized procedure.
2. `experiment_observe` supplies an `observation` with the exposure ID, measured time in Unix seconds, specimen, run, conditions, method and instrument pins, source pin, quantity, unit, value, uncertainty and `kind: measured`. The reader checks method, scope, instrument, time and evidence against the protocol. Unit conversion applies to the observation and its uncertainty. The reader checks a declared instrument range and evaluates protection before counting samples. An exact repeated observation adds no evidence. Different revisions of one measurement source can contribute different verdicts. The sample count includes that source ID once. `OWNER_SUPPLIED` records the owner's source pin. The launcher checks its consistency with the admitted records for this protocol and does not reopen the measurement source. Two different digests for the same source ID and revision leave its binding in `CONFLICT`. The launcher keeps both pins and stops the exposure with `UNKNOWN` protection. The conflicting submission supplies no comparison verdict.
3. `experiment_stop` records a protective stop and its reason. A valid measurement interval that fails a protective bound records `FAIL` for protection. An interval crossing a protective bound records `INCONCLUSIVE`. A reading outside or across a pinned instrument range, or precision that prevents checking protection, stops the exposure with `UNKNOWN` protection. The reader preserves the reading and supplies no comparison verdict from it. A stopped revision cannot authorize another exposure. A repeated exposure receipt reports the current phase and grants no new exposure. The journal keeps earlier readings, the protective reading and later readings with their timing and disposition. It marks an unfinished comparison incomplete.
4. `experiment_review` freezes the result at the protocol's criterion with its evidence and separate result, information and validity. A revised threshold needs a new revision with the preceding `previous_digest`. Review stopped work before recording an amendment. The previous protocol and verdict remain available at their exact revision. Owner acceptance remains a separate decision.

To read a protocol, send `{"experiment":{"id":"…","revision":1,"digest":"…"}}` to `eng_sk plan`. To use it in a cause question, put that pin in `tests[].protocol` and use the exact protocol question ID, test ID and predictions. A test ID or supplied reading alone grants no prediction evidence. Only reviewed, protocol-bound readings with a decidable outcome can exclude a cause. Conflicting readings keep the explanation open. The next-test projection proposes a discriminating measurement. Its test selection does not authorize exposure.

The command records owner decisions and supplied observations. Actual physical results and effects require evidence from the discipline procedure and the named specimen, instrument and conditions.
