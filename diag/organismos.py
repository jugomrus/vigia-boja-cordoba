import json, re, sys, urllib.parse, urllib.request, urllib.error, collections
sys.path.insert(0, "vigia"); import boja, datetime as dt
items = boja.descarga(dt.date(2026, 12, 1), dt.date(2026, 12, 11))
print("total", len(items))
orgs = collections.Counter()
for it in items:
    s = boja.normaliza(it.get("summaryNoHtml"))
    if re.search(r"subvenc|ayuda|incentiv", s):
        org = it.get("organisation"); orgs[org] += 1
        if re.search(r"comercio|investigacion industrial|artesania", s):
            print("CASO:", it.get("id"), "|", org, "|", boja.limpia_html(it.get("organism"))[:120], "|", s[:160])
print("Organismos con subvenciones/ayudas en el sumario:")
for o, n in orgs.most_common(): print(f"  {n:3} {o}")
