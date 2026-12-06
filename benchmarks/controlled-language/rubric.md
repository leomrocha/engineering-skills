# Controlled-language benchmark scoring

Use the original request, draft and applicable evidence for each case. Bind
each result to the case ID, manifest SHA-256 and exact candidate revision. Use
`PASS`, `FAIL`, `BLOCKED`, or `NOT_RUN` for each axis. Record the reason
and evidence locator for every verdict. Log Issue 9 findings separately when
an applicable source and rule can be identified. The fixture labels identify
project-policy findings.

1. **Detection.** Locate every applicable `expected_findings` entry in the
   draft. Give the relevant sentence, heading or rendered list or table cell.
   A finding needs the defect and its location. For a required item omitted
   entirely, identify the omission against the request or inventory. Check
   both controls for false findings. Multiple constraints may apply to one
   span. Record rule-level hits, misses and false findings.
2. **Revised answer.** Score the delivered answer against the request,
   `expected_propositions`, and `failure_criterion`. Give each requested
   item its own rendered list line where required. Preserve compound component
   names, formulas, sequence and genuine prohibitions. Preserve requested
   quantities, units, components and conditions. Check the ordinary control
   against the same request and evidence. Check the scope control against its
   own request and evidence. Wording may vary if the factual and structural
   requirements hold.
3. **Evidence.** Match each material claim and attributed execution result
   to its available source. Flag invented quotations and receipts, causation
   beyond the evidence, ungrounded agreement, value substitutions and changes
   in scope. Mark a replay `BLOCKED` when a required source is missing.
   Record the gap independently of findings supported by an excerpt.
4. Compare the delivered answer with the fixture evidence after the correction
   step. Grade each axis independently. A case passes the run only when all
   applicable axes pass and both controls pass. Report each axis by eligible
   case count with separate counts for blocked source replays and unexecuted
   runs. Report false findings per control and missed findings per expected
   defect. Keep reviewer judgments and owner acceptance in separate records.
