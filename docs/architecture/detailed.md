---
layout: default
title: Detailed architecture
---

# Detailed architecture

[Engineering Skills](https://leomrocha.github.io/engineering-skills/) › [Architecture and implementation](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md#architecture-and-implementation)

Engineering Skills supplies procedures, executable tools and knowledge-base schemas. The client runs the agent and its enabled hooks. The project supplies the drawings, observations and permissions, and keeps the results. A bore inspection illustrates how those parts work together across the first seven views below. The eighth view follows a benchmark case.

**On this page** — [System map](#1-system-map) · [Client hooks and runtime enforcement](#2-client-hooks-and-runtime-enforcement) · [Project memory and recall](#3-project-memory-and-recall) · [Knowledge-base schemas and source evidence](#4-knowledge-base-schemas-and-source-evidence) · [Project observations, calculations and reports](#5-project-observations-calculations-and-reports) · [Private work and optional contributions](#6-private-work-and-optional-contributions) · [Design sources and inspirations](#7-design-sources-and-inspirations) · [Benchmark data flow](#8-benchmark-data-flow)

## 1. System map

Solid arrows show runtime interactions. Dotted arrows identify what Engineering Skills supplies.

```mermaid
flowchart TB
    owner["Project owner"]
    subgraph pkg["Engineering Skills distribution"]
        setup["Installers and project setup"]
        skills["Router, discipline profiles and skills"]
        hooks["Hook implementations"]
        tools["Launcher, scripts, workers and readers"]
        kb["Schemas and packaged knowledge"]
        starter["Starter libraries"]
    end
    subgraph client["Client application"]
        agent["Agent"]
        subgraph host["Client harness"]
            hook["Enabled Engineering Skills hooks"]
            calls["Tool calls"]
        end
        hook -->|route and instructions| agent
        agent <-->|request and result| calls
    end
    subgraph project["User's project"]
        config["Runtime binding and project controls"]
        core["Engineering Skills harness"]
        reader["Knowledge reader"]
        records[("Private task records")]
        collections[("Owner-enabled collections")]
        files["Project files, findings and reports"]
        own["Subject libraries of the project"]
    end
    single["Archive of one library"]
    owner -->|task| agent
    owner -->|permissions| config
    setup -.-> config
    hooks -.-> hook
    skills -.-> agent
    tools -.-> core
    tools -.-> reader
    kb -.-> collections
    starter -.-> core
    core -->|list and check| own
    own -->|library build| single
    single -->|library import, as an inactive candidate| own
    config -->|runtime and policy| core
    calls <-->|"terminal command, action tool or library call, with one contract"| core
    calls <-->|MCP query and evidence| reader
    core -->|request source evidence| reader
    reader -->|read| collections
    core <-->|save and recall| records
    core -->|authorized operation| files
    core -->|optional permitted dispatch| service["Model service"]
```

A subject library names its members, their digests, rights and sources in one manifest. The package, a project and an archive use the same form. An archive holds one library, or the members that its owner selects, without the engine. An import is an inactive candidate. A library gives no permission. [Subject libraries](../libraries.md)

A profile identifies the discipline. A skill supplies the procedure. A project binding selects the local runtime. The Model Context Protocol (MCP) gives a compatible client a way to query enabled knowledge collections. [Project setup and runtime](https://leomrocha.github.io/engineering-skills/architecture/overview.html)

## 2. Client hooks and runtime enforcement

Engineering Skills supplies the hook. The client harness runs it when the client enables and trusts it. The hook gives the agent instructions. The project launcher enforces permissions on operations that pass through it.

```mermaid
sequenceDiagram
    actor U as Project owner
    participant A as Agent
    participant C as Client harness
    participant H as Engineering Skills hook
    participant L as Project launcher
    participant W as Local worker
    opt Client enables and trusts the hook
        C->>H: Run startup hook
        H-->>C: Return applicable route
        C-->>A: Supply procedures
    end
    U->>A: Request an inspection
    A->>C: Request a tool
    C->>L: Submit command and inputs
    L->>L: Check scope, permission and prerequisites
    alt A check prevents execution
        L-->>C: Return the reason or missing input
    else Operation may proceed
        L->>W: Run registered operation
        W-->>L: Return result
        L-->>C: Return result and receipt
    end
    C-->>A: Supply outcome
    A-->>U: Report result or blocker
```

Local code checks permission, retrieves records, compares a measurement with explicit limits and renders structured reports without a model call. Those operations consume no model tokens themselves. When the client gives the result to the agent, the result occupies model context. [Launcher controls](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md) · [Reporting](https://github.com/leomrocha/engineering-skills/blob/master/docs/reporting.md)

## 3. Goal-scoped execution and publication

```mermaid
sequenceDiagram
    actor Owner as Project owner
    participant Launcher as Project launcher
    participant State as Current task state
    participant Worker as Registered worker
    participant File as Authorized output
    Owner->>Launcher: Execute or resume exact request
    Launcher->>State: Read active goals and exact references
    Launcher->>Launcher: Resolve every goal preference and completion rule
    Launcher->>State: Record the decision, its reason and the level of freedom
    alt A reference, preference, or preserved digest blocks the request
        Launcher-->>Owner: Return the affected request and blocker
    else Request can proceed
        Launcher->>State: Recheck goal revisions and write conflicts
        Launcher->>Worker: Run the operation
        Worker-->>Launcher: Return output and checks
        Launcher->>State: Recheck active goals and protected digests
        alt A goal or artifact constraint changed
            Launcher-->>Owner: Hold the affected result; keep other requests available
        else Local publication is authorized
            Launcher->>File: Publish the candidate output
            Launcher->>State: Record receipt and evaluate each goal separately
        end
    end
```

The diagram shows a local output. For an effect of another program the launcher records a handoff, and `stage-result` records the outcome. After a lost response the effect stays open: the operator reads the target and sends the reading before another request can hand off the same effect, also on another revision of the document. A resumed local request compares its output file with the prepared publication before it writes. [Procedure](../harness.md#verify-the-requested-effect).

A shared request uses one execution receipt only when its exact references and current constraints agree. Each goal evaluates its own completion checks. A goal preference never grants another goal permission to continue. The same write check applies to the handoff of an effect to another program: the launcher refuses the handoff when a goal protects its target file. Each decision of the launcher enters the journal before its effect, and no later step changes the record. The open points of an earlier request stay in each later record and in the report.

## 4. Project memory and recall

Use the **request ID** or the **name of the object** to resume a launcher task, the **segment and entry number** to read an original logbook event, or the **resource ID and revision** to find the procedure behind a decision.

```mermaid
flowchart TD
    id["Request ID"] --> recall["Task recall"]
    object["Object named in the request"] --> match["Compare with recorded objects"]
    match --> recall
    sources["Project documents, functions, procedures, preferences and knowledge collections"] -->|"--source"| recall
    words["Stored words of the project files, in the user cache"] --> recall
    recall --> context["Context: subject, work and permissions, goal, exclusions, instructions, decisions, failures, earlier work, changed sources and gaps"]
    recall --> current["Working memory: task state"]
    recall --> episodic["Episodic memory: verified cases, failures, reported work, stage results and private logs"]
    recall --> pinned["Semantic memory: documents and pinned knowledge evidence"]
    recall --> procedural["Procedural memory: procedures and scripts"]
    recall --> decisions["Decision memory: owner rules, conflicts, routes, choices and preferences"]
    decisions --> chain["Chain: each decision with its reason, level of freedom and sources"]
    episodic --> prior["Verified earlier cases"]
    prior --> check{"Do scope, inputs and evidence revision still match?"}
    check -->|Yes| reuse["Eligible result for reuse"]
    check -->|Changed input| repeat["Recheck dependent stage"]
    pinned --> pin["Resource ID, revision and snapshot"]
    pin --> reader["Knowledge reader"]
    address["Logbook segment and entry number"] --> original["Original event: kind, author and text"]
    original --> context["Optional case, component, units, conditions and outcome"]
```

For the bore inspection, a revised drawing can change the limits while the original observation remains valid. Recall identifies the earlier result and its basis. A match by name gives the reason of the match and grants no reuse. A knowledge search without a match names the cause for each collection, and gives the records behind other written forms, linked concepts, removed filters and source passages. It states nothing about the content of a publication. Each reference names its memory role. The context names each gap and fills none. Its field `work` gives the instructions for the kind of work and grants no permission. `eng_sk delegate` puts them in the assignment of another agent, and `eng_sk delegate --check` compares the return with files and digests. Each reply states the outcome of every source and names a source that it did not search. The launcher checks whether that basis permits reuse. [Save and recall project evidence](https://leomrocha.github.io/engineering-skills/memory-and-knowledge.html)

The class `Store` of [harness/state.py](../../harness/state.py) is the one interface of the work state. Its default form is the private file `state.json`. A new project can select a work database of PostgreSQL in its settings file. The variable `ENGINEERING_SKILLS_WORKSPACE_FILE` gives the path of this file, with the default value `.engineering-skills/workspace.json`. The class `WorkState` of [harness/workspace.py](../../harness/workspace.py) then writes the tasks, decisions, goals and reported work to this database, and the settings and each record with private text stay in the file. A work database holds no knowledge collection.

```mermaid
flowchart LR
    command["Command"] --> store["Store: read, transaction, claim, history"]
    hook["Hook"] --> store
    store -->|"default"| file["state.json"]
    store -->|"work_state postgresql"| work["WorkState"]
    work -->|"settings, private records, records that wait"| file
    work -->|"last read, for a hook and an outage"| copy["work-cache.json"]
    work -->|"commands only"| server[("Work database: record, event")]
```

The same tables hold the board of a team workspace: tasks, decisions, handoffs, messages, rights and events. The server checks the right of each member with row rules, and no program can change an event. Before a send, the program removes private text. Before a read of a text with knowledge sources, it opens each source with the knowledge role of the reader. A hook reads a local copy of the board.

[Keep the work state of a project on a PostgreSQL server](../workspace.md)

## 4. Knowledge-base schemas and source evidence

The SQL tables connect a procedure to the statement it relies on, the section that contains it and the edition the publisher issued. The package revision of a resource and the publisher's edition identify different things.

```mermaid
erDiagram
    source_document ||--o{ document_edition : has
    document_edition ||--o{ document_section : contains
    document_section ||--o{ source_statement : supports
    source_statement ||--o{ resource_revision : grounds
    source_statement ||--o{ rule_version : supports
    rule_version ||--o{ rule_premise : requires
    resource_revision ||--o{ protocol_step : specifies
    resource_revision ||--o| resource_checklist : defines
    resource_checklist ||--o{ checklist_item : contains
    resource_revision ||--o{ snapshot_member : appears_in
    resource_snapshot ||--o{ snapshot_member : includes
    document_edition {
        string edition_id
        string revision
        string url
    }
    document_section {
        string section_id
        string locator
    }
    resource_revision {
        string resource_id
        int revision
        string scope
        string prerequisites
        string stop_condition
    }
```

The ontology schema records entities, meanings, facts and rules. The discovery index helps a reader find candidate records. A separate owner-controlled SQLite store can hold private notes, observations, rules, decisions and improvements. Each private record has an ID, revision, access scope, kind and content. It can point to a common resource by ID, revision and snapshot. A project can select a PostgreSQL collection for a knowledge base, and each reply then names the copy that answered. The server searches and ranks this collection, and it compares the found records with the stored words of the rules. Its triggers keep the word index in the transaction of the records, and the writer keeps the words of the rules in the same transaction. A knowledge base has one database file: each program writes into it in one transaction. A server collection has one offline copy, and an export and a refresh write into this file. One store takes the changes of a collection, and with the route `parallel` the file and the server each take a write with one operation ID. A reader of this route joins the records of the two stores and names the store of each record. A change of the writer raises its generation, and each store refuses the writes of an earlier generation. A command with a file argument asks for the writer first, and a write asks again under the lock of the file: a write to an earlier file or to an offline copy stops, and a read names the store that it does not read. During an outage a verified offline copy answers, and each reply names its revision and age. [Knowledge interfaces](../../kb/RESOURCES.md) · [Source tables](../../kb/schema.sql) · [Resource tables](../../kb/resources.sql) · [Ontology](../../kb/ontology.sql) · [Discovery index](../../kb/discovery.sql)

```mermaid
flowchart LR
    records["Records, sources and batches"] --> writer{"Present writer of the collection"}
    writer -->|SQLite| file[("Database file")]
    writer -->|PostgreSQL| server[("Collection on the server")]
    writer -->|"parallel: file, then server"| both["Write with one operation ID and a journal"]
    both --> file
    both --> server
    file -->|stage, compare, switch| server
    server -->|export, refresh| offline[("Verified offline copy: one file, one transaction")]
    offline -->|switch| writer
    offline -->|answers during an outage| reader["Reply with the copy, its revision and age"]
    server -->|answers| reader
    command["Command with a file argument"] --> check{"Is this file the writer?"}
    check -->|yes, a read| file
    check -->|yes, a write| locked{"Is it still the writer under the lock?"}
    locked -->|yes| file
    locked -->|no| refusal
    check -->|no, a write| refusal["Refusal with the command for the writer"]
    check -->|no, a read| line["Answer from this file, and a line with the unread store"]
```

A project can publish selected records to a shared collection. The user reads the exact release first, and one transaction then writes the records, the rights and the receipt. A published rule answers in a project after its activation there. A refresh compares the original shared record, the present one and the local one. [Publish selected records](../../kb/RESOURCES.md#choose-the-storage-of-a-project)

```mermaid
flowchart LR
    private["Private project: selected records and library members"] --> release["Release: content, sources, prerequisites, readers"]
    release -->|a held member or a changed record| stop["No write: the reply names it"]
    release -->|approved release, one transaction| shared[("Shared collection")]
    shared -->|visible records| receiver["Second project"]
    shared -->|published rules| candidate["Inactive candidates"]
    candidate -->|activate| receiver
    shared -->|refresh| compare{"Original, shared, local"}
    compare -->|no local change| variant[("File of the local variant")]
    compare -->|two changes| competing["Three values: the local record stays"]
```

## 5. Project observations, calculations and reports

Engineering Skills can supply a comparison procedure. The project supplies the drawing limits, measurement and units. For an inference that uses an encoded rule, the project schema keeps the run, observations, evaluated premises and conclusion together.

```mermaid
flowchart LR
    subgraph common["Engineering knowledge"]
        citation["Source edition and section"] --> rule["Rule ID, version and premises"]
    end
    subgraph private["User's project"]
        inputs["Observations and conditions"] --> run["Inference run and snapshot digest"]
        run --> evaluated["Evaluated premises"]
        evaluated --> result["Conclusion, rule version and applicability"]
        duties["Optional project duties and explicit checks"] --> coverage["Compare checks with results"]
        result --> coverage
        coverage --> report["Report with evidence and missing inputs"]
    end
    rule -->|criteria| evaluated
```

In the bore example, the drawing gives inclusive limits of 19.95 mm and 20.05 mm. The inspection gives 20.03 mm. The comparison returns `WITHIN`. The report identifies the feature, measurement, limits and drawing revision so another person can check the verdict. [Project inference schema](https://github.com/leomrocha/engineering-skills/blob/master/kb/project.sql) · [Report fields](https://github.com/leomrocha/engineering-skills/blob/master/docs/reporting.md)

## 6. Private work and optional contributions

The project owner chooses whether to share a reusable change. Installation settings belong to the local installation. Drawings, measurements, decisions and trial logs belong to the project. A reusable change can start as a local candidate and stay there.

```mermaid
flowchart TD
    work["Project work"] --> local["LOCAL: installation settings and fixes"]
    work --> project["PROJECT: observations, decisions and adaptations"]
    work --> common["COMMON candidate: reusable change"]
    common --> choose{"Prepare a contribution?"}
    choose -->|Keep local| keep["Retain in user's project"]
    choose -->|Prepare| select["Select reusable lines against package baseline"]
    select --> review["Review exact diff, context and test inputs"]
    review --> test["Replay applicable checks and keep local receipt"]
    test --> submit{"Owner chooses to submit?"}
    submit -->|Keep local| keep
    submit -->|Submit| privacy{"Privacy test of patch and text"}
    privacy -->|Private text: file, line, rule| select
    privacy -->|No finding| patch["Patch file, text and private receipt"]
    patch -->|User sends the file| shared["Shared change"]
    patch --> approve{"User approves the exact text and diff?"}
    approve -->|No| keep
    approve -->|Yes| branch["Commit and new branch in the local clone"]
    branch -->|gh absent| form["User pushes and fills the web form"]
    branch -->|gh present| push["User pushes, then gh opens the pull request"]
    form --> shared
    push --> shared
```

With the capture on, the launcher records events in a private file of the project. `eng_sk capture collect` turns corrections, failures and recoveries into entries of the project log. The project log joins duplicates and counts each cause, and each reader has its own pointer. These files stay in the project. [Event capture](../harness.md#capture-workflow-evidence)

`kb/engine_loop.py` reads this log with the pointer `improvement`. An issue of the search, the recall, the reasoning, the harness, the skills or the documents becomes a finding, then a change with a test that fails before it and passes after it. The log then gets the state `fixed`, and a return of the issue shows in the report. [Issues of the project log](../../kb/IMPROVEMENT-LOOP.md#issues-of-the-project-log)

The loop also works in the project of a user. `kb/improve.py --root PROJECT targets` reads the project catalogue and gives each knowledge base file inside the project as a target. It names each other entry with its reason. The records of the agents improve the memory: a correction stands in the next recall, a later result marks the earlier one, and repeated work gives a proposal without authority. [Loop in the project of a user](../../kb/IMPROVEMENT-LOOP.md#loop-in-the-project-of-a-user) · [Records of the agents](../harness.md#record-work-outside-the-launcher)

```mermaid
flowchart LR
    catalogue["Catalogue of the project"] -->|files inside the project| targets["Targets and left_out"]
    targets --> loop["Improvement loop: --root PROJECT"]
    loop --> bases[("Knowledge bases of the project")]
    correction["Correction, new result, steps"] -->|eng_sk record| memory[("Records: each one stays")]
    memory -->|replaced_by, joined causes| recall["Next recall"]
    memory -->|two or more equal records| proposal["Proposal: rule, script or procedure"]
    proposal -->|decision of the user| memory
```

The [DreamOn stage controller](../harness.md#improve-an-area-with-dreamon) admits one improvement iteration per launch by default. Only the operator can confirm repetition for a current manual launch. Each iteration ends with a local report before another can start. Separate stage commands consume saved inputs. Hooks admit fresh evidence only. With automatic full runs off, background work stops after at most one analysis. The four readers inspect evidence without starting a stage.

```mermaid
flowchart LR
    Hook["Prompt or session"] --> Capture["Capture once"]
    Capture --> Log[("Original project events")]
    Log --> Compact["Consolidate evidence"]
    User["/eng_sk_dreamon run"] --> Compact
    Reader["status, review, stats or report"] -->|Read only| View["Existing evidence"]
    Compact --> Resolve["Match event, journal revision and failure index"]
    Journal[("Owned project journal")] --> Resolve
    Resolve --> Work[("Private SQLite progress and evidence")]
    Review["Revision-specific investigation"] --> Work
    Work --> Analyse["Analyse one cause"]
    Analyse --> Continue{"Manual run or automatic full permission?"}
    Continue -->|No| Report
    Continue -->|Yes| Propose["Investigate and compare remedies"]
    Propose --> Judgment{"Does the decision need judgment?"}
    Judgment -->|Yes| Packet["Save assignment and release lock"]
    Packet --> Host["Original host records dispatch and typed return"]
    Host --> Propose
    Judgment -->|No| Ready{"Does evidence support review?"}
    Ready -->|No| Report["Report and return"]
    Ready -->|Yes| Gate{"Current grant and sandbox proof?"}
    Gate -->|Yes| Apply["Apply once and reconcile receipt"]
    Gate -->|No| Report
    Apply --> Report
    Report --> Files[("Local Markdown and JSON")]
    Files --> Ack["Original receiver acknowledges the saved delivery"]
```

The legacy command `/eng_sk_dreamon area run AREA` starts these loops. The private task state holds the setting of each area, and an absent setting means off. One lock for each project permits one run at a time. The automatic mode is a separate setting: the hooks then collect events and compact the project log, and they start no iteration. [DreamOn](../harness.md#improve-an-area-with-dreamon)

```mermaid
flowchart LR
    user["User at the terminal"] -->|area on, area off, area auto| settings[("Setting of each area")]
    user -->|area run AREA| lock["One run for each project"]
    settings -->|area is on| lock
    lock -->|engine, project| issues["kb/engine_loop.py findings"]
    lock -->|memory| records["Collect, compact, proposals, report, cleanup"]
    lock -->|knowledge| base["kb/improve.py"]
    issues --> review["area review shows evidence, test, expected gain and counterexample"]
    records --> review
    base --> review
    review -->|decision of the user| apply["apply, record or share"]
    hooks["Prompt hook and session hook"] -->|auto is on| compact["Collect and compact"]
```

Each iteration ends with a cleanup of five steps. A step without its proof stops the cleanup, and each raw file stays. The reports stay the source of the statistics. [Cleanup and statistics](../../kb/IMPROVEMENT-LOOP.md#cleanup)

```mermaid
flowchart LR
    compact["1. Compact the project log"] -->|pointer at the last entry| measures["2. Store the measures"]
    measures -->|rows read again| report["3. Check the report files"]
    report -->|SHA-256 of both files| list["4. List each file with class and reason"]
    list -->|SHA-256 of the list| remove["5. Remove the listed files"]
    measures --> statistics[("Statistics: one SQLite file in _local/")]
    remove -->|files and bytes of each class| statistics
    statistics --> page["Local page: measures, regressions, returned issues, removed bytes"]
```

The Verified Improvement patch checker exercises specific routing cases against a clean package. The review can add replay cases for another program of the package. A successful replay records a local result. Submission remains a separate choice.

`skills/verified-improvement/share.py` does the steps after this choice. The action `patch` runs the privacy test and the patch checker, and writes the patch file and its text. The action `pr` shows the exact text and diff. After the approval of the user it makes a commit and a branch in a local clone. It opens the pull request with the program `gh`, or gives the address of the web form. The program never pushes. The privacy test finds no private name that nobody gave. [Verified Improvement procedure](../../skills/verified-improvement/SKILL.md)

## 7. Design sources and inspirations

The design references explain where an idea came from. A source used in an engineering decision serves another purpose: the reader needs its edition, location and conditions to check that decision.

```mermaid
flowchart LR
    b["Baddeley: Working Memory"] -->|conceptual comparison| memory["Task-scoped working state"]
    clinical["Scoville and Milner: clinical memory research"] -->|scientific background| design["Design references"]
    bmad["BMAD documentation"] -->|design inspiration| roles["Discipline profiles"]
    nasa["NASA Systems Engineering Handbook"] -->|engineering source| check["Verification checklist example"]
    sqlite["SQLite FTS5 documentation"] -->|technical reference| search["Knowledge search"]
    memory --> design
    roles --> design
    check --> design
    search --> design
    design -->|attribution and reuse terms| register["Source register"]
```

The cognitive and clinical papers describe human memory. For software behavior, inspect the task recall tests. For attribution and reuse terms, consult the source register. [Books, papers, web pages and project references](https://leomrocha.github.io/engineering-skills/design-sources.html) · [Source register](https://github.com/leomrocha/engineering-skills/blob/master/SOURCE-REGISTER.md) · [Recall tests](https://github.com/leomrocha/engineering-skills/blob/master/tests/test_phase1_recall.py)

## 8. Benchmark data flow

The benchmark runs offline and starts no language model of a provider. The separate command `eng_sk benchmark --levels` makes model calls and keeps its own results in `_local/benchmarks/levels`. Each page value goes back to one saved observation.

```mermaid
flowchart LR
    cases["Case files with expected answers"] --> runner["Benchmark runner"]
    suites["Suites and variants"] --> runner
    runner -->|one process for each attempt| product["Product commands and baselines"]
    product --> output["Saved output"]
    runner -->|time, processor, memory, storage| observations["Observations"]
    output --> scorer["Scorer in its own process"]
    cases --> scorer
    scorer --> observations
    observations --> aggregates["Aggregates and comparisons"]
    stores["Knowledge bases, read only"] --> stats["kb-stats"]
    stats --> local["Local report in _local/benchmarks"]
    aggregates --> local
    aggregates --> projection["Public projection with approved fields"]
    stats --> projection
    projection -->|verification, privacy scan and an explicit export| site["Pages in docs/benchmarks"]
```

The runner measures each attempt. A second process scores the saved output against the case. `--verify` calculates every aggregate and page again from the saved observations. The export step runs only when a person starts it. [Benchmark commands and method](https://github.com/leomrocha/engineering-skills/blob/master/benchmarks/README.md) · [Knowledge base statistics](https://github.com/leomrocha/engineering-skills/blob/master/docs/kb-stats.md) · [Export procedure](https://github.com/leomrocha/engineering-skills/blob/master/docs/benchmarks/publishing.md)
