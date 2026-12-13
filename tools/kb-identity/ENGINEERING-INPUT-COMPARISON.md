# Engineering input comparison

The comparison tool reads `kb/engineering/ontology.sqlite3` as the source and `kb/engineering/engineering.sqlite3` as the destination. The [execution baseline](REQUIREMENTS-V15-BASELINE.md) gives their exact digests. The initial catalog names the destination `engineering-resources`. The comparison runs under that exact binding.

| Input | Ordinary tables | Ordinary rows |
| --- | ---: | ---: |
| Engineering ontology source | 36 | 69,053 |
| Engineering Resources destination | 49 | 313,788 |

The census excludes SQLite views, full-text search virtual tables and their shadow tables from logical record counts. The files share 15 ordinary table names. The committed comparison classifies all 111 source rows in those tables as new typed keys. It finds no shared same-key value conflict or verified additional citation in that cohort. The other 68,942 source rows belong to the 21 source-only ontology and provenance tables. The typed mapping and destination schema must account for those rows before import.

A reader found 21 pairs of edition records with the same publication URL and different IDs. For example, the two Code_Aster V15 records cite `V6.01.302` and have different edition text and document keys. The same URL establishes a candidate connection. It supplies no equality claim for representation bytes, extraction output or passage. The mapping must preserve each distinct source record and its existing links until source evidence establishes a lossless equivalence.

The second comparison used the exact digest of the first JSON receipt. It reused one input group, reported zero invalidated keys and returned the same scoped dispositions. The regression changes a dependency edge without changing a row and forces a fresh comparison. The comparison stage leaves all four canonical files untouched.
