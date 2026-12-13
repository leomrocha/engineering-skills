"""Inventory source-graph evidence and literal rule references without rewriting them."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from zipfile import ZipFile

from preflight import STRUCTURAL, checked_groups, column_names, fact_context, hash_file, json_bytes, rows, token


SQL_LITERAL = re.compile(r"'((?:''|[^'])*)'")


def is_structural(value):
    return value.startswith("_:") or STRUCTURAL.fullmatch(value) is not None


def graph_evidence(fact_values, columns, passages):
    evidence = defaultdict(set)
    pending = Counter()
    for _, row in fact_values:
        fact = dict(zip(columns, row))
        terms = [fact["subject"], fact["predicate"]]
        if fact["object_kind"] == "entity":
            terms.append(fact["object"])
        context = passages.get(fact["passage_id"]) if fact["origin"] == "asserted" else None
        for value in terms:
            if is_structural(value):
                if context:
                    evidence[value].add(context)
                else:
                    pending[value] += 1
    return evidence, pending


def rule_evidence(rule, entity_keys):
    pattern = rule.get("body_pattern")
    if pattern:
        parsed = json.loads(pattern)
        references = set()
        triples = [parsed["head"], *parsed["body"]]
        for group in parsed.get("negated", []):
            triples.extend(group)
        for triple in triples:
            for position, term in enumerate(triple[:3]):
                literal = position == 2 and len(triple) == 4 and triple[3] == "literal"
                if isinstance(term, str) and not literal and term in entity_keys:
                    references.add(term)
        return "structured-pattern", references
    sql = rule.get("body_sql")
    if sql:
        literals = {value.replace("''", "'") for value in SQL_LITERAL.findall(sql)}
        return "fixed-sql", literals & entity_keys
    return "non-sql", set()


def review(archive_path, inventory_path, expected_digest):
    if hash_file(archive_path) != expected_digest:
        raise ValueError("preservation ZIP SHA-256 differs from the pinned input")
    inventory = json.loads(inventory_path.read_text())
    results = {}
    totals = Counter()
    with ZipFile(archive_path) as archive:
        index = json.loads(archive.read("index.json"))
        originals = defaultdict(set)
        with archive.open(index["sources"]) as stream:
            for line in stream:
                record = json.loads(line)
                if record.get("expected_sha256"):
                    originals[record["source_id"]].add(record["expected_sha256"])
        for group, info in checked_groups(inventory, archive):
            tables = {table["table"]: table for table in info["tables"] if table["rows"]}
            facts = tables.get("kb_fact")
            graph_rows = []
            rule_rows = []
            if facts:
                _, passages = fact_context(archive, tables)
                evidence, pending = graph_evidence(rows(archive, facts), column_names(facts), passages)
                for value in sorted(set(evidence) | set(pending)):
                    graphs = []
                    for document, edition in sorted(evidence[value]):
                        source_id = document.removeprefix("doc:")
                        graphs.append({"document_token": token(document), "edition_token": token(edition),
                                       "current_registered_digests": sorted(originals[source_id])})
                    state = ("multiple-edition-contexts" if len(graphs) > 1 else
                             "one-edition-context" if graphs else "no-direct-edition-context")
                    totals[state] += 1
                    graph_rows.append({"node_token": token(value), "observed_contexts": graphs,
                                       "occurrences_without_direct_context": pending[value],
                                       "status": state})
            rules = tables.get("kb_inference_rule") or tables.get("inference_rule")
            entity = tables.get("kb_entity") or tables.get("entity")
            if rules:
                entity_keys = set()
                if entity:
                    entity_col = column_names(entity).index("entity_id")
                    entity_keys = {value[entity_col] for _, value in rows(archive, entity)}
                cols = column_names(rules)
                for _, values in rows(archive, rules):
                    rule = dict(zip(cols, values))
                    try:
                        mode, references = rule_evidence(rule, entity_keys)
                    except (ValueError, KeyError, TypeError):
                        mode, references = "unsupported-structured-rule-review", set()
                    totals[mode] += 1
                    totals["terms-matching-owner-keys"] += len(references)
                    rule_rows.append({"rule_version_token": token(rule["rule_id"], rule["version"]),
                                      "mode": mode, "possible_entity_reference_tokens":
                                          sorted(token(value) for value in references)})
            if graph_rows or rule_rows:
                results[group] = {"origin_sha256": info["file_sha256"], "owner": info["target"],
                                  "graph_nodes": graph_rows, "rule_references": rule_rows}
    return {"archive_sha256": expected_digest, "inventory_sha256": hash_file(inventory_path),
            "counts": dict(totals), "groups": results, "canonical_write_ready": False}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = review(args.archive, args.inventory, args.archive_sha256)
    with args.output.open("xb") as stream:
        stream.write(json_bytes(result) + b"\n")


if __name__ == "__main__":
    main()
