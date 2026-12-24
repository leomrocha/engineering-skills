# Reuse and compile engineering procedures

[Engineering Skills](../README.md) › [Tasks, roles and reports](../DOCUMENTATION.md#tasks-roles-and-reports)

The [operator launcher](harness.md) looks up a project operation when a request arrives. The procedure command reads the same project and session. It compares input types, units, frames and conditions, lists matching requests and searches local Python filenames, functions and dictionary keys without importing the project. Its candidates require review. The command uses no language model or network service.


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
   `name` is a dot path in the input or in the result. `type` is `number`, `text`, `boolean`, `object` or `list`. Only a number has a `unit`. An input is required when `required` is absent, and `show` gives the input as the owner stated it. A text stays on one line, in any script, and holds no control character. `supports` lists the interface revisions that a caller can use, with the own revision.

   `stage` refuses an invalid definition, names the field and stores nothing. The reply lists each field that nothing states in `absent`. `stage` also runs each counterexample. Without `expected`, the procedure must refuse the input: the type check stops it, or the entry ends with an exit code other than 0. An entry that ends with exit code 0 and prints no valid result stops the stage. A unit that `kb/units.py` does not hold, for example `kn` for `kN`, also stops the stage when the table holds the declared unit. With `expected`, the result must hold these values. `counterexamples` in the reply gives the outcome and the message of each refusal. Read the message: an error with another cause also counts as a refusal. `effects`, `prerequisites`, `selection`, `method` and `steps` are statements of the owner. The code does not prove them.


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
   `catalogue` lists each stored revision, also an inactive or quarantined one, and each registered capability. Without `--limit` the reply holds every row. With more rows than the limit, `status` is `PARTIAL`, `total` gives the number of rows and `next` gives the command for the next page. A changed catalogue refuses an old cursor. Start again with the command in the message.

   `show` gives one record. Without `--revision` it gives the active revision or the only stored one. An ID that names a procedure and a capability needs `--kind`. `absent` lists the paths that nothing states, and `stated_in` names the origin of each stated field. `availability` keeps four facts apart: `stored`, `active`, `executable` and `applicable`. `executable` is `false` for a changed manifest, a quarantined revision, another host, an invalid definition, the harness off or a missing component, and `reason` names the cause. `applicable` is `not assessed`, because the catalogue has no request. `eng_sk_procedure inspect REQUEST_ID` assesses a request. A row in the catalogue gives no permission to run a procedure.


7. **Replace a procedure without an unseen interface change**

   When one of the two revisions states an interface, the receipt of `eng_sk activate` and `eng_sk rollback` holds `interface` with `previous`, `current`, `supports` and `dropped`. `dropped` lists the interface revisions that the earlier procedure supported and the new one does not. An unknown value is `null`.

   `activate` compares each interface revision that the new revision states in `revision` or `supports`. The other side is the last definition of this interface revision that was active, also when a revision without an interface came between. A revision that a rollback removed does not count. `activate` refuses the new revision when it breaks the interface: an output is missing or has another type or unit, an input has another type or a unit without conversion, or an input is new and required. The message names the field and the interface revision, and the active revision stays. Restore the field, or state another interface revision and leave the broken one out of `supports`.

   When no definition of the interface revision itself was active, `activate` uses the last active definition that supports it. A missing output is then no refusal, because it can belong to a later interface revision: compare the outputs in the review. When no active definition stated or supported the interface revision, there is no comparison. A rollback stays possible.

   `uv run --offline --no-sync python -B benchmarks/procedure_catalogue.py` in the source checkout shows these cases with invented procedures.
