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
const words = s => ({browse:'Browse records',open_record:'Open record',search_kbs:'Search knowledge bases',list_kbs:'List knowledge bases',get:'Read resource',
  statement_source:'Read statement',passage_source:'Read passage',proof:'Read stored proof'})[s] || String(s || '').replaceAll(/[-_]/g, ' ').replace(/^./, a => a.toUpperCase());
const raw = value => el('pre','',JSON.stringify(value, null, 2));
const technical = value => el('details','', el('summary','','Technical details'),raw(value));
function renderFactAnnotations(container,record){
  const data=record?.annotations;if(!data||typeof data!=='object')return;
  const groups=[
    ['Quantities and dimensions',['quantities','dimensions','numbers','unit','ratio']],
    ['Geometry and reference',['coordinates','reference_frame','orientation','datum']],
    ['Source and figure',['source','source__locator','edition','page','figure','figure_role','table','passage','source_scope','axis','axis_scope','source__language','evidence_role']],
    ['Media and conditions',['media','operating_conditions']],
    ['Verification and applicability',['confidence','verification_status','unresolved','applicability','exceptions','validity_period']],
    ['Compatibility fields',['mapping_date','mapping_justification','source_id','printed_values','printed_scale','unit_status','view','span_language','punctuation_review']]
  ];
  for(const [heading,keys] of groups){
    const present=keys.filter(key=>Object.hasOwn(data,key));if(!present.length)continue;
    const section=el('section','annotation-group',h(heading));
    for(const key of present){
      const row=el('div','annotation-row',el('strong','',words(key)),el('span','',
        typeof data[key]==='string'?data[key]:JSON.stringify(data[key])));
      section.append(row);
    }
    container.append(section);
  }
}
function annotationPreview(record){
  const quantities=[...(record?.annotations?.quantities||[]),...(record?.annotations?.dimensions||[])];
  if(!quantities.length)return null;
  return sub(quantities.slice(0,2).map(item=>`${item.name}: ${item.value??JSON.stringify(item.range??'')} ${item.unit||''}${item.status?' · '+item.status:''}`).join(' · '));
}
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
function title(row) { return String(recordTitle(row)); }
function recordTitle(row) {
  const r = row.record;
  if (r.subject && r.predicate) return triple([r.subject,r.predicate,r.object],r.object_kind);
  return r.statement_text || r.title || r.summary || r.label || r.content || r.indexed_paraphrase ||
    r.goal || r.metadata?.title || r.citation?.title || words(row.kind);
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
function safeRecordUri(value){
  if(typeof value!=='string'||value.length>4096)return null;
  try{
    let url=new URL(value);const host=url.hostname.toLowerCase();
    const allowed=new Set(['dbpedia.org','www.dbpedia.org','wikidata.org','www.wikidata.org',
      'commons.wikimedia.org','upload.wikimedia.org']);
    const trustedHost=allowed.has(host)||host==='wikipedia.org'||host.endsWith('.wikipedia.org');
    if(url.protocol==='http:'&&trustedHost)url.protocol='https:';
    if(url.protocol!=='https:'||url.username||url.password||host==='localhost'||host.endsWith('.local')||
       host.endsWith('.localhost')||/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)||
       !trustedHost)return null;
    return url.href;
  }catch{return null;}
}
function recordExternalUrl(row){
  if(row.kind==='media'||row.kind==='discovery')return null;
  const r=row.record||{};
  for(const field of ['external_record_uri','permalink','canonical_uri','uri','iri','reference_uri']){
    const href=safeRecordUri(r[field]);if(href)return href;
  }
  if(r.object_kind==='entity'){
    const href=safeRecordUri(r.object_uri||r.object);if(href)return href;
  }
  if(row.kind==='provider_record'&&row.kb==='wikipedia'&&
     safeRecordUri(row.source_url)==='https://en.wikipedia.org/w/api.php'){
    const page=String(r.page_id??r.pageid??'');
    const revision=String(r.revision_id??r.revid??'');
    if(/^\d+$/.test(page)){
      const url=new URL('https://en.wikipedia.org/w/index.php');url.searchParams.set('curid',page);
      if(/^\d+$/.test(revision))url.searchParams.set('oldid',revision);
      return url.href;
    }
  }
  if(row.kind==='provider_record'&&row.kb==='dbpedia'){
    const value=r.entity?.value||r.iri||r.subject;
    const match=typeof value==='string'&&value.match(/^<([^<>]+)>$/);
    const href=safeRecordUri(match?match[1]:value);
    if(href&&new URL(href).hostname.endsWith('dbpedia.org')&&new URL(href).pathname.startsWith('/resource/'))return href;
  }
  return null;
}
async function read(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
async function call(name, args = {}, signal = undefined) {
  const {id,reply} = await read('/api/call', {method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name,arguments:args}),signal});
  if (reply.isError) throw Error(reply.content[0].text);
  return {id, data:reply.structuredContent.result};
}

let work, log = [], selected, cachedLog = '', searchSerial = 0, suggestionSerial = 0, suggestionTimer = 0,
  searchAbort = null, suggestionAbort = null, paused = false;
let lastObservation, disconnected = false, view = 0, purple = false;
const observed = new Map();
const routes = {green:{page:'home'},purple:{page:'live'}};
const state = () => purple ? routes.purple : routes.green;
const monitorKey = () => (purple?'mcp':'user')+view;
const filters = new Map();
function savePage() {
  if (view) filters.set(monitorKey(),{selected,find:$('find').value,start:$('start').value,end:$('end').value,
    top:$('inspector').scrollTop,event:$('inspector').dataset.event,call:$('inspector').dataset.call});
  if (state().page === 'records' && work) {
    work.listTop = $('results').scrollTop;
    work.readTop = $('reader').scrollTop;
    work.details = !!$('reader').querySelector(':scope > details[open]');
  }
  state().scroll = window.scrollY;
}
function route(page, asMcp = purple, pin = null, restore = false) {
  savePage();
  purple = asMcp;
  const scope = state();
  scope.page = page;
  view = page === 'live' ? 1 : page === 'history' ? 2 : 0;
  document.body.classList.toggle('mcp',purple);
  $('green').setAttribute('aria-pressed',String(!purple));
  $('purple').setAttribute('aria-pressed',String(purple));
  $('identity').textContent = purple?'MCP · Context trail':'User · Workbench';
  const links = purple ? [['live','Live activity'],['history','History']] :
    [['home','Home'],['browse','Browse'],['search','Search'],['live','My activity'],['history','My history']];
  if (scope.work) links.push(['records',purple?'Request records':'My records']);
  $('routes').replaceChildren(...links.map(([dest,name]) => button(name,() => route(dest),
    dest === page ? 'active' : '')));
  $('monitor').hidden = !view;
  $('explore').hidden = !!view;
  $('search').hidden = purple;
  $('home').hidden = !['home','search'].includes(page);
  $('browse').hidden = page !== 'browse';
  $('workspace').hidden = page !== 'records';
  $('notice').textContent = '';
  const heading = links.find(([dest])=>dest===page)?.[1] || 'Explore';
  document.title = heading+' · Engineering Skills';
  $('route-title').replaceChildren();
  if (view) {
    $('heading').textContent = purple ? (view===1?'Live MCP calls':'MCP history') :
      (view===1?'My activity':'My history');
    $('range').hidden = view !== 2;
    const f = filters.get(monitorKey()) || {};
    selected = pin || f.selected;
    for (const field of ['find','start','end']) $(field).value = pin?'':f[field]||'';
    monitor();
    $('inspector').scrollTop = pin?0:f.top||0;
  } else if (page === 'records') {
    work = scope.work;
    render();
    $('results').scrollTop = work.listTop||0;
    $('reader').scrollTop = work.readTop||0;
  } else {
    $('route-title').append(label('Knowledge base · Read only'),el('h1','',page==='browse'?'Browse records':
      page==='search'?'Search all local sources':'Explore engineering knowledge'));
    if (page === 'browse' && !$('browse').childElementCount) showCatalog();
    if (page === 'search') $('term').focus();
  }
  window.scrollTo(0, restore ? scope.scroll || 0 : 0);
}
$('green').onclick = () => route(routes.green.page,false,null,true);
$('purple').onclick = () => route(routes.purple.page,true,null,true);

let available = [], browseSerial = 0;
function showCatalog() {
  browseSerial++;
  $('browse').replaceChildren(h('Select a knowledge base'),...available.map(catalogButton));
}
function catalogButton(info) {
  const card = button('',() => {
    route('browse',false);
    browse(info.kb);
  },'catalog-card');
  card.append(label('Knowledge base'),el('strong','',words(info.kb)),sub(info.error ||
    info.layers?.map(words).join(' · ') || info.edition),el('span','',info.error?'Inspect status →':'Browse records →'));
  return card;
}
async function catalogs() {
  try {
    const {data} = await call('list_kbs');
    available = data;
    const last = $('source').value;
    $('source').length = 1;
    $('catalog').replaceChildren(bar(h('Browse a knowledge base'),button('Refresh catalog',catalogs)),
      el('div','catalog-grid',...data.map(catalogButton)));
    for (const info of data) $('source').add(new Option(words(info.kb),info.kb));
    $('source').value = last;
    if (!data.length) $('catalog').append(warn('No catalogs available.'));
    if (!$('browse').querySelector('.browse-list')) showCatalog();
  } catch (e) {
    $('catalog').replaceChildren(warn(e.message),button('Retry catalog',catalogs));
  }
}
async function browse(kb,kind,offset=0) {
  const marker = ++browseSerial, box = $('browse');
  box.replaceChildren(sub('Opening '+words(kb)+'…'));
  $('notice').textContent = 'Opening '+words(kb)+'…';
  try {
    const {data} = await call('browse',{kb,offset,...(kind?{kind}:{})});
    if (marker !== browseSerial) return;
    const list = el('div','browse-list');
    const types = line(...Object.entries(data.counts).map(([k,n]) =>
      button(words(k)+' · '+n,()=>browse(kb,k),data.kind===k?'active':'')));
    const total = data.counts[data.kind] || 0;
    const prev = button('Previous page',()=>browse(kb,kind || data.kind,offset-30));
    const next = button('Next page',()=>browse(kb,data.kind,offset+30));
    prev.disabled = !offset;
    next.disabled = offset+data.rows.length>=total;
    box.replaceChildren(bar(el('h2','',words(kb)),button('All knowledge bases',showCatalog)),
      types,bar(sub(total ? (offset+1)+'–'+(offset+data.rows.length)+' of '+total : 'No records in this collection'),line(prev,next)),list);
    if (!Object.values(data.counts).some(Boolean)) list.append(sub('This knowledge base has no browsable records.'));
    for (const row of data.rows) {
      const b = button('',()=>openExact(row,b,true),'row');
      b.append(el('strong','',title(row)),sub([words(row.record.kind || row.kind),
        row.record.locator || row.record.scope,row.revision?'Revision '+row.revision:''].filter(Boolean).join(' · ')));
      list.append(b);
    }
    $('notice').textContent = '';
  } catch (e) {
    if (marker !== browseSerial) return;
    $('notice').textContent = words(kb)+' unavailable · '+e.message;
    box.replaceChildren(button('Retry '+words(kb),()=>browse(kb,kind,offset)),button('All knowledge bases',showCatalog));
  }
}
async function openExact(row,b,fromBrowse=false) {
  const serial = ++searchSerial;
  b.disabled = true;
  b.querySelector('.warning')?.remove();
  const args = {kb:row.kb,kind:row.kind,id:row.id,...(row.revision?{rev:row.revision}:{})};
  try {
    const {id,data} = await call('open_record',args);
    if (serial === searchSerial) {
      if(!data.matches.length) throw Error('No record in reply');
      const name = title(data.matches[0]);
      openResult(id,args,data,0,{name,fromBrowse});
    }
  } catch (e) {
    b.append(warn('Cannot open '+(b.querySelector('strong')?.textContent || words(row.kb))+' · '+e.message));
  } finally { b.disabled=false; }
}
for (const [type,name,description,id,kb] of examples) {
  const kind = id.startsWith('fact-')?'fact':id.startsWith('psg:')?'passage':'resource';
  const b = button('',()=>openExact({id,kb,kind,revision:kind==='resource'?1:null},b));
  b.append(label(type),el('strong','',name+' →'),sub(description));
  $('examples').append(b);
}
$('search').onsubmit = e => {
  e.preventDefault();
  suggestionAbort?.abort();
  closeSuggestions();
  const args = {term:$('term').value.trim(),access:$('access').value,mode:$('search-mode').value,
    page_size:Number($('page-size').value),offset:0};
  const annotationFilters={};
  for(const [id,key] of [['annotation-name','quantity_name'],['annotation-unit','unit'],
    ['annotation-status','status'],['verification-status','verification_status'],['figure-role','figure_role'],['figure-type','figure_type']]){
    const value=$(id).value.trim();if(value)annotationFilters[key]=value;
  }
  for(const [id,key] of [['annotation-min','minimum'],['annotation-max','maximum']])
    if($(id).value!=='')annotationFilters[key]=Number($(id).value);
  if($('unresolved-filter').value)annotationFilters.unresolved=$('unresolved-filter').value==='true';
  if(Object.keys(annotationFilters).length)args.annotation_filters=annotationFilters;
  if ($('media-type').value) args.media_types=[$('media-type').value];
  if (!args.term&&!args.annotation_filters) return;
  if(args.annotation_filters&&args.access!=='local'){
    $('notice').textContent='Fact annotation filters require local indexed search.';return;
  }
  if (['semantic','hybrid'].includes(args.mode)) {
    $('notice').textContent='Semantic and hybrid search are unavailable in this runtime. Choose a lexical search mode.';
    return;
  }
  if ($('kind').value) args.kinds=[$('kind').value];
  if ($('subject').value.trim()) args.subject=$('subject').value.trim();
  if ($('language').value.trim()) args.language=$('language').value.trim();
  const names = [...new Set([$('source').value,...$('sources').value.split(',')].map(s=>s.trim()).filter(Boolean))];
  if (names.length) args.sources = names;
  if (args.access !== 'local') {
    args.public_query = $('phrase').value;
    delete args.page_size;
    delete args.offset;
  }
  if (args.access === 'live' && $('resource').value) args.dbpedia_resource = $('resource').value;
  if (args.access !== 'local' && ['semantic','hybrid'].includes(args.mode)) {
    $('notice').textContent='Semantic and hybrid modes require local indexed search.';
    return;
  }
  search(args,{trail:[]});
};
function closeSuggestions(){
  $('suggestions').hidden=true;$('suggestions').replaceChildren();$('term').setAttribute('aria-expanded','false');
  $('term').removeAttribute('aria-activedescendant');
}
function querySources(){
  return [...new Set([$('source').value,...$('sources').value.split(',')].map(s=>s.trim()).filter(Boolean))];
}
function queryHistory(){
  try{return JSON.parse(sessionStorage.getItem('kb-search-history')||'[]').filter(x=>x&&typeof x.term==='string');}
  catch{return [];}
}
function rememberQuery(args){
  if(args.access!=='local')return;
  const history=queryHistory().filter(item=>JSON.stringify(item)!==JSON.stringify(args));
  history.unshift({...args});
  try{sessionStorage.setItem('kb-search-history',JSON.stringify(history.slice(0,8)));}catch{}
  showQueryHistory();
}
function showQueryHistory(){
  const box=$('query-history'),history=queryHistory();
  box.hidden=!history.length;
  box.replaceChildren(...history.map((item,index)=>button('Recent: '+item.term+' · '+(item.mode||'auto'),()=>{
    $('term').value=item.term;$('search-mode').value=item.mode||'auto';
    $('source').value=item.sources?.length===1?item.sources[0]:'';
    $('sources').value=item.sources?.length>1?item.sources.join(', '):'';
    $('kind').value=item.kinds?.[0]||'';$('subject').value=item.subject||'';$('language').value=item.language||'';
    $('media-type').value=item.media_types?.[0]||'';$('access').value=item.access||'local';
    const af=item.annotation_filters||{};
    $('annotation-name').value=af.quantity_name||'';$('annotation-unit').value=af.unit||'';
    $('annotation-min').value=af.minimum??'';$('annotation-max').value=af.maximum??'';
    $('annotation-status').value=af.status||'';$('verification-status').value=af.verification_status||'';
    $('figure-role').value=af.figure_role||'';$('figure-type').value=af.figure_type||'';
    $('unresolved-filter').value=af.unresolved==null?'':String(af.unresolved);
    search({...item,offset:0},{trail:[]});
  },'history-chip')));
}
let activeSuggestion=-1;
function showSuggestions(items){
  const box=$('suggestions');activeSuggestion=-1;
  box.replaceChildren(...items.map((item,index)=>{
    const option=button('',()=>{
      $('term').value=item.term;closeSuggestions();$('term').focus();
    },'suggestion');option.id='suggestion-'+index;option.setAttribute('role','option');option.setAttribute('aria-selected','false');
    option.append(el('span','',item.term),sub(countText(item.documents||0,'record')));return option;
  }));
  box.hidden=!items.length;$('term').setAttribute('aria-expanded',String(!!items.length));
}
function updateSuggestionSelection(index){
  const options=[...$('suggestions').querySelectorAll('[role=option]')];
  if(!options.length)return;
  activeSuggestion=(index+options.length)%options.length;
  options.forEach((option,i)=>option.setAttribute('aria-selected',String(i===activeSuggestion)));
  $('term').setAttribute('aria-activedescendant',options[activeSuggestion].id);
}
function suggest(){
  clearTimeout(suggestionTimer);suggestionAbort?.abort();
  const term=$('term').value.trim(),serial=++suggestionSerial;
  if(term.length<2||$('access').value!=='local'){closeSuggestions();return;}
  suggestionTimer=setTimeout(async()=>{
    const controller=new AbortController();suggestionAbort=controller;
    try{
      const {data}=await call('search_autocomplete',{term,limit:8,...(querySources().length?{sources:querySources()}:{})},controller.signal);
      if(serial===suggestionSerial&&!controller.signal.aborted)showSuggestions(data.suggestions||[]);
    }catch(error){if(error.name!=='AbortError'&&serial===suggestionSerial)closeSuggestions();}
  },250);
}
$('term').addEventListener('input',suggest);
$('term').addEventListener('keydown',event=>{
  const options=$('suggestions').querySelectorAll('[role=option]');
  if(event.key==='ArrowDown'&&options.length){event.preventDefault();updateSuggestionSelection(activeSuggestion+1);}
  else if(event.key==='ArrowUp'&&options.length){event.preventDefault();updateSuggestionSelection(activeSuggestion<0?options.length-1:activeSuggestion-1);}
  else if(event.key==='Escape')closeSuggestions();
  else if(event.key==='Enter'&&activeSuggestion>=0&&options[activeSuggestion]){
    event.preventDefault();$('term').value=options[activeSuggestion].querySelector('span').textContent;closeSuggestions();
  }
});
document.addEventListener('click',event=>{if(!event.target.closest('.search-query'))closeSuggestions();});
$('access').addEventListener('change',()=>{
  for(const option of $('search-mode').options)if(['semantic','hybrid'].includes(option.value))option.disabled=true;
  if($('access').value!=='local'&&['semantic','hybrid'].includes($('search-mode').value))$('search-mode').value='auto';
});
async function search(args, options={}) {
  if (['semantic','hybrid'].includes(args.mode)) {
    $('notice').textContent='Semantic and hybrid search are unavailable in this runtime. Choose a lexical search mode.';
    return;
  }
  const serial = ++searchSerial;
  searchAbort?.abort();searchAbort=new AbortController();
  $('notice').textContent = 'Searching… Follow the request in My activity.';
  $('search-submit').disabled=true;
  try {
    const {id,data} = await call('search_kbs',args,searchAbort.signal);
    if (serial === searchSerial) {
      openResult(id,args,data,0,{searchTrail:options.trail||[]});
      $('notice').textContent='';
      if(!args.offset)rememberQuery(args);
    }
  } catch (e) {
    if (serial === searchSerial&&e.name!=='AbortError') $('notice').replaceChildren(
      document.createTextNode(e.message+' Previous results remain available. '),
      button('Retry search',()=>search(args,options)));
  } finally {if(serial===searchSerial)$('search-submit').disabled=false;}
}
function searchPage(offset){
  const w=work;if(!w||!w.args.page_size)return;
  const trail=[...(w.searchTrail||[]),{...w.args}].slice(-20);
  search({...w.args,offset},{trail});
}
function restoreSearch(index){
  const entry=work?.searchTrail?.[index];if(!entry)return;
  const trail=work.searchTrail.slice(0,index);
  search({...entry},{trail});
}
function searchPagination(data,trail=[]){
  if(!data.page)return null;
  const page=data.page,controls=el('nav','search-pagination');
  controls.setAttribute('aria-label','Search result pages');
  const back=button('Previous results',()=>searchPage(Math.max(0,page.offset-page.page_size)));
  back.disabled=page.offset===0;
  const next=button('Next results',()=>searchPage(page.next_offset??page.offset+page.page_size));
  next.disabled=!page.has_more;
  controls.append(back,sub('Results '+(page.offset+1)+'–'+(page.offset+data.matches.length)),next);
  if(page.has_more&&page.offset+page.page_size>=400)controls.append(warn('The API page limit is 400 results. Narrow the source or filters to reach later matches.'));
  if(trail.length){
    const history=el('div','search-back-history',label('Search navigation'));
    history.append(...trail.map((entry,index)=>button(entry.term+' · '+(entry.offset||0),()=>restoreSearch(index),'history-chip')));
    controls.append(history);
  }
  return controls;
}

const key = row => JSON.stringify([row.kb,row.kind,row.id,row.revision ?? null]);
const relation = edge => edge.relation?.startsWith('proof-premise-') ?
  'Premise ' + (Number(edge.relation.split('-').at(-1))+1) : words(edge.relation || 'Link');
const premise = e => e.relation?.startsWith('proof-premise-');
function openResult(id,args,data,from = 0,options={}) {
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
  const w = {id,args,data,from,records,edges,extra:new Map(),traces:new Map(),trail:[],...options};
  w.root = w.focus = records.keys().next().value;
  initViewport(w);
  const dest = from ? state() : routes.green;
  if (from && dest.work && !dest.work.from) dest.previous = dest.work;
  if (!from) dest.previous = null;
  dest.work = w;
  if (from || !purple && !view) route('records',from ? purple : false);
}
function initViewport(w) {
  w.depth = 2;
  w.proofOnly = (w.edges.get(w.root) || []).some(premise);
  w.camera = {x:0,y:0,z:1};
  w.expanded = new Set();
  w.collapsed = new Set();
  w.loaded = new Set();
  w.moreNeighbors = new Map();
  w.neighborWarning = '';
  w.filters = {kinds:null,relations:null};
  w.positions = new Map();
}
function choose(k,origin = false) {
  const w = work;
  if (!w.records.has(k)) return;
  if (w.focus && (w.focus !== k || origin)) {
    const {root,focus,depth,proofOnly,camera,expanded,collapsed,loaded,filters,positions} = w;
    w.trail.push({root,focus,depth,proofOnly,camera:{...camera},expanded:new Set(expanded),positions:new Map(positions),
      collapsed:new Set(collapsed),loaded:new Set(loaded),moreNeighbors:new Map(w.moreNeighbors||[]),
      neighborWarning:w.neighborWarning||'',filters:{
        kinds:filters.kinds&&new Set(filters.kinds),relations:filters.relations&&new Set(filters.relations)},
      listTop:$('results').scrollTop,readTop:$('reader').scrollTop,details:!!$('reader').querySelector(':scope > details[open]')});
  }
  if (origin) {w.root = k;initViewport(w);}
  w.focus = k;
  w.details = false;
  w.edge = null;
  w.neighborWarning='';
  render();
  if (!origin && !['discovery','provider_record'].includes(w.records.get(k)?.kind)) expandNode(w,k);
}
function sourceSummary(s) {
  const certain = s.outcome?.startsWith('complete');
  const count = !certain && !s.match_count ? 'Match count unknown' :
    s.match_count == null ? '' : countText(s.match_count,'match','matches') + (certain ? '' : ' returned');
  const section = el('div','',line(el('strong','',words(s.kb)),pill(s.outcome),sub(count)));
  if (s.outbound_attempts != null) section.append(sub(countText(s.outbound_attempts,'outbound attempt')));
  if (!certain && !s.match_count) section.append(sub('0 delivered rows'));
  if (s.reason) section.append(sub(s.reason));
  if(s.lexical) section.append(sub('Lexical index · '+words(s.lexical.index||s.lexical.outcome||'unknown')+
    (s.lexical.reason?' · '+s.lexical.reason:'')));
  if(s.semantic) section.append(sub('Semantic index · '+words(s.semantic.index||s.semantic.outcome||'unknown')+
    (s.semantic.reason?' · '+s.semantic.reason:'')));
  if(Array.isArray(s.indexes))section.append(sub('Indexes · '+s.indexes.map(index=>typeof index==='string'?words(index):words(index.name||index.index||index.outcome||'unknown')).join(', ')));
  for (const gap of s.gaps || []) section.append(sub(words(gap.record_type) + ' · ' + gap.reason));
  return section;
}
function selectNode(w,k) {
  if (!w.records.has(k)) return;
  if (work !== w) work = w;
  choose(k);
}
async function randomOrigin(w,source,subject,kind) {
  const args={};
  if(source) args.sources=[source];
  if(subject.trim()) args.subject=subject.trim();
  if(kind) args.kinds=[kind];
  const action=w.randomButton;
  action.disabled=true;
  try {
    const {data}=await call('random_graph_start',args);
    if(!data.selected){w.loadError='No records match the selected source, node type and subject.';graph();return;}
    const row=data.selected;
    const {id, data:opened}=await call('open_record',{kb:row.kb,kind:row.kind,id:row.id,
      ...(row.revision!=null?{rev:row.revision}:{})});
    for(const result of [...opened.matches,...opened.linked]) w.records.set(key(result),result);
    for(const edge of opened.links){const sourceKey=JSON.stringify(edge.source),to=JSON.stringify(edge.target);
      if(!w.edges.has(sourceKey)) w.edges.set(sourceKey,[]);
      if(!w.edges.get(sourceKey).some(item=>item.relation===edge.relation&&item.to===to))
        w.edges.get(sourceKey).push({...edge,to});}
    w.loadError='';
    w.name='Random graph origin · '+row.kb;
    choose(key(row),true);
    if(!['discovery','provider_record'].includes(row.kind))expandNode(w,key(row));
  }catch(e){w.loadError=e.message;graph();}
  finally{action.disabled=false;}
}
async function expandNode(w,k) {
  w.loaded ||= new Set();
  w.loading ||= new Set();
  w.collapsed.delete(k);w.expanded.add(k);
  if (w.loading.has(k)) return;
  if (w.loaded.has(k)){if(work===w)graph();return;}
  const row=w.records.get(k);
  if (!row) return;
  w.loading.add(k);
  if (work===w) graph();
  try {
    const {data}=await call('graph_neighbors',{kb:row.kb,kind:row.kind,id:row.id,
      ...(row.revision!=null?{rev:row.revision}:{}),direction:'both',limit:120});
    if(data.root) w.records.set(k,data.root);
    for (const neighbor of data.neighbors||[]) w.records.set(key(neighbor),neighbor);
    for (const edge of data.links||[]) {
      const source=JSON.stringify(edge.source),to=JSON.stringify(edge.target);
      if (!w.edges.has(source)) w.edges.set(source,[]);
      const list=w.edges.get(source);
      if (!list.some(old=>old.relation===edge.relation&&old.to===to))
        list.push({...edge,to});
    }
    w.loaded.add(k);
    w.moreNeighbors ||= new Map();
    if(data.page?.has_more)w.moreNeighbors.set(k,data.page.next_offset);
    else w.moreNeighbors.delete(k);
    w.neighborWarning=data.outcome==='incomplete'&&!data.page?.has_more?(data.reason||'Neighbor results are incomplete.'):'';
    if (work===w){graph();reader();}
  } catch (e) {
    w.loadError=e.message;
    if (work===w) graph();
  } finally {
    w.loading.delete(k);
  }
}
async function loadMoreNeighbors(w,k,action){
  const offset=w.moreNeighbors?.get(k);if(offset==null)return;
  action.disabled=true;
  const row=w.records.get(k);
  try{
    const {data}=await call('graph_neighbors',{kb:row.kb,kind:row.kind,id:row.id,
      ...(row.revision!=null?{rev:row.revision}:{}),direction:'both',limit:120,offset});
    for(const neighbor of data.neighbors||[])w.records.set(key(neighbor),neighbor);
    for(const edge of data.links||[]){const source=JSON.stringify(edge.source),to=JSON.stringify(edge.target);
      if(!w.edges.has(source))w.edges.set(source,[]);
      const list=w.edges.get(source);
      if(!list.some(old=>old.relation===edge.relation&&old.to===to))list.push({...edge,to});}
    if(data.page?.has_more)w.moreNeighbors.set(k,data.page.next_offset);else w.moreNeighbors.delete(k);
    w.neighborWarning=data.outcome==='incomplete'&&!data.page?.has_more?(data.reason||'Neighbor results are incomplete.'):'';
    if(work===w){graph();reader();}
  }catch(error){w.neighborWarning=error.message;if(work===w){graph();reader();}}
  finally{action.disabled=false;}
}
function highlightedSnippet(text,term){
  const snippet=String(text).replace(/\s+/g,' ').slice(0,320),container=el('span','result-snippet');
  const tokens=[...new Set(String(term||'').trim().split(/\s+/).filter(Boolean))].sort((a,b)=>b.length-a.length);
  if(!tokens.length){container.textContent=snippet;return container;}
  const expression=new RegExp(tokens.map(token=>token.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'ig');
  let start=0,match;
  while((match=expression.exec(snippet))){container.append(document.createTextNode(snippet.slice(start,match.index)),el('mark','',match[0]));start=expression.lastIndex;}
  container.append(document.createTextNode(snippet.slice(start)));
  return container;
}
function mediaSearchPreview(row){
  const record=row.record||{},mime=(record.mime_type||'').split(';',1)[0].toLowerCase();
  if(!record.local_path)return null;
  const uri='/media?'+new URLSearchParams({kb:row.kb,id:row.id});
  if(mime.startsWith('image/')){
    const image=el('img','result-image');image.src=uri;image.alt=record.title||'Search result image';
    image.loading='lazy';image.decoding='async';image.onerror=()=>image.replaceWith(sub('Local image preview unavailable. Open the graph result for provenance.'));return image;
  }
  if(mime==='application/pdf'){
    const frame=el('iframe','result-document');frame.title=(record.title||'Search result document')+' preview';
    frame.loading='lazy';frame.src=uri+'#page='+(Number(record.locator?.page_number)||1);return frame;
  }
  return null;
}
function render() {
  const w = work;
  const {data,records,focus,root} = w;
  const back = button('← Back',() => {
    Object.assign(w,w.trail.pop());
    w.edge = null;
    render();
    $('reader').scrollTop = w.readTop;
    $('results').scrollTop = w.listTop;
  });
  back.disabled = !w.trail.length;
  const request = button(w.from ? 'Return to request' : 'Inspect request',() => {
    if (w.from) {
      const f = filters.get((purple?'mcp':'user')+w.from);
      if (f) f.selected = w.id;
      route(w.from === 1?'live':'history');
    } else route('history',false,w.id);
  });
  const controls = line(back,request);
  if (!purple) controls.append(button('Examples',()=>route('home')));
  if (w.fromBrowse) controls.prepend(button('Return to browse',()=>route('browse')));
  if (state().previous) controls.append(button('Restore search',() => {
    state().work=state().previous;state().previous=null;route('records');
  }));
  const head = w.name || titleOf(w.args);
  const path = w.from ? (w.from===1?'Live':'History')+' / '+(purple?'MCP call':'My request')+' / Original reply' :
    w.fromBrowse?'Browse / '+words(w.args.kb):w.name?'Example':'Search · '+words(w.args.mode||'auto');
  $('context').replaceChildren(label(path),bar(el('h2','',head),controls),
    line(pill(data.outcome),sub(countText(data.matches.length,'match','matches')+' · '+countText(data.linked.length,'linked record')),
      ...data.sources.map(sourceSummary)));
  if (data.outcome !== 'complete') $('context').append(warn('Incomplete reply. Available records remain below.'));
  const gaps = data.links.filter(e => e.outcome !== 'resolved');
  if (gaps.length) $('context').append(warn(gaps.length+' unresolved links. Inspect the originating record.'));
  if (w.from) $('context').append(sub('Original request · '+w.context));
  if (data.requested) $('context').append(sub('Requested · '+(data.requested.map(words).join(', ')||'All local sources')+
    '   /   Selected · '+data.selected.map(words).join(', ')));
  $('context').append(technical({arguments:w.args,sources:data.sources,gaps}));
  const list = $('results'), top = list.scrollTop;
  list.parentElement.classList.toggle('wide',!!w.wide);
  list.replaceChildren(h('Matches'));
  if (!data.matches.length) list.append(sub(data.outcome === 'complete' ? 'No matches in this reply.' : 'This reply returned no records.'));
  const entries=[...records],matchEntries=entries.slice(0,data.matches.length),linkedEntries=entries.slice(data.matches.length);
  for (const [k,row] of matchEntries) {
      const card=el('article','search-result'+(focus===k?' active':''));
      const b=button('',()=>choose(k,k!==root&&!w.positions.has(k)),'row search-result-open');
      b.append(el('strong','',highlightedSnippet(title(row),w.args.term)),
        sub((k===root?'Origin · ':'')+(w.extra.has(k)?'Later read · ':'')+words(row.kind)+' · '+words(row.kb)));
      if(row.kind==='passage'&&row.record.locator)b.append(sub(row.record.locator.replace(/^#\/texts\/\d+ /,'')));
      if(row.kind==='discovery'&&row.record.locator)b.append(sub(row.record.locator));
      if(row.revision!=null)b.append(sub('Revision '+row.revision));
      const annotationLine=annotationPreview(row.record);if(annotationLine)b.append(annotationLine);
      const previewText=[row.record.summary,row.record.goal,row.record.statement_text,row.record.citation?.statement_text,
        row.record.content,row.record.excerpt,row.record.wikitext,row.record.title,row.record.caption].find(s=>typeof s==='string'&&s.trim());
      if(previewText)b.append(highlightedSnippet(previewText,w.args.term));
      if(row.kind==='media'){
        const preview=mediaSearchPreview(row);if(preview)card.append(preview);
      }
      if(row.bm25!=null)b.append(sub('BM25 · '+Number(row.bm25).toFixed(3)));
      if(row.semantic_score!=null)b.append(sub('Semantic score · '+Number(row.semantic_score).toFixed(3)));
      if(row.hybrid_score!=null)b.append(sub('Hybrid score · '+Number(row.hybrid_score).toFixed(5)));
      if(row.rank_score!=null)b.append(sub('Fused rank · '+Number(row.rank_score).toFixed(5)));
      const explanation=row.match_explanation;
      if(explanation){
        const details=el('details','match-explanation',el('summary','','How this matched'));
        details.append(sub('Mode · '+words(explanation.mode||w.args.mode||'auto')));
        if(explanation.method)details.append(sub('Method · '+explanation.method));
        if(explanation.matched_fields?.length)details.append(sub('Matched fields · '+explanation.matched_fields.map(words).join(', ')));
        if(explanation.source_rank!=null)details.append(sub('Source rank · '+explanation.source_rank));
        card.append(details);
      }
      card.append(b,button('Open graph',()=>choose(k,k!==root&&!w.positions.has(k)),'graph-launch'));
      list.append(card);
  }
  if(linkedEntries.length){
    const linked=el('details','linked-result-group',el('summary','','Linked records · '+linkedEntries.length));
    const fill=()=>{if(linked.dataset.loaded)return;linked.dataset.loaded='true';
      linked.append(...linkedEntries.map(([k,row])=>{const b=button(title(row),()=>choose(k),'row');
        b.append(sub(words(row.kind)+' · '+words(row.kb)),sub('Record ID · '+row.id));return b;}));};
    linked.ontoggle=()=>{if(linked.open)fill();};
    if(linkedEntries.length<=40)fill();
    list.append(linked);
  }
  const pagination=searchPagination(data,w.searchTrail||[]);if(pagination)list.append(pagination);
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
  const w = work, panel = $('relationships');
  const allOut = k => (w.edges.get(k)||[]).filter(e => !w.proofOnly || premise(e));
  const kindOptions=[...new Set([...w.records.values()].map(row=>row.kind))].sort();
  const relationOptions=[...new Set([...w.edges.values()].flat().map(edge=>edge.relation))].sort();
  const included=(set,value)=>set===null||set.has(value);
  const out = k => allOut(k).filter(e=>included(w.filters.relations,e.relation)
    && included(w.filters.kinds,w.records.get(e.to)?.kind));
  const adjacency=new Map();
  const appendNeighbor=(node,item)=>{if(!adjacency.has(node))adjacency.set(node,[]);adjacency.get(node).push(item);};
  for(const [source,edges] of w.edges) for(const edge of edges){
    if(!included(w.filters.relations,edge.relation)||(w.proofOnly&&!premise(edge))
        ||!included(w.filters.kinds,w.records.get(edge.to)?.kind)
        ||!included(w.filters.kinds,w.records.get(source)?.kind))continue;
    appendNeighbor(source,{edge,other:edge.to});appendNeighbor(edge.to,{edge,other:source});
  }
  const incident = k => adjacency.get(k)||[];
  const visible = new Map([[w.root,0]]);
  let deeper = false;
  for (const [key,d] of visible) {
    const children = incident(key).filter(item => item.other && !visible.has(item.other));
    if (w.collapsed.has(key)) continue;
    if (d >= w.depth && !w.expanded.has(key)) {
      if (children.length) deeper = true;
      continue;
    }
    for (const item of children) visible.set(item.other,d+1);
  }
  const visibleEdges=new Map();
  for (const [source,edges] of w.edges) for (const edge of edges)
    if (visible.has(source)&&visible.has(edge.to)&&included(w.filters.relations,edge.relation)
        && (w.proofOnly ? premise(edge) : true))
      visibleEdges.set(JSON.stringify([source,edge.relation,edge.to]),[source,edge]);
  const dense=visible.size>120||visibleEdges.size>260;
  const svg = (tag,attrs={}) => {
    const n = document.createElementNS('http://www.w3.org/2000/svg',tag);
    for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
    return n;
  };
  let map,scene,canvas,context;
  if(dense){canvas=document.createElement('canvas');canvas.width=1320;canvas.height=940;
    canvas.setAttribute('aria-label','Dense record graph. Use arrow keys to select nodes and Enter to expand.');canvas.tabIndex=0;
    canvas.setAttribute('role','img');map=canvas;context=canvas.getContext('2d');}
  else{map=svg('svg',{viewBox:'0 0 660 470','aria-label':'Record neighborhood'});scene=svg('g');
    const defs=svg('defs'),arrow=svg('marker',{id:'direction',viewBox:'0 0 10 10',
      refX:9,refY:5,markerWidth:7,markerHeight:7,orient:'auto'});
    arrow.append(svg('path',{d:'M0 0 L10 5 L0 10Z',fill:'#64748b'}));
    defs.append(arrow);map.append(defs,scene);}
  const viewport = el('div','',map);
  viewport.id = 'graph';
  if(dense)viewport.classList.add('dense-graph');
  const points = w.positions;
  if (!points.has(w.root)) points.set(w.root,{x:0,y:0});
  // Persist positions across branch changes. A new ring never moves the previous one.
  for (const d of new Set(visible.values())) {
    const layer = [...visible].filter(([k,n])=>n===d && !points.has(k));
    layer.forEach(([key],i) => {
      const angle = layer.length===2 ? (d===1?[-2.6,-.54]:[2.68,.46])[i] :
        -Math.PI/2 + (i*2*Math.PI/layer.length);
      let radius = Math.max(145+65*d,layer.length*148/(2*Math.PI));
      const point = () => ({x:Math.cos(angle)*radius,y:Math.sin(angle)*radius});
      // Spread small adjacent levels into different sectors so arrows remain readable.
      const sectors = [[],[[-219,-126],[90,-162]],[[248,-16],[66,151]],[[-204,120]]];
      const slot = layer.length<=2 && sectors[d]?.[i];
      let p = slot ? {x:slot[0],y:slot[1]} : point();
      while (layer.length<120 && [...points.values()].some(o=>Math.hypot(o.x-p.x,o.y-p.y)<130)) {
        radius+=145;
        p=point();
      }
      points.set(key,p);
    });
  }
  function move(dx=0,dy=0,scale=1) {
    const c = w.camera;
    c.x+=dx;c.y+=dy;c.z=Math.max(.06,Math.min(4,c.z*scale));
    if(dense){drawCanvas();}
    else scene.setAttribute('transform','translate('+(330+c.x)+' '+(220+c.y)+') scale('+c.z+')');
    map.dataset.camera = JSON.stringify(c);
  }
  function center() {
    const ps = [...visible.keys()].map(k=>points.get(k));
    const x = ps.map(p=>p.x), y = ps.map(p=>p.y);
    const z = Math.min(1.12,630/(Math.max(...x)-Math.min(...x)+170),445/(Math.max(...y)-Math.min(...y)+128));
    w.camera = {ready:true,x:-z*(Math.max(...x)+Math.min(...x))/2,y:-z*(Math.max(...y)+Math.min(...y))/2,z};
    move();
  }
  let drag;
  map.onpointerdown = e => {
    if (e.target.closest('[role=button]')) return;
    map.setPointerCapture(e.pointerId);
    drag = [e.clientX,e.clientY];
  };
  map.onpointermove = e => {
    if (!drag) return;
    const ratio = 660/map.getBoundingClientRect().width;
    move((e.clientX-drag[0])*ratio,(e.clientY-drag[1])*ratio);
    drag=[e.clientX,e.clientY];
  };
  map.onpointerup = map.onpointercancel = map.onlostpointercapture = () => {drag=null;};
  map.onwheel = e => {e.preventDefault();move(0,0,e.deltaY<0?1.15:1/1.15);};
  function drawCanvas(){
    if(!context)return;
    context.setTransform(2,0,0,2,0,0);context.clearRect(0,0,660,470);
    context.save();context.translate(330+w.camera.x,220+w.camera.y);context.scale(w.camera.z,w.camera.z);
    context.strokeStyle='#64748b';context.fillStyle='#182b43';context.lineWidth=2;
    for(const [source,edge] of visibleEdges.values()){
      const a=points.get(source),b=points.get(edge.to);if(!a||!b)continue;
      const dx=b.x-a.x,dy=b.y-a.y,len=Math.hypot(dx,dy)||1,ux=dx/len,uy=dy/len;
      context.beginPath();context.moveTo(a.x+ux*28,a.y+uy*28);context.lineTo(b.x-ux*31,b.y-uy*31);context.stroke();
      context.beginPath();context.moveTo(b.x-ux*25,b.y-uy*31);context.lineTo(b.x-ux*39-uy*5,b.y-uy*39+ux*5);
      context.lineTo(b.x-ux*39+uy*5,b.y-uy*39-ux*5);context.closePath();context.fill();
    }
    for(const k of visible.keys()){
      const p=points.get(k),row=w.records.get(k);if(!p)continue;
      context.beginPath();context.arc(p.x,p.y,25,0,2*Math.PI);
      context.fillStyle=k===w.focus?'#bc521c':'#168c83';context.fill();
      if(k===w.root){context.beginPath();context.arc(p.x,p.y,32,0,2*Math.PI);context.strokeStyle='#168c83';context.lineWidth=3;context.stroke();}
      context.fillStyle='#fff';context.font='700 18px system-ui';context.textAlign='center';
      context.fillText(row?words(row.kind)[0]:'?',p.x,p.y+6);
      if(k===w.root||k===w.focus){context.fillStyle='#182b43';context.font='600 12px system-ui';
        context.fillText((row?title(row):'Unavailable target').slice(0,36),p.x,p.y+45);}
    }
    context.restore();
  }
  if(dense){
    map.onclick=e=>{const rect=map.getBoundingClientRect();const x=(e.clientX-rect.left)*660/rect.width;
      const y=(e.clientY-rect.top)*470/rect.height;const world={x:(x-330-w.camera.x)/w.camera.z,y:(y-220-w.camera.y)/w.camera.z};
      let nearest=null,distance=Infinity;for(const k of visible.keys()){const p=points.get(k),d=Math.hypot(p.x-world.x,p.y-world.y);if(d<distance){nearest=k;distance=d;}}
      // Dense nodes shrink below one CSS pixel at fit scale. Keep a hit radius below the 148-unit ring spacing.
      if(nearest&&distance<50)selectNode(w,nearest);else{
        let edgeHit=null,best=10;for(const [source,edge] of visibleEdges.values()){
          const a=points.get(source),b=points.get(edge.to);if(!a||!b)continue;
          const dx=b.x-a.x,dy=b.y-a.y,l2=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((world.x-a.x)*dx+(world.y-a.y)*dy)/l2));
          const d=Math.hypot(world.x-(a.x+t*dx),world.y-(a.y+t*dy));if(d<best){best=d;edgeHit=[source,edge];}}
        if(edgeHit)inspect(...edgeHit);
      }};
    map.onkeydown=e=>{const keys=[...visible.keys()],index=keys.indexOf(w.focus);let next=index;
      if(e.key==='ArrowRight'||e.key==='ArrowDown')next=(index+1)%keys.length;
      else if(e.key==='ArrowLeft'||e.key==='ArrowUp')next=(index-1+keys.length)%keys.length;
      else if(e.key==='Enter'){e.preventDefault();expandNode(w,w.focus);return;}else return;
      e.preventDefault();selectNode(w,keys[next]);};
  }
  function target(name,cls,fn) {
    const g = svg('g',{role:'button',tabindex:0,'aria-label':name,class:cls});
    g.onclick = fn;
    g.onkeydown = e => {if (['Enter',' '].includes(e.key)) {e.preventDefault();fn();}};
    return g;
  }
  function textAt(x,y,content,cls='') {
    const t = svg('text',{x,y,class:cls,'text-anchor':'middle'});
    t.textContent = content;
    return t;
  }
  const edgeLabels = [];
  const occupied=[...visible.keys()].flatMap(k=>{
    const {x,y}=points.get(k);
    return [[x,y,35,35],[x,y+54,83,16]];
  });
  function placeLabel(p,dx,dy) {
    for(const offset of [0,-20,20,-38,38,-58,58]) {
      for(const t of [.5,.4,.6,.3,.7]) {
        const x=p.x+dx*t+(Math.abs(dx)<Math.abs(dy)?offset:0);
        const y=p.y+dy*t+(Math.abs(dx)>=Math.abs(dy)?offset:0);
        if(occupied.every(([u,v,a,b])=>Math.abs(u-x)>a+57 || Math.abs(v-y)>b+15)) {
          occupied.push([x,y,55,13]);
          return [x,y];
        }
      }
    }
    return [p.x+dx/2,p.y+dy/2];
  }
  const edgeInfo = el('div','edge-info');
  function inspect(source,e) {
    w.edge = [source,e];
    const from = w.records.get(source), to = w.records.get(e.to);
    edgeInfo.replaceChildren(label(premise(e)?'Stored premise':'Stored relationship'),
      button(words(from.kb)+' · '+title(from),()=>choose(source),'row'),el('strong','',relation(e)+' →'),
      to ? button(words(to.kb)+' · '+title(to),()=>choose(e.to),'row') : warn(e.reason||'Target unavailable'));
    if (to && w.extra.has(e.to)) edgeInfo.append(sub('Later exact read'));
    if (!to && e.target?.[0] && ['resource','statement','passage','fact','media'].includes(e.target[1]))
      edgeInfo.append(button('Read exact target',ev=>exact(w,e,ev.currentTarget)));
    edgeInfo.append(technical({source:source.startsWith('[')?JSON.parse(source):source,target:e.target,relation:e.relation}));
    if (edgeInfo.isConnected) edgeInfo.scrollIntoView({block:'nearest'});
  }
  for (const [key,e] of visibleEdges.values()) {
      const p=points.get(key);
      if (!e.to || key===e.to) continue;
      const q=points.get(e.to), dx=q.x-p.x, dy=q.y-p.y, len=Math.hypot(dx,dy);
      if(dense) continue;
      const g = target(relation(e),'graph-edge',()=>inspect(key,e));
      g.append(svg('line',{x1:p.x+dx*33/len,y1:p.y+dy*33/len,
        x2:q.x-dx*34/len,y2:q.y-dy*34/len,'marker-end':'url(#direction)'}));
      scene.append(g);
      if (!dense) {
        const note=target(relation(e)+' · inspect endpoints','edge-label',()=>inspect(key,e));
        const [x,y]=placeLabel(p,dx,dy);
        const name = relation(e);
        note.append(svg('rect',{x:x-55,y:y-13,width:110,height:26,rx:8}),
          textAt(x,y+4,name.length>17?name.slice(0,16)+'…':name));
        const prominent=key===w.focus || e.to===w.focus;
        if (visible.size>7 && !prominent) {
          note.classList.add('secondary');
          const reveal=()=>note.classList.remove('secondary');
          g.onmouseenter=g.onfocus=note.onfocus=reveal;
          g.onmouseleave=g.onblur=note.onblur=()=>note.classList.add('secondary');
        }
        edgeLabels.push(note);
      }
  }
  if(!dense)scene.append(...edgeLabels);
  for (const [k] of visible) {
    if(dense)break;
    const row=w.records.get(k), p=points.get(k);
    const name=row?title(row):'Unavailable target';
    const g=target(name,'node'+(k===w.focus?' selected':'')+(k===w.root?' origin':'')+(!row?' missing':''),
      ()=>{if(row) choose(k);else for(const [s,edges] of w.edges) for(const e of edges) if(e.to===k) inspect(s,e);});
    g.setAttribute('transform','translate('+p.x+' '+p.y+')');
    if(k===w.root) g.append(svg('circle',{r:33,class:'ring'}));
    g.append(svg('circle',{r:26}),textAt(0,6,row ? words(row.kind)[0] : '?','symbol'));
    const caption=row?.kind==='passage' && row.record.locator ? row.record.locator.replace(/^#\/texts\/\d+ /,'') : name;
    const clean = caption.replace(/\s+/g,' ');
    const first = clean.slice(0,21).replace(/\s+\S*$/,'') || clean.slice(0,21);
    const rest = clean.slice(first.length).trim();
    if (!dense || k===w.focus || k===w.root) g.append(textAt(0,49,first),textAt(0,65,rest.length>20?rest.slice(0,19)+'…':rest));
    if(row) {
      g.onmouseenter=()=>{if(k!==w.focus){w.hoverTop=$('reader').scrollTop;reader(k);}};
      g.onmouseleave=()=>{if(k!==w.focus){reader();$('reader').scrollTop=w.hoverTop;}};
    }
    scene.append(g);
  }
  if(dense)drawCanvas();
  const minus=button('−',()=>{w.depth--;graph();});
  const plus=button('+',()=>{w.depth++;graph();});
  minus.disabled=w.depth<=1;plus.disabled=w.depth>=3||!deeper;
  minus.setAttribute('aria-label','Decrease depth');plus.setAttribute('aria-label','Increase depth');
  const tools=line(button('Center viewport',center),button('Zoom in',()=>move(0,0,1.25)),button('Zoom out',()=>move(0,0,.8)));
  for(const [name,dx,dy] of [['←',-45,0],['→',45,0],['↑',0,-45],['↓',0,45]]) {
    const b=button(name,()=>move(dx,dy));b.setAttribute('aria-label','Pan '+name);tools.append(b);
  }
  const wide = button(w.wide?'Restore panels':'Enlarge graph',()=>{
    w.wide=!w.wide;
    graph();
  });
  tools.prepend(wide);
  panel.parentElement.classList.toggle('wide',!!w.wide);
  const filterBox=el('details','graph-filters',el('summary','','Filter node and edge types'));
  const kindField=el('fieldset','',el('legend','','Node types'));
  for(const kind of kindOptions){const labelNode=el('label','graph-filter');const input=el('input','');input.type='checkbox';
    input.value=kind;input.checked=w.filters.kinds===null||w.filters.kinds.has(kind);input.onchange=()=>{
      const checked=new Set([...kindField.querySelectorAll('input:checked')].map(control=>control.value));
      w.filters.kinds=checked.size===kindOptions.length?null:checked;graph();};
    labelNode.append(input,document.createTextNode(words(kind)));kindField.append(labelNode);}
  const relationField=el('fieldset','',el('legend','','Relationships'));
  for(const name of relationOptions){const labelNode=el('label','graph-filter');const input=el('input','');input.type='checkbox';input.value=name;
    input.checked=w.filters.relations===null||w.filters.relations.has(name);input.onchange=()=>{
      const checked=new Set([...relationField.querySelectorAll('input:checked')].map(control=>control.value));
      w.filters.relations=checked.size===relationOptions.length?null:checked;graph();};
    labelNode.append(input,document.createTextNode(relation(name)));relationField.append(labelNode);}
  filterBox.append(kindField,relationField);
  w.visibleNodes=[...visible.keys()];
  if(dense){const nodeSearch=el('input','');nodeSearch.type='search';nodeSearch.placeholder='Find a graph node';
    nodeSearch.setAttribute('aria-label','Find a graph node');nodeSearch.value=w.nodeSearch||'';
    const nodeResults=el('div','graph-node-results');
    const updateNodeResults=()=>{w.nodeSearch=nodeSearch.value;const term=w.nodeSearch.toLocaleLowerCase();
      const matches=w.visibleNodes.filter(k=>title(w.records.get(k)||{record:{title:'Unavailable target'}}).toLocaleLowerCase().includes(term)).slice(0,40);
      nodeResults.replaceChildren(...matches.map(k=>button(title(w.records.get(k)||{record:{title:'Unavailable target'}}),()=>choose(k),'row')));};
    nodeSearch.oninput=updateNodeResults;updateNodeResults();
    const nodeList=el('details','graph-node-list',el('summary','','Search visible graph nodes'),nodeSearch,nodeResults);
    filterBox.append(nodeList);}
  const panelHead=bar(h(w.proofOnly?'Stored premises':'Record relationships'),
    el('div','controls',minus,el('strong','','Depth '+w.depth),plus),
    sub('Origin · '+title(w.records.get(w.root))));
  const sourceSelect=el('select','');sourceSelect.setAttribute('aria-label','Random origin source');
  sourceSelect.add(new Option('All local sources',''));
  for(const entry of available.filter(item=>item.layers?.length)) sourceSelect.add(new Option(words(entry.kb),entry.kb));
  const kindSelect=el('select','');kindSelect.setAttribute('aria-label','Random origin node type');
  kindSelect.add(new Option('All node types',''));
  for(const [kind,name] of [['statement','Statements'],['passage','Passages'],['fact','Facts'],['resource','Resources']])
    kindSelect.add(new Option(name,kind));
  const subjectInput=el('input','');subjectInput.placeholder='Subject ID';subjectInput.setAttribute('aria-label','Random origin subject ID');
  const randomButton=button('Random origin',()=>randomOrigin(w,sourceSelect.value,subjectInput.value,kindSelect.value));
  w.randomButton=randomButton;
  panel.replaceChildren(panelHead,sub('Arrow direction: source → target. Select any node to add its incoming and outgoing neighbors.'),
    line(sourceSelect,kindSelect,subjectInput,randomButton),filterBox,tools,viewport,
    sub('◎ Origin   ● Selection   → '+(w.proofOnly?'Ordered premise':'Stored link')+' · Drag to pan'),edgeInfo);
  if (!w.camera.ready) {
    w.camera = {ready:true,x:0,y:0,z:.94};
    if (visible.size>5) center();
  }
  move();
  if (w.edge) inspect(...w.edge);
  const actions=line();
  if ((w.edges.get(w.root)||[]).some(premise)) actions.append(button(w.proofOnly?'Show all links':'Show premises only',()=>{
    w.proofOnly=!w.proofOnly;w.positions.clear();w.camera.ready=false;graph();
  }));
  if(w.focus!==w.root) actions.append(button('Open as origin',()=>choose(w.focus,true)));
  const hasHidden=incident(w.focus).some(item=>!visible.has(item.other));
  const hasVisibleChild=incident(w.focus).some(item=>visible.has(item.other)
    && visible.get(item.other)===visible.get(w.focus)+1);
  if(hasHidden||hasVisibleChild||w.collapsed.has(w.focus)) actions.append(button(
    w.collapsed.has(w.focus)?'Expand branch':w.expanded.has(w.focus)||hasVisibleChild?'Collapse branch':'Expand branch',()=>{
      if(w.collapsed.has(w.focus)){w.collapsed.delete(w.focus);w.expanded.add(w.focus);graph();}
      else if(w.expanded.has(w.focus)||hasVisibleChild){w.collapsed.add(w.focus);w.expanded.delete(w.focus);graph();}
      else expandNode(w,w.focus);
    }));
  if(w.loading?.has(w.focus)) actions.append(sub('Loading incoming and outgoing neighbors…'));
  if(w.loadError) actions.append(warn(w.loadError));
  panel.append(actions,h('Selected record'),el('strong','',title(w.records.get(w.focus))));
  const connected=[];
  for (const [source,links] of w.edges) for (const e of links) {
    if (source!==w.focus && e.to!==w.focus) continue;
    const outgoing=source===w.focus, key=outgoing?e.to:source, row=w.records.get(key);
    const pair = el('div','pair',button((outgoing?'→ ':'← ')+relation(e),()=>inspect(source,e),'edge-action'));
    if (row) pair.append(button(title(row).slice(0,100),()=>choose(key),'row'));
    else {
      pair.append(warn(e.reason||'Target unavailable'));
      if (e.target?.[0] && ['resource','statement','passage','fact','media'].includes(e.target[1]))
        pair.append(button('Read exact target',ev=>exact(w,e,ev.currentTarget)));
    }
    connected.push({outgoing,pair});
  }
  const incoming=connected.filter(item=>!item.outgoing).map(item=>item.pair);
  const outgoing=connected.filter(item=>item.outgoing).map(item=>item.pair);
  if(incoming.length)panel.append(h('Incoming records'),...incoming);
  if(outgoing.length)panel.append(h('Outgoing records'),...outgoing);
  if(!connected.length)panel.append(sub('No connected records in this reply.'));
}

async function exact(w,edge,b) {
  const [kb,kind,id,rev] = edge.target;
  b.disabled = true;
  try {
    if (kind==='fact') {
      const {data,id:later}=await call('open_record',{kb,id,kind});
      for(const row of [...data.matches,...data.linked]) {
        if(w.records.has(key(row))) continue;
        w.records.set(key(row),row);
        w.extra.set(key(row),later);
      }
      for (const link of data.links) {
        const source=JSON.stringify(link.source);
        if(!w.extra.has(source)) continue;
        if(!w.edges.has(source)) w.edges.set(source,[]);
        w.edges.get(source).push({...link,to:JSON.stringify(link.target)});
      }
      if (work===w) choose(edge.to);
      return;
    }
    if (kind==='media') {
      const response=await call('media_record',{kb,id});
      w.records.set(edge.to,{kb,kind,id,revision:rev,record:response.data.result});
      w.extra.set(edge.to,response.id);
      if(work===w) choose(edge.to);
      return;
    }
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

function proofTrace(data,later=false) {
  const result = el('div','trace',h(later?'Stored proof · separate read':'Stored proof · original reply'));
  const steps = new Map();
  if (data.derivations?.length) {
    data.derivations.forEach((item,i)=>result.append(el('details','',el('summary','','Derivation '+(i+1)),proofTrace(item,later))));
    return result;
  }
  for (const step of data.steps) {
    const text = triple(step.triple,step.object_kind);
    const rule = step.rule;
    const heading=el('strong','',text);
    heading.tabIndex=-1;
    steps.set(step.fact_id,heading);
    result.append(heading,sub(rule ?
      (rule.id==='owl2rl:scm-sco'?'Subclass transitivity':'Inference rule')+' · version '+rule.version :
      words(step.origin)));
    const list = el('ol');
    for (const id of step.premises) {
      const part = data.steps.find(x => x.fact_id === id);
      list.append(el('li','',part?button(triple(part.triple,part.object_kind),()=>{
        steps.get(id).focus();steps.get(id).scrollIntoView({block:'nearest'});
      },'row'):'Premise unavailable'));
    }
    result.append(list);
  }
  for (const c of data.citations || []) result.append(cite(c));
  result.append(technical(data));
  return result;
}

function safeMediaLink(value){
  try{
    const url=new URL(value);const host=url.hostname.toLowerCase();
    if(url.protocol!=='https:'||url.username||url.password||host==='localhost'||host.endsWith('.local')||
       host.endsWith('.localhost')||/^\[[0-9a-f:.]+\]$/i.test(host)||/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return null;
    return url.href;
  }catch{return null;}
}
function mediaPreview(row){
  const r=row.record,box=el('section','media-preview');
  const local=r.local_path?'/media?'+new URLSearchParams({kb:row.kb,id:row.id}):null;
  const source=safeMediaLink(r.media_uri),canonical=safeMediaLink(r.canonical_uri),page=safeMediaLink(r.source_page_uri);
  const segments=r.segments||[];
  if(canonical){const link=el('a','','Open pinned source record ↗');link.href=canonical;link.target='_blank';link.rel='noopener noreferrer';box.append(link);}
  if(page&&page!==canonical){const link=el('a','','Open source page ↗');link.href=page;link.target='_blank';link.rel='noopener noreferrer';box.append(link);}
  if(source){const link=el('a','','Open source media ↗');link.href=source;link.target='_blank';link.rel='noopener noreferrer';box.append(link);}
  if(!r.license_name&&!r.license_uri)box.append(warn('License metadata is not recorded.'));
  if(!r.attribution)box.append(warn('Creator attribution is not recorded.'));
  if(r.local_path&&!local){box.append(warn('Local preview unavailable because this record has no accessible media root.'));}
  else if(local){
    const mime=(r.mime_type||'').split(';',1)[0].toLowerCase();
    if(mime.startsWith('image/')){
      const frame=el('div','media-image-frame'),image=el('img','media-image');image.src=local;image.alt=r.title||'Referenced image';
      image.onerror=()=>{if(!box.querySelector('.warning'))box.append(warn('Local media is missing or the configured media root cannot read it. Restore the named file under the media root.'));};
      frame.append(image);
      const region=segments.find(s=>s.region)?.region;
      if(region){const overlay=el('span','media-region');overlay.style.left=(100*region.x/region.frame_width)+'%';
        overlay.style.top=(100*region.y/region.frame_height)+'%';overlay.style.width=(100*region.width/region.frame_width)+'%';
        overlay.style.height=(100*region.height/region.frame_height)+'%';frame.append(overlay);}
      const zoom=button('Zoom image',()=>frame.classList.toggle('zoomed'));box.append(frame,zoom);
      const figures=segments.filter(s=>s.segment_type==='figure'||s.segment_type==='page');
      if(figures.length)box.append(h('Figure and page locators'),...figures.map(s=>el('div','media-metadata',
        sub([s.page_number?'Page '+s.page_number:null,s.source_locator].filter(Boolean).join(' · ')),el('span','',s.text))));
    }else if(mime==='application/pdf'){
      const pages=[...new Set([...segments.map(s=>s.page_number),r.locator?.page_number].filter(Number.isInteger))].sort((a,b)=>a-b);
      const initial=Number(r.locator?.page_number)||pages[0]||1,frame=el('iframe','media-pdf');
      frame.title=r.title+' page preview';frame.src=local+'#page='+initial;box.append(frame);
      if(pages.length)box.append(el('div','media-pages',...pages.map(page=>{
        const refs=segments.filter(s=>s.page_number===page&&['figure','page'].includes(s.segment_type));
        const caption=refs.map(s=>s.text).join(' · ');
        const control=button('PDF page '+page+(caption?' · '+caption.slice(0,70):''),()=>{frame.src=local+'#page='+page;});
        control.title=refs.map(s=>[s.source_locator,s.text,s.region?JSON.stringify(s.region):null].filter(Boolean).join(' · ')).join('\n');
        return control;})));
    }else if(mime.startsWith('audio/')||mime.startsWith('video/')){
      const player=el(mime.startsWith('audio/')?'audio':'video','media-player');player.controls=true;player.preload='metadata';
      player.onerror=()=>{if(!box.querySelector('.warning'))box.append(warn('Local media is missing or its codec is unavailable. Restore the named file or use the pinned source link.'));};
      const file=el('source');file.src=local;file.type=mime;player.append(file);box.append(player);
      for(const segment of segments.filter(s=>s.segment_type==='chapter'||s.segment_type==='transcript'||s.segment_type==='caption')){
        const jump=button((segment.start_ms!=null?timecode(segment.start_ms)+' · ':'')+segment.text,()=>{
          if(segment.start_ms!=null)player.currentTime=segment.start_ms/1000;
          if(segment.segment_type==='chapter')player.play().catch(()=>{});
        },'media-segment');
        if(segment.language)jump.title='Language '+segment.language;
        box.append(jump);
      }
    }else box.append(sub('This local media format has metadata and source links but no inline preview.'));
  }else if(!source) box.append(warn('Media file is missing. Restore the named local file under the configured media root or open the pinned source record.'));
  for(const [name,value] of [['Provider record',r.provider+' · '+r.record_id+' · '+r.revision],['Observed',r.observed_at],
      ['Creator',r.creator],['Attribution',r.attribution],['License',r.license_name],['License URI',r.license_uri],['Language',r.language]]){
    if(!value)continue;
    if(name==='License URI'&&safeMediaLink(value)){const link=el('a','',value);link.href=safeMediaLink(value);link.target='_blank';link.rel='noopener noreferrer';box.append(label(name),link);}
    else box.append(el('div','media-metadata',label(name),el('span','',value)));
  }
  return box;
}
function timecode(milliseconds){const total=Math.floor(milliseconds/1000),hours=Math.floor(total/3600),minutes=Math.floor(total%3600/60),seconds=total%60;
  return hours?`${hours}:${String(minutes).padStart(2,'0')}:${String(seconds).padStart(2,'0')}`:`${minutes}:${String(seconds).padStart(2,'0')}`;}

async function readDiscovery(row,action) {
  action.disabled=true;
  try {
    const r=row.record;
    const args={kb:row.kb,source_id:r.source_id,limit:1000};
    if(r.edition_id)args.edition_id=r.edition_id;
    if(r.page_number!=null)args.page=r.page_number;
    const {data}=await call('discovery_record',args);
    const sourceDiscovery=data.result||data;
    const exact=sourceDiscovery.records?.find(record=>record.discovery_id===row.id);
    row.record={...r,...(exact||{}),source_discovery:sourceDiscovery};
    if(exact&&work?.records.has(key(row)))work.records.set(key(row),row);
    if(work?.records.has(key(row))&&work.focus===key(row))reader();
  } catch(error) {
    action.after(warn('Cannot read source discovery · '+error.message));
  } finally {action.disabled=false;}
}

function reader(preview=null) {
  const w = work, k = preview || w.focus;
  const row = w.records.get(k), r = row.record, p = $('reader');
  const description = r.goal || r.summary || r.indexed_paraphrase || r.content || r.excerpt || r.wikitext;
  p.replaceChildren(label(words(row.kb)+' / '+words(r.kind || row.kind)),el('h2','',title(row)));
  if (preview) p.prepend(label('Preview · click to select'));
  if (w.extra.has(k)) p.prepend(warn('Later exact read. The original reply remains unchanged.'));
  if (description && description !== title(row)) p.append(el('p','lead',description));
  if (r.outcome) p.append(h('Evaluation'),el('strong','',words(r.outcome)));
  if (r.calculation?.value != null) p.append(el('strong','',r.calculation.value+' '+(r.calculation.unit || '')));
  if (r.missing_facts?.length) p.append(sub('Missing inputs · '+r.missing_facts.map(words).join(', ')));
  if (r.details?.equation) p.append(el('strong','',r.details.equation));
  if (r.scope) p.append(sub(r.scope));
  if(row.kind==='fact')renderFactAnnotations(p,r);
  if(row.kind==='media') p.append(mediaPreview(row));
  if(row.kind==='discovery') {
    for(const name of ['source_id','edition_id','source_sha256','source_kind','discovery_status','text_status','ocr_status','locator'])
      if(r[name]!=null)p.append(el('div','media-metadata',label(name.replaceAll('_',' ')),el('span','',String(r[name]))));
    for(const name of ['language','language_status','language_declared','language_reviewed','language_candidate'])
      if(r[name])p.append(el('div','media-metadata',label(name.replaceAll('_',' ')),el('span','',String(r[name]))));
    if(r.evidence?.page_inventory_status)
      p.append(el('div','media-metadata',label('page inventory status'),el('span','',String(r.evidence.page_inventory_status))));
    if(r.source_discovery)p.append(technical({source_discovery:r.source_discovery}));
    if(r.metadata)p.append(technical({metadata:r.metadata}));
    for(const evidence of r.records||[]) {
      p.append(h(evidence.locator||'Source evidence'));
      if(evidence.content)p.append(el('pre','',evidence.content));
    }
    p.append(button('Read source evidence',event=>readDiscovery(row,event.currentTarget),'source-link'));
  }
  if (r.citation?.statement_text && ![r.goal,title(row)].includes(r.citation.statement_text))
    p.append(el('p','',r.citation.statement_text));
  if (r.citation || r.url || row.source_url || r.source_url)
    p.append(cite(r.citation || (row.source_url?row:r)));
  const externalRecordUrl=recordExternalUrl(row);
  if(externalRecordUrl){
    const label=row.kind==='provider_record'?(row.kb==='wikipedia'?'Open Wikipedia record ↗':
      row.kb==='dbpedia'?'Open DBpedia record ↗':'Open external record ↗'):'Open linked external record ↗';
    const link=el('a','source-link',label);link.href=externalRecordUrl;link.target='_blank';
    link.rel='noopener noreferrer';p.append(link);
  }
  if(w.neighborWarning)p.append(warn(w.neighborWarning));
  if(w.moreNeighbors?.has(k))p.append(button('Load more incoming and outgoing neighbors',event=>
    loadMoreNeighbors(w,k,event.currentTarget),'source-link'));
  if (r.limits || r.citation?.limits) p.append(sub(r.limits || r.citation.limits));
  for(const meaning of r.ontology_meanings||[]){
    p.append(h('Definition'),el('p','',meaning.definition));
    const forms=meaning.forms||[];
    if(forms.length)p.append(h('Aliases and languages'),...forms.map(form=>{
      const item=el('div','media-metadata',el('strong','',form.written_form),sub(form.language+' · '+words(form.form_type)));
      const href=safeRecordUri(form.evidence?.url);
      if(href){const link=el('a','','Open reference record ↗');link.href=href;link.target='_blank';
        link.rel='noopener noreferrer';item.append(link);}
      return item;
    }));
    for(const example of JSON.parse(meaning.examples||'[]'))
      p.append(h('Example'+(example['@language']?' · '+example['@language']:'')),el('p','',example['@value']||''));
    const defs=JSON.parse(meaning.definitions||'[]');
    for(const item of defs.slice(1))p.append(h('Definition · '+(item['@language']||'language unspecified')),el('p','',item['@value']||''));
    if(meaning.passage_id)p.append(button('Open definition passage · '+meaning.passage_id,()=>openExact({id:meaning.passage_id,kb:row.kb,kind:'passage'},p),'source-link'));
  }
  const incomingRows=[],outgoingRows=[];
  for(const [edgeSource,edges] of w.edges)for(const edge of edges){
    const outgoing=edgeSource===k,incoming=edge.to===k;if(!outgoing&&!incoming)continue;
    const neighborKey=outgoing?edge.to:edgeSource,neighbor=w.records.get(neighborKey),items=outgoing?outgoingRows:incomingRows;
    const item=el('div','pair',button((outgoing?'→ ':'← ')+relation(edge)+' · '+(neighbor?title(neighbor):'Unavailable record'),
      ()=>neighbor?choose(neighborKey):exact(w,{...edge,target:outgoing?edge.target:edge.source},p),'edge-action'));
    item.append(sub('Record ID · '+(neighbor?neighbor.id:JSON.parse(neighborKey)[2])));items.push(item);
  }
  if(incomingRows.length)p.append(h('Incoming records'),...incomingRows);
  if(outgoingRows.length)p.append(h('Outgoing records'),...outgoingRows);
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
    if (w.traces.has(k)) p.append(proofTrace(w.traces.get(k),true));
    else if (r.origin === 'derived' || r.derivation) p.append(button('Read stored rule and proof',async e => {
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
  const related=(w.edges.get(k)||[]).filter(e=>['source-statement','asserted-passage','direct_attestations','inferred_support'].includes(e.relation));
  for (const edge of related) {
    const source=w.records.get(edge.to);
    if (!source) continue;
    const caption=source.record.locator?.replace(/^#\/texts\/\d+ /,'') || title(source).slice(0,85);
    p.append(button('Read '+words(source.kind).toLowerCase()+' · '+caption,()=>choose(edge.to),'source-link'));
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
  const info = technical({record:row,links:w.edges.get(k),laterRead:w.extra.get(k)});
  info.open = !preview && !!w.details;
  info.ontoggle = ()=>{if(info.isConnected && !preview) w.details=info.open;};
  p.append(info);
  p.scrollTop = 0;
}

function resultView(request,data) {
  if (['search_kbs','open_record'].includes(request.tool)) return data;
  if (!data?.kb || data.result == null) return null;
  const kind = ({get:'resource',source:'source',statement_source:'statement',passage_source:'passage',
    statements:'statement',passages:'passage',facts:'fact',discover:'resource',select:'selection',
    evaluate:'evaluation',private_records:'private',discovery_record:'discovery'})[request.tool];
  const matches = [data.result].flat().map(record => ({kb:data.kb,kind,record,
    id:record.id || record.fact_id || record.statement_id || record.passage_id || record.source_id,revision:record.rev}));
  return {matches,links:[],linked:[],sources:[],outcome:request.outcome};
}
// A request owns every event in its journal. Group only by explicit event
// type and source. Do not infer calls between operations from their timing.
const sourceEvents = new Map([
  ['Exact record lookup','Exact record lookup'],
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
    panel.dataset.event=node.indices[0];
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


const utc = value => new Date(value).toISOString().replace('T',' ').replace('Z',' UTC');
const identity = r => (r.session?'Session '+r.session:r.origin==='MCP'?'Unscoped':'Browser') +
  (r.rpc_id!=null?' · Request '+r.rpc_id:'')+' · '+utc(r.started);
function monitor() {
  const needle = $('find').value.trim().toLowerCase();
  const from = $('start').value ? Date.parse($('start').value+'Z') : -Infinity;
  const until = $('end').value ? Date.parse($('end').value+'Z')+999 : Infinity;
  const scope = log.filter(r=>r.origin===(purple?'MCP':'Browser') && (view===1 || r.outcome!=='running'));
  const times=scope.flatMap(r=>r.events.map(e=>Date.parse(e.utc))).filter(Number.isFinite);
  $('coverage').textContent=times.length?'Retained events · '+utc(Math.min(...times))+' – '+utc(Math.max(...times)):'No retained events';
  const matches=(r,e)=> {
    const time=Date.parse(e.utc||r.started);
    return from<=time && time<=until &&
      (JSON.stringify([r.id,r.session,r.rpc_id,r.tool,r.args,r.outcome,e])+identity(r)+titleOf(r.args)).toLowerCase().includes(needle);
  };
  const items=scope.filter(r=>r.events.some(e=>matches(r,e)));
  if (view === 1) items.sort((a,b) => Number(b.outcome === 'running')-Number(a.outcome === 'running'));
  const list = $('requests'), panel = $('inspector');
  list.replaceChildren(h(view === 1?'Active and recent calls':'Completed calls'));
  const current = items.find(r => r.id === selected) || (!selected && items[0]);
  for (const item of items) {
    const b = button('',() => {selected = item.id;monitor();},'row'+(current===item?' active':''));
    b.append(bar(sub(item.origin+' · '+utc(item.started).slice(11)),pill(item.outcome)),
      el('strong','',titleOf(item.args)||words(item.tool)),sub(words(item.tool)),sub(identity(item)));
    list.append(b);
  }
  if (!current) {
    panel.replaceChildren(h(selected?'Request unavailable in this view':scope.length?'No matching event':'No calls to display'),
      sub(purple?'Connect a Streamable HTTP client to '+location.origin+'/mcp. Independent stdio calls are outside this log.':'Browse or search to see your own calls here.'));
    if (selected) panel.append(button('Return to list',() => {selected=null;monitor();}));
    return;
  }
  const r = current;
  const signature = [r.id,r.events.length,r.retained,needle,from,until,monitorKey()].join('|');
  if (panel.dataset.signature === signature && panel.querySelector('.event')) return;
  const open = panel.dataset.item === r.id ? [...panel.querySelectorAll('.event')].map(e => e.open) : [];
  panel.dataset.signature = signature;
  if (panel.dataset.item !== r.id) {
    delete panel.dataset.call;
    delete panel.dataset.event;
    const saved=filters.get(monitorKey());
    if(saved?.selected===r.id) {
      if(saved.call) panel.dataset.call=saved.call;
      if(saved.event) panel.dataset.event=saved.event;
    }
  }
  panel.dataset.item = r.id;
  panel.replaceChildren(bar(label(r.origin+' / '+words(r.tool)),pill(r.outcome)),
    el('h2','',titleOf(r.args)||words(r.tool)),sub(identity(r)),
    sub('Requested · '+(Array.isArray(r.args.sources) && r.args.sources.map(words).join(', ') ||
      (r.tool==='search_kbs'?'All local sources':words(r.args.kb)||'Catalog'))));
  if (r.args.term && titleOf(r.args)!==r.args.term) panel.append(sub('Query · '+r.args.term));
  const timing=el('details','timing',el('summary','','Event timing · milliseconds from receipt'));
  const logHeading = h('Observed operations');
  panel.append(timing,logHeading,sub('Event times are relative to receipt by this tool handler.'));
  r.events.forEach((event,i) => {
    const message=event.ms+' ms · '+event.label +
      (event.kb ? ' · '+words(event.kb) : '') + (event.outcome?' · '+words(event.outcome):'');
    const row = el('details','event',el('summary','',message));
    const mark=el('meter');
    mark.max=Math.max(1,r.events.at(-1).ms);mark.value=event.ms;
    const tick=button(message,()=>{
      delete panel.dataset.call;
      for(const b of panel.querySelectorAll('.call-node')) b.setAttribute('aria-pressed','false');
      for(const e of panel.querySelectorAll('.event')) e.classList.toggle('call-event',e===row);
      selected=r.id;
      panel.dataset.event=i;
      row.open=true;
      row.scrollIntoView({block:'nearest'});
      row.querySelector('summary').focus();
    },'row');
    tick.append(mark);
    timing.append(tick);
    row.open = open[i] || panel.dataset.event===String(i);
    row.querySelector('summary').onclick=()=>{selected=r.id;panel.dataset.event=i;};
    if (event.reason) row.append(warn(event.reason));
    if(event.utc) row.append(sub('Recorded · '+utc(event.utc)));
    const seen=observed.get(r.id)?.[i];
    if(seen) row.append(sub('First seen here · '+utc(seen)));
    if((needle || isFinite(from) || isFinite(until)) && matches(r,event)) row.classList.add('found');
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
      selected = r.id;
      b.disabled = true;
      try {
        const reply = await read('/api/replies/'+r.id);
        if (!b.isConnected) return;
        const data = reply.structuredContent?.result;
        const block = el('section','',h('Original reply'));
        if (reply.isError) block.append(warn(reply.content[0].text));
        else if (r.tool === 'proof') block.append(proofTrace(data));
        else if (r.tool === 'browse') {
          block.append(sub(words(data.kb)+' · '+countText(data.rows.length,'row')));
          for(const row of data.rows) block.append(el('strong','',title(row)));
        } else if (r.tool === 'list_kbs') for (const entry of data)
          block.append(line(words(entry.kb),sub(entry.error || entry.layers?.map(words).join(', ') || '')));
        else {
          const result = resultView(r,data);
          if (result) {
            block.append(sub(countText(result.matches.length,'match','matches')+' · '+countText(result.linked.length,'linked record')),...result.sources.map(sourceSummary),
              button('Explore original records',() => {
                searchSerial++;
                selected = r.id;
                const event=r.events[panel.dataset.event];
                const range=[$('start').value,$('end').value].filter(Boolean).join(' – ');
                const trail=[identity(r),event?.label,event?.utc,range && range+' UTC'].filter(Boolean);
                openResult(r.id,r.args,result,view,{context:trail.join(' / ')});
              },'primary'));
          }
        }
        block.append(technical(reply));
        b.replaceWith(block);
        block.scrollIntoView({block:'nearest'});
      } catch (e) {b.after(warn(e.message));b.disabled=false;}
    },'primary'));
  } else if (r.outcome !== 'running') panel.append(warn('Original reply unavailable. Inspection never runs the query.'));
  panel.append(technical(r));
}

for(const field of ['find','start','end']) $(field).oninput=()=>{selected=null;monitor();};
$('clear').onclick=()=>{$('start').value=$('end').value='';selected=null;monitor();};
function status() {
  const running=log.filter(r=>r.outcome==='running').length;
  const message=paused?'Display paused':disconnected?'Disconnected · current state unknown':running?running+' running':'Connected';
  $('connection').textContent = message;
  $('observer').textContent = 'Engineering Skills · '+location.host+' · '+message+
    (lastObservation?' · Last observation '+utc(lastObservation):'');
  $('pause').textContent=paused?'Resume display':'Pause display';
}
$('pause').onclick=()=>{paused=!paused;status();};
async function refresh() {
  try {
    if(paused) return;
    const next = await read('/api/activity');
    if(paused) return;
    disconnected=false;
    lastObservation=Date.now();
    for(const id of observed.keys()) if(!next.some(r=>r.id===id)) observed.delete(id);
    for(const r of next) {
      const times=observed.get(r.id)||[];
      while(times.length<r.events.length) times.push(lastObservation);
      observed.set(r.id,times);
    }
    const signature = JSON.stringify(next.map(r => [r.id,r.events.length,r.retained,r.outcome]));
    if (signature !== cachedLog) {
      log = next;
      cachedLog = signature;
      if (view) monitor();
    }
  } catch {
    disconnected=true;
  } finally {
    status();
    setTimeout(refresh,400);
  }
}
route('home',false);
refresh();
catalogs();
showQueryHistory();
export {recordExternalUrl};
