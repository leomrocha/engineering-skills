# Transitive premise IDs and stored rule versions

## Typed rule output

The supported OWL 2 RL rule families `prp-trp`, `scm-sco` and `scm-spo` compose two active entity edges. Each result cites the actual stored version IDs of those edges. `prp-trp` also cites the active transitivity declaration. Every cited row exists before the rule writes its current batch. The engine computes longer chains in later rounds. A rule that computes a conclusion already in the store selects that row by its typed RDF tuple. The tuple includes object kind, datatype and language. Multiple rows for one typed tuple cause an error. A newly derived tuple uses the existing ID allocator. The reasoner has no redirect from an old premise ID.

The earlier SQL computed intermediate premises from lexical terms using `fact_id`. It could emit a prior ID after renumbering, or choose a reflexive edge as the proof of its own conclusion. The new result chooses an actual pair of witnesses in stable order. It can derive a reflexive conclusion from an asserted cycle. Its proof still points to earlier active rows. The fixtures test three-edge chains, alternate paths, cycles, removed and expired premises, and expired or removed transitivity declarations. They also exercise subproperty propagation and preserve the specified conclusions and competency results in the comparison with the old rules.

The test for an expired asserted tuple reuses its exact reidentified row when the rule proves the tuple again. Generated IDs for new derivations retain the existing allocation policy. A migration that changes that policy needs to qualify new allocations separately.

## Installed rule versions

The canonical ontology databases each hold version 1 of these three rules. Those nine stored body hashes match the original code exactly. The resource database has no stored ontology rule bodies. The preflight records exactly which versions require the new body. The existing rule loader must add version 2 at the approved transition date and close version 1 at that date. A fixture exercises this versioning path and retains the original body and rule ID. The code change alone leaves the actual stored versions intact. Historical proof rows remain original evidence. Recomputing an old rule version after physical renumbering needs a historical proof policy because its SQL still synthesizes the original IDs.

The read-only canonical check projects exact record-version keys into a temporary view over the original immutable database. It checks the current rule inventory, the chosen declaration and both typed premise edges, and the presence of each result in the recorded active facts. No temporary database file or data copy is needed. With a pinned source-graph proof it uses the same occurrence-aware identity mapping as the reference audit. A projected witness can still contain a graph-scoped record whose identity is held.

```sh
uv run --no-sync python -B tools/kb-identity/premise_gate.py \
  --checkout "$CHECKOUT" --inventory "$INVENTORY" \
  --archive "$ZIP" --archive-sha256 "$VERIFIED_ZIP_SHA256" \
  --source-proof "$SOURCE_PROOF" --source-proof-sha256 "$SOURCE_PROOF_SHA256" \
  --output "$REPORT"
uv run --no-sync python -B -m unittest discover -s tests -p test_reidentified_premises.py -v
```

Source semantics for the three rule families come from the W3C OWL 2 RL/RDF rules for property transitivity, subclass transitivity and subproperty transitivity. The two exact direct-source attestations remain the separate case in the [identity preflight notes](README.md#direct-assertion-provenance-gate). They do not change the proof-selection rule. [OWL 2 Web Ontology Language Profiles §4.3](https://www.w3.org/TR/2012/REC-owl2-profiles-20121211/#Reasoning_in_OWL_2_RL_and_RDF_Graphs_using_Rules)

## Verified projection result

The four database digests matched before and after the read-only runs. Across the three ontology databases, the new transitive queries selected 9,905 concrete witnesses. Every emitted premise resolved to the matching typed projected row. Every selected conclusion existed in the recorded active rows. The current corpus has no active witness for the declared-transitivity form, so its declaration, expiry and removal controls come from the in-memory fixture. Subclass and subproperty witnesses use the actual corpus.

The pinned source-occurrence proof increased witness sets with all premise identities qualified from 3,980 to 6,510. The remaining 3,395 depend on held identities. These counts measure candidate witnesses in the recorded active facts. They neither supersede historical proof rows nor establish that the complete retained corpus qualifies for a write.
