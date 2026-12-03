# Engineering Skills and common knowledge checkpoint

The installable package includes the common SQLite database, readable JSON Lines, local MCP tools, generated checklists, source ledgers, and repeatable tests. See [usage and rebuilding](USAGE.md) for commands.

## Snapshot

| Measure | Verified value |
|---|---:|
| SQLite bytes | 9,465,856 |
| Publisher documents | 51 |
| Edition records | 54 |
| Indexed sections | 880 |
| Source statements | 894 |
| Scoped resources in the latest snapshot | 971 |
| Resource revisions, including historical revisions | 1003 |
| Resource snapshots in this database | 67 |
| Ordered steps | 1974 |
| Checklist items | 1972 |
| Typed comparisons | 2111 |
| Historical rule versions | 44 |
| Source-depth scenarios replayed twice on issuing snapshots | 2889 |

1. Snapshot `nasa-detail-12` retains the earlier common records. Database SHA-256 is `42ed4639c13b483cc00fc730a84c1191301144a5ea5bc5d2fd6241f419e41c26`.

2. The source-depth fixtures produced 766 PASS, 509 FAIL, 776 UNKNOWN, 216 CONFLICT and 622 NOT_APPLICABLE outcomes. The earlier migration suite separately covers 88 source locators and 109 original decision cases. The metrology supplement adds 13 scenarios.

3. NASA/SP-2016-6105 Rev 2 has 112 inventoried accessible-edition bookmarks. The NTRS edition and the accessible publisher representation retain their separate page locators. Each scoped desk procedure identifies the governing edition. External expanded guidance and reserved appendices are identified in the [NASA ledger](depth/nasa-sections-02/coverage.jsonl).

4. The ESA BSSC software requirements and architectural design guides have 165 inventoried entries. The [official PDF audit](depth/esa-official-06/cumulative-ledger.jsonl) records both issuer-hosted copies and the corrected locators. The earlier records remain available. A general ESA-issued systems engineering handbook has not been established by this work.

5. The installed building programming path covers the client brief, site, space, budget and owner sign-off. The thermal path separates a model's operating conditions, reported simulation results and project measurements. Their scopes and source pins appear in the resource output.

6. The [source progress table](source-progress.md) covers all 49 checkpoint 15 publications plus the two building-programming entries. The [cohort ledger](cohort-progress.json) maps each original cohort to its recovered and extended resources. A separately numbered relational checkpoint 04 could not be verified.

7. Licensed standards are represented by limited original summaries and cited decision questions. ISO/IEC/IEEE 15288:2023 has public scope metadata only. Wikipedia and DBpedia supply reference navigation only. Each source ledger distinguishes a tested decision, context, an inventory entry and unavailable material.

8. The role/mode and MCP tests run locally. Live chat-host activation, external CAD and physical system performance remain unqualified.

9. The [continuation audit](continuation/README.md) counts the previous headings and identifies the source-use restrictions. The [verified increments](continuation/verified-increments.json) distinguish new decisions, source fallbacks and tests. Each increment includes its inputs and scope limits.

10. Use the [NASA and ESA task index](continuation/task-index.md) to find a scoped decision by what the reviewer needs to do. Appendix and requirements-checklist examples remain specific to the conditions stated. Keep both independently held observations when they disagree.
