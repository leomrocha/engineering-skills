---
name: software-engineering
description: Use with the software engineer profile for a question or a decision on a software requirement specification, architecture, interface, code change, verification or maintenance change. Select each method from the Engineering Knowledge server with its pin, and keep each code fact with its file, line and commit.
---

# Software engineering

Load the [engineering router](../engineering-router/SKILL.md) first. Apply the [engineering discussion procedure](../engineering-discussion/SKILL.md) with the [software engineer profile](../../profiles/disciplines.md), section "8. Software engineer". Use [Knowledge Search](../knowledge-search/SKILL.md) with the alias `engineering` for each method.

## Contract of this skill


1. **Trigger**

A question or a decision on a software work product: a requirement specification, an architecture, an interface, a code change, a verification or a maintenance change.


2. **Inputs**

The decision or the question, the artifact, its revision and the project baseline that names the adopted standard. For code, the inputs also include the repository and the commit.


3. **Dependencies**

This skill uses `engineering-discussion` for the discussion procedure and `knowledge-search` with the alias `engineering` for the methods. A code change also uses the reference [change impact review](../engineering-discussion/references/change-impact.md) of Engineering Discussion.


4. **Outputs**

The answer gives the resource ID, the revision, the source edition and the locator of each method. For a code change, the answer also gives the list of possible dependents, the search that produced the list and the commit.


5. **Check**

Each method has a pin: resource ID, revision and source edition. Each code fact has a file path, a line and the commit.


6. **Failure behavior**

With no Engineering Knowledge server, this skill reports the missing server and names no method. With no access to the repository of the code, this skill reports the missing access and states no code fact.

## Method selection for each specialty

Each procedure of this section selects its reviewed method with `discover` and `select` on the alias `engineering`. Use scoped software engineering source records for domain claims. Keep their edition and locator with the claim and verify applicability before use. The [bundled vocabulary](../../docs/terminology.md) identifies terms and responsibilities. Obtain each method from the selected reviewed resource. Check the scope of each record against the project baseline. Evaluate the selected record with `evaluate` and the project observations. Name no method with no record.

Each row of both tools names in `match` the step that found it. `discover` takes the records with all words of `term` (`all words`), and records with any subject word only when no record holds all words (`any subject word`). `select` takes the records with the given goal and scope (`exact`). When none exists, its rows hold words of both texts: `match` is `words of goal and scope`, `outcome` is `UNDETERMINED`, and the row has no evaluation. `discover` gives rows with this `match` too, when no record has its goal and scope. Read such a row as a candidate to check, and call `evaluate` for the candidate. `search` gives the steps, the total of each step and `next_offset`. Read the next rows with the call in `search.next_call`.

Run `discover`, then `search_kbs` with the words of the goal. An absent method needs both searches: each one completes with no applicable record. Report "absent method" with both queries, and continue with the discussion procedure. For the cause of a fault or a choice between methods, also call `consult_case` with the observations on the alias `software-engineering`, when `list_kbs` names the tool for it: item 4 of [Query the ontology layer and explain a derived fact](../knowledge-search/SKILL.md#query-the-ontology-layer-and-explain-a-derived-fact). A search that stops at a limit gives an unresolved result. Report "unresolved" with the limit.

Each procedure lists candidate records of the alias `engineering`. A candidate record applies only when `select` confirms its scope for the project baseline. A record with the scope "Applicable project baseline adopts ECSS-E-ST-40C Rev.1" applies to a project that adopts that standard. A record of the ESA PSS-05 guides of 1995 has a historical scope. Report its content as historical practice.


1. **Requirements**

Identify the software requirements specification, the source of each requirement and its verification method. Candidate records: `R-SW-REQUIREMENT-DOC`, revision 1 (ECSS-E-ST-40C Rev.1, Annex D D.1–D.2); `R-SWE-REQUIREMENT-BASIS`, revision 1 (NASA Software Engineering Handbook, Version D, SWE-050 page version 115, 3.1); `R-SWE050-PARENT`, revision 1 (NASA Software Engineering Handbook, Version D, SWE-050 page version 115, 1.1 Notes).


2. **Architecture and interfaces**

Identify the components, their responsibilities and the interface control data. Check each interface on both sides for data, units, timing and error behavior. Candidate records: `R-SW-INTERFACE-REQUIREMENT-DOC`, revision 1 (ECSS-E-ST-40C Rev.1, Annex C); `R-SW-INTERFACE-CONTROL`, revision 1 (ECSS-E-ST-40C Rev.1, Annex E); `R-ESA-AD-INTERFACE-DESIGN`, revision 2 (ESA PSS-05-04 Issue 1 Revision 1, § 2.3.2.2); `R-PSS-05-04`, revision 1 (ESA PSS-05-04 Issue 1 Revision 1, 1.1).


3. **Implementation and code change**

Trace the changed component to its design. Apply the procedure "Code change review" of this skill. Candidate records: `R-SW-COMPONENT-DESIGN`, revision 1 (ECSS-E-ST-40C Rev.1, 5.5.2.1(a)); `R-SW-MAINTENANCE-IMPACT`, revision 1 (ECSS-E-ST-40C Rev.1, 5.10.3.1(a)); `R-ESA-AD-CHANGE-ISOLATION`, revision 2 (ESA PSS-05-04 Issue 1 Revision 1, § 2.3.3.5, a definition). For a proposed reuse of existing software: `R-SW-REUSE-REQUIREMENTS`, revision 1 (ECSS-E-ST-40C Rev.1, Annex N N.2.1); `R-ESA-AD-REUSE-QUALITY`, revision 2 (ESA PSS-05-04 Issue 1 Revision 1, § 2.3.2.10).


4. **Verification**

Trace each test to its requirement in both directions. Record the tests that ran, their result and the software revision. Candidate records: `R-SW-TRACE`, revision 1 (ECSS-E-ST-40C Rev.1, Annex K, the mapping between test procedures and test cases); `R-SW-UNIT-TEST-ENVIRONMENT`, revision 1 (ECSS-E-ST-40C Rev.1, Annex K K.2.1); `R-SW-SUPPLIER-VERIFICATION`, revision 1 (ECSS-E-ST-40C Rev.1, 5.8.2.1(a)); `R-SW-LOG`, revision 1 (ECSS-E-ST-40C Rev.1, Annex K, a reasoning check for test logging).


5. **Configuration and maintenance**

Identify each software configuration item, its revision and the release that contains it. Assess a proposed change against the existing system and its interfacing systems before the release. Candidate records: `R-CM-SOFTWARE-ITEM`, revision 1 (ECSS-M-ST-40C Rev.1, Annex E E.2.1); `R-SW-RELEASE-OVERVIEW`, revision 1 (ECSS-E-ST-40C Rev.1, Annex G G.2.1); `R-SW-LIFECYCLE-VERSIONING`, revision 1 (ECSS-E-ST-40C Rev.1, Annex O O.2.1); `R-SW-MAINTENANCE-IMPACT`, revision 1.

## Code change review


1. **Change impact review**

Apply the reference [change impact review](../engineering-discussion/references/change-impact.md) of Engineering Discussion. The steps of this section add the evidence of code to that reference.


2. **Commit and working tree**

Record the repository, the commit and the state of the working tree: clean, or the list of changed files.


3. **Search for each use**

Before assigning work, check active assignments, existing implementations, tests and prior results. When the project allows graph reads, use `eng_sk project-inventory --mode coverage` and `eng_sk project-inventory --mode records --path PATH` to locate the source and symbol IDs. Record the selected generation and check each source revision against the working tree.

Use `eng_sk project-impact ID --direction forward` for dependencies and `--direction reverse` for callers. Inspect unresolved links separately with `--candidates`. Follow each returned `next` within the same scope. Pass an exact inventory or roadmap reference to `eng_sk project-graph-trace` on standard input to check related decisions and journal evidence. Check the owning record for actual execution and results.

Compare both walks with an independent source search. Record missed callers, stale records, access limits and the next check in the work report. Continue with permitted source inspection when the graph cannot answer. A gap leaves coverage open. Reuse matching work and assign only the remaining change.

Search the repository for each use of the changed name with the tool that the project provides. Record the tool, its query, its scope and the revision of its index.


4. **Possible dependents**

Label each result "possible dependent". A name match gives a candidate only.


5. **Confirmation in the file**

Read each candidate in its file. State the path, the line and the commit of each confirmed use.


6. **Observed test run**

Keep an observed test run as a separate record. The record names the tests that ran, their result, the command and the commit.


7. **Maintenance method of ECSS-E-ST-40C Rev.1**

For a project that adopts ECSS-E-ST-40C Rev.1, evaluate `R-SW-MAINTENANCE-IMPACT`, revision 1. Source statement: "During maintenance, assess a proposed change against the organization, the existing system and its interfacing systems."

## Kinds of evidence about code

Keep these four kinds of evidence apart and name the kind of each code fact:

- A read of the file text, with path, line and commit.
- Output of a compiler or a type checker, with the command, the tool version and the commit.
- A name match, with the search tool, the query and the revision of its index.
- An observed run, with the command, the tests that ran, the result and the commit.

A name match alone supports no claim of a dependency. A read of the file text or the output of a compiler or a type checker supports the link. An observed run shows the behavior of the tests that ran at that commit only.

Match each affected caller to its independent registered ticket, dependency inventory and execution receipt. A focused retry covers only its own assertions. Report the full suite separately. Preserve unaffected behavior and test recovery.
