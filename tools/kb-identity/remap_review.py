"""Qualify proposed record-version references against the existing archive and index keys."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import Path
import sqlite3
from zipfile import ZipFile

from preflight import (
    checked_groups, column_names, fact_context, hash_file, json_bytes, projection,
    rdf_term, read_rules, record_id, row_mapper, rows, token,
)
from reference_review import SQL_LITERAL, rule_evidence


FACT_ID_CALL = re.compile(r"\bfact_id\s*\(", re.IGNORECASE)


INDEX_TARGETS = {
    "statement_fts": ("source_statement", ("statement_id",)),
    "resource_fts": ("resource_revision", ("resource_id", "revision")),
}


@dataclass(frozen=True)
class Link:
    source: tuple
    table: str
    key: tuple
    condition: tuple = ()


def declared_links(metadata, tables):
    groups = defaultdict(list)
    for row in metadata:
        groups[row[0]].append(row)
    links = []
    for _, fields in sorted(groups.items()):
        fields.sort(key=lambda field: field[1])
        target = fields[0][2]
        if target not in tables:
            raise ValueError(f"foreign-key target table absent from inventory: {target}")
        primary = tables[target]["primary_key"]
        links.append(Link(tuple(field[3] for field in fields), target,
                          tuple(field[4] if field[4] is not None else primary[i]
                                for i, field in enumerate(fields))))
    return links


def links_for(name, schema, tables):
    links = declared_links(schema[name]["foreign_keys"], tables)
    if name == "tmp_build_form_decision" and not any(link.source == ("document_id",) for link in links):
        links.append(Link(("document_id",), "source_document", ("document_id",), ("non-global",)))
    if name == "kb_vocabulary_gap":
        # The row names the owning table. Only a single declared primary key can be linked this way.
        for target, spec in sorted(tables.items()):
            if len(spec["primary_key"]) == 1:
                links.append(Link(("record_id",), target, tuple(spec["primary_key"]),
                                  ("gap-table", target)))
    return links


def rewrite_target(index, key, versions):
    if None in key:
        return "optional-null", None
    matches = index.get(key, set())
    if not matches:
        return "unresolved-missing-target", None
    if len(matches) != 1:
        return "unresolved-ambiguous-target", None
    identity, version, state = next(iter(matches))
    if versions.get(version) != identity:
        raise ValueError("rewritten reference does not resolve to its exact target version")
    return ("projected" if state == "reviewable" else "unresolved-target-identity"), (identity, version)


def rewrite_rule_pattern(pattern, replacements):
    """Replace approved local resource terms in the rule compiler's typed triple slots."""
    def triple(value):
        if len(value) not in (3, 4) or (len(value) == 4 and value[3] not in ("entity", "literal")):
            raise ValueError("unsupported triple pattern")
        return [replacements.get(term, term)
                if isinstance(term, str) and not term.startswith("?")
                and not (i == 2 and len(value) == 4 and value[3] == "literal")
                else term for i, term in enumerate(value)]

    if set(pattern) - {"head", "body", "filters", "negated"}:
        raise ValueError("unsupported rule pattern fields")
    filters = pattern.get("filters", [])
    if any(value in replacements for left, _, right in filters for value in (left, right)):
        raise ValueError("filter operand needs separately verified type")
    return {
        **pattern,
        "head": triple(pattern["head"]),
        "body": [triple(value) for value in pattern["body"]],
        "negated": [[triple(value) for value in group] for group in pattern.get("negated", [])],
    }


def material(archive, spec, owner, rules, context):
    mapper = row_mapper(spec, owner, rules[spec["table"]], context)
    for raw, values in rows(archive, spec):
        old, identity, value_digest, state = mapper(raw, values)
        yield old, identity, record_id(identity, value_digest), state, values


def verified_db(root, pinned):
    path = root / pinned["path"]
    resolved = path.resolve()
    if resolved != path or not resolved.is_relative_to(root) or not path.is_file():
        raise ValueError("canonical DB must be a direct tracked file under the checkout")
    if any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("canonical DB has sidecars and cannot be qualified as immutable")
    if hash_file(path) != pinned["sha256"]:
        raise ValueError("canonical DB digest differs from pinned inventory")
    return path


def index_rows(root, pinned):
    path = verified_db(root, pinned)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        tables = {row[1]: row[2] for row in db.execute("PRAGMA table_list")}
        output = {}
        for name, (_, fields) in INDEX_TARGETS.items():
            if tables.get(name) == "virtual":
                output[name] = db.execute(f"SELECT {', '.join(fields)} FROM {name} ORDER BY {', '.join(fields)}").fetchall()
    verified_db(root, pinned)
    return output


def classify_rules(archive, tables, prefixes):
    entities = {}
    rules = ()
    for table_name in ("kb_entity", "entity"):
        if table_name in tables:
            spec = tables[table_name]
            columns = column_names(spec)
            entities = {row[columns.index("entity_id")]: row[columns.index("iri")]
                        for _, row in rows(archive, spec)}
            break
    for table_name in ("kb_inference_rule", "inference_rule"):
        if table_name in tables:
            spec = tables[table_name]
            columns = column_names(spec)
            rules = (dict(zip(columns, row)) for _, row in rows(archive, spec))
            break
    counts = Counter()
    keys = set(entities)
    for rule in rules:
        try:
            mode, terms = rule_evidence(rule, keys)
        except (ValueError, KeyError, TypeError):
            counts["rule-needs-format-review"] += 1
            continue
        counts[mode] += 1
        if mode == "fixed-sql":
            sql = SQL_LITERAL.sub("''", rule["body_sql"])
            calls = len(FACT_ID_CALL.findall(sql))
            if calls:
                counts["fixed-sql-with-fact-id-call"] += 1
                counts["fact-id-call-sites"] += calls
        for term in terms:
            same_public_iri = bool(entities[term]) and rdf_term(term, prefixes, None) == ("iri", entities[term])
            counts[f"{mode}-public-iri-preserved" if same_public_iri else f"{mode}-needs-typed-binding"] += 1
    return dict(counts)


def computed_statement_keys(archive, tables):
    """Find rows that match statement-derived key conventions in ontology.py."""
    statements = tables.get("source_statement")
    if statements is None:
        return {}
    cols = column_names(statements)
    identifiers = {row[cols.index("statement_id")] for _, row in rows(archive, statements)}
    matches = {}
    for table, field, prefix in [
        ("src_source_passage", "passage_id", "psg:"),
        ("kb_entity", "entity_id", "kb:"),
        ("kb_meaning", "meaning_id", "mng:"),
        ("kb_meaning_form", "meaning_id", "mng:"),
    ]:
        spec = tables.get(table)
        if spec is None:
            continue
        fields = column_names(spec)
        position = fields.index(field)
        statement_position = fields.index("statement_id") if table == "src_source_passage" else None
        count = 0
        for _, row in rows(archive, spec):
            key = row[position]
            if key.startswith(prefix) and key.removeprefix(prefix) in identifiers:
                count += statement_position is None or row[statement_position] == key.removeprefix(prefix)
        matches[table] = count
    return matches


def qualify(archive, group, entry, schema, rules, index_keys):
    owner = entry["target"]
    tables = {table["table"]: table for table in entry["tables"]}
    context = fact_context(archive, tables) if "kb_fact" in tables else ({}, {})
    links = {name: links_for(name, schema, tables) for name, spec in tables.items() if spec["rows"]}
    targets = defaultdict(set)
    for items in links.values():
        for link in items:
            targets[link.table].add(link.key)
    for index in index_keys:
        table, key = INDEX_TARGETS[index]
        targets[table].add(key)

    indexes = {}
    versions = {}
    table_counts = {}
    table_hashes = {}
    # Build exact target indexes in one pass. Record each candidate ID and its original version independently.
    for name, spec in sorted(tables.items()):
        if not spec["rows"]:
            continue
        qualified = {key: defaultdict(set) for key in targets.get(name, ())}
        pick = {key: projection(column_names(spec), key) for key in qualified}
        digest = hashlib.sha256()
        counts = Counter()
        for _, identity, version, state, values in material(archive, spec, owner, rules, context):
            digest.update(bytes.fromhex(version))
            counts[state] += 1
            if qualified:
                versions.setdefault(name, {})[version] = identity
                for key, index in qualified.items():
                    index[pick[key](values)].add((identity, version, state))
        for key, index in qualified.items():
            indexes[(name, key)] = index
        table_counts[name] = dict(counts)
        table_hashes[name] = digest.hexdigest()

    observations = Counter()
    affected = Counter()
    held_reference_rows = Counter()
    edge_hash = hashlib.sha256()
    examples = {}

    def check(source_table, source_version, source_state, link, key, row_reasons):
        state, destination = rewrite_target(indexes.get((link.table, link.key), {}), key, versions.get(link.table, {}))
        if state == "projected" and source_state != "reviewable":
            state = "unresolved-source-identity"
        observations[(source_table, state)] += 1
        row_reasons.add(state)
        edge = (source_table, source_version, link.source, link.table, link.key, token(key), state, destination)
        edge_hash.update(bytes.fromhex(token(edge)))
        examples.setdefault(state, edge)

    for name, items in sorted(links.items()):
        if not items:
            continue
        spec = tables[name]
        columns = column_names(spec)
        fields = {link: projection(columns, link.source) for link in items}
        record_table = columns.index("record_table") if name == "kb_vocabulary_gap" else None
        for _, _, source_version, source_state, values in material(archive, spec, owner, rules, context):
            row_reasons = set()
            if record_table is not None and not any(link.condition == ("gap-table", values[record_table]) for link in items):
                observations[(name, "unresolved-gap-key-contract")] += 1
                row_reasons.add("unresolved-gap-key-contract")
            for link in items:
                if link.condition and link.condition[0] == "gap-table" and values[record_table] != link.condition[1]:
                    continue
                key = fields[link](values)
                if link.condition == ("non-global",) and key == ("",):
                    observations[(name, "global-sentinel")] += 1
                    continue
                check(name, source_version, source_state, link, key, row_reasons)
            affected.update(row_reasons - {"optional-null"})
            if any(state.startswith("unresolved-") for state in row_reasons):
                held_reference_rows["all"] += 1
                if source_state == "reviewable":
                    held_reference_rows["reviewable-source-identity"] += 1

    for name, keys in sorted(index_keys.items()):
        table, key = INDEX_TARGETS[name]
        for ordinal, value in enumerate(keys, 1):
            check(name, token(owner, name, ordinal), "reviewable", Link(key, table, key), value, set())

    return {
        "group": group, "origin_sha256": entry["file_sha256"], "row_occurrences": entry["rows"],
        "typed_rows_by_table": table_counts, "version_stream_sha256_by_table": table_hashes,
        "reference_slots": [[table, status, count] for (table, status), count in sorted(observations.items())],
        "source_rows_by_reference_disposition": dict(affected),
        "held_reference_rows": dict(held_reference_rows),
        "edge_stream_sha256": edge_hash.hexdigest(), "edge_examples": examples,
        "rules": classify_rules(archive, tables, context[0]),
        "statement_derived_key_matches": computed_statement_keys(archive, tables),
        "case_rule_rows": {table: tables[table]["rows"]
                           for table in ("rule_version", "rule_premise") if table in tables},
    }


def census(archive_path, inventory_path, expected_digest, root, group_filter):
    inventory = json.loads(inventory_path.read_text())
    if hash_file(archive_path) != expected_digest:
        raise ValueError("preservation ZIP SHA-256 differs from pinned input")
    rules = read_rules()
    selected = {}
    config = None
    if root is not None:
        config = json.loads((root / "kb/mcp-catalog.json").read_text())
        declared = {owner: file["path"] for owner, file in inventory["baseline"]["tracked"].items()}
        if config != declared:
            raise ValueError("MCP catalog differs from the pinned canonical aliases and paths")
    with ZipFile(archive_path) as archive:
        for group, entry in checked_groups(inventory, archive):
            if (group_filter and group not in group_filter) or (not group_filter and not entry["canonical_bytes_for"]):
                continue
            owner = entry["canonical_bytes_for"]
            keys = index_rows(root, inventory["baseline"]["tracked"][owner]) if root is not None and owner else {}
            selected[group] = qualify(archive, group, entry, inventory["schema_profiles"][entry["schema"]]["tables"], rules, keys)
    if not selected or (group_filter and set(selected) != group_filter):
        raise ValueError("selected archive groups were not all qualified")
    return {"archive_sha256": expected_digest, "inventory_sha256": hash_file(inventory_path),
            "catalog_aliases": sorted(config) if config is not None else None, "groups": selected,
            "runtime_redirect": False, "canonical_write_ready": False}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--canonical-root", type=Path)
    parser.add_argument("--group", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = census(args.archive, args.inventory, args.archive_sha256,
                    args.canonical_root.resolve() if args.canonical_root else None, set(args.group))
    with args.output.open("xb") as stream:
        stream.write(json_bytes(result) + b"\n")


if __name__ == "__main__":
    main()
