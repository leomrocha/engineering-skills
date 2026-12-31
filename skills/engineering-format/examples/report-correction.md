# Correcting one finding in a report

## Original lookup

| Subject | Finding | Evidence | Location |
|---|---|---|---|
| BMAD template for a chat reply | - | - | - |
| Reasons for a decision | `Decision drivers` | “The criteria that separated the options” | `template-decision-record.md:45–46` |

## Requested change

“The search found no template for a chat reply. Replace only the dash in the `Finding` cell for that row with `NOT FOUND`.”

## Lookup after the correction

| Subject | Finding | Evidence | Location |
|---|---|---|---|
| BMAD template for a chat reply | **NOT FOUND** | - | - |
| Reasons for a decision | `Decision drivers` | “The criteria that separated the options” | `template-decision-record.md:45–46` |

## BMAD decision record

**Question**

Where does the BMAD decision record list the reasons for a decision?

**Answer**

`Decision drivers`.

## Search check

**Question**

What result can we report if nobody ran the check?

**Answer**

I don't know. These flags describe the search check:

- UNDETERMINED results
- CHECK NOT RUN
- INCOMPLETE information
- VALIDITY: unknown

## Plan review progress

**Question**

What progress did the plan review make during this session?

**Answer**

The plan is RUNNING:

| Task | Status |
|---|---|
| Comparison with the original request | DONE |
| Reference verification | RUNNING |

## Execution status

Use the current session unless the author names another period. Use one table per group in this order:

1. `Running`
2. `Ready`
3. `Waiting`
4. `Backlog`
5. `Done`

Keep the columns in the example. Follow the status definitions in `AGENTS.md`. Name the work in each row. Use a dash for an empty cell. State the condition of the work in `Status`. Identify the model that did the work. Use `UNKNOWN` if the record lacks its name. Separate future assignments from work that an agent executed. Use one row for each known error. Name the agent for each `READY` assignment. Name the dependency for each `WAITING` assignment. Report each check result separately from the assignment status. Record author acceptance separately.

**Running**

| Wave | Name | What it is | Tasks executed here | Plan | Model | Status |
|---|---|---|---|---|---|---|
| - | Plan review | Check of the plan against the request | Comparison with the request<br>Reference checks | `COMPLETE` | `UNKNOWN` | `RUNNING` |

Use these examples only when the evidence supports them. Compare each result with the record for the period. Check that the report identifies each error. Check its effect and the action that followed.
