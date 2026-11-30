"""Mapa de ubicación de cultivos (INTA) filtrado por los cultivos que nos interesan.

Lee el almacén que arma ``mnc_preparar.py`` (toda la información espacial de
INTA) y dibuja sólo las clases elegidas. Por defecto muestra los cultivos para
los que el ETL tiene superficie en la campaña indicada; si mañana se suman datos
de un cultivo nuevo, aparece solo (siempre que el catálogo
``data/reference/mnc_clases.csv`` lo vincule con una clase de INTA).

Uso:
    python scripts/mapa_cultivos.py                         # cultivos con datos en 2022/23
    python scripts/mapa_cultivos.py --segun-datos promedio  # ídem, período del sistema
    python scripts/mapa_cultivos.py --cultivos soja maiz trigo
    python scripts/mapa_cultivos.py --todos                 # todas las clases agrícolas
    python scripts/mapa_cultivos.py --provincia "Entre Ríos" --lang en

Salidas en outputs/figures/: ``mnc_<selección>[_<provincia>][_en].png`` (mapa)
y ``mnc_<selección>_por_provincia[_en].png`` (superficie INTA por provincia).

INTA agrupa trigo, cebada, avena y centeno en "Cereales de invierno": cualquiera
de esos cultivos muestra esa clase, porque el mapa no los distingue.
"""


from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.getLogger("streamlit").setLevel(logging.ERROR)
from dashboard.mnc import (  # noqa: E402
    DIR_FIG,
    RAIZ,
    SUP_DEPTO,
    TEMPORADAS,
    almacen_disponible,
    figura_barras,
    figura_mapa,
    leer_catalogo,
    norm_key,
    plt,
    provincia_feature,
    rasterio_disponible,
    seleccionar,
)

for _flujo in (sys.stdout, sys.stderr):  # consola de Windows (cp1252) al redirigir
    if hasattr(_flujo, "reconfigure"):
        _flujo.reconfigure(encoding="utf-8")

HISTORICO = RAIZ / "data/processed/biomasa_validos.parquet"
ANUAL = RAIZ / "data/processed/potencial_energetico_anual.parquet"


def cultivos_con_datos(campana: str) -> set[str]:
    """Cultivos del ETL con superficie > 0 en la campaña (o el promedio del sistema)."""
    if campana == "promedio":
        df = pd.read_parquet(ANUAL)
    else:
        df = pd.read_parquet(HISTORICO)
        col = next(c for c in df.columns if c.startswith("Campa"))
        df = df[df[col] == campana]
        if df.empty:
            sys.exit(f"Sin datos propios para la campaña {campana}")
    return set(df.loc[df["Superficie (Ha)"] > 0, "Cultivo"].map(norm_key))


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de línea de comandos."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    grupo = ap.add_mutually_exclusive_group()
    grupo.add_argument("--segun-datos", metavar="CAMPAÑA", default=None,
                       help="cultivos con datos propios en la campaña (default 2022/23) "
                            "o 'promedio'")
    grupo.add_argument("--cultivos", nargs="+", metavar="CULTIVO",
                       help="cultivos del ETL (soja, maiz…) o clases de INTA ('Caña de azúcar')")
    grupo.add_argument("--todos", action="store_true", help="todas las clases agrícolas")
    ap.add_argument("--temporada", nargs="+", choices=list(TEMPORADAS),
                    default=list(TEMPORADAS))
    ap.add_argument("--provincia", help="acerca el mapa a una provincia")
    ap.add_argument("--lang", choices=["es", "en"], default="es")
    ap.add_argument("--umbral", type=float, default=0.02,
                    help="fracción mínima de la celda (~480 m) para pintarla")
    args = ap.parse_args(argv)

    if not rasterio_disponible():
        sys.exit("Falta rasterio: pip install -e '.[mapas]'")
    if not almacen_disponible():
        sys.exit("Falta el almacén de INTA: python scripts/mnc_preparar.py")
    catalogo = leer_catalogo()
    superficie = pd.read_parquet(SUP_DEPTO)

    if args.todos:
        pedidos, etiqueta = None, "todos"
        nota = ("All INTA crop classes." if args.lang == "en"
                else "Todas las clases agrícolas de INTA.")
    elif args.cultivos:
        pedidos = {norm_key(c) for c in args.cultivos}
        etiqueta = "_".join(sorted(pedidos))[:60]
        nota = ""
    else:
        campana = args.segun_datos or "2022/23"
        pedidos = cultivos_con_datos(campana)
        etiqueta = f"datos_{norm_key(campana)}"
        nota = (f"Crops shown: those with project data for {campana}." if args.lang == "en"
                else f"Cultivos mostrados: los que tienen datos propios en {campana}.")

    paneles, sin_clase = seleccionar(catalogo, pedidos, args.temporada)
    if pedidos is not None:
        print(f"Cultivos pedidos: {', '.join(sorted(pedidos))}")
    if sin_clase:
        print(f"Sin ubicación en INTA (no aparecen): {', '.join(sorted(sin_clase))}")
    if not paneles:
        sys.exit("Ninguno de los cultivos pedidos tiene clase en el mapa de INTA.")
    for t, e in paneles:
        print(f"  {t}: {', '.join(e['clase_inta'])}")

    provincia = None
    if args.provincia:
        provincia = provincia_feature(args.provincia)
        if provincia is None:
            sys.exit(f"Provincia desconocida: {args.provincia}")
        etiqueta += f"_{norm_key(args.provincia)}"

    sufijo = "_en" if args.lang == "en" else ""
    DIR_FIG.mkdir(parents=True, exist_ok=True)
    destino = DIR_FIG / f"mnc_{etiqueta}{sufijo}.png"
    fig = figura_mapa(paneles, catalogo, superficie, provincia, args.lang, nota, args.umbral)
    fig.savefig(destino, bbox_inches="tight")
    plt.close(fig)
    print(f"Figura: {destino.relative_to(RAIZ)}")
    if provincia is None:
        destino = DIR_FIG / f"mnc_{etiqueta}_por_provincia{sufijo}.png"
        fig = figura_barras(paneles, superficie, args.lang)
        fig.savefig(destino, bbox_inches="tight")
        plt.close(fig)
        print(f"Figura: {destino.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
