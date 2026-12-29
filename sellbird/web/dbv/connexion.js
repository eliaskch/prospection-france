// Connexion par clé d'accès. Le code d'ajout arrive après le # : il n'est jamais écrit dans un journal.
'use strict';
const $ = id => document.getElementById(id);
const code = new URLSearchParams(location.hash.slice(1)).get('code');
if (location.hash) history.replaceState(null, '', location.pathname);
const bytes = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
const text = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || 'Une erreur est survenue. Réessaie.');
  return d;
}
const pack = (c, fields) => ({id: c.id, rawId: text(c.rawId), type: c.type, clientExtensionResults: {}, response: Object.fromEntries(fields.filter(f => c.response[f]).map(f => [f, text(c.response[f])]))});
async function login() {
  const o = await post('/connexion/options');
  const c = await navigator.credentials.get({publicKey: {...o, challenge: bytes(o.challenge), allowCredentials: []}});
  await post('/connexion/verifier', pack(c, ['clientDataJSON', 'authenticatorData', 'signature', 'userHandle']));
}
async function enroll() {
  const o = await post('/connexion/ajout/options', {code});
  const c = await navigator.credentials.create({publicKey: {...o, challenge: bytes(o.challenge), user: {...o.user, id: bytes(o.user.id)}, excludeCredentials: []}});
  await post('/connexion/ajout', {code, credential: pack(c, ['clientDataJSON', 'attestationObject'])});
}
if (code) { $('title').textContent = 'Protège ton accès'; $('text').textContent = 'Un seul geste : crée ta clé avec Touch ID ou Face ID. Elle remplace le mot de passe.'; $('go').textContent = 'Créer ma clé'; }
$('go').addEventListener('click', async () => {
  $('go').disabled = true; $('error').hidden = true;
  try { await (code ? enroll() : login()); location.replace('/'); }
  catch (e) { $('error').textContent = e.name === 'NotAllowedError' ? 'Annulé ou aucune clé trouvée sur cet appareil. Réessaie.' : e.message; $('error').hidden = false; $('go').disabled = false; }
});
