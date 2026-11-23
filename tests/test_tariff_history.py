"""Historial de tarifas: el vivo (fuera de git) y la semilla versionada."""

from __future__ import annotations

import warnings
from pathlib import Path

import pandas as pd

from etl.loaders.tariff_history import (
    HISTORY_COLUMNS,
    HISTORY_FILENAME,
    SEED_FILENAME,
    append_history,
    history_path,
    history_source,
    load_history,
)


def _fila(distribuidora: str, sha: str, vigencia: str = "2026-10") -> dict:
    fila = dict.fromkeys(HISTORY_COLUMNS)
    fila.update(
        distribuidora=distribuidora, vigencia=vigencia, sha256=sha,
        tarifa_compra_kwh=100.0, fuente_tipo="propia",
    )
    return fila


def _escribir(path: Path, filas: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(filas, columns=HISTORY_COLUMNS).to_csv(path, index=False)


def test_sin_archivos_historial_vacio(tmp_path: Path) -> None:
    assert history_source(tmp_path) is None
    assert load_history(tmp_path).empty


def test_sin_vivo_lee_la_semilla(tmp_path: Path) -> None:
    _escribir(tmp_path / SEED_FILENAME, [_fila("EPEC", "a")])
    assert history_source(tmp_path) == tmp_path / SEED_FILENAME
    assert list(load_history(tmp_path)["sha256"]) == ["a"]


def test_el_vivo_gana_sobre_la_semilla(tmp_path: Path) -> None:
    _escribir(tmp_path / SEED_FILENAME, [_fila("EPEC", "a")])
    _escribir(tmp_path / HISTORY_FILENAME, [_fila("EPEC", "a"), _fila("EPEC", "b")])
    assert history_source(tmp_path) == tmp_path / HISTORY_FILENAME
    assert sorted(load_history(tmp_path)["sha256"]) == ["a", "b"]


def test_primera_escritura_parte_de_la_semilla_sin_tocarla(tmp_path: Path) -> None:
    semilla = tmp_path / SEED_FILENAME
    _escribir(semilla, [_fila("EPEC", "a")])
    antes = semilla.read_bytes()

    path, n = append_history([_fila("EPEC", "a"), _fila("EDESA", "b")], tmp_path)

    assert path == tmp_path / HISTORY_FILENAME
    assert n == 1                                   # "a" ya estaba en la semilla
    assert sorted(load_history(tmp_path)["sha256"]) == ["a", "b"]
    assert semilla.read_bytes() == antes            # la semilla no se modifica


BASE = {
    "distribuidora": "EPEC",
    "vigencia": "2026-10",
    "tarifa_compra_kwh": 150.5,
    "tarifa_inyeccion_kwh": 80.25,
    "cargo_fijo_mensual": 1200.0,
    "seccion_compra": "T3",
    "puntaje_compra": 10,
    "n_valores_compra": 1,
    "n_valores_inyeccion": 0,
    "fuente_tipo": "nacional",
    "documento": "https://ejemplo.test/a.pdf",
    "sha256": "aaa",
    "fecha_extraccion": "2026-10-05",
}


def test_filas_con_columnas_vacias_no_cambian_el_historial(tmp_path):
    append_history([BASE], tmp_path)
    before = history_path(tmp_path).read_text(encoding="utf-8").splitlines()

    # Documento nuevo sin inyección, cargo fijo ni conteos: columnas todas
    # vacías. En pandas 2.x esto daba FutureWarning en el concat.
    nuevo = {
        "distribuidora": "EPEC",
        "vigencia": "2026-11",
        "tarifa_compra_kwh": 160.0,
        "documento": "https://ejemplo.test/b.pdf",
        "sha256": "bbb",
        "fecha_extraccion": "2026-11-05",
    }
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        _, n_new = append_history([nuevo], tmp_path)

    assert n_new == 1
    after = history_path(tmp_path).read_text(encoding="utf-8").splitlines()
    # Las filas previas quedan escritas igual (10, no 10.0).
    assert set(before) <= set(after)
    assert ",10,1,0," in after[1]
    assert after[-1] == "EPEC,2026-11,160.0,,,,,,,,https://ejemplo.test/b.pdf,bbb,2026-11-05"
    assert len(load_history(tmp_path)) == 2


def test_documento_repetido_no_se_duplica(tmp_path):
    append_history([BASE], tmp_path)
    _, n_new = append_history([BASE], tmp_path)
    assert n_new == 0
    assert len(load_history(tmp_path)) == 1
