# Direct source occurrences and retained derivations

The `facts` reader can return a verified direct source occurrence for a derived fact while preserving its selected derivation. The reader requires the exact reviewed scope, edition, locator and extraction digest. It requires all four occurrence statements and a unique fact under the reasoner's typed lookup. The `direct_attestations` array marks the result as `direct-source-occurrence` with `primary: false`. The `inferred_support` array keeps the existing proof passages. The fact keeps its original origin, run, validity, passage and premise links. The reader rejects a competing origin for the same stored typed tuple, a mismatched pin or passage scope, and an unreified passage. The reader extension installs no new source pins or occurrence rows. [RDF 1.1 Semantics, Appendix D.1](https://www.w3.org/TR/2014/REC-rdf11-mt-20140225/#reification)

The fixture derives a proposition and checks its complete selected proof before and after inserting the reification metadata and after a fresh fixture reasoning run. The same typed lookup yields one stored proposition and the statement BM25 results match exactly. The read-only MCP fact projection returns one separately labelled direct occurrence alongside the unchanged inferred support. A competing active origin, wrong digest, wrong validity scope and passage with no occurrence each return no direct occurrence for the derived row.

## Seven D181 source variants

The live read-only MCP reports all [seven exact D181 facts](EXECUTION-2026-12-13.md#source-and-occurrence-decisions) as derived in run `run-9edb4aadbeb6590561993ce9`. Each has three inferred support passages and zero direct occurrences. For `fact-86d25ced7a19008ebef5ce14`, the selected proof uses `owl2rl:prp-dom` v1 with premise IDs `fact-670485040bcf4513fcf5c101` and `fact-f4f4721a62f9a26c057b7116`. The separate direct evidence appears at line 51 of the held W3C vocabulary. [W3C RDF namespace vocabulary](https://www.w3.org/1999/02/22-rdf-syntax-ns.ttl)

| Input | Exact SHA-256 |
| --- | --- |
| Held registered RDF/Turtle bytes | `93d52b1a5824c7dd6504ca79c16205c0b740a0ba68b7a14952780f52561186a2` |
| D089 extraction of record | `56b8dccb9e9fd128986e1ec995dfdabd508cb518c2cf200e9c54256899c200c8` |
| D181 extraction of record | `2633da1792f3d973d52e76b93656341b5ef5462d05b90ccf8c472c68e6b2ce00` |

Both extraction rows use the existing primary key `(ed:OC-S001-rdf-syntax-ns, kb/passages.py, cut --format rdf)`. The original artifact, its locators, the two extraction records and the historical derivations have separate identities. The `acquisition_receipt` structure can hold one raw receipt beside an extraction. Neither D089 nor D181 has such a receipt for this edition. The fixture confirms that a receipt cannot pass the extraction check. The ontology has no `source_representation` table. Moving an extraction to another edition changes its reference. Inventing tool arguments changes its recorded operation. The `hist_record_withdrawal` table requires an actual removal. The `statement_relationship` table relates source statements and cannot preserve an ontology fact version or its selected proof.

## Independent retained groups

- **Ontology Engineering.** The four SKOS blank-node candidates use separate scoped range nodes. Both verified RDF/XML graphs describe a union of `skos:Collection` and `skos:Concept` for `skos:member`, at source lines 340 and 343. The two source occurrences retain distinct scopes. Matching expression content does not establish a shared blank-node identity. The occurrence reader requires expanded RDF terms and cannot substitute an expression token for an IRI. [RDF 1.1 Semantics, blank nodes](https://www.w3.org/TR/2014/REC-rdf11-mt-20140225/#blank-nodes)
- **Engineering Resources, 62 groups.** The reviewed successor workflow supports a real new resource revision with its own date row and historical membership. It requires independent review and seals the new distribution. The audit has seven existing `(resource_id, revision)` date keys, six with multiple distinct values. The schema gives each fixed revision one date row, and the seal covers those rows. Renaming the revision, updating a date in the sealed revision or switching to an old archive would change reviewed authority. Canonical MCP keyword search still returns 189 BM25 results for `verification`.
- **Engineering, two groups.** The source tables support additional exact editions and passages. The `kb_domain` table allows one label for `engineering`. No second domain revision preserves both reviewed record values under the original scope.
- **Controlled Language, 10 groups.** The one repeated LIME proposal can remain an additive namespace candidate with all ten origins. Its scope does not resolve the extraction or reviewed date cases.

The canonical apply still requires a lossless representation for the same-key extraction versions and their exact links, the scoped blank-node cases, and the other fixed-key reviewed variants. The reader extension provides a tested alternative to a second active proposition. The code and fixtures preserve all four SQLite files and sealed content.
