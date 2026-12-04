"""
corp_enso.py
------------
Descarga el ONI y el RONI del Climate Prediction Center de la NOAA y mantiene
data/enso/oni_roni.csv.

El archivo se alimenta, no se reescribe: cada corrida agrega las temporadas
nuevas y conserva las que ya estaban. Eso permite dos cosas.

La primera es dejar pronosticos en el mismo archivo, marcados con
tipo=pronostico, mientras llega el valor observado. Cuando el CPC publica la
observacion de esa temporada, la observacion reemplaza al pronostico sin
intervencion. Los pronosticos no se descargan: el CPC no los publica en un
formato legible por maquina, asi que se escriben a mano en el CSV. Por eso los
YAML traen usar_pronostico_en_calculo en false: entran al tablero, no al
calculo.

La segunda es que queda registro de cuando se consulto cada valor. El ONI es
un promedio movil de tres meses sobre ERSST y el CPC advierte que los ultimos
valores pueden cambiar; con fecha_consulta se puede ver si un numero del
tablero quedo viejo.

Unidad temporal: el CPC publica por temporada de tres meses (DJF, JFM, ...).
Se guarda tambien el mes central, que es la fecha con la que se cruza contra
los cortes del indicador.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-04
"""

from __future__ import annotations

import urllib.error
import urllib.request
from datetime import date
from io import StringIO
from pathlib import Path

import pandas as pd

# ── Configuracion (editar aqui) ────────────────────────────────────────────
URL_ONI = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
URL_RONI = "https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt"

# Nombre genérico de cliente: no se envían datos personales a la NOAA.
AGENTE = "drought-dashboard/1.0 (+hydrological monitoring)"
INTENTOS = 3
TIEMPO_LIMITE_S = 60

ARCHIVO = "data/enso/oni_roni.csv"

# Temporada de tres meses -> mes central. El ano que publica el CPC es el del
# mes central, no el del primer mes: DJF 1950 es dic-1949 a feb-1950, centrado
# en enero de 1950.
TEMPORADAS = {
    "DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6,
    "JJA": 7, "JAS": 8, "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12,
}

COLUMNAS = ["fecha_central", "anio", "temporada", "oni", "roni", "tipo",
            "fecha_consulta"]


def raiz_proyecto() -> Path:
    """Raiz de dashboard_sequia, sea desde donde se ejecute."""
    return Path(__file__).resolve().parents[2]


def _descargar(url: str) -> str:
    """Trae un archivo de texto con reintentos.

    Args:
        url: direccion del archivo.

    Returns:
        El contenido como texto.

    Raises:
        RuntimeError: si se agotan los intentos.
    """
    ultimo: Exception | None = None
    for n in range(1, INTENTOS + 1):
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
        try:
            with urllib.request.urlopen(req, timeout=TIEMPO_LIMITE_S) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:                       # red, timeout, HTTP
            ultimo = e
            print(f"    intento {n}/{INTENTOS} fallo: {e}")
    raise RuntimeError(f"No se pudo descargar {url}: {ultimo}")


def _leer_tabla(texto: str, columna: str) -> pd.DataFrame:
    """Convierte una tabla del CPC en un DataFrame.

    Las dos tablas tienen encabezado y columnas separadas por espacios, pero
    distinto numero de columnas: oni.ascii.txt trae TOTAL y ANOM, RONI solo
    ANOM. Se toma siempre ANOM, que es la anomalia.

    Args:
        texto: contenido del archivo.
        columna: nombre con el que se guarda la anomalia ("oni" o "roni").

    Returns:
        DataFrame con anio, temporada, mes central y el valor.

    Raises:
        ValueError: si la tabla no trae las columnas esperadas.
    """
    df = pd.read_csv(StringIO(texto), sep=r"\s+")
    df.columns = [c.strip().upper() for c in df.columns]
    for esperada in ("SEAS", "YR", "ANOM"):
        if esperada not in df.columns:
            raise ValueError(
                f"La tabla del CPC no trae la columna {esperada}; "
                f"encontradas: {list(df.columns)}. Reviso si cambio el formato.")

    df = df.rename(columns={"SEAS": "temporada", "YR": "anio",
                            "ANOM": columna})
    df["temporada"] = df["temporada"].astype(str).str.strip().str.upper()
    df = df[df["temporada"].isin(TEMPORADAS)]
    df["anio"] = pd.to_numeric(df["anio"], errors="coerce").astype("Int64")
    df[columna] = pd.to_numeric(df[columna], errors="coerce")
    df["fecha_central"] = pd.to_datetime(dict(
        year=df["anio"].astype(int),
        month=df["temporada"].map(TEMPORADAS),
        day=1))
    return df[["fecha_central", "anio", "temporada", columna]].dropna(
        subset=[columna])


def descargar_observado() -> pd.DataFrame:
    """Descarga el ONI y el RONI observados y los une por temporada.

    Returns:
        DataFrame con una fila por temporada, tipo=observado.
    """
    print("  ONI  <-", URL_ONI)
    oni = _leer_tabla(_descargar(URL_ONI), "oni")
    print(f"    {len(oni)} temporadas, hasta "
          f"{oni['temporada'].iloc[-1]} {int(oni['anio'].iloc[-1])}")

    print("  RONI <-", URL_RONI)
    roni = _leer_tabla(_descargar(URL_RONI), "roni")
    print(f"    {len(roni)} temporadas, hasta "
          f"{roni['temporada'].iloc[-1]} {int(roni['anio'].iloc[-1])}")

    df = oni.merge(roni[["fecha_central", "roni"]], on="fecha_central",
                   how="outer").sort_values("fecha_central")
    df["tipo"] = "observado"
    df["fecha_consulta"] = date.today().isoformat()
    return df[COLUMNAS]


def actualizar(nuevo: pd.DataFrame, ruta: Path) -> pd.DataFrame:
    """Funde lo descargado con lo que ya estaba en el archivo.

    Regla: para una misma temporada, lo observado manda sobre el pronostico.
    Asi un pronostico escrito a mano desaparece solo cuando el CPC publica el
    dato real, sin que haya que borrarlo.

    Args:
        nuevo: lo recien descargado (todo tipo=observado).
        ruta: archivo CSV acumulado.

    Returns:
        La tabla final, ordenada por fecha.
    """
    if ruta.exists():
        viejo = pd.read_csv(ruta, parse_dates=["fecha_central"])
        faltantes = [c for c in COLUMNAS if c not in viejo.columns]
        if faltantes:
            raise ValueError(
                f"{ruta.name} no tiene las columnas {faltantes}. "
                "Si el formato cambio, mover el archivo y volver a correr.")
        juntos = pd.concat([viejo[COLUMNAS], nuevo], ignore_index=True)
    else:
        juntos = nuevo.copy()

    # observado primero, para que drop_duplicates se quede con el
    juntos["_orden"] = (juntos["tipo"] != "observado").astype(int)
    juntos = (juntos.sort_values(["fecha_central", "_orden"])
                    .drop_duplicates(subset="fecha_central", keep="first")
                    .drop(columns="_orden")
                    .sort_values("fecha_central")
                    .reset_index(drop=True))
    return juntos


def main() -> None:
    """Actualiza data/enso/oni_roni.csv."""
    ruta = raiz_proyecto() / ARCHIVO
    ruta.parent.mkdir(parents=True, exist_ok=True)

    antes = len(pd.read_csv(ruta)) if ruta.exists() else 0
    df = actualizar(descargar_observado(), ruta)
    df.to_csv(ruta, index=False)

    obs = df[df["tipo"] == "observado"]
    pron = df[df["tipo"] == "pronostico"]
    ultima = obs.iloc[-1]
    print(f"\n  {len(df)} filas ({antes} antes): {len(obs)} observadas, "
          f"{len(pron)} de pronostico")
    print(f"  ultimo observado: {ultima['temporada']} "
          f"{int(ultima['anio'])}  ONI {ultima['oni']:+.2f}  "
          f"RONI {ultima['roni']:+.2f}")
    if pron.empty:
        print("  sin pronosticos. Para agregarlos, anadir filas al CSV con "
              "tipo=pronostico; los reemplaza solo el observado cuando salga.")
    print(f"  -> {ARCHIVO}")


if __name__ == "__main__":
    main()
