# Engineering Skills requirements v15 execution baseline

The clean local `master` at `c080826741e96233948b599a15829f43896eff41` starts this execution. The supplied plan has SHA-256 `af12c8722afb5f5c06cd5bee2d1471e66ad3dee66b663f99e4401238aaf08b61`. The supplied requirements carry Library version 15 and SHA-256 `4bccef28f85732f6632539f3673dac515f877c1993b084486766d4a3f1ba11b8`. The package manifest omits the merge workflow files. The current catalog still routes Engineering and Engineering Resources to different tracked files.

| Tracked database | Baseline SHA-256 |
| --- | --- |
| `kb/engineering/ontology.sqlite3` | `776fb2223fc1e7d1f79b36bda18f32d370f53697ec50b851cab39d013290ec64` |
| `kb/engineering/engineering.sqlite3` | `4a52ee009803029487882491c299faf74379b544aebc0320f6bb0a41eff82454` |
| `kb/ontology-engineering/ontology.sqlite3` | `380d9327ab393c1d782fcd9128e6446432e3ed4ac05743e72e5f5895ef73fa3a` |
| `kb/controlled-language/ontology.sqlite3` | `fbee7b4917ba07d905e80dcdc4b5bdcb6245a62163e15b2667304fa4a50aa41f` |

## Source provisions and checks

On 2026-12-13, the working checkout verified the local originals for the following source register entries against the SHA-256 fields in `kb/ontology-engineering/sources.jsonl`. The source identities determine the required check. The checks do not assign scope or meaning based on matching labels.

| Issuer source and edition | Governing provision and implementation check |
| --- | --- |
| W3C RDF 1.1 Concepts and RDF 1.1 Semantics, Recommendations 2014-02-25, `OC-S001` and `OC-S003` | RDF Concepts §§3.3–3.4 and Semantics blank-node scope. Compare literal lexical form, datatype and language. Keep blank nodes scoped to the original graph. |
| W3C SKOS Reference, Recommendation 2009-08-18, `OC-S013` | §§5 and 8. Check label and mapping roles separately. |
| W3C OntoLex Community Group OntoLex-Lemon, final report 2016-05-10, `OC-S015` | §3.4. Keep lexical sense and its referenced concept distinct. |
| W3C OWL 2 Profiles and Direct Semantics, Recommendations 2012-12-11, `OC-S009` and `OC-S010` | Profiles §4 and Direct Semantics §2.3.2. Exercise the inverse and union witnesses in `test_kb_prov_inverse`. Preserve the source assertion and its selected derivation as different evidence. |
| W3C PROV-O, Recommendation 2013-04-30, `OC-S021`, and W3C DCAT 3, Recommendation 2024-08-22, `OC-S022` | PROV-O §3 and DCAT §§6.8, 6.17 and 11. Verify exact edition and representation, record the computation context and preserve version relations. |
| DCMI Metadata Terms, 2020-01-20, `OC-S023` | `valid`, `issued`, `temporal`, and `replaces`. Keep validity, issuance, temporal subject and replacement statements in distinct fields. |

SQLite runtime `3.53.1` reported `delete` journaling, `integrity_check = ok` and zero foreign-key violations on both Engineering inputs in read-only connections. The runner keeps the [isolation contract](https://www.sqlite.org/isolation.html), [attached transaction contract](https://www.sqlite.org/lang_attach.html) and distinct [integrity and reference checks](https://www.sqlite.org/pragma.html#pragma_foreign_key_check) as qualification references. The local check observes the journal mode and file properties. It does not simulate a power-loss event.

The current workspace server uses MCP `2025-06-18` over standard input and output. Prior observed calls verified all four current aliases and the JRC footing-pressure case through the ordinary `discover`, `get` and `source` routes. Host negotiation still requires separate Codex and Claude Code observations. [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) · [MCP transports](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) · [MCP tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)

## Baseline test and first dependency

The shared uv runtime passed 37 tests in `test_committed_merge`, `test_merge_learning_evidence`, `test_kb_in_place`, `test_kb_finite_proof` and `test_kb_prov_inverse`. The package owner must expose the reusable tools through the packaged skill and qualify the procedure before consolidating the production Engineering inputs.
