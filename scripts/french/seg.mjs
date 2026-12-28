import fs from 'fs';
const src=fs.readFileSync('app.js','utf8').split('\n'); const js=JSON.parse(fs.readFileSync('js.json')); const html=JSON.parse(fs.readFileSync('html.json'));
// A literal is a run of markup and text; only the text (and the visible attributes) is translated.
export function pieces(k){ // -> [{t:bool,s}]
  const out=[]; let i=0; const push=(t,s)=>{if(s)out.push({t,s})};
  const m0=k.match(/^[^<>]*>/); const attrs=/((?:title|aria-label|placeholder|data-tip|alt)=")([^"]*)/g;
  const tag=s=>{let j=0;for(const m of s.matchAll(attrs)){const a=m.index+m[1].length;push(false,s.slice(j,a));push(true,m[2]);j=a+m[2].length}push(false,s.slice(j))};
  if(m0&&(/["'=]|^>|^ /.test(m0[0])||/^[\w-]*>$/.test(m0[0]))&&!/^[^"=<]*[a-z] >/.test(m0[0])){tag(m0[0]);i=m0[0].length}
  while(i<k.length){const a=k.indexOf('<',i); if(a<0||!/[a-z\/!]/i.test(k[a+1]||'')){push(true,k.slice(i));break} push(true,k.slice(i,a)); let e=k.indexOf('>',a); if(e<0){tag(k.slice(a));break} tag(k.slice(a,e+1)); i=e+1}
  return out}
const segs=new Map();
const junk=s=>!/[A-Za-z]{2}/.test(s.replace(/&\w+;/g,''))||/^[a-z0-9_\-.\/#:=?&%;()',"]+$/.test(s)&&!/^(and|of|to|from|by|in|on|at|or|for|with|free|none|more|less|day|days|week|weeks|now|yes|no|today|active|paused|you|your|sent|waiting)$/.test(s)||/(^|\s)(var\(--|function|onclick=|style=|class=)/.test(s)||/;$/.test(s)&&/:/.test(s);
for(const r of js)for(const p of pieces(r.k))if(p.t){const s=p.s.trim();if(!junk(s)&&!segs.has(s))segs.set(s,{s,l:r.l,c:src[r.l-1].trim().slice(0,230)})}
for(const h of html)if(!segs.has(h)&&!junk(h))segs.set(h,{s:h,l:0,c:''});
if(process.argv[1].endsWith('seg.mjs')){fs.writeFileSync('segs.json',JSON.stringify([...segs.values()]));console.log(segs.size,[...segs.keys()].join('').length)}
