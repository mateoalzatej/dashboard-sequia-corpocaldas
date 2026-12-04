"""
Fixtures compartidos por las pruebas.

pytest los descubre solo por estar en este archivo: no hay que importarlos.
"""

import pytest


@pytest.fixture
def tmp_ruta(tmp_path):
    """Ruta a un CSV temporal que no existe todavía.

    Las pruebas de corp_enso comprueban cómo se acumula oni_roni.csv entre
    corridas, así que necesitan un archivo propio y desechable: si usaran el
    real, una prueba podría pisar la serie del ENSO.

    Args:
        tmp_path: carpeta temporal que pytest crea y borra por cada prueba.

    Returns:
        Ruta al archivo, dentro de esa carpeta.
    """
    return tmp_path / "oni_roni.csv"
