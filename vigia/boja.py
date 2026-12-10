#!/usr/bin/env python3
"""Vigía BOJA Córdoba.

Consulta la API de datos abiertos del BOJA, localiza las publicaciones sobre
subvenciones de la Consejería de Empleo, Empresa y Trabajo Autónomo y de la
Consejería de Inteligencia Artificial, Desarrollo Digital y Administración
Pública, marca las que afectan a Córdoba y actualiza:

  docs/data.json   histórico que lee la web (docs/index.html)
  docs/feed.xml    canal RSS con las últimas publicaciones

Si hay publicaciones nuevas, abre un issue en el repositorio (aviso por correo).

Solo usa la biblioteca estándar de Python.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
from zoneinfo import ZoneInfo

API = "https://datos.juntadeandalucia.es/api/v0/boja/get/search_pagination"
RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "docs" / "data.json"
FEED = RAIZ / "docs" / "feed.xml"
MADRID = ZoneInfo("Europe/Madrid")
SOLAPE_DIAS = 3          # se vuelven a mirar los últimos días por si hay boletines extraordinarios
TAM_PAGINA = 50
URL_WEB = "https://{owner}.github.io/{repo}/"


# ---------------------------------------------------------------- utilidades

def normaliza(texto: str | None) -> str:
    """Minúsculas, sin tildes y con espacios simples."""
    if not texto:
        return ""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().lower()


def limpia_html(texto: str | None) -> str:
    if not texto:
        return ""
    texto = re.sub(r"<[^>]+>", " ", texto)
    return re.sub(r"\s+", " ", html.unescape(texto)).strip()


def hoy() -> dt.date:
    return dt.datetime.now(MADRID).date()


# ------------------------------------------------------------------ reglas

# Consejerías vigiladas (se comparan sin tildes ni mayúsculas)
RE_CONSEJERIA = {
    "Empleo, Empresa y Trabajo Autónomo": re.compile(
        r"empleo,? empresas? y trabajo autonomo|servicio andaluz de empleo"),
    "IA, Desarrollo Digital y Administración Pública": re.compile(
        r"inteligencia artificial,? desarrollo digital"),
}

# Indicios de que la publicación trata de subvenciones
RE_SUBV_SUMARIO = re.compile(
    r"subvenc|\bayudas?\b|incentiv|bases reguladoras|reintegro|beneficiari"
    r"|concurrencia (no )?competitiva|practicas no laborales|\bbdns\b"
    r"|programa emplea|ayuda economica")
RE_SUBV_CUERPO = re.compile(r"subvenc|incentiv|ayudas? (economica|publica)|reintegro|\bbdns\b")

# Secciones que no interesan aunque mencionen ayudas
RE_SECCION_EXCLUIDA = re.compile(r"^2\.|^5\.1\b|licitaciones")

# Órgano provincial de Córdoba en el sumario
RE_ORGANO_CORDOBA = re.compile(
    r"(delegacion territorial|delegacion provincial|direccion provincial|delegacion del gobierno)"
    r"[^.;]{0,300}?\b(en|de) cordoba\b")
RE_CORDOBA = re.compile(r"\bcordoba\b")
RE_OTRA_PROVINCIA = re.compile(r"\b(almeria|cadiz|granada|huelva|jaen|malaga|sevilla)\b")

# Falsos positivos: contienen "ayuda" pero no son subvenciones
RE_DESCARTE = re.compile(
    r"ayuda a domicilio|servicios minimos|garantiza el funcionamiento|accion social|anticipo de nomina")

TIPOS = [  # (etiqueta, expresión sobre el sumario). Gana la primera que encaja.
    ("Corrección de errores", re.compile(r"correccion de error")),
    ("Modificación o plazo", re.compile(
        r"\bmodifica|\bampli(a|an|acion)\b|prorroga|suspende|deja sin efecto|deroga")),
    ("Reintegro o notificación", re.compile(
        r"reintegro|notific|requerimiento|perdida del derecho|sancion|actos administrativos")),
    ("Resolución de concesión", re.compile(
        r"\bconceden?\b|concedid|\bresuelve|resolucion (definitiva|provisional)|propuesta (provisional|definitiva)"
        r"|denega|desist|inadmi|relacion de (entidades|personas)|personas beneficiarias de")),
    ("Convocatoria", re.compile(r"convoca|extracto")),
    ("Bases reguladoras", re.compile(r"bases reguladoras")),
]

AMBITOS = {
    "organo_cordoba": "Órgano en Córdoba",
    "menciona_cordoba": "Menciona Córdoba",
    "andalucia": "Andalucía",
    "otra_provincia": "Otra provincia",
}


def consejeria_de(item: dict) -> str | None:
    org = normaliza(item.get("organisation")) + " " + normaliza(limpia_html(item.get("organism")))
    for nombre, patron in RE_CONSEJERIA.items():
        if patron.search(org):
            return nombre
    return None


def tipo_de(sumario_n: str) -> str:
    for etiqueta, patron in TIPOS:
        if patron.search(sumario_n):
            return etiqueta
    return "Otras"


def extracto(texto: str, patron: re.Pattern, ancho: int = 220) -> str:
    """Fragmento del texto alrededor de la primera coincidencia."""
    m = patron.search(normaliza(texto))
    if not m:
        return ""
    # normaliza() conserva la longitud salvo en espacios: se busca sobre el texto compactado
    compacto = re.sub(r"\s+", " ", texto).strip()
    ini = max(0, m.start() - ancho)
    fin = min(len(compacto), m.end() + ancho)
    frag = compacto[ini:fin].strip()
    return ("…" if ini else "") + frag + ("…" if fin < len(compacto) else "")


def fecha_iso(valor: str | None) -> str:
    if not valor:
        return ""
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(valor[:19], formato).date().isoformat()
        except ValueError:
            continue
    return valor


def boletin_de(numero: str) -> tuple[str, str]:
    """Traduce el número de la API a (etiqueta, ruta web).

    Los complementarios llegan codificados como 2NNNCC: 223601 = boletín 236, complementario 1.
    """
    numero = str(numero or "")
    m = re.fullmatch(r"2(\d{3})(\d{2})", numero)
    if m:
        base, comp = int(m.group(1)), int(m.group(2))
        return f"{base} C{comp}", f"{base}/c{comp:02d}"
    return numero, numero


def urls_de(item: dict) -> tuple[str, str]:
    url_html = ""
    partes = str(item.get("id", "")).split(".")
    if len(partes) == 4 and partes[0] == "disposition":
        _, anio, numero, orden = partes
        url_html = f"https://www.juntadeandalucia.es/boja/{anio}/{boletin_de(numero)[1]}/{orden}"
    url_pdf = ""
    for pdf in item.get("pdf") or []:
        if isinstance(pdf, dict) and pdf.get("publicUrl"):
            url_pdf = pdf["publicUrl"]
            break
    url_pdf = url_pdf or item.get("publicUrl") or ""
    return url_html, url_pdf


def clasifica(item: dict) -> dict | None:
    """Devuelve la publicación ya resumida si es relevante; None si no lo es."""
    consejeria = consejeria_de(item)
    if not consejeria:
        return None

    seccion = limpia_html(item.get("sectionN2")) or limpia_html(item.get("titleSec") or item.get("sectionN1"))
    if RE_SECCION_EXCLUIDA.search(normaliza(seccion)) or RE_SECCION_EXCLUIDA.search(
            normaliza(limpia_html(item.get("sectionN1")))):
        return None

    sumario = limpia_html(item.get("summaryNoHtml") or item.get("summary") or item.get("title"))
    cuerpo = limpia_html(item.get("bodyNoHtml") or item.get("body"))
    sumario_n, cuerpo_n = normaliza(sumario), normaliza(cuerpo)

    if not (RE_SUBV_SUMARIO.search(sumario_n) or RE_SUBV_CUERPO.search(cuerpo_n[:5000])):
        return None
    if RE_DESCARTE.search(sumario_n):
        return None

    if RE_ORGANO_CORDOBA.search(sumario_n):
        ambito = "organo_cordoba"
    elif RE_CORDOBA.search(sumario_n):
        ambito = "menciona_cordoba"
    elif RE_OTRA_PROVINCIA.search(sumario_n):
        ambito = "otra_provincia"       # la dicta otra delegación o se limita a otra provincia
    elif RE_CORDOBA.search(cuerpo_n) and not RE_OTRA_PROVINCIA.search(cuerpo_n):
        ambito = "menciona_cordoba"     # el texto solo habla de Córdoba
    else:
        ambito = "andalucia"

    bdns = sorted(set(re.findall(r"BDNS[^0-9]{0,40}?(\d{5,7})", cuerpo, flags=re.I)))
    url_html, url_pdf = urls_de(item)
    patron_frag = RE_CORDOBA if ambito in ("organo_cordoba", "menciona_cordoba") else RE_SUBV_CUERPO

    return {
        "id": item.get("id"),
        "fecha": fecha_iso(item.get("date") or item.get("dateUTC")),
        "boletin": boletin_de(item.get("number") or str(item.get("id", "..")).split(".")[2])[0],
        "seccion": seccion,
        "tipo_boja": limpia_html(item.get("type")),
        "consejeria": consejeria,
        "tipo": tipo_de(sumario_n),
        "ambito": ambito,
        "sumario": sumario,
        "extracto": extracto(cuerpo, patron_frag) if cuerpo else "",
        "bdns": bdns,
        "url": url_html,
        "pdf": url_pdf,
    }


# ------------------------------------------------------------------- API

class FinDePaginas(Exception):
    """La API responde 400 al pedir una página que ya no existe."""


def pide(params: list[tuple[str, str]], intentos: int = 4) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    ultimo_error = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers={
                "Accept": "application/json",
                "User-Agent": "vigia-boja-cordoba (+https://github.com)",
            })
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                raise FinDePaginas(url) from e
            ultimo_error = e
            time.sleep(5 * (n + 1))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            ultimo_error = e
            time.sleep(5 * (n + 1))
    raise RuntimeError(f"La API del BOJA no responde ({ultimo_error}). URL: {url}")


def _pagina_todo(desde: dt.date, hasta: dt.date, modo: str, vistos: dict[str, dict]) -> int | None:
    """Recorre todas las páginas y añade a `vistos`. Devuelve el total que anuncia la API.

    Se ordena por `id`, que es único: con campos que se repiten (o sin orden, «-») el
    buscador del BOJA no mantiene el mismo orden entre páginas y se pierden disposiciones.
    """
    pagina, total, recibidos = 0, None, 0
    while True:
        try:
            datos = pide([
                ("order_by", "id"), ("mode", modo), ("size", str(TAM_PAGINA)), ("page", str(pagina)),
                ("date_from", desde.isoformat()), ("date_to", hasta.isoformat()), ("campos", "all"),
            ])
        except FinDePaginas:
            if pagina == 0:
                raise RuntimeError("La API del BOJA rechaza la consulta (HTTP 400) desde la primera página")
            break   # pasada la última página la API devuelve 400 en vez de una lista vacía
        total = datos.get("total_hits", datos.get("total", total))
        resultados = datos.get("results") or []
        if not resultados:
            break
        for r in resultados:
            vistos.setdefault(str(r.get("id")), r)
        recibidos += len(resultados)
        pagina += 1
        if (total is not None and recibidos >= total) or pagina > 200:
            break
    return total


def descarga(desde: dt.date, hasta: dt.date) -> list[dict]:
    """Todas las disposiciones publicadas entre dos fechas (incluidas)."""
    vistos: dict[str, dict] = {}
    total = _pagina_todo(desde, hasta, "ASC", vistos)
    if total is not None and len(vistos) < total:
        # Red de seguridad: segunda pasada en orden inverso y se combinan los resultados
        print(f"Primera pasada incompleta ({len(vistos)} de {total}); se repite en orden inverso",
              file=sys.stderr)
        _pagina_todo(desde, hasta, "DESC", vistos)
    if total is not None and len(vistos) < total:
        print(f"Aviso: la API anuncia {total} disposiciones y se han descargado {len(vistos)}",
              file=sys.stderr)
    return list(vistos.values())


# --------------------------------------------------------- almacenamiento

def carga_estado() -> dict:
    if DATOS.exists():
        return json.loads(DATOS.read_text(encoding="utf-8"))
    return {"actualizado": None, "ultima_fecha_consultada": None, "publicaciones": []}


ORDEN_AMBITO = {"organo_cordoba": 0, "menciona_cordoba": 1, "andalucia": 2, "otra_provincia": 3}
DE_CORDOBA = ("organo_cordoba", "menciona_cordoba")


def ordena(pubs: list[dict]) -> list[dict]:
    return sorted(pubs, key=lambda p: (p["fecha"], -ORDEN_AMBITO[p["ambito"]], p["id"]), reverse=True)


def guarda(estado: dict) -> None:
    DATOS.parent.mkdir(parents=True, exist_ok=True)
    DATOS.write_text(json.dumps(estado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def escribe_feed(estado: dict, url_web: str) -> None:
    items = []
    for p in estado["publicaciones"][:100]:
        fecha = dt.datetime.fromisoformat(p["fecha"]).replace(hour=8, tzinfo=MADRID)
        titulo = f"[{AMBITOS[p['ambito']]}] {p['tipo']}: {p['sumario'][:180]}"
        desc = f"{p['consejeria']} · BOJA nº {p['boletin']} · {p['sumario']}"
        items.append(
            "<item>"
            f"<title>{xml_escape(titulo)}</title>"
            f"<link>{xml_escape(p['url'] or p['pdf'])}</link>"
            f"<guid isPermaLink=\"false\">{xml_escape(p['id'])}</guid>"
            f"<pubDate>{fecha.strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate>"
            f"<category>{xml_escape(p['tipo'])}</category>"
            f"<description>{xml_escape(desc)}</description>"
            "</item>")
    FEED.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        "<title>Vigía BOJA Córdoba: subvenciones</title>"
        f"<link>{xml_escape(url_web)}</link>"
        "<description>Subvenciones de Empleo, Empresa y Trabajo Autónomo y de IA, Desarrollo "
        "Digital y Administración Pública publicadas en el BOJA</description>"
        "<language>es-es</language>" + "".join(items) + "</channel></rss>\n",
        encoding="utf-8")


# ------------------------------------------------------------------ avisos

def texto_issue(nuevas: list[dict], url_web: str) -> tuple[str, str]:
    """Las publicaciones de otras provincias quedan en la web pero no en el aviso."""
    nuevas = [p for p in nuevas if p["ambito"] != "otra_provincia"]
    n_cor = sum(p["ambito"] in DE_CORDOBA for p in nuevas)
    fechas = sorted({p["fecha"] for p in nuevas})
    rango = fechas[0] if len(fechas) == 1 else f"{fechas[0]} a {fechas[-1]}"
    titulo = f"BOJA {rango}: {len(nuevas)} publicaciones de subvenciones"
    if n_cor:
        titulo += f" ({n_cor} de Córdoba)"

    lineas = [f"Publicaciones nuevas detectadas. Histórico completo y filtros: {url_web}", ""]
    for ambito, etiqueta in AMBITOS.items():
        if ambito == "otra_provincia":
            continue
        grupo = [p for p in nuevas if p["ambito"] == ambito]
        if not grupo:
            continue
        icono = {"organo_cordoba": "🟢", "menciona_cordoba": "🟡", "andalucia": "⚪"}[ambito]
        lineas.append(f"## {icono} {etiqueta} ({len(grupo)})")
        lineas.append("")
        for p in ordena(grupo):
            enlaces = " · ".join(x for x in [
                f"[BOJA]({p['url']})" if p["url"] else "",
                f"[PDF]({p['pdf']})" if p["pdf"] else "",
            ] if x)
            bdns = f" · BDNS {', '.join(p['bdns'])}" if p["bdns"] else ""
            lineas.append(
                f"- **{p['tipo']}** · {p['fecha']} · BOJA nº {p['boletin']} · {p['consejeria']}{bdns}  \n"
                f"  {p['sumario']}  \n  {enlaces}")
        lineas.append("")
    cuerpo = "\n".join(lineas)
    if len(cuerpo) > 60000:
        cuerpo = cuerpo[:60000] + f"\n\n… (recortado; consulta el resto en {url_web})"
    return titulo, cuerpo


def abre_issue(titulo: str, cuerpo: str) -> None:
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo):
        print("Sin GITHUB_TOKEN/GITHUB_REPOSITORY: no se abre issue.\n\n" + titulo + "\n" + cuerpo)
        return
    datos = {"title": titulo, "body": cuerpo, "labels": ["boja"]}
    propietario = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if propietario:
        datos["assignees"] = [propietario]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues",
        data=json.dumps(datos).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        print("Issue creado:", json.load(resp).get("html_url"))


def resumen_actions(texto: str) -> None:
    ruta = os.environ.get("GITHUB_STEP_SUMMARY")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


# --------------------------------------------------------------- principal

def principal(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde", type=dt.date.fromisoformat, help="AAAA-MM-DD (por defecto, la última consulta menos 3 días)")
    ap.add_argument("--hasta", type=dt.date.fromisoformat, help="AAAA-MM-DD (por defecto, hoy)")
    ap.add_argument("--sin-aviso", action="store_true", help="no abrir issue (útil para cargar histórico)")
    ap.add_argument("--entrada", type=Path, help="JSON con disposiciones en lugar de la API (pruebas)")
    args = ap.parse_args(argv)

    estado = carga_estado()
    hasta = args.hasta or hoy()
    if args.desde:
        desde = args.desde
    elif estado.get("ultima_fecha_consultada"):
        desde = dt.date.fromisoformat(estado["ultima_fecha_consultada"]) - dt.timedelta(days=SOLAPE_DIAS)
    else:
        desde = hasta - dt.timedelta(days=7)
    if desde > hasta:
        desde = hasta

    if args.entrada:
        disposiciones = json.loads(args.entrada.read_text(encoding="utf-8"))
    else:
        disposiciones = descarga(desde, hasta)

    relevantes = [p for p in (clasifica(d) for d in disposiciones) if p]
    previas = {p["id"]: p for p in estado["publicaciones"]}
    nuevas = [p for p in relevantes if p["id"] not in previas]
    previas.update({p["id"]: p for p in relevantes})

    owner, _, repo = (os.environ.get("GITHUB_REPOSITORY") or "jugomrus/vigia-boja-cordoba").partition("/")
    url_web = URL_WEB.format(owner=owner, repo=repo)

    estado["publicaciones"] = ordena(list(previas.values()))
    estado["actualizado"] = dt.datetime.now(MADRID).isoformat(timespec="minutes")
    anterior = estado.get("ultima_fecha_consultada")
    if not anterior or hasta.isoformat() > anterior:
        estado["ultima_fecha_consultada"] = hasta.isoformat()
    guarda(estado)
    escribe_feed(estado, url_web)

    n_cor = sum(p["ambito"] in DE_CORDOBA for p in nuevas)
    n_aviso = sum(p["ambito"] != "otra_provincia" for p in nuevas)
    linea = (f"Consultado {desde} → {hasta}: {len(disposiciones)} disposiciones, "
             f"{len(relevantes)} de subvenciones, {len(nuevas)} nuevas ({n_cor} de Córdoba, "
             f"{len(nuevas) - n_aviso} de otras provincias).")
    print(linea)
    resumen_actions("### Vigía BOJA Córdoba\n\n" + linea)

    if n_aviso and not args.sin_aviso:
        abre_issue(*texto_issue(nuevas, url_web))
    return 0


if __name__ == "__main__":
    sys.exit(principal())
