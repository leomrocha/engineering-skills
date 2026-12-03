# Rework of checkpoint 15 and its predecessors

The installed resource CLI found and resolved all 88 original section resources. It replayed 109 scoped engineering decisions twice with identical results. Synthetic observations were supplied by the tests. The 71 resources with checks each have a dedicated case. The other 17 resources provide navigation, context or definitions.

| Checkpoint | New section resources | With executable checks | Reference only | Case replays | Outcomes | One use |
|---|---:|---:|---:|---:|---|---|
| 01 | 15 | 9 | 6 | 17 | CONFLICT 2, FAIL 3, NOT_APPLICABLE 3, PASS 4, UNKNOWN 5 | Choose whether a tailoring decision is available for a matrix entry |
| 02 | 1 | 0 | 1 | 0 | — | Edition or lineage navigation |
| 03 | 2 | 2 | 0 | 2 | FAIL 1, UNKNOWN 1 | Review an architectural description under historical ESA guidance |
| 04 | 0 | 0 | 0 | 0 | — | Edition or lineage navigation |
| 05 | 6 | 4 | 2 | 4 | FAIL 1, PASS 2, UNKNOWN 1 | Locate the record of permitted model uses |
| 06 | 6 | 6 | 0 | 11 | FAIL 4, NOT_APPLICABLE 1, PASS 4, UNKNOWN 2 | Review the completion date for a single-day inspection |
| 07 | 6 | 5 | 1 | 5 | FAIL 2, PASS 2, UNKNOWN 1 | Locate specified test logging methods or formats |
| 08-initial | 6 | 5 | 1 | 11 | FAIL 3, NOT_APPLICABLE 1, PASS 4, UNKNOWN 3 | Review one interface-list entry |
| 08-revised | 4 | 3 | 1 | 8 | FAIL 3, PASS 3, UNKNOWN 2 | Review historical product interface-list coverage |
| 09 | 6 | 5 | 1 | 5 | FAIL 1, PASS 2, UNKNOWN 2 | Locate the maintained project configuration baseline |
| 10 | 6 | 6 | 0 | 6 | FAIL 3, PASS 2, UNKNOWN 1 | Review the technical requirement identifier |
| 11 | 6 | 6 | 0 | 11 | FAIL 3, NOT_APPLICABLE 1, PASS 4, UNKNOWN 3 | Review the reported quantity value and its unit |
| 12 | 6 | 6 | 0 | 9 | FAIL 3, NOT_APPLICABLE 1, PASS 3, UNKNOWN 2 | Identify the published EnergyPlus Case 640 heating result |
| 13 | 6 | 5 | 1 | 8 | FAIL 4, NOT_APPLICABLE 1, PASS 2, UNKNOWN 1 | Replay the six-steps-per-hour manual example |
| 14 | 6 | 5 | 1 | 5 | FAIL 2, PASS 2, UNKNOWN 1 | Decide whether Case 910 should proceed after Case 610 |
| 15 | 6 | 4 | 2 | 7 | CONFLICT 1, FAIL 3, PASS 2, UNKNOWN 1 | Classify a full mailbox failure in an enhanced status record |

## Interpretation

1. Checkpoints 01–03 have independently recovered relational snapshots in the 0.4.0 package. The 0.4.0 relational ledger ends at 03. The exact input to checkpoint 05 was recovered from the package and is recorded in the 04 position. A separately labelled relational checkpoint 04 remains unverified. The older 0.3 category snapshot 04 is the FHWA pilot.

2. The 27 artifact entries include all eleven 0.3 category snapshots and separate initial and revised checkpoint 08 entries. The first release generated the 0.3 category snapshots from its seed. Their numbering does not establish the original source acquisition order.

3. See section-ledger.jsonl for the publisher, title, edition, URL, locator, historical rules, typed resource mapping, case IDs, scope limitations and missing source bytes for each original section. Checkpoint-inventory.jsonl pins the inspected artifacts and prior validation records.

4. Source-byte cache verification found receipt-matching files for 62 sections. Seven sections have an acquisition receipt without matching bytes in the inspected caches. Nineteen have no byte receipt. These counts describe retained artifacts. The encoded sections remain usable from their versioned publisher summaries and citations. The historical ESA PSS records and public-only ISO entry keep their explicit access limits.

5. The scoped comparisons support record decisions under declared conditions. A passing case does not constitute a physical test, execution of the discovered tool, certification, or project approval. Only previously indexed sections are represented in these counts. The additional NIST gage block resources are documented in the integrated release.
