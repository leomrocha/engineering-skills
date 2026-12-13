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
    checked_groups, column_names, fact_context, fact_identity, hash_file, identifiers, json_bytes,
    projection, rdf_term, read_rules, record_id, row_mapper, rows, token,
)
from reference_review import SQL_LITERAL, is_structural, rule_evidence


FACT_ID_CALL = re.compile(r"\bfact_id\s*\(", re.IGNORECASE)
KB_NAMESPACE = "urn:engineering-skills:kb:"
IVV_DOCUMENT = "ENG-2-NASA-STD-8739-8B"
IVV_GRAPH = ("doc:" + IVV_DOCUMENT, "ed:" + IVV_DOCUMENT)
IVV_SUBJECT = "engineering.nasa.independent-verification-and-validation"
IVV_PREDICATE = "kb:ivvPrimaryActivity"
IVV_RELATION_PASSAGE = "psg-bcf52f264386d9c248f9ace4"
IVV_PDF = "7f8924651c7ef1fedc3e5ee285830dfd34fdf286ffd436fb8a0c8ea44310c2b9"
IVV_DOCLING = "caaecdfc521d4eb00a9372a775f66f6290edb9e6433d250e1adb6ddb4e4dc321"
IVV_PINS = {
    IVV_SUBJECT: ("psg-368a54598687f0a8d6061101", "§3.2 p.14 #/texts/264",
                 "798dd5423166e0fd083e8c8aedc9cee26ecdbc91cce697ece589d573bcc85373"),
    "engineering.nasa.ivv-verification": ("psg-87ff5f58f1d0e278c677e70b", "§4.4.1.4(a) p.53 #/texts/423",
                                         "d737af35d6cc0bdd284b4196d5e6b3ac8fa8c42154bfb4b6a3066e848790a06c"),
    "engineering.nasa.ivv-validation": ("psg-85b1a4f5abbd90035e5f39e1", "§4.4.1.4(b) p.53 #/texts/424",
                                       "52f864dbc4507e3e978c52976910a2b66390f8a58edbb5c640b24dcf043204be"),
    "relation": (IVV_RELATION_PASSAGE, "§4.4.1.4 p.53 #/texts/422",
                 "9a5b8908744cdc97ceedfd3ee7dabad5b2ddd448a5c2decc434642a02eb76ee1"),
}
NASA_DEFINITION_PASSAGE = (
    "psg:ENG-2-NASA-STD-8739-8B:0002", "#/texts/5 p.1",
    "f6213679cf96853e8abe4dcc50fe57a265ba9e7e54f4b7ced5e77ea3cbd83588",
)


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


def records(archive, tables, name):
    spec = tables.get(name)
    if spec:
        columns = column_names(spec)
        for _, values in rows(archive, spec):
            yield dict(zip(columns, values))


def statement_entity_binding(entity, statement, meaning, passage, prefixes):
    """Check the statement-derived term convention in the owning resources schema."""
    return (
        prefixes.get("kb") == KB_NAMESPACE
        and entity["kind"] == "concept" and entity["iri"] is None
        and entity["status"] == "active" and entity["replaced_by"] is None
        and entity["entity_id"] == "kb:" + statement["statement_id"]
        and meaning["meaning_id"] == "mng:" + statement["statement_id"]
        and meaning["entity_id"] == entity["entity_id"]
        and meaning["definition_kind"] == "textual" and meaning["authority"] == "domain_passage"
        and meaning["definition"] == statement["statement_text"]
        and meaning["passage_id"] == passage["passage_id"] == "psg:" + statement["statement_id"]
        and passage["statement_id"] == statement["statement_id"]
        and passage["section_id"] == statement["section_id"]
    )


def statement_entity_bindings(archive, tables, owner, canonical):
    if owner != "engineering-resources" or not canonical:
        return set()
    statements = {r["statement_id"]: r for r in records(archive, tables, "source_statement")}
    meanings = {r["meaning_id"]: r for r in records(archive, tables, "meaning")}
    passages = {r["passage_id"]: r for r in records(archive, tables, "source_passage")}
    prefixes = {r["prefix"]: r["iri"] for r in records(archive, tables, "namespace")}
    entities = list(records(archive, tables, "entity"))
    # Guard against a named IRI or another local term denoting this same resource.
    def emitted_key(entity):
        term = rdf_term(entity["entity_id"], prefixes, None)
        return entity["iri"] or (KB_NAMESPACE + term[1] if term[0] == "local-term" else term[-1])

    emitted = Counter(emitted_key(entity) for entity in entities)
    anchored = set()
    for entity in entities:
        key = entity["entity_id"]
        suffix = key.removeprefix("kb:")
        statement = statements.get(suffix)
        meaning = meanings.get("mng:" + suffix)
        passage = passages.get("psg:" + suffix)
        if (statement and meaning and passage and emitted[KB_NAMESPACE + suffix] == 1
                and statement_entity_binding(entity, statement, meaning, passage, prefixes)):
            anchored.add((key,))
    return anchored


def expected_occurrence_id(owner, binding):
    source = binding["source"]
    scope = tuple(source[name] for name in ("document_id", "edition_id", "sha256"))
    term = binding["legacy_term"]
    if "occurrence_anchor_sha256" not in binding:
        return token("pinned-source-occurrence-v1", owner, *scope, term)
    anchor = binding["occurrence_anchor_sha256"]
    if not isinstance(anchor, str) or not re.fullmatch("[0-9a-f]{64}", anchor):
        raise ValueError("source-graph proof has an invalid named-edge anchor digest")
    return token("pinned-named-edge-occurrence-v1", owner, *scope, term, anchor)


def verified_occurrences(archive, tables, entry, proof, context):
    if proof is None:
        return {}
    if proof["sha256"] != entry["file_sha256"]:
        raise ValueError("source-graph proof does not match the pinned archive group")
    if not entry.get("canonical_bytes_for"):
        raise ValueError("source-graph proof requires an exact canonical owner")
    pins = defaultdict(set)
    for extracted in records(archive, tables, "src_extraction_record"):
        if (extracted["tool"] == "kb/passages.py" and extracted["arguments"] == "cut --format rdf"
                and extracted["verified_on"] is not None):
            pins[extracted["edition_id"]].add(extracted["text_sha256"])
    locators = {r["passage_id"]: r["locator"] for r in records(archive, tables, "src_source_passage")}
    bindings = defaultdict(dict)
    _, passages = context
    for binding in proof["pinned_source_binding"]["qualified_positions"]:
        source = binding["source"]
        slot = binding["slot"]
        key = binding["legacy_fact_id"]
        doc, edition, digest = (source[name] for name in ("document_id", "edition_id", "sha256"))
        origin = binding["origin"]
        locations = ([{"passage_id": binding["source_passage_id"], "locator": binding["source_locator"]}]
                     if origin == "asserted" else binding.get("premise_passages", ()))
        expected = expected_occurrence_id(entry["target"], binding)
        if (slot not in ("subject", "predicate", "object") or slot in bindings[key]
                or not is_structural(binding["legacy_term"]) or binding["occurrence_id"] != expected
                or origin not in ("asserted", "derived") or pins[edition] != {digest}
                or not locations or any(passages.get(location["passage_id"]) != (doc, edition)
                                        or locators.get(location["passage_id"]) != location["locator"]
                                        for location in locations)):
            raise ValueError("source-graph proof has an inconsistent occurrence binding")
        bindings[key][slot] = binding
    for slots in list(bindings.values()):
        for binding in slots.values():
            if binding["origin"] != "derived":
                continue
            leaves = binding.get("asserted_leaf_ids", ())
            passages_for_leaves = set()
            for fact in leaves:
                matches = [leaf for leaf in bindings.get(fact, {}).values()
                           if leaf["origin"] == "asserted" and leaf["occurrence_id"] == binding["occurrence_id"]]
                if not matches:
                    raise ValueError("source-graph proof has no matching asserted leaf")
                passages_for_leaves.update((leaf["source_passage_id"], leaf["source_locator"]) for leaf in matches)
            if passages_for_leaves != {(p["passage_id"], p["locator"]) for p in binding["premise_passages"]}:
                raise ValueError("source-graph proof has a mismatched asserted premise locator")
    return bindings


def bind_fact_occurrences(fact, bindings, context):
    """Return a typed fact anchor only when every structural slot has exact evidence."""
    prefixes, passages = context
    anchor = tuple(fact[name] for name in ("subject", "predicate", "object", "object_kind", "datatype",
                                           "language", "origin", "passage_id", "run_id", "valid_from", "valid_until"))
    terms, evidence = fact_identity(anchor, prefixes, passages.get(fact["passage_id"]))
    rewritten = []
    unresolved = False
    for slot, term in zip(("subject", "predicate", "object"), terms):
        binding = bindings.get(slot)
        if binding:
            if (term[0] != "source-graph-node" or binding["legacy_term"] != fact[slot]
                    or binding["origin"] != fact["origin"]
                    or (fact["origin"] == "asserted" and fact["passage_id"] != binding["source_passage_id"])):
                raise ValueError("source-graph proof does not bind the exact fact slot")
            rewritten.append(("source-graph-occurrence", binding["occurrence_id"]))
        elif term[0] == "iri" or (term[0] == "literal" and (term[2] is None or term[2][0] == "iri")):
            rewritten.append(term)
        else:
            unresolved = True
    return None if unresolved else (tuple(rewritten), evidence)



def verified_nasa_extraction(archive, tables, entry, prefixes):
    if entry.get("canonical_bytes_for") != "engineering" or prefixes.get("kb") != KB_NAMESPACE:
        return False
    index = json.loads(archive.read("index.json"))
    with archive.open(index["sources"]) as stream:
        registered = {row["expected_sha256"] for line in stream if (row := json.loads(line))["source_id"] == IVV_DOCUMENT}
    extracted = {row["text_sha256"] for row in records(archive, tables, "src_extraction_record")
                 if row["edition_id"] == IVV_GRAPH[1] and row["tool"] == "kb/passages.py"
                 and row["arguments"] == "cut --format docling" and row["verified_on"] is not None}
    return registered == {IVV_PDF} and extracted == {IVV_DOCLING}


def unaliased_local_class(entities, key, prefixes):
    entity = entities.get(key, {})
    iri = KB_NAMESPACE + key
    return (
        entity.get("kind") == "class" and entity["iri"] is None and entity["status"] == "active"
        and not entity["valid_until"] and not entity["replaced_by"]
        and not any(other["iri"] == iri or (
            other_key != key and rdf_term(other_key, prefixes, None) == ("iri", iri)
        ) for other_key, other in entities.items())
    )


def ivv_bindings(archive, tables, entry, context):
    """Qualify the two previously reviewed NASA IV&V relationships in the canonical owner."""
    prefixes, graph = context
    if not verified_nasa_extraction(archive, tables, entry, prefixes):
        return set(), set()
    passages = {row["passage_id"]: (row["locator"], row["span_sha256"])
                for row in records(archive, tables, "src_source_passage")}
    if any(graph.get(pid) != IVV_GRAPH or passages.get(pid) != (locator, digest)
           for pid, locator, digest in IVV_PINS.values()):
        return set(), set()
    entities = {row["entity_id"]: row for row in records(archive, tables, "kb_entity")}
    predicate = entities.get(IVV_PREDICATE, {})
    if (predicate.get("kind"), predicate.get("iri")) != ("object_property", KB_NAMESPACE + "ivvPrimaryActivity"):
        return set(), set()
    anchors = set()
    for meaning in records(archive, tables, "kb_meaning"):
        key = meaning["entity_id"]
        if key not in IVV_PINS or key == "relation":
            continue
        same_edition_meaning = (
            meaning["meaning_id"] == key + ".nasa8739-8b" and meaning["authority"] == "domain_passage"
            and meaning["definition_kind"] == "textual" and meaning["domain_id"] == "engineering"
            and meaning["passage_id"] == IVV_PINS[key][0] and not meaning["valid_until"]
        )
        if same_edition_meaning and unaliased_local_class(entities, key, prefixes):
            anchors.add(key)
    accepted = set()
    for fact in records(archive, tables, "kb_fact"):
        target = fact["object"]
        if (fact["subject"] == IVV_SUBJECT and target in anchors - {IVV_SUBJECT}
                and IVV_SUBJECT in anchors and fact["predicate"] == IVV_PREDICATE
                and fact["object_kind"] == "entity" and fact["origin"] == "asserted"
                and fact["passage_id"] == IVV_RELATION_PASSAGE and not fact["valid_until"]):
            accepted.add(fact["fact_id"])
    return ({(key,) for key in anchors} if accepted else set()), accepted


@dataclass(frozen=True)
class DefinitionPin:
    label: str
    item: int
    page: int
    paragraph_sha256: str
    definition_sha256: str

    @property
    def locator(self):
        return f"#/texts/{self.item}"

    def matches(self, item, definition):
        text = item["text"]
        return (
            item["self_ref"] == self.locator and item["label"] == "paragraph"
            and [prov["page_no"] for prov in item["prov"]] == [self.page]
            and hashlib.sha256(text.encode("utf-8")).hexdigest() == self.paragraph_sha256
            and hashlib.sha256(definition.encode("utf-8")).hexdigest() == self.definition_sha256
            and text.startswith(f"{self.label}. {definition}")
        )


NASA_DEFINITION_PINS = {
    "engineering.nasa.safe-state": DefinitionPin(
        "Safe State", 285, 15, "6f23b1ddb0abd02759601b9d4294f7c655b554a171434185f745662e03802d19",
        "479a3272bc0ea454d41c8eb9d067748bc1e193e66a7a5da2e41fc8452b8f024b",
    ),
    "engineering.nasa.system-safety": DefinitionPin(
        "System Safety", 312, 18, "be7a38e2e49502c70d5780602f4e9f180490934abc6f5255ad0dab169591c546",
        "42ee757eb617fecd41974da9935a6df300ba7385d6dfd12518f8ff4639905790",
    ),
}


def nasa_definition_bindings(archive, tables, entry, context):
    """Qualify scoped class IDs with exact extraction anchors and keep the historical passage link."""
    prefixes, graph = context
    if not verified_nasa_extraction(archive, tables, entry, prefixes):
        return {}
    passage_id, locator, span_sha256 = NASA_DEFINITION_PASSAGE
    if graph.get(passage_id) != IVV_GRAPH or not any(
        (row["passage_id"], row["locator"], row["span_sha256"]) == NASA_DEFINITION_PASSAGE
        for row in records(archive, tables, "src_source_passage")
    ):
        return {}
    extracted = archive.read(f"files/sha256/{IVV_DOCLING[:2]}/{IVV_DOCLING}")
    if hashlib.sha256(extracted).hexdigest() != IVV_DOCLING:
        raise ValueError("NASA Docling payload does not match the verified extraction digest")
    items = json.loads(extracted)["texts"]
    entities = {row["entity_id"]: row for row in records(archive, tables, "kb_entity")}
    anchors = {}
    for meaning in records(archive, tables, "kb_meaning"):
        key = meaning["entity_id"]
        pin = NASA_DEFINITION_PINS.get(key)
        if (pin and meaning["meaning_id"] == key + ".nasa8739-8b"
                and meaning["authority"] == "domain_passage" and meaning["definition_kind"] == "textual"
                and meaning["domain_id"] == "engineering" and meaning["passage_id"] == passage_id
                and not meaning["valid_until"] and meaning["definition"] is not None
                and pin.matches(items[pin.item], meaning["definition"])
                and unaliased_local_class(entities, key, prefixes)):
            anchors[(key,)] = {
                "entity_id": key, "exported_iri": KB_NAMESPACE + key,
                "meaning_id": meaning["meaning_id"], "legacy_passage_id": passage_id,
                "legacy_locator": locator, "legacy_span_sha256": span_sha256,
                "document_id": IVV_GRAPH[0], "edition_id": IVV_GRAPH[1], "source_sha256": IVV_PDF,
                "extraction_sha256": IVV_DOCLING, "extraction_locator": pin.locator, "page": pin.page,
                "paragraph_sha256": pin.paragraph_sha256, "definition_sha256": pin.definition_sha256,
            }
    return anchors


def curated_entity_bindings(archive, tables, entry, context):
    """Bind established named exports without identifying meanings or merging owners."""
    scoped = {
        "ontology-engineering": ("oc", KB_NAMESPACE + "ontology-engineering:"),
        "controlled-language": ("kb", KB_NAMESPACE),
    }.get(entry.get("canonical_bytes_for"))
    if scoped is None:
        return {}
    prefix, namespace = scoped
    prefixes, citations = context
    if prefixes.get(prefix) != namespace:
        return {}
    entities = list(records(archive, tables, "kb_entity"))
    named = Counter()
    for entity in entities:
        form = rdf_term(entity["iri"] or entity["entity_id"], prefixes, None)
        if form[0] == "iri":
            named[form[1]] += 1
    meanings = defaultdict(list)
    for row in records(archive, tables, "kb_meaning"):
        meanings[row["entity_id"]].append(row)
    passages = {row["passage_id"]: row for row in records(archive, tables, "src_source_passage")}
    extractions = defaultdict(set)
    for row in records(archive, tables, "src_extraction_record"):
        if row["verified_on"] and re.fullmatch(r"[a-f0-9]{64}", row["text_sha256"] or ""):
            extractions[row["edition_id"]].add(row["text_sha256"])

    def citation(row):
        key = row["passage_id"]
        passage = passages.get(key, {})
        graph = citations.get(key)
        span = passage.get("span_sha256")
        if (row["authority"] != "domain_passage" or not graph or not passage.get("locator")
                or (span is not None and not re.fullmatch(r"[a-f0-9]{64}", span))
                or not extractions[graph[1]]):
            return None
        return {"meaning_id": row["meaning_id"], "passage_id": key, "document_id": graph[0],
                "edition_id": graph[1], "locator": passage["locator"], "span_sha256": span,
                "span_status": "recorded" if span is not None else "missing-recorded-span-digest",
                "verified_extraction_sha256": sorted(extractions[graph[1]])}

    result = {}
    for entity in entities:
        key = entity["entity_id"]
        local = key.removeprefix(prefix + ":")
        if (entity["iri"] is not None or entity["status"] != "active" or entity["replaced_by"] is not None
                or entity["valid_until"] is not None or not key.startswith(prefix + ":")
                or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", local) or local.endswith(".")):
            continue
        iri = namespace + local
        # The export already emits the QName for this identifier. The owner and
        # kind stay part of the internal ID even for a shared namespace.
        evidence = [citation(row) for row in meanings[key]]
        if named[iri] == 1 and evidence and all(evidence):
            result[(key,)] = {"iri": iri, "kind": entity["kind"],
                              "citations": sorted(evidence, key=lambda row: row["meaning_id"])}
    return result


def ivv_fact_anchor(fact, context):
    prefixes, passages = context
    values = (KB_NAMESPACE + fact["subject"], fact["predicate"], KB_NAMESPACE + fact["object"],
              *(fact[key] for key in ("object_kind", "datatype", "language", "origin",
                                      "passage_id", "run_id", "valid_from", "valid_until")))
    return fact_identity(values, prefixes, passages.get(fact["passage_id"]))


def material(archive, spec, owner, rules, context, local_anchors=(), graph_bindings=None, ivv_facts=(),
             curated_anchors=None):
    name = spec["table"]
    columns = column_names(spec)
    mapper = row_mapper(spec, owner, rules[name], context)
    graph_bindings = graph_bindings or {}
    curated_anchors = curated_anchors or {}
    for raw, values in rows(archive, spec):
        old, identity, value_digest, state = mapper(raw, values)
        if name == "kb_entity" and state == "local-entity-anchor" and old in curated_anchors:
            proof = curated_anchors[old]
            identity, value_digest = identifiers(owner, "entity", (proof["kind"], proof["iri"]), raw)
            state = "reviewable"
        elif name in ("entity", "kb_entity") and state == "local-entity-anchor" and old in local_anchors:
            state = "reviewable"
        elif name == "kb_fact" and old[0] in ivv_facts:
            if state != "review-typed-term-binding":
                raise ValueError("IV&V proof requires a local term in the reviewed assertion")
            identity, value_digest = identifiers(owner, "typed-assertion", ivv_fact_anchor(dict(zip(columns, values)), context), raw)
            state = "reviewable"
        elif name == "kb_fact" and old[0] in graph_bindings:
            if state != "review-source-graph-binding":
                raise ValueError("source-graph proof refers to a non-structural record")
            anchor = bind_fact_occurrences(dict(zip(columns, values)), graph_bindings[old[0]], context)
            if anchor is not None:
                identity, value_digest = identifiers(owner, "typed-assertion", anchor, raw)
                state = "reviewable"
        yield old, identity, record_id(identity, value_digest), state, values


def fact_activity(origin, start, end, as_of):
    if not as_of:
        return f"{origin}-without-check-date"
    if (start is not None and start > as_of) or (end is not None and end <= as_of):
        return f"{origin}-outside-check-date"
    return f"{origin}-in-check-date"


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


def qualify(archive, group, entry, schema, rules, index_keys, as_of=None, source_proof=None):
    owner = entry["target"]
    tables = {table["table"]: table for table in entry["tables"]}
    context = fact_context(archive, tables) if "kb_fact" in tables else ({}, {})
    statement_anchors = statement_entity_bindings(archive, tables, owner, entry.get("canonical_bytes_for"))
    ivv_anchors, ivv_facts = ivv_bindings(archive, tables, entry, context)
    nasa_definitions = nasa_definition_bindings(archive, tables, entry, context)
    local_anchors = statement_anchors | ivv_anchors | nasa_definitions.keys()
    graph_bindings = verified_occurrences(archive, tables, entry, source_proof, context)
    curated_anchors = curated_entity_bindings(archive, tables, entry, context)

    def mapped(spec):
        return material(archive, spec, owner, rules, context, local_anchors, graph_bindings, ivv_facts, curated_anchors)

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
    activity = {}
    graph_rows_seen = set()
    file_uri_review = []
    identity_upgrades = {}
    # Build exact target indexes in one pass. Record each candidate ID and its original version independently.
    for name, spec in sorted(tables.items()):
        if not spec["rows"]:
            continue
        qualified = {key: defaultdict(set) for key in targets.get(name, ())}
        pick = {key: projection(column_names(spec), key) for key in qualified}
        digest = hashlib.sha256()
        counts = Counter()
        fact_fields = (projection(column_names(spec), ("fact_id", "origin", "valid_from", "valid_until"))
                       if name == "kb_fact" else None)
        uri_fields = (projection(column_names(spec), ("subject", "predicate", "object", "object_kind",
                                                      "datatype", "passage_id"))
                      if name == "kb_fact" else None)
        for old, identity, version, state, values in mapped(spec):
            if fact_fields:
                fact, origin, start, end = fact_fields(values)
                activity[fact] = fact_activity(origin, start, end, as_of)
                if old[0] in graph_bindings:
                    graph_rows_seen.add(old[0])
                    if state == "reviewable":
                        identity_upgrades[version] = "review-source-graph-binding"
                if old[0] in ivv_facts:
                    identity_upgrades[version] = "review-typed-term-binding"
                if state == "review-typed-term-binding":
                    subject, predicate, obj, kind, datatype, psg = uri_fields(values)
                    typed = (subject, predicate, obj if kind == "entity" else datatype)
                    positions = sum(term is not None and term.startswith("file:") for term in typed)
                    if positions:
                        file_uri_review.append({"legacy_fact_id": fact, "activity": activity[fact],
                                                "typed_file_iri_positions": positions,
                                                "direct_source": context[1].get(psg)})
            if name in ("entity", "kb_entity") and old in local_anchors:
                identity_upgrades[version] = "local-entity-anchor"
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

    if graph_rows_seen != set(graph_bindings):
        raise ValueError("source-graph proof names an absent fact")

    observations = Counter()
    hold_profile = Counter()
    previous_hold_profile = Counter()
    recovered_profile = Counter()
    affected = Counter()
    held_reference_rows = Counter()
    edge_hash = hashlib.sha256()
    examples = {}
    held_endpoints = []

    def check(source_table, source_key, source_version, source_state, link, key, row_reasons, source_activity):
        index = indexes.get((link.table, link.key), {})
        state, destination = rewrite_target(index, key, versions.get(link.table, {}))
        if state == "projected" and source_state != "reviewable":
            state = "unresolved-source-identity"
        observations[(source_table, state)] += 1
        if state == "projected" or state.startswith("unresolved-"):
            target_status = next(iter(index[key]))[2] if destination else "unknown"
            prior_source = identity_upgrades.get(source_version, source_state)
            prior_target = identity_upgrades.get(destination[1], target_status) if destination else target_status
            if destination is None:
                prior_status = state
            elif prior_target != "reviewable":
                prior_status = "unresolved-target-identity"
            elif prior_source != "reviewable":
                prior_status = "unresolved-source-identity"
            else:
                prior_status = "projected"
            if prior_status.startswith("unresolved-"):
                original = source_table, link.source, link.table, prior_status, prior_source, prior_target, source_activity
                previous_hold_profile[original] += 1
                if state == "projected":
                    recovered_profile[original] += 1
            if state.startswith("unresolved-"):
                hold_profile[source_table, link.source, link.table, state, source_state, target_status, source_activity] += 1
                held_endpoints.append({
                    "source_table": source_table, "source_key": source_key, "source_record_version": source_version,
                    "source_columns": link.source, "source_activity": source_activity, "target_table": link.table,
                    "target_columns": link.key, "target_version": destination[1] if destination else None,
                    "technical_target_resolves": destination is not None,
                    "source_semantic_status": source_state, "target_semantic_status": target_status,
                    "hold": state,
                })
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
        conclusion = columns.index("fact_id") if name in ("kb_fact", "kb_fact_trace", "kb_fact_premise") else None
        for source_key, _, source_version, source_state, values in mapped(spec):
            source_activity = (activity.get(values[conclusion], "missing-conclusion")
                               if conclusion is not None else "curated-or-catalog-record")
            row_reasons = set()
            if record_table is not None and not any(link.condition == ("gap-table", values[record_table]) for link in items):
                observations[(name, "unresolved-gap-key-contract")] += 1
                detail = name, ("record_id",), "unknown", "unresolved-gap-key-contract", source_state, "unknown", source_activity
                hold_profile[detail] += 1
                previous_hold_profile[detail] += 1
                row_reasons.add("unresolved-gap-key-contract")
            for link in items:
                if link.condition and link.condition[0] == "gap-table" and values[record_table] != link.condition[1]:
                    continue
                key = fields[link](values)
                if link.condition == ("non-global",) and key == ("",):
                    observations[(name, "global-sentinel")] += 1
                    continue
                check(name, source_key, source_version, source_state, link, key, row_reasons, source_activity)
            affected.update(row_reasons - {"optional-null"})
            if any(state.startswith("unresolved-") for state in row_reasons):
                held_reference_rows["all"] += 1
                if source_state == "reviewable":
                    held_reference_rows["reviewable-source-identity"] += 1

    for name, keys in sorted(index_keys.items()):
        table, key = INDEX_TARGETS[name]
        for ordinal, value in enumerate(keys, 1):
            check(name, (ordinal,), token(owner, name, ordinal), "reviewable", Link(key, table, key), value, set(), "index")

    return {
        "group": group, "origin_sha256": entry["file_sha256"], "row_occurrences": entry["rows"],
        "typed_rows_by_table": table_counts, "version_stream_sha256_by_table": table_hashes,
        "reference_slots": [[table, status, count] for (table, status), count in sorted(observations.items())],
        "hold_profile": [[*key, n] for key, n in sorted(hold_profile.items())],
        "held_endpoints": held_endpoints,
        "previous_hold_profile": [[*key, n] for key, n in sorted(previous_hold_profile.items())],
        "recovered_profile": [[*key, n] for key, n in sorted(recovered_profile.items())],
        "check_date": as_of,
        "qualified_statement_entity_anchors": len(statement_anchors),
        "qualified_ivv_entity_anchors": len(ivv_anchors),
        "qualified_ivv_fact_anchors": len(ivv_facts),
        "qualified_nasa_definition_anchors": [nasa_definitions[key] for key in sorted(nasa_definitions)],
        "qualified_curated_entity_anchors": len(curated_anchors),
        "curated_anchor_sha256": hashlib.sha256(json_bytes(sorted(curated_anchors.items()))).hexdigest(),
        "curated_entity_iri_plan": [{"legacy_entity_id": key[0], "required_target_iri": proof["iri"],
                                     "kind": proof["kind"],
                                     "missing_span_citations": [citation for citation in proof["citations"]
                                                                if citation["span_sha256"] is None]}
                                    for key, proof in sorted(curated_anchors.items())],
        "bound_graph_positions": sum(len(binding) for binding in graph_bindings.values()),
        "file_uri_review": sorted(file_uri_review, key=lambda row: row["legacy_fact_id"]),
        "source_rows_by_reference_disposition": dict(affected),
        "held_reference_rows": dict(held_reference_rows),
        "edge_stream_sha256": edge_hash.hexdigest(), "edge_examples": examples,
        "rules": classify_rules(archive, tables, context[0]),
        "statement_derived_key_matches": computed_statement_keys(archive, tables),
        "case_rule_rows": {table: tables[table]["rows"]
                           for table in ("rule_version", "rule_premise") if table in tables},
    }


def census(archive_path, inventory_path, expected_digest, root, group_filter, source_proofs=None):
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
            as_of = None
            if root is not None and owner and owner != "engineering-resources":
                path = root / "kb" / owner / "checks.json"
                if path.is_file():
                    as_of = json.loads(path.read_text()).get("as_of")
            proof = (source_proofs or {}).get(owner)
            selected[group] = qualify(archive, group, entry, inventory["schema_profiles"][entry["schema"]]["tables"],
                                      rules, keys, as_of, proof if proof and "pinned_source_binding" in proof else None)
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
    parser.add_argument("--source-proof", type=Path)
    parser.add_argument("--source-proof-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source_proofs = None
    if args.source_proof:
        if hash_file(args.source_proof) != args.source_proof_sha256:
            parser.error("source-graph proof differs from the independently reviewed digest")
        source_proofs = json.loads(args.source_proof.read_text())["databases"]
    elif args.source_proof_sha256:
        parser.error("source proof required with a source proof digest")
    result = census(args.archive, args.inventory, args.archive_sha256,
                    args.canonical_root.resolve() if args.canonical_root else None, set(args.group), source_proofs)
    if source_proofs:
        result["source_proof_sha256"] = args.source_proof_sha256
    with args.output.open("xb") as stream:
        stream.write(json_bytes(result) + b"\n")


if __name__ == "__main__":
    main()
