# Finite witnesses for historical cyclic premise traces

A stored cycle says something about the historical proof selection. It does not establish either the truth or the falsity of the RDF conclusion. For subclass chains, the applicable rule is `scm-sco` in OWL 2 RL/RDF Table 9. A reflexive or symmetric edge can follow from independent premises. A trace that cites its own conclusion supplies no independent premise. These cases retain the original trace and separately record a proposed finite witness. [OWL 2 Profiles §4.3](https://www.w3.org/TR/2012/REC-owl2-profiles-20121211/#Reasoning_in_OWL_2_RL_and_RDF_Graphs_using_Rules)

The normal MCP `facts` lookup returned one derived hit and zero direct attestations for each witness. Ontology Engineering's `fact-0029f36603fedec110bf2c29` returned two stored supporting premises. Controlled Language's `fact-0059a67340cecc1bf7cb419b` returned three. The stored trace included self-support. Direct citation and derived support retain their distinct roles. The alternate witness also remains derived.

## Read-only rehearsal

Run against the verified preservation archive, inventory and source-graph proof.

```sh
uv run --no-sync python -B tools/kb-identity/finite_proof.py \
  --checkout "$CHECKOUT" --inventory "$INVENTORY" --archive "$ZIP" \
  --archive-sha256 "$ZIP_SHA256" --graph-proof "$SOURCE_PROOF" \
  --graph-proof-sha256 "$SOURCE_PROOF_SHA256" --output "$REPORT" \
  --extended-proof "$CANDIDATE_SOURCE_PROOF"
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_finite_proof.py -v
```

The checker fingerprints all four tracked databases and opens the relevant files in immutable read-only mode after excluding sidecars. It records exact strongly connected components and outward premise links. It starts each proof from currently active asserted rows with a recorded edition, locator and verified extraction pin. A structural term also requires one independently verified occurrence across its active asserted uses. A repeated term with an unresolved or different occurrence stays held. This check does not equate blank nodes across documents. [RDF 1.1 Concepts §3.4](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-blank-nodes)

In each round, the supported exact rule bodies can see only earlier grounded facts. The transitive cases must match the pinned original rule body and use the reviewed two-edge form to construct the alternate proof. The other patterns must match the stored and generated positive SQL. The entity-only slice excludes lexical-only literal joins. A selected conclusion must match exactly one existing typed fact and the recorded rule family and version. All premises must resolve to earlier rows. The checker carries term-bearing asserted leaves and verifies each candidate record-version ID through the existing projection. A source term can enter the extension only when all its occurrence slots and every earlier witness step qualify. A failed witness search stays unresolved in the checked rule and source scope.

| Knowledge base | Structural positions reaching a stored cycle | Finite positions projected | Positions held | Stored cyclic components across all facts |
| --- | ---: | ---: | ---: | ---: |
| Controlled Language | 1,989 | 1,962 | 27 | 1,651 |
| Ontology Engineering | 613 | 459 | 154 | 423 |
| Total | 2,602 | 2,421 | 181 | 2,074 |

Both Engineering files have zero positions in this cohort. Controlled Language's remaining positions include 14 without one conclusive source occurrence and 13 without a finite witness in the checked scope. Ontology Engineering's corresponding counts are 12 and 142. The 181 positions are a subset of graph holds. They do not prove that 181 source or domain assertions are invalid.

An extended proof may be passed to the reference projection using its exact verified digest. The separate premise plan accepts `--candidate-date` and checks the existing loader's exact expected rule changes, source passages and historical effective dates without invoking its writer. Three changed rules in each of three ontology databases produce nine candidate transitions from v1 to v2. The fixture verifies that the v1 body and rule ID survive and that v1 closes when v2 becomes effective. The reported rehearsal date is hypothetical. Production still requires the agreed effective date and a way to retain original trace history when new proof is activated. There is no write approval from this diagnostic.
