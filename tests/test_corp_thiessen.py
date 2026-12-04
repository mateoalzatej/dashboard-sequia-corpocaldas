"""
Pruebas de corp_thiessen con geometria de respuesta conocida.

Se usa un cuadrado de 10 km de lado en coordenadas proyectadas, donde los
pesos se pueden calcular a mano, antes de confiar en el modulo con las cuencas
reales.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, box

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "sequia"))
import corp_thiessen as T  # noqa: E402

CUENCA = box(0, 0, 10_000, 10_000)        # 100 km2


def test_una_estacion_peso_uno():
    w = T.pesos_thiessen(CUENCA, {"A": Point(5_000, 5_000)})
    assert w == {"A": 1.0}


def test_dos_estaciones_simetricas_mitad_y_mitad():
    w = T.pesos_thiessen(CUENCA, {"A": Point(2_500, 5_000),
                                  "B": Point(7_500, 5_000)})
    assert w["A"] == pytest.approx(0.5, abs=1e-6)
    assert w["B"] == pytest.approx(0.5, abs=1e-6)


def test_cuatro_cuadrantes_un_cuarto_cada_uno():
    puntos = {"SO": Point(2_500, 2_500), "SE": Point(7_500, 2_500),
              "NO": Point(2_500, 7_500), "NE": Point(7_500, 7_500)}
    w = T.pesos_thiessen(CUENCA, puntos)
    for n in puntos:
        assert w[n] == pytest.approx(0.25, abs=1e-6)


def test_estaciones_fuera_pesan_por_la_mediatriz():
    """Con estaciones fuera, el peso lo decide la mediatriz, no la distancia.

    A esta 20 km al occidente y B 30 km al oriente, pero la mediatriz cae en
    x = 5 000, el centro del cuadrado: mitad y mitad. El peso de Thiessen no
    mide cercania a la cuenca, mide que porcion del terreno tiene a cada
    estacion como la mas proxima.
    """
    w = T.pesos_thiessen(CUENCA, {"A": Point(-20_000, 5_000),
                                  "B": Point(30_000, 5_000)})
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-9)
    assert w["A"] == pytest.approx(0.5, abs=1e-6)
    assert w["B"] == pytest.approx(0.5, abs=1e-6)


def test_mediatriz_descentrada_reparte_desigual():
    # A pegada al borde occidental, B lejos al oriente: mediatriz en x = 7 500
    w = T.pesos_thiessen(CUENCA, {"A": Point(5_000, 5_000),
                                  "B": Point(10_000, 5_000)})
    assert w["A"] == pytest.approx(0.75, abs=1e-6)
    assert w["B"] == pytest.approx(0.25, abs=1e-6)


def test_estacion_tapada_recibe_peso_cero():
    # C esta detras de B vista desde la cuenca: no le toca area
    w = T.pesos_thiessen(CUENCA, {"A": Point(2_500, 5_000),
                                  "B": Point(7_500, 5_000),
                                  "C": Point(200_000, 5_000)})
    assert w["C"] == 0.0
    assert w["A"] + w["B"] == pytest.approx(1.0, abs=1e-9)


def test_dinamico_no_es_renormalizar():
    """Recalcular el Voronoi da un numero distinto a renormalizar pesos fijos.

    Es la razon de ser del modulo: si se cayera la estacion del medio, su area
    no se reparte en proporcion a los pesos de las otras dos.

    Ojo: hace falta una configuracion asimetrica. Con estaciones equiespaciadas
    los dos criterios coinciden y el caso no prueba nada.
    """
    # A y B juntas al occidente, C lejos al oriente
    puntos = {"A": Point(1_000, 5_000), "B": Point(2_000, 5_000),
              "C": Point(9_000, 5_000)}
    fijos = T.pesos_thiessen(CUENCA, puntos)
    assert fijos["A"] == pytest.approx(0.15, abs=1e-6)
    assert fijos["B"] == pytest.approx(0.40, abs=1e-6)
    assert fijos["C"] == pytest.approx(0.45, abs=1e-6)

    # si cae B, se recalcula: mediatriz A|C en x = 5 000
    dinamico = T.pesos_thiessen(CUENCA, {"A": puntos["A"], "C": puntos["C"]})
    assert dinamico["A"] == pytest.approx(0.50, abs=1e-6)

    # renormalizar los pesos fijos daria otra cosa
    resto = fijos["A"] + fijos["C"]
    renorm_a = fijos["A"] / resto
    assert renorm_a == pytest.approx(0.25, abs=1e-6)
    assert abs(dinamico["A"] - renorm_a) == pytest.approx(0.25, abs=1e-6)


def test_serie_areal_usa_el_subconjunto_disponible():
    puntos = {"A": Point(2_500, 5_000), "B": Point(7_500, 5_000)}
    idx = pd.date_range("2026-01-01", periods=4, freq="D")
    series = {
        "A": pd.Series([10.0, 10.0, np.nan, np.nan], index=idx),
        "B": pd.Series([20.0, np.nan, 20.0, np.nan], index=idx),
    }
    areal, tabla = T.serie_areal(series, CUENCA, puntos)
    assert areal.iloc[0] == pytest.approx(15.0)   # 0.5*10 + 0.5*20
    assert areal.iloc[1] == pytest.approx(10.0)   # solo A, peso 1
    assert areal.iloc[2] == pytest.approx(20.0)   # solo B, peso 1
    assert np.isnan(areal.iloc[3])                # ninguna: no se rellena
    assert tabla["n_dias"].sum() == 4
