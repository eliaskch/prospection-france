// Le micro. Le navigateur écrit ce que tu dis, le serveur en fait des actions (dbvision/voice.py).
'use strict';
(() => {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition, box = $('#voice'), field = $('#voice-text'), out = $('#voice-out');
  let rec = null, listening = false, kept = '', timer = 0, sending = false, asked = '';
  const state = t => { $('#voice-state').textContent = t; };
  const drop = () => { clearTimeout(timer); listening = false; const r = rec; rec = null; $('#mic').classList.remove('on'); if (r) { r.onresult = r.onend = r.onerror = null; try { r.abort(); } catch { /* déjà arrêté */ } } $('#voice-again').hidden = false; };
  const write = t => { state(t); field.focus(); };
  function start() {
    if (sending) return;
    drop(); box.hidden = false; out.innerHTML = ''; field.value = '';
    if (!Speech) return write('Dicte avec Whisper ou écris ta demande');
    listening = true; kept = ''; $('#mic').classList.add('on'); $('#voice-again').hidden = true;
    state("Je t'écoute. Clique sur le micro quand tu as fini"); hear(0);
  }
  // Le navigateur coupe l'écoute après un silence : on la relance, seul ton clic l'arrête.
  function hear(fails) {
    const r = rec = new Speech(), at = Date.now();
    r.lang = 'fr-FR'; r.continuous = true; r.interimResults = true;
    r.onresult = e => {
      field.value = [kept, ...[...e.results].map(x => x[0].transcript.trim())].filter(Boolean).join(' '); field.scrollTop = field.scrollHeight;
    };
    r.onerror = e => {
      if (e.error === 'no-speech' || e.error === 'aborted') return;
      drop(); write(e.error === 'not-allowed' || e.error === 'service-not-allowed' ? 'Autorise le micro dans ton navigateur, ou écris ici' : "L'écoute ne marche pas ici : dicte avec Whisper ou écris");
    };
    r.onend = () => {
      if (rec !== r || !listening) return;
      kept = field.value.trim();
      const quick = Date.now() - at < 700 ? fails + 1 : 0;
      if (quick > 5) { drop(); return write("L'écoute s'est coupée : envoie, ou reprends avec « Parler »"); }
      timer = setTimeout(() => hear(quick), 150);
    };
    try { r.start(); } catch { drop(); write('Écris ta demande ici'); }
  }
  async function send() {
    const said = field.value.trim();
    if (sending || !said) return;
    drop(); sending = true; $('#mic').classList.add('work'); $('#voice-send').disabled = $('#voice-again').disabled = true; out.innerHTML = ''; state('Je m’en occupe…');
    try {
      const r = await api('/mic', {text: asked ? `${asked}\nPrécision d'Elias : ${said}` : said});
      asked = r.question ? (asked ? asked + '\n' + said : said) + '\nQuestion posée : ' + r.question : '';
      if (asked.length > 4000) asked = '';
      out.innerHTML = r.done.map(x => `<p class="ok">${esc(x)}</p>`).join('') + (r.question || r.answer ? `<p>${esc(r.question || r.answer)}</p>` : '') + (r.undo ? `<div class="row">${btn('Annuler', 'voice-undo', {id: r.undo})}${r.project ? btn('Ouvrir le projet', 'go', {type: 'project', id: r.project}) : ''}</div>` : '');
      state(r.question ? 'Une précision' : r.done.length ? "C'est fait" : 'Réponse'); field.value = '';
      if (r.page) location.hash = r.page; else if (r.done.length && !typing()) await refresh();
    } catch (e) { state('Rien n’a été enregistré'); out.innerHTML = `<p class="note">${esc(e.message)}</p>`; }
    finally { sending = false; $('#mic').classList.remove('work'); $('#voice-send').disabled = $('#voice-again').disabled = false; }
  }
  ACTS['voice-undo'] = async d => { await api('/mic/undo', {id: d.id}); out.innerHTML = ''; state('Annulé : tout est comme avant'); if ($('#main').dataset.page === 'projet') location.hash = 'projets'; else await refresh(); };
  $('#mic').addEventListener('click', () => listening ? (field.value.trim() ? send() : (drop(), state('Écoute arrêtée'))) : start());
  $('#voice-again').addEventListener('click', start);
  $('#voice-send').addEventListener('click', send);
  $('#voice-close').addEventListener('click', () => { drop(); asked = ''; box.hidden = true; });
  field.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
  field.addEventListener('pointerdown', () => { if (listening) { drop(); state('Corrige puis envoie'); } });
})();
