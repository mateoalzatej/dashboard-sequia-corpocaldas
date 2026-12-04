"""
corp_thiessen.py
----------------
Pesos de Thiessen dinamicos y serie areal de precipitacion.

"Dinamicos" quiere decir que los poligonos se recalculan con el subconjunto de
estaciones que tiene dato cada dia, no que se renormalicen unos pesos fijos.
No es lo mismo: si cae una estacion, el area que atendia no se reparte en
proporcion a los pesos de las demas, se reparte segun quien quede mas cerca de
cada punto del terreno. Renormalizar da otro numero.

Con una sola estacion disponible el peso es 1 y se usa esa serie directa, que
es la regla acordada. Con ninguna, el dia queda en NaN: no se rellena.

RELACION CON EL PIPELINE DEL 387: este modulo reemplaza a
_calcular_pesos_thiessen() y _ponderar_series() de
pipeline_sequia/modulos/corp_preprocesamiento.py. Cambian tres cosas.
  1. Aquel calcula los pesos una sola vez con la lista de estaciones
     configurada, y ante un dia incompleto los RENORMALIZA (fusion_estricta
     en False) o anula el dia (en True). Aqui se recalcula el Voronoi con las
     estaciones que haya. No dan el mismo numero: ver
     test_dinamico_no_es_renormalizar.
  2. Aquel trabaja en EPSG:4326 y mide areas en grados cuadrados; aqui se
     proyecta a metros, que es el SRC de trabajo del proyecto.
  3. Aquel empareja cada celda con su punto recorriendo y midiendo
     distancias; shapely 2.1 lo hace directo con ordered=True.
El pipeline tambien aplica correccion altitudinal, pero solo a la
temperatura, no a la precipitacion; aqui no se calcula temperatura.

Toda la geometria se trabaja en EPSG:9377 (metros) para que las areas sean
correctas. Las estaciones pueden estar fuera de la cuenca; el diagrama de
Voronoi cubre el plano y lo que importa es el recorte contra la cuenca.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-04
"""

from __future__ import annotations

from typing import Mapping

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiPoint, Point
from shapely.geometry.base import BaseGeometry

EPSG_TRABAJO = 9377
TOLERANCIA_AREA = 1e-6     # pesos por debajo de esto se consideran nulos


def pesos_thiessen(cuenca: BaseGeometry,
                   puntos: Mapping[str, Point]) -> dict[str, float]:
    """Calcula el peso de cada estacion como fraccion del area de la cuenca.

    Args:
        cuenca: poligono de la cuenca en EPSG:9377.
        puntos: {nombre de estacion: Point en EPSG:9377}.

    Returns:
        {nombre: peso}, con los pesos sumando 1. Vacio si no hay estaciones.
        Una estacion cuyo poligono no toca la cuenca recibe peso 0.

    Raises:
        ValueError: si el area de la cuenca es nula.
    """
    if not puntos:
        return {}

    area_total = cuenca.area
    if area_total <= 0:
        raise ValueError("El poligono de la cuenca tiene area nula")

    nombres = list(puntos)
    if len(nombres) == 1:
        return {nombres[0]: 1.0}

    # extend_to generoso: si una estacion queda lejos, su celda tiene que
    # alcanzar a cubrir la cuenca completa.
    minx, miny, maxx, maxy = cuenca.bounds
    diagonal = float(np.hypot(maxx - minx, maxy - miny))
    marco = shapely.box(minx, miny, maxx, maxy).buffer(2 * diagonal + 1000)

    celdas = shapely.voronoi_polygons(
        MultiPoint([puntos[n] for n in nombres]),
        extend_to=marco, ordered=True,
    )
    celdas = list(shapely.get_parts(celdas))
    if len(celdas) != len(nombres):
        raise ValueError(
            f"Voronoi devolvio {len(celdas)} celdas para {len(nombres)} "
            "estaciones; revisar si hay estaciones duplicadas en el mismo punto"
        )

    crudos = {n: cuenca.intersection(c).area / area_total
              for n, c in zip(nombres, celdas)}

    # El recorte deberia sumar exactamente el area de la cuenca; se normaliza
    # para absorber el error numerico del recorte.
    suma = sum(crudos.values())
    if suma <= 0:
        raise ValueError(
            "Ninguna celda de Voronoi intersecta la cuenca: revisar que el "
            "poligono y las estaciones esten en el mismo sistema de referencia"
        )
    return {n: (0.0 if v / suma < TOLERANCIA_AREA else v / suma)
            for n, v in crudos.items()}


def serie_areal(series: Mapping[str, pd.Series], cuenca: BaseGeometry,
                puntos: Mapping[str, Point]
                ) -> tuple[pd.Series, pd.DataFrame]:
    """Combina las series de varias estaciones en una serie areal diaria.

    Para cada dia se mira que estaciones tienen dato y se pondera con los pesos
    de ese subconjunto. Los pesos se calculan una vez por subconjunto distinto
    -no una vez por dia-, porque en la practica los subconjuntos son pocos.

    Args:
        series: {nombre: serie diaria}.
        cuenca: poligono en EPSG:9377.
        puntos: {nombre: Point en EPSG:9377}.

    Returns:
        Par (serie areal diaria, tabla de subconjuntos con sus pesos y cuantos
        dias aplico cada uno). La tabla es para poder auditar un valor
        despues: sin ella no se sabe con que pesos se calculo un corte.
    """
    nombres = [n for n in series if n in puntos]
    faltan = [n for n in series if n not in puntos]
    if faltan:
        raise ValueError(f"Sin coordenadas para: {faltan}")
    if not nombres:
        return pd.Series(dtype=float), pd.DataFrame()

    datos = pd.DataFrame({n: series[n] for n in nombres}).sort_index()
    datos = datos.asfreq("D")

    disponibles = datos.notna()
    # firma del subconjunto disponible cada dia
    firma = disponibles.apply(
        lambda f: frozenset(c for c in nombres if f[c]), axis=1)

    areal = pd.Series(np.nan, index=datos.index, name="precipitacion")
    filas = []

    for sub in sorted(set(firma), key=lambda s: (-len(s), sorted(s))):
        dias = firma == sub
        if not sub:
            filas.append({"estaciones": "(ninguna)", "n_estaciones": 0,
                          "n_dias": int(dias.sum()), "pesos": ""})
            continue
        w = pesos_thiessen(cuenca, {n: puntos[n] for n in sub})
        orden = sorted(sub)
        vals = datos.loc[dias, orden].to_numpy()
        pesos = np.array([w[n] for n in orden])
        areal.loc[dias] = vals @ pesos
        filas.append({
            "estaciones": " + ".join(orden),
            "n_estaciones": len(sub),
            "n_dias": int(dias.sum()),
            "pesos": "; ".join(f"{n}={w[n]:.4f}" for n in orden),
        })

    return areal, pd.DataFrame(filas)
