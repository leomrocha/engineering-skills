"""Private edition inventory and lookup. JSON on stdin and stdout; no network."""

import contextlib
import datetime
import fcntl
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from resource_store import end_stopped_write  # noqa: E402
from harness.checks import record_stop, require  # noqa: E402

# The one database file of the project for every snapshot. An earlier program wrote one file DIGEST.sqlite3 for each snapshot, and
# these files stay readable.
FILE = "issue9-snapshots.sqlite3"
COLUMNS = {
    "metadata": "key value",
    "unit": "id kind locator parent payload source_page",
    "reference": "src relation target",
    "term": "label id",
}

# A unit, its senses and their governed forms. CROSS JOIN starts each search with the units that the walk found.
UNIT_TREE = """WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL SELECT u.id FROM tree CROSS JOIN unit u ON u.parent=tree.id)
    SELECT u.id,kind,locator,parent,payload,source_page FROM tree CROSS JOIN unit u ON u.id=tree.id ORDER BY u.id"""


class Failure(ValueError):
    """Stable diagnostic safe to return without exposing corpus contents."""


require = partial(require, error=Failure)


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def trusted(path, directory=False):
    st = path.lstat()
    require(
        not path.is_symlink()
        and (path.is_dir() if directory else path.is_file())
        and st.st_uid == os.geteuid()
        and not st.st_mode & 0o077,
        "unsafe_private_path",
    )
    return path


def project_root():
    binding = Path(os.environ["ENGINEERING_SKILLS_BINDING"]).resolve(strict=True)
    require(
        binding.name == "binding.json" and binding.parent.name == ".engineering-skills",
        "binding_conflict",
    )
    return trusted(binding.parent / "private", directory=True)


def sha(value):
    require(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid_digest"
    )
    return value


# Required fields and possible parents for each source or project record.
TYPES = {
    "page": ("physical printed disposition", ()),
    "rule": (
        "section condition applicability exceptions procedure exception_evidence pass_criteria",
        (),
    ),
    "recommendation": ("guidance applicability", ()),
    "word": ("label approval column_locators", ()),
    "sense": ("label part_of_speech meaning use_conditions", ("word",)),
    "form": ("label grammatical_role transitivity conditions", ("sense",)),
    "alternative": ("label position target_kind conditions", ("sense",)),
    "example": ("ste non_ste", ("alternative", "sense", "rule", "recommendation")),
    "help": (
        "category text",
        ("form", "alternative", "sense", "rule", "recommendation"),
    ),
    "exception": ("condition evidence", ("rule", "form", "sense")),
    "technical_term": ("label concept domain evidence category usage", ()),
    "index": ("label", ()),
}


def reconcile_issue9_dictionary(units, inventory):
    require(
        inventory.get("publisher_word_counts") == {"approved": 875, "unapproved": 1274},
        "publisher_totals_mismatch",
    )
    entries = {
        unit["id"]: {"approval": unit["data"]["approval"], "locator": unit["locator"], "senses": []}
        for unit in units if unit["kind"] == "word"
    }
    for unit in units:
        if unit["kind"] == "sense":
            entries[unit["parent"]]["senses"].append(unit["id"])
    for entry in entries.values():
        entry["senses"].sort()
    require(
        bool(entries) and all(e["senses"] for e in entries.values())
        and entries == inventory.get("printed_dictionary_entries"),
        "printed_inventory_mismatch",
    )


def validate(seed, inventory):
    units = seed["units"]
    by_id = {u["id"]: u for u in units}
    require(units and len(units) == len(by_id), "duplicate_or_empty_inventory")
    expected = inventory["units"]
    require(set(expected) == set(by_id), "inventory_mismatch")
    for uid, u in by_id.items():
        fields, parents = TYPES[u["kind"]]
        data = u["data"]
        require(
            isinstance(uid, str)
            and uid
            and isinstance(u["locator"], str)
            and u["locator"]
            and isinstance(data, dict)
            and all(f in data for f in fields.split()),
            "invalid_unit",
        )
        require(
            expected[uid] == digest(canonical(u).encode()), "inventory_field_mismatch"
        )
        parent = u.get("parent")
        require(
            (not parents and parent is None)
            or by_id.get(parent, {}).get("kind") in parents,
            "invalid_parent",
        )
        if u["kind"] == "rule" and "roles" in data:
            require(
                isinstance(data["roles"], list)
                and all(
                    isinstance(role, str) and role.strip() for role in data["roles"]
                ),
                "invalid_rule_roles",
            )
        if u["kind"] == "word":
            require(
                data["approval"] in ("approved", "unapproved")
                and len(data["column_locators"]) == 4,
                "invalid_dictionary_columns",
            )
        if u["kind"] == "help":
            require(data["category"] in (1, 2, 3, 4), "invalid_help_category")
        if u["kind"] == "technical_term":
            require(
                data["category"] in ("technical_noun", "technical_verb")
                and data["domain"],
                "invalid_technical_term",
            )
        if u["kind"] == "alternative":
            require(
                isinstance(data["position"], int)
                and data["position"] > 0
                and data["target_kind"] in ("word", "phrase", "technical_term"),
                "invalid_alternative",
            )
        for relation, target in u.get("references", []):
            require(bool(relation) and target in by_id, "invalid_reference")
    positions = [
        (u["parent"], u["data"]["position"])
        for u in units
        if u["kind"] == "alternative"
    ]
    require(len(set(positions)) == len(positions), "duplicate_alternative_position")
    counts = {kind: sum(u["kind"] == kind for u in units) for kind in TYPES}
    for status in ("approved", "unapproved"):
        counts[status] = sum(
            u["kind"] == "word" and u["data"]["approval"] == status for u in units
        )
    require(counts == inventory["counts"], "inventory_count_mismatch")
    if seed["track"] == "issue9":
        rules = [u for u in units if u["kind"] == "rule"]
        pages = [u["data"]["physical"] for u in units if u["kind"] == "page"]
        require(
            set(pages) == set(range(1, 435))
            and len({u["data"]["section"] for u in rules}) == 9,
            "publisher_structure_mismatch",
        )
        require(
            all(
                u.get("source_page") in pages
                for u in units
                if u["kind"] not in ("technical_term", "page")
            ),
            "unlocated_edition_unit",
        )
        require(
            counts["rule"] == 53
            and counts["recommendation"] == 8
            and counts["page"] == 434,
            "publisher_totals_mismatch",
        )
        reconcile_issue9_dictionary(units, inventory)
    else:
        require(seed["track"] == "synthetic", "unsupported_track")
    return by_id


def authorize(root, request, operation):
    cfg = read(trusted(root / "issue9-access.json"))
    require(
        cfg["uid"] == os.geteuid()
        and request["project"] == cfg["project"]
        and request["recipient"] == cfg["recipient"]
        and request["purpose"] == cfg["purpose"],
        "scope_denied",
    )
    current = datetime.datetime.now(datetime.timezone.utc)
    if operation in ("import", "promote", "rollback"):
        require(cfg["recipient"] == cfg["curator"], "curator_required")
    allowed = []
    for grant in cfg["grants"]:
        if (
            grant["operation"] == operation
            and grant["edition"] == request["edition"]
            and grant["recipient"] == cfg["recipient"]
            and grant["purpose"] == cfg["purpose"]
            and grant["evidence"]
            and not grant.get("revoked", False)
        ):
            if (
                grant.get("expires")
                and datetime.datetime.fromisoformat(grant["expires"]) <= current
            ):
                continue
            allowed.append(grant)
    require(allowed, "permission_missing")
    return cfg, allowed


def write_selection(root, value):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(canonical(value).encode())
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, root / "issue9-selection.json")
        fd = os.open(root, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)


def connect(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


def snapshot(root, pin, name=None):
    sha(pin)
    if name is None:
        name = pin + ".sqlite3"
    require(
        isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_-]+\.sqlite3", name),
        "unsafe_private_path",
    )
    path = trusted(root / name)
    require(digest(path.read_bytes()) == pin, "snapshot_corrupt")
    return path


def rows_digest(rows):
    """The digest that names a snapshot: rows holds the rows of each table of COLUMNS."""
    total = hashlib.sha256()
    for table in COLUMNS:
        for line in sorted(canonical([table, *row]) for row in rows[table]):
            total.update(line.encode() + b"\n")
    return total.hexdigest()


@contextlib.contextmanager
def open_snapshot(root, pin, name=None):
    """A connection with the tables of COLUMNS of one snapshot, after the test of its digest. name: the configured file of
    the snapshot. A snapshot of an earlier program has a file of its own."""
    own = sha(pin) + ".sqlite3"
    if name not in (None, own) or os.path.lexists(root / own):
        with contextlib.closing(connect(snapshot(root, pin, name))) as db:
            yield db
        return
    path = trusted(root / FILE)
    end_stopped_write(path)
    uri = path.resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        try:
            db.execute("BEGIN")
            found = db.execute("SELECT number FROM snapshot WHERE snapshot=?", (pin,)).fetchone()
            require(found, "snapshot_absent")
            rows = {}
            for table, names in COLUMNS.items():
                # CROSS JOIN keeps the order of the search. A view finds a row by its own index and then tests the snapshot.
                # The digest reads the complete snapshot, so its search starts with the rows of the snapshot.
                values = ",".join("s." + n for n in names.split())
                stored, member = f"stored_{table} s", "snapshot_row r"
                match = f"ON r.row_id=s.row_id AND r.table_name='{table}' AND r.number={found[0]}"
                db.execute(f"CREATE TEMP VIEW {table} AS SELECT {values} FROM {stored} CROSS JOIN {member} {match}")
                rows[table] = db.execute(f"SELECT {values} FROM {member} CROSS JOIN {stored} {match}")
            require(rows_digest(rows) == pin, "snapshot_corrupt")
        except sqlite3.DatabaseError as error:
            raise Failure("snapshot_corrupt") from error
        yield db


def store_snapshot(db, rows):
    """Write the rows of a snapshot into the open transaction of db and return its digest. A row that is there stays."""
    pin = rows_digest(rows)
    if db.execute("SELECT 1 FROM snapshot WHERE snapshot=?", (pin,)).fetchone():
        return pin
    number = db.execute("INSERT INTO snapshot(snapshot) VALUES(?)", (pin,)).lastrowid
    for table, names in COLUMNS.items():
        columns = ",".join(names.split())
        for row in rows[table]:
            key = digest(canonical(list(row)).encode())
            db.execute(
                f"INSERT OR IGNORE INTO stored_{table}(sha256,{columns}) VALUES(?{',?' * len(row)})",
                (key, *row),
            )
            db.execute(
                f"INSERT INTO snapshot_row SELECT ?,?,row_id FROM stored_{table} WHERE sha256=?",
                (number, table, key),
            )
    return pin


def metadata(db):
    return {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM metadata")}


def check_scope(meta, request, cfg, grant):
    require(
        meta["project"] == request["project"]
        and meta["edition"] == request["edition"]
        and meta["schema"] == 1
        and any(
            meta["representations"] == row["representations"]
            and meta["inventory_digest"] in row["inventories"]
            for row in grant
        )
        and meta["policy"] == cfg["policy"]
        and meta["glossary"] == cfg["glossary"],
        "pin_conflict",
    )


def build(root, req):
    cfg, grant = authorize(root, req, "import")
    seed, inv = req["seed"], req["inventory"]
    pin = digest(canonical(inv).encode())
    meta = {
        k: seed[k]
        for k in ("edition", "track", "representations", "policy", "glossary")
    }
    for representation in meta["representations"]:
        sha(representation)
    require(
        meta["representations"] and pin == sha(req["inventory_digest"]),
        "inventory_pin_mismatch",
    )
    meta.update(schema=1, project=req["project"], inventory_digest=pin)
    check_scope(meta, req, cfg, grant)
    units = validate(seed, inv)
    require(
        inv["edition"] == meta["edition"]
        and inv["track"] == meta["track"]
        and inv["representations"] == meta["representations"],
        "inventory_scope_mismatch",
    )
    meta["logical_digest"] = digest(
        canonical(sorted(units.values(), key=lambda u: u["id"])).encode()
    )
    rows = {
        "metadata": sorted((k, canonical(v)) for k, v in meta.items()),
        "unit": [
            (uid, u["kind"], u["locator"], u.get("parent"), canonical(u["data"]), canonical(u.get("source_page")))
            for uid, u in sorted(units.items())
        ],
        "reference": sorted(
            {(uid, r, t) for uid, u in units.items() for r, t in u.get("references", [])}
        ),
        "term": sorted(
            (u["data"]["label"].casefold(), uid)
            for uid, u in units.items()
            if u["kind"] in ("word", "sense", "form", "technical_term", "index")
            and u["data"].get("label")
        ),
    }
    path = root / FILE
    held = os.open(
        root / "issue9-build.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600
    )
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        new = not os.path.lexists(path)
        if new:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        trusted(path)
        try:
            with contextlib.closing(sqlite3.connect(path, isolation_level=None, timeout=60)) as db:
                db.execute("BEGIN IMMEDIATE")
                for statement in Path(__file__).with_suffix(".sql").read_text().split(";"):
                    db.execute(statement)
                pin = store_snapshot(db, rows)
                require(
                    db.execute("PRAGMA integrity_check").fetchone() == ("ok",),
                    "integrity_failure",
                )
                cfg, grant = authorize(root, req, "import")
                check_scope(meta, req, cfg, grant)
                db.execute("COMMIT")
        except BaseException:
            if new:
                for name in (path.name, path.name + "-journal"):
                    (root / name).unlink(missing_ok=True)
            raise
        return {"snapshot": pin, **meta, "counts": inv["counts"]}
    finally:
        os.close(held)


def select(root, req, operation):
    cfg, grant = authorize(root, req, operation)
    pin = req["snapshot"]
    names = cfg.get("snapshot_files", {})
    name = names.get(pin)
    with open_snapshot(root, pin, name) as db:
        meta = metadata(db)
    check_scope(meta, req, cfg, grant)
    require(meta.get("qualification") != "pending", "reconciliation_required")
    pointer = root / "issue9-selection.json"
    previous = read(trusted(pointer)) if pointer.exists() else {}
    require(req["previous"] == previous.get("snapshot"), "selection_changed")
    history = previous.get("history", [])
    if operation == "rollback":
        require(pin in history, "unknown_predecessor")
    elif previous and previous["snapshot"] != pin:
        # Authorize the pinned predecessor before hashing or opening its file.
        check_scope(previous, req, cfg, grant)
        old_name = names.get(previous["snapshot"], previous.get("file"))
        with open_snapshot(root, previous["snapshot"], old_name) as old:
            prior_meta = metadata(old)
            check_scope(prior_meta, req, cfg, grant)
            require(
                all(previous.get(k) == v for k, v in prior_meta.items()),
                "selection_conflict",
            )
            with open_snapshot(root, pin, name) as new:
                for table in ("unit", "reference", "term"):
                    prior = set(old.execute("SELECT * FROM " + table))
                    require(
                        prior.issubset(set(new.execute("SELECT * FROM " + table))),
                        "retention_failure",
                    )
    if previous.get("snapshot") and previous["snapshot"] not in history:
        history = history + [previous["snapshot"]]
    result = {
        **meta,
        "snapshot": pin,
        "history": history,
        "rights_record": "issue9-access.json",
        **({"file": name} if name is not None else {}),
    }
    cfg, grant = authorize(root, req, operation)
    check_scope(meta, req, cfg, grant)
    write_selection(root, result)
    return result


def lookup(root, req, cache=None, *, candidate=False):
    cfg, grant = authorize(root, req, "lookup")
    pointer = "issue9-selection.json"
    if candidate:
        require(cfg["recipient"] == cfg["curator"], "curator_required")
        pointer = "issue9-candidate.json"
    selected = read(trusted(root / pointer))
    pin = sha(req["snapshot"])
    require(selected["snapshot"] == pin, "selection_changed")
    require(req["locale"] == "en", "invalid_query")
    results = []
    # Only a caller-owned draft cache may span calls. Stored values are immutable JSON.
    cache_key = canonical(
        [
            str(root.resolve()),
            cfg["uid"],
            cfg["project"],
            cfg["recipient"],
            cfg["purpose"],
            pin,
            cfg["policy"],
            cfg["glossary"],
            grant,
            req["locale"],
            req["items"],
        ]
    )
    require(
        len({i["id"] for i in req["items"]}) == len(req["items"]),
        "duplicate_query_item",
    )
    if candidate or "file" in selected:
        check_scope(selected, req, cfg, grant)
    with open_snapshot(root, pin, selected.get("file")) as db:
        meta = metadata(db)
        check_scope(meta, req, cfg, grant)
        if not candidate:
            require(meta.get("qualification") != "pending", "reconciliation_required")
        require(
            all(selected.get(k) == v for k, v in meta.items())
            and selected["rights_record"] == "issue9-access.json",
            "selection_conflict",
        )
        if cache is not None and cache_key in cache:
            results = json.loads(cache[cache_key])
            pending = []
        else:
            pending = req["items"]
        for item in pending:
            require(
                all(
                    isinstance(item[k], str)
                    for k in ("id", "context", "role", "domain")
                ),
                "invalid_query",
            )
            require(
                sum(k in item for k in ("unit", "term", "rules_for_role")) == 1,
                "invalid_query",
            )
            if "rules_for_role" in item:
                require(
                    item["rules_for_role"] is True and bool(item["role"]),
                    "invalid_query",
                )
                ids = [
                    r[0]
                    for r in db.execute(
                        """SELECT DISTINCT u.id FROM unit u,
                    json_each(u.payload,'$.roles') role WHERE u.kind='rule' AND role.value=?
                    ORDER BY u.id""",
                        (item["role"],),
                    )
                ]
            elif "unit" in item:
                ids = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM unit WHERE id=?", (item["unit"],)
                    )
                ]
            else:
                ids = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM term WHERE label=? ORDER BY id",
                        (item["term"].casefold(),),
                    )
                ]
            records = {}
            for uid in ids:
                # Include the dictionary entry, its senses and their governed forms.
                top = uid
                while True:
                    parent = db.execute(
                        "SELECT parent FROM unit WHERE id=?", (top,)
                    ).fetchone()[0]
                    if not parent:
                        break
                    top = parent
                rows = db.execute(UNIT_TREE, (top,))
                for key, kind, locator, parent, payload, source_page in rows:
                    data = json.loads(payload)
                    if kind == "technical_term" and data["domain"] != item["domain"]:
                        continue
                    records[key] = dict(
                        id=key,
                        kind=kind,
                        locator=locator,
                        parent=parent,
                        data=data,
                        source_page=json.loads(source_page),
                        references=list(
                            db.execute(
                                "SELECT relation,target FROM reference WHERE src=? ORDER BY relation,target",
                                (key,),
                            )
                        ),
                    )
            sense_count = sum(r["kind"] == "sense" for r in records.values())
            status = (
                "absent"
                if not records
                else "review_sense"
                if sense_count > 1
                else "retrieved"
            )
            results.append(
                dict(id=item["id"], disposition=status, records=list(records.values()))
            )
    cfg, grant = authorize(root, req, "lookup")
    check_scope(meta, req, cfg, grant)
    if cache is not None:
        cache[cache_key] = canonical(results)
    return {
        "request_id": req["request_id"],
        "snapshot": pin,
        "edition": meta["edition"],
        "project": meta["project"],
        "policy": cfg["policy"],
        "glossary": cfg["glossary"],
        "track": meta["track"],
        "items": results,
        **({"review_candidate": True} if candidate else {}),
    }


def dispatch(root, req, op):
    if op in ("lookup", "inspect-candidate"):
        return lookup(root, req, candidate=(op == "inspect-candidate"))
    require(op in ("build", "promote", "rollback"), "unknown_operation")
    return build(root, req) if op == "build" else select(root, req, op)


def main():
    try:
        require(len(sys.argv) == 2, "unknown_operation")
        result = dispatch(project_root(), json.load(sys.stdin), sys.argv[1])
    except (
        Failure,
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        sqlite3.Error,
    ) as exc:
        record_stop(exc)
        print(
            canonical(
                {
                    "status": "unavailable",
                    "diagnostic": str(exc)
                    if isinstance(exc, Failure)
                    else "invalid_or_missing_input",
                }
            )
        )
        return 2
    print(canonical(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
