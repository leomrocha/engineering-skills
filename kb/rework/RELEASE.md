# Engineering Skills and common knowledge checkpoint

The installable package includes the common SQLite database, readable JSON Lines, local MCP tools, generated checklists, source ledgers, and repeatable tests. See [usage and rebuilding](USAGE.md) for commands.

## Snapshot

| Measure | Verified value |
|---|---:|
| SQLite bytes | 44,978,176 |
| Publisher documents | 80 |
| Edition records | 83 |
| Indexed sections | 2609 |
| Source statements | 2702 |
| Scoped resources in the latest snapshot | 2778 |
| Resource revisions, including historical revisions | 2827 |
| Resource snapshots in this database | 157 |
| Ordered steps | 3006 |
| Checklist items | 3048 |
| Typed comparisons | 3183 |
| Historical rule versions | 44 |
| Source-depth scenarios replayed twice on issuing snapshots | 4652 |

1. Snapshot `software-reference-cases` retains the earlier common records. Database SHA-256 is `cdd7e9590d20f310cded0d51bc5837b37a6f17125709971d7b1bdf2b26c1ed8a`.

2. The source-depth fixtures produced 1189 PASS, 966 FAIL, 1290 UNKNOWN, 247 CONFLICT and 960 NOT_APPLICABLE outcomes. The earlier migration suite separately covers 88 source locators and 109 original decision cases. The metrology supplement adds 13 scenarios.

3. NASA/SP-2016-6105 Rev 2 has 112 inventoried accessible-edition bookmarks. The NTRS edition and the accessible publisher representation retain their separate page locators. Each scoped desk procedure identifies the governing edition. External expanded guidance and reserved appendices are identified in the [NASA ledger](depth/nasa-sections-02/coverage.jsonl).

4. The ESA BSSC software requirements and architectural design guides have 165 inventoried entries. The [official PDF audit](depth/esa-official-06/cumulative-ledger.jsonl) records both issuer-hosted copies and the corrected locators. The earlier records remain available. A general ESA-issued systems engineering handbook has not been established by this work.

5. The installed building programming path covers the client brief, site, space, budget and owner sign-off. The thermal path separates a model's operating conditions, reported simulation results and project measurements. Their scopes and source pins appear in the resource output.

6. The [source progress table](source-progress.md) covers all 49 checkpoint 15 publications plus the two building-programming entries. The [cohort ledger](cohort-progress.json) maps each original cohort to its recovered and extended resources. A separately numbered relational checkpoint 04 could not be verified.

7. Licensed standards are represented by limited original summaries and cited decision questions. ISO/IEC/IEEE 15288:2023 has public scope metadata only. Wikipedia and DBpedia supply reference navigation only. Each source ledger distinguishes a tested decision, context, an inventory entry and unavailable material.

8. The role/mode and MCP tests run locally. Live chat-host activation, external CAD and physical system performance remain unqualified.

See [verified additions](continuation/source-depth-0523.json), [the cumulative cell review ledger](continuation/new-cell-reviews.jsonl) and [resume instructions](continuation/resume-0523.md).
