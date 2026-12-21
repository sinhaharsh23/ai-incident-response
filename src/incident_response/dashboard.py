"""Self-contained operator pages for the local prototype."""

LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Operator sign in</title>
<style>body{font:16px system-ui;background:#101827;color:#e5e7eb;max-width:420px;margin:12vh auto;padding:20px}
input,button{font:inherit;padding:12px;border-radius:8px;margin:8px 0}input{width:90%}button{cursor:pointer}</style>
</head><body><h1>Incident Response</h1><p>Operator sign in</p>
<form method="post" action="/session">
<label>Operator token<br><input name="token" type="password" required autocomplete="current-password"></label>
<button type="submit">Sign in</button></form></body></html>"""

DASHBOARD_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Incident Response Console</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101827;color:#e5e7eb;font:15px system-ui}
header{display:flex;align-items:center;justify-content:space-between;padding:20px 5%;border-bottom:1px solid #334155}
h1,h2,p{margin-top:0}h1{font-size:23px;margin-bottom:0}main{max-width:1200px;margin:auto;padding:28px 24px}
.cards,.layout{display:grid;gap:16px}.cards{grid-template-columns:repeat(3,1fr);margin-bottom:22px}
.layout{grid-template-columns:minmax(250px,1fr) minmax(300px,1.5fr)}
section,article{background:#192538;border:1px solid #334155;border-radius:12px;padding:18px}
.metric{font-size:30px;font-weight:700}.muted{color:#a5b4c8}.critical{color:#fda4af}.warning{color:#fcd34d}
button{background:#304766;color:#fff;border:1px solid #486180;border-radius:7px;padding:9px 13px;cursor:pointer;font:inherit}
button:hover{background:#405c81}.row{display:block;width:100%;text-align:left;margin:8px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101827;padding:12px;border-radius:8px}
#message{color:#fcd34d;min-height:24px}#actions{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
@media(max-width:720px){.layout,.cards{grid-template-columns:1fr}}
</style></head><body>
<header><h1>Incident Response Console</h1><button id="logout">Sign out</button></header>
<main><div class="cards">
<article><div class="muted">Open incidents</div><div id="open" class="metric">–</div></article>
<article><div class="muted">Open critical</div><div id="critical" class="metric critical">–</div></article>
<article><div class="muted">Resolved</div><div id="resolved" class="metric">–</div></article>
</div><p id="message" role="status"></p>
<div class="layout"><section><h2>Incidents</h2><button id="refresh">Refresh</button><div id="list"></div></section>
<section><h2>Incident details</h2><div id="details" class="muted">Select an incident.</div>
<div id="actions"></div><pre id="output" hidden></pre></section></div></main>
<script>
let selected = null;
const el = id => document.getElementById(id);
async function api(path, method = 'GET') {
  const response = await fetch(path, {method});
  if (response.status === 401) { location.href = '/login'; throw Error('Sign in required'); }
  const body = await response.json();
  if (!response.ok) throw Error(typeof body.detail === 'string' ? body.detail : 'Request failed');
  return body;
}
function button(label, action, className = '') {
  const b = document.createElement('button'); b.textContent = label; b.className = className;
  b.onclick = () => Promise.resolve().then(action).catch(e => { el('message').textContent = e.message; });
  return b;
}
function output(value) { el('output').hidden = false; el('output').textContent = JSON.stringify(value, null, 2); }
function select(item) {
  selected = item;
  el('details').textContent = item.service + ' · ' + item.severity + ' · ' + item.status + ' — ' + item.reason;
  el('output').hidden = true; el('actions').replaceChildren();
  el('actions').append(button('Investigate', async () => output(await api('/incidents/' + item.id + '/investigations', 'POST'))));
  if (item.status === 'open') {
    el('actions').append(button('Propose demo reset', async () => {
      const proposal = await api('/incidents/' + item.id + '/remediations', 'POST');
      output(proposal); el('actions').querySelectorAll('.proposal').forEach(b => b.remove());
      function showExecute() {
        el('actions').querySelectorAll('.proposal').forEach(b => b.remove());
        el('actions').append(button('Execute reset', async () => {
          if (!confirm('Execute the approved demo reset?')) return;
          output(await api('/remediations/' + proposal.id + '/execute', 'POST'));
          el('actions').querySelectorAll('.proposal').forEach(b => b.remove());
        }, 'proposal'));
      }
      if (proposal.status === 'approved') showExecute();
      if (proposal.status === 'pending') el('actions').append(button('Approve reset', async () => {
        if (!confirm('Approve this demo reset?')) return;
        const approved = await api('/remediations/' + proposal.id + '/approve', 'POST'); output(approved);
        showExecute();
      }, 'proposal'));
    }));
    el('actions').append(button('Resolve', async () => {
      if (!confirm('Resolve this incident?')) return;
      output(await api('/incidents/' + item.id + '/resolve', 'POST')); await refresh();
    }));
  }
}
async function refresh() {
  const items = await api('/incidents');
  el('open').textContent = items.filter(i => i.status === 'open').length;
  el('critical').textContent = items.filter(i => i.status === 'open' && i.severity === 'critical').length;
  el('resolved').textContent = items.filter(i => i.status === 'resolved').length;
  el('list').replaceChildren();
  if (!items.length) el('list').textContent = 'No incidents yet.';
  for (const item of items) el('list').append(button(item.service + ' · ' + item.severity + ' · ' + item.status, () => select(item), 'row'));
  if (selected) { const updated = items.find(i => i.id === selected.id); if (updated) select(updated); }
  el('message').textContent = '';
}
el('refresh').onclick = () => refresh().catch(e => el('message').textContent = e.message);
el('logout').onclick = async () => { await fetch('/session/logout', {method:'POST'}); location.href = '/login'; };
refresh().catch(e => el('message').textContent = e.message);
</script></body></html>"""
