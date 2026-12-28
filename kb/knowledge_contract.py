"""Version negotiation for the read-only knowledge catalogue."""

VERSION = "1"
EXACT_RECORDS = frozenset({
    "get", "statement_source", "passage_source", "fact_record", "media_record",
    "discovery_record", "private_record_exact",
})
PAGED = {"search_kbs": "catalog-search", "impact": "catalog-dependency-expansion"}
CAPABILITIES = {
    **PAGED, **dict.fromkeys(EXACT_RECORDS, "catalog-record-read"),
    "meanings": "catalog-meaning-read",
}
VERSION_FIELD = {
    "type": "string",
    "enum": [VERSION],
    "description": "Use version 1 for the typed catalogue result. Omit for the legacy encoding.",
}
CURSOR_FIELD = {
    "type": "object",
    "properties": {"offset": {"type": "integer", "minimum": 1}, "snapshot": {"type": "string", "minLength": 1}},
    "required": ["offset", "snapshot"],
    "additionalProperties": False,
    "description": "Pass the prior page cursor on the same reader with the original query and filters.",
}
IMPACT_DIRECTION = {
    "type": "string", "enum": ["reverse", "forward"],
    "description": 'Read reverse dependents or forward references. Forward requires frontier. Example: "forward".',
}
IMPACT_FRONTIER_FIELDS = {
    "frontier": {"type": "boolean", "description": "Use the private resumable frontier of version 1. Example: true."},
    "after": {"type": "string", "description": 'Opaque frontier handle from the earlier page. Example: "0a9c…".'},
    "nodes": {"type": "integer", "minimum": 1, "description": "Maximum new records on this page. Example: 200."},
    "work": {"type": "integer", "minimum": 1, "description": "Maximum logical neighbor probes on this page. Example: 800."},
    "examined": {"type": "integer", "minimum": 1, "description": "Maximum candidate rows examined on this page. Example: 400."},
    "milliseconds": {"type": "integer", "minimum": 1, "description": "Page time budget in milliseconds. Example: 2000."},
    "database_work": {"type": "integer", "minimum": 1,
                      "description": "Page SQLite virtual-machine instruction budget. Example: 200000."},
    "path_work": {"type": "integer", "minimum": 1,
                  "description": "Maximum path enumeration steps on this page. Example: 100."},
    "path_targets": {"type": "array", "items": {"type": "string"},
                     "description": 'Record IDs for which to enumerate verified paths. Example: ["record-4"].'},
}

MEANING_FIELDS = {
    "definition_source": {"type": "string", "enum": ["catalog", "contract"],
                          "description": "Read the catalogue or the bundled vocabulary contract."},
    "scope": {"type": "string", "description": "Select one scope of the bundled vocabulary."},
    "revision": {"type": "integer", "minimum": 1, "description": "Select a recorded revision of a bundled sense."},
}


def describe(tool):
    """Describe the added fields and version metadata of one catalogue tool."""
    if tool not in CAPABILITIES:
        return {}, {}
    properties = {"operation_version": VERSION_FIELD}
    if tool in PAGED:
        properties["cursor"] = CURSOR_FIELD
    if tool == "impact":
        properties["direction"] = IMPACT_DIRECTION
        properties.update(IMPACT_FRONTIER_FIELDS)
    if tool == "meanings":
        properties.update(MEANING_FIELDS)
    return properties, dict(capability_id=CAPABILITIES[tool], read_versions=[VERSION],
                            write_versions=[], dispatch_versions=[])


def start(tool, arguments):
    """Validate negotiation before opening the catalogue. Preserve legacy argument validation."""
    if type(arguments) is not dict or tool not in CAPABILITIES:
        return arguments, False
    properties, _ = describe(tool)
    if "operation_version" not in arguments:
        if arguments.keys() & (properties.keys() - {"operation_version"}):
            raise ValueError("versioned controls require operation_version 1")
        return arguments, False
    if arguments["operation_version"] != VERSION:
        raise ValueError(f"{tool} supports operation_version {VERSION} for reads")
    args = {key: value for key, value in arguments.items() if key != "operation_version"}
    if tool in PAGED and "cursor" in args:
        cursor = args.pop("cursor")
        if (type(cursor) is not dict or cursor.keys() != {"offset", "snapshot"}
                or type(cursor["offset"]) is not int or cursor["offset"] <= 0
                or type(cursor["snapshot"]) is not str or not cursor["snapshot"]):
            raise ValueError("cursor requires a positive offset and the original snapshot")
        if "offset" in args or "snapshot" in args:
            raise ValueError("send the cursor or the offset and snapshot")
        args.update(cursor)
    if tool == "impact":
        frontier = args.get("frontier", False)
        if frontier is True:
            if {"offset", "snapshot"} & args.keys():
                raise ValueError("private frontier uses its after handle instead of offset and snapshot")
        else:
            if frontier is not False or (IMPACT_FRONTIER_FIELDS.keys() - {"frontier"}) & args.keys():
                raise ValueError("private frontier controls require frontier=true and its after handle")
            if args.pop("direction", "reverse") != "reverse":
                raise ValueError("impact supports reverse direction unless frontier=true")
            args.pop("frontier", None)
    if tool == "search_kbs" and (args.get("access", "local") != "local"
                                  or args.get("public_query") or args.get("dbpedia_resource")):
        raise ValueError("version 1 search requires local access")
    if tool in EXACT_RECORDS:
        if type(args.get("source_revision")) is not str:
            raise ValueError("version 1 exact lookup requires source_revision")
        if tool == "discovery_record" and not args.get("record_id"):
            raise ValueError("version 1 exact discovery lookup requires record_id")
    return args, True


def vocabulary_request(tool, args, versioned):
    if tool != "meanings" or not versioned:
        return None
    extras = args.keys() & MEANING_FIELDS.keys()
    source = args.get("definition_source", "catalog")
    if source == "catalog":
        if extras - {"definition_source"}:
            raise ValueError("scope and revision require definition_source contract")
        args.pop("definition_source", None)
        return None
    if source != "contract":
        raise ValueError("definition_source must be catalog or contract")
    allowed = {"kb", "term", "language", "as_of", "limit", "offset", "definition_source", "scope", "revision"}
    if args.keys() - allowed or not {"kb", "term"} <= args.keys():
        raise ValueError("contract meanings requires kb and term, with optional language, scope, revision, as_of, limit and offset")
    if args["kb"] != "engineering":
        raise ValueError("the bundled vocabulary projects to the engineering catalogue")
    return args


def version_fields(tool, version=VERSION):
    return dict(capability_id=CAPABILITIES[tool], operation_version=version, encoding="json")


def finish(tool, data, versioned):
    """Add the selected version and preserve each legacy field."""
    if not versioned:
        return data
    result = {**data, **version_fields(tool)}
    if tool not in PAGED:
        return result
    payload = result["result"] if tool == "impact" and isinstance(result.get("result"), dict) else result
    if payload is not result:
        payload = dict(payload)
        result["result"] = payload
    if tool == "impact":
        payload.setdefault("direction", "reverse")
        if payload.get("frontier") is True:
            return result
    page = payload.get("page")
    if isinstance(page, dict):
        payload["page"] = page = dict(page)
        following, snapshot = page.get("next_offset"), page.get("snapshot")
        usable = (page.get("has_more") and page.get("continuation") != "unavailable"
                  and type(following) is int and following > page.get("offset", 0) and bool(snapshot))
        page["cursor"] = dict(offset=following, snapshot=snapshot) if usable else None
        covered = payload.get("total_complete", payload.get("outcome") == "complete")
        page["coverage"] = ("incomplete" if not covered
                            or (page.get("has_more") and not usable)
                            else "paged" if page.get("has_more") else "complete")
    groups = ("matches", "dependents", "neighbors")
    for key in groups:
        if key in payload:
            payload[key] = [with_pinned_expand(row) for row in payload[key]]
    if isinstance(payload.get("root"), dict):
        payload["root"] = with_pinned_expand(payload["root"])
    return result


def with_pinned_expand(row):
    pointer = row.get("expand")
    if pointer and pointer.get("tool") in EXACT_RECORDS and pointer.get("arguments", {}).get("source_revision"):
        return {**row, "expand": {**pointer, "arguments": {**pointer["arguments"], "operation_version": VERSION}}}
    return row
