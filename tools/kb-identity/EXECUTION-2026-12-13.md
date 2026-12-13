# Canonical merge execution, 2026-12-13

The read-only execution bound every one of the 246,319 audited candidate memberships across all 75 groups to its original logical archive member, row ordinal and full key and value digests. Changed memberships also resolve to their exact current canonical row and original row digest. The two complete outputs matched byte for byte. This maps the 96,002 distinct audited differences to their retained input versions, including repeated variants. The 1,361 shared keys that carry changed values comprise 571 Engineering, 783 Ontology Engineering and seven Engineering Resources keys. Controlled Language has zero. The 1,342 separate source and premise qualification holds already resolve to exact archived references. The membership ledger records an audit version for each input and leaves the active destination unset. It supplies no runtime redirect.

The four Git-tracked files and their rows remain the only canonical targets. Existing public identifiers and seal-covered keys can retain their storage keys. The re-key plan must preserve authored value and revision history rather than remove a public name or change a seal to force a new key.

## Source and occurrence decisions

1. **DCAT 3.** The held 200,345-byte Turtle file matches the current registered SHA-256 `d1624d3bbf364f6fc1d43b9a188bbb9e67639b1a7d46a5cb7ea3f5d47d02b62f`. The project importer reproduces 15 typed assertions at three exact locators. It finds eight at line 219, three at line 562 and four at line 1112. The canonical D089 historical extraction pins a different digest. Retain that input pin and its unavailable status. The current source agreement cannot authenticate the original extraction. The audit retains all 29 stored dependent fact IDs and promotes no proof. [DCAT 3 Recommendation](https://www.w3.org/TR/2024/REC-vocab-dcat-3-20240822/)
2. **PROV-O inverse axiom.** The ordinary MCP returns `fact-6b106840e099035313451160` and `fact-e295a62852ae6253cc4b63e4` as assertions citing HTML passage `psg:OC-S021:0053`. The checked HTML and Docling extraction locate the description of `prov:influenced`. The separately registered RDF/XML at line 468 directly asserts its inverse relation to `prov:wasInfluencedBy`. The same RDF/XML at lines 952–969 describes the latter property's domain and range as unions of Activity, Agent and Entity. The original graph has neither swapped schema triple as a direct assertion. OWL 2 Direct Semantics entails the swapped axioms. The repository's OWL 2 RL/RDF rules derive the inverse instance edge and its endpoint typing. The named-class and union fixtures check all three exact traces, repeat without the inverse premise, and find neither swapped schema triple nor arbitrary member typing. The union at that position falls outside the OWL 2 RL structural profile. The RDF rules' fixture behavior does not establish conformance of that source axiom. The audit retains seven stored dependent fact IDs and promotes no proof. [PROV-O](https://www.w3.org/TR/prov-o/#influenced) · [OWL 2 Direct Semantics §2.3.2](https://www.w3.org/TR/2012/REC-owl2-direct-semantics-20121211/#Object_Property_Expression_Axioms) · [OWL 2 Profiles §4](https://www.w3.org/TR/2012/REC-owl2-profiles-20121211/#OWL_2_RL)
3. **D181 citation variants.** All 186 have both recorded RDF source pins and exact importer locators. Independent RDF/XML parsing with literal normalization disabled and exact RDF term comparison verifies 182 of them, comprising the one OntoLex/PROV-O case and 181 SKOS cases. Preserve both independent citations on each qualified proposition. The candidate receipt records exact source editions, locators and occurrence identifiers. Do not combine the four blank-node cases `fact-0195871f70055434e076f825`, `fact-5f93b6667f7b1184bd09978f`, `fact-62df8c3bff6964266c700c7b` and `fact-d851de859d62e0793099b0e8` from matching projected spellings. Their exact source occurrences remain separate until their scope is established. [RDF 1.1 Concepts §3.4](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-blank-nodes) · [SKOS Reference](https://www.w3.org/TR/skos-reference/)
4. **D181 assertion versus derivation.** Seven rows carry the same typed proposition as existing canonical derivations but identify an asserted source occurrence without the derivation run. The checked W3C RDF vocabulary bytes match the registered digest and each candidate locator. The stored canonical RDF extraction pins different bytes. Preserve the old derivation and source evidence without changing either origin. In a fixture, inserting the new variant as a second live `kb_fact` creates two active rows and makes the reasoner's exact typed resolver fail. The existing direct-attestation lookup requires an asserted canonical fact and an exact source pin. It does not carry an independent direct attestation for this mixed-origin case. The withdrawal table records an actual removal and cannot stand in for a retained competing assertion. [RDF 1.1 Concepts §3](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-rdf-graph)
5. **D018 and resource dates.** Keep both audited input versions for `kb_domain['engineering']`, whose display values are “Engineering” and “engineering”. The active row stays unchanged. Seven Engineering Resources date keys include six with multiple variants. Keep exact values and their audited origin sets. Assigning an alternative value to the current sealed revision would change what the seal authenticates. No reseal or date change occurred.

| Existing fact ID | RDF vocabulary subject | Candidate Turtle locator |
| --- | --- | --- |
| `fact-0facba41a2c8650401916e44` | `rdf:object` | line 65 |
| `fact-2954266c95a3f46f9f6363eb` | `rdf:value` | line 90 |
| `fact-33db857ea4b099f77acd4509` | `rdf:predicate` | line 58 |
| `fact-64da4ba721edbff0596484c2` | `rdf:language` | line 142 |
| `fact-6db7e0298fca9750f942f551` | `rdf:first` | line 108 |
| `fact-86d25ced7a19008ebef5ce14` | `rdf:subject` | line 51 |
| `fact-cce716143630a04d8797355d` | `rdf:type` | line 32 |

Each candidate citation uses `ed:OC-S001-rdf-syntax-ns` and `OC-S001-rdf-syntax-ns.ttl`. The canonical records share reasoning run `run-9edb4aadbeb6590561993ce9`. The receipt retains both version contexts.

## Apply result

The current schema and entry point cannot store all retained states in the canonical KB without either changing active proof selection, choosing a variant, changing a reviewed seal, or recording a withdrawal that never occurred. The guarded runner therefore has no valid complete apply plan. An ambiguity in a candidate relation cannot justify a new active edge. The verified existing-table occurrence plan for exact direct citations remains separate from these unsupported transitions. Do not add any subset that changes the live proof graph.

The existing fixture suite exercises an actual four-file attached transaction with rollback, exact typed premise links, named and union inverse controls, and direct citation retrieval. Ordinary read-only MCP reports all four aliases available. The checks do not observe a real model turn. No canonical write or replacement checkpoint ZIP occurred.

```sh
uv run --no-sync python -B tools/kb-identity/merge_membership.py \
  --inventory "$INVENTORY" --inventory-sha256 "$INVENTORY_SHA256" \
  --archive "$ZIP" --archive-sha256 "$ZIP_SHA256" \
  --ledger "$AUDIT_LEDGER" --ledger-sha256 "$LEDGER_SHA256" \
  --output "$MEMBERSHIPS" --summary "$RECEIPT"
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_merge_representation.py -v
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_prov_inverse.py -v
```
