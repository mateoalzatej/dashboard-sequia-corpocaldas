"""El orden en que corp_entorno busca un intérprete, y dónde se permite instalar.

La regla importa por una razón concreta: el `.venv` que está dos carpetas más
arriba es el de CORPOCALDAS, compartido con otros trabajos del mismo usuario.
Este proyecto puede usarlo si cumple, pero no puede instalarle nada.
"""

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
import corp_entorno as E  # noqa: E402


class Relanzado(Exception):
    """Marca que se relanzó, imitando que _relanzar nunca devuelve el control."""

    def __init__(self, py):
        self.py = py


@pytest.fixture
def entorno_simulado(monkeypatch):
    """Deja asegurar() sin tocar el sistema: nada se instala ni se ejecuta."""
    instalados: list = []
    monkeypatch.delenv(E.MARCA, raising=False)
    monkeypatch.setattr(E, "faltantes", lambda *a, **k: ["pandas>=2.2"])

    def relanzar(py):
        raise Relanzado(py)

    monkeypatch.setattr(E, "_relanzar", relanzar)
    monkeypatch.setattr(E.subprocess, "run",
                        lambda *a, **k: instalados.append(a[0]) or
                        __import__("types").SimpleNamespace(returncode=0))
    return instalados


def test_busca_primero_el_del_proyecto():
    uno, dos = E.candidatos()
    assert uno.parents[1] == RAIZ / ".venv"
    assert dos.parents[1] == RAIZ.parents[1] / ".venv"


def test_solo_se_instala_en_el_del_proyecto():
    assert E._python_del_proyecto() == E.candidatos()[0]
    assert E._python_del_proyecto().parents[1] == RAIZ / ".venv"


def test_la_ruta_del_interprete_depende_del_sistema():
    import os
    esperado = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    for cand in E.candidatos():
        assert cand.parts[-2:] == esperado


def test_prefiere_el_del_proyecto_si_los_dos_sirven(monkeypatch,
                                                    entorno_simulado, tmp_path):
    propio, arriba = tmp_path / "propio", tmp_path / "arriba"
    monkeypatch.setattr(E, "candidatos", lambda: [propio, arriba])
    monkeypatch.setattr(E, "_completo", lambda py: True)
    with pytest.raises(Relanzado) as e:
        E.asegurar()
    assert e.value.py == propio


def test_pasa_al_de_corpocaldas_si_el_propio_no_sirve(monkeypatch,
                                                      entorno_simulado, tmp_path):
    propio, arriba = tmp_path / "propio", tmp_path / "arriba"
    monkeypatch.setattr(E, "candidatos", lambda: [propio, arriba])
    monkeypatch.setattr(E, "_completo", lambda py: py == arriba)
    with pytest.raises(Relanzado) as e:
        E.asegurar()
    assert e.value.py == arriba
    assert entorno_simulado == [], "no debió instalar nada"


def test_instala_en_el_propio_si_ninguno_sirve(monkeypatch,
                                               entorno_simulado, tmp_path):
    propio, arriba = tmp_path / "propio", tmp_path / "arriba"
    monkeypatch.setattr(E, "candidatos", lambda: [propio, arriba])
    monkeypatch.setattr(E, "_completo", lambda py: False)
    with pytest.raises(Relanzado) as e:
        E.asegurar()
    assert e.value.py == propio, "debe relanzar con el que acaba de preparar"
    # nada de lo ejecutado puede apuntar al entorno de CORPOCALDAS
    for cmd in entorno_simulado:
        assert str(arriba) not in " ".join(str(x) for x in cmd), \
            "no se puede instalar en el .venv de CORPOCALDAS"


def test_no_se_relanza_consigo_mismo(monkeypatch, entorno_simulado):
    """El intérprete que acaba de fallar no puede ser su propio reemplazo."""
    actual = Path(sys.executable)
    monkeypatch.setattr(E, "candidatos", lambda: [actual])
    monkeypatch.setattr(E, "_completo", lambda py: True)
    with pytest.raises(Relanzado) as e:
        E.asegurar()
    assert e.value.py != actual or e.value.py == E._python_del_proyecto()


def test_no_reintenta_si_ya_se_relanzo(monkeypatch, entorno_simulado):
    """Con la marca puesta, se rinde en vez de llamarse en círculo."""
    monkeypatch.setenv(E.MARCA, "1")
    with pytest.raises(SystemExit) as e:
        E.asegurar()
    assert "No se pudo completar el entorno" in str(e.value)


def test_sigue_las_inclusiones_r(tmp_path):
    """requirements-pruebas.txt reutiliza requirements.txt con una línea -r."""
    base = tmp_path / "base.txt"
    base.write_text("libreria-que-no-existe>=1.0\n", encoding="utf-8")
    hijo = tmp_path / "hijo.txt"
    hijo.write_text("-r base.txt\notra-que-no-existe>=2.0\n", encoding="utf-8")

    faltan = E.faltantes(hijo)
    assert len(faltan) == 2, f"esperaba las dos librerías, salió {faltan}"
    assert any(f.startswith("libreria-que-no-existe") for f in faltan)
    assert not any(f.startswith("-r") for f in faltan), \
        "la línea -r no es una librería"
