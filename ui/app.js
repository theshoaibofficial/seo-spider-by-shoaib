const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const api = (p, o) => fetch(p, o).then(r => r.json());
const post = (p, b) => api(p, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(b||{})});
function toast(m){const t=$('#toast');t.textContent=m;t.style.display='block';clearTimeout(t._t);t._t=setTimeout(()=>t.style.display='none',3500)}

let S = {tab:'__dash', lgroup:'overview', issType:'all', issQ:'', rateHist:[], filter:'All', sort:null, dir:'asc', q:'', offset:0, rows:[], cols:[], total:0, sel:null, ltab:'details', rtab:'issues', state:'none', tabs:[], defaults:null, cfg:null, lastDone:-1};

// ---------- theme: light by default, dark only when chosen with the toggle (remembered per browser) ----------
function applyTheme(t){ document.documentElement.dataset.theme = t === 'dark' ? 'dark' : 'light'; }
try { applyTheme(localStorage.getItem('spider-theme-v2')); } catch(e) { applyTheme('light'); }
$('#bTheme').onclick = () => {
  const nxt = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  applyTheme(nxt); try { localStorage.setItem('spider-theme-v2', nxt); } catch(e) {}
  if (S.tab === '__dash') renderDash();
};

const rlabel = (r, long) => r === 'js' ? (long ? 'JavaScript rendering' : 'JavaScript') : r === 'smart' ? (long ? 'Smart: HTML + Chrome where needed' : 'Smart') : (long ? 'HTML only' : 'HTML');

// ---------- presets ----------
const PRESETS = [
  {id:'quick', name:'Quick audit', text:'500 pages. A fast first look at any site. On JavaScript sites, pages whose HTML lacks the H1 or text are also read in Chrome.',
   cfg:{mode:'spider', max_urls:500, rendering:'auto', threads:5, skip_query_urls:true, crawl_external:true, crawl_external_resources:false}},
  {id:'store', name:'Full store crawl', text:'Up to 500,000 pages at HTML speed. Skips filter and sort URLs and third-party images. JavaScript sites use Smart rendering automatically.',
   cfg:{mode:'spider', max_urls:500000, rendering:'auto', render_limit:0, threads:5, skip_query_urls:true, crawl_external:true, crawl_external_resources:false, near_duplicates:true}},
  {id:'js', name:'Full JavaScript render', text:'Every page in Chrome: adds screenshots, mobile, JS error and accessibility checks on all pages. About 1 page a second, so run big sites overnight.',
   cfg:{mode:'spider', max_urls:500000, rendering:'js', render_limit:0, render_wait:5, threads:8, screenshots:true, accessibility:true, skip_query_urls:true}},
  {id:'qa', name:'QA release check', text:'Renders 200 pages to catch JS errors, broken links and files, mixed content and accessibility problems before a release.',
   cfg:{mode:'spider', max_urls:2000, rendering:'js', render_limit:200, render_wait:3, threads:4, crawl_external:true, screenshots:true, accessibility:true,
        custom_search:[{name:'Lorem ipsum', mode:'contains', type:'text', scope:'text', value:'lorem ipsum'},
                       {name:'TODO left in page', mode:'contains', type:'regex', scope:'html', value:'TODO|FIXME'},
                       {name:'Staging or localhost links', mode:'contains', type:'regex', scope:'html', value:'(staging\\.|localhost|127\\.0\\.0\\.1)'}]}},
  {id:'migration', name:'Migration check', text:'List mode: paste the old URLs and confirm each one redirects once to a working page.',
   cfg:{mode:'list', rendering:'text', threads:5, crawl_external:false, crawl_images:false, crawl_css:false, crawl_js:false}},
];
$('#bPreset').onclick = () => openGen('Presets', `<div class="hint">Pick a job and the settings are filled in for you. You can still change anything in Configuration.</div><div class="presets">${
  PRESETS.map(p => `<div class="preset" data-p="${p.id}"><b>${esc(p.name)}</b><span>${esc(p.text)}</span></div>`).join('')}</div>`, '', () => {
  $$('.preset').forEach(el => el.onclick = () => { const p = PRESETS.find(x => x.id === el.dataset.p);
    S.cfg = Object.assign({}, S.defaults, {custom_search: [], custom_extraction: []}, p.cfg); saveCfg();
    $('#mode').value = p.cfg.mode; $('#genModal').classList.remove('open');
    if (p.cfg.mode === 'list') $('#mode').onchange(); else { $('#url').focus(); if (/URLs in list/.test($('#url').value)) $('#url').value = ''; }
    toast('Preset "' + p.name + '" applied. Enter the URL and press Start.'); });
});

// ---------- config ----------
const CFG_KEY = 'spider-cfg-v1';
function loadCfg(){ let c={}; try{c=JSON.parse(localStorage.getItem(CFG_KEY)||'{}')}catch(e){} return Object.assign({}, S.defaults, c); }
const SECRET_KEYS = ['basic_auth', 'psi_key', 'headers'];   // kept in memory for this tab only, never written to localStorage
function saveCfg(){ try{ const c = Object.assign({}, S.cfg); SECRET_KEYS.forEach(k => delete c[k]); localStorage.setItem(CFG_KEY, JSON.stringify(c)) }catch(e){} }
function cfgToForm(){
  $$('#cfgsec [data-k]').forEach(el => {
    const k = el.dataset.k, v = S.cfg[k];
    if (el.type === 'checkbox') el.checked = !!v;
    else if (el.tagName === 'TEXTAREA') el.value = Array.isArray(v) ? v.join('\n') : (v && typeof v === 'object') ? Object.entries(v).map(([a,b])=>a+': '+b).join('\n') : (v||'');
    else el.value = v ?? '';
  });
  renderRules();
}
function formToCfg(){
  $$('#cfgsec [data-k]').forEach(el => {
    const k = el.dataset.k;
    if (el.type === 'checkbox') S.cfg[k] = el.checked;
    else if (el.type === 'number') S.cfg[k] = el.value === '' ? S.defaults[k] : Number(el.value);
    else if (el.tagName === 'TEXTAREA') {
      if (k === 'headers') { const h={}; el.value.split('\n').forEach(l=>{const i=l.indexOf(':'); if(i>0) h[l.slice(0,i).trim()]=l.slice(i+1).trim()}); S.cfg[k]=h; }
      else S.cfg[k] = el.value.split('\n').map(x=>x.trim()).filter(Boolean);
    } else S.cfg[k] = el.value;
  });
  S.cfg.custom_search = $$('#csRules .rule').map(r => ({name:r.querySelector('.n').value.trim(), mode:r.querySelector('.m').value,
    type:r.querySelector('.t').value, scope:r.querySelector('.s').value, value:r.querySelector('.v').value})).filter(x=>x.name&&x.value);
  S.cfg.custom_extraction = $$('#ceRules .rule').map(r => ({name:r.querySelector('.n').value.trim(), type:r.querySelector('.t').value,
    what:r.querySelector('.w').value, value:r.querySelector('.v').value, attr:''})).filter(x=>x.name&&x.value);
  S.cfg.custom_extraction.forEach(x=>{ if(x.what.startsWith('attr:')){x.attr=x.what.slice(5); x.what='attr'} });
  saveCfg();
}
function ruleRow(kind, r){
  const d = document.createElement('div');
  if (kind==='cs'){ d.className='rule';
    d.innerHTML = `<input class="n" placeholder="Name" value="${esc(r.name||'')}"><select class="m"><option value="contains">Contains</option><option value="not_contains">Does not contain</option></select>
    <select class="t"><option value="text">Text</option><option value="regex">Regex</option></select><select class="s"><option value="html">HTML source</option><option value="text">Page text</option></select>
    <input class="v" placeholder="search for…" value="${esc(r.value||'')}"><button title="Remove">✕</button>`;
    d.querySelector('.m').value=r.mode||'contains'; d.querySelector('.t').value=r.type||'text'; d.querySelector('.s').value=r.scope||'html';
  } else { d.className='rule ex';
    d.innerHTML = `<input class="n" placeholder="Name" value="${esc(r.name||'')}"><select class="t"><option value="xpath">XPath</option><option value="css">CSS</option><option value="regex">Regex</option></select>
    <select class="w"><option value="text">Text</option><option value="html">HTML element</option><option value="inner">Inner HTML</option><option value="attr:content">Attr: content</option><option value="attr:href">Attr: href</option><option value="attr:src">Attr: src</option></select>
    <input class="v" placeholder="//span[@class='price']" value="${esc(r.value||'')}"><button title="Remove">✕</button>`;
    d.querySelector('.t').value=r.type||'xpath'; d.querySelector('.w').value=r.what==='attr'?('attr:'+r.attr):(r.what||'text');
  }
  d.querySelector('button').onclick = () => d.remove();
  return d;
}
function renderRules(){
  $('#csRules').innerHTML=''; (S.cfg.custom_search||[]).forEach(r=>$('#csRules').appendChild(ruleRow('cs',r)));
  $('#ceRules').innerHTML=''; (S.cfg.custom_extraction||[]).forEach(r=>$('#ceRules').appendChild(ruleRow('ce',r)));
}
$('#csAdd').onclick = () => $('#csRules').appendChild(ruleRow('cs',{}));
$('#ceAdd').onclick = () => $('#ceRules').appendChild(ruleRow('ce',{}));
function setupCfgNav(){
  const secs = $$('#cfgsec section');
  $('#cfgnav').innerHTML = secs.map((s,i)=>`<a data-i="${i}" class="${i?'':'on'}">${s.dataset.s}</a>`).join('');
  secs[0].classList.add('on');
  $$('#cfgnav a').forEach(a => a.onclick = () => { $$('#cfgnav a').forEach(x=>x.classList.remove('on')); a.classList.add('on');
    secs.forEach(s=>s.classList.remove('on')); secs[a.dataset.i].classList.add('on'); });
}
$('#bCfg').onclick = () => { cfgToForm(); $('#cfgModal').classList.add('open'); };
$('#cfgReset').onclick = () => { S.cfg = Object.assign({}, S.defaults); cfgToForm(); };
$$('[data-close]').forEach(b => b.onclick = () => { if (b.closest('#cfgModal')) formToCfg(); b.closest('.modal').classList.remove('open'); });
$$('.modal').forEach(m => m.addEventListener('mousedown', e => { if (e.target === m) { if (m.id==='cfgModal') formToCfg(); m.classList.remove('open'); } }));

// ---------- crawl controls ----------
$('#mode').onchange = () => {
  if ($('#mode').value === 'list') openGen('List mode', `<div class="hint">Paste URLs (one per line). Only these URLs are crawled; redirects are followed.</div><textarea id="listText" style="min-height:260px">${esc(S.listText||'')}</textarea>`,
    `<button class="pri" id="listOk">Use these URLs</button>`, () => { $('#listOk').onclick = () => { S.listText = $('#listText').value; $('#genModal').classList.remove('open');
      $('#url').value = S.listText.split(/\s+/).filter(Boolean).length + ' URLs in list'; }; });
  else if (/URLs in list/.test($('#url').value)) $('#url').value='';
};
$('#bStart').onclick = async () => {
  const body = Object.assign({}, S.cfg, {mode: $('#mode').value});
  if (body.mode === 'list') body.list_text = S.listText || ''; else body.start = $('#url').value.trim();
  const r = await post('/api/crawl', body);
  if (r.error) return toast(r.error);
  openAudit(null);
};
$('#bPause').onclick = async () => { await post('/api/' + (S.state === 'paused' ? 'resume' : 'pause')); poll(true); };
$('#bStop').onclick = async () => {
  const stop = async (action, msg) => { $('#genModal').classList.remove('open'); const r = await post('/api/' + action); if (r.error) return toast(r.error); toast(msg); poll(true); };
  // analysing, or already double-checking after a stop: stopping just ends it
  if (!['running','paused'].includes(S.state) || S.checking) return stop('stop', S.checking ? 'Skipping the double-check… the report is built from what was found.' : 'Stopping…');
  openGen('Stop the crawl?',
    `<p style="margin:0 0 10px">Stopping ends the crawl here and builds the report from the pages crawled so far.</p>
     <p style="margin:0 0 10px"><b>Stop and double-check</b> first fetches the flagged pages again (errors, redirects, no response, missing H1 or title), slowly, so pages that only failed at a busy moment are not reported. It takes a few minutes, up to about 25 on very large sites.</p>
     <p style="margin:0">With <b>Stop now</b> the report may include false alarms. You can press Resume crawl later to finish the crawl and run the double-check.</p>`,
    `<button id="stopNow">Stop now</button><button class="pri" id="stopCheck">Stop and double-check</button>`,
    () => { $('#stopNow').onclick = () => stop('stop', 'Stopping… the crawl will save and analyse what it has.');
            $('#stopCheck').onclick = () => stop('stop_check', 'Stopping… flagged pages are double-checked, then the report is built.'); });
};
$('#bResume').onclick = async () => { const m = prompt('Resume this crawl. Max URLs (raise it to crawl more):', S.maxUrls || ''); if (m === null) return;
  const r = await post('/api/resume', m ? {max_urls: Number(m)} : {}); if (r.error) return toast(r.error); toast('Resuming…'); setTimeout(() => poll(true), 1500); };
$('#url').addEventListener('keydown', e => { if (e.key === 'Enter') $('#bStart').click(); });

// ---------- menus ----------
$$('.menu > button').forEach(b => b.onclick = e => { e.stopPropagation(); const m = b.parentElement; const was = m.classList.contains('open');
  $$('.menu').forEach(x=>x.classList.remove('open')); if (!was) { m.classList.add('open'); if (m.id==='mCrawls') loadCrawls(); } });
document.addEventListener('click', () => $$('.menu').forEach(x=>x.classList.remove('open')));
async function loadCrawls(){
  const r = await api('/api/crawls');
  $('#ddCrawls').innerHTML = '<div class="lbl">Saved crawls</div>' + (r.crawls.length ? r.crawls.map(c => `<a data-id="${esc(c.id)}">${c.id===r.current?'● ':''}${esc(c.start||c.id)}<br><small style="color:var(--mute)">${esc(c.id)} · ${(c.size/1048576).toFixed(1)} MB</small></a>`).join('') : '<div class="empty">No saved crawls yet.</div>')
    + (r.crawls.length ? '<div class="sep"></div><a id="manageCrawls">Manage / delete…</a>' : '');
  $$('#ddCrawls a[data-id]').forEach(a => a.onclick = () => openAudit(a.dataset.id));
  const m = $('#manageCrawls'); if (m) m.onclick = () => manageCrawls(r.crawls);
}
function manageCrawls(list){
  openGen('Saved crawls', '<div class="list">' + list.map(c => `<div class="it"><div class="grow"><b>${esc(c.start||c.id)}</b><br><small>${esc(c.id)} · ${(c.size/1048576).toFixed(1)} MB</small></div><button data-del="${esc(c.id)}">Delete</button></div>`).join('') + '</div>', '', () => {
    $$('[data-del]').forEach(b => b.onclick = async () => { if (!confirm('Delete crawl ' + b.dataset.del + '? This cannot be undone.')) return;
      const x = await post('/api/delete', {id:b.dataset.del}); if (x.error) return toast(x.error); b.closest('.it').remove(); });
  });
}
async function loadReports(){
  const r = await api('/api/reports');
  $('#ddReports').innerHTML = r.reports.map((x,i) => (x.name.startsWith('Bulk:') && !r.reports[i-1].name.startsWith('Bulk:') ? '<div class="sep"></div>' : '') +
    `<a data-r="${x.id}">${esc(x.name)}</a>`).join('');
  $$('#ddReports a').forEach(a => a.onclick = () => showReport(a.dataset.r, a.textContent));
}
async function showReport(id, name){
  const r = await api('/api/report/' + id + '?fmt=json');
  openGen(name, `<div class="hint">${r.total} rows${r.total>5000?' (first 5,000 shown; download for all)':''}</div><div style="overflow:auto;max-height:62vh"><table><thead><tr>${r.columns.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${r.rows.slice(0,2000).map(row=>`<tr>${row.map(v=>`<td title="${esc(v)}">${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`,
    `<a class="ext" href="/api/report/${id}?fmt=csv" download><button>Download CSV</button></a><a href="/api/report/${id}?fmt=xlsx" download><button class="pri">Download Excel</button></a>`);
}
$$('#mExport .dd a').forEach(a => a.onclick = () => {
  const x = a.dataset.x, qs = `tab=${encodeURIComponent(S.tab)}&filter=${encodeURIComponent(S.filter)}`;
  if (x === 'tab-csv') location.href = '/api/export?fmt=csv&' + qs;
  if (x === 'tab-xlsx') location.href = '/api/export?fmt=xlsx&' + qs;
  if (x === 'all') location.href = '/api/export_all';
  if (x === 'sitemap') sitemapDialog();
  if (x === 'pdf') pdfDialog();
});
$('#bExp').onclick = () => location.href = `/api/export?fmt=csv&tab=${encodeURIComponent(S.tab)}&filter=${encodeURIComponent(S.filter)}`;
async function sitemapDialog(){
  const info = await api('/api/sitemap?info=1');
  openGen('Generate XML sitemap', `<div class="hint">Includes internal HTML pages that return 200 and are indexable. Over 49,999 URLs are split into several files.</div>
    <div class="chk"><input type="checkbox" id="smLast" checked> Include lastmod (from Last-Modified header)</div>
    <div class="chk"><input type="checkbox" id="smImg"> Include images</div>
    <div class="chk"><input type="checkbox" id="smNo"> Include noindex pages</div>
    <div class="chk"><input type="checkbox" id="smCan"> Include canonicalised pages</div>
    <p><b>${info.urls}</b> URLs, ${info.files} file(s).</p><div id="smLinks"></div>`, `<button class="pri" id="smGo">Download</button>`, () => {
      $('#smGo').onclick = () => { const q = `lastmod=${$('#smLast').checked?1:0}&images=${$('#smImg').checked?1:0}&noindex=${$('#smNo').checked?1:0}&canonicalised=${$('#smCan').checked?1:0}`;
        let h=''; for (let i=0;i<info.files;i++) h += `<a class="ext" href="/api/sitemap?part=${i}&${q}">sitemap${i?i+1:''}.xml</a><br>`; $('#smLinks').innerHTML = h;
        if (info.files === 1) location.href = '/api/sitemap?part=0&' + q; };
    });
}
async function pdfDialog(){
  const b = await api('/api/branding');
  openGen('PDF audit report', `<div class="hint">Your branding is saved once and used on every PDF cover.</div>
    <div class="fld"><label>Agency / brand name</label><input type="text" id="brName" value="${esc(b.name||'')}" style="flex:1" maxlength="80"></div>
    <div class="fld"><label>Brand colour</label><input type="color" id="brColor" value="${esc(b.color||'#4f46e5')}"></div>
    <div class="fld"><label>Logo (PNG, JPG or WebP, under 2 MB)</label><input type="file" id="brLogo" accept="image/png,image/jpeg,image/webp"></div>
    <div id="brPrev" style="margin:6px 0 4px">${b.has_logo ? `<img src="/api/branding/logo?ts=${Date.now()}" style="max-height:56px;max-width:220px;border:1px solid var(--line);border-radius:6px;padding:4px;background:#fff"> <button id="brRm">Remove logo</button>` : '<span class="hint">No logo yet.</span>'}</div>`,
    `<button id="brSave">Save branding</button><button class="pri" id="brGo">Save &amp; download PDF</button>`, () => {
      let logo = null;
      $('#brLogo').onchange = () => { const f = $('#brLogo').files[0]; if (!f) return; if (f.size > 2*1024*1024) { toast('Logo must be under 2 MB'); return; }
        const rd = new FileReader(); rd.onload = () => { logo = rd.result; $('#brPrev').innerHTML = `<img src="${esc(rd.result)}" style="max-height:56px;max-width:220px;border:1px solid var(--line);border-radius:6px;padding:4px;background:#fff">`; }; rd.readAsDataURL(f); };
      if ($('#brRm')) $('#brRm').onclick = () => { logo = 'remove'; $('#brPrev').innerHTML = '<span class="hint">Logo will be removed when you save.</span>'; };
      const save = async () => { const r = await post('/api/branding', {name: $('#brName').value, color: $('#brColor').value, logo}); if (r.error) { toast(r.error); return false; } return true; };
      $('#brSave').onclick = async () => { if (await save()) toast('Branding saved.'); };
      $('#brGo').onclick = async () => { if (!(await save())) return; $('#genModal').classList.remove('open'); toast('Building PDF…'); location.href = '/api/pdf'; };
    });
}
function openGen(title, body, foot, after){ $('#genTitle').textContent = title; $('#genBody').innerHTML = body; $('#genFoot').innerHTML = foot || ''; $('#genModal').classList.add('open'); if (after) after(); }

// ---------- polling ----------
let pollT = null;
async function poll(force){
  clearTimeout(pollT);
  const s = await api('/api/status').catch(()=>({state:'none'}));
  S.state = s.state; S.checking = !!s.checking;
  const busy = ['running','paused','analysing','pagespeed','queued','starting'].includes(s.state);
  S.maxUrls = s.config && s.config.max_urls;
  $('#bResume').style.display = ['interrupted','stopped'].includes(s.state) || (s.state==='done' && s.total >= (S.maxUrls||1e12)) ? '' : 'none';
  $('#bStart').disabled = busy; $('#bStop').disabled = !busy; $('#bPause').disabled = !['running','paused'].includes(s.state);
  $('#bPause').textContent = s.state === 'paused' ? 'Resume' : 'Pause';
  let label = {running:'Crawling', paused:'Paused', analysing:'Crawl analysis', pagespeed:'PageSpeed', done:'Completed', stopped:'Stopped',
    error:'Error', none:'Ready', idle:'Starting', queued:'Starting', starting:'Starting', interrupted:'Interrupted (press Resume crawl)'}[s.state] || s.state;
  if (s.checking && s.state === 'running') label = 'Stopped: double-checking flagged pages';
  $('#state').textContent = label;
  if (s.state !== 'none') {
    const pct = s.total ? Math.round(100 * (s.done||0) / s.total) : 0;
    $('#bar i').style.width = (s.state==='done'||s.state==='stopped' ? 100 : pct) + '%';
    const d = s.done||0, t = s.total||0, q = s.queued||0;
    $('#pt').textContent = `${d.toLocaleString()} of ${t.toLocaleString()} URLs · ${q.toLocaleString()} queued · ${s.rate||0} URL/s · ${fmtT(s.elapsed||0)}${s.rendered?` · ${s.rendered} rendered`:''}${s.backoff?` · slowed down (server pushback)`:''}${s.logs&&s.logs.length&&busy?' · '+s.logs[s.logs.length-1].slice(9):''}`;
    $('#crawlname').textContent = s.id || '';
    if (s.start && !$('#url').value && s.config && s.config.mode === 'spider') $('#url').value = s.start;
  }
  if (force || busy || s.done !== S.lastDone) {
    S.lastDone = s.done;
    if (busy && s.rate != null) { S.rateHist.push(s.rate); if (S.rateHist.length > 60) S.rateHist.shift(); }
    S.live = {busy, s};
    await Promise.all([loadTabs(), S.tab === '__dash' ? renderDash() : loadRows(), loadRight()]);
  }
  pollT = setTimeout(poll, busy ? 3000 : 15000);
}
const fmtT = s => s < 60 ? Math.round(s) + 's' : Math.floor(s/60) + 'm ' + Math.round(s%60) + 's';

// ---------- tabs & filters ----------
async function loadTabs(){
  const r = await api('/api/tabs'); S.tabs = r.tabs;
  $('#tabs').innerHTML = `<button data-t="__dash" class="dashtab ${S.tab==='__dash'?'on':''}">Dashboard</button>` + r.tabs.map(t => { const all = (t.filters.find(f=>f.name==='All')||{}).count||0;
    return `<button data-t="${esc(t.name)}" class="${t.name===S.tab?'on':''}">${esc(t.name)}<span class="n">${all?all.toLocaleString():''}</span></button>`; }).join('');
  $$('#tabs button').forEach(b => b.onclick = () => selectTab(b.dataset.t, 'All'));
  tabArrows();
  fillFilter();
}
function fillFilter(){
  const t = S.tabs.find(x => x.name === S.tab); if (!t) return;
  $('#filter').innerHTML = t.filters.map(f => `<option value="${esc(f.name)}" ${f.name===S.filter?'selected':''}>${esc(f.name)} (${f.count.toLocaleString()})</option>`).join('');
}
$('#filter').onchange = () => { S.filter = $('#filter').value; S.offset = 0; S.sort = null; loadRows(); };
function showDash(on){ $('#dash').style.display = on ? 'block' : 'none'; ['#tools','#split'].forEach(x => $(x).style.display = on ? 'none' : '');
  if (on) $('#issuebox').style.display = 'none'; $('#colsMenu').style.display = 'none'; }
function selectTab(tab, filter){ S.tab = tab; S.filter = filter || 'All'; S.offset = 0; S.sort = null; S.q=''; $('#q').value='';
  $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.t === tab)); const b = $(`#tabs button[data-t="${CSS.escape(tab)}"]`); if (b) b.scrollIntoView({inline:'nearest', block:'nearest'});
  if (tab === '__dash') { showDash(true); renderDash(); return; }
  showDash(false); fillFilter(); loadRows(); }
let qT; $('#q').oninput = () => { clearTimeout(qT); qT = setTimeout(() => { S.q = $('#q').value; S.offset = 0; loadRows(); }, 250); };

// ---------- column chooser (hidden columns remembered per tab) ----------
function hiddenCols(){ try { return new Set(JSON.parse(localStorage.getItem('spider-cols-' + S.tab) || '[]')); } catch(e) { return new Set(); } }
function setHidden(set){ try { localStorage.setItem('spider-cols-' + S.tab, JSON.stringify([...set])); } catch(e) {} }
$('#bCols').onclick = e => { e.stopPropagation(); const m = $('#colsMenu');
  if (m.style.display === 'block') { m.style.display = 'none'; return; }
  const hid = hiddenCols();
  m.innerHTML = `<div class="hint" style="margin:0 4px 6px">Columns for ${esc(S.tab)}. Address always shows.</div>` +
    S.cols.map((c,i) => i === 0 ? '' : `<label><input type="checkbox" data-c="${esc(c)}" ${hid.has(c)?'':'checked'}> ${esc(c)}</label>`).join('') +
    `<div style="display:flex;gap:6px;margin-top:6px"><button id="colsAll">Show all</button><button id="colsDone" class="pri">Done</button></div>`;
  const r = $('#bCols').getBoundingClientRect(), L = $('#left').getBoundingClientRect();
  m.style.display = 'block'; m.style.top = (r.bottom - L.top + 4) + 'px'; m.style.left = Math.max(0, r.right - L.left - 260) + 'px';
  $$('#colsMenu input').forEach(x => x.onchange = () => { const h = hiddenCols(); x.checked ? h.delete(x.dataset.c) : h.add(x.dataset.c); setHidden(h); loadRows(); });
  $('#colsAll').onclick = () => { setHidden(new Set()); m.style.display = 'none'; loadRows(); };
  $('#colsDone').onclick = () => m.style.display = 'none';
};
$('#colsMenu').addEventListener('click', e => e.stopPropagation());
document.addEventListener('click', () => { $('#colsMenu').style.display = 'none'; });
$('#left').style.position = 'relative';

// ---------- table ----------
async function loadRows(append){
  const qs = new URLSearchParams({tab:S.tab, filter:S.filter, q:S.q, offset:S.offset, limit:500});
  if (S.sort !== null) { qs.set('sort', S.sort); qs.set('dir', S.dir); }
  const r = await api('/api/rows?' + qs);
  S.cols = r.columns; S.total = r.total; S.rows = append ? S.rows.concat(r.rows) : r.rows;
  $('#cnt').textContent = `${r.total.toLocaleString()} rows`;
  const ib = $('#issuebox');
  if (r.issue && r.issue.type === 'Unchecked') { ib.style.display='block'; ib.innerHTML = `<span class="tag t-Unchecked">Not checked</span> ${esc(r.issue.desc)} <b style="margin-left:8px">Next:</b>${esc(r.issue.fix)}`; }
  else if (r.issue) { ib.style.display='block'; ib.innerHTML = `<span class="tag t-${esc(r.issue.type)}">${esc(r.issue.type)}</span><span class="p-${esc(r.issue.priority)}">${esc(r.issue.priority)} priority</span> · ${esc(r.issue.desc)} <b style="margin-left:8px">Fix:</b>${esc(r.issue.fix)}`; }
  else ib.style.display = 'none';
  const hid = hiddenCols(), show = S.cols.map((c,i) => i === 0 || !hid.has(c));
  $('#bCols').textContent = hid.size ? `Columns (${S.cols.length - hid.size}/${S.cols.length})` : 'Columns';
  $('#grid thead').innerHTML = '<tr><th class="rowno">#</th>' + S.cols.map((c,i) => show[i] ? `<th data-i="${i}">${esc(c)}${S.sort===i?`<span class="ar">${S.dir==='asc'?'▲':'▼'}</span>`:''}</th>` : '').join('') + '</tr>';
  $$('#grid th[data-i]').forEach(th => th.onclick = () => { const i = +th.dataset.i; if (S.sort === i) S.dir = S.dir === 'asc' ? 'desc' : 'asc'; else { S.sort = i; S.dir = 'asc'; } S.offset = 0; loadRows(); });
  const statusCol = S.cols.indexOf('Status Code'), idxCol = S.cols.indexOf('Indexability');
  $('#grid tbody').innerHTML = S.rows.map((row, ri) => `<tr data-u="${esc(row[0])}" class="${row[0]===S.sel?'sel':''}"><td class="rowno">${ri+1}</td>` + row.map((v,i) => {
    if (!show[i]) return '';
    const num = typeof v === 'number'; let h = esc(v);
    if (i === statusCol && v !== '') h = `<span class="pill s${String(v)[0]}">${h}</span>`;
    else if (i === idxCol && v) h = `<span class="pill ${v === 'Indexable' ? 's2' : 's3'}">${h}</span>`;
    return `<td class="${num?'num':''}" title="${esc(v)}">${h}</td>`; }).join('') + '</tr>').join('')
    || `<tr><td class="empty" colspan="${S.cols.length+1}">${S.state==='none' ? 'No crawl yet. Enter a URL and press Start.' : 'No URLs in this filter.'}</td></tr>`;
  $('#more').innerHTML = S.rows.length < S.total ? `<button id="moreBtn">Show more (${(S.total - S.rows.length).toLocaleString()} left)</button>` : '';
  if ($('#moreBtn')) $('#moreBtn').onclick = () => { S.offset = S.rows.length; loadRows(true); };
  $$('#grid tbody tr[data-u]').forEach(tr => tr.onclick = () => selectUrl(tr.dataset.u));
}
document.addEventListener('keydown', e => {
  if (e.target.matches('input,textarea,select') || !S.sel) return;
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
  const i = S.rows.findIndex(r => r[0] === S.sel); const j = i + (e.key === 'ArrowDown' ? 1 : -1);
  if (S.rows[j]) { e.preventDefault(); selectUrl(S.rows[j][0]); const tr = $(`#grid tbody tr[data-u="${CSS.escape(S.rows[j][0])}"]`); if (tr) tr.scrollIntoView({block:'nearest'}); }
});

// ---------- lower window ----------
// 6 groups instead of 15 tabs; each group has its views as pills
const LGROUPS = [
  ['overview', 'Overview', [['details','URL Details'],['issues','Issues']]],
  ['links', 'Links', [['inlinks','Inlinks'],['outlinks','Outlinks']]],
  ['media', 'Images & Files', [['images','Images'],['resources','Resources']]],
  ['preview', 'Preview', [['serp','SERP Snippet'],['rendered','Rendered Page']]],
  ['code', 'Code', [['source','View Source'],['headers','HTTP Headers'],['cookies','Cookies']]],
  ['data', 'Data', [['sd','Structured Data'],['dups','Duplicates'],['chain','Redirect Chain'],['more','Headings & Hreflang']]]];
const LTABS = LGROUPS.flatMap(g => g[2]);
function drawLtabs(){
  $('#ltabs').innerHTML = LGROUPS.map(([k,n]) => `<button data-g="${k}" class="${k===S.lgroup?'on':''}">${n}</button>`).join('');
  const g = LGROUPS.find(x => x[0] === S.lgroup);
  $('#lsub').innerHTML = g[2].map(([k,n]) => `<button data-l="${k}" class="${k===S.ltab?'on':''}">${n}</button>`).join('');
  $$('#ltabs button').forEach(b => b.onclick = () => { S.lgroup = b.dataset.g; S.ltab = LGROUPS.find(x => x[0] === S.lgroup)[2][0][0]; drawLtabs(); renderLower(); });
  $$('#lsub button').forEach(b => b.onclick = () => { S.ltab = b.dataset.l; drawLtabs(); renderLower(); });
}
drawLtabs();
let D = null;
async function selectUrl(u){
  S.sel = u; $$('#grid tbody tr').forEach(tr => tr.classList.toggle('sel', tr.dataset.u === u));
  D = await api('/api/url?u=' + encodeURIComponent(u)); renderLower();
}
function tbl(cols, rows, keyfn){
  if (!rows || !rows.length) return '<div class="empty">Nothing to show.</div>';
  return `<table><thead><tr>${cols.map(c=>`<th>${esc(c[1])}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr ${keyfn?`data-go="${esc(keyfn(r))}"`:''}>${cols.map(c => `<td title="${esc(r[c[0]])}">${esc(r[c[0]])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
function renderLower(){
  const L = $('#lbody');
  if (!D || D.error) { L.innerHTML = `<div class="empty">${D && D.error ? esc(D.error) : 'Select a URL to see its details.'}</div>`; return; }
  const k = S.ltab;
  if (k === 'details') L.innerHTML = `<table class="kv">${D.summary.map(([a,b]) => `<tr><td>${esc(a)}</td><td style="white-space:normal">${esc(b)}</td></tr>`).join('')}</table>`;
  else if (k === 'issues') L.innerHTML = D.issues.length ? `<div class="pad">${D.issues.map(i => `<div class="iss" data-f="${esc(i.id)}"><div class="nm"><span class="tag t-${i.type}">${i.type}</span>${esc(i.id.replace('|',': '))}</div><div class="ct p-${i.priority}">${i.priority}</div><div class="meta">${esc(i.desc)} <b>Fix:</b> ${esc(i.fix)}</div></div>`).join('')}</div>` : '<div class="empty">No issues for this URL.</div>';
  else if (k === 'inlinks') L.innerHTML = tbl([['type','Type'],['from','From'],['anchor','Anchor / Alt'],['follow','Follow'],['rel','Rel'],['position','Link Position'],['js','JS']], D.inlinks, r=>r.from);
  else if (k === 'outlinks') L.innerHTML = tbl([['to','To'],['status','Status'],['anchor','Anchor / Alt'],['follow','Follow'],['rel','Rel'],['target','Target'],['position','Link Position'],['js','JS']], D.outlinks, r=>r.to);
  else if (k === 'images') L.innerHTML = D.image_usage ? tbl([['page','Used On Page'],['alt','Alt Text'],['width','Width'],['height','Height']], D.image_usage, r=>r.page)
      : tbl([['url','Image'],['alt','Alt Text'],['size_kb','Size KB'],['status','Status'],['width','Width'],['height','Height']], D.images, r=>r.url);
  else if (k === 'resources') L.innerHTML = tbl([['url','Resource'],['type','Type'],['status','Status']], D.resources, r=>r.url);
  else if (k === 'serp') { const s = D.serp; let host=''; try{const u=new URL(s.url); host=u.hostname+u.pathname.replace(/\/$/,'').split('/').join(' › ')}catch(e){}
    L.innerHTML = `<div class="pad"><div class="serp"><div class="u">${esc(host)}</div><div class="t">${esc(trunc(s.title, 60) || '(no title)')}</div><div class="d">${esc(trunc(s.desc, 158) || '(no meta description: Google will pick text from the page)')}</div></div>
      <p class="hint">Title ${s.title.length} chars / ${s.title_px ?? '?'} px (limit about 561 px). Description ${s.desc.length} chars / ${s.desc_px ?? '?'} px (limit about 985 px). Google may rewrite either.</p></div>`; }
  else if (k === 'rendered') { const r = D.render || {};
    const img = D.screenshot ? `<img src="/shots/${encodeURIComponent(D.crawl)}/${encodeURIComponent(D.screenshot)}" style="width:300px;border:1px solid var(--line);border-radius:6px">` : '';
    L.innerHTML = (D.screenshot || r.ok) ? `<div class="pad" style="display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap">${img}
      <div style="flex:1;min-width:260px"><b>Console errors</b>${(r.console_errors||[]).length ? '<pre>'+esc(r.console_errors.join('\n'))+'</pre>' : '<p class="hint">None</p>'}
      <b>Blocked by robots.txt</b>${(r.blocked_resources||[]).length ? '<pre>'+esc(r.blocked_resources.join('\n'))+'</pre>' : '<p class="hint">None</p>'}
      <b>Failed requests</b>${(r.failed_resources||[]).length ? '<pre>'+esc(r.failed_resources.map(x=>x.status+' '+x.url).join('\n'))+'</pre>' : '<p class="hint">None</p>'}
      ${D.mobile ? `<b>Mobile</b><p class="hint">Page ${esc(D.mobile.sw)}px wide on a ${esc(D.mobile.vw)}px screen. Small tap targets: ${esc(D.mobile.small_targets)}. ${(D.mobile.small_target_list||[]).map(esc).join(', ')}</p>` : ''}</div></div>`
      : `<div class="empty">${r.error ? 'Render failed: '+esc(r.error) : 'Not rendered. Set Configuration → Rendering → JavaScript to capture screenshots, console errors and mobile checks.'}</div>`; }
  else if (k === 'source') { L.innerHTML = '<div class="empty">Loading source (fetched live)…</div>'; fetch('/api/source?u=' + encodeURIComponent(D.url)).then(r=>r.text()).then(t => { if (S.ltab==='source') L.innerHTML = '<pre>' + esc(t) + '</pre>'; }); }
  else if (k === 'headers') L.innerHTML = `<table class="kv">${D.headers.map(([a,b]) => `<tr><td>${esc(a)}</td><td style="white-space:normal">${esc(b)}</td></tr>`).join('')}</table>`;
  else if (k === 'cookies') L.innerHTML = D.cookies.length ? '<pre>' + esc(D.cookies.join('\n')) + '</pre>' : '<div class="empty">No cookies set by this response.</div>';
  else if (k === 'dups') { const d = D.duplicates;
    L.innerHTML = (d.exact.length || d.near.length) ? `<div class="pad">${d.exact.length ? '<b>Exact duplicates</b>' + tbl([['u','Address']], d.exact.map(u=>({u})), r=>r.u) : ''}${d.near.length ? '<b>Near duplicates</b>' + tbl([['u','Address'],['p','Similarity %']], d.near.map(([u,p])=>({u,p})), r=>r.u) : ''}</div>` : '<div class="empty">No duplicates found for this URL.</div>'; }
  else if (k === 'sd') { const s = D.structured_data || {};
    const sec = (t, a) => a && a.length ? `<b>${t} (${a.length})</b><pre>${esc(a.join('\n'))}</pre>` : '';
    L.innerHTML = `<div class="pad"><p><b>Types:</b> ${esc((s.types||[]).join(', ') || 'none')} · <b>Formats:</b> ${esc((s.formats||[]).join(', ') || 'none')}</p>${sec('Parse errors', s.parse_errors)}${sec('Schema.org errors', s.errors)}${sec('Schema.org warnings', s.warnings)}${sec('Google rich result errors', s.rich_errors)}${sec('Google rich result warnings', s.rich_warnings)}${D.jsonld.length ? '<b>JSON-LD</b><pre>' + esc(JSON.stringify(D.jsonld, null, 2)) + '</pre>' : ''}</div>`; }
  else if (k === 'chain') L.innerHTML = D.chain ? `<div class="pad">${D.chain.loop ? '<p><span class="tag t-Issue">Loop</span></p>' : ''}${tbl([['url','Address'],['status','Status'],['type','Redirect Type'],['indexability','Indexability']], D.chain.chain, r=>r.url)}</div>` : '<div class="empty">This URL does not redirect.</div>';
  else if (k === 'more') L.innerHTML = `<div class="pad"><b>Headings</b>${D.headings.length ? '<pre>' + esc(D.headings.map(h => '  '.repeat(h.level-1) + 'H' + h.level + ': ' + h.text).join('\n')) + '</pre>' : '<p class="hint">None</p>'}
      <b>Hreflang</b>${D.hreflang.length ? tbl([[0,'Language'],[1,'URL'],[2,'Source']], D.hreflang, r=>r[1]) : '<p class="hint">None</p>'}
      ${D.broken_bookmarks.length ? '<b>Broken bookmarks</b><pre>' + esc(D.broken_bookmarks.join('\n')) + '</pre>' : ''}
      ${D.mixed.length ? '<b>Insecure resources</b><pre>' + esc(D.mixed.join('\n')) + '</pre>' : ''}
      ${D.psi ? '<b>PageSpeed</b><pre>' + esc(JSON.stringify(D.psi, null, 2)) + '</pre>' : ''}
      ${(D.custom.search || D.custom.extract) ? '<b>Custom</b><pre>' + esc(JSON.stringify(D.custom, null, 2)) + '</pre>' : ''}</div>`;
  $$('#lbody [data-go]').forEach(tr => tr.ondblclick = () => jumpTo(tr.dataset.go));
  $$('#lbody .iss[data-f]').forEach(x => x.onclick = () => { const [t,f] = x.dataset.f.split('|'); selectTab(t, f); });
}
const trunc = (s, n) => s && s.length > n ? s.slice(0, n - 1) + '…' : s;
function jumpTo(u){ selectTab('Internal', 'All'); S.q = u; $('#q').value = u; loadRows().then(() => selectUrl(u)); }

// ---------- dashboard ----------
const nf = v => (v ?? 0).toLocaleString();
function ring(score, grade){
  const r = 54, c = 2 * Math.PI * r, v = score == null ? 0 : score;
  const col = score == null ? 'var(--line)' : score >= 85 ? 'var(--good)' : score >= 60 ? 'var(--warn)' : 'var(--issue)';
  return `<svg class="ring" viewBox="0 0 132 132" role="img" aria-label="Site health ${score ?? 'not available'} out of 100, ${esc(grade)}">
    <circle cx="66" cy="66" r="${r}" fill="none" stroke="var(--line2)" stroke-width="12"/>
    <circle cx="66" cy="66" r="${r}" fill="none" stroke="${col}" stroke-width="12" stroke-linecap="round" stroke-dasharray="${c * v / 100} ${c}" transform="rotate(-90 66 66)"/>
    <text x="66" y="70" text-anchor="middle" font-size="34" fill="var(--ink)">${score ?? '–'}</text>
    <text x="66" y="92" text-anchor="middle" font-size="11" fill="var(--mute)" font-family="Inter,sans-serif">${esc(grade || 'no data')}</text></svg>`;
}
function spark(vals){
  if (vals.length < 2) return '<div class="hint">Speed chart appears after a few seconds.</div>';
  const w = 300, h = 46, mx = Math.max(1, ...vals), step = w / (vals.length - 1);
  const pts = vals.map((v,i) => `${(i*step).toFixed(1)},${(h - 4 - (h - 8) * v / mx).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Crawl speed, last ${vals.length} readings, peak ${mx} URLs per second">
    <polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/><title>Peak ${mx} URL/s, now ${vals[vals.length-1]} URL/s</title></svg>`;
}
const TYPECOL = {Issue: 'issue', Warning: 'warn', Opportunity: 'opp'};
function bars(items, onclick){
  const mx = Math.max(1, ...items.map(x => x[1]));
  // col: 'issue' | 'warn' | 'opp' | 'good' | undefined (brand gradient). Errors are always red.
  return items.map(([l, v, key, title, col]) => `<div class="hbar ${onclick ? 'click' : ''}" ${key ? `data-k="${esc(key)}"` : ''} title="${esc(title || (l + ': ' + nf(v)))}">
    <span class="l">${col ? `<i class="dot" style="background:var(--${col})"></i>` : ''}${esc(l)}</span><span class="b"><i style="width:${(100 * v / mx).toFixed(1)}%${col ? `;background:var(--${col})` : ''}"></i></span><span class="v" ${col === 'issue' ? 'style="color:var(--issue);font-weight:700"' : ''}>${nf(v)}</span></div>`).join('');
}
function delta(now, before, lowerIsBetter){
  if (before == null || now == null) return '';
  const d = now - before; if (!d) return '<span class="delta" style="color:var(--mute)">no change</span>';
  const good = lowerIsBetter ? d < 0 : d > 0;
  return `<span class="delta ${good ? 'up-good' : 'up-bad'}">${d > 0 ? '▲' : '▼'} ${nf(Math.abs(d))}</span>`;
}
async function renderDash(){
  const el = $('#dash');
  const busyNow = S.live && S.live.busy;
  let d;
  if (busyNow && S.dashData && Date.now() - S.dashT < 10000) d = S.dashData;   // big crawls: refresh the score every 10s, not every poll
  else { d = await api('/api/dashboard'); S.dashData = d; S.dashT = Date.now(); }
  if (d.empty) { el.innerHTML = `<h2>Welcome to SEO Spider by Shoaib</h2><div class="sub">Crawl a site to see its health score, top problems and trends here.</div>
    <div class="card" style="max-width:640px"><h3>Get started</h3><p>1. Pick a <b>Preset</b> (top left) for the job: quick audit, full store crawl, JavaScript site, QA check or migration.</p>
    <p>2. Enter the site's address and press <b>Start</b>.</p><p>3. Open any tab for the full Screaming Frog-style data, or export Excel and PDF reports.</p></div>`; return; }
  const live = S.live && S.live.busy, s = (S.live || {}).s || {};
  let liveHtml = '';
  if (live) {
    const lv = await api('/api/live');
    const eta = s.rate > 0 && s.queued ? Math.round(s.queued / s.rate) : null;
    liveHtml = `<div class="card"><h3>Live crawl</h3>${spark(S.rateHist)}
      <div class="kpis" style="margin-top:8px"><div class="kpi"><b>${nf(s.done)}</b><span>crawled</span></div><div class="kpi"><b>${nf(s.queued)}</b><span>queued</span></div>
      <div class="kpi"><b>${s.rate || 0}</b><span>URLs / second</span></div><div class="kpi"><b>${eta == null ? '–' : fmtT(eta)}</b><span>time left (estimate, grows as new links are found)</span></div></div>
      ${s.backoff ? '<div class="note" style="margin-top:8px">The site is pushing back, so the crawler has slowed down automatically.</div>' : ''}
      <h3 style="margin-top:12px">Just crawled</h3><div class="live">${lv.recent.map(x => `<div class="r"><span class="s${String(x.status)[0]}">${esc(x.status)}</span><span>${esc(x.url)}</span></div>`).join('')}</div>
      <h3 style="margin-top:12px">Latest errors</h3><div class="live">${lv.errors.length ? lv.errors.map(x => `<div class="r"><span style="color:var(--issue)">${esc(x.status)}</span><span title="${esc(x.why)}">${esc(x.url)}</span></div>`).join('') : '<span class="hint">None so far.</span>'}</div></div>`;
  }
  const sc = d.score || {}, p = d.previous, c = d.counts || {}, bt = d.by_type;
  const codes = Object.entries(d.codes).filter(([k, v]) => v || k === '2xx');
  el.innerHTML = `<h2>${esc(d.start || 'List crawl')}</h2>
    <div class="sub">${d.started_at ? new Date(d.started_at * 1000).toLocaleString() : ''} · ${rlabel(d.rendering, 1)} · ${nf(c.total || 0)} URLs${d.analysed ? '' : ' · <b>crawl still running, site-wide checks appear when it finishes</b>'}</div>
    ${(d.notices || []).length ? `<details class="dnotes"><summary>ⓘ ${d.notices.length} note${d.notices.length > 1 ? 's' : ''} about this crawl</summary>${d.notices.map(n => `<p>${esc(n)}</p>`).join('')}</details>` : ''}
    <div class="dgrid">
      <div class="card"><h3>Site health</h3><div class="hero">${ring(sc.score, sc.grade)}<div>
        ${sc.js_caveat ? `<div style="font-size:13px"><b>No score yet.</b> This site is built with JavaScript and was crawled HTML-only, so the main checks only saw the empty page the server sends.</div>
          <div style="margin-top:10px"><button class="pri" id="dJs">Run JavaScript crawl</button></div>
          <div class="hint" style="margin-top:6px">Same site settings; pages whose HTML lacks the H1 or text are read in Chrome (Smart rendering).</div>`
        : `<div style="font-size:13px"><b>${nf(sc.pages - sc.pages_with_issues)}</b> of <b>${nf(sc.pages)}</b> pages have no errors.</div>`}
        ${sc.js_caveat ? '' : (p ? `<div class="hint" style="margin-top:6px">Previous crawl: ${p.score ?? '–'} ${delta(sc.score, p.score, false)}</div>` : '<div class="hint" style="margin-top:6px">Crawl this site again later to see the trend.</div>') +
        '<div class="hint" style="margin-top:6px">Score = share of pages with no error-level Issue. Warnings and opportunities do not lower it.</div>'}</div></div></div>
      <div class="card"><h3>At a glance</h3><div class="kpis">
        <div class="kpi"><b>${nf(c.html)}</b><span>HTML pages</span></div>
        <div class="kpi"><b>${nf(c.indexable)}</b><span>indexable</span></div>
        <div class="kpi"><b style="color:var(--issue)">${nf(bt.Issue.types)}</b><span>issue types ${p ? delta(bt.Issue.types, p.by_type.Issue.types, true) : ''}</span></div>
        <div class="kpi"><b style="color:var(--warn)">${nf(bt.Warning.types)}</b><span>warning types ${p ? delta(bt.Warning.types, p.by_type.Warning.types, true) : ''}</span></div>
        <div class="kpi"><b style="color:var(--opp)">${nf(bt.Opportunity.types)}</b><span>opportunities</span></div>
        <div class="kpi"><b>${d.avg_response == null ? '–' : d.avg_response + 's'}</b><span>avg server response</span></div></div></div>
      ${liveHtml}
      <div class="card"><h3>Fix these first</h3>${d.top.length ? bars(d.top.map(i => [i.tab + ': ' + i.name, i.count, i.id, i.type + ' · ' + i.priority + ' priority · ' + i.desc, TYPECOL[i.type]]), true)
         + '<div class="hint" style="margin-top:6px">Click a row to open the affected URLs.</div>' : '<div class="hint">No issues or warnings. Nice.</div>'}</div>
      ${sc.js_caveat ? '' : `<div class="card"><h3>Pages that lose the most health</h3>${(sc.lost || []).length ? bars(sc.lost.map(x => [x.name, x.pages, x.id, x.name + ': ' + nf(x.pages) + ' pages', 'issue']), true) : '<div class="hint">No error-level issues.</div>'}</div>`}
      <div class="card"><h3>Response codes (internal URLs)</h3>${bars(codes.map(([k, v]) => [k, v, null, k + ': ' + nf(v) + ' URLs', k === '2xx' ? 'good' : k === '3xx' ? 'warn' : 'issue']))}</div>
      <div class="card"><h3>Clicks from the home page</h3>${d.depth.length ? bars(d.depth.map(([k, v]) => [k, v])) : '<div class="hint">Appears when the crawl finishes.</div>'}</div>
    </div>`;
  $$('#dash .hbar.click[data-k]').forEach(x => x.onclick = () => { const [t, f] = x.dataset.k.split('|'); if (t && f) selectTab(t, f); });
  if ($('#dJs')) $('#dJs').onclick = () => jsRecrawl(d.id);
}

// ---------- right panel ----------
$$('#rtabs button').forEach(b => b.onclick = () => { S.rtab = b.dataset.r; $$('#rtabs button').forEach(x=>x.classList.toggle('on', x===b)); loadRight(); });
async function loadRight(){
  const R = $('#rbody');
  const r = await api('/api/issues');
  const c = r.counts || {};
  if (S.rtab === 'issues') {
    const n = t => r.issues.filter(i => i.type === t).length;
    const shown = r.issues.filter(i => (S.issType === 'all' || i.type === S.issType) &&
      (!S.issQ || (i.tab + ' ' + i.name + ' ' + i.desc).toLowerCase().includes(S.issQ.toLowerCase())));
    const notes = r.notices || [];
    R.innerHTML = (notes.length ? `<details class="note" style="padding:6px 8px"><summary style="cursor:pointer;font-weight:600">${notes.length} note${notes.length>1?'s':''} about this crawl</summary>${notes.map(n => `<p style="margin:6px 0 0">${esc(n)}</p>`).join('')}</details>` : '') + `<div class="sumgrid"><div class="sum"><b>${(c.internal||0).toLocaleString()}</b><span>Internal URLs</span></div><div class="sum"><b>${(c.indexable||0).toLocaleString()}</b><span>Indexable pages</span></div>
      <div class="sum"><b style="color:var(--issue)">${n('Issue')}</b><span>Issue types</span></div><div class="sum"><b style="color:var(--warn)">${n('Warning')}</b><span>Warnings · <span style="color:var(--opp)">${n('Opportunity')} opportunities</span></span></div></div>` +
      `<div class="chips">${[['all','All',r.issues.length],['Issue','Issues',n('Issue')],['Warning','Warnings',n('Warning')],['Opportunity','Opportunities',n('Opportunity')]]
        .map(([k,l,c]) => `<button data-it="${k}" class="${S.issType===k?'on':''}">${l} ${c}</button>`).join('')}</div>
       <input id="issQ" type="text" placeholder="Search issues…" value="${esc(S.issQ)}" style="width:100%;margin-bottom:6px">` +
      (shown.length ? shown.map(i => `<div class="iss" data-f="${esc(i.id)}" title="${esc(i.desc)}"><div class="nm"><span class="tag t-${i.type}">${i.type[0]}</span>${esc(i.tab)}: ${esc(i.name)}</div><div class="ct">${i.count.toLocaleString()}</div><div class="meta"><span class="p-${i.priority}">${i.priority}</span>${i.js_caveat ? ' · <b style="color:var(--warn)">check with JS rendering</b>' : ''} · ${esc(i.desc)}</div></div>`).join('')
       : `<div class="empty">${r.issues.length ? 'No issues match.' : 'Issues appear here as the crawl runs.'}</div>`);
    $$('#rbody .iss[data-f]').forEach(x => x.onclick = () => { if (!x.dataset.f) return; const [t,f] = x.dataset.f.split('|'); selectTab(t, f); });
    $$('#rbody .chips button').forEach(b => b.onclick = () => { S.issType = b.dataset.it; loadRight(); });
    const iq = $('#issQ'); let it; iq.oninput = () => { clearTimeout(it); it = setTimeout(() => { S.issQ = iq.value; loadRight().then(() => { const q2 = $('#issQ'); q2.focus(); q2.setSelectionRange(q2.value.length, q2.value.length); }); }, 200); };
  } else if (S.rtab === 'overview') {
    R.innerHTML = '<div class="ov filters-ov">' + S.tabs.map(t => `<h4>${esc(t.name)}</h4>` + t.filters.filter(f => f.count || f.name==='All').map(f => `<div class="row" data-t="${esc(t.name)}" data-f="${esc(f.name)}"><span>${esc(f.name)}</span><span class="c">${f.count.toLocaleString()}</span></div>`).join('')).join('') + '</div>';
    $$('#rbody .row').forEach(x => x.onclick = () => selectTab(x.dataset.t, x.dataset.f));
  } else if (S.rtab === 'structure') {
    const max = Math.max(1, ...r.depth.map(d=>d[1]));
    R.innerHTML = `<h4 style="margin:4px 0 8px">Pages by crawl depth (clicks from start)</h4>` + (r.depth.map(([k,v]) => `<div class="hbar"><span class="l">${esc(k)}</span><span class="b"><i style="width:${100*v/max}%"></i></span><span class="v">${v}</span></div>`).join('') || '<p class="hint">No data yet.</p>') +
      `<h4 style="margin:16px 0 6px">XML sitemaps</h4>` + (r.sitemaps.length ? r.sitemaps.map(s => `<div style="font-size:12px;margin:3px 0">${/^https?:\/\//i.test(s.url) ? `<a class="ext" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a>` : esc(s.url)}<br><span class="hint">${esc(s.kind)} · ${esc(s.count)} URLs · HTTP ${esc(s.status)}${s.error?' · '+esc(s.error):''}</span></div>`).join('') : '<p class="hint">None found.</p>') +
      `<h4 style="margin:16px 0 6px">URL parameters found</h4>` + ((r.params||[]).length ? (r.params||[]).slice(0,25).map(([k,v]) => `<div class="hbar"><span class="l">?${esc(k)}</span><span class="v" style="width:auto">${v.toLocaleString()} URLs</span></div>`).join('') : '<p class="hint">None.</p>') +
      `<h4 style="margin:16px 0 6px">robots.txt</h4>` + r.robots.map(x => `<div class="hint">${esc(x.host)} (HTTP ${x.status})</div><pre style="max-height:220px;overflow:auto;background:var(--panel2);border-radius:6px">${esc(x.text || '(empty)')}</pre>`).join('');
  } else {
    const max = Math.max(1, ...r.response_times.map(d=>d[1]));
    R.innerHTML = `<h4 style="margin:4px 0 8px">Response times (HTML pages, time to first byte + headers)</h4>` + r.response_times.map(([k,v]) => `<div class="hbar"><span class="l">${esc(k)}</span><span class="b"><i style="width:${100*v/max}%"></i></span><span class="v">${v}</span></div>`).join('') +
      `<p class="hint">For real loading speed (LCP, CLS, INP) add a free PageSpeed Insights key in Configuration → PageSpeed.</p>`;
  }
}

// ---------- visualise ----------
$('#bViz').onclick = () => {
  openGen('Visualise', `<div style="display:flex;gap:8px;margin-bottom:8px"><select id="vizKind"><option value="crawl">Crawl tree (shortest click path)</option><option value="directory">Directory tree (URL folders)</option></select><span class="hint">Click a node to expand/collapse, drag to pan, scroll to zoom. Red = error, amber = non-indexable.</span></div><svg id="vizsvg"></svg>`, '', () => {
    $('#vizKind').onchange = drawViz; drawViz(); });
};
async function drawViz(){
  if (!window.d3) { $('#vizsvg').outerHTML = '<div class="empty">The chart library could not load (offline?).</div>'; return; }
  const data = await api('/api/tree?kind=' + $('#vizKind').value);
  const svg = d3.select('#vizsvg'); svg.selectAll('*').remove();
  const W = $('#vizsvg').clientWidth, H = $('#vizsvg').clientHeight;
  const g = svg.append('g'); svg.call(d3.zoom().scaleExtent([.1, 4]).on('zoom', e => g.attr('transform', e.transform)));
  const root = d3.hierarchy(data); root.x0 = H/2; root.y0 = 0;
  root.descendants().forEach(d => { if (d.depth >= 2 && d.children) { d._children = d.children; d.children = null; } });
  const tree = d3.tree().nodeSize([18, 220]);
  const color = d => { const s = d.data.status; if (s === 0 || s >= 400) return '#dc2626'; if (d.data.indexable === false) return '#ca8a04'; return '#4f46e5'; };
  const label = d => { const n = d.data.name || ''; if (/^https?:/.test(n)) { try { const u = new URL(n); return u.pathname + u.search; } catch(e){} } return n; };
  function update(src){
    tree(root); const nodes = root.descendants(), links = root.links();
    const node = g.selectAll('g.n').data(nodes, d => d.id || (d.id = Math.random()));
    const ne = node.enter().append('g').attr('class','n').attr('transform', `translate(${src.y0},${src.x0})`).style('cursor','pointer')
      .on('click', (e, d) => { if (d.children) { d._children = d.children; d.children = null; } else if (d._children) { d.children = d._children; d._children = null; } update(d); })
      .on('dblclick', (e, d) => { if (d.data.url) { $('#genModal').classList.remove('open'); jumpTo(d.data.url); } });
    ne.append('circle').attr('r', 5);
    ne.append('text').attr('dy', '0.32em').attr('x', 9).style('font-size', '11px').text(d => trunc(label(d), 38) + (d._children ? ` (+${d._children.length})` : ''));
    ne.append('title').text(d => (d.data.url || d.data.name) + (d.data.status != null ? ' [' + d.data.status + ']' : ''));
    const nu = ne.merge(node); nu.transition().duration(250).attr('transform', d => `translate(${d.y + 40},${d.x + H/2})`);
    nu.select('circle').attr('fill', d => d._children ? color(d) : '#fff').attr('stroke', color).attr('stroke-width', 2);
    nu.select('text').text(d => trunc(label(d), 38) + (d._children ? ` (+${d._children.length})` : ''));
    node.exit().remove();
    const link = g.selectAll('path.l').data(links, d => d.target.id);
    link.enter().insert('path', 'g').attr('class', 'l').attr('fill', 'none').attr('stroke', '#cfd4ea').merge(link)
      .attr('d', d => `M${d.source.y + 40},${d.source.x + H/2}C${(d.source.y + d.target.y)/2 + 40},${d.source.x + H/2} ${(d.source.y + d.target.y)/2 + 40},${d.target.x + H/2} ${d.target.y + 40},${d.target.x + H/2}`);
    link.exit().remove();
    nodes.forEach(d => { d.x0 = d.x; d.y0 = d.y; });
  }
  update(root);
}

// ---------- compare ----------
$('#bCompare').onclick = () => openCompare();
async function openCompare(preA, preB){
  const r = await api('/api/crawls');
  if (r.crawls.length < 2) return toast('You need at least two saved crawls to compare.');
  const opts = r.crawls.map(c => `<option value="${esc(c.id)}">${esc(c.id)}</option>`).join('');
  openGen('Compare crawls', `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span>Previous</span><select id="cmpA">${opts}</select><span>Current</span><select id="cmpB">${opts}</select><button class="pri" id="cmpGo">Compare</button></div>
    <p class="hint">Added = now in the filter, was crawled before but not in it. New = not crawled before. Removed = left the filter but still crawled. Missing = no longer crawled.</p><div id="cmpOut"></div>`, '', () => {
    $('#cmpA').selectedIndex = 1; $('#cmpB').selectedIndex = 0;
    if (preA) { $('#cmpA').value = preA; $('#cmpB').value = preB; }
    $('#cmpGo').onclick = async () => {
      const a = $('#cmpA').value, b = $('#cmpB').value; $('#cmpOut').innerHTML = '<div class="empty">Comparing…</div>';
      const x = await api(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
      if (x.error) { $('#cmpOut').innerHTML = `<div class="empty">${esc(x.error)}</div>`; return; }
      const f = x.filters.filter(f => f.previous || f.current).sort((p,q) => Math.abs(q.change) - Math.abs(p.change));
      $('#cmpOut').innerHTML = `<p>${x.summary.previous_urls} → ${x.summary.current_urls} URLs · ${x.summary.new_urls} new · ${x.summary.missing_urls} missing · ${x.changes.length} element changes
        <a class="ext" href="/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}&fmt=csv">filters CSV</a> · <a class="ext" href="/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}&fmt=changes">changes CSV</a></p>
        <div style="max-height:50vh;overflow:auto"><table><thead><tr><th>Filter</th><th>Type</th><th>Previous</th><th>Current</th><th>Change</th><th>Added</th><th>New</th><th>Removed</th><th>Missing</th></tr></thead><tbody>
        ${f.map((r,i) => `<tr data-i="${i}" style="cursor:pointer"><td>${esc(r.id.replace('|',': '))}</td><td>${r.type ? `<span class="tag t-${r.type}">${r.type}</span>` : ''}</td><td class="num">${r.previous}</td><td class="num">${r.current}</td>
        <td class="num" style="color:${r.change > 0 && r.type ? 'var(--issue)' : r.change < 0 && r.type ? 'var(--good)' : 'inherit'}">${r.change > 0 ? '+' : ''}${r.change}</td><td class="num">${r.added.length}</td><td class="num">${r.new.length}</td><td class="num">${r.removed.length}</td><td class="num">${r.missing.length}</td></tr>`).join('')}</tbody></table></div><div id="cmpDet"></div>`;
      $$('#cmpOut tr[data-i]').forEach(tr => tr.onclick = () => { const r = f[+tr.dataset.i];
        $('#cmpDet').innerHTML = `<h4>${esc(r.id.replace('|',': '))}</h4>` + ['added','new','removed','missing'].map(k => r[k].length ? `<b>${k[0].toUpperCase()+k.slice(1)} (${r[k].length})</b><pre style="max-height:160px;overflow:auto">${esc(r[k].join('\n'))}</pre>` : '').join(''); });
    };
    if (preA) $('#cmpGo').click();
  });
}

// ---------- resizable split ----------
(() => { const d = $('#drag'), tw = $('#tablewrap'), lo = $('#lower'); let y0, h0;
  d.onmousedown = e => { y0 = e.clientY; h0 = tw.getBoundingClientRect().height; document.onmousemove = ev => { const h = Math.max(80, h0 + ev.clientY - y0); tw.style.flex = `0 0 ${h}px`; lo.style.flex = '1 1 auto'; }; document.onmouseup = () => document.onmousemove = null; }; })();

// ---------- sites home: every website crawled, its latest audit and its history ----------
function showView(v){
  document.body.classList.toggle('v-sites', v === 'sites'); $('#bSites').classList.toggle('on', v === 'sites');
  try { history.replaceState(null, '', v === 'sites' ? '#sites' : '#audit'); } catch(e) {}
  clearTimeout(S.sitesT);
  if (v === 'sites') renderSites(); else tabArrows();
}
async function openAudit(id){
  if (id) { const x = await post('/api/open', {id}); if (x.error) return toast(x.error); }
  S.sel = null; S.offset = 0; S.lastDone = -1; S.rateHist = []; S.dashData = null;
  showView('audit'); selectTab('__dash'); poll(true);
}
$('#bSites').onclick = () => showView('sites');
$('#logo').onclick = () => showView('sites');
const BUSY = ['running','paused','analysing','pagespeed','queued','starting'];
const ago = t => { const s = Date.now()/1000 - t; if (s < 90) return 'just now'; if (s < 3600) return Math.round(s/60) + ' min ago';
  const d = Math.round((dayStart(Date.now()) - dayStart(t * 1000)) / 86400000);     // calendar days, like the date groups
  if (s < 86400 && d === 0) return Math.round(s/3600) + ' h ago'; return d <= 1 ? 'yesterday' : d + ' days ago'; };
const when = t => new Date(t * 1000).toLocaleString([], {day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit'});
// date buckets for the Sites page and audit history: Today, Yesterday, This week, then month by month
function dayStart(d){ const x = new Date(d); x.setHours(0, 0, 0, 0); return x.getTime(); }
function dateGroup(t){
  const today = dayStart(Date.now()), d = dayStart(t * 1000), days = Math.round((today - d) / 86400000);
  if (days <= 0) return 'Today';
  if (days === 1) return 'Yesterday';
  if (days < 7) return 'Earlier this week';
  return new Date(t * 1000).toLocaleDateString([], {month: 'long', year: 'numeric'});
}
const dayLabel = t => new Date(t * 1000).toLocaleDateString([], {weekday: 'long', day: 'numeric', month: 'short', year: 'numeric'});
function groupBy(list, key){ const out = []; list.forEach(x => { const k = key(x); const g = out.find(o => o.k === k); g ? g.items.push(x) : out.push({k, items: [x]}); }); return out; }
function trendSvg(cs){
  const pts = cs.filter(c => c.score != null).slice(0, 12).reverse();       // oldest -> newest
  if (pts.length < 2) return `<div class="trend"><div class="cap"><span>Health trend</span></div><div class="hint" style="margin-top:14px">${pts.length ? 'First audit. Re-crawl later to see the trend.' : cs[0] && cs[0].grade === 'Needs JS crawl' ? 'No score until a JavaScript-rendering crawl.' : 'No finished audit yet.'}</div></div>`;
  const W = 300, H = 70, px = i => 8 + i * (W - 16) / (pts.length - 1), py = v => H - 8 - v * (H - 16) / 100;
  const line = pts.map((c, i) => `${px(i)},${py(c.score)}`).join(' ');
  const first = pts[0].score, last = pts[pts.length - 1].score, d = last - first;
  return `<div class="trend"><div class="cap"><span>Health trend (${pts.length} audits)</span><span style="color:${d > 0 ? 'var(--good)' : d < 0 ? 'var(--issue)' : 'var(--mute)'};font-weight:700">${d > 0 ? '▲ +' + d : d < 0 ? '▼ ' + d : 'no change'}</span></div>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Health ${pts.map(c => c.score).join(', ')}">
    <line x1="0" x2="${W}" y1="${py(85)}" y2="${py(85)}" stroke="var(--line2)" stroke-dasharray="3 3"/>
    <polyline points="${line}" fill="none" stroke="${last >= 85 ? 'var(--good)' : last >= 60 ? 'var(--warn)' : 'var(--issue)'}" stroke-width="2" vector-effect="non-scaling-stroke"/>
    ${pts.map((c, i) => `<circle cx="${px(i)}" cy="${py(c.score)}" r="4" fill="var(--panel)" stroke="${c.score >= 85 ? 'var(--good)' : c.score >= 60 ? 'var(--warn)' : 'var(--issue)'}" stroke-width="2" vector-effect="non-scaling-stroke"><title>${esc(when(c.started_at))}: ${c.score} ${esc(c.grade)}</title></circle>`).join('')}</svg></div>`;
}
function dIssue(now, before){ if (before == null || now == null) return ''; const d = now - before; if (!d) return '';
  return ` <span style="color:${d > 0 ? 'var(--issue)' : 'var(--good)'}">${d > 0 ? '▲' : '▼'}${Math.abs(d)}</span>`; }
function siteCard(site){
  const cs = site.crawls, c = cs[0], last = cs.find(x => x.issues), prev = last && cs.slice(cs.indexOf(last) + 1).find(x => x.issues && x.rendering === last.rendering);   // like for like only
  const busy = BUSY.includes(c.state);
  const state = busy ? `<span class="badge run">${c.state === 'running' ? 'Crawling' : c.state === 'paused' ? 'Paused' : 'Analysing'}</span>`
    : c.state === 'interrupted' ? '<span class="badge bad">Interrupted</span>' : c.state === 'stopped' ? '<span class="badge bad">Stopped early</span>' : '';
  const prog = busy ? `<div><div class="meta" style="margin-bottom:4px">${(c.done||0).toLocaleString()} of ${(c.total||0).toLocaleString()} URLs</div><div class="sprog"><i style="width:${c.total ? Math.round(100*c.done/c.total) : 3}%"></i></div></div>` : '';
  const iss = (last && last.issues) || {};
  const pi = (prev && prev.issues) || {};
  return `<div class="card site" data-host="${esc(site.host)}">
    <div class="top"><div class="av">${esc(site.host[0] || '?')}</div><div style="min-width:0;flex:1"><div class="nm" title="${esc(site.start)}">${esc(site.host)}</div>
      <div class="meta">Last crawl ${esc(ago(c.started_at))} · ${(c.urls || c.done || 0).toLocaleString()} URLs · ${rlabel(c.rendering, 1)}${c.mode === 'list' ? ' · list' : ''}</div></div>${state}</div>
    ${prog}
    ${last ? `<div class="mid"><div class="ringsm">${ring(last.score, last.grade)}</div>${trendSvg(cs)}</div>
    <div class="counts"><div class="ci"><b>${nf(iss.Issue)}${dIssue(iss.Issue, pi.Issue)}</b>Issues</div><div class="cw"><b>${nf(iss.Warning)}${dIssue(iss.Warning, pi.Warning)}</b>Warnings</div><div class="co"><b>${nf(iss.Opportunity)}</b>Opportunities</div></div>
    ${last.top && last.top.length ? `<div class="tops">${last.top.map(t => `<div><span><span class="tag t-${esc(t.type)}">${esc(t.type[0])}</span>${esc(t.name)}</span><b style="color:var(--${TYPECOL[t.type] || 'ink'})">${nf(t.count)}</b></div>`).join('')}</div>` : ''}`
    : busy ? '' : '<div class="hint">This crawl has not been analysed yet. Open it and press Resume crawl.</div>'}
    <div class="acts"><button class="pri" data-open="${esc((last || c).id)}">Open audit</button>
      <button data-re="${esc(c.id)}" ${busy ? 'disabled' : ''} title="New crawl with the same settings as the last one">Re-crawl</button>
      ${last && last.grade === 'Needs JS crawl' && !busy ? `<button data-js="${esc(last.id)}" title="Render the pages in Chrome to get a real score">Run JavaScript crawl</button>` : ''}
      <button data-hist="${esc(site.host)}">History (${cs.length})</button>
      ${prev ? `<button data-cmp="${esc(prev.id)}|${esc(last.id)}" title="What changed since the audit before">Compare with previous</button>` : ''}</div></div>`;
}
async function renderSites(){
  const el = $('#sites');
  const r = await api('/api/sites').catch(() => ({sites: []}));
  S.sites = r.sites;
  const scored = r.sites.map(x => x.crawls.find(c => c.issues)).filter(c => c && c.score != null);
  const avg = scored.length ? Math.round(scored.reduce((a, c) => a + c.score, 0) / scored.length) : null;
  el.innerHTML = `<div class="shead"><div><h2>Sites</h2><div class="sub">Every website you have crawled, with its latest audit and history.</div></div><span style="flex:1"></span>
      <button class="pri" id="sAdd">+ New audit</button></div>` +
    (r.sites.length ? `<div class="stotals"><div class="kpi"><b>${r.sites.length}</b><span>sites</span></div>
      <div class="kpi"><b>${r.sites.reduce((a, x) => a + x.crawls.length, 0)}</b><span>audits saved</span></div>
      <div class="kpi"><b>${avg ?? '–'}</b><span>average health</span></div>
      <div class="kpi"><b>${r.running} / ${r.max_running}</b><span>crawls running now</span></div></div>
      ${groupBy([...r.sites].sort((a, b) => (b.crawls[0].started_at || 0) - (a.crawls[0].started_at || 0)),
                x => BUSY.includes(x.crawls[0].state) ? 'Running now' : dateGroup(x.crawls[0].started_at || 0))
        .map(g => `<div class="sgroup"><h3>${esc(g.k)} <span>${g.items.length} site${g.items.length === 1 ? '' : 's'}</span></h3><div class="sgrid">${g.items.map(siteCard).join('')}</div></div>`).join('')}`
    : `<div class="card" style="max-width:640px"><h3>No sites yet</h3><p>1. Pick a <b>Preset</b> for the job, or keep the defaults.</p><p>2. Type the site's address in the box at the top and press <b>Start</b>.</p>
      <p>Each site you crawl gets a card here with its health score, trend and every past audit.</p></div>`);
  $('#sAdd').onclick = () => { $('#url').value = ''; $('#mode').value = 'spider'; $('#url').focus(); toast('Type the site address in the box at the top and press Start.'); };
  $$('#sites [data-open]').forEach(b => b.onclick = () => openAudit(b.dataset.open));
  $$('#sites [data-re]').forEach(b => b.onclick = async () => { b.disabled = true; const x = await post('/api/recrawl', {id: b.dataset.re});
    if (x.error) { b.disabled = false; return toast(x.error); } toast('Re-crawl started with the same settings.'); renderSites(); });
  $$('#sites [data-hist]').forEach(b => b.onclick = () => siteHistory(b.dataset.hist));
  $$('#sites [data-js]').forEach(b => b.onclick = () => jsRecrawl(b.dataset.js));
  $$('#sites [data-cmp]').forEach(b => b.onclick = () => { const [a, c] = b.dataset.cmp.split('|'); openCompare(a, c); });
  clearTimeout(S.sitesT);
  if (r.sites.some(x => BUSY.includes(x.crawls[0].state)) && document.body.classList.contains('v-sites')) S.sitesT = setTimeout(renderSites, 4000);
}
async function jsRecrawl(id){
  const x = await post('/api/recrawl', {id, js: true}); if (x.error) return toast(x.error);
  toast('Smart crawl started: HTML for every page, Chrome where the HTML is missing the H1 or text.'); openAudit(null);
}
function siteHistory(host){
  const site = (S.sites || []).find(x => x.host === host); if (!site) return;
  const cs = site.crawls;
  const row = (c, i) => { const p = cs.slice(i + 1).find(x => x.issues), iss = c.issues || {};
    return `<tr><td>${esc(when(c.started_at))}</td><td class="num">${(c.urls || c.done || 0).toLocaleString()}</td><td>${rlabel(c.rendering)}</td>
      <td class="num"><b>${c.score ?? '–'}</b> ${esc(c.grade || (BUSY.includes(c.state) ? 'running' : c.state))}</td>
      <td class="num" style="color:var(--issue)">${c.issues ? nf(iss.Issue) : ''}</td><td class="num" style="color:var(--warn)">${c.issues ? nf(iss.Warning) : ''}</td><td class="num" style="color:var(--opp)">${c.issues ? nf(iss.Opportunity) : ''}</td>
      <td class="acts"><button data-open="${esc(c.id)}">Open</button>${p && c.issues ? `<button data-cmp="${esc(p.id)}|${esc(c.id)}">Compare with previous</button>` : ''}
      <button data-del="${esc(c.id)}" ${BUSY.includes(c.state) ? 'disabled' : ''}>Delete</button></td></tr>`; };
  openGen(host + ': audit history', `<div style="overflow:auto"><table class="hist"><thead><tr><th>Crawled</th><th>URLs</th><th>Mode</th><th>Health</th><th>Issues</th><th>Warnings</th><th>Opps</th><th></th></tr></thead>
    <tbody>${cs.map((c, i) => (i === 0 || dayLabel(c.started_at) !== dayLabel(cs[i - 1].started_at)
      ? `<tr class="hday"><td colspan="8">${esc(dateGroup(c.started_at) === 'Today' || dateGroup(c.started_at) === 'Yesterday' ? dateGroup(c.started_at) + ', ' + dayLabel(c.started_at) : dayLabel(c.started_at))}</td></tr>` : '') + row(c, i)).join('')}</tbody></table></div>`, `<button id="hDelSite" style="margin-right:auto;color:var(--issue)">Remove site and all its audits</button>`, () => {
    $$('#genBody [data-open]').forEach(b => b.onclick = () => { $('#genModal').classList.remove('open'); openAudit(b.dataset.open); });
    $$('#genBody [data-cmp]').forEach(b => b.onclick = () => { const [a, c] = b.dataset.cmp.split('|'); openCompare(a, c); });
    $$('#genBody [data-del]').forEach(b => b.onclick = async () => { if (!confirm('Delete this audit? This cannot be undone.')) return;
      const x = await post('/api/delete', {id: b.dataset.del}); if (x.error) return toast(x.error); b.closest('tr').remove(); renderSites(); });
    $('#hDelSite').onclick = async () => { if (!confirm('Remove ' + host + ' and all ' + cs.length + ' of its audits? This cannot be undone.')) return;
      const x = await post('/api/delete_site', {host}); if (x.error) return toast(x.error); $('#genModal').classList.remove('open'); renderSites(); };
  });
}

// ---------- boot ----------
(async () => {
  const d = await api('/api/defaults'); S.defaults = d.config; S.cfg = loadCfg();
  $('[data-k=user_agent]').innerHTML = d.ua.map(u => `<option value="${u}">${u}</option>`).join('');
  setupCfgNav(); loadReports(); showDash(true); poll(true);
  if (location.hash === '#audit') { const st = await api('/api/status'); if (st.state !== 'none') return showView('audit'); }
  showView('sites');
})();

// ---------- tab strips: no scrollbar; arrows and the mouse wheel scroll them sideways ----------
function tabArrows(){ const t = $('#tabs'); $('#tL').classList.toggle('show', t.scrollLeft > 2);
  $('#tR').classList.toggle('show', t.scrollLeft + t.clientWidth < t.scrollWidth - 2); }
$('#tL').onclick = () => $('#tabs').scrollBy({left: -$('#tabs').clientWidth * .7, behavior: 'smooth'});
$('#tR').onclick = () => $('#tabs').scrollBy({left: $('#tabs').clientWidth * .7, behavior: 'smooth'});
$('#tabs').addEventListener('scroll', tabArrows);
window.addEventListener('resize', tabArrows);
['#tabs', '#ltabs'].forEach(sel => $(sel).addEventListener('wheel', e => {
  if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { $(sel).scrollLeft += e.deltaY; e.preventDefault(); } }, {passive: false}));
