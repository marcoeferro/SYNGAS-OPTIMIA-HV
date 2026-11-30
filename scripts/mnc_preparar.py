"""Arma el almacén espacial del Mapa Nacional de Cultivos de INTA (ver mnc_comun.py).

Guarda TODA la información de INTA, sin filtrar por cultivo: el filtro se aplica
recién al dibujar (``mapa_cultivos.py``), así que un cultivo que hoy no tiene
datos propios se puede mostrar mañana sin volver a correr esto.

Uso:
    python scripts/mnc_preparar.py [--temporada verano invierno] [--rehacer]

Tarda unos minutos por temporada (recorre ~3.100 millones de píxeles).
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import rasterio
    import rasterio.shutil
    from rasterio.features import rasterize
    from rasterio.transform import Affine
    from rasterio.windows import Window
except ImportError as error:  # pragma: no cover
    sys.exit(f"No se pudo importar rasterio ({error}). Instalar el extra [dashboard] "
             "(pip install -e '.[dashboard]'); en Docker, reconstruir la imagen.")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard.mnc import (  # noqa: E402
    BLOQUE,
    DIR_MNC,
    GEO_DEPT,
    NODATA,
    RAIZ,
    SUP_DEPTO,
    TEMPORADAS,
    Temporada,
    clave_departamento,
    descargar,
    leer_catalogo,
    leer_geojson,
    separar,
)

for _flujo in (sys.stdout, sys.stderr):  # consola de Windows (cp1252) al redirigir
    if hasattr(_flujo, "reconfigure"):
        _flujo.reconfigure(encoding="utf-8")

logging.getLogger("streamlit").setLevel(logging.ERROR)
FILAS = 64 * BLOQUE  # filas por franja (múltiplo del bloque)
M_LAT = 110_574.0
M_LON = 111_320.0


def a_cog(temp: Temporada, origen: str) -> None:
    """Copia el GeoTIFF de Zenodo a COG (teselado, comprimido, overviews por moda)."""
    print(f"  COG 30 m → {temp.cog.relative_to(RAIZ)}", flush=True)
    tmp = temp.cog.with_suffix(".part.tif")
    rasterio.shutil.copy(origen, tmp, driver="COG", COMPRESS="DEFLATE", BLOCKSIZE=512,
                         OVERVIEW_RESAMPLING="MODE", NUM_THREADS="ALL_CPUS",
                         BIGTIFF="IF_SAFER")
    tmp.replace(temp.cog)


def departamentos() -> tuple[list[tuple[dict, int]], pd.DataFrame]:
    """Formas para rasterizar (id 1..n) y tabla id → provincia, departamento, clave."""
    filas, formas, ids = [], [], {}
    for f in leer_geojson(GEO_DEPT):
        p = f["properties"]
        clave = clave_departamento(p)
        if clave not in ids:  # partidos partidos en dos polígonos comparten id
            ids[clave] = len(ids) + 1
            filas.append({"id": ids[clave], "geo_dept": clave,
                          "provincia": separar(p["NAME_1"]),
                          "departamento": separar(p["NAME_2"])})
        formas.append((f["geometry"], ids[clave]))
    return formas, pd.DataFrame(filas)


def recorrer(temp: Temporada, origen: str, catalogo: pd.DataFrame,
             formas: list[tuple[dict, int]], n_dep: int) -> np.ndarray:
    """Escribe las fracciones por clase y devuelve ha[departamento, valor]."""
    cat = catalogo[catalogo["temporada"] == temp.clave].reset_index(drop=True)
    k = len(cat)
    lut = np.full(256, k, dtype=np.int32)  # k = "otro" (nodata, valores fuera del catálogo)
    lut[cat["valor"].to_numpy()] = np.arange(k)
    hectareas = np.zeros((n_dep + 1, 256), dtype=np.float64)

    with rasterio.open(origen) as src:
        ancho, alto, tr = src.width, src.height, src.transform
        wb, hb = math.ceil(ancho / BLOQUE), math.ceil(alto / BLOQUE)
        perfil = {"driver": "GTiff", "dtype": "uint8", "count": k, "width": wb,
                  "height": hb, "crs": src.crs, "transform": tr * Affine.scale(BLOQUE),
                  "compress": "deflate", "tiled": True, "blockxsize": 256,
                  "blockysize": 256, "nodata": None}
        tmp = temp.fracciones.with_suffix(".part.tif")
        with rasterio.open(tmp, "w", **perfil) as dst:
            for i, fila in cat.iterrows():
                dst.set_band_description(i + 1, f"{fila['valor']}:{fila['clase_inta']}")
            dst.update_tags(fuente="INTA MNC 2022/23, doi:10.5281/zenodo.10103323",
                            unidad="fracción de la celda × 255", bloque_px=str(BLOQUE))
            t0 = time.time()
            for r0 in range(0, alto, FILAS):
                h = min(FILAS, alto - r0)
                ventana = Window(0, r0, ancho, h)
                datos = src.read(1, window=ventana)
                # 1) superficie por departamento y clase
                dep = rasterize(formas, out_shape=(h, ancho), fill=0, dtype="uint16",
                                transform=src.window_transform(ventana))
                lat = tr.f + tr.e * (r0 + h / 2)
                ha_px = (abs(tr.a) * M_LON * math.cos(math.radians(lat))
                         * abs(tr.e) * M_LAT) / 10_000
                cod = dep.astype(np.int32) * 256 + datos
                hectareas += np.bincount(cod.ravel(), minlength=(n_dep + 1) * 256
                                         ).reshape(n_dep + 1, 256) * ha_px
                del dep, cod
                # 2) fracción de cada clase por bloque de 16×16
                hbs = math.ceil(h / BLOQUE)
                pad = np.full((hbs * BLOQUE, wb * BLOQUE), NODATA, dtype=np.uint8)
                pad[:h, :ancho] = datos
                bloque = (np.arange(hbs * BLOQUE, dtype=np.int32)[:, None] // BLOQUE * wb
                          + np.arange(wb * BLOQUE, dtype=np.int32)[None, :] // BLOQUE)
                cod = bloque * (k + 1) + lut[pad]
                cuenta = np.bincount(cod.ravel(), minlength=hbs * wb * (k + 1))
                frac = cuenta.reshape(hbs, wb, k + 1)[:, :, :k] / (BLOQUE * BLOQUE)
                salida = np.round(frac * 255).astype(np.uint8).transpose(2, 0, 1)
                dst.write(salida, window=Window(0, r0 // BLOQUE, wb, hbs))
                avance = min(r0 + h, alto) / alto
                print(f"\r  {temp.clave}: {avance:6.1%}  ({time.time() - t0:4.0f} s)",
                      end="", flush=True)
            print()
        tmp.replace(temp.fracciones)
    return hectareas


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de línea de comandos."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--temporada", nargs="+", choices=list(TEMPORADAS),
                    default=list(TEMPORADAS))
    ap.add_argument("--rehacer", action="store_true", help="regenera aunque ya exista")
    args = ap.parse_args(argv)

    DIR_MNC.mkdir(parents=True, exist_ok=True)
    catalogo = leer_catalogo()
    formas, tabla_dep = departamentos()
    previas = (pd.read_parquet(SUP_DEPTO) if SUP_DEPTO.exists() and not args.rehacer
               else pd.DataFrame())
    tablas = []
    for clave in args.temporada:
        temp = TEMPORADAS[clave]
        origen = str(descargar(temp.tif_zenodo))
        descargar(temp.qml_zenodo)
        print(f"Temporada {clave}")
        if args.rehacer or not temp.cog.exists():
            a_cog(temp, origen)
        hecho = (not previas.empty and clave in set(previas["temporada"])
                 and temp.fracciones.exists())
        if hecho:
            print("  fracciones y superficie ya existen (usar --rehacer para regenerar)")
            continue
        ha = recorrer(temp, origen, catalogo, formas, len(tabla_dep))
        cat = catalogo[catalogo["temporada"] == clave]
        filas = []
        for _, c in cat.iterrows():
            col = ha[:, c["valor"]]
            for dep_id in np.flatnonzero(col):
                filas.append({"temporada": clave, "valor": int(c["valor"]),
                              "clase_inta": c["clase_inta"], "dep_id": int(dep_id),
                              "superficie_ha": float(col[dep_id])})
        t = pd.DataFrame(filas).merge(tabla_dep.rename(columns={"id": "dep_id"}),
                                      on="dep_id", how="left")
        t[["provincia", "departamento", "geo_dept"]] = (
            t[["provincia", "departamento", "geo_dept"]].fillna("(fuera de departamentos)"))
        tablas.append(t.drop(columns="dep_id"))

    if tablas:
        nuevas = pd.concat(tablas, ignore_index=True)
        if not previas.empty:
            previas = previas[~previas["temporada"].isin(nuevas["temporada"])]
        pd.concat([previas, nuevas], ignore_index=True).to_parquet(SUP_DEPTO, index=False)
    print(f"Listo: {DIR_MNC.relative_to(RAIZ)}")
    for p in sorted(DIR_MNC.iterdir()):
        print(f"  {p.name:42s} {p.stat().st_size / 1e6:8.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
