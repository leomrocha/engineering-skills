# Rubric for blinded reviewers of reports

State: no participant has rated a report. The metric `reports.human_rating` is unavailable.

## Preparation by the coordinator

1. Run `eng_sk benchmark --suite reports`.
2. Give the reviewer the case task, the input records of the case and the files `blind-*.md` of that case in random order.
3. Keep the file `attempts.jsonl` and the variant names away from the reviewer.

## Questions for each report

Rate each question from 1 to 5. 1 means "no". 5 means "yes, completely".

| Item | Question |
|---|---|
| Intention | Can you name the purpose and the result of the report after one reading? |
| Facts | Does the report hold each supported fact of the records? |
| Claims | Is each statement of the report supported by the records? |
| Disagreement | Does the report show each disagreement and its consequence? |
| Action | Do you know the next action? |
| Clarity | Is each sentence clear? |
| Grammar | Is the grammar correct? |

## Form

| Field | Entry |
|---|---|
| Reviewer role | |
| Participant number | |
| Case | |
| Report file | |
| Intention (1 to 5) | |
| Facts (1 to 5) | |
| Claims (1 to 5) | |
| Disagreement (1 to 5) | |
| Action (1 to 5) | |
| Clarity (1 to 5) | |
| Grammar (1 to 5) | |
| Time to find the result, in seconds | |
| Missing facts that you found | |
| Unsupported statements that you found | |
| Edits that you need before use | |
