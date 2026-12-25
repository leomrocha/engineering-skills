"""Read explicitly registered provider editions and classify live response pages."""
import bz2
import gzip
from pathlib import Path
import xml.etree.ElementTree as ET


PROVIDERS = {
    'dbpedia': ('https://www.dbpedia.org/resources/sparql/', 'ntriples'),
    'wikipedia': ('https://www.mediawiki.org/wiki/Help:Export', 'mediawiki-xml'),
}


def open_dataset(path):
    opener = {'.bz2': bz2.open, '.gz': gzip.open}.get(path.suffix, open)
    return opener(path, 'rb')


class Stopped(Exception):
    """The end of a read that a time limit or a cancellation asks for."""


def dbpedia_records(stream, term, stopped=lambda: False):
    """Return the matching triples, the count of read triples, and True for a complete read."""
    class Sink:
        def __init__(self):
            self.rows, self.units = [], 0

        def triple(self, subject, predicate, target):
            if stopped():
                raise Stopped
            self.units += 1
            row = dict(subject=subject.n3(), predicate=predicate.n3(), object=target.n3())
            if any(term in value.casefold() for value in row.values()):
                self.rows.append(row)

    sink = Sink()
    try:
        from rdflib.exceptions import ParserError
        from rdflib.plugins.parsers.ntriples import W3CNTriplesParser
    except ImportError as exc:
        raise ValueError("local N-Triples reader needs RDFLib") from exc
    try:
        W3CNTriplesParser(sink).parse(stream)
    except Stopped:
        return sink.rows, sink.units, False
    except ParserError as exc:
        raise ValueError(str(exc)) from exc
    return sink.rows, sink.units, True


def wikipedia_records(stream, term, stopped=lambda: False):
    """Return the matching revisions, the count of read pages, and True for a complete read."""
    nodes = ET.iterparse(stream, events=('start', 'end'))
    _, root = next(nodes)
    namespace = root.tag.rpartition('}')[0] + '}'
    if not root.tag.startswith('{http://www.mediawiki.org/xml/export-') or not root.tag.endswith('}mediawiki'):
        raise ValueError('expected a versioned MediaWiki export')
    rows, units = [], 0
    for event, node in nodes:
        if event != 'end' or node.tag != namespace + 'page':
            continue
        if stopped():
            return rows, units, False
        units += 1
        title = node.findtext(namespace + 'title') or ''
        for revision in node.findall(namespace + 'revision'):
            source = revision.find(namespace + 'text')
            content = (source.text or '') if source is not None else ''
            if source is not None and 'deleted' in source.attrib:
                continue
            if term in title.casefold() or term in content.casefold():
                rows.append(dict(title=title, page_id=node.findtext(namespace + 'id'),
                                 revision_id=revision.findtext(namespace + 'id'),
                                 timestamp=revision.findtext(namespace + 'timestamp'),
                                 wikitext=content))
        root.remove(node)
    return rows, units, True


READERS = {'dbpedia': dbpedia_records, 'wikipedia': wikipedia_records}


def registered_sources(project, values):
    if not isinstance(values, dict) or values.keys() - PROVIDERS.keys():
        raise ValueError('providers must name supported local editions')
    results = {}
    for name, item in values.items():
        if not isinstance(item, dict) or item.keys() != {'path', 'edition', 'source_url', 'attribution'}:
            raise ValueError('provider edition requires path, edition, source_url and attribution')
        if any(not isinstance(value, str) or not value.strip() for value in item.values()):
            raise ValueError('provider edition fields must be nonempty strings')
        if not item['source_url'].startswith('https://'):
            raise ValueError('provider provenance requires an HTTPS source URL')
        path = (project / Path(item['path'])).absolute()
        results[name] = {**item, 'path': path}
    return results


def query_edition(provider, item, term, stopped=lambda: None):
    """Read a local edition. stopped() gives the reason to end the read early, or None. The found rows stay."""
    source = dict(kb=provider, access='local', attempted=True, queried=False,
                  outbound_attempts=0, match_count=0, limits={})
    if item is None:
        source.update(outcome='unavailable', reason='no registered local edition')
        return source, []
    source.update(edition=item['edition'], source_url=item['source_url'],
                  attribution=item['attribution'], format=PROVIDERS[provider][1])
    path = item['path']
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError('use a direct regular provider dataset file')
        with open_dataset(path) as stream:
            source['queried'] = True
            rows, units, whole = READERS[provider](stream, term.casefold(), lambda: stopped() is not None)
    except (OSError, ValueError, ET.ParseError, EOFError, StopIteration) as exc:
        source.update(outcome='unavailable', reason=type(exc).__name__)
        return source, []
    source.update(outcome='complete_with_results' if rows else 'complete_no_match', match_count=len(rows))
    if not whole:
        source.update(outcome='incomplete', reason=stopped() or 'search deadline reached', read_units=units)
    return source, rows


def wikipedia_page(payload):
    """Return records, a continuation cursor, and an API error code."""
    if 'error' in payload:
        return [], None, payload['error']['code']
    cursor = payload.get('continue')
    if cursor is not None and (not isinstance(cursor, dict) or not cursor):
        raise ValueError('invalid Wikipedia continuation')
    query = payload['query']
    rows = query.get('search', query.get('pages', []))
    rows = list(rows.values()) if isinstance(rows, dict) else rows
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('invalid Wikipedia rows')
    return rows, cursor, None


def dbpedia_page(payload, headers):
    """Keep rows when the endpoint reports a partial query result."""
    fields = {name.casefold(): value for name, value in headers.items()}
    partial = 'x-sparql-maxrows' in fields or fields.get('x-sql-state', '').strip() == 'S1TAT'
    rows = payload['results']['bindings']
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('invalid DBpedia rows')
    return rows, 'incomplete' if partial else 'complete'
