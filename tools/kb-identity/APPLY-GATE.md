# Canonical re-identification apply gate

The current preview has 1,585,333 projected references and 1,342 semantic holds across 780,998 canonical rows. All 1,342 held links resolve to a unique archived record version. The preview still holds 565 fact-source links, 420 fact-trace links and 357 premise links. Controlled Language accounts for 272 and Ontology Engineering accounts for 1,070. Both Engineering databases have zero holds. The reference projection now resolves all 27 previously held meaning links by an existing exported IRI in the owning KB. It retains the original meaning, edition, locator and 26 missing span digests. Entity identity does not certify the meaning’s source text.

## Historical source endpoints and current use

The normal knowledge-search MCP returns the existing citation for DCAT fact `fact-0df87a782f25ea7184faa028` at `OC-S022-dcat3.ttl:219` and PROV-O fact `fact-6b106840e099035313451160` at `#/texts/1753`. The citation output does not report current byte availability or RDF verification. The historical-source preview pairs every affected assertion with one exact preserved passage version, edition and original extraction metadata. It records current uncertainty separately from recorded verification dates.

The 15 DCAT assertions retain the historical RDF extraction pin. The two PROV-O assertions retain the HTML edition and its recorded extraction, with no RDF pin. All 17 are current at the recorded competency date. Their stored premise closures reach 29 and seven dependent facts respectively. An exact historical endpoint supports record integrity only. The existing ontology tables do not provide a separate historical fact graph that follows the existing runtime contract. The reasoner can still use asserted rows inside their validity dates and makes derived rows visible through its active view. A withdrawal row represents a recorded removal. Hold these activation changes while preserving the original records and proof paths. [RDF 1.1 Concepts §3.4](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/#section-blank-nodes)

## Rule transition preview

The existing loader’s change selection identifies nine v1-to-v2 transitions. The rehearsal date comes after the three recorded reasoning dates and carries no production authority. The exact rule bodies, old versions and source passages remain in the plan. A preview of the same transitive SQL over identity-qualified inputs supplies 366 alternate premise pairs for the original 485 held selections. This leaves 119 without an identity-qualified alternate in that preview. The alternate proves selection of existing typed premise versions. Historical validity and finite source grounding remain separate checks. The 181 cycle-dependent positions hold 26 inconclusive source occurrences and 155 without a finite witness in the checked rule scope. [Finite witness bounds](FINITE-PROOF.md)

## Retained candidate dispositions

The retained ledger reconciles the 75 observed difference groups against the pinned inventory. It assigns 96,002 reported typed key/value differences to 246,319 group memberships. The extra 150,317 memberships carry identical audited values and represent additional origins. A repeated value does not authorize an additional insertion. The wider 30,389,201 input occurrences include historical and repeated data and do not define the canonical target.

| Disposition | Distinct reported key/value differences |
| --- | ---: |
| Retain history in its recorded role | 36,238 |
| Retain distinct candidate provenance pending source admission | 57,724 |
| Retain distinct candidate data pending dependency and source admission | 694 |
| Hold provenance variants with the same key | 1,032 |
| Hold assertion or proof variants | 193 |
| Hold other same-key variants | 119 |
| Hold the D018 domain alternative | 1 |
| Keep one LIME proposal and all ten origin groups | 1 |

The independent review groups identical audited values into 16 review batches. D041 has 60,966 additional keys and 570 shared-key value changes. Keep its extracted passages, temporary review decisions, facts and withdrawal records in their distinct roles. D181 has 273 additional keys, 783 same-key variants and 15 possible meaning aliases. The possible aliases need identity proof. The 62 Engineering Resources groups cover eight single-run and four two-run lineage sets, including mapped subsets. Their 32 changed date variants span seven keys. Six keys have multiple values. Retain each cited original value and its origin until a dated record supports a specific applicable value.

## Decisions that affect a write

| Decision | Exact scope |
| --- | --- |
| Historical representation for unresolved active facts | DCAT and PROV-O cases plus unresolved cyclic traces. Decide how to preserve their current output and historical proof paths when an active replacement lacks source confirmation. |
| Domain and meaning identity conflicts | D018 domain label replacement and D181 same-key meaning or assertion variants. Keep both documented alternatives until the owner approves any active selection. |
| Relation between date variants and active resource records | Six multi-value Engineering Resources date keys. Record which reviewed values apply to each edition and retain the historical variants. |
| Activation contract | Select a rule effective date and approve the exact source, derived-result and index parity receipts after final closure of the target map. |

The two verified direct PROV-O and OntoLex attestations have their own pending fixture-backed mapping. Apply both only via the existing typed occurrence representation and plural MCP lookup. Keep their distinct passage ownership. Reification alone contributes no domain inference.

## Proposed in-place transaction sequence

1. Quiesce normal writers and serving processes for the four pinned files. Verify current Git blobs, file bytes, SQLite sidecars, foreign keys, integrity, index contract and every row/version input. Preserve the previously verified evidence archive.
2. Freeze the exact admitted target ledger, including source status, availability, reference rewrites, rule validity dates, historical trace links, index keys, public IRIs and the two direct attestations. Require twice-identical simulation. Keep unresolved transitions at their original state. Stop a write if any required canonical dependency still lacks a faithful target or the target would remove an active result.
3. Check the actual multi-file transaction prerequisites. SQLite’s atomic attached-database commit needs a file-backed main database and rollback journaling. If the files or environment cannot meet the atomicity requirement, record the blocker before writing. There is no schema change or copied working database in this plan.
4. In one approved transaction, defer supported foreign keys and verify every expected old row by primary key and fingerprint. Apply the ordered target statements to parents, version records, child/reference rows and affected indexes. Preserve all admitted history. Use transaction-safe statements produced from the approved loader plan. The current public loader owns its own commit scopes and must not run as a nested writer. Keep cross-KB references in the target validation because SQLite foreign keys operate inside each database schema.
5. Before commit, check integrity, foreign keys, typed uniqueness, exact row membership, index membership and representative search, closure and source results. Confirm rule version windows, direct versus derived attestations, stable preferred labels and precise prior-result parity. Roll back on any discrepancy. Resume normal serving and record the local commit only after the approved transaction and serving checks pass. [SQLite ATTACH database transactions](https://www.sqlite.org/lang_attach.html)
