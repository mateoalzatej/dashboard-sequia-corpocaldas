"""Copias fechadas del tablero: una por día y solo de corridas completas."""

import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
import corp_actualizar as A  # noqa: E402

BIEN = {p: (True, 1.0, "") for p in A.PASOS}


@pytest.fixture
def proyecto(tmp_path):
    (tmp_path / "dashboard").mkdir()
    (tmp_path / "dashboard" / "corp_tablero_sequia.html").write_text("uno")
    return tmp_path


def test_una_copia_por_dia(proyecto):
    a = A.guardar_copia(BIEN, proyecto, date(2026, 12, 17))
    assert a.name == "tablero_2026-12-17.html" and a.read_text() == "uno"
    (proyecto / "dashboard" / "corp_tablero_sequia.html").write_text("dos")
    b = A.guardar_copia(BIEN, proyecto, date(2026, 12, 17))
    assert b == a and a.read_text() == "dos"
    c = A.guardar_copia(BIEN, proyecto, date(2026, 12, 24))
    assert c != a and a.read_text() == "dos"


@pytest.mark.parametrize("paso", A.PASOS)
def test_corrida_con_fallos_no_deja_copia(proyecto, paso):
    assert A.guardar_copia({**BIEN, paso: (False, 1.0, "x")}, proyecto) is None
    sin_paso = {k: v for k, v in BIEN.items() if k != paso}
    assert A.guardar_copia(sin_paso, proyecto) is None
    assert not (proyecto / "dashboard" / "historial").exists()


def test_no_poder_copiar_no_rompe_la_corrida(tmp_path):
    assert A.guardar_copia(BIEN, tmp_path) is None
