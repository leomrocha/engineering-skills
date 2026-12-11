"""Write the OOPS! pitfalls as ontology records and as a source definition list.

OOPS! (OntOlogy Pitfall Scanner) is an online tool that checks ontologies for modelling errors. Its catalogue page
(source OC-S035) defines one pitfall in each section. This script serves only the ontology engineering knowledge base.

Inputs (all required):
  --catalogue FILE   the pitfall catalogue, kb/ontology-engineering/oops_catalogue.json
  --extraction FILE  the DoclingDocument extraction of the catalogue page OC-S035 (kb/extract.py writes it)
  --db FILE          the database of the knowledge base; the script reads the passages of the page (read-only)
  --out FILE         the load file for `kb/ontology.py load`
  --list-out FILE    the source definition list for `kb/ontology.py definition-coverage`

For each pitfall Pnn the script finds the section header of the extraction whose text starts with 'Pnn.', and the
passage of the page whose locator names that header. The definition is the page text of the pitfall in the
catalogue. The script checks that the text of the section of the extraction holds the definition (after case folding
and white space normalization). A pitfall with no passage or with a definition outside the section text gets a
meaning that cites the catalogue page as a reference with the line locator of the catalogue; the output lists it
under the key without_passage. The script writes no record to the database: `kb/ontology.py load` loads the file.

Records of each pitfall: entity oc:OOPSPitfallPnn (kind concept), meaning m-oc-oops-pitfall-pnn-1 in the domain
ontology-engineering, canonical form: the title of the pitfall (language en).

Run: uv run python -B src/ontology-engineering/oops/pitfall_records.py --catalogue FILE --extraction FILE --db FILE
     --out FILE --list-out FILE
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

DOCUMENT = 'doc:OC-S035'
PAGE = 'OC-S035.html'
DOMAIN = 'ontology-engineering'
REFERENCE_TITLE = 'OOPS! pitfall catalogue'
REFERENCE_URI = 'https://oops.linkeddata.es/catalogue.jsp'


def entity_id(pitfall_id):
    return f'oc:OOPSPitfall{pitfall_id}'


def meaning_id(pitfall_id):
    return f'm-oc-oops-pitfall-{pitfall_id.lower()}-1'


def _normal(text):
    return ' '.join(text.casefold().split())


def sections(extraction):
    """Map each pitfall ID to (locator of its section header, text of its section). The section ends before the next
    section header."""
    texts = extraction.get('texts', [])
    out = {}
    for index, item in enumerate(texts):
        if item.get('label') != 'section_header':
            continue
        head = (item.get('text') or '').strip()
        pitfall_id = head.split('.', 1)[0]
        if not (len(pitfall_id) == 3 and pitfall_id[0] == 'P' and pitfall_id[1:].isdigit()):
            continue
        body = []
        for following in texts[index + 1:]:
            if following.get('label') == 'section_header':
                break
            body.append(following.get('text') or '')
        out[pitfall_id] = (item.get('self_ref') or f'#/texts/{index}', ' '.join([head] + body))
    return out


def page_passages(db):
    """Map each locator of a passage of the catalogue page to its passage ID."""
    rows = db.execute('SELECT p.locator, p.passage_id FROM src_source_passage p '
                      'JOIN document_section s ON s.section_id=p.section_id '
                      'JOIN document_edition e ON e.edition_id=s.edition_id WHERE e.document_id=? '
                      'ORDER BY p.passage_id', (DOCUMENT,)).fetchall()
    out = {}
    for locator, passage_id in rows:
        out.setdefault(locator, passage_id)
    return out


def records(catalogue, extraction, passage_of):
    """Return (load records, definition list, pitfall IDs without passage)."""
    found = sections(extraction)
    entities, meanings, forms, items, without = [], [], [], [], []
    for pitfall in catalogue['pitfalls']:
        pid = pitfall['id']
        page = pitfall.get('texts', {}).get(PAGE) or {}
        definition = page.get('description') or pitfall['description']
        title = page.get('title') or pitfall['title']
        locator, text = found.get(pid, (None, ''))
        passage_id = passage_of.get(locator) if locator else None
        if passage_id is not None and _normal(definition) not in _normal(text):
            passage_id = None
        meaning = dict(meaning_id=meaning_id(pid), entity_id=entity_id(pid), domain_id=DOMAIN, definition=definition,
                       authority='domain_passage')
        if passage_id is None:
            line = (pitfall.get('locators', {}).get(PAGE, {}).get('description') or {}).get('line')
            meaning.update(authority='domain_reference', reference_title=REFERENCE_TITLE, reference_uri=REFERENCE_URI,
                           reference_edition=DOCUMENT.replace('doc:', 'ed:'),
                           reference_locator=f'{PAGE}:{line}' if line else f'{PAGE} {pid}')
            without.append(pid)
        else:
            meaning['passage_id'] = passage_id
        entities.append(dict(entity_id=entity_id(pid), kind='concept'))
        meanings.append(meaning)
        form = dict(meaning_id=meaning_id(pid), written_form=title, language='en', form_type='canonical')
        if passage_id is not None:
            form['passage_id'] = passage_id
        forms.append(form)
        items.append(dict(item_id=pid, entity_id=entity_id(pid), term=title))
    data = dict(entities=entities, meanings=meanings, forms=forms)
    return data, dict(source=DOCUMENT, items=items), without


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('--catalogue', '--extraction', '--db', '--out', '--list-out'):
        parser.add_argument(name, type=Path, required=True)
    a = parser.parse_args(argv)
    catalogue = json.loads(a.catalogue.read_text(encoding='utf-8'))
    extraction = json.loads(a.extraction.read_text(encoding='utf-8'))
    db = sqlite3.connect(f'file:{a.db}?mode=ro', uri=True)
    try:
        passage_of = page_passages(db)
    finally:
        db.close()
    data, definition_list, without = records(catalogue, extraction, passage_of)
    a.out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    a.list_out.write_text(json.dumps(definition_list, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(dict(pitfalls=len(data['entities']), without_passage=without, out=str(a.out),
                          list_out=str(a.list_out)), indent=1))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)
