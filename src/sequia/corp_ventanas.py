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


# ── Agregación ─────────────────────────────────────────────────────────────

def agregar_ventana(serie_diaria: pd.Series, dias: int, min_validos: int,
                    como: str = "suma") -> pd.DataFrame:
    """Agrega una serie diaria sobre ventanas móviles de `dias` días.

    Args:
        serie_diaria: Serie con DatetimeIndex diario (se completa a frecuencia D).
        dias: Largo de la ventana en días.
        min_validos: Mínimo de días con dato; si no se cumple, el valor es NaN.
        como: "suma" (PPT, mm), "media" (caudal, m³/s) o
              "secos" (conteo de días con PPT < UMBRAL_DIA_SECO_MM).

    Returns:
        DataFrame indexado por día con columnas "valor" (agregado de la
        ventana que termina ese día) y "n_validos".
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

    return pd.DataFrame({"valor": valor.where(n_ok >= min_validos),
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


# ── Cálculo para una lista de cortes ───────────────────────────────────────

def calcular_indicador(serie_cal: pd.Series, serie_op: pd.Series, cortes,
                       dias: int, min_validos: int, como: str, metodo: str,
                       cal: tuple[int, int], min_anios: int = 20) -> pd.DataFrame:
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

    Returns:
        DataFrame con fecha_corte, valor_bruto, n_validos, n_anios_cal,
        media_cal y valor (indicador estandarizado).
    """
    agg_cal = agregar_ventana(serie_cal, dias, min_validos, como)["valor"]
    agg_op = agregar_ventana(serie_op, dias, min_validos, como)
    f = ESTANDARIZADORES[metodo]

    filas = []
    for t in pd.DatetimeIndex(cortes):
        x = agg_op["valor"].get(t, np.nan)
        n_ok = agg_op["n_validos"].get(t, 0)
        muestra = muestra_calibracion(agg_cal, t, cal)
        valido = np.isfinite(x) and len(muestra) >= min_anios
        filas.append({
            "fecha_corte": t,
            "valor_bruto": x,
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
