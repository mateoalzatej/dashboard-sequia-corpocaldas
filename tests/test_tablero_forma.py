"""Rótulos del tablero: que se lean completos y sin jerga."""

import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "dashboard"))
import corp_tablero as T  # noqa: E402


@pytest.mark.parametrize("central, texto", [
    ("2026-10-01", "Sep–Nov"), ("2026-01-01", "Dic–Feb"),
    ("2026-12-01", "Nov–Ene")])
def test_trimestre_en_meses(central, texto):
    assert T._trimestre(pd.Timestamp(central)) == texto


def test_la_fecha_no_se_parte():
    svg = T._barras([{"etiqueta": "11 sep", "valor": -1.0, "color": "#fff"}])
    assert ">11</text>" in svg and ">sep</text>" in svg


@pytest.mark.parametrize("extremo", [3.5, -3.5])
def test_ninguna_barra_llega_al_rotulo_de_la_banda(extremo):
    """El rótulo ocupa los 14 px pegados al borde, arriba y abajo."""
    import re
    svg = T._barras_agrupadas(
        [("Sep–Nov", "2026")],
        [{"nombre": "ONI", "color": "#000", "valores": [extremo],
          "titulos": ["x"]}], bandas=(0.5, -0.5))
    barra = re.search(r'y="([\d.]+)" width="[\d.]+" height="([\d.]+)" '
                      r'fill="none"', svg)
    arriba, alto = float(barra[1]), float(barra[2])
    assert arriba - 4 - 8 > 13 or extremo < 0
    assert arriba + alto + 11 < 200 - 13 or extremo > 0


def test_leyenda_con_las_siete_categorias():
    leyenda = T._leyenda_spi()
    assert all(nombre in leyenda for _, _, nombre, _ in T.CATEGORIAS_SPI)
    assert leyenda.count("<span>") == 7


def test_normal_no_se_confunde_con_sin_dato():
    assert T.categoria_spi(0.0) == ("Normal", T.BLANCO)
    assert T.BLANCO != T.GRIS_SIN_DATO


def test_los_dias_sin_lluvia_no_llevan_color_de_alerta(monkeypatch):
    """Mientras no haya umbrales, 1 y 29 días sin lluvia se ven igual."""
    base = {"fecha_corte": pd.Timestamp("2026-12-01"), "n_validos": 30,
            "n_estaciones": 1, "media_cal": 10.0, "no_calculable": None}
    filas = [{**base, "indicador": "DSL_dias", "valor": v,
              "valor_equivalente": v} for v in (1.0, 10.0, 29.0)]
    monkeypatch.setattr(T, "_indicadores", lambda _: pd.DataFrame(filas))
    panel = T._panel_cuenca("qgrande")
    dias = panel[panel.index("Días sin lluvia en 30 días"):]
    svg = dias[dias.index("<svg"):dias.index("</svg>")]
    assert svg.count(f'fill="{T.BLANCO}"') == 3
    for rojo_o_azul in ("#dc2626", "#f97316", "#93c5fd"):
        assert rojo_o_azul not in svg


def test_una_grafica_sin_ningun_valor_marca_cada_corte():
    datos = [{"etiqueta": f"{d} dic", "valor": None, "color": T.GRIS_SIN_DATO,
              "titulo": ""} for d in (1, 11)]
    svg = T._barras(datos)
    assert svg.startswith("<svg") and svg.count(">sin dato<") == 2
    assert "nan" not in svg


def _cortes_spi(valores, n_validos=90):
    return pd.DataFrame({
        "fecha_corte": pd.to_datetime(["2026-12-01", "2026-12-11"]),
        "valor": valores, "n_validos": n_validos})


def test_tarjeta_spi_muestra_el_ultimo_calculado():
    t = T._tarjeta_spi(_cortes_spi([-2.04, -1.37]), 90)
    assert "SPI-90 días" in t and "-1.37" in t and "Moderadamente seco" in t
    assert "13 sep 2026 – 11 dic 2026" in t


def test_tarjeta_spi_sin_ningun_valor():
    t = T._tarjeta_spi(_cortes_spi([None, None], 42), 90)
    assert "Sin dato" in t and "42 días con registro de 90" in t


def test_la_leyenda_del_spi_va_despues_del_de_90(monkeypatch):
    base = {"n_estaciones": 1, "media_cal": 700.0, "valor_bruto": 500.0,
            "no_calculable": None, "n_validos": 90, "valor": -1.0,
            "fecha_corte": pd.Timestamp("2026-12-11")}
    filas = [{**base, "indicador": i} for i in ("SPI", "SPI_90", "DSL_dias")]
    monkeypatch.setattr(T, "_indicadores", lambda _: pd.DataFrame(filas))
    panel = T._panel_cuenca("tapias")
    orden = [panel.index(x) for x in ("SPI de 30 días", "SPI de 90 días",
                                      'class="leyenda cat"', "Días sin lluvia en")]
    assert orden == sorted(orden)
    assert panel.count('class="leyenda cat"') == 1
    assert panel.count('class="tar"') == 3
