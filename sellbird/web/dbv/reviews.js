// Demandes d'avis après un projet livré, et notifications du téléphone. Avant work.js, qui ouvre la première page. Même règle : tout passe par esc().
'use strict';
let RV = null;
const RVP = id => '/reviews/' + encodeURIComponent(id);
const TONE = {tu: 'Tu', vous: 'Vous'};
const canPush = () => window.DBV_ONLINE && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
const onPhone = async () => { const r = canPush() && await navigator.serviceWorker.getRegistration('/static/dbv/'); return r ? r.pushManager.getSubscription() : null; };
function waLink(phone, text) {
  let n = (phone || '').replace(/[^\d+]/g, '');
  n = n.startsWith('+') ? n.slice(1) : n.startsWith('00') ? n.slice(2) : /^0\d{9}$/.test(n) ? '33' + n.slice(1) : n;
  return `https://wa.me/${n.replace(/\D/g, '')}?text=${encodeURIComponent(text)}`;
}
const mailLink = (to, text, tone) => `mailto:${encodeURIComponent(to || '')}?subject=${encodeURIComponent(`${tone === 'tu' ? 'Ton' : 'Votre'} avis sur EK Development`)}&body=${encodeURIComponent(text)}`;
const reviewForm = r => `<div class="grid2">${input('Client', 'name', r.name || '', 'text', 'required')}${input('Me le rappeler le', 'due_on', r.due_on || M.today, 'date', 'required')}${input('Numéro WhatsApp (facultatif)', 'phone', r.phone || '', 'tel')}${input('Email (facultatif)', 'email', r.email || '', 'email')}</div>`;

async function avis() {
  RV = await api('/reviews');
  const c = M.config, sub = await onPhone().catch(() => null);
  const line = r => `<div class="line"><div class="grow"><button type="button" class="link" data-act="review" data-id="${esc(r.id)}">${esc(r.name)}</button><small>${esc([r.project, r.due ? 'À envoyer maintenant' : 'Le ' + short(r.due_on)].filter(Boolean).join(' · '))}</small></div>${r.tone ? tag(TONE[r.tone]) : tag('Tu ou vous ?', 'warn')}</div>`;
  const due = RV.items.filter(r => r.due), next = RV.items.filter(r => !r.due);
  const phone = !window.DBV_ONLINE ? '' : `<section class="card stack"><h2>Notification sur ton téléphone</h2>${sub ? `<p>Activée sur cet appareil.</p><div class="row">${btn('Faire un essai', 'push-test')}${btn('Désactiver', 'push-off')}</div>`
    : canPush() ? `<p>Tu reçois un signal quand un message est prêt à envoyer.</p><div>${btn('Activer sur cet appareil', 'push-on', {}, 'main')}</div>`
    : '<p>Sur iPhone : ouvre cette page dans Safari, touche Partager, puis « Sur l\'écran d\'accueil ». Ouvre ensuite EK CRM depuis ton écran d\'accueil et reviens ici.</p>'}</section>`;
  $('#main').innerHTML = head("Demandes d'avis", 'Le message est prêt, tu relis et tu envoies', btn('Ajouter un client', 'review-new', {}, 'main')) + `<div class="stack">` +
    (due.length ? `<section class="card stack"><h2>À envoyer (${due.length})</h2><div class="lines">${due.map(line).join('')}</div></section>` : '') +
    (next.length ? `<section class="card stack"><h2>Plus tard (${next.length})</h2><div class="lines">${next.map(line).join('')}</div></section>` : '') +
    (RV.items.length ? '' : '<div class="card empty"><h2>Rien à envoyer</h2><p>Quand un projet passe à « Livré », la demande d\'avis apparaît ici.</p></div>') + phone +
    (RV.sent.length ? `<details class="card"><summary>Déjà envoyées (${RV.sent.length})</summary><div class="lines">${RV.sent.map(r => `<div class="line"><div class="grow">${esc(r.name)}<small>${esc(day(r.sent_on))}</small></div>${btn('Remettre', 'review-act', {id: r.id, do: 'reopen'})}</div>`).join('')}</div></details>` : '') +
    `<details class="card"><summary>Mes messages et le délai</summary><form class="stack" data-form="config-part" style="padding-top:12px"><div class="grid2">${select('Après chaque projet livré', 'review_on', {1: 'Préparer une demande', 0: 'Ne rien préparer'}, String(c.review_on))}${input('Jours après la livraison', 'review_days', c.review_days, 'number', 'min="0" max="60"')}</div>${area('Message avec « tu »', 'review_tu', c.review_tu, 12)}${area('Message avec « vous »', 'review_vous', c.review_vous, 12)}<div><button class="btn main">Enregistrer</button></div></form></details></div>`;
}
function openReview(id) {
  const r = RV.items.find(x => x.id === id);
  if (!r) return;
  const chips = `<div class="chips">${['tu', 'vous'].map(t => `<button type="button" class="chip" data-act="review-tone" data-id="${esc(id)}" data-tone="${t}" aria-pressed="${r.tone === t}">${TONE[t]}</button>`).join('')}</div>`;
  dlg(`<div class="stack" style="padding:24px">${closeRow(r.name)}${r.project ? `<p class="muted">${esc(r.project)}</p>` : ''}<div><h3>Tu lui dis « tu » ou « vous » ?</h3>${chips}</div>` +
    (r.tone ? `${area('Message', 'review-text', RV.texts[r.tone], 13)}<div class="row"><button type="button" class="btn main" data-act="review-open" data-id="${esc(id)}" data-to="wa">Ouvrir WhatsApp</button>${btn('Ouvrir un email', 'review-open', {id, to: 'mail'})}${btn('Copier', 'review-open', {id, to: 'copy'})}</div>
    <p class="muted">${r.phone ? '' : 'Sans numéro, WhatsApp te demande à qui l\'envoyer. '}Une fois le message parti, touche « C\'est envoyé ».</p>` : '') +
    `<div class="row">${r.tone ? btn("C'est envoyé", 'review-act', {id, do: 'sent'}) : ''}${btn('Modifier', 'review-edit', {id})}${btn('Ne pas demander', 'review-act', {id, do: 'drop'})}</div></div>`);
}
PAGES.avis = avis;
Object.assign(ACTS, {
  review: d => openReview(d.id),
  'review-tone': async d => { await api(RVP(d.id), {tone: d.tone}); RV.items.find(x => x.id === d.id).tone = d.tone; openReview(d.id); await refresh(); },
  'review-open': d => {
    const r = RV.items.find(x => x.id === d.id), text = $('#dlg [name=review-text]').value;
    if (d.to === 'copy') return copy(text, 'Message');
    window.open(d.to === 'wa' ? waLink(r.phone, text) : mailLink(r.email, text, r.tone), '_blank', 'noopener');
  },
  'review-act': async d => { await api(RVP(d.id) + '/' + d.do, {}); if ($('#dlg').open) $('#dlg').close(); toast({sent: 'Noté comme envoyé.', drop: 'Retiré de la liste.', reopen: 'Remis dans la liste.'}[d.do]); await refresh(); },
  'review-new': () => ask('Ajouter un client', reviewForm({}), 'Ajouter', {form: 'review', id: ''}),
  'review-edit': d => ask('Modifier', reviewForm(RV.items.find(x => x.id === d.id)), 'Enregistrer', {form: 'review', id: d.id}),
  'push-on': async () => {
    if (await Notification.requestPermission() !== 'granted') throw new Error('Les notifications sont refusées. Autorise-les dans les réglages de ton téléphone.');
    const raw = atob((await api('/push')).key.replace(/-/g, '+').replace(/_/g, '/'));
    const reg = await navigator.serviceWorker.register('/static/dbv/sw.js');
    for (let i = 0; i < 50 && !reg.active; i++) await new Promise(r => setTimeout(r, 100));
    const sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, c => c.charCodeAt(0))});
    try { await api('/push/on', {endpoint: sub.endpoint}); } catch (e) { await sub.unsubscribe(); throw e; }
    toast('Notifications activées.'); await refresh();
  },
  'push-off': async () => { const sub = await onPhone(); if (sub) { await api('/push/off', {endpoint: sub.endpoint}); await sub.unsubscribe(); } toast('Notifications désactivées.'); await refresh(); },
  'push-test': async () => { const n = (await api('/push/test', {})).sent; toast(n ? 'Essai envoyé, regarde ton téléphone.' : "L'essai n'est pas parti. Désactive puis réactive."); },
});
FORMS.review = async (f, v) => { await api(f.dataset.id ? RVP(f.dataset.id) : '/reviews', v); await done(f.dataset.id ? 'Enregistré.' : 'Client ajouté.'); };
