"""Diagnóstico temporal: ¿qué orden da una paginación completa?"""
import json, sys, urllib.parse, urllib.request, urllib.error
API = "https://datos.juntadeandalucia.es/api/v0/boja/get/"
def get(path, params):
    url = API + path + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"_error": e.code}
D, H = "2026-12-03", "2026-12-07"
for order in ["-", "id", "number", "date", "publicUrl"]:
    for size in [50, 200]:
        vistos, total, pag, err = [], None, 0, None
        while pag < 40:
            d = get("search_pagination", [("order_by", order), ("mode", "ASC"), ("size", size), ("page", pag),
                                           ("date_from", D), ("date_to", H), ("campos", "id")])
            if "_error" in d: err = d["_error"]; break
            total = d.get("total_hits", total); res = d.get("results") or []
            if not res: break
            vistos += [r.get("id") for r in res]; pag += 1
            if len(vistos) >= (total or 10**9): break
        print(f"order_by={order:9} size={size:3}: total={total} recibidos={len(vistos)} únicos={len(set(vistos))} páginas={pag} error_al_final={err}")
cal = get("calendar", [("year", 2026)])
print("calendar:", json.dumps(cal, ensure_ascii=False)[:600])
bul = get("bulletin", [("year", 2026), ("number", 233)])
print("bulletin 233 claves:", list(bul)[:20] if isinstance(bul, dict) else type(bul), json.dumps(bul, ensure_ascii=False)[:700])
