"""
corp_config.py
--------------
Lee y valida los YAML de configuracion de cuenca, y carga las series que
alimentan el calculo: la de calibracion (climatologia del IDEAM, en
data/historico/) y las operativas (lo que bajo corp_cdiac.py a
data/processed/).

El YAML es la unica fuente de los parametros metodologicos. Nada de lo que
define un resultado -periodo de calibracion, largo de ventana, umbrales,
dias de corte- vive en el codigo del calculo.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-03
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import yaml

# Formatos de los archivos historicos. Se declaran aqui y no se adivinan:
# que una fecha se lea al reves cambia la climatologia en silencio.
FORMATOS: dict[str, dict[str, Any]] = {
    "csv_qgrande": {"dia_primero": True, "nulos": ["#N/D", "#N/A", "NA", ""]},
    "csv_tapias": {"dia_primero": True, "nulos": ["#N/D", "#N/A", "NA", ""]},
}

DIAS_MES_VALIDOS = range(1, 29)   # 29-31 no existen en todos los meses


def raiz_proyecto() -> Path:
    """Raiz de dashboard_sequia, sea desde donde se ejecute.

    Returns:
        Ruta absoluta a la carpeta que contiene config/, data/ y src/.
    """
    return Path(__file__).resolve().parents[2]


# ── Lectura y validacion del YAML ──────────────────────────────────────────
def cargar_cuenca(cuenca_id: str) -> dict[str, Any]:
    """Lee config/<cuenca_id>.yaml y lo valida.

    Args:
        cuenca_id: identificador de la cuenca, p. ej. "qgrande".

    Returns:
        El diccionario de configuracion, con las rutas ya absolutas.

    Raises:
        FileNotFoundError: si no existe el YAML o el archivo historico.
        ValueError: si falta una clave o un valor esta fuera de rango.
    """
    ruta = raiz_proyecto() / "config" / f"{cuenca_id}.yaml"
    if not ruta.exists():
        raise FileNotFoundError(f"No existe la configuracion: {ruta}")

    with ruta.open(encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    _validar(cfg, cuenca_id, ruta)
    cfg["_ruta_yaml"] = ruta
    cfg["calibracion"]["_archivo_abs"] = (
        raiz_proyecto() / cfg["calibracion"]["archivo"])
    return cfg


def _validar(cfg: Any, cuenca_id: str, ruta: Path) -> None:
    """Comprueba que la configuracion tenga lo necesario y sea coherente.

    Args:
        cfg: contenido del YAML ya deserializado.
        cuenca_id: identificador esperado.
        ruta: ruta del YAML, solo para los mensajes de error.

    Raises:
        ValueError: ante cualquier inconsistencia.
        FileNotFoundError: si el historico declarado no existe.
    """
    def exigir(cond: bool, mensaje: str) -> None:
        if not cond:
            raise ValueError(f"{ruta.name}: {mensaje}")

    exigir(isinstance(cfg, dict), "el YAML no contiene un diccionario")
    for seccion in ("cuenca", "calibracion", "ventanas", "confianza",
                    "indicadores"):
        exigir(seccion in cfg, f"falta la seccion '{seccion}'")

    exigir(cfg["cuenca"].get("id") == cuenca_id,
           f"cuenca.id es '{cfg['cuenca'].get('id')}' y el archivo se llama "
           f"'{cuenca_id}.yaml'")

    cal = cfg["calibracion"]
    for clave in ("archivo", "formato", "anios", "estaciones_ppt"):
        exigir(clave in cal, f"falta calibracion.{clave}")
    exigir(cal["formato"] in FORMATOS,
           f"formato '{cal['formato']}' no reconocido; conocidos: "
           f"{sorted(FORMATOS)}")
    anios = cal["anios"]
    exigir(isinstance(anios, list) and len(anios) == 2,
           "calibracion.anios debe ser [inicio, fin]")
    exigir(int(anios[0]) < int(anios[1]),
           f"calibracion.anios al reves: {anios}")
    exigir(len(cal["estaciones_ppt"]) >= 1,
           "calibracion.estaciones_ppt esta vacia: sin climatologia no hay SPI")
    for est in cal["estaciones_ppt"]:
        exigir("columna" in est,
               f"la estacion de calibracion '{est.get('nombre')}' no declara "
               "la columna del CSV")

    v = cfg["ventanas"]
    for clave in ("dias", "min_validos_frac", "cortes_dias_mes",
                  "min_anios_calibracion", "escalar_faltantes",
                  "spi_adicionales"):
        exigir(clave in v, f"falta ventanas.{clave}")
    exigir(int(v["dias"]) > 0, "ventanas.dias debe ser positivo")
    exigir(isinstance(v["escalar_faltantes"], bool),
           "ventanas.escalar_faltantes debe ser true o false: "
           f"{v['escalar_faltantes']!r}")
    extra = v["spi_adicionales"]
    exigir(isinstance(extra, list)
           and all(isinstance(d, int) and d > 0 for d in extra)
           and int(v["dias"]) not in extra,
           "ventanas.spi_adicionales debe ser una lista de dias, sin repetir "
           f"ventanas.dias; vacia [] si no hay: {extra!r}")
    exigir(0 < float(v["min_validos_frac"]) <= 1,
           f"ventanas.min_validos_frac fuera de (0, 1]: {v['min_validos_frac']}")
    exigir(all(int(d) in DIAS_MES_VALIDOS for d in v["cortes_dias_mes"]),
           f"ventanas.cortes_dias_mes debe estar entre 1 y 28: "
           f"{v['cortes_dias_mes']}")
    q = (cfg["confianza"] or {}).get("cuantil_faltantes")
    exigir(q is not None, "falta confianza.cuantil_faltantes")
    exigir(0 < float(q) <= 1,
           f"confianza.cuantil_faltantes fuera de (0, 1]: {q}")
    n_anios = int(anios[1]) - int(anios[0]) + 1
    exigir(int(v["min_anios_calibracion"]) <= n_anios,
           f"ventanas.min_anios_calibracion ({v['min_anios_calibracion']}) es "
           f"mayor que los anios del periodo de calibracion ({n_anios}): "
           "ningun corte podria calcularse")

    archivo = raiz_proyecto() / cal["archivo"]
    if not archivo.exists():
        raise FileNotFoundError(
            f"{ruta.name} declara calibracion.archivo = {cal['archivo']}, "
            f"que no existe en {archivo}")


def min_validos(cfg: dict[str, Any]) -> int:
    """Dias con dato que exige la ventana, derivado de la fraccion del YAML.

    Args:
        cfg: configuracion de la cuenca.

    Returns:
        Numero entero de dias, redondeado hacia arriba.
    """
    import math
    v = cfg["ventanas"]
    return math.ceil(float(v["min_validos_frac"]) * int(v["dias"]))


def con_ventana(cfg: dict[str, Any], dias: int) -> dict[str, Any]:
    """Copia de la configuracion con otro largo de ventana.

    Todo lo que depende de la ventana (minimo de dias, cortes, motivos) se
    deduce de cfg["ventanas"]["dias"], asi que con cambiarlo basta.
    """
    return {**cfg, "ventanas": {**cfg["ventanas"], "dias": int(dias)}}


# ── Series ─────────────────────────────────────────────────────────────────
def serie_calibracion(cfg: dict[str, Any]) -> pd.Series:
    """Carga la serie diaria de precipitacion de calibracion.

    Devuelve la serie COMPLETA del archivo, no solo los anios de calibracion:
    el recorte al periodo lo hace muestra_calibracion() corte por corte, y
    tener el resto permite comparar periodos sin volver a leer nada.

    Args:
        cfg: configuracion ya validada por cargar_cuenca().

    Returns:
        Serie diaria indexada por fecha, en mm.
    """
    cal = cfg["calibracion"]
    fmt = FORMATOS[cal["formato"]]
    columna = cal["estaciones_ppt"][0]["columna"]

    df = pd.read_csv(cal["_archivo_abs"], na_values=fmt["nulos"])
    if columna not in df.columns:
        raise ValueError(
            f"{cal['archivo']} no tiene la columna '{columna}'. "
            f"Columnas disponibles: {list(df.columns)}")

    fechas = pd.to_datetime(df["date"], dayfirst=fmt["dia_primero"],
                            errors="coerce")
    s = pd.Series(pd.to_numeric(df[columna], errors="coerce").to_numpy(),
                  index=fechas, name=columna)
    return s[s.index.notna()].sort_index()


def series_operativas(cfg: dict[str, Any],
                      variable: str = "precipitacion") -> dict[str, pd.Series]:
    """Carga las series diarias operativas de las estaciones de la cuenca.

    Lee data/estaciones/estaciones_simac.csv, se queda con las filas de esta
    cuenca, y para cada una abre el diario que dejo
    corp_cdiac.py. Una estacion sin archivo se omite con aviso: la regla es
    que si no hay dato, el indicador no se calcula, no que se reemplace.

    Args:
        cfg: configuracion de la cuenca.
        variable: variable a cargar.

    Returns:
        Diccionario {nombre de estacion: serie diaria}. Vacio si ninguna
        estacion tiene datos en disco.
    """
    raiz = raiz_proyecto()
    cuenca_id = cfg["cuenca"]["id"]
    inv = pd.read_csv(raiz / "data" / "estaciones" / "estaciones_simac.csv",
                      dtype={"station_sk": "Int64"})
    sel = inv[(inv["cuenca"] == cuenca_id)
              & (inv["variable"] == variable)]

    series: dict[str, pd.Series] = {}
    for _, fila in sel.iterrows():
        ruta = (raiz / "data" / "processed"
                / f"diario_{int(fila['station_sk'])}_{variable}.csv")
        if not ruta.exists():
            print(f"    sin datos en disco: {fila['nombre']} ({ruta.name})")
            continue
        df = pd.read_csv(ruta, parse_dates=["fecha"], index_col="fecha")
        series[str(fila["nombre"])] = df[variable].sort_index()
    return series


# ── Geometria ──────────────────────────────────────────────────────────────
def poligono_cuenca(cfg: dict[str, Any]):
    """Carga el poligono de la cuenca reproyectado a EPSG:9377.

    Args:
        cfg: configuracion ya validada por cargar_cuenca().

    Returns:
        Geometria unica (union de las partes del archivo) en EPSG:9377.

    Raises:
        ValueError: si el YAML no declara poligono.
        FileNotFoundError: si el archivo no existe.
    """
    import geopandas as gpd

    rel = cfg["cuenca"].get("poligono")
    if not rel:
        raise ValueError(
            f"{cfg['cuenca']['id']}: cuenca.poligono esta vacio; sin el "
            "limite de la cuenca no se pueden calcular pesos de Thiessen")
    ruta = raiz_proyecto() / rel
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el poligono declarado: {ruta}")
    return gpd.read_file(ruta).to_crs(9377).union_all()


def puntos_estaciones(cfg: dict[str, Any],
                      variable: str = "precipitacion") -> dict[str, Any]:
    """Coordenadas de las estaciones de la cuenca, proyectadas a EPSG:9377.

    Args:
        cfg: configuracion de la cuenca.
        variable: variable de interes.

    Returns:
        {nombre de estacion: shapely.Point en EPSG:9377}. Omite las filas sin
        coordenadas, avisando.
    """
    import geopandas as gpd

    inv = pd.read_csv(
        raiz_proyecto() / "data" / "estaciones" / "estaciones_simac.csv",
        dtype={"station_sk": "Int64"})
    sel = inv[(inv["cuenca"] == cfg["cuenca"]["id"])
              & (inv["variable"] == variable)]
    sel = sel.dropna(subset=["lon", "lat"])
    if sel.empty:
        return {}
    g = gpd.GeoSeries(gpd.points_from_xy(sel["lon"], sel["lat"]),
                      crs=4326).to_crs(9377)
    return {str(n): p for n, p in zip(sel["nombre"], g)}
