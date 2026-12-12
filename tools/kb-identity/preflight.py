"""Generate audit-only identities from a verified logical inventory and ZIP."""
from argparse import ArgumentParser
from collections import Counter
import csv
from functools import lru_cache
import hashlib
import json
from operator import itemgetter
from pathlib import Path
import re
from zipfile import ZipFile


RULES_FILE = Path(__file__).with_name("identity-types.tsv")
STRUCTURAL = re.compile(r"(?:expr|list|expr-cycle)-[0-9a-f]{24}\Z")
EXCLUDED = {"D101", "D102", "D150", "D182", "D191"}


def json_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def token(*parts):
    return hashlib.sha256(json_bytes(parts)).hexdigest()


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_rules():
    with RULES_FILE.open() as stream:
        return {table: (kind, fields.split(","))
                for table, kind, fields in csv.reader(stream, delimiter="\t")}


def column_names(table):
    return tuple(column[0] for column in table["columns"])


def projection(columns, names):
    positions = [columns.index(name) for name in names]
    if len(positions) == 1:
        position = positions[0]
        return lambda row: (row[position],)
    return itemgetter(*positions)


def rdf_term(term, prefixes, graph):
    if term is None:
        return None
    if term.startswith(("http://", "https://", "urn:")):
        return ("iri", term)
    if term.startswith("_:") or STRUCTURAL.fullmatch(term):
        return ("source-graph-node", graph, term)
    prefix, separator, suffix = term.partition(":")
    if separator and prefix in prefixes:
        return ("iri", prefixes[prefix] + suffix)
    return ("local-term", term)


def fact_identity(anchor, prefixes, graph):
    subject, predicate, obj, kind, datatype, language, origin, passage, run, start, end = anchor
    terms = (rdf_term(subject, prefixes, graph), rdf_term(predicate, prefixes, graph),
             ("literal", obj, rdf_term(datatype, prefixes, graph), language) if kind == "literal"
             else rdf_term(obj, prefixes, graph))
    evidence = (origin, passage, run, start, end)
    return terms, evidence


def identifiers(owner, kind, anchor, raw):
    return (token("kb-identity-1", owner, kind, anchor),
            hashlib.sha256(raw).hexdigest())


def record_id(identity, value_sha256):
    return token("kb-record-version-1", identity, value_sha256)


def checked_groups(inventory, archive):
    groups = inventory["input_groups"]
    names = set(archive.namelist())
    included = set()
    for member in names:
        match = re.fullmatch(r"logical/databases/(D[0-9]+)/tables.json", member)
        if match:
            included.add(match[1])
    if included != set(groups) - EXCLUDED or set(groups) & EXCLUDED != EXCLUDED:
        raise ValueError("inventory and preservation input groups differ")
    for group in sorted(included):
        entry = groups[group]
        archived = json.loads(archive.read(f"logical/databases/{group}/tables.json"))
        if entry["tables"] != archived["tables"] or entry["rows"] != archived["logical_rows"]:
            raise ValueError(f"{group} inventory table streams differ from the preservation input")
        yield group, entry


def rows(archive, table):
    digest = hashlib.sha256()
    count = 0
    with archive.open(table["member"]) as stream:
        for raw in stream:
            digest.update(raw)
            count += 1
            yield raw, json.loads(raw)
    if count != table["rows"] or digest.hexdigest() != table["sha256"]:
        raise ValueError(f"unexpected table stream: {table['member']}")


def fact_context(archive, tables):
    def lookup(name, fields):
        table = tables.get(name)
        if not table or not table["rows"]:
            return {}
        select = projection(column_names(table), fields)
        return dict(select(row) for _, row in rows(archive, table))

    prefixes = lookup("kb_namespace", ("prefix", "iri"))
    sections = lookup("document_section", ("section_id", "edition_id"))
    passages = lookup("src_source_passage", ("passage_id", "section_id"))
    editions = lookup("document_edition", ("edition_id", "document_id"))
    return prefixes, {passage: (editions[sections[section]], sections[section])
                      for passage, section in passages.items()
                      if section in sections and sections[section] in editions}


def row_mapper(table, owner, rule, context):
    kind, names = rule
    columns = column_names(table)
    choose = projection(columns, names)
    old_key = projection(columns, table["primary_key"])
    prefixes, passages = context

    def map_row(raw, values):
        anchor = choose(values)
        state = "reviewable"
        if kind == "entity" and anchor[1]:
            anchor = anchor[:2]
        elif kind == "entity":
            state = "local-entity-anchor"
        elif kind == "typed-assertion":
            graph = passages.get(anchor[7])
            proposition, evidence = fact_identity(anchor, prefixes, graph)
            if any(term and term[0] == "source-graph-node" for term in proposition):
                state = "review-source-graph-binding"
            elif any(term and term[0] == "local-term" for term in proposition):
                state = "review-typed-term-binding"
            anchor = (proposition, evidence)
        identity, raw_digest = identifiers(owner, kind, anchor, raw)
        return old_key(values), identity, raw_digest, state

    return map_row


def read_entry(archive_path, inventory_path, expected_digest, group, table_name, ordinal):
    inventory = json.loads(inventory_path.read_text())
    if hash_file(archive_path) != expected_digest:
        raise ValueError("preservation ZIP SHA-256 differs from the pinned input")
    with ZipFile(archive_path) as archive:
        groups = dict(checked_groups(inventory, archive))
        entry = groups[group]
        tables = {table["table"]: table for table in entry["tables"]}
        table = tables[table_name]
        if not 1 <= ordinal <= table["rows"]:
            raise ValueError("record ordinal out of range")
        context = fact_context(archive, tables) if table_name == "kb_fact" else ({}, {})
        mapper = row_mapper(table, entry["target"], read_rules()[table_name], context)
        chosen = None
        for position, (raw, values) in enumerate(rows(archive, table), 1):
            if position == ordinal:
                chosen = mapper(raw, values)
        old, identity, raw_digest, state = chosen
    return {"group": group, "owner": entry["target"], "table": table_name,
            "member": table["member"], "ordinal": ordinal, "legacy_key_sha256": token(old),
            "typed_identity": identity, "value_sha256": raw_digest,
            "record_version": record_id(identity, raw_digest), "status": state,
            "redirect": False, "canonical_write_ready": False}


def generate(archive_path, inventory_path, expected_digest):
    inventory = json.loads(inventory_path.read_text())
    rules = read_rules()
    if hash_file(archive_path) != expected_digest:
        raise ValueError("preservation ZIP SHA-256 differs from the pinned input")
    with ZipFile(archive_path) as archive:
        table_lookup = {}
        context_lookup = {}

        @lru_cache(maxsize=None)
        def evaluate(table_key, owner, context_digest):
            table = table_lookup[table_key]
            name = table["table"]
            kind, names = rules[name]
            mapper = row_mapper(table, owner, (kind, names), context_lookup.get(context_digest, ({}, {})))
            identities = hashlib.sha256()
            states = Counter()
            for raw, values in rows(archive, table):
                old, identity, raw_digest, state = mapper(raw, values)
                identities.update(bytes.fromhex(token(old, identity, record_id(identity, raw_digest))))
                states[state] += 1
            return {"kind": kind, "identity_fields": names, "legacy_key": table["primary_key"],
                    "rows": table["rows"], "stream": table["member"], "map_sha256": identities.hexdigest(),
                    "dispositions": dict(states)}

        results = {}
        counts = Counter()
        for group, entry in checked_groups(inventory, archive):
            tables = {table["table"]: table for table in entry["tables"]}
            owner = entry["target"]
            context_digest = None
            if tables.get("kb_fact", {}).get("rows", 0):
                context = fact_context(archive, tables)
                context_digest = token(context)
                context_lookup[context_digest] = context
            mapped = {}
            for name, table in sorted(tables.items()):
                if not table["rows"]:
                    continue
                table_key = (name, column_names(table), tuple(table["primary_key"]), table["member"])
                table_lookup[table_key] = table
                value = evaluate(table_key, owner, context_digest if name == "kb_fact" else None)
                mapped[name] = value
                counts.update(value["dispositions"])
            if sum(row["rows"] for row in mapped.values()) != entry["rows"]:
                raise ValueError(f"{group} row coverage differs")
            results[group] = {"owner": owner, "origin_sha256": entry["file_sha256"],
                              "rows": entry["rows"], "tables": mapped}

    if sum(counts.values()) != inventory["counts"]["row_occurrences"]:
        raise ValueError("row count differs from the pinned inventory")
    return {"schema": "kb-identity-preflight-1", "archive_sha256": expected_digest,
            "inventory_sha256": hash_file(inventory_path), "rules_sha256": hash_file(RULES_FILE),
            "baseline": inventory["baseline"], "groups": results, "row_dispositions": dict(counts),
            "excluded_groups": sorted(EXCLUDED), "redirect": False, "canonical_write_ready": False}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--entry", nargs=3, metavar=("GROUP", "TABLE", "ORDINAL"))
    args = parser.parse_args()
    if args.entry:
        group, table, ordinal = args.entry
        payload = read_entry(args.archive, args.inventory, args.archive_sha256, group, table, int(ordinal))
    else:
        payload = generate(args.archive, args.inventory, args.archive_sha256)
    with args.output.open("xb") as stream:
        stream.write(json_bytes(payload) + b"\n")


if __name__ == "__main__":
    main()
