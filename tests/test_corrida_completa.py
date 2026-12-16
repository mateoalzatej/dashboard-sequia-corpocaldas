"""
La cadena completa corre desde un clon limpio, sin ayuda de nadie.

Se copian SOLO los archivos que git versiona, se simulan las respuestas del
CDIAC y de la NOAA, y se lanza corp_actualizar en un proceso aparte. Si algo
depende de un archivo local, de un valor puesto a mano o de un paso previo,
esta prueba falla.
"""

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]

# Reemplaza solo la red. Todo lo demás es el código tal como se entrega.
LANZADOR = '''
import random, runpy, sys
from datetime import date, timedelta
sys.path[:0] = ["src", "src/descarga", "src/sequia", "src/dashboard"]
import corp_cdiac, corp_enso

# Una muda desde hace 60 dias, otra que no se puede consultar y una sin datos.
HOY = date.today()
CALLA = {"266": HOY - timedelta(days=60)}

def cdiac(url, payload, *a, **k):
    if payload["station_sk"] == "292":
        raise RuntimeError("estacion no habilitada")
    if payload["station_sk"] == "3":
        return {"data": [], "last_page": 1}
    ini, fin = (date.fromisoformat(payload[c]) for c in ("init_date", "finish_date"))
    var, filas, d = payload["variables"][0], [], ini
    fin = min(fin, CALLA.get(payload["station_sk"], fin))
    while d <= fin:
        azar = random.Random(f"{payload['station_sk']}{d}")
        lluvia = azar.choice([0, 0, 4.0, 12.0])
        for m in range(0, 1440, 5):
            v = (lluvia if m == 900 else 0.0) if var == "precipitacion" else 210.0
            filas.append({"fecha": d.isoformat(), "tiempo": f"{m//60:02d}:{m%60:02d}:00", var: v})
        d += timedelta(days=1)
    return {"data": filas, "last_page": 1}

def noaa(url):
    temporadas = list(corp_enso.TEMPORADAS)
    filas = [f"{t} {a} 26.5 1.00" for a in (2025, 2026) for t in temporadas]
    return "SEAS YR TOTAL ANOM\\n" + "\\n".join(filas)

corp_cdiac._post, corp_enso._descargar = cdiac, noaa
import corp_actualizar
sys.exit(corp_actualizar.main())
'''


@pytest.fixture(scope="module")
def corrida(tmp_path_factory):
    if not shutil.which("git") or not (RAIZ / ".git").exists():
        pytest.skip("Se necesita git para saber qué archivos se entregan")
    destino = tmp_path_factory.mktemp("clon")
    lista = subprocess.run(["git", "ls-files", "-z"], cwd=RAIZ, check=True,
                           capture_output=True).stdout.decode("utf-8")
    for rel in filter(None, lista.split("\0")):
        if (RAIZ / rel).exists():
            (destino / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(RAIZ / rel, destino / rel)
    r = subprocess.run([sys.executable, "-c", LANZADOR], cwd=destino,
                       capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "CDIAC_TOKEN": "prueba",
                            "PYTHONIOENCODING": "utf-8"})
    return destino, r


def test_corre_sin_nada_previo(corrida):
    destino, r = corrida
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    assert "nan" not in r.stdout.lower().split("estado de las estaciones")[-1]
    for cuenca in ("qgrande", "tapias"):
        df = pd.read_csv(destino / "salidas" / f"indicadores_{cuenca}_operacion.csv")
        spi = df[(df["indicador"] == "SPI") & (df["tipo"] == "areal")]
        assert spi["valor"].notna().any()
        assert set(spi["confianza"]) == {"firme"}      # no faltan días


def test_deja_una_copia_con_la_fecha(corrida):
    destino, _ = corrida
    copias = list((destino / "dashboard" / "historial").glob("tablero_*.html"))
    assert len(copias) == 1
    vivo = destino / "dashboard" / "corp_tablero_sequia.html"
    assert copias[0].read_bytes() == vivo.read_bytes()


def test_las_estaciones_entran_y_salen_solas(corrida):
    """Nadie marca cuáles están activas: lo dicen los datos."""
    destino, _ = corrida
    df = pd.read_csv(destino / "salidas" / "indicadores_qgrande_operacion.csv")
    n = df[(df["indicador"] == "SPI") & (df["tipo"] == "areal")]["n_estaciones"]
    assert n.iloc[0] == 2        # Supía todavía reportaba
    assert n.iloc[-1] == 1       # ya no
    tablero = (destino / "dashboard" / "corp_tablero_sequia.html").read_text("utf-8")
    assert "días sin reportar" in tablero and "sin datos" in tablero


def test_el_tablero_no_publica_notas_escritas_a_mano(corrida):
    destino, _ = corrida
    tablero = (destino / "dashboard" / "corp_tablero_sequia.html").read_text("utf-8")
    ruta = destino / "data" / "estaciones" / "estaciones_simac.csv"
    with ruta.open(encoding="utf-8", newline="") as fh:
        notas = [f["observaciones"] for f in csv.DictReader(fh) if f["observaciones"]]
    assert notas
    for nota in notas:
        for frase in filter(None, (x.strip() for x in nota.split("."))):
            if len(frase) > 15:
                assert frase not in tablero


def test_el_tablero_no_lleva_mensajes_sin_aprobar(corrida):
    """Los textos del tablero los aprueba Mateo; la confianza queda en el CSV."""
    destino, _ = corrida
    tablero = (destino / "dashboard" / "corp_tablero_sequia.html").read_text("utf-8")
    for texto in ("preliminar", "punteada", "equivale", "llovieron",
                  "Una sola estación", "emporada"):
        assert texto not in tablero


def test_nota_de_sin_dato():
    sys.path.insert(0, str(RAIZ / "src" / "dashboard"))
    import corp_tablero as T
    df = pd.DataFrame({"valor": [float("nan"), -1.0], "n_validos": [11, 30],
                       "n_estaciones": [1, 1], "no_calculable": ["x", None]})
    assert ("Sin dato: la estación registró menos de 24 de los 30 días."
            in T._nota_sin_dato(df, 24, 30))
    assert "las estaciones registraron" in T._nota_sin_dato(
        df.assign(n_estaciones=2), 24, 30)
    assert T._nota_sin_dato(df.iloc[1:], 24, 30) == ""
