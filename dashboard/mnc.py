"""Mapa Nacional de Cultivos (MNC) de INTA, campaña 2022/23: almacén y dibujo.

Fuente: de Abelleyra et al. (2023), https://doi.org/10.5281/zenodo.10103323 (CC-BY-4.0).
Lo usan ``scripts/mnc_preparar.py`` (arma el almacén), ``scripts/mapa_cultivos.py``
(figuras) y la vista Provincias del dashboard.

Almacén (``data/processed/mnc/``, regenerable con ``scripts/mnc_preparar.py``):
    mnc_<temporada>_30m.tif          raster completo de INTA, sin filtrar (COG con
                                     overviews; se abre en QGIS con el .qml original)
    mnc_<temporada>_fracciones.tif   una banda por clase: fracción (0-255) de cada
                                     celda de 16×16 píxeles (~480 m) ocupada por la clase
    mnc_superficie_departamento.parquet  ha por temporada, departamento y clase

Catálogo (``data/reference/mnc_clases.csv``, versionado): qué clase de INTA
corresponde a qué cultivo del ETL. Para mostrar un cultivo nuevo alcanza con
completar ``cultivos_etl`` (varios separados por ``|``).

``rasterio`` es opcional (extra ``[mapas]``): sólo se importa al dibujar.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
DIR_RAW = RAIZ / "data/raw/mnc"
DIR_FIG = RAIZ / "outputs/figures"
DIR_MNC = RAIZ / "data/processed/mnc"
CATALOGO = RAIZ / "data/reference/mnc_clases.csv"
SUP_DEPTO = DIR_MNC / "mnc_superficie_departamento.parquet"
GEO_PROV = RAIZ / "dashboard/geo/gadm41_ARG_1.json"
GEO_DEPT = RAIZ / "dashboard/geo/gadm41_ARG_2.json"
ZENODO = "https://zenodo.org/api/records/10103323/files/{}/content"
BLOQUE = 16  # píxeles de 30 m por lado en cada celda de fracciones (~480 m)
NODATA = 255

FUENTE_ES = ("Ubicación: INTA, Mapa Nacional de Cultivos 2022/23 "
             "(de Abelleyra et al., 2023), CC-BY-4.0.")
FUENTE_EN = ("Location: INTA, National Crop Map 2022/23 "
             "(de Abelleyra et al., 2023), CC-BY-4.0.")


@dataclass(frozen=True)
class Temporada:
    """Un raster del MNC."""

    clave: str
    tif_zenodo: str
    qml_zenodo: str
    titulo_es: str
    titulo_en: str

    @property
    def cog(self) -> Path:
        """Raster completo a 30 m (COG)."""
        return DIR_MNC / f"mnc_{self.clave}_30m.tif"

    @property
    def fracciones(self) -> Path:
        """Fracción de cada clase por celda de ~480 m."""
        return DIR_MNC / f"mnc_{self.clave}_fracciones.tif"


TEMPORADAS = {
    "verano": Temporada("verano", "MNC_verano-2023.tif", "MNC_ver23.qml",
                        "verano 2022/23", "summer 2022/23"),
    "invierno": Temporada("invierno", "MNC_invierno2022.tif", "MNC_inv22.qml",
                          "invierno 2022", "winter 2022"),
}


def norm_key(s: object) -> str:
    """Minúsculas, sin acentos, sólo alfanumérico (igual que el dashboard)."""
    texto = unicodedata.normalize("NFD", str(s).lower().strip())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "", texto)


def separar(nombre: str) -> str:
    """GADM junta palabras: "SantiagodelEstero" → "Santiago del Estero"."""
    s = re.sub(r"\(\d+\)$", "", nombre or "")
    s = re.sub(r"(?<=[a-záéíóúñ])(de|del|la|las|los)(?=[A-ZÁÉÍÓÚ])", r" \1 ", s)
    s = re.sub(r"(?<=[a-záéíóúñ.])(?=[A-ZÁÉÍÓÚÑ])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def descargar(nombre: str) -> Path:
    """Ruta local del archivo de Zenodo; lo descarga si falta."""
    destino = DIR_RAW / nombre
    if destino.exists() and destino.stat().st_size > 0:
        return destino
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".part")
    print(f"Descargando {nombre} desde Zenodo…", flush=True)
    urllib.request.urlretrieve(ZENODO.format(nombre), tmp)  # noqa: S310 (URL fija https)
    tmp.replace(destino)
    return destino


def leer_catalogo() -> pd.DataFrame:
    """Catálogo de clases con ``cultivos_etl`` como lista."""
    cat = pd.read_csv(CATALOGO, dtype={"cultivos_etl": str}, keep_default_na=False)
    cat["es_cultivo"] = cat["es_cultivo"].astype(str).str.lower().eq("true")
    cat["cultivos_etl"] = cat["cultivos_etl"].map(
        lambda s: [c.strip() for c in s.split("|") if c.strip()])
    return cat


def leer_geojson(ruta: Path) -> list[dict]:
    """Features de un GeoJSON."""
    return json.loads(ruta.read_text(encoding="utf-8"))["features"]


def clave_departamento(props: dict) -> str:
    """``provincia|departamento`` normalizado, compatible con las claves del dashboard."""
    from dashboard.data_loader import _geo_dept_id  # noqa: PLC0415 (importa streamlit)

    return _geo_dept_id(props)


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
             umbral: float, max_pixeles: int = 3_000_000
             ) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Imagen RGBA (uint8): color de la clase elegida con más superficie en cada celda.

    La opacidad crece con la fracción de la celda ocupada por las clases
    elegidas; el resto del área agrícola de INTA va en gris como referencia.

    Memoria acotada (el dashboard corre con un límite de RAM): lee una banda por
    vez y, si la ventana supera ``max_pixeles``, la lee reducida con promedio, que
    para fracciones de superficie es el valor exacto de la celda más grande.
    """
    import rasterio  # noqa: PLC0415 (opcional: extra [mapas])
    from rasterio.coords import BoundingBox  # noqa: PLC0415
    from rasterio.enums import Resampling  # noqa: PLC0415
    from rasterio.windows import Window, from_bounds  # noqa: PLC0415

    with rasterio.open(ruta) as src:
        bandas = {int(d.split(":")[0]): i + 1 for i, d in enumerate(src.descriptions)}
        ventana = Window(0, 0, src.width, src.height)
        if limites is not None:
            oeste, este, sur, norte = limites
            ventana = from_bounds(oeste, sur, este, norte, src.transform).round_offsets()
            ventana = ventana.round_lengths().intersection(Window(0, 0, src.width, src.height))
        b = BoundingBox(*src.window_bounds(ventana))
        alto, ancho = int(ventana.height), int(ventana.width)
        factor = max(1, math.ceil(math.sqrt(alto * ancho / max_pixeles)))
        forma = (max(1, alto // factor), max(1, ancho // factor))

        def leer(valor: int) -> np.ndarray:
            return src.read(bandas[valor], window=ventana, out_shape=forma,
                            resampling=Resampling.average).astype(np.float32) / 255

        total = np.zeros(forma, dtype=np.float32)
        mejor = np.zeros(forma, dtype=np.float32)
        idx = np.zeros(forma, dtype=np.uint8)
        for i, valor in enumerate(elegidas["valor"]):
            banda = leer(int(valor))
            total += banda
            mayor = banda > mejor
            mejor[mayor] = banda[mayor]
            idx[mayor] = i
            del banda, mayor
        resto = np.zeros(forma, dtype=np.float32)
        for valor in fondo.loc[~fondo["valor"].isin(elegidas["valor"]), "valor"]:
            resto += leer(int(valor))

    colores = np.array([[round(255 * x) for x in matplotlib.colors.to_rgb(c)]
                        for c in elegidas["color"]], dtype=np.uint8)
    rgba = np.zeros((*forma, 4), dtype=np.uint8)
    visible = total >= umbral
    rgba[..., :3] = colores[idx]
    alfa = 0.45 + 0.55 * np.clip(total / 0.4, 0, 1)
    rgba[..., 3] = np.where(visible, np.round(255 * alfa), 0).astype(np.uint8)
    gris = (~visible) & (resto >= umbral)
    rgba[gris, :3] = [round(255 * x) for x in matplotlib.colors.to_rgb(GRIS_AGRICOLA)]
    rgba[gris, 3] = 140
    return rgba, (b.left, b.right, b.bottom, b.top)


def figura_mapa(paneles: list[tuple[str, pd.DataFrame]], catalogo: pd.DataFrame,
                superficie: pd.DataFrame, provincia: dict | None, lang: str, nota: str,
                umbral: float = 0.02) -> plt.Figure:
    """Un panel por temporada con las clases elegidas (la figura queda abierta)."""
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
    return fig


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
                  lang: str, min_kha: float = 20) -> plt.Figure:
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
    return fig


def rasterio_disponible() -> bool:
    """``True`` si está instalado el extra ``[mapas]``."""
    try:
        import rasterio  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def almacen_disponible() -> bool:
    """``True`` si ``mnc_preparar.py`` ya armó el almacén."""
    return SUP_DEPTO.exists() and all(t.fracciones.exists() for t in TEMPORADAS.values())


def provincia_feature(nombre: str) -> dict | None:
    """Feature GADM de la provincia (compara nombres normalizados)."""
    return next((f for f in leer_geojson(GEO_PROV)
                 if norm_key(f["properties"]["NAME_1"]) == norm_key(nombre)), None)


def seleccionar(catalogo: pd.DataFrame, pedidos: set[str] | None,
                temporadas: list[str] | None = None
                ) -> tuple[list[tuple[str, pd.DataFrame]], set[str]]:
    """Paneles (temporada, clases elegidas) y pedidos sin clase de INTA en ninguna."""
    paneles, sin_clase = [], None
    for t in temporadas or list(TEMPORADAS):
        elegidas, faltantes = resolver(catalogo[catalogo["temporada"] == t], pedidos)
        sin_clase = faltantes if sin_clase is None else sin_clase & faltantes
        if len(elegidas):
            paneles.append((t, elegidas))
    return paneles, sin_clase or set()


# Color de cada cultivo del ETL, con la paleta del MNC de INTA donde existe
# (los cereales de invierno, que INTA agrupa en un solo color, se distinguen acá).
COLORES_CULTIVO = {
    "soja": "#339820", "maiz": "#0042ff", "trigo": "#42f4ce", "girasol": "#a41de2",
    "cebada": "#c99a00", "poroto": "#f022db", "algodon": "#8e9196", "sorgo": "#1e0f6b",
    "mani": "#e6d600", "arroz": "#1d1e33", "avena": "#9be7d6", "centeno": "#6fb8a8",
    "garbanzo": "#ec7d74", "papa": "#ff5050", "colza": "#ff8000", "lino": "#5b8def",
    "ajo": "#b07aa1",
}


def imagen_png(provincia: str | None, pedidos: set[str], colores: dict[str, str],
               gris: str = "#898781", dpi: int = 130) -> bytes | None:
    """PNG de la ubicación de los cultivos: el país (``provincia=None``) o una provincia.

    ``colores``: cultivo del ETL → color, para que la imagen use los mismos colores
    que los gráficos de la página. Una clase de INTA toma el color del primero de sus
    cultivos que tenga color; si ninguno lo tiene, ``gris``.
    """
    import io

    feature = None
    if provincia is not None:
        feature = provincia_feature(provincia)
        if feature is None:
            return None
    catalogo = leer_catalogo()
    paneles, _ = seleccionar(catalogo, pedidos)
    if not paneles:
        return None
    paneles = [
        (t, e.assign(color=[next((colores[c] for c in cults if c in colores), gris)
                            for cults in e["cultivos_etl"]]))
        for t, e in paneles
    ]
    fig = figura_mapa(paneles, catalogo, pd.read_parquet(SUP_DEPTO), feature, "es", "")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=dpi)
    plt.close(fig)
    return buf.getvalue()
