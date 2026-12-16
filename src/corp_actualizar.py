"""
corp_actualizar.py
------------------
Punto de entrada unico de la actualizacion semanal: descarga del CDIAC,
descarga del ENSO, calculo de indicadores y bitacora.

El CDIAC actualiza los jueves, asi que la corrida natural es los viernes. No
hace falta decirle fechas: cada serie sigue desde el ultimo dato que tenga en
disco hasta ayer.

Los tres pasos estan aislados. Si falla la descarga del ENSO, igual se
calculan los indicadores con lo que haya; si falla la del CDIAC, se calculan
con los datos de la semana pasada y la bitacora lo dice. Lo que nunca pasa es
que un paso roto deje el resultado anterior pisado a medias: cada modulo
escribe su archivo completo o no lo toca.

Ademas revisa cuanto lleva callada cada estacion. Una estacion muda no
rompe nada -el indicador sale como no calculable- pero si nadie mira la
bitacora, puede pasar meses asi. Eso ya ocurrio dos veces en este proyecto.

Salidas:
  salidas/indicadores_<cuenca>_operacion.csv   los indicadores
  dashboard/corp_tablero_sequia.html           el tablero, autocontenido
  salidas/bitacora/actualizacion_<fecha>.log   detalle de la corrida
  salidas/bitacora/historial.csv               un renglon por corrida

Codigo de salida: 0 si todo salio bien, 1 si algun paso fallo. Sirve para que
el programador de tareas de Windows avise.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-04
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
import traceback
from datetime import date, datetime
from pathlib import Path

# Va antes de pandas a proposito: si falta una libreria, la instala y relanza.
if __name__ == "__main__":
    import corp_entorno
    corp_entorno.asegurar()

import pandas as pd  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src" / "descarga"))
sys.path.insert(0, str(RAIZ / "src" / "sequia"))
sys.path.insert(0, str(RAIZ / "src" / "dashboard"))

# ── Configuracion (editar aqui) ────────────────────────────────────────────
# Dias sin reportar a partir de los cuales se avisa. 20 dias son dos cortes
# seguidos perdidos, que es cuando deja de ser un bache y empieza a ser una
# estacion caida.
DIAS_AVISO_SILENCIO: int = 20

# Pasos a correr. Se pueden apagar para probar uno solo.
DESCARGAR_CDIAC: bool = True
DESCARGAR_ENSO: bool = True
CALCULAR: bool = True
GENERAR_TABLERO: bool = True

log = logging.getLogger("actualizar")


# Libreria que delata si el interprete es el correcto. Se escoge PyYAML
# porque solo la tiene el entorno del proyecto.
LIBRERIA_TESTIGO = "yaml"
SENTINELA = "CORP_SEQUIA_RELANZADO"


def _venv_del_proyecto() -> Path | None:
    """Busca el interprete del entorno del proyecto.

    Mira en el mismo orden que actualizar.bat: primero .venv dentro del
    proyecto, que es lo normal al clonar el repositorio, y despues el
    .venv que esta dos carpetas mas arriba, el de CORPOCALDAS.

    Returns:
        Ruta al python.exe, o None si no hay ninguno utilizable.
    """
    nombre = "python.exe" if sys.platform == "win32" else "python"
    sub = "Scripts" if sys.platform == "win32" else "bin"
    for base in (RAIZ / ".venv", RAIZ.parents[1] / ".venv"):
        cand = base / sub / nombre
        if cand.exists():
            return cand
    return None


def _asegurar_interprete() -> None:
    """Si el interprete en uso no sirve, se vuelve a lanzar con el del proyecto.

    VS Code corre el archivo activo con el interprete que tenga seleccionado
    para el workspace, que en una carpeta con varios proyectos puede ser el de
    otro. Pasarse de entorno sin darse cuenta es facil y el sintoma es confuso:
    la descarga funciona, el calculo falla y el tablero se queda con la fecha
    de la corrida anterior.

    En vez de fallar, se relanza. El sentinela en el entorno evita que dos
    interpretes igual de incompletos se llamen en circulo.
    """
    import importlib.util

    if importlib.util.find_spec(LIBRERIA_TESTIGO) is not None:
        return                                   # el interprete sirve
    if os.environ.get(SENTINELA):
        return                                   # ya se relanzo una vez

    otro = _venv_del_proyecto()
    if otro is None or otro.resolve() == Path(sys.executable).resolve():
        return                                   # no hay a donde ir

    print(f"  El interprete en uso no tiene {LIBRERIA_TESTIGO}:")
    print(f"    {sys.executable}")
    print(f"  Se vuelve a lanzar con el del proyecto:")
    print(f"    {otro}\n")

    entorno = dict(os.environ, **{SENTINELA: "1"})
    sys.exit(subprocess.run([str(otro), str(Path(__file__).resolve()),
                             *sys.argv[1:]], env=entorno).returncode)


def _preparar_bitacora() -> Path:
    """Deja el log escribiendo a archivo y a pantalla a la vez.

    Returns:
        Ruta del archivo de bitacora de esta corrida.
    """
    carpeta = RAIZ / "salidas" / "bitacora"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"actualizacion_{datetime.now():%Y%m%d_%H%M}.log"

    log.setLevel(logging.INFO)
    log.handlers.clear()
    formato = logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S")
    for h in (logging.FileHandler(ruta, encoding="utf-8"),
              logging.StreamHandler(sys.stdout)):
        h.setFormatter(formato)
        log.addHandler(h)
    return ruta


class _Captura:
    """Redirige los print() de los modulos hacia la bitacora.

    Los tres modulos informan con print(). En vez de reescribirlos para que
    usen logging, se capturan aqui: asi siguen siendo comodos de correr a mano
    y la corrida automatica igual queda registrada.
    """

    def __init__(self) -> None:
        self._resto = ""

    def write(self, texto: str) -> None:
        self._resto += texto
        while "\n" in self._resto:
            linea, self._resto = self._resto.split("\n", 1)
            if linea.strip():
                log.info("    %s", linea.rstrip())

    def flush(self) -> None:
        if self._resto.strip():
            log.info("    %s", self._resto.rstrip())
        self._resto = ""


def _correr(modulo: str):
    """Devuelve una funcion que importa el modulo y corre su main().

    El import va aqui dentro a proposito. Si se hace fuera, una libreria que
    falte revienta la corrida entera con un traceback, aunque el diseno diga
    que los pasos estan aislados: fue lo que paso el 14 de diciembre de 2026,
    cuando se ejecuto con el interprete equivocado y la falta de PyYAML tumbo
    todo en vez de fallar solo el paso del calculo.

    Args:
        modulo: nombre del modulo, que debe tener una funcion main().

    Returns:
        Una funcion sin argumentos, lista para pasarle a _paso().
    """
    def correr() -> None:
        import importlib
        try:
            mod = importlib.import_module(modulo)
        except ModuleNotFoundError as e:
            raise RuntimeError(
                f"Falta la libreria '{e.name}', que {modulo} necesita.\n"
                f"  El interprete en uso es: {sys.executable}\n"
                "  Si no es el entorno del proyecto, correr actualizar.bat, "
                "que lo escoge solo.\n"
                "  Si si lo es, instalar lo que falta: "
                "pip install -r requirements.txt"
            ) from e
        mod.main()
    return correr


def _paso(nombre: str, funcion) -> tuple[bool, float, str]:
    """Corre un paso aislando su error.

    Args:
        nombre: etiqueta para la bitacora.
        funcion: callable sin argumentos.

    Returns:
        Terna (salio bien, segundos, mensaje de error si lo hubo).
    """
    log.info("")
    log.info("=" * 70)
    log.info("PASO: %s", nombre)
    log.info("=" * 70)
    t0 = time.time()
    salida, previo = _Captura(), sys.stdout
    try:
        sys.stdout = salida
        funcion()
        sys.stdout = previo
        salida.flush()
        seg = time.time() - t0
        log.info("  -> %s terminado en %.1f s", nombre, seg)
        return True, seg, ""
    except Exception as e:
        sys.stdout = previo
        salida.flush()
        seg = time.time() - t0
        log.error("  -> %s FALLO tras %.1f s: %s", nombre, seg, e)
        for linea in traceback.format_exc().splitlines():
            log.error("     %s", linea)
        return False, seg, f"{type(e).__name__}: {e}"


def revisar_silencios() -> pd.DataFrame:
    """Mira cuanto lleva sin reportar cada estacion de la lista.

    Returns:
        DataFrame con cuenca, estacion, variable, ultimo dato y dias callada.
        Una estacion que nunca ha entregado datos sale como "sin datos".
    """
    inv = pd.read_csv(RAIZ / "data" / "estaciones" / "estaciones_simac.csv",
                      dtype={"station_sk": "Int64"})

    filas = []
    for _, f in inv.iterrows():
        ruta = (RAIZ / "data" / "processed"
                / f"diario_{int(f['station_sk'])}_{f['variable']}.csv")
        if not ruta.exists():
            filas.append({"cuenca": f["cuenca"], "estacion": f["nombre"],
                          "variable": f["variable"], "ultimo_dato": None,
                          "dias_callada": None, "estado": "sin datos"})
            continue
        s = pd.read_csv(ruta, parse_dates=["fecha"], index_col="fecha")
        s = s[f["variable"]].dropna()
        if s.empty:
            filas.append({"cuenca": f["cuenca"], "estacion": f["nombre"],
                          "variable": f["variable"], "ultimo_dato": None,
                          "dias_callada": None, "estado": "sin datos"})
            continue
        ultimo = s.index.max().date()
        dias = (date.today() - ultimo).days
        filas.append({
            "cuenca": f["cuenca"], "estacion": f["nombre"],
            "variable": f["variable"], "ultimo_dato": ultimo.isoformat(),
            "dias_callada": dias,
            "estado": "AVISO" if dias >= DIAS_AVISO_SILENCIO else "al dia",
        })
    return pd.DataFrame(filas)


def _redactar(fila: pd.Series) -> tuple[str, str]:
    """Pone el valor de un indicador en palabras que no se puedan malleer.

    El numero solo es ambiguo: un DSL_pct de 96.3 se lee como 96 dias si no
    dice que es un percentil. Por eso cada indicador trae su lectura y, al
    lado, el dato bruto del que sale.

    Args:
        fila: renglon del resumen, con indicador, valor, valor_bruto y media.

    Returns:
        Par (lectura del indicador, contexto entre parentesis).
    """
    ind, v = fila["indicador"], fila["valor"]
    bruto, media = fila["valor_bruto"], fila["media_cal"]

    if ind == "SPI":
        lectura = f"SPI {v:+.2f}"
        contexto = (f"{bruto:.1f} mm medidos, equivalen a "
                    f"{fila['valor_equivalente']:.1f} en la ventana completa; "
                    f"media historica {media:.1f}")
    elif ind == "DSL_dias":
        lectura = f"{v:.0f} dias sin lluvia"
        contexto = f"media historica {media:.1f}"
    elif ind == "DSL_pct":
        lectura = f"percentil {v:.1f}"
        contexto = (f"{bruto:.0f} dias secos, media historica {media:.1f}")
    elif ind == "DSL_anom":
        lectura = f"{v:+.1f} dias secos de mas"
        contexto = (f"{bruto:.0f} dias secos, media historica {media:.1f}")
    else:
        lectura = f"{v:+.2f} {fila['unidad']}"
        contexto = f"bruto {bruto:.1f} {fila['unidad_bruto']}"
    return lectura, contexto


def resumen_indicadores(solo_tablero: bool = True) -> pd.DataFrame:
    """Ultimo corte calculable de cada cuenca, por indicador.

    Args:
        solo_tablero: True deja solo los indicadores marcados para publicar
            (SPI y DSL_dias); False incluye tambien el percentil y la
            anomalia, que son de respaldo.

    Returns:
        DataFrame con el valor publicable mas reciente de cada indicador,
        acompanado del dato bruto y la media de la climatologia para que el
        numero no quede solo.
    """
    filas = []
    for ruta in sorted((RAIZ / "salidas").glob("indicadores_*_operacion.csv")):
        df = pd.read_csv(ruta, parse_dates=["fecha_corte"])
        df = df[(df["tipo"] == "areal") & df["valor"].notna()]
        if solo_tablero and "publicar" in df.columns:
            df = df[df["publicar"].astype(str).str.lower() == "true"]
        for (cuenca, ind), g in df.groupby(["cuenca", "indicador"]):
            u = g.sort_values("fecha_corte").iloc[-1]
            filas.append({"cuenca": cuenca, "indicador": ind,
                          "fecha_corte": u["fecha_corte"].date(),
                          "valor": round(float(u["valor"]), 2),
                          "unidad": u["unidad"],
                          "valor_bruto": float(u["valor_bruto"]),
                          "valor_equivalente": float(u["valor_equivalente"]),
                          "unidad_bruto": u["unidad_bruto"],
                          "media_cal": float(u["media_cal"]),
                          "n_validos": int(u["n_validos"]),
                          "n_anios_cal": int(u["n_anios_cal"])})
    return pd.DataFrame(filas)


def _anotar_historial(resultados: dict, bitacora: Path) -> None:
    """Agrega un renglon al historial de corridas."""
    ruta = RAIZ / "salidas" / "bitacora" / "historial.csv"
    fila = {"fecha": datetime.now().isoformat(timespec="seconds"),
            "bitacora": bitacora.name}
    for nombre, (ok, seg, err) in resultados.items():
        fila[f"{nombre}_ok"] = ok
        fila[f"{nombre}_seg"] = round(seg, 1)
        fila[f"{nombre}_error"] = err
    df = pd.DataFrame([fila])
    if ruta.exists():
        df = pd.concat([pd.read_csv(ruta), df], ignore_index=True)
    df.to_csv(ruta, index=False)


def main() -> int:
    """Corre la actualizacion completa.

    Returns:
        0 si todos los pasos pedidos salieron bien, 1 si alguno fallo.
    """
    _asegurar_interprete()
    bitacora = _preparar_bitacora()
    log.info("Actualizacion del %s",
             datetime.now().strftime("%Y-%m-%d %H:%M"))
    log.info("Bitacora: %s", bitacora)
    # Queda escrito con que interprete corrio. El aviso de relanzamiento se
    # imprime antes de que exista este archivo, asi que sin esta linea no hay
    # forma de saber despues si se relanzo o si VS Code cambio de entorno.
    log.info("Interprete: %s", sys.executable)
    if os.environ.get(SENTINELA):
        log.info("  (se relanzo: el interprete original no servia)")

    resultados: dict[str, tuple[bool, float, str]] = {}

    if DESCARGAR_CDIAC:
        resultados["cdiac"] = _paso("descarga CDIAC", _correr("corp_cdiac"))
    if DESCARGAR_ENSO:
        resultados["enso"] = _paso("descarga ONI/RONI", _correr("corp_enso"))
    if CALCULAR:
        resultados["indicadores"] = _paso("calculo de indicadores",
                                          _correr("corp_indicadores"))
    if GENERAR_TABLERO:
        resultados["tablero"] = _paso("generacion del tablero",
                                      _correr("corp_tablero"))

    log.info("")
    log.info("=" * 70)
    log.info("ESTADO DE LAS ESTACIONES")
    log.info("=" * 70)
    silencios = revisar_silencios()
    for _, f in silencios.iterrows():
        marca = "  <== AVISO" if f["estado"] == "AVISO" else ""
        # pandas pasa los None a NaN, asi que se pregunta con isna()
        cuando = ("sin datos" if pd.isna(f["dias_callada"]) else
                  f"ultimo {f['ultimo_dato']}, {int(f['dias_callada'])} dias")
        log.info("  %-10s %-32s %-14s %s%s", f["cuenca"],
                 str(f["estacion"])[:32], f["variable"], cuando, marca)
    avisos = silencios[silencios["estado"] == "AVISO"]
    if not avisos.empty:
        log.warning("  %d estacion(es) llevan %d dias o mas sin reportar. "
                    "Reportar al SIMAC.", len(avisos), DIAS_AVISO_SILENCIO)

    log.info("")
    log.info("=" * 70)
    log.info("ULTIMO VALOR PUBLICABLE POR CUENCA")
    log.info("=" * 70)
    resumen = resumen_indicadores()
    if resumen.empty:
        log.warning("  No hay ningun indicador calculable en este momento.")
    else:
        for _, f in resumen.iterrows():
            lectura, contexto = _redactar(f)
            log.info("  %-9s %-9s %s   %-24s (%s; %d de 30 dias con dato, "
                     "%d anios)", f["cuenca"], f["indicador"],
                     f["fecha_corte"], lectura, contexto,
                     f["n_validos"], f["n_anios_cal"])

    _anotar_historial(resultados, bitacora)

    fallos = [n for n, (ok, _, _) in resultados.items() if not ok]
    log.info("")
    if fallos:
        log.error("TERMINO CON FALLOS en: %s", ", ".join(fallos))
        return 1
    log.info("Actualizacion completa sin errores.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
