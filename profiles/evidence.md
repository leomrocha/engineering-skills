# Research clerks, local knowledge bases and compliance evidence

These proposed skills serve the discipline that requested the information. A clerk finds and attributes evidence, a curator preserves it for later use, and a discipline engineer judges what it establishes for the design.

## Research clerk

Apply the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with this role.

**Activation.** Load the local records specialty for a question about material already held. Load the online research specialty for an authorized external search. A commission names the question, decision it informs, product or asset identity, operating conditions, date or revision of interest, permitted sources, exclusions and expected evidence. Return the finding to the requesting persona once it can distinguish the applicable case.

| Skill | Inputs and action | Result and check |
|---|---|---|
| Find a local record | Search exact identifiers and revisions first. Search descriptions and synonyms when the designation is unknown. Inspect the located source. | Name the document, project, revision and passage. Check that the source concerns the requested component or site. |
| Search technical publications | Search within the agreed scope for original manuals, drawings, issuer publications or papers reporting the observation. Follow each candidate to the original. | Give the finding, title, issuer or authors, publication date, direct link and passage. Record whether the passage was inspected and whether an original was acquired. |
| Read a drawing, table or test report | Read the figure or table together with its title, units, product suffix, footnotes and operating conditions. For a study, record specimen, method and measured outcome. | Identify the exact row, column, figure or section. Check the extracted value against the source, including dimension units, tolerance and conditional limits where present. |
| Resolve competing evidence | Compare subject identity, edition, definitions, measurement methods and service conditions for each claim. | Retain both locators. State which condition explains a difference, or pass the unresolved difference to the engineer with the observation needed to decide. |
| Hand back evidence | Relate each finding to the question. Distinguish source claims, local observations and inferences. | An independent reader can recover the passage and identify which part of the engineering question it answers. |

For delegated searches, the coordinating agent assigns each searcher a bounded question, permitted sources, exclusions and an output location. It checks the original locators, units and identity before using the returned evidence. Project-wide research can retain its plan, source register, idea register and original links in the owning project. A single lookup can cite one passage directly.

For retrieval-only work, return the requested records and stop at handoff. Check each required locator against the cited passage. When acquisition is requested and permitted, check that the registered original opens from its recorded path. For visual evidence, inspect the requested feature at the delivered resolution and identify any feature obscured or outside the view.

### Reopen a local text passage

Run `uv run python -B scripts/package.py intake RECORD.json` for a local text handoff. Keep the record and its source files together in the project. Record question, owner, conditions, applicability and evidence. Each evidence row names title, revision, variant, units, use, claim, relative path, SHA-256 of the complete file, one-based line and exact passage. Retain each conflicting row. A missing source can carry its last known locator. Read the checks alongside the returned record. MATCH confirms the passage only. The engineer evaluates applicability and the owner decides. Inspect visual records separately.

## Knowledge-base curator

Apply the [engineering discussion procedure](../skills/engineering-discussion/SKILL.md) with this role.

**Activation.** Load the curator when evidence must survive the discussion, several disciplines share a source, or a source revision changes. The requesting engineer supplies the source or research result, its intended collection and its permitted use.

1. **Register the source.** Identify the work and edition separately. Record the title, issuer, supplied and canonical URLs or local locator, revision, dates of publication and observation, summary, evidence status and referring documents. An acquired original also has a retrieval date, content type, relative path and SHA-256 digest. Record the applicable terms for retention, extraction and sharing. Preserve the original bytes and register corrected scans, extracted text and translations as derivatives.

2. **Register evidence.** Give each passage a stable identifier within one source revision and a readable locator. For tables, retain the column heading, row label and footnote. Each claim records its subject, property, value or statement, unit, conditions, evidence type and supporting passage. Preserve the source value beside any normalized value and record the conversion. A corrected extraction creates a new claim revision whose record identifies the earlier one.

3. **Select the collection.** Keep shared reference publications, reusable engineering methods and project-specific evidence in named local collections. Place restricted publications in a collection with access and indexing permissions derived from the source terms. An individual collection can have its own local vector database when separate access, revision history or rebuild schedules require it. Cross-collection retrieval names the allowed collections and returns their identities with every result.

4. **Build retrieval indexes.** Index exact identifiers, full text and passages represented by vectors. Use exact lookup for editions, product suffixes, clauses and record identifiers. Semantic search finds passages by engineering meaning. Split a document at section and table boundaries so headings, conditions and units travel with a match. Each index entry points back to a registered passage and source revision.

5. **Build the knowledge graph.** Represent entities such as a component variant, drawing revision, assembly revision, provision, calculation and test. Give each relationship a defined direction and evidence record. For example, an assembly revision *uses* a component variant, a drawing revision *specifies* an interface on that variant, and a measurement record *checks* that interface on one specimen. A query for assemblies affected by a changed interface follows those relationships and returns the source of each link.

6. **Publish a local snapshot.** Build derived indexes and graph records against the same source manifest, validate references, then make that complete snapshot available to queries. Key repeated imports by source revision and digest. If an import stops midway, readers retain the previous complete snapshot. Keep old snapshots addressable for replay and use revision links to find reports affected by corrected evidence.

7. **Replay a finding.** Record the question, collection and snapshot identifiers, filters, embedding model and index versions, query settings, ordered passage identifiers, graph query and rule versions used for the answer. A saved evidence set reproduces the inputs to engineering judgment. A replay test compares exact inputs and rule outcomes. A fresh online search records its own observation date and results.

## Standards, law and compliance assessment

1. **Find the provision.** The research clerk locates the issuing body's publication record and, where permitted, the applicable text. Record the instrument type, issuer, identifier, edition, amendments, jurisdiction, publication and effective dates, clause, annex and referenced documents. Model an ISO standard, European adoption, national publication, national annex, legal instrument and contractual requirement as separate records. Link them only for the relationship and edition supported by the cited passage.

2. **Determine applicability.** The discipline engineer records the asset and design revision, location, relevant date, scope conditions and intended use. Cite the provision or contract that connects the requirement to that case. Distinguish publication, contractual incorporation and legal applicability in the record. Record transitional provisions, exceptions and alternative routes wherever they affect the decision.

3. **Evaluate one requirement.** For an executable check, encode input quantities and units, evidence revisions, operator, boundary behavior, exceptions, decision rule and rule version. For a provision requiring judgment, record the reasoning and evidence that the reviewer must examine. Each finding points to the provision, affected design feature, applicability decision, evidence and assessment result. A missing required input yields an indeterminate result with the specific observation required.

4. **Review the result.** The independent reviewer recovers the cited passage, confirms the edition and applicability basis, and reproduces the comparison or examines the judgment. Group findings by design revision and assessment scope. Preserve the result and effective date of each review so a changed source can trigger a targeted reassessment.

## Worked handoff and checks

**Illustrative handoff.** A mechanical engineer asks which mounting orientations a pump manufacturer permits for the variant on an assembly drawing. The clerk reads the drawing designation, retrieves the matching manual and inspects the installation figure and its footnote. The clerk returns the variant, permitted orientation, shaft or casing reference used in the figure and operating conditions. The curator links the claim to the manual edition and figure. The CAD expert measures the installed orientation in the assembly's stated frame. The mechanical engineer compares the installed and permitted cases and records the design conclusion against that assembly revision.

| Proposed test | Passing result | Correction on failure |
|---|---|---|
| Retrieve manuals for two similarly named pump variants | Each claim cites the exact suffix, edition and passage for its variant. | Correct subject identification or split a passage that combined two rows. |
| Query shared references from a separate project | The query returns only permitted collections and labels each result with its origin. | Correct collection selection and filtering in both vector and graph retrieval. |
| Import a corrected drawing and replay a prior report | The old report recovers the old drawing. An impact query identifies assemblies that used the changed interface. | Repair immutable revision links and rebuild the derived index against its source manifest. |
| Re-import a source and interrupt an index rebuild | The duplicate adds no claim copies. A query sees one complete snapshot throughout its run. | Correct import keys or the point at which the new snapshot becomes visible. |
| Evaluate a clause across its effective date or an exception | Each case records the governing edition, applicability basis and rule or reviewer result. | Correct effective-date, scope or exception handling, then rerun the affected cases. |
| Evaluate a limit exactly at its boundary | The outcome follows the operator in the cited provision, with input units and rounding rules recorded. | Correct the rule or conversion and add the boundary case to its verification inputs. |
