"""Error document of a build: the line file OUT/errors.jsonl and its report OUT/errors.md.

Each code step of kb/build.py and the command kb/extract.py extract append one line per processing error to
OUT/errors.jsonl (JSON Lines, append). A line holds the keys step, source, record, reason and time:
  step    the step that found the error, for example extract, verify-extraction or import.
  source  the id of the source list entry.
  record  null for an error of the whole file, else the part of the file: a row locator, a table, an edition or
          the text metadata.
  reason  the cause, as text.
  time    the time of the line, ISO 8601 in UTC.
A new run of a step removes the lines of its earlier run first (clear), so the file holds the lines of the newest
run of each step and source. A later step of kb/build.py gives no work to a file with an error of the whole file of
step extract (failed_files).

At the end of the build, kb/build.py writes the report OUT/errors.md (write_report): the count of lines of each step
and source, then each line in the order of the line file, under a heading of its step and source. The user reviews
the report. On a request of the user (kb/build.py --recovery), the agent step recovery tries to recover each failed
file and to link each record, one by one (skills/knowledge-curation/agents/recovery.md).
"""
from datetime import datetime, timezone
import json
from pathlib import Path

ERRORS_FILE = 'errors.jsonl'
REPORT_FILE = 'errors.md'


def append(out, step, source, failures):
    """Append one line per failure (record, reason) to OUT/ERRORS_FILE. Result: the count of lines."""
    failures = list(failures)
    if not failures:
        return 0
    Path(out).mkdir(parents=True, exist_ok=True)
    time = datetime.now(timezone.utc).isoformat()
    with (Path(out) / ERRORS_FILE).open('a', encoding='utf-8') as stream:
        for record, reason in failures:
            stream.write(json.dumps(dict(step=step, source=source, record=record, reason=reason, time=time),
                                    ensure_ascii=False) + '\n')
    return len(failures)


def _lines(path):
    """Each line of the file path as a dict, or None for a line that is no JSON object."""
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except ValueError:
                data = None
            yield line, data if isinstance(data, dict) else None


def clear(out, step, source=None):
    """Remove the lines of step from OUT/ERRORS_FILE: the lines of source, or each line of step when source is None.
    Result: the count of removed lines."""
    path = Path(out) / ERRORS_FILE
    if not path.is_file():
        return 0
    removed = 0
    temp = path.with_name(path.name + '.part')
    with temp.open('w', encoding='utf-8') as kept:
        for line, data in _lines(path):
            if data is not None and data.get('step') == step and (source is None or data.get('source') == source):
                removed += 1
                continue
            kept.write(line if line.endswith('\n') else line + '\n')
    temp.replace(path)
    return removed


def read(out):
    """The lines of OUT/ERRORS_FILE as dicts, or [] when the file does not exist."""
    path = Path(out) / ERRORS_FILE
    if not path.is_file():
        return []
    return [data for _, data in _lines(path) if data is not None]


def failed_files(out, steps):
    """{source id: reason} of each source with a line of an error of the whole file (record null) of one of the steps
    steps. The reason names the step of the first such line."""
    path = Path(out) / ERRORS_FILE
    failed = {}
    if path.is_file():
        for _, data in _lines(path):
            if data is not None and data.get('record') is None and data.get('step') in steps \
                    and data.get('source') not in failed:
                failed[data.get('source')] = f"step {data.get('step')}: {data.get('reason')}"
    return failed


def _text(value):
    """value on one line of Markdown: the line breaks become spaces."""
    return ' '.join(str(value).split())


def write_report(out):
    """Write OUT/REPORT_FILE from OUT/ERRORS_FILE (module text). The function reads the line file two times and holds
    only the counts in memory. A heading of step and source starts each run of lines of one step and one source.
    Result: dict(file, lines, sources): the report path, the count of lines and the count of sources with a
    line."""
    out = Path(out)
    path = out / ERRORS_FILE
    counts = {}
    if path.is_file():
        for _, data in _lines(path):
            if data is not None:
                key = (str(data.get('step')), str(data.get('source')))
                counts[key] = counts.get(key, 0) + 1
    report = out / REPORT_FILE
    total = sum(counts.values())
    sources = len({source for _, source in counts})
    with report.open('w', encoding='utf-8') as stream:
        stream.write('# Error document\n\n')
        stream.write(f'Line file: `{ERRORS_FILE}`. Lines: {total}. Sources with a line: {sources}.\n\n')
        if not total:
            stream.write('The build found no processing error.\n')
            return dict(file=str(report), lines=0, sources=0)
        stream.write('The user reviews each line. On a request of the user, the agent step `recovery` tries to '
                     'recover each failed file and to link each record, one by one: run the build command again '
                     'with `--recovery`.\n\n')
        stream.write('## Counts\n\n')
        for (step, source), count in counts.items():
            stream.write(f'- Step `{step}`, source `{source}`: {count}\n')
        stream.write('\n## Lines\n')
        current = None
        for _, data in _lines(path):
            if data is None:
                continue
            key = (str(data.get('step')), str(data.get('source')))
            if key != current:
                stream.write(f'\n### Step `{key[0]}`, source `{key[1]}`\n\n')
                current = key
            record = data.get('record')
            part = 'Whole file' if record is None else f'Record `{_text(record)}`'
            stream.write(f"- {part}: {_text(data.get('reason'))} ({data.get('time')})\n")
    return dict(file=str(report), lines=total, sources=sources)
