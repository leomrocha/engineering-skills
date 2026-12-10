# Engineering procedure records

The common database includes checked procedures from NASA, ESA and building design programming. Each resource has a record ID, revision, scope, source edition and section. It can include ordered steps, checklist conditions, inputs, acceptance criteria, outcomes, and links to prerequisite resources. The installed skills use the same local decision functions as the CLI and the read-only MCP server.

## Use an installed procedure

1. Extract the complete ZIP to a new directory. Use Python 3.12 with SQLite FTS5. No account, network or model is required for the packaged CLI and fixture tests.

2. Run `python -B scripts/package.py route architect` to select the role. Select discussion explicitly with `python -B scripts/package.py route architect --mode discussion`. Tool execution remains under the package's authority rules.

3. Search for a source-backed procedure and inspect the scope and revision before using it.

   ```sh
   echo '{"term":"programming","method":"keyword"}' | python -B kb/resources.py --db kb/engineering/engineering.sqlite3 discover
   echo '{"id":"R-SEH-VERIFY-READY","rev":1}' | python -B kb/resources.py --db kb/engineering/engineering.sqlite3 get
   ```

4. Supply case observations as JSON on standard input to `python -B kb/resources.py --db kb/engineering/engineering.sqlite3 evaluate`. The result identifies missing facts, conflicting inputs, the next action, the resource revision and the cited section. The installed examples in `tests/test_installed_procedures.py` exercise verified NASA and historical ESA review paths. Use the colocated Markdown checklist when its ordered presentation helps a reviewer.

5. Use `source` to obtain the indexed paraphrase and exact original-source locator. For ESA records, retain the original historical pin when replaying an older decision. For new work, compare the matching issued-copy resource and official locator ledger. For NASA, the full publisher edition and the NTRS edition use different pagination. Use the representation pinned by the resource. The 2007 predecessor, NPR directive, and 2016 handbook remain separate.

6. Put observations, owner decisions and draft improvements in the separate PRIVATE or PROJECT file. See `kb/RESOURCES.md` for the read interface and private commands. The common reader opens only the public database.

## Verify and rebuild

1. Run `python -B -m unittest discover -s tests -v` in the extracted package.

2. Run `python -B kb/rework/verify_rework_cases.py . kb/engineering/engineering.sqlite3 kb/rework/cases.jsonl kb/rework/section-ledger.jsonl` to replay the original section decisions. Run `python -B kb/rework/verify_metrology.py . kb/engineering/engineering.sqlite3` to exercise the bounded material, component, tolerance and thermal expansion examples.

3. Export canonical rows with `python -B kb/catalog.py --db kb/engineering/engineering.sqlite3 jsonl > common.jsonl` and restore to a fresh path with `python -B kb/catalog.py --db restored.sqlite3 restore common.jsonl`. The canonical JSON Lines file is sufficient for an offline database restore. An independently created SQLite file can have a different physical layout.

4. For byte-identical replay start with the verified 0.4.5 database. Run `python -B kb/rework/rebuild.py cp15.sqlite3 stages`. Continue from `stages/rework-15.sqlite3` through the signed-off depth reviews in parent-digest order. Invoke `python -B kb/rework/add_depth.py prior.sqlite3 next.sqlite3 resources.jsonl seed.json review.json` for each increment. The release recovery bundle automates this chain and verifies every packaged file and the exact ZIP digest.

5. Use `kb/rework/coverage/section-mapping.jsonl` for the edition, section and resource revision mapping. `section-ledger.jsonl` and `checkpoint-inventory.jsonl` record the starting corpus and recovered historical artifacts. Each depth increment includes its reviewed inputs and observed replay outcomes. Record dates belong to Engineering Skills. Publication dates belong to their issuers.

These cases exercise local software and record decisions. They do not establish field measurements, building code approval, engineering certification, live chat activation or provider qualification.

## Building programming and thermal review

Select the architect role and discussion mode. The installed building-programming procedure covers the design brief, site constraints, space schedule, relationships, budget and owner release. It links the design handoff to applicable IFC and commissioning records. Run the two installed architecture tests with `python -B -m unittest discover -s tests -p test_building_programming_skill.py -v`.

The thermal handoff checks model inputs, the requested run period and edition-specific benchmark output. The reported BESTEST-EX values describe a published simulation case. Use a separate project record for observations and request the applicable unit and operating conditions. Run `python -B -m unittest discover -s tests -p test_thermal_handoff.py -v` for the installed examples.

Run all recorded source-depth case inputs against the installed database with `python -B kb/rework/run_depth_cases.py --db kb/engineering/engineering.sqlite3`. Each decision must repeat with the same result and section citation. Each increment also has a historical `replay.json` receipt from its first verified snapshot.
