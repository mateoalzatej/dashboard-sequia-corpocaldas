"""
Escalado de ventanas incompletas: lluvia y días secos a la ventana completa.

Sin escalar, cada día sin dato cuenta como un día sin lluvia y el SPI sale más
seco de lo que es. Lo señaló Lars Tesselaar al revisar el tablero.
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
import corp_ventanas as V  # noqa: E402

CAL = (1991, 2020)


@pytest.fixture(scope="module")
def ppt():
    return C.serie_calibracion(C.cargar_cuenca("qgrande")).asfreq("D")


def _treinta_dias(valor=5.0):
    d = pd.date_range("2026-11-02", "2026-12-01", freq="D")
    return pd.Series(valor, index=d)


@pytest.mark.parametrize("como, valor, total",
                         [("suma", 5.0, 150.0), ("secos", 0.0, 30.0)])
def test_recupera_el_total_de_una_lluvia_uniforme(como, valor, total):
    s = _treinta_dias(valor)
    s.iloc[[2, 7, 11, 15, 20, 28]] = np.nan
    u = V.agregar_ventana(s, 30, 24, como, escalar=True).iloc[-1]
    assert u["valor"] == pytest.approx(total)
    assert u["medido"] == pytest.approx(total * 24 / 30)
    assert u["n_validos"] == 24


def test_la_media_no_se_escala():
    s = _treinta_dias()
    s.iloc[:5] = np.nan
    assert V.agregar_ventana(s, 30, 24, "media", True)["valor"].iloc[-1] == 5.0


def test_el_minimo_de_dias_sigue_mandando():
    s = _treinta_dias()
    s.iloc[:7] = np.nan
    assert np.isnan(V.agregar_ventana(s, 30, 24, "suma", True)["valor"].iloc[-1])


def test_ventana_completa_no_cambia(ppt):
    a, b = (V.agregar_ventana(ppt, 30, 24, "suma", e) for e in (False, True))
    completas = a["n_validos"] == 30
    assert completas.sum() > 10000
    pd.testing.assert_series_equal(a.loc[completas, "valor"],
                                   b.loc[completas, "valor"])


def test_corrige_el_sesgo_en_la_serie_real(ppt):
    """Quitando 6 días, el SPI crudo se va a lo seco y el escalado no."""
    rng = np.random.default_rng(5)
    dif = {False: [], True: []}
    for t in V.cortes_por_dias("1991-02-01", "2020-12-31")[::3]:
        dias = pd.date_range(t - pd.Timedelta(days=29), t)
        op = ppt.reindex(dias)
        if op.isna().any():
            continue
        con_huecos = op.copy()
        con_huecos.iloc[rng.choice(30, 6, replace=False)] = np.nan
        for e in dif:
            real, hueco = (V.calcular_indicador(
                ppt, x, [t], 30, 24, "suma", "gamma", CAL, 25,
                escalar=e)["valor"].iloc[0] for x in (op, con_huecos))
            dif[e].append(hueco - real)
    assert len(dif[True]) > 300
    assert np.mean(dif[False]) < -0.4
    assert abs(np.mean(dif[True])) < 0.06


def test_la_salida_guarda_lo_medido_y_lo_equivalente(ppt):
    cfg = C.cargar_cuenca("qgrande")
    op = pd.Series(4.0, index=pd.date_range("2026-10-01", "2026-12-01"))
    op.iloc[-10:-5] = 0.0
    op.iloc[-4:-1] = np.nan
    df = I.calcular(cfg, ppt, op, "prueba", "areal")
    u = df[df["fecha_corte"] == "2026-12-01"].set_index("indicador")
    assert u.loc["SPI", "valor_bruto"] == pytest.approx(88.0)
    assert u.loc["SPI", "valor_equivalente"] == pytest.approx(88.0 * 30 / 27)
    assert u.loc["DSL_dias", "valor"] == 5            # el conteo medido
    assert u.loc["DSL_dias", "valor_equivalente"] == pytest.approx(5 * 30 / 27)
    assert u.loc["DSL_anom", "valor"] == pytest.approx(
        5 * 30 / 27 - u.loc["DSL_anom", "media_cal"])
