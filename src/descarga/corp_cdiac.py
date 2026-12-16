"""
corp_cdiac.py
-------------
Descarga series hidrometeorologicas del CDIAC (SIMAC) y las agrega a valores
diarios, listos para el calculo del SPI.

El CDIAC entrega registros cada cinco minutos (288 por dia). Este modulo:
  1. lee las estaciones de data/estaciones/estaciones_simac.csv
  2. consulta la API por estacion y variable, desde el ultimo dato que ya
     tengamos en disco hasta la fecha mas reciente disponible
  3. guarda el crudo de cinco minutos en data/raw/ (nunca se vuelve a bajar)
  4. agrega a diario en data/processed/, marcando como NaN los dias con
     muy pocos registros

Reemplaza la parte de CDIAC del notebook Descarga_Web.ipynb (Franklin Andres
Lizarazo Munoz), que hacia lo mismo manejando Firefox con Selenium.

Proyecto : Corpocaldas
Linea    : sequia
Autor    : Mateo
Fecha    : 2026-12-03
"""

from __future__ import annotations

import functools
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# ── Configuracion (editar aqui) ────────────────────────────────────────────
# Rango de descarga.
#
# FECHA_INICIO en None: cada serie sigue desde el ultimo dato que ya tenga en
#   data/raw/. Si no hay nada en disco todavia, arranca DIAS_HISTORIA_INICIAL
#   dias atras y no desde que se instalo la estacion, porque el SPI solo
#   necesita la ventana de 30 dias que termina en el corte: la calibracion
#   sale del historico del IDEAM, no de estas series.
#   Para traer la serie larga -el analisis de sesgo entre la climatologia del
#   IDEAM y las estaciones del SIMAC- se pone aqui una fecha explicita.
#
# FECHA_FIN en None: hasta ayer. Ayer y no hoy porque el dia en curso siempre
#   esta incompleto, y un dia a medias subestima la lluvia.
FECHA_INICIO: str | None = None
FECHA_FIN: str | None = None

# Cuanta historia traer la primera vez, cuando data/raw/ esta vacio. 400 dias
# alcanzan para un ano largo de cortes sin pedir 14 anos de registros de cinco
# minutos.
DIAS_HISTORIA_INICIAL: int = 400

# Cuencas a procesar. Se consultan TODAS sus estaciones en cada corrida: una
# que no reporta no aporta dias y queda fuera sola, y cuando vuelve a reportar
# entra sola. No hay una lista de activas que mantener a mano.
CUENCAS: tuple[str, ...] = ("qgrande", "tapias")

# Fraccion minima de los registros esperados del dia para darlo por valido.
# Los esperados salen de measurements_per_day del catalogo; si viene vacio se
# usa REGISTROS_DIA_DEFECTO.
MIN_REGISTROS_DIA_FRAC: float = 0.8
REGISTROS_DIA_DEFECTO: int = 288

# Valores que una estacion emite pero que no son una medicion: codigos de
# error, topes del sensor, constantes de fabrica. Se anulan al agregar a
# diario, no al descargar: data/raw/ guarda lo que entrego la API, sin tocar.
#
# El 76.12 de la estacion Rio Tapias esta verificado (2026-12-04): aparece
# como minimo exacto todos los dias, y la fraccion de lecturas clavadas ahi
# paso del 0-12 % a comienzos de noviembre de 2026 al 62-92 % desde el 24.
# El nivel real de ese rio esta entre 200 y 240 cm. El sensor se esta danando.
VALORES_ESPURIOS: dict[tuple[int, str], tuple[float, ...]] = {
    (63, "nivel"): (76.12,),
    (63, "caudal"): (0.76,),     # es nivel/100, hereda el mismo tope
}

# Como se agrega cada variable al pasar de cinco minutos a dia.
# La precipitacion del CDIAC es el acumulado del intervalo (valores multiplos
# de 0.2 mm, la resolucion del balancin), por eso se suma.
AGREGACION: dict[str, str] = {
    "precipitacion": "suma",
    "caudal": "media",
    "nivel": "media",
}

# Tamano de pagina y reintentos. La pagina alta es importante: con 288
# registros diarios, un mes son ~8600 registros.
POR_PAGINA: int = 5000
INTENTOS_MAX: int = 4
ESPERA_REINTENTO_S: float = 5.0
DIAS_POR_PETICION: int = 31            # se trocea el rango para no pedir de mas

# ── Constantes de la API ───────────────────────────────────────────────────
BASE = "https://cdiac.manizales.unal.edu.co/etl-cdiac/api/querySystem"
URL_DATOS = f"{BASE}/getHydrometeorologicalDataByStation"
URL_LOGIN = f"{BASE}/login"

# OJO con que se guarda aqui. El campo se llama "token" en la peticion, pero
# la API lo acepta con contenidos muy distintos: un JWT vencido hace anos
# funciono igual que la cadena "usuario,contrasena". Todo indica que el
# servidor no lo valida.
#
# Por eso NO hay que poner aqui usuario y contrasena reales: si el campo no se
# verifica, guardar credenciales de verdad solo agrega riesgo sin agregar
# acceso. Lo pasado se queda en este archivo, que git ignora y nunca se
# versiono.
#
# Se lee de la variable de entorno CDIAC_TOKEN o del archivo local.
ENV_TOKEN = "CDIAC_TOKEN"
ARCHIVO_TOKEN = "config/cdiac_credenciales.txt"
ARCHIVO_TOKEN_VIEJO = "config/cdiac_token.txt"   # nombre anterior
ENV_USUARIO, ENV_CLAVE = "CDIAC_USUARIO", "CDIAC_CLAVE"


# ── Rutas ──────────────────────────────────────────────────────────────────
def raiz_proyecto() -> Path:
    """Devuelve la raiz de dashboard_sequia, sea desde donde se ejecute.

    Returns:
        Ruta absoluta a la carpeta que contiene config/, data/ y src/.
    """
    return Path(__file__).resolve().parents[2]


# ── Credenciales ───────────────────────────────────────────────────────────
def obtener_token() -> str:
    """Obtiene el token de la API.

    Busca primero la variable de entorno, luego el archivo local, y como
    ultimo recurso intenta autenticarse con usuario y clave.

    Returns:
        El token como cadena.

    Raises:
        RuntimeError: si no hay forma de conseguirlo.
    """
    token = os.environ.get(ENV_TOKEN, "").strip()
    if token:
        return token

    for nombre in (ARCHIVO_TOKEN, ARCHIVO_TOKEN_VIEJO):
        candidata = raiz_proyecto() / nombre
        if candidata.exists():
            token = candidata.read_text(encoding="utf-8").strip()
            if token:
                if nombre == ARCHIVO_TOKEN_VIEJO:
                    print(f"  aviso: {nombre} quedo con el nombre anterior; "
                          f"conviene renombrarlo a {ARCHIVO_TOKEN}")
                return token

    usuario = os.environ.get(ENV_USUARIO, "").strip()
    clave = os.environ.get(ENV_CLAVE, "").strip()
    if usuario and clave:
        return _login(usuario, clave)

    # Se nombra el archivo vigente, no el que quedo de ultimo en el bucle.
    esperado = raiz_proyecto() / ARCHIVO_TOKEN
    raise RuntimeError(
        f"Falta el valor del campo 'token' del CDIAC. Dos formas de darlo:\n"
        f"  1) escribirlo en {esperado}, en una sola linea\n"
        f"  2) exportar la variable de entorno {ENV_TOKEN}\n"
        "Sale de la pestana Red del navegador, en el cuerpo de la consulta.\n"
        "NO poner ahi usuario y contrasena reales: todo indica que el servidor "
        "no valida este campo, asi que guardar credenciales de verdad agrega "
        "riesgo sin agregar acceso."
    )


def _login(usuario: str, clave: str) -> str:
    """Autentica contra la API y devuelve el token.

    El nombre exacto de los campos del formulario no esta documentado, asi que
    se prueban las variantes habituales y se informa cual sirvio.

    Args:
        usuario: usuario del CDIAC.
        clave: contrasena del CDIAC.

    Returns:
        El token emitido.

    Raises:
        RuntimeError: si ninguna variante funciona.
    """
    for campos in (("user", "password"), ("username", "password"),
                   ("email", "password"), ("usuario", "clave")):
        try:
            r = _post(URL_LOGIN, {campos[0]: usuario, campos[1]: clave},
                      intentos=1)
        except Exception:
            continue
        for llave in ("token", "access_token", "jwt"):
            if isinstance(r, dict) and r.get(llave):
                print(f"  login correcto con los campos {campos}")
                return str(r[llave])
    raise RuntimeError(
        "El login no funciono con ninguna variante de campos conocida. "
        f"Pega el token a mano en {raiz_proyecto() / ARCHIVO_TOKEN}."
    )


# ── Transporte ─────────────────────────────────────────────────────────────
def _post(url: str, payload: dict[str, Any],
          intentos: int = INTENTOS_MAX) -> Any:
    """Hace un POST con cuerpo JSON y reintentos.

    El notebook original reintentaba en un `while True` sin tope porque la
    pagina a veces tarda. Aqui el tope es explicito.

    Args:
        url: endpoint.
        payload: cuerpo de la peticion.
        intentos: numero maximo de intentos.

    Returns:
        La respuesta ya deserializada.

    Raises:
        RuntimeError: si se agotan los intentos.
    """
    cuerpo = json.dumps(payload).encode("utf-8")
    ultimo: Exception | None = None

    for n in range(1, intentos + 1):
        req = urllib.request.Request(
            url, data=cuerpo,
            headers={"Content-Type": "application/json",
                     "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detalle = e.read().decode("utf-8", "replace")[:200]
            if e.code in (401, 403):
                raise RuntimeError(
                    f"La API respondio {e.code}: el token caduco o no es "
                    f"valido. Renuevalo. Detalle: {detalle}"
                ) from e
            ultimo = RuntimeError(f"el servidor respondio HTTP {e.code}: "
                                  f"{detalle}")
        except urllib.error.URLError as e:
            # Separar "no resolvio el nombre" de "el servidor no contesta" y
            # de "el servidor fallo". Son tres problemas con tres culpables
            # distintos, y el mensaje decide a quien hay que avisarle.
            ultimo = RuntimeError(_diagnostico(url, e.reason))
        except Exception as e:                       # timeout, JSON roto
            ultimo = e

        if n < intentos:
            print(f"    reintento {n}/{intentos - 1} tras {ultimo}")
            time.sleep(ESPERA_REINTENTO_S * n)

    raise RuntimeError(f"Fallaron {intentos} intentos contra {url}: {ultimo}")


@functools.lru_cache(maxsize=1)
def _hay_internet() -> bool:
    """Comprueba si la resolucion de nombres funciona en general.

    Sirve para separar "el CDIAC no responde" de "esta maquina no tiene red".
    El resultado se memoriza: antes se repetia en cada reintento, hasta cuatro
    consultas por fallo.

    Returns:
        True si se resolvio alguno de los nombres de control.
    """
    for nombre in ("one.one.one.one", "dns.google", "www.google.com"):
        try:
            socket.gethostbyname(nombre)
            return True
        except OSError:
            continue
    return False


def _diagnostico(url: str, motivo: object) -> str:
    """Convierte una falla de red en una explicacion con un culpable.

    Args:
        url: direccion que se intento.
        motivo: el atributo `reason` de la excepcion de urllib.

    Returns:
        Texto que dice que fallo y que conviene revisar.
    """
    host = urllib.parse.urlsplit(url).hostname or ""
    if isinstance(motivo, socket.gaierror):
        if _hay_internet():
            return (
                f"No se pudo resolver el nombre '{host}', pero el resto de "
                "internet si responde: es un problema de DNS de esta maquina "
                "o de la red local, no del CDIAC. Comprobar con otro DNS "
                "antes de reportar el servidor como caido."
            )
        return ("No hay conexion a internet: fallo hasta la resolucion de "
                "nombres de prueba.")
    if isinstance(motivo, (TimeoutError, socket.timeout)):
        return (f"'{host}' resolvio pero no contesto a tiempo. Puede ser el "
                "servidor saturado o un cortafuegos.")
    return f"No se pudo conectar con '{host}': {motivo}"


def consultar(station_sk: int, variable: str, inicio: date, fin: date,
              token: str) -> pd.DataFrame:
    """Descarga los registros de cinco minutos de una estacion y variable.

    Trocea el rango en bloques de DIAS_POR_PETICION y pagina cada bloque hasta
    que una pagina llegue incompleta.

    Args:
        station_sk: identificador de la estacion en la API.
        variable: nombre de la variable tal como la espera la API.
        inicio: primer dia a pedir, inclusive.
        fin: ultimo dia a pedir, inclusive.
        token: token de autenticacion.

    Returns:
        DataFrame con columnas fecha_hora y el nombre de la variable. Vacio si
        la estacion no reporto nada en el periodo.
    """
    trozos: list[pd.DataFrame] = []
    bloque_ini = inicio

    while bloque_ini <= fin:
        bloque_fin = min(bloque_ini + timedelta(days=DIAS_POR_PETICION - 1), fin)
        pagina, ultima = 1, None
        while True:
            r = _post(URL_DATOS, {
                "variables": [variable],
                "station_sk": str(station_sk),
                "init_date": bloque_ini.isoformat(),
                "finish_date": bloque_fin.isoformat(),
                "page": pagina,
                "per_page": POR_PAGINA,
                "token": token,
            })
            if isinstance(r, dict):
                datos = r.get("data", [])
                ultima = r.get("last_page") or ultima
            else:
                datos = r or []
            if datos:
                trozos.append(pd.DataFrame(datos))
            # La API es Laravel y declara last_page. Se usa eso en lugar de
            # suponer que una pagina corta es la ultima: si el servidor
            # recortara per_page por su cuenta, esa suposicion cortaria la
            # descarga en la primera pagina y perderia datos en silencio.
            if ultima is not None:
                if pagina >= int(ultima):
                    break
            elif len(datos) < POR_PAGINA:
                break
            pagina += 1
        bloque_ini = bloque_fin + timedelta(days=1)

    if not trozos:
        return pd.DataFrame(columns=["fecha_hora", variable])

    df = pd.concat(trozos, ignore_index=True)

    # Si la respuesta trae registros pero no la columna pedida, df.get()
    # devuelve None y pandas crearia una columna entera de NaN. Eso es
    # indistinguible de una estacion caida, y ya nos costo un diagnostico
    # equivocado: el caudal de Rio Tapias se leyo como "reporte intermitente"
    # cuando en realidad la columna no era la que creiamos.
    if variable not in df.columns:
        raise RuntimeError(
            f"La API devolvio {len(df)} registros para la estacion "
            f"{station_sk} pero ninguna columna '{variable}'. Columnas "
            f"recibidas: {list(df.columns)}. Revisar el nombre de la "
            f"variable contra getVariablesByStation."
        )

    df["fecha_hora"] = pd.to_datetime(
        df["fecha"].astype(str) + " " + df["tiempo"].astype(str),
        errors="coerce",
    )
    df[variable] = pd.to_numeric(df[variable], errors="coerce")
    df = (df.loc[df["fecha_hora"].notna(), ["fecha_hora", variable]]
            .drop_duplicates(subset="fecha_hora")
            .sort_values("fecha_hora")
            .reset_index(drop=True))
    return df


# ── Agregacion a diario ────────────────────────────────────────────────────
def agregar_diario(df: pd.DataFrame, variable: str,
                   registros_esperados: int,
                   station_sk: int | None = None) -> pd.DataFrame:
    """Pasa los registros de cinco minutos a una serie diaria.

    Un dia con menos de MIN_REGISTROS_DIA_FRAC de los registros esperados sale
    como NaN. La distincion importa: el CDIAC usa None para el dato ausente y
    0.0 para "no llovio", asi que un dia incompleto no se puede sumar como si
    los faltantes fueran ceros; eso subestimaria la lluvia e inventaria sequia.

    Args:
        df: salida de consultar(), con fecha_hora y la variable.
        variable: nombre de la columna de valores.
        registros_esperados: registros que deberia traer un dia completo.
        station_sk: estacion, para saber que valores espurios anular.

    Returns:
        DataFrame indexado por fecha con el valor diario y el conteo de
        registros validos, sin huecos de fechas.
    """
    # Un umbral en cero haria que todo dia pase el filtro, y un dia sin un
    # solo registro valido saldria publicado como 0.0 mm: sequia inventada
    # donde solo hay ausencia de dato. El valor viene de measurements_per_day
    # del catalogo del CDIAC, que ya nos ha dado datos equivocados antes.
    if registros_esperados <= 0:
        print(f"    registros_esperados invalido ({registros_esperados}); "
              f"se usa {REGISTROS_DIA_DEFECTO}")
        registros_esperados = REGISTROS_DIA_DEFECTO

    como = AGREGACION.get(variable, "media")
    espurios = VALORES_ESPURIOS.get((station_sk, variable), ())
    if espurios:
        n_antes = df[variable].notna().sum()
        df = df.copy()
        df.loc[df[variable].isin(espurios), variable] = np.nan
        n_fuera = n_antes - df[variable].notna().sum()
        if n_fuera:
            print(f"    anulados {n_fuera} registros espurios "
                  f"({', '.join(str(e) for e in espurios)})")
    if df.empty:
        return pd.DataFrame(columns=[variable, "n_registros"],
                            index=pd.DatetimeIndex([], name="fecha"))

    g = df.assign(fecha=df["fecha_hora"].dt.normalize()).groupby("fecha")
    n = g[variable].count()
    valor = g[variable].sum() if como == "suma" else g[variable].mean()

    minimo = int(np.ceil(MIN_REGISTROS_DIA_FRAC * registros_esperados))
    valor = valor.where(n >= minimo)

    out = pd.DataFrame({variable: valor, "n_registros": n})
    out.index.name = "fecha"
    return out.reindex(pd.date_range(out.index.min(), out.index.max(),
                                     freq="D", name="fecha"))


# ── Entrada y salida en disco ──────────────────────────────────────────────
def cargar_estaciones() -> pd.DataFrame:
    """Lee estaciones_simac.csv y filtra lo que toca descargar.

    Returns:
        DataFrame con una fila por estacion y variable a descargar.
    """
    ruta = raiz_proyecto() / "data" / "estaciones" / "estaciones_simac.csv"
    df = pd.read_csv(ruta, dtype={"station_sk": "Int64"})
    df = df[df["cuenca"].isin(CUENCAS)]
    faltan = df["station_sk"].isna()
    if faltan.any():
        for _, f in df[faltan].iterrows():
            print(f"  omitida (sin station_sk): {f['cuenca']} / {f['nombre']}")
        df = df[~faltan]
    return df.reset_index(drop=True)


def _rutas_salida(sk: int, variable: str) -> tuple[Path, Path]:
    """Devuelve las rutas del crudo y del diario para una estacion-variable."""
    raiz = raiz_proyecto()
    return (raiz / "data" / "raw" / f"cdiac_{sk}_{variable}.csv",
            raiz / "data" / "processed" / f"diario_{sk}_{variable}.csv")


def _ultimo_dia_local(ruta_raw: Path) -> date | None:
    """Ultimo dia presente en el crudo local, o None si no hay archivo."""
    if not ruta_raw.exists():
        return None
    try:
        s = pd.read_csv(ruta_raw, usecols=["fecha_hora"],
                        parse_dates=["fecha_hora"])["fecha_hora"]
        return None if s.empty else s.max().date()
    except Exception:
        return None


def _fusionar_raw(ruta: Path, nuevo: pd.DataFrame,
                  variable: str) -> pd.DataFrame:
    """Une el crudo nuevo con el que ya estaba en disco y lo guarda.

    Args:
        ruta: archivo de crudo.
        nuevo: registros recien descargados.
        variable: columna de valores.

    Returns:
        La serie completa, nueva mas historica.
    """
    if ruta.exists():
        viejo = pd.read_csv(ruta, parse_dates=["fecha_hora"])
        nuevo = pd.concat([viejo, nuevo], ignore_index=True)
    nuevo = (nuevo.drop_duplicates(subset="fecha_hora", keep="last")
                  .sort_values("fecha_hora").reset_index(drop=True))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo.to_csv(ruta, index=False)
    return nuevo


# ── Orquestacion ───────────────────────────────────────────────────────────
def _rango(fila: pd.Series, ruta_raw: Path) -> tuple[date, date] | None:
    """Decide el rango de fechas a pedir para una estacion-variable.

    Returns:
        Par (inicio, fin), o None si ya esta al dia.
    """
    fin = (date.fromisoformat(FECHA_FIN) if FECHA_FIN
           else date.today() - timedelta(days=1))

    if FECHA_INICIO:
        inicio = date.fromisoformat(FECHA_INICIO)
    else:
        ultimo = _ultimo_dia_local(ruta_raw)
        if ultimo is not None:
            inicio = ultimo                      # se repite el ultimo dia:
        else:                                    # pudo quedar incompleto
            # Primera vez: se acota la historia, pero nunca antes de que la
            # estacion existiera. El CSV se edita a mano, asi que una celda
            # vacia no puede tumbar la corrida entera: esta funcion se llama
            # FUERA del try que protege la descarga de cada estacion.
            tope = fin - timedelta(days=DIAS_HISTORIA_INICIAL)
            crudo = fila.get("inicio_operacion")
            try:
                inicio = max(date.fromisoformat(str(crudo)), tope)
            except (ValueError, TypeError):
                print(f"    sin inicio_operacion valido ({crudo!r}); se usan "
                      f"los ultimos {DIAS_HISTORIA_INICIAL} dias")
                inicio = tope
    return None if inicio > fin else (inicio, fin)


def main() -> None:
    """Descarga y agrega todas las estaciones configuradas."""
    token = obtener_token()
    estaciones = cargar_estaciones()
    print(f"{len(estaciones)} series por descargar\n")

    fallidas: list[str] = []
    logradas = 0

    for _, fila in estaciones.iterrows():
        sk = int(fila["station_sk"])
        variable = str(fila["variable"]).strip()
        etiqueta = f"{fila['cuenca']} / {fila['nombre']} / {variable}"
        ruta_raw, ruta_dia = _rutas_salida(sk, variable)

        rango = _rango(fila, ruta_raw)
        if rango is None:
            print(f"[=] {etiqueta}: ya esta al dia")
            continue
        inicio, fin = rango
        print(f"[>] {etiqueta}: {inicio} -> {fin}")

        try:
            nuevo = consultar(sk, variable, inicio, fin, token)
        except Exception as e:
            print(f"    ERROR, se continua con las demas: {e}")
            fallidas.append(etiqueta)
            continue

        if nuevo.empty:
            print("    la API no devolvio ningun registro en el periodo")
            continue

        completo = _fusionar_raw(ruta_raw, nuevo, variable)

        esperados = fila.get("measurements_per_day")
        esperados = (int(esperados) if pd.notna(esperados)
                     else REGISTROS_DIA_DEFECTO)
        diario = agregar_diario(completo, variable, esperados, station_sk=sk)

        ruta_dia.parent.mkdir(parents=True, exist_ok=True)
        diario.to_csv(ruta_dia)

        validos = int(diario[variable].notna().sum())
        logradas += 1
        print(f"    {len(nuevo)} registros nuevos | serie {len(completo)} "
              f"registros | {len(diario)} dias, {validos} validos "
              f"({validos / max(len(diario), 1):.1%})")

    # Que el paso informe lo que de verdad paso. Atrapar el error de cada
    # estacion sirve para no perder las demas, pero si se atrapan TODOS el
    # paso terminaba normal y la bitacora lo anotaba como exito: el 15 de
    # diciembre de 2026 quedo registrado cdiac=True sin haber bajado un solo
    # registro, porque fallo la resolucion del nombre del servidor.
    if fallidas and not logradas:
        raise RuntimeError(
            f"Ninguna de las {len(fallidas)} series se pudo descargar. "
            f"Series: {', '.join(fallidas)}"
        )
    if fallidas:
        print(f"\nAVISO: {len(fallidas)} de {len(estaciones)} series fallaron "
              f"y {logradas} se bajaron bien.")
        for e in fallidas:
            print(f"  sin bajar: {e}")

    print("\nlisto")


if __name__ == "__main__":
    main()
