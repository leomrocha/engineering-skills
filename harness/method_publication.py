"""Publish an explicitly reviewed method and prove visibility to its original reader."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from . import acquisition_policy as rules, flags
from .checks import check_warning
from .engineering_review import project_evidence
from .state import digest, encode, require, unique_object

APPLICABILITY = "method_applicability"
ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError)


def binding_id(goal, conditions, revision):
    return digest([goal, conditions, revision])


def approved_binding(config, goal, conditions, revision):
    key = binding_id(goal, conditions, revision)
    binding = config.get("method_needs", {}).get(key)
    if (type(binding) is dict and project_evidence(binding) == binding
            and (binding.get("requirement"), binding.get("conditions"), binding.get("revision"))
            == (goal, conditions, revision)):
        return key, binding
    return key, None


def request_for(store, binding):
    request = dict(binding, project=store.key)
    require(binding.get("project", store.key) == store.key, "method binding belongs to another project")
    if "date" in request["conditions"]:
        date = request["conditions"]["date"]
        require(request.setdefault("date", date) == date, "inconsistent method validity dates")
    key = rules.key(request)
    require(request.get("key", key) == key, "method binding request changed")
    return dict(request, key=key)


def target(store, request, spec):
    """Resolve the approved, local catalogue target without opening a writer."""
    from collection_store import Storage
    from mcp_catalog import catalog_metadata, launch_paths
    from one_database import project_graph_path
    from settings import engineering_layout

    chosen = Path(spec["path"])
    require(not chosen.is_absolute() and ".." not in chosen.parts and chosen.parts[:1] == ("kb",),
            "publication requires a project-relative knowledge database path")
    path = store.project / chosen
    require(path.is_file() and path.resolve() == path and not project_graph_path(path),
            "publication target is unavailable or escapes its owner")
    storage = Storage(store.project)
    configured, official = launch_paths(None, None)
    _, paths, *_ = catalog_metadata(configured, official, project=store.project, compact=True, storage=storage)
    alias = request["kb"]
    require(request["target"] == alias and paths.get(alias) == path,
            "publication target does not match the approved catalogue alias")
    route = storage.routes.get(alias)
    require(not route or route.local and not route.offline_copy, "publication requires the local authoritative copy")
    layout = engineering_layout(path)
    require(layout != "retired" and (layout == "unified") == (alias == "engineering"),
            "unsupported publication target")
    require(not path.name.startswith("mini-"), "publication target is a catalogue sample")
    require(spec["writer"] == ("engineering-in-place" if layout == "unified" else "reviewed-resource"),
            "publication writer is incompatible with its target")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        require({"resource_snapshot", "resource_revision", "snapshot_member"}.issubset(names),
                "publication target does not support reviewed resources")
    return path


def method_requirements(resource):
    """Restore the reviewed structured applicability from the owning resource."""
    serialized = resource.get("details", {}).get(APPLICABILITY)
    require(isinstance(serialized, str), "method has no reviewed applicability")
    applicability = json.loads(serialized, object_pairs_hook=unique_object)
    require(type(applicability) is dict and applicability.keys() == {"premise", "conditions", "exclusions"},
            "method applicability requires a premise, conditions and exclusions")
    premise, conditions, exclusions = (applicability[key] for key in ("premise", "conditions", "exclusions"))
    scope = resource.get("scope")
    require(isinstance(scope, str) and scope.strip() and isinstance(premise, str) and scope in premise,
            "method scope is absent from its original premise")
    require(type(conditions) is dict and conditions.get("scope") == scope
            and all(isinstance(name, str) and name.strip() and value is not None for name, value in conditions.items())
            and type(exclusions) is list and all(type(rule) is dict and rule and all(
                isinstance(name, str) and name.strip() and value is not None for name, value in rule.items())
                for rule in exclusions), "method applicability conditions or exclusions lack exact values")
    return applicability


def require_applicable(spec, candidate):
    """Check the reviewed source premise and actual facts before writing or selecting."""
    scope = method_requirements(spec["resource"])
    require(type(candidate) is dict and digest(candidate) == spec["candidate"]
            and candidate.get(APPLICABILITY) == scope, "private source and reviewed method applicability differ")
    source_fields = ("edition", "locator", "original", "source_scope", "source_limits")
    require(all(isinstance(candidate.get(field), str) for field in source_fields)
            and digest([candidate[field] for field in source_fields]) == spec["source_revision"]
            and scope["premise"] in candidate["original"]
            and candidate["source_scope"] == spec["resource"]["scope"], "exact cited source premise or scope differs")
    actual = spec["request_conditions"]
    date = actual.get("date")
    applicability_date = flags.validity(spec["resource"].get("dates", {}), date)
    # TODO: the code after this check must handle the missing value
    check_warning(not applicability_date.get("unread") and (not date or applicability_date["validity"] == "VALID"),
                  "reviewed method has no applicable validity for the question date")
    positive = scope["conditions"]
    excluded = scope["exclusions"]
    required_fields = set(positive).union(*(rule.keys() for rule in excluded))
    require(not (actual.keys() - required_fields - {"date"}), "method applicability for a requested condition is open")
    require(all(name in actual and actual[name] is not None for name in positive), "a required method condition is unknown")
    require(all(encode(actual[name]) == encode(value) for name, value in positive.items()),
            "reviewed method does not apply to the requested conditions")
    for rule in excluded:
        if any(name in actual and actual[name] is not None and encode(actual[name]) != encode(value)
               for name, value in rule.items()):
            continue
        require(all(name in actual and actual[name] is not None for name in rule), "a method exclusion is unresolved")
        raise ValueError("a reviewed method exclusion applies")
    return scope


def specification(store, config, request):
    require(type(request.get("conditions")) is dict, "method scope is missing")
    key, binding = approved_binding(config, request["requirement"], request["conditions"], request["revision"])
    spec = config.get("method_publications", {}).get(request["key"])
    if spec is None:
        return None
    require(binding and rules.key(request_for(store, binding)) == request["key"],
            "exact owner method binding is absent or changed")
    require(type(spec) is dict and project_evidence(spec) == spec
            and spec.get("binding_digest") == digest(binding), "approved method binding revision differs")
    resource, review = spec["resource"], spec["review"]
    require(type(resource) is dict and resource.get("kind") in {"protocol", "checklist"}
            and resource.get("goal") == request["requirement"] and type(review) is dict,
            "approved resource does not describe the original method question")
    pins = (spec["candidate"], spec["source_revision"])
    require(all(isinstance(pin, str) and len(pin) == 64 and set(pin) <= set("0123456789abcdef") for pin in pins),
            "publication requires exact candidate and source revisions")
    require(spec["candidate"] in config.get("reviewed", {}).get(request["key"], []),
            "the exact method candidate lacks review")
    method_requirements(resource)
    ident = digest([store.key, key, spec["binding_digest"], *pins, request["target"], spec["path"],
                    spec["writer"], "authority", resource])
    return dict(spec, identity=ident, request_conditions=binding["conditions"], review=dict(review, snapshot="method-" + ident))


def visibility_current(store, config, request, spec):
    """The owner can withdraw visibility independently of the completed write."""
    from . import acquisition, components
    latest = acquisition.settings(store)
    if (latest != config or not acquisition.can_read(store, request)
            or not components.effective(store, store.snapshot(), "skills", components.KNOWLEDGE_SEARCH)):
        return False
    current = rules.resolve(latest, request)
    return (current["mode"] != "off"
            and current["effects"]["authority"] != "off" and "authority" not in current["refusals"]
            and latest.get("promote", {}).get(request["key"]) == "authority"
            and ("authority" in current["approvals"] or current["effects"]["authority"] == "auto")
            and latest.get("method_publications", {}).get(request["key"], {}).get("binding_digest")
            == spec["binding_digest"])


def consumer_candidate(store, goal, conditions, revision):
    """Expose one current published resource for this exact owner-bound method question."""
    from . import acquisition
    try:
        config = acquisition.settings(store)
        _, binding = approved_binding(config, goal, conditions, revision)
        if binding is None:
            return None
        request = request_for(store, binding)
        spec = specification(store, config, request)
        if spec is None or not visibility_current(store, config, request, spec):
            return None
        _, candidate = acquisition.indexed_method(store, request, spec["candidate"])
        applicability = require_applicable(spec, candidate)
        path = target(store, request, spec)
        from resources import method_publication_receipt

        receipt = method_publication_receipt(path, spec)
        if receipt is None or target(store, request, spec) != path or not visibility_current(store, config, request, spec):
            return None
        validity = flags.validity(receipt["dates"], request.get("date"))
        if validity.get("unread") or (request.get("date") and validity["validity"] != "VALID"):
            return None
        method = receipt["method"]
        row = dict(kind="resource-method", id=receipt["id"], revision=receipt["revision"],
                   digest=receipt["method_digest"], operation=f"{request['kb']}:{receipt['id']}",
                   goal=method["goal"], conditions=applicability["conditions"], absent=[], steps=method["steps"], method=method)
        from .procedure import reference

        def current():
            try:
                return (visibility_current(store, config, request, spec) and target(store, request, spec) == path
                        and method_publication_receipt(path, spec) == receipt
                        and acquisition.indexed_method(store, request, spec["candidate"])[1] == candidate)
            except ERRORS:
                return False

        return dict(row=row, key=digest(reference(row)), names=[method["goal"]],
                    availability=dict(active=True, available=True, reason="reviewed catalogue resource"),
                    authority=dict(state="PERMITTED", reason="owner permits scoped resource read"),
                    evidence=receipt, current=current)
    except ERRORS:
        return None


def record_delivery(store, request, receipt, selected, current):
    """Record exact method use by this consumer after the original read completes."""
    from . import acquisition
    body = dict(request=request["key"], consumer=store.session, publication=receipt["publication"],
                source_revision=receipt["source_revision"], method=selected["reference"], use=selected["use"],
                binding_revision=request["revision"], applicability=digest(receipt["method"]["applicability"]))
    reference = digest(body)
    with acquisition.database(store, True) as db, db:
        db.execute("BEGIN IMMEDIATE")
        require(current(), "method permission changed before delivery")
        db.execute("""CREATE TABLE IF NOT EXISTS method_delivery(
                      id TEXT PRIMARY KEY, body BLOB NOT NULL)""")
        inserted = db.execute("INSERT OR IGNORE INTO method_delivery VALUES(?,?)", (reference, encode(body))).rowcount
        require(current(), "method permission changed before delivery")
    return dict(status="recorded" if inserted else "reused", reference=reference)


def publish_and_reselect(store, config, request, verification, permit):
    """Use one authority effect and re-run the original procedure reader without an acquisition."""
    try:
        spec = specification(store, config, request)
        if spec is None:
            return None
        if verification["result"] != "PASS" or verification["gaps"] or spec["candidate"] not in verification["retrieved"]:
            return dict(status="blocked", reason="exact private method proof unavailable")
        from . import acquisition

        _, candidate = acquisition.indexed_method(store, request, spec["candidate"])
        require_applicable(spec, candidate)
        if not permit("authority") or not visibility_current(store, config, request, spec):
            return dict(status="blocked", reason="publication permission or binding changed")
        path = target(store, request, spec)
        from resources import method_publication_receipt, publish_method
    except ERRORS as error:
        return dict(status="blocked", reason=str(error) if isinstance(error, ValueError) else type(error).__name__)

    from . import procedure

    def still_permitted():
        state = store.snapshot()
        return (permit("authority") and visibility_current(store, config, request, spec)
                and procedure.candidate_base(store, state)[1] == request["revision"]
                and target(store, request, spec) == path
                and acquisition.indexed_method(store, request, spec["candidate"])[1] == candidate)

    try:
        receipt = method_publication_receipt(path, spec)
        if receipt is None:
            if not still_permitted():
                return dict(status="blocked", reason="procedure catalogue revision or publication permission changed")
            receipt = publish_method(path, spec, candidate, still_permitted)
    except ERRORS as error:
        try:
            receipt = method_publication_receipt(path, spec)
        except ERRORS:
            receipt = None
        if receipt is None:
            return dict(status="blocked" if isinstance(error, ValueError) else "reconcile",
                        reason=str(error) if isinstance(error, ValueError) else type(error).__name__)
    def current():
        try:
            return method_publication_receipt(path, spec) == receipt and still_permitted()
        except ERRORS:
            return False

    if not current():
        return dict(status="withheld", reason="publication visibility changed before delivery")
    try:
        checked = procedure.find(store, request["requirement"], conditions=request["conditions"], record=False)
        use = checked.get("selected_method")
        visible = bool(use and use.get("evidence", {}).get("publication") == receipt["publication"]
                       and use["reference"]["digest"] == receipt["method_digest"])
        reselection = (dict(status="selected", **use) if visible else
                       dict(status="blocked", result=checked["status"], reason="original reader does not expose the reviewed method"))
    except ERRORS as error:
        reselection = dict(status="blocked", reason=type(error).__name__)
    delivered = {}
    if reselection["status"] == "selected":
        try:
            delivered = dict(delivery=record_delivery(store, request, receipt, reselection, current))
        except ERRORS as error:
            delivered = dict(delivery=dict(status="reconcile", reason=type(error).__name__))
    if not current():
        return dict(status="withheld", reason="publication visibility changed before delivery")
    return dict(status="published", receipt=receipt, reselection=reselection, **delivered,
                decision=dict(status="unobserved", reason="the procedure reader records selection, no owner decision was supplied"))
