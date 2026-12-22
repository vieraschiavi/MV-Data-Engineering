# © 2026 Martín Viera. Todos los derechos reservados.
"""Qué puede hacer una expresión del YAML (`derivar`, `filtrar`, `expresion`).

Son fórmulas sobre columnas, pero se evalúan con `eval` de Python y con el de
pandas, y los dos llegan a todo el sistema: `__import__('os')`, `pd.io…os` o
`@pd…`. El YAML se sube desde la pantalla y se copia de un proyecto a otro, así
que abrir uno ajeno —o entrar con un usuario cualquiera al servidor— alcanzaba
para correr comandos, leer las claves montadas y sacar datos con el modo
confidencial encendido.

Se revisa el árbol de la expresión ANTES de evaluarla. Lo que se corta es lo que
no es una fórmula: importar, leer o escribir archivos, atributos internos y
llegar a módulos a través de `np` o `pd`.
"""
from __future__ import annotations

import ast
import re
from types import ModuleType

import numpy as np
import pandas as pd

#: Lo único que ve el `eval` de Python además de `np`, `pd` y `df`.
FUNCIONES = {f.__name__: f for f in (
    abs, all, any, bool, dict, enumerate, float, int, isinstance, len, list, max,
    min, range, reversed, round, set, sorted, str, sum, tuple, zip)}

_MODULOS_OK = {"np.random", "np.char", "np.linalg", "pd.api", "pd.api.types", "pd.offsets"}
_A_VALOR = {"to_datetime", "to_dict", "to_frame", "to_julian_date", "to_list", "to_numeric",
            "to_numpy", "to_offset", "to_period", "to_pydatetime", "to_records", "to_series",
            "to_timedelta", "to_timestamp", "to_flat_index", "to_pytimedelta"}
#: Leen, escriben o ejecutan; o son la puerta a algo que lo hace.
_PROHIBIDO = re.compile(
    r"_|to_|read_|(eval|query|pipe|style|plot|hist|boxplot|tofile|dumps?|ctypes|format_map|mro|"
    r"savefig|gi_frame|cr_frame|ag_frame|tb_frame|f_globals|f_builtins|f_locals|f_back)$")
#: Lo mismo, pero sólo cuelga de `np` o `pd`: una columna puede llamarse `test`.
_PROHIBIDO_RAIZ = re.compile(
    r"(load\w*|save\w*|fromfile|fromregex|genfromtxt|memmap|DataSource|test|Excel\w+|HDFStore|"
    r"\w*options?|option_context|show_versions|setbufsize|seterrcall)$")
#: Reciben una función POR NOMBRE: `apply('to_csv')` escribe un archivo.
_POR_NOMBRE = {"agg", "aggregate", "apply", "applymap", "map", "transform"}
_CAMPO_CON_ACCESO = re.compile(r"\{[^}:]*[.\[]")


class ExpresionNoPermitida(ValueError):
    pass


def _prohibido(nombre: str) -> bool:
    return bool(_PROHIBIDO.match(nombre)) and nombre not in _A_VALOR


def _modulo(nodo: ast.AST):
    """(objeto, "pd.api.types") si el nodo es una cadena que sale de np/pd."""
    if isinstance(nodo, ast.Name):
        return ({"np": np, "pd": pd}.get(nodo.id), nodo.id)
    if isinstance(nodo, ast.Attribute):
        obj, camino = _modulo(nodo.value)
        if isinstance(obj, ModuleType):
            return getattr(obj, nodo.attr, None), f"{camino}.{nodo.attr}"
    return None, ""


def _funcion_clara(nodo: ast.AST) -> bool:
    """¿Se ve qué función es? Un nombre armado al vuelo no se puede revisar."""
    if isinstance(nodo, ast.Constant):
        return not (isinstance(nodo.value, str) and _prohibido(nodo.value))
    if isinstance(nodo, ast.Dict):
        return all(_funcion_clara(v) for v in nodo.values)
    if isinstance(nodo, (ast.List, ast.Tuple)):
        return all(_funcion_clara(v) for v in nodo.elts)
    return isinstance(nodo, (ast.Lambda, ast.Attribute)) or (
        isinstance(nodo, ast.Name) and nodo.id in FUNCIONES)


def exigir_formula(expresion: str, donde: str = "") -> str:
    """Devuelve la expresión, o corta con un motivo si no es sólo una fórmula."""
    texto = str(expresion)

    def no(que: str):
        raise ExpresionNoPermitida(
            f"la expresión {f'de «{donde}» ' if donde else ''}usa {que}, que no está permitido: "
            f"sólo fórmulas sobre columnas («{texto[:120]}»)")

    if "@" in texto:
        no("`@`")
    # `mi columna` entre acentos graves es sintaxis de pandas, no de Python.
    try:
        arbol = ast.parse(re.sub(r"`[^`]*`", "columna", texto).strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        no("una sintaxis que no se pudo revisar")
    con_punto = {id(n.value) for n in ast.walk(arbol) if isinstance(n, ast.Attribute)}
    for n in ast.walk(arbol):
        if isinstance(n, ast.Name) and n.id.startswith("__"):
            no(f"`{n.id}`")
        if isinstance(n, ast.Attribute) and _prohibido(n.attr):
            no(f"`.{n.attr}`")
        if isinstance(n, (ast.Name, ast.Attribute)):
            obj, camino = _modulo(n)
            if isinstance(obj, ModuleType) and (
                    id(n) not in con_punto or camino not in _MODULOS_OK | {"np", "pd"}):
                no(f"el módulo `{camino}`")
            if camino.count(".") and _PROHIBIDO_RAIZ.match(camino.rsplit(".", 1)[-1]):
                no(f"`{camino}`")
            if isinstance(n, ast.Attribute) and n.attr == "format" and not (
                    isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                    and not _CAMPO_CON_ACCESO.search(n.value.value)):
                no("`.format` sobre un texto que no se puede revisar")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _POR_NOMBRE:
            primeros = [*n.args[:1], *(k.value for k in n.keywords if k.arg in (None, "func", "arg"))]
            if n.func.attr in ("agg", "aggregate"):
                primeros += [k.value for k in n.keywords if k.arg != "axis"]
            # `map({...})` traduce valores: ahí los textos son datos, no funciones.
            if n.func.attr != "map" and not all(map(_funcion_clara, primeros)):
                no(f"una función que no se puede revisar en `.{n.func.attr}`")
    return texto


def evaluar(expresion: str, df: pd.DataFrame):
    """`eval` de Python con `np`, `pd`, `df` y las funciones de arriba."""
    return eval(exigir_formula(expresion),  # noqa: S307 - revisada por exigir_formula
                {"np": np, "pd": pd, "__builtins__": FUNCIONES}, {"df": df})
