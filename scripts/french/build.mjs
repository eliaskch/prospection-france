// Writes the French dashboard from the English one plus fr.json. English stays the
// source: a text with no translation (after a Sellbird update) simply stays in English.
import fs from 'fs'; import * as acorn from 'acorn'; import * as walk from 'acorn-walk'; import {pieces} from './seg.mjs';
const [web,out]=process.argv.slice(2); const fr=JSON.parse(fs.readFileSync('fr.json')); const miss=new Set();
const js=new Set(JSON.parse(fs.readFileSync('js.json')).map(r=>r.k));
const X=JSON.parse(fs.readFileSync('lit.json')); const own=(o,k)=>Object.hasOwn(o,k)?o[k]:undefined;
const ph=s=>(s.match(/\{\d\}|&\w+;|<[^>]*>/g)||[]).sort().join();
const T=s=>{const k=s.trim(); const v=fr[k]; if(v===undefined)return s; if(v===k||/[\w$]\('|'\)|=\s*'/.test(k))return s; const nq=k.split('"').length-1; if(/[<>"\\]/.test(v)||/[<>\\]/.test(k)||(nq&&(nq%2||/=\s*"/.test(k)||!/ /.test(k)))||(s.match(/\{\d\}/g)||[]).join()!==(v.match(/\{\d\}/g)||[]).sort().join())return miss.add(k),s; const a=s.length-s.trimStart().length,b=s.length-s.trimEnd().length; return s.slice(0,a)+v.replace(/'/g,'’')+(b?s.slice(-b):'')};
const tr=k=>pieces(k).map(p=>p.t?T(p.s):p.s).join('');
let src=fs.readFileSync(web+'/app.js','utf8'); const ast=acorn.parse(src,{ecmaVersion:'latest'}); const ed=[];
walk.ancestor(ast,{Literal(n,a){ if(typeof n.value!=='string')return; const p=a[a.length-2]; const plu=p.type==='CallExpression'&&/^(plural|nWord|n)$/.test(p.callee.name)&&p.arguments[0]!==n&&own(X.plu,n.value); if(!plu&&!js.has(n.value))return;
  if(p.type==='MemberExpression'||(p.type==='Property'&&p.key===n)||(p.type==='BinaryExpression'&&/==/.test(p.operator))||p.type==='SwitchCase')return;
  if(p.type==='CallExpression'&&p.callee.property&&/^(querySelector|querySelectorAll|getElementById|closest|matches|addEventListener|getItem|setItem|toggle|add|remove|contains|includes|indexOf|startsWith|endsWith|split|test|replace)$/.test(p.callee.property.name)&&p.arguments[0]===n)return;
  const v=plu||own(X.lit,n.value)||tr(n.value); if(v!==n.value)ed.push([n.start,n.end,"'"+v.replace(/\\/g,'\\\\').replace(/'/g,"\\'").replace(/\n/g,'\\n')+"'"])},
 TemplateElement(n){ if(!js.has(n.value.cooked))return; const v=tr(n.value.cooked); if(v!==n.value.cooked)ed.push([n.start,n.end,v.replace(/\\/g,'\\\\').replace(/`/g,'\\`').replace(/\$\{/g,'\\${')])}});
ed.sort((a,b)=>b[0]-a[0]); for(const [s,e,v] of ed)src=src.slice(0,s)+v+src.slice(e);
for(const [x,y] of [["(pending === 1 ? 'is' : 'are') +","(pending === 1 ? 'est' : 'sont') +"],["' and $1'","' et $1'"]])src=src.split(x).join(y); 
for(const [x,y] of JSON.parse(fs.readFileSync('fix.json'))){ if(!src.includes(x))console.log('ABSENT',x); src=src.split(x).join(y); }
src=src.replace(/\? 'y' : 'ies'/g,"? '' : 's'");
src=src.replace(/'en-US'/g,"'fr-FR'").replace(/(toLocale\w*String)\((undefined)?(?=[,)])/g,"$1('fr-FR'");
const a1='    return await r.json();\n  } catch {\n    return null;', a2='{success: false, ...body} : null;';
for(const x of [a1,a2])if(src.split(x).length!==2)throw Error('api() changed: '+x);
src=src.replace(a1,a1.replace('await r.json()','frServer(await r.json())')).replace(a2,'frServer({success: false, ...body}) : null;');
src='// Made by scripts/build_french.mjs from app.js. Do not edit: run the script again.\n'+src+`
// Messages the server writes in English, put in French as they arrive. Words people
// wrote (emails, names, notes) are left alone.
const _fr = ${fs.readFileSync('server.json','utf8')};
const _frSkip = new Set(['body', 'subject', 'text', 'html', 'reply', 'snippet', 'quote', 'notes', 'name', 'first_name', 'last_name', 'company', 'company_name', 'title_raw', 'email', 'url', 'id', 'key', 'yaml', 'value']);
const _frData = new Set(['body', 'subject', 'html', 'reply', 'snippet', 'quote', 'notes', 'first_name', 'last_name', 'company', 'company_name', 'email', 'url', 'id', 'key', 'yaml']);
const _frPat = _fr.pat.map(([en, fr]) => [new RegExp('^' + en.split(/(\\{\\d\\})/).map(p =>
  /^\\{\\d\\}$/.test(p) ? '([\\\\s\\\\S]*?)' : p.replace(/[.*+?^\${}()|[\\]\\\\]/g, '\\\\$&')).join('') + '$'), (en.match(/\\{\\d\\}/g) || []), fr]);
const _frMots = ${fs.readFileSync('words.json','utf8').trim()};
function frMot(s) {
  s = String(s || '');
  const k = s.toLowerCase().replace(/ /g, '_');
  return Object.hasOwn(_frMots, k) ? _frMots[k] : s.replace(/_/g, ' ');
}
function frText(s) {
  const camp = /^([\\w ;]+?)(-inbox)?-outreach$/.exec(s);
  if (camp) return 'Prospection ' + frMot(camp[1]) + (camp[2] ? ' (boîtes générales)' : '');
  const k = s.trim();
  if (Object.hasOwn(_fr.exact, k)) return s.replace(k, () => _fr.exact[k]);
  if (k.length > 600 || !k.includes(' ')) return s;
  for (const [re, names, fr] of _frPat) {
    const m = re.exec(k);
    if (m) return names.reduce((t, n, i) => t.split(n).join(Object.hasOwn(_fr.exact, m[i + 1]) ? _fr.exact[m[i + 1]] : m[i + 1]), fr);
  }
  if (k.includes('; ')) { const p = k.split('; '), q = p.map(x => frText(x)); if (q.some((x, i) => x !== p[i])) return s.replace(k, () => q.join(' ; ')); }
  return s;
}
function frServer(v, key) {
  if (typeof v === 'string') return _frSkip.has(key) ? (!_frData.has(key) && (v.includes(' ') || /-outreach$/.test(v)) ? frText(v) : v) : frText(v);
  if (Array.isArray(v)) return v.map(x => frServer(x, key));
  if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, frServer(x, k)]));
  return v;
}
`;
acorn.parse(src,{ecmaVersion:'latest'}); fs.writeFileSync(out+'/app.fr.js',src);
let h=fs.readFileSync(web+'/index.html','utf8'); const parts=h.split(/(<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>|<!--[\s\S]*?-->|<[^>]+>)/);
h=parts.map(p=>{ if(/^<(script|style|!--)/.test(p))return p; if(p.startsWith('<'))return p.replace(/((?:title|aria-label|placeholder|alt)=")([^"]*)/g,(m,a,b)=>a+T(b)); const k=p.trim().replace(/\s+/g,' '); return fr[k]?p.match(/^\s*/)[0]+T(k)+p.match(/\s*$/)[0]:p}).join('');
h=h.replace('<html lang="en"','<html lang="fr"').replace('/static/app.js','/static/app.fr.js'); for(const [x,y] of [['style="margin:0">guess</span>','style="margin:0">non vérifiées</span>'],['Your API key is wrong, or you need the Growth plan (the free plan doesn\'t include API access). Double-check the key in Settings &gt; Integrations in your Instantly dashboard.','Ta clé d’API est incorrecte, ou il te faut le forfait Growth (le forfait gratuit n’inclut pas l’accès à l’API). Vérifie la clé dans ton compte Instantly : Settings, puis Integrations.'],['2. Go to Settings &gt; Integrations','2. Ouvre les réglages (Settings), puis Integrations'],['2. Go to Workers &amp; Pages &gt; Browser Rendering','2. Ouvre Workers &amp; Pages, puis Browser Rendering']]){if(!h.includes(x))console.log('ABSENT',x);h=h.split(x).join(y)}
fs.writeFileSync(out+'/index.fr.html',h);
console.log('edits',ed.length,'refused',miss.size,[...miss]);
