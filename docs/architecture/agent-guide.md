# Engineering Skills agent guide

[Engineering Skills](../../README.md) › [Architecture and implementation](../../DOCUMENTATION.md#architecture-and-implementation)

Use this map to find the authoritative procedure in the source checkout. In a consuming project resolve components through its current binding. Follow its permissions and the scope of the user's request. [User guide and system context](overview.md).

## Verify each engineering decision

Use the [review reader](../../harness/engineering_review.py) through [the reporting command](../reporting.md). Establish the requirement inventory before evaluating the evidence. Give each discipline its own decision ID. Follow [software caller verification](../software-checks.md) for executable behavior and [physical limits](../discipline-checks.md) for the numerical comparisons. Keep the scope of each separate even when one program supplies the values. A report can diagnose missing inputs through the knowledge service. Only a separate authorized operation can retrieve or integrate them.

## Diagnose missing evidence

Use [the acquisition service](../../harness/acquisition.py) for every discipline. Pass actual recovery results and checks. Keep configuration faults with their owner. Accept only current project grants. Read [the command and policy reference](../memory-and-knowledge.md) before dispatch. The DreamOn proposal stage can investigate or stage evidence. Integration requires separate authority.

## Trace recall and collection

Read [session memory evidence](../memory-and-knowledge.md) through `eng_sk /eng_sk_memory report`. Count a collector launch separately from a completion receipt. Check scope, revision and the first missing link before changing selection. Keep the primary operation available if optional capture fails. [The reader](../../harness/memory_report.py) accepts an independent task inventory. Match the task ID, journal revision and source commit. Verify results at the caller.

## Controlled DreamOn rounds

For an explicit development milestone, use the [runner](../../harness/dreamon_run.py) with the parsed arguments of `/eng_sk_dreamon run`, `manual=True` and a [Milestone](../../harness/dreamon_milestone.py) carrying the stable sequence, wave and verified Git revision. First check the project root, both automation policies and the pending work. Set the private project field `dreamon_stages.automatic_full` to `false` under the project state transaction for manual-only cycles. The background collector can consolidate and analyse fresh input within its limits. A legacy area switch grants no full-cycle authority.

The [usage reader](../../harness/workflow_usage.py) joins the incident log and journal through [goal accounting](../../harness/dreamon_usage.py). Both the command and [DreamOn reports](../../kb/dreamon_report.py) use the same outcome and price calculations. An active conflict or missing check prevents an aggregate success claim. Use [the comparison procedure](../../kb/IMPROVEMENT-LOOP.md) on matched observations only. Keep the owner’s expected conditions, evidence and decision thresholds with the measurements.

The runner holds the project lock and records the start before reading work. A fresh milestone skips historical runner selection. Recovery selects its own runner by ID. Automatic collection reads only the newest receipt when a minimum interval applies. Ordinary manual commands search newest first for a matching interruption. Cumulative rendering still reads the complete ledger. For a confirmed interruption, inspect the original receipt and pass `resume=True` on that same milestone. A change to the input revision requires reconciliation. An idle result consumes the round. After delivery verify the Markdown handoff and the exact JSON receipt, then call `complete` with both paths. A failed delivery needs only report recovery. Never supply a replacement sequence to retry a milestone.

The Wave 11 closure uses the ordinary terminal command `eng_sk --session RECEIVER /eng_sk_dreamon run --wave-11 PHASE`. The owner-private authorization binds the project, actor, receiver, reviewed Git revision and loaded runtime. Use `reserve`, then one `dispatch`. The project selector refuses another reservation for the same project and wave. Recovery reopens the same saved outcome and delivery ID. The owner-private receiver reads the exact dispatched bytes before it supplies `acknowledge --delivery ID --sha256 DIGEST`. Complete the closure with the separate `complete --report PATH --evidence PATH` check. A saved report without a matching receiver stays incomplete. Recheck both automatic-run settings before switching runtime or handling queued work. The closure operates under the project's review-only settings.

```mermaid
stateDiagram-v2
    [*] --> Reserved
    Reserved --> Running: authorized dispatch
    Running --> AwaitingHelper: persist assignment and release lock
    AwaitingHelper --> AwaitingHelper: reconnect by assignment ID
    AwaitingHelper --> Running: recover same reservation after scoped return
    Running --> Saved: one recorded outcome
    Saved --> Dispatched: owner-private receiver inbox
    Dispatched --> Acknowledged: confirm exact received bytes
    Acknowledged --> Complete: verify report and receipt
```

For a [manual helper handoff](../dreamon-effects.md), pass only the trusted client adapter. Check the original assignment, worker evidence and revision on return. A lost response requires lookup before another launch. Keep automatic rounds off.

Match each journal observation to the authorized target. Only [the effect handler](../../harness/dreamon_effect.py) may apply or recover a DreamOn correction. Obtain the exact grant after the checkpoint. Check the original failure, unaffected behavior, counterexample and real caller. A missing grant leaves the proposal available for review.

## Component map

The [transport adapter](../../harness/boundary.py) reads the project capture setting. Compare the [request and response measurements](../wave-events.md) with the actual wire records. Count an observation once per scope. Use [failure observations](../failure-observation.md) for a separate list of incidents. A transport receipt records delivery at the producing endpoint. The receiver reports its own use.

```mermaid
flowchart LR
    A[CLI and MCP replies] --> B[Transport measurements]
    B --> C[Private event receipts]
    C --> D[SQLite statistics rebuild]
    A --> E[Failure observer]
    F[Hook and activity outcomes] --> E
    E --> G[Append-only evidence]
    G --> H[Failure list]
```

![Engineering Skills components from client hooks and scripts to the runtime, project memory, knowledge collections and reports.](component-map.svg)

The router selects procedures. Command scripts enter the runtime through the project launcher. Task recall finds earlier work in private project records. The knowledge reader finds the source behind a rule.

Follow a command from the [launcher script](../../scripts/eng_sk.py) through [runtime policy](../../harness/policy.py) to the [operation worker](../../harness/worker.py). Inspect [session startup](../../harness/session_start.py) for hook handling and recorded work at startup. Inspect the [knowledge reader](../../kb/resource_mcp.py) for source access.

## Runtime connections

```mermaid
C4Container
    title Engineering Skills project runtime
    Person(owner, "Owner", "Defines the goal and authority")
    System_Ext(host, "Client", "Runs selected skills and trusted hooks")
    Container_Boundary(local, "Project environment") {
        Container(launcher, "Project launcher", "Python", "Resolves request context and authority, checks calculation inputs and evidence across decisions, and evaluates typed goal checks")
        Container(return_builder, "Worker return builder", "Python", "Constructs a six-field draft and separate diagnostics from the issued assignment and worker observations")
        Container(delegate, "Coordinator return checker", "Python", "Matches exact output targets, file pins and receipt fields and reports gaps")
        Container(memory, "Associative Memory and Retrieval Module", "Scoped record lookup", "Returns candidates from five memory roles: working, episodic, semantic, procedural and decision, and the context of the request")
        Container(kb, "Knowledge reader", "MCP", "Reads permitted source records with revision and locator provenance")
        Container(models, "Local models", "Local process", "Classifies requests by default and encodes search text when the owner enables vector search")
        ContainerDb(vectors, "Vector index", "Local cache", "Stores vectors separately from the source database")
        ContainerDb(libraries, "Subject libraries", "Manifests and files", "State members, digests, rights and sources of one subject")
        ContainerDb(state, "Private task state", "Local records", "Holds request, decision, evidence, result and dependency references")
        ContainerDb(prompt_scope, "Prompt interpretation continuation", "Owner-private volatile file", "Stores the original user text, part spans, pre-ranking keyword matches, classifier coverage and response requirements under project, actor and session scope")
        ContainerDb(capture, "Optional incident log", "Owner-private Markdown", "Stores selected workflow events under _local")
        ContainerDb(projectlog, "Optional project log", "Owner-private JSON Lines segments", "Stores entries, segment adoption intents, verified compacted ranges and one contiguous pointer for each reader")
        ContainerDb(needs, "Knowledge requests", "Private SQLite", "Stores diagnoses, search receipts, reviewed passages and indexes")
        ContainerDb(rounds, "DreamOn progress", "Private SQLite", "Stores reader positions, ranked findings, task IDs, cause-group membership receipts, drafts, operation assessments, run receipts, batch attempts, helper decisions, run ownership and reservations")
        Container(worker, "Operation worker", "Local process", "Runs eligible registered operations")
        Container(decisions, "Decision checks", "Discipline procedures", "Reconciles each item against requirements and method evidence")
        Container(report, "Report renderer", "Typed records", "Groups findings, selects visible fields and checks execution-status task tables against an independent inventory")
        ContainerDb(findings, "Saved findings", "Private JSON", "Records one investigation revision for comparison")
    }
    System_Ext(service, "Optional model service", "Requires permission and configuration")
    Rel(owner, host, "Requests work")
    Rel(host, launcher, "Requests a prompt route with optional task and plan references, invokes project commands or calls the tools of the action service")
    Rel(host, launcher, "Supplies the chat assignment receipt and exact answer bytes for scoped passage checks")
    Rel(host, return_builder, "Worker sends its issued assignment and observed digests and receives a draft result and diagnostics")
    Rel(return_builder, state, "Checks current owner issuance for modern and recorded handoffs before automatic file readback")
    Rel(host, delegate, "Coordinator sends the six-field return and its separate receipt")
    Rel(delegate, launcher, "Reads current project binding and policy through the terminal caller")
    Rel(delegate, state, "Reads instruction and output pins; keeps owner authority separate")
    Rel(launcher, models, "Requests batched classification after deterministic stop checks and before word suggestions")
    Rel(launcher, prompt_scope, "Retains private matches for routed and unmatched requests and offers scoped access")
    Rel(launcher, host, "Returns ordered writer instructions and any status duty and period. Preserves eligible advice if private delivery fails")
    Rel(host, prompt_scope, "Requests scoped continuation through the launcher before a dependent effect")
    Rel(kb, models, "Encodes the query with each selected model")
    Rel(kb, vectors, "Reads vectors for each selected collection and model")
    Rel(host, kb, "Queries configured collections")
    Rel(host, memory, "Session hooks recover scoped work under project permissions")
    Rel(launcher, memory, "Requests scoped candidates and evidence links")
    Rel(memory, report, "Joins recall opportunities with delivery, decisions and verified reuse")
    Rel(memory, state, "Reads five task-scoped memory roles")
    Rel(launcher, state, "Reads advice for side questions and revises only the matching plan for explicit plan changes")
    Rel(launcher, state, "Reads current authority and calculation receipts, records step permission checks and task results with their pins")
    Rel(launcher, libraries, "Lists, checks, resolves, packs and imports a library, and stages a procedure on request of the owner")
    Rel(launcher, kb, "Requests source evidence")
    Rel(kb, launcher, "Returns source revisions and locators and identifies subsets in the inventory")
    Rel(host, launcher, "Submits eligible host events and available final replies for capture")
    Rel(launcher, capture, "Passes direct Stop replies through a private pipe and checks the current transcript for matching evidence")
    Rel(launcher, rounds, "Records finding identities and group membership during consolidation, stores drafts and assessments, and pins active attempts before effects")
    Rel(launcher, rounds, "Reads one snapshot for the private group and task lists without starting a run")
    Rel(rounds, host, "Returns unresolved questions through private review under current permissions")
    Rel(launcher, rounds, "Saves exact repair scope before scheduling and restores the original revision pins for a selected pass")
    Rel(launcher, rounds, "Compares first-cause claims for the exact patch or earlier commit and stores evidence gaps and conflicts for dependent operations")
    Rel(host, state, "Records scoped advisory evidence separately from independent checks")
    Rel(launcher, capture, "Records detector receipts and grouped findings with each span when owner capture is enabled")
    Rel(launcher, needs, "Checks local coverage and applies current permissions for each effect")
    Rel(needs, kb, "Publishes an owner-reviewed method with a receipt in the same resource transaction")
    Rel(launcher, kb, "Checks the exact published method in the original procedure search")
    Rel(needs, rounds, "Supplies scoped investigation requests without authorizing integration")
    Rel(launcher, rounds, "Matches journal owner, event, revision and observation index before scoped import")
    Rel(rounds, report, "Supplies stored outcomes without dispatch")
    Rel(state, report, "Joins goal revisions, verified check digests, shared attempts and settled charges")
    Rel(capture, report, "Supplies timing and retry evidence with coverage gaps")
    Rel(launcher, worker, "Checks authority, selected protocol evidence and inputs before each local operation")
    Rel(launcher, report, "Supplies typed evidence for read-only rendering")
    Rel(host, report, "Supplies the status period, independent task inventory and execution records for standalone or embedded status tables")
    Rel(host, findings, "Saves structured findings for comparison")
    Rel(decisions, needs, "Diagnoses missing evidence without a search or write")
    Rel(decisions, report, "Checks each inventory item against its own discipline method and records omissions")
    Rel(findings, report, "Supplies the same engineering revision")
    Rel(host, owner, "Delivers the ordinary report independently")
    Rel(report, owner, "Returns the comparison document through the caller")
    Rel(launcher, rounds, "Records per-observation questions and pins active attempts before effects")
    Rel(rounds, host, "Returns unresolved questions through private review under current permissions")
    Rel(host, state, "Records scoped advisory evidence separately from independent checks")
    Rel(launcher, capture, "Matches reported revision digests and compares journal evidence with declared duties")
    Rel(launcher, projectlog, "Records events and compacts the log. Recovers pending segment adoption before taking the compaction read view")
    Rel(launcher, service, "Dispatches only on a permitted route")
```

**Figure 1.** The DreamOn listing reads one private SQLite snapshot without starting a run. The terminal delegation checker compares whole path components with natural-language exclusions, and literal paths with the named targets. A global new-file denial still covers every new file. The terminal `delegate --check` accepts only its advertised return fields. The coordinator [names exact installer outputs](../harness.md#name-installer-outputs-before-applying-a-preview) from the reviewed preview before apply. The Pi attachment and the terminal binding have separate trust checks. The current agent can answer a scoped question. The launcher checks the reply against owner settings and the input revision. It keeps agent advice separate from independent evidence and write authority. DreamOn checks private effect receipts first, links ordinary goal checks through [follow-up](../../kb/ordinary_review.py) to scoped findings and saves outcomes before report delivery. The [request classifier](../request-classification.md) examines the full user text after deterministic stop checks and before word suggestions; its scores grant no authority. The launcher keeps the complete versioned interpretation in owner-private volatile storage and gives the host a bounded access reference. The launcher checks permission before each [procedure step](../procedure.md). The launcher records permission checks with intermediate results. If authority changes, it stops dispatch. A new authorized request can reuse earlier steps with matching checks and dependencies. [Vector search](../kb-vector-search.md) reads local indexes. By default each collection uses one model. A caller can request additional models with `vector_models`. The reader combines their rankings and reports missing models alongside available results. Classification defaults on; vector search defaults off. The client can retrieve source evidence without starting an operation. The native Claude hook appends [recorded work](../harness.md#recover-the-work-of-an-earlier-session) after the router at session start. Other clients can use `eng_sk recall`. Neither path resumes tasks. The launcher composes request context from explicit conditions and applicable provenance-linked evidence, checks authority, reuses a calculation across decisions only when the procedure can omit the purpose and the inputs and required evidence still match, and evaluates typed goal checks. Associative Memory and Retrieval Module returns scoped references; references grant no authority. During comparison the caller saves the findings and runs the renderer alongside ordinary writing. Each path can finish independently. The renderer selects fields before the optional drafting step. The optional incident log records selected events when the owner enables capture; workflow review compares declared duties with current-session evidence even if the capture has no matching event. Inspect each entry of `goal_routes` and `unrouted_goals` separately. Preserve common constraints and retain the evidence for each decision.

The [worker return builder](../harness.md#delegate-a-part-of-a-request-and-check-the-return) takes the issued assignment and worker observations. The builder checks current owner issuance for modern handoffs and handoffs with an issue record. A trusted in-process host can pin an ordinary request or a legacy transport handoff without an issue record. A withdrawal or supersession of a recorded issue blocks automatic readback even with a host pin. Without readback authority, the builder preserves permitted digests and exact chat spans and reports unavailable readback for affected files. The coordinator passes the six-field draft result and its separate receipt to the checker.

For standalone or embedded status, the [execution-status renderer](../reporting.md#report-execution-status) compares execution records with the verified inventory for the requested period. The current session supplies the default period. The renderer identifies unknown work state and inventory coverage. Restore the affected source and rerun the check. Preserve supported rows and independent explanations.

For routed and unmatched requests, the hook records [keyword matches before discipline ranking](../request-classification.md#retain-discipline-keyword-matches) in the private interpretation. The hook can offer an owner-scoped expansion without a visible suggestion. If private delivery fails, the hook reports unavailable access and preserves eligible advice.

DreamOn [compares first-cause claims](../dreamon-effects.md#compare-first-cause-claims) for the exact patch or earlier commit and its parent. Incompatible evidence prevents the effect. Missing comparison evidence alone defers the dependent operation. DreamOn continues independent findings and can reopen the same saved operation when current evidence matches its scope. The guarded effect handler checks the exact grant, evidence and replay before a write.

## Trace a task

| Entry | Inputs and operation | Evidence and recovery |
|---|---|---|
| [Router](../../skills/engineering-router/SKILL.md) and [package contract](../../contracts/package.md) | Identify the active project, request, applicable policy, skill IDs, role and binding. Use a valid session route or the permitted fallback. | Keep route and section revisions. A missing hook does not prove a missing runtime. A permission denial affects that operation. |
| [Knowledge Search](../../skills/knowledge-search/SKILL.md) | Call `list_kbs`, choose an available alias, expand the relevant references and inspect the original provision. If the inventory shows `subset`, limit any claim about coverage to [that subset](../../kb/RESOURCES.md#query-several-knowledge-bases-through-one-mcp-server). For an encoded procedure follow its selection and evaluation rules. | Keep source revision, edition, locator, conditions and coverage. Distinguish an unavailable reader, an unfinished search and a complete lookup with no match. After a search without a match, read `causes`, `records` and `earlier_work` of `recovery`. State nothing on the content of a publication from an empty search. |
| [Task operations](../../harness/operations.py), [planning](../../harness/planning.py) and the [search of documents and functions](../../harness/passages.py) | Use scoped recall, current inputs and the authority for the exact operation. Before you write a helper, run `eng_sk recall "WHAT THE FUNCTION DOES" --source helpers`: it gives the file and the line of each function with these words. Then run `eng_sk_procedure find GOAL` and read a candidate with `eng_sk_procedure show ID`. Ask the owner each question in `questions` and send the answers. After a changed input, read `impact`, `unaffected` and `impact_coverage` of `eng_sk status REQUEST_ID --detail task`. Run the stages of `rerun`, keep the results of `retained`, and name each item of `missing`. Read `partial` for stored steps and their results. Follow `partial_next` for further results and `next` separately for procedure candidates. `partial` of `eng_sk plan` names the usable stages of an incomplete route. Record the choice of the owner with `eng_sk_procedure choose`. After a change of the catalogue, repeat each search in `affected_searches`. `absent` names each field that the procedure does not state: ask its owner and do not fill the field. After work outside the launcher, record it with [`eng_sk record`](../harness.md#record-work-outside-the-launcher): the record is `REPORTED` and gives no authority. Without a request ID, run `eng_sk recall TEXT` with the request and follow `next`. In a new or compacted session without a request, run `eng_sk recall`. Read `context.unfinished`, `context.failures.groups` and `context.counterexamples` for open tasks, distinct causes and counterexamples. These records grant no permission to resume work. When a knowledge search returns `recovery.rest`, use its `command` for the full list or its `tool` and `arguments` for the next page. Read `context`: follow each obligation of `work`, keep the goal, apply each exclusion and instruction, read the reasons and the conditions in `decisions`, use the cause of a failure, check the scope of `earlier_work`, and check each item of `changed_sources` again. Ask for each value in `gaps` that the work needs. Apply the rules and read the conflicts in `required`. Read `sources`: it names each source without a search and each unread part. Use `--source all` before you state that the project holds nothing on the object. Prepare delegated work with `eng_sk delegate`. Check each item against exclusions and stop orders. Name the smallest output folder, keep the receipt, resolve any `CONFLICT` before dispatch and run `eng_sk delegate --check` on return. When a hook reply holds `recall_next`, run that command before you state that no other earlier work exists. Before every run, resume, recheck and publication, validate the exact request against all active goals that reference it. Apply each goal's own `ask`, `draft` or `through_stage` limit. Check protected artifact digests across other active goals. Reuse an eligible result. Before a calculation for another decision, send the request with its own `purpose`. Read `reused_from` for the source of the result or `not_reused` for the part that differs. Explain competing receipts and the policy or decision that applies. Evaluate shared receipts against each goal's own completion checks. | `status REQUEST_ID --detail task` reads state. `status ID --detail decisions` follows each decision to its sources. A blocked request keeps its original ID and names the blocking goal or artifact. After a lost response, read `open_effects`, read the target, and send the reading with `eng_sk stage-result`. Never send the effect under a new request ID before the reading. After a stopped output, read `output_reading` before `eng_sk resume`. After a failed procedure, read `failed_step` for the step, its condition, its evidence and its recovery. Follow the [procedure recovery instructions](../procedure.md). After a change of authority quarantines a run, wait for permission before submitting a new request ID. Check that request with `eng_sk_procedure inspect REQUEST_ID`. A `verified` row in the earlier run alone gives no permission to reuse its result. Invalidate dependent stages only. Continue independent requests whose exact references and outputs remain eligible. |
| [Launcher](../../scripts/eng_sk.py), [policy](../../harness/policy.py) and [dispatch](../../harness/dispatch.py) | Run `eng_sk contract NAME` to read the inputs, the refusals and the needed authorization of an operation, and the interfaces that offer it. The [operation interface](../../harness/interface.py) gives the terminal, the action service and a Python program the same call. Before effects check project and session controls, required evidence and destination. Treat external research, provider use and file writes as separate permissions. | Record the actual operation and effect. Preserve the affected request ID after a failure. Continue eligible independent work. |
| [Pi extension](../../installers/multiclient/adapter/pi/engineering-skills.ts) and [session view](../../installers/multiclient/adapter/pi_view.py) | The extension is a host adapter: it takes its tools from the action service and its context from the prompt hook, and it holds no second definition. Search with `eng_sk_recall` or `eng_sk_procedure_find`, then run a request that the operator prepared. A runtime of the project needs the approval of the user for each run, and a changed runtime needs a new one. | Read the four [states of a run](../harness.md#run-a-task-through-pi) with the view. After an interrupted call, read the request before another call. |
| [Subject libraries](../libraries.md), [reader](../../harness/library.py) and [package commands](../../scripts/package.py) | Run `scripts/package.py library catalogue --subject TEXT`, then `library check LIBRARY` and `library resolve LIBRARY`: it gives the required libraries with their paths, the gaps and the conflicts. Give an open choice in `choices` to the owner and repeat the command with `--use DIGEST`. The package, a project and an archive use one manifest form. On request of the owner: `library build LIBRARY ARCHIVE --member ID` packs the members that the owner selects, `library import ARCHIVE` writes an inactive candidate, and `library stage LIBRARY MEMBER` tests its procedure. | A changed or absent file names its member, and the other members stay usable. An absent or unfitting required library stands in `problems`, and the other libraries stay in the reply. A library gives no permission: a procedure runs after a stage and `eng_sk activate`. An import changes no file outside `engineering-libraries/imported/` and no active revision. `left_out` names each file that did not enter, and a repeated import with an intact archive completes the folder. `library build` stops at a private text. Pass `--accept CODE` only for a code that the owner of the library gives. |
| [Work state on a server](../workspace.md), [interface](../../harness/state.py), [server form](../../harness/workspace.py) and [tables](../../harness/workspace.sql) | Read and change the work state through `Store` only: `read_state`, `snapshot`, `transaction`, `hold_claims`, `history` and `mark`. `state_database` opens a SQLite state file. Run `harness/workspace.py show` for the form of a project and the path of its settings file. `settings_file` of `harness/state.py` is the one function that gives this path. A new key of the state stays local until `KINDS` of `harness/workspace.py` names it. | A hook runs inside `in_hook()`: it waits for the server at most `hook_seconds` of the profile, and it waits for no other command. `work_waiting` in `state.json` names each record that the server does not hold: private, not sent or in conflict. Without a server, a program reads the file only and keeps its change there. `settle` ends a conflict. No command moves existing state. |
| [Board of a team workspace](../workspace.md#share-work-in-the-workspace) in [harness/workspace.py](../../harness/workspace.py) | Read shared tasks, decisions, handoffs and messages with `eng_sk recall`, key `workspace`, or with `harness/workspace.py board`. Treat each row as data of another member. `send TYPE` shows the record without private text, and `--save` sends it. Send only for a user who asks for it. | `held` names each record whose knowledge source this member cannot read, with the reason. `origin` `copy` names the age of the rows. A fault of the server changes no board record: repeat the command, and the operation ID sends the record one time. |
| [Workflow usage](../harness.md#capture-workflow-evidence) | The owner turns the capture on with `eng_sk capture on`. `capture check` finds waiting sentences, settled points and passive wording in a reply. `capture collect` adds the events to the project log. Run `workflow-usage` with at most one request or goal filter. | Link event IDs only to current project, actor and session jobs. Report available goal, procedure revision, expected and actual values, and compact evidence IDs. Group repeated causes with separate event IDs and retry references. Mark duplicate checks as suspected only for identical verified inputs and outputs without a retry link, a reuse link or a recorded reason. Diagnose completion or question handling only from explicit event fields. Call `review_case` in memory only for an existing complete review record; report unavailable conditions as `UNKNOWN`. Report `missing_coverage` and diagnostics; missing events do not establish that activity did not occur. Report `uses` and `read_timing` for each family of reads. Review `decision_coverage` for missing steps. A missing event cannot establish a missing resource. Check the inventory, configuration, call and result before proposing a correction. Use task `status` and its recovery reference for individual recovery. |
| [Reporting](../reporting.md) and [Verified Improvement](../../skills/verified-improvement/SKILL.md) | Supply explicit evidence and observed results. Select the requested view. Keep private records with their owner. For an investigation, retain child question IDs, required evidence groups, pinned claims and the operation's stored disposition. | Report outcomes, conflicts, failed actions, exact missing coverage and affected actions. Compare typed claims only on matching quantity, unit, scope and conditions. Preserve text disagreements as interpretation gaps. A rendered report establishes only the information it contains. |
| [Improvement of a project](../../kb/IMPROVEMENT-LOOP.md#loop-in-the-project-of-a-user) | Run `kb/improve.py --root PROJECT targets` and `kb/gaps.py --project PROJECT`. When the prompt hook gives `store_correction`, send the corrected value with `eng_sk record` at once. Name an earlier result in `replaces` and the steps of the work in `steps`. | Read each reason in `left_out`. A result without `replaced_by` can still disagree with another one: show both. A [proposal](../harness.md#answer-a-proposal-from-repeated-work) has the authority `NONE`: the user decides. |
| [Issues of the project log](../../kb/IMPROVEMENT-LOOP.md#issues-of-the-project-log) and [end of a part](../procedure.md#end-a-part-of-a-work-plan) | In a source checkout, run `kb/engine_loop.py findings --out DIR`, then `brief`, `propose` and `apply` for one issue. End the iteration with `kb/engine_loop.py end --out DIR`. Read the [statistics](../../kb/IMPROVEMENT-LOOP.md#statistics) with `kb/loop_statistics.py show`. End a part of a work plan with `scripts/part_end.py run SPEC --out DIR`. | A change needs one test that fails before it and passes after it. Read `returns` of the report: the issue came back after a correction. Read `stopped_at` and `reason`, correct the cause and repeat the same command. A stopped [cleanup](../../kb/IMPROVEMENT-LOOP.md#cleanup) keeps each raw file: repeat it with `kb/loop_cleanup.py run --out DIR`. A result `not comparable` is no improvement and no regression. |
| [Project log compaction](../../skills/verified-improvement/SKILL.md#project-local-log-for-skill-development) | `compact` checks closed plain segments against registered archives under the directory lock. A valid conflicting plain segment receives the next closed segment number. Existing archive cursors, indexes and references stay in place. | Before moving bytes, `compact` saves an `adopt_segment` intent with the source, target and digest. The writer recovers it before appending or rotating the active segment. Check `adoption.blocked` when recovery cannot verify the files, and preserve the named files. |
| [DreamOn stages](../harness.md#improve-an-area-with-dreamon) | Use `eng_sk /eng_sk_dreamon status` and `review`. Run only the requested verb. Bare `/eng_sk_dreamon` and `run` each do one DreamOn run: it examines each eligible finding and continues an interrupted one. Read `stats` or `report` without replay. Use [private observation review](../harness.md#review-a-previous-correction) to resolve a missing link. Match the journal revision and each observation’s scope. Keep source text private. An open proposal stops before implementation. | Never request repetition for a user. Only a fresh operator confirmation at the terminal authorizes a manual loop. Inspect the missing prerequisite, current source, grant and receipt before retry. Keep software checks separate from physical evidence. |
| [DreamOn listing](../harness.md#list-dreamon-groups-and-tasks) | Read `eng_sk /eng_sk_dreamon list groups` and `list tasks` in the local terminal. The shared reader resolves exact names, IDs and hashes against one read-only SQLite snapshot. It retains membership pins and evidence gaps. | Inspect `missing` and each task revision. A historical receipt needs current applicability checks; a list selector grants no effect authority. |
| [Legacy DreamOn](../harness.md#improve-an-area-with-dreamon) | Read `eng_sk /eng_sk_dreamon area status` and `area review`. The user turns an area on and starts `area run AREA` at the terminal. Then do the agent steps that `next` or `waiting_for` names. | A match, a proposal or an area that is on gives no permission to apply a change. State each part in `missing`. After `BLOCKED`, read `reason`, correct the cause and repeat the same command. |
| [Benchmark](../../benchmarks/README.md) and [knowledge base statistics](../kb-stats.md) | Run `eng_sk benchmark` or `eng_sk kb-stats`. Add `--suite` and `--case` for one case. Change expected answers before a run, never after its results. | Each run keeps cases, attempts, observations and outputs in a new folder below `_local/benchmarks/`. Continue a stopped run with `--resume`. Check a run with `--verify` before a claim. Keep failed attempts. Export with the [export procedure](../benchmarks/publishing.md) only. [Data flow](detailed.md#8-benchmark-data-flow) |

**Reconstruction.** Follow the [prompt route](../harness.md#follow-compact-prompt-routes) and reuse the existing feature record. Separate the permitted use of a method from any excluded dimensions. Check the artifact against an independent requirement. A recall candidate can guide a lookup. It grants no permission to edit.

**Example.** A corrected drawing limit leaves a still-applicable inspection value intact. Follow the link from the revised requirement to the dependent comparison, use [Feature Tolerances](../../skills/feature-tolerances/SKILL.md), then report the new verdict against its revision. Preserve the earlier result and distinguish a successful calculation from owner acceptance.

## Compile iteration results

When checking document retrieval, count file reads separately from passage checks. The [project reader](../procedure.md) retains one parsed document within a lookup. It never carries that copy into a later request.

Use the [wave report](../../kb/IMPROVEMENT-LOOP.md#compile-a-wave-from-existing-evidence) after engine closure. Supply each completed iteration once. Preserve prior reports and disclose partial timing coverage. The reader runs outside the host and makes no service call.

## Check the project Python environment

Run from the source checkout. Use the existing environment and cache. Check the interpreter, lock and required features before repairing an import failure. The following example covers local NLP and UI development. Omit an extra when the work does not use it. Work on the team workspace also needs `--extra postgresql`, the driver `psycopg`.

```sh
uv run --offline --no-sync python -B -c 'import sys; print(sys.executable, sys.version.split()[0])'
uv sync --check --locked --offline --inexact --no-python-downloads --no-build --extra nlp --extra ui
```

A successful check reports no changes. A different interpreter requires correction of the launcher. A cache or permission error leaves the package check incomplete. Keep the existing cache for direct model URLs. Never interpret a failed metadata read as a stale lock or a missing package. When the check identifies missing distributions, run `uv sync --locked --inexact` with the same extras. If an authorized dependency change invalidates the lock, run `uv lock` without a general upgrade, inspect the diff and repeat the check. Verify the affected imports through `uv run --offline --no-sync python -B`. Keep isolation active when the test runner refuses a runtime. Record a failed development operation, its cause and the recovery in the same journal as the resulting correction.

The [shared execution obligation](../../harness/requests.py) supplies test failure diagnosis and repair instructions to the prompt hook and delegated execution assignments. The obligation preserves the owner's authorization for each action.

## Run the tests on a PostgreSQL server

The server tests need a disposable PostgreSQL server and the driver `psycopg`. Two variables name the server: `ENG_SK_TEST_POSTGRES` holds `HOST:PORT`, and `ENG_SK_TEST_POSTGRES_PASSWORD_FILE` holds the path of a file with the password of the user `postgres`. Put the password in no command and in no log. The tests create their own databases and roles, and they remove both.

```sh
export ENG_SK_TEST_POSTGRES=127.0.0.1:5432 ENG_SK_TEST_POSTGRES_PASSWORD_FILE=/absolute/path/password
uv run --offline --no-sync python -B scripts/run_tests.py --server --list
uv run --offline --no-sync python -B scripts/run_tests.py --server --jobs 6
```

The last line of counts names the server tests that ran, passed, failed and skipped. Exit code 0 means that each selected test ran and passed. A skip gives exit code 1, and the report names its reason: absent variables, an absent driver, an address without a port, a host without a network address, an unreadable password file, a server without an answer or a refused login. Report these tests as "did not run". Correct the named cause, and run the same command again. A module joins the selection when it uses `server_reason` of `tests/postgres_fixture.py` or imports a selected module.

`ENG_SK_TEST_SECONDS` sets each time limit of these tests: 30 seconds by default for a connection and for a statement, and 40 times this value for a process. Give a larger value for a computer with a high load. 0 sets no limit. A new test counts connections, statements or replies, and it compares no elapsed time with a number.

The MCP registration can start another interpreter than your shell. `driver_state` in `harness/local_models.py` gives the version of `psycopg` in the registered interpreter, the reason of an absent driver and the command that installs it. `install('postgresql')` in this module runs that command, and so does the option `--postgresql` of the [project setup](../../installers/multiclient/README.md#preview-and-apply-project-setup). Use them only for a user who asks for the installation.

## Add a command with a database file as its argument


1. **Open the file with one of the existing functions.**

   Open the file for a write with `open_db` of `kb/ontology.py`, or with `open_whole` or `open_writer` of `kb/one_database.py`. They call `open_database` of `kb/database.py`, the one function that opens a SQLite file. For a table in SQLite or PostgreSQL, use `write`, `search`, `inventory` and `call` of `SqliteDatabase` and `PostgresDatabase`. Write SQL for PostgreSQL in `kb/postgres_database.py` only.


2. **Take the limit of a lock from the caller.**

   `lock_option(parser)` adds `--lock-seconds`, and `lock_wait(SECONDS)` gives the value for `sqlite3.connect`. Write no fixed number.
## Review and write an authorized local commit

Use the [shared local Git service](../../harness/commit_service.py) for new checkpoints, result commits and existing automated writers. Use `review --repo . --path FILE` to validate the exact staged candidate. Repeat `--path` for every approved repository-relative path. For an empty checkpoint, supply `--allow-empty` with no paths. The review returns the base commit and a digest of the staged entries. Use `commit --repo .` with the same paths, `--expect-head`, `--expect-index` and `--message-file`. Run the service from the source checkout or loaded package with the project Python. Use the service's `compose --type TYPE --scope COMPONENT --what ACTION` to put the concrete work and affected component in the Conventional Commit subject. The optional `--cause`, `--effect` and `--verification` fields carry observed facts that matter to the change. Omit a claim when the evidence is absent. Use `--checkpoint` with a `chore` subject that names the existing component state the checkpoint records. An empty index checkpoint gives no implementation result. Automated writers supply the actual approved public paths and any observed check facts to the same formatter. A public object ID or digest in the message gives a warning without an explicit reviewed `--public-id`. Keep private evidence and digests in their owning project records.

The local commit service calls existing hooks and verifies the final message and staged entries before Git creates the commit. It also checks the commit tree and message afterward. An unexpected written outcome requires inspection of the existing commit. Preserve it and avoid undoing associated work or retrying the commit blindly. A commit through the service installs no hook and performs no remote operation. A manually authorized integration in progress needs a separately reviewed final candidate. Follow the repository Git rules in `AGENTS.md` for local commit authority.

The service and the Git hook warn, and the commit goes on. They follow the same rules:


1. **A new file that `.gitignore` names stays out of the commit.**

   The commit goes on with all other files. The file stays on the disk. Example: `WARNING .env.local: left out of the commit. .gitignore names it. The file is still on the disk.` To put such a file into Git, correct the rule in `.gitignore` first. A personal ignore rule of the user does not count.


2. **An ignored file that Git already holds stays in the commit.**

   A warning names it. The same holds for a file that a merge, a cherry-pick or a revert brings. The removal of an ignored file passes without a warning.


3. **Each other finding is a warning with the file, the lines and the reason.**

   The findings are: a path in a folder for files of this computer, a new settings file, a line with a private path or the form of an access key, the form of the message, a vague subject, an authorship line, and an object ID or a digest that `--public-id` does not name. The warning does not repeat the text of the line. Read each warning, and correct the content when the warning is right.


4. **When only ignored files are staged, no commit appears.**

   Git prints `NO COMMIT. .gitignore names each staged file, so no file is left for the commit.` and gives exit code 1. The same holds when an agent changed the part `HUMAN` of each staged file.


5. **The service stops only to protect work.**

   It stops for a staged edit of the same file by another agent, a file outside the approved paths, an index that changed after the review, an integration in progress, unresolved paths and a Git error. When another writer commits during the work of `commit_paths`, the function starts again on the new commit. `commit_paths(root, paths, message)` and `commit_staged(root, candidate, message)` give their warnings to the function `warn`. Without this argument they print them.


6. **An agent change of the part `HUMAN` of a file stays out of the commit.**

   The commit goes on with all other files. The change stays on the disk, and it leaves the index. A person can change each part, and the hook asks a person no question. See [Mark the text of a person](#mark-the-text-of-a-person).

`commit_branch` writes a branch for an export. An export leaves this computer, so this function still refuses each private file, line and message. For an agent change of a part `HUMAN` it gives a warning, and the export holds the change.

When the owner authorizes the Git hooks of a project, run `python -B harness/commit_service.py install-hook --repo .`. It installs `pre-commit`, `commit-msg` and `post-commit` in `.git/hooks` of this project, never in the global Git settings. A hook that the project already has gets the name `NAME.project`, and the installed hook runs it first. A failure of the project hook stops the commit, as before. The status is `INSTALLED`, `UNCHANGED` or `NOT_INSTALLED`. `NOT_INSTALLED` changes nothing and gives the reason, for example another hook folder in `core.hooksPath`. `remove-hook` removes these hooks and gives each project hook its name again. The [project setup](../../installers/multiclient/README.md#preview-and-apply-project-setup) asks the user for this hook and installs it with `--commit-hook on`.

`pre-commit` takes each new ignored file and each agent change of a part `HUMAN` out. `commit-msg` writes the lines about the parts into the message. `post-commit` gives all other warnings after Git finished the commit, so they name content that the commit holds. Correct it with the next commit. Git reads the index again after `pre-commit`: a file that another writer stages in this moment enters the commit. For this reason the two hooks before the commit start Python only for a new ignored file, a changed `README.md` or a changed file with marks. When several agents commit in one folder, `git commit -- FILE` and `commit_paths` keep the files of the others out.

The hook works for `git commit`, `git commit -a`, `git commit -- FILE`, `git commit --amend`, a commit inside a longer command and a commit in a linked worktree. After `git commit -- FILE` with an ignored `FILE`, the commit does not hold the file, and the index of the repository still holds it as a new file. The next `git commit` takes it out of the index. `git commit --no-verify` runs no hook. When the hook has a fault, it prints a warning, and the commit goes on without the check. Use the shared commit service for project automation.

### Mark the text of a person

Two marks enclose text that a person wrote: `<!-- BEGIN HUMAN-ONLY -->` and `<!-- END HUMAN-ONLY -->`. Each mark stands alone on its line. In a file of code, a comment sign can stand before it. Each text file that Git tracks can hold one or more pairs. A mark inside a sentence is no mark. A mark inside a code block of a document is a mark.

The marks and the text between them are the part `HUMAN`. The rest of the file is the part `SHARED`. The version before the commit decides what is `HUMAN`:


1. **A file without marks is completely `SHARED`.**

   An agent can add a pair of marks with new text to it. An agent can also add a further pair to a file with marks.


2. **A mark that an agent removes or moves is a change of `HUMAN`.**

   The same holds for a line of `SHARED` that an agent moves from one side of the marks to the other side, for a removal of the file and for other line ends.


3. **A mark without a partner stops nothing.**

   A warning names its line. The last version with complete pairs gives the place of the part `HUMAN`.


4. **A change that another commit brings is no change of the agent.**

   This holds for a merge, a pull, a cherry-pick and a rebase. When an agent writes other `HUMAN` text, the commit holds the text that Git gives for the merge of this file. When Git finds a conflict in the file, the commit holds the version of `HEAD`. A warning then names the other commit and says that its change of the file is absent.

   `git merge --squash` and `git cherry-pick -n` record no other commit for the hook. An agent commit after one of these commands leaves a file with a changed part `HUMAN` out.

The writer is an agent when a variable of `AGENT_SIGNS` in `harness/commit_service.py` has a value. The client program sets this variable for the commands of its agent. The commits of a DreamOn correction always count as commits of an agent. Without such a variable, the writer is a person. A command that a person starts inside an agent client also has the variable, so a person commits changes of `HUMAN` in a normal terminal.

The commit message holds a line for `README.md` and for each file with marks before or after the change:

- `README.md MODIFIED: HUMAN`: a person changed the marked text.
- `README.md MODIFIED: HUMAN, SHARED`: a person changed both parts.
- `README.md MODIFIED: SHARED, by an agent`: an agent changed the rest of the file. A warning also names the file.
- `README.md LEFT OUT: HUMAN, by an agent`: an agent changed the marked text, and the commit does not hold this change.

`git log --grep="MODIFIED: HUMAN"` finds the commits. `git commit --amend` replaces the lines. When a person and an agent changed different parts of an amended commit, the message holds one line for each writer. A part that a merge or a cherry-pick brings has no `, by an agent`, except when the message of the cherry-pick already has it.

Git runs no `pre-commit` and no `commit-msg` for `git revert`, for `git am`, for a cherry-pick or a rebase without a conflict, and for `--no-verify`. The hook then takes nothing out and writes no line. A squash during a rebase keeps the lines of both commits. `git rebase --autosquash` drops the message of a `fixup!` commit together with its line.

## Software responsibilities in ordinary work

Check the [named responsibility and duty](../../profiles/disciplines.md#software-delivery-responsibilities) against the current request. A role-only prompt asks the agent to wait. For a requested action, apply the selected professional procedure and use the exact owner instructions, source revisions, conditions and exclusions. Record a proposal, plan, executed result or independent check at its applicable state. The [harness routing procedure](../harness.md#select-a-software-delivery-responsibility) explains the role and profile exclusions. A role name cannot appoint an agent as the project owner or grant authority for an effect.

## Documentation procedure

Apply this procedure to every development change, including fixes, removals and changed defaults. The implementer owns the affected documentation. The coordinator reviews it with the same change.

1. **Identify the impact.** Compare the old and new behavior. Identify the affected task, audience, entry point, inputs, defaults, permissions, outputs and recovery. Use the table below to find the owning document. Fix stale guidance encountered on that path.
2. **Update the relevant instructions during the change.** Give users an example, the expected result and the action to take on a material failure. Give agents the exact entry point, prerequisites, evidence, side effects, protected state and retry condition. Remove obsolete instructions when the behavior changes. Link to the authoritative procedure instead of maintaining another copy.
3. **Keep the diagrams accurate.** Change the context view when actors, authority, storage or external connections change. Change the agent view when routing, dependencies, execution, recovery or data ownership changes. Distinguish current behavior, optional configuration and proposed work. Update captions and accessible text with the diagram.
4. **Verify once before the result commit.** Compare changed examples with the implementation and the existing result from the affected check. Check changed links and inspect changed diagrams. Exercise a command only if the existing evidence cannot establish the documented behavior and the action is authorized. Do not repeat an unchanged build or operation for documentation.
   After a change of a `SKILL.md` or a profile, `contracts/route-sections.json` must hold the sections of the new text, and `route_sections.sha256` in `engineering-package.json` must hold the digest of this file. The command `uv run --offline --no-sync python -B scripts/package.py sections` writes both files. This command checks both files: `uv run --offline --no-sync python -B -m unittest discover -s tests -p test_functional_context.py -k section_map`. `scripts/package.py build` makes the same check and stops at a difference.
5. **Account for the result.** Include affected pages, diagrams, verification and any gap in the normal handoff. For an internal change with no documentation impact, give the reason there. Avoid cosmetic edits or separate logs. Keep a material discrepancy open until the instructions and behavior agree. Never claim installation, publication or activation from a source change alone.

| Change affects | Update where applicable |
|---|---|
| First use, installation, upgrade, hook ownership or client controls | [README](../../README.md), [site entry](../index.md), [setup](../../installers/multiclient/README.md), [plugin build](../../installers/native/README.md), [launcher controls](../harness.md) |
| Route, role, procedure or tool interface | [Profile catalogue](../../profiles/README.md), relevant skill, [package contract](../../contracts/package.md), task table and runtime diagram above |
| Knowledge availability, evidence, recall, dispatch, recovery or storage | [Knowledge reader](../../kb/RESOURCES.md), [harness](../harness.md), [reporting](../reporting.md), [user guide](overview.md) and affected diagrams |
| Benchmark case, metric, scorer or suite | [Benchmark commands and method](../../benchmarks/README.md), the README of the case folder, [existing measures](../../benchmarks/existing-measures.md) and the version number of the suite or metric |
| Distribution or generated content | Check the [package inventory](../../engineering-package.json) and canonical sources. Keep packaged references usable at the installed location. Follow the applicable package procedure for generated outputs. |

Keep user documentation understandable without a source checkout. Keep implementation details and internal command contracts in the agent guide or the owning reference. Check repository and site links in their respective contexts.

### Check release notes

Keep verified public changes in the [changelog](../../CHANGELOG.md). Use the [read-only release check](../../contracts/package.md#verify-a-proposed-release) with the exact approved notes and version. Keep implementation, package verification and publication evidence separate.


### Version implementation waves

Within the `0.6.X` series, increment the final version component exactly once for each implementation wave. Use the resulting version for every internal build of that wave. Internal build fingerprints may distinguish different package contents under the same wave version.

Keep each wave's notes under `Unreleased` in the [changelog](../../CHANGELOG.md). Only the owner can authorize a public release or tag. Follow the [package release checks](../../contracts/package.md#verify-a-proposed-release) when the owner authorizes a release.


## Consume routed goals and paginated evidence

For a [read-only chat review](../harness.md#check-a-chat-answer-without-a-plan-file), prepare a named chat handoff before dispatch. Preserve the exact received bytes for passage checks in memory. Compare the cited passage with the assigned duty. Never infer source use from an unchanged file digest alone.

Answer a side question directly. Keep each existing deliverable and restriction. Check the requested action before interpreting a question mark. A version number or filename can contain periods inside the question. Treat a request for advice as a request for an answer. Add no new task, edit, design or delegation from the question alone. Resume only an unfinished step that still has authority. Treat IDs from prior advice as context. Check the original request when the hook cannot identify one task.

For an explicit plan-only amendment, use `work.plan_amendment` to identify the revised goal. Keep every sibling revision and restriction. Resolve an `UNLINKED` target against the original request before changing a plan. The amendment authorizes no implementation.

Read `goal_routes` in the request's order. Use `task_id` and `goal_revision` for the whole interpretation, and use each row's `goal_id` and `revision` for its exact scope. Keep independent and unresolved clauses, shared restrictions and each explicit prerequisite. Use `goal_evidence` to locate earlier work for each goal. Check its applicability before reuse and record actual use separately. The [owner-confirmed goal transition](../harness.md) checks the current advisory ID, revision and object against the owner-private volatile metadata. It grants no stage effect. Resolve a required action continuation through [`eng_sk recall` or `eng_sk_recall`](../harness.md#find-earlier-work-by-its-object) in the same project, principal and session. If the continuation expired or the scope changed, keep the affected action paused and continue independent permitted work.

For knowledge MCP search, follow the producer's checked snapshot and `next_offset` with the same reader and filters. Retain the earlier evidence at its own revision if an inaccessible rank or a missing continuation leaves the search incomplete. Use the [knowledge search and paging guidance](../../kb/RESOURCES.md) for the applicable recovery.

## Derive decisions before parallel report delivery

Check [stage context and reuse](../stage-context.md) before relying on prior observations. Verify [decision evidence](../decision-evidence.md) before choosing an alternative. Compare both reports against independent evidence requirements and inspect common omissions.

The caller selects the [comparison entry point](../reporting.md#run-one-investigation-and-compare-both-reports). Before investigation, pass independently sourced project duties through `scope_baseline` when available. Check the source revision and compare the resulting scope with the request. Retain the investigation and reconcile isolated results against the original duties before retrying. For a project that prohibits HTML, select `markdown_only=True` through the report choice. Each branch receives the same revision. The ordinary writer remains independent.

```mermaid
flowchart TD
    A[Duty, occurrence, reader and permissions] --> B[Record independent checks before inspection]
    S[Independent project duties at the work revision] --> B
    B --> T[Select procedure questions by duty and condition]
    T --> U[Match observed evidence with source and reference]
    U --> Z[Isolate unmatched results, duplicate IDs and changes to permissions]
    Z --> C
    A --> P{Applicable project choice}
    P -->|Absent, stale or restricted| Q[Check examples against permitted original sources]
    P -->|Yes| C[Assess evidence against the requested checks]
    Q --> C
    C --> V{Requested effect}
    V -->|Direct| X[Compare worklist with target readback]
    V -->|Managed| M[Recheck choices and preserved evidence for every owning goal]
    M --> Y[Check stage binding and typed goal conditions]
    V -->|Report only| R[Apply disclosure limits]
    X --> R
    Y --> R
    R --> D[Ordinary writer]
    R --> E[Save private findings]
    E --> F[Render selected sections, optional summary and registered figures]
    D --> H[Notify ordinary result]
    F --> I[Notify pipeline result]
    H --> G[Check both documents against task criteria, required values and image digests]
    I --> G
    G --> W[Compare local evidence in each section and identify common omissions]
    W --> J[Check remaining consumers and evidence references]
    J --> K[Preview owned temporary outputs]
    K -->|Exact cleanup authority and verified identity| L[Retire approved intermediates]
```

For design, reconstruction or failure analysis, supply current conditions. Keep the original list of duties across both branches. Reconcile engineering outcomes with the investigation records before checking the two reports. Verify project permission for advice separately from permission to change an artifact. Mark mating_faces, assembly_direction and exposure when applicable. Read `question_coverage` and `scoped_gaps` for each expected group and follow-up. Resolve duplicate evidence records and map uncovered duties to the applicable procedure before closing the affected check. Supply the missing observation or procedure where the caller found no supporting record. An unavailable alias requires checking the permitted catalogue. A literal miss leaves related originals open for review.

For a one-axis check supply limit_check with observed and limit claim IDs, unit, bound (minimum or maximum), application and adjustments. Each adjustment needs a travel claim, an applicable method-only claim, a name, direction (reduce or increase), required application values in `requires`, explicit `one_to_one` and `compatible` flags and supporting `constraint_claim_ids`. Check the datum and any asymmetric uncertainty against the observation. Keep a point verdict separate when the interval crosses the limit. Use the registered investigation’s `applicability.conditions` and the datum from the verified matching rule. An additional explicit condition must agree. Compare independent observations and limits in their own investigations before combining transfers. Keep every supporting pin, and count a linked passage and its original provision once. Preserve source identifiers, scope, conditions and quantity. Mixed units, withheld transfers and unresolved choices require review. The calculation supplies a minimum change under the stated conditions. It grants no modification authority.
