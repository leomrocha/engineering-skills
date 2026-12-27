"""Order optional context without changing engineering duties or authority."""


def optional_order(rows, *, use_strengths):
    """Keep the best covered candidates first, then apply known ordinal strength."""
    def key(row):
        strength = row["strength"] if use_strengths else None
        return -row["coverage"], strength is None, -(strength or 0)

    return sorted(rows, key=key)


def order_evidence(entries, goals):
    """Use only already eligible links and preserve every link's scope and status."""
    choices = []
    for entry in entries:
        eligible = [goals[ident]["activity_projection"]["strengths"]
                    for ident, match in entry["goals"].items() if match["eligibility"] == "ELIGIBLE"]
        known = [strength for strengths in eligible for strength in strengths.values() if strength is not None]
        choices.append(dict(entry=entry, coverage=len(eligible), strength=sum(known) if known else None))
    unscored = optional_order(choices, use_strengths=False)
    scored = optional_order(choices, use_strengths=True)
    return [row["entry"] for row in scored], dict(
        version=1, unscored=[row["entry"]["reference"] for row in unscored],
        scored=[dict(reference=row["entry"]["reference"], strength=row["strength"], coverage=row["coverage"])
                for row in scored])


def viewpoints(goal, readers):
    """Do not turn a qualified supporting reader into the responsible engineer."""
    owner = goal["owner_profile"]
    if goal["mode"] == "blocked" or not owner:
        return []
    rows = [dict(profile=owner, duty="responsible engineering judgment", coverage=len(goal["required_duties"]),
                 strength=goal["activity_projection"]["strengths"].get(goal["activity"]))]
    rows.extend(dict(profile=reader, duty="supporting evidence", coverage=1, strength=None)
                for reader in dict.fromkeys(readers) if reader != owner)
    return optional_order(rows, use_strengths=True)
