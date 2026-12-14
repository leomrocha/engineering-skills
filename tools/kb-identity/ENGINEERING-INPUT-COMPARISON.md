# Engineering input comparison

The comparison tool reads `kb/engineering/ontology.sqlite3` as the source and `kb/engineering/engineering.sqlite3` as the destination. The [execution baseline](REQUIREMENTS-V15-BASELINE.md) gives their exact digests. The initial catalog names the destination `engineering-resources`. The comparison runs under that exact binding.

| Input | Ordinary tables | Ordinary rows |
| --- | ---: | ---: |
| Engineering ontology source | 36 | 69,053 |
| Engineering Resources destination | 49 | 313,788 |

The census excludes SQLite views, full-text search virtual tables and their shadow tables from logical record counts. The files share 15 ordinary table names. The committed comparison classifies all 111 source rows in those tables as new typed keys. It finds no shared same-key value conflict or verified additional citation in that cohort. The other 68,942 source rows belong to the 21 source-only ontology and provenance tables. The typed mapping and destination schema must account for those rows before import.

A reader found 21 pairs of edition records with the same publication URL and different IDs. For example, the two Code_Aster V15 records cite `V6.01.302` and have different edition text and document keys. The same URL establishes a candidate connection. It supplies no equality claim for representation bytes, extraction output or passage. The mapping must preserve each distinct source record and its existing links until source evidence establishes a lossless equivalence.

The second comparison used the exact digest of the first JSON receipt. It reused one input group, reported zero invalidated keys and returned the same scoped dispositions. The regression changes a dependency edge without changing a row and forces a fresh comparison. The comparison stage leaves all four canonical files untouched.

## Typed mapping and transaction fixture

The real read-only mapping reports SHA-256 `f5e862bf2f745bbdd7c2fe9e75d60663e20c657b39c455d627f082fb8452148b`. It maps all 69,053 source rows across 36 tables without a changed record key. Twenty-one source-only tables retain their ontology schemas. Fifteen common tables share column and foreign-key contracts. Eleven old view names conflict with current ontology views. The mapping keeps the old view queries under `legacy_` names and updates their view references. Current ontology queries use the current view definitions.

The import fixture retains an asserted passage, a derived fact, its rule and ordered premise, the old resource procedure and the old citation. Its failure case verifies that the target rolls back both schema and rows. The destination checksum receipt names the original resource review checksum and the new distribution checksum separately. The prior review seal retains its own scope and reviewer. The public reader checks the current distribution against this separate import receipt.

The packaged consolidation command in this checkpoint emits the read-only mapping only. Production imports require the installed transaction-local and postcommit interface checks before the command exposes a write operation.

## Installed import qualification

The installed code-only fixture runs the ordinary CLI and Model Context Protocol server before and after the transaction against directly constructed synthetic databases. The pending-data check uses the ordinary parsers, read handlers and protocol dispatcher on the transaction connection with SQLite query-only mode. It compares exact asserted citations, ordered proof steps and premises, resource records and the resource citation. The test checks that a matching replay issues zero writes and that a different plan digest fails. The failure fixture verifies rollback of the schema and all rows.

Independent review identified gaps in plan pins, the replay fingerprint and evidence checks. The writer now binds the plan to both file digests and the readback digest. The successful receipt includes the plan and readback pins. The replay fingerprint includes SQLite `user_version`. The transaction checks retained index rows and uses full-text search on added statements. The pending-data check compares the exact asserted passage citation and the ordered ontology CLI proof with fresh committed reads.

The approved case uses the exact checked-out source and destination. Run `consolidate_engineering.py` through the installed helper with `--expected-head`, `--source-sha256`, `--destination-sha256` and `--witnesses` to read the complete plan and baseline. Supply its `plan_sha256` with `--plan-sha256` only for the authorized import. The writer keeps the source read-only and refuses a different committed target or an unresolved shared key.

The first production transaction rejected its pending proof witness and rolled back. Both original SQLite SHA-256 digests matched after failure. The two `fact_source_passage` views have identical SQL and refer to different `fact_explanation` views. The initial mapping had retained only the legacy dependency for that view name. The corrected mapping follows dependent view names transitively and retains each schema's interpretation. The synthetic packaged regression now exercises the identical-SQL case. The corrected production plan digest is `4f46ff26f66c3cda1106f0291a25e5510eee0a99b1c9eaf5da036938bc404d26`.

## Production import and replay

The corrected production transaction imported all 69,053 Engineering ontology rows into `kb/engineering/engineering.sqlite3`. The transaction retained all 313,788 original ordinary destination rows. It verified the inserted and retained statement index entries, SQLite integrity and foreign keys, the NASA assertion at §4.4.1.4 p. 53, the selected OWL proof with its ordered premises, the NASA verification checklist and the JRC pressure case. Fresh ordinary CLI and MCP processes returned the same selected output. The exact replay returned zero writes and retained the destination file SHA-256 `378e634e108b5e00714ef7f10535a21626349edbbc9df719492b86c7a276383d` and the logical fingerprint `176cfb9d5b822999abf15acad48dc407c66f7f3f2df725ce27cb725bc81fe201`. After import the destination has 79,511,552 bytes. The source SQLite file retains its original bytes until the separate catalog activation. Both other canonical databases retain their baseline digests.

## Official catalog activation

The official catalog now selects `kb/engineering/engineering.sqlite3` through the sole name `engineering`. It requires both ontology and resource capabilities on that database. The two non-Engineering database files and their catalog names stay separate. Current skill instructions and the improvement target use the same unified file. Supported builders reject recreation of the retired path. Git retains the pre-merge source at the baseline commit.

Fresh CLI and MCP checks against the sole Engineering name matched the absolute pre-import witness values, source edition and locator, ordered proof, NASA review checklist and JRC worked case. The retired MCP name returns an error rather than an alternate query route.
