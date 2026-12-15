"""El entorno se revisa contra requirements.txt sin depender de nada más."""

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
import corp_entorno as E  # noqa: E402


def test_detecta_lo_que_falta(tmp_path):
    r = tmp_path / "req.txt"
    r.write_text("# comentario\npandas>=1.0\nlibreria-que-no-existe>=1.0\n"
                 "numpy>=999.0\n", encoding="utf-8")
    faltan = E.faltantes(r)
    assert len(faltan) == 2
    assert faltan[0].startswith("libreria-que-no-existe")
    assert faltan[1].startswith("numpy>=999.0 (instalada")


def test_solo_libreria_estandar():
    """Si importara algo externo, fallaría justo cuando hace falta."""
    import ast
    arbol = ast.parse((RAIZ / "src" / "corp_entorno.py").read_text("utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(arbol)
            if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(arbol)
             if isinstance(n, ast.ImportFrom)}
    assert mods <= set(sys.stdlib_module_names)
