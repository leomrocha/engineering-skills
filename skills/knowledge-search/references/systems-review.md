# Independent systems review

1. Select `independent-technical-reviewer`. Establish the claim, system configuration, adopted source edition and decision owner in discussion. For authorized local retrieval, use the same profile with `--mode local-retrieval`. Use `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/resources.py --db "$PROJECT_ROOT/RUNTIME_PATH/kb/engineering/engineering.sqlite3" discover`, `get` and `evaluate` with the pinned snapshot `systems-reviews-02`. `RUNTIME_PATH` is the value `runtime_path` of `.engineering-skills/binding.json`. The reviewer reports discrepancies to the owner.

2. For the adopted ECSS-E-ST-40C Rev.1 software memory budget, supply free bytes, positive total bytes, the dimensionless reported margin and the declared byte rounding allowance to `R-ECSS-SW-MEMORY-MARGIN`. The margin is free size divided by total size. Identify the unit, quantity and convention before comparing another budget. For processing-unit load, use the customer/supplier method agreement record.

3. For an adopted ECSS-E-ST-10-02C Rev.1 test, use `R-ECSS-TEST-REPORT-TASK`. Compare the planned task identifier with the reported task identifier. Check submission against the customer-agreed period. A timely report for a different task still leaves the planned task unresolved. Return the two IDs, edition, locator and affected task to the verification owner.

4. State the publication’s authority beside the finding. The ECSS verification handbook illustrates re-verification practice. NASA NPR 7123.1D specifies the applicable Appendix F product baseline approval route. Check issuer, edition, adoption and applicability before using either. The MIT assignment describes student submissions. The ISO/IEC/IEEE 15288:2023 public record supports edition and scope lookup only. A clause-level decision requires an authorized clause and project applicability.

5. Keep private inputs with the project owner. When authorized, record a PROJECT decision in the separate private database with the resource ID, revision and snapshot. Return the public citation and the unresolved input needed for review. A passing field comparison grants no approval for a design, release or external action.

## Check source lineage before treating agreement as corroboration

1. Use the pinned reference record `L-NASA-representations` for the NASA handbook. Match the PDF digest and locator. The accessible publisher and NTRS PDFs count as one edition.

2. Use `L-ESA-PSS-lineage` to distinguish two ESA guide titles in the BSSC series. Record the common publishing lineage. Use `L-source-trace-NASA-ECSS` to identify the exact proposition on which two separately issued publications agree. Keep their scopes, governing authority and uncertainty about independent derivation.

3. A reference with no executable check supports discovery. For an engineering finding, select the applicable versioned procedure and supply the project observations. For example, a mechanical engineer can replay the NIST mass uncertainty example; a civil engineer can reconcile a corrected bridge inspection event; an independent reviewer can reproduce a published RFC instance-reference example. Return the source locator and scope for each result. Keep private observations outside the common database.

For MCO Phase II checklist replay, pin the resource revision and the source locator separately. Revision 2 of `R-MCO2-VALIDATE` corrects its locator to §6, p. 45. Historical revision 1 retains the erroneous §5 locator. Report the correction beside a historical replay.

For a paired-observation diagnostic, use `R-SPEC-25-SCATTER` with the paired records and units on both axes. The plot can show an association. A causal claim needs separate evidence.

## Review a historical ESA phase handoff

1. Confirm that the project adopted the historical practice. Pin `esa-07`, the guide edition, resource revision, and official ESA PDF representation. Where either March 1995 guide repeats an identified mandatory practice, trace its authority to PSS-05-0 and retain the original practice identifier.

2. During software requirements definition (SR), use the system test plan section SVVP/ST. During architectural design (AD), use the integration test plan section SVVP/IT. Check the scope, approach, resources and software requirements document verification reference. Request missing evidence before reporting the handoff ready.

3. For next-phase plans, distinguish the preparation phase from the target phase. PSS-05-04 §2.6, printed p. 30, describes the project management plan as being for AD beside the label SPMP/DD. The surrounding paragraph and §6.2 identify DD as the target. Report the discrepancy beside the selected interpretation. The integration test plan and the four DD management plans are separate deliverables.

For a NASA requirement containing a provisional value, follow the encoded Appendix C checklist. Return the estimate basis, responsible owner, closure action and target date. At the next product layer identify its stakeholders and confirm the agreed expectation baseline before using it as a design input.

For ESA phase concepts, read the indexed explanation first. A concept supplies context. Select a separately applicable procedure when the question requires a decision. To inspect the original PDF, call `source` with the resource revision and snapshot. Match `original_url` to the exact URL in `citation.representations` and use that row’s SHA-256 and page locator. A different copy of the same edition can have different page numbering.

For historical ESA equations, use the formula and scope pinned to the prose. PSS-05-03 §2.4.12 uses MTBF/(MTBF + MTTR) with both inputs in hours. PSS-05-04 Table 2.3.3.2 uses edges − nodes + 2 for a single connected component. Its printed single-path example uses +1 in the arithmetic, inconsistent with its reported result. Report that discrepancy alongside a replay. An Appendix C practice crosswalk identifies the parent-standard practice and its conditions. A project compliance decision requires separate evidence and applicable authority.

For NASA/SP-2016-6105 Rev 2 in the NTRS PDF, resolve §§6.4.1.2.5 and 6.4.1.2.6 by both printed page and subject. Page 165 and page 174 reuse these numbers. Select the p. 174 passage for the configuration audit or configuration record. When replaying the handbook’s cost illustration, distinguish 15% spent from 75% committed. Label both as example shares and record the example budget.

For a historical ESA phase gate, identify the phase before asking for evidence. In SR, record the review meeting’s explicit decision and the basis for carrying a residual action. In AD, check the agreed disposition of all review item discrepancies and the explicit next-phase decision. Keep both the evidence and the phase-specific source locator in the handoff.

For a NASA process diagram, use the pinned figure record. Follow its versioned `uses` and `produces` links to the named input and output, then cite those section locators separately from the figure. Replay an earlier figure revision with its own snapshot. Before applying the handbook, check the applicable directive and Center instructions.

## Review the 53 Appendix C.4 questions

Run `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" skills/knowledge-search/c4_review.py --db "$PROJECT_ROOT/RUNTIME_PATH/kb/engineering/engineering.sqlite3"` from the installation. Send JSON on stdin with the chosen snapshot and observations keyed by checklist item ID. For example:

```json
{"snapshot":"nasa-tolerance-22","items":{"c4-q01":{"facts":{"ambiguity":"criterion met"},"evidence":"Reviewer examined fixture requirement R-9, revision B."},"c4-q02":{"reason":"This scoped review covers ambiguity only."}}}
```

Read every numbered output in order. The selected observations receive a scoped outcome and source locator. An explicit reason records a contextual skip. An omitted observation remains UNKNOWN. Do not infer project acceptance from the count of passing items. For an outline route, select the Appendix I entry matching the product boundary, purpose and method.

For ESA paragraph lookup, search a concept using keyword retrieval with publisher ESA. Open the paragraph’s source locator, retain the official PDF URL and SHA-256, and follow its typed link to the primary resource. Review that resource’s scope before using it to make a decision.

For a paragraph-level question, search by text and publisher. Report the linked PDF representation, its digest, the PDF and printed pages, and the layout-line ranges returned for that paragraph. Preserve disjoint ranges. Follow a versioned related resource only for its stated decision and evidence fields. Record missing observations before handing the decision to its owner. A historical glossary entry establishes the term’s meaning in that guide. For mismatched historical page labels, give the original resource revision and its original locator beside the corrected revision’s physical PDF page.

For NASA Appendix G, keep the scoped readiness example separate from a project’s technology maturity assessment. For Appendix J, evaluate the planned margin or review activity only when the project meets its stated condition. A passage explains the example or plan; the linked field check can report missing project evidence.

### Civil documentation review

For an ITS requirement, record the planned verification method at authoring. Ask a reviewer whether the wording permits verification. For a populated trace, ask who checked the relationship and which stakeholder confirmed coverage of the need. Keep a missing assessment open. Cite FHWA §3.3.6, Document Requirements or Table 5, as appropriate.

For an omitted NBI inspection equipment field, check the event's equipment record under B.IE.12. For an IAEA GSR Part 2 document revision, compare the initial and revision approval levels under Requirement 8, paragraph 4.18. Record the scope of each finding. Bridge condition, management-system effectiveness and authorization of a real action each require separate evidence.

### Workmanship records and management practices

For the NASA §18.2.5 harness documentation check, compare the assembly identifier on the test record with the assembly under review. Carry any mismatch to the records owner. The comparison establishes traceability only.

For an OSHA 3885 program dashboard, distinguish timely completion of corrective actions from counts of past injuries. Report the first as a leading indicator and the second as a lagging indicator. For a DOE §5.3 civil document revision, identify the applicable procedure that specifies the outstanding-change limit. Request that procedure if the limit has no recorded source.

For NSPE Case 94-12, question 2, cite the board and minority positions separately with their printed pages. The historical result supports attribution in this case. Refer current questions to their authorized decision owner.

### Review documentation examples offline

For RFC 9457 §§3.1.3–3.1.4, distinguish a problem type's title from the detail of a particular occurrence. For an application glossary under RFC 5424 §6.2.7, check the event meaning associated with a repeated MSGID. For RFC 3463 §3.3 X.2.1, identify whether the example states how long the mailbox is disabled. Ask for missing context before classifying the example. These checks use written records and synthetic observations.

A Wikipedia topic or DBpedia identifier can lead to a separately cited engineering source. Keep the reference edition or identifier with the lookup; evaluate observations only within the selected engineering resource's scope. For the Wikipedia interface topic, follow its versioned link to the ECSS interface record. For DBP-SE, the existing `related_primary` link identifies NASA's product verification reports.

For the historical Mars Climate Orbiter Board records, choose the report and phase before interpreting a missing entry. The Phase I plan (§8, p. 35) permitted standalone findings. The Phase II checklist (§6, p. 43) recommended tracking an action and resolution timetable for a negative response. Keep a present project's readiness decision with its responsible owner.

For NASA Table J-1, identify the row and review stage before using an example. A printed blank and an unobserved cell are different findings. When a project adopts the Contractor Integration example, cite its own plan excerpt and the reviewer’s interpretation. MCR addresses acquisition needs, SDR/MDR addresses oversight through SIR, and ORR addresses sustaining oversight through program end. The Support Integration row spans printed pages 280–281; use its reference and linked cells for navigation.

For ECSS Table 7-2, look up the annex row and exact product column. In Annex J, space segment equipment has ordinary and comment-exclusion branches distinguished by the supplier’s lower-level engineering responsibility. In Annex K, the combined launch element/subsystem column has distinct routes. Request the product class and, for a subsystem, the tailoring basis. Keep project decisions with the authorized owner.

For NASA Appendix J, select the Common Technical Processes Implementation row and the review stage. At ORR, record the project plan passage and the reviewer’s findings for updated operations, defined closeout, and sustaining engineering. Ask for a missing observation. A blank example cell supplies no project obligation.

For ECSS Table 7-2 Annex J or K, use the matching product column when recording annex applicability. A dash means the annex is inapplicable in that cell of the named edition. Keep product evidence and the project tailoring decision separate.

For the NASA Appendix J Technology Insertion example, identify the review stage before examining the plan. At SDR/MDR, request the project passage describing how an effort enters and exits the technology program. Keep an unobserved exit process open. The example does not authorize a technology selection.

For ECSS Table 7-2 Annex L, look up the row and product column before entering a document-register disposition. For the launch element/subsystem column, record the element disposition and apply note 2 to the subsystem. The tailoring basis covers heritage, engineering complexity and industrialisation context. Keep the project owner's tailoring approval separate.

For a civilian scientific project adopting the NASA Appendix J System Safety example, review the documented safety process at MCR and the sustaining responsibilities at ORR. Cite the project plan passage and its coverage period. A desk review supports a finding about the plan. Actual operational safety requires its own evidence and authority.

For Annex N to ECSS-E-ST-10C Rev.1, find the exact Table 7-2 product column. For space segment equipment, check whether lower-level components fall under the supplier’s engineering responsibility and compare that observation with the recorded disposition. Request the assignment record if it is missing.

For the NASA Appendix J Methods and Tools row, pin the review milestone and cite the project plan passage. MCR records the planning horizon through critical design review. At ORR inspect the sustaining roles, responsibilities and coverage horizon. For the ECSS Annex O justification-file register, select the Table 7-2 product column. When note 2 applies, record heritage, complexity and industrialisation context for the tailoring decision. Return missing factors to the decision owner.
