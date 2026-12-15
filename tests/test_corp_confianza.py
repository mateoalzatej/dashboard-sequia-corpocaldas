"""
Confianza del SPI: cuándo los días faltantes cambian la lectura.

La regla se prueba con una lluvia sintética de respuesta conocida y, aparte,
contra la serie real de quebrada Grande: se quitan días a ventanas completas y
se mira si los cortes "firmes" conservan de verdad su categoría.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "sequia"))
sys.path.insert(0, str(RAIZ / "src" / "dashboard"))
import corp_config as C  # noqa: E402
import corp_indicadores as I  # noqa: E402
import corp_tablero as T  # noqa: E402
import corp_ventanas as V  # noqa: E402

CAL = (1991, 2020)
CORTE = pd.Timestamp("2026-12-01")


@pytest.fixture(scope="module")
def clima():
    """Lluvia diaria sintética, de media cercana a 9 mm, 1991-2020."""
    rng = np.random.default_rng(1)
    d = pd.date_range("1990-12-01", "2020-12-31", freq="D")
    return pd.Series(rng.gamma(0.5, 18.0, len(d)), index=d)


def _ventana(lluvia: float, faltan: int = 0) -> pd.Series:
    """Ventana de 30 días con lluvia uniforme y los primeros días sin dato."""
    d = pd.date_range(CORTE - pd.Timedelta(days=29), CORTE, freq="D")
    s = pd.Series(lluvia, index=d, dtype=float)
    s.iloc[:faltan] = np.nan
    return s


def _evaluar(op, clima):
    df = V.calcular_indicador(clima, op, [CORTE], 30, 24, "suma", "gamma",
                              CAL, 25, escalar=True)
    return V.evaluar_confianza(df, clima, op, 30, 24, CAL, 0.90,
                               escalar=True).iloc[0]


def test_extremo_con_ventana_completa_es_firme(clima):
    """Un valor inédito con todos sus datos se publica sin reparos."""
    f = _evaluar(_ventana(0.1), clima)
    assert f["valor"] == -V.SPI_LIMITE
    assert f["confianza"] == "firme"
    assert f["valor_piso"] == f["valor"] == f["valor_techo"]


def test_faltantes_que_cambian_la_categoria(clima):
    f = _evaluar(_ventana(5.0, faltan=6), clima)
    assert V.clase_spi(f["valor_piso"]) != V.clase_spi(f["valor_techo"])
    assert f["confianza"] == "preliminar"


def test_sin_valor_no_hay_confianza(clima):
    f = _evaluar(_ventana(5.0, faltan=10), clima)
    assert np.isnan(f["valor"]) and f["confianza"] == ""


def test_lluvia_posible_usa_las_mismas_fechas():
    """Solo llueve los 5 de noviembre: si ese día falta, cuenta; si no, no."""
    d = pd.date_range("1990-12-01", "2020-12-31", freq="D")
    cal = pd.Series(np.where((d.month == 11) & (d.day == 5), 40.0, 0.0), index=d)
    op = _ventana(0.0)
    op[pd.Timestamp("2026-11-05")] = np.nan
    assert V.lluvia_posible_faltantes(op, cal, CORTE, 30, CAL, 0.9) == 40.0
    op = _ventana(0.0)
    op[pd.Timestamp("2026-11-06")] = np.nan
    assert V.lluvia_posible_faltantes(op, cal, CORTE, 30, CAL, 0.9) == 0.0


def test_firme_acierta_en_la_serie_real():
    """Quitando 6 días a ventanas completas, "firme" casi nunca se equivoca."""
    s = C.serie_calibracion(C.cargar_cuenca("qgrande")).asfreq("D")
    rng = np.random.default_rng(42)
    agg = V.agregar_ventana(s, 30, 24)["valor"]
    res = []
    for t in V.cortes_por_dias("1991-02-01", "2020-12-31")[::3]:
        dias = pd.date_range(t - pd.Timedelta(days=29), t)
        if s.reindex(dias).isna().any():
            continue
        op = s.reindex(dias).copy()
        real = V.estandarizar_gamma(op.sum(), V.muestra_calibracion(agg, t, CAL))
        op.iloc[rng.choice(30, 6, replace=False)] = np.nan
        df = V.calcular_indicador(s, op, [t], 30, 24, "suma", "gamma", CAL, 25,
                                  escalar=True)
        f = V.evaluar_confianza(df, s, op, 30, 24, CAL, 0.90,
                                escalar=True).iloc[0]
        res.append((f["confianza"], V.clase_spi(real) == V.clase_spi(f["valor"])))
    r = pd.DataFrame(res, columns=["confianza", "acierta"])
    acierto = r.groupby("confianza")["acierta"].mean()
    assert len(r) > 300
    assert acierto["firme"] > 0.90
    assert acierto["preliminar"] < acierto["firme"] - 0.25


def test_contar_estaciones():
    d = pd.date_range("2026-10-01", CORTE, freq="D")
    a = pd.Series(1.0, index=d)
    b = pd.Series(np.nan, index=d)
    b.loc["2026-10-05"] = 2.0
    n = I.contar_estaciones({"a": a, "b": b},
                            pd.Series([pd.Timestamp("2026-10-30"), CORTE]), 30)
    assert n == [2, 1]


def test_categorias_del_tablero_coinciden():
    """El tablero y el cálculo usan los mismos límites del SPI."""
    limites = sorted(b for b, *_ in T.CATEGORIAS_SPI if np.isfinite(b))
    assert tuple(limites) == V.LIMITES_SPI


def test_texto_en_el_tope():
    assert T.texto_spi(-3.09) == "≤ -3.09"
    assert T.texto_spi(-1.2) == "-1.20"
