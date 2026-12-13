# Source-graph and premise gate

The [identity preflight](README.md) projects structural terms with their recorded edition context. Run the following read-only check against the canonical checkout before accepting the graph-dependent target identities.

```sh
uv run --no-sync python -B tools/kb-identity/graph_gate.py \
  --checkout "$PWD" --verify-pinned-sources --output "$REPORT"
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_source_graph_gate.py -v
```

The check reads the four canonical paths in place and verifies each file hash before and after. It refuses a live sidecar. The resource database has no ontology premise graph. The check keeps direct passage owners separate from owners encountered through recursive premise edges. It marks every root that reaches a cycle, even if the root also has a path to asserted evidence. A shared premise alone does not create a cycle.

## Cases

1. **Same expression token, multiple source occurrences**

   The importer in [kb/rdfimport.py](../../kb/rdfimport.py) derives an `expr-` token from expression structure. That token does not identify an individual blank node in source bytes. Parsing the byte-pinned BFO source `OC-S029` with the canonical namespace map produced 13 distinct source blank nodes with token `expr-775adf781bbff5f133ee3e6c` at 11 named-owner locators. Parsing the pinned IAO source `OC-S031` produced two more with the same token. Parsing the pinned OntoLex core and SynSem files produced two and one source blank nodes with token `expr-12578f0ba2a8174f06fd7dfc`. A single edition and digest narrow the work. Keep individual source occurrences distinct until source evidence supports an expression-level identity and all occurrence links remain available. [RDF 1.1 Concepts §3.4](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-blank-nodes) · [RDF 1.1 Semantics §4.1](https://www.w3.org/TR/2014/REC-rdf11-mt-20140225/#unions_merges)

2. **A premise resolves to the conclusion itself**

   In Ontology Engineering, `fact-0029f36603fedec110bf2c29` cites itself at premise position 1. Controlled Language shows the same behavior for `fact-0059a67340cecc1bf7cb419b`. Both store rule `owl2rl:scm-sco` version 1. The transitive SQL in [kb/owl2rl.py](../../kb/owl2rl.py) chooses the minimum intermediate node from recursive reachability. With reflexive edges, that choice can construct an existing premise ID identical to the conclusion. The RDF conclusion can still be valid. A cycle does not supply a finite grounded proof. The reference gate holds dependent identities until an independently qualified proof can establish their sources. [OWL 2 RL §4.3, Table 9](https://www.w3.org/TR/2012/REC-owl2-profiles-20121211/#Reasoning_in_OWL_2_RL_and_RDF_Graphs_using_Rules)

## Stored-proof census

The canonical databases at the identity preflight baseline contain 495 structural-node cases. In 491 cases, direct assertions give one edition with one verified RDF extraction digest. Four tokens span multiple editions. None of these counts certifies the identity of all raw source occurrences.

| Canonical KB | Asserted structural positions | Derived structural positions | Derived positions with a candidate pinned premise and no reachable cycle | Other derived positions | All fact roots that reach a premise cycle |
| --- | ---: | ---: | ---: | ---: | ---: |
| Engineering | 0 | 0 | 0 | 0 | 0 |
| Ontology Engineering | 882 | 3030 | 2349 | 681 | 1295 |
| Controlled Language | 1219 | 4354 | 2356 | 1998 | 2063 |

Among 7,384 derived structural positions, 4,705 have a candidate pinned premise and no reachable cycle. The 2,679 other positions include 1,333 with a pinned premise and a reachable cycle, 1,263 with no asserted leaf carrying the term, 79 with multiple direct editions, and four without a verified RDF digest at the premise edition. Every fact in the no-leaf group reaches a cycle. Counts describe stored positions and proof paths. A final remap must validate the new premise bindings and retain the original evidence.


## Pinned source-occurrence qualification

The optional replay mode reads the checked-in source register and exact local RDF bytes. For each directly asserted structural position, it requires one verified extraction digest and the same digest on one source-register entry in the exact edition scope. It runs the existing RDF importer with the canonical namespace map. A binding requires an exact typed fact and passage locator from the importer, plus one of two source-identity checks. If the legacy token occurs once as a raw blank node, the token identifies that node within the pinned source. If the token occurs more than once, the resolver requires an exact raw edge between the blank node and a named IRI at the recorded locator. Exactly one raw node must match the edge, and its sorted set of named incoming and outgoing edges must distinguish it from every other node with the token. The fingerprint includes edge direction, predicate IRI, and named IRI. This identifies an occurrence in the pinned source without using the parser's generated blank node label. Both-anonymous edges and repeated identical named anchors stay held. RDF/XML gets an independent replay with RDFLib literal normalization disabled. The typed lexical form and its structural token must still match. The Turtle parser can normalize bare numeric tokens before constructing a literal. The resolver holds Turtle typed-literal positions and any structural token whose source definition depends on such a literal. A legacy file-only locator stays at file scope. The resolver never invents a line. A qualified occurrence ID includes the KB alias, document, edition, source SHA-256, and legacy token. An occurrence recovered by named edges also includes the independently replayed anchor fingerprint. An occurrence binding does not authorize expression-level equivalence or a target-graph entailment change.

For a derived position, all asserted term-bearing leaves must lead to one verified occurrence. The resolver holds any reachable cycle or unsettled direct occurrence for that token. It records every supporting asserted leaf and passage. This qualifies source identity evidence. A separate target-map and reasoning check must verify that each position continues to bind correctly after re-ID.

| Canonical KB | Qualified assertions | Qualified derived positions | Held assertions | Held derived positions |
| --- | ---: | ---: | ---: | ---: |
| Engineering | 0 | 0 | 0 | 0 |
| Ontology Engineering | 822 | 2139 | 60 | 891 |
| Controlled Language | 1136 | 2309 | 83 | 2045 |
| Total | 1958 | 4448 | 143 | 2936 |

Two runs produced identical reports. Across the 9,485 structural positions, 6,406 qualify and 3,079 remain held. The named-edge proof qualified 114 of the 240 previously held asserted positions with duplicate source tokens. Of the asserted holds, 126 still lack a unique source occurrence. The derived holds include 2,602 cycle-dependent positions, 253 depending on unresolved directly asserted occurrences, and 81 with multiple now-qualified direct occurrence IDs. The resolved duplicates do not permit aliasing these IDs in a proof.

The canonical extraction for DCAT `ed:OC-S022-dcat3` pins `a45e07155f268421e3952a0bd2be424e66dc19ac5a6e35d0574b7d9f80a8aa30` for 15 remaining positions. The current register and two existing Turtle files both pin `d1624d3bbf364f6fc1d43b9a188bbb9e67639b1a7d46a5cb7ea3f5d47d02b62f`. The retained RDF/XML conversion has a third digest. The preservation index contains no source file with the historical extraction digest. Keep the 15 positions held pending exact edition bytes or a separately approved reconciliation of the pin. [DCAT 3 Recommendation](https://www.w3.org/TR/vocab-dcat-3/)

Two positions cite the PROV-O HTML explanatory edition. The retained Docling extraction matches its canonical Docling digest and identifies `#/texts/1753` as the `prov:influenced` section heading. Adjacent source text describes influence and includes an example involving named resources. That edition has no RDF extraction pin. The exact separate PROV-O RDF/XML file has its own verified edition and occurrence scope. Keep both HTML-derived positions held. [PROV-O Recommendation](https://www.w3.org/TR/prov-o/#influenced)

No source substitution or database write occurred.

The lexical checks retained the same canonical counts. Synthetic controls exercised the RDF/XML and Turtle spelling `01`. Neither qualified as a stored `1`, and a source that explicitly used `1` in RDF/XML qualified.

The unresolved published-source cases are two editions, four stored passages, and 17 asserted fact positions. DCAT accounts for 15 facts across three passages. W3C's `/ns/dcat.ttl` redirects to a 200,345-byte Turtle file with the current `d1624d3b…` digest. The dated Recommendation endpoint serves HTML. A bounded check of six commits per file on the Recommendation's official GitHub repository paths `dcat/rdf/dcat3.ttl` and `dcat/rdf/dcat-schema.ttl` returned ten readable files and two historical 404s. No digest matched the extraction pin. PROV-O accounts for two facts at one recorded HTML passage and retains the separate edition scope. [DCAT 3 Recommendation, 2024-08-22](https://www.w3.org/TR/2024/REC-vocab-dcat-3-20240822/) · [DCAT 3 vocabulary Turtle](https://www.w3.org/ns/dcat3.ttl)
