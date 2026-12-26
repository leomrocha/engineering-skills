---
layout: default
title: Save and recall project evidence
---

# Save and recall project evidence

[Engineering Skills](https://leomrocha.github.io/engineering-skills/) › [Memory and knowledge](https://github.com/leomrocha/engineering-skills/blob/master/DOCUMENTATION.md#memory-and-knowledge)

## Check journal coverage and memory use

Run `eng_sk /eng_sk_memory stats` in the project terminal for counts. Run `eng_sk /eng_sk_memory report` for the underlying traces. Both commands read local evidence. The prompt hook keeps private results in the terminal. The reader counts direct journal records for the current session separately from managed operations. Project collector receipts show requests, completions, failures and missing acknowledgments. A missing acknowledgment can arrive later. The host can omit the final reply. An explicit transcript check requires an authorized local transcript.

A journal record describes work that the caller reports. A capture event records submission. A collector cursor shows processing progress. DreamOn consolidation links failure evidence. Ordinary success needs no failure finding. A later reference cannot prove application. Read the decision and its check evidence before counting correct reuse. Read timing sums observed call durations in seconds. Overlap prevents interpreting that sum as task elapsed time.

The command leaves direct task coverage unknown without an independent inventory. A coordinator can pass `inventory` to [the session reader](../harness/memory_report.py) as rows containing the full journal `id`, positive `revision` and source `commit`. Mark exclusions with `eligible: false`. Use a single observation window with one expected revision per task. The reader counts exact matches once and separates conflicting expectations, absent records and mismatched commits. A qualifying submission names the object, goal, result, check outcome and a decision with its reason. This checks documentation coverage only. Project milestone links show revision overlap only.

For direct work, record a duty with `kind` equal to `memory`, the prior `source` journal ID, its `revision` and what the decision `requires`. In the matching observation give that revision, the recall event ID in `query`, `status` equal to `observed`, `retrieved` equal to true, a Boolean `used`, the `reason` and an `evidence` locator. Record the decision separately with its reason. The reader checks the order of the source submission, query and decision, and the query’s reference to the source. It counts reported use or rejection separately from independent verification. Missing or conflicting links keep the observation open.

## Reopen a logbook entry

1. **Save the observation.** Start with an initialized private project logbook. Ask the assistant to append a test record for the bore. Include the drawing revision, both diameter limits, the measured diameter and the comparison result. [Logbook setup and append example](https://github.com/leomrocha/engineering-skills/blob/master/skills/verified-improvement/SKILL.md#project-local-log-for-skill-development)
2. **Keep the reference.** The logbook gives each entry a segment and ordinal. Keep both numbers with the inspection record.
3. **Read the original.** From the package root, run `uv run python -B skills/verified-improvement/logbook.py project-log original 1:1`. Substitute the project logbook path and entry reference for the example values. Check the drawing revision before using the measurement again.

## Resume a launcher task

1. **Select the task.** In a project with the runtime configured, use the request ID from the launcher receipt. Without the ID, name the object: `eng_sk recall "Bay 04"` lists the earlier tasks, the reason of each match and the open issues. Another letter case, a spelling error or another operation still finds the task. Read `context` first: it gives the goal, the exclusions, the instructions, the decisions with their reasons, the failures with each different cause, the counterexamples, the unfinished tasks, the valid earlier work, the changed sources and the gaps. Run the command in `next` for more results. In a new or a compacted session, run `eng_sk recall` without a text to list each recorded task. The list gives no permission to resume one. [Recover the work of an earlier session](harness.md#recover-the-work-of-an-earlier-session) Add `--source all` to search the documents, functions, procedures, preferences and knowledge collections too. [Find earlier work by its object](harness.md#find-earlier-work-by-its-object)
2. **Read the prior evidence.** Run `eng_sk status REQUEST_ID --detail task`. Task status follows links among that request’s records and reports candidates for reuse. An exact logbook entry lookup uses the segment and ordinal instead. Run `eng_sk status REQUEST_ID --detail decisions` for each decision behind the request, its reason and its sources.
3. **Inspect an affected result.** If the drawing limits change, inspect the diameter comparison again. The launcher can identify dependent stages when the records contain those links. It reports uncertainty when the evidence cannot establish reuse. [Task status and scoped recall](https://github.com/leomrocha/engineering-skills/blob/master/docs/harness.md#read-task-status-and-scoped-recall)

## Record work outside the launcher

1. **Send the record.** After direct work, send one JSON object with the object, the goal, the result, the checks and the failures with their causes to `eng_sk record`. Leave out each value that you do not know: the reply names it in `missing`. [Fields and example](harness.md#record-work-outside-the-launcher)
2. **Find it again.** `eng_sk recall "Harbor gate winch"` gives the record in `context.reported_work` and its causes in `context.failures`. The start text of a session names it too.
3. **Check it before use.** The status is `REPORTED`: the launcher confirmed nothing. Read the named files and the commit, and run the check again before you use the result.
4. **Replace a result.** After new work with another result, send a new record with `replaces` and the ID of the earlier one. Both records stay. The recall gives the later one first and marks the earlier one with `replaced_by`. To correct one record, send the changed fields with the same `id`.
5. **Use repeated work.** Give the steps of the work in `steps`. `eng_sk workflow-usage` then gives `proposals`: a rule from a cause that returns, a script from equal commands, or a procedure from equal steps. Answer one with a record whose `id` is `proposal-` and the ID of the proposal. [Proposals](harness.md#answer-a-proposal-from-repeated-work)

To find a repeated defect, run `logbook.py project-log compact` and then `logbook.py project-log groups`. The reply gives each cause with its count, its first and last date, its present state and the references of the original entries.

A logbook entry is an observation in a separate private folder, and a reader finds it by its segment and ordinal. A record of `eng_sk record` stands in the project journal beside the launcher tasks, and the recall finds it by its object.

## Find and apply a knowledge-base checklist

1. **Select the source.** Ask Knowledge Search for the NASA verification preparation checklist, resource `R-SEH-VERIFY-READY`, revision 1, snapshot `nasa-base-03`.
2. **Supply the observations.** In the example, article `unit A` is available and the plan reference is `VP-9/3`. Ask the skill to evaluate product verification preparation with those facts.
3. **Read the result.** The example returns `UNKNOWN` at `procedure_approved`. Obtain the procedure approval record before concluding that the article is ready. [Knowledge Search procedure](https://github.com/leomrocha/engineering-skills/blob/master/skills/knowledge-search/SKILL.md)
