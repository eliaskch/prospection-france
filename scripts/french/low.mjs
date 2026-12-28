import fs from 'fs'; import {pieces} from './seg.mjs';
const js=JSON.parse(fs.readFileSync('js.json')), segs=new Set(JSON.parse(fs.readFileSync('segs.json')).map(x=>x.s)); const src=fs.readFileSync('app.js','utf8'), L=src.split('\n'); const o=new Map();
for(const r of js)for(const p of pieces(r.k))if(p.t){const s=p.s.trim();if(!segs.has(s)&&/^[a-z]{2,}(?:[ ,.’()-]+[a-z]+)*[.,:]?$/.test(s)&&(p.s!==s||r.k!==s))o.set(s,L[r.l-1].trim().slice(0,230))}
for(const m of src.matchAll(/plural\([^;\n]{1,60}?, '([a-z ]+)', '([a-z ]+)'\)/g))for(const w of [m[1],m[2]])if(!segs.has(w))o.set(w,L[src.slice(0,m.index).split('\n').length-1].trim().slice(0,230));
fs.writeFileSync('low.json',JSON.stringify([...o].map(([s,c])=>({s,c}))));console.log(o.size,[...o.keys()].join(' | '));
