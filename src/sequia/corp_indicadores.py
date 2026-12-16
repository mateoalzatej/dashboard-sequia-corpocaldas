"""
corp_indicadores.py
-------------------
Calcula los indicadores de sequia declarados en el YAML de cada cuenca y
escribe el resultado en salidas/.

Indicadores implementados:
  SPI       suma de la ventana, estandarizada por gamma mixta contra la misma
            ventana calendario en cada ano de la climatologia.
  SPI_90    el mismo SPI con otro largo de ventana. Los largos adicionales se
            declaran en ventanas.spi_adicionales del YAML.
  DSL_dias  dias secos de la ventana (PPT < 1 mm). Es el conteo medido, y es
            lo que va al tablero.
  DSL_pct   esos mismos dias secos como percentil dentro de la muestra de
            calibracion.
  DSL_anom  esos mismos dias secos como anomalia: el conteo menos la media de
            la climatologia. Se calcula por continuidad con el pipeline del
            contrato 387, que publicaba anomalia_dias.

La columna 'publicar' marca cual de todos va al tablero: el SPI y DSL_dias.
DSL_pct y DSL_anom quedan como respaldo, para poder responder si un conteo
alto es raro o es lo normal del mes.

DSL_dias no necesita la climatologia -es un conteo-, asi que se publica
aunque la muestra de calibracion sea demasiado corta para el percentil. Es la
unica salida que sigue disponible cuando el historico no alcanza.

ONI y RONI aparecen en el YAML pero no se calculan aqui: son regionales y los
produce src/descarga/corp_enso.py.

Dos modos:
  "operacion"  el valor del corte sale de las estaciones del SIMAC, combinadas
               por Thiessen dinamico en una serie areal, y se estandariza
               contra la climatologia del IDEAM. Es el modo del dashboard.
  "historico"  la serie del IDEAM contra si misma. Reproduce el pipeline del
               contrato 387 y sirve para revisar la serie larga.

La salida es larga: un renglon por cuenca, origen, indicador y corte. El valor
que se publica es el de tipo "areal"; las filas por estacion quedan para
diagnostico, para ver si una estacion esta tirando el promedio.

A una ventana le pueden faltar dias. Con ventanas.escalar_faltantes, la lluvia y
los dias secos se llevan a la ventana completa antes de compararlos con la
climatologia: valor_bruto guarda lo medido y valor_equivalente lo escalado.

Cada SPI lleva su confianza. "firme": la categoria es la misma haya llovido o no
en los dias sin dato. "preliminar": la categoria cambiaria. La regla es
de corp_ventanas.evaluar_confianza() y no depende de que el valor sea extremo.

Si la ventana no reune los dias con dato que exige el YAML, el corte sale como
no calculable, con el motivo. No se rellena ni se sustituye por otra estacion.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-04
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import corp_config as C          # noqa: E402
import corp_thiessen as T        # noqa: E402
import corp_ventanas as V        # noqa: E402

# ── Configuracion (editar aqui) ────────────────────────────────────────────
CUENCAS: tuple[str, ...] = ("qgrande", "tapias")
MODO: str = "operacion"                  # "operacion" | "historico"

# Rango de cortes. None deja que se deduzca de los datos disponibles.
FECHA_INICIO: str | None = None
FECHA_FIN: str | None = None

# Indicadores que este modulo sabe calcular, y los que corresponden a otro.
IMPLEMENTADOS = {"SPI", "DSL"}
DE_OTRO_MODULO = {"ONI": "src/descarga/corp_enso.py",
                  "RONI": "src/descarga/corp_enso.py",
                  "SSI": "pendiente: transposicion de caudales de La Paila"}

COLUMNAS = ["cuenca", "origen", "tipo", "indicador", "ventana_dias",
            "publicar", "fecha_corte",
            "valor", "unidad", "valor_bruto", "valor_equivalente",
            "unidad_bruto", "n_validos",
            "n_anios_cal", "media_cal", "no_calculable", "valor_piso",
            "valor_techo", "confianza", "n_estaciones"]


def _cortes(cfg: dict, serie_op: pd.Series) -> pd.DatetimeIndex:
    """Fechas de corte dentro del rango con datos disponibles."""
    v = cfg["ventanas"]
    op = serie_op.dropna()
    if op.empty:
        return pd.DatetimeIndex([])
    inicio = (pd.Timestamp(FECHA_INICIO) if FECHA_INICIO
              else op.index.min() + pd.Timedelta(days=int(v["dias"]) - 1))
    fin = pd.Timestamp(FECHA_FIN) if FECHA_FIN else op.index.max()
    return V.cortes_por_dias(inicio, fin, tuple(v["cortes_dias_mes"]))


def _base(cfg: dict, serie_cal: pd.Series, serie_op: pd.Series,
          como: str, metodo: str) -> pd.DataFrame:
    """Llama al nucleo con los parametros del YAML.

    Args:
        cfg: configuracion de la cuenca.
        serie_cal: serie diaria de calibracion.
        serie_op: serie diaria operativa.
        como: "suma" o "secos" (ver corp_ventanas.agregar_ventana).
        metodo: "gamma", "z" o "percentil".

    Returns:
        La tabla cruda de corp_ventanas.calcular_indicador(), o vacia si no
        hay cortes posibles.
    """
    cortes = _cortes(cfg, serie_op)
    if len(cortes) == 0:
        return pd.DataFrame()
    v = cfg["ventanas"]
    return V.calcular_indicador(
        serie_cal=serie_cal, serie_op=serie_op, cortes=cortes,
        dias=int(v["dias"]), min_validos=C.min_validos(cfg),
        como=como, metodo=metodo,
        cal=(int(cfg["calibracion"]["anios"][0]),
             int(cfg["calibracion"]["anios"][1])),
        min_anios=int(v["min_anios_calibracion"]),
        escalar=bool(v["escalar_faltantes"]),
    )


def _motivo(cfg: dict, df: pd.DataFrame, columna: str,
            requiere_clim: bool = True) -> np.ndarray:
    """Explica por que un corte quedo sin valor.

    Args:
        cfg: configuracion de la cuenca.
        df: tabla cruda del nucleo.
        columna: columna de valores que se esta evaluando.
        requiere_clim: False para los indicadores que no dependen de la
            muestra de calibracion, como el conteo de dias secos.

    Returns:
        Arreglo de textos, vacio donde si hubo valor.
    """
    minimo = C.min_validos(cfg)
    min_anios = int(cfg["ventanas"]["min_anios_calibracion"])
    sin_ventana = f"ventana con menos de {minimo} dias con dato"
    if not requiere_clim:
        return np.where(df[columna].notna(), "", sin_ventana)
    return np.where(
        df[columna].notna(), "",
        np.where(df["valor_bruto"].isna(), sin_ventana,
                 np.where(df["n_anios_cal"] < min_anios,
                          f"menos de {min_anios} anios en la climatologia",
                          "muestra de calibracion degenerada")))


def _armar(cfg: dict, df: pd.DataFrame, origen: str, tipo: str,
           indicador: str, unidad: str, unidad_bruto: str, columna: str,
           publicar: bool = False,
           requiere_clim: bool = True) -> pd.DataFrame:
    """Pasa la tabla cruda al formato largo de salida.

    Args:
        cfg: configuracion de la cuenca.
        df: tabla cruda del nucleo.
        origen: etiqueta de la fuente.
        tipo: "areal" o "estacion".
        indicador: nombre del indicador.
        unidad: unidad del valor.
        unidad_bruto: unidad del valor bruto.
        columna: columna de df que lleva el valor.
        publicar: True si este indicador va al tablero.
        requiere_clim: False si no depende de la muestra de calibracion.

    Returns:
        Tabla en el formato largo de salida.
    """
    out = pd.DataFrame({
        "cuenca": cfg["cuenca"]["id"], "origen": origen, "tipo": tipo,
        "indicador": indicador, "ventana_dias": int(cfg["ventanas"]["dias"]),
        "publicar": publicar,
        "fecha_corte": df["fecha_corte"],
        "valor": df[columna], "unidad": unidad,
        "valor_bruto": df["valor_bruto"],
        "valor_equivalente": df["valor_equivalente"],
        "unidad_bruto": unidad_bruto,
        "n_validos": df["n_validos"], "n_anios_cal": df["n_anios_cal"],
        "media_cal": df["media_cal"],
        "no_calculable": _motivo(cfg, df, columna, requiere_clim),
        # solo el SPI trae confianza; en los demas queda vacio
        "valor_piso": df.get("valor_piso", np.nan),
        "valor_techo": df.get("valor_techo", np.nan),
        "confianza": df.get("confianza", ""),
        "n_estaciones": np.nan,          # lo llena main() en la serie areal
    })
    return out[COLUMNAS]


def calcular(cfg: dict, serie_cal: pd.Series, serie_op: pd.Series,
             origen: str, tipo: str) -> pd.DataFrame:
    """Calcula todos los indicadores implementados de una serie operativa.

    Args:
        cfg: configuracion de la cuenca.
        serie_cal: serie diaria de calibracion.
        serie_op: serie diaria operativa.
        origen: etiqueta de la fuente (estacion o "areal (Thiessen)").
        tipo: "areal" (publicable) o "estacion" (diagnostico).

    Returns:
        Tabla en formato largo con un renglon por indicador y corte.
    """
    pedidos = [i.upper() for i in cfg["indicadores"]]
    partes = []

    if "SPI" in pedidos:
        # La ventana principal sale como SPI; las adicionales, como SPI_90.
        nombres = {int(cfg["ventanas"]["dias"]): "SPI"}
        nombres |= {d: f"SPI_{d}" for d in cfg["ventanas"]["spi_adicionales"]}
        for dias_spi, nombre in nombres.items():
            c = C.con_ventana(cfg, dias_spi)
            df = _base(c, serie_cal, serie_op, como="suma", metodo="gamma")
            if df.empty:
                continue
            df = V.evaluar_confianza(
                df, serie_cal, serie_op, dias=dias_spi,
                min_validos=C.min_validos(c),
                cal=(int(c["calibracion"]["anios"][0]),
                     int(c["calibracion"]["anios"][1])),
                cuantil=float(c["confianza"]["cuantil_faltantes"]),
                escalar=bool(c["ventanas"]["escalar_faltantes"]))
            partes.append(_armar(c, df, origen, tipo, nombre,
                                 "adimensional", "mm", "valor",
                                 publicar=True))

    if "DSL" in pedidos:
        df = _base(cfg, serie_cal, serie_op, como="secos", metodo="percentil")
        if not df.empty:
            # El conteo medido, sin escalar: lo que va al tablero. No depende de la
            # climatologia, asi que sobrevive donde el percentil no.
            dias = df.assign(_dias=df["valor_bruto"])
            partes.append(_armar(cfg, dias, origen, tipo, "DSL_dias",
                                 "dias secos", "dias secos", "_dias",
                                 publicar=True, requiere_clim=False))

            partes.append(_armar(cfg, df, origen, tipo, "DSL_pct",
                                 "percentil 0-100", "dias secos", "valor"))

            # anomalia respecto a la climatologia de esa misma ventana, con
            # el conteo llevado a la ventana completa
            anom = df.assign(_anom=df["valor_equivalente"] - df["media_cal"])
            anom.loc[df["media_cal"].isna(), "_anom"] = np.nan
            partes.append(_armar(cfg, anom, origen, tipo, "DSL_anom",
                                 "dias", "dias secos", "_anom"))

    return (pd.concat(partes, ignore_index=True) if partes
            else pd.DataFrame(columns=COLUMNAS))


def contar_estaciones(estaciones: dict[str, pd.Series],
                      cortes: pd.Series, dias: int) -> list[int]:
    """Cuantas estaciones distintas aportaron al menos un dia a cada ventana.

    Args:
        estaciones: {nombre: serie diaria}, sin la serie areal.
        cortes: fechas de corte.
        dias: largo de la ventana.

    Returns:
        Un entero por corte.
    """
    return [sum(int(s.loc[t - pd.Timedelta(days=dias - 1):t].notna().any())
                for s in estaciones.values())
            for t in pd.DatetimeIndex(cortes)]


def _fuentes(cfg: dict, serie_cal: pd.Series
             ) -> tuple[dict[str, pd.Series], pd.DataFrame]:
    """Arma las series a procesar segun el modo.

    En operacion devuelve la serie areal de Thiessen mas las de cada estacion.
    La areal se calcula siempre, incluso con una sola estacion: en ese caso su
    peso es 1 y coincide con la estacion, de modo que la salida tiene la misma
    forma pase lo que pase.

    Args:
        cfg: configuracion de la cuenca.
        serie_cal: serie de calibracion, usada solo en modo historico.

    Returns:
        Par ({etiqueta: serie}, tabla de pesos de Thiessen).
    """
    if MODO == "historico":
        nombre = cfg["calibracion"]["estaciones_ppt"][0]["nombre"]
        return {f"{nombre} (IDEAM)": serie_cal}, pd.DataFrame()

    estaciones = C.series_operativas(cfg)
    if not estaciones:
        return {}, pd.DataFrame()

    puntos = C.puntos_estaciones(cfg)
    for n in [n for n in estaciones if n not in puntos]:
        print(f"    sin coordenadas, queda fuera de la serie areal: {n}")
    usables = {n: s for n, s in estaciones.items() if n in puntos}
    if not usables:
        return estaciones, pd.DataFrame()

    cuenca = C.poligono_cuenca(cfg)
    areal, tabla = T.serie_areal(usables, cuenca, puntos)
    print(f"  Thiessen: cuenca {cuenca.area / 1e6:.1f} km2, "
          f"{len(tabla)} combinacion(es) de estaciones")
    for _, f in tabla.iterrows():
        # float('nan') es truthy, asi que no sirve `f['pesos'] or ...`
        w = f["pesos"]
        texto = str(w) if (pd.notna(w) and str(w).strip()) else str(f["estaciones"])
        print(f"      {f['n_dias']:3d} dias  {texto}")
    return {"areal (Thiessen)": areal, **estaciones}, tabla


def main() -> None:
    """Calcula y guarda los indicadores de todas las cuencas configuradas."""
    salidas = C.raiz_proyecto() / "salidas"
    salidas.mkdir(parents=True, exist_ok=True)

    for cuenca_id in CUENCAS:
        cfg = C.cargar_cuenca(cuenca_id)
        v, cal = cfg["ventanas"], cfg["calibracion"]
        pedidos = [i.upper() for i in cfg["indicadores"]]
        print(f"\n{'=' * 74}\n{cfg['cuenca']['nombre']}  "
              f"(ventana {v['dias']} d, cortes {v['cortes_dias_mes']}, "
              f"climatologia {cal['anios'][0]}-{cal['anios'][1]})")
        print(f"  indicadores pedidos: {', '.join(pedidos)}")
        for i in pedidos:
            if i not in IMPLEMENTADOS:
                print(f"    {i}: lo produce {DE_OTRO_MODULO.get(i, 'otro modulo')}")

        serie_cal = C.serie_calibracion(cfg)
        print(f"  climatologia: {cal['estaciones_ppt'][0]['nombre']}, "
              f"{serie_cal.index.min().date()} a {serie_cal.index.max().date()}, "
              f"{serie_cal.notna().mean():.1%} con dato")

        fuentes, tabla = _fuentes(cfg, serie_cal)
        if not fuentes:
            print("  NO SE PUEDE CALCULAR: ninguna estacion operativa de esta "
                  "cuenca tiene datos")
            continue

        partes = []
        for origen, serie_op in fuentes.items():
            tipo = ("areal" if MODO == "historico"
                    or origen.startswith("areal") else "estacion")
            df = calcular(cfg, serie_cal, serie_op, origen, tipo)
            if df.empty:
                print(f"  {origen}: sin cortes en el rango disponible")
                continue
            if tipo == "areal" and MODO == "operacion":
                # solo las que entran a la serie areal, no toda la lista
                puntos = C.puntos_estaciones(cfg)
                usadas = {n: s for n, s in fuentes.items()
                          if n != origen and n in puntos}
                for d, g in df.groupby("ventana_dias"):
                    df.loc[g.index, "n_estaciones"] = contar_estaciones(
                        usadas, g["fecha_corte"], int(d))
            partes.append(df)
            marca = "   <== publicable" if tipo == "areal" else ""
            print(f"\n  {origen}{marca}")
            for ind, g in df.groupby("indicador", sort=False):
                ok = g["valor"].notna()
                sello = " [tablero]" if bool(g["publicar"].iloc[0]) else ""
                print(f"    {ind} ({g['unidad'].iloc[0]}){sello}: "
                      f"{int(ok.sum())} de {len(g)} cortes")
                for _, f in g.iterrows():
                    if pd.notna(f["valor"]):
                        print(f"      {f['fecha_corte'].date()}  "
                              f"bruto {f['valor_bruto']:7.1f} "
                              f"{f['unidad_bruto']:11s} "
                              f"media {f['media_cal']:6.1f}  "
                              f"-> {f['valor']:+8.2f}  {f['confianza']}")
                    else:
                        print(f"      {f['fecha_corte'].date()}  "
                              f"no calculable: {f['no_calculable']}")

        if partes:
            ruta = salidas / f"indicadores_{cuenca_id}_{MODO}.csv"
            pd.concat(partes, ignore_index=True).to_csv(ruta, index=False)
            print(f"\n  -> {ruta.relative_to(C.raiz_proyecto())}")
        if not tabla.empty:
            ruta_w = salidas / f"thiessen_{cuenca_id}.csv"
            tabla.to_csv(ruta_w, index=False)
            print(f"  -> {ruta_w.relative_to(C.raiz_proyecto())}")


if __name__ == "__main__":
    main()
