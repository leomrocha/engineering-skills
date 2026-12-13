# In-place transaction runner

The runner accepts a pinned identity-only plan for the existing four canonical files. A read-only rehearsal checks plan prerequisites and declared foreign-key coverage. The apply path uses one attached SQLite transaction, deferred foreign keys, rollback journaling and full schema, row and index-state verification before commit. The runner performs only declared identifier-key and foreign-key updates. It does not alter non-key payloads, dates, rule versions, source status, graph membership or authority.

The owner-approved plan must name all four files, the old file digests, the exact before and expected after table fingerprints, and every old row fingerprint and identifier edit. Separate receipt files must cover the exact plan target for alias and index parity, typed graph parity, active and historical results, citation and source status, dynamic rule references, and retained dispositions. The caller pins the complete approved plan digest. These receipts are independently verified inputs to the runner. The runner does not produce semantic approvals. It rejects any unresolved prerequisite, old row or file mismatch, overlapping destination key, omitted declared edge, or unexpected resulting schema or row state. It also rejects pure rekeys of content covered by a reviewed Engineering Resources seal.

The current production ledger cannot supply passing receipts. Run only the synthetic fixture and read-only checks in this stage.

```sh
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_in_place.py -v
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_finite_proof.py -v
uv run --no-sync python -B tools/kb-identity/in_place.py --help
```

The fixture creates four small databases from SQL. It checks asserted and derived results, edition metadata and premise links after rekeying. It verifies deterministic read-only preconditions and byte-identical restoration of all four files when target verification fails. Separate in-memory ontology fixtures use the existing loader to rehearse all nine dated rule transitions. The rule fixtures retain the original v1 SQL and source passage metadata.

## Key-sensitive production consumers

1. The read-only baseline fingerprints all existing asserted and derived Turtle output in the three ontology databases and the ordinary resource `get` output for all 2,844 resource revisions. It reconciles 780,998 canonical archive rows to those four baseline files. It cannot exercise code through new live keys before an approved write.
2. Turtle export still derives graph identifiers from storage keys for 529 IRI-less entities and 504 meaning nodes of entities with multiple meanings. The stable label code preserves the established label choice. A full rekey also needs an explicit stable exported identity for these nodes. A blank node occurrence whose source identity remains uncertain cannot acquire a new graph-wide equivalence merely from its archive key.
3. Engineering Resources has 168 stored review seals, with one matching the present distribution under the actual checksum function. The checksum includes content keys. An identifier-only edit under that checksum changes the reviewed byte stream even when every reference is rekeyed and every procedure assertion stays the same. A new reviewed seal contract must preserve the old seals and their original meaning. The identity-only runner refuses to rewrite this sealed content. [SQLite transaction requirements](https://www.sqlite.org/lang_attach.html)
4. The nine historical v1 rule bodies compute some premise IDs from RDF terms. Fresh reasoning also clears prior derived facts, traces, premises and runs under the existing engine. Rekeying the existing trace IDs is separable from replaying that history. A fresh run is not a preservation step. The approved transition must preserve old proofs and choose the new version's effective date without requiring legacy ID redirects.
5. The 17 uncertain DCAT and PROV-O assertions retain exact archive keys, source references and existing current status. A technical reference rekey can preserve those facts and dates without describing their source as verified. Changing which earlier proofs the engine can use would alter behavior and remains a separate semantic gate. The two verified direct PROV-O and OntoLex attestations use their exact separate contexts. Their previously qualified occurrence mapping makes no extra domain inference.

## Version 2 committed comparison

Version 2 binds the identity plan to a reviewed comparison of committed inputs and the resolved canonical catalog. The runner checks the comparison inside the existing transaction. The comparison command opens the databases read-only, reports typed dispositions and evidence gaps, and accepts an earlier receipt for dependency invalidation. The writer retains identifier-only authorization. [Committed SQLite comparison and merge checks](merge-learning-checks.md)
