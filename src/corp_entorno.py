"""
corp_entorno.py
---------------
Garantiza que la corrida tenga sus librerias, la lance quien la lance.

Si al interprete en uso le falta algo de requirements.txt, crea .venv dentro
del proyecto, instala ahi lo necesario y vuelve a lanzar el mismo comando con
ese entorno. Asi no hay que saber cual Python usar ni preparar nada antes:
sirve igual desde actualizar.bat, desde VS Code o desde una terminal.

Solo usa la libreria estandar: tiene que funcionar cuando no hay nada mas.

Proyecto : Corpocaldas - INSPIRAGUA
Linea    : sequia / dashboard
Autor    : Mateo
Fecha    : 2026-12-15
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REQUISITOS = RAIZ / "requirements.txt"
MARCA = "CORP_ENTORNO_LISTO"      # evita relanzar en bucle


def _version(texto: str) -> tuple[int, ...]:
    """Version como tupla comparable: "2.1.0rc1" -> (2, 1, 0)."""
    partes = []
    for p in texto.split("."):
        n = re.match(r"\d+", p)
        if not n:
            break
        partes.append(int(n.group()))
    return tuple(partes)


def faltantes(requisitos: Path = REQUISITOS) -> list[str]:
    """Lineas de requirements.txt que el interprete en uso no cumple."""
    faltan = []
    for linea in requisitos.read_text(encoding="utf-8").splitlines():
        linea = linea.split("#")[0].strip()
        if not linea:
            continue
        nombre, _, minima = linea.partition(">=")
        try:
            instalada = metadata.version(nombre.strip())
        except metadata.PackageNotFoundError:
            faltan.append(linea)
            continue
        if minima and _version(instalada) < _version(minima):
            faltan.append(f"{linea} (instalada {instalada})")
    return faltan


def _python_del_proyecto() -> Path:
    """Ruta del interprete de .venv, segun el sistema operativo."""
    sub = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    return RAIZ.joinpath(".venv", *sub)


def _relanzar(py: Path) -> None:
    """Corre el mismo comando con otro interprete y termina con su codigo."""
    r = subprocess.run([str(py), *sys.argv], env={**os.environ, MARCA: "1"})
    sys.exit(r.returncode)


def _completo(py: Path) -> bool:
    """True si el interprete existe y cumple requirements.txt."""
    if not py.exists():
        return False
    r = subprocess.run([str(py), str(Path(__file__).resolve())],
                       capture_output=True)
    return r.returncode == 0


def asegurar() -> None:
    """Sigue si el entorno esta completo; si no, lo prepara y relanza.

    Cuando relanza, no vuelve: termina con el codigo de la corrida hija.
    """
    faltan = faltantes()
    if not faltan:
        return
    if os.environ.get(MARCA):
        sys.exit("No se pudo completar el entorno. Falta: " + ", ".join(faltan))

    py = _python_del_proyecto()
    if _completo(py):
        _relanzar(py)
    print(f"A este Python le falta: {', '.join(faltan)}\n"
          f"Se prepara un entorno propio en {py.parents[1]}\n"
          "(solo la primera vez; necesita internet y tarda unos minutos)",
          flush=True)
    try:
        if not py.exists():
            subprocess.run([sys.executable, "-m", "venv",
                            str(RAIZ / ".venv")], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "--quiet",
                        "--disable-pip-version-check", "-r",
                        str(REQUISITOS)], check=True)
    except (subprocess.CalledProcessError, OSError) as e:
        sys.exit(f"No se pudo preparar el entorno: {e}\n"
                 "Revisar la conexion a internet y volver a correr.")
    _relanzar(py)


if __name__ == "__main__":
    # Lo usa _completo(): 0 si a este interprete no le falta nada.
    sys.exit(1 if faltantes() else 0)
