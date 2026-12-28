"""Three flags of the answer to a check: result, information and validity. One definition for each word.

No flag changes another one. A caller gives the result of its check, the items that are missing, the sources that the
check used and the date of the question. The functions add no value and read no clock.
"""
from datetime import date, timedelta

RESULT = {
    "PASS": dict(definition="The known facts meet the check. It never means that the user accepts the result.",
                 example="9.8 mm, limit 10 mm."),
    "FAIL": dict(definition="The known facts do not meet the check.", example="10.4 mm, limit 10 mm."),
    "CONFLICT": dict(definition="Two facts, sources or results disagree.", example="12 mm and 14 mm for one length."),
    "INCONCLUSIVE": dict(definition="The check ran with all facts, and they do not decide the result.",
                         example="9.9 mm ± 0.2 mm, limit 10 mm."),
    "UNKNOWN": dict(definition="A fact that the check needs is missing, so the check gives no result.",
                    example="No length measurement exists."),
    "UNDETERMINED": dict(definition="The check has not run.", example="The stress check has not started."),
    "NOT_APPLICABLE": dict(definition="The check does not concern this case.", example="A weld check on a part without a weld."),
}
INFORMATION = {
    "COMPLETE": dict(definition="No item is missing.", example="The record holds the value, the unit and the limit."),
    "INCOMPLETE": dict(definition="At least one item is missing, and the reply lists each one.",
                       example="The length has no unit."),
}
# The examples use a limit that is valid from 2015 to 2020.
VALIDITY = {
    "VALID": dict(definition="The date of the question lies inside the validity dates of the source.",
                  example="The question is about 2018."),
    "EXPIRED": dict(definition="The validity ended before the date of the question.", example="The question is about 2023."),
    "NOT_YET_VALID": dict(definition="The validity starts after the date of the question.",
                          example="The question is about 2012."),
    "NO_DATE_IN_QUESTION": dict(definition="The question gives no date. The reply shows the dates of the source.",
                                example="The reply shows 2015 to 2020."),
    "NO_DATE_IN_SOURCE": dict(definition="The source gives no validity dates.",
                              example="The limit names no start date and no end date."),
}
NOT_RECORDED = "not recorded"
QUESTION_DATE = "date of the question"
START = ("valid_from", "applicable_from")
# valid_until names the first day without validity. applicable_until names the last valid day.
END = ("valid_until", "applicable_until")
LABEL = ("label", "id", "title")


def _day(value):
    """The day of an ISO date or of an ISO date with a time, or None for another value."""
    try:
        return date.fromisoformat(value[:10]) if isinstance(value, str) else None
    except ValueError:
        return None


def _first(source, names):
    return next(((name, source[name]) for name in names if source.get(name) not in (None, "")), (None, None))


def validity(source, asked=None):
    """Compare the validity dates of one source with the date of the question.

    A source with one of the two dates is decided by this date, and the other one stays None. A stored text that is no
    ISO date decides nothing, and `unread` names its field.
    """
    (start_field, start), (end_field, end) = _first(source, START), _first(source, END)
    first, last = _day(start), _day(end)
    if last and end_field == "valid_until":
        last = last - timedelta(days=1) if last > date.min else None
    day = _day(asked)
    if asked is not None and day is None:
        raise ValueError(f"the date of the question {asked!r} is no ISO date")
    word = ("NO_DATE_IN_SOURCE" if not first and not last else "NO_DATE_IN_QUESTION" if day is None else
            "NOT_YET_VALID" if first and day < first else "EXPIRED" if last and day > last else "VALID")
    unread = [name for name, value, read in ((start_field, start, first), (end_field, end, _day(end)))
              if name and read is None]
    label = _first(source, LABEL)[1]
    return dict(validity=word, start=start, end=end, last_valid_day=last.isoformat() if last else None,
                **(dict(source=label) if label is not None else {}), **(dict(unread=unread) if unread else {}))


def _item(value):
    return dict(value) if isinstance(value, dict) else dict(field=str(value), affects=None)


def unread_date(asked):
    """The missing item for a date of the question that is no ISO date, or None."""
    return None if asked is None or _day(asked) else dict(
        field=QUESTION_DATE, affects=f"the validity of the sources; the stored text {asked!r} is no ISO date")


def flags(result, missing=(), sources=(), asked=None):
    """Give the three flags of one check.

    `missing` holds texts or records with field and affects. A source with dates beside a question without a date adds
    the date of the question to the list, because the validity needs it. A date that is no ISO date enters the list
    with its text, and the check keeps its result.
    """
    if result not in RESULT:
        raise ValueError(f"unknown result word {result!r}")
    unread = unread_date(asked)
    rows = [validity(source, None if unread else asked) for source in sources]
    items = [_item(value) for value in missing] + ([unread] if unread else [])
    if any(row["validity"] == "NO_DATE_IN_QUESTION" for row in rows) and not any(
            item.get("field") == QUESTION_DATE for item in items):
        items.append(dict(field=QUESTION_DATE, affects="the validity of the sources"))
    items += [dict(field=name, id=row.get("source"), affects="the validity of the source; the stored text is no ISO date")
              for row in rows for name in row.get("unread", ())]
    return dict(result=result, information="INCOMPLETE" if items else "COMPLETE", missing=items, validity=rows)



def refusal(error, *, input_source=None, store=None, request_id=None, operation=None, read_only=False):
    """Describe a technical refusal without assigning a verdict to an engineering check."""
    import json

    missing = getattr(error, "_engsk_missing_fields", ())
    if not missing and isinstance(error, KeyError):
        key = error.args[0] if error.args else None
        known = ("id", "method", "params", "request_id", "operation", "input", "source", "scope", "revision")
        missing = (key,) if isinstance(key, str) and key in known else ("required request or stored record field",)
    elif isinstance(error, ImportError):
        missing = ("required registered component",)
    elif isinstance(error, FileNotFoundError):
        missing = ("required local file",)
    elif isinstance(error, PermissionError):
        missing = ("required local access",)
    elif isinstance(error, TimeoutError):
        missing = ("operation completion receipt",)
    elif isinstance(error, OSError):
        missing = ("available local file or service reply",)
    resume = {"status": "unavailable", "next_action": "Resolve the stated condition before repeating the request."}
    if isinstance(error, json.JSONDecodeError):
        resume["next_action"] = ("Correct the JSON on standard input and submit the same command."
                                 if input_source == "stdin" else "Correct the request JSON and submit the same call.")
    elif isinstance(error, TypeError):
        resume["next_action"] = "Correct the shape of the named input before submitting the request again."
    elif isinstance(error, PermissionError):
        resume["next_action"] = "Resolve access for the stated operation before submitting the request again."
    elif isinstance(error, TimeoutError) and not read_only:
        resume["next_action"] = "Check whether the operation completed before submitting a request again."
    if read_only and operation:
        # The operation name comes from the registered tool, never the supplied arguments.
        resume["operation"] = operation
    check = None if read_only else _owned_recovery(store, request_id)
    if check is not None:
        resume = {"status": "check_required", "next_action": "Read the recorded task before retrying an effect.",
                  "command": check}
    items = [dict(field=field, affects="completion of the requested operation") for field in missing]
    return dict(flags("UNDETERMINED", items), check_scope="technical_refusal", continuation=resume)


def _owned_recovery(store, request_id):
    """Return the existing status command only for an exact currently owned task."""
    if store is None or not isinstance(request_id, str):
        return None
    try:
        from . import operations

        job = store.snapshot().get("jobs", {}).get(request_id)
        if isinstance(job, dict) and operations.own_job(store, job):
            return operations.task_status_command(store, request_id)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def stored(word):
    """The flags of an old record that holds one word. The record states nothing about the other two flags."""
    return dict(result=word if word in RESULT else NOT_RECORDED, information=NOT_RECORDED, missing=[], validity=NOT_RECORDED,
                **({} if word in RESULT or word is None else dict(stored_word=word)))


def missing_text(item):
    """One missing item as text: the field, its record and the part of the result that it affects."""
    name = str(item.get("field")) + (f" of {item['id']}" if item.get("id") not in (None, "") else "")
    return name + (f" (affects {item['affects']})" if item.get("affects") else "")


def _period(row):
    if row["validity"] == "NO_DATE_IN_SOURCE":
        return "the source gives no validity dates"
    return ", ".join((f"valid from {row['start']}" if row["start"] else "the source gives no start date",
                      f"last valid day {row['last_valid_day']}" if row["last_valid_day"] else "the source gives no end date"))


def sentence(value):
    """The three flags as plain text."""
    information = value["information"]
    if value["missing"]:
        information += ", missing: " + "; ".join(map(missing_text, value["missing"]))
    rows = value["validity"]
    if isinstance(rows, list):
        rows = "; ".join((f"{row['source']}: " if row.get("source") is not None else "") + f"{row['validity']}, {_period(row)}"
                         for row in rows) or "the check names no source"
    return f"Result: {value['result']}. Information: {information}. Validity: {rows}."
