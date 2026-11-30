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
import math
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

try:
    import rasterio
    from rasterio.windows import from_bounds
except ImportError:  # pragma: no cover
    sys.exit("Falta rasterio: pip install -e '.[mapas]'")

from mnc_comun import (  # noqa: E402
    FUENTE_EN,
    FUENTE_ES,
    GEO_DEPT,
    GEO_PROV,
    RAIZ,
    SUP_DEPTO,
    TEMPORADAS,
    leer_catalogo,
    leer_geojson,
    norm_key,
    separar,
)

logging.getLogger("streamlit").setLevel(logging.ERROR)
DIR_FIG = RAIZ / "outputs/figures"
HISTORICO = RAIZ / "data/processed/biomasa_validos.parquet"
ANUAL = RAIZ / "data/processed/potencial_energetico_anual.parquet"
GRIS_AGRICOLA = "#c9c9c4"
ETIQUETAS_EN = {
    "Maíz": "Maize", "Soja": "Soybean", "Girasol": "Sunflower", "Poroto": "Dry bean",
    "Caña de azúcar": "Sugarcane", "Algodón": "Cotton", "Maní": "Peanut", "Arroz": "Rice",
    "Sorgo": "Sorghum", "Girasol-CV": "Sunflower (short cycle)", "Barbecho": "Fallow",
    "No agrícola": "Non-agricultural", "Papa": "Potato", "Verdeo de Sorgo": "Forage sorghum",
    "Tabaco": "Tobacco", "Garbanzo": "Chickpea", "Cereales de invierno": "Winter cereals",
    "Otros cultivos": "Other crops", "Arveja": "Pea",
}


# ---------------------------------------------------------------- selección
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


def resolver(catalogo: pd.DataFrame, pedidos: set[str] | None) -> tuple[pd.DataFrame, set[str]]:
    """Clases de INTA a mostrar y pedidos sin clase de INTA asociada.

    ``pedidos`` admite nombres de cultivo del ETL (``maiz``) o de clase de INTA
    (``Caña de azúcar``); ``None`` selecciona todas las clases agrícolas.
    """
    cultivos = catalogo[catalogo["es_cultivo"]]
    if pedidos is None:
        return cultivos, set()
    claves = cultivos.apply(lambda c: {norm_key(c["clase_inta"]), *c["cultivos_etl"]},
                            axis=1)
    elegidas = cultivos[claves.map(lambda k: bool(k & pedidos))]
    cubiertos = set().union(*claves[elegidas.index]) if len(elegidas) else set()
    return elegidas, pedidos - cubiertos


# ---------------------------------------------------------------- figuras
def _etq(clase: str, lang: str) -> str:
    return ETIQUETAS_EN.get(clase, clase) if lang == "en" else clase


def _poligonos(geom: dict) -> list:
    return geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]


def _contornos(ax: plt.Axes, feats: list[dict], relleno: bool, **kw: object) -> None:
    for f in feats:
        for poly in _poligonos(f["geometry"]):
            ext = np.asarray(poly[0])
            if relleno:
                ax.fill(ext[:, 0], ext[:, 1], lw=0, **kw)
            else:
                ax.plot(ext[:, 0], ext[:, 1], **kw)


def _limites(feats: list[dict]) -> tuple[float, float, float, float]:
    xy = np.concatenate([np.asarray(p[0]) for f in feats for p in _poligonos(f["geometry"])])
    return xy[:, 0].min(), xy[:, 0].max(), xy[:, 1].min(), xy[:, 1].max()


def componer(ruta: str, elegidas: pd.DataFrame, fondo: pd.DataFrame,
             limites: tuple[float, float, float, float] | None,
             umbral: float) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Imagen RGBA: color de la clase elegida con más superficie en cada celda.

    La opacidad crece con la fracción de la celda ocupada por las clases
    elegidas; el resto del área agrícola de INTA va en gris como referencia.
    """
    with rasterio.open(ruta) as src:
        bandas = {int(d.split(":")[0]): i + 1 for i, d in enumerate(src.descriptions)}
        ventana = None
        if limites is not None:
            oeste, este, sur, norte = limites
            ventana = from_bounds(oeste, sur, este, norte, src.transform).round_offsets()
            ventana = ventana.round_lengths().intersection(
                rasterio.windows.Window(0, 0, src.width, src.height))
        b = rasterio.coords.BoundingBox(
            *(src.window_bounds(ventana) if ventana is not None else src.bounds))

        def leer(valores: list[int]) -> np.ndarray:
            return src.read([bandas[v] for v in valores], window=ventana).astype(np.float32) / 255

        sel = leer(elegidas["valor"].tolist())
        otras = fondo[~fondo["valor"].isin(elegidas["valor"])]
        resto = leer(otras["valor"].tolist()).sum(axis=0) if len(otras) else 0
    total = sel.sum(axis=0)
    idx = sel.argmax(axis=0)
    colores = np.array([matplotlib.colors.to_rgb(c) for c in elegidas["color"]])
    rgba = np.zeros((*total.shape, 4), dtype=np.float32)
    visible = total >= umbral
    rgba[..., :3] = colores[idx]
    rgba[..., 3] = np.where(visible, 0.45 + 0.55 * np.clip(total / 0.4, 0, 1), 0)
    gris = (~visible) & (resto >= umbral)
    rgba[gris, :3] = matplotlib.colors.to_rgb(GRIS_AGRICOLA)
    rgba[gris, 3] = 0.55
    return rgba, (b.left, b.right, b.bottom, b.top)


def figura_mapa(paneles: list[tuple[str, pd.DataFrame]], catalogo: pd.DataFrame,
                superficie: pd.DataFrame, provincia: dict | None, lang: str, nota: str,
                umbral: float, destino: str) -> None:
    """Un panel por temporada con las clases elegidas."""
    provs = leer_geojson(GEO_PROV)
    deptos = None
    limites = None
    if provincia is not None:
        x0, x1, y0, y1 = _limites([provincia])
        m = 0.04 * max(x1 - x0, y1 - y0)
        limites = (x0 - m, x1 + m, y0 - m, y1 + m)
        clave = provincia["properties"]["NAME_1"]
        deptos = [f for f in leer_geojson(GEO_DEPT) if f["properties"]["NAME_1"] == clave]
    ancho = 7.2 if len(paneles) == 1 else 6.0
    fig, axes = plt.subplots(1, len(paneles), figsize=(ancho * len(paneles) + 0.4, 10),
                             dpi=200, squeeze=False)
    for ax, (clave_t, elegidas) in zip(axes[0], paneles, strict=True):
        temp = TEMPORADAS[clave_t]
        cat_t = catalogo[catalogo["temporada"] == clave_t]
        fondo = cat_t[cat_t["es_cultivo"] | (cat_t["clase_inta"] == "Barbecho")]
        rgba, extent = componer(str(temp.fracciones), elegidas, fondo, limites, umbral)
        _contornos(ax, provs, True, color="#f1f1ee", zorder=0)
        ax.imshow(rgba, extent=extent, interpolation="nearest", zorder=1)
        if deptos:
            _contornos(ax, deptos, False, color="#9a9a94", lw=0.3, zorder=2)
        _contornos(ax, provs, False, color="#4a4a4a", lw=0.5, zorder=3)
        oeste, este, sur, norte = extent
        ax.set_xlim(oeste, este)
        ax.set_ylim(sur, norte)
        ax.set_aspect(1 / math.cos(math.radians((sur + norte) / 2)))
        ax.xaxis.set_major_formatter(lambda x, _: f"{abs(x):g}°{'W' if lang == 'en' else 'O'}")
        ax.yaxis.set_major_formatter(lambda y, _: f"{abs(y):g}°S")
        ax.tick_params(labelsize=8)
        _escala(ax, extent)

        sup = superficie[superficie["temporada"] == clave_t]
        if provincia is not None:
            sup = sup[sup["provincia"].map(norm_key)
                      == norm_key(separar(provincia["properties"]["NAME_1"]))]
        ha = sup.groupby("valor")["superficie_ha"].sum()
        orden = elegidas.assign(ha=elegidas["valor"].map(ha).fillna(0)).sort_values(
            "ha", ascending=False)
        handles = []
        for _, c in orden.iterrows():
            texto = f"{_etq(c['clase_inta'], lang)} ({_ha(c['ha'], lang)})"
            if len(c["cultivos_etl"]) > 1:
                texto += f"\n   {', '.join(c['cultivos_etl'])}"
            handles.append(Patch(facecolor=c["color"], edgecolor="#777", lw=0.3, label=texto))
        handles.append(Patch(facecolor=GRIS_AGRICOLA, label=(
            "Other cropland / fallow" if lang == "en" else "Otra área agrícola / barbecho")))
        ax.legend(handles=handles, loc="lower left", fontsize=7, frameon=True,
                  framealpha=0.9, edgecolor="#ccc",
                  title=(temp.titulo_en if lang == "en" else temp.titulo_es).capitalize(),
                  title_fontsize=8)
    titulo = ("Spatial distribution of major agricultural crops in Argentina" if lang == "en"
              else "Distribución espacial de los principales cultivos de Argentina")
    if provincia is not None:
        titulo += f" — {separar(provincia['properties']['NAME_1'])}"
    fig.suptitle(titulo, fontsize=12, y=0.995)
    fig.text(0.01, 0.003, f"{FUENTE_EN if lang == 'en' else FUENTE_ES} {nota}", fontsize=6,
             color="#555")
    fig.tight_layout()
    fig.savefig(destino, bbox_inches="tight")
    plt.close(fig)


def _ha(ha: float, lang: str) -> str:
    if ha < 500:
        return "< 1k ha" if lang == "en" else "< 1 mil ha"
    if ha >= 1e6:
        t = f"{ha / 1e6:.2f} M ha"
    else:
        t = f"{ha / 1e3:,.0f} k ha" if lang == "en" else f"{ha / 1e3:,.0f} mil ha"
    return t if lang == "en" else t.replace(",", "_").replace(".", ",").replace("_", ".")


def _escala(ax: plt.Axes, extent: tuple[float, float, float, float]) -> None:
    oeste, este, sur, norte = extent
    alto = norte - sur
    lat = sur + 0.05 * alto
    km_grado = 111.32 * math.cos(math.radians(lat))
    km = 200 if alto > 8 else (100 if alto > 4 else 50)
    x1 = este - 0.04 * (este - oeste)
    x0 = x1 - km / km_grado
    ax.plot([x0, x1], [lat, lat], color="k", lw=2.5, zorder=5)
    ax.text((x0 + x1) / 2, lat + 0.015 * alto, f"{km} km", ha="center", fontsize=8, zorder=5)


def figura_barras(paneles: list[tuple[str, pd.DataFrame]], superficie: pd.DataFrame,
                  lang: str, destino: str, min_kha: float = 20) -> None:
    """Superficie INTA (miles de ha) de las clases elegidas, por provincia."""
    fig, axes = plt.subplots(1, len(paneles), figsize=(6.5 * len(paneles), 6.5), dpi=200,
                             squeeze=False)
    for ax, (clave_t, elegidas) in zip(axes[0], paneles, strict=True):
        sup = superficie[(superficie["temporada"] == clave_t)
                         & superficie["valor"].isin(elegidas["valor"])]
        piv = sup.pivot_table(index="provincia", columns="clase_inta", values="superficie_ha",
                              aggfunc="sum", fill_value=0) / 1000
        piv = piv[piv.sum(axis=1) >= min_kha]
        piv = piv.loc[piv.sum(axis=1).sort_values().index]
        piv = piv[piv.sum().sort_values(ascending=False).index]
        colores = dict(zip(elegidas["clase_inta"], elegidas["color"], strict=True))
        izquierda = np.zeros(len(piv))
        for clase in piv.columns:
            ax.barh(piv.index, piv[clase], left=izquierda, color=colores[clase],
                    edgecolor="white", lw=0.3, label=_etq(clase, lang))
            izquierda += piv[clase].to_numpy()
        temp = TEMPORADAS[clave_t]
        ax.set_title(temp.titulo_en if lang == "en" else temp.titulo_es, fontsize=10)
        ax.set_xlabel("Thousand ha" if lang == "en" else "Miles de ha", fontsize=9)
        ax.tick_params(labelsize=8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="x", color="#ddd", lw=0.5)
        ax.set_axisbelow(True)
        ax.legend(fontsize=7, frameon=False, loc="lower right")
    fig.suptitle("Crop area by province (INTA classified map)" if lang == "en"
                 else "Superficie por provincia según el mapa de INTA", fontsize=11)
    fig.text(0.01, 0.0, FUENTE_EN if lang == "en" else FUENTE_ES, fontsize=6, color="#555")
    fig.tight_layout()
    fig.savefig(destino, bbox_inches="tight")
    plt.close(fig)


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

    faltan = [t for t in args.temporada if not TEMPORADAS[t].fracciones.exists()]
    if faltan or not SUP_DEPTO.exists():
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

    paneles, sin_clase = [], None
    for t in args.temporada:
        elegidas, faltantes = resolver(catalogo[catalogo["temporada"] == t], pedidos)
        sin_clase = faltantes if sin_clase is None else sin_clase & faltantes
        if len(elegidas):
            paneles.append((t, elegidas))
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
        provincia = next((f for f in leer_geojson(GEO_PROV)
                          if norm_key(f["properties"]["NAME_1"]) == norm_key(args.provincia)),
                         None)
        if provincia is None:
            sys.exit(f"Provincia desconocida: {args.provincia}")
        etiqueta += f"_{norm_key(args.provincia)}"

    sufijo = "_en" if args.lang == "en" else ""
    DIR_FIG.mkdir(parents=True, exist_ok=True)
    destino = DIR_FIG / f"mnc_{etiqueta}{sufijo}.png"
    figura_mapa(paneles, catalogo, superficie, provincia, args.lang, nota, args.umbral,
                str(destino))
    print(f"Figura: {destino.relative_to(RAIZ)}")
    if provincia is None:
        destino = DIR_FIG / f"mnc_{etiqueta}_por_provincia{sufijo}.png"
        figura_barras(paneles, superficie, args.lang, str(destino))
        print(f"Figura: {destino.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
