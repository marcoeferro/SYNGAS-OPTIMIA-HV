"""Piezas compartidas del Mapa Nacional de Cultivos (MNC) de INTA, campaña 2022/23.

Fuente: de Abelleyra et al. (2023), https://doi.org/10.5281/zenodo.10103323 (CC-BY-4.0).
Lo usan ``mnc_preparar.py`` (arma el almacén) y ``mapa_cultivos.py`` (dibuja).

Almacén (``data/processed/mnc/``, regenerable con ``mnc_preparar.py``):
    mnc_<temporada>_30m.tif          raster completo de INTA, sin filtrar (COG con
                                     overviews; se abre en QGIS con el .qml original)
    mnc_<temporada>_fracciones.tif   una banda por clase: fracción (0-255) de cada
                                     celda de 16×16 píxeles (~480 m) ocupada por la clase
    mnc_superficie_departamento.parquet  ha por temporada, departamento y clase

Catálogo (``data/reference/mnc_clases.csv``, versionado): qué clase de INTA
corresponde a qué cultivo del ETL. Para mostrar un cultivo nuevo alcanza con
completar ``cultivos_etl`` (varios separados por ``|``).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

for _flujo in (sys.stdout, sys.stderr):  # consola de Windows (cp1252) al redirigir
    if hasattr(_flujo, "reconfigure"):
        _flujo.reconfigure(encoding="utf-8")

RAIZ = Path(__file__).resolve().parents[1]
DIR_RAW = RAIZ / "data/raw/mnc"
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
    sys.path.insert(0, str(RAIZ))
    from dashboard.data_loader import _geo_dept_id  # noqa: PLC0415 (importa streamlit)

    return _geo_dept_id(props)
