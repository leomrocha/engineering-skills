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
