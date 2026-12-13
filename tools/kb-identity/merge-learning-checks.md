# Committed SQLite comparison and merge checks

`in_place.py --compare` reads the exact input files listed by an operator. Each input names a database alias, a checkout-relative SQLite file locator and a SHA-256 digest. Each alias selects tables with typed primary keys. The runner resolves the tracked MCP catalog, checks the catalog against the four canonical paths and pins the catalog digest in each destination binding. The runner groups byte-identical inputs by destination and compares each group once. The receipt retains every exact locator.

The reader accepts direct rollback-mode SQLite main files. It checks the header, file identity, main-file digest and sidecar absence before and after reading. WAL-mode headers and pending or uncertain sidecars require an explicit committed-view procedure. The reader blocks them and identifies the affected input. It never checkpoints or opens a copy.

```sh
uv run --no-sync python -B tools/kb-identity/in_place.py \
  --checkout "$PWD" --compare manifest.json
uv run --no-sync python -B tools/kb-identity/in_place.py \
  --checkout "$PWD" --compare manifest.json --previous-comparison earlier.json
```

A version 1 comparison manifest supplies `inputs`, `tables`, and optional `edges` and `citations`. Each input supplies `database`, `locator` and `sha256`. The `tables` object maps aliases to table-name arrays. Each dependency edge names its dependency and dependent as stable strings. To address an input locator in an edge, use the compact JSON encoding of `[database,locator]`. The runner invalidates changed locators and typed record keys and follows old and current edges, including changes that affect only edges. Use the compact JSON encoding of a receipt row’s `key` for its dependency node. Add `--previous-comparison-sha256 DIGEST` to reuse a prior receipt that the operator verified. The runner checks the current data, target binding, policy, cited bytes and dependencies before reuse. A prior receipt without a digest supports invalidation analysis only.

The receipt distinguishes exact matches, new typed records, revisions, verified additional citations, processing metadata changes and unresolved results. Explicit revision keys cover `resource_revision` and `kb_inference_rule`. The revision classification checks that the candidate retains every prior row exactly. It grants no revision approval. The two engine row timestamps qualify as processing metadata. Dates that carry expiry, validity, review or source meaning retain their actual values and require separate policy when they differ.

A citation review binds the exact fact and input locator to its prior and additional source evidence. Each source names the original artifact and digest, the extracted output, its exact verified edition and run, and the selected passage span. It also names the RDF graph, effective document base, claim, scope, applicability and reviewed origins. The verifier recomputes the span and matches the exact typed statement in its source graph. It accepts no source evidence that borrows the output digest of another run. A derived fact also requires the exact selected rule, version, run, earlier premise order and independently sourced leaves. A different finite route does not certify the selected trace. The receipt records held evidence with its exact input and reason.

A version 2 identity plan includes `bindings` from the comparison receipt and a `comparison` object with the manifest and SHA-256 of the canonical JSON receipt. The runner recalculates that receipt inside the transaction and checks the existing parity receipts before admitting identifier and reference edits. A comparison classification alone grants no write authority. Version 1 continues to accept the existing identity-only plan format. The runner applies the approved edits in the existing attached transaction and returns its receipt after commit. The runner has no separate progress store to advance on failure. A version 2 replay that has the exact approved resulting state and original input bytes returns zero updates. A different result fails its full-state check.

```sh
uv run --no-sync python -B -m unittest discover -s tests -p 'test_*merge*.py'
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_in_place.py
```
