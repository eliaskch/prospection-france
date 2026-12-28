import ast,json,sys,re
from pathlib import Path
out={}; LOW=False
def text(n):
    if isinstance(n,ast.Constant) and isinstance(n.value,str): return n.value
    if isinstance(n,ast.JoinedStr):
        i=0;s=""
        for v in n.values:
            if isinstance(v,ast.Constant): s+=v.value
            else: s+="{%d}"%i; i+=1
        return s
for f in sys.argv[1:]:
    t=ast.parse(Path(f).read_text()); skip=set()
    for n in ast.walk(t):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Module)) and n.body and isinstance(n.body[0],ast.Expr): skip.add(id(n.body[0].value))
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in("info","warning","error","debug","execute","get","add_argument","exception","compile"):
            for a in ast.walk(n): skip.add(id(a))
        if isinstance(n,ast.JoinedStr):
            for v in n.values: skip.add(id(v))
    for n in ast.walk(t):
        if id(n) in skip: continue
        s=text(n)
        if not s or " " not in s.strip() or not re.search(r"[A-Za-z]{3}",s) or re.search(r"\b(SELECT|FROM|WHERE|UPDATE|INSERT|JOIN|AND|ORDER BY|AS|COUNT|datetime\()\b|<\w+|%[YmdHs]|\{\\",s): continue
        if not LOW and not re.match(r"[A-Z{“\"'(]",s.strip()): continue
        out.setdefault(s.strip(),{"s":s.strip(),"f":Path(f).name,"l":n.lineno})
json.dump(list(out.values()),open("py.json","w")); print(len(out),sum(map(len,out)))
