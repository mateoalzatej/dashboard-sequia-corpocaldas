"""
Pruebas de la fusion de corp_enso, sin red.

Lo que importa verificar es la regla que hace util al archivo: un pronostico
escrito a mano sobrevive hasta que el CPC publica el observado de esa misma
temporada, y entonces el observado lo reemplaza solo.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "descarga"))
import corp_enso as E  # noqa: E402


def _fila(anio, temporada, oni, roni, tipo, consulta="2026-12-04"):
    return {"fecha_central": pd.Timestamp(year=anio,
                                          month=E.TEMPORADAS[temporada],
                                          day=1),
            "anio": anio, "temporada": temporada, "oni": oni, "roni": roni,
            "tipo": tipo, "fecha_consulta": consulta}


def test_temporadas_cubren_los_doce_meses():
    assert sorted(E.TEMPORADAS.values()) == list(range(1, 13))
    assert E.TEMPORADAS["DJF"] == 1 and E.TEMPORADAS["NDJ"] == 12


def test_pronostico_sobrevive_si_no_hay_observado(tmp_ruta):
    pd.DataFrame([_fila(2027, "DJF", 1.9, 1.5, "pronostico")]).to_csv(
        tmp_ruta, index=False)
    nuevo = pd.DataFrame([_fila(2026, "SON", 2.73, 2.15, "observado")])
    out = E.actualizar(nuevo, tmp_ruta)
    assert len(out) == 2
    assert set(out["tipo"]) == {"observado", "pronostico"}


def test_observado_reemplaza_al_pronostico(tmp_ruta):
    pd.DataFrame([_fila(2026, "SON", 2.10, 1.80, "pronostico")]).to_csv(
        tmp_ruta, index=False)
    nuevo = pd.DataFrame([_fila(2026, "SON", 2.73, 2.15, "observado")])
    out = E.actualizar(nuevo, tmp_ruta)
    assert len(out) == 1
    assert out["tipo"].iloc[0] == "observado"
    assert out["oni"].iloc[0] == pytest.approx(2.73)


def test_no_duplica_al_correr_dos_veces(tmp_ruta):
    nuevo = pd.DataFrame([_fila(2026, "ASO", 2.51, 2.01, "observado"),
                          _fila(2026, "SON", 2.73, 2.15, "observado")])
    primera = E.actualizar(nuevo, tmp_ruta)
    primera.to_csv(tmp_ruta, index=False)
    segunda = E.actualizar(nuevo, tmp_ruta)
    assert len(segunda) == 2


def test_archivo_con_columnas_ajenas_falla_claro(tmp_ruta):
    pd.DataFrame([{"algo": 1}]).to_csv(tmp_ruta, index=False)
    with pytest.raises(ValueError):
        E.actualizar(pd.DataFrame([_fila(2026, "SON", 2.7, 2.1, "observado")]),
                     tmp_ruta)


def test_leer_tabla_formato_cpc():
    texto = (" SEAS  YR   TOTAL   ANOM\n"
             "  DJF 1950  25.01  -1.32\n"
             "  JFM 1950  25.36  -1.20\n"
             "  SON 2026  29.44   2.73\n")
    df = E._leer_tabla(texto, "oni")
    assert len(df) == 3
    assert df["oni"].iloc[-1] == pytest.approx(2.73)
    assert df["fecha_central"].iloc[-1] == pd.Timestamp("2026-10-01")


def test_leer_tabla_rechaza_formato_cambiado():
    with pytest.raises(ValueError):
        E._leer_tabla("MES ANO VALOR\nene 1950 -1.32\n", "oni")
