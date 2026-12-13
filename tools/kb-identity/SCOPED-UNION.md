# Source-scoped SKOS union occurrences

The ordinary read-only MCP catalog returns all four current projected facts from `ed:OC-S013-skos-owl1-dl`. The selected passage remains `psg-b83fc3a8e7450b897a22d7d1`. The same catalog retrieves the OWL 2 RL class-rule table statement. The original source artifact at line 340 and the independent SKOS vocabulary at line 343 each describe an anonymous `rdfs:range` for `skos:member`. Both artifacts have the exact verified extraction pins already present in the canonical Ontology Engineering database.

| Source | Ordered RDF collection | Private occurrence digest |
| --- | --- | --- |
| `OC-S013-skos-owl1-dl.rdf:340` | `skos:Concept`, then `skos:Collection` | `5fbedef22b35a247829a31c8e0df9d47f7f20b47fbce7424b64efbc8e9d628ff` |
| `OC-S013-skos.rdf:343` | `skos:Concept`, then `skos:Collection` | `8c4a27233f06e7aab05544c93a4a03449ee96e6401c9388c2f866fee19473f3d` |

The verified source graphs each contain an `owl:Class` node, one `owl:unionOf` edge to the list, two anonymous list cells and one named owner edge. The lists have the same structure up to blank-node renaming. Each OWL union denotes the union of the same two named classes. Reordering the RDF list can preserve that OWL meaning and still changes the exact source witness. Different artifacts do not establish common RDF node identity, even when a reader reuses a blank-node label. [RDF 1.1 Concepts §§3.4–3.6](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-blank-nodes) · [RDF 1.1 Semantics](https://www.w3.org/TR/2014/REC-rdf11-mt-20140225/) · [OWL 2 Direct Semantics §2.2.3](https://www.w3.org/TR/2012/REC-owl2-direct-semantics-20121211/#Class_Expressions) · [OWL 2 Mapping to RDF](https://www.w3.org/TR/2012/REC-owl2-mapping-to-rdf-20121211/#Mapping_from_the_Structural_Specification_to_RDF_Graphs)

## Scoped representation and checks

The tested representation keeps the current proposition projection and stores each scope through separate reserved occurrence records. Each scope identifies the exact verified artifact, edition, locator and structural path from the named owner. It retains the ordered list and reifies the owner edge with a private node. The normal fact search, reasoning input and public Turtle export omit private graph records. The MCP `scoped_source_occurrences` field reports the two source occurrences per projected fact. It marks the original passage and the role of the projected statement. It records the one-based list position for a projected union member. The selected proof and old passage stay intact. The occurrence does not assert another live class or add an equality.

An in-memory fixture populated from the verified candidate shapes checks the four projected fact IDs. Each returns exactly two distinct occurrence IDs. It compares the complete before and after public Turtle bytes, selected traces and derived triples. It rejects wrong owners, missing or substituted members, reordered lists, wrong citation scope and shared inbound nodes. Separate artifacts with the same blank labels do not share identity. The evidence attaches to the existing scoped projection and does not add a second live proposition.

## Complete canonical apply

The four current SKOS facts already have canonical source bindings. The new scoped representation qualifies their alternate D181 occurrences in the fixture. These are separate from the 1,342 held canonical source and premise references. The group recheck reproduces all 75 groups and 246,319 candidate memberships. The canonical reference ledger still projects 1,585,333 endpoints and holds 1,342 for qualification. This read-only run confirms all four SQLite integrity and foreign-key checks, the three complete public Turtle fingerprints and the selected Engineering Resources checksum.

An independent unresolved witness is Ontology Engineering fact `fact-02808d818f4b3a8165bd0606`. The selected `owl2rl:scm-sco` v1 trace cites a reflexive premise and the conclusion itself. The earlier grounded check finds no finite witness in the checked scope. Neither the new SKOS representation nor new ingestion metadata supplies a premise for it. The map also retains 16 separate base-dependent SWRL facts. The four asserted cases include `rdf:ID` declarations for latitude and longitude at lines 36–37 and submission cross-references at `#/texts/539`. The repository resolves relative RDF names with a file-base convention. The complete target still needs a source-scoped identity and reference policy for these base-dependent terms and the held proofs. It cannot infer shared identity from a basename or publish a changed source identifier.

The 32 resource date variants change only `reviewed_at`. The earlier tested versioning path keeps the recorded role and uses actual ingestion time separately. It does not change a publisher date, event date, applicability or expiry. Operational timestamps and checksum history do not block admission of qualified knowledge. The unresolved active-source and proof mappings still prevent a complete coherent canonical transaction. The code and tests do not apply a subset, recalculate the current distribution, or prepare a checkpoint ZIP.

```sh
uv run --no-sync python -B -m unittest discover -s tests -p test_scoped_union.py -v
```
