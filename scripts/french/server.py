import json,re
d=json.load(open("fr.json")); c=json.load(open("c.json")); d={**c,**d}
d.update({"paused from dashboard":"mis en pause depuis le tableau de bord","Found":"Trouvés","unlimited, within community rate etiquette":"illimité, en restant raisonnable"})
d.update(json.load(open("extra.json")))
json.dump(d,open("fr.json","w"),ensure_ascii=False,indent=0)
bad=lambda k,v:k==v or any(v.count(x)!=k.count(x) for x in '<>\\') or (v.count('"')>k.count('"')) or sorted(re.findall(r"\{\d\}",k))!=sorted(re.findall(r"\{\d\}",v))
js={x["s"] for x in json.load(open("segs.json"))}|{x["s"] for x in json.load(open("work.json"))[1823:]}
py={x["s"] for x in json.load(open("work.json"))[1823:]}|{x["s"] for x in json.load(open("work2.json"))}|{x["s"] for x in json.load(open("work3.json"))}|{x["s"] for x in json.load(open("work.json")) if x["c"]=="" }|{"paused from dashboard","Found","Sending from your inboxes","Campaigns and follow-ups","Leads from your forms","Meetings and pipeline","Your booking link","Stages and deals","Events and webhooks","Your agent"}
dash={x["s"] for x in json.load(open("pydash.json"))}
srv={k:d[k].replace("'","’") for k in sorted(d) if k in d and not bad(k,d[k])}
exact={k:v for k,v in srv.items() if "{" not in k and not re.fullmatch(r"[^A-Z ]+",k)}
pat=sorted(([k,v] for k,v in srv.items() if "{" in k and len(re.sub(r"\{\d\}|[^A-Za-z]","",k))>=2),key=lambda x:-len(re.sub(r"\{\d\}","",x[0])))
pat=[["{0}. Nothing will go out until you resume it.","{0}. Rien ne partira tant que tu ne reprends pas l’envoi."],["{0} found","{0} trouvées"]]+pat
json.dump({"exact":exact,"pat":pat},open("server.json","w"),ensure_ascii=False); print(len(exact),len(pat))
