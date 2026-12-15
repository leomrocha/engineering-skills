# SSSOM example files

These files are copies of example files of the SSSOM project (Simple Standard for Sharing Ontological Mappings, https://github.com/mapping-commons). The licence of the source files is BSD-3-Clause. Each file name keeps the identifier of the local source list, `SSSOM-C...`, and the path of the file in its source repository, with `--` in place of `/`.

`tests/test_sssom.py` reads these files:

- `SSSOM-C002_...foodie-inc-2022-05-01.sssom.tsv`: SSSOM/TSV with a metadata block, a `curie_map` and propagatable slots of the set.
- `SSSOM-C009_...cardinality-scope-predicate+object_source.sssom.tsv`: a multi-valued slot of the set.
- `SSSOM-C022_...extension-slots.sssom.tsv`: extension slots.
- `SSSOM-C025_...literals.sssom.tsv`: literal mappings.
- `SSSOM-C028_...no_term_found.sssom.tsv`: a mapping to `sssom:NoTermFound`.
- `SSSOM-C029_...pipe-escaping.sssom.tsv`: multi-valued cells with the backslash escape.
- `SSSOM-C031_...record-ids.sssom.tsv`: two records of one triple.
- `SSSOM-C081_...pre-standard-rdf.ttl`: SSSOM/RDF in the pre-standard form.
- `SSSOM-C090_...record-id-as-node.ttl`: SSSOM/RDF with a named mapping node.
- `SSSOM-C097_...standard-rdf.ttl`: SSSOM/RDF with a negated mapping.
