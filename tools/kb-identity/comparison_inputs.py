"""Group exact locators by their verified SQLite input and destination binding."""
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass


@contextmanager
def _read_transaction(connection):
    """End only the explicit transaction opened here, including in autocommit mode."""
    if connection.in_transaction:
        raise ValueError('expected an idle connection')
    connection.execute('BEGIN')
    try:
        yield
    finally:
        connection.execute('ROLLBACK')


@dataclass(frozen=True)
class CommittedView:
    digest: str


@dataclass(frozen=True)
class Input:
    database: str
    locator: str
    view: CommittedView | None
    blocked_reason: str = ''


@dataclass(frozen=True, order=True)
class PolicyVersion:
    schema: str
    key_definition: str
    field_roles: str
    codec: str
    comparison: str


@dataclass(frozen=True)
class Destination:
    # Exact binding identity supplied by the owner-approved configuration adapter.
    binding_id: str
    view: CommittedView


@dataclass(frozen=True, order=True)
class Comparison:
    database: str
    input_digest: str
    binding_id: str
    destination_digest: str
    policy: PolicyVersion


def comparisons(inputs, destinations, policy):
    """Return ordered (comparison, exact locators) pairs and blocked observations.

    destinations maps each alias to its explicit binding identity and committed view.
    A caller must discard results if the observed state changes during comparison.
    """
    if not isinstance(policy, PolicyVersion) or not all(isinstance(v, str) and v for v in vars(policy).values()):
        raise ValueError('missing schema or comparison version')
    locators = set()
    groups = defaultdict(list)
    blocked = []
    for item in sorted(set(inputs), key=lambda row: (row.database, row.locator)):
        identity = item.database, item.locator
        if not all(identity) or identity in locators:
            raise ValueError(f'missing or conflicting input identity: {identity!r}')
        locators.add(identity)
        if item.view is None and item.blocked_reason:
            blocked.append(item)
            continue
        destination = destinations.get(item.database)
        if (type(destination) is not Destination or type(destination.view) is not CommittedView
                or not isinstance(destination.binding_id, str) or not destination.binding_id.strip() or type(item.view) is not CommittedView
                or item.blocked_reason):
            raise ValueError(f'missing verified digest for {identity!r}')
        key = Comparison(item.database, item.view.digest, destination.binding_id, destination.view.digest, policy)
        groups[key].append(item.locator)
    return tuple((key, tuple(groups[key])) for key in sorted(groups)), tuple(blocked)


def affected_references(changed, previous_edges, current_edges):
    """Return every changed key and every transitive dependent, including removed links.

    Each edge is (dependency, dependent). Keys must use the runner's typed identity.
    """
    dependents = defaultdict(set)
    previous, current = set(previous_edges), set(current_edges)
    for source, target in previous | current:
        dependents[source].add(target)
    seen = set(changed) | {target for _, target in previous ^ current}
    pending = list(seen)
    while pending:
        key = pending.pop()
        new = dependents[key] - seen
        pending.extend(new)
        seen.update(new)
    return frozenset(seen)


def changed_locators(previous, current):
    """Return reference invalidation seeds across two plans, including removed locators."""
    def by_locator(plan):
        work, blocked = plan
        indexed = {(key.database, locator): key for key, locators in work for locator in locators}
        indexed.update({(item.database, item.locator): item for item in blocked})
        return indexed

    old, new = by_locator(previous), by_locator(current)
    return frozenset(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
