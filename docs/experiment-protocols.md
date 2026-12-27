# Investigation and experiment records

An ordinary `eng_sk plan` request can carry an `investigation` object. Supply the discipline, subject, exact baseline reference, measurement or operating conditions, unresolved duties and reviewer's prior exposure to the proposed solution. The packet supplies discipline-specific factual questions for mechanism, reason, location, interaction or a proposed change. Select `purpose`, `physical_mechanism` or `history` for the reason duty when it matters. The packet keeps constraints, decision criteria and contrary evidence visible. It omits the preferred solution. A reviewer who knows the proposal declares that exposure. The packet leaves independent review unestablished.

For local source research, add the decision, permitted source origins, quality criteria, maximum read count, required independent origins and actual returned records. Each record names the duty, assertion, claim, side, applicable conditions and an exact source with document identity, edition, date, locator and revision pin. The result groups original sources across editions and copies. It records contrary claims at the same assertion and preserves separate evidence gaps per duty. The reader reports sufficient evidence, exhausted scope or budget, or open questions. A bounded, pinned no-new-leads observation can supply the stop reason. The plan reader evaluates supplied records and starts no source search.

For a diagnosis, specify the original failure condition and an independent unaffected function. State why each competing explanation fits or conflicts with evidence and what observation would distinguish it. The cause comparison keeps the unnamed cause open. Predictions that do not distinguish any named causes yield no next test.

## Freeze a protocol before exposure

Send a JSON record to `eng_sk decide` and confirm it at the local terminal. An `experiment_draft` holds an `event_id` and a `protocol` with the following fields.

| Part | Fields |
|---|---|
| Identity | `id`, `revision`, `question_id`, `test_id`, `discipline` and `purpose` |
| Comparison | `hypothesis`, `comparison`, exact `baseline` pin, `specimen`, `run` and `predictions` |
| Procedure | `variables`, exact `method` and `instrument` pins, `controls`, `conditions`, `quantity` and `unit` |
| Sample | `uncertainty_method`, `sample_rationale` and `minimum_observations` |
| Decision and protection | `criterion`, `protective_limits` and `stop_criteria` |

A pin contains `id`, `revision` and a SHA-256 `digest` of the exact source record. A bound gives the `side` (`min` or `max`), finite value, inclusive rule and source pin. Bounds use the protocol unit and measurement conditions. Predictions map cause IDs to `PASS` or `FAIL` at that fixed criterion. Choose `confirmatory`, `exploratory` or `feasibility` according to the purpose. Exploratory and feasibility results stay outside a confirmatory comparison.

Additional records name the exact protocol pin returned by the draft.

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Authorized: confirm the exact revision
    Authorized --> Exposed: record exposure
    Authorized --> Stopped: owner stop
    Exposed --> Stopped: protective limit or owner stop
    Exposed --> Reviewed: freeze the comparison
    Stopped --> Reviewed: record incomplete comparison
    Reviewed --> Draft: new revision and predecessor pin
```

1. `experiment_authorize` authorizes the latest draft. `experiment_expose` records the owner-authorized exposure and returns its identity and recorded time. The owner performs any real exposure through the discipline's authorized procedure.
2. `experiment_observe` supplies an `observation` with the exposure ID, measured time in Unix seconds, specimen, run, conditions, method and instrument pins, source pin, quantity, unit, value, uncertainty and `kind: measured`. The reader checks method, scope, instrument, time and evidence against the protocol. Unit conversion applies to the observation and its uncertainty. A repeated source identity does not supply another sample.
3. `experiment_stop` records a protective stop and its reason. A measured interval that crosses or fails a protective bound also records a stop. A stopped revision cannot authorize another exposure. A repeated exposure receipt reports the current phase and grants no new exposure. The journal keeps earlier readings, the protective reading and later readings with their timing and disposition. It marks an unfinished comparison incomplete.
4. `experiment_review` freezes the result at the protocol's criterion with its evidence and separate result, information and validity. A revised threshold needs a new revision with the preceding `previous_digest`. Review stopped work before recording an amendment. The previous protocol and verdict remain available at their exact revision. Owner acceptance remains a separate decision.

To read a protocol, send `{"experiment":{"id":"…","revision":1,"digest":"…"}}` to `eng_sk plan`. To use it in a cause question, put that pin in `tests[].protocol` and use the exact protocol question ID, test ID and predictions. A test ID or supplied reading alone grants no prediction evidence. Only reviewed, protocol-bound readings with a decidable outcome can exclude a cause. Conflicting readings keep the explanation open. The next-test projection proposes a discriminating measurement. Its test selection does not authorize exposure.

The command records owner decisions and supplied observations. Actual physical results and effects require evidence from the discipline procedure and the named specimen, instrument and conditions.
