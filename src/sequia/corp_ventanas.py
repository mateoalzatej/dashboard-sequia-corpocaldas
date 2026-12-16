"""
corp_ventanas.py
----------------
Indicadores de sequía sobre ventanas móviles con fecha de corte y largo
de ventana arbitrarios.

Principio: para una fecha de corte t y una ventana de N días, el valor
operativo se agrega sobre [t-N+1, t] y se estandariza contra la MISMA
ventana (misma fecha calendario de corte) en cada año del periodo de
calibración.

La serie de calibración (climatología IDEAM) y la serie operativa
(dato SIMAC) se pasan por separado. Para reproducir el pipeline del
contrato 387 basta con pasar la misma serie en ambos argumentos.

Validado contra agregar_mensual() + climate_indices (SPI-1, quebrada
Grande 1985–2024): r = 1.0000, MAE = 0.002 — ver tests/test_corp_ventanas.py.

Proyecto : Corpocaldas — INSPIRAGUA
Línea    : sequía / dashboard
Autor    : Mateo
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

SPI_LIMITE = 3.09          # mismo recorte que climate_indices
UMBRAL_DIA_SECO_MM = 1.0   # día sin lluvia: PPT < 1 mm

# Límites entre categorías del SPI (escala de la OMM), de más seco a más húmedo.
LIMITES_SPI = (-2.0, -1.5, -1.0, 1.0, 1.5, 2.0)


# ── Agregación ─────────────────────────────────────────────────────────────

def agregar_ventana(serie_diaria: pd.Series, dias: int, min_validos: int,
                    como: str = "suma",
                    escalar: bool = False) -> pd.DataFrame:
    """Agrega una serie diaria sobre ventanas móviles de `dias` días.

    Args:
        serie_diaria: Serie con DatetimeIndex diario (se completa a frecuencia D).
        dias: Largo de la ventana en días.
        min_validos: Mínimo de días con dato; si no se cumple, el valor es NaN.
        como: "suma" (PPT, mm), "media" (caudal, m³/s) o
              "secos" (conteo de días con PPT < UMBRAL_DIA_SECO_MM).
        escalar: Si es True, lleva la suma y el conteo a la ventana completa
            (valor × dias / días con dato). Sin esto, cada día sin dato cuenta
            como un día sin lluvia. La media no lo necesita.

    Returns:
        DataFrame indexado por día con columnas "valor" (agregado de la
        ventana que termina ese día, escalado si se pidió), "medido" (lo que
        se registró, siempre sin escalar) y "n_validos".
    """
    s = serie_diaria.sort_index().asfreq("D")
    n_ok = s.rolling(dias, min_periods=1).count()

    if como == "suma":
        valor = s.rolling(dias, min_periods=1).sum()
    elif como == "media":
        valor = s.rolling(dias, min_periods=1).mean()
    elif como == "secos":
        valor = (s < UMBRAL_DIA_SECO_MM).where(s.notna()).rolling(
            dias, min_periods=1).sum()
    else:
        raise ValueError(f"'como' no reconocido: {como}")

    medido = valor.where(n_ok >= min_validos)
    valor = medido
    if escalar and como in ("suma", "secos"):
        valor = medido * dias / n_ok
    return pd.DataFrame({"valor": valor, "medido": medido,
                         "n_validos": n_ok.astype(int)})


# ── Muestra de calibración ─────────────────────────────────────────────────

def _misma_fecha(fecha: pd.Timestamp, year: int) -> pd.Timestamp:
    """La misma fecha calendario en otro año (29-feb → 28-feb)."""
    try:
        return fecha.replace(year=year)
    except ValueError:
        return fecha.replace(year=year, day=28)


def muestra_calibracion(agregado_cal: pd.Series, fecha_corte,
                        cal: tuple[int, int]) -> pd.Series:
    """Valores de la misma ventana (misma fecha de corte) en cada año de `cal`."""
    t = pd.Timestamp(fecha_corte)
    fechas = [_misma_fecha(t, y) for y in range(cal[0], cal[1] + 1)]
    return agregado_cal.reindex(fechas).dropna()


# ── Estandarización ────────────────────────────────────────────────────────

def estandarizar_gamma(x: float, muestra: pd.Series) -> float:
    """SPI: gamma mixta (probabilidad de cero + gamma MLE sobre positivos)."""
    q0 = float((muestra == 0).mean())
    pos = muestra[muestra > 0]
    if len(pos) < 3 or pos.std(ddof=0) == 0:
        return np.nan          # muestra degenerada: no se puede ajustar
    try:
        a, _, b = stats.gamma.fit(pos, floc=0)
    except (ValueError, RuntimeError):
        return np.nan
    H = q0 + (1 - q0) * stats.gamma.cdf(x, a, scale=b) if x > 0 else q0
    return float(np.clip(stats.norm.ppf(H), -SPI_LIMITE, SPI_LIMITE))


def estandarizar_z(x: float, muestra: pd.Series) -> float:
    """SSI: z-score contra la misma ventana en los años de calibración.

    Mantiene la simplificación documentada en el contrato 387 (z-score en
    vez de ajuste paramétrico), pero por fecha de corte, lo que elimina la
    estacionalidad que tenía la estandarización global del pipeline.
    """
    sd = muestra.std(ddof=1)
    if not np.isfinite(sd) or sd == 0:
        return np.nan
    return float((x - muestra.mean()) / sd)


def percentil_empirico(x: float, muestra: pd.Series) -> float:
    """Percentil (0–100) de x en la muestra, con rangos medios para empates."""
    return float(stats.percentileofscore(muestra, x, kind="mean"))


ESTANDARIZADORES = {
    "gamma": estandarizar_gamma,
    "z": estandarizar_z,
    "percentil": percentil_empirico,
}


# ── Confianza: ¿los días faltantes cambian la lectura? ─────────────────────

def clase_spi(v: float) -> int:
    """Categoría del SPI como entero: 0 extremadamente seco … 6 extremadamente húmedo."""
    return int(np.digitize(v, LIMITES_SPI))


def lluvia_posible_faltantes(serie_op: pd.Series, serie_cal: pd.Series,
                             fecha_corte, dias: int, cal: tuple[int, int],
                             cuantil: float) -> float:
    """Lluvia que pudo caer en los días de la ventana que no tienen dato.

    Suma, en cada año de calibración, la lluvia de esas mismas fechas
    calendario, y devuelve el cuantil pedido de esos totales. Con 0.90 es un
    techo alto: solo uno de cada diez años llovió más en esos días.

    Args:
        serie_op: Serie diaria operativa.
        serie_cal: Serie diaria de calibración.
        fecha_corte: Último día de la ventana.
        dias: Largo de la ventana.
        cal: Años inicial y final de calibración (inclusive).
        cuantil: Cuantil de los totales históricos, entre 0 y 1.

    Returns:
        Milímetros. 0.0 si no falta ningún día, NaN si ningún año de
        calibración tiene completas esas fechas.
    """
    t = pd.Timestamp(fecha_corte)
    ventana = pd.date_range(t - pd.Timedelta(days=dias - 1), t, freq="D")
    op = serie_op.reindex(ventana)
    # posición de cada día faltante, contada hacia atrás desde el corte
    atras = [(t - d).days for d in ventana[op.isna()]]
    if not atras:
        return 0.0
    totales = []
    for y in range(cal[0], cal[1] + 1):
        ty = _misma_fecha(t, y)
        v = serie_cal.reindex([ty - pd.Timedelta(days=k) for k in atras])
        if v.notna().all():
            totales.append(float(v.sum()))
    return float(np.quantile(totales, cuantil)) if totales else np.nan


def evaluar_confianza(df: pd.DataFrame, serie_cal: pd.Series,
                      serie_op: pd.Series, dias: int, min_validos: int,
                      cal: tuple[int, int], cuantil: float,
                      escalar: bool = False) -> pd.DataFrame:
    """Marca los cortes del SPI cuya categoría depende de los días faltantes.

    Compara tres valores: el SPI si en los días faltantes no llovió (piso), el
    que se publica, y el SPI si cayó en ellos la lluvia que pudo caer (techo).
    Si los tres caen en la misma categoría, la lectura es "firme"; si no, es
    "preliminar".

    Que un valor sea extremo, o que no se haya registrado antes, NO lo vuelve
    preliminar: una sequía sin precedentes es justo lo que hay que detectar.

    Args:
        df: Salida de calcular_indicador() para el SPI.
        serie_cal: Serie diaria de calibración.
        serie_op: Serie diaria operativa.
        dias: Largo de la ventana.
        min_validos: Mínimo de días con dato en la ventana.
        cal: Años de calibración.
        cuantil: Cuantil de la lluvia posible en los días faltantes.
        escalar: El mismo valor con que se llamó a calcular_indicador().

    Returns:
        El mismo DataFrame con valor_piso, valor_techo y confianza ("firme",
        "preliminar" o vacío sin valor).
    """
    agg_cal = agregar_ventana(serie_cal, dias, min_validos, "suma",
                              escalar)["valor"]
    pisos, techos, confianzas = [], [], []
    for f in df.itertuples():
        if not np.isfinite(f.valor):
            pisos.append(np.nan)
            techos.append(np.nan)
            confianzas.append("")
            continue
        muestra = muestra_calibracion(agg_cal, f.fecha_corte, cal)
        extra = lluvia_posible_faltantes(serie_op, serie_cal, f.fecha_corte,
                                         dias, cal, cuantil)
        # piso y techo parten de lo medido: el escalado ya supone una lluvia
        piso = estandarizar_gamma(f.valor_bruto, muestra)
        techo = (estandarizar_gamma(f.valor_bruto + extra, muestra)
                 if np.isfinite(extra) else np.nan)
        pisos.append(piso)
        techos.append(techo)
        # sin techo calculable no se puede afirmar que la lectura sea firme
        firme = (np.isfinite(techo)
                 and clase_spi(piso) == clase_spi(f.valor) == clase_spi(techo))
        confianzas.append("firme" if firme else "preliminar")
    return df.assign(valor_piso=pisos, valor_techo=techos,
                     confianza=confianzas)


# ── Cálculo para una lista de cortes ───────────────────────────────────────

def calcular_indicador(serie_cal: pd.Series, serie_op: pd.Series, cortes,
                       dias: int, min_validos: int, como: str, metodo: str,
                       cal: tuple[int, int], min_anios: int = 20,
                       escalar: bool = False) -> pd.DataFrame:
    """Calcula un indicador estandarizado en cada fecha de corte.

    Args:
        serie_cal: Serie diaria de calibración (climatología IDEAM).
        serie_op: Serie diaria operativa (SIMAC). Puede ser la misma que serie_cal.
        cortes: Fechas de corte.
        dias: Largo de la ventana (días).
        min_validos: Mínimo de días con dato en la ventana.
        como: "suma" | "media" | "secos" (ver agregar_ventana).
        metodo: "gamma" | "z" | "percentil".
        cal: Años inicial y final de calibración (inclusive).
        min_anios: Mínimo de años válidos en la muestra de calibración.
        escalar: Lleva las ventanas incompletas a `dias` días, igual en la
            calibración que en la operación (ver agregar_ventana). En False
            reproduce el pipeline del contrato 387, que no escalaba.

    Returns:
        DataFrame con fecha_corte, valor_bruto (lo medido), valor_equivalente
        (lo que se estandariza), n_validos, n_anios_cal, media_cal y valor
        (indicador estandarizado).
    """
    agg_cal = agregar_ventana(serie_cal, dias, min_validos, como,
                              escalar)["valor"]
    agg_op = agregar_ventana(serie_op, dias, min_validos, como, escalar)
    f = ESTANDARIZADORES[metodo]

    filas = []
    for t in pd.DatetimeIndex(cortes):
        x = agg_op["valor"].get(t, np.nan)
        n_ok = agg_op["n_validos"].get(t, 0)
        muestra = muestra_calibracion(agg_cal, t, cal)
        valido = np.isfinite(x) and len(muestra) >= min_anios
        filas.append({
            "fecha_corte": t,
            "valor_bruto": agg_op["medido"].get(t, np.nan),
            "valor_equivalente": x,
            "n_validos": int(n_ok) if np.isfinite(n_ok) else 0,
            "n_anios_cal": len(muestra),
            "media_cal": muestra.mean() if len(muestra) else np.nan,
            "valor": f(x, muestra) if valido else np.nan,
        })
    return pd.DataFrame(filas)


# ── Fechas de corte ────────────────────────────────────────────────────────

def cortes_por_dias(inicio, fin, dias_mes=(1, 11, 21)) -> pd.DatetimeIndex:
    """Fechas de corte en los días del mes indicados (por defecto 1, 11 y 21)."""
    d = pd.date_range(inicio, fin, freq="D")
    return d[d.day.isin(list(dias_mes))]
