"""Read-only catalog projections and common BM25 reranking of direct matches."""
import math
import re

# These fixed projections also drive the zero-term catalog browser. Never accept SQL
# fragments from a client. Full records still come from the catalog's exact readers.
PROJECTIONS = {
    'resource': ('resource_revision', 'resource_id,revision,title,goal,scope,kind',
                 'title COLLATE NOCASE,resource_id,revision'),
    'statement': ('source_statement','statement_id,NULL,statement_text','statement_id'),
    'passage': ('src_source_passage','passage_id,NULL,summary,locator','passage_id'),
    'fact': ('kb_fact','fact_id,NULL,subject,predicate,object','subject,predicate,object,fact_id'),
    'media': ('media_reference','media_reference_id,revision,title,media_type,language,provider,record_id',
              'title COLLATE NOCASE,provider,record_id,revision'),
}
FIELDS = ('title','goal','scope','summary','statement_text','subject','predicate','object',
          'content','wikitext','label','locator','description','abstract')


def fragments(term):
    return list(dict.fromkeys(term.casefold().split()))


def candidates(db, kind, term):
    """Supplement the existing readers. Match all fragments, irrespective of order."""
    parts = fragments(term)
    if not parts or kind not in PROJECTIONS:
        return
    if kind == 'resource':
        sql = 'SELECT resource_id,revision,title,goal,scope,source_text,detail FROM resource_fts'
    else:
        # Legacy SQL already searches each of these fields for a single literal.
        if len(parts) == 1 and term.isascii():
            return
        table, fields, _ = PROJECTIONS[kind]
        sql = f'SELECT {fields} FROM {table}'
    for row in db.execute(sql):
        text = ' '.join(str(x) for x in (row[0],*row[2:]) if x is not None).casefold()
        if all(part in text for part in parts):
            yield row[0], row[1]


def rank(matches, term):
    """One direct-hit corpus per query across sources. No per-index score mixing."""
    parts = fragments(term)
    if not parts or not matches:
        return
    lengths, frequencies = [], []
    df = [0] * len(parts)
    for item in matches:
        row = item['record']
        text = ' '.join(str(row[k]) for k in FIELDS if row.get(k))
        if item['kind'] == 'resource':
            text += ' ' + str(row.get('citation', {}).get('statement_text',''))
            text += ' ' + ' '.join(str(v) for k,v in row.get('details', {}).items()
                                   if not k.endswith(('_sha256','_url')))
        text = (text+' '+str(item.get('id',''))).casefold()
        lengths.append(max(1,len(re.findall(r'\w+',text))))
        counts = [text.count(part) for part in parts]
        frequencies.append(counts)
        for i,tf in enumerate(counts):
            df[i] += int(tf > 0)
    n = len(matches)
    average = sum(lengths)/n
    idf = [math.log1p((n - hits + .5)/(hits + .5)) for hits in df]
    for item, length, counts in zip(matches,lengths,frequencies):
        norm = 1.2 * (.25 + .75 * length / average)
        item['bm25'] = sum(weight * count * 2.2 / (count + norm)
                           for weight,count in zip(idf,counts))
    matches.sort(key=lambda r: (-r['bm25'],r['kb'],r['kind'],str(r.get('id','')),
                                r.get('revision') or 0))


def browse(db, alias, kinds, args):
    """Page display fields without hydrating every record and its entire closure."""
    counts = {kind:db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
              for kind,(table,_,_) in PROJECTIONS.items() if kind in kinds}
    kind = args.get('kind') or next((k for k,v in counts.items() if v), None)
    start = args.get('offset',0)
    if not 0 <= start < 2**63:
        raise ValueError('Expected a nonnegative page offset')
    result = dict(kb=alias, counts=counts, kind=kind, offset=start, rows=[])
    if not kind:
        return result
    if kind not in counts:
        raise ValueError('Record type unavailable')
    table,fields,order = PROJECTIONS[kind]
    if kind == 'resource':
        order = 'EXISTS (SELECT 1 FROM resource_link l WHERE l.resource_id=resource_revision.resource_id AND l.revision=resource_revision.revision) DESC,'+order
    fields = fields.split(',')
    for row in db.execute(f"SELECT {','.join(fields)} FROM {table} ORDER BY {order} LIMIT 30 OFFSET ?",(start,)):
        record = dict(zip(fields[2:],row[2:]))
        if kind == 'fact':
            record['object_kind'] = 'entity' if str(row[4]).startswith(('http:','https:')) else 'literal'
        result['rows'].append(dict(kb=alias,kind=kind,id=row[0],revision=row[1],record=record))
    return result
