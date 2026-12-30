# Reuse and compile engineering procedures

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

The [operator launcher](harness.md) looks up a project operation when a request arrives. The procedure command reads the same project and session. It compares input types, units, frames and conditions, lists matching requests and searches local Python filenames, functions and dictionary keys without importing the project. Its candidates require review. The command uses no language model or network service.


For consecutive links to different sections of one Markdown file, the project reader reuses the most recent successful parse within the lookup. It checks each path, file identity, size, change time, modification time and section boundary. A missing section leaves other sections available. The next lookup reads the source again.


1. **Inspect an operation**

   Run the operator from the project directory. Set `ROOT` to the runtime directory. A project with a binding can prefix each script path with `.engineering-skills/run.py`. The example uses an existing EnergyPlus arithmetic record. The [source](https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v24.1.0/doc/input-output-reference/src/overview/group-simulation-parameters.tex) gives six zone timesteps per hour as ten minutes per step. This exercise checks the duration calculation only.
   ```sh
   eng_sk() { uv run --offline --no-sync --no-cache --project "$ROOT" python -B "$ROOT/scripts/eng_sk.py" "$@"; }
   eng_sk_procedure() { uv run --offline --no-sync --no-cache --project "$ROOT" python -B "$ROOT/scripts/eng_sk_procedure.py" "$@"; }
   request='{"request_id":"duration-1","conditions":{"edition":"v24.1.0"},"input":{"scope":"v24_1_zone_timestep_arithmetic","facts":{"zone_steps":{"value":6,"unit":"steps/h"}}}}'
   echo "$request" | eng_sk execute zone-duration
   eng_sk_procedure inspect duration-1
   ```
   An unknown operation returns exit code 1 and retains the request. Inspect the knowledge matches, any missing sources, candidate scripts and existing registrations. If the operation already has a verified revision, reuse it. For a change to that revision use the launcher’s explicit staging and version checks.


2. **Stage an executable resource**

   Use the following fixture when the project authorizes development and the search confirms the gap. The operator supplies expected values and an owner. The compiler checks the scope and revision against the catalogue and uses the existing evaluator to generate a registry entry with the typed steps, evaluator and source record. A manual step or missing rule proof requires independent evidence. The compiler never evaluates instructions in the source text.
   ```sh
   eng_sk_procedure stage duration-1 <<'JSON'
   {"owner":"fixture-author","role":"simulation-expert","conditions":{"edition":"v24.1.0"},
    "resource":{"kb":"engineering","id":"R-EP-ZONE-CALC","rev":1,"snapshot":"building-thermal-01","scope":"v24_1_zone_timestep_arithmetic"},
    "expected":{"calculation.value":10.0,"calculation.unit":"min"},
    "decision":"Use the documented reciprocal step where the project lacks an active duration procedure."}
   JSON
   ```
   To register an existing script, replace the `resource` field with `helper`. Supply `entry` as a relative Python file, `files` as the mapping of that entry and every dependency to its SHA-256, `source` as the procedure and edition, and `require_input` as the field-to-value mapping for applicability. The helper accepts a JSON request path and prints one JSON object. Include expected output fields in `expected` and extra test records in `additional_cases` using the [launcher fixture format](harness.md). The worker checks the original input and each additional case before returning a revision. The operator reviews source rights, domain, assumptions, dependencies and outputs. A failed stage leaves active revisions intact.


3. **Activate and repeat**

   An independent reviewer checks the returned revision and evidence. Use the actual reviewer identity and the exact revision in the commands below. The operator records the review and activates the revision through the existing registry. The host enforces operator and reviewer identity.
   ```sh
   eng_sk activate zone-duration "$REVISION" --reviewer "$REVIEWER"
   echo "$request" | eng_sk execute zone-duration
   echo '{"request_id":"duration-2","conditions":{"edition":"v24.1.0"},"input":{"scope":"v24_1_zone_timestep_arithmetic","facts":{"zone_steps":{"value":12,"unit":"steps/h"}}}}' | eng_sk execute zone-duration
   ```
   The alternate input gives five minutes per zone step. Both jobs use the same revision. A different scope, unit or source invalidates the dependent check. Inspect the reported gap, correct the inputs or review a new revision. Repeat the original request with its original identifier only when the payload stays unchanged.


4. **Define a procedure**

   A [subject library](libraries.md) can name the contract file as a member of kind `procedure`. Its manifest repeats no field of the contract. `library stage LIBRARY MEMBER` tests a contract with the files of its library, see [Share between two projects](libraries.md#share-between-two-projects).

   Add the optional object `definition` to a contract of `eng_sk stage` or to the specification of `eng_sk_procedure stage`. Every field of it is optional. A list `[]` is a statement: `"effects": []` says that the procedure has no effect. The code never fills an absent field. For a compiled resource, the record states `goal`, `inputs`, `outputs`, `steps` and `references`, so the definition cannot state them.
   ```json
   {"operation":"shim-thickness","role":"mechanical-engineer","entry":"half.py","dependencies":[],"term":"shim",
    "source":"Invented note 4","owner":"author","conditions":{"joint":"flange"},"checks":["shim"],
    "cases":[{"input":{"gap":{"value":4,"unit":"mm"}},"expected":{"shim":2.0}}],
    "definition":{
      "subject":"flange joint","goal":"Give the shim thickness for a measured gap","method":"half of the gap",
      "prerequisites":["The faces are clean."],"effects":[],"selection":["Use it for two equal shims."],
      "steps":[{"id":"measure","action":"Measure the gap."},{"id":"divide","action":"Divide the gap by two."}],
      "inputs":[{"name":"gap","type":"number","unit":"mm","required":true}],
      "outputs":[{"name":"shim","type":"number","unit":"mm"}],
      "references":[{"id":"NOTE-4","revision":1,"locator":"page 3"}],
      "counterexamples":[{"input":{"gap":{"value":-1,"unit":"mm"}},"reason":"a gap is not negative"}],
      "interface":{"revision":1,"supports":[1]}}}
   ```
   For a contract with `calculation`, name `purpose` in `inputs` when the result depends on the purpose of the request. Check the staging result. Only `purpose: "shared"` allows reuse across decisions. The launcher keeps the purpose as an input when the procedure reads it or a case requires it. See [the harness reference](harness.md).

   `name` is a dot path in the input or in the result. `type` is `number`, `text`, `boolean`, `object` or `list`. Only a number has a `unit`. An input is required when `required` is absent, and `show` gives the input as the owner stated it. A text stays on one line, in any script, and holds no control character. `supports` lists the interface revisions that a caller can use, with the own revision. A step can also have `entry`, `inputs`, `needs` and `outputs`: see "Run a procedure in steps".

   `stage` refuses an invalid definition, names the field and stores nothing. The reply lists each field that nothing states in `absent`. `stage` also runs each counterexample. Without `expected`, the procedure must refuse the input: the type check stops it, or the entry ends with an exit code other than 0. An entry that ends with exit code 0 and prints no valid result stops the stage. A denial of the sandbox that the launcher recognizes is no refusal of the procedure and also stops the stage: check the input before the effect. The section "Protections of a run" of `docs/harness.md` names the denials that the launcher does not see. A unit that `kb/units.py` does not hold, for example `kn` for `kN`, also stops the stage when the table holds the declared unit. With `expected`, the result must hold these values. `counterexamples` in the reply gives the outcome and the message of each refusal. Read the message: an error with another cause also counts as a refusal. `effects`, `prerequisites`, `selection`, `method` and `steps` without `entry` are statements of the owner. The code does not prove them.


5. **Run a procedure with units**

   A caller gives an input with a declared unit as an object with `value` and `unit`. The launcher converts another unit of the same dimension with the table of `kb/units.py`. With `{"gap":{"value":1,"unit":"inch"}}` the procedure above receives 25.4 mm and gives `{"shim": 12.7}`. The job keeps the request as the caller wrote it.

   A missing input, a missing unit, a wrong type, a unit of another dimension or two readings that differ stop the preparation. The job is `BLOCKED` and no run starts. `gap` of the job names the input, for example `input gap: no conversion from s to mm`. The message shows the first 60 characters of a longer unit and its length. Correct the input and send it with a new request ID. An output of another type or unit gives no result, and the message names the output. Correct the procedure and stage it again. A number without a declared unit accepts no unit, because the definition states no unit to compare.


6. **Read the stored procedures**

   ```sh
   eng_sk_procedure catalogue
   eng_sk_procedure catalogue shim-thickness --limit 20
   eng_sk_procedure show shim-thickness
   eng_sk_procedure show shim-thickness --revision "$REVISION"
   ```
   `catalogue` lists each stored revision, also an inactive or quarantined one, and each registered capability. Without `--limit`, or with `--limit all`, the reply holds every row. With more rows than the limit, `status` is `PARTIAL`, `total` gives the number of rows and `next` gives the command for the next page. A changed catalogue refuses an old cursor. Start again with the command in the message.

   `show` gives one record. Without `--revision` it gives the active revision or the only stored one. An ID that names a procedure and a capability needs `--kind`. `absent` lists the paths that nothing states, and `stated_in` names the origin of each stated field. `availability` keeps four facts apart: `stored`, `active`, `executable` and `applicable`. `executable` is `false` for a changed manifest, a quarantined revision, another host, an invalid definition, the harness off or a missing component, and `reason` names the cause. `applicable` is `not assessed`, because the catalogue has no request. `eng_sk_procedure find GOAL` assesses a goal, and `eng_sk_procedure inspect REQUEST_ID` assesses a stored request. A row in the catalogue gives no permission to run a procedure.

   A registered capability describes an operation and its applicability. Each entry has `id`, `revision`, `operation`, `trigger`, `constraints`, `owner_profile`, `inputs`, `outputs`, `components`, `evidence`, `prerequisites`, `entry_point`, `checks` and `invalidation_keys`. `eng_sk inspect` reports the permission-filtered inventory and availability reason. The registry does not grant execution authority.

   A plan stage can bind a capability with `id`, `revision` and `evidence`. Each evidence entry names a requirement and a source pin. The planner checks the capability revision, stage operation, required evidence pins and current availability. The planner lists an ineligible route under `unavailable` with its reason. The reason identifies the affected stage or missing or stale evidence when those conditions cause the route to fail. The planner retains eligible alternatives. A stage without a capability reference keeps the legacy resolver. A capability reference does not authorize execution; trusted operation controls still check authority.


7. **Replace a procedure without an unseen interface change**

   When one of the two revisions states an interface, the receipt of `eng_sk activate` and `eng_sk rollback` holds `interface` with `previous`, `current`, `supports` and `dropped`. `dropped` lists the interface revisions that the earlier procedure supported and the new one does not. An unknown value is `null`.

   `activate` compares each interface revision that the new revision states in `revision` or `supports`. The other side is the last definition of this interface revision that was active, also when a revision without an interface came between. A revision that a rollback removed does not count. `activate` refuses the new revision when it breaks the interface: an output is missing or has another type or unit, an input has another type or a unit without conversion, or an input is new and required. The message names the field and the interface revision, and the active revision stays. Restore the field, or state another interface revision and leave the broken one out of `supports`.

   When no definition of the interface revision itself was active, `activate` uses the last active definition that supports it. A missing output is then no refusal, because it can belong to a later interface revision: compare the outputs in the review. When no active definition stated or supported the interface revision, there is no comparison. A rollback stays possible.

   `uv run --offline --no-sync python -B benchmarks/procedure_catalogue.py` in the source checkout shows these cases with invented procedures.


8. **Find a procedure by its goal**

   Before you write a helper or register a procedure, search for the goal. The command compares words. It starts no procedure and uses no vector search.
   ```sh
   eng_sk_procedure find "find the shim thickness for a measured gap"
   eng_sk_procedure find - <<'JSON'
   {"goal":"find the shim thickness for a measured gap","conditions":{"joint":"flange"},"input":{"gap":{"value":3,"unit":"mm"}},
    "answers":[{"condition":"The faces are clean.","answer":true,"evidence":"inspection note 7"},
               {"condition":"Use it for two equal shims.","answer":"unknown","question":"Are the two shims equal?"}]}
   JSON
   ```
   `candidates` lists each stored revision and each registered capability, also one that does not fit. `total` gives their number. `matched` counts the candidates with an agreeing word, and `status` is `NO_MATCH` when no candidate has one. A page holds 1,000 candidates. `--limit` accepts another number or `all`, and `next` gives the command for the next page.

   Each candidate keeps these facts apart:

   - `position` is the reading order by words. It is no evidence and does not depend on the other facts. A goal that is an ID, an operation, `ID@REVISION` or a complete revision puts that candidate first. `match` names the agreeing words. A match by one common word can name an unrelated procedure. A goal can hold a restriction or a stop order beside another clause, for example `Do not touch the pump. Find the shim thickness`. Then only the words of the other clause count. A goal without another clause, for example `Avoid cavitation at a pump inlet`, counts completely. The search then also counts the words of a restriction that it cannot separate from the rest of the goal.
   - `applicability.state` is the state of the conditions. `applies`: the request or an answer confirms each condition, and a word of the goal agrees. `open`: a condition has no answer, and `unknown` gives its text and the question for the owner. `not_judged`: no condition is open or false, and no word agrees. `excluded`: a condition is false, and `differs` gives the evidence.
   - `missing_inputs` names each required input that the request does not give. The run asks for it. `absent` names what the procedure does not state.
   - `availability` tells that this revision is active and can run on this computer. `authority` tells that the policy and the user permit its components. `reason` names the cause. `PERMITTED` is no permission for a run: `eng_sk execute` checks the request again.

   The conditions of a procedure are `conditions`, `require_input`, `prerequisites`, `selection` and `limits`. A request value decides `NAME = VALUE`. Only an answer decides a text. When two conditions have the same text, the candidate shows the text one time: a false value stands before an open one, and an open one before a true one. When the request states a condition that the procedure does not state, `ID holds for NAME = VALUE` is open. A procedure with `"conditions": {}` is generic. A run needs the `conditions` that the candidate shows.

   Ask the owner each question in `questions`. Then send the same goal with `answers`. `condition` is the exact text of the candidate, and one answer decides each candidate with this text. `true` and `false` need `evidence`, and `"unknown"` needs `question`. The code does not prove an answer. `usable` lists the candidates that match, apply, are available and are permitted. With two or more, the owner decides. `eng_sk contract execute` gives the inputs of the exact call of the selected procedure.

   `partial` lists each step of a stored procedure whose ID, action or output name agrees with the goal, also when no complete procedure agrees. `status`, `matched` and the stored search do not count these rows. `procedure` and `step` name the step, and `problem` gives the reason why this revision cannot run, or `null`. `bound` tells that the step has its own file. `results` holds the stored results of this step for the present files, the newest first, and `results_total` gives their number. Compare `inputs` of a result with the task before you use it.

   `--limit` also applies to `partial`. One place holds one result, or one step without a result. `partial_total` gives the number of steps and results. `partial_next` gives the command with `--partial-after` for the next page, or `null`. `next` continues the candidates and starts `partial` again at its first page. If the stored results change, the launcher rejects the old cursor and gives the command to restart the search.


9. **Record the choice and repeat a search**

   ```sh
   eng_sk_procedure choose "$SEARCH" shim-thickness --reason "It gives the shim for a measured gap."
   eng_sk_procedure searches
   eng_sk_procedure find --search "$SEARCH"
   ```
   `find` stores the request and its result in the private journal of the session. `search` is its ID. `choose` records the selection of the owner for this search. It activates nothing and permits no run. `searches` gives each stored search with its selection. `alternatives` lists the other usable candidates, and `runs` lists the jobs of the selected revision since the choice. A new candidate never replaces the selection. When the selected revision no longer fits, `usable` is `false` and `problem` names the cause.

   `searches` compares each search with the present catalogue. `CHANGED` names the matched candidates that are new, gone or in another state. `eng_sk stage`, `activate` and `rollback` give the same rows in `affected_searches`. An earlier search without a match is then in the list with its new candidate. Run the command in `repeat` to store the new result. `history` keeps the earlier result and the earlier selection. When `affected_searches` has the status `UNKNOWN`, the change is stored and the read of the searches failed: run `eng_sk_procedure searches`.

   For an active local method with `definition.prerequisites` or `definition.selection`, include the ID of the chosen search in `procedure_search` on the request to `prepare` or `execute`. For example, the synthetic shim fixture in [the protocol tests](../tests/test_discipline_isolation.py) uses `eng_sk_procedure find -` with the goal `shim-sizing`, the joint type, the gap and inspection evidence. After the owner chooses the method, the request has this form.

   ```json
   {"request_id":"shim-1","procedure_search":"0123456789abcdef","conditions":{"joint":"flange"},"input":{"gap":{"value":4,"unit":"mm"}}}
   ```

   Use the actual search ID. The fixture returns `2 mm` only with matching conditions, input, active revision and positive evidence for the prerequisite. A changed input needs a new search and choice. An unknown observation holds the dependent calculation. A declared limit alone does not impose a protocol on direct execution. Name mandatory checks in the prerequisites or selection conditions. The launcher checks what the caller supplies. It cannot certify an inspection or the elapsed physical test period.

   Recovery after a refusal:

   - `open condition`: answer the condition and send the goal again. The answers give a new search ID.
   - `false condition`: use another candidate, or stage a revision for this condition.
   - `inactive`: review and activate the revision. `host changed` or `invalid definition`: stage the procedure again.
   - `required skill is disabled` or `local operation disallowed by policy`: the owner of the setting decides.
   - `the catalogue changed`: run the command in the message.
   - `unknown search`: use the session that made the search.

   `uv run --offline --no-sync python -B benchmarks/method_selection.py` in the source checkout shows these cases with invented procedures.


10. **Run a procedure in steps**

   Give each step of `definition.steps` its own Python file. The launcher then runs each step alone, stores its result and uses the result again.
   ```json
   {"operation":"plate-load","role":"mechanical-engineer","entry":"net.py","dependencies":["area.py"],"term":"plate load",
    "source":"Invented note 6","owner":"author","conditions":{"object":"plate 1"},"checks":["net"],
    "cases":[{"input":{"width":{"value":100,"unit":"mm"},"thickness":{"value":10,"unit":"mm"},"stress":{"value":200,"unit":"MPa"}},
              "expected":{"net":200000}}],
    "definition":{
      "goal":"Give the permitted load of a plate",
      "inputs":[{"name":"width","type":"number","unit":"mm"},{"name":"thickness","type":"number","unit":"mm"},
                {"name":"stress","type":"number","unit":"MPa"}],
      "outputs":[{"name":"net","type":"number"}],
      "steps":[
        {"id":"area","action":"Compute the section area.","entry":"area.py","inputs":["width","thickness"],
         "outputs":[{"name":"area","type":"number"}]},
        {"id":"net","action":"Multiply the area by the stress.","entry":"net.py","inputs":["stress"],"needs":["area"],
         "outputs":[{"name":"net","type":"number"}]}]}}
   ```
   ```python
   # net.py
   import json, sys
   given = json.load(open(sys.argv[1]))
   print(json.dumps({"net": given["steps"]["area"]["area"] * given["stress"]["value"]}))
   ```
   Each step has `entry`, or no step has it. `entry` names the entry of the contract or a Python file of `dependencies`. The last step has the entry of the contract, and its result is the result of the procedure. `inputs` names the inputs in `definition.inputs` that the step reads. `needs` names earlier steps, and the file finds their results in `steps`. `outputs` has the form of `definition.outputs`, and the launcher checks the result of the step with it. For each input in `definition.inputs`, at least one step must list that input or its parent object. `stage` refuses an input that no step lists. The steps run in the order of the list. `timeout_s`, `message_limit` and `output_limit` apply to each step.

   A step reads its declared inputs, the results in `needs`, its own file and each dependency that is no entry of another step. The file does not receive another input. A direct read of it, for example `given["width"]`, and an import of the file of another step fail in this step. A read with a default value, for example `given.get("width", 1)`, does not fail and gives the default. The launcher cannot see this read: list each input that the file reads. Put shared code in a dependency without a step. A step with `entry` states that equal inputs give an equal result. Leave `entry` out for a calculation that reads the time or a random value.

   A request value that `definition.inputs` does not state gives `BLOCKED`, and `gap` names the value. The launcher itself reads each field of `require_input` and the fields `facts`, `input_versions`, `purpose`, `scope`, `object`, `input_revision`, `function`, `occurrence` and `interface`. A request can hold them, and a step does not receive them until `definition.inputs` states them.

   `eng_sk execute`, `eng_sk resume` and `eng_sk status` give `steps` with one row for each step. `state` is one of these values:

   - `verified`: this request ran the step, and the result fits `outputs`. After `eng_sk resume`, a step that an earlier run of the same request finished keeps this state. It did not run again.
   - `reused`: the launcher took the stored result of another request. `request_id` names the request that ran the step.
   - `failed`: the step gave no valid result.
   - `not_started`: the step did not run.

   The launcher uses a stored result when the files, the declared inputs in their declared units, `outputs`, the results in `needs`, the host and the project are equal. The earlier request must belong to the same user and session. A rollback of its revision or a verdict that rejects the result prevents reuse. The launcher checks the policy and the permission of the present request first, and again before each further step. A correction of one file keeps the results of the steps that do not read the changed part. Two stored results of one step with equal inputs and different values stop the reuse. `recheck` in a request runs each step again.

   If the operator turns off the harness, disables a required component or changes the active revision during a run, the launcher stops before the next step. The request ends as `QUARANTINED`, and `gap` names the cause. The launcher keeps the results for inspection and withholds the final output. Restore permission and submit a new request ID.

   For a quarantined run, `verified` means that the step produced a result that met its output checks. The launcher records each successful intermediate permission check in `step_authorizations` under the step ID. The new request can reuse a step only if that record matches the run and result, the prerequisite checks still hold and the new request permits reuse. Older quarantined runs lack these records. The launcher repeats any step that lacks proof and checks independent steps separately. Cancelling the old request preserves these rules.

   For example, a procedure calculates area, gross load and net load. If the operator disables a required skill during the gross load calculation, the launcher stops before net load. After the operator restores permission, a new request with the same inputs can reuse the checked area. It calculates both loads. Run `eng_sk_procedure inspect REQUEST_ID` on the new pending request to see which steps qualify.

   When an active goal blocks the request, the launcher reports `INTERRUPTED`. Run `eng_sk resume REQUEST_ID` after the goal permits it. After a failed journal write (`quarantine_cause` is `journal_write`) the steps stay usable.

   `eng_sk_procedure inspect REQUEST_ID` gives the same rows. For a request that did not run, `state` is `reusable` or `to_run`. A step that is `to_run` names in `differs` what differs from the newest stored run of the operation: `input.PATH`, `needs.STEP` for a step that also runs, or `procedure` for a changed file or output. An empty `differs` has the reason `no stored result`. When the launcher refuses the request now, for example for a disabled skill, `state` is `withheld`, `reason` names the cause and the row holds no result. The command runs nothing.

   After a failure, `failed_step` names the step in `id` and its state in `condition`. `evidence` holds the values that the step read, the request and digest of each result that it used, and the complete message. `completed` and `not_started` list the other steps. `cause` gives the recovery:

   - `refused`: the file ended with an error, or the sandbox denied one of its effects. `denied` beside `failed_step` then names the resource, the rule and the action. Correct the inputs that `recovery` names, or stage and activate a correction of the file. Send a new request ID. The new request reuses the completed steps that stay equal.
   - `output`: the result is no JSON object or does not fit `outputs`. `rejected_output` holds it. Correct the file, stage and activate it, and send a new request ID.
   - `not_run`: a time limit, a signal or the sandbox ended the step. Run `eng_sk resume REQUEST_ID`. The completed steps do not run again.

   `eng_sk cancel REQUEST_ID` ends the running step and starts no further step. After a process that ended, `eng_sk recover REQUEST_ID` and `eng_sk resume REQUEST_ID` continue after the last stored step.

   `uv run --offline --no-sync python -B benchmarks/partial_reuse.py` in the source checkout shows these cases with invented procedures.

## End a part of a work plan

`scripts/part_end.py` ends one part of a work plan in a source checkout. It runs eight steps in a fixed order and stops at the first absent proof. The [capability](../contracts/capabilities.json) `part-end` registers it, so `eng_sk_procedure find "end a part"` returns it.

    uv run python -B scripts/part_end.py run SPEC --out DIR
    uv run python -B scripts/part_end.py status --out DIR

`SPEC` is a JSON file. A command is a list of texts. It starts in a clean copy of the commit without the databases `kb/**/*.sqlite3`, and it can hold `{copy}` (the clean copy) and `{root}` (the repository):

```json
{"part": "part 1", "commit": "HEAD", "checkpoint": "HEAD~1", "paths": ["program.py"],
 "heldout": {"command": ["python3", "-B", "/private/cases.py", "{copy}"], "files": {"/private/cases.py": "SHA-256"}},
 "suite": {"command": ["python3", "-B", "scripts/run_tests.py"]},
 "repeat": [{"name": "modules that need the checkout", "command": ["python3", "-B", "{root}/scripts/run_tests.py", "{root}/{failed}"]}],
 "tag": {"name": "part-1", "subject": "Result for the user", "text": "Requirement IDs and limits."},
 "log": {"store": "_local/project-log", "project": "project-A", "cases": ["case-1"]},
 "plan": {"file": "_local/PLAN.md", "old": "- part 1: running", "new": "- part 1: done"}}
```

| Step | Proof | Stops when |
|---|---|---|
| `copy` | The commit ID, the count of files and the digest of the archive | The commit gives no file |
| `digests` | The Git ID of each file of `paths` | The working tree differs from the commit |
| `held-out` | The exit code, the output and the digests of the frozen files before and after | A frozen file is absent or changed, or the command fails |
| `suite` | The exit code, the output, the count of tests and `not_passed`: the modules that did not pass | The command fails and its report names no such module, or no test ran, or each test was skipped |
| `repeat` | The same for each group, and a pass of each module of `not_passed`. An empty list needs `repeat_reason` | One group fails, or no group shows a pass of a module of `not_passed` |
| `tag` | The public-safe annotated tag on the commit, without a personal name. Keep the checkpoint reference and proof digest in the private step receipt. | The tag exists on another commit or with another text |
| `log` | The reference of the entry with the state `fixed` for each case | The log holds no earlier entry of a case in the project, or the program cannot read or write the log |
| `plan` | The file and the line | The line `old` does not occur exactly one time |

A test that needs a database or Git does not pass in the clean copy. `scripts/run_tests.py` then ends with the exit code 1 and names each module on a line `NOT PASSED: MODULE`. The step `suite` accepts this report, and `repeat` must show a pass of each module, also through `scripts/run_tests.py`. The program accepts the exit code 1 of no other test runner. A word of a `repeat` command with `{failed}` stands one time for each of these modules. `{root}/{failed}` runs them in the repository, which holds the databases. A group with `{failed}` does not run when each module passed.

The program reads the names of `cases` before the first step. A case without an entry of the project gives the exit code 2, and no step runs. An empty list `cases` appends nothing.

Each step writes `DIR/steps/NAME.json`. After a correction, the same command keeps the valid proofs and continues at the first absent one. Another commit or another specification starts at the first step. Exit code 0: each step has its proof. Exit code 1: stopped, with `stopped_at` and `reason`. Exit code 2: wrong specification. The program pushes nothing and copies no database.

## Use an owner-published resource as method evidence

The procedure reader can offer a reviewed protocol or checklist from an owner-approved catalogue for the exact question, supplied conditions and base catalogue revision. The reader reopens the exact indexed candidate and the sealed resource in that catalogue. It keeps the resource’s original scope, cited premise, reviewed conditions and exclusions, and stored protocol or checklist steps. Request conditions establish whether the method applies. If a necessary fact is absent or differs, or an exclusion applies, that method cannot supply evidence for the current question. Other permitted procedures and direct reads remain available. [Method publication procedure](memory-and-knowledge.md#publish-and-reselect-a-reviewed-method)

A selected resource method provides evidence for the original question. Use the existing owner decision or procedure activation path for a separate decision or executable revision. A read-only verification search can report a private index result without selecting a method from the catalogue.
