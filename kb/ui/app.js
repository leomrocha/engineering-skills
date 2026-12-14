const $ = id => document.getElementById(id);
function el(tag, cls, ...parts) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  n.append(...parts.filter(p => p != null));
  return n;
}
function button(text, fn, cls = '') {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
const label = text => el('span','eyebrow',text);
const sub = text => el('small','',text);
const h = text => el('h3','',text);
const line = (...parts) => el('div','line',...parts);
const bar = (...parts) => el('div','bar',...parts);
const warn = text => el('div','warning',text);
const countText = (n,one,many=one+'s') => n+' '+(n === 1 ? one : many);
const words = s => ({search_kbs:'Search knowledge bases',list_kbs:'List knowledge bases',get:'Read resource',
  statement_source:'Read statement',passage_source:'Read passage',proof:'Read stored proof'})[s] || String(s || '').replaceAll(/[-_]/g, ' ').replace(/^./, a => a.toUpperCase());
const raw = value => el('pre','',JSON.stringify(value, null, 2));
const technical = value => el('details','', el('summary','','Technical details'),raw(value));
const pill = state => el('span','pill ' + (state === 'running' ? state :
  state.startsWith('complete') || state === 'resolved' ? '' : 'bad'), words(state));
const examples = [
  ['Worked example','B2 footing applied ground pressure','Read the load, dimensions and reported pressure.','R-JRC-B2-PRESSURE','engineering'],
  ['Resource links','Review readiness for planned verification','Trace the verification plan back to its requirement.','R-SEH-VERIFY-READY','engineering'],
  ['Stored proof','Transfer of Custody is a subclass of CRM Entity','Follow the premises behind the conclusion.','fact-45eb95e104fec10b97e15359','engineering'],
  ['Writing guidance','How to write clearly','Read the European Commission’s example of shorter wording.','psg:CL-1-EC-CLEAR-EN:0017','controlled-language']
];
const titleOf = args => examples.find(e => e[3] === (args.term || args.id))?.[1] ||
  args.term || args.public_query || words(args.kb);
const entity = s => String(s).split(/[/#]/).at(-1).replace(/^E\d+_/,'').replaceAll('_',' ');
function triple([s,p,o],kind) {
  const predicate = p === 'rdfs:subClassOf' ? 'is a subclass of' :
    p === 'rdf:type' ? 'has type' : entity(p).split(':').at(-1).replace(/([a-z])([A-Z])/g,'$1 $2').toLowerCase();
  return [entity(s),predicate,kind === 'entity' ? entity(o) : o].join(' ');
}
function title(row) {
  const r = row.record;
  if (r.subject && r.predicate) return triple([r.subject,r.predicate,r.object],r.object_kind);
  return r.statement_text || r.title || r.summary || r.label || r.content || r.indexed_paraphrase ||
    r.goal || r.citation?.title || words(row.kind);
}
function cite(r) {
  const c = el('div','cite',sub(r.issuer || 'Source'));
  const url = r.url || r.section_access_url || r.source_url;
  if (url && /^https?:\/\//i.test(url)) {
    const a = el('a','',(r.title || 'Open source') + ' ↗');
    const page = r.locator?.match(/PDF pp?\.?\s*(\d+)/)?.[1];
    a.href = page && !url.includes('#') ? url + '#page=' + page : url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    c.append(a);
  } else if (r.title) c.append(el('strong','',r.title));
  if (r.locator) c.append(sub(r.locator.replace(/^#\/texts\/\d+ /,'')));
  if (r.error) c.append(warn(r.error));
  return c;
}
async function read(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
async function call(name, args = {}) {
  const {id,reply} = await read('/api/call', {method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name,arguments:args})});
  if (reply.isError) throw Error(reply.content[0].text);
  return {id, data:reply.structuredContent.result};
}

let view = 0, work, previous, log = [], selected, cachedLog = '', searchSerial = 0;
const tabs = [...document.querySelectorAll('nav button')];
function navigate(index) {
  view = index;
  $('explore').hidden = !!view;
  $('monitor').hidden = !view;
  tabs.forEach((tab,i) => {
    if (i === index) tab.setAttribute('aria-current','page');
    else tab.removeAttribute('aria-current');
  });
  document.title = tabs[index].textContent + ' · Engineering Skills';
  $('heading').textContent = tabs[index].textContent;
  if (view) monitor();
}
tabs.forEach((tab,i) => tab.onclick = () => {
  selected = null;
  $('find').value = '';
  navigate(i);
});

async function catalogs() {
  try {
    const {data} = await call('list_kbs');
    const last = $('source').value;
    $('source').length = 1;
    $('catalog').replaceChildren(bar(h('Local sources'),button('Refresh catalog',catalogs)));
    for (const info of data) {
      $('source').add(new Option(words(info.kb),info.kb));
      $('catalog').append(line(el('strong','',words(info.kb)),
        sub(info.error || info.layers?.map(words).join(' · ') || info.edition)));
    }
    $('source').value = last;
  } catch (e) {
    $('catalog').replaceChildren(warn(e.message),button('Retry catalog',catalogs));
  }
}
function showHome() {
  $('workspace').hidden = true;
  $('home').hidden = false;
  $('notice').textContent = '';
}
for (const [type,name,description,term,kb] of examples) {
  const b = button('', () => {
    $('search').reset();
    $('source').value = kb;
    search({term,sources:[kb],access:'local'});
  });
  b.append(label(type),el('strong','',name + ' →'),sub(description));
  $('examples').append(b);
}
$('search').onsubmit = e => {
  e.preventDefault();
  const args = {term:$('term').value.trim(),access:$('access').value};
  if (!args.term) return;
  const names = ($('sources').value || $('source').value).split(',').map(s => s.trim()).filter(Boolean);
  if (names.length) args.sources = names;
  if (args.access !== 'local') args.public_query = $('phrase').value;
  if (args.access === 'live' && $('resource').value) args.dbpedia_resource = $('resource').value;
  search(args);
};
async function search(args) {
  const serial = ++searchSerial;
  $('notice').textContent = 'Searching… Follow the request in Live activity.';
  try {
    const {id,data} = await call('search_kbs',args);
    if (serial === searchSerial) openResult(id,args,data);
  } catch (e) {
    if (serial === searchSerial) $('notice').textContent = e.message;
  }
}

const key = row => JSON.stringify([row.kb,row.kind,row.id,row.revision ?? null]);
const relation = edge => edge.relation?.startsWith('proof-premise-') ?
  'Premise ' + (Number(edge.relation.split('-').at(-1))+1) : words(edge.relation || 'Link');
const premise = e => e.relation?.startsWith('proof-premise-');
function openResult(id,args,data,from = 0) {
  if (from && work && !work.from) previous = work;
  if (!from) previous = null;
  const rows = [...data.matches,...data.linked];
  const records = new Map(), edges = new Map();
  for (const row of rows) {
    // Provider rows may lack a catalog identity. Preserve even identical matches.
    records.set(row.id == null ? 'row-' + records.size : key(row),row);
  }
  for (const e of data.links) {
    const k = JSON.stringify(e.source);
    if (!edges.has(k)) edges.set(k,[]);
    edges.get(k).push({...e,to:JSON.stringify(e.target)});
  }
  // An exact get or incomplete expansion can identify a pin without a resolved edge.
  for (const [k,row] of records) {
    if (row.kind !== 'resource') continue;
    const outgoing = edges.get(k) || [];
    for (const link of row.record.links || []) {
      const target = [row.kb,'resource',link.target,link.rev];
      const to = JSON.stringify(target);
      if (!outgoing.some(e => e.to === to && e.relation === link.relation))
        outgoing.push({to,relation:link.relation,target,reason:'Resource names an unread target'});
    }
    edges.set(k,outgoing);
  }
  work = {id,args,data,from,records,edges,extra:new Map(),traces:new Map(),trail:[]};
  $('notice').textContent = '';
  $('home').hidden = true;
  $('workspace').hidden = false;
  choose(records.keys().next().value,true);
}
function choose(k,origin = false,remember = true) {
  const w = work;
  if (remember && w.focus && (w.focus !== k || origin))
    w.trail.push([w.root,w.focus,w.depth,w.proofOnly]);
  if (origin) {
    w.root = k;
    w.depth = 1;
    w.proofOnly = (w.edges.get(k) || []).some(premise);
  }
  w.focus = k;
  render();
}
function sourceSummary(s) {
  const certain = s.outcome?.startsWith('complete');
  const count = !certain && !s.match_count ? 'Match count unknown' :
    s.match_count == null ? '' : countText(s.match_count,'match','matches') + (certain ? '' : ' returned');
  const section = el('div','',line(el('strong','',words(s.kb)),pill(s.outcome),sub(count)));
  if (s.outbound_attempts != null) section.append(sub(countText(s.outbound_attempts,'outbound attempt')));
  if (s.reason) section.append(sub(s.reason));
  for (const gap of s.gaps || []) section.append(sub(words(gap.record_type) + ' · ' + gap.reason));
  return section;
}
function render() {
  const w = work;
  const {data,records,focus,root} = w;
  const back = button('← Back',() => {
    [w.root,w.focus,w.depth,w.proofOnly] = w.trail.pop();
    render();
  });
  back.disabled = !w.trail.length;
  const request = button(w.from ? 'Return to request' : 'Inspect request',() => {
    selected = w.id;
    $('find').value = '';
    navigate(w.from || 2);
  });
  const controls = line(back,request,button('Examples',showHome));
  if (previous) controls.append(button('Restore search',() => {work=previous;previous=null;render();}));
  $('context').replaceChildren(bar(el('h2','',(w.from?'Original reply · ':'Search · ') + titleOf(w.args)),controls),
    line(pill(data.outcome),sub(countText(data.matches.length,'match','matches')+' · '+countText(data.linked.length,'linked record')),
      ...data.sources.map(sourceSummary)));
  if (data.outcome !== 'complete') $('context').append(warn('Incomplete reply. Available records remain below.'));
  const gaps = data.links.filter(e => e.outcome !== 'resolved');
  if (gaps.length) $('context').append(warn(gaps.length+' unresolved links. Inspect the originating record.'));
  $('context').append(technical({arguments:w.args,sources:data.sources,gaps}));
  const list = $('results'), top = list.scrollTop;
  list.replaceChildren(h('Matches'));
  if (!data.matches.length) list.append(sub(data.outcome === 'complete' ? 'No matches in this reply.' : 'This reply returned no records.'));
  let i = 0;
  for (const [k,row] of records) {
    if (i === data.matches.length) list.append(h('Linked records'));
    const isMatch = i++ < data.matches.length;
    const b = button(title(row).length > 125 ? title(row).slice(0,122)+'…' : title(row),() => choose(k,isMatch), 'row'+(focus===k?' active':''));
    b.append(sub((k===root?'Origin · ':'')+(w.extra.has(k)?'Later read · ':'')+words(row.kind)+' · '+words(row.kb)));
    if (row.kind === 'passage' && row.record.locator) b.append(sub(row.record.locator.replace(/^#\/texts\/\d+ /,'')));
    list.append(b);
  }
  list.scrollTop = top;
  if (focus) {
    graph();
    reader();
  } else {
    $('relationships').replaceChildren(h('No graph in this reply'));
    $('reader').replaceChildren(h('No record to display'));
  }
}

function graph() {
  const w = work;
  const panel = $('relationships');
  const old = $('graph');
  const out = k => (w.edges.get(k) || []).filter(e => !w.proofOnly || premise(e));
  // Use breadth-first coordinates. Nodes keep their coordinates as depth changes.
  // Every edge remains available in the selection list, including cycles.
  const tree = el('div','tree');
  const locations = new Map([[w.root,{level:0}]]);
  const columns = [];
  let deeper = false;
  for (const [k,point] of locations) {
    const {level} = point;
    columns[level] ??= [];
    columns[level].push(k);
    if (level >= w.depth) {
      if (out(k).length) deeper = true;
      continue;
    }
    for (const e of out(k)) {
      if (!locations.has(e.to)) locations.set(e.to,{level:level+1});
    }
  }
  const height = 118, width = 190, rows = Math.max(...columns.map(c => c.length));
  const svg = (tag,attrs) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg',tag);
    for (const [name,value] of Object.entries(attrs)) node.setAttribute(name,value);
    return node;
  };
  const extent = Math.max(2,columns.length)*width-53;
  const map = svg('svg',{width:extent,height:rows*height+20,
    viewBox:[0,0,extent,rows*height+20].join(' '),'aria-label':'Directed record links'});
  tree.append(map);
  columns.forEach((column,d) => column.forEach((k,i) => {
    const p = locations.get(k);
    p.x = 6 + width*d;
    p.y = 10 + height*i;
    if (!d && columns[1]?.length>1) p.y += height/2;
  }));
  const nodes = [], labels = [];
  for (const [k,p] of locations) {
    const row = w.records.get(k);
    const box = svg('foreignObject',{x:p.x,y:p.y,width:125,height:106});
    const text = row ? title(row) : 'Target unavailable';
    const b = button('',() => choose(k),'node'+(w.focus===k?' active':''));
    b.disabled = !row;
    b.title = text;
    b.setAttribute('aria-label',text);
    b.append(sub((!p.level ? 'Origin' : words(row?.record.origin || row?.kind)) +
      (w.extra.has(k) ? ' · Later read' : '')),el('span','',text));
    box.append(b);
    nodes.push(box);
    if (p.level >= w.depth) continue;
    for (const edge of out(k)) {
      const dest = locations.get(edge.to);
      if (!dest || dest.level !== p.level+1) continue;
      const x = p.x+125, y = p.y+53, end = dest.y+53;
      const link = svg('path',{d:'M '+x+' '+y+' C '+(x+24)+' '+y+' '+(x+17)+' '+end+' '+(x+59)+' '+end,
        fill:'none',stroke:'#627f9e','stroke-width':1.5});
      map.append(link,svg('path',{d:'M '+(x+57)+' '+(end-4)+' l 8 4 -8 4 z',fill:'#536e90'}));
      const note = svg('foreignObject',{x,y:end-34,width:65,height:33});
      note.append(el('div','arrow',relation(edge)));
      labels.push(note);
    }
  }
  map.append(...labels,...nodes);
  const minus = button('−',() => {w.depth--;graph();});
  const plus = button('+',() => {w.depth++;graph();});
  minus.disabled = w.depth <= 1;
  plus.disabled = !deeper;
  minus.setAttribute('aria-label','Decrease depth');
  plus.setAttribute('aria-label','Increase depth');
  const canvas = el('div','',tree);
  canvas.id = 'graph';
  canvas.tabIndex = 0;
  const controls = el('div','controls',minus,el('strong','','Depth '+w.depth),plus);
  panel.replaceChildren(bar(h(w.proofOnly?'Stored premises':'Record relationships'),controls),
    sub('Origin · '+ title(w.records.get(w.root))));
  if ((w.edges.get(w.root)||[]).some(premise)) {
    panel.append(button(w.proofOnly?'Show all links':'Show premises only',() => {
      w.proofOnly = !w.proofOnly;
      graph();
    }));
  }
  panel.append(canvas);
  if (old) {
    canvas.scrollLeft = old.scrollLeft;
    canvas.scrollTop = old.scrollTop;
  }
  if (w.depth > 1 && canvas.scrollWidth > canvas.clientWidth)
    panel.append(sub('Scroll across the graph to follow the arrows.'));
  panel.append(h('Selected record'),el('strong','',title(w.records.get(w.focus))));
  if (w.focus !== w.root) panel.append(button('Make origin',() => choose(w.focus,true)));
  const edges = [...(w.edges.get(w.focus) || [])].sort((a,b) => Number(premise(b))-Number(premise(a)));
  if (!edges.length) panel.append(sub('No outgoing links in this reply.'));
  for (const edge of edges) {
    const row = w.records.get(edge.to);
    if (row) {
      panel.append(button(relation(edge)+' → '+title(row).slice(0,110),() => choose(edge.to),'row'));
    } else {
      panel.append(warn(relation(edge)+' · '+(edge.reason || 'Target unavailable')));
      if (edge.target?.[0] && ['resource','statement','passage'].includes(edge.target[1]))
        panel.append(button('Read exact target',e => exact(w,edge,e.currentTarget)));
    }
  }
  for (const [k,links] of w.edges) for (const edge of links) {
    if (edge.to === w.focus && w.records.has(k)) {
      panel.append(button(relation(edge)+' ← '+title(w.records.get(k)).slice(0,100),() => choose(k),'row'));
    }
  }
}

async function exact(w,edge,b) {
  const [kb,kind,id,rev] = edge.target;
  b.disabled = true;
  try {
    const response = await call({resource:'get',statement:'statement_source',passage:'passage_source'}[kind],
      {kb,id,...(rev != null && kind === 'resource' ? {rev} : {})});
    const record = response.data.result;
    w.records.set(edge.to,{kb,kind,id,revision:rev,record});
    w.extra.set(edge.to,response.id);
    if (kind === 'resource') {
      const targets = record.links.map(l => [l.relation,[kb,'resource',l.target,l.rev]]);
      if (record.source) targets.push(['source-statement',[kb,'statement',record.source,null]]);
      w.edges.set(edge.to,targets.map(([relation,target]) => ({relation,target,to:JSON.stringify(target)})));
    }
    if (work === w) choose(edge.to);
  } catch (e) {
    b.after(warn(e.message));
    b.disabled = false;
  }
}

function proofTrace(data) {
  const result = el('div','',h('Stored proof · separate read'));
  for (const step of data.steps) {
    const text = triple(step.triple,step.object_kind);
    const rule = step.rule;
    result.append(el('strong','',text),sub(rule ?
      (rule.id==='owl2rl:scm-sco'?'Subclass transitivity':'Inference rule')+' · version '+rule.version :
      words(step.origin)));
    const list = el('ol');
    for (const id of step.premises) {
      const part = data.steps.find(x => x.fact_id === id);
      list.append(el('li','',part?triple(part.triple,part.object_kind):'Premise unavailable'));
    }
    result.append(list);
  }
  for (const c of data.citations || []) result.append(cite(c));
  result.append(technical(data));
  return result;
}

function reader() {
  const w = work, k = w.focus;
  const row = w.records.get(k), r = row.record, p = $('reader');
  const description = r.goal || r.summary || r.indexed_paraphrase || r.content || r.wikitext;
  p.replaceChildren(label(words(row.kb)+' / '+words(r.kind || row.kind)),el('h2','',title(row)));
  if (w.extra.has(k)) p.prepend(warn('Later exact read. The original reply remains unchanged.'));
  if (description && description !== title(row)) p.append(el('p','lead',description));
  if (r.outcome) p.append(h('Evaluation'),el('strong','',words(r.outcome)));
  if (r.calculation?.value != null) p.append(el('strong','',r.calculation.value+' '+(r.calculation.unit || '')));
  if (r.missing_facts?.length) p.append(sub('Missing inputs · '+r.missing_facts.map(words).join(', ')));
  if (r.details?.equation) p.append(el('strong','',r.details.equation));
  if (r.scope) p.append(sub(r.scope));
  if (r.citation?.statement_text && ![r.goal,title(row)].includes(r.citation.statement_text))
    p.append(el('p','',r.citation.statement_text));
  if (r.citation || r.url || row.source_url || r.source_url)
    p.append(cite(r.citation || (row.source_url?row:r)));
  if (r.limits || r.citation?.limits) p.append(sub(r.limits || r.citation.limits));
  if (row.kind === 'fact') {
    const parts = (w.edges.get(k)||[]).filter(premise);
    p.append(h(words(r.origin)+' fact'));
    if (parts.length) {
      p.append(h('Stored proof · ordered premises'));
      for (const e of parts) {
        const part = w.records.get(e.to);
        p.append(part ? button(relation(e)+' · '+title(part),() => choose(e.to),'row') : warn('Premise unavailable'));
      }
    } else p.append(sub('This reply supplies no proof premises.'));
    if (w.traces.has(k)) p.append(proofTrace(w.traces.get(k)));
    else if (r.origin === 'derived') p.append(button('Read stored rule and proof',async e => {
      const b = e.currentTarget;
      b.disabled = true;
      try {
        const {data} = await call('proof',{kb:row.kb,id:row.id});
        w.traces.set(k,data);
        if (w === work && w.focus === k) reader();
      } catch (error) { b.after(warn(error.message)); b.disabled = false; }
    }));
    for (const [name,sources] of [['Direct citations',r.direct_attestations],['Support through premises',r.inferred_support]]) {
      if (sources?.length) p.append(h(name),...sources.map(cite));
    }
    for (const e of w.edges.get(k)||[]) {
      if (e.relation === 'asserted-passage' && w.records.has(e.to))
        p.append(h('Asserted passage'),cite(w.records.get(e.to).record));
    }
  }
  for (const field of ['prerequisites','exceptions','stop','output','acceptance','next_action'])
    if (r[field]) p.append(h(words(field)),el('p','',r[field]));
  if (r.steps?.some(step => step.action) || r.checklist?.length) {
    const list = el('ol');
    for (const step of r.steps?.some(s => s.action)?r.steps:r.checklist)
      list.append(el('li','',step.action,step.criterion?sub(step.criterion):null));
    p.append(h(r.steps?.length?'Steps':'Checklist'),list);
  }
  if (r.checks?.length) {
    p.append(h('Input checks'));
    for (const c of r.checks) {
      const op = ({eq:'=',present:'required',gt:'>',gte:'≥',lt:'<',lte:'≤'})[c.op] || words(c.op);
      p.append(el('div','', [words(c.field),op,c.value,c.unit].filter(x=>x!=null).join(' ')));
    }
  }
  if (row.kind === 'resource' && !r.rule && !r.rule_proof) p.append(sub('This record supplies no inference proof.'));
  p.append(technical({record:row,links:w.edges.get(k),laterRead:w.extra.get(k)}));
  p.scrollTop = 0;
}

function resultView(request,data) {
  if (request.tool === 'search_kbs') return data;
  if (!data?.kb || data.result == null) return null;
  const kind = ({get:'resource',source:'source',statement_source:'statement',passage_source:'passage',
    statements:'statement',passages:'passage',facts:'fact',discover:'resource',select:'selection',
    evaluate:'evaluation',private_records:'private'})[request.tool];
  const matches = [data.result].flat().map(record => ({kb:data.kb,kind,record,
    id:record.id || record.fact_id || record.statement_id || record.passage_id,revision:record.rev}));
  return {matches,links:[],linked:[],sources:[],outcome:request.outcome};
}
// A request owns every event in its journal. Group only by explicit event
// type and source. Do not infer calls between operations from their timing.
const sourceEvents = new Map([
  ['Catalog search','Catalog search'], ['Catalog outcome','Catalog search'],
  ['Local edition lookup','Local edition lookup'], ['Local edition outcome','Local edition lookup'],
  ['Provider lookup','Provider lookup'], ['Provider outcome','Provider lookup']
]);

function callGraph(request, panel) {
  const client = {kind:'client',name:request.origin === 'MCP' ? 'MCP client' : 'Browser',
    state:'Request received',indices:[]};
  const tool = {kind:'tool',name:words(request.tool),state:words(request.outcome),indices:[]};
  const operations = new Map();
  request.events.forEach((event,index) => {
    if (event.label === 'Request received') {
      client.indices.push(index);
      return;
    }
    const source = sourceEvents.get(event.label);
    const expansion = event.label === 'Follow stored links';
    // A rejected request or unavailable catalog does not establish a lookup.
    if (!expansion && !(source && event.kb)) {
      tool.indices.push(index);
      return;
    }
    const key = JSON.stringify([source,event.kb]);
    if (!operations.has(key)) operations.set(key,{
      kind:expansion ? 'expansion' : 'source',
      name:expansion ? 'Follow stored links' : words(event.kb),
      operation:source,indices:[]
    });
    const node = operations.get(key);
    node.indices.push(index);
    node.state = event.outcome ? words(event.outcome) :
      expansion ? 'Start observed' : request.outcome === 'running' ? 'Running' : 'No recorded outcome';
  });

  const rows = [...panel.querySelectorAll('.event')];
  const nodes = [];
  const note = el('small','call-note','Select a node to inspect its events in the log.');
  function highlight(node) {
    panel.dataset.call = node.kind + '-' + node.indices[0];
    for (const [other,b] of nodes) b.setAttribute('aria-pressed',String(other === node));
    const selectedRows = new Set(node.indices);
    rows.forEach((row,index) => {
      const match = selectedRows.has(index);
      row.classList.toggle('call-event',match);
      if (match) row.open = true;
    });
    note.textContent = node.name + ' · ' + countText(node.indices.length,'event') + ' in the log';
  }
  function card(node) {
    const b = button('',() => {
      selected = request.id;
      highlight(node);
      rows[node.indices[0]].scrollIntoView({block:'nearest'});
    },'call-node');
    b.dataset.kind = node.kind;
    b.disabled = !node.indices.length;
    b.setAttribute('aria-pressed','false');
    b.append(sub(node.operation || words(node.kind)),el('strong','',node.name),sub(node.state));
    nodes.push([node,b]);
    return b;
  }
  function edge(parent,child) {
    const branch = el('div','call-edge',card(child));
    branch.dataset.from = parent.kind;
    branch.dataset.to = child.kind;
    branch.setAttribute('role','group');
    branch.setAttribute('aria-label',parent.name+' → '+child.name);
    return branch;
  }
  const root = el('div','call-tree',card(client),edge(client,tool));
  if (operations.size) root.append(el('div','call-children',
    ...Array.from(operations.values(),node => edge(tool,node))));
  for (const [node] of nodes) {
    if (panel.dataset.call === node.kind + '-' + node.indices[0]) highlight(node);
  }
  return el('section','call-graph',h('Observed call graph'),
    sub('Arrows show the client call and the operations this tool reached.'),
    el('div','call-scroll',root),note);
}

function monitor() {
  const needle = $('find').value.toLowerCase();
  const items = log.filter(r => (view === 1 || r.outcome !== 'running') &&
    JSON.stringify(r).toLowerCase().includes(needle));
  if (view === 1) items.sort((a,b) => Number(b.outcome === 'running')-Number(a.outcome === 'running'));
  const list = $('requests'), panel = $('inspector');
  list.replaceChildren(h(view === 1?'Active and recent calls':'Completed calls'));
  const current = items.find(r => r.id === selected) || (!selected && items[0]);
  for (const item of items) {
    const b = button('',() => {selected = item.id;monitor();},'row'+(current===item?' active':''));
    b.append(bar(sub(item.origin+' · '+new Date(item.started).toLocaleTimeString()),pill(item.outcome)),
      el('strong','',titleOf(item.args)||words(item.tool)),sub(words(item.tool)));
    list.append(b);
  }
  if (!current) {
    panel.replaceChildren(h(selected?'Request unavailable in this view':'No calls to display'),
      sub('This view includes only calls that reach this server.'));
    if (selected) panel.append(button('Return to list',() => {selected=null;monitor();}));
    return;
  }
  const r = current;
  const signature = r.id + '-' + r.events.length + '-' + r.retained;
  if (panel.dataset.signature === signature && panel.querySelector('.event')) return;
  const open = panel.dataset.item === r.id ? [...panel.querySelectorAll('.event')].map(e => e.open) : [];
  panel.dataset.signature = signature;
  if (panel.dataset.item !== r.id) delete panel.dataset.call;
  panel.dataset.item = r.id;
  panel.replaceChildren(bar(label(r.origin+' / '+words(r.tool)),pill(r.outcome)),
    el('h2','',titleOf(r.args)||words(r.tool)),
    sub(new Date(r.started).toLocaleString()+' · '+(Array.isArray(r.args.sources) && r.args.sources.map(words).join(', ') ||
      (r.tool==='search_kbs'?'All local sources':words(r.args.kb)))));
  const logHeading = h('Observed operations');
  panel.append(logHeading,sub('Times measure milliseconds since this request reached the tool handler.'));
  r.events.forEach((event,i) => {
    const row = el('details','event',el('summary','',event.ms+' ms · '+event.label +
      (event.kb ? ' · '+words(event.kb) : '') + (event.outcome?' · '+words(event.outcome):'')));
    row.open = open[i] || false;
    row.ontoggle = () => { if (row.open && row.isConnected) selected = r.id; };
    if (event.reason) row.append(warn(event.reason));
    row.append(technical(event));
    panel.append(row);
    if (event.kb && event.outcome) panel.append(sourceSummary(event));
    if (event.reason && !event.kb) panel.append(warn(event.reason));
    if (event.matches != null) panel.append(sub(countText(event.matches,'match','matches')+' · '+countText(event.links,'link')+' · '+event.gaps+' unresolved'));
  });
  logHeading.before(callGraph(r,panel));
  if (r.retained) {
    panel.append(button('Open original reply',async e => {
      const b = e.currentTarget;
      b.disabled = true;
      try {
        const reply = await read('/api/replies/'+r.id);
        if (!b.isConnected) return;
        const data = reply.structuredContent?.result;
        const block = el('section','',h('Original reply'));
        if (reply.isError) block.append(warn(reply.content[0].text));
        else if (r.tool === 'proof') block.append(proofTrace(data));
        else if (r.tool === 'list_kbs') for (const entry of data)
          block.append(line(words(entry.kb),sub(entry.error || entry.layers?.map(words).join(', ') || '')));
        else {
          const result = resultView(r,data);
          if (result) {
            block.append(...result.sources.map(sourceSummary),
              button('Explore original records',() => {
                searchSerial++;
                selected = r.id;
                openResult(r.id,r.args,result,view);
                navigate(0);
              },'primary'));
          }
        }
        block.append(technical(reply));
        b.replaceWith(block);
      } catch (e) {b.after(warn(e.message));b.disabled=false;}
    },'primary'));
  } else if (r.outcome !== 'running') panel.append(warn('Original reply unavailable. Inspection never runs the query.'));
  panel.append(technical(r));
}
$('find').oninput = () => {selected=null;monitor();};
async function refresh() {
  try {
    const next = await read('/api/activity');
    const running = next.filter(r => r.outcome==='running').length;
    $('connection').textContent = running?'● '+running+' running':'● Local server';
    const signature = JSON.stringify(next.map(r => [r.id,r.events.length,r.retained]));
    if (signature !== cachedLog) {
      log = next;
      cachedLog = signature;
      if (view) monitor();
    }
  } catch {
    $('connection').textContent = 'Disconnected · retrying';
  } finally {
    setTimeout(refresh,400);
  }
}
refresh();
catalogs();
