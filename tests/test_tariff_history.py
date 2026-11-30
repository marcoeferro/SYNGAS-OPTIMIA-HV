"""Historial de tarifas: el vivo (fuera de git) y la semilla versionada."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from etl.loaders.tariff_history import (
    HISTORY_COLUMNS,
    HISTORY_FILENAME,
    SEED_FILENAME,
    append_history,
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
