"""Capas GIS y cultivo dominante con los datos del proyecto (MAGyP + Bolsa de Córdoba).

Une la superficie cosechada por departamento y cultivo que produce el ETL
(``data/processed/biomasa_validos.parquet``) con los polígonos GADM y, si existe
el almacén de INTA (``mnc_preparar.py``), agrega al lado la superficie que mide
el mapa satelital en cada departamento y provincia (columnas ``inta_*``).

La *ubicación* de los cultivos dentro de cada departamento no sale de acá sino
del mapa de INTA: ver ``mapa_cultivos.py``.

Uso:
    python scripts/mapa_cultivos_propio.py [--campana 2022/23 | --campana promedio]
                                           [--lang es|en]

Salidas:
    outputs/figures/cultivos_dominante_<campaña>.png  cultivo dominante por departamento
    outputs/gis/cultivos_departamentos_<campaña>.geojson
    outputs/gis/cultivos_provincias_<campaña>.geojson
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import shapely  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from shapely.geometry import mapping, shape  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
logging.getLogger("streamlit").setLevel(logging.ERROR)
from dashboard.data_loader import _geo_dept_id, dept_geo_key, norm_key  # noqa: E402

HISTORICO = RAIZ / "data/processed/biomasa_validos.parquet"
ANUAL = RAIZ / "data/processed/potencial_energetico_anual.parquet"
GEO_PROV = RAIZ / "dashboard/geo/gadm41_ARG_1.json"
GEO_DEPT = RAIZ / "dashboard/geo/gadm41_ARG_2.json"
INTA_DEPTO = RAIZ / "data/processed/mnc/mnc_superficie_departamento.parquet"
DIR_FIG = RAIZ / "outputs/figures"
DIR_GIS = RAIZ / "outputs/gis"
SUP = "Superficie (Ha)"

# Cultivo del ETL → (etiqueta es, etiqueta en, color). Colores tomados de la
# paleta del MNC de INTA para que las figuras sean comparables.
CULTIVOS: dict[str, tuple[str, str, str]] = {
    "soja": ("Soja", "Soybean", "#339820"),
    "maiz": ("Maíz", "Maize", "#0042ff"),
    "trigo": ("Trigo", "Wheat", "#42f4ce"),
    "girasol": ("Girasol", "Sunflower", "#a41de2"),
    "cebada": ("Cebada", "Barley", "#c99a00"),
    "poroto": ("Poroto", "Dry bean", "#f022db"),
    "algodon": ("Algodón", "Cotton", "#8e9196"),
    "sorgo": ("Sorgo", "Sorghum", "#1e0f6b"),
    "mani": ("Maní", "Peanut", "#e6d600"),
    "arroz": ("Arroz", "Rice", "#1d1e33"),
    "avena": ("Avena", "Oats", "#9be7d6"),
    "centeno": ("Centeno", "Rye", "#6fb8a8"),
    "garbanzo": ("Garbanzo", "Chickpea", "#ec7d74"),
    "papa": ("Papa", "Potato", "#ff5050"),
}
OTROS = ("Otros", "Other", "#ff8000")
FUENTE = ("Fuente: superficie cosechada por departamento, MAGyP y Bolsa de Cereales de "
          "Córdoba (ETL del proyecto). Límites: GADM 4.1.")
SOURCE = ("Source: harvested area by department, MAGyP and Córdoba Grain Exchange "
          "(project ETL). Boundaries: GADM 4.1.")
EXTENT = (-69.0, -53.4, -42.0, -21.6)  # oeste, este, sur, norte (región agrícola)


# ---------------------------------------------------------------- datos
def cargar_superficie(campana: str) -> tuple[pd.DataFrame, str]:
    """Superficie (ha) por provincia, departamento y cultivo para la campaña pedida."""
    if campana == "promedio":
        df = pd.read_parquet(ANUAL)
        etiqueta = str(df["periodo_referencia"].iloc[0])
    else:
        df = pd.read_parquet(HISTORICO)
        col = next(c for c in df.columns if c.startswith("Campa"))
        if campana not in set(df[col]):
            sys.exit(f"Campaña {campana} sin datos. Disponibles: {sorted(set(df[col]))[-8:]}")
        df = df[df[col] == campana]
        etiqueta = campana
    df = (df.groupby(["Provincia", "Departamento", "Cultivo"], as_index=False)[SUP].sum())
    df = df[df[SUP] > 0].copy()
    df["prov_key"] = df["Provincia"].map(norm_key)
    df["geo_dept"] = [dept_geo_key(p, norm_key(d))
                      for p, d in zip(df["prov_key"], df["Departamento"], strict=True)]
    df["clase"] = df["Cultivo"].where(df["Cultivo"].isin(CULTIVOS), "otros")
    return df, etiqueta


def _separar(nombre: str) -> str:
    """GADM junta palabras: "SantiagodelEstero" → "Santiago del Estero"."""
    s = re.sub(r"\(\d+\)$", "", nombre)
    s = re.sub(r"(?<=[a-záéíóúñ])(de|del|la|las|los)(?=[A-ZÁÉÍÓÚ])", r" \1 ", s)
    s = re.sub(r"(?<=[a-záéíóúñ.])(?=[A-ZÁÉÍÓÚÑ])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def cargar_geometrias(ruta: Path, nivel: int) -> pd.DataFrame:
    """Polígonos GADM con su clave de unión (departamentos partidos en dos se unen)."""
    geo = json.loads(ruta.read_text(encoding="utf-8"))
    filas = []
    for f in geo["features"]:
        p = f["properties"]
        clave = norm_key(p["NAME_1"]) if nivel == 1 else _geo_dept_id(p)
        filas.append({"clave": clave, "provincia": _separar(p["NAME_1"]),
                      "nombre": _separar(p.get(f"NAME_{nivel}", "")),
                      "geom": shape(f["geometry"])})
    gdf = pd.DataFrame(filas)
    return (gdf.groupby("clave", as_index=False)
            .agg(provincia=("provincia", "first"), nombre=("nombre", "first"),
                 geom=("geom", lambda g: shapely.union_all(list(g)))))


def etiqueta(clase: str, lang: str) -> str:
    """Nombre visible de una clase de cultivo."""
    es, en, _ = CULTIVOS.get(clase, OTROS)
    return en if lang == "en" else es


def color(clase: str) -> str:
    """Color de una clase de cultivo."""
    return CULTIVOS.get(clase, OTROS)[2]


# ---------------------------------------------------------------- figuras
def _base(ax: plt.Axes, provincias: pd.DataFrame, deptos: pd.DataFrame | None,
          lang: str) -> None:
    for g in provincias["geom"]:
        for poly in getattr(g, "geoms", [g]):
            x, y = poly.exterior.xy
            ax.fill(x, y, color="#f1f1ee", lw=0, zorder=0)
    if deptos is not None:
        for g in deptos["geom"]:
            for poly in getattr(g, "geoms", [g]):
                x, y = poly.exterior.xy
                ax.plot(x, y, color="#d2d2cc", lw=0.15, zorder=1)
    for g in provincias["geom"]:
        for poly in getattr(g, "geoms", [g]):
            x, y = poly.exterior.xy
            ax.plot(x, y, color="#555", lw=0.5, zorder=4)
    oeste, este, sur, norte = EXTENT
    ax.set_xlim(oeste, este)
    ax.set_ylim(sur, norte)
    ax.set_aspect(1 / math.cos(math.radians((sur + norte) / 2)))
    ax.set_facecolor("white")
    ax.xaxis.set_major_formatter(lambda x, _: f"{abs(x):.0f}°{'W' if lang == 'en' else 'O'}")
    ax.yaxis.set_major_formatter(lambda y, _: f"{abs(y):.0f}°S")
    ax.tick_params(labelsize=8)
    # Escala de 200 km y norte.
    lat = sur + 1.2
    km_grado = 111.32 * math.cos(math.radians(lat))
    x0 = este - 0.6 - 200 / km_grado
    ax.plot([x0, x0 + 200 / km_grado], [lat, lat], color="k", lw=2.5, zorder=5)
    ax.text(x0 + 100 / km_grado, lat + 0.3, "200 km", ha="center", fontsize=8, zorder=5)
    ax.annotate("N", xy=(este - 1, lat + 2.6), xytext=(este - 1, lat + 1.4), ha="center",
                fontsize=10, fontweight="bold", arrowprops={"arrowstyle": "-|>", "color": "k"})



def figura_dominante(capa: pd.DataFrame, provincias: pd.DataFrame, campana: str, lang: str,
                     destino: Path, min_ha: float = 1000) -> None:
    """Cultivo con más superficie en cada departamento (transparencia según % del total)."""
    fig, ax = plt.subplots(figsize=(7.5, 10), dpi=200)
    _base(ax, provincias, None, lang)
    con_dato = capa[capa["total_ha"] >= min_ha]
    for _, fila in con_dato.iterrows():
        alfa = 0.35 + 0.65 * min(1.0, fila["dominante_pct"] / 60)
        for poly in getattr(fila["geom"], "geoms", [fila["geom"]]):
            x, y = poly.exterior.xy
            ax.fill(x, y, color=color(fila["dominante"]), alpha=alfa, lw=0.2,
                    ec="white", zorder=2)
    totales = con_dato.groupby("dominante")["total_ha"].size().sort_values(ascending=False)
    handles = [Patch(facecolor=color(c), label=f"{etiqueta(c, lang)} ({n})")
               for c, n in totales.items()]
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8,
              frameon=False, title_fontsize=9,
              title=("Dominant crop\n(n departments)" if lang == "en"
                     else "Cultivo dominante\n(n departamentos)"))
    ax.set_title((f"Dominant crop by department ({campana})" if lang == "en"
                  else f"Cultivo dominante por departamento ({campana})"), fontsize=11)
    nota = (f"Departments with ≥{min_ha:,.0f} ha; opacity = share of the dominant crop."
            if lang == "en" else
            f"Departamentos con ≥{min_ha:,.0f} ha; opacidad = participación del dominante."
            .replace(",", "."))
    fig.text(0.01, 0.01, (SOURCE if lang == "en" else FUENTE) + " " + nota, fontsize=6,
             color="#555")
    fig.savefig(destino, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- GIS
def capa_por(sup: pd.DataFrame, geoms: pd.DataFrame, clave: str) -> pd.DataFrame:
    """Tabla ancha (ha por cultivo, total, dominante) unida a sus polígonos."""
    ancha = sup.pivot_table(index=clave, columns="clase", values=SUP, aggfunc="sum",
                            fill_value=0)
    ancha.columns = [f"{c}_ha" for c in ancha.columns]
    ancha["total_ha"] = ancha.sum(axis=1)
    cols = [c for c in ancha.columns if c != "total_ha"]
    ancha["dominante"] = ancha[cols].idxmax(axis=1).str.removesuffix("_ha")
    ancha["dominante_pct"] = 100 * ancha[cols].max(axis=1) / ancha["total_ha"]
    capa = geoms.merge(ancha, left_on="clave", right_index=True, how="left")
    num = [c for c in capa.columns if c.endswith("_ha") or c == "dominante_pct"]
    capa[num] = capa[num].fillna(0)
    return capa


def escribir_geojson(capa: pd.DataFrame, destino: Path, campana: str) -> None:
    """GeoJSON (EPSG:4326) con hectáreas redondeadas; geometría simplificada ~100 m."""
    feats = []
    for _, fila in capa.iterrows():
        props = {k: (round(float(v), 1) if isinstance(v, float | np.floating) else v)
                 for k, v in fila.items() if k != "geom"}
        props["campana"] = campana
        geom = shapely.simplify(fila["geom"], 0.001, preserve_topology=True)
        feats.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
    destino.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                                  ensure_ascii=False), encoding="utf-8")


def inta_ancha(ruta: Path, clave: str) -> pd.DataFrame:
    """Hectáreas de INTA por clase agrícola: ``inta_<ver|inv>_<clase>_ha``."""
    inta = pd.read_parquet(ruta)
    inta = inta[~inta["clase_inta"].isin(["Barbecho", "No agrícola", "Máscara"])].copy()
    inta["prov_key"] = inta["provincia"].map(norm_key)
    inta["col"] = ("inta_" + inta["temporada"].str[:3] + "_"
                   + inta["clase_inta"].map(norm_key) + "_ha")
    ancha = inta.pivot_table(index=clave, columns="col", values="superficie_ha",
                             aggfunc="sum", fill_value=0)
    ancha.columns.name = None
    return ancha


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de línea de comandos."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--campana", default="2022/23",
                    help="campaña (p. ej. 2022/23) o 'promedio' (período del sistema)")
    ap.add_argument("--lang", choices=["es", "en"], default="es")
    args = ap.parse_args(argv)

    sup, campana = cargar_superficie(args.campana)
    provincias = cargar_geometrias(GEO_PROV, 1)
    deptos = cargar_geometrias(GEO_DEPT, 2)

    sin_geo = sup[~sup["geo_dept"].isin(deptos["clave"])]
    pct = 100 * sin_geo[SUP].sum() / sup[SUP].sum()
    print(f"Campaña {campana}: {sup[SUP].sum() / 1e6:.2f} M ha en "
          f"{sup['geo_dept'].nunique()} departamentos; sin polígono: {pct:.2f} % "
          f"({sin_geo['geo_dept'].nunique()} deptos)")
    if len(sin_geo):
        print("  ", ", ".join(sorted(sin_geo["geo_dept"].unique())[:15]))

    sufijo = norm_key(args.campana) + ("_en" if args.lang == "en" else "")
    DIR_FIG.mkdir(parents=True, exist_ok=True)
    DIR_GIS.mkdir(parents=True, exist_ok=True)

    capa_d = capa_por(sup, deptos, "geo_dept")
    destino = DIR_FIG / f"cultivos_dominante_{sufijo}.png"
    figura_dominante(capa_d, provincias, campana, args.lang, destino)
    print(f"Figura: {destino.relative_to(RAIZ)}")

    capa_p = capa_por(sup, provincias, "prov_key")
    if INTA_DEPTO.exists():
        # Superficie del mapa satelital de INTA (campaña 2022/23) al lado de la nuestra.
        capa_d = capa_d.merge(inta_ancha(INTA_DEPTO, "geo_dept"), left_on="clave",
                              right_index=True, how="left")
        capa_p = capa_p.merge(inta_ancha(INTA_DEPTO, "prov_key"), left_on="clave",
                              right_index=True, how="left")
    nombre = norm_key(args.campana)
    for capa, nivel in ((capa_d, "departamentos"), (capa_p, "provincias")):
        destino = DIR_GIS / f"cultivos_{nivel}_{nombre}.geojson"
        escribir_geojson(capa, destino, campana)
        print(f"GIS:    {destino.relative_to(RAIZ)}  ({len(capa)} polígonos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
