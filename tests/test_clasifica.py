"""Pruebas del filtro: python -m unittest discover tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigia"))
import boja  # noqa: E402

EJEMPLO = json.loads((Path(__file__).parent / "disposiciones_ejemplo.json").read_text(encoding="utf-8"))
POR_ID = {d["id"]: boja.clasifica(d) for d in EJEMPLO}

ESPERADO = {  # id: (tipo, ámbito) o None si debe descartarse
    "disposition.2026.150.3": ("Convocatoria", "andalucia"),
    "disposition.2026.231.40": ("Resolución de concesión", "organo_cordoba"),
    "disposition.2026.231.77": ("Reintegro o notificación", "organo_cordoba"),
    "disposition.2026.229.5": ("Bases reguladoras", "andalucia"),
    "disposition.2026.229.20": None,   # personal
    "disposition.2026.229.33": None,   # otra consejería
    "disposition.2026.230.12": ("Corrección de errores", "menciona_cordoba"),
    "disposition.2026.230.60": None,   # licitación
    "disposition.2026.230.70": ("Reintegro o notificación", "organo_cordoba"),
    "disposition.2026.230.71": ("Modificación o plazo", "andalucia"),
    # Casos reales de noviembre de 2026
    "disposition.2026.228.90": ("Reintegro o notificación", "otra_provincia"),
    "disposition.2026.228.91": None,   # servicios mínimos de ayuda a domicilio
    "disposition.2026.228.92": None,   # acción social del personal
    "disposition.2026.228.93": ("Modificación o plazo", "andalucia"),
    "disposition.2026.228.94": ("Resolución de concesión", "organo_cordoba"),
    "disposition.2026.228.95": ("Convocatoria", "andalucia"),   # lista todas las provincias
    "disposition.2026.228.96": ("Corrección de errores", "menciona_cordoba"),
}


class TestClasifica(unittest.TestCase):
    def test_casos(self):
        for id_, esperado in ESPERADO.items():
            with self.subTest(id=id_):
                r = POR_ID[id_]
                if esperado is None:
                    self.assertIsNone(r)
                else:
                    self.assertIsNotNone(r)
                    self.assertEqual((r["tipo"], r["ambito"]), esperado)

    def test_campos(self):
        r = POR_ID["disposition.2026.150.3"]
        self.assertEqual(r["fecha"], "2026-08-05")
        self.assertEqual(r["bdns"], ["922528"])
        self.assertEqual(r["url"], "https://www.juntadeandalucia.es/boja/2026/150/3")
        self.assertTrue(r["pdf"].endswith(".pdf"))
        self.assertEqual(r["consejeria"], "Empleo, Empresa y Trabajo Autónomo")
        self.assertEqual(POR_ID["disposition.2026.229.5"]["consejeria"],
                         "IA, Desarrollo Digital y Administración Pública")

    def test_complementario(self):
        self.assertEqual(boja.boletin_de("223601"), ("236 C1", "236/c01"))
        self.assertEqual(boja.boletin_de("233"), ("233", "233"))
        self.assertEqual(boja.urls_de({"id": "disposition.2026.223601.1"})[0],
                         "https://www.juntadeandalucia.es/boja/2026/236/c01/1")

    def test_issue(self):
        pubs = [p for p in POR_ID.values() if p]
        titulo, cuerpo = boja.texto_issue(pubs, "https://x/")
        self.assertIn("de Córdoba", titulo)
        self.assertLess(cuerpo.index("Órgano en Córdoba"), cuerpo.index("Andalucía ("))
        self.assertNotIn("Granada", cuerpo)   # otras provincias no van al aviso


if __name__ == "__main__":
    unittest.main()
