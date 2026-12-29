// CRM d'EK Development. Toute donnée affichée passe par esc() : elle peut venir du web.
'use strict';
const $ = (s, el) => (el || document).querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const eur = n => new Intl.NumberFormat('fr-FR', {style: 'currency', currency: 'EUR', maximumFractionDigits: 0}).format(n || 0);
const day = d => d ? new Date(d.length > 10 ? d : d + 'T12:00').toLocaleDateString('fr-FR', {day: 'numeric', month: 'short', year: 'numeric'}) : '';
const hour = d => new Date(d).toLocaleString('fr-FR', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const link = (u, t) => /^https?:\/\//i.test(u || '') ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(t || u.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, ''))}</a>` : esc(u);
const tag = (t, c) => t ? `<span class="tag ${c || ''}">${esc(t)}</span>` : '';
const btn = (label, act, data, cls) => `<button type="button" class="btn ${cls || ''}" data-act="${act}"${Object.entries(data || {}).map(([k, v]) => ` data-${k}="${esc(v)}"`).join('')}>${esc(label)}</button>`;
const input = (label, name, value, type, more) => `<label>${esc(label)}<input name="${name}" type="${type || 'text'}" value="${esc(value)}" ${more || ''}></label>`;
const area = (label, name, value, rows) => `<label class="wide">${esc(label)}<textarea name="${name}" rows="${rows || 3}">${esc(value)}</textarea></label>`;
const select = (label, name, options, value, empty) => `<label>${esc(label)}<select name="${name}">${empty ? `<option value="">${esc(empty)}</option>` : ''}${Object.entries(options).map(([k, v]) => `<option value="${esc(k)}"${k === value ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></label>`;
const NAV = [['accueil', 'Tableau de bord'], ['aujourdhui', 'Prospection'], ['projets', 'Projets'], ['taches', 'Tâches'], ['partenaires', 'Réseau']];
const SUB = {aujourdhui: [['aujourdhui', "Aujourd'hui"], ['prospects', 'Prospects'], ['evenements', 'Événements'], ['opportunites', 'Opportunités'], ['performances', 'Performances']], projets: [['projets', 'Projets'], ['avis', "Demandes d'avis"]]};
const NAV2 = [['recherche', 'Recherche automatique'], ['modeles', 'Modèles et scripts'], ['reglages', 'Réglages']];
let M = null, D = null, PEOPLE = [], FOUND = [], OPPS = [], EVENTS = [], PARTNERS = [], T = null, tab = '', current = '', editing = false, filter = {q: '', cat: '', status: ''}, period = new Date().getDay() === 5 ? 'semaine' : 'mois', undoId = '';

// Chaque changement de page a son numéro : une réponse demandée par la page d'avant est
// jetée, sinon elle s'afficherait par-dessus la nouvelle.
let visit = 0;
async function api(path, body) {
  const from = visit;
  try { return await ask_(path, body); }
  finally { if (body === undefined && from !== visit) throw Object.assign(new Error('Page quittée'), {stale: true}); }
}
async function ask_(path, body) {
  let r;
  try {
    r = await authFetch('/api/dbv' + path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  } catch { throw new Error('Connexion perdue. Vérifie ta connexion internet.'); }
  if (r.status === 401 && window.DBV_ONLINE) { location.replace(window.DBV_RETOUR ? '/login?from=/crm' : '/connexion'); throw new Error('Connecte-toi à nouveau.'); }
  if (HOTE && r.status === 403) throw new Error('Accès refusé.');
  if (r.status === 401 || r.status === 403) { $('#lock').hidden = false; $('#shell').hidden = true; throw new Error('Accès protégé.'); }
  const d = await r.json().catch(() => null);
  if (!r.ok || d === null) throw new Error((d && d.error) || "Une erreur est survenue, rien n'a été changé.");
  return d;
}
let toastTimer;
function toast(text, undo) {
  undoId = undo || '';
  $('#toast').innerHTML = `<span>${esc(text)}</span>${undo ? '<button class="link" data-act="undo">Annuler</button>' : ''}`;
  $('#toast').classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('#toast').classList.remove('on'), undo ? 12000 : 5000);
}
async function copy(text, what) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const t = document.createElement('textarea');
    t.value = text; document.body.append(t); t.select(); document.execCommand('copy'); t.remove();
  }
  toast(what + ' copié.');
}
const later = n => { const [y, m, d] = M.today.split('-').map(Number); return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10); };
const cat = k => M.categories[k] || 'Catégorie à choisir';
const statusTag = s => tag(M.statuses[s], s === 'opposition' || s === 'non_interesse' ? 'bad' : s === 'client' || s === 'partenaire' ? 'ok' : s === 'a_relancer' ? 'warn' : '');
const emailTag = p => !p.email ? '' : p.email_status === 'verified' ? tag('Vérifié', 'ok') : !p.email_status && p.source === 'dbvision_auto' ? tag('Publié sur leur site', 'ok') : p.email_status === 'risky' ? tag('À confirmer', 'warn') : p.email_status === 'guess' ? tag('Adresse devinée, non vérifiée', 'warn') : p.email_status === 'invalid' ? tag('Invalide', 'bad') : tag('Non vérifié', 'warn');
const scoreTag = s => tag(`${s.total}/100 · ${s.label}`, s.total >= 80 ? 'ok' : '');

// ── Navigation ──
// Dans l'administration d'EK Development, le CRM n'est pas une page à part : l'hôte (window.DBV_HOTE) fournit le menu, et dit
// si l'écran du CRM est affiché. Ailleurs, la recherche, « Créer », le micro et les fiches marchent quand même.
const HOTE = window.DBV_HOTE || null;
const ici = () => !HOTE || HOTE.ici();
function shell(page) {
  if (HOTE) return;   // le menu est celui de l'administration
  const parent = page === 'projet' ? 'projets' : Object.keys(SUB).find(k => SUB[k].some(x => x[0] === page)) || page;
  const a = now => ([k, label]) => `<a href="#${k}"${k === now ? ' aria-current="page"' : ''}>${label}</a>`;
  $('#nav').innerHTML = (window.DBV_RETOUR ? `<a href="${window.DBV_RETOUR}">← Espace EK</a>` : '') + NAV.map(a(parent)).join('');
  $('#sub').innerHTML = (SUB[parent] || []).map(a(page)).join('');
  $('#nav2').innerHTML = NAV2.map(a(page)).join('') + (window.DBV_ONLINE && !window.DBV_RETOUR ? '<a href="#" data-act="leave">Se déconnecter</a>' : '');
  $('#tools').open = NAV2.some(n => n[0] === page);
  for (const n of [$('#nav'), $('#sub')]) { const on = n.querySelector('[aria-current]'); if (on) n.scrollLeft = on.offsetLeft - n.offsetLeft - 60; }   // au téléphone, la rubrique ouverte reste visible
}
const PAGES = {aujourdhui: today, prospects, opportunites, performances, modeles, reglages, evenements, partenaires, recherche};
async function route() {
  if (!ici()) {
    if (PAGES[location.hash.slice(1).split('/')[0]]) return HOTE.aller(location.hash);
    M = M || await api('/meta').catch(() => null);
    return;
  }
  const mine = ++visit;
  const [name, arg] = location.hash.slice(1).split('/'), page = PAGES[name] ? name : 'accueil', box = $('#main').dataset;
  const moved = box.page !== page || box.arg !== (arg || '');
  box.page = page; box.arg = arg || '';
  shell(page);
  const title = [...NAV2, ...Object.values(SUB).flat(), ...NAV].find(n => n[0] === page);
  document.title = (page === 'accueil' || !title ? '' : title[1] + ' · ') + (HOTE ? 'EK Development' : 'EK Development CRM');
  if (moved) { $('#main').innerHTML = '<p class="muted">Chargement…</p>'; window.scrollTo(0, 0); }
  try { M = await api('/meta'); await PAGES[page](box.arg); }
  catch (e) { if (e.stale || mine !== visit) return; $('#main').innerHTML = `<div class="card empty"><h2>Impossible d'afficher cette page</h2><p>${esc(e.message)}</p>${btn('Réessayer', 'reload')}</div>`; }
}
const head = (title, text, right) => `<div class="head"><div><h1>${title}</h1><p>${text}</p></div><div class="row">${right || ''}</div></div>`;

// ── Aujourd'hui ──
const lists = () => ({emails: D.emails, calls: D.calls, follow: D.follow, todo: [...D.meetings.map(m => ({type: 'meeting', ...m})), ...D.opps.map(o => ({type: 'opp', ...o})), ...D.partners.map(p => ({type: 'partner', ...p})), ...D.todos.map(t => ({type: 'todo', ...t}))]});
async function today() {
  D = await api('/day');
  const L = lists();
  if (!tab) tab = ['emails', 'calls', 'follow', 'todo'].find(k => L[k].length) || 'emails';
  drawToday();
}
function drawToday() {
  const L = lists(), list = L[tab], names = {emails: 'Nouveaux emails', calls: 'Appels', follow: 'Relances', todo: 'Rendez-vous, devis, tâches'};
  const n = {emails: `${D.done.emails}<i> / ${Math.max(D.targets.emails, D.done.emails)} envoyés</i>`, calls: `${D.done.calls}<i> / ${Math.max(D.targets.calls, D.done.calls)} passés</i>`, follow: `${L.follow.length}<i> à faire</i>`, todo: `${L.todo.length}<i> à faire</i>`};
  let body;
  if (tab === 'todo') body = todoList(L.todo);
  else if (!list.length) body = nothing();
  else {
    const c = list.find(x => x.id === current) || list[0];
    current = c.id;
    body = `<div class="work">${c.kind === 'call' ? callCard(c) : c.kind === 'reactivation' ? againCard(c) : emailCard(c)}<div class="stack"><h3>${list.length} à traiter</h3><div class="queue">${list.map(x =>
      `<button type="button" data-act="pick" data-id="${esc(x.id)}"${x.id === c.id ? ' aria-current="true"' : ''}>${esc(x.person.company || x.person.name)}<small>${esc(x.person.name || cat(x.person.category))}${x.late ? ' · en retard' : ''}</small></button>`).join('')}</div></div></div>`;
  }
  const missing = D.missing[tab === 'emails' ? 'email' : tab === 'calls' ? 'call' : ''];
  const date = new Date(D.day + 'T12:00').toLocaleDateString('fr-FR', {weekday: 'long', day: 'numeric', month: 'long'});
  $('#main').innerHTML = head(`Aujourd'hui <span class="splash">${esc(D.splash)}</span>`, date[0].toUpperCase() + date.slice(1), btn('Ajouter un prospect', 'new-person')) + nightNote() + sendNote() +
    (D.to_sort ? `<p class="note" style="margin-bottom:14px">${D.to_sort} prospect${D.to_sort > 1 ? 's attendent' : ' attend'} une catégorie avant d'entrer dans ta journée. <button class="link" data-act="sort">Les classer</button></p>` : '') +
    `<div class="tabs">${Object.keys(names).map(k => `<button type="button" class="tab" data-act="tab" data-id="${k}" aria-pressed="${k === tab}">${names[k]}<b>${n[k]}</b></button>`).join('')}</div>` + body +
    (missing && list.length ? `<p class="muted" style="margin-top:14px">Il manque des prospects pour atteindre l'objectif : ${Object.entries(missing).map(([g, x]) => `${esc(M.groups[g])} ${x}`).join(', ')}.</p>` : '');
}
function sendNote() {
  const q = D.queued, s = D.sending;
  return q.length ? `<details class="note info"><summary>${plural(q.length, 'email validé attend', 'emails validés attendent')} son envoi. ${esc(sendState(s))}</summary>${q.map(x => `<p>${esc(x.company)} : ${esc(x.subject)} <button type="button" class="link" data-act="${x.sellbird ? 'draft-back' : 'unapprove'}" data-id="${esc(x.id)}">Retirer</button></p>`).join('')}</details>` : '';
}
function nightNote() {
  const r = D.run, more = '<a href="#recherche">Détails</a>';
  const night = !r ? '' : r.status === 'running' ? `Une recherche de prospects est en cours. ${more}` : r.error ? `La dernière recherche s'est arrêtée : ${esc(r.error)} ${more}` : r.prospects + r.events ? `Trouvés cette nuit : ${r.prospects} prospect${r.prospects > 1 ? 's' : ''} et ${r.events} événement${r.events > 1 ? 's' : ''}. ${more}` : '';
  return (night ? `<p class="note info">${night}</p>` : '') + (D.friday ? '<p class="note info">Ton bilan de la semaine est prêt. <a href="#performances">Le lire</a></p>' : '');
}
function nothing() {
  const lack = (tab === 'emails' && D.missing.email) || (tab === 'calls' && D.missing.call);
  return `<div class="card empty"><h2>${lack ? 'Il faut de nouveaux prospects' : "C'est terminé ici"}</h2><p>${lack ? 'La recherche automatique en ajoute chaque nuit de semaine. Tu peux aussi en ajouter toi-même.' : 'Rien d\'autre à traiter dans cette liste aujourd\'hui.'}</p>${lack ? `<div class="row">${btn('Ajouter un prospect', 'new-person', {}, 'main')}<a class="btn" href="#recherche">Rechercher maintenant</a></div>` : ''}</div>`;
}
const HIST = {email: 'Email envoyé', call: 'Appel', reply: 'Réponse reçue', note: 'Note', status: 'Statut', opposition: 'Opposition', bounce: 'Adresse en erreur'};
const history_ = h => h.length ? `<div class="hist">${h.map(x => `<div><b>${esc(HIST[x.kind] || x.kind)}</b>${x.kind === 'call' && M.results[x.result] ? ' : ' + esc(M.results[x.result][0]) : ''} <span class="muted">${esc(day(x.at))}</span>${x.subject ? `<br>${esc(x.subject)}` : ''}${x.note ? `<br>${esc(x.note)}` : ''}</div>`).join('')}</div>` : '<p class="muted">Aucun échange pour le moment.</p>';
function who(c) {
  const p = c.person;
  return `<div class="row between"><div><h2>${esc(p.company)}</h2><p>${esc([p.name, p.title].filter(Boolean).join(', ')) || '<span class="muted">Interlocuteur inconnu</span>'}</p></div><div class="row">${tag(cat(p.category))}${c.late ? tag('Prévu le ' + day(c.due_on), 'warn') : ''}</div></div>`;
}
function side(c) {
  const p = c.person;
  return `<div class="side"><div><h3>Coordonnées</h3>${p.email ? `<p>${esc(p.email)}</p><p>${emailTag(p)}</p>` : '<p class="muted">Pas d\'email</p>'}${p.call_phone ? `<p><a href="tel:${esc(p.call_phone.replace(/[^\d+]/g, ''))}">${esc(p.call_phone)}</a></p>` : ''}${p.website ? `<p>${link(p.website)}</p>` : ''}${p.location ? `<p>${esc(p.location)}</p>` : ''}</div>
  <div><h3>Contexte</h3>${p.event ? `<p>${esc(p.event)}</p>` : ''}${p.context ? `<p>${esc(p.context)}</p>` : ''}${p.context_source ? `<p>${link(p.context_source, 'Source')}</p>` : ''}${p.event || p.context ? '' : '<p class="muted">Aucun contexte renseigné</p>'}<p style="margin-top:6px">${scoreTag(p.score)}</p></div>
  <div><h3>Historique</h3>${history_(c.history)}</div><div>${btn('Ouvrir la fiche', 'open', {id: p.id})}</div></div>`;
}
const stopNote = b => Object.values(b).length ? `<p class="note">${Object.values(b).map(esc).join('. ')}.</p>` : '';
const postponeBtn = c => btn('Reporter', 'postpone', {id: c.id});
function emailCard(c) {
  const p = c.person;
  const msg = editing ? `<form class="stack" data-form="${c.sellbird ? 'draft-edit' : 'edit'}" data-id="${esc(c.id)}">${input('Objet', 'subject', c.subject)}${area('Message', 'body', c.body, 18)}<div class="row"><button class="btn main">Enregistrer</button>${btn('Annuler', 'edit-off')}</div></form>`
    : `<div class="stack"><div><h3>Objet</h3><p><b>${esc(c.subject)}</b></p></div><pre class="msg">${esc(c.body)}</pre>${c.hold ? `<p class="note">Pas parti : ${esc(c.hold)}.</p>` : ''}<div class="row">${btn('Modifier', 'edit-on')}${c.sellbird ? btn('Refuser', 'draft-reject', {id: c.id}) : btn('Régénérer', 'regenerate', {id: c.id}) + postponeBtn(c) + btn('Ignorer', 'skip', {id: c.id})}</div>
    <div class="row">${c.initial ? '' : btn('A répondu', 'replied', {id: p.id}) + btn('Adresse en erreur', 'bounced', {id: p.id})}${btn('Opposition', 'oppose', {id: p.id}, 'danger')}</div></div>`;
  const bar = editing ? '' : `<div class="row bar">${c.sellbird ? '' : btn('Copier le message', 'copy', {what: 'body'}) + btn("Je l'ai envoyé moi-même", 'sent', {id: c.id})}${btn("Valider l'envoi", c.sellbird ? 'draft-approve' : 'approve', {id: c.id}, 'main')}</div>`;
  return `<div class="card stack">${who(c)}${stopNote(c.blocked)}<div class="focus">${msg}${side(c)}</div>${bar}</div>`;
}
function callCard(c) {
  const p = c.person, s = c.call;
  return `<div class="card stack">${who(c)}${stopNote(c.blocked)}<div class="focus"><div class="stack">
  <a class="phone" href="tel:${esc(p.call_phone.replace(/[^\d+]/g, ''))}">${esc(p.call_phone || 'Numéro manquant')}</a><p><b>Objectif :</b> ${esc(s.goal)}</p>
  <div><h3>Script</h3><p class="say">${esc(s.script)}</p></div>
  <div class="grid2"><div><h3>Questions</h3><ul>${s.questions.map(q => `<li>${esc(q)}</li>`).join('')}</ul></div><div><h3>Arguments</h3><ul>${s.arguments.map(q => `<li>${esc(q)}</li>`).join('')}</ul></div></div>
  <div><h3>Objections</h3>${D.objections.map(([q, a]) => `<details><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join('')}</div>
  <form class="stack" id="call-form" onsubmit="return false" style="border-top:1px solid var(--line);padding-top:16px"><div class="grid2">${area("Note d'appel", 'note', '', 2)}${input('Rappeler le (facultatif)', 'on', '', 'date', `min="${M.today}"`)}</div>
  <h3>Résultat de l'appel</h3><div class="results">${Object.entries(M.results).map(([k, r]) => `<button type="button" class="btn ${k === 'opposition' ? 'danger' : ''}" data-act="result" data-id="${esc(c.id)}" data-result="${k}" title="${esc(r[1])}">${esc(r[0])}</button>`).join('')}</div><div class="row">${postponeBtn(c)}${btn('Ignorer', 'skip', {id: c.id})}</div></form></div>${side(c)}</div></div>`;
}
const againCard = c => `<div class="card stack">${who(c)}${stopNote(c.blocked)}<div class="focus"><div class="stack"><p>Le dernier contact date d'environ trois mois. Reprendre contact est-il pertinent ?</p><div class="row">${btn('Reprendre contact', 'done', {id: c.id}, 'main')}${postponeBtn(c)}${btn('Laisser de côté', 'skip', {id: c.id})}</div></div>${side(c)}</div></div>`;
function todoList(list) {
  if (!list.length) return nothing();
  return `<div class="card scroll"><table>${list.map(x => {
    const name = x.person ? `<button class="link" data-act="open" data-id="${esc(x.person.id)}">${esc(x.person.company || x.person.name)}</button>` : '';
    if (x.type === 'meeting') return `<tr><td>${tag('Rendez-vous', 'ok')}</td><td><b>${esc(hour(x.starts_at))}</b><br>${name} ${esc(x.note)}</td><td></td></tr>`;
    if (x.type === 'opp') return `<tr><td>${tag(x.stage === 'devis' ? 'Devis à relancer' : 'Opportunité', 'warn')}</td><td><b>${esc(x.company)}</b><br>${esc(x.next_action || M.stages[x.stage])}</td><td class="num">${btn('Ouvrir', 'opp', {id: x.id})}</td></tr>`;
    if (x.type === 'partner') return `<tr><td>${tag('Partenaire', 'warn')}</td><td><b>${esc(x.name)}</b><br>Reprendre contact</td><td class="num">${btn('Ouvrir', 'partner', {id: x.id})}</td></tr>`;
    return `<tr><td>${tag('Tâche')}</td><td><b>${esc(x.title)}</b><br>${name}</td><td class="num"><div class="row" style="justify-content:flex-end">${btn('Fait', 'done', {id: x.id}, 'main')}${postponeBtn(x)}</div></td></tr>`;
  }).join('')}</table></div>`;
}
const card = () => [...D.emails, ...D.calls, ...D.follow].find(x => x.id === current);
async function advance(text, undo) {   // l'action est finie : la suivante s'affiche, sans changer de page
  const L = lists()[tab], i = L.findIndex(x => x.id === current);
  const next = L[i + 1] || L[i - 1];
  current = next ? next.id : ''; editing = false;
  toast(text, undo);
  await refresh();
  if ($('#main').dataset.page === 'aujourdhui') window.scrollTo(0, 0);
}
async function refresh() { if (!ici()) return HOTE.change(); const b = $('#main').dataset; await PAGES[b.page](b.arg); }

// ── Prospects ──
const catOptions = p => '<option value="">Choisir…</option>' + Object.entries(M.categories).map(([k, v]) => `<option value="${k}">${esc(v)}${k === p.suggested ? ' (suggéré)' : ''}</option>`).join('');
async function prospects() { [PEOPLE, FOUND] = await Promise.all([api('/people'), api('/companies')]); drawPeople(); }
function drawPeople() {
  $('#main').innerHTML = head('Prospects', `${PEOPLE.length} contact${PEOPLE.length > 1 ? 's' : ''}`, btn('Exporter', 'export', {id: 'prospects'}) + '<a class="btn" href="#recherche">Rechercher</a>' + btn('Ajouter', 'new-person', {}, 'main')) +
    `<form class="grid2" id="filters" onsubmit="return false" style="margin-bottom:16px">${input('Rechercher', 'q', filter.q, 'search')}${select('Catégorie', 'cat', {'?': 'À classer', ...M.categories}, filter.cat, 'Toutes')}${select('Statut', 'status', M.statuses, filter.status, 'Tous')}</form><div id="people"></div>` + (FOUND.length ? `<div class="card scroll" style="margin-top:18px"><h2>Entreprises trouvées, sans contact connu (${FOUND.length})</h2><p class="muted">Choisis une catégorie pour les ajouter à tes prospects, ou ouvre le site pour chercher un nom.</p><table>${FOUND.slice(0, 100).map(c =>
      `<tr><td><b>${esc(c.company)}</b><br><small>${esc(c.location)}</small></td><td>${link(c.website)}<br><small>${esc(c.phone)}</small></td><td><select aria-label="Catégorie de ${esc(c.company)}" data-found="${esc(c.id)}">${catOptions(c)}</select></td></tr>`).join('')}</table></div>` : '');
  peopleRows();
}
function peopleRows() {
  const q = filter.q.trim().toLowerCase();
  const list = PEOPLE.filter(p => (!filter.cat || (filter.cat === '?' ? !p.category : p.category === filter.cat)) && (!filter.status || p.status === filter.status) &&
    (!q || [p.company, p.name, p.email, p.title, p.event, p.location].join(' ').toLowerCase().includes(q)));
  $('#people').innerHTML = !list.length ? `<div class="card empty"><h2>${PEOPLE.length ? 'Aucun résultat' : 'Aucun prospect'}</h2><p>${PEOPLE.length ? 'Change la recherche ou les filtres.' : 'Ajoute ton premier prospect ou lance une recherche. Aucune fiche n\'est inventée.'}</p></div>` :
    `<div class="card scroll" style="padding:6px"><table><thead><tr><th>Entreprise</th><th>Contact</th><th>Catégorie</th><th>Statut</th><th class="num">Score</th></tr></thead><tbody>${list.slice(0, 300).map(p =>
      `<tr data-act="open" data-id="${esc(p.id)}"><td><button class="link"><b>${esc(p.company)}</b></button><br><small>${esc(p.location)}</small></td><td>${esc(p.name)}<br><small>${esc(p.title)}</small></td><td>${p.category ? esc(cat(p.category)) : `<select aria-label="Catégorie de ${esc(p.company)}" data-cat="${esc(p.id)}">${catOptions(p)}</select>`}</td><td>${statusTag(p.status)}</td><td class="num"><b>${p.score.total}</b></td></tr>`).join('')}</tbody></table></div>${list.length > 300 ? '<p class="muted">Les 300 premiers sont affichés. Affine la recherche pour voir les autres.</p>' : ''}`;
}
function personForm(p) {
  return `<div class="grid2">${p.id ? '' : input('Entreprise *', 'company', '', 'text', 'required')}${select('Catégorie', 'category', M.categories, p.category || p.suggested, 'À choisir')}${input('Prénom', 'first_name', p.first_name)}${input('Nom', 'last_name', p.last_name)}${input('Fonction', 'title', p.title)}${input('Email', 'email', p.email, 'email')}${input('Téléphone', 'phone', p.phone, 'tel')}${input('Site', 'website', p.website)}${input('LinkedIn', 'linkedin_url', p.linkedin_url)}${input('Ville', 'location', p.location)}${input('Pays', 'country', p.id ? p.country : 'France')}${input('SIREN', 'siren', p.siren)}${input('Événement concerné', 'event', p.event)}${area('Contexte ou signal constaté', 'context', p.context, 2)}${input('Source du contexte (lien)', 'context_source', p.context_source)}${input('Source des coordonnées (lien)', 'source_url', p.source_url)}${input('Coordonnées contrôlées le', 'checked_on', p.checked_on, 'date')}${p.id && p.status !== 'opposition' ? select('Statut', 'status', Object.fromEntries(Object.entries(M.statuses).filter(([k]) => k !== 'opposition')), p.status) : ''}</div>`;
}
const dlg = html => { $('#dlg').innerHTML = html; if (!$('#dlg').open) $('#dlg').showModal(); $('#dlg').scrollTop = 0; };
const closeRow = (title, more) => `<div class="row between"><h2>${title}</h2><div class="row">${more || ''}${btn('Fermer', 'close')}</div></div>`;
async function openPerson(id) {
  const s = await api('/people/' + encodeURIComponent(id)), p = s.person, off = !!s.blocked.all;
  dlg(`<div class="sheet">${closeRow(esc(p.company), statusTag(p.status) + scoreTag(p.score))}<p>${esc([p.name, p.title].filter(Boolean).join(', '))} ${emailTag(p)}</p>${stopNote(s.blocked)}
  ${off ? '' : `<div class="row">${btn('Préparer un email', 'plan', {id, kind: 'email'})}${btn('Prévoir un appel', 'plan', {id, kind: 'call'})}${btn('Ajouter une tâche', 'plan', {id, kind: 'todo'})}${btn('Créer une opportunité', 'opp-new', {id})}${btn('A répondu', 'replied', {id})}${p.email ? btn('Adresse en erreur', 'bounced', {id}) : ''}${btn('Opposition', 'oppose', {id}, 'danger')}</div>`}
  <div class="grid2"><div><h3>Prochaines actions</h3>${s.tasks.length ? s.tasks.map(t => `<p>${esc(day(t.due_on))} : ${esc(t.title || {email: 'Email', call: 'Appel', reactivation: 'Reprise de contact'}[t.kind])}</p>`).join('') : `<p class="muted">Rien de prévu${p.stop_reason ? ` (${esc(p.stop_reason)})` : ''}</p>`}${s.opps.map(o => `<p><button class="link" data-act="opp" data-id="${esc(o.id)}">Opportunité : ${esc(M.stages[o.stage])}, ${eur(o.signed || o.estimated)}</button></p>`).join('')}${s.meetings.map(m => `<p>Rendez-vous : ${m.starts_at ? esc(hour(m.starts_at)) : 'date à préciser'}</p>`).join('')}${s.colleagues.length ? `<h3 style="margin-top:14px">Autres contacts</h3>${s.colleagues.map(c => `<p><button class="link" data-act="open" data-id="${esc(c.id)}">${esc(c.name || 'Contact')}</button> ${esc(c.title)}</p>`).join('')}` : ''}</div>
  <div><h3>Historique</h3>${history_(s.history)}<form class="row" data-form="note" data-id="${esc(id)}" style="padding:12px 0 0;display:flex"><input name="note" aria-label="Nouvelle note" placeholder="Ajouter une note" style="flex:1"><button class="btn">Ajouter</button></form></div></div>
  <details><summary>Pourquoi ${p.score.total}/100</summary><table>${p.score.parts.map(x => `<tr><td>${esc(x.label)}<br><small>${esc(x.why)}</small></td><td class="num">${x.points} / ${x.max}</td></tr>`).join('')}</table></details>
  <details><summary>Modifier la fiche</summary><form data-form="person" data-id="${esc(id)}" style="padding:12px 0">${personForm(p)}<div class="row"><button class="btn main">Enregistrer</button>${btn('Effacer ses données', 'forget', {id}, 'danger')}</div></form></details></div>`);
}

// ── Événements ──
const place = e => [e.city, e.country].filter(Boolean).join(', ');
const dates = e => !e.starts_on ? 'Date à confirmer' : e.ends_on && e.ends_on !== e.starts_on ? `Du ${day(e.starts_on)} au ${day(e.ends_on)}` : `Le ${day(e.starts_on)}`;
async function evenements() {
  EVENTS = await api('/events');
  const group = (title, list) => list.length ? `<h3 style="margin-top:18px">${title} (${list.length})</h3><div class="cards">${list.map(e => {
    const open = e.windows.filter(w => w.open).map(w => M.roles[w.role]), next = e.windows.filter(w => !w.open).sort((a, b) => a.from < b.from ? -1 : 1)[0];
    return `<button type="button" class="card deal" data-act="event" data-id="${esc(e.id)}"><b>${esc(e.name)}</b><span>${esc(dates(e))}</span><small>${esc(place(e))}</small><span class="row">${e.state === 'a_venir' ? tag(`Dans ${e.days_left} jour${e.days_left > 1 ? 's' : ''}`, e.days_left < 60 ? 'warn' : '') : e.state === 'passe' ? tag('Prochaine date à trouver', 'warn') : ''}${e.links.length ? tag(`${e.links.length} entreprise${e.links.length > 1 ? 's' : ''}`) : ''}${e.opps.length ? tag(`${e.opps.length} opportunité${e.opps.length > 1 ? 's' : ''}`, 'ok') : ''}</span>${open.length ? `<small>À contacter maintenant : ${esc(open.join(', ').toLowerCase())}</small>` : next ? `<small>Commencer le ${esc(day(next.from))} : ${esc(M.roles[next.role].toLowerCase())}</small>` : ''}</button>`; }).join('')}</div>` : '';
  $('#main').innerHTML = head('Événements', 'Les salons, congrès et conventions à suivre.', btn('Ajouter', 'event-new', {}, 'main')) +
    (EVENTS.length ? group('À venir', EVENTS.filter(e => e.state === 'a_venir')) + group('Date à confirmer', EVENTS.filter(e => e.state === 'sans_date')) + group('Passés', EVENTS.filter(e => e.state === 'passe'))
      : '<div class="card empty"><h2>Aucun événement</h2><p>La recherche automatique en ajoute quand elle retrouve la date sur le site officiel. Tu peux aussi en ajouter un toi-même.</p></div>');
}
const eventForm = e => `<div class="grid2">${input('Nom *', 'name', e.name, 'text', 'required')}${input('Début', 'starts_on', e.starts_on, 'date')}${input('Fin', 'ends_on', e.ends_on, 'date')}${input('Ville', 'city', e.city)}${input('Pays', 'country', e.country)}${input('Lieu', 'venue', e.venue)}${input('Site officiel', 'site', e.site)}${input('Page où la date est écrite', 'source_url', e.source_url)}${input('Date vérifiée le', 'checked_on', e.checked_on, 'date')}${area('Notes', 'notes', e.notes, 2)}</div>`;
async function openEvent(id) {
  [EVENTS, PEOPLE] = await Promise.all([api('/events'), api('/people')]);
  const e = EVENTS.find(x => x.id === id);
  if (!e) throw new Error("Cet événement n'existe plus.");
  const firms = {};
  for (const p of PEOPLE) if (p.company_id) firms[p.company_id] ||= p;
  const options = Object.fromEntries(Object.values(firms).sort((a, b) => a.company.localeCompare(b.company, 'fr')).map(p => [p.id, p.company]));
  dlg(`<div class="sheet">${closeRow(esc(e.name))}<p>${esc([dates(e), e.venue, place(e)].filter(Boolean).join(' · '))}</p>
  <p>${e.site ? link(e.site) : '<span class="muted">Site officiel à renseigner</span>'} ${e.checked_on ? `<span class="muted">Date vérifiée le ${esc(day(e.checked_on))}</span> ${e.source_url ? link(e.source_url, 'Source') : ''}` : tag('Date non vérifiée', 'warn')}</p>
  ${e.windows.length ? `<div><h3>Quand prospecter</h3><div class="row">${e.windows.map(w => tag(`${M.roles[w.role]} : ${w.open ? 'maintenant' : 'dès le ' + day(w.from)}`, w.open ? 'ok' : '')).join('')}</div></div>` : ''}
  <div><h3>Entreprises liées</h3>${e.links.length ? `<div class="scroll"><table>${e.links.map(l => `<tr><td>${tag(M.roles[l.role])}</td><td>${l.prospect_id ? `<button class="link" data-act="open" data-id="${esc(l.prospect_id)}">${esc(l.company)}</button>` : esc(l.company)} ${l.source_url ? link(l.source_url, 'Source') : ''}</td><td class="num">${btn('Retirer', 'unlink', {id, company: l.company_id, role: l.role})}</td></tr>`).join('')}</table></div>` : '<p class="muted">Aucune pour le moment.</p>'}
  ${Object.keys(options).length ? `<form class="inline" data-form="event-link" data-id="${esc(id)}">${select('Entreprise', 'prospect_id', options, '', 'Choisir')}${select('Rôle', 'role', M.roles, 'exposant')}<button class="btn">Lier</button></form>` : ''}</div>
  ${e.opps.length ? `<div><h3>Opportunités</h3>${e.opps.map(o => `<p><button class="link" data-act="opp" data-id="${esc(o.id)}">${esc(o.company)} : ${esc(M.stages[o.stage])}, ${eur(o.signed || o.estimated)}</button></p>`).join('')}</div>` : ''}
  <details><summary>Modifier</summary><form data-form="event" data-id="${esc(id)}" style="padding:12px 0">${eventForm(e)}<div><button class="btn main">Enregistrer</button></div></form></details></div>`);
}

// ── Partenaires ──
async function partenaires() {
  PARTNERS = await api('/partners');
  const sum = k => PARTNERS.reduce((a, p) => a + p[k], 0);
  $('#main').innerHTML = head('Réseau', "Tes partenaires commerciaux : apporteurs d'affaires, revendeurs et marque blanche.", btn('Ajouter', 'partner-new', {}, 'main')) + (PARTNERS.length ?
    `<div class="kpis"><div class="card">CA signé grâce à eux<b>${eur(sum('signed'))}</b></div><div class="card">Encaissé<b>${eur(sum('collected'))}</b></div><div class="card">Commissions payées<b>${eur(sum('paid'))}</b></div><div class="card">Commissions à payer<b>${eur(sum('left'))}</b></div></div><div class="cards">${PARTNERS.map(p =>
      `<button type="button" class="card deal" data-act="partner" data-id="${esc(p.id)}"><b>${esc(p.name)}</b><span>${esc(M.models[p.model])}${p.commission_pct ? `, ${p.commission_pct.toLocaleString('fr-FR')} %` : ''}</span><small>${p.opps.length} affaire${p.opps.length > 1 ? 's' : ''}, ${eur(p.signed)} signés</small>${p.left > 0 ? `<span>${tag(eur(p.left) + ' à payer', 'warn')}</span>` : ''}${p.next_on ? `<small>Reprendre contact le ${esc(day(p.next_on))}</small>` : ''}</button>`).join('')}</div>`
    : `<div class="card empty"><h2>Aucun partenaire</h2><p>Ajoute une personne ou une entreprise qui t'apporte des affaires. Les commissions se calculent seules, sur le montant HT encaissé.</p></div>`);
}
const partnerForm = p => `<div class="grid2">${input('Nom *', 'name', p.name, 'text', 'required')}${select('Modèle', 'model', M.models, p.model || 'apporteur')}${input("Commission (% de l'encaissé HT)", 'commission_pct', p.commission_pct ?? '', 'text', `inputmode="decimal" placeholder="${esc(M.config.commission_pct)}"`)}${input('Contact', 'contact', p.contact)}${input('Email', 'email', p.email, 'email')}${input('Téléphone', 'phone', p.phone, 'tel')}${input('Contrat signé le', 'contract_on', p.contract_on, 'date')}${input('Reprendre contact le', 'next_on', p.next_on, 'date')}${area('Accord et contrat', 'contract_note', p.contract_note, 2)}${area('Notes', 'notes', p.notes, 2)}</div>`;
async function openPartner(id) {
  PARTNERS = await api('/partners');
  const p = PARTNERS.find(x => x.id === id);
  if (!p) throw new Error("Ce partenaire n'existe plus.");
  dlg(`<div class="sheet">${closeRow(esc(p.name), tag(M.models[p.model]))}<p>${esc([p.contact, p.email, p.phone].filter(Boolean).join(' · '))}</p>
  <div class="kpis"><div class="card">Encaissé<b>${eur(p.collected)}</b></div><div class="card">Commission due<b>${eur(p.due)}</b></div><div class="card">Payée<b>${eur(p.paid)}</b></div><div class="card">Marge économique<b>${eur(p.margin)}</b></div></div>
  ${p.left > 0 ? `<div>${btn(`Noter un paiement (${eur(p.left)} restant)`, 'pay', {id, left: p.left}, 'main')}</div>` : ''}
  <div><h3>Affaires apportées</h3>${p.opps.map(o => `<p><button class="link" data-act="opp" data-id="${esc(o.id)}">${esc(o.company)} : ${esc(M.stages[o.stage])}, ${eur(o.signed || o.estimated)}</button></p>`).join('') || `<p class="muted">Écris « ${esc(p.name)} » dans le champ Partenaire d'une opportunité pour la lier.</p>`}</div>
  ${p.payouts.length ? `<div><h3>Paiements</h3>${p.payouts.map(x => `<p>${esc(day(x.paid_on))} : ${eur(x.amount)} ${esc(x.note)}</p>`).join('')}</div>` : ''}
  <details><summary>Modifier</summary><form data-form="partner" data-id="${esc(id)}" style="padding:12px 0">${partnerForm(p)}<div><button class="btn main">Enregistrer</button></div></form></details></div>`);
}

// ── Recherche automatique ──
async function recherche() {
  const s = await api('/auto'), last = s.runs[0], busy = last && last.status === 'running', c = M.config;
  $('#main').innerHTML = head('Recherche automatique', 'Antigravity cherche, le logiciel vérifie sur les sites officiels, toi tu contactes.', btn(busy ? 'Recherche en cours…' : 'Rechercher maintenant', 'auto-run', {}, 'main')) +
    `<form class="card stack" data-form="config-part" style="margin-bottom:18px"><div class="grid2">${select('Chaque nuit de semaine', 'auto_on', {1: 'Activée', 0: 'Arrêtée'}, String(c.auto_on))}${input('Recherches par nuit, au maximum', 'auto_searches', c.auto_searches, 'number', 'min="1" max="15"')}${input("Jours d'avance à garder", 'auto_reserve_days', c.auto_reserve_days, 'number', 'min="1" max="20"')}${area('Zones, séparées par des virgules', 'auto_zones', c.auto_zones, 2)}</div><p class="muted">Les recherches utilisent ton abonnement Google, sans facture en plus. Elles s'arrêtent d'elles-mêmes quand tu as assez de prospects d'avance.</p><div><button class="btn">Enregistrer</button></div></form>
    <div class="card scroll"><h2>Dernières recherches</h2>${s.runs.length ? `<table>${s.runs.map(r => `<tr><td>${esc(hour(r.started_at))}</td><td>${r.status === 'running' ? 'En cours' : `<b>${r.prospects} prospect${r.prospects > 1 ? 's' : ''}, ${r.events} événement${r.events > 1 ? 's' : ''}</b>`}${r.error ? `<br>${tag('Arrêtée', 'warn')} ${esc(r.error)}` : ''}${r.detail ? `<details><summary>Détail</summary><p class="say small">${esc(r.detail)}</p></details>` : ''}</td><td class="num">${r.searches} recherche${r.searches > 1 ? 's' : ''}</td></tr>`).join('')}</table>` : '<p class="muted">Aucune pour le moment.</p>'}</div>
    <p class="muted" style="margin-top:14px">${s.backup ? `Dernière sauvegarde : ${esc(hour(s.backup))}.${s.backup_old ? ' ' + tag('Trop ancienne', 'bad') : ''}` : ''} <a href="/?outils=1#discover">Recherche manuelle de Sellbird</a></p>`;
}

// ── Opportunités ──
async function opportunites() {
  OPPS = await api('/opps');
  const live = OPPS.filter(o => o.stage !== 'perdu'), sum = (l, f) => l.reduce((a, o) => a + f(o), 0), signed = OPPS.filter(o => o.stage === 'signe'), lost = OPPS.filter(o => o.stage === 'perdu');
  $('#main').innerHTML = head('Opportunités', 'Uniquement les besoins concrets.', btn('Exporter', 'export', {id: 'opportunites'}) + btn('Ajouter', 'opp-new', {}, 'main')) +
    `<div class="kpis"><div class="card">Prévisionnel pondéré<b>${eur(sum(live.filter(o => o.stage !== 'signe'), o => o.estimated * o.probability / 100))}</b></div><div class="card">Signé<b>${eur(sum(signed, o => o.signed))}</b></div><div class="card">Facturé<b>${eur(sum(signed, o => o.invoiced))}</b></div><div class="card">Encaissé<b>${eur(sum(signed, o => o.collected))}</b></div></div>` +
    `<div class="board">${Object.entries(M.stages).filter(([k]) => k !== 'perdu').map(([k, label]) => { const l = OPPS.filter(o => o.stage === k); return `<div class="col"><h3>${esc(label)} (${l.length})</h3>${l.map(dealCard).join('') || '<p class="muted">Aucune</p>'}</div>`; }).join('')}</div>` +
    (lost.length ? `<details style="margin-top:18px"><summary>Perdues (${lost.length})</summary><div class="board">${lost.map(dealCard).join('')}</div></details>` : '');
}
const level = m => m.economic_pct === null ? '' : tag(`Marge ${m.economic_pct.toLocaleString('fr-FR')} %`, m.level === 'ok' ? 'ok' : m.level === 'bas' ? 'warn' : 'bad');
const dealCard = o => `<button type="button" class="card deal" data-act="opp" data-id="${esc(o.id)}"><b>${esc(o.company)}</b><span>${eur(o.signed || o.estimated)} HT</span>${o.service ? `<small>${esc(o.service)}</small>` : ''}<span>${level(o.money.real || o.money.planned)}</span>${o.next_action ? `<small>${esc(o.next_action)}${o.next_on ? ', ' + esc(day(o.next_on)) : ''}</small>` : ''}</button>`;
function moneyTable(m) {
  const cols = [['Prévu', m.planned], ...(m.real ? [['Réel', m.real]] : [])], line = (label, f) => `<tr><td>${label}</td>${cols.map(c => `<td class="num">${f(c[1])}</td>`).join('')}</tr>`, pct = x => x === null ? '' : ` (${x.toLocaleString('fr-FR')} %)`;
  return `<div class="scroll"><table><tr><th></th>${cols.map(c => `<th class="num">${c[0]}</th>`).join('')}</tr>${line('Prix HT', x => eur(x.price))}${line('Coûts directs', x => eur(x.costs))}${line('Commission', x => eur(x.commission))}${line('Marge financière directe', x => `<b>${eur(x.direct)}</b>${pct(x.direct_pct)}`)}${line('Valeur de ton temps', x => eur(x.time))}${line('Marge économique', x => `<b>${eur(x.economic)}</b>${pct(x.economic_pct)}`)}</table></div>`;
}
async function openOpp(id, prospect) {
  PARTNERS = await api('/partners');
  let o = {stage: 'besoin', planned: {}, real: {}, probability: 20, next_on: '', prospect_id: prospect || ''};
  if (id) { OPPS = await api('/opps'); o = OPPS.find(x => x.id === id); if (!o) throw new Error("Cette opportunité n'existe plus."); }
  else if (prospect) { const p = (await api('/people/' + encodeURIComponent(prospect))).person; Object.assign(o, {company: p.company, contact: p.name, event: p.event}); }
  const num = (l, n, v) => input(l, n, v || '', 'text', 'inputmode="decimal"');
  const costs = (k, h) => Object.entries(M.costs).map(([c, l]) => num(l + ' €', k + '.' + c, o[k][c])).join('') + num('Ton temps (heures)', h, o[h]);
  const warn = o.money && (o.money.real || o.money.planned).level === 'alerte' ? `<p class="note">Marge économique sous ${M.config.margin_alert} % : revois le prix ou les coûts.</p>` : '';
  dlg(`<form data-form="opp" data-id="${esc(id || '')}" data-prospect="${esc(o.prospect_id)}">${closeRow(id ? esc(o.company) : 'Nouvelle opportunité')}${warn}
  ${o.project_id ? `<p class="note info" style="margin:0">Cette affaire est devenue un projet : son étape et ses paiements se gèrent là-bas. <a href="#projet/${esc(o.project_id)}" data-act="go" data-type="project" data-id="${esc(o.project_id)}">Ouvrir le projet</a></p>` : id && o.stage === 'signe' ? `<div class="note info row between" style="margin:0"><span>Affaire signée : tu peux lancer la production.</span>${btn('Convertir en projet', 'convert', {id}, 'main')}</div>` : ''}
  <div class="grid2">${input('Entreprise *', 'company', o.company, 'text', 'required')}${input('Contact', 'contact', o.contact)}${input('Événement', 'event', o.event)}${input('Type de prestation', 'service', o.service, 'text', 'list="services"')}<datalist id="services">${M.services.map(x => `<option value="${esc(x)}">`).join('')}</datalist>${o.project_id ? '' : select('Étape', 'stage', M.stages, o.stage)}${num('Probabilité (%)', 'probability', o.probability)}${num('Montant estimé HT €', 'estimated', o.estimated)}${num('Montant signé HT €', 'signed', o.signed)}${o.project_id ? '' : num('Facturé HT €', 'invoiced', o.invoiced) + num('Encaissé HT €', 'collected', o.collected)}${input('Date prévue', 'expected_on', o.expected_on, 'date')}${input('Prochaine action', 'next_action', o.next_action)}${input('Date de la prochaine action', 'next_on', o.next_on, 'date')}${input('Partenaire', 'partner', o.partner, 'text', 'list="partner-names"')}<datalist id="partner-names">${PARTNERS.map(p => `<option value="${esc(p.name)}">`).join('')}</datalist>${num('Commission (%)', 'commission_pct', o.commission_pct)}${area('Notes', 'notes', o.notes)}</div>
  ${o.money ? `<div><h3>Rentabilité</h3>${moneyTable(o.money)}${o.commission_pct ? `<p class="muted">Commission due sur l'encaissé : ${eur(o.money.commission_due)}</p>` : ''}</div>` : ''}
  <details${id ? '' : ' open'}><summary>Coûts prévus</summary><div class="grid2">${costs('planned', 'hours_planned')}</div></details><details><summary>Coûts réels, après la prestation</summary><div class="grid2">${costs('real', 'hours_real')}</div></details>
  <div><button class="btn main">Enregistrer</button></div></form>`);
}

// ── Performances ──
function weekReport(R) {
  const rows = [['Premiers emails', 'emails'], ['Relances', 'follow'], ['Appels', 'calls'], ['Réponses', 'replies'], ['Rendez-vous', 'meetings'], ['Opportunités créées', 'opps_created'], ['Signé HT', 'signed', eur]];
  return `<div class="card stack" style="margin-bottom:18px"><h2>Bilan de la semaine</h2>${R.todo.length ? `<ul>${R.todo.map(t => `<li>${esc(t)}</li>`).join('')}</ul>` : '<p>Rien en retard.</p>'}<div class="scroll"><table><tr><th></th><th class="num">Cette semaine</th><th class="num">Semaine dernière</th></tr>${rows.map(([l, k, f]) => `<tr><td>${l}</td><td class="num"><b>${(f || String)(R.this[k])}</b></td><td class="num">${(f || String)(R.last[k])}</td></tr>`).join('')}</table></div></div>`;
}
async function performances() {
  const t = M.today, y = t.slice(0, 4), monday = (() => { const d = new Date(t + 'T12:00Z'); return later(-((d.getUTCDay() + 6) % 7)); })();
  const range = {semaine: [monday, t], mois: [t.slice(0, 8) + '01', t], annee: [y + '-01-01', t]}[period];
  const [s, R] = await Promise.all([api(`/stats?start=${range[0]}&end=${range[1]}`), api('/report')]), k = (l, v) => `<div class="card">${l}<b>${v}</b></div>`;
  const goal = period === 'annee' ? s.annual_target : period === 'mois' ? s.monthly_target : 0;
  $('#main').innerHTML = head('Performances', `Du ${esc(day(range[0]))} au ${esc(day(range[1]))}`, [['semaine', 'Semaine'], ['mois', 'Mois'], ['annee', 'Année']].map(([id, l]) => btn(l, 'period', {id}, id === period ? 'main' : '')).join('') + btn("Exporter l'historique", 'export', {id: 'historique'})) + (period === 'semaine' ? weekReport(R) : '') +
    `<h3>Chiffre d'affaires HT</h3><div class="kpis">${k('Signé' + (goal ? ` / objectif ${eur(goal)}` : ''), eur(s.signed))}${k('Dont facturé', eur(s.signed_invoiced))}${k('Dont encaissé', eur(s.signed_collected))}${k('Prévisionnel pondéré', eur(s.forecast))}</div>
    <h3>Prospection</h3><div class="kpis">${k('Prospects uniques contactés', s.people)}${k('Interactions', s.interactions)}${k('Premiers emails', s.emails)}${k('Relances', s.follow)}${k('Appels', s.calls)}${k('Appels aboutis', s.reached)}${k('Réponses', s.replies)}${k('Rendez-vous', s.meetings)}${k('Opportunités créées', s.opps_created)}${k('Oppositions', s.oppositions)}</div>
    ${Object.keys(s.by_category).length ? `<div class="card scroll"><table><tr><th>Catégorie</th><th class="num">Prospects contactés</th></tr>${Object.entries(s.by_category).map(([l, n]) => `<tr><td>${esc(l)}</td><td class="num">${n}</td></tr>`).join('')}</table></div>` : ''}`;
}

// ── Modèles et réglages ──
async function modeles() {
  T = await api('/texts');
  const list = (kind, items, label) => `<div class="card"><h2>${label}</h2>${items.map(([k, l]) => `<div class="row between" style="padding:9px 0;border-top:1px solid var(--line)"><span>${esc(l)}</span>${btn('Modifier', 'text', {kind, id: k})}</div>`).join('')}</div>`;
  $('#main').innerHTML = head('Modèles et scripts', "Tes modifications s'appliquent aux prochains messages et appels.") + `<div class="grid2" style="align-items:start">${list('templates', Object.entries(T.templates).map(([k, v]) => [k, v.label]), 'Emails')}<div class="stack">${list('scripts', Object.keys(T.scripts).map(k => [k, M.categories[k]]), "Scripts d'appel")}${list('objections', [['', `${T.objections.length} réponses`]], 'Objections')}</div></div>`;
}
const LABELS = {subject: 'Objet', body: 'Message', alt_subject: "Objet quand l'événement ou le contexte manque", alt_body: "Message quand l'événement ou le contexte manque", script: 'Script (le texte entre [[ ]] disparaît si l\'événement ou le contexte manque)', arguments: 'Arguments, un par ligne', questions: 'Questions, une par ligne', goal: "Objectif de l'appel"};
function openText(kind, key) {
  if (kind === 'objections') {
    dlg(`<form data-form="objections">${closeRow('Objections')}<div class="stack">${[...T.objections, ['', '']].map(([q, a]) => `<div class="card stack">${input('Objection', 'q', q)}${area('Réponse', 'a', a, 3)}</div>`).join('')}</div><p class="muted">Vide une objection pour la supprimer.</p><div><button class="btn main">Enregistrer</button></div></form>`);
    return;
  }
  const v = T[kind][key];
  dlg(`<form data-form="text" data-kind="${esc(kind)}" data-id="${esc(key)}">${closeRow(esc(v.label || M.categories[key]))}<p class="muted">Champs remplis automatiquement : {prenom} {entreprise} {proposition} {evenement} {contexte} {site} {signature}</p>${Object.entries(v).filter(([k]) => k !== 'label').map(([k, x]) => k.includes('subject') || k === 'goal' ? input(LABELS[k], k, x) : area(LABELS[k], k, Array.isArray(x) ? x.join('\n') : x, Array.isArray(x) ? 5 : 14)).join('')}<div class="row"><button class="btn main">Enregistrer</button>${btn("Revenir au texte d'origine", 'text-reset', {kind, id: key})}</div></form>`);
}
const sendState = s => s.paused ? 'Les envois sont en pause : rien ne part.' : !s.running ? 'Le moteur d\'envoi est arrêté : rien ne part.' : s.cap ? `Jusqu'à ${plural(s.cap, 'email')} aujourd'hui, en semaine et aux heures de bureau.` : 'La boîte est encore en échauffement : les envois commenceront tout seuls.';
function mailCard(s) {
  const on = s.running && !s.paused;
  return `<section class="card stack" style="margin-bottom:18px"><div class="row between"><h2>Boîte d'envoi</h2>${on ? tag('Active', 'ok') : tag('Arrêtée', 'warn')}</div><p>${s.address ? `Tes emails partent de <b>${esc(s.address)}</b>, depuis ton serveur, même quand ton Mac est éteint. ` : ''}Seuls les emails que tu as validés partent.</p>
    <p class="muted">${esc(sendState(s))} ${s.waiting ? `${plural(s.waiting, 'email validé attend', 'emails validés attendent')}.` : ''}</p><div>${on ? btn('Mettre en pause', 'send-pause') : btn('Démarrer les envois', 'send-start', {}, 'main')}</div></section>`;
}
async function reglages() {
  const box = await api('/sending');
  const c = M.config, n = (l, k) => input(l, k, c[k], 'text', 'inputmode="decimal"'), steps = ['Premier email', 'Appel', 'Relance email', 'Appel', 'Dernière relance', 'Reprise de contact'];
  $('#main').innerHTML = head('Réglages', '') + mailCard(box) + `<form class="stack" data-form="config">
  <div class="card stack"><h2>Objectif quotidien</h2><div class="scroll"><table><tr><th>Catégorie</th><th>Nouveaux emails</th><th>Appels</th></tr>${Object.entries(M.groups).map(([g, l]) => `<tr><td>${esc(l)}</td>${[0, 1].map(i => `<td><input aria-label="${esc(l)}, ${i ? 'appels' : 'emails'}" name="quota.${g}.${i}" type="number" min="0" max="200" value="${c.quotas[g][i]}" style="max-width:100px"></td>`).join('')}</tr>`).join('')}</table></div></div>
  <div class="card stack"><h2>Délais de relance, en jours après le premier email</h2><div class="grid2">${c.sequence.map((s, i) => input(steps[i], 'step.' + i, s[0], 'number', i ? 'min="1"' : 'readonly')).join('')}</div></div>
  <div class="card stack"><h2>Signature</h2><div class="grid2">${area('Signature', 'signature', c.signature, 4)}${input('Site', 'website', c.website)}</div><p class="muted">Le logiciel ajoute tout seul, à l'envoi, d'où vient l'adresse et comment ne plus être contacté. Ta signature avec le logo est ajoutée aussi.</p></div>
  <div class="card stack"><h2>Rentabilité</h2><div class="grid2">${n('Objectif annuel HT €', 'annual_target')}${n('Objectif mensuel HT €', 'monthly_target')}${n('Marge visée (%)', 'margin_target')}${n('Alerte sous (%)', 'margin_alert')}${n('Commission apporteur (%)', 'commission_pct')}${n('Coût prestataire par jour HT €', 'provider_day_cost')}${n('Valeur de ton heure HT €', 'hourly_rate')}${n('Relance devis (jours ouvrés)', 'quote_follow_days')}</div></div>
  <div><button class="btn main">Enregistrer</button></div></form><p style="margin-top:18px"><a href="/?outils=1#settings">Réglages avancés de Sellbird</a></p>`;
}

// ── Petites fenêtres ──
const ask = (title, fields, label, data) => dlg(`<form data-form="${data.form}"${Object.entries(data).map(([k, v]) => ` data-${k}="${esc(v)}"`).join('')}>${closeRow(title)}${fields}<div><button class="btn main">${esc(label)}</button></div></form>`);
const P = id => '/people/' + encodeURIComponent(id), K = id => '/tasks/' + encodeURIComponent(id);
const done = async text => { $('#dlg').close(); toast(text); await refresh(); };
async function finishCall(id, result, more) {
  const f = $('#call-form'), r = await api(K(id) + '/call', {result, note: f.note.value, on: f.on.value, ...more});
  if ($('#dlg').open) $('#dlg').close();
  await advance(M.results[result][1] + '.');
  if (r.opp) await openOpp(r.opp);
}
const O = id => '/api/outbox/' + encodeURIComponent(id);
async function engine(path, body) {   // les commandes de Sellbird lui-même
  const r = await authFetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}), d = await r.json().catch(() => ({}));
  if (!r.ok || d.success === false) throw new Error(d.message || d.error || "Une erreur est survenue, rien n'a été changé.");
}
const ACTS = {
  approve: async d => { toast("Vérification de l'adresse…"); await api(K(d.id) + '/approve', {}); await advance('Validé. Il partira tout seul.'); },
  unapprove: async d => { await api(K(d.id) + '/unapprove', {}); toast("Retiré de la file d'envoi."); await refresh(); },
  'draft-approve': async d => { await engine(O(d.id) + '/approve'); await advance('Validé. Il partira tout seul.'); },
  'draft-reject': async d => { await engine(O(d.id) + '/reject'); await advance('Refusé, il ne partira pas.'); },
  'draft-back': async d => { await engine(O(d.id) + '/reject'); toast("Retiré : cet email ne partira pas."); await refresh(); },
  'send-pause': async () => { await engine('/api/sending/pause'); toast('Les envois sont en pause.'); await route(); },
  'send-start': async () => { await engine('/api/sending/resume'); if (!(await api('/sending')).running) await engine('/api/sellbird/start'); toast('Les envois sont démarrés.'); await route(); },
  reload: route, tab: d => { tab = d.id; current = ''; editing = false; drawToday(); }, pick: d => { current = d.id; editing = false; drawToday(); },
  sort: () => { filter = {q: '', cat: '?', status: ''}; location.hash = 'prospects'; }, close: () => $('#dlg').close(),
  copy: d => { const c = card(); return d.what === 'to' ? copy(c.person.email, 'Adresse') : d.what === 'subject' ? copy(c.subject, 'Objet') : copy(c.body, 'Message'); },
  'edit-on': () => { editing = true; drawToday(); }, 'edit-off': () => { editing = false; drawToday(); },
  regenerate: async d => { toast('Nouvelle version en préparation…'); await api(K(d.id) + '/regenerate', {}); toast('Nouvelle version prête. Relis-la avant de valider.'); await refresh(); },
  sent: async d => { const r = await api(K(d.id) + '/sent', {confirmed: true}); await advance('Noté comme envoyé.', r.log); },
  undo: async () => { const id = undoId; if (id.startsWith('todo:')) { await api('/todos/' + encodeURIComponent(id.slice(5)) + '/reopen', {}); toast('Tâche remise à faire.'); return refresh(); } await api('/undo/' + encodeURIComponent(id), {}); toast('Envoi annulé.'); await refresh(); },
  skip: async d => { await api(K(d.id) + '/skip', {}); await advance('Ignoré.'); }, done: async d => { await api(K(d.id) + '/done', {}); await advance('Fait.'); },
  postpone: d => ask('Reporter', input('Nouvelle date', 'on', later(1), 'date', `min="${M.today}" required`), 'Reporter', {form: 'postpone', id: d.id}),
  replied: d => ask('A répondu', area('Que dit la réponse ?', 'note', ''), 'Arrêter les relances', {form: 'person-act', id: d.id, act2: 'replied', text: 'Réponse notée, relances arrêtées.'}),
  bounced: d => ask('Adresse en erreur', '<p>Cette adresse ne sera plus utilisée et les relances s\'arrêtent.</p>', 'Confirmer', {form: 'person-act', id: d.id, act2: 'bounced', text: 'Adresse bloquée, relances arrêtées.'}),
  oppose: d => ask('Opposition à la prospection', '<p>Cette personne, son adresse et son numéro ne seront plus jamais sollicités. C\'est définitif.</p>' + area('Note (facultatif)', 'note', '', 2), "Enregistrer l'opposition", {form: 'person-act', id: d.id, act2: 'oppose', text: 'Opposition enregistrée.'}),
  plan: d => ask({email: 'Préparer un email', call: 'Prévoir un appel', todo: 'Ajouter une tâche'}[d.kind], (d.kind === 'todo' ? input('Tâche', 'title', '', 'text', 'required') : '') + input('Date', 'on', M.today, 'date', `min="${M.today}" required`), 'Ajouter', {form: 'plan', id: d.id, kind: d.kind}),
  result: d => {
    const c = card(), date = $('#call-form').on.value;
    if (d.result === 'meeting') return ask('Rendez-vous obtenu', input('Date et heure', 'at', '', 'datetime-local', 'required'), 'Enregistrer', {form: 'call', id: d.id, result: d.result});
    if (d.result === 'future_need' && !date) return ask('Besoin futur', input('Rappeler le', 'on', later(30), 'date', `min="${M.today}" required`), 'Enregistrer', {form: 'call', id: d.id, result: d.result});
    if (d.result === 'email_requested') return ask('E-mail demandé', input('Adresse donnée au téléphone', 'email', c.person.email, 'email', 'required'), "Préparer l'email", {form: 'call', id: d.id, result: d.result});
    if (d.result === 'opposition') return ask('Opposition à la prospection', '<p>Cette personne, son adresse et son numéro ne seront plus jamais sollicités. C\'est définitif.</p>', "Enregistrer l'opposition", {form: 'call', id: d.id, result: d.result});
    return finishCall(d.id, d.result);
  },
  event: d => openEvent(d.id), 'event-new': () => dlg(`<form data-form="event" data-id="">${closeRow('Ajouter un événement')}${eventForm({country: 'France'})}<div><button class="btn main">Ajouter</button></div></form>`),
  unlink: async d => { await api('/events/' + encodeURIComponent(d.id) + '/unlink', {company_id: d.company, role: d.role}); await openEvent(d.id); await refresh(); },
  partner: d => openPartner(d.id), 'partner-new': () => dlg(`<form data-form="partner" data-id="">${closeRow('Ajouter un partenaire')}${partnerForm({})}<div><button class="btn main">Ajouter</button></div></form>`),
  pay: d => ask('Noter un paiement', '<p>Le logiciel ne paie rien : note ici ce que tu as déjà versé.</p><div class="grid2">' + input('Montant €', 'amount', d.left, 'text', 'inputmode="decimal" required') + input('Payé le', 'on', M.today, 'date', 'required') + '</div>' + input('Note (facultatif)', 'note', ''), 'Enregistrer', {form: 'pay', id: d.id}),
  'auto-run': async () => { await api('/auto/run', {}); toast('Recherche lancée. Elle prend quelques minutes, tu peux continuer à travailler.'); await refresh(); },
  forget: d => ask('Effacer ses données', "<p>La fiche et tous les échanges avec cette personne seront effacés, sans retour possible. À utiliser quand quelqu'un demande la suppression de ses données. Si elle s'est opposée à la prospection, son adresse reste bloquée.</p>", 'Effacer définitivement', {form: 'person-act', id: d.id, act2: 'forget', text: 'Données effacées.'}),
  leave: async () => { await fetch('/deconnexion', {method: 'POST'}); location.replace('/connexion'); },
  open: d => openPerson(d.id), 'new-person': () => dlg(`<form data-form="person" data-id="">${closeRow('Ajouter un prospect')}${personForm({})}<div><button class="btn main">Ajouter</button></div></form>`),
  opp: d => openOpp(d.id), 'opp-new': d => openOpp('', d.id), period: d => { period = d.id; return performances(); },
  text: d => openText(d.kind, d.id), 'text-reset': async d => { await api('/texts', {kind: d.kind, key: d.id, value: null}); await done("Texte d'origine rétabli."); },
  export: async d => {
    const r = await authFetch(`/api/dbv/export/${d.id}.csv`);
    if (!r.ok) throw new Error("L'export a échoué.");
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob()); a.download = `ek-crm-${d.id}-${M.today}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  },
};
const FORMS = {
  'draft-edit': async (f, v) => { await engine(O(f.dataset.id) + '/edit', v); editing = false; toast('Message enregistré.'); await refresh(); },
  edit: async (f, v) => { await api(K(f.dataset.id) + '/edit', v); editing = false; toast('Message enregistré.'); await refresh(); },
  note: async (f, v) => { await api(P(f.dataset.id) + '/note', v); await openPerson(f.dataset.id); await refresh(); },
  person: async (f, v) => { await api(f.dataset.id ? P(f.dataset.id) : '/people', v); await done(f.dataset.id ? 'Fiche enregistrée.' : 'Prospect ajouté.'); },
  'person-act': async (f, v) => { await api(P(f.dataset.id) + '/' + f.dataset.act2, v); await done(f.dataset.text); },
  plan: async (f, v) => { await api(P(f.dataset.id) + '/plan', {...v, kind: f.dataset.kind}); await done('Ajouté.'); },
  postpone: async (f, v) => { await api(K(f.dataset.id) + '/postpone', v); await done('Reporté.'); },
  call: (f, v) => finishCall(f.dataset.id, f.dataset.result, v),
  opp: async (f, v) => {
    const b = {planned: {}, real: {}};
    for (const [k, x] of Object.entries(v)) { const [a, c] = k.split('.'); if (c) b[a][c] = x; else b[k] = x; }
    if (!f.dataset.id && f.dataset.prospect) b.prospect_id = f.dataset.prospect;
    const o = await api('/opps' + (f.dataset.id ? '/' + encodeURIComponent(f.dataset.id) : ''), b);
    toast('Opportunité enregistrée.'); await openOpp(o.id); await refresh();
  },
  text: async (f, v) => { const base = T[f.dataset.kind][f.dataset.id]; for (const k in v) if (Array.isArray(base[k])) v[k] = v[k].split('\n'); await api('/texts', {kind: f.dataset.kind, key: f.dataset.id, value: v}); await done('Texte enregistré.'); },
  objections: async f => { const q = [...f.querySelectorAll('[name=q]')], a = [...f.querySelectorAll('[name=a]')]; await api('/texts', {kind: 'objections', value: q.map((x, i) => [x.value, a[i].value])}); await done('Objections enregistrées.'); },
  event: async (f, v) => { const e = await api('/events' + (f.dataset.id ? '/' + encodeURIComponent(f.dataset.id) : ''), v); toast('Événement enregistré.'); await openEvent(e.id); await refresh(); },
  'event-link': async (f, v) => { await api('/events/' + encodeURIComponent(f.dataset.id) + '/link', v); await openEvent(f.dataset.id); await refresh(); },
  partner: async (f, v) => { const p = await api('/partners' + (f.dataset.id ? '/' + encodeURIComponent(f.dataset.id) : ''), v); toast('Partenaire enregistré.'); await openPartner(p.id); await refresh(); },
  pay: async (f, v) => { await api('/partners/' + encodeURIComponent(f.dataset.id) + '/paid', v); toast('Paiement noté.'); await openPartner(f.dataset.id); await refresh(); },
  'config-part': async (f, v) => { await api('/config', v); toast('Réglages enregistrés.'); await route(); },
  config: async (f, v) => {
    const b = {quotas: {}, sequence: []};
    for (const [k, x] of Object.entries(v)) { const [a, g, i] = k.split('.'); if (a === 'quota') (b.quotas[g] ||= [])[i] = x; else if (a === 'step') b.sequence[g] = x; else b[k] = x; }
    await api('/config', b); toast('Réglages enregistrés.'); await route();
  },
};
async function safely(work, el) {
  if (el && el.dataset.busy) return;
  if (el) { el.dataset.busy = '1'; if ('disabled' in el) el.disabled = true; }
  try { await work(); } catch (e) { if (!e.stale) toast(e.message); }
  finally { if (el) { delete el.dataset.busy; if ('disabled' in el) el.disabled = false; } }
}
document.addEventListener('click', e => {
  if (e.target.closest('select, input')) return;
  const el = e.target.closest('[data-act]');
  if (el && ACTS[el.dataset.act]) safely(() => ACTS[el.dataset.act](el.dataset), el);
});
document.addEventListener('submit', e => {
  const f = e.target;
  if (!f.dataset.form) return;
  e.preventDefault();
  safely(() => FORMS[f.dataset.form](f, Object.fromEntries(new FormData(f))), f.querySelector('button.main') || f);
});
document.addEventListener('input', e => { if (e.target.form && e.target.form.id === 'filters') { filter[e.target.name] = e.target.value; peopleRows(); } });
document.addEventListener('change', e => { const found = e.target.dataset.found; if (found && e.target.value) safely(async () => { await api('/companies/' + encodeURIComponent(found), {category: e.target.value}); toast('Ajoutée à tes prospects.'); await refresh(); }); const id = e.target.dataset.cat; if (id) safely(async () => { await api(P(id), {category: e.target.value}); toast('Catégorie enregistrée.'); PEOPLE = await api('/people'); peopleRows(); }); });
window.addEventListener('hashchange', route);
if (!HOTE) $('#lock-form').addEventListener('submit', e => { e.preventDefault(); if (setAuthToken($('#lock-key').value.trim())) { $('#lock').hidden = true; $('#shell').hidden = false; route(); } else toast("Cette clé n'est pas valide."); });
