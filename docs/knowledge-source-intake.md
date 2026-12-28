# Index reviewed source evidence

## Index declarations and imports in the selected knowledge base

Register the code member in the source list with its repository-relative `member_path`, exact SHA-256 digest and full Git commit. The entry can supply the commit or inherit it from its registered archive parent. Set `KNOWLEDGE_DB` to the authorized SQLite file. Prepare and import with the existing discovery commands.

```sh
uv run --offline --no-sync python -B kb/discovery.py prepare-many --source-list sources.jsonl --out tmp/source-selection
uv run --offline --no-sync python -B kb/discovery.py import-many --db "$KNOWLEDGE_DB" --selection tmp/source-selection/discovery-selection.json
```

Discovery retains the original searchable lines and adds typed discovery observations for supported declarations and imports. Each typed observation gives its language, parser, commit, file digest, exact line range and byte range. Read the record with the normal discovery reader and reopen that byte range from the pinned original. The reported byte range uses zero-based offsets and an exclusive end. The line range uses one-based inclusive endpoints. The reader reports missing commits, unsupported syntax and unverified import targets as searchable gaps. A declaration records what the source contains, and the extractor does not execute the source or establish the target of an import.

Import an exact retry into the same selected database using the retained selection. Keep the earlier registration when adding a reviewed edition for changed bytes. Select the new edition with the source-list continuation. A source digest mismatch pauses that source while other eligible sources remain available.

## Combine independently prepared PDF selections

Prepare each physical page selection through the existing PDF batch command. A new selected passage uses its pinned source and physical provenance with the exact span digest. This keeps two different spans on the same page distinct even when two batches each start with their first span. Retained span maps preserve their earlier passage IDs and coordinates. Review the current span map before citing a passage in the batch records. When two observations have different text, the reader preserves both observations with their original locators.

## Review OWL cardinality proof

The six OWL 2 RL maximum-cardinality rules require the `xsd:nonNegativeInteger` datatype on their zero or one premise. Review the rule version and its premise datatype in the reasoner proof. Use the supplied as-of date when the question requires date-specific applicability. The Table 8 catalogue lists the unsupported datatype value-space rules with their source locators. See [OWL rule coverage](../kb/ONTOLOGY.md) for the existing rule-loading and proof instructions.
