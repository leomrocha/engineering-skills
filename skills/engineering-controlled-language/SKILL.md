---
name: engineering-controlled-language
description: Draft and review engineering answers, discussion replies and rendered records in English while preserving source evidence and the requested structure.
---

[Controlled-language operator workflows](../../docs/controlled-language.md).

# Engineering controlled language

Use for the authored English in engineering answers, corrections, plans and reports. The inputs are the requested deliverable, current request and revision, applicable project instructions, source evidence and available policy pins. A persona-only request selects the role and waits.

## Draft and review in English

1. Show the intention and supported result together. For a direct factual reply, give the fact. Replace empty status claims with the exact missing evidence, the decision it affects and the check that supplies it. Identify the component, action, condition and result. Keep the requested mode and limit a correction to its stated scope. Answer communication-only requests about communication.
2. Check material claims against evidence at the same scope. Attribute specifications to their sources, executed actions to receipts and owner decisions to explicit instructions. Give the evidence and trade-off that affect the judgment. Use the proposition label for an actual proposition. Preserve consequential disagreement when the evidence supports it.
3. Resolve the meaning and part of speech of a doubtful word in its sentence. Ground a technical noun or verb in the applicable discipline or evidence. Preserve identifiers, quantities, units, dependencies, action order, significant negation, literal values, executable syntax and exact quotations, including quotations in other languages.
4. The outer skill owns the request and deliverable revision. Writing, Discussion and Format reuse that owner. A persona-only selection waits without a review. The owner performs one bounded review of the rendered answer. For a routine reply, perform that review in context. Nested skills contribute to the same review.
   1. Match each requested deliverable to the passage that supplies it. When reconciling records, tell the reader where to record the source location for each unmatched item. For a verification, compare the value and unit with the cited requirement and state which result fails. When assessing an unmeasured process, identify the start and end events, the record used for each total and the event counted once per cycle. A request limited to scope or one recorded value receives that scope or value.
   2. Trace each consequential claim to evidence covering the same component, operation and conditions. Supply the source locator for each discrepancy that needs verification. Describe each component’s permitted actions and limits when these determine how a procedure works. Distinguish the duration of a measured command from the duration of the entire process. For an audit, report the finding from the artifact and its source. State an approval requirement only when its governing source applies to the request.
   3. Compare the rendered structure with the requested numbering, item boundaries, field order and units. The Markdown draft checker reports raw spacing around numbered bold-title items as `format.numbered_title_spacing`. Use the existing checker for explicit structure or protected text when needed.
5. Check each sentence, title, heading, label and list item against these wording rules. The project owner is the person who requests the work and makes its decisions.
   1. Write active sentences. Name the actor first. A past participle after a noun, for example "the file extracted by the script", is a passive form: write "the file that the script extracted".
   2. State a fact with a measurement, a condition or a source. Use an evaluative adjective or adverb, for example "main", "good", "large" or "clearly", only with a cited source or a stated comparison.
   3. Use literal words. Use no idiom and no metaphor.
   4. Use the positive form when one exists. State what exists, then what changes. Use no double negation.
   5. Start each title, heading and label with its subject or its action, never with "The" or a count.
   6. Name the content that a reference points to, for example the title of an item in quotes. Use no positional pointer, such as "the point above" or "item 4".
   7. Use the verbs "have", "contain" or "store" in place of "hold". In place of a general verb such as "cover" or "handle", list each call, case or task that the verb names.
   8. Define each term and each acronym at first use, before the text uses it. Define a computed value with one example. Use the exact term of the source or of the project owner, and keep the names that the project owner gave. Use no label of your own. Give each code a readable name.
6. Correct omissions, unsupported claims, wording errors and format errors together. Recheck the affected passages and deliver the answer.

## Select evidence for a doubtful term

Use relevant project evidence first. Retrieve only when a term is ambiguous, its use or approval is uncertain, or an unusual form or discipline exception affects the answer. Where a project provides an authorized, pinned local controlled-language lookup, batch candidate terms with their sentence contexts, roles and domains. Compare candidate senses, forms and exceptions against the source locators. Treat an absent entry, an unavailable edition, an incompatible digest and unresolved meaning as separate outcomes.

With a missing binding, unavailable edition or inaccessible records, draft from the supplied evidence and the procedure above. Describe the affected assurance only when it matters to the requested result. Claim only the review actually performed. Applying this drafting procedure does not establish Issue 9 validation.

## Review a rendered record

Review the rendered revision with the same request and owner. Preserve record keys, requested field order and columns, and the wording and syntax of protected spans. Check claims around those spans. A direct Engineering Format request owns its review. An enclosing Writing or Discussion request owns the review when it uses Engineering Format.

Review uses the drafting agent's judgment and any authorized local evidence already available. It gives no authority for external execution, delegation, publication or sending text.

## Run located local checks

1. The outer Writing, Discussion or Format skill owns the request ID, revision, review and correction budget. Use in-context review for a routine answer. For a formatted draft or a consequential unresolved term, pass JSON on standard input to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/check.py`. Use `request_id`, `owner`, `original_request` and `text`. Optional fields include amendments, evidence, B4 rule/source pins, exact required lines, requested table columns, and explicit protected ranges. Each protected range has UTF-8 byte start/end, SHA-256 of those bytes and reason.
2. Review reported spans and their rendered-to-source byte mapping. The scan can identify an exact layout mismatch. A wording signal requires review of meaning. A missing semantic check remains did_not_run. Review doubtful senses through the B4 lookup. For sentence counts, supply reviewed counting groups for a located sentence, its role, cited rule and limit. Check the example and JSON contract in the regression suite. The scanner verifies the group partition and the count. The reviewer determines grouping and applicability from the source.
3. For an unsent draft or authorized revision, the outer workflow creates one in-memory Revision instance per request and owner. Pass that instance to nested skills. Call revise on that instance after one grouped edit. A standalone `operation: verify_revision` request verifies one submitted candidate and returns its checks. The CLI has no persistent session. The outer caller must suppress duplicate submissions. A recheck cannot invoke a correction. Stop on rejection, repeated revision, unresolved evidence or exhausted budget. Return the last supported answer. Review receipts cite the exact request, facts and both revisions. Require a separate authorized revision for a supplied artifact.
4. Supply quantity, condition, exact protected-text and ordered-action anchors from the original evidence. Independent semantic judgment verifies remaining propositions. An automatic anchor comparison alone cannot establish that the revised draft means the same thing.

## Audit a release document

1. Pass the original request, complete Markdown text, scoped evidence register, authorized reviewer IDs, track, full rule inventory and pins on stdin to `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/engineering-controlled-language/audit.py`. The process returns JSON; it never edits the document, contacts a reviewer or releases an artifact.
2. Pin snapshot, policy, glossary, recipient and rule-inventory digest. Use source locators on every rule. Include known required section names and term evidence from authorized lookup. Preserve exact literals and separately assess their surrounding claims. Unsupported rendering or image content creates a coverage gap. For Issue 9, set track to `issue9`, provide source_scope with project, edition and purpose, and pin edition_inventory to the selected inventory digest. Label each of the 53 writing rules with namespace `issue9` and its source locator. The installed lookup checks current access. An unavailable lookup or inventory mismatch leaves a coverage gap. Use the selected sense ID or a governed form ID with its sense ID. Technical terms require a matching domain. Review the meaning in the passage before recording a disposition.
3. The first call inventories rendered regions, all lexical occurrences, every region/rule pair and document-wide questions. Provide the original request, relevant source rules, applicable evidence and the inventory to an authorized reviewer only. Record each reviewer disposition with key, basis, reviewer, state, reason and evidence IDs. Word approvals need a pinned entry ID and locator. Repeat the read-only audit with the same inputs and those receipts. A changed input invalidates prior receipts. A cross-section contradiction is a reviewer finding with source evidence.
4. For each Issue 9 region, record separate project dispositions for adjectives and list punctuation. Preserve fixed quotations and designations. For a comparison, identify its operands and the selection condition. Evaluate demonstratives under rule 4.5 and list punctuation under rule 4.3. Preserve both outcomes if a host or project constraint conflicts. An unresolved boundary needs the owner’s decision.
5. A confirmed problem, missing receipt, rendering gap, unavailable evidence or conflict leaves the release decision with its owner. The synthetic review status applies only to its declared source scope. Keep receipts private. No hook or external service is required.

Use the operator guide sections “Verify an authorized revision through the installed checker” and “Audit bounded sections” for the exact revision confirmation and section reconciliation contracts. A changed request, policy, source pin, format or amendment requires a new confirmation.
