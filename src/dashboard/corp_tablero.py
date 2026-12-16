"""
corp_tablero.py
---------------
Genera el tablero HTML a partir de lo que dejo corp_indicadores.py.

El archivo que produce es autocontenido: los datos van embebidos y los
graficos son SVG escrito a mano, sin Plotly ni CDN. Asi abre con doble clic
desde cualquier carpeta, sin servidor y sin internet, que es como se va a
consultar en campo.

Muestra, por cuenca, el SPI de 30 y 90 dias y los dias sin lluvia en 30 dias en
cada corte, el estado del ENSO, y de forma explicita los cortes que NO se
pudieron calcular con su motivo. Un hueco sin explicacion en un tablero de
sequia se lee como "no hay sequia", que es justo lo contrario de lo que pasa
cuando falta el dato.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-04
"""

from __future__ import annotations

import html
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src" / "sequia"))

import corp_config as C  # noqa: E402
import corp_ventanas as V  # noqa: E402

# ── Configuracion (editar aqui) ────────────────────────────────────────────
CUENCAS: tuple[str, ...] = ("qgrande", "tapias")
MESES_A_MOSTRAR: int = 3
DIAS_REPORTANDO: int = 7      # el CDIAC actualiza cada semana
SALIDA = "dashboard/corp_tablero_sequia.html"

# Escala de la OMM para el SPI. Son categorias descriptivas del indice, no
# estados de alerta: la regla de alerta es otra decision y no esta tomada.
CATEGORIAS_SPI = [
    (2.0, float("inf"), "Extremadamente húmedo", "#1d4ed8"),
    (1.5, 2.0, "Muy húmedo", "#3b82f6"),
    (1.0, 1.5, "Moderadamente húmedo", "#93c5fd"),
    (-1.0, 1.0, "Normal", "#ffffff"),
    (-1.5, -1.0, "Moderadamente seco", "#fbbf24"),
    (-2.0, -1.5, "Severamente seco", "#f97316"),
    (float("-inf"), -2.0, "Extremadamente seco", "#dc2626"),
]

# El blanco lleva siempre un borde gris claro. El gris relleno queda solo para
# "sin dato", que antes se confundia con "Normal".
BLANCO = "#ffffff"
BORDE_BLANCO = "#cbd5e1"
GRIS_SIN_DATO = "#e2e8f0"

# Abreviaturas en espanol. No se usa strftime("%b") porque depende del
# locale del sistema y en Windows sale en ingles.
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep",
         "oct", "nov", "dic")


def _fecha(d) -> str:
    """Fecha corta en espanol: 01 dic 2026."""
    return f"{d.day:02d} {MESES[d.month - 1]} {d.year}"


def _trimestre(fecha_central) -> str:
    """Meses de una temporada del CPC a partir de su mes central.

    Args:
        fecha_central: fecha del mes del medio (octubre para SON).

    Returns:
        Texto "Sep–Nov". El ano que la acompana es el del mes central, que es
        como lo publica el CPC: Dic–Feb 2026 empieza en diciembre de 2025.
    """
    m = fecha_central.month - 1
    ini, fin = MESES[(m - 1) % 12], MESES[(m + 1) % 12]
    return f"{ini.capitalize()}–{fin.capitalize()}"


def _periodo(corte, dias: int) -> str:
    """Periodo que cubre la ventana que termina en el corte.

    Args:
        corte: fecha de corte.
        dias: largo de la ventana.

    Returns:
        Texto "02 nov 2026 - 01 dic 2026".
    """
    import datetime as _dt
    ini = corte - _dt.timedelta(days=dias - 1)
    return f"{_fecha(ini)} – {_fecha(corte)}"


def categoria_spi(v: float) -> tuple[str, str]:
    """Categoria y color de la OMM para un valor de SPI.

    Args:
        v: valor del SPI.

    Returns:
        Par (nombre de la categoria, color hexadecimal).
    """
    for bajo, alto, nombre, color in CATEGORIAS_SPI:
        if bajo <= v < alto:
            return nombre, color
    return "Normal", BLANCO


def texto_spi(v: float) -> str:
    """Valor del SPI para mostrar; en el tope del calculo usa ≤ o ≥.

    El indice se recorta a ±3.09, asi que ahi el numero es una cota y no una
    medida: publicar "-3.09" a secas aparenta una precision que no tiene.
    """
    if v <= -V.SPI_LIMITE:
        return f"≤ -{V.SPI_LIMITE}"
    if v >= V.SPI_LIMITE:
        return f"≥ +{V.SPI_LIMITE}"
    return f"{v:+.2f}"


# ── Graficos en SVG ────────────────────────────────────────────────────────
def _barras(datos: list[dict], alto: int = 170, ancho_barra: int = 46,
            cero_al_medio: bool = True, media: list[float] | None = None,
            formato: str = "{:+.2f}") -> str:
    """Dibuja un grafico de barras en SVG.

    Args:
        datos: lista de {etiqueta, valor, color, titulo}. valor None dibuja
            una barra vacia, que es como se muestran los cortes sin calcular.
            Opcional: texto, que reemplaza la etiqueta numerica.
        alto: alto del area de dibujo en px.
        ancho_barra: ancho de cada barra con su separacion.
        cero_al_medio: True ubica el cero segun el rango (para el SPI, que es
            positivo y negativo); False apoya las barras en la base.
        media: serie de la media climatologica, para dibujarla encima.
        formato: formato de la etiqueta numerica.

    Returns:
        El elemento <svg> como texto.
    """
    n = len(datos)
    ancho = max(n * ancho_barra, 60)
    valores = [d["valor"] for d in datos if d["valor"] is not None]
    if media:
        valores += [m for m in media if m is not None]
    if not datos:
        return ""
    if not valores:
        # ningun corte se pudo calcular: solo las marcas de "sin dato"
        valores, alto = [0.0], 50

    vmax = max(valores + ([0.0] if cero_al_medio else []))
    vmin = min(valores + ([0.0] if cero_al_medio else [0.0]))
    if vmax == vmin:
        vmax, vmin = vmax + 1, vmin - 1
    margen = (vmax - vmin) * 0.18
    vmax, vmin = vmax + margen, vmin - margen

    def y(v: float) -> float:
        return alto - (v - vmin) / (vmax - vmin) * alto

    partes = [f'<svg viewBox="0 0 {ancho} {alto + 46}" class="gr" '
              f'preserveAspectRatio="xMidYMid meet" role="img">']
    y0 = y(0)
    partes.append(f'<line x1="0" y1="{y0:.1f}" x2="{ancho}" y2="{y0:.1f}" '
                  f'class="eje"/>')

    rotulos = []        # van al final, para que la media no los tape
    for i, d in enumerate(datos):
        cx = i * ancho_barra + ancho_barra / 2
        bw = ancho_barra * 0.58
        titulo = html.escape(d.get("titulo", ""))
        if d["valor"] is None:
            partes.append(
                f'<rect x="{cx - bw/2:.1f}" y="{y0 - 8:.1f}" width="{bw:.1f}" '
                f'height="8" fill="{GRIS_SIN_DATO}" rx="2">'
                f'<title>{titulo}</title></rect>'
                f'<text x="{cx:.1f}" y="{y0 - 13:.1f}" class="nd">sin dato</text>')
        else:
            v = d["valor"]
            yv = y(v)
            top, h = (yv, y0 - yv) if v >= 0 else (y0, yv - y0)
            partes.append(
                f'<rect x="{cx - bw/2:.1f}" y="{top:.1f}" width="{bw:.1f}" '
                f'height="{max(h, 1.5):.1f}" fill="{d["color"]}" rx="2"'
                + (f' stroke="{BORDE_BLANCO}" stroke-width="1.5"'
                   if d["color"] == BLANCO else "")
                + f'><title>{titulo}</title></rect>')
            ty = top - 5 if v >= 0 else top + h + 13
            rotulos.append(f'<text x="{cx:.1f}" y="{ty:.1f}" class="val">'
                          f'{d.get("texto") or formato.format(v)}</text>')
        # "11 sep": el dia arriba y el mes abajo
        dia, _, mes = d["etiqueta"].partition(" ")
        partes.append(f'<text x="{cx:.1f}" y="{alto + 16:.1f}" class="et">'
                      f'{html.escape(dia)}</text>')
        partes.append(f'<text x="{cx:.1f}" y="{alto + 28:.1f}" class="et2">'
                      f'{html.escape(mes)}</text>')

    if media:
        pts = [f"{i * ancho_barra + ancho_barra / 2:.1f},{y(m):.1f}"
               for i, m in enumerate(media) if m is not None]
        if len(pts) > 1:
            partes.append(f'<polyline points="{" ".join(pts)}" class="media"/>')

    partes += rotulos
    partes.append("</svg>")
    return "".join(partes)


def _barras_agrupadas(etiquetas: list[tuple[str, str]], series: list[dict],
                      alto: int = 200, ancho_grupo: int = 64,
                      bandas: tuple[float, float] | None = None) -> str:
    """Dibuja dos o mas series de barras lado a lado por categoria.

    Se usa para el ONI y el RONI, que comparten eje y hay que leer juntos.

    Args:
        etiquetas: por grupo, (linea de arriba, linea de abajo). Para el ENSO
            son la temporada de tres meses y el ano.
        series: lista de {nombre, color, valores, titulos}.
        alto: alto del area de dibujo en px.
        ancho_grupo: ancho de cada grupo de barras.
        bandas: umbrales (positivo, negativo) a sombrear de fondo. Para el
            ENSO son +0.5 y -0.5, que separan Nino y Nina de lo neutral.

    Returns:
        El elemento <svg> como texto, con su leyenda.
    """
    n = len(etiquetas)
    ancho = max(n * ancho_grupo, 80)
    todos = [v for s in series for v in s["valores"] if v is not None]
    if not todos:
        return '<p class="vacio">Sin datos para graficar.</p>'

    # Eje simetrico: si llega a +3 por arriba, llega a -3 por abajo. Asi el
    # cero queda al medio y se ve de un vistazo de que lado esta el indice.
    tope = max(abs(v) for v in todos) or 1.0
    # Con bandas se deja mas aire: el rotulo de cada una va pegado al borde y
    # ninguna barra puede llegar hasta alli, sea cual sea el valor.
    tope *= 1.34 if bandas else 1.16
    vmax, vmin = tope, -tope

    def y(v: float) -> float:
        return alto - (v - vmin) / (vmax - vmin) * alto

    p = [f'<svg viewBox="0 0 {ancho} {alto + 40}" class="gr" '
         f'preserveAspectRatio="xMidYMid meet" role="img">']

    if bandas:
        alto_pos, bajo_neg = bandas
        yb = y(alto_pos)
        if yb > 0:
            p.append(f'<rect x="0" y="0" width="{ancho}" height="{yb:.1f}" '
                     f'fill="#fecaca"/>')
        yn = y(bajo_neg)
        if yn < alto:
            p.append(f'<rect x="0" y="{yn:.1f}" width="{ancho}" '
                     f'height="{alto - yn:.1f}" fill="#bfdbfe"/>')
        for v, txt, yt, col in (
                (alto_pos, "El Niño +0.5", 12, "#b91c1c"),
                (bajo_neg, "La Niña −0.5", alto - 5, "#1d4ed8")):
            p.append(f'<line x1="0" y1="{y(v):.1f}" x2="{ancho}" '
                     f'y2="{y(v):.1f}" class="umbral"/>')
            # en style y no como atributo: la hoja de estilos centra todo <text>
            p.append(f'<text x="7" y="{yt:.1f}" class="umbral-t" '
                     f'style="text-anchor:start;fill:{col}">{txt}</text>')

    y0 = y(0)
    p.append(f'<line x1="0" y1="{y0:.1f}" x2="{ancho}" y2="{y0:.1f}" class="eje"/>')

    k = len(series)
    bw = ancho_grupo * 0.74 / k
    for i, (arriba, abajo) in enumerate(etiquetas):
        base = i * ancho_grupo + ancho_grupo * 0.13
        for j, serie in enumerate(series):
            v = serie["valores"][i]
            if v is None:
                continue
            x = base + j * bw
            yv = y(v)
            top, h = (yv, y0 - yv) if v >= 0 else (y0, yv - y0)
            p.append(f'<rect x="{x:.1f}" y="{top:.1f}" width="{bw * 0.86:.1f}" '
                     f'height="{max(h, 1.5):.1f}" fill="none" '
                     f'stroke="{serie["color"]}" stroke-width="2" rx="1.5">'
                     f'<title>{html.escape(serie["titulos"][i])}</title></rect>')
            ty = top - 4 if v >= 0 else top + h + 11
            p.append(f'<text x="{x + bw * 0.43:.1f}" y="{ty:.1f}" class="val2">'
                     f'{v:+.1f}</text>')
        cx = i * ancho_grupo + ancho_grupo / 2
        p.append(f'<text x="{cx:.1f}" y="{alto + 15:.1f}" class="et">'
                 f'{html.escape(arriba)}</text>')
        p.append(f'<text x="{cx:.1f}" y="{alto + 28:.1f}" class="et2">'
                 f'{html.escape(abajo)}</text>')
    p.append("</svg>")

    leyenda = "".join(
        f'<span class="ll"><i style="border-color:{s["color"]}"></i>'
        f'{html.escape(s["nombre"])}</span>' for s in series)
    return "".join(p) + f'<p class="leyenda">{leyenda}</p>'


# ── Lectura de lo que dejo el calculo ──────────────────────────────────────
def _indicadores(cuenca_id: str) -> pd.DataFrame:
    """Lee los indicadores arealmente publicables de una cuenca.

    Args:
        cuenca_id: identificador de la cuenca.

    Returns:
        Tabla filtrada a tipo=areal y publicar=True, recortada a los ultimos
        MESES_A_MOSTRAR meses. Vacia si no hay archivo.
    """
    ruta = RAIZ / "salidas" / f"indicadores_{cuenca_id}_operacion.csv"
    if not ruta.exists():
        return pd.DataFrame()
    df = pd.read_csv(ruta, parse_dates=["fecha_corte"])
    df = df[df["tipo"] == "areal"]
    if "publicar" in df.columns:
        df = df[df["publicar"].astype(str).str.lower() == "true"]
    if df.empty:
        return df
    desde = df["fecha_corte"].max() - pd.DateOffset(months=MESES_A_MOSTRAR)
    return df[df["fecha_corte"] >= desde].sort_values("fecha_corte")


def _estaciones(cuenca_id: str, corte: pd.Timestamp,
                dias_ventana: int) -> pd.DataFrame:
    """Estado de las estaciones de la cuenca, medido sobre los datos.

    Todo sale de los archivos diarios. Las observaciones escritas a mano en
    estaciones_simac.csv no se leen: son notas de mantenimiento.

    Args:
        cuenca_id: identificador de la cuenca.
        corte: ultimo corte del tablero.
        dias_ventana: largo de la ventana que termina en el corte.

    Returns:
        Una fila por estacion, con los dias validos y la mediana de registros
        diarios dentro de la ultima ventana.
    """
    inv = pd.read_csv(RAIZ / "data" / "estaciones" / "estaciones_simac.csv",
                      dtype={"station_sk": "Int64"})
    inv = inv[(inv["cuenca"] == cuenca_id) & (inv["variable"] == "precipitacion")]
    filas = []
    for _, f in inv.iterrows():
        ultimo, dias, validos, registros = None, None, 0, None
        ruta = (RAIZ / "data" / "processed"
                / f"diario_{int(f['station_sk'])}_precipitacion.csv")
        if ruta.exists():
            d = pd.read_csv(ruta, parse_dates=["fecha"], index_col="fecha")
            s = d["precipitacion"].dropna()
            v = d.loc[corte - pd.Timedelta(days=dias_ventana - 1):corte]
            validos = int(v["precipitacion"].notna().sum())
            if not v.empty:
                # un dia sin filas en la API cuenta como cero registros
                registros = int(v["n_registros"].fillna(0).median())
            if not s.empty:
                ultimo = s.index.max().date()
                dias = (date.today() - ultimo).days
        filas.append({"nombre": f["nombre"], "cota": f["cota_msnm"],
                      "ultimo": ultimo, "dias": dias,
                      "validos": validos, "registros": registros})
    return pd.DataFrame(filas)


def _pesos(cuenca_id: str) -> pd.DataFrame:
    """Combinaciones de Thiessen que se usaron, de mas a menos dias."""
    ruta = RAIZ / "salidas" / f"thiessen_{cuenca_id}.csv"
    if not ruta.exists():
        return pd.DataFrame()
    return pd.read_csv(ruta).sort_values("n_dias", ascending=False)


def _enso(meses: int = 14) -> pd.DataFrame:
    """Ultimas temporadas del ONI y el RONI."""
    ruta = RAIZ / "data" / "enso" / "oni_roni.csv"
    if not ruta.exists():
        return pd.DataFrame()
    df = pd.read_csv(ruta, parse_dates=["fecha_central"])
    return df.sort_values("fecha_central").tail(meses)


# ── Armado del HTML ────────────────────────────────────────────────────────
def _tarjeta(titulo: str, valor: str, pie: str, color: str) -> str:
    """Tarjeta grande con el ultimo valor de un indicador."""
    return (f'<div class="tar" style="border-left-color:{color}">'
            f'<div class="tar-t">{html.escape(titulo)}</div>'
            f'<div class="tar-v">{html.escape(valor)}</div>'
            f'<div class="tar-p">{pie}</div></div>')


def _tarjeta_spi(spi: pd.DataFrame, dias: int) -> str:
    """Tarjeta con el ultimo SPI calculado de una ventana.

    Args:
        spi: cortes de esa ventana que muestra el tablero.
        dias: largo de la ventana.

    Returns:
        La tarjeta. Si ningun corte se pudo calcular, dice "Sin dato" y cuantos
        dias con registro tiene la ultima ventana. Vacio si no hay cortes.
    """
    if spi.empty:
        return ""
    titulo = f"SPI-{dias} días"
    ok = spi[spi["valor"].notna()]
    if ok.empty:
        u = spi.iloc[-1]
        return _tarjeta(
            titulo, "Sin dato",
            f'<span class="min">{_periodo(u["fecha_corte"], dias)}<br>'
            f'{u["n_validos"]:.0f} días con registro de {dias}</span>',
            BORDE_BLANCO)
    u = ok.iloc[-1]
    nombre, color = categoria_spi(float(u["valor"]))
    return _tarjeta(
        titulo, texto_spi(float(u["valor"])),
        f'{nombre}<br><span class="min">{_periodo(u["fecha_corte"], dias)}</span>',
        BORDE_BLANCO if color == BLANCO else color)


def _leyenda_spi() -> str:
    """Las categorias del SPI con su color, de mas seco a mas humedo."""
    piezas = "".join(
        f'<span><i style="background:{color};border-color:'
        f'{BORDE_BLANCO if color == BLANCO else color}"></i>{nombre}</span>'
        for _, _, nombre, color in reversed(CATEGORIAS_SPI))
    return f'<p class="leyenda cat">{piezas}</p>'


def _nota_sin_dato(df: pd.DataFrame, minimo: int, dias: int) -> str:
    """Explica por que hay barras "sin dato"; vacio si se calculo todo.

    Args:
        df: indicadores de la cuenca que muestra el tablero.
        minimo: dias con dato que exige la ventana.
        dias: largo de la ventana.

    Returns:
        HTML de la nota. Texto aprobado por Mateo el 2026-12-16.
    """
    sin_calc = df[df["valor"].isna()]
    if sin_calc.empty:
        return ""
    if (sin_calc["n_validos"] < minimo).all():
        varias = sin_calc["n_estaciones"].max() > 1
        quien = "las estaciones registraron" if varias else "la estación registró"
        texto = (f"Sin dato: {quien} menos de {minimo} de los {dias} días.")
    else:
        # falta climatologia u otro motivo: se dice el que dejo el calculo
        texto = f'Sin dato: {html.escape(str(sin_calc["no_calculable"].iloc[0]))}.'
    return f'<p class="leyenda">{texto}</p>'


def _barras_spi(spi: pd.DataFrame) -> str:
    """Grafica de barras del SPI, con el color de cada categoria."""
    d_spi = []
    for _, f in spi.iterrows():
        if pd.isna(f["valor"]):
            d_spi.append({"etiqueta": _fecha(f["fecha_corte"])[:6], "valor": None,
                          "color": GRIS_SIN_DATO,
                          "titulo": f'{f["fecha_corte"]:%d/%m/%Y}: '
                                    f'{f["no_calculable"]}'})
        else:
            catn, catc = categoria_spi(float(f["valor"]))
            d_spi.append({"etiqueta": _fecha(f["fecha_corte"])[:6],
                          "valor": float(f["valor"]), "color": catc,
                          "texto": texto_spi(float(f["valor"])).replace(" ", ""),
                          "titulo": f'{f["fecha_corte"]:%d/%m/%Y}: {catn}. '
                                    f'{f["valor_bruto"]:.1f} mm frente a una '
                                    f'media de {f["media_cal"]:.1f} mm'})
    return _barras(d_spi, cero_al_medio=True, ancho_barra=38)


def _grafica_spi_extra(cfg: dict, df: pd.DataFrame, dias: int) -> str:
    """Grafica de un SPI con otro largo de ventana, con su nota de sin dato.

    Args:
        cfg: configuracion de la cuenca.
        df: indicadores de la cuenca que muestra el tablero.
        dias: largo de la ventana.

    Returns:
        El bloque HTML, o vacio si esa ventana no tiene ningun corte.
    """
    g = df[df["indicador"] == f"SPI_{dias}"]
    if g.empty:
        return ""
    nota = _nota_sin_dato(g, C.min_validos(C.con_ventana(cfg, dias)), dias)
    return (f'<div class="g"><h3>SPI de {dias} días</h3>'
            f'{_barras_spi(g)}{nota}</div>')


def _panel_cuenca(cuenca_id: str) -> str:
    """Arma el bloque HTML de una cuenca."""
    cfg = C.cargar_cuenca(cuenca_id)
    nombre = cfg["cuenca"]["nombre"]
    v, cal = cfg["ventanas"], cfg["calibracion"]
    df = _indicadores(cuenca_id)

    cab = f'<h2>Indicadores {html.escape(nombre)}</h2>'

    if df.empty:
        return (f'<section class="cuenca">{cab}'
                f'<p class="aviso">No hay indicadores calculados para esta '
                f'cuenca.</p></section>')

    spi = df[df["indicador"] == "SPI"]
    dsl = df[df["indicador"] == "DSL_dias"]

    n_dias = int(v["dias"])

    # ── tarjetas con el ultimo valor ──
    tarjetas = []
    tarjetas.append(_tarjeta_spi(spi, n_dias))
    tarjetas += [_tarjeta_spi(df[df["indicador"] == f"SPI_{d}"], d)
                 for d in v["spi_adicionales"]]
    ok_dsl = dsl[dsl["valor"].notna()]
    if not ok_dsl.empty:
        u = ok_dsl.iloc[-1]
        tarjetas.append(_tarjeta(
            "Días sin lluvia", f'{u["valor"]:.0f} de {u["n_validos"]:.0f}',
            f'media histórica {u["media_cal"]:.1f}<br>'
            f'<span class="min">'
            f'{_periodo(u["fecha_corte"], int(v["dias"]))}<br>'
            f'{u["n_validos"]:.0f} días con registro de {v["dias"]}</span>',
            BORDE_BLANCO))

    # ── graficos ──
    graficas_extra = "".join(
        _grafica_spi_extra(cfg, df, d) for d in v["spi_adicionales"])

    d_dsl, medias = [], []
    for _, f in dsl.iterrows():
        medias.append(None if pd.isna(f["media_cal"]) else float(f["media_cal"]))
        if pd.isna(f["valor"]):
            d_dsl.append({"etiqueta": _fecha(f["fecha_corte"])[:6], "valor": None,
                          "color": GRIS_SIN_DATO,
                          "titulo": f'{f["fecha_corte"]:%d/%m/%Y}: '
                                    f'{f["no_calculable"]}'})
        else:
            # Un solo color a proposito: todavia no hay umbrales que digan
            # cuantos dias sin lluvia son pocos o muchos. La referencia es la
            # linea de la media.
            d_dsl.append({"etiqueta": _fecha(f["fecha_corte"])[:6],
                          "valor": float(f["valor"]), "color": BLANCO,
                          "titulo": f'{f["fecha_corte"]:%d/%m/%Y}: '
                                    f'{f["valor"]:.0f} días sin lluvia de '
                                    f'{f["n_validos"]:.0f} con registro. '
                                    f'Media histórica {f["media_cal"]:.1f}'})

    # ── estaciones ──
    est = _estaciones(cuenca_id, df["fecha_corte"].max(), n_dias)
    filas_est = []
    for _, f in est.iterrows():
        # el estado sale de la fecha del ultimo dato, no de una marca a mano
        if pd.isna(f["dias"]):
            estado = '<span class="off">sin datos</span>'
        elif f["dias"] <= DIAS_REPORTANDO:
            estado = '<span class="ok">reportando</span>'
        else:
            estado = (f'<span class="mal">{int(f["dias"])} días sin '
                      'reportar</span>')
        filas_est.append(
            f'<tr><td>{html.escape(str(f["nombre"]))}</td>'
            f'<td class="num">{f["cota"]} m</td><td>{estado}</td>'
            f'<td class="num">{f["validos"]} de {n_dias}</td>'
            f'<td class="num">'
            f'{"—" if pd.isna(f["registros"]) else int(f["registros"])}</td>'
            f'<td class="min">{f["ultimo"] or "—"}</td></tr>')

    pesos = _pesos(cuenca_id)

    def _combinacion(r: pd.Series) -> str:
        """Texto de una combinacion. Ojo: float('nan') es truthy."""
        w = r["pesos"]
        if pd.isna(w) or not str(w).strip():
            return "ninguna estación reportando"
        return str(w)

    filas_w = "".join(
        f'<tr><td>{html.escape(_combinacion(r))}</td>'
        f'<td class="num">{int(r["n_dias"])}</td></tr>'
        for _, r in pesos.iterrows()) or '<tr><td colspan="2">—</td></tr>'

    pie_sin = _nota_sin_dato(pd.concat([spi, dsl]), C.min_validos(cfg), n_dias)

    return f"""<section class="cuenca">
{cab}
<div class="tarjetas">{"".join(tarjetas)}</div>
<div class="g"><h3>SPI de {n_dias} días</h3>{_barras_spi(spi)}</div>
{graficas_extra}
<div class="g">{_leyenda_spi()}</div>
<div class="g"><h3>Días sin lluvia en {n_dias} días</h3>
  {_barras(d_dsl, cero_al_medio=False, media=medias, formato="{:.0f}",
           ancho_barra=38)}
  <p class="leyenda"><span class="lm"></span> media histórica del mismo
    corte en {cal["anios"][0]}–{cal["anios"][1]}</p></div>
{_panel_ssi(cuenca_id)}
{pie_sin}
<details><summary>Estaciones y pesos de Thiessen</summary>
  <div class="dos">
    <table><thead><tr><th>Estación</th><th>Cota</th><th>Estado</th>
      <th>Días con dato</th><th>Registros por día</th>
      <th>Último dato</th></tr></thead>
      <tbody>{"".join(filas_est)}</tbody></table>
    <table><thead><tr><th>Combinación usada</th><th>Días</th></tr></thead>
      <tbody>{filas_w}</tbody></table>
  </div>
</details>
</section>"""


def _panel_ssi(cuenca_id: str) -> str:
    """Recuadro del SSI para las cuencas que tienen estacion de caudal.

    Se dibuja aunque no haya valores: el indice esta previsto para esta
    cuenca y conviene que el tablero diga por que todavia no sale, en vez de
    dejar un hueco que se lee como que no hace falta.

    Args:
        cuenca_id: identificador de la cuenca.

    Returns:
        El bloque HTML, o vacio si la cuenca no tiene estacion de caudal.
    """
    inv = pd.read_csv(RAIZ / "data" / "estaciones" / "estaciones_simac.csv")
    hay = inv[(inv["cuenca"] == cuenca_id)
              & (inv["variable"].isin(["caudal", "nivel"]))]
    if hay.empty:
        return ""
    return """<div class="g pendiente"><h3>SSI de 30 días</h3>
<p>En construcción.</p></div>"""


def _panel_enso() -> str:
    """Bloque del ENSO: va arriba y ocupa el ancho de las dos columnas.

    El ONI y el RONI son regionales, iguales para las dos cuencas, asi que
    no tiene sentido repetirlos en cada columna.

    El eje va por temporada de tres meses, que es la unidad en que el CPC los
    publica: cada valor es un promedio movil trimestral, no un dato mensual.
    """
    df = _enso()
    if df.empty:
        return ""
    u = df.iloc[-1]

    etiquetas = [(_trimestre(f["fecha_central"]), str(int(f["anio"])))
                 for _, f in df.iterrows()]
    titulos = [f'{_trimestre(f["fecha_central"])} {int(f["anio"])} — ONI {f["oni"]:+.2f}, '
               f'RONI {f["roni"]:+.2f}' for _, f in df.iterrows()]
    series = [
        {"nombre": "ONI", "color": "#1e293b",
         "valores": [float(v) for v in df["oni"]], "titulos": titulos},
        {"nombre": "RONI", "color": "#0d9488",
         "valores": [float(v) for v in df["roni"]], "titulos": titulos},
    ]

    fase = ("El Niño" if u["oni"] >= 0.5 else
            "La Niña" if u["oni"] <= -0.5 else "Neutral")
    col = ("#dc2626" if u["oni"] >= 1.5 else "#f97316" if u["oni"] >= 0.5
           else "#1d4ed8" if u["oni"] <= -1.5 else "#3b82f6"
           if u["oni"] <= -0.5 else "#cbd5e1")

    return f"""<section class="cuenca ancho">
<h2>El Niño / La Niña</h2>
<p class="sub">Índices del Niño 3.4 del Climate Prediction Center de la NOAA.
Son regionales: valen igual para las dos cuencas. Cada valor corresponde al
promedio de tres meses seguidos.</p>
<div class="tarjetas">
{_tarjeta("ONI", f'{u["oni"]:+.2f}',
          f'{fase}<br><span class="min">{_trimestre(u["fecha_central"])} '
          f'{int(u["anio"])}</span>', col)}
{_tarjeta("RONI", f'{u["roni"]:+.2f}',
          f'ONI relativo<br><span class="min">{_trimestre(u["fecha_central"])} '
          f'{int(u["anio"])}</span>', col)}
</div>
<div class="g"><h3>ONI y RONI por trimestre</h3>
{_barras_agrupadas(etiquetas, series, bandas=(0.5, -0.5))}</div>
</section>"""


def _logos() -> str:
    """Incrusta los logos de dashboard/logos/ en el encabezado.

    Van embebidos en base64 y no como rutas, para que el HTML siga abriendo
    con doble clic desde cualquier carpeta aunque se mueva solo.

    Returns:
        El bloque HTML de los logos, o vacio si no hay ninguno.
    """
    import base64
    import mimetypes

    carpeta = RAIZ / "dashboard" / "logos"
    if not carpeta.exists():
        return ""
    archivos = sorted((p for p in carpeta.iterdir()
                      if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".svg",
                                              ".webp")),
                      key=lambda p: p.name.lower())
    piezas = []
    for p in archivos:
        tipo = mimetypes.guess_type(p.name)[0] or "image/png"
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        piezas.append(f'<img src="data:{tipo};base64,{b64}" '
                      f'alt="{html.escape(p.stem)}">')
    return f'<div class="logos">{"".join(piezas)}</div>' if piezas else ""


ESTILO = """
:root{--tinta:#0f172a;--suave:#64748b;--linea:#e2e8f0;--fondo:#f8fafc;
      --papel:#ffffff;--acento:#0f766e}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--tinta);
     font:15px/1.55 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.envoltura{max-width:1240px;margin:0 auto;padding:28px 16px 60px}
header.top{border-bottom:3px solid var(--acento);padding-bottom:14px;
           margin-bottom:22px;display:flex;align-items:center;gap:18px;
           justify-content:space-between}
.logos{display:flex;align-items:center;gap:16px;flex-shrink:0;
       margin-left:auto}
.logos img{height:52px;width:auto;display:block}
header.top h1{margin:0 0 4px;font-size:25px;letter-spacing:-.02em}
header.top .sub{margin:0;color:var(--suave);font-size:13.5px}
.columnas{display:grid;grid-template-columns:1fr 1fr;gap:20px;align-items:start}
.cuenca{background:var(--papel);border:1px solid var(--linea);border-radius:10px;
        padding:18px 20px;margin-bottom:20px}
.cuenca.ancho{margin-bottom:20px}
.columnas .cuenca{margin-bottom:0}
.cuenca h2{margin:0 0 3px;font-size:19px}
.cuenca .sub{margin:0 0 16px;color:var(--suave);font-size:13px}
.tarjetas{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:20px}
.columnas .tarjetas{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.columnas .tar{padding:12px 11px}
.tar{flex:1 1 240px;background:var(--fondo);border:1px solid var(--linea);
     border-left:5px solid #cbd5e1;border-radius:8px;padding:12px 15px}
.tar-t{font-size:12px;text-transform:uppercase;letter-spacing:.06em;
       color:var(--suave)}
.tar-v{font-size:29px;font-weight:650;letter-spacing:-.02em;margin:2px 0 3px}
.tar-p{font-size:13px;color:var(--suave)}
.min{font-size:11.5px}
.g{min-width:0;margin-bottom:18px}
.g:last-of-type{margin-bottom:0}
.g h3{margin:0 0 8px;font-size:14px;font-weight:600}
.g.pendiente{background:var(--fondo);border:1px dashed #cbd5e1;border-radius:8px;
             padding:12px 14px}
.g.pendiente p{margin:0 0 6px;font-size:12.5px;color:var(--suave)}
.g.pendiente p:last-child{margin-bottom:0}
.gr{width:100%;height:auto;overflow:visible}
.eje{stroke:#94a3b8;stroke-width:1}
.media{fill:none;stroke:#0f766e;stroke-width:2;stroke-dasharray:5 3}
text{text-anchor:middle;font-family:inherit}
.val{font-size:10.5px;fill:#334155;font-weight:600;
     paint-order:stroke;stroke:#fff;stroke-width:3px}
.val2{font-size:9px;fill:#475569;font-weight:600}
.umbral{stroke:#cbd5e1;stroke-width:1;stroke-dasharray:3 3}
.umbral-t{font-size:10px;font-weight:600}
.ll{display:inline-flex;align-items:center;gap:5px;margin-right:14px}
.ll i{width:12px;height:12px;border-radius:2px;display:inline-block;
      border:2px solid}
.cat{display:flex;flex-wrap:wrap;gap:3px 13px;margin-top:8px}
.cat span{display:inline-flex;align-items:center;gap:5px}
.cat i{width:11px;height:11px;border-radius:2px;border:1px solid}
.nd{font-size:9px;fill:#94a3b8}
.et{font-size:10px;fill:#475569}
.et2{font-size:9px;fill:#94a3b8}
.leyenda{font-size:11.5px;color:var(--suave);margin:4px 0 0}
.lm{display:inline-block;width:16px;border-top:2px dashed var(--acento);
    vertical-align:middle}
.aviso{background:#fffbeb;border:1px solid #fde68a;border-left:5px solid #f59e0b;
       border-radius:7px;padding:11px 14px;margin-bottom:17px;font-size:13px}
.nota{font-size:12.5px;color:var(--suave);margin:14px 0 0}
details{margin-top:16px;border-top:1px solid var(--linea);padding-top:12px}
summary{cursor:pointer;font-size:13px;color:var(--acento);font-weight:600}
.dos{display:flex;gap:20px;flex-wrap:wrap;margin-top:12px}
table{flex:1 1 320px;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:5px 9px;border-bottom:1px solid var(--linea)}
th{color:var(--suave);font-weight:600;font-size:11px;text-transform:uppercase;
   letter-spacing:.04em}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.ok{color:#15803d}.mal{color:#b91c1c}.off{color:var(--suave)}
footer{color:var(--suave);font-size:12px;border-top:1px solid var(--linea);
       padding-top:14px;margin-top:8px}
footer code{background:var(--fondo);padding:1px 5px;border-radius:4px}
@media(max-width:900px){.columnas{grid-template-columns:1fr}
  header.top{flex-wrap:wrap;gap:12px}}
@media(max-width:620px){.columnas .tarjetas{grid-template-columns:1fr}.tar-v{font-size:25px}.logos img{height:40px}}
"""


def construir() -> str:
    """Arma el HTML completo del tablero.

    Returns:
        El documento como texto, listo para escribir a disco.
    """
    columnas = "".join(_panel_cuenca(c) for c in CUENCAS)
    paneles = f'{_panel_enso()}<div class="columnas">{columnas}</div>' 
    largos = sorted({int(d) for c in CUENCAS
                     for v in [C.cargar_cuenca(c)["ventanas"]]
                     for d in [v["dias"], *v["spi_adicionales"]]})
    ventanas = " o ".join(map(str, largos))
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Seguimiento sequía</title>
<style>{ESTILO}</style>
</head>
<body>
<div class="envoltura">
<header class="top">
  <div>
    <h1>Seguimiento sequía en Quebrada Grande y río Tapias</h1>
    <p class="sub">Corpocaldas · generado el {ahora}</p>
  </div>
  {_logos()}
</header>
{paneles}
<footer>
  <p>Cada valor corresponde a la ventana de {ventanas} días que termina en la
  fecha de corte, comparada con esa misma ventana del calendario en cada año de la
  climatología. La lluvia de operación viene de las estaciones del SIMAC,
  combinadas por polígonos de Thiessen recalculados con las estaciones
  disponibles cada día.</p>
  <p>Los cortes sin barra no son cero: son ventanas sin suficientes días con
  registro. El motivo está en <code>salidas/indicadores_&lt;cuenca&gt;_operacion.csv</code>,
  columna <code>no_calculable</code>.</p>
  <p>Generado por <code>src/dashboard/corp_tablero.py</code>. Archivo
  autocontenido: no requiere servidor ni conexión.</p>
</footer>
</div>
</body>
</html>"""


def main() -> None:
    """Escribe el tablero en disco."""
    destino = RAIZ / SALIDA
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(construir(), encoding="utf-8")
    kb = destino.stat().st_size / 1024
    print(f"  tablero -> {SALIDA}  ({kb:.0f} KB)")
    print(f"  abrir con doble clic: {destino}")


if __name__ == "__main__":
    main()
