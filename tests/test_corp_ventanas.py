"""
Validación de corp_ventanas contra el pipeline del contrato 387.

Con corte el último día de cada mes y ventana = días del mes, el SPI por
ventanas debe reproducir el SPI-1 de agregar_mensual() + climate_indices.

Requiere la serie diaria de quebrada Grande. Ruta por variable de entorno:
    RUTA_DATOS_QGRANDE=ruta/a/historico_q_grande.csv
Si no está definida, se usa data/historico/historico_q_grande.csv.
"""

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "sequia"))
import corp_ventanas as V  # noqa: E402

RUTA = Path(os.environ.get(
    "RUTA_DATOS_QGRANDE",
    RAIZ / "data" / "historico" / "historico_q_grande.csv"))
CAL = (1985, 2024)


@pytest.fixture(scope="module")
def ppt():
    if not RUTA.exists():
        pytest.skip(f"No se encontró la serie de quebrada Grande: {RUTA}")
    df = pd.read_csv(RUTA, parse_dates=["date"], dayfirst=True).sort_values("date")
    df["PPT"] = pd.to_numeric(df["PPT"], errors="coerce")
    return df.set_index("date")["PPT"]


def _spi1_pipeline(ppt: pd.Series) -> pd.Series:
    """Réplica de agregar_mensual() + calcular_spi() del contrato 387."""
    ci = pytest.importorskip("climate_indices.indices")
    from climate_indices import compute
    m = ppt.groupby(ppt.index.to_period("M"))
    psum = m.sum(min_count=1)
    psum[m.count() < 20] = np.nan
    spi = ci.spi(psum.values.astype(float), 1, ci.Distribution.gamma,
                 psum.index[0].year, CAL[0], CAL[1], compute.Periodicity.monthly)
    return pd.Series(spi, index=psum.index)


def _spi_ventanas_fin_de_mes(ppt: pd.Series, meses: pd.PeriodIndex) -> pd.Series:
    """SPI por ventanas con corte el último día de cada mes."""
    agg = {d: V.agregar_ventana(ppt, d, 20)["valor"] for d in (28, 29, 30, 31)}
    out = {}
    for p in meses:
        t = p.to_timestamp(how="end").normalize()
        x = agg[t.day].get(t, np.nan)
        muestra = V.muestra_calibracion(agg[t.day], t, CAL)
        out[p] = V.estandarizar_gamma(x, muestra) if np.isfinite(x) and len(muestra) >= 20 else np.nan
    return pd.Series(out)


def test_reproduce_spi1_pipeline(ppt):
    ref = _spi1_pipeline(ppt)
    vent = _spi_ventanas_fin_de_mes(ppt, ref.index)
    ok = ref.notna() & vent.notna()
    assert ok.sum() > 400
    dif = (vent[ok] - ref[ok]).abs()
    assert dif.mean() < 0.01
    assert dif.max() < 0.05
    assert ((vent[ok] < -1) == (ref[ok] < -1)).mean() > 0.99


def test_reproduce_spi3_pipeline(ppt):
    """La ventana de tres meses reproduce el SPI-3 del contrato 387.

    Se comparan las ventanas completas: el 387 suma meses y descarta el mes
    flojo, aquí se cuentan los días de toda la ventana.
    """
    ci = pytest.importorskip("climate_indices.indices")
    from climate_indices import compute
    m = ppt.groupby(ppt.index.to_period("M"))
    psum = m.sum(min_count=1)
    psum[m.count() < 20] = np.nan
    ref = pd.Series(
        ci.spi(psum.values.astype(float), 3, ci.Distribution.gamma,
               psum.index[0].year, CAL[0], CAL[1],
               compute.Periodicity.monthly), index=psum.index)
    agg = {d: V.agregar_ventana(ppt, d, 72) for d in (89, 90, 91, 92)}
    vent = {}
    for p in ref.index[2:]:
        t = p.to_timestamp(how="end").normalize()
        dias = (t - (p - 2).to_timestamp()).days + 1
        if t in agg[dias].index and agg[dias]["n_validos"][t] == dias:
            vent[p] = V.estandarizar_gamma(
                agg[dias]["valor"][t],
                V.muestra_calibracion(agg[dias]["valor"], t, CAL))
    vent = pd.Series(vent)
    ok = ref.reindex(vent.index).notna() & vent.notna()
    dif = (vent[ok] - ref.reindex(vent.index)[ok]).abs()
    print("SPI-3:", int(ok.sum()), "meses, r",
          round(vent[ok].corr(ref.reindex(vent.index)[ok]), 4),
          "MAE", round(dif.mean(), 4), "max", round(dif.max(), 4))
    assert ok.sum() > 400
    assert vent[ok].corr(ref.reindex(vent.index)[ok]) > 0.99


def test_calcular_indicador_misma_serie(ppt):
    cortes = V.cortes_por_dias("2015-01-01", "2016-12-31")
    df = V.calcular_indicador(ppt, ppt, cortes, dias=30, min_validos=24,
                              como="suma", metodo="gamma", cal=CAL)
    assert len(df) == 72
    assert df["valor"].between(-V.SPI_LIMITE, V.SPI_LIMITE).all()
    assert (df["n_anios_cal"] >= 20).all()


def test_dias_secos_acotados(ppt):
    agg = V.agregar_ventana(ppt, 30, 24, como="secos")["valor"].dropna()
    assert agg.between(0, 30).all()


def test_estandarizadores_basicos():
    muestra = pd.Series(np.arange(1, 41, dtype=float))
    assert V.percentil_empirico(20.5, muestra) == pytest.approx(50.0)
    assert V.estandarizar_z(muestra.mean(), muestra) == pytest.approx(0.0)
    con_ceros = pd.Series([0.0] * 10 + list(np.linspace(5, 80, 30)))
    assert V.estandarizar_gamma(0.0, con_ceros) < 0
    # muestra degenerada → NaN, no excepción
    assert np.isnan(V.estandarizar_gamma(5.0, pd.Series([5.0] * 30)))
