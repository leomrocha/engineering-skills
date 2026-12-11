# Provenance of kb/ontology-engineering/oops_catalogue.json

`kb/ontology-engineering/oops_catalogue.json` holds extracted knowledge about the OOPS! (OntOlogy Pitfall Scanner) pitfall catalogue. It does not hold the original files.

## Source of the catalogue

1. **Catalogue page**

   Page: `https://oops.linkeddata.es/catalogue.jsp`. Source identifier: `OC-S035`. Saved file: `_local/sources/OC-S035.html`.

   Wayback Machine (Internet Archive) form of the URL: `https://web.archive.org/web/2026*/https://oops.linkeddata.es/catalogue.jsp`. The snapshot date is 2026-12-04. The archived copy has the name `OC-S035-oops-catalogue-wayback-20261204.html` in `_local/archive/sources/`. The repository does not record the exact snapshot URL.

2. **OOPS! repository**

   Repository: `https://github.com/oeg-upm/OOPS`. Files that the extraction read, saved in `_local/sources/`:

   - `OC-S035-oops-README.md`
   - `OC-S035-oops-catalogue.jsp`
   - `OC-S035-oops-CheckersCatalogue.java`
   - `OC-S035-oops-PitfallCategory.java`
   - `OC-S035-oops-PitfallId.java`
   - `OC-S035-oops-PitfallInfo.java`

## Extraction

1. **Scripts and date**

   Date: 2026-12-09. Scripts: `src/ontology-engineering/oops/`. Each script takes its input and output paths as parameters. On 2026-12-09, the scripts were in `tools/oops/`. On 2026-12-11, a change moved the scripts to `src/ontology-engineering/oops/`. A run of the moved scripts then wrote the catalogue again with the same pitfall content and the new SHA-256 of `extract_oops.py`. The key `extraction_date` keeps 2026-12-09, the date of the content.

   - `src/ontology-engineering/oops/extract_oops.py` reads the Java and JSP files of the folder `--sources` and writes `pitfalls.json` to the path `--out` (8 unimplemented pitfalls, 19 categories, importance labels).
   - `src/ontology-engineering/oops/catalogue.py` reads `OC-S035.html` (`--html`) and `pitfalls.json` (`--pitfalls`) and writes `catalogue.json` to the path `--out` (41 pitfalls P01 to P41, 19 categories, 3 importance levels, 12 page references, locators; no detection logic).
   - `src/ontology-engineering/oops/pitfall_records.py` reads the catalogue (`--catalogue`), the DoclingDocument extraction of `OC-S035.html` (`--extraction`) and the passages of the page in the database (`--db`, read-only). It writes a load file (`--out`) with one entity `oc:OOPSPitfallPnn` (kind `concept`), one meaning and one canonical form per pitfall, and a source definition list (`--list-out`) for `kb/ontology.py definition-coverage`. Each definition is the page text of the pitfall and cites the passage of its section of the page.
   - `kb/ontology-engineering/oops_catalogue.json` is the catalogue file that the repository tracks. Its key `inputs` names each input file with its name, role and SHA-256.

2. **Content**

   The catalogue holds extracted knowledge: identifiers, titles, descriptions, categories, importance levels and locators. It does not hold the original files. The detection code in `kb/benchmark.py` is separate work.

## Licence

1. **Original licence**

   The original licence is Apache-2.0. No OOPS! file states another licence. Statements, with file and line:

   - `_local/sources/OC-S035-oops-README.md:5`: `SPDX-License-Identifier: Apache-2.0`
   - `_local/sources/OC-S035-oops-README.md:10`: `[![License: Apache-2.0](`
   - `_local/sources/OC-S035-oops-catalogue.jsp:6`: `SPDX-License-Identifier: Apache-2.0`
   - `_local/sources/OC-S035-oops-CheckersCatalogue.java:5`: ` * SPDX-License-Identifier: Apache-2.0`
   - `_local/sources/OC-S035-oops-PitfallCategory.java:4`: ` * SPDX-License-Identifier: Apache-2.0`
   - `_local/sources/OC-S035-oops-PitfallId.java:4`: ` * SPDX-License-Identifier: Apache-2.0`
   - `_local/sources/OC-S035-oops-PitfallInfo.java:4`: ` * SPDX-License-Identifier: Apache-2.0`

   Copyright lines: 2014 Maria Poveda Villalon; 2025 Pieter Hijma; 2025 Robin Vobruba.

2. **Open limits**

   - The page `OC-S035.html` holds no licence statement. The statements above come from the repository files. The `header.licence_evidence` field of `kb/ontology-engineering/oops_catalogue.json` lists the pitfalls whose text comes from the page only.
   - The repository holds no copy of the Apache-2.0 licence text and no change notice for this file.
