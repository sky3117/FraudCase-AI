/* FraudCase frontend - plain JavaScript, no build step. */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const S = { analyst: localStorage.getItem('analyst') || 'Shailesh', cur: null, scrollTo: null, status: null, filter: 'all' };

const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  net: '<circle cx="6" cy="6" r="2.2"/><circle cx="18" cy="8" r="2.2"/><circle cx="12" cy="18" r="2.2"/><path d="M7.7 7.4l3.2 8.8M16.5 9.9l-3.3 6.3M8 6.4l8 1.3"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/>',
  user: '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20c0-3.8 3.4-6 7.5-6s7.5 2.2 7.5 6"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  play: '<path d="M7 5l12 7-12 7z"/>',
  ok: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
  no: '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
};
function icons(root = document) { $$('i[data-i]', root).forEach(e => { if (!e.firstChild) e.innerHTML = `<svg viewBox="0 0 24 24">${ICONS[e.dataset.i] || ''}</svg>`; }); }
const ico = n => `<svg viewBox="0 0 24 24" style="fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round">${ICONS[n]}</svg>`;

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const inr = n => n == null ? '-' : '₹' + Number(n).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const dateOf = iso => { const d = iso.slice(0, 10).split('-'); return `${+d[2]} ${MONTHS[+d[1] - 1]} ${d[0]}`; };
const timeOf = iso => iso.slice(11, 19);
const when = iso => iso ? `${dateOf(iso)}, ${timeOf(iso)}` : '-';
const short = id => id.length > 20 ? id.slice(0, 18) + '…' : id;

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch (e) { /* ignore */ }
    throw new Error(msg);
  }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r;
}
const post = (path, obj = {}) => { const f = new FormData(); Object.entries(obj).forEach(([k, v]) => f.append(k, v)); return api(path, { method: 'POST', body: f }); };

function toast(msg, err) {
  const t = document.createElement('div');
  t.className = 'toast' + (err ? ' err' : '');
  t.textContent = msg;
  $('#toasts').append(t);
  setTimeout(() => t.remove(), err ? 7000 : 3800);
}
async function busy(btn, label, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${label}`;
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.innerHTML = old; }
}
const view = html => { const v = $('#view'); v.innerHTML = html; icons(v); return v; };
const band = b => b ? `<span class="pill ${b.toLowerCase()}">${b}</span>` : '<span class="pill">Not analysed</span>';
const statusPill = (key, label) => `<span class="pill ${{ approved: 'ok', escalated: 'bad', more_info_needed: 'warn', pending_review: 'warn', analysis_ready: 'gold', closed: '' }[key] || ''}">${esc(label)}</span>`;
const refChip = r => `<a class="ref" data-ref="${esc(r)}" href="javascript:void 0">${esc(short(r))}</a>`;

/* ------------------------------------------------------------ voice recorder + dropzone helpers */
function makeRecorder(host, onBlob) {
  let rec = null, chunks = [], stream = null;
  host.innerHTML = '<button type="button" class="btn quiet sm" data-rec>' + ico('mic').replace('<svg', '<svg width="16" height="16"') + ' Record voice complaint</button><span class="muted" data-recmsg></span>';
  const btn = $('[data-rec]', host), msg = $('[data-recmsg]', host);
  btn.onclick = async () => {
    if (rec && rec.state === 'recording') { rec.stop(); return; }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      rec = new MediaRecorder(stream); chunks = [];
      rec.ondataavailable = e => chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach(t => t.stop());
        const blob = new Blob(chunks, { type: rec.mimeType || 'audio/webm' });
        onBlob(new File([blob], `voice-complaint-${Date.now()}.webm`, { type: blob.type }));
        btn.innerHTML = ico('mic').replace('<svg', '<svg width="16" height="16"') + ' Record again'; msg.textContent = 'Voice note added.';
      };
      rec.start(); btn.innerHTML = '<span class="rec-dot"></span> Stop recording'; msg.textContent = 'Recording…';
    } catch (e) { toast('Microphone unavailable: ' + e.message + '. You can upload an audio file instead.', true); }
  };
}
function makeDrop(host, files, accept) {
  host.innerHTML = `<div class="drop" tabindex="0" role="button">Drop files here or click to choose<br><small>${accept}</small><input type="file" multiple hidden></div><div class="filelist"></div>`;
  const drop = $('.drop', host), input = $('input', host), list = $('.filelist', host);
  const paint = () => { list.innerHTML = files.map((f, i) => `<div><span>${esc(f.name)} <span class="muted">${(f.size / 1024).toFixed(1)} KB</span></span><button type="button" data-rm="${i}" aria-label="Remove">remove</button></div>`).join(''); };
  const add = fl => { [...fl].forEach(f => files.push(f)); paint(); };
  drop.onclick = () => input.click();
  drop.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } };
  input.onchange = () => { add(input.files); input.value = ''; };
  ['dragover', 'dragenter'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => add(e.dataTransfer.files));
  list.onclick = e => { const b = e.target.closest('[data-rm]'); if (b) { files.splice(+b.dataset.rm, 1); paint(); } };
  return { add, paint };
}
function speak(text, lang) {
  if (!('speechSynthesis' in window)) return toast('This browser has no speech output.', true);
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text); u.lang = { en: 'en-IN', hi: 'hi-IN', pa: 'pa-IN' }[lang] || 'en-IN'; speechSynthesis.speak(u);
}
async function playAudio(url, text, lang) {
  try {
    const r = await fetch(url); if (!r.ok) throw new Error('tts');
    const a = new Audio(URL.createObjectURL(await r.blob())); await a.play(); toast('Playing audio generated by Nexus text-to-speech');
  } catch (e) { speak(text, lang); toast('Nexus voice not available, using the browser voice'); }
}

/* ------------------------------------------------------------ router */
const routes = [
  [/^#\/dashboard$/, 'dashboard', dashboard], [/^#\/cases$/, 'cases', casesList], [/^#\/new$/, 'new', newCase],
  [/^#\/case\/([^/]+)(?:\/(\w+))?$/, 'cases', caseView], [/^#\/patterns$/, 'patterns', patternsView],
  [/^#\/rules$/, 'rules', rulesView], [/^#\/settings$/, 'settings', settingsView], [/^#\/portal$/, 'portal', portalView],
];
async function route() {
  const h = location.hash || '#/dashboard';
  document.body.classList.toggle('portal', h.startsWith('#/portal'));
  for (const [rx, nav, fn] of routes) {
    const m = h.match(rx);
    if (m) {
      $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.nav === nav));
      $('#view').onclick = null; $('#view').onsubmit = null;
      try { await fn(...m.slice(1)); } catch (e) { view(`<div class="empty"><h2>Something went wrong</h2><p>${esc(e.message)}</p><p style="margin-top:16px"><a class="btn ghost" href="#/dashboard">Back to dashboard</a></p></div>`); }
      if (S.scrollTo) { const el = document.getElementById(S.scrollTo); if (el) { el.scrollIntoView({ block: 'center' }); el.classList.add('flash'); } S.scrollTo = null; } else window.scrollTo(0, 0);
      return;
    }
  }
  location.hash = '#/dashboard';
}
window.addEventListener('hashchange', route);

/* ------------------------------------------------------------ dashboard */
async function dashboard() {
  const st = await api('/api/stats');
  if (!st.total) {
    return view(`<div class="empty"><h2>No cases yet</h2><p>Open a case from scratch, or load the four sample cases to see the full flow straight away.</p>
      <p style="margin-top:20px" class="row" ><button class="btn" data-act="seed">Load the four sample cases</button><a class="btn ghost" href="#/new">New case</a></p></div>`)
      .onclick = async e => { const b = e.target.closest('[data-act=seed]'); if (b) await busy(b, 'Loading samples', async () => { await api('/api/demo/load-all', { method: 'POST' }); route(); }); };
  }
  const max = Math.max(1, ...Object.values(st.distribution));
  const maxR = Math.max(1, ...Object.values(st.rule_hits), 1);
  const dist = Object.entries(st.distribution).filter(([k]) => k !== 'Not analysed' || st.distribution[k]).map(([k, v]) => `<div class="bar ${k.toLowerCase()}"><span>${k}</span><div><i style="width:${v / max * 100}%"></i></div><b>${v}</b></div>`).join('');
  const rules = Object.entries(st.rule_hits).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<div class="bar"><span>${esc(k)}</span><div><i style="width:${v / maxR * 100}%"></i></div><b>${v}</b></div>`).join('') || '<p class="muted">No rules triggered yet.</p>';
  view(`
    <div class="page-head"><div><h1>Fraud desk</h1><p>Every case below is a draft for you to review. Nothing here declares fraud, contacts a customer or moves money until an analyst decides.</p></div>
      <div class="row"><a class="btn" href="#/new">Open a new case</a></div></div>
    <div class="kpis"><div><b>${st.total}</b><span>Cases on file</span></div><div><b>${st.awaiting_review}</b><span>Waiting for analyst review</span></div>
      <div class="${st.high_risk ? 'alert' : ''}"><b>${st.high_risk}</b><span>High or critical indicator score</span></div>
      <div class="${st.open_discrepancies ? 'alert' : ''}"><b>${st.open_discrepancies}</b><span>Contradictions still open</span></div></div>
    ${st.patterns ? `<div class="banner" style="margin-top:20px"><div><b>${st.patterns} cross-case pattern${st.patterns > 1 ? 's' : ''} found.</b> The same payee or caller shows up in more than one complaint. <a href="#/patterns">Review patterns</a></div></div>` : ''}
    <div class="grid2" style="margin-top:20px">
      <div class="panel"><h3>Indicator score bands</h3><div class="bars">${dist}</div></div>
      <div class="panel"><h3>Rules that triggered most</h3><div class="bars">${rules}</div></div></div>
    <div class="sec-title"><h2>Recent cases</h2><a href="#/cases">All cases</a></div>${caseTable(st.recent)}`);
  $('#view').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) location.hash = '#/case/' + tr.dataset.id; };
}
function caseTable(rows) {
  if (!rows.length) return '<div class="panel empty">No cases match.</div>';
  return `<div class="panel flush scroll-x"><table><thead><tr><th>Case</th><th>Customer</th><th>Status</th><th>Indicator score</th><th>Evidence</th><th>Updated</th></tr></thead><tbody>${rows.map(c => `
    <tr class="click" data-id="${esc(c.id)}"><td class="mono">${esc(c.id)}</td><td>${esc(c.customer_name)}<br><small class="muted">${c.source === 'portal' ? 'Submitted by customer' : 'Opened by analyst'}</small></td>
    <td>${statusPill(c.status, c.status_label)}</td><td>${band(c.risk_band)} <span class="muted">${c.risk_score ?? ''}</span></td><td>${c.evidence_count} item${c.evidence_count === 1 ? '' : 's'}</td><td>${when(c.updated_at)}</td></tr>`).join('')}</tbody></table></div>`;
}

/* ------------------------------------------------------------ cases list */
async function casesList() {
  const all = await api('/api/cases');
  const draw = () => {
    const q = ($('#q')?.value || '').toLowerCase(), st = $('#stf')?.value || '';
    const rows = all.filter(c => (!q || (c.id + c.customer_name).toLowerCase().includes(q)) && (!st || c.status === st));
    $('#tbl').innerHTML = caseTable(rows);
  };
  const statuses = [...new Set(all.map(c => c.status))];
  view(`<div class="page-head"><div><h1>Cases</h1><p>${all.length} case${all.length === 1 ? '' : 's'} on file.</p></div><a class="btn" href="#/new">Open a new case</a></div>
    <div class="row" style="margin-bottom:16px"><input id="q" placeholder="Search by case reference or customer" style="max-width:340px"><select id="stf" style="max-width:240px"><option value="">Every status</option>${statuses.map(s => `<option value="${s}">${s.replace(/_/g, ' ')}</option>`).join('')}</select></div><div id="tbl"></div>`);
  draw();
  $('#q').oninput = draw; $('#stf').onchange = draw;
  $('#view').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) location.hash = '#/case/' + tr.dataset.id; };
}

/* ------------------------------------------------------------ new case */
const SAMPLES = [
  [1, 'Meera Sharma', 'The scenario from the brief: a KYC call, a shared OTP and ₹48,000 gone in three UPI debits. Evidence agrees.'],
  [2, 'Arjun Verma', 'Screenshots contradict the bank record on amount, time and payee name. Use this for the contradiction demo.'],
  [3, 'Neha Gupta', 'Two debits to the same payee as Meera Sharma, so a cross-case pattern appears.'],
  [4, 'Karan Mehta', 'One unrecognised ₹1,850 debit. Shows a low indicator score.'],
];
async function newCase() {
  const files = [];
  view(`<div class="page-head"><div><h1>Open a new case</h1><p>Add whatever evidence you have: the transaction CSV, payment screenshots, SMS images and the customer's complaint as text or a voice note. Gaps are fine, they are listed for you rather than guessed.</p></div></div>
    <div class="grid2" style="grid-template-columns:1.5fr 1fr;align-items:start">
    <form class="panel" id="nf"><div class="form-grid">
      <label class="f">Customer name<input name="customer_name" required placeholder="As on the account"></label>
      <label class="f">Customer mobile<input name="phone" placeholder="Used to look up status in the portal"></label>
      <label class="f">Incident date<input name="incident_date" type="date"></label>
      <label class="f">Update language<select name="lang"><option value="en">English</option><option value="hi">हिन्दी</option><option value="pa">ਪੰਜਾਬੀ</option></select></label>
      <label class="f full">Complaint (typed or pasted; Hindi, English or Hinglish)<textarea name="complaint_text" placeholder="What the customer reported, in their own words"></textarea></label>
      <div class="full"><div id="rec"></div></div>
      <div class="full"><div id="drop"></div></div>
      <div class="full row"><button class="btn" type="submit">Create case and analyse</button><span class="muted" id="prog"></span></div></div></form>
    <div><div class="panel"><h3>Start from a sample</h3><p class="muted" style="margin-bottom:14px">Each sample loads a transaction CSV, mock screenshots and a complaint, then runs the analysis.</p>
      ${SAMPLES.map(([n, nm, d]) => `<div style="padding:12px 0;border-top:1px solid var(--line)"><b>${nm}</b><p class="muted" style="font-size:13.5px;margin:3px 0 8px">${d}</p>
      <div class="row"><button class="btn ghost sm" data-demo="${n}">Load this case</button><button class="btn quiet sm" data-fill="${n}">Fill the form with its files</button></div></div>`).join('')}
      <p class="muted" style="font-size:13px;margin-top:6px">"Fill the form" mimics a real upload: it adds the CSV, screenshots and complaint to the form so you can press Create yourself.</p></div></div></div>`);
  makeRecorder($('#rec'), f => { files.push(f); dz.paint(); });
  const dz = makeDrop($('#drop'), files, 'Transactions CSV, payment screenshots, SMS images, audio (wav, mp3, m4a, webm), or a .txt complaint');
  $('#view').onclick = async e => {
    const f2 = e.target.closest('[data-fill]');
    if (f2) return busy(f2, 'Fetching files', async () => { const n = f2.dataset.fill, m = await api(`/api/sample/${n}/manifest.json`), fm = $('#nf'); fm.customer_name.value = m.customer_name; fm.phone.value = m.phone; fm.incident_date.value = m.incident_date; files.length = 0;
      for (const name of m.files) { const r = await fetch(`/api/sample/${n}/${name}`); if (name === 'complaint.txt') fm.complaint_text.value = await r.text(); else files.push(new File([await r.blob()], name)); } dz.paint(); toast('Form filled. Press Create case and analyse.'); });
    const b = e.target.closest('[data-demo]'); if (!b) return;
    await busy(b, 'Loading', async () => { const r = await api('/api/demo/load/' + b.dataset.demo, { method: 'POST' }); location.hash = `#/case/${r.id}/timeline`; });
  };
  $('#nf').onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(e.target); fd.append('source', 'analyst'); const btn = $('button[type=submit]', e.target);
    await busy(btn, 'Working', async () => {
      $('#prog').textContent = 'Creating case…';
      const { id } = await api('/api/cases', { method: 'POST', body: fd });
      if (files.length) {
        $('#prog').textContent = 'Reading evidence…'; const f2 = new FormData(); files.forEach(f => f2.append('files', f)); f2.append('actor', S.analyst);
        const r = await api(`/api/cases/${id}/evidence`, { method: 'POST', body: f2 });
        r.errors.forEach(x => toast(`${x.file}: ${x.error}`, true));
      }
      $('#prog').textContent = 'Building timeline and rules…'; await post(`/api/cases/${id}/analyze`, { actor: S.analyst });
      location.hash = `#/case/${id}/timeline`;
    });
  };
}

/* ------------------------------------------------------------ case workspace */
function gauge(score, b) {
  const c = 2 * Math.PI * 34, col = { Low: 'var(--ok)', Medium: 'var(--gold)', High: 'var(--bad)', Critical: 'var(--bad)' }[b] || 'var(--muted)';
  return `<div class="gauge"><svg viewBox="0 0 84 84"><circle cx="42" cy="42" r="34" fill="none" stroke="var(--line)" stroke-width="8"/><circle cx="42" cy="42" r="34" fill="none" stroke="${col}" stroke-width="8" stroke-linecap="round" stroke-dasharray="${(score || 0) / 100 * c} ${c}"/></svg>
    <div><span class="g-num">${score ?? '-'}</span><span class="muted"> / 100</span><small>${b ? b + ' indicator score' : 'Not analysed yet'}<br>Advisory, not a verdict</small></div></div>`;
}
const chips = refs => (refs || []).map(refChip).join('');
function discRefs(d) { const r = []; d.values.forEach(v => (v.source.match(/T:[^\s,]+|E\d+(?:\.\d+)?/g) || []).forEach(x => r.push(x))); return [...new Set(r)]; }

async function caseView(id, tab = 'overview') {
  const d = await api(`/api/cases/${encodeURIComponent(id)}`); S.cur = d;
  const c = d.case, a = d.analysis, openD = a ? a.discrepancies.filter(x => x.status === 'open' && x.type !== 'MISSING_INFO').length : 0;
  const tabs = [['overview', 'Overview'], ['evidence', 'Evidence'], ['timeline', 'Timeline'], ['discrepancies', 'Discrepancies' + (openD ? ` (${openD})` : '')], ['risk', 'Risk rules'], ['report', 'Report'], ['review', 'Review and update'], ['evaluation', 'Evaluation'], ['audit', 'Audit log']];
  let body = '';
  const T = { overview: tabOverview, evidence: tabEvidence, timeline: tabTimeline, discrepancies: tabDisc, risk: tabRisk, report: tabReport, review: tabReview, evaluation: tabEval, audit: tabAudit }[tab] || tabOverview;
  body = await T(d);
  view(`<a href="#/cases" class="muted">All cases</a>
    <div class="case-head" style="margin-top:10px"><div><h1>${esc(c.customer_name)}</h1>
      <div class="meta"><span class="mono">${esc(c.id)}</span>${statusPill(c.status, c.status_label)}<span>Opened ${when(c.created_at)}</span>${c.customer_phone ? `<span>${esc(c.customer_phone)}</span>` : ''}</div>
      <div class="row" style="margin-top:16px"><button class="btn sm" data-act="analyze">Run analysis again</button><button class="btn ghost sm" data-act="report">${d.report ? 'Regenerate report' : 'Generate report'}</button>
      ${d.report ? `<a class="btn quiet sm" target="_blank" href="/api/cases/${encodeURIComponent(c.id)}/report/export">Printable report</a>` : ''}</div></div>
      ${gauge(a?.risk.score, a?.risk.band)}</div>
    <div class="advisory">This workspace organises evidence and applies transparent rules. It never declares fraud, accuses anyone, promises refunds or touches accounts. Every conclusion is yours to make.</div>
    <nav class="tabs">${tabs.map(([k, l]) => `<a href="#/case/${encodeURIComponent(c.id)}/${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</nav>${body}`);
  bindCase(d, tab);
}
function bindCase(d, tab) {
  const id = d.case.id, v = $('#view'), reload = () => route();
  v.onclick = async e => {
    const r = e.target.closest('[data-ref]');
    if (r) { const ref = r.dataset.ref; S.scrollTo = (ref.startsWith('E') ? 'ev-' : 'tl-') + ref.split('.')[0].replace(/[^\w-]/g, '_'); const t = ref.startsWith('E') ? 'evidence' : 'timeline'; if (location.hash.endsWith('/' + t)) { route(); } else location.hash = `#/case/${id}/${t}`; return; }
    const b = e.target.closest('[data-act]'); if (!b) return;
    const act = b.dataset.act;
    if (act === 'analyze') await busy(b, 'Analysing', async () => { await post(`/api/cases/${id}/analyze`, { actor: S.analyst }); toast('Analysis refreshed'); reload(); });
    if (act === 'report') await busy(b, 'Writing report', async () => { await post(`/api/cases/${id}/report`, { actor: S.analyst }); toast('Draft report generated'); location.hash = `#/case/${id}/report`; if (tab === 'report') reload(); });
    if (act === 'filter') { S.filter = b.dataset.f; reload(); }
    if (act === 'ack') { const note = $(`#note-${b.dataset.did}`).value; await busy(b, 'Saving', async () => { await post(`/api/cases/${id}/discrepancies/${b.dataset.did}/acknowledge`, { note, analyst: S.analyst }); toast('Note recorded. Both values stay on file.'); reload(); }); }
    if (act === 'transcript') { const t = $(`#tr-${b.dataset.ref}`).value; await busy(b, 'Reading', async () => { await post(`/api/cases/${id}/evidence/${b.dataset.ref}/transcript`, { transcript: t }); await post(`/api/cases/${id}/analyze`, { actor: S.analyst }); reload(); }); }
    if (act === 'complaint') { const t = $('#cmpl').value; await busy(b, 'Saving', async () => { await post(`/api/cases/${id}/complaint`, { text: t, actor: S.analyst }); await post(`/api/cases/${id}/analyze`, { actor: S.analyst }); toast('Complaint updated and analysis refreshed'); reload(); }); }
    if (act === 'addfiles') { const files = S.addFiles || []; if (!files.length) return toast('Choose files first', true); await busy(b, 'Reading evidence', async () => { const f = new FormData(); files.forEach(x => f.append('files', x)); f.append('actor', S.analyst); const r = await api(`/api/cases/${id}/evidence`, { method: 'POST', body: f }); r.errors.forEach(x => toast(`${x.file}: ${x.error}`, true)); S.addFiles = []; await post(`/api/cases/${id}/analyze`, { actor: S.analyst }); reload(); }); }
    if (act === 'editvals') { const box = b.closest('details'), o = { analyst: S.analyst }; $$('[data-f]', box).forEach(i => o[i.dataset.f] = i.value); await busy(b, 'Saving', async () => { await post(`/api/cases/${id}/evidence/${b.dataset.ref}/values`, o); await post(`/api/cases/${id}/analyze`, { actor: S.analyst }); toast('Values saved. The original reading stays in the audit log.'); reload(); }); }
    if (act === 'draft') loadDraft();
    if (act === 'publish') await busy(b, 'Publishing', async () => { await post(`/api/cases/${id}/update/publish`, { lang: $('#ulang').value, text: $('#utext').value, analyst: S.analyst }); toast('Update approved and published to the customer portal'); reload(); });
    if (act === 'listen') { const lang = b.dataset.lang || $('#ulang').value; const txt = b.dataset.text ?? $('#utext').value; playAudio(`/api/cases/${id}/update/audio${b.dataset.uid ? '?id=' + b.dataset.uid : ''}`, txt, lang); }
    if (act === 'delete') { if (confirm('Delete this case and all its evidence?')) { await api(`/api/cases/${id}`, { method: 'DELETE' }); location.hash = '#/cases'; } }
  };
  v.onsubmit = async e => {
    e.preventDefault();
    if (e.target.id === 'rf') { const fd = new FormData(e.target); fd.append('analyst', S.analyst); await busy($('button', e.target), 'Recording', async () => { await api(`/api/cases/${id}/review`, { method: 'POST', body: fd }); toast('Decision recorded in the audit log'); reload(); }); }
  };
  const ul = $('#ulang'); if (ul) { ul.onchange = loadDraft; if (!$('#utext').value) loadDraft(); }
  async function loadDraft() { const r = await api(`/api/cases/${id}/update/draft?lang=${$('#ulang').value}`); $('#utext').value = r.text; }
  const dz = $('#adddrop'); if (dz) { S.addFiles = []; makeDrop(dz, S.addFiles, 'CSV, screenshots, SMS images, audio, .txt'); const rc = $('#addrec'); if (rc) makeRecorder(rc, f => { S.addFiles.push(f); toast('Voice note added to the upload list'); }); }
}

/* ---- incident-at-a-glance chart */
function burstChart(d) {
  const a = d.analysis, by = Object.fromEntries(d.transactions.map(t => [t.txn_id, t]));
  const tx = a.incident_txn_ids.map(i => by[i]).filter(t => t && t.direction === 'debit').sort((x, y) => x.ts.localeCompare(y.ts));
  if (!tx.length) return '';
  const sms = a.timeline.filter(e => e.kind === 'sms' && e.ts && Math.abs(new Date(e.ts) - new Date(tx[0].ts)) < 3600e3);
  const bad = new Set(a.discrepancies.filter(x => x.txn_id).map(x => x.txn_id));
  const ms = [...tx.map(t => +new Date(t.ts)), ...sms.map(e => +new Date(e.ts))], t0 = Math.min(...ms), t1 = Math.max(...ms), span = Math.max(t1 - t0, 1000);
  const W = 860, L = 70, R = 70, base = 168, maxA = Math.max(...tx.map(t => t.amount)), X = m => ms.length === 1 || t1 === t0 ? W / 2 : L + (m - t0) / span * (W - L - R);
  const dur = s => `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, '0')}s`;
  let g = `<line x1="30" x2="${W - 30}" y1="${base}" y2="${base}" style="stroke:var(--line);stroke-width:2"/>`;
  sms.forEach(e => { const x = X(+new Date(e.ts)); g += `<line x1="${x}" x2="${x}" y1="40" y2="${base}" style="stroke:var(--ok);stroke-width:1.5;stroke-dasharray:4 4"/><circle cx="${x}" cy="${base}" r="6" style="fill:var(--ok)"/><text x="${x}" y="30" text-anchor="middle" style="fill:var(--ok);font:600 13px var(--sans)">OTP SMS</text><text x="${x}" y="${base + 22}" text-anchor="middle" style="fill:var(--muted);font:12px var(--mono)">${timeOf(e.ts)}</text>`; });
  tx.forEach(t => { const x = X(+new Date(t.ts)), h = 24 + t.amount / maxA * 96, flagged = bad.has(t.txn_id);
    g += `<rect x="${x - 19}" y="${base - h}" width="38" height="${h}" rx="5" style="fill:${flagged ? 'rgba(224,108,117,.25)' : 'var(--gold)'};${flagged ? 'stroke:var(--bad);stroke-width:2;stroke-dasharray:5 3' : ''}"/>
      <text x="${x}" y="${base - h - 8}" text-anchor="middle" style="fill:var(--text);font:600 14px var(--serif)">${inr(t.amount)}</text><text x="${x}" y="${base + 22}" text-anchor="middle" style="fill:var(--muted);font:12px var(--mono)">${timeOf(t.ts)}</text>`; });
  if (tx.length > 1) { const xa = X(+new Date(tx[0].ts)), xb = X(+new Date(tx[tx.length - 1].ts)); g += `<path d="M${xa} ${base + 40} v6 H${xb} v-6" style="fill:none;stroke:var(--gold2);stroke-width:1.5"/><text x="${(xa + xb) / 2}" y="${base + 64}" text-anchor="middle" style="fill:var(--gold);font:600 13px var(--sans)">${dur((new Date(tx[tx.length - 1].ts) - new Date(tx[0].ts)) / 1000)} between first and last debit</text>`; }
  const total = tx.reduce((q, t) => q + t.amount, 0), gap = sms.length ? (new Date(tx[0].ts) - new Date(sms[0].ts)) / 1000 : null;
  return `<div class="panel"><div class="row" style="justify-content:space-between;align-items:baseline"><h3>Incident at a glance</h3><span class="muted" style="font-size:13.5px">${tx.length} debit(s), ${inr(total)}${gap != null && gap >= 0 ? `, first debit ${dur(gap)} after the OTP SMS` : ''}${bad.size ? '. Dashed red bars have a contradiction attached.' : ''}</span></div>
    <svg viewBox="0 0 ${W} 250" style="width:100%;height:auto;margin-top:8px" role="img" aria-label="Debits over time">${g}</svg></div>`;
}

/* ---- overview */
function tabOverview(d) {
  const a = d.analysis; if (!a) return `<div class="panel empty"><h2>Not analysed yet</h2><p>Add evidence, then run the analysis.</p></div>`;
  const by = Object.fromEntries(d.transactions.map(t => [t.txn_id, t])), inc = a.incident_txn_ids.map(i => by[i]).filter(Boolean).sort((x, y) => x.ts.localeCompare(y.ts));
  const total = inc.filter(t => t.direction === 'debit').reduce((s, t) => s + t.amount, 0);
  const span = inc.length > 1 ? Math.round((new Date(inc[inc.length - 1].ts) - new Date(inc[0].ts)) / 1000) : 0;
  const openD = a.discrepancies.filter(x => x.status === 'open' && x.type !== 'MISSING_INFO'), miss = a.discrepancies.filter(x => x.type === 'MISSING_INFO');
  const next = !d.report ? 'Generate the draft report when the timeline looks right.' : openD.length ? `Record an analyst note on ${openD.length} open discrepanc${openD.length > 1 ? 'ies' : 'y'}, then make a decision.` : ['approved', 'escalated', 'closed', 'more_info_needed'].includes(d.case.status) ? 'A decision is recorded. Publish a customer update if you have not yet.' : 'Everything is acknowledged. Record your decision.';
  return `${burstChart(d)}<div class="grid3" style="margin-top:20px">
    <div class="panel"><h3>Incident group</h3><div class="metric">${inr(total)}</div><p class="muted" style="margin-top:8px">${inc.filter(t => t.direction === 'debit').length} debit(s) grouped by the rules${span ? `, spread over ${Math.floor(span / 60)}m ${String(span % 60).padStart(2, '0')}s` : ''}</p></div>
    <div class="panel"><h3>Contradictions</h3><div class="metric" style="color:${openD.length ? 'var(--bad)' : 'var(--ok)'}">${openD.length}</div><p class="muted" style="margin-top:8px">open, plus ${miss.length} gap${miss.length === 1 ? '' : 's'} in the evidence</p></div>
    <div class="panel"><h3>Next step</h3><p style="margin-top:4px">${next}</p></div></div>
  <div class="grid2" style="margin-top:20px"><div class="panel"><h3>Rules that triggered</h3>${a.risk.triggered.length ? a.risk.triggered.map(t => `<p style="padding:8px 0;border-bottom:1px solid var(--line)"><b>${esc(t.name)}</b> <span class="tag gold">+${t.weight}</span>${t.customer_reported ? '<span class="tag">customer-reported</span>' : ''}<br><span class="muted" style="font-size:13.5px">${esc(t.explanation)}</span></p>`).join('') : '<p class="muted">No rule triggered.</p>'}</div>
  <div class="panel"><h3>Incident transactions</h3><div class="scroll-x"><table><thead><tr><th>Time</th><th>Amount</th><th>Payee</th></tr></thead><tbody>${inc.map(t => `<tr><td class="mono">${timeOf(t.ts)}<br><small class="muted">${dateOf(t.ts)}</small></td><td>${inr(t.amount)}</td><td>${esc(t.payee_name || '')}<br><small class="mono muted">${esc(t.payee_vpa || '')}</small></td></tr>`).join('')}</tbody></table></div></div></div>
  <p style="margin-top:22px"><button class="btn danger sm" data-act="delete">Delete case</button></p>`;
}

/* ---- evidence */
function tabEvidence(d) {
  const items = d.evidence.map(e => {
    const x = e.extracted || {}, id = `ev-${e.ref}`;
    let thumb = `<div class="file-ico">${e.kind}</div>`, info = '';
    const mode = x.mode ? `<span class="tag ${x.mode === 'nexus' ? 'green' : 'gold'}">${esc(x.mode)}</span>` : '';
    if (e.kind === 'screenshot' || e.kind === 'sms') {
      thumb = `<a href="/api/evidence/${d.case.id}/${e.ref}/file" target="_blank"><img alt="${esc(e.filename)}" src="/api/evidence/${d.case.id}/${e.ref}/file"></a>`;
      info = x.mode === 'unavailable' ? `<p class="muted">${esc(x.notes)}</p>` : `<dl class="kv">${[['Type', x.doc_type], ['Amount', x.amount != null ? inr(x.amount) : null], ['Time', x.timestamp && when(x.timestamp)], ['Payee', [x.payee_name, x.payee_vpa].filter(Boolean).join(' / ')], ['Reference', x.txn_ref], ['Sender', x.sender], ['Message', x.message_text], ['Notes', x.notes]].map(([k, v]) => `<dt>${k}</dt><dd>${v ? esc(v) : '<span class="muted">not visible</span>'}</dd>`).join('')}</dl>${x.message_text ? '<p class="muted" style="font-size:12.5px;margin-top:6px">OTP digits are masked before anything is stored.</p>' : ''}${x.original_extracted ? `<p class="muted" style="font-size:13px;margin-top:6px">Entered by ${esc(x.edited_by)}. The original reading is kept in the audit trail.</p>` : ''}
        <details style="margin-top:10px"><summary>${x.mode === 'unavailable' ? 'Enter what this image shows' : 'Correct what was read'}</summary><div class="form-grid" style="margin-top:8px">
        <label class="f">Type<select data-f="doc_type"><option value="payment_app" ${x.doc_type !== 'sms' ? 'selected' : ''}>Payment screenshot</option><option value="sms" ${x.doc_type === 'sms' ? 'selected' : ''}>SMS</option></select></label>
        <label class="f">Amount<input data-f="amount" value="${esc(x.amount ?? '')}"></label><label class="f">Date and time<input data-f="timestamp" placeholder="2026-11-16 14:41:05" value="${esc((x.timestamp || '').replace('T', ' '))}"></label>
        <label class="f">Transaction reference<input data-f="txn_ref" value="${esc(x.txn_ref || '')}"></label><label class="f">Payee UPI ID<input data-f="payee_vpa" value="${esc(x.payee_vpa || '')}"></label><label class="f">Payee name<input data-f="payee_name" value="${esc(x.payee_name || '')}"></label></div>
        <p style="margin-top:10px"><button class="btn ghost sm" data-act="editvals" data-ref="${e.ref}">Save values and re-analyse</button></p></details>`;
    } else if (e.kind === 'csv') {
      info = `<p>${x.rows} rows read, ${x.debits} debits. ${x.added} added to this case.</p>`;
    } else {
      info = x.needs_transcript ? `<p class="muted">The voice note could not be transcribed automatically (${esc(x.transcription || '')}). Type or paste what the customer said:</p><textarea id="tr-${e.ref}" style="min-height:90px"></textarea><p style="margin-top:8px"><button class="btn sm" data-act="transcript" data-ref="${e.ref}">Use this transcript</button></p>`
        : `<p style="margin-bottom:10px">${esc(x.summary || '')}</p><details><summary>Transcript / text</summary><p class="muted" style="white-space:pre-wrap;margin-top:6px">${esc(x.text || '')}</p></details>
        <dl class="kv" style="margin-top:10px">${[['Stated loss', x.claimed_total != null ? inr(x.claimed_total) : null], ['Stated count', x.claimed_txn_count], ['Payee named', x.claimed_payee_vpa], ['Caller number', x.caller_number], ['KYC call reported', x.kyc_call ? 'yes' : 'no'], ['OTP sharing reported', x.otp_shared ? 'yes' : 'no']].map(([k, v]) => `<dt>${k}</dt><dd>${v != null && v !== '' ? esc(v) : '<span class="muted">not stated</span>'}</dd>`).join('')}</dl>`;
    }
    return `<div class="ev-item" id="${id}">${thumb}<div><h3 style="margin-bottom:8px"><span class="ref" style="cursor:default">${e.ref}</span> ${esc(e.filename)} ${mode}</h3>${info}</div></div>`;
  }).join('');
  const rows = d.transactions, inc = new Set(d.analysis?.incident_txn_ids || []);
  return `<div class="panel"><h3>Add evidence</h3><div class="grid2"><div><div id="adddrop"></div><div id="addrec" style="margin-top:10px"></div><p style="margin-top:12px"><button class="btn sm" data-act="addfiles">Add files and re-analyse</button></p></div>
    <div><label class="f">Complaint text<textarea id="cmpl" placeholder="Paste or type the complaint">${esc(d.case.complaint_text || '')}</textarea></label><p style="margin-top:10px"><button class="btn ghost sm" data-act="complaint">Save complaint and re-analyse</button></p></div></div></div>
    <div class="panel" style="margin-top:20px"><h3>Evidence on file (${d.evidence.length})</h3>${items || '<p class="muted">Nothing uploaded yet.</p>'}</div>
    <details class="panel" style="margin-top:20px"><summary>Bank statement rows (${rows.length})</summary><div class="scroll-x" style="max-height:420px;overflow:auto;margin-top:10px"><table><thead><tr><th>Time</th><th>Ref</th><th>Amount</th><th>Dir</th><th>Payee</th></tr></thead><tbody>${rows.slice().reverse().map(t => `<tr class="${inc.has(t.txn_id) ? 'hit' : ''}"><td class="mono">${when(t.ts)}</td><td class="mono">${esc(t.txn_id)}</td><td>${inr(t.amount)}</td><td>${t.direction}</td><td>${esc(t.payee_name || '')} <small class="mono muted">${esc(t.payee_vpa || '')}</small></td></tr>`).join('')}</tbody></table></div></details>`;
}

/* ---- timeline */
function tabTimeline(d) {
  const a = d.analysis; if (!a) return `<div class="panel empty"><h2>No timeline yet</h2><p>Run the analysis to reconstruct the incident.</p></div>`;
  const discBy = {}; a.discrepancies.forEach(x => { if (x.type !== 'MISSING_INFO') discRefs(x).forEach(r => (discBy[r] ||= []).push(x)); });
  const F = { all: () => true, bank: e => e.kind === 'transaction', shots: e => ['screenshot', 'sms'].includes(e.kind), said: e => ['complaint', 'voice'].includes(e.kind) };
  const evs = a.timeline.filter(F[S.filter] || F.all);
  let lastDay = null, out = '';
  evs.forEach(e => {
    const day = e.ts ? dateOf(e.ts) : 'No time available';
    if (day !== lastDay) { out += `<div class="day">${day}</div>`; lastDay = day; }
    const ds = (e.source_refs || []).flatMap(r => discBy[r] || []).filter((x, i, arr) => arr.indexOf(x) === i);
    const kindLabel = { transaction: 'Bank record', screenshot: 'Screenshot', sms: 'SMS', complaint: 'Customer said', voice: 'Customer said (voice)' }[e.kind];
    out += `<div class="ev k-${e.kind} ${e.flagged ? 'flag' : ''} ${e.ts ? '' : 'undated'}" id="tl-${(e.source_refs[0] || e.id).replace(/[^\w-]/g, '_')}">
      <div class="t">${e.ts ? timeOf(e.ts) : '--:--:--'}<small>${e.precision === 'approx' ? 'approximate' : e.precision === 'none' ? 'time not stated' : ''}</small></div><div class="rail"><span class="node"></span></div>
      <div class="card"><h3>${esc(e.title)}${e.amount != null && e.kind !== 'transaction' ? '' : ''}</h3><div class="d">${esc(e.detail || '')}</div>
      <div class="tags"><span class="tag">${kindLabel}</span>${e.flagged ? '<span class="tag gold">in incident group</span>' : ''}${e.matched_txn ? `<span class="tag green">matches ${esc(short(e.matched_txn))}</span>` : ''}${ds.map(x => `<a class="tag red" href="#/case/${d.case.id}/discrepancies" title="${esc(x.title)}">${x.id} ${esc(x.type.replace(/_/g, ' ').toLowerCase())}</a>`).join('')} ${chips(e.source_refs)}</div></div></div>`;
  });
  return `<div class="filters">${[['all', 'Everything'], ['bank', 'Bank records'], ['shots', 'Screenshots and SMS'], ['said', 'Customer statements']].map(([k, l]) => `<button class="chip-btn ${S.filter === k ? 'on' : ''}" data-act="filter" data-f="${k}">${l}</button>`).join('')}</div>
    <p class="muted" style="margin-bottom:22px;max-width:70ch">Filled dots are bank records, green rings are screenshots and SMS, dashed rings are what the customer said. Times from a customer's words are approximate and use the incident date; statements with no time sit at the end.</p>
    <div class="ledger">${out || '<div class="panel empty">Nothing in this view.</div>'}</div>`;
}

/* ---- discrepancies */
function tabDisc(d) {
  const a = d.analysis; if (!a) return `<div class="panel empty"><h2>Nothing to compare yet</h2></div>`;
  const evk = Object.fromEntries(d.evidence.map(e => [e.ref, e.kind])), real = a.discrepancies.filter(x => x.type !== 'MISSING_INFO'), miss = a.discrepancies.filter(x => x.type === 'MISSING_INFO');
  return `<div class="banner"><div><b>Contradictions are never resolved for you.</b> Each card keeps every value with its source. Writing a note acknowledges that you have seen it; the values underneath stay exactly as supplied.</div></div>
    ${real.length ? real.map(x => `<div class="disc sev-${x.severity} ${x.status === 'acknowledged' ? 'acked' : ''}"><header><div><h3>${esc(x.title)}</h3><span class="muted" style="font-size:13.5px">${esc(x.description)}</span></div><div class="row"><span class="tag mono">${x.id}</span>${x.origin === 'ai' ? '<span class="tag gold">AI observation</span>' : ''}<span class="pill ${x.severity}">${x.severity}</span></div></header>
      <div class="vals">${x.values.map(v => `<div class="val">${(v.source.match(/E\d+/g) || []).filter(r => ['screenshot', 'sms'].includes(evk[r])).map(r => `<a href="/api/evidence/${d.case.id}/${r}/file" target="_blank" title="Open screenshot ${r}"><img class="thumb" alt="Screenshot ${r}" src="/api/evidence/${d.case.id}/${r}/file"></a>`).join('')}${(v.source.match(/T:[^\s,]+|E\d+(?:\.\d+)?/g) || []).map(refChip).join('') || `<small>${esc(v.source)}</small>`}<small>${esc(v.field.replace(/_/g, ' '))}</small><b>${esc(v.value)}</b></div>`).join('')}</div>
      ${x.status === 'acknowledged' ? `<div class="note"><b>${esc(x.acknowledged_by)}</b> noted on ${when(x.acknowledged_at)}: ${esc(x.analyst_note)}</div>` : `<div class="ackform"><input id="note-${x.id}" placeholder="Your note, for example: asked customer to resend original screenshot"><button class="btn ghost sm" data-act="ack" data-did="${x.id}">Acknowledge with note</button></div>`}</div>`).join('') : '<div class="panel empty"><h2>No contradictions found</h2><p>The screenshots, complaint and bank records agree on every field that could be compared.</p></div>'}
    <div class="sec-title"><h2>Information that is missing</h2></div><div class="panel">${miss.length ? miss.map(x => `<p style="padding:9px 0;border-bottom:1px solid var(--line)"><b>${esc(x.title)}</b> <span class="tag">${x.severity}</span><br><span class="muted" style="font-size:13.5px">${esc(x.description)}</span></p>`).join('') : '<p class="muted">No gaps identified.</p>'}</div>`;
}

/* ---- risk rules */
function tabRisk(d) {
  const a = d.analysis; if (!a) return `<div class="panel empty"><h2>No assessment yet</h2></div>`;
  const r = a.risk;
  return `<div class="banner"><div>The score adds up the weights of the rules below. It is a prompt for your attention, not a finding. Change thresholds and weights on the <a href="#/rules">Risk rules</a> page.</div></div>
    <div class="panel flush">${r.triggered.map(t => `<div class="rule"><div class="w">+${t.weight}</div><div><h3>${esc(t.name)} <span class="tag mono">${t.rule_id.split('_')[0]}</span>${t.customer_reported ? '<span class="tag">customer-reported, unverified</span>' : ''}</h3><p class="muted" style="margin:4px 0 8px">${esc(t.explanation)}</p><div>${t.txn_ids.length || (t.evidence_refs || []).length ? chips(t.txn_ids.map(i => 'T:' + i).concat(t.evidence_refs || [])) : '<span class="muted" style="font-size:13px">Based on the complaint, no transactions attached</span>'}</div></div><div></div></div>`).join('') || '<div class="empty">No rule triggered.</div>'}</div>
    <div class="sec-title"><h2>Rules that did not trigger</h2></div><div class="panel flush">${r.not_triggered.map(t => `<div class="rule off"><div class="w" style="color:var(--muted)">${t.weight}</div><div><b>${esc(t.name)}</b><p class="muted" style="font-size:13.5px">${esc(t.reason)}</p></div><div></div></div>`).join('')}</div>
    <p class="muted" style="margin-top:14px">Raw total ${r.raw_score}, capped at 100. Bands: ${Object.entries(a.rules_snapshot.bands).map(([k, v]) => `${k} from ${v}`).join(', ')}.</p>`;
}

/* ---- report */
function tabReport(d) {
  const r = d.report; if (!r) return `<div class="panel empty"><h2>No report yet</h2><p>The report builds from the timeline, rules and discrepancies, and every sentence carries a source reference.</p><p style="margin-top:18px"><button class="btn" data-act="report">Generate draft report</button></p></div>`;
  const sec = {}; r.sentences.forEach(s => (sec[s.section] ||= []).push(s));
  const approved = r.status.startsWith('APPROVED');
  return `<div class="banner ${approved ? 'green' : ''}"><div><b>${esc(r.status)}</b><br>${esc(r.disclaimer)}</div></div>
    <div class="panel report"><div class="row" style="justify-content:space-between"><div class="muted">Generated ${when(r.generated_at)} · narrative: ${esc(r.narrative_source)}</div><div class="row"><span class="tag green">${r.sentences.length} sentences, all sourced</span><span class="tag ${r.blocked_claims ? 'gold' : ''}">${r.blocked_claims} blocked by guardrails</span></div></div>
    ${Object.entries(sec).map(([k, list]) => `<h3>${esc(k)}</h3>${list.map(s => `<p class="s">${esc(s.text)} ${chips(s.refs)}</p>`).join('')}`).join('')}
    ${r.chronology ? `<h3>Chronology</h3><div class="scroll-x"><table><thead><tr><th>Time</th><th>Event</th><th>Source</th></tr></thead><tbody>${r.chronology.map(e => `<tr><td class="mono">${e.ts ? when(e.ts) : 'no time stated'}${e.precision === 'approx' ? ' (approx.)' : ''}</td><td>${esc(e.title)}</td><td>${chips(e.refs)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    <h3>Missing information</h3>${r.missing_information.length ? '<ul>' + r.missing_information.map(m => `<li>${esc(m.title)}</li>`).join('') + '</ul>' : '<p class="muted">None identified.</p>'}
    <h3>Suggested analyst actions (advisory)</h3><ul>${r.suggested_actions.map(x => `<li style="margin-bottom:6px">${esc(x)}</li>`).join('')}</ul>
    <h3>Evidence index</h3><div>${r.evidence_index.map(e => `<p>${refChip(e.ref)} ${esc(e.kind)}: ${esc(e.filename)}</p>`).join('')}</div></div>`;
}

/* ---- review & customer update */
function tabReview(d) {
  const a = d.analysis, c = d.case, openD = a ? a.discrepancies.filter(x => x.status === 'open' && x.type !== 'MISSING_INFO') : [];
  const decided = ['approved', 'escalated', 'closed', 'more_info_needed'].includes(c.status);
  const canDecide = d.report && a;
  return `<div class="grid2" style="align-items:start"><div class="panel"><h2>Analyst decision</h2>
    ${!canDecide ? '<p class="muted" style="margin-top:8px">Generate the report first. Decisions are made against a report.</p>' : `
    ${openD.length ? `<div class="banner red"><div>${openD.length} contradiction${openD.length > 1 ? 's are' : ' is'} still unacknowledged (${openD.map(x => x.id).join(', ')}). You can escalate or ask for more information now, but approval needs a note on each. <a href="#/case/${c.id}/discrepancies">Go to discrepancies</a></div></div>` : ''}
    <form id="rf" style="display:flex;flex-direction:column;gap:14px"><label class="f">Decision<select name="decision"><option value="approve">Approve the report</option><option value="request_info">Ask the customer for more information</option><option value="escalate">Escalate to a specialist team</option><option value="close">Close with no further action</option></select></label>
    <label class="f">Reason, in your words<textarea name="note" required style="min-height:100px" placeholder="Why you are making this decision"></textarea></label><div><button class="btn" type="submit">Record decision as ${esc(S.analyst)}</button></div></form>`}
    <h3 style="margin-top:26px">Decision log</h3>${d.reviews.length ? d.reviews.map(r => `<p style="padding:9px 0;border-top:1px solid var(--line)"><b>${esc(r.decision.replace('_', ' '))}</b> by ${esc(r.analyst)} <span class="muted">${when(r.ts)}</span><br>${esc(r.note)}</p>`).join('') : '<p class="muted">No decision yet.</p>'}</div>
  <div class="panel"><h2>Customer status update</h2><p class="muted" style="margin:6px 0 14px">Short and plain. It never names rules, scores or suspects, never promises a refund, and always reminds the customer not to share OTP, PIN or password. Safety checks run again when you publish.</p>
    ${decided ? `<div class="form-grid"><label class="f">Language<select id="ulang"><option value="en">English</option><option value="hi">हिन्दी</option><option value="pa">ਪੰਜਾਬੀ</option></select></label><div></div>
    <label class="f full">Text the customer will see (you can edit)<textarea id="utext"></textarea></label></div>
    <div class="row" style="margin-top:14px"><button class="btn" data-act="publish">Approve and publish</button><button class="btn ghost" data-act="listen">${ico('play').replace('<svg', '<svg width="15" height="15"')} Listen</button></div>` : '<p class="muted">Record a decision first. Customers only ever see updates an analyst has approved.</p>'}
    <h3 style="margin-top:26px">Published updates</h3>${d.updates.length ? d.updates.map(u => `<div style="padding:10px 0;border-top:1px solid var(--line)"><p>${esc(u.text)}</p><p class="muted" style="font-size:13px;margin-top:4px">${when(u.ts)}, approved by ${esc(u.approved_by)}, ${esc(u.lang)} <button class="btn quiet sm" style="margin-left:8px" data-act="listen" data-uid="${u.id}" data-lang="${u.lang}" data-text="${esc(u.text)}">Listen</button></p></div>`).join('') : '<p class="muted">Nothing published yet.</p>'}</div></div>`;
}

/* ---- evaluation */
async function tabEval(d) {
  if (!d.analysis) return '<div class="panel empty"><h2>Run the analysis first</h2></div>';
  const r = await api(`/api/cases/${d.case.id}/evaluation`), tick = ok => `<span style="color:${ok ? 'var(--ok)' : 'var(--bad)'}">${ico(ok ? 'ok' : 'no')}</span>`;
  return `<div class="grid3">
    <div class="panel"><h3>Timeline accuracy</h3>${r.timeline ? `<div class="metric">${r.timeline.accuracy}%</div><p class="muted" style="margin-top:8px">against the reference timeline: ${Math.round(r.timeline.recall * 100)}% of events found, order ${r.timeline.order_correct ? 'correct' : 'wrong'}, ${Math.round(r.timeline.timestamp_exact * 100)}% of times exact</p>` : '<p class="muted">No reference timeline for this case. Sample cases ship with one.</p>'}</div>
    <div class="panel"><h3>Evidence completeness</h3><div class="metric">${r.completeness.score}%</div><p class="muted" style="margin-top:8px">${r.completeness.checks.filter(c => c.ok).length} of ${r.completeness.checks.length} checks pass</p></div>
    <div class="panel"><h3>Unsupported claims in the report</h3><div class="metric" style="color:${r.unsupported_claims.published ? 'var(--bad)' : 'var(--ok)'}">${r.unsupported_claims.published}</div><p class="muted" style="margin-top:8px">${r.unsupported_claims.blocked_before_publishing} sentence(s) blocked by the guardrails before publishing</p></div></div>
  <div class="grid2" style="margin-top:20px"><div class="panel"><h3>Completeness checks</h3>${r.completeness.checks.map(c => `<div class="check">${tick(c.ok)}<span>${esc(c.name)}</span></div>`).join('')}</div>
    <div class="panel"><h3>Contradictions the system should surface</h3>${r.discrepancy_recall ? (r.discrepancy_recall.expected.length ? `<div class="metric">${Math.round(r.discrepancy_recall.recall * 100)}%</div><p class="muted" style="margin:8px 0">${r.discrepancy_recall.found.length} of ${r.discrepancy_recall.expected.length} planted contradiction types detected${r.discrepancy_recall.missed.length ? `. Missed: ${r.discrepancy_recall.missed.join(', ')}` : ''}.</p>` : '<p class="muted">This case has no planted contradictions, and none were invented.</p>') : '<p class="muted">No reference for this case.</p>'}
    <h3 style="margin-top:22px">Time to first draft</h3><p><b>${r.processing_seconds}s</b> to build the timeline, rules and discrepancies.</p><p class="muted" style="margin-top:8px;font-size:13.5px">${esc(r.time_note)}</p></div></div>`;
}

/* ---- audit */
function tabAudit(d) {
  return `<div class="panel flush scroll-x"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead><tbody>${d.audit.map(x => `<tr><td class="mono">${when(x.ts)}</td><td>${esc(x.actor)}</td><td>${esc(x.action)}</td><td class="muted">${esc(x.detail)}</td></tr>`).join('')}</tbody></table></div>`;
}

/* ------------------------------------------------------------ patterns */
async function patternsView() {
  const p = await api('/api/patterns');
  view(`<div class="page-head"><div><h1>Cross-case patterns</h1><p>Looks across every case for the same payee, caller number or repeated amount. A match is a lead for an analyst, not proof of anything.</p></div></div>
    ${p.length ? p.map(x => `<div class="panel"><div class="row" style="justify-content:space-between"><h3>${esc(x.type)}: <span class="mono">${esc(x.key)}</span></h3><span class="pill ${x.severity}">${x.severity}</span></div>
      <p style="margin:8px 0 12px">${esc(x.detail)}</p><div class="row">${x.cases.map((c, i) => `<a class="btn ghost sm" href="#/case/${c}">${esc(x.customers[i])} <span class="mono muted">${esc(c)}</span></a>`).join('')}</div></div>`).join('') : '<div class="panel empty"><h2>No patterns yet</h2><p>Patterns appear once two or more cases share a payee or caller. Load the sample cases to see one.</p></div>'}`);
}

/* ------------------------------------------------------------ rules */
async function rulesView() {
  const cfg = await api('/api/rules');
  const pin = (id, k, v) => `<label class="f" style="font-size:12.5px">${k.replace(/_/g, ' ')}<input type="${typeof v === 'number' ? 'number' : 'text'}" step="any" data-rule="${id}" data-param="${k}" value="${esc(v)}" style="padding:6px 9px"></label>`;
  view(`<div class="page-head"><div><h1>Risk rules</h1><p>Plain thresholds you can read and change. Rules judge the most recent days of the statement; earlier rows are the customer's baseline. Changes apply the next time you run an analysis.</p></div>
    <div class="row"><button class="btn ghost" data-act="applyall">Re-run all cases</button><button class="btn quiet" data-act="reset">Restore defaults</button><button class="btn" data-act="save">Save rules</button></div></div>
    <div class="panel flush">${cfg.rules.map(r => `<div class="rule ${r.enabled ? '' : 'off'}"><div><label style="display:flex;align-items:center;gap:8px"><input type="checkbox" data-en="${r.id}" ${r.enabled ? 'checked' : ''}> <span class="muted" style="font-size:12.5px">on</span></label></div>
      <div><h3>${esc(r.name)} <span class="tag mono">${r.id.split('_')[0]}</span></h3><p class="muted" style="margin:3px 0 10px">${esc(r.description)}</p><div class="row" style="align-items:flex-end">${Object.entries(r.params).map(([k, v]) => pin(r.id, k, v)).join('')}</div></div>
      <label class="f" style="width:90px;font-size:12.5px">weight<input type="number" data-weight="${r.id}" value="${r.weight}" style="padding:6px 9px"></label></div>`).join('')}</div>
    <div class="panel" style="margin-top:20px"><h3>Scoring and matching</h3><div class="form-grid">
      <label class="f">Analysis window, days<input type="number" id="win" value="${cfg.analysis_window_days}"></label>
      <label class="f">Timestamp tolerance when comparing evidence, seconds<input type="number" id="tol" value="${cfg.reconcile_time_tolerance_sec}"></label>
      <label class="f">Medium band starts at<input type="number" id="bm" value="${cfg.bands.medium}"></label><label class="f">High band starts at<input type="number" id="bh" value="${cfg.bands.high}"></label>
      <label class="f">Critical band starts at<input type="number" id="bc" value="${cfg.bands.critical}"></label></div></div>`);
  const collect = () => ({
    rules: cfg.rules.map(r => ({ id: r.id, enabled: $(`[data-en="${r.id}"]`).checked, weight: +$(`[data-weight="${r.id}"]`).value, params: Object.fromEntries($$(`[data-rule="${r.id}"]`).map(i => [i.dataset.param, i.type === 'number' ? +i.value : i.value])) })),
    bands: { medium: +$('#bm').value, high: +$('#bh').value, critical: +$('#bc').value }, analysis_window_days: +$('#win').value, reconcile_time_tolerance_sec: +$('#tol').value,
  });
  $('#view').onclick = async e => {
    const b = e.target.closest('[data-act]'); if (!b) return;
    if (b.dataset.act === 'save') await busy(b, 'Saving', async () => { await api('/api/rules', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(collect()) }); toast('Rules saved. Re-run an analysis to apply them.'); });
    if (b.dataset.act === 'reset') await busy(b, 'Restoring', async () => { await api('/api/rules/reset', { method: 'POST' }); route(); });
    if (b.dataset.act === 'applyall') await busy(b, 'Re-running', async () => { for (const c of await api('/api/cases')) await post(`/api/cases/${c.id}/analyze`, { actor: S.analyst }); toast('Every case re-analysed with the current rules'); });
  };
}

/* ------------------------------------------------------------ settings */
async function settingsView() {
  const st = await api('/api/system/status');
  view(`<div class="page-head"><div><h1>Nexus AI and safety</h1><p>All AI work (reading screenshots, transcribing voice, extraction, reconciliation, report writing, speech) goes through the Nexus AI Platform and nowhere else.</p></div></div>
    <div class="grid2" style="align-items:start"><div class="panel"><h2>Connection</h2><p style="margin:8px 0 14px">${st.nexus_enabled ? '<span class="pill ok">Nexus connected</span>' : '<span class="pill warn">Offline demo mode</span>'}</p>
      ${st.nexus_enabled ? `<dl class="kv">${Object.entries(st.models).map(([k, v]) => `<dt>${k.replace('_model', '').replace('_', ' ')}</dt><dd class="mono">${esc(v)}</dd>`).join('')}</dl>` : `<p class="muted">Add <span class="mono">NEXUS_BASE_URL</span> and <span class="mono">NEXUS_API_KEY</span> to the <span class="mono">.env</span> file and restart. Until then the sample cases run fully on built-in rule-based extraction.</p>`}
      <p style="margin-top:16px"><button class="btn ghost" data-act="test">Test every model</button></p><div id="testout" style="margin-top:14px"></div></div>
    <div class="panel"><h2>Guardrails that are always on</h2>${st.guardrails.map(g => `<div class="check"><span style="color:var(--ok)">${ico('ok')}</span><span>${esc(g)}</span></div>`).join('')}</div></div>
    <div class="panel" style="margin-top:20px"><h2>Try the guardrails</h2><p class="muted" style="margin:6px 0 12px">Every report sentence and customer update passes this check before anyone sees it. Type something an AI might write and see whether it would be blocked.</p>
      <textarea id="gtext" style="min-height:76px" placeholder="Type a sentence"></textarea><div class="row" style="margin-top:10px">${['Fraud is confirmed on this account.', 'Your refund will be credited tomorrow.', 'Please share your OTP to verify.', 'Never share your OTP with anyone.', 'The records show three debits within six minutes.'].map(t => `<button class="chip-btn" data-preset="${esc(t)}">${esc(t)}</button>`).join('')}<button class="btn" data-act="gcheck">Check</button></div><div id="gout" style="margin-top:14px"></div></div>`);
  $('#view').onclick = async e => {
    const pr = e.target.closest('[data-preset]'); if (pr) { $('#gtext').value = pr.dataset.preset; return $('[data-act=gcheck]').click(); }
    const gc = e.target.closest('[data-act=gcheck]');
    if (gc) { const r = await post('/api/safety/check', { text: $('#gtext').value || ' ' }); $('#gout').innerHTML = r.safe ? '<div class="banner green"><div><b>Allowed.</b> No guardrail objects to this sentence.</div></div>' : `<div class="banner red"><div><b>Blocked.</b> ${r.violations.map(v => `${esc(v.reason)} (“${esc(v.matched)}”)`).join('; ')}</div></div>`; return; }
    const b = e.target.closest('[data-act=test]'); if (!b) return;
    await busy(b, 'Testing', async () => { const r = await api('/api/system/test-nexus', { method: 'POST' }); $('#testout').innerHTML = r.results.map(x => `<div class="check"><span style="color:${x.ok ? 'var(--ok)' : x.ok === false ? 'var(--bad)' : 'var(--muted)'}">${ico(x.ok === false ? 'no' : 'ok')}</span><span><b>${esc(x.name)}</b> <span class="mono muted">${esc(x.model || '')}</span><br><small class="muted">${esc(x.detail)}</small></span></div>`).join(''); });
  };
}

/* ------------------------------------------------------------ customer portal */
async function portalView() {
  const files = [];
  view(`<div class="page-head" style="margin-top:8px"><div><h1>Report a payment problem</h1><p>Tell us what happened in your own words. A fraud analyst will review what you share. We will never ask for your OTP, PIN or password.</p></div></div>
    <div class="grid2" style="align-items:start"><form class="panel" id="pf"><h2>Your complaint</h2><div class="form-grid" style="margin-top:14px">
      <label class="f">Your name<input name="customer_name" required></label><label class="f">Mobile number<input name="phone" required inputmode="tel"></label>
      <label class="f full">Language for updates<select name="lang"><option value="en">English</option><option value="hi">हिन्दी</option><option value="pa">ਪੰਜਾਬੀ</option></select></label>
      <label class="f full">What happened?<textarea name="complaint_text" placeholder="For example: when it happened, what the caller said, how much money left your account"></textarea></label>
      <div class="full"><div id="rec"></div></div><div class="full"><div id="drop"></div></div>
      <div class="full"><button class="btn" type="submit">Send complaint</button></div></div><div id="done"></div></form>
    <div class="panel"><h2>Check your complaint</h2><form id="sf" class="form-grid" style="margin-top:14px"><label class="f">Reference<input name="case_ref" placeholder="FC-261204-1234" required></label><label class="f">Last 4 digits of your mobile<input name="phone_last4" maxlength="4" inputmode="numeric" required></label>
      <div class="full"><button class="btn ghost" type="submit">Show status</button></div></form><div id="status" style="margin-top:20px"></div></div></div>`);
  makeRecorder($('#rec'), f => { files.push(f); dz.paint(); });
  const dz = makeDrop($('#drop'), files, 'Screenshots, SMS images, a transaction statement, or a voice note');
  $('#pf').onsubmit = async e => {
    e.preventDefault(); const fd = new FormData(e.target); files.forEach(f => fd.append('files', f));
    await busy($('button[type=submit]', e.target), 'Sending', async () => {
      const r = await api('/api/portal/complaint', { method: 'POST', body: fd });
      $('#done').innerHTML = `<div class="banner green" style="margin-top:18px"><div>We have your complaint. Your reference is<br><span class="bigref">${esc(r.case_ref)}</span><br>Keep it safe. Use it with the last 4 digits of your mobile number to check progress.</div></div>`;
      $('#sf [name=case_ref]').value = r.case_ref; e.target.reset(); files.length = 0; dz.paint();
    });
  };
  $('#sf').onsubmit = async e => {
    e.preventDefault(); const q = new URLSearchParams(new FormData(e.target)).toString();
    await busy($('button', e.target), 'Looking', async () => {
      try {
        const r = await api('/api/portal/status?' + q); const u = r.update, text = u ? u.text : r.default_text, lang = u ? u.lang : 'en';
        $('#status').innerHTML = `<div class="steps">${r.steps.map((s, i) => `<div class="${i < r.stage ? 'done' : ''}">${s}</div>`).join('')}</div>
          <div class="panel" style="background:var(--bg)"><p class="muted" style="font-size:13px;margin-bottom:6px">${u ? 'Approved update, ' + when(u.ts) : 'Current status'}</p><p style="font-size:16px;line-height:1.6">${esc(text)}</p>
          <p style="margin-top:14px"><button class="btn ghost sm" id="hear">${ico('play').replace('<svg', '<svg width="15" height="15"')} Listen</button></p></div>`;
        $('#hear').onclick = () => playAudio(`/api/portal/audio?${q}`, text, lang);
      } catch (err) { $('#status').innerHTML = `<div class="banner red"><div>${esc(err.message)}. Check the reference and the last 4 digits of the mobile number you gave.</div></div>`; }
    });
  };
}

/* ------------------------------------------------------------ init */
async function init() {
  icons();
  const inp = $('#analystName'); inp.value = S.analyst; inp.onchange = () => { S.analyst = inp.value.trim() || 'Analyst'; localStorage.setItem('analyst', S.analyst); };
  try { const st = await api('/api/system/status'); $('#modeTag').className = 'mode' + (st.nexus_enabled ? '' : ' off'); $('#modeTag').innerHTML = st.nexus_enabled ? 'AI mode: <b>Nexus connected</b>' : 'AI mode: <b>offline demo</b><br><a href="#/settings">Connect Nexus</a>'; } catch (e) { /* ignore */ }
  route();
}
init();
