"""Select the passages that a curator reads, and write the queue of curator runs. The script writes no database.

``select`` reads ``PAGES/SOURCE_ID.jsonl`` and writes ``OUT/SOURCE_ID.json``. A page enters the selection when it has at
least one of these marks: a definition, a glossary entry, a requirement word, numbered steps, a heading, the text after
a heading at the end of the previous page, or terms that are frequent in the source and rare in the other sources.
Contents pages, index pages, blank pages and pages without text stay out. When the limit of characters cuts pages, the
pages with the best score stay. ``dropped_pages`` lists each page that stays out, by reason.

``text`` of a selected page is a reading copy: it has no repeated header or footer, it has short gaps, and it has the
left column before the right column on a page with two columns (``columns`` 2). A table with two text columns keeps its
rows. ``layout_text`` is present on a page that can be a table or two columns: it is the reading copy with the rows of
the layout. ``sha256`` is the digest of the complete page text in the pages file.

``queue`` packs the selected sources into ``OUT/NNNN.json`` files. A file is a JSON list of source IDs. An order file
gives the subjects: a JSON list of ``{"name", "rank", "pattern"}``. The first pattern found in
``SOURCE_ID TITLE lang:TAG`` gives the rank of a source.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pdf_pages  # noqa: E402

LIMIT = 600_000
EDGE = 3            # lines at the top and at the bottom of a page that can hold a header or a footer
TERMS = 40          # terms of a source that count as its own terms

PATTERNS_WITHOUT_LANGUAGE = 'en'
DEFINITIONS = {
    'en': r"\b(?:is|are|be) (?:\w+ )?defined (?:as|to be)\b|\bdefinitions?(?: [\d.]+)?\s*[:.(]|\brefers? to (?:a|an|the)\b"
          r"|\bmeans (?:a|an|the|that|any)\b|\bdenotes?\b|\b(?:is|are) (?:called|known as|termed)\b|\bwe (?:define|call)\b"
          r"|\bis (?:a|an|the) (?:process|ability|degree|set|act|practice|property|extent|activity|discipline|measure|"
          r"collection|technique|method|kind|type|form) (?:of|to|that|for|in|by)\b|\bstands for\b|\bthe term\b",
    'fr': r"\bdéfini(?:e|s|es)? comme\b|\bse définit\b|\bon entend par\b|\bdésigne(?:nt)?\b|\bon appelle\b|\bsignifie\b"
          r"|\bdéfinitions?\s*[:.(]|\best (?:un|une|le|la) (?:processus|ensemble|méthode|technique|activité|capacité|"
          r"propriété|mesure|pratique) ",
    'de': r"\bdefiniert\b|\bbezeichnet\b|\bversteht man\b|\bverstanden\b|\bbedeutet\b|\bnennt man\b|\bdefinition(?:en)?\s*[:.(]"
          r"|\bist (?:ein|eine|der|die|das) (?:prozess|fähigkeit|menge|methode|technik|aktivität|eigenschaft|verfahren)\b",
    'es': r"\bse define(?:n)?\b|\bdefinid[oa]s? como\b|\bse entiende por\b|\bsignifica\b|\bse denomina\b|\bse llama\b"
          r"|\bse refiere a\b|\bdefinici(?:ón|ones)\s*[:.(]|\bes (?:un|una|el|la) (?:proceso|conjunto|método|técnica|"
          r"actividad|capacidad|propiedad|medida|práctica) ",
    'it': r"\bdefinit[oaie] come\b|\bsi definisce\b|\bsi intende\b|\bsignifica\b|\bsi riferisce a\b|\bsi chiama\b"
          r"|\bdefinizion[ei]\s*[:.(]|\bè (?:un|una|il|la|l') ?(?:processo|insieme|metodo|tecnica|attività|capacità|"
          r"proprietà|misura|pratica) ",
    'pt': r"\bdefinid[oa]s? como\b|\bdefine-se\b|\bentende-se por\b|\bsignifica\b|\bdenomina-se\b|\bchama-se\b"
          r"|\brefere-se a\b|\bdefiniç(?:ão|ões)\s*[:.(]|\bé (?:um|uma|o|a) (?:processo|conjunto|método|técnica|"
          r"atividade|capacidade|propriedade|medida|prática) "}
REQUIREMENTS = {
    'en': r'\b(?:shall|must|should|required to|recommended)\b',
    'fr': r'\b(?:doit|doivent|devra|devront|devraient|devrait|il faut|obligatoires?|recommandée?s?)\b',
    'de': r'\b(?:muss|müssen|soll|sollen|sollte|sollten|darf|dürfen|erforderlich)\b',
    'es': r'\b(?:debe|deben|deberá|deberán|debería|deberían|obligatori[oa]s?|se recomienda)\b',
    'it': r'\b(?:deve|devono|dovrà|dovranno|dovrebbe|dovrebbero|obbligatori[oa]?|si raccomanda)\b',
    'pt': r'\b(?:deve|devem|deverá|deverão|deveria|deveriam|obrigatóri[oa]s?|recomenda-se)\b'}
GLOSSARY = re.compile(
    r'^\W*(?:\d+(?:\.\d+)*\.?|annex \w+\.?|appendix \w+\.?|[A-Z]\.?)?[\s:–—-]*(?:glossary(?: of terms)?|terms and definitions|'
    r'terms, definitions.*|definitions(?: and (?:acronyms|abbreviations))?|acronyms(?: and abbreviations)?|'
    r'glossaire|termes et définitions|définitions|glossar|begriffe(?: und definitionen)?|begriffsbestimmungen|'
    r'glosario|términos y definiciones|definiciones|glossario|termini e definizioni|definizioni|glossário|'
    r'termos e definições|definições)\s*$', re.I)
ENTRY = re.compile(r'^(?:\d+(?:\.\d+)+\s*$|[^\W\d][\w /()&-]{1,48}(?::| [–—-] |   )\s*\S'
                   r'|[^\W\d_a-z][\w /()&,\'’-]{1,70}\. +[^\W\d_a-z(])')   # 'Fault. The manifestation of an error'
STEP = re.compile(r'^(?:step \d+|étape \d+|schritt \d+|paso \d+|fase \d+|passo \d+|\(?\d{1,2}[.)])\s+\S', re.I)
HEADING = re.compile(r'^(?:(?:chapter|section|annex|appendix|chapitre|kapitel|anhang|capítulo|capitolo|annexe)\s+[\w.]+\b.{0,80}'
                     r'|\d{1,2}(?:\.\d{1,2}){0,4}\.?\s+[^\W\d_a-z][^.;]{2,80}|[^\W\d_a-z][^a-z.;,]{6,70})$')
REFERENCE = re.compile(r'^(?:\[\w+\]|\d+\.) .*(?:\b(?:19|20)\d\d\b|et al)|\bpp?\. ?\d+|\bdoi\b|https?://')
WORD = re.compile(r"[^\W\d_][\w-]{3,}")
PAGE_NUMBER = re.compile(r'^(?:page|seite|página|pagina)?\W*(?:\d{1,4}|[ivxl]{1,7})(?:\s*(?:/|of|de|von|di|sur)\s*\d{1,4})?\W*$', re.I)


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').split('\n') if line.strip()]


def shape(line):
    """Return the form of a line that stays equal on all pages: digits become ``#``."""
    return re.sub(r'\d+', '#', ' '.join(line.split())).casefold()


def clean_pages(rows):
    """Return ``[(row, text, columns, layout)]`` with the reading copy of each body page. ``layout`` is the copy with the
    rows of the layout for a page of the state ``unclear`` (kb/pdf_pages.py aligned_rows), else an empty text."""
    def tidy(text):
        text = re.sub(r'[ \t]{3,}', '   ', '\n'.join(line.strip() for line in text.split('\n')))
        return re.sub(r'\n{3,}', '\n\n', text).strip()
    split, edges = [], Counter()
    for row in rows:
        if row.get('page_kind', 'body') != 'body':
            continue
        lines = [line for line in row['text'].split('\n')]
        filled = [number for number, line in enumerate(lines) if line.strip()]
        edge = set(filled[:EDGE] + filled[-EDGE:])
        edges.update({shape(lines[number]) for number in edge})
        split.append((row, lines, edge))
    repeated = {line for line, count in edges.items() if count >= max(3, .03 * len(split))}
    result = []
    for row, lines, edge in split:
        kept = [line for number, line in enumerate(lines)
                if number not in edge or shape(line) not in repeated and not PAGE_NUMBER.match(line.strip())]
        text, columns, state = pdf_pages.reading_text('\n'.join(kept))
        # A page that kb/page_columns.py put in reading order holds its layout text in its line.
        layout = '\n'.join(kept) if state == 'unclear' else row.get('page_layout') == 'unclear' and row.get('layout_text') or ''
        result.append((row, tidy(text), columns, tidy(layout)))
    return result


def words(text):
    return (word.casefold() for word in WORD.findall(text))


def source_words(path):
    """Return the different words of a source."""
    return {word for _, text, *_ in clean_pages(read_jsonl(path)) for word in words(text)}


def score_pages(pages, language, frequency, sources):
    """Return ``[(score, reasons)]`` for the pages of one source."""
    # A source without a stated language uses the patterns of PATTERNS_WITHOUT_LANGUAGE; its language tag stays empty.
    base = (language or PATTERNS_WITHOUT_LANGUAGE).split('-')[0].lower()
    definition = DEFINITIONS.get(base) and re.compile(DEFINITIONS[base], re.I)
    requirement = REQUIREMENTS.get(base) and re.compile(REQUIREMENTS[base], re.I)
    counts = [Counter(words(text)) for _, text, *_ in pages]
    total = sum(counts, Counter())
    weight = {word: count * math.log((sources + 1) / (frequency.get(word, 0) + 1)) for word, count in total.items() if count > 2}
    terms = dict(sorted(weight.items(), key=lambda item: (-item[1], item[0]))[:TERMS])
    density = [sum(min(count[word], 3) * terms[word] for word in count.keys() & terms.keys()) for count in counts]
    top = max(density, default=0) or 1
    result, glossary, carried = [], False, False
    for (_, text, *_), own in zip(pages, density):
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        flat = ' '.join(lines)
        score, reasons = 0.0, []

        def mark(reason, value):
            nonlocal score
            score += value
            reasons.append(reason)
        found = len(definition.findall(flat)) if definition else 0
        if found:
            mark('definition', 4 * min(found, 5))
        entries = sum(bool(ENTRY.match(line)) for line in lines)
        glossary = any(GLOSSARY.match(line) for line in lines) or glossary and entries >= 6
        if glossary and entries >= 3:
            mark('glossary', 25)          # above each other page: a glossary defines most terms of a source
        found = len(requirement.findall(flat)) if requirement else 0
        if found:
            mark('requirement', min(found, 8))
        if sum(bool(STEP.match(line)) for line in lines) >= 3:
            mark('numbered_steps', 2)
        headings = [number for number, line in enumerate(lines) if HEADING.match(line) and not REFERENCE.search(line)]
        if headings:
            mark('heading', 1.5 * min(len(headings), 3))
        if carried:
            mark('after_heading', 1.5)
        carried = bool(headings) and headings[-1] >= len(lines) - 2 and len(lines) > 3
        if own >= .4 * top:
            mark('source_terms', 5 * own / top)
        if not definition and len(flat) >= 100:
            mark('language_without_patterns', 3)
        if lines and sum(bool(REFERENCE.search(line)) for line in lines) >= .25 * len(lines):
            score *= .15
            reasons = [reason for reason in reasons if reason in ('definition', 'glossary', 'requirement')]
        result.append((round(score, 2), reasons))
    return result


def select(rows, language='', frequency=None, sources=1, limit=LIMIT):
    """Return ``(passages, dropped)`` for the page rows of one source."""
    dropped = {kind: [row['page_number'] for row in rows if row.get('page_kind') == kind]
               for kind in ('contents', 'index', 'blank', 'no_text')}
    pages = clean_pages(rows)
    scored = score_pages(pages, language, frequency or {}, sources)
    chosen, size, dropped['no_mark'], dropped['limit'] = {}, 0, [], []
    for number in sorted(range(len(pages)), key=lambda index: (-scored[index][0], index)):
        (row, text, columns, layout), (score, reasons) = pages[number], scored[number]
        if not reasons or not text:
            dropped['no_mark'].append(row['page_number'])
        elif limit is not None and size + len(text) + len(layout) > limit and (chosen or not limit):
            dropped['limit'].append(row['page_number'])
        else:
            passage = {**row, 'text': text[:limit], 'columns': columns, 'score': score, 'reasons': reasons}
            passage.pop('layout_text', None)
            if layout:
                passage['layout_text'] = layout[:limit]
            if limit is not None and len(text) > limit:
                passage['truncated'] = True
            chosen[number] = passage
            size += len(passage['text']) + len(passage.get('layout_text', ''))
    return [chosen[number] for number in sorted(chosen)], {name: sorted(pages) for name, pages in dropped.items() if pages}


def select_source(source, pages, out, frequency, sources, limit):
    rows = read_jsonl(Path(pages) / f"{source['id']}.jsonl")
    passages, dropped = select(rows, source['language'], frequency, sources, limit)
    size = sum(len(passage['text']) + len(passage.get('layout_text', '')) for passage in passages)
    pdf_pages.write_atomic(Path(out) / f"{source['id']}.json", json.dumps(
        {'source_id': source['id'], 'title': source.get('title', ''), 'language': source['language'], 'pages': len(rows),
         'limit': limit, 'selected_characters': size, 'dropped_pages': dropped, 'passages': passages},
        ensure_ascii=False, indent=1) + '\n')
    return (source['id'], size, len(passages), len(rows), len(dropped.get('limit', [])),
            sum('layout_text' in passage for passage in passages))


def pack(sizes, ranks, most_sources=8, most_characters=300_000):
    """Return lists of source IDs in the order of the ranks. ``sizes`` keeps the order inside a rank."""
    files, size = [], 0
    for source_id in sorted(sizes, key=lambda source: ranks[source]):
        if not files or len(files[-1]) >= most_sources or size + sizes[source_id] > most_characters:
            files.append([])
            size = 0
        files[-1].append(source_id)
        size += sizes[source_id]
    return files


def run_select(args):
    languages = {row['source_id']: row['language'] for row in json.loads(args.languages.read_text())} if args.languages else {}
    skip = {source_id for item in json.loads(args.duplicates.read_text())['same_file'] for source_id in item['skip']} \
        if args.duplicates else set()
    chosen = [{**row, 'language': row.get('language') or languages.get(row['id']) or ''}
              for row in pdf_pages.read_sources(args.sources)
              if row['id'] not in skip and (args.all_kinds or pdf_pages.is_pdf(row))
              and (args.pages / f"{row['id']}.jsonl").exists()]
    log = args.log or args.out.parent / 'logs/select-passages.jsonl'
    log.parent.mkdir(parents=True, exist_ok=True)
    frequency, results, failed = Counter(), [], 0
    with ProcessPoolExecutor(args.jobs) as pool, log.open('a', encoding='utf-8') as stream:
        for found in pool.map(source_words, [args.pages / f"{row['id']}.jsonl" for row in chosen], chunksize=4):
            frequency.update(found)
        common = {word: count for word, count in frequency.items() if count > 1}
        work = partial(select_source, pages=args.pages, out=args.out, frequency=common, sources=len(chosen), limit=args.limit)
        for row, job in [(row, pool.submit(work, row)) for row in chosen]:
            try:
                results.append(job.result())
            except Exception as error:
                failed += 1
                stream.write(json.dumps({'time': pdf_pages.utc_now(), 'script': 'select_passages.py', 'source_id': row['id'],
                                         'error': f'{type(error).__name__}: {error}'[:500]}, ensure_ascii=False) + '\n')
    print(json.dumps({'sources': len(chosen), 'skipped_duplicates': len(skip), 'failed': failed, 'limit': args.limit,
                      'sources_with_text': sum(size > 0 for _, size, *_ in results),
                      'selected_characters': sum(row[1] for row in results), 'selected_pages': sum(row[2] for row in results),
                      'pages': sum(row[3] for row in results), 'pages_cut_by_limit': sum(row[4] for row in results),
                      'pages_table_or_columns_unclear': sum(row[5] for row in results)}))
    return 1 if failed else 0


def run_queue(args):
    subjects = [(item['name'], item['rank'], re.compile(item['pattern'], re.I)) for item in json.loads(args.order.read_text())]
    skip = {source_id for item in json.loads(args.duplicates.read_text())['same_file'] for source_id in item['skip']} \
        if args.duplicates else set()
    sizes, ranks, names = {}, {}, Counter()
    for row in pdf_pages.read_sources(args.sources):
        path = args.selection / f"{row['id']}.json"
        if row['id'] in skip or not path.exists():
            continue
        selection = json.loads(path.read_text(encoding='utf-8'))
        if not selection['selected_characters']:
            continue
        label = f"{row['id']} {row.get('title', '')} lang:{selection['language'] or 'none'}"
        name, rank = next(((name, rank) for name, rank, pattern in subjects if pattern.search(label)), ('other', math.inf))
        sizes[row['id']], ranks[row['id']] = selection['selected_characters'], rank
        names[name] += 1
    files = pack(sizes, ranks, args.max_sources, args.max_characters)
    summary = {'files': len(files), 'sources': len(sizes), 'characters': sum(sizes.values()), 'subjects': dict(names)}
    if args.max_files and len(files) > args.max_files:
        print(json.dumps({**summary, 'error': f'more than {args.max_files} files; no file written'}, ensure_ascii=False))
        return 1
    for number, ids in enumerate(files):
        pdf_pages.write_atomic(args.out / f'{number:04d}.json', json.dumps(ids, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('select', help='write one selection file per source')
    command.add_argument('--sources', type=Path, nargs='+', required=True, help='source lists (JSON Lines)')
    command.add_argument('--pages', type=Path, required=True, help='folder with SOURCE_ID.jsonl page files')
    command.add_argument('--out', type=Path, required=True, help='folder for the SOURCE_ID.json selection files')
    command.add_argument('--languages', type=Path, help='output of detect_languages.py')
    command.add_argument('--duplicates', type=Path, help='output of find_duplicates.py; the skipped sources stay out')
    command.add_argument('--limit', type=lambda value: None if value == 'all' else int(value), default=LIMIT,
                         help='most characters per source, or all')
    command.add_argument('--all-kinds', action='store_true', help='also select from the sources that are no PDF')
    command.add_argument('--log', type=Path, help='default: logs/select-passages.jsonl beside OUT')
    command.add_argument('--jobs', type=int, default=os.cpu_count())
    command = commands.add_parser('queue', help='write the queue files of the curator runs')
    command.add_argument('--sources', type=Path, nargs='+', required=True)
    command.add_argument('--selection', type=Path, required=True)
    command.add_argument('--out', type=Path, required=True)
    command.add_argument('--order', type=Path, required=True, help='JSON list of {"name", "rank", "pattern"}')
    command.add_argument('--duplicates', type=Path)
    command.add_argument('--max-sources', type=int, default=8)
    command.add_argument('--max-characters', type=int, default=300_000)
    command.add_argument('--max-files', type=int, default=0, help='write no file when the queue needs more files')
    args = parser.parse_args(argv)
    return run_select(args) if args.command == 'select' else run_queue(args)


if __name__ == '__main__':
    sys.exit(main())
