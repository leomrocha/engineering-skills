"""Read bundled vocabulary and generate a reviewable Engineering Skills ontology import."""

import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "engineering-skills-contract"
SOURCE = "urn:engineering-skills:contract:vocabulary"


def meaning_id(concept):
    return f"{DOMAIN}:{concept['id']}@{concept['revision']}"


def entity_id(identifier):
    return f"{DOMAIN}:{identifier}"


def definitions(concept):
    return [{"@value": value["definition"], "@language": lang} for lang, value in concept["translations"].items()]


def examples(concept):
    return [{"@value": example, "@language": lang}
            for lang, value in concept["translations"].items() for example in value["examples"]]


def forms(concept):
    for language, value in concept["translations"].items():
        yield dict(written_form=value["label"], language=language, form_type="canonical")
        for alias in value["aliases"]:
            yield dict(written_form=alias, language=language, form_type="synonym")


def edition(contract, concept):
    return f"{contract['vocabulary_revision']}:{concept['revision']}"


def project(contract):
    """Produce existing ontology load fields and a separate cross-collection review manifest."""
    source_rows = contract["concepts"]
    latest = {}
    for concept in sorted(source_rows, key=lambda row: row["revision"]):
        latest[concept["id"]] = concept
    records = dict(domains=[dict(domain_id=DOMAIN, label="Engineering Skills vocabulary contract")],
                   entities=[], meanings=[], forms=[])
    for identifier, concept in sorted(latest.items()):
        replacement = concept.get("replacement")
        records["entities"].append(dict(
            entity_id=entity_id(identifier), kind="concept",
            status="active" if concept["status"] == "active" else "deprecated",
            replaced_by=entity_id(replacement["id"]) if replacement and replacement["id"] != identifier else None))
    manifest = []
    for concept in source_rows:
        identifier = meaning_id(concept)
        provenance = concept["provenance"]
        records["meanings"].append(dict(
            meaning_id=identifier, entity_id=entity_id(concept["id"]), domain_id=DOMAIN,
            definition_kind="textual", definitions=definitions(concept), examples=examples(concept),
            authority="domain_reference", reference_title="Engineering Skills vocabulary contract",
            reference_uri=SOURCE, reference_edition=edition(contract, concept),
            reference_locator=f"{provenance['path']} · {provenance['locator']} · {provenance['revision']}",
            valid_from=concept.get("valid_from"), valid_until=concept.get("valid_until")))
        records["forms"].extend(dict(form, meaning_id=identifier) for form in forms(concept))
        manifest.append(dict(meaning_id=identifier, concept_id=concept["id"], revision=concept["revision"],
                             scope=concept["scope"], owner=concept["owner"], status=concept["status"],
                             replacement=concept.get("replacement"), provenance=provenance,
                             exclusions={lang: value["exclusions"] for lang, value in concept["translations"].items()},
                             links=concept.get("links", [])))
    return dict(vocabulary_revision=contract["vocabulary_revision"], publication="review_required",
                ontology_records=records, review_manifest=manifest)


def publication(contract, concept, read):
    identifier = meaning_id(concept)
    try:
        result = read(dict(kb="engineering", term=identifier, limit=1, time_limit=2))
    except (ValueError, OSError, sqlite3.Error):
        return "unavailable"
    if result.get("outcome") == "incomplete" or result.get("page", {}).get("has_more"):
        return "unavailable"
    row = next((row for row in result["result"] if row["meaning_id"] == identifier), None)
    if row is None:
        return "unpublished"
    same_forms = sorted((item["language"], item["written_form"], item["form_type"]) for item in row["forms"])
    expected_forms = sorted((item["language"], item["written_form"], item["form_type"]) for item in forms(concept))
    expected = (DOMAIN, SOURCE, edition(contract, concept), definitions(concept), expected_forms,
                concept.get("valid_from"), concept.get("valid_until"))
    actual = (row["domain_id"], row["source_uri"], row["source_edition"], row["definitions"], same_forms,
              row["valid_from"], row["valid_until"])
    return "matched" if actual == expected else "mismatch"


def lookup(args, read):
    """Read an explicit bundled definition, and check its separate publication where available."""
    from harness import vocabulary
    from harness.flags import flags

    term = args["term"]
    # A request without a language reads the forms of each vocabulary language.
    languages = (args["language"],) if "language" in args else vocabulary.LANGUAGES
    scope, revision = args.get("scope"), args.get("revision")
    offset, limit = args.get("offset", 0), args.get("limit", 20)
    if type(term) is not str or not term.strip() or any(tag not in vocabulary.LANGUAGES for tag in languages):
        raise ValueError("term must be nonempty and language must be a supported vocabulary language")
    if scope is not None and (type(scope) is not str or not scope.strip()):
        raise ValueError("scope must be a nonempty string")
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("revision must be a positive integer")
    if type(offset) is not int or type(limit) is not int or min(offset, limit) < 0:
        raise ValueError("offset and limit must be nonnegative integers")
    contract = vocabulary.load()
    concepts = {(row["id"], row["revision"]): row for row in contract["concepts"]}
    known = any(identifier == term for identifier, _ in concepts)
    if known:
        exact = vocabulary.reference(term, revision)
        matches = [exact] if exact and (scope is None or exact["scope"] == scope) else []
    else:
        found = {}
        for language in languages:
            resolved = vocabulary.resolve(term, language, scope=scope, revision=revision)
            if resolved["vocabulary_revision"] != contract["vocabulary_revision"]:
                raise ValueError("bundled vocabulary lookup revision differs from the canonical contract")
            for match in resolved["matches"]:
                found.setdefault((match["id"], match["revision"]), match)
        matches = [found[key] for key in sorted(found)]
    page = matches[offset:offset + limit] if limit else matches[offset:]
    rows = []
    for match in page:
        concept = concepts[match["id"], match["revision"]]
        state = publication(contract, concept, read)
        missing = [] if state == "matched" else [dict(field="engineering catalogue publication", affects=state)]
        rows.append(dict(concept, meaning_id=meaning_id(concept), publication=state,
                         check=flags("PASS", missing, [concept], asked=args.get("as_of"))))
    total = len(matches)
    next_offset = offset + len(rows) if offset + len(rows) < total else None
    outcome = ("ambiguous" if len({match["id"] for match in matches}) > 1
               else "resolved" if matches else "unknown")
    return dict(kb="engineering", definition_source="contract", vocabulary_revision=contract["vocabulary_revision"],
                status=outcome, result=rows, page=dict(offset=offset, limit=limit, total=total,
                                                      has_more=next_offset is not None, next_offset=next_offset))


def main():
    sys.path.insert(0, str(ROOT))
    from harness.vocabulary import load

    print(json.dumps(project(load()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
