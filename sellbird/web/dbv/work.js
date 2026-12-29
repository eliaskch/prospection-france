// Tableau de bord, projets, tâches, rendez-vous, recherche. Suite de app.js ; même règle : tout passe par esc().
'use strict';
let B = null, PROJECTS = [], PROJ = null, TODOS = null, MEETS = [], todoView = '', todoCat = '', projView = window.innerWidth < 820 ? 'liste' : 'kanban', projFilter = {q: '', closed: false};
const PR = id => '/projects/' + encodeURIComponent(id), TD = id => '/todos/' + encodeURIComponent(id);
const short = d => d ? new Date(d + 'T12:00').toLocaleDateString('fr-FR', {weekday: 'short', day: 'numeric', month: 'short'}) : '';
const statusName = k => (M.project_statuses.find(s => s[0] === k) || ['', k])[1];
const plural = (n, one, many) => `${n} ${n > 1 ? many || one + 's' : one}`;
const euros = (l, n, v, more) => input(l, n, v || '', 'text', `inputmode="decimal" ${more || ''}`);
const kpi = (label, value, sub, href) => `<a class="card" href="${href}">${label}<b>${value}</b><small>${sub || '&nbsp;'}</small></a>`;
const services = v => input('Type de prestation', 'service', v, 'text', 'list="services-list"') + `<datalist id="services-list">${M.services.map(x => `<option value="${esc(x)}">`).join('')}</datalist>`;

// ── Tableau de bord ──
const KIND = {payment: 'Paiement', meeting: 'Rendez-vous', task: 'Relance', opp: 'Devis', partner: 'Partenaire'};
const near = d => { const n = Math.round((new Date(d + 'T12:00') - new Date(M.today + 'T12:00')) / 864e5); return n === 0 ? "Aujourd'hui" : n === 1 ? 'Demain' : n === -1 ? 'Hier' : short(d); };
function lineRow(x) {
  const go = `data-act="go" data-type="${x.type}" data-id="${esc(x.id)}" data-kind="${esc(x.kind || '')}" data-person="${esc(x.person_id || '')}"`;
  return `<div class="line${x.late ? ' late' : ''}"><span class="when">${esc(near(x.on))}${x.at ? `<br>${esc(x.at)}` : ''}</span><div class="grow"><button type="button" class="link" ${go}>${esc(x.title)}${x.amount ? ' : ' + eur(x.amount) : ''}</button>${x.sub ? `<small>${esc(x.sub)}</small>` : ''}</div>${x.late ? tag('En retard', 'bad') : tag(KIND[x.type])}</div>`;
}
const todoLine = t => `<div class="line${t.when === 'retard' ? ' late' : ''}"><button type="button" class="tick" data-act="todo-done" data-id="${esc(t.id)}" aria-label="Terminer : ${esc(t.title)}"></button><div class="grow"><button type="button" class="link" data-act="todo" data-id="${esc(t.id)}">${esc(t.title)}</button>${t.due_on || t.project ? `<small>${esc([t.due_on ? near(t.due_on) : '', t.project].filter(Boolean).join(' · '))}</small>` : ''}</div>${t.when === 'retard' ? tag('En retard', 'bad') : t.priority === 'haute' ? tag('Urgente', 'warn') : ''}</div>`;
async function accueil() {
  B = await api('/board');
  drawBoard();
}
const block = (title, text, link, body, cls) => `<section class="card stack block ${cls || ''}"><div class="row between"><div><h2>${title}</h2><small>${text}</small></div>${link ? `<a href="#${link[1]}">${link[0]}</a>` : ''}</div>${body}</section>`;
function projectLine(p) {
  const next = p.dates[0], late = next && next.on_day < M.today;
  return `<div class="line${late ? ' late' : ''}"><div class="grow"><button type="button" class="link" data-act="go" data-type="project" data-id="${esc(p.id)}">${esc(p.name)}</button><small>${esc([p.name.includes(p.company) ? '' : p.company, statusName(p.status), p.left ? eur(p.left) + ' à encaisser' : ''].filter(Boolean).join(' · '))}</small></div><div class="next">${next ? `<b>${esc(near(next.on_day))}</b><small>${esc(next.label || M.date_kinds[next.kind])}${late ? ', en retard' : ''}</small>` : '<small>Pas de date</small>'}</div></div>`;
}
const SHOWN = 6;
let allTodos = false;
function drawBoard() {
  const b = B, date = new Date(b.day + 'T12:00').toLocaleDateString('fr-FR', {weekday: 'long', day: 'numeric', month: 'long'});
  // Les dates de projet et les tâches ont leur propre bloc, au-dessus.
  const line = b.line.filter(x => x.type !== 'date' && x.type !== 'todo');
  const espaces = HOTE?.enCours?.() ?? [];   // ceux de l'app web, que le CRM ne connaît pas
  const todos = allTodos ? b.todos : b.todos.slice(0, SHOWN), more = b.todos.length - SHOWN;
  const bar = (label, n, goal) => `<div><div class="row between"><small>${label}</small><small><b>${n} sur ${goal}</b></small></div><progress max="${goal || 1}" value="${Math.min(n, goal || 1)}" aria-label="${label}"></progress></div>`;
  $('#main').innerHTML = head(`Tableau de bord <span class="splash">${esc(b.splash)}</span>`, date[0].toUpperCase() + date.slice(1)) +
    b.to_convert.map(o => `<div class="note info row between"><span><b>${esc(o.company)}</b> a signé (${eur(o.signed)}) : lance la production.</span>${btn('Convertir en projet', 'convert', {id: o.id}, 'main')}</div>`).join('') +
    (b.reviews ? `<div class="note info row between"><span>${plural(b.reviews, "demande d'avis prête", "demandes d'avis prêtes")} à envoyer.</span><a class="btn main" href="#avis">Voir</a></div>` : '') +
    `<div class="two even">` +
    block('À faire', 'Tes tâches, la plus urgente en premier', ['Toutes les tâches', 'taches'], `<form class="add" data-form="todo-quick"><input name="title" aria-label="Nouvelle chose à faire" placeholder="Ajouter une chose à faire" maxlength="300" required><input name="due_on" type="date" aria-label="Pour le"><button class="btn main">Ajouter</button></form>${b.todos.length ? `<div class="lines">${todos.map(todoLine).join('')}</div>${more > 0 ? `<button type="button" class="link" data-act="todos-more">${allTodos ? 'Voir moins' : `Voir ${more === 1 ? 'la tâche suivante' : `les ${more} suivantes`}`}</button>` : ''}` : '<p class="muted">Rien à faire pour le moment.</p>'}`) +
    block('Projets en cours', 'Avec la prochaine date à tenir', ['Tous les projets', 'projets'], b.projects.length || espaces.length ? `<div class="lines">${b.projects.slice(0, 8).map(projectLine).join('')}${espaces.slice(0, 8).map(p => `<div class="line"><div class="grow"><a class="link" href="${esc(p.href)}" data-hote>${esc(p.titre)}</a><small>${esc(p.sous)}</small></div><div class="next"><small>Espace client</small></div></div>`).join('')}</div>${b.projects.length > 8 ? `<a href="#projets">Et ${plural(b.projects.length - 8, 'autre projet', 'autres projets')}</a>` : ''}` : `<p class="muted">Aucun projet en cours.</p><div>${btn('Nouveau projet', 'project-new')}</div>`) +
    `</div>` +
    block('Argent', 'Montants hors taxes', null, `<div class="kpis money">${kpi('Vendu ce mois', eur(b.signed_month), `Objectif : ${eur(b.monthly_target)}`, '#opportunites')}${kpi('Vendu cette année', eur(b.signed_year), `Objectif : ${eur(b.annual_target)}`, '#opportunites')}${kpi('Reçu ce mois', eur(b.collected_month), `${eur(b.collected_year)} cette année`, '#projets')}${kpi('Marge des projets', eur(b.margin_planned), b.margin_real_count ? `Réelle : ${eur(b.margin_real)} sur ${b.margin_real_count}/${b.margin_count}` : 'Ventes moins coûts prévus', '#projets')}</div>
    ${b.undated ? `<p class="note">${eur(b.undated)} encaissés n'ont pas de date : convertis ces affaires en projets pour les voir dans « Reçu ».</p>` : ''}`, 'gap') +
    `<div class="two even">` +
    block('À venir', 'Rendez-vous, paiements attendus et relances', null, line.length ? `<div class="lines">${line.slice(0, 8).map(lineRow).join('')}</div>${line.length > 8 ? `<small>Et ${plural(line.length - 8, 'autre', 'autres')} dans les 30 jours.</small>` : ''}` : '<p class="muted">Rien de prévu dans les 30 prochains jours.</p>') +
    block('Prospection', "Ton objectif du jour pour trouver des clients", ['Continuer', 'aujourdhui'], `${bar('Emails envoyés', b.done.emails, b.targets.emails)}${bar('Appels passés', b.done.calls, b.targets.calls)}${b.quotes_count ? `<p><a href="#opportunites">${plural(b.quotes_count, 'devis', 'devis')} en attente : ${eur(b.quotes)}</a></p>` : ''}`) + `</div>`;
}

// ── Projets ──
const nextText = p => p.next ? `${p.next.label || M.date_kinds[p.next.kind]} : ${short(p.next.on_day)}` : '';
const nextTag = p => p.next ? tag(nextText(p), p.next.on_day < M.today ? 'bad' : '') : '';
async function projets() { PROJECTS = await api('/projects'); drawProjects(); }
function drawProjects() {
  $('#main').innerHTML = head('Projets', plural(PROJECTS.filter(p => p.active).length, 'projet en cours', 'projets en cours'), btn('Exporter', 'export', {id: 'projets'}) + btn('Nouveau projet', 'project-new', {}, 'main')) +
    (PROJECTS.length ? `<div class="row between" style="margin-bottom:16px"><form id="project-filter" class="row" onsubmit="return false"><input type="search" name="q" aria-label="Filtrer les projets" placeholder="Filtrer" value="${esc(projFilter.q)}" style="width:220px"><label class="row" style="display:flex"><input type="checkbox" name="closed" ${projFilter.closed ? 'checked' : ''} style="width:auto"> Clôturés et annulés</label></form><div class="chips">${[['kanban', 'Kanban'], ['liste', 'Liste']].map(([k, l]) => `<button type="button" class="chip" data-act="project-view" data-id="${k}" aria-pressed="${k === projView}">${l}</button>`).join('')}</div></div><div id="projects"></div>`
      : `<div class="card empty"><h2>Aucun projet</h2><p>Une opportunité signée devient un projet en un clic. Tu peux aussi en créer un directement pour un client.</p>${btn('Nouveau projet', 'project-new', {}, 'main')}</div>`);
  if (PROJECTS.length) projectRows();
}
function projectRows() {
  const q = projFilter.q.trim().toLowerCase(), gone = s => s === 'cloture' || s === 'annule';
  const list = PROJECTS.filter(p => (projFilter.closed || !gone(p.status)) && (!q || [p.name, p.ref, p.company, p.service, p.location].join(' ').toLowerCase().includes(q)));
  if (projView === 'kanban') {
    $('#projects').innerHTML = `<div class="kan">${M.project_statuses.filter(s => projFilter.closed || !gone(s[0])).map(([k, label]) => { const l = list.filter(p => p.status === k); return `<div class="col" data-drop="${esc(k)}"><h3>${esc(label)} (${l.length})</h3>${l.map(p =>
      `<button type="button" class="card deal" draggable="true" data-act="go" data-type="project" data-id="${esc(p.id)}"><b>${esc(p.name)}</b><small>${esc(p.company)}</small><span>${p.signed ? eur(p.signed) : tag('Prix à renseigner', 'warn')}</span>${nextTag(p)}${p.open_todos ? `<small>${plural(p.open_todos, 'tâche')} à faire</small>` : ''}</button>`).join('')}</div>`; }).join('')}</div>`;
    return;
  }
  $('#projects').innerHTML = list.length ? `<div class="card scroll" style="padding:6px"><table><thead><tr><th>Projet</th><th>Client</th><th>Étape</th><th>Prochaine date</th><th class="num">Prix HT</th><th class="num">Reste à encaisser</th><th>Marge</th></tr></thead><tbody>${list.map(p =>
    `<tr data-act="go" data-type="project" data-id="${esc(p.id)}"><td><button class="link"><b>${esc(p.name)}</b></button><br><small>${esc(p.ref)}</small></td><td>${esc(p.company)}</td><td>${tag(statusName(p.status))}</td><td>${nextTag(p)}</td><td class="num">${eur(p.signed)}</td><td class="num">${eur(p.left)}</td><td>${level(p.money.real || p.money.planned)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">Aucun projet ne correspond.</p>';
}
async function projet(id) {
  PROJ = await api(PR(id));
  const p = PROJ, m = p.money, over = ['livre', 'cloture'].includes(p.status) && !m.real, waiting = p.payments.reduce((a, x) => a + x.amount, 0);
  const tick = (list, x) => `<button type="button" class="tick" data-act="list-act" data-list="${list}" data-do="toggle" data-id="${esc(x.id)}" aria-pressed="${!!x.done}" aria-label="Cocher : ${esc(x.text)}">${x.done ? '✓' : ''}</button>`;
  const remove = (list, x) => `<button type="button" class="link" data-act="list-act" data-list="${list}" data-do="remove" data-id="${esc(x.id)}"><small>Retirer</small></button>`;
  const lister = (list, title, place, fields) => `<section class="card stack"><h2>${title}</h2>${p.lists[list].length ? `<div class="lines">${p.lists[list].map(x => `<div class="line">${list === 'liens' || list === 'equipe' ? '' : tick(list, x)}<div class="grow">${list === 'liens' ? link(x.url, x.text) : esc(x.text)}${x.role ? `<small>${esc(x.role)}</small>` : ''}</div>${remove(list, x)}</div>`).join('')}</div>` : ''}<form class="add" data-form="list-add" data-list="${list}"><input name="text" aria-label="${place}" placeholder="${place}" ${list === 'liens' ? '' : 'required'}>${fields || ''}<button class="btn">Ajouter</button></form></section>`;
  $('#main').innerHTML = `<p style="margin-bottom:8px"><a href="#projets">← Tous les projets</a></p>` + head(esc(p.name), esc([p.ref, p.company, p.contact, p.service].filter(Boolean).join(' · ')), `<select aria-label="Étape du projet" data-project-status="${esc(p.id)}" style="width:auto">${M.project_statuses.map(([k, l]) => `<option value="${esc(k)}"${k === p.status ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>` + (HOTE ? HOTE.projet(p.id).map(x => `<a class="btn" href="${esc(x.href)}" data-hote>${esc(x.titre)}</a>`).join('') : '') + btn('Modifier', 'project-edit')) +
    (p.status === 'annule' ? '<p class="note" style="margin-bottom:14px">Projet annulé : son montant ne compte plus dans le chiffre d\'affaires signé.</p>' : '') + (m.planned.level === 'alerte' || m.real && m.real.level === 'alerte' ? `<p class="note" style="margin-bottom:14px">Marge économique sous ${M.config.margin_alert} % : revois le prix ou les coûts.</p>` : '') + (over ? '<p class="note" style="margin-bottom:14px">Projet livré sans coûts réels : renseigne-les pour connaître ta vraie marge.</p>' : '') +
    `<div class="two"><div class="stack">
    <section class="card stack"><div class="row between"><h2>Dates</h2>${btn('Ajouter une date', 'date-new')}</div>${p.dates.length ? `<div class="lines">${p.dates.map(d => `<div class="line${!d.done && d.on_day < M.today ? ' late' : ''}"><button type="button" class="tick" data-act="date-act" data-do="toggle" data-id="${esc(d.id)}" aria-pressed="${!!d.done}" aria-label="Terminé">${d.done ? '✓' : ''}</button><div class="grow"><button type="button" class="link" data-act="date-edit" data-id="${esc(d.id)}">${esc(d.label || M.date_kinds[d.kind])}</button><small>${esc(day(d.on_day))}${d.at_time ? ' à ' + esc(d.at_time) : ''}${d.label ? ' · ' + esc(M.date_kinds[d.kind]) : ''}</small></div>${!d.done && d.on_day < M.today ? tag('En retard', 'bad') : ''}</div>`).join('')}</div>` : '<p class="muted">Ajoute la maquette, les validations et la mise en ligne.</p>'}${p.location ? `<p><b>Adresse du site :</b> ${esc(p.location)}</p>` : ''}</section>
    <section class="card stack"><h2>Tâches</h2><form class="add" data-form="todo-quick" data-project="${esc(p.id)}"><input name="title" aria-label="Nouvelle tâche" placeholder="Ajouter une tâche" required><input name="due_on" type="date" aria-label="Pour le"><button class="btn">Ajouter</button></form>${p.todos.length ? `<div class="lines">${p.todos.map(t => t.status === 'termine' ? `<div class="line"><button type="button" class="tick" data-act="todo-reopen" data-id="${esc(t.id)}" aria-pressed="true" aria-label="Remettre à faire">✓</button><div class="grow">${esc(t.title)}</div></div>` : todoLine({...t, when: t.due_on && t.due_on < M.today ? 'retard' : ''})).join('')}</div>` : ''}</section>
    <section class="card stack"><div class="row between"><h2>Brief</h2>${btn('Modifier', 'project-edit')}</div>${p.brief ? `<p class="brief">${esc(p.brief)}</p>` : '<p class="muted">Pas encore de brief.</p>'}${p.gear ? `<div><h3>Accès et contenus</h3><p class="brief">${esc(p.gear)}</p></div>` : ''}</section>
    ${lister('livrables', 'Livrables attendus', 'Ex. : page d\'accueil, formulaire de contact')}${lister('checklist', 'Checklist', 'Ex. : accès au nom de domaine, textes reçus')}</div>
    <div class="stack"><section class="card stack"><div class="row between"><h2>Paiements</h2>${btn('Ajouter', 'payment-new')}</div><p><b style="font-size:20px">${eur(p.collected)}</b> encaissés sur ${eur(p.signed)} HT</p>${p.signed ? `<progress max="${p.signed}" value="${Math.min(p.collected, p.signed)}" aria-label="Encaissé"></progress>` : tag('Prix à renseigner', 'warn')}${p.payments.length ? `<div class="lines">${p.payments.map(x => `<div class="line"><div class="grow"><button type="button" class="link" data-act="payment-edit" data-id="${esc(x.id)}">${esc(x.label)} : ${eur(x.amount)}</button><small>${x.paid_on ? 'Encaissé le ' + esc(day(x.paid_on)) : [x.invoiced_on ? 'Facturé le ' + esc(day(x.invoiced_on)) : 'Pas encore facturé', x.due_on ? 'attendu le ' + esc(day(x.due_on)) : ''].filter(Boolean).join(', ')}</small></div>${x.paid_on ? tag('Encaissé', 'ok') : x.late ? tag('En retard', 'bad') : btn('Encaissé', 'payment-paid', {id: x.id})}</div>`).join('')}</div>` : ''}${p.signed - waiting > 0.5 ? `<p class="muted">${eur(p.signed - waiting)} sans échéance prévue.</p>` : ''}</section>
    <section class="card stack"><div class="row between"><h2>Rentabilité</h2>${btn('Coûts et temps', 'project-costs')}</div>${moneyTable(m)}<p class="muted">Marge de ce projet seulement : les charges, cotisations et impôts de l'entreprise ne sont pas déduits.</p></section>
    ${lister('equipe', 'Équipe', 'Nom', '<input name="role" aria-label="Rôle" placeholder="Rôle">')}${lister('liens', 'Documents', 'Ex. : Drive, devis, contrat', '<input name="url" aria-label="Lien" placeholder="Lien" required>')}
    <section class="card stack"><h2>Suivi</h2><form class="add" data-form="project-note"><input name="text" aria-label="Nouvelle note" placeholder="Ajouter une note" required><button class="btn">Ajouter</button></form><div class="hist">${p.log.map(x => `<div>${x.kind === 'note' ? '<b>Note</b> ' : ''}<span class="muted">${esc(day(x.at))}</span><br>${esc(x.text)}</div>`).join('')}</div>
    <details><summary>Historique commercial</summary><div class="stack" style="padding-top:8px">${p.notes ? `<p class="brief">${esc(p.notes)}</p>` : ''}${p.history.length ? history_(p.history) : ''}<div class="row">${btn("Voir l'opportunité", 'opp', {id: p.opp_id})}${p.prospect_id ? btn('Voir le contact', 'open', {id: p.prospect_id}) : ''}</div></div></details></section></div></div>`;
}
async function convert(id) {
  const [opps, events] = await Promise.all([api('/opps'), api('/events')]), o = opps.find(x => x.id === id);
  if (!o) throw new Error("Cette opportunité n'existe plus.");
  if (o.project_id) { $('#dlg').close(); location.hash = 'projet/' + o.project_id; return; }
  const e = o.event && events.find(x => x.name.toLowerCase() === o.event.toLowerCase()), on = [e && e.starts_on, o.expected_on].find(d => d && d >= M.today) || '';
  dlg(`<form data-form="project" data-opp="${esc(id)}">${closeRow('Convertir en projet')}<p>${esc(o.company)}${o.contact ? ', ' + esc(o.contact) : ''} : ${eur(o.signed)} HT. Le client, le prix, les notes et le partenaire sont repris.</p>
  <div class="grid2">${input('Nom du projet', 'name', [o.event || o.service, o.company].filter(Boolean).join(' · '), 'text', 'required')}${services(o.service)}${input('Mise en ligne prévue', 'shoot_on', on, 'date')}${input('Adresse du site', 'location', '')}${euros('Acompte demandé HT €', 'deposit', '')}${input("Acompte attendu le", 'deposit_on', '', 'date')}</div><div><button class="btn main">Créer le projet</button></div></form>`);
}
const payForm = x => `<div class="grid2">${input('Libellé', 'label', x.label, 'text', 'placeholder="Acompte, solde…"')}${euros('Montant HT €', 'amount', x.amount, 'required')}${input('Attendu le', 'due_on', x.due_on, 'date')}${input('Facturé le', 'invoiced_on', x.invoiced_on, 'date', `max="${M.today}"`)}${input('Encaissé le', 'paid_on', x.paid_on, 'date', `max="${M.today}"`)}</div>`;
const dateForm = d => `<div class="grid2">${select('Type', 'kind', M.date_kinds, d.kind || 'mise_en_ligne')}${input('Date', 'on_day', d.on_day, 'date', 'required')}${input('Heure (facultatif)', 'at_time', d.at_time, 'time')}${input('Précision (facultatif)', 'label', d.label, 'text', 'placeholder="Ex. : version 2, page d\'accueil"')}</div>`;

// ── Tâches ──
async function taches() { TODOS = await api('/todos'); drawTodos(); }
function drawTodos() {
  const views = {'': 'À traiter', retard: 'En retard', aujourdhui: "Aujourd'hui", a_venir: 'À venir', sans_date: 'Sans échéance', termine: 'Terminées'};
  const all = TODOS.items.filter(x => !todoCat || x.category === todoCat), n = k => all.filter(x => x.when === k).length;
  const row = x => x.source === 'todo' ? todoLineFull(x) : `<div class="line full${x.when === 'retard' ? ' late' : ''}"><span class="when">${esc(short(x.due_on))}</span><div class="grow"><button type="button" class="link" data-act="go" data-type="${x.source}" data-id="${esc(x.id)}" data-kind="${esc(x.kind || '')}" data-person="${esc(x.prospect_id || '')}">${esc(x.title)}</button><small>${esc(x.person)}</small></div>${tag('Commercial')}${x.source === 'task' ? (x.kind === 'todo' ? btn('Fait', 'task-done', {id: x.id}) : '') + btn('Reporter', 'postpone', {id: x.id}) : ''}</div>`;
  const group = k => { const l = all.filter(x => x.when === k); return l.length ? `<section class="card stack"><h2>${views[k]} (${l.length})</h2><div class="lines">${l.slice(0, 100).map(row).join('')}</div></section>` : ''; };
  const b = TODOS.batch, keys = todoView ? [todoView] : ['retard', 'aujourdhui', 'a_venir', 'sans_date'];
  const done_ = TODOS.done.filter(x => !todoCat || x.category === todoCat);
  const body = todoView === 'termine' ? (done_.length ? `<section class="card"><div class="lines">${done_.map(t => `<div class="line"><button type="button" class="tick" data-act="todo-reopen" data-id="${esc(t.id)}" aria-pressed="true" aria-label="Remettre à faire">✓</button><div class="grow">${esc(t.title)}</div><small>${esc(day(t.done_at))}</small></div>`).join('')}</div></section>` : '') : keys.map(group).join('');
  $('#main').innerHTML = head('Tâches', 'Les retards d\'abord, puis les échéances les plus proches.', btn('Exporter', 'export', {id: 'taches'}) + btn('Nouvelle tâche', 'todo-new', {}, 'main')) +
    `<div class="card" style="margin-bottom:14px"><form class="add" data-form="todo-quick"><input name="title" aria-label="Nouvelle tâche" placeholder="Ajouter une chose à faire" required><input name="due_on" type="date" aria-label="Pour le"><button class="btn">Ajouter</button></form></div>
    <div class="row between" style="margin-bottom:14px"><div class="chips">${Object.entries(views).map(([k, l]) => `<button type="button" class="chip" data-act="todo-view" data-id="${k}" aria-pressed="${k === todoView}">${l}${k && k !== 'termine' ? ` (${n(k)})` : ''}</button>`).join('')}</div><select aria-label="Catégorie" id="todo-cat" style="width:auto"><option value="">Toutes les catégories</option>${Object.entries(M.todo_categories).map(([k, l]) => `<option value="${k}"${k === todoCat ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select></div>` +
    (b.emails + b.calls && !todoView && (!todoCat || todoCat === 'commercial') ? `<p class="note info">Prospection du jour : ${plural(b.emails, 'nouvel email', 'nouveaux emails')} et ${plural(b.calls, 'appel')} à faire. <a href="#aujourdhui">Les traiter</a></p>` : '') +
    `<div class="stack">${body || '<div class="card empty"><h2>Rien ici</h2><p>Aucune tâche dans cette vue.</p></div>'}</div>`;
}
const todoLineFull = t => `<div class="line full${t.when === 'retard' ? ' late' : ''}"><button type="button" class="tick" data-act="todo-done" data-id="${esc(t.id)}" aria-label="Terminer : ${esc(t.title)}"></button><div class="grow"><button type="button" class="link" data-act="todo" data-id="${esc(t.id)}">${esc(t.title)}</button><small>${esc([t.due_on ? short(t.due_on) : '', t.project || t.person, t.assignee, t.status === 'en_cours' ? 'En cours' : ''].filter(Boolean).join(' · '))}</small></div>${t.priority === 'haute' ? tag('Urgente', 'warn') : ''}${t.category ? tag(M.todo_categories[t.category]) : ''}${btn('Reporter', 'todo-later', {id: t.id})}</div>`;
async function openTodo(id, project) {
  const [all, people] = await Promise.all([api('/projects'), api('/people')]);
  let t = {priority: 'normale', status: 'a_faire', project_id: project || ''};
  if (id) { t = (await api('/todos')).items.find(x => x.source === 'todo' && x.id === id); if (!t) throw new Error("Cette tâche n'existe plus."); }
  const pick = l => Object.fromEntries(l);
  dlg(`<form data-form="todo" data-id="${esc(id || '')}">${closeRow(id ? 'Modifier la tâche' : 'Nouvelle tâche')}${input('À faire *', 'title', t.title, 'text', 'required maxlength="300"')}<div class="grid2">${input('Pour le', 'due_on', t.due_on, 'date')}${select('Priorité', 'priority', M.priorities, t.priority)}${select('Projet', 'project_id', pick(all.filter(p => p.active || p.id === t.project_id).map(p => [p.id, p.name])), t.project_id, 'Aucun')}</div>
  <details${t.detail || t.category || t.assignee || t.prospect_id ? ' open' : ''}><summary>Plus d'options</summary><div class="grid2">${select('Catégorie', 'category', M.todo_categories, t.category, 'Aucune')}${select('Statut', 'status', M.todo_statuses, t.status)}${input('Confiée à', 'assignee', t.assignee)}${select('Contact', 'prospect_id', pick(people.map(p => [p.id, [p.company, p.name].filter(Boolean).join(', ')])), t.prospect_id, 'Aucun')}${area('Détails', 'detail', t.detail)}</div></details>
  <div class="row"><button class="btn main">Enregistrer</button>${id ? btn('Supprimer', 'todo-remove', {id}, 'danger') : ''}</div></form>`);
}

// ── Rendez-vous ──
async function openMeeting(id) {
  const people = id ? [] : await api('/people');
  let m = {};
  if (id) { m = (await api('/meetings')).find(x => x.id === id); if (!m) throw new Error("Ce rendez-vous n'existe plus."); }
  dlg(`<form data-form="meeting" data-id="${esc(id || '')}">${closeRow(id ? 'Rendez-vous' + (m.person ? ' : ' + esc(m.person) : '') : 'Nouveau rendez-vous')}<div class="grid2">${input('Date et heure *', 'at', (m.starts_at || '').slice(0, 16), 'datetime-local', 'required')}${id ? '' : select('Avec', 'prospect_id', Object.fromEntries(people.filter(p => p.status !== 'opposition').map(p => [p.id, [p.company, p.name].filter(Boolean).join(', ')])), '', 'Autre personne')}</div>${area('Objet ou notes', 'note', m.note, 2)}${id ? '' : "<p class=\"muted\">Avec un prospect, ses relances automatiques s'arrêtent.</p>"}<div class="row"><button class="btn main">Enregistrer</button>${id ? btn('Annuler ce rendez-vous', 'meeting-cancel', {id}, 'danger') : ''}</div></form>`);
}

// ── Réglages : étapes et tâches qui reviennent ──
const DAYS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche'];
function reglagesPlus() {
  reglages();
  const whenOptions = r => Object.fromEntries([...DAYS.map((d, i) => ['semaine.' + i, 'Chaque ' + d]), ...[1, 5, 10, 15, 20, 25, 28].concat(r.rhythm === 'mois' ? [r.day] : []).filter((d, i, a) => a.indexOf(d) === i).sort((a, b) => a - b).map(d => ['mois.' + d, `Le ${d} du mois`])]);
  const blank = {key: '', title: '', rhythm: 'semaine', day: 0, category: 'administration', on: 1};
  $('#main form').insertAdjacentHTML('afterend', `<form class="card stack" data-form="statuses" style="margin-top:14px"><h2>Étapes des projets</h2><p class="muted">Change un nom ou un ordre. Pour ajouter une étape, remplis la dernière ligne.</p><div class="lines">${[...M.project_statuses, ['', '']].map(([k, l], i) => `<div class="line" data-row="${esc(k)}"><input name="order" type="number" step="any" aria-label="Ordre" value="${i + 1}" style="width:76px"><input name="label" aria-label="Nom de l'étape" value="${esc(l)}" placeholder="Nouvelle étape" maxlength="40"></div>`).join('')}</div><div><button class="btn main">Enregistrer les étapes</button></div></form>
  <form class="card stack" data-form="routines" style="margin-top:14px"><h2>Tâches qui reviennent</h2><p class="muted">Vide un titre pour supprimer la tâche. Remplis la dernière ligne pour en ajouter une.</p>${[...M.config.routines, blank].map(r => `<div class="grid2" data-row="${esc(r.key)}">${input('Titre', 'title', r.title)}${select('Quand', 'when', whenOptions(r), r.rhythm + '.' + r.day)}${select('Catégorie', 'category', M.todo_categories, r.category)}${select('État', 'on', {1: 'Activée', 0: 'Arrêtée'}, String(r.on))}</div>`).join('')}<div><button class="btn main">Enregistrer les tâches</button></div></form>`);
}

// ── Actions ──
function go(d) {
  if ($('#dlg').open) $('#dlg').close();
  $('#find').value = '';
  if (['project', 'date', 'payment'].includes(d.type)) { location.hash = 'projet/' + d.id; return; }
  if (d.type === 'person') return openPerson(d.id);
  if (d.type === 'todo') return openTodo(d.id);
  if (d.type === 'opp') return openOpp(d.id);
  if (d.type === 'partner') return openPartner(d.id);
  if (d.type === 'event') return openEvent(d.id);
  if (d.type === 'meeting') return openMeeting(d.id);
  if (d.kind === 'todo' && d.person) return openPerson(d.person);
  tab = {call: 'calls', todo: 'todo'}[d.kind] || 'follow'; current = d.id; editing = false;
  if ($('#main').dataset.page === 'aujourdhui') return refresh();
  location.hash = 'aujourdhui';
}
const projAct = async (action, body, text) => { await api(PR(PROJ.id) + '/' + action, body); if ($('#dlg').open) $('#dlg').close(); if (text) toast(text); await refresh(); };
Object.assign(PAGES, {accueil, projets, projet, taches, reglages: reglagesPlus});
Object.assign(ACTS, {
  'todos-more': () => { allTodos = !allTodos; drawBoard(); },
  aller: d => { $('#find').value = ''; HOTE.aller(d.id); },
  go, convert: d => convert(d.id),
  'project-view': d => { projView = d.id; drawProjects(); },
  'project-new': () => dlg(`<form data-form="project">${closeRow('Nouveau projet')}<p class="muted">Pour une affaire déjà suivie dans Opportunités, passe-la en « Signé » et convertis-la : tu n'auras rien à ressaisir.</p><div class="grid2">${input('Nom du projet *', 'name', '', 'text', 'required')}${input('Client *', 'company', '', 'text', 'required')}${euros('Prix vendu HT €', 'signed', '')}${services('')}${input('Mise en ligne prévue', 'shoot_on', '', 'date')}${input('Adresse du site', 'location', '')}</div><details><summary>Plus d'options</summary><div class="grid2">${input('Interlocuteur', 'contact', '')}${euros('Acompte demandé HT €', 'deposit', '')}${input('Acompte attendu le', 'deposit_on', '', 'date')}${area('Brief', 'brief', '')}</div></details><div><button class="btn main">Créer le projet</button></div></form>`),
  'project-edit': async () => { PARTNERS = await api('/partners'); const p = PROJ; dlg(`<form data-form="project-save">${closeRow('Modifier le projet')}<div class="grid2">${input('Nom *', 'name', p.name, 'text', 'required')}${input('Client *', 'company', p.company, 'text', 'required')}${input('Interlocuteur', 'contact', p.contact)}${services(p.service)}${euros('Prix vendu HT €', 'signed', p.signed)}${input('Événement', 'event', p.event)}${input('Adresse du site', 'location', p.location)}${input("Apporteur d'affaires", 'partner', p.partner, 'text', 'list="partner-list"')}<datalist id="partner-list">${PARTNERS.map(x => `<option value="${esc(x.name)}">`).join('')}</datalist>${euros('Commission (%)', 'commission_pct', p.commission_pct)}${area('Brief', 'brief', p.brief, 7)}${area('Accès et contenus à réunir', 'gear', p.gear, 3)}</div><div><button class="btn main">Enregistrer</button></div></form>`); },
  'project-costs': () => { const p = PROJ, f = (k, h) => Object.entries(M.costs).map(([c, l]) => euros(l + ' €', k + '.' + c, p[k][c])).join('') + euros('Ton temps (heures)', h, p[h]); dlg(`<form data-form="project-save">${closeRow('Coûts et temps')}<h3>Prévu</h3><div class="grid2">${f('planned', 'hours_planned')}</div><h3>Réel, à compléter au fil du projet</h3><div class="grid2">${f('real', 'hours_real')}</div><p class="muted">Ton heure est comptée ${eur(M.config.hourly_rate)}, modifiable dans Réglages.</p><div><button class="btn main">Enregistrer</button></div></form>`); },
  'date-new': () => dlg(`<form data-form="date">${closeRow('Ajouter une date')}${dateForm({})}<div><button class="btn main">Ajouter</button></div></form>`),
  'date-edit': d => dlg(`<form data-form="date" data-id="${esc(d.id)}">${closeRow('Modifier la date')}${dateForm(PROJ.dates.find(x => x.id === d.id))}<div class="row"><button class="btn main">Enregistrer</button>${btn('Supprimer', 'date-act', {id: d.id, do: 'remove'}, 'danger')}</div></form>`),
  'date-act': d => projAct('date-act', {id: d.id, do: d.do}, d.do === 'remove' ? 'Date supprimée.' : ''),
  'payment-new': () => { const rest = PROJ.signed - PROJ.payments.reduce((a, x) => a + x.amount, 0); dlg(`<form data-form="payment">${closeRow('Ajouter une échéance')}${PROJ.signed ? '' : '<p class="note">Renseigne d\'abord le prix vendu avec « Modifier ».</p>'}${payForm({amount: rest > 0 ? Math.round(rest * 100) / 100 : '', label: PROJ.payments.length ? 'Solde' : 'Acompte'})}<div><button class="btn main">Ajouter</button></div></form>`); },
  'payment-edit': d => dlg(`<form data-form="payment" data-id="${esc(d.id)}">${closeRow('Échéance de paiement')}${payForm(PROJ.payments.find(x => x.id === d.id))}<div class="row"><button class="btn main">Enregistrer</button>${btn('Supprimer', 'payment-remove', {id: d.id}, 'danger')}</div></form>`),
  'payment-paid': d => { const x = PROJ.payments.find(y => y.id === d.id); return ask('Noter un encaissement', `<p>${esc(x.label)} : ${eur(x.amount)} HT</p>` + input('Encaissé le', 'paid_on', M.today, 'date', `max="${M.today}" required`), 'Enregistrer', {form: 'payment', id: d.id}); },
  'payment-remove': d => projAct('payment-remove', {id: d.id}, 'Échéance supprimée.'),
  'list-act': d => projAct('list', {list: d.list, do: d.do, id: d.id}),
  todo: d => openTodo(d.id), 'todo-new': () => openTodo('', $('#main').dataset.page === 'projet' && PROJ ? PROJ.id : ''), 'todo-view': d => { todoView = d.id; drawTodos(); },
  'todo-done': async d => { await api(TD(d.id) + '/done', {}); toast('Fait.', 'todo:' + d.id); await refresh(); }, 'todo-reopen': async d => { await api(TD(d.id) + '/reopen', {}); await refresh(); },
  'todo-remove': async d => { await api(TD(d.id) + '/remove', {}); await done('Tâche supprimée.'); },
  'todo-later': d => ask('Reporter', input('Nouvelle date', 'on', later(1), 'date', `min="${M.today}" required`), 'Reporter', {form: 'todo-later', id: d.id}),
  'task-done': async d => { await api(K(d.id) + '/done', {}); toast('Fait.'); await refresh(); },
  'meeting-new': () => openMeeting(''), 'meeting-cancel': async d => { await api('/meetings/' + encodeURIComponent(d.id) + '/cancel', {}); await done('Rendez-vous annulé.'); },
});
const nested = v => { const b = {}; for (const [k, x] of Object.entries(v)) { const [a, c] = k.split('.'); if (c) (b[a] ||= {})[c] = x; else b[k] = x; } return b; };
Object.assign(FORMS, {
  project: async (f, v) => { const p = await api('/projects', f.dataset.opp ? {...v, opp_id: f.dataset.opp} : v); $('#dlg').close(); toast('Projet créé.'); location.hash = 'projet/' + p.id; },
  'project-save': async (f, v) => { await api(PR(PROJ.id), nested(v)); await done('Projet enregistré.'); },
  'project-note': (f, v) => projAct('note', v), 'list-add': (f, v) => projAct('list', {...v, list: f.dataset.list, do: 'add'}),
  date: (f, v) => projAct('date', {...v, id: f.dataset.id || ''}, 'Date enregistrée.'),
  payment: (f, v) => projAct('payment', {...(PROJ.payments.find(x => x.id === f.dataset.id) || {}), ...v}, 'Paiement enregistré.'),
  todo: async (f, v) => { await api(f.dataset.id ? TD(f.dataset.id) : '/todos', v); await done('Tâche enregistrée.'); },
  'todo-quick': async (f, v) => { await api('/todos', {...v, project_id: f.dataset.project || ''}); allTodos = true; toast('Ajouté.'); await refresh(); const i = $('form[data-form="todo-quick"] input'); if (i) i.focus(); },
  'todo-later': async (f, v) => { await api(TD(f.dataset.id) + '/postpone', v); await done('Reporté.'); },
  meeting: async (f, v) => { await api('/meetings' + (f.dataset.id ? '/' + encodeURIComponent(f.dataset.id) : ''), v); await done('Rendez-vous enregistré.'); },
  statuses: async f => { const rows = [...f.querySelectorAll('[data-row]')].map(r => [parseFloat(r.querySelector('[name=order]').value) || 99, r.dataset.row, r.querySelector('[name=label]').value]).sort((a, b) => a[0] - b[0]); await api('/config', {project_statuses: rows.filter(r => r[1] || r[2].trim()).map(r => [r[1], r[2]])}); toast('Étapes enregistrées.'); await route(); },
  routines: async f => { await api('/config', {routines: [...f.querySelectorAll('[data-row]')].map(r => { const g = n => r.querySelector(`[name=${n}]`).value, [rhythm, n] = g('when').split('.'); return {key: r.dataset.row, title: g('title'), rhythm, day: n, category: g('category'), on: g('on')}; })}); toast('Tâches enregistrées.'); await route(); },
});
document.addEventListener('change', e => {
  const t = e.target;
  if (t.dataset.projectStatus) safely(async () => { try { await api(PR(t.dataset.projectStatus), {status: t.value}); toast('Étape changée.'); } finally { await refresh(); } });
  if (t.id === 'todo-cat') { todoCat = t.value; drawTodos(); }
  if (t.form && t.form.id === 'project-filter' && t.name === 'closed') { projFilter.closed = t.checked; projectRows(); }
});
document.addEventListener('input', e => { if (e.target.form && e.target.form.id === 'project-filter' && e.target.name === 'q') { projFilter.q = e.target.value; projectRows(); } });

// Glisser un projet d'une étape à l'autre. Au téléphone, l'étape se change dans le projet.
let dragged = '';
document.addEventListener('dragstart', e => { const c = e.target.closest && e.target.closest('.kan .deal'); if (c) { dragged = c.dataset.id; e.dataTransfer.setData('text/plain', dragged); } });
document.addEventListener('dragend', () => { dragged = ''; document.querySelectorAll('.over').forEach(x => x.classList.remove('over')); });
document.addEventListener('dragover', e => { const c = dragged && e.target.closest('[data-drop]'); document.querySelectorAll('.over').forEach(x => x !== c && x.classList.remove('over')); if (c) { e.preventDefault(); c.classList.add('over'); } });
document.addEventListener('drop', e => { const c = dragged && e.target.closest('[data-drop]'); if (!c) return; e.preventDefault(); const id = dragged; safely(async () => { await api(PR(id), {status: c.dataset.drop}); toast('Étape : ' + statusName(c.dataset.drop) + '.'); await refresh(); }); });

// Recherche partout
const FOUND_AS = {project: 'Projet', person: 'Contact', todo: 'Tâche', opp: 'Opportunité', partner: 'Partenaire', event: 'Événement'};
let findTimer, findTurn = 0;
const closeFind = () => { $('#found').hidden = true; };
$('#find').addEventListener('input', () => {
  clearTimeout(findTimer);
  const q = $('#find').value.trim(), turn = ++findTurn;
  if (q.length < 2) return closeFind();
  findTimer = setTimeout(() => safely(async () => {
    const list = await api('/search', {q}), autres = HOTE ? HOTE.chercher(q) : [];
    if (turn !== findTurn) return;   // une frappe plus récente a pris la suite
    $('#found').innerHTML = autres.map(x => `<button type="button" data-act="aller" data-id="${esc(x.href)}">${esc(x.titre)}<small>${esc(x.sous)}</small></button>`).join('') + (list.map(x => `<button type="button" data-act="go" data-type="${x.type}" data-id="${esc(x.id)}">${esc(x.title)}<small>${FOUND_AS[x.type]}${x.sub ? ' · ' + esc(x.sub) : ''}</small></button>`).join('') || (autres.length ? '' : '<p class="muted">Aucun résultat.</p>'));
    $('#found').hidden = false;
  }), 220);
});
$('#find').addEventListener('keydown', e => { if (e.key === 'Escape') { closeFind(); $('#find').blur(); } if (e.key === 'Enter') { const b = $('#found button'); if (b && !$('#found').hidden) b.click(); } });
document.addEventListener('click', e => {
  if (!e.target.closest('.find') || e.target.closest('#found button')) closeFind();
  if (!e.target.closest('#create summary')) $('#create').open = false;
});

// En direct : ce qu'un assistant enregistre apparaît tout seul. Jamais pendant une saisie, pour ne rien effacer.
let mark = null, pulsing = false;
const typing = () => $('#dlg').open || editing || ($('#main').contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName))
  || [...document.querySelectorAll('#main input, #main textarea')].some(i => i.type === 'checkbox' ? i.checked !== i.defaultChecked : i.value !== i.defaultValue);
async function pulse() {
  if (pulsing || document.hidden || !HOTE && $('#shell').hidden) return;
  pulsing = true;
  try {
    const now = (await api('/pulse')).mark;
    if (mark === null) mark = now;
    if (now !== mark && !typing()) { mark = now; M = await api('/meta'); if (!typing()) await refresh(); }
  } catch { /* coupure passagère : on réessaie au prochain passage */ } finally { pulsing = false; }
}
setInterval(pulse, 4000);
document.addEventListener('visibilitychange', pulse);
route();
