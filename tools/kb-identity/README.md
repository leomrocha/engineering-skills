# Knowledge base identity preflight

The preflight reads a checksum-pinned preservation ZIP and its verified schema inventory. It computes a typed identity and an exact record-version identity for each logical row. The program binds each compact mapping to its original table stream, column order, legacy key and originating database digest. The output contains the ordered map digest for each stream and origin context. The digest covers each legacy key, proposed identity and exact record version. It does not replace the underlying lineage. The program reads no SQLite file and creates no database. It creates an output report only when every input stream passes its row and digest checks.

Run from the repository root with the project interpreter.

```sh
uv run --no-sync python -B tools/kb-identity/preflight.py "$ZIP" "$INVENTORY" \
  --archive-sha256 "$VERIFIED_ZIP_SHA256" --output "$REPORT"
uv run --no-sync python -B tools/kb-identity/reference_review.py "$ZIP" "$INVENTORY" \
  --archive-sha256 "$VERIFIED_ZIP_SHA256" --output "$REFERENCE_REPORT"
uv run --no-sync python -B -m unittest discover -s tests -p test_kb_identity_preflight.py -v
```

Use a new output path for each run and compare the outputs byte for byte. The inventory supplies the four pinned canonical files, origin groups, table schemas and exact table stream bindings. A pinned archive with a different group, column set, row digest or count stops preflight. This corpus excludes the protected unreadable database, D101, and four fixture groups, D102, D150, D182 and D191. Candidate decisions and historical records stay in the logical input. The preservation index records historical edition digests without held representations.

## Typed identities

The identity table gives each record type its own starting key. Entity kind and public IRI come before lexical labels. A lexical form keeps its exact spelling and language, separately from the senses that use it. Rule versions, checklist revisions, occurrences, original representations and review records have distinct keys. A final identity decision may require the original lifecycle, scope, source or ordering evidence. The map uses the owning KB and typed key. Its record-version key also includes the exact source row digest.

The RDF projection separates named IRIs, exact literal lexical values, datatype and language, local terms, and graph-scoped structural nodes. It separates the typed proposition from assertion origin, direct passage, reasoning run and validity. The reference review records edition contexts for asserted expressions and missing direct contexts for derived occurrences. A current registered digest is evidence to check against the originating graph. It does not assign graph ownership to an earlier rendition. Structured rule terms and fixed SQL literals remain separate review classes. Literal SQL matches can indicate references and need a reviewed binding.

## Direct assertion provenance gate

Fact `fact-994502a97fd93aa196cf39ff` records the triple `rdfs:isDefinedBy rdf:type owl:AnnotationProperty`. The exact PROV-O OWL input, Recommendation 2013-04-30, has the triple at `OC-S021-prov-o.owl:120`. The exact OntoLex OWL input, Community Group Report 2016-05-10, has it at `OC-S015-ontolex.owl:78`. The source audit validated both registered byte digests and RDF graph membership. The currently configured MCP route returns one asserted fact with the OntoLex passage. The candidate database directly cites PROV-O. Both passage rows lack a statement ID in their original databases. The canonical MCP returns an unknown source ID for the candidate passage and an error when the same canonical passage ID is sent to the statement source action.

RDF Concepts §3 defines the RDF graph as a set of triples. The source graph identity and where each graph explicitly supplies the triple remain separate questions. RDF Concepts §4 states that a dataset has a default graph and may have distinct named graphs. OWL 2 Direct Semantics §1 treats declarations as syntactic information, and the Structural Specification §5.8 defines their typing role. Preserve the explicit input graph triple and its graph evidence even when it adds no separate OWL consequence. PROV-O §3 gives source, activity and derivation vocabulary. A PROV-O document that directly states the triple supplies a source assertion. Its citation does not make that assertion an inference from the OntoLex statement.

[W3C RDF Concepts](https://www.w3.org/TR/2014/REC-rdf11-concepts-20140225/) · [OWL 2 Direct Semantics](https://www.w3.org/TR/2012/REC-owl2-direct-semantics-20121211/) · [PROV-O](https://www.w3.org/TR/2013/REC-prov-o-20130430/)

The existing `ontology.load` writer derives one fact ID from the typed triple. `kb_fact.passage_id` stores one direct passage. `fact_source_passage` adds sources reached through a reasoning proof. `statement_relationship` joins two source statements. Neither passage has a source statement link, and adding an indirect statement relation cannot supply a second direct attachment to this fact. `source_representation` identifies bytes and editions. The schema defines no graph or fact-to-source association that can return both independent direct assertions through the current fact path. For a triple with nullable datatype and language, SQLite can accept an alternate physical ID despite its composite unique constraint. The normal writer, reasoning rules and existing readers rely on the computed fact identity. A second artificial fact ID would change that contract.

Proposition for review: retain one proposition identity and add a typed direct assertion-to-passage association. Preserve both exact passage and edition locators and distinguish direct assertion records from derived proofs. Require the writer, fact retrieval, proof handling and source lookup to demonstrate this distinction before approving any schema or data change. Existing code in this directory introduces no schema, authorizes no write, and leaves the redirect disabled.

### Reification control

RDF 1.1 Semantics Appendix D.1 describes an RDF reification as referring to a concrete realization of a triple. Reification does not entail the described triple, and the triple does not entail a reification. The informative appendix leaves how a graph IRI identifies a graph outside RDF semantics. The associated Engineering Skills procedure retains the issuer, edition, locator, limits and applicability for each source. See [knowledge search](../../skills/knowledge-search/SKILL.md) and [ontology records](../../kb/ONTOLOGY.md#records).

A synthetic test used existing ontology rows to store two `rdf:Statement` occurrence descriptions with separate fixture passages. The normal reasoning pass did not infer the described triple. Turtle export and RDF parsing retained both descriptions, and the local fact table retained each description's own passage. The flat Turtle export has no named graph or direct second-passage association for the proposition. When the test separately asserted the proposition, the existing source view returned one direct passage. The original retrieval control did not interpret a provenance-bearing reification as a second direct source for the original fact. The control does not establish that the existing pipeline can round-trip the source graph, direct evidence role and citation through import and MCP. Keep that encoding as a proposal pending a typed contract, round-trip and retrieval checks.

[RDF 1.1 Semantics Appendix D.1](https://www.w3.org/TR/2014/REC-rdf11-mt-20140225/#reification)

To inspect one deterministic map entry, add `--entry GROUP TABLE ORDINAL` to the preflight command. Ordinals start at one within the verified table stream. The result gives the archived member, old-key fingerprint, typed identity and version identity. The report rejects an existing output path.

### Plural evidence lookup using existing tables

MCP fact results keep the original `passage_id`. The `direct_attestations` array reports direct sources that match the reviewed RDF/XML evidence pins. The `inferred_support` array reports passages from the existing proof view for derived results. An empty direct array means the call found no reviewed pin for that result. The legacy primary passage remains available in that case.

The reviewed pin binds a KB alias to an exact normalized RDF triple, a publisher edition and locator, a source representation digest, and the original validity interval. The loader's existing `src_extraction_record` row must confirm the exact RDF source digest. The secondary occurrence uses `rdf:Statement`, `rdf:subject`, `rdf:predicate` and `rdf:object` at one passage and validity interval. Its identifier derives from the reviewed evidence pin without internal record IDs. The verifier requires exactly one value for each of the four statements, and a unique passage for the reviewed coordinates. A label match or a reification by itself contributes no direct attestation.

The two registered RDF/XML files both contain the exact typed declaration as a literal XML element at their respective reviewed lines. Both origin databases record the matching verified extraction digest. The frozen canonical KB already has the PROV-O edition and its digest. It lacks the specific passage at line 120 and the occurrence rows. The targeted fixture supplies those rows in an in-memory test and retrieves two separate citations. The current canonical MCP still retrieves the one verified OntoLex citation.

The occurrence IRI namespace `urn:engineering-skills:fact-attestation:` is reserved for this representation. The ordinary fact results and the reasoning input exclude triples whose subject, predicate or resource object uses that namespace. RDF export retains the descriptions. The synthetic before/after check compared the domain graph and its inferred triples and found no change. A separate test rule that reads `rdf:subject` confirms that the occurrence cannot drive a domain inference. This qualification covers the pinned default-graph case. It leaves source graph identity for other expressions, named graph context and cyclic proof repair to their own review.

The [mixed-origin execution case](MIXED-ORIGIN.md) demonstrates read-only retrieval of a reviewed direct occurrence beside a derived fact. The fact's origin and selected proof retain their recorded values. An occurrence cannot add another active fact.
