"""
SPI con más de un largo de ventana (ventanas.spi_adicionales del YAML).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "sequia"))
import corp_config as C  # noqa: E402
import corp_indicadores as I  # noqa: E402


def _cfg(extra, min_anios=20):
    cfg = C.cargar_cuenca("tapias")
    return {**cfg, "ventanas": {**cfg["ventanas"], "spi_adicionales": extra,
                                "min_anios_calibracion": min_anios}}


@pytest.fixture(scope="module")
def cal():
    return C.serie_calibracion(C.cargar_cuenca("tapias")).asfreq("D")


@pytest.fixture(scope="module")
def op():
    d = pd.date_range("2026-07-01", "2026-12-11", freq="D")
    s = pd.Series(np.random.default_rng(1).gamma(0.5, 12, len(d)), index=d)
    s.loc["2026-09-01":"2026-09-19"] = np.nan        # 19 dias seguidos sin dato
    return s


def test_la_ventana_adicional_no_toca_la_de_30(cal, op):
    solo = I.calcular(_cfg([]), cal, op, "x", "areal")
    con = I.calcular(_cfg([90]), cal, op, "x", "areal")
    assert set(con["indicador"]) - set(solo["indicador"]) == {"SPI_90"}
    pd.testing.assert_frame_equal(
        con[con["indicador"] != "SPI_90"].reset_index(drop=True), solo)


def test_cada_valor_dice_su_ventana(cal, op):
    df = I.calcular(_cfg([90]), cal, op, "x", "areal")
    assert (df["ventana_dias"] == np.where(df["indicador"] == "SPI_90",
                                           90, 30)).all()


def test_el_minimo_de_dias_crece_con_la_ventana(cal, op):
    df = I.calcular(_cfg([90]), cal, op, "x", "areal").set_index("fecha_corte")
    g = df[df["indicador"] == "SPI_90"]
    assert g.loc["2026-11-11", "n_validos"] == 71
    assert np.isnan(g.loc["2026-11-11", "valor"])
    assert "72" in g.loc["2026-11-11", "no_calculable"]
    assert g.loc["2026-12-01", "n_validos"] >= 72
    assert np.isfinite(g.loc["2026-12-01", "valor"])


def test_con_menos_anios_que_el_minimo_no_se_calcula(cal, op):
    """El 1 de noviembre hay 24 años de 90 días: pasa con 20, no con 25."""
    def valor(minimo):
        df = I.calcular(_cfg([90], minimo), cal, op.ffill(), "x", "areal")
        return df[(df["indicador"] == "SPI_90")
                  & (df["fecha_corte"] == "2026-11-01")].iloc[0]
    assert valor(20)["n_anios_cal"] == 24
    assert np.isfinite(valor(20)["valor"])
    assert "menos de 25" in valor(25)["no_calculable"]


@pytest.mark.parametrize("malo", [30, [30], [0], ["90"], None])
def test_configuracion_invalida_se_rechaza(malo):
    with pytest.raises(ValueError, match="spi_adicionales"):
        C._validar(_cfg(malo), "tapias", Path("tapias.yaml"))
