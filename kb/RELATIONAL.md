# SQLite engineering catalogue, version 4

Use Python 3.9+ with SQLite. Commands run from the package root. The public database contains publisher statements only. For an authorized project run use a fresh destination. The run file holds the supplied observations, applicability, computed conclusions and input states, the SHA-256 of the knowledge base file, the ID, version and SHA-256 of each used rule, and the statement rows that these rules cite. It holds no complete knowledge base. An earlier run file with the complete graph stays readable. Keep that file in the project. Every run uses one case; raw observations are ordered within a predicate. Missing observations yield UNKNOWN. Contrary observations yield CONFLICT. A rule with no explicit applicability remains UNKNOWN. A case can pin rule_versions by rule ID. The user owns the applicability determination. `RESOURCE_DB` is a database file of the old schema that the caller gives.

    uv run python -B kb/knowledge.py --db migrated.sqlite3 migrate-03 old-engineering.sqlite3
    uv run python -B kb/knowledge.py --db migrated.sqlite3 build
    uv run python -B kb/knowledge.py --db fresh.sqlite3 build
    uv run python -B kb/knowledge.py --db RESOURCE_DB navigate NASA-VR
    uv run python -B kb/knowledge.py --db RESOURCE_DB infer kb/example.json --project-run project-review.sqlite3
    uv run python -B kb/catalog.py --db RESOURCE_DB find 'Ingénierie des systèmes' --method exact
    uv run python -B kb/catalog.py --db RESOURCE_DB find verification --method keyword
    uv run python -B kb/catalog.py --db RESOURCE_DB find 'verification report' --method phrase
    uv run python -B kb/catalog.py --db RESOURCE_DB find --subject verification --publisher NASA --latest
    uv run python -B kb/catalog.py --db RESOURCE_DB find --subject verification --publisher NASA --as-of 2010-01-01
    uv run python -B kb/catalog.py --db RESOURCE_DB find --discipline 'software engineering'
    uv run python -B kb/catalog.py --db RESOURCE_DB links DBP-SE
    uv run python -B kb/catalog.py --db RESOURCE_DB find 'verification method' --method vector
    uv run python -B kb/catalog.py --db RESOURCE_DB jsonl > catalogue.jsonl
    uv run python -B kb/catalog.py --db restored.sqlite3 restore catalogue.jsonl
    uv run python -B kb/catalog.py --db RESOURCE_DB triples > catalogue.nt

Exact mode requires a stored ID or label. Keyword and phrase search require SQLite FTS5. Both use corpus-wide BM25 with equal column weights. Lower scores rank first, with statement ID breaking ties. Space-separated keyword groups must all match. Punctuation inside a group separates adjacent tokens. Phrase mode matches consecutive tokens in one indexed field. Quotes and operators are literal input. A blank query lists filtered records by ID. Build and restore refresh the entire index in the write transaction. `restore` creates the file of a knowledge base whose database file is absent. It compares the documents and the statements of the stream with the files in the knowledge base folders of the checkout, of the data checkout, and beside the two paths. When the stream holds one half or more of the documents and statements of such a file, the command writes no byte and names the file. To upgrade an older database run `uv run python -B kb/catalog.py --db RESOURCE_DB reindex`. The index derives from statement text, title, scope, locator and issuer. JSON Lines contains only canonical rows. `kb/corpus.jsonl` holds the rows of `kb/engineering/engineering.sqlite3`. A checkout without this file gets it back with `restore`. kb/seed.json is the earlier pilot fixture. Filters accept exact values including source document ID and edition ID. Latest means no recorded successor. As-of retains records of uncertain date with a null publication_date. A dated publication does not itself establish applicability. Use --scope and --applicability with reviewed validity intervals where known. Subject filters include descendants. Links currently follow one explicit statement relationship at a time. The lexical vector adapter v1 computes TF-IDF cosine over the filtered corpus; unseen synonyms can score zero and scores change with filters. A future encoder adapter can return statement_id and score, recording model, version, dimension and distance metric. Retrieval scores are never premises.

The JSON Lines stream includes explicit table and field names in foreign-key order. RDF N-Triples exports row identifiers, field values and directed foreign-key links, including statement-to-section and rule-to-statement. This is a local mapping, not an ontology. OWL 2 could describe classes and properties in a separate interpretation layer. SQLite is the canonical dataset and the rule engine uses ordered, deterministic Boolean checks.
https://www.w3.org/TR/rdf11-concepts/
https://www.w3.org/TR/owl2-overview/

Historical manuals PSS-05-03 and PSS-05-04 were read from the reproduced ESA/BSSC Issue 1 Revision 1 (March 1995) text. ESA's original FTP endpoint remained unavailable. The official ESA catalogue identifies both document titles. No third-party scan bytes are included. NASA Rev 2 explicitly supersedes Rev 1 on the inside cover; NTRS lists the publication dates. These publication dates do not imply legal effect.
https://www.esa.int/TEC/Software_engineering_and_standardisation/TECBUCUXBQE_2.html
https://www.scribd.com/document/279895515/ESA-Software-Engineering-Standards
https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
https://ntrs.nasa.gov/citations/20080008301
https://ntrs.nasa.gov/citations/20170001761
