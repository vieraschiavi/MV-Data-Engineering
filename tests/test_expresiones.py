# © 2026 Martín Viera. Todos los derechos reservados.
"""Las expresiones del YAML son fórmulas: no abren archivos ni corren comandos.

El YAML se sube desde la pantalla; antes `derivar`, `filtrar` y `expresion`
llegaban a `eval` sin revisar y con cualquiera de estas se ejecutaba código.
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from mvde import calidad, fuentes, silver  # noqa: E402

DF = pd.DataFrame({"a": [1, 2], "b c": [3, 4], "s": ["x/y", "z/w"], "test": [1, 2],
                   "f": pd.to_datetime(["2026-01-01", "2026-02-01"])})


def _ataques(archivo) -> list[str]:
    return [
        f"__import__('pathlib').Path(r'{archivo}').write_text('x')",
        f"pd.io.common.os.system('touch {archivo}')",
        f"@pd.io.common.os.system('touch {archivo}')",
        f"a.to_csv(r'{archivo}')",
        f"df['a'].to_csv(r'{archivo}')",
        f"df.apply('to_csv', path_or_buf=r'{archivo}')",
        f"df.agg('to_' + 'csv', 0, r'{archivo}')",
        f"df.apply(**{{'func': 'to_csv', 'path_or_buf': r'{archivo}'}})",
        f"np.savetxt(r'{archivo}', [1])",
        f"df['a'].values.tofile(r'{archivo}')",
        f"(lambda m: m.common.os.system('touch {archivo}'))(pd.io)",
        f"(lambda m: m.io.common.os.system('touch {archivo}'))(pd)",
        "pd.read_csv('/etc/passwd', sep='|')",
        "np.fromfile('/etc/passwd')",
        "df['a'].__class__",
        "'{0.__class__}'.format(df)",
        "open('/etc/passwd').read()",
    ]


@pytest.mark.parametrize("i", range(17))
def test_una_expresion_no_ejecuta_ni_toca_el_disco(tmp_path, i):
    archivo = tmp_path / "escrito"
    ataque = _ataques(archivo)[i]
    with pytest.raises((ValueError, NameError)):
        silver.transformar("t", DF, {"derivar": {"z": ataque}})
    with pytest.raises((ValueError, NameError, TypeError)):
        silver.transformar("t", DF, {"filtrar": ataque})
    regla = {"tabla": "t", "tipo": "expresion", "expresion": ataque, "critico": True, "dimension": "exactitud"}
    assert not calidad.evaluar_regla(regla, {"t": DF}).paso
    assert not archivo.exists()


@pytest.mark.parametrize("expr", [
    "a * 2", "`b c` + a", "a.clip(lower=0)", "test + 1", "df.test + 1",
    "df['s'].str.split('/').str[0]", "np.where(df['a'] > 1, 'x', 'y')",
    "df['f'].dt.to_period('M').astype(str)", "pd.to_datetime(df['f']).dt.year",
    "df.groupby('a')['b c'].transform('sum')", "df['a'].map({1: 'to_x', 2: 'b'})",
    "df['a'].map('{:.2f}'.format)", "df['a'].apply(lambda v: round(v, 1))",
    "df[[f'{c}' for c in ['a', 'b c']]].sum(axis=1)",
    "np.random.default_rng(1).random(len(df))", "pd.cut(df['a'], [0, 1, 3], labels=['p', 'q'])",
])
def test_las_formulas_de_siempre_siguen_andando(expr):
    out, _ = silver.transformar("t", DF, {"derivar": {"z": expr}})
    assert len(out["z"]) == len(DF)


@pytest.mark.parametrize("malo", ["../../otro/datos.csv", "/datos/otro/datos.csv",
                                  "..\\..\\otro\\datos.csv", "C:\\x\\datos.csv"])
def test_un_archivo_subido_no_sale_de_la_carpeta_del_proyecto(malo):
    assert fuentes.nombre_subido(malo) == "datos.csv"


def test_un_nombre_vacio_o_de_carpeta_se_rechaza():
    for malo in ("", "..", "x/.."):
        with pytest.raises(fuentes.FuenteError):
            fuentes.nombre_subido(malo)


def test_la_app_no_escribe_con_el_nombre_crudo():
    app = (RAIZ / "app" / "app.py").read_text(encoding="utf-8")
    assert "/ f.name)" not in app and "/ archivo.name" not in app
