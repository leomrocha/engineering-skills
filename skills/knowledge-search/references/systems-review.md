# Independent systems review

1. Select `independent-technical-reviewer`. Establish the claim, system configuration, adopted source edition and decision owner in discussion. For authorized local retrieval, use the same profile with `--mode local-retrieval`. Use `kb/resources.py discover`, `get` and `evaluate` with the pinned snapshot `systems-reviews-02`. The reviewer reports discrepancies to the owner.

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
