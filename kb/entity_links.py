"""Find the mentions of the entities of a knowledge base in the page text of its sources. The script writes files only.

  entity_links.py --db FILE --out WORK [--pages DIR] [IDs]
      WORK/links/ID.entity_links.jsonl: rows of src_passage_link, behind the header line of kb/links.py with
      forms_sha256, spacy_version and skipped_forms

The script reads the written forms of the active entities, one list for each language, and the page text (--pages, or the
pages that --db holds). It opens the knowledge base read-only and loads no model file. kb/ingest_loop.py loads the files.
Run kb/abbreviations.py first: WORK/links/ID.abbreviation_links.jsonl gives the long forms of the acronyms of a source.

Match: a form of one word, a form in capitals and a form of fewer than five characters match with their exact case.
Other forms match in any case. The longest match counts at each position. One row stands for one form in one passage, at
its first position, with mention_count.

Target of a form of two or more words: its entity. A form that starts or ends with a preposition, and a form that is a
part of the canonical form of its entity (`shared responsibility` of `shared responsibility model`), need the evidence
of an acronym. Target of an acronym (one word with two or more capitals): its entity
when a meaning of the entity cites the same source, or when the source gives the acronym a long form that names the
entity. Several entities: the one entity with this evidence, or else status ambiguous with all candidates. A mention
without this evidence has status open and the reason no_source_evidence. Another form of one word gives no row:
skipped_forms counts its mentions.

A row with link_kind `definition` goes from the first mention of an entity in the source to the passage that holds the
definition of the entity in the same source.

Target keys: `entity:LANGUAGE|form` and `definition:ENTITY_ID`. A language without a tokenizer uses the tokenizer `xx`,
and stderr gets one line.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop  # noqa: E402
from collection_store import name_unread  # noqa: E402
import links  # noqa: E402
from pdf_pages import write_atomic  # noqa: E402

METHOD, VERSION = 'phrase_matcher', '1'
PREPOSITIONS = set('a an the and or as at by for from in into is of on than to with de du des la le à en et par pour von der die das mit'.split())


def base(language):
    return (language or 'und').lower().split('-')[0]


def exact_case(form):
    return not links.SPACE.search(form) or form.upper() == form or len(form) < 5


def key_of(form):
    form = links.SPACE.sub(' ', form.strip())
    return form if exact_case(form) else form.lower()


def is_acronym(key):
    return ' ' not in key and sum(ch.isupper() for ch in key) > 1


class Forms:
    """The written forms of the active entities, and the documents that the meanings of each entity cite."""

    def __init__(self, db):
        self.entities, self.sources, self.definitions = defaultdict(set), defaultdict(set), defaultdict(set)
        self.canonical = defaultdict(set)
        for form, language, entity, form_type in db.execute(
                'SELECT DISTINCT f.written_form,f.language,m.entity_id,mf.form_type FROM kb_lexical_form f JOIN kb_meaning_form mf USING(form_id) '
                'JOIN kb_meaning m USING(meaning_id) JOIN kb_entity e USING(entity_id) '
                "WHERE m.valid_until IS NULL AND e.status='active' AND mf.form_type<>'misspelling'"):
            if any(ch.isalnum() for ch in form):
                self.entities[base(language), key_of(form)].add(entity)
                if form_type == 'canonical':
                    self.canonical[entity].add(f' {links.SPACE.sub(" ", form.strip())} '.lower())
        for entity, passage, document, defined in db.execute(
                "SELECT m.entity_id,m.passage_id,e.document_id,trim(coalesce(m.definition,''))<>'' FROM kb_meaning m "
                'JOIN src_source_passage USING(passage_id) JOIN document_section USING(section_id) '
                'JOIN document_edition e USING(edition_id) WHERE m.valid_until IS NULL'):
            self.sources[entity].add(document)
            if defined:
                self.definitions[entity, document].add(passage)
        self.sha256 = hashlib.sha256(json.dumps([[*key, sorted(value)] for key, value in sorted(self.entities.items())],
                                                ensure_ascii=False).encode()).hexdigest()

    def is_part(self, form, entity):
        """True for a form with a preposition at an end, or for a part of the canonical form without a whole one."""
        words, name = form.lower().split(), f' {form.lower()} '
        return bool({words[0], words[-1]} & PREPOSITIONS) or (
            name not in self.canonical[entity] and any(name in canonical for canonical in self.canonical[entity]))

    def accept(self, key, document, expansions=()):
        """The target fields of a target key `entity:LANGUAGE|form` in a document, or None for one common word.
        expansions: the entities that the long forms of this acronym in the document name."""
        language, _, form = key.partition(':')[2].partition('|')
        found = self.entities.get((language, form), set()) | (set(expansions) if is_acronym(form) else set())
        if ' ' not in form and not is_acronym(form):
            return None
        near = {entity for entity in found if document in self.sources[entity]}
        evidence = set(expansions) & found or near
        out, reason, status = dict.fromkeys(links.TARGETS), None, 'resolved'
        if len(evidence) == 1:
            out['target_entity_id'], = evidence
        elif len(found) == 1 and ' ' in form and not self.is_part(form, *found):
            out['target_entity_id'], = found
        elif len(found) > 1:
            status, reason = 'ambiguous', 'several_entities'
        else:
            status, reason = 'open', 'no_source_evidence' if found else 'no_entity'
        candidates = [] if status == 'resolved' else [
            dict(entity_id=entity, key=form, same_source=entity in near) for entity in sorted(found, key=lambda e: (e not in near, e))]
        return dict(out, status=status, reason=reason, candidates_json=json.dumps(candidates, ensure_ascii=False))

    def definition(self, entity, document):
        """The target fields of a definition link, or None without a definition in the document."""
        passages = sorted(self.definitions.get((entity, document), ()))
        if not passages:
            return None
        one = len(passages) == 1
        return dict(dict.fromkeys(links.TARGETS), target_passage_id=passages[0] if one else None, status='resolved' if one else 'ambiguous',
                    reason=None if one else 'several_definitions',
                    candidates_json=json.dumps([] if one else [dict(passage_id=passage) for passage in passages]))


class Matcher:
    """The matcher of each language. A language that no page has builds no matcher."""

    def __init__(self, forms):
        self.forms, self.languages, self.built = forms, {language for language, _ in forms.entities}, {}

    def of(self, language):
        language = language if language in self.languages else 'en'
        if language not in self.built:
            import spacy
            from spacy.matcher import PhraseMatcher
            try:
                nlp = spacy.blank(language)
            except (ImportError, OSError) as error:
                print(json.dumps(dict(language=language, tokenizer='xx', error=str(error))), file=sys.stderr)
                nlp = spacy.blank('xx')
            nlp.max_length = sys.maxsize
            exact, lower = PhraseMatcher(nlp.vocab), PhraseMatcher(nlp.vocab, attr='LOWER')
            for name, form in sorted(self.forms.entities):
                if name == language:
                    (exact if exact_case(form) else lower).add(form, [nlp.make_doc(form)])
            self.built[language] = nlp, [exact, lower]
        return language, *self.built[language]

    def mentions(self, text, language):
        """The longest matches: (start, end, target key) in text order, with offsets in the text."""
        from spacy.util import filter_spans
        language, nlp, matchers = self.of(base(language))
        flat, place = links.flat_text(text)
        doc = nlp.make_doc(flat)
        for span in filter_spans([span for matcher in matchers for span in matcher(doc, as_spans=True)]):
            yield place(span.start_char), place(span.end_char - 1) + 1, f'entity:{language}|{span.label_}'


def expansions_of(rows):
    """Acronym -> the entities that its long forms name. rows: abbreviation rows with target_key and target_entity_id."""
    found = defaultdict(set)
    for row in rows:
        if row.get('target_entity_id') and row.get('target_key', '').startswith('abbreviation:'):
            found[links.short_of(row['target_key'])].add(row['target_entity_id'])
    return found


def mentions(pages, forms, matcher, document, expansions, languages=None):
    """The rows of one source, and the count of the mentions of each skipped form."""
    rows, skipped, known, defined = [], Counter(), {}, set()
    for line in pages:
        first, counts = {}, Counter()
        for start, end, key in matcher.mentions(line['text'], (languages or {}).get(line['page_number']) or line.get('language')):
            if key not in known:
                known[key] = forms.accept(key, document, expansions.get(key.partition('|')[2], ()))
            if known[key] is None:
                skipped[key.partition(':')[2]] += 1
            else:
                counts[key] += 1
                first.setdefault(key, (start, end))
        for key, (start, end) in first.items():
            rows.append(links.link_row(line, 'entity', start, end, key, known[key], METHOD, VERSION, counts[key]))
            entity = known[key]['target_entity_id']
            if entity and entity not in defined:
                defined.add(entity)
                target = forms.definition(entity, document)
                if target:
                    rows.append(links.link_row(line, 'definition', start, end, f'definition:{entity}', target, METHOD, VERSION))
    return rows, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    links.common_arguments(parser)
    parser.add_argument('--db', type=Path, required=True, help='knowledge base, opened read-only')
    args = parser.parse_args(argv)
    name_unread(args.db)
    import spacy
    with links.open_read(args.db) as db:
        forms = Forms(db)
        matcher = Matcher(forms)

        def build(source_id, pages):
            languages = dict(db.execute('SELECT page_number,language FROM discovery_record WHERE source_id=? AND page_number IS NOT NULL', (source_id,)))
            found = args.out / 'links' / f'{source_id}.abbreviation_links.jsonl'
            expansions = expansions_of(map(json.loads, filter(str.strip, found.read_text(encoding='utf-8').split('\n')))) if found.is_file() else {}
            rows, skipped = mentions(pages, forms, matcher, 'doc:' + source_id, expansions, languages)
            first = links.header(source_id, pages, METHOD, VERSION, forms_sha256=forms.sha256, spacy_version=spacy.__version__,
                                 skipped_forms=dict(sorted(skipped.items())))
            write_atomic(args.out / 'links' / f'{source_id}.entity_links.jsonl', links.json_lines([first, *rows]))
            return Counter(pages=len(pages), links=len(rows), skipped=sum(skipped.values()),
                           pages_with_entity=len({row['passage_id'] for row in rows if row['target_entity_id']})) + Counter(
                f"{row['link_kind']}.{row['status']}" for row in rows)
        return links.run_sources(args, db, build)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)
