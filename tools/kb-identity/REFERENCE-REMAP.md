# Proposed record reference rewrite check

Run the check against the pinned preservation ZIP and inventory. The default selection covers the four groups that match the current canonical database files. The optional checkout argument checks the current MCP alias paths and reads existing full-text index keys through immutable, read-only SQLite connections. A group selection checks retained evidence separately from the canonical projection.

```sh
uv run --no-sync python -B tools/kb-identity/remap_review.py "$ZIP" "$INVENTORY" \
  --archive-sha256 "$VERIFIED_ZIP_SHA256" --canonical-root "$CHECKOUT" --output "$REPORT"
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_remap_review.py -v
```

The program reads the declared foreign-key column order and transforms each link into a scoped target identity and an exact target version. For a composite link, it retains the complete legacy tuple in the proof fingerprint, including revisions or sequence positions. It checks every resulting version against the independently indexed target rows. It reports optional nulls and global document sentinels separately. It retains the original row and provides a canonical serialization fingerprint of the proposed edges. A missing target, an ambiguous tuple, or an identity that needs more evidence cannot clear the write gate.

## Canonical reference census

| Archive group | Canonical alias | Current rows | Projected references | Held references |
| --- | --- | ---: | ---: | ---: |
| D052 | engineering | 67,107 | 127,211 | 7 |
| D062 | controlled-language | 102,610 | 190,713 | 13,962 |
| D066 | engineering-resources | 313,788 | 597,737 | 427 |
| D089 | ontology-engineering | 297,493 | 646,975 | 9,643 |
| Total | Four canonical files | 780,998 | 1,562,636 | 24,039 |

The tool checks 1,727,777 reference slots across these current files. The other slots contain 133,925 optional nulls and 7,177 global document sentinels. Evidence groups outside this canonical table overlap and include historical alternatives. Their row occurrences use a separate denominator. The held references lack a verified source identity in 8,074 cases or a verified target identity in 15,965 cases. The resolved references include 2,844 resource FTS pointers and 2,716 statement FTS pointers. The underlying index structures remain unchanged. The held references affect 24,039 source rows, including 15,965 rows whose own identity qualifies for review. A separate check confirmed the canonical inventory schema against all 157 table key declarations and 218 foreign-key contracts in the pinned databases.

A divergent evidence sample covers 73,508 row occurrences from D018, D041 and D181. It projects 77,381 references, qualifies 69,667 optional null slots, and holds 102 references. This sample records evidence context for those groups. Admission of those rows into a final retained set requires a separate decision.

## Dynamic consumers and limits

- `kb/reasoning.py` compiles subject, predicate and entity-object rule operands from typed slots. A literal with the same spelling as an entity stays a literal. The synthetic test gives the compiler an explicit local-term mapping, evaluates the rule against the same facts after rewriting the resource ID, and checks the new conclusion.
- The canonical ontology-engineering inventory has 140 distinct-per-rule structured matches and 48 fixed-SQL lexical matches to owner entity keys. Every match expands to the same public IRI already declared for that entity. The projection retains the public RDF term. The fixed-SQL lexical findings do not identify a typed local-identifier substitution.
- `kb/owl2rl.py` constructs some premise keys using calls to `fact_id`. A synthetic acyclic two-edge graph reproduces a missing-provenance failure. After both stored premise IDs change, the unchanged transitive query still emits the original computed premise IDs, which resolve to zero new records. The result demonstrates that this consumer needs a lossless proof strategy before live record ID changes. The current files contain 45 fixed-SQL rule rows across the ontology aliases. Nine of those rows have 18 lexical call sites for `fact_id`.
- `kb/ontology.py` derives passage, concept and meaning keys from statement IDs during migration. The curated-record export also recognizes those prefixes when it excludes generated rows. The census finds 15 current passages with an exact statement-derived key shape, with zero matching generated entity, meaning or meaning-form keys. It also accounts for 44 statement rule versions and 83 case-rule premises in the resource layer as separate predicate contracts. These counts give the writer and exporter the exact scope for qualification. It does not infer a generated row from a spelling match alone.
- `kb/mcp-catalog.json` binds each canonical alias to its exact existing file. The file map carries no per-record redirect. Cross-catalog matches require explicit identity and provenance evidence.
- The existing statement and resource index builders derive their keys from the corresponding statement or resource-revision rows. A synthetic FTS test changes the statement key, observes that the old index loses the join, and restores the expected result with the proposed key. The projection checks target membership for the original index keys, while a future candidate must check the actual index rebuild against the new consumer contract.

Source graph identity, computed premise selection, provenance alternatives, the treatment of generated keys, and the exact membership of retained candidate groups still require qualification. The preflight keeps the canonical-write gate closed.

## Exact recovery of held references

Add `--source-proof "$SOURCE_PROOF" --source-proof-sha256 "$PROOF_SHA256"` to qualify exact source-graph positions from the independent graph receipt. The remap checks the receipt digest, canonical database digest, asserted slot and local term, pinned extraction digest, edition and original source locator. For derived occurrences it also checks the reported assertion leaves and the corresponding premise passage set. The candidate fact identity changes only if every structural position has a verified occurrence. Typed literal contents stay unchanged.

The Engineering Resources statement bridge qualifies 427 local concept identities for the current owner. Each concept has an exact statement key, generated meaning and passage, own statement section, matching textual definition, and unique emitted RDF identifier. This is an identity of the statement-backed record, with the existing generated RDF identifier held stable. It does not merge same-label concepts across owners.

The two asserted Engineering IV&V relationships have an exact bound owner and edition. The check matches the pinned NASA PDF and verified extraction digest, all four source loci and span digests, three scoped local classes with their own domain definitions, and the existing typed `kb:ivvPrimaryActivity` property. The candidate identities preserve the same URNs the Turtle exporter emits for those local classes. The check leaves global domain and range axioms outside this case.

| Archive group | Canonical alias | Previously held | Recovered | Still held | Projected references |
| --- | --- | ---: | ---: | ---: | ---: |
| D052 | engineering | 7 | 5 | 2 | 127,216 |
| D062 | controlled-language | 13,962 | 8,722 | 5,240 | 199,435 |
| D066 | engineering-resources | 427 | 427 | 0 | 598,164 |
| D089 | ontology-engineering | 9,643 | 6,531 | 3,112 | 653,506 |
| Total | Four canonical files | 24,039 | 15,685 | 8,354 | 1,578,321 |

All original 24,039 held edges have a source table, source field, target table, source and target identity states, and a current recovery disposition. This profile counts 2,698 held fact source references, 2,439 held proof-trace links, 2,588 held premise links, and 629 held meaning links after recovery. The fact holds include 2,682 graph-dependent records and 16 file-IRI records. The date classification uses the owner's competency check date. It reports assertion and derivation roles separately. A date-eligible proof edge still needs a valid reconstructed proof. Historical snapshot membership and retained candidate rows do not become active with this check.

The 16 file-IRI facts are in Ontology Engineering. Twelve are derived and four are asserted. The assertions have two recorded source contexts, the SWRL document and the supporting example file. These source bindings stay in the ledger. The Turtle exporter currently recognizes a restricted set of absolute URI schemes. Treating the imported file identifiers as ordinary public IRIs during remap would change the current export and source-base contract. This case needs an explicit named-identifier and base-URI decision before it can qualify.

The read-only check does not resolve all retained-data admission decisions, source history or consumer changes. It keeps the canonical-write gate closed.

## Further qualification

The two remaining Engineering definition anchors reproduce the reviewed text against NASA-STD-8739.8B, approved 2022-09-08. Safe State uses §3.2, printed and PDF page 15, Docling `#/texts/285`. System Safety uses §3.2, page 18, Docling `#/texts/312`. The projection records these anchors alongside the exact shared historical locator and span. It leaves the historical passage intact.

The [finite-proof check](FINITE-PROOF.md) contributes separately qualified occurrences after the named-edge check. The engine projects the versioned conclusion and all earlier premises without changing a stored assertion or its historical trace.

An IRI-less ontology entity with an already exported scoped QName can have a stable named identity. The projection checks the existing prefix contract and uniqueness in the owning KB, requires each attached meaning to retain a located, pinned source citation, and plans the exact named IRI for the target. It does not merge entities across KBs with a shared namespace or collapse any of their meanings. The target must carry the emitted IRI explicitly if the storage ID changes. Otherwise Turtle export will derive a different IRI from the new key. [RDF 1.1 Concepts §3.2](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-IRIs)

A separate read-only check of the existing Turtle selector finds one Ontology Engineering entity and language for which sorting canonical forms by the proposed meaning *version* keys changes the preferred label. The current exporter picks the first canonical form by meaning ID and does not have a separate priority field. The identity-key order retained the existing preferred label for the checked corpus. A target that stores version keys needs a precedence-preserving qualification before applying that rekey. The named-entity projection alone does not authorize a change to preferred labels.

| Canonical alias | Current rows | Holds before this stage | Projected references now | Holds now |
| --- | ---: | ---: | ---: | ---: |
| Engineering | 67,107 | 2 | 127,218 | 0 |
| Engineering Resources | 313,788 | 0 | 598,164 | 0 |
| Controlled Language | 102,610 | 5,240 | 204,383 | 292 |
| Ontology Engineering | 297,493 | 3,112 | 655,541 | 1,077 |
| Total | 780,998 | 8,354 | 1,585,306 | 1,369 |

The 6,985 newly projected references include 354 from the NASA and named-edge checks, 6,031 from finite witnesses, and 600 from 500 curated named entity anchors. The remaining 1,369 include 565 fact-source links, 420 trace links, 357 premise links and 27 meaning-to-entity links. The ontology source-graph tally counts 658 held positions. Of these, 181 still reach historical cycles without a qualified replacement, 126 have unresolved duplicate source occurrences, 253 depend on unresolved asserted occurrences, 81 have multiple qualified direct origins, 15 retain a mismatched DCAT digest and two lack an RDF extraction pin. These counts use different units.

The 27 meaning links represent 24 local entities and eight source documents. Twenty-six meanings lack a recorded span digest. The other meaning belongs to a named entity with a second, unresolved source citation. The preflight keeps both meanings. The canonical projection covers 780,998 rows. The preservation inventory contains 30,389,201 input occurrences, including overlapping and historical groups. The 75 observed difference groups still require explicit retained-state decisions before there is a complete target map. The two independent PROV-O and OntoLex citations remain a separately represented pending case.

## Preferred labels after rekeying

Turtle export chooses the first canonical spelling by exact Unicode code-point order within one entity and language. The selector uses no record key, Unicode normalization, case folding, translation or synonym inference. Alternate and hidden labels retain the existing disjointness checks. Identical spelling does not join entities. The BFO `BFO_0000054` control keeps “has realization” in English after exchanging the relative order of the version keys for its two meanings. Before and after this code change the complete Turtle bytes, including derived facts, match on all three canonical ontology databases at their recorded dates. Stable lexical ordering is this exporter’s choice. SKOS supplies the per-language uniqueness and property disjointness constraints. [SKOS Reference §5.4](https://www.w3.org/TR/2009/REC-skos-reference-20090818/#L1567)
