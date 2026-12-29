"""Detect the language of the sources that declare no language. The script writes one file and no source list.

Method ``script``: the letters of the text belong to one writing system that gives the language, such as Hangul.
Method ``stopwords``: the text holds more frequent function words of one language than of the other languages.
The score is the share of the hits of the best language in the hits of the two best languages (0.5 to 1).
A source with too little text or a tie receives an empty tag and the method ``none``.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collection_store import lock_wait, name_unread  # noqa: E402
import pdf_pages  # noqa: E402

SAMPLE = 60_000     # characters of text that the detection reads
MIN_LETTERS = 60
MIN_HITS = 8
MIN_DENSITY = .12  # smallest share of function words in the words of a text; lists of names have fewer
MIN_SCORE = .55    # a smaller score is a tie

SCRIPTS = {'ja': '\u3040-\u30ff', 'ko': '\uac00-\ud7af', 'el': '\u0370-\u03ff', 'he': '\u0590-\u05ff',
           'hy': '\u0530-\u058f', 'ka': '\u10a0-\u10ff', 'th': '\u0e00-\u0e7f', 'bn': '\u0980-\u09ff',
           'ta': '\u0b80-\u0bff', 'te': '\u0c00-\u0c7f', 'kn': '\u0c80-\u0cff', 'am': '\u1200-\u137f',
           'zh': '\u4e00-\u9fff'}
STOPWORDS = {language: frozenset(words.split()) for language, words in {
    'en': 'the of and to in is that for it as with be on by this are or from which at an not',
    'fr': 'le la les des et du une est dans pour que qui par sur au aux avec sont ce cette ou pas',
    'de': 'der die das und den von zu mit ist im für auf des dem eine ein nicht werden sich oder als wird',
    'es': 'de la el los las del que en una por con para se es como más su al sus este esta son lo y',
    'it': 'la e il di che della per una sono del le dei con non alla delle nel gli è più come anche si',
    'pt': 'de a o e os do da que em um uma para com não dos das no na por mais ao são como se você ou',
    'ca': 'de la els les amb per una del que és dels al i més no la aquest aquesta són en ser pel',
    'ro': 'și în de la cu pe pentru din este sunt care nu o un să mai prin sau ale fi al',
    'nl': 'de het een van en is dat voor op te zijn met niet aan door ook worden wordt bij als naar',
    'sv': 'och att det som en är av för på den med till inte ett om kan har de ska från eller',
    'da': 'og at det som en er af for på den med til ikke et om kan har de skal fra eller blive',
    'no': 'og at det som en er av for på den med til ikke et om kan har de skal fra eller bli',
    'fi': 'ja on ei se että ovat tai joka kuin myös mutta sen voi ovat jos sekä niiden tämä ole',
    'pl': 'i w na z do się że nie jest o jak dla przez oraz są od to być lub po',
    'cs': 'a v na se je že z do pro s jsou to jako by k nebo které který při být',
    'sk': 'a v na sa je že z do pre s sú to ako by k alebo ktoré ktorý pri byť',
    'hr': 'i u na je se da za s su od koji ne kao ili to koja biti po može iz',
    'hu': 'a az és hogy nem egy is van ez meg csak vagy mint kell minden amely azt ki',
    'tr': 've bir bu için ile da de olarak olan daha çok gibi en her veya ne kadar olur',
    'id': 'yang dan di dari untuk dengan pada ini adalah dalam tidak itu atau ke oleh akan sebagai',
    'vi': 'và của là các có cho trong được với một không những này để khi người theo từ',
    'ru': 'и в не на что с по для как это от к из или при его быть но их также',
    'uk': 'і в не на що з до для як це від та або при його бути але їх також є',
    'bg': 'и в не на че с по за как това от към из или при да са е се',
    'ar': 'في من على أن إلى هذا التي عن مع هو أو كل هذه ما لا الذي',
    'fa': 'و در به از که این را با است برای آن یک می های تا شود',
    'hi': 'के का की है में और को से एक यह हैं पर नहीं लिए कि',
    'mr': 'आहे आणि या ते हे एक करणे आहेत किंवा च्या नाही साठी जे',
}.items()}


def detect(text):
    """Return ``(tag, method, score)`` for a text."""
    text = text[:SAMPLE]
    letters = sum(map(str.isalpha, text))
    if letters < MIN_LETTERS:
        return '', 'none', 0.0
    for language, block in SCRIPTS.items():
        share = len(re.findall(f'[{block}]', text)) / letters
        if share >= (.1 if language == 'ja' else .3):
            return language, 'script', round(min(share, 1), 3)
    words = Counter(re.findall(r'[^\W\d_]+(?:[\u0900-\u097f]+)*', text.lower()))
    if re.search('[\u0900-\u097f]', text):
        words = Counter(re.findall('[\u0900-\u097f]+', text)) or words
    words = Counter({word: count for word, count in words.items() if len(word) > 1})
    hits = sorted(((sum(words[word] for word in stopwords), language) for language, stopwords in STOPWORDS.items()),
                  reverse=True)
    (best, language), (second, _) = hits[:2]
    if best < max(MIN_HITS, MIN_DENSITY * sum(words.values())) or best / (best + second) < MIN_SCORE:
        return '', 'none', 0.0
    return language, 'stopwords', round(best / (best + second), 3)


def spread(texts):
    """Return a sample of text from all parts of a source, so that a cover page alone never decides."""
    text = '\n'.join(text for text in texts if text.strip())
    if len(text) <= SAMPLE:
        return text
    parts, size = 30, SAMPLE // 30
    return '\n'.join(text[len(text) * part // parts:][:size - 1] for part in range(parts))


def source_text(source_id, pages, database):
    """Return the texts of a source from its page file, or from ``discovery_record`` without a page file."""
    path = Path(pages) / f'{source_id}.jsonl' if pages else None
    if path and path.exists():
        return [json.loads(line).get('text') or '' for line in path.read_text(encoding='utf-8').split('\n') if line]
    if database:
        return [content for content, in database.execute(
            "SELECT content FROM discovery_record WHERE source_id=? AND content<>'' ORDER BY rowid", (source_id,))]
    return []


def open_readonly(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sources', type=Path, nargs='+', required=True, help='source lists (JSON Lines)')
    parser.add_argument('--pages', type=Path, help='folder with SOURCE_ID.jsonl page files')
    parser.add_argument('--database', type=Path, help='knowledge base with discovery_record, opened read-only')
    parser.add_argument('--out', type=Path, required=True, help='output file (JSON list)')
    parser.add_argument('--compare', action='store_true', help='also print the agreement with the declared languages')
    args = parser.parse_args(argv)
    if args.database:
        name_unread(args.database)
    found, agree, differ = [], 0, []
    with closing(open_readonly(args.database) if args.database else sqlite3.connect(':memory:')) as db:
        for row in pdf_pages.read_sources(args.sources):
            declared = row.get('language')
            if declared and not args.compare:
                continue
            tag, method, score = detect(spread(source_text(row['id'], args.pages, args.database and db)))
            if not declared:
                found.append({'source_id': row['id'], 'language': tag, 'method': method, 'score': score})
            elif tag == declared.split('-')[0].lower():
                agree += 1
            else:
                differ.append({'source_id': row['id'], 'declared': declared, 'detected': tag, 'score': score})
    pdf_pages.write_atomic(args.out, json.dumps(found, ensure_ascii=False, indent=1) + '\n')
    counts = {'sources': len(found), 'languages': dict(Counter(row['language'] or 'none' for row in found).most_common())}
    if args.compare:
        counts.update(declared_agree=agree, declared_differ=differ)
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
