"""Validate the owned engineering vocabulary and compile its offline exact lookup."""

import argparse
from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata

from .checks import check_warning

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "contracts/vocabulary.json"
SCHEMA = ROOT / "contracts/vocabulary.schema.json"
INDEX = ROOT / "contracts/vocabulary-index.json"
TERMINOLOGY = ROOT / "docs/terminology.md"
LANGUAGES = ("en", "fr")
STATUSES = ("active", "deprecated")
CONCEPT_ID = re.compile(r"[a-z][a-z0-9_]*(?:[.][a-z][a-z0-9_]*)+")
SOFTWARE_RESPONSIBILITIES = tuple(f"responsibility.{name}" for name in (
    "requirements_analyst", "product_manager", "product_owner", "ux_designer", "software_architect", "software_developer",
))


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate vocabulary field {key}")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def schema():
    text = {"type": "string", "minLength": 1}
    texts = {"type": "array", "items": text, "uniqueItems": True}
    revision = {"type": "integer", "minimum": 1}
    identifier = dict(text, pattern=f"^{CONCEPT_ID.pattern}$")
    day = {"anyOf": [dict(text, format="date"), {"type": "null"}]}

    def fields(**properties):
        return {"type": "object", "additionalProperties": False,
                "required": sorted(properties), "properties": properties}

    locator = fields(path=text, locator=text, revision=text)
    pointer = fields(id=identifier, revision=revision)
    translation = fields(label=text, aliases=texts, definition=text, examples=texts, exclusions=texts)
    link = fields(relation=text, kb=text, id=text, revision=revision, locator=text)
    concept = fields(
        id=identifier, revision=revision, scope=text, owner=text, status={"enum": list(STATUSES)},
        valid_from=day, valid_until=day, replacement={"anyOf": [pointer, {"type": "null"}]},
        provenance=locator, translations=fields(**dict.fromkeys(LANGUAGES, translation)),
        links={"type": "array", "items": link},
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            **fields(schema_version={"const": 1}, vocabulary_revision=revision,
                     concepts={"type": "array", "minItems": 1, "items": concept})}


def validate(value, definition, location="vocabulary"):
    """Check the schema types used for local vocabulary records, without a network schema reader."""
    if alternatives := definition.get("anyOf"):
        for alternative in alternatives:
            try:
                validate(value, alternative, location)
            except ValueError:
                continue
            return
        raise ValueError(f"{location}: no permitted type")
    if "const" in definition and (type(value) is not int or value != definition["const"]):
        raise ValueError(f"{location}: unsupported schema version")
    if "enum" in definition and value not in definition["enum"]:
        raise ValueError(f"{location}: unsupported value")
    kind = definition.get("type")
    if kind == "object":
        members = definition["properties"]
        if not isinstance(value, dict) or set(value) != set(members):
            raise ValueError(f"{location}: expected fields {', '.join(sorted(members))}")
        for key in members:
            validate(value[key], members[key], f"{location}.{key}")
    elif kind == "array":
        if not isinstance(value, list) or len(value) < definition.get("minItems", 0):
            raise ValueError(f"{location}: expected a list of sufficient size")
        for index, item in enumerate(value):
            validate(item, definition["items"], f"{location}[{index}]")
        if definition.get("uniqueItems") and len(value) != len(set(value)):
            raise ValueError(f"{location}: repeated form")
    elif kind == "string":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{location}: expected non-empty text")
        if definition.get("pattern") and not re.fullmatch(definition["pattern"], value):
            raise ValueError(f"{location}: malformed identifier")
        if definition.get("format") == "date" and date.fromisoformat(value).isoformat() != value:
            raise ValueError(f"{location}: expected an ISO calendar date")
    elif kind == "integer" and (type(value) is not int or value < definition["minimum"]):
        raise ValueError(f"{location}: expected positive integer")
    elif kind == "null" and value is not None:
        raise ValueError(f"{location}: expected null")


def load(path=SOURCE):
    """Read the authored vocabulary without interpreting an engineering or authority decision."""
    value = read(path)
    validate(value, schema())
    indexed = {}
    for row in value["concepts"]:
        ident = (row["id"], row["revision"])
        if ident in indexed:
            raise ValueError(f"duplicate vocabulary identity {ident}")
        indexed[ident] = row
        origin = PurePosixPath(row["provenance"]["path"])
        if origin.is_absolute() or ".." in origin.parts:
            raise ValueError(f"{ident}: provenance requires a repository-relative path")
        start, end = row["valid_from"], row["valid_until"]
        if start is not None and end is not None and start >= end:
            # TODO: the code after this check must handle the missing value
            check_warning(False, f"{ident}: invalid concept validity interval")
    for ident, row in indexed.items():
        seen = {ident}
        while pointer := row["replacement"]:
            target = pointer["id"], pointer["revision"]
            if row["status"] != "deprecated" or target in seen or target not in indexed:
                raise ValueError(f"{ident}: invalid concept replacement")
            seen.add(target)
            row = indexed[target]
    return value


def normalized(value, scope):
    value = unicodedata.normalize("NFC", value.strip())
    return value if scope == "unit" else " ".join(value.casefold().split())


def compile_index(document):
    rows = {language: {} for language in LANGUAGES}
    latest = {}
    for record in document["concepts"]:
        ident, revision, scope = record["id"], record["revision"], record["scope"]
        latest[ident] = max(revision, latest.get(ident, 0))
        for language, words in record["translations"].items():
            scope_index = rows[language].setdefault(scope, {})
            entry = {key: record[key] for key in ("id", "revision", "scope", "status", "replacement")}
            entry["label"] = words["label"]
            for form in dict.fromkeys(normalized(value, scope) for value in (words["label"], *words["aliases"])):
                scope_index.setdefault(form, []).append(entry)
    return dict(vocabulary_revision=document["vocabulary_revision"], latest=latest, forms=rows)


@lru_cache(maxsize=1)
def snapshot():
    index = read(INDEX)
    if index.get("source_sha256") != hashlib.sha256(SOURCE.read_bytes()).hexdigest():
        # TODO: the code after this check must handle the missing value
        check_warning(False, "offline vocabulary index differs from its source")
    return index


@lru_cache(maxsize=1)
def canonical():
    return load()


def reference(ident, revision=None):
    """Find an exact concept revision. Read the newest record only when the caller omits its revision."""
    rows = [row for row in canonical()["concepts"] if row["id"] == ident]
    if revision is None:
        return max(rows, key=lambda row: row["revision"], default=None)
    return next((row for row in rows if row["revision"] == revision), None)


def responsibility_forms():
    """Return owned role forms with their exact responsibility and professional profile."""
    current = snapshot()["latest"]
    for ident in SOFTWARE_RESPONSIBILITIES:
        row = reference(ident, current.get(ident))
        if row is None or row["status"] != "active" or row["scope"] != "responsibility":
            continue
        for words in row["translations"].values():
            role = dict(id=ident, revision=row["revision"], label=words["label"], owner_profile="software-engineer")
            for name in (words["label"], *words["aliases"]):
                yield name, role


def resolve(text, language, scope=None, revision=None):
    """Return all applicable spelling matches. A form alone does not choose a sense."""
    if not isinstance(text, str) or not text.strip() or language not in LANGUAGES:
        raise ValueError("use nonempty vocabulary text and a supported language")
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("use a positive concept revision")
    current = snapshot()
    forms = current["forms"][language]
    scopes = forms if scope is None else (scope,)
    rows = [entry for name in scopes for entry in forms.get(name, {}).get(normalized(text, name), ())
            if entry["revision"] == (revision if revision is not None else current["latest"][entry["id"]])]
    rows.sort(key=lambda row: (row["id"], row["revision"]))
    status = "AMBIGUOUS" if len(rows) > 1 else "FOUND" if rows else "NOT_FOUND"
    return dict(status=status, vocabulary_revision=current["vocabulary_revision"], matches=rows)


def terminology(document):
    lines = ["# Engineering vocabulary", "",
             "Generate this reference from the [canonical vocabulary](../contracts/vocabulary.json).",
             f"Vocabulary revision {document['vocabulary_revision']}.", "",
             "A written form can name several concepts. Select its scope and revision before use.", ""]
    for row in document["concepts"]:
        english, french = (row["translations"][language] for language in LANGUAGES)
        lines += [f"## {english['label']} — {row['id']}", "",
                  f"Revision {row['revision']}. Scope `{row['scope']}`. Status `{row['status']}`.", "",
                  english["definition"], "", f"**Français** {french['label']}. {french['definition']}", ""]
    return "\n".join(lines).encode()


def outputs():
    document = load()
    index = dict(compile_index(document), source_sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest())
    return {SCHEMA: encoded(schema()), INDEX: encoded(index), TERMINOLOGY: terminology(document)}


def verify():
    for path, data in outputs().items():
        if not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"stale vocabulary output {path.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("generate", "verify"))
    args = parser.parse_args()
    if args.operation == "generate":
        for path, data in outputs().items():
            path.write_bytes(data)
    else:
        verify()
    print(f"{args.operation}: vocabulary revision {load()['vocabulary_revision']}")


if __name__ == "__main__":
    main()
