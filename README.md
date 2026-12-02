# Vigía BOJA Córdoba

Cada mañana revisa el **BOJA** y localiza todo lo relacionado con **subvenciones** de:

- la Consejería de **Empleo, Empresa y Trabajo Autónomo** (incluido el SAE), y
- la Consejería de **Inteligencia Artificial, Desarrollo Digital y Administración Pública**.

Recoge convocatorias, bases reguladoras, modificaciones y ampliaciones de plazo, correcciones de errores,
resoluciones de concesión, reintegros y notificaciones. Lo que afecta a **Córdoba** aparece primero.

**Web con el histórico y filtros:** https://jugomrus.github.io/vigia-boja-cordoba/
**RSS:** https://jugomrus.github.io/vigia-boja-cordoba/feed.xml

## Cómo funciona

1. GitHub Actions ejecuta `vigia/boja.py` todos los días a las **06:45 hora peninsular** (verano e invierno), para tenerlo listo antes de las 07:00 (`.github/workflows/vigia.yml`).
2. El script consulta la [API de datos abiertos del BOJA](https://datos.juntadeandalucia.es/api/v0/boja/openapi.json)
   desde la última fecha revisada (con 3 días de solape por si hay boletines extraordinarios).
3. Se queda con las disposiciones de las dos consejerías que hablan de subvenciones, ayudas o incentivos,
   y descarta personal (sección 2) y licitaciones (5.1).
4. Las clasifica:
   - **Ámbito**: *Órgano en Córdoba* (la dicta una Delegación Territorial o Dirección Provincial en Córdoba),
     *Menciona Córdoba* (la provincia aparece en el texto) o *Andalucía*.
   - **Tipo**: convocatoria, bases reguladoras, modificación o plazo, corrección de errores, resolución de
     concesión, reintegro o notificación, otras.
5. Guarda el resultado en `docs/data.json` y `docs/feed.xml`, y si hay novedades **abre un issue** con la
   etiqueta `boja` asignado al propietario del repositorio (GitHub lo envía por correo).

## Uso manual

- **Lanzarlo a mano o cargar un periodo antiguo:** pestaña *Actions* → *Vigía BOJA* → *Run workflow*.
  Indica `desde` y `hasta` y marca *sin_aviso* para no recibir un issue enorme.
- **En local:** `python vigia/boja.py --desde 2026-11-01 --hasta 2026-11-30 --sin-aviso`
- **Pruebas del filtro:** `python -m unittest discover tests`

Las reglas de filtrado están al principio de `vigia/boja.py` (expresiones `RE_*` y `TIPOS`). Si aparece
algo que sobra o falta, añade el caso a `tests/disposiciones_ejemplo.json` y ajusta la regla.

> La clasificación es automática y orientativa: el texto válido es siempre el publicado en el BOJA.
