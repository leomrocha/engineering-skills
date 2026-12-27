# Change impact review for each discipline

Use this procedure when a recorded item changes and earlier work depends on it. A recorded item is a requirement, a drawing, a model, a source edition, a knowledge base record, a decision or a code element. A dependent is an item that has a link to the changed item, directly or through other items.

Method record: `R-SEH-CHANGE-IMPACT`, revision 1, alias `engineering`. Source: NASA Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.2.1.2.4, pp. 133–134. Source statement: "Evaluate a proposed change across related requirements, architecture, operations, interfaces, cost and schedule before the review and approval cycle." Scope of the record: "baselined requirement change impact review". Record `R-SEH-NTRS-DETAIL-MANAGEMENT-6-2-1-2-2`, revision 1, §6.2.1.2.2, states: "Maintain bidirectional traceability as changes to the baseline are managed throughout the product life."

The record states the method for a baselined requirement. This reference applies the same steps to a change in each discipline. That application is an inference of this package. Report it as an inference, with the pin of the record. The project baseline and the project authority select the applicable method.

## Steps of the review


1. **Changed item**

Identify the changed item, its old revision, its new revision and the affected baseline. Record the change request or the event that started the change.


2. **Source of the changed item**

Identify the source of the changed item: the parent requirement, the source edition or the drawing revision. State the source with its revision.


3. **Change method**

Call `select` of `knowledge-search` with the kind, the goal and the scope of the project baseline. Evaluate `R-SEH-CHANGE-IMPACT` with `evaluate` when its scope fits the change. A row with the `match` value `words of goal and scope` is a candidate without an evaluation. When `select` gives no applicable method, call `search_kbs` with the words of the goal. When this search also completes with no applicable method, report "absent method" with both queries. For a search that stops at a limit, report "unresolved" with the limit.


4. **List of dependents**

Build the list from the records that exist:

- For a project with an authorized graph, locate the record with `eng_sk project-inventory`. Check dependencies and dependents with `eng_sk project-impact` in both directions. Use `eng_sk project-graph-trace` with the exact reference to check links to the roadmap and journal. Apply the [code change review](../../software-engineering/SKILL.md#code-change-review) for software. Keep unverified links separate.
- For a recorded decision, run the read-only `review-case` operation of `contracts/package.md`. It reopens a decision when a pinned dependency changes revision.
- For a private record, run `private-impact PRIVATE_FILE` with the access scope and the proposed common snapshot (`kb/RESOURCES.md`).
- For a knowledge base record, call the tool `impact` of `knowledge-search`.
- For an artifact of the discipline, use the tool that the project of the discipline provides, for example a reference list of a model or a trace table of requirements.

Record the query, its arguments and the state of its reply for each list.


5. **Revision of each list source**

State the revision of each source of the list: the snapshot, the search index file, the model revision, the index of a code search tool or the commit. Mark each list whose source revision precedes the new revision of the changed item. State both revisions. Such a list can omit a dependent that the change added.


6. **Support of each link**

State for each link of a path the record that supports the link: a stored link with its relation name, a trace record, a model reference, a compiler output or a file read at a line. A link with no supporting record gives a candidate only.


7. **Possible dependents**

Label each listed item "possible dependent". Keep the label until a check of the discipline confirms an effect on the item. The check names its method, its inputs and its result.


8. **Limits of each traversal**

State each limit that stopped a traversal: the depth, the count of records, the count of links, the time or a missing access. Report a list with a stop at a limit as incomplete, with the limit and the items that the traversal did not read.


9. **Handoff to the decision owner**

Send the assessed change to the decision owner: the changed item with both revisions, the method pin or "absent method", each list with its source revision and its limits, the possible dependents, and the confirmed dependents with their checks. The decision owner decides the disposition of the change. `R-SEH-CHANGE-IMPACT`, step `review_authority`: "Identify the authority for disposition."

## Limits of this procedure

- This procedure marks no change approved. `R-SEH-CHANGE-IMPACT` states: "Do not mark the baseline change approved."
- This procedure redoes no stored result. The owner of a result requests a new run.
- This procedure keeps each previous result with the revision of its inputs. A new result gets its own record with the new input revisions.
- Unaffected work keeps its pins and its results.

## Examples for three disciplines


1. **Bore diameter change in mechanical engineering**

- Changed item: the bore diameter of a part, drawing revision B to drawing revision C. The outside envelope of the part stays equal. The part has two occurrences in one assembly. Affected baseline: the design baseline of the assembly.
- Source of the changed item: the interface requirement of the fit, with its revision.
- Change method: `select` for the project baseline. `R-SEH-CHANGE-IMPACT` applies when the change touches a baselined requirement. In the other case, report "absent method" with the query.
- List of dependents: the reference list of the assembly model gives both occurrences of the part. `review-case` reopens each fit decision that pins drawing revision B.
- Revision of each list source: the revision of the assembly model that produced the reference list. Mark the list when that revision precedes drawing revision C.
- Support of each link: each occurrence has a stored model reference to the part. Each fit check names the bore in its inputs.
- Possible dependents: the fit checks of both occurrences. Expected result: require a geometry check before reporting a fit result.
- Limits of each traversal: a subassembly that the reference list did not open.
- Handoff to the decision owner: the owner of the assembly design receives the assessed change.


2. **Superseded standard edition in knowledge base curation**

- Changed item: a source edition of a standard. A successor edition supersedes it. Affected baseline: the knowledge base snapshot that cites the old edition.
- Source of the changed item: the publisher record of each edition, with the issuer revision.
- Change method: the step "New editions" of `knowledge-curation`.
- List of dependents: `compare-editions OLD NEW` gives the removed and changed passages and the list `affected`. Use `old_passages` for each removed or changed locator. Run `impact` on each passage and affected fact. Query `media-source-passage` for the passage and `media-source-statement` for its statement. Combine media by identity and record missing sources. `private-impact` with the proposed common snapshot lists the private decisions.
- Revision of each list source: the snapshot and the search index file of the alias.
- Support of each link: the link name in the `path` of each dependent, for example `source-statement` or `asserted-passage`.
- Possible dependents: each statement, passage, fact, resource and media record of the `impact` reply, and each record of the list `affected`.
- Limits of each traversal: `outcome: incomplete` with its `reasons`. Continue the same `request` with `page.next_offset` and `page.snapshot` while `page.has_more` holds. Restart after a snapshot change. A traversal cap limits the known count even on the last page.
- Handoff to the decision owner: the knowledge base owner receives the assessed change. The old records keep their validity dates.


3. **Function signature change in software engineering**

- Changed item: the signature of one function, commit X to commit Y. Affected baseline: the released software baseline.
- Source of the changed item: the interface specification or the requirement that defines the signature, with its revision.
- Change method: `select` for the project baseline. For a project that adopts ECSS-E-ST-40C Rev.1, evaluate `R-SW-MAINTENANCE-IMPACT`, revision 1. Source: ECSS-E-ST-40C Rev.1, 5.10.3.1(a), printed p. 85. Source statement: "During maintenance, assess a proposed change against the organization, the existing system and its interfacing systems."
- List of dependents: the code search tool of the project lists each use of the changed name. `review-case` reopens each decision that pins commit X.
- Revision of each list source: the commit of the repository, the state of the working tree and the revision of the search index. Mark the list when that revision precedes commit Y.
- Support of each link: a name match gives a candidate. A read of the file text at a line, or the output of a compiler or a type checker, supports the link.
- Possible dependents: each caller until a read of its file confirms the call with path, line and commit.
- Limits of each traversal: each repository outside the search scope, and each call through a name that the search did not match.
- Handoff to the decision owner: the owner of the interface receives the assessed change.
