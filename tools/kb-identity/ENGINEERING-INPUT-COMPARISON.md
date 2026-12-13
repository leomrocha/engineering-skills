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
