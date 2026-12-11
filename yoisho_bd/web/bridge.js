// ── Yoisho BD OS inside Sellbird's dashboard ──
//
// Served inside /static/app.js, right before Sellbird starts its first screen,
// so deep links (#yorgs, #yorg/ORG-000001) open directly. Adds one dock place,
// "Pipeline", with three views (Organizations, Opportunities, Tasks), an
// organization page, and a "Your BD" block at the top of Today. Everything
// uses Sellbird's own components (section-head, card, btn, tag, form-input,
// dialog.modal), so it looks and behaves like the rest of the dashboard.
// All names live in one object, window.yo, to stay clear of Sellbird's.

(function () {
  'use strict';
  const yo = window.yo = {};
  let V = null;                 // reference lists from /api/yoisho/vocab
  let orgId = '';               // which organization the yorg screen shows
  const state = {orgs: {sort: 'rank', dir: 'desc'}, opps: {active: '1'}, contacts: ''};

  // ── screens ──

  const PAGES = {
    yfind: {pill: 'Find', title: 'Find organizations',
            lede: 'Run one of your 15 searches. Nothing joins your CRM until you press Save.'},
    yorgs: {pill: 'Organizations', title: 'Organizations',
            lede: 'Companies, schools, universities and partners you are working on.'},
    yopps: {pill: 'Opportunities', title: 'Opportunities',
            lede: 'Learn, Study and Work opportunities. Values stay empty until you know them.'},
    ytasks: {pill: 'Tasks', title: 'Tasks', lede: 'What to do, and when. Tick a task to complete it.'},
    ycontacts: {pill: 'Contacts', title: 'Contacts', lede: 'Decision-makers at your organizations.'},
    yreplies: {pill: 'Replies', title: 'Replies',
               lede: 'Every prospect reply, forwarded to you first, then sorted and summarised.'},
    yhealth: {pill: 'Email health', title: 'Email health',
              lede: 'What went out, what came back, and the switches that keep sending safe.'},
    yemails: {pill: 'Emails', title: 'Emails',
              lede: 'First emails Claude drafted from your research. Nothing sends until you approve it.'},
    yorg: {parent: 'yorgs', title: 'Organization', lede: ''},
  };
  for (const [id, p] of Object.entries(PAGES)) {
    SCREENS[id] = p.parent ? {place: 'pipeline', parent: p.parent} : {place: 'pipeline', pill: p.pill};
  }
  PARENT_NAMES.yorgs = 'Organizations';
  SCREEN_ALIASES.pipeline = 'yorgs';
  SCREEN_ALIASES.organizations = 'yorgs';
  SCREEN_ALIASES.find = 'yfind';

  const inner = document.getElementById('inner');
  for (const [id, p] of Object.entries(PAGES)) {
    const el = document.createElement('div');
    el.id = id;
    el.className = 'section yo-page';
    el.innerHTML = `<div class="section-head"><div><h1 tabindex="-1">${escHtml(p.title)}</h1><p>${escHtml(p.lede)}</p></div>` +
      `<div class="page-actions" id="${id}-actions"></div></div><div id="${id}-body"></div>`;
    inner.appendChild(el);
  }

  // The dock: Pipeline sits right after Today.
  const dock = document.querySelector('.navlist');
  const today = dock && dock.querySelector('[data-place="today"]');
  if (today) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'navitem';
    b.dataset.place = 'pipeline';
    b.setAttribute('aria-label', 'Pipeline');
    b.onclick = () => goTab(_lastScreen.pipeline || 'yorgs');
    b.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 7h16M4 12h11M4 17h7"/><circle cx="18.5" cy="16.5" r="2.5"/></svg>' +
      '<span class="lbl" aria-hidden="true">Pipeline</span><span class="nav-count" id="nav-pipeline"></span>';
    today.after(b);
  }

  // An organization's page has its id in the address: #yorg/ORG-000001.
  const sellbirdFromHash = fromHash;
  fromHash = function () {
    const raw = (window.location.hash || '').slice(1);
    if (raw.slice(0, 5) === 'yorg/') {
      try { orgId = decodeURIComponent(raw.slice(5)); } catch { orgId = ''; }
      return orgId ? 'yorg' : 'yorgs';
    }
    return sellbirdFromHash();
  };

  const sellbirdLoad = loadCurrentTab;
  loadCurrentTab = function () {
    sellbirdLoad();
    const run = {yfind: renderFind, yorgs: renderOrgs, yopps: renderOpps, ytasks: renderTasks, ycontacts: renderContacts, yemails: renderEmails, yreplies: renderReplies, yhealth: renderHealth,
                 yorg: renderOrg, today: renderTodayBlock}[currentTab];
    if (run) ready().then(run).catch(showErr);
    if (currentTab === 'yorg' && orgId) {
      try { history.replaceState(null, '', '#yorg/' + encodeURIComponent(orgId)); } catch { /* ignore */ }
    }
  };

  yo.openOrg = id => { orgId = id; showTab('yorg'); };

  // ── helpers ──

  async function ready() {
    if (!V) V = await call('/vocab');
  }

  async function call(path, method, data) {
    const opts = {method: method || 'GET', headers: {}};
    if (data !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(data); }
    let resp;
    try { resp = await authFetch('/api/yoisho' + path, opts); }
    catch { throw {status: 0, error: 'Could not reach the server. Check the private connection window is open.'}; }
    let body = {};
    try { body = await resp.json(); } catch { /* empty */ }
    if (!resp.ok) throw Object.assign({status: resp.status}, body, {error: body.error || body.detail || `Request failed (${resp.status})`});
    return body;
  }

  function showErr(e) {
    const body = document.getElementById(currentTab + '-body');
    const msg = e && e.status === 401 ? 'Signed out. Open your private dashboard link again.' : escHtml((e && e.error) || 'Something went wrong.');
    if (body) body.innerHTML = emptyState('&#9888;', 'Could not load this page', msg);
  }

  // Only http and https links are ever made clickable: a javascript: link from a
  // search result would otherwise run inside the signed-in dashboard.
  const safeUrl = u => /^https?:\/\//i.test(String(u || '').trim()) ? String(u).trim() : '';
  const lab = (table, code) => (V && V[table] && V[table][code]) || code || '';
  function options(table, selected, blank) {
    let entries = Array.isArray(V[table]) ? V[table].map(v => [v, v]) : Object.entries(V[table]);
    if (blank !== undefined) entries = entries.filter(([k]) => k !== '');
    return (blank !== undefined ? `<option value="">${escHtml(blank)}</option>` : '') +
      entries.map(([k, v]) => `<option value="${escHtml(k)}"${k === selected ? ' selected' : ''}>${escHtml(v)}</option>`).join('');
  }
  function day(d) {
    if (!d) return '';
    const date = new Date(d.length <= 10 ? d + 'T00:00:00' : d);
    return isNaN(date) ? d : date.toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'});
  }
  const todayISO = () => new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata'}).format(new Date());
  const toast = (m, t) => showToast(m, t || 'success');
  const setBody = (id, html) => { const el = document.getElementById(id + '-body'); if (el) el.innerHTML = html; };
  const setActions = (id, html) => { const el = document.getElementById(id + '-actions'); if (el) el.innerHTML = html; };
  const classTag = c => `<span class="tag ${c === 'GREEN' ? 'good' : c === 'YELLOW' ? 'wait' : 'bad'}">${escHtml(c === 'YELLOW' ? 'Yellow: review' : c.charAt(0) + c.slice(1).toLowerCase())}</span>`;
  const prioTag = o => o.priority ? `<span class="tag acc">${escHtml(o.priority)}</span>${o.opportunity_score !== null ? ` <span class="yo-dim">${escHtml(o.opportunity_score)}</span>` : ''}` : '<span class="yo-dim">Not scored</span>';

  // ── dialog forms ──

  let submitFn = null;
  const dlg = document.createElement('dialog');
  dlg.className = 'modal yo-modal';
  dlg.id = 'yo-dialog';
  dlg.setAttribute('aria-labelledby', 'yo-dialog-title');
  document.body.appendChild(dlg);
  dlg.addEventListener('close', () => { submitFn = null; });

  function openForm(title, fields, values, submitLabel, onSubmit, extraHtml) {
    values = values || {};
    const html = fields.map(([name, text, type, extra]) => {
      extra = extra || {};
      const v = values[name] ?? '';
      const fid = 'yo-f-' + name;
      const req = extra.required ? ' required' : '';
      const wide = type === 'textarea' || extra.wide ? ' yo-wide' : '';
      if (type === 'check') return `<div class="form-group${wide}"><label class="yo-check"><input type="checkbox" id="${fid}" name="${name}"${v ? ' checked' : ''}> ${escHtml(text)}</label></div>`;
      let input;
      if (type === 'textarea') input = `<textarea class="form-input" rows="3" id="${fid}" name="${name}"${req}>${escHtml(v)}</textarea>`;
      else if (type && type.startsWith('select:')) input = `<select class="form-input" id="${fid}" name="${name}"${req}>${options(type.slice(7), v, extra.blank !== undefined ? extra.blank : '')}</select>`;
      else input = `<input class="form-input" id="${fid}" name="${name}" type="${type || 'text'}" value="${escHtml(v)}"${req}${extra.placeholder ? ` placeholder="${escHtml(extra.placeholder)}"` : ''}>`;
      return `<div class="form-group${wide}"><label class="form-label" for="${fid}">${escHtml(text)}${req ? ' *' : ''}</label>${input}</div>`;
    }).join('');
    dlg.innerHTML = `<form method="dialog" id="yo-form"><div class="modal-head"><div><h3 id="yo-dialog-title">${escHtml(title)}</h3></div>
      <button type="button" class="btn btn-ghost btn-sm btn-icon" aria-label="Close" onclick="yo.close()">&times;</button></div>
      <div class="modal-body"><div class="yo-grid">${html}</div>${extraHtml || ''}<div id="yo-form-err"></div></div>
      <div class="modal-foot"><button type="button" class="btn btn-ghost" onclick="yo.close()">Cancel</button>
      <button type="submit" class="btn btn-primary">${escHtml(submitLabel || 'Save')}</button></div></form>`;
    submitFn = onSubmit;
    dlg.querySelector('form').addEventListener('submit', submit);
    if (!dlg.open) dlg.showModal();
    const first = dlg.querySelector('input:not([type=checkbox]), select, textarea');
    if (first) first.focus();
  }
  yo.close = () => { if (dlg.open) dlg.close(); };

  async function submit(event) {
    event.preventDefault();
    const form = event.target;
    const data = {};
    for (const el of form.elements) if (el.name) data[el.name] = el.type === 'checkbox' ? el.checked : el.value.trim();
    const err = document.getElementById('yo-form-err');
    err.innerHTML = '';
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try { await submitFn(data); yo.close(); }
    catch (e) {
      let html = `<div class="yo-err">${escHtml(e.error || 'Could not save.')}`;
      if (e.status === 409 && e.existing) html += ` <a href="#" onclick="yo.close();yo.openOrg('${escHtml(e.existing.id)}');return false">Open ${escHtml(e.existing.name)}</a>`;
      err.innerHTML = html + '</div>';
    } finally { btn.disabled = false; }
  }

  // Only changed fields go to the server, so the change log stays accurate.
  function changed(before, after) {
    const out = {};
    for (const [k, v] of Object.entries(after)) {
      if (k.startsWith('_')) { if (v) out[k] = v; continue; }
      const old = before[k] === null || before[k] === undefined ? '' : before[k];
      const norm = typeof v === 'boolean' ? (v ? 1 : 0) : v;
      if (String(old) !== String(norm)) out[k] = norm;
    }
    return out;
  }
  const REASON = ['_reason', 'Reason for the change (optional)', 'text', {wide: true}];

  const ORG_FORM = [
    ['name', 'Name', 'text', {required: true}], ['website', 'Website', 'text', {placeholder: 'example.com'}], ['email_domain', 'Email domain, if staff use a different one', 'text', {placeholder: 'mail.example.com'}],
    ['org_type', 'Organization type', 'select:org_types', {blank: 'Choose'}], ['industry', 'Industry'],
    ['sub_industry', 'Sub-industry'], ['country', 'Country'], ['state_region', 'State / Prefecture'], ['city', 'City'],
    ['crm_stage', 'CRM stage', 'select:crm_stage'], ['next_action', 'Next action'],
    ['next_action_date', 'Next action date', 'date'], ['notes', 'Notes', 'textarea'],
  ];
  const CONTACT_FORM = [
    ['name', 'Name', 'text', {required: true}], ['source', 'Where you found this person', 'text', {required: true, placeholder: 'Company website page, event, introduction by...'}],
    ['job_title', 'Job title'], ['department', 'Department'],
    ['email', 'Email', 'email'], ['email_source', 'Where the email came from', 'text', {placeholder: 'Company website, business card, Hunter'}],
    ['verification_status', 'Email check', 'select:verification'], ['linkedin', 'LinkedIn URL', 'url'],
    ['country', 'Country'], ['language', 'Language'], ['relevance', 'Why this person'],
    ['next_follow_up', 'Next follow-up', 'date'], ['is_primary', 'Primary contact (2 at most per organization)', 'check'],
    ['notes', 'Notes', 'textarea'],
  ];
  const OPP_FORM = [
    ['name', 'Opportunity', 'text', {required: true}], ['pillar', 'Pillar', 'select:pillar', {required: true, blank: 'Choose'}],
    ['opp_type', 'Type', 'text', {placeholder: 'Corporate training, student recruitment'}], ['stage', 'Stage', 'select:opp_stage'],
    ['description', 'Description', 'textarea'], ['evidence', 'Evidence', 'textarea'],
    ['hypothesis', 'Hypothesis (not yet proven)', 'textarea'],
    ['potential_value', 'Potential value (only if known)', 'text', {placeholder: 'Leave empty if unknown'}],
    ['probability', 'Probability % (only if known)', 'number'], ['target_date', 'Target date', 'date'],
    ['next_action', 'Next action'], ['next_action_date', 'Next action date', 'date'], ['outcome', 'Outcome'],
    ['notes', 'Notes', 'textarea'],
  ];
  const TASK_FORM = [
    ['title', 'Task', 'text', {required: true, wide: true}], ['due_date', 'Due date', 'date'],
    ['priority', 'Priority', 'select:task_priority'], ['task_type', 'Type', 'text', {placeholder: 'Research, follow-up, call'}],
    ['notes', 'Notes', 'textarea'],
  ];
  const NOTE_FORM = [
    ['kind', 'What happened', 'select:interaction_kind', {required: true}], ['occurred_on', 'Date', 'date'],
    ['summary', 'Summary', 'textarea'], ['outcome', 'Outcome'], ['next_action', 'Next action'],
    ['next_action_date', 'Next action date', 'date'],
  ];

  const refresh = () => loadCurrentTab();

  // ── Today: "Your BD" block at the top ──

  async function renderTodayBlock() {
    const host = document.getElementById('today');
    if (!host) return;
    let block = document.getElementById('yo-today');
    if (!block) {
      block = document.createElement('section');
      block.id = 'yo-today';
      block.className = 'yo-today';
      const head = host.querySelector('.section-head, h1');
      const anchor = head ? head.closest('.section-head') || head : null;
      if (anchor && anchor.parentNode === host) anchor.after(block); else host.prepend(block);
    }
    const [c, n] = await Promise.all([call('/counts'), call('/next-actions')]);
    const stat = (num, text, tab) => `<button type="button" class="yo-stat" onclick="goTab('${tab}')"><span class="yo-num">${escHtml(num)}</span><span>${escHtml(text)}</span></button>`;
    const tone = {High: 'acc', Medium: 'wait', Low: ''};
    const open = a => a.target.org ? `yo.openOrg('${escHtml(a.target.org)}')` : `goTab('${escHtml(a.target.tab || 'yorgs')}')`;
    const acts = n.actions.map((a, i) => `<li><div class="yo-next"><span class="yo-next-n">${i + 1}</span><div>
        <div class="yo-name">${escHtml(a.title)} <span class="tag ${tone[a.priority] || ''}">${escHtml(a.priority)}</span></div>
        <div class="yo-dim">${escHtml(a.why)}${a.org_name && !a.title.includes(a.org_name) ? ' · ' + escHtml(a.org_name) : ''}</div>
        <div class="yo-dim">Expected: ${escHtml(a.outcome)} · About ${escHtml(a.minutes)} min</div></div></div>
        <button class="btn btn-secondary btn-sm" onclick="${open(a)}">Open</button></li>`).join('');
    const ADDED = {yo_organizations: 'added', yo_contacts: 'contact added', yo_opportunities: 'opportunity added',
      yo_tasks: 'task added', yo_interactions: 'note added'};
    const what = r => r.field === 'created' ? (ADDED[r.entity] || 'added') + (r.entity !== 'yo_organizations' && r.entity !== 'yo_interactions' && r.new_value ? ': ' + r.new_value : '') : ({research_status: 'researched', priority: 'scored', competitor_class: 'class changed',
      relationship_status: 'relationship changed', stage: 'stage changed', status: 'task updated'}[r.field] || r.field);
    const recent = n.recent.map(r => `<li><div>${r.org_id ? `<a href="#" class="yo-name" onclick="yo.openOrg('${escHtml(r.org_id)}');return false">${escHtml(r.org_name || r.org_id)}</a>` : '<span class="yo-name">No organization</span>'} <span class="yo-dim">${escHtml(what(r))}${r.new_value && r.field !== 'created' ? ': ' + escHtml(lab(r.field, r.new_value) || r.new_value) : ''}</span></div>
      <span class="yo-dim">${escHtml(day(r.at))}</span></li>`).join('');
    block.innerHTML = `<div class="yo-today-head"><h2>Your business development</h2><a href="#yorgs" onclick="goTab('yorgs');return false">Open Pipeline</a></div>
      <div class="yo-stats">${stat(c.organizations, 'Organizations', 'yorgs')}${stat(c.researched, 'Researched', 'yorgs')}${stat(c.qualified, 'Qualified', 'yorgs')}${stat(c.p1, 'P1', 'yorgs')}
      ${stat(c.active_opportunities, 'Active opportunities', 'yopps')}${stat(c.tasks_due, 'Tasks due', 'ytasks')}${stat(c.added_7_days, 'Added this week', 'yorgs')}</div>
      <div class="card yo-due"><div class="card-title">Next actions</div>
        ${acts ? `<ul class="yo-list">${acts}</ul>` : '<p class="lede">Nothing waiting. Run a search under Pipeline, then Find, to add organizations.</p>'}</div>
      ${recent ? `<div class="card"><div class="card-title">Recent changes</div><ul class="yo-list yo-small">${recent}</ul></div>` : ''}`;
    const count = document.getElementById('nav-pipeline');
    if (count) { count.textContent = c.tasks_due || ''; count.classList.toggle('on', c.tasks_due > 0); }
  }

  // ── organizations ──

  async function renderOrgs() {
    const f = state.orgs;
    const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
    const data = await call('/orgs?' + qs);
    setActions('yorgs', `<button class="btn btn-ghost btn-sm" onclick="yo.importList()">Import list (CSV)</button>
      <button class="btn btn-secondary btn-sm" onclick="yo.findSites()">Find websites</button>
      <button class="btn btn-primary btn-sm" onclick="yo.addOrg()">${icon('plus')}Add organization</button>`);
    const sel = (name, table, text) => `<div class="form-group"><label class="form-label" for="yo-${name}">${escHtml(text)}</label>
      <select class="form-input" id="yo-${name}" onchange="yo.filter('${name}', this.value)">${options(table, f[name] || '', 'All')}</select></div>`;
    const filtered = Object.entries(f).some(([k, v]) => v && !['sort', 'dir'].includes(k));
    const rows = data.items.map(o => `<tr class="yo-row${o.archived_at ? ' yo-archived' : ''}" tabindex="0" onclick="yo.openOrg('${escHtml(o.id)}')" onkeydown="if(event.key==='Enter')yo.openOrg('${escHtml(o.id)}')">
      <td><div class="yo-name">${escHtml(o.name)}</div><div class="yo-dim">${escHtml(o.domain || 'no website')}</div></td>
      <td>${escHtml([o.city, o.country].filter(Boolean).join(', '))}</td><td>${escHtml(o.org_type)}</td><td>${prioTag(o)}</td>
      <td><div class="yo-tags">${classTag(o.competitor_class)}${o.relationship_status !== 'COLD_PROSPECT' ? `<span class="tag">${escHtml(lab('relationship_status', o.relationship_status))}</span>` : ''}</div></td>
      <td>${escHtml(lab('japan_connection', o.japan_connection))}</td>
      <td>${escHtml(o.next_action)}${o.next_action_date ? `<div class="yo-dim">${escHtml(day(o.next_action_date))}</div>` : ''}</td></tr>`).join('');
    setBody('yorgs', `<div id="yo-sites"></div><div class="card yo-filters"><div class="yo-filter-row">
        <div class="form-group yo-grow"><label class="form-label" for="yo-search">Search</label><input class="form-input" id="yo-search" type="search" value="${escHtml(f.search || '')}" placeholder="Name, website, city, industry" onchange="yo.filter('search', this.value)"></div>
        ${sel('priority', 'priority', 'Priority')}${sel('competitor_class', 'competitor_class', 'Class')}
        ${sel('relationship_status', 'relationship_status', 'Relationship')}${sel('japan_connection', 'japan_connection', 'Japan')}
        <div class="form-group"><label class="form-label" for="yo-org_type">Type</label><select class="form-input" id="yo-org_type" onchange="yo.filter('org_type', this.value)">${options('org_types', f.org_type || '', 'All')}</select></div>
        <div class="form-group"><label class="form-label" for="yo-sort">Sort</label><select class="form-input" id="yo-sort" onchange="yo.filter('sort', this.value)">
          ${[['rank', 'Rank (score, then territory)'], ['updated', 'Recently updated'], ['added', 'Recently added'], ['name', 'Name'], ['score', 'Score'], ['next_action_date', 'Next action date'], ['city', 'City']]
            .map(([k, t]) => `<option value="${k}"${f.sort === k ? ' selected' : ''}>${t}</option>`).join('')}</select></div>
        <label class="yo-check"><input type="checkbox" ${f.archived ? 'checked' : ''} onchange="yo.filter('archived', this.checked ? '1' : '')"> Show archived</label>
      </div></div>
      ${data.items.length ? `<div class="card flush"><table><thead><tr><th>Name</th><th>Location</th><th>Type</th><th>Priority</th><th>Labels</th><th>Japan</th><th>Next action</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : filtered ? emptyState('&#128269;', 'No matches', 'No organization matches these filters. <a href="#" onclick="yo.clearFilters();return false">Clear filters</a>')
        : emptyState('&#127981;', 'No organizations yet', 'Import your list, run a search under Find, or add one by hand.')}`);
    renderSites().catch(() => {});
  }
  yo.filter = (name, value) => {
    state.orgs[name] = value;
    if (name === 'sort') state.orgs.dir = ['name', 'city', 'next_action_date'].includes(value) ? 'asc' : 'desc';
    renderOrgs().catch(showErr);
  };
  yo.clearFilters = () => { state.orgs = {sort: 'rank', dir: 'desc'}; renderOrgs().catch(showErr); };
  yo.addOrg = () => ready().then(() => openForm('Add organization', ORG_FORM.filter(f => f[0] !== 'crm_stage'), {}, 'Add', async data => {
    const org = await call('/orgs', 'POST', data);
    toast(`${org.name} added as ${org.id}`);
    yo.openOrg(org.id);
  }));

  async function renderOrg() {
    if (!orgId) { showTab('yorgs'); return; }
    const d = await call('/orgs/' + encodeURIComponent(orgId));
    const o = d.org;
    const co = d.cold_outreach;
    const head = document.querySelector('#yorg .section-head h1');
    if (head) head.textContent = o.name;
    const lede = document.querySelector('#yorg .section-head p');
    if (lede) lede.innerHTML = `<span class="yo-tags"><span class="tag">${escHtml(o.id)}</span>
      ${o.website ? `<a class="tag" href="${escHtml(safeUrl(/^[a-z][a-z0-9+.-]*:/i.test(o.website) ? o.website : 'https://' + o.website))}" target="_blank" rel="noopener noreferrer">${escHtml(o.domain || o.website)}</a>` : ''}
      ${o.priority ? `<span class="tag acc">${escHtml(o.priority)}</span>` : ''}${classTag(o.competitor_class)}
      <span class="tag">${escHtml(lab('relationship_status', o.relationship_status))}</span>${o.archived_at ? '<span class="tag bad">Archived</span>' : ''}</span>`;
    document.title = o.name + ' · Yoisho BD OS';
    setActions('yorg', `<button class="btn btn-secondary btn-sm" onclick="yo.editOrg()">Edit details</button>` +
      (o.archived_at ? `<button class="btn btn-secondary btn-sm" onclick="yo.restoreOrg()">Restore</button>` : `<button class="btn btn-ghost btn-sm" onclick="yo.archiveOrg()">Archive</button>`));
    const activeContacts = d.contacts.filter(c => !c.archived_at);
    const dl = [['Type', o.org_type], ['Industry', [o.industry, o.sub_industry].filter(Boolean).join(' / ')],
      ['Location', [o.city, o.state_region, o.country].filter(Boolean).join(', ')], ['CRM stage', lab('crm_stage', o.crm_stage)],
      ['Japan connection', lab('japan_connection', o.japan_connection)], ['Research', lab('research_status', o.research_status)],
      ['Score', o.opportunity_score ?? 'Not scored'], ['Last contact', day(o.last_contact) || 'None recorded'],
      ['Next action', [o.next_action, day(o.next_action_date)].filter(Boolean).join(', ') || 'None set'], ['Added', day(o.created_at)]];
    setBody('yorg', `
      <div class="yo-banner ${co.allowed ? 'good' : o.competitor_class === 'YELLOW' ? 'wait' : 'bad'}">Cold outreach: ${co.allowed ? 'allowed. Draft a first email from a contact with a verified address.' : escHtml(co.reason)}</div>
      <div class="yo-two">
        <div class="card"><div class="card-title">Details</div><dl class="yo-dl">${dl.map(([k, v]) => `<dt>${escHtml(k)}</dt><dd>${escHtml(v)}</dd>`).join('')}</dl>
          ${o.notes ? `<p class="yo-notes">${escHtml(o.notes)}</p>` : ''}</div>
        <div class="card"><div class="card-title">Labels</div><p class="lede">Red stops all cold outreach. Only you set Red. Every change needs a reason and is logged.</p>
          <div class="yo-grid"><div class="form-group"><label class="form-label" for="yo-class">Competitor class</label><select class="form-input" id="yo-class">${options('competitor_class', o.competitor_class)}</select></div>
          <div class="form-group"><label class="form-label" for="yo-class-reason">Reason</label><input class="form-input" id="yo-class-reason" placeholder="Why"></div></div>
          <div class="yo-actions"><button class="btn btn-secondary btn-sm" onclick="yo.saveClass()">Save class</button>${o.competitor_reason ? `<span class="yo-dim">Now: ${escHtml(o.competitor_reason)} (${escHtml(o.competitor_set_by)})</span>` : ''}</div>
          <div class="yo-grid"><div class="form-group"><label class="form-label" for="yo-rel">Relationship status</label><select class="form-input" id="yo-rel">${options('relationship_status', o.relationship_status)}</select></div>
          <div class="form-group"><label class="form-label" for="yo-rel-note">Note</label><input class="form-input" id="yo-rel-note" value="${escHtml(o.relationship_note)}"></div></div>
          <div class="yo-actions"><button class="btn btn-secondary btn-sm" onclick="yo.saveRel()">Save relationship</button></div></div>
      </div>
      ${scoreCard(d)}
      ${briefCard(d)}
      <div class="card"><div class="yo-card-head"><div class="card-title">Contacts (${activeContacts.length})</div><div class="yo-actions">
        ${o.domain ? `<button class="btn btn-ghost btn-sm" onclick="yo.hunterPeople()" title="Uses 1 of your 25 free Hunter searches this month">Find people (Hunter)</button>` : ''}
        <button class="btn btn-secondary btn-sm" onclick="yo.addContact()">${icon('plus')}Add contact</button></div></div>
        <div id="yo-hunter"></div>
        ${d.contacts.length ? `<ul class="yo-list">${d.contacts.map(c => `<li class="${c.archived_at ? 'yo-archived' : ''}"><div><a href="#" onclick="yo.editContact('${escHtml(c.id)}');return false" class="yo-name">${escHtml(c.name)}</a>${c.is_primary ? ' <span class="tag acc">Primary</span>' : ''}${d.outreach && d.outreach[c.id] ? ` <span class="tag">${escHtml(d.outreach[c.id])}</span>` : ''}
          <div class="yo-dim">${escHtml([c.job_title, c.department].filter(Boolean).join(', '))}${c.email ? ` · ${escHtml(c.email)} <span class="tag ${c.verification_status === 'VERIFIED' ? 'good' : c.verification_status === 'INVALID' ? 'bad' : 'wait'}">${escHtml(lab('verification', c.verification_status))}</span> from ${escHtml(c.email_source)}` : ''}</div>
          <div class="yo-dim">Found: ${safeUrl(c.source) ? `<a href="${escHtml(safeUrl(c.source))}" target="_blank" rel="noopener noreferrer">${escHtml(c.source)}</a>` : escHtml(c.source || 'no source recorded')}</div></div>
          ${c.archived_at ? '<span class="yo-dim">Archived</span>' : !c.email && o.domain ? `<button class="btn btn-secondary btn-sm" onclick="yo.findEmail('${escHtml(c.id)}')">Find email</button>`
            : co.allowed && !(d.outreach && d.outreach[c.id]) && d.draftable && d.draftable[c.id] ? `<button class="btn btn-primary btn-sm" onclick="yo.draft('${escHtml(c.id)}')">Draft email</button>`
            : !(d.outreach && d.outreach[c.id]) && d.done_brief ? `<button class="btn btn-ghost btn-sm" onclick="yo.linkedinNote('${escHtml(c.id)}')">LinkedIn note</button>` : ''}</li>`).join('')}</ul>`
          : '<p class="lede">No contacts yet. Add someone a research brief names, find people through Hunter, or add someone you know. Up to 2 primary contacts. Every contact needs a source.</p>'}</div>
      <div class="card"><div class="card-title">Emails (${d.drafts.length})</div>
        ${d.drafts.length ? `<ul class="yo-list">${d.drafts.map(draftLine).join('')}</ul>` : '<p class="lede">No emails yet. Draft one from a contact above.</p>'}</div>
      <div class="card"><div class="yo-card-head"><div class="card-title">Opportunities</div><button class="btn btn-secondary btn-sm" onclick="yo.addOpp()">${icon('plus')}Add opportunity</button></div>
        ${d.opportunities.length ? `<ul class="yo-list">${d.opportunities.map(p => `<li class="${p.archived_at ? 'yo-archived' : ''}"><div><a href="#" onclick="yo.editOpp('${escHtml(p.id)}');return false" class="yo-name">${escHtml(p.name)}</a>
          <div class="yo-dim">${escHtml(lab('pillar', p.pillar))} · ${escHtml(lab('opp_stage', p.stage))}${p.next_action ? ` · Next: ${escHtml(p.next_action)}` : ''}</div></div></li>`).join('')}</ul>`
          : '<p class="lede">No opportunities yet. If there is no real opportunity, leave this empty.</p>'}</div>
      <div class="card"><div class="yo-card-head"><div class="card-title">Tasks</div><button class="btn btn-secondary btn-sm" onclick="yo.addTask('${escHtml(o.id)}')">${icon('plus')}Add task</button></div>
        ${d.tasks.length ? `<ul class="yo-list">${d.tasks.map(taskLine).join('')}</ul>` : '<p class="lede">No tasks for this organization.</p>'}</div>
      <div class="card"><div class="yo-card-head"><div class="card-title">Calls, meetings and notes</div><button class="btn btn-secondary btn-sm" onclick="yo.addNote()">${icon('plus')}Record</button></div>
        ${d.interactions.length ? `<ul class="yo-list">${d.interactions.map(i => `<li><div><span class="tag">${escHtml(lab('interaction_kind', i.kind))}</span> <span class="yo-dim">${escHtml(day(i.occurred_on))}</span>
          <div class="yo-notes">${escHtml(i.summary)}</div>${i.outcome ? `<div class="yo-dim">Outcome: ${escHtml(i.outcome)}</div>` : ''}</div></li>`).join('')}</ul>`
          : '<p class="lede">Nothing recorded yet. Record calls, meetings, introductions and notes here.</p>'}</div>
      <div class="card"><div class="card-title">Research evidence</div>
        ${d.evidence.length ? `<ul class="yo-list">${d.evidence.map(e => `<li><div><span class="tag ${e.label === 'FACT' ? 'good' : e.label === 'INFERENCE' ? 'wait' : ''}">${escHtml(lab('evidence_label', e.label))}</span> ${escHtml(e.claim)}
          ${safeUrl(e.source_url) ? `<div class="yo-dim"><a href="${escHtml(safeUrl(e.source_url))}" target="_blank" rel="noopener noreferrer">${escHtml(e.source_title || e.source_url)}</a>${e.source_date ? ` · ${escHtml(e.source_date)}` : ''}</div>` : ''}</div></li>`).join('')}</ul>`
          : '<p class="lede">No evidence yet. Run a research brief above. Every finding lands here with its source.</p>'}</div>
      <div class="card"><div class="card-title">Change log</div>
        ${d.history.length ? `<ul class="yo-list yo-small">${d.history.slice().reverse().map(h => `<li><div><b>${escHtml(h.field)}</b>: ${escHtml(h.old_value ?? '')} → ${escHtml(h.new_value ?? '')}${h.reason ? ` <span class="yo-dim">(${escHtml(h.reason)})</span>` : ''}</div><span class="yo-dim">${escHtml(h.actor)}, ${escHtml(day(h.at))}</span></li>`).join('')}</ul>` : '<p class="lede">No changes yet.</p>'}</div>`);

    yo.editOrg = () => openForm('Edit details', [...ORG_FORM, REASON], o, 'Save', async data => {
      const diff = changed(o, data);
      if (Object.keys(diff).some(k => !k.startsWith('_'))) { await call('/orgs/' + o.id, 'PATCH', diff); toast('Saved'); }
      refresh();
    });
    yo.saveClass = async () => {
      try { await call(`/orgs/${o.id}/competitor`, 'POST', {value: document.getElementById('yo-class').value, reason: document.getElementById('yo-class-reason').value}); toast('Class saved'); refresh(); }
      catch (e) { toast(e.error || 'Could not save', 'error'); }
    };
    yo.saveRel = async () => {
      try { await call(`/orgs/${o.id}/relationship`, 'POST', {value: document.getElementById('yo-rel').value, note: document.getElementById('yo-rel-note').value}); toast('Relationship saved'); refresh(); }
      catch (e) { toast(e.error || 'Could not save', 'error'); }
    };
    yo.archiveOrg = () => openForm('Archive ' + o.name, [['reason', 'Reason', 'text', {wide: true}]], {}, 'Archive', async data => {
      await call(`/orgs/${o.id}/archive`, 'POST', data); toast('Archived. Restore it any time.'); refresh();
    });
    yo.restoreOrg = async () => { await call(`/orgs/${o.id}/restore`, 'POST', {}); toast('Restored'); refresh(); };
    yo.research = async depth => {
      try { await call(`/orgs/${o.id}/research`, 'POST', {depth}); toast(depth === 'L1' ? 'Quick research started' : 'Full research started'); refresh(); }
      catch (e) { toast(e.error || 'Could not start research', 'error'); }
    };
    yo.rescore = async () => {
      try { const r = await call(`/orgs/${o.id}/score`, 'POST', {}); toast(`Score ${r.total}, ${r.priority === 'MONITOR' ? 'Monitor' : r.priority}`); refresh(); }
      catch (e) { toast(e.error || 'Could not score', 'error'); }
    };
    yo.contactFromBrief = async i => {
      try { const c = await call(`/orgs/${o.id}/contacts/from-brief`, 'POST', {index: i}); toast(`${c.name} added as a contact`); refresh(); }
      catch (e) { toast(e.error || 'Could not add', 'error'); }
    };
    yo.findEmail = async id => {
      toast('Looking up and checking the email…');
      try { const r = await call(`/contacts/${id}/find-email`, 'POST', {});
        toast(r.found ? `Found: ${r.contact.email} (${lab('verification', r.contact.verification_status)})` : 'No deliverable email found', r.found ? undefined : 'error'); refresh(); }
      catch (e) { toast(e.error || 'Lookup failed', 'error'); }
    };
    yo.linkedinNote = async id => {
      toast('Claude is writing a LinkedIn note…');
      try {
        const r = await call(`/contacts/${id}/linkedin-note`, 'POST', {});
        openForm('LinkedIn connection note', [['note', `Note (${r.chars} of 300 characters)`, 'textarea', {}]], {note: r.note}, 'Copy note', async data => {
          await navigator.clipboard.writeText(data.note); toast('Copied. Paste it into your LinkedIn invitation.');
        }, `${r.problems.length ? `<p class="yo-banner bad">${escHtml(r.problems.join('. '))}</p>` : ''}<p class="yo-dim">You send this yourself. <a href="${escHtml(r.search_url)}" target="_blank" rel="noopener noreferrer">Find this person on LinkedIn</a>, press Connect, then Add a note.</p>`);
      } catch (e) { toast(e.error || 'Could not write a note', 'error'); }
    };
    yo.hunterPeople = async () => {
      const box = document.getElementById('yo-hunter');
      box.innerHTML = '<div class="yo-banner wait"><span class="yo-spin"></span> Asking Hunter…</div>';
      try {
        const r = await call(`/orgs/${o.id}/hunter-people`, 'POST', {});
        yo._hunter = r.people;
        box.innerHTML = r.people.length ? `<div class="yo-banner">Hunter lists ${r.listed} people at ${escHtml(r.domain)}. Decision-makers:</div><ul class="yo-list">${r.people.map((p, i) =>
          `<li><div><b>${escHtml(p.name)}</b>, ${escHtml(p.title)}<div class="yo-dim">${escHtml(p.email || 'no email')} · ${escHtml(lab('verification', p.verification))}</div></div>
          <button class="btn btn-secondary btn-sm" onclick="yo.addHunter(${i})">${icon('plus')}Add</button></li>`).join('')}</ul>`
          : `<div class="yo-banner">Hunter lists ${r.listed} people at ${escHtml(r.domain)}, none in a decision-making role.</div>`;
      } catch (e) { box.innerHTML = `<div class="yo-err">${escHtml(e.error || 'Hunter failed')}</div>`; }
    };
    yo.addHunter = async i => {
      try { const c = await call(`/orgs/${o.id}/contacts/from-hunter`, 'POST', yo._hunter[i]); toast(`${c.name} added`); refresh(); }
      catch (e) { toast(e.error || 'Could not add', 'error'); }
    };
    yo.applySuggestion = async (field, value, briefId) => {
      try { await call('/orgs/' + o.id, 'PATCH', {[field]: value, _reason: 'from research ' + briefId}); toast('Applied'); refresh(); }
      catch (e) { toast(e.error || 'Could not apply', 'error'); }
    };
    yo.oppFromBrief = i => {
      const p = d.done_brief.content.opportunities[i];
      openForm('Add opportunity', OPP_FORM, {stage: 'IDENTIFIED', name: p.title || p.offer_label, pillar: p.pillar,
        opp_type: p.offer_label, description: [p.why, p.timing && 'Timing: ' + p.timing, p.approach && 'Approach: ' + p.approach].filter(Boolean).join('\n'),
        evidence: [p.quote && '“' + p.quote + '”', p.source_url, '(' + d.done_brief.id + ', ' + (p.label === 'FACT' ? 'verified fact' : 'inference') + ')'].filter(Boolean).join(' '),
        hypothesis: p.hypothesis, next_action: p.next_action, notes: [p.potential && 'Potential: ' + p.potential, p.importance && 'Importance: ' + p.importance].filter(Boolean).join(', ')}, 'Add', async data => {
        await call('/opportunities', 'POST', Object.assign({org_id: o.id, origin: 'research ' + d.done_brief.id}, data)); toast('Opportunity added'); refresh();
      });
    };
    clearTimeout(yo._briefPoll);
    if (d.brief && d.brief.status === 'RUNNING') yo._briefPoll = setTimeout(() => { if (location.hash.startsWith('#yorg/' + o.id)) refresh(); }, 5000);
    yo.addContact = () => openForm('Add contact', CONTACT_FORM, {verification_status: 'UNVERIFIED'}, 'Add', async data => {
      await call('/contacts', 'POST', Object.assign({org_id: o.id}, data)); toast('Contact added'); refresh();
    });
    yo.addOpp = () => openForm('Add opportunity', OPP_FORM, {stage: 'IDENTIFIED'}, 'Add', async data => {
      await call('/opportunities', 'POST', Object.assign({org_id: o.id}, data)); toast('Opportunity added'); refresh();
    });
    yo.addNote = () => openForm('Record a call, meeting or note', NOTE_FORM, {kind: 'NOTE', occurred_on: todayISO()}, 'Save', async data => {
      await call('/interactions', 'POST', Object.assign({org_id: o.id}, data)); toast('Recorded'); refresh();
    });
  }

  // ── contacts ──

  yo.editContact = async id => {
    await ready();
    const c = (await call('/contacts?archived=1')).items.find(x => x.id === id);
    if (!c) { toast('Contact not found', 'error'); return; }
    openForm(c.name, [...CONTACT_FORM, REASON], c, 'Save', async data => {
      const diff = changed(c, data);
      if (Object.keys(diff).length) await call('/contacts/' + c.id, 'PATCH', diff);
      toast('Saved'); refresh();
    }, `<div class="yo-actions">${c.archived_at ? `<button type="button" class="btn btn-secondary btn-sm" onclick="yo.contactArchive('${escHtml(c.id)}', false)">Restore contact</button>`
      : `<button type="button" class="btn btn-ghost btn-sm" onclick="yo.contactArchive('${escHtml(c.id)}', true)">Archive contact</button>`}</div>`);
  };
  yo.contactArchive = async (id, archive) => {
    try { await call(`/contacts/${id}/${archive ? 'archive' : 'restore'}`, 'POST', {reason: ''}); yo.close(); toast(archive ? 'Archived' : 'Restored'); refresh(); }
    catch (e) { toast(e.error || 'Could not save', 'error'); }
  };

  async function renderContacts() {
    const [data, pf] = await Promise.all([call('/contacts?search=' + encodeURIComponent(state.contacts)), call('/people-finder')]);
    setActions('ycontacts', pf.running ? '<span class="yo-dim">Finding people…</span>'
      : `<button class="btn btn-primary btn-sm" onclick="yo.findPeople()">Find people now</button>`);
    if (pf.running) setTimeout(refresh, 8000);
    const last = pf.log[0];
    const finder = `<div class="card"><div class="yo-card-head"><div class="card-title">People finder</div>
        <label class="yo-dim"><input type="checkbox" ${pf.settings.enabled ? 'checked' : ''} onchange="yo.finderSet({enabled: this.checked})"> Daily, ${escHtml(pf.settings.per_day)} organizations</label></div>
      <p class="yo-dim">Each day it takes your highest-ranked organizations open for cold email with no contacts yet, adds up to 2 decision makers from their research or from Hunter, and checks each address. Nothing is emailed.${pf.hunter_left === null ? '' : ` Hunter searches left this month: ${escHtml(pf.hunter_left)}.`}</p>
      ${last ? `<p><b>Last run ${escHtml(day(last.date))}:</b> ${escHtml(last.orgs)} organizations, ${escHtml(last.added)} people added, ${escHtml(last.verified)} with a verified address.</p>
        <ul class="yo-list">${last.results.map(r => `<li><div><a href="#" onclick="yo.openOrg('${escHtml(r.org_id)}');return false">${escHtml(r.org)}</a>
          <span class="yo-dim">${escHtml(r.added)} added, ${escHtml(r.verified)} verified${r.notes.length ? '. ' + escHtml(r.notes.join('. ')) : ''}</span></div></li>`).join('')}</ul>` : '<p class="lede">No run yet.</p>'}</div>`;
    setBody('ycontacts', finder + `<div class="card yo-filters"><div class="yo-filter-row"><div class="form-group yo-grow"><label class="form-label" for="yo-csearch">Search</label>
      <input class="form-input" id="yo-csearch" type="search" value="${escHtml(state.contacts)}" placeholder="Name, title, email, organization" onchange="yo.contactSearch(this.value)"></div></div></div>
      ${data.items.length ? `<div class="card flush"><table><thead><tr><th>Name</th><th>Organization</th><th>Role</th><th>Email</th><th>Next follow-up</th></tr></thead><tbody>
        ${data.items.map(c => `<tr class="yo-row" tabindex="0" onclick="yo.editContact('${escHtml(c.id)}')"><td class="yo-name">${escHtml(c.name)}${c.is_primary ? ' <span class="tag acc">Primary</span>' : ''}</td>
        <td><a href="#" onclick="event.stopPropagation();yo.openOrg('${escHtml(c.org_id)}');return false">${escHtml(c.org_name)}</a></td><td>${escHtml(c.job_title)}</td>
        <td>${escHtml(c.email)}${c.email ? `<div class="yo-dim">${escHtml(lab('verification', c.verification_status))}</div>` : ''}</td><td>${escHtml(day(c.next_follow_up))}</td></tr>`).join('')}</tbody></table></div>`
        : emptyState('&#128100;', state.contacts ? 'No matches' : 'No contacts yet', state.contacts ? 'No contact matches this search.' : 'Press Find people now, or add a person from an organization page.')}`);
  }
  yo.contactSearch = q => { state.contacts = q; renderContacts().catch(showErr); };
  yo.findPeople = async () => {
    try { await call('/people-finder/run', 'POST', {}); toast('Finding people at your top organizations'); refresh(); } catch (e) { toast(e.error || 'Could not start', 'error'); }
  };
  yo.finderSet = async data => {
    try { await call('/people-finder', 'PUT', data); toast('Saved'); refresh(); } catch (e) { toast(e.error || 'Could not save', 'error'); }
  };

  // ── opportunities ──

  yo.editOpp = async id => {
    await ready();
    const p = (await call('/opportunities?archived=1')).items.find(x => x.id === id);
    if (!p) { toast('Opportunity not found', 'error'); return; }
    openForm(p.name, [...OPP_FORM, REASON], p, 'Save', async data => {
      const diff = changed(p, data);
      if (Object.keys(diff).length) await call('/opportunities/' + p.id, 'PATCH', diff);
      toast('Saved'); refresh();
    }, `<p class="yo-dim">${escHtml(p.org_name)} · ${escHtml(p.id)}</p><div class="yo-actions">
      ${p.archived_at ? `<button type="button" class="btn btn-secondary btn-sm" onclick="yo.oppArchive('${escHtml(p.id)}', false)">Restore</button>` : `<button type="button" class="btn btn-ghost btn-sm" onclick="yo.oppArchive('${escHtml(p.id)}', true)">Archive</button>`}
      <button type="button" class="btn btn-secondary btn-sm" onclick="yo.close();yo.addTask('${escHtml(p.org_id)}','${escHtml(p.id)}')">Add task for this</button></div>`);
  };
  yo.oppArchive = async (id, archive) => {
    try { await call(`/opportunities/${id}/${archive ? 'archive' : 'restore'}`, 'POST', {reason: ''}); yo.close(); toast(archive ? 'Archived' : 'Restored'); refresh(); }
    catch (e) { toast(e.error || 'Could not save', 'error'); }
  };

  async function renderOpps() {
    const f = state.opps;
    const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
    const data = await call('/opportunities?' + qs);
    setActions('yopps', '');
    setBody('yopps', `<div class="card yo-filters"><div class="yo-filter-row">
        <div class="form-group yo-grow"><label class="form-label" for="yo-osearch">Search</label><input class="form-input" id="yo-osearch" type="search" value="${escHtml(f.search || '')}" onchange="yo.oppFilter('search', this.value)"></div>
        <div class="form-group"><label class="form-label" for="yo-pillar">Pillar</label><select class="form-input" id="yo-pillar" onchange="yo.oppFilter('pillar', this.value)">${options('pillar', f.pillar || '', 'All')}</select></div>
        <div class="form-group"><label class="form-label" for="yo-stage">Stage</label><select class="form-input" id="yo-stage" onchange="yo.oppFilter('stage', this.value)">${options('opp_stage', f.stage || '', 'All')}</select></div>
        <label class="yo-check"><input type="checkbox" ${f.active ? 'checked' : ''} onchange="yo.oppFilter('active', this.checked ? '1' : '')"> Active only</label></div></div>
      ${data.items.length ? `<div class="card flush"><table><thead><tr><th>Opportunity</th><th>Organization</th><th>Pillar</th><th>Stage</th><th>Next action</th></tr></thead><tbody>
        ${data.items.map(p => `<tr class="yo-row" tabindex="0" onclick="yo.editOpp('${escHtml(p.id)}')"><td class="yo-name">${escHtml(p.name)}</td>
        <td><a href="#" onclick="event.stopPropagation();yo.openOrg('${escHtml(p.org_id)}');return false">${escHtml(p.org_name)}</a></td>
        <td>${escHtml(lab('pillar', p.pillar))}</td><td>${escHtml(lab('opp_stage', p.stage))}</td><td>${escHtml(p.next_action)}${p.next_action_date ? `<div class="yo-dim">${escHtml(day(p.next_action_date))}</div>` : ''}</td></tr>`).join('')}</tbody></table></div>`
        : emptyState('&#127919;', 'No opportunities here', 'Add opportunities from an organization\'s page.')}`);
  }
  yo.oppFilter = (name, value) => { state.opps[name] = value; renderOpps().catch(showErr); };

  // ── score card (step 1g) ──

  function scoreCard(d) {
    const sc = d.score, o = d.org;
    const btn = `<button class="btn btn-secondary btn-sm" onclick="yo.rescore()">Rescore</button>`;
    const side = `<div class="yo-dim">Relationship score ${escHtml(o.relationship_score ?? 0)} of 100 · Research confidence ${escHtml(o.research_confidence || 'none yet')}${o.territory_tier ? ' · Territory tier ' + escHtml(o.territory_tier) : ''}</div>`;
    if (!sc) return `<div class="card"><div class="yo-card-head"><div class="card-title">Score</div>${btn}</div>
      <p class="lede">Not scored yet. Research scores an organization by itself. Every point comes from stored evidence.</p>${side}</div>`;
    const rows = Object.values(sc.factors || {}).map(f => `<li><div class="yo-factor"><div class="yo-factor-head"><b>${escHtml(f.name)}</b><span>${escHtml(f.points)} / ${escHtml(f.max)}</span></div>
      <div class="yo-bar"><i style="width:${Math.round(100 * f.points / f.max)}%"></i></div><div class="yo-dim">${escHtml(f.why)}</div></div></li>`).join('');
    const prio = sc.priority === 'MONITOR' ? 'Monitor' : sc.priority;
    return `<div class="card"><div class="yo-card-head"><div><div class="card-title">Score: ${escHtml(sc.total)} of 100 <span class="tag acc">${escHtml(prio)}</span></div>
        <div class="yo-dim">${escHtml(day(sc.created_at))} · P1 80+, P2 60 to 79, P3 40 to 59, Monitor below 40</div></div>${btn}</div>
      ${o.competitor_class === 'RED' ? '<div class="yo-banner bad">Red: priority stays Monitor whatever the score.</div>' : ''}
      <ul class="yo-list yo-factors">${rows}</ul>${side}</div>`;
  }

  // ── research brief card (step 1e) ──

  const LABEL_TAG = {FACT: ['Verified fact', 'good'], INFERENCE: ['Inference', 'wait'], UNKNOWN: ['Unknown', '']};
  function labelTag(item) {
    const [t, tone] = LABEL_TAG[item.label] || LABEL_TAG.UNKNOWN;
    return `<span class="tag ${tone}"${item.note ? ` title="${escHtml(item.note)}"` : ''}>${t}</span>`;
  }
  function srcLink(item) {
    if (!safeUrl(item.source_url)) return item.source_title ? `<span class="yo-dim">${escHtml(item.source_title)}</span>` : '';
    return `<a class="yo-src" href="${escHtml(safeUrl(item.source_url))}" target="_blank" rel="noopener noreferrer">${escHtml(item.source_title || item.source_url)}</a>${item.source_date ? ` <span class="yo-dim">${escHtml(item.source_date)}</span>` : ''}`;
  }
  function claimLine(item, text) {
    if (item.label === 'UNKNOWN' || !item.label) {
      const t = !text || text === 'Unknown' ? 'Not found in the sources.' : text;
      return `<div class="yo-claim yo-unknown">${escHtml(t)}${item.note ? ` <span class="yo-dim">${escHtml(item.note)}</span>` : ''}</div>`;
    }
    return `<div class="yo-claim">${labelTag(item)} <span>${escHtml(text)}</span>
      ${item.quote ? `<div class="yo-quote">“${escHtml(item.quote)}”</div>` : ''}
      <div class="yo-dim">${srcLink(item)}${item.note ? ` · ${escHtml(item.note)}` : ''}</div></div>`;
  }
  const QUESTIONS = [['india_connection', 'How it connects to India'], ['japan_connection', 'How it connects to Japan'],
    ['best_pillar', 'Best-fit pillar'], ['relationship_role', 'Relationship role'], ['opportunity', 'The opportunity'],
    ['why_approach', 'Why approach it'], ['decision_maker', 'Who to approach'], ['approach', 'Best approach'], ['next_action', 'Next action']];
  const TOPIC_NAMES = {overview: 'Overview', location: 'Location', industry: 'Industry', products: 'Products', services: 'Services',
    markets: 'Markets', india_presence: 'India presence', japan_presence: 'Japan presence', news: 'Recent news', hiring: 'Hiring',
    expansion: 'Expansion', partnerships: 'Partnerships', initiatives: 'Initiatives', people: 'People'};

  function briefCard(d) {
    const b = d.brief, done = d.done_brief, o = d.org;
    const running = b && b.status === 'RUNNING';
    const buttons = running ? '' : `<button class="btn btn-secondary btn-sm" onclick="yo.research('L1')">Quick research (L1)</button>
      <button class="btn btn-primary btn-sm" onclick="yo.research('L2')">Full research (L2)</button>`;
    let top = '';
    if (running) top = `<div class="yo-banner wait"><span class="yo-spin"></span> Researching (${escHtml(b.depth)}). Reading the website, searching the web and asking Claude. ${b.depth === 'L1' ? 'About 1 minute.' : 'About 1 to 2 minutes.'} Leave this page if you want: research carries on.</div>`;
    else if (b && b.status === 'FAILED') top = `<div class="yo-banner bad">The last research run failed: ${escHtml(b.error || 'unknown reason')}</div>`;
    if (!done) return `<div class="card yo-brief"><div class="yo-card-head"><div class="card-title">Research brief</div><div class="yo-actions">${buttons}</div></div>${top}
      ${running ? '' : '<p class="lede">No brief yet. Quick research reads the website and runs one web search. Full research reads twice as many pages, runs two searches and reads news. Every claim shows its source, and a claim is a verified fact only when its quoted words are on that page.</p>'}</div>`;
    const c = done.content;
    const q = c.questions || {};
    const facts = (c.findings || []).filter(f => f.label === 'FACT').length;
    const r1 = !(c.r1 && c.r1.applies) ? ''
      : (o.competitor_set_by || '').startsWith('rule:')
        ? `<div class="yo-banner ${o.competitor_class === 'RED' ? 'bad' : 'wait'}">Rule R1 set this organization to ${o.competitor_class === 'RED' ? 'Red' : 'Yellow'}: a source shows it teaches Japanese in India. “${escHtml(c.r1.quote)}”</div>`
        : o.competitor_class !== 'RED'
          ? `<div class="yo-banner wait">Rule R1 would make this organization ${c.r1.multi_language ? 'Yellow' : 'Red'} (“${escHtml(c.r1.quote)}”), but you set its class by hand, so your choice stands.</div>` : '';
    const qrow = ([k, title]) => {
      const it = q[k] || {label: 'UNKNOWN', answer: 'Unknown'};
      let extra = '';
      if (k === 'decision_maker') extra = (it.role ? `<div><b>Role:</b> ${escHtml(it.role)}</div>` : '') +
        (it.people || []).map((p, i) => `<div class="yo-person"><span><b>${escHtml(p.name)}</b>${p.title ? ', ' + escHtml(p.title) : ''} ${safeUrl(p.source_url) ? `<a class="yo-src" href="${escHtml(safeUrl(p.source_url))}" target="_blank" rel="noopener noreferrer">source</a>` : ''}</span>
          ${(d.contacts || []).some(c => c.name.trim().toLowerCase() === p.name.trim().toLowerCase()) ? '<span class="tag good">In contacts</span>' : `<button class="btn btn-secondary btn-sm" onclick="yo.contactFromBrief(${i})">${icon('plus')}Add as contact</button>`}</div>`).join('');
      return `<dt>${escHtml(title)}</dt><dd>${claimLine(it, it.answer)}${extra}</dd>`;
    };
    const jc = c.japan_connection || {};
    const lvl = v => v ? v[0] + v.slice(1).toLowerCase() : '';
    const opps = (c.opportunities || []).map((p, i) => `<li><div class="yo-claim"><span class="tag acc">${escHtml(p.pillar === 'OTHER' ? 'Strategic' : lvl(p.pillar))}</span> <b>${escHtml(p.title || p.offer_label)}</b> ${labelTag(p)}
      <div class="yo-dim">${escHtml(p.offer_label)}${p.potential ? ' · Potential: ' + escHtml(lvl(p.potential)) : ''}${p.importance ? ' · Importance: ' + escHtml(lvl(p.importance)) : ''}</div>
      <div>${escHtml(p.why)}</div>
      ${p.quote ? `<div class="yo-quote">“${escHtml(p.quote)}”</div>` : ''}<div class="yo-dim">${srcLink(p)}</div>
      <dl class="yo-dl yo-mini">${[['Assumed, not shown', p.hypothesis], ['Timing', p.timing], ['Approach', p.approach], ['Next action', p.next_action]]
        .filter(x => x[1]).map(([k, v]) => `<dt>${k}</dt><dd>${escHtml(v)}</dd>`).join('')}</dl></div>
      <button class="btn btn-secondary btn-sm" onclick="yo.oppFromBrief(${i})">${icon('plus')}Add</button></li>`).join('');
    const jev = (jc.evidence || []).map(x => claimLine(x, `${x.kind_label}: ${x.claim}`)).join('');
    const japan = `<h3 class="yo-h3">Japan connection: ${escHtml(lab('japan_connection', jc.level))}</h3>
      <p class="yo-dim">${escHtml(jc.rule || '')}${jc.confidence ? ' Confidence: ' + escHtml(jc.confidence) + '.' : ''}</p>
      ${jc.summary ? `<p>${escHtml(jc.summary)}</p>` : ''}${jev || ''}
      ${done.depth === 'L1' && ['NONE_FOUND', 'WEAK'].includes(jc.level) ? '<p class="yo-dim">Quick research reads only a few pages. Full research reads more pages and more news, and often finds links a website does not state.</p>' : ''}`;
    const groups = {};
    (c.findings || []).forEach(f => (groups[f.topic] = groups[f.topic] || []).push(f));
    const findings = Object.keys(TOPIC_NAMES).filter(t => groups[t]).map(t => `<h4 class="yo-h4">${escHtml(TOPIC_NAMES[t])}</h4>${groups[t].map(f => claimLine(f, f.claim)).join('')}`).join('');
    const sugg = (d.suggestions || []).map(s => `<li><div><b>${escHtml(s.label)}:</b> ${escHtml(s.value)} <span class="tag ${s.evidence === 'FACT' ? 'good' : 'wait'}">${s.evidence === 'FACT' ? 'Verified fact' : 'Inference'}</span>
      <div class="yo-dim">Now: ${escHtml(o[s.field] || 'empty')}</div></div><button class="btn btn-secondary btn-sm" onclick="yo.applySuggestion('${escHtml(s.field)}', ${escHtml(JSON.stringify(s.value))}, '${escHtml(done.id)}')">Apply</button></li>`).join('');
    return `<div class="card yo-brief"><div class="yo-card-head"><div><div class="card-title">Research brief</div>
        <div class="yo-dim">${escHtml(done.id)} · ${escHtml(done.depth === 'L1' ? 'Quick research' : 'Full research')} · ${escHtml(day(done.finished_at || done.created_at))} · ${escHtml(done.pages_read)} pages read · ${facts} verified facts</div></div>
        <div class="yo-actions">${buttons}</div></div>
      ${top}${r1}
      ${c.overview && c.overview.claim ? `<div class="yo-overview">${claimLine(c.overview, c.overview.claim)}</div>` : ''}
      <div class="yo-tags yo-chiprow">
        ${['LEARN', 'STUDY', 'WORK'].map(p => c.fit && c.fit[p] ? `<span class="tag acc">${p[0] + p.slice(1).toLowerCase()} fit: ${escHtml(lab('fit', c.fit[p]))}</span>` : '').join('')}</div>
      ${japan}
      <h3 class="yo-h3">Your nine questions</h3><dl class="yo-dl yo-qa">${QUESTIONS.map(qrow).join('')}</dl>
      <h3 class="yo-h3">Opportunities</h3>${opps ? `<ul class="yo-list">${opps}</ul>` : `<div class="yo-banner">No opportunity: ${escHtml(c.no_opportunity || 'no source points to one.')}</div>`}
      ${c.opportunities_dropped ? `<p class="yo-dim">${c.opportunities_dropped} suggested ${c.opportunities_dropped === 1 ? 'opportunity was' : 'opportunities were'} left out: no source pointed to ${c.opportunities_dropped === 1 ? 'it' : 'them'}.</p>` : ''}
      ${sugg ? `<h3 class="yo-h3">Suggested details</h3><p class="yo-dim">Different from what is saved now. Nothing changes until you press Apply.</p><ul class="yo-list">${sugg}</ul>` : ''}
      ${(c.unknowns || []).length ? `<h3 class="yo-h3">Not found</h3><ul class="yo-plain">${c.unknowns.map(u => `<li>${escHtml(u)}</li>`).join('')}</ul>` : ''}
      <details><summary class="yo-dim">All findings (${(c.findings || []).length})</summary>${findings || '<p class="lede">None.</p>'}</details>
      <details><summary class="yo-dim">Sources read (${(c.sources || []).length})</summary><ul class="yo-plain">${(c.sources || []).map(s =>
        `<li>${escHtml(s.id)} · ${s.kind === 'search' || !safeUrl(s.url) ? escHtml(s.title) : `<a href="${escHtml(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer">${escHtml(s.title || s.url)}</a>`} <span class="yo-dim">${escHtml(s.kind)}${s.date ? ', ' + escHtml(s.date) : ''}</span></li>`).join('')}</ul>
        ${(c.notes || []).map(n => `<p class="yo-dim">${escHtml(n)}</p>`).join('')}</details>
    </div>`;
  }

  // ── your list: import and website suggestions ──

  yo.importList = () => {
    const input = document.createElement('input');
    input.type = 'file'; input.accept = '.csv,text/csv';
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      if (file.size > 2000000) { toast('The file is over 2 MB. Split it into smaller files.', 'error'); return; }
      toast('Importing ' + file.name + '…');
      try {
        const r = await call('/import', 'POST', {csv: await file.text()});
        toast(r.summary);
        if (r.errors.length) openForm('Rows with problems', [['errors', 'Fix these rows in the file and import it again. Rows already added are not added twice.', 'textarea', {wide: true}]],
          {errors: r.errors.slice(0, 50).join('\n')}, 'Close', async () => {});
        renderOrgs().catch(showErr);
      } catch (e) { toast(e.error || 'Import failed', 'error'); }
    };
    input.click();
  };

  yo.findSites = async () => {
    try { await call('/websites/find', 'POST', {}); toast('Looking for websites. About 2 seconds each.'); renderSites(); }
    catch (e) { toast(e.error || 'Could not start', 'error'); }
  };

  async function renderSites() {
    const box = document.getElementById('yo-sites');
    if (!box) return;
    const w = await call('/websites');
    clearTimeout(yo._sitesPoll);
    if (w.status.running) yo._sitesPoll = setTimeout(() => { if (document.getElementById('yo-sites')) renderSites(); }, 4000);
    if (!w.status.running && !w.pending.length) {
      box.innerHTML = w.missing ? `<div class="yo-banner">${w.missing} organizations have no website. Research reads websites, so press Find websites.</div>` : '';
      return;
    }
    const matches = w.pending.filter(x => x.name_match).length;
    box.innerHTML = `<div class="card"><div class="yo-card-head"><div><div class="card-title">Website suggestions (${w.pending.length})</div>
        <div class="yo-dim">${w.status.running ? `<span class="yo-spin"></span> Searching: ${w.status.done} of ${w.status.total} done. ` : ''}${w.status.error ? 'Stopped: ' + escHtml(w.status.error) + ' ' : ''}Nothing changes until you accept. A name match means the domain carries the organization's name.</div></div>
        ${matches ? `<button class="btn btn-primary btn-sm" onclick="yo.acceptMatches()">Accept all ${matches} name matches</button>` : ''}</div>
      <ul class="yo-list">${w.pending.slice(0, 100).map(x => `<li><div><span class="yo-name">${escHtml(x.org_name)}</span> <span class="yo-dim">${escHtml(x.org_country || '')}</span>
        ${x.name_match ? '<span class="tag good">Name match</span>' : '<span class="tag wait">Check</span>'}
        <div class="yo-dim">${safeUrl(x.url) ? `<a href="${escHtml(safeUrl(x.url))}" target="_blank" rel="noopener noreferrer">${escHtml(x.url)}</a>` : ''} · ${escHtml(x.title)}</div></div>
        <div class="yo-hit-actions"><button class="btn btn-secondary btn-sm" onclick="yo.acceptSite(${x.id})">Accept</button><button class="btn btn-ghost btn-sm" onclick="yo.rejectSite(${x.id})">Wrong</button></div></li>`).join('')}</ul>
      ${w.pending.length > 100 ? `<p class="yo-dim">Showing 100 of ${w.pending.length}.</p>` : ''}</div>`;
  }
  yo.acceptSite = async id => { try { await call(`/websites/${id}/accept`, 'POST', {}); renderOrgs().catch(showErr); } catch (e) { toast(e.error || 'Could not accept', 'error'); renderSites(); } };
  yo.rejectSite = async id => { await call(`/websites/${id}/reject`, 'POST', {}); renderSites(); };
  yo.acceptMatches = async () => {
    const r = await call('/websites/accept-matches', 'POST', {});
    toast(`${r.accepted} websites saved${r.skipped.length ? `, ${r.skipped.length} skipped as duplicates` : ''}`);
    renderOrgs().catch(showErr);
  };

  // ── find (discovery presets) ──

  let presets = null;
  let currentRun = null;
  const GROUPS = {1: 'Priority 1: Japanese companies in India', 2: 'Priority 2: schools and universities',
                  3: 'Priority 3: employers and recruitment', 0: 'Other'};
  const STATUS = {
    NEW: ['New', 'acc'], R1_LIKELY: ['Rule R1: likely competitor', 'bad'], IN_CRM: ['Already in your CRM', ''],
    KNOWN: ['Known relationship', 'good'], SOURCE: ['Article or directory', ''],
  };

  async function renderFind() {
    if (!presets) presets = (await call('/presets')).presets;
    const runs = (await call('/discover/runs')).runs;
    const chosen = state.findPreset || presets[0].key;
    const p = presets.find(x => x.key === chosen) || presets[0];
    const groups = [1, 2, 3, 0].map(g => {
      const list = presets.filter(x => x.group === g);
      return list.length ? `<optgroup label="${escHtml(GROUPS[g])}">${list.map(x =>
        `<option value="${escHtml(x.key)}"${x.key === p.key ? ' selected' : ''}>${escHtml(x.label)}</option>`).join('')}</optgroup>` : '';
    }).join('');
    const cities = state.findCities && state.findPreset === p.key ? state.findCities : p.cities;
    setActions('yfind', '');
    setBody('yfind', `<div class="card">
        <div class="yo-grid">
          <div class="form-group"><label class="form-label" for="yo-preset">Search</label><select class="form-input" id="yo-preset" onchange="yo.pickPreset(this.value)">${groups}</select></div>
          <div class="form-group"><label class="form-label" for="yo-kw">Extra words (optional)</label><input class="form-input" id="yo-kw" maxlength="120" placeholder="e.g. engineers, JLPT N3" value="${escHtml(state.findKw || '')}"></div>
          <div class="form-group"><label class="form-label" for="yo-limit">How many searches</label><select class="form-input" id="yo-limit">
            ${[3, 6, 10].map(n => `<option value="${n}"${(state.findLimit || 6) === n ? ' selected' : ''}>${n} searches</option>`).join('')}</select></div>
        </div>
        <div class="form-label">Cities, in your priority order</div>
        <div class="yo-chips">${p.cities.map(c => `<label class="yo-chip"><input type="checkbox" value="${escHtml(c)}"${cities.includes(c) ? ' checked' : ''}> ${escHtml(c)}</label>`).join('')}</div>
        <p class="yo-dim">Searches the cities first, then wider phrases. For example: ${p.sample.map(escHtml).join(' · ')}</p>
        <div class="yo-actions"><button class="btn btn-primary" id="yo-run" onclick="yo.runFind()">${icon('discover')}Run search</button>
          <span class="yo-dim">Uses TinyFish, free: about 2 seconds a search.</span></div>
        <div id="yo-run-err"></div>
      </div>
      <div id="yo-run-view">${currentRun ? runView(currentRun) : ''}</div>
      <div class="card"><div class="card-title">Earlier searches</div>
        ${runs.length ? `<ul class="yo-list">${runs.map(r => `<li><div><a href="#" class="yo-name" onclick="yo.openRun('${escHtml(r.id)}');return false">${escHtml(r.preset_label)}</a>
          <div class="yo-dim">${escHtml(day(r.started_at))} · ${escHtml(r.searches)} searches · ${escHtml(r.found)} results · ${escHtml(r.new_count)} new${r.status !== 'DONE' ? ' · ' + escHtml(r.status.toLowerCase()) : ''}</div></div></li>`).join('')}</ul>`
          : '<p class="lede">No searches yet. Your first one appears here, and stays here.</p>'}</div>`);
  }

  function runView(r) {
    const by = s => r.results.filter(x => x.status === s);
    const line = x => {
      const [lbl, tone] = STATUS[x.status] || [x.status, ''];
      const done = x.decided === 'SAVED' ? `<a class="tag good" href="#" onclick="yo.openOrg('${escHtml(x.org_id)}');return false">Saved as ${escHtml(x.org_id)}</a>`
        : x.decided === 'DISMISSED' ? '<span class="tag">Dismissed</span>' : '';
      const act = x.decided ? '' : x.status === 'NEW'
        ? `<button class="btn btn-primary btn-sm" onclick="yo.saveHit('${escHtml(x.id)}')">${icon('plus')}Save</button><button class="btn btn-ghost btn-sm" onclick="yo.dismissHit('${escHtml(x.id)}')">Dismiss</button>`
        : x.status === 'R1_LIKELY'
        ? `<button class="btn btn-secondary btn-sm" onclick="yo.saveHit('${escHtml(x.id)}')">Save as Red</button><button class="btn btn-ghost btn-sm" onclick="yo.dismissHit('${escHtml(x.id)}')">Dismiss</button>`
        : (x.org_id ? `<button class="btn btn-ghost btn-sm" onclick="yo.openOrg('${escHtml(x.org_id)}')">Open</button>` : '');
      return `<li class="${x.decided === 'DISMISSED' ? 'yo-archived' : ''}"><div class="yo-hit">
        <div><span class="yo-name">${escHtml(x.name)}</span> <span class="tag ${tone}">${escHtml(lbl)}</span> ${done}</div>
        <div class="yo-dim">${safeUrl(x.url) ? `<a href="${escHtml(safeUrl(x.url))}" target="_blank" rel="noopener noreferrer">${escHtml(x.domain)}</a>` : escHtml(x.domain)}${x.title && x.title !== x.name ? ' · ' + escHtml(x.title) : ''}</div>
        ${x.snippet ? `<div class="yo-snippet">${escHtml(x.snippet)}</div>` : ''}
        ${x.status_note ? `<div class="yo-dim">${escHtml(x.status_note)}</div>` : ''}
        <div class="yo-dim">Found by: ${escHtml(x.phrase)}</div></div>
        <div class="yo-hit-actions">${act}</div></li>`;
    };
    const block = (title, list, open) => list.length ? `<div class="card"><div class="card-title">${escHtml(title)} <span class="yo-dim">${list.length}</span></div>
      ${open ? `<ul class="yo-list">${list.map(line).join('')}</ul>` : `<details><summary class="yo-dim">Show</summary><ul class="yo-list">${list.map(line).join('')}</ul></details>`}</div>` : '';
    const head = `<div class="yo-banner ${r.status === 'DONE' ? 'good' : 'wait'}">${escHtml(r.preset_label)}: ${escHtml(r.searches)} searches, ${escHtml(r.found)} results, ${escHtml(r.new_count)} new.
      ${r.error ? ' Stopped early: ' + escHtml(r.error) : ''}</div>`;
    const empty = !r.results.length ? emptyState('&#128269;', 'No results', 'Try other cities, fewer extra words, or another search.') : '';
    return head + empty + block('New organizations', by('NEW'), true) + block('Likely competitors (Rule R1)', by('R1_LIKELY'), true) +
      block('Already in your CRM', [...by('IN_CRM'), ...by('KNOWN')], false) + block('Articles, lists and directories', by('SOURCE'), false);
  }

  yo.pickPreset = key => { state.findPreset = key; state.findCities = null; renderFind().catch(showErr); };
  yo.runFind = async () => {
    const btn = document.getElementById('yo-run');
    const preset = document.getElementById('yo-preset').value;
    const cities = [...document.querySelectorAll('.yo-chip input:checked')].map(i => i.value);
    const limit = parseInt(document.getElementById('yo-limit').value, 10);
    const keywords = document.getElementById('yo-kw').value.trim();
    Object.assign(state, {findPreset: preset, findCities: cities, findLimit: limit, findKw: keywords});
    btn.disabled = true;
    btn.textContent = `Searching… about ${Math.ceil(limit * 2.5)} seconds`;
    document.getElementById('yo-run-err').innerHTML = '';
    try {
      currentRun = await call('/discover', 'POST', {preset, cities, keywords, limit});
      toast(`${currentRun.new_count} new organizations found`);
      renderFind().catch(showErr);
    } catch (e) {
      document.getElementById('yo-run-err').innerHTML = `<div class="yo-err">${escHtml(e.error || 'The search failed.')}</div>`;
      btn.disabled = false; btn.textContent = 'Run search';
    }
  };
  yo.openRun = async id => { currentRun = await call('/discover/runs/' + id); renderFind().catch(showErr); };
  const reloadRun = async () => { if (currentRun) currentRun = await call('/discover/runs/' + currentRun.id); renderFind().catch(showErr); };
  yo.saveHit = async id => {
    try { const org = await call(`/discover/results/${id}/save`, 'POST', {}); toast(`${org.name} saved as ${org.id}`); reloadRun(); }
    catch (e) { toast(e.error || 'Could not save', 'error'); reloadRun(); }
  };
  yo.dismissHit = async id => {
    try { await call(`/discover/results/${id}/dismiss`, 'POST', {}); reloadRun(); }
    catch (e) { toast(e.error || 'Could not dismiss', 'error'); }
  };

  // ── tasks ──

  function taskLine(t) {
    const overdue = t.status === 'OPEN' && t.due_date && t.due_date < todayISO();
    return `<li><label class="yo-check yo-task"><input type="checkbox" ${t.status === 'DONE' ? 'checked' : ''} onchange="yo.toggleTask('${escHtml(t.id)}', this.checked)" aria-label="Done: ${escHtml(t.title)}">
      <span><span class="${t.status === 'DONE' ? 'yo-done' : ''}">${escHtml(t.title)}</span>
      <span class="yo-dim yo-block">${t.org_name ? `${escHtml(t.org_name)} · ` : ''}${t.due_date ? `<span class="${overdue ? 'yo-overdue' : ''}">${overdue ? 'Overdue, ' : 'Due '}${escHtml(day(t.due_date))}</span>` : 'No date'} · ${escHtml(lab('task_priority', t.priority))}</span></span></label>
      <button type="button" class="btn btn-ghost btn-sm" onclick="yo.editTask('${escHtml(t.id)}')">Edit</button></li>`;
  }
  yo.toggleTask = async (id, done) => {
    try { await call('/tasks/' + id, 'PATCH', {status: done ? 'DONE' : 'OPEN'}); toast(done ? 'Done' : 'Reopened'); refresh(); }
    catch (e) { toast(e.error || 'Could not save', 'error'); }
  };
  yo.editTask = async id => {
    await ready();
    const t = ((await call('/tasks?status=&search=')).items || []).find(x => x.id === id);
    if (!t) { toast('Task not found', 'error'); return; }
    openForm('Edit task', [...TASK_FORM, REASON], t, 'Save', async data => {
      const diff = changed(t, data);
      if (Object.keys(diff).length) await call('/tasks/' + t.id, 'PATCH', diff);
      toast('Saved'); refresh();
    }, `<div class="yo-actions"><button type="button" class="btn btn-ghost btn-sm" onclick="yo.taskArchive('${escHtml(t.id)}')">Archive task</button></div>`);
  };
  yo.taskArchive = async id => {
    try { await call(`/tasks/${id}/archive`, 'POST', {reason: ''}); yo.close(); toast('Archived'); refresh(); }
    catch (e) { toast(e.error || 'Could not save', 'error'); }
  };
  yo.addTask = (orgIdArg, oppId) => ready().then(() => openForm('Add task', TASK_FORM, {priority: 'MEDIUM', due_date: todayISO()}, 'Add', async data => {
    if (orgIdArg) data.org_id = orgIdArg;
    if (oppId) data.opp_id = oppId;
    await call('/tasks', 'POST', data); toast('Task added'); refresh();
  }));

  async function renderTasks() {
    const b = (await call('/tasks')).buckets;
    const total = Object.values(b).reduce((n, l) => n + l.length, 0);
    setActions('ytasks', '<button class="btn btn-primary btn-sm" onclick="yo.addTask()">' + icon('plus') + 'Add task</button>');
    const block = (title, list, note) => `<div class="card"><div class="card-title">${escHtml(title)} <span class="yo-dim">${list.length}</span></div>
      ${list.length ? `<ul class="yo-list">${list.map(taskLine).join('')}</ul>` : `<p class="lede">${escHtml(note)}</p>`}</div>`;
    setBody('ytasks', total === 0 ? emptyState('&#9989;', 'No open tasks', 'Add one here, or from an organization\'s page.')
      : block('Overdue', b.overdue, 'Nothing overdue.') + block('Today', b.today, 'Nothing due today.') +
        block('Next 7 days', b.upcoming, 'Nothing in the next 7 days.') +
        (b.later.length ? block('Later', b.later, '') : '') + (b.no_date.length ? block('No date', b.no_date, '') : ''));
  }

  // ── emails: drafts, review, approval (Phase 2, steps 2c and 2d) ──

  const DRAFT_STATUS = {WRITING: ['wait', 'Writing'], DRAFT: ['acc', 'Waiting for you'], APPROVED: ['good', 'Approved, queued'],
                        SENT: ['good', 'Sent'], NOT_SENT: ['bad', 'Not sent'], STOPPED: ['', 'Stopped'],
                        REJECTED: ['', 'Rejected'], FAILED: ['bad', 'Failed']};
  const stepName = d => +d.step > 1 ? `Follow-up ${+d.step - 1}` : +d.step === 0 ? 'Reply' : 'First email';
  const draftTag = s => { const [c, l] = DRAFT_STATUS[s] || ['', s]; return `<span class="tag ${c}">${escHtml(l)}</span>`; };
  function draftLine(d) {
    return `<li><div><a href="#" class="yo-name" onclick="yo.openDraft('${escHtml(d.id)}');return false">${escHtml(d.subject || (d.status === 'WRITING' ? 'Being written…' : 'No subject'))}</a>
      <div class="yo-dim">${stepName(d)} · ${escHtml(d.contact_name || '')}${d.org_name ? ` · ${escHtml(d.org_name)}` : ''} · ${d.language === 'ja' ? 'Japanese' : 'English'} · ${d.send_after && +d.step > 1 ? 'goes out from ' + escHtml(day(d.send_after)) : escHtml(day(d.updated_at))}</div></div>${draftTag(d.status)}</li>`;
  }

  yo.draft = async contactId => {
    try { const d = await call(`/contacts/${contactId}/drafts`, 'POST', {}); toast('Claude is writing the draft. About 1 minute.'); yo.openDraft(d.id); }
    catch (e) { toast(e.error || 'Could not start a draft', 'error'); }
  };

  const ddlg = document.createElement('dialog');
  ddlg.className = 'modal yo-modal yo-draft';
  ddlg.id = 'yo-draft';
  ddlg.setAttribute('aria-labelledby', 'yo-draft-title');
  document.body.appendChild(ddlg);
  let draftTimer = null;
  ddlg.addEventListener('close', () => { clearTimeout(draftTimer); draftTimer = null; });

  yo.openDraft = async id => {
    clearTimeout(draftTimer);
    let r;
    try { r = await call('/drafts/' + id); } catch (e) { toast(e.error || 'Could not open the draft', 'error'); return; }
    const d = r.draft, c = r.contact, o = r.org;
    const head = `<div class="modal-head"><div><h3 id="yo-draft-title">Email to ${escHtml(c.name)}</h3>
      <p class="yo-dim">${stepName(d)} · ${escHtml(o.name)} · ${escHtml(c.email || '')} · ${d.language === 'ja' ? 'Japanese' : 'English'} · ${escHtml(d.id)}${+d.step > 1 && d.send_after ? ' · goes out from ' + escHtml(day(d.send_after)) : ''}</p></div>
      <button type="button" class="btn btn-ghost btn-sm btn-icon" aria-label="Close" onclick="yo.closeDraft()">&times;</button></div>`;
    let bodyHtml, foot = '<button type="button" class="btn btn-ghost" onclick="yo.closeDraft()">Close</button>';
    if (d.status === 'WRITING') {
      bodyHtml = '<div class="yo-banner wait"><span class="yo-spin"></span> Claude is writing from your research. This window updates by itself.</div>';
      draftTimer = setTimeout(() => { if (ddlg.open) yo.openDraft(id); }, 4000);
    } else if (d.status === 'FAILED') {
      bodyHtml = `<div class="yo-err">${escHtml(d.error || 'Drafting failed.')}</div>`;
      foot += `<button type="button" class="btn btn-primary" onclick="yo.closeDraft();yo.draft('${escHtml(c.id)}')">Try again</button>`;
    } else {
      const editable = d.status === 'DRAFT';
      const why = [['Why this organization', d.why_org], ['Why this person', d.why_person], ['Why now', d.why_now], ['Recommended approach', d.approach]];
      const ev = r.evidence.length ? `<ul class="yo-list yo-small">${r.evidence.map(e => `<li><div><span class="tag ${e.label === 'FACT' ? 'good' : 'wait'}">${escHtml(lab('evidence_label', e.label))}</span> ${escHtml(e.claim)}
          ${safeUrl(e.source_url) ? `<div class="yo-dim"><a href="${escHtml(safeUrl(e.source_url))}" target="_blank" rel="noopener noreferrer">${escHtml(e.source_title || e.source_url)}</a></div>` : ''}</div></li>`).join('')}</ul>`
        : '<p class="yo-dim">No evidence cited. Check the claims before you approve.</p>';
      bodyHtml = `<div class="yo-banner ${d.status === 'APPROVED' ? 'good' : ''}">${draftTag(d.status)} ${d.status === 'APPROVED' ? 'In the Outbox. It sends inside the contact’s office hours, after every send check.' : d.status === 'SENT' ? 'Sent.' : d.status === 'REJECTED' ? 'Rejected. Nothing was sent.' : ['STOPPED', 'NOT_SENT'].includes(d.status) ? escHtml(d.error || 'Not sent.') : 'Read it, edit it, then approve or reject.'}</div>
        <dl class="yo-dl">${why.map(([k, v]) => `<dt>${escHtml(k)}</dt><dd>${escHtml(v || 'Not given')}</dd>`).join('')}</dl>
        <div class="card-title">Evidence</div>${ev}
        ${d.problems.length ? `<div class="yo-err"><b>Fix before approving:</b><ul>${d.problems.map(p => `<li>${escHtml(p)}</li>`).join('')}</ul></div>` : ''}
        <div class="form-group yo-wide"><label class="form-label" for="yo-d-subject">Subject</label><input class="form-input" id="yo-d-subject" value="${escHtml(d.subject)}"${editable ? '' : ' disabled'}></div>
        <div class="form-group yo-wide"><label class="form-label" for="yo-d-body">Email</label><textarea class="form-input" id="yo-d-body" rows="10"${editable ? '' : ' disabled'}>${escHtml(d.body)}</textarea>
          <p class="yo-dim">Your signature and logo go under it when it sends.</p></div><div id="yo-d-err"></div>`;
      if (editable) {
        foot = `<button type="button" class="btn btn-ghost" onclick="yo.rejectDraft('${escHtml(d.id)}')">Reject</button>
          <button type="button" class="btn btn-secondary" onclick="yo.saveDraft('${escHtml(d.id)}')">Save edit</button>
          <button type="button" class="btn btn-primary" onclick="yo.approveDraft('${escHtml(d.id)}')"${d.problems.length ? ' disabled title="Fix the problems first"' : ''}>Approve and queue</button>`;
      }
    }
    ddlg.innerHTML = head + `<div class="modal-body">${bodyHtml}</div><div class="modal-foot">${foot}</div>`;
    if (!ddlg.open) ddlg.showModal();
  };
  yo.closeDraft = () => { if (ddlg.open) ddlg.close(); refresh(); };

  async function draftAction(id, path, method, data, done) {
    const err = document.getElementById('yo-d-err');
    if (err) err.innerHTML = '';
    try { await call(path, method, data); if (done) toast(done); await yo.openDraft(id); }
    catch (e) { if (err) err.innerHTML = `<div class="yo-err">${escHtml(e.error || 'Could not save.')}</div>`; else toast(e.error || 'Could not save', 'error'); }
  }
  const draftFields = () => ({subject: document.getElementById('yo-d-subject').value, body: document.getElementById('yo-d-body').value});
  yo.saveDraft = id => draftAction(id, '/drafts/' + id, 'PATCH', draftFields(), 'Saved and checked');
  yo.approveDraft = async id => {
    const f = draftFields();
    await draftAction(id, '/drafts/' + id, 'PATCH', f);
    const now = await call('/drafts/' + id);
    if (now.draft.problems.length) return;
    await draftAction(id, `/drafts/${id}/approve`, 'POST', {}, 'Approved. Queued in the Outbox.');
  };
  yo.rejectDraft = id => draftAction(id, `/drafts/${id}/reject`, 'POST', {reason: ''}, 'Rejected');

  async function renderEmails() {
    const want = state.emails || 'DRAFT';
    const items = (await call('/drafts?status=' + (want === 'ALL' ? '' : want))).items;
    const pill = (k, l) => `<button class="btn btn-sm ${want === k ? 'btn-primary' : 'btn-ghost'}" onclick="yo.emailFilter('${k}')">${escHtml(l)}</button>`;
    setActions('yemails', pill('DRAFT', 'Waiting for you') + pill('APPROVED', 'Approved') + pill('SENT', 'Sent') + pill('STOPPED', 'Stopped') + pill('ALL', 'All'));
    setBody('yemails', items.length ? `<div class="card"><ul class="yo-list">${items.map(draftLine).join('')}</ul></div>`
      : emptyState('&#9993;', want === 'DRAFT' ? 'Nothing waiting for you' : 'No emails here',
                   'Open an organization with research done, then press Draft email on a contact with a verified address.'));
  }
  yo.emailFilter = k => { state.emails = k; renderEmails().catch(showErr); };

  // ── replies: forwarding and inbox (Phase 2, steps 2g and 2h) ──

  const FWD = {PENDING: ['wait', 'Forwarding'], SENDING: ['wait', 'Forwarding'], FORWARDED: ['good', 'Forwarded'],
               FAILED: ['bad', 'Forward failed'], CHECK: ['bad', 'Check Sent Items'], NOT_SET: ['wait', 'Not forwarded: no address set']};
  const fwdTag = s => { const [c, l] = FWD[s] || ['', s]; return `<span class="tag ${c}">${escHtml(l)}</span>`; };
  const impTag = i => i ? `<span class="tag ${i === 'HIGH' ? 'bad' : i === 'MEDIUM' ? 'wait' : ''}">${escHtml(i.charAt(0) + i.slice(1).toLowerCase())}</span>` : '';

  async function renderReplies() {
    const r = await call('/replies');
    const n = r.notify;
    const set = n.to.length || n.cc.length;
    setActions('yreplies', `<button class="btn btn-secondary btn-sm" onclick="yo.notifyForm()">${set ? 'Change alert address' : 'Set alert address'}</button>`);
    yo._notify = n;
    const top = (set ? `<div class="yo-banner good">Replies forward to ${escHtml(n.to.join(', ') || n.cc[0])}${n.cc.length && n.to.length ? `, copy to ${escHtml(n.cc.join(', '))}` : ''}, within about 2 minutes, before any AI runs.</div>`
      : `<div class="yo-banner bad">Reply alerts are off. Replies stay safe here, and forward once you set an address.</div>`) +
      (r.problems ? `<div class="yo-err">${r.problems} forward${r.problems === 1 ? '' : 's'} failed or need a check. Open them below.</div>` : '');
    setBody('yreplies', top + (r.items.length ? `<div class="card"><ul class="yo-list">${r.items.map(x => `<li><div>
        <a href="#" class="yo-name" onclick="yo.openReply('${escHtml(x.id)}');return false">${escHtml(x.subject || '(no subject)')}</a>
        <div class="yo-dim">${escHtml(x.contact_name || x.from_email)}${x.org_name ? ` · ${escHtml(x.org_name)}` : ''} · ${escHtml(day(x.received_at || x.detected_at))}</div>
        ${x.summary ? `<div class="yo-notes">${escHtml(x.summary)}</div>` : ''}</div>
        <span class="yo-tags">${x.category ? `<span class="tag acc">${escHtml(x.category)}</span>` : x.analysis_status === 'PENDING' ? '<span class="tag wait">Analysing</span>' : ''}${impTag(x.importance)}${fwdTag(x.forward_status)}</span></li>`).join('')}</ul></div>`
      : emptyState('&#9993;', 'No replies yet', 'Replies from people you email land here and in your inbox.')));
  }

  yo.notifyForm = () => openForm('Where reply alerts go', [['to', 'Send to (comma between addresses)', 'text', {wide: true, required: true}], ['cc', 'Copy to (optional)', 'text', {wide: true}]],
    {to: (yo._notify || {to: []}).to.join(', '), cc: (yo._notify || {cc: []}).cc.join(', ')}, 'Save', async data => {
      await call('/settings/reply-notify', 'PUT', data); toast('Saved'); refresh();
    });

  yo.openReply = async id => {
    let r;
    try { r = await call('/replies/' + id); } catch (e) { toast(e.error || 'Could not open the reply', 'error'); return; }
    const x = r.reply, a = x.analysis || {};
    const list = (label, items) => items && items.length ? `<dt>${escHtml(label)}</dt><dd>${items.map(escHtml).join('<br>')}</dd>` : '';
    const forward = `<dl class="yo-dl"><dt>Forwarding</dt><dd>${fwdTag(x.forward_status)} ${x.forwarded_at ? escHtml(day(x.forwarded_at)) : ''}</dd>
      <dt>Attempts</dt><dd>${escHtml(x.forward_attempts)}</dd>${x.forward_error ? `<dt>Last error</dt><dd>${escHtml(x.forward_error)}</dd>` : ''}
      <dt>Message ID</dt><dd class="yo-small">${escHtml(x.message_id || 'none')}</dd><dt>Detected</dt><dd>${escHtml(x.detected_at)} UTC</dd></dl>
      ${x.forward_status === 'CHECK' ? '<p class="yo-dim">Microsoft did not confirm this forward, and it might have gone out. Look in the mailbox Sent Items folder first. Forward again only if it is not there.</p>' : ''}`;
    const analysis = x.analysis_status === 'DONE' ? `<dl class="yo-dl"><dt>Category</dt><dd><span class="tag acc">${escHtml(x.category)}</span> ${impTag(x.importance)}</dd>
        <dt>Summary</dt><dd>${escHtml(a.summary)}</dd><dt>Intent</dt><dd>${escHtml(a.intent || 'Not stated')}</dd>
        ${list('Questions', a.questions)}${list('Interests', a.interests)}${list('Concerns', a.concerns)}${list('Opportunities', a.opportunities)}
        ${list('Commitments', a.commitments)}${list('Deadlines', a.deadlines)}${list('Tasks', (a.tasks || []).map(t => t.title + (t.due ? ` (by ${t.due})` : '')))}
        <dt>Next action</dt><dd>${escHtml(a.next_action || 'None')}</dd><dt>Recommended</dt><dd>${escHtml(a.recommended_action || '')}</dd></dl>`
      : x.analysis_status === 'FAILED' ? `<div class="yo-err">Analysis failed: ${escHtml(x.analysis_error)}</div>` : '<div class="yo-banner wait"><span class="yo-spin"></span> Analysis runs in the next work cycle, within 15 minutes.</div>';
    const drafts = r.drafts.length ? r.drafts.map(d => `<button type="button" class="btn btn-primary btn-sm" onclick="yo.close();yo.openDraft('${escHtml(d.id)}')">Open suggested reply (${escHtml((DRAFT_STATUS[d.status] || ['', d.status])[1])})</button>`).join(' ') : '';
    openForm(x.subject || 'Reply', [], {}, 'Close', async () => {},
      `<p class="yo-dim">${escHtml(r.contact ? r.contact.name : '')} &lt;${escHtml(x.from_email)}&gt;${r.org ? ` · <a href="#" onclick="yo.close();yo.openOrg('${escHtml(r.org.id)}');return false">${escHtml(r.org.name)}</a>` : ''} · ${escHtml(x.received_at || x.detected_at)}</p>
      <div class="card-title">Their email</div><div class="yo-notes yo-pre">${escHtml(x.body)}</div>
      <div class="card-title">What it says</div>${analysis}<div class="yo-actions">${drafts}</div>
      <div class="card-title">Forwarding log</div>${forward}
      ${['FAILED', 'CHECK'].includes(x.forward_status) ? `<div class="yo-actions"><button type="button" class="btn btn-secondary btn-sm" onclick="yo.forwardAgain('${escHtml(x.id)}')">Forward again</button></div>` : ''}`);
  };
  yo.forwardAgain = async id => {
    try { await call(`/replies/${id}/forward-again`, 'POST', {}); toast('Queued. It forwards within 2 minutes.'); yo.close(); refresh(); }
    catch (e) { toast(e.error || 'Could not queue it', 'error'); }
  };

  // ── email health (Phase 2, step 2i) ──

  async function renderHealth() {
    const h = await call('/health');
    const stat = (n, l, note) => `<div class="card yo-stat"><div class="yo-big">${escHtml(n)}</div><div class="card-title">${escHtml(l)}</div>${note ? `<div class="yo-dim">${escHtml(note)}</div>` : ''}</div>`;
    const warm = h.first_cold_day && todayISO() < h.first_cold_day;
    setActions('yhealth', h.paused ? `<button class="btn btn-primary btn-sm" onclick="yo.resumeSending()">Resume sending</button>`
      : `<button class="btn btn-secondary btn-sm" onclick="yo.pauseSending()">Pause all sending</button>`);
    const dns = h.dns ? `<ul class="yo-list">${h.dns.checks.map(c => `<li><div><b>${escHtml(c.name)}</b> <span class="yo-dim">${escHtml(c.detail)}</span></div>
        <span class="tag ${c.status === 'ok' ? 'good' : c.status === 'fail' ? 'bad' : 'wait'}">${escHtml(c.status.toUpperCase())}</span></li>`).join('')}</ul>
        <p class="yo-dim">Checked ${escHtml(day(h.dns.checked_at))} for ${escHtml(h.dns.domain)}. Results stand as of that check only.</p>`
      : '<p class="lede">Not checked yet.</p>';
    setBody('yhealth', `
      <div class="yo-banner ${h.paused ? 'bad' : warm ? 'wait' : 'good'}">${h.paused ? 'Sending is paused: ' + escHtml(h.paused) + '. Nothing goes out until you resume.'
        : warm ? `Warmup: no cold email until ${escHtml(day(h.first_cold_day))}. Approved emails wait in the Outbox.`
        : `Sending is on: up to ${escHtml(h.cap_today)} cold emails today, in office hours.`}</div>
      <div class="yo-stats">${stat(h.sent.today, 'Sent today', `limit ${h.cap_today} today, ${h.cap_max} at most`)}${stat(h.sent.week, 'Sent, last 7 days')}${stat(h.sent.total, 'Sent, all time', `${h.sent.queued} approved and waiting`)}
        ${stat(h.replies_in, 'Replies received', `${h.sent.replies} answers sent`)}${stat(h.bounces, 'Bounces', `${h.bounce_rate}% of sent. Sending pauses itself at ${h.bounce_limit}%`)}
        ${stat(h.opt_outs, 'Opt-outs', 'never emailed again')}${stat(h.complaints, 'Complaints')}${stat(h.forward_problems, 'Reply alerts needing you', 'see Replies')}</div>
      <div class="card"><div class="yo-card-head"><div class="card-title">Risky addresses</div>
        ${h.risky.stopped ? `<button class="btn btn-secondary btn-sm" onclick="yo.riskyRestart()">Turn back on</button>` : ''}</div>
        <p>${h.risky.stopped ? `<b>Stopped:</b> ${escHtml(h.risky.stopped)}.` : h.risky.enabled ? `On from ${escHtml(day(h.risky.start))}, ${escHtml(h.risky.per_day)} a day.` : 'Off.'}
        <label class="yo-dim"><input type="checkbox" ${h.risky.enabled ? 'checked' : ''} onchange="yo.riskySet(this.checked)"> Allow</label></p>
        <p class="yo-dim">Large companies accept mail for any address, so no checker confirms one person. Risky addresses get email only for HR, training, learning and talent roles at researched organizations, after Verified ones. The first Risky bounce stops them all.</p></div>
      <div class="card"><div class="yo-card-head"><div class="card-title">Domain checks for ${escHtml((h.mailbox.split('@')[1]) || 'your domain')}</div>
        <button class="btn btn-secondary btn-sm" onclick="yo.checkDns()">Check now</button></div>${dns}</div>`);
  }
  yo.riskySet = async on => {
    try { await call('/risky', 'PUT', {enabled: on}); toast(on ? 'Risky addresses allowed' : 'Risky addresses off'); refresh(); } catch (e) { toast(e.error || 'Could not save', 'error'); }
  };
  yo.riskyRestart = () => openForm('Turn Risky addresses back on', [['confirm', 'Type restart to confirm', 'text', {required: true}]], {}, 'Turn back on', async data => {
    await call('/risky', 'PUT', {restart: true, confirm: data.confirm}); toast('Risky addresses back on'); refresh();
  }, '<p class="yo-dim">A Risky address bounced. Check the bounce rate on this page first.</p>');
  yo.checkDns = async () => {
    toast('Checking the domain…');
    try { await call('/health/dns', 'POST', {}); toast('Checked'); refresh(); } catch (e) { toast(e.error || 'Check failed', 'error'); }
  };
  yo.pauseSending = async () => {
    try { await call('/health/pause', 'POST', {}); toast('All sending paused'); refresh(); } catch (e) { toast(e.error || 'Could not pause', 'error'); }
  };
  yo.resumeSending = () => openForm('Resume sending', [['confirm', 'Type resume to confirm', 'text', {required: true}]], {}, 'Resume', async data => {
    await call('/health/resume', 'POST', data); toast('Sending resumed'); refresh();
  }, '<p class="yo-dim">Approved emails then go out in office hours, inside the daily limit and the warmup ramp.</p>');
})();
