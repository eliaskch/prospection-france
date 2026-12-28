import fs from 'fs'; import * as acorn from 'acorn'; import * as walk from 'acorn-walk'; import * as p5 from 'parse5';
const src=fs.readFileSync('app.js','utf8'); const ast=acorn.parse(src,{ecmaVersion:'latest'});
const out=new Map();
const looks=s=>{const t=s.replace(/<[^>]*>?/g,' ').replace(/^[^<]*?>/,' ').replace(/&\w+;/g,' ').trim();return /[A-Za-z]{2}/.test(t)&&t};
function add(node,s,parent){
  const t=s; if(!/[A-Za-z]{2}/.test(t))return;
  // markup-only or identifiers
  const text=t.includes('<')||t.includes('>')?t.replace(/<[^>]*$/,'').replace(/<[^>]*>/g,'\n').replace(/^[^<>]*>/,''):t;
  const attr=/(title|aria-label|placeholder|data-tip)="[^"]*[A-Za-z]/.test(t);
  const isWord=/^[a-z0-9_\-.\/#:=?&%]+$/i.test(t.trim())&&!/^[A-Z][a-z]+$/.test(t.trim());
  if(isWord&&!t.includes(' '))return;
  if(!/[A-Za-z]{2}/.test(text)&&!attr)return;
  if(!out.has(t))out.set(t,{n:0,l:src.slice(0,node.start).split('\n').length}); out.get(t).n++;
}
walk.ancestor(ast,{Literal(n,a){ if(typeof n.value!=='string')return; const p=a[a.length-2]; if(p.type==='MemberExpression'||(p.type==='Property'&&p.key===n))return; if(p.type==='BinaryExpression'&&/==/.test(p.operator))return; if(p.type==='CallExpression'&&p.callee.property&&/^(querySelector|querySelectorAll|getElementById|closest|setAttribute|matches|addEventListener|getItem|setItem|toggle|add|remove|contains)$/.test(p.callee.property.name)&&!(p.arguments[1]===n))return; add(n,n.value,p)},
TemplateElement(n){add(n,n.value.cooked)}});
const rows=[...out].map(([k,v])=>({k,l:v.l,n:v.n})); fs.writeFileSync('js.json',JSON.stringify(rows,null,0));
const doc=p5.parse(fs.readFileSync('index.html','utf8')); const h=new Set();
(function w(n){ if(['script','style'].includes(n.nodeName))return; if(n.nodeName==='#text'&&/[A-Za-z]{2}/.test(n.value))h.add(n.value.trim().replace(/\s+/g,' ')); for(const a of n.attrs||[])if(['title','aria-label','placeholder','alt'].includes(a.name)&&/[A-Za-z]{2}/.test(a.value))h.add(a.value); for(const c of n.childNodes||[])w(c)})(doc);
fs.writeFileSync('html.json',JSON.stringify([...h]));
console.log('js',rows.length,rows.reduce((a,r)=>a+r.k.length,0),'html',h.size,[...h].join('').length);
