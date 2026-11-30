"""
Punto de entrada del dashboard Streamlit.

``streamlit run dashboard/app.py`` (local o Docker). Define la navegación
explícita (el orden de las páginas no depende del nombre de los archivos)
y agrega la raíz del proyecto al ``sys.path``: sin eso las páginas no
podían importar ``dashboard`` ni ``etl`` fuera de Docker, donde el
``PYTHONPATH`` lo fija la imagen.

Las páginas están en ``vistas/`` y no en ``pages/``: con una carpeta
``pages/`` Streamlit usa el modo multipágina anterior, que ejecuta cada
página sin pasar por este archivo.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(
    page_title="Biomasa Residual | Argentina",
    page_icon="🌾",
    layout="wide",
    initial_sidebar_state="expanded",
)

from dashboard.data_loader import (  # noqa: E402
    INYECCION_ALTO,
    INYECCION_CENTRAL,
    INYECCION_CONSERVADOR,
    SUPUESTOS_KEYS,
    horas_desde_ultima_corrida,
    load_tarifas,
    supuestos_base,
)
from dashboard.estilo import aplicar as aplicar_estilo  # noqa: E402
from etl.transformers.energy_finance import injection_ratio  # noqa: E402

aplicar_estilo()

# Aviso si el ETL dejó de publicar datos (scheduler detenido, fuente caída,
# corrida fallida). El ETL corre una vez por semana: 192 h (8 días) son una
# corrida perdida más un día de margen.
DATOS_VIEJOS_HORAS = float(os.environ.get("DATOS_VIEJOS_HORAS", "192"))
horas = horas_desde_ultima_corrida()
if horas is not None and horas > DATOS_VIEJOS_HORAS:
    st.warning(
        f"⚠️ Los datos tienen {horas / 24:.1f} días: el ETL no publicó resultados "
        f"en las últimas {DATOS_VIEJOS_HORAS:.0f} horas. Revisar `logs/pipeline.log` "
        "y que el scheduler esté corriendo (ver docs/05_uso/solucion_de_problemas.md)."
    )

def _supuestos() -> None:
    """Supuestos de energía y dinero, ajustables por el usuario.

    Valen para todas las páginas que muestran energía o dinero, por eso viven en
    la barra lateral; en las páginas que no los usan (Inicio, Auditoría) no se
    muestran. Los valores elegidos se guardan en claves propias de
    ``st.session_state`` (``SUPUESTOS_KEYS``): Streamlit borra el estado de un
    control cuando una página no lo dibuja, y sin esa copia el escenario se
    perdía al pasar por Inicio.
    """
    base = supuestos_base()
    ss = st.session_state
    actual = {
        "autoconsumo": ss.get(SUPUESTOS_KEYS["autoconsumo"], base.autoconsumo),
        "inyeccion": ss.get(SUPUESTOS_KEYS["inyeccion"], INYECCION_CENTRAL),
        "consumo_especifico": ss.get(SUPUESTOS_KEYS["consumo_especifico"],
                                     base.consumo_especifico),
        "fraccion_recuperable": ss.get(SUPUESTOS_KEYS["fraccion_recuperable"],
                                       base.fraccion_recuperable),
    }
    cfg_tarifas, _ = load_tarifas()
    ratio = injection_ratio(cfg_tarifas) if cfg_tarifas else None
    ratio_txt = f"compra × {ratio:.3f}".replace(".", ",") if ratio else "estimación del ETL"
    opciones_iny = [INYECCION_CONSERVADOR, INYECCION_CENTRAL, INYECCION_ALTO]

    st.sidebar.markdown("**Supuestos de energía y dinero**")
    st.sidebar.caption("Cambian la energía y el dinero en todas las páginas; la superficie, "
                       "la producción y la biomasa no dependen de ellos.")
    with st.sidebar.expander("⚙️ Ajustar supuestos", expanded=False):
        autoconsumo = st.slider(
            "Autoconsumo (%)", 0, 100, int(round(actual["autoconsumo"] * 100)), 5,
            key="w_sup_autoconsumo",
            help="Parte de la energía que consume el propio establecimiento (ahorra la "
                 "tarifa de compra). El resto se inyecta a la red.",
        )
        inyeccion = st.radio(
            "Inyección donde no hay precio publicado", opciones_iny,
            index=opciones_iny.index(actual["inyeccion"]), key="w_sup_inyeccion",
            format_func={
                INYECCION_CONSERVADOR: "Conservador: 0 (sólo ahorro)",
                INYECCION_CENTRAL: f"Central: {ratio_txt}",
                INYECCION_ALTO: "Alto: igual a la compra",
            }.get,
            help="Sólo cambia las distribuidoras que no publican su tarifa de inyección; "
                 "las que la publican usan siempre el valor real. Ver POL-TARIFF-002.",
        )
        consumo = st.radio(
            "Consumo específico del PP30", [1.0, 1.1],
            index=0 if actual["consumo_especifico"] <= 1.05 else 1, key="w_sup_consumo",
            format_func={
                1.0: "1,0 kg MS/kWh (ficha de All Power Labs)",
                1.1: "1,1 kg MS/kWh (conservador)",
            }.get,
            help="Kilos de biomasa seca por kWh eléctrico.",
        )
        fraccion = st.slider(
            "Fracción del rastrojo que se retira (%)", 20, 70,
            int(round(actual["fraccion_recuperable"] * 100)), 5, key="w_sup_fraccion",
            help="El resto queda en el lote para proteger el suelo. Ver la metodología.",
        )
        ss[SUPUESTOS_KEYS["autoconsumo"]] = autoconsumo / 100
        ss[SUPUESTOS_KEYS["inyeccion"]] = inyeccion
        ss[SUPUESTOS_KEYS["consumo_especifico"]] = consumo
        ss[SUPUESTOS_KEYS["fraccion_recuperable"]] = fraccion / 100
        if st.button("Volver a los valores del ETL"):
            for k in (*SUPUESTOS_KEYS.values(), "w_sup_autoconsumo", "w_sup_inyeccion",
                      "w_sup_consumo", "w_sup_fraccion"):
                ss.pop(k, None)
            st.rerun()
    modificados = (
        ss[SUPUESTOS_KEYS["autoconsumo"]] != base.autoconsumo
        or ss[SUPUESTOS_KEYS["inyeccion"]] != INYECCION_CENTRAL
        or ss[SUPUESTOS_KEYS["consumo_especifico"]] != base.consumo_especifico
        or ss[SUPUESTOS_KEYS["fraccion_recuperable"]] != base.fraccion_recuperable
    )
    if modificados:
        st.sidebar.warning("Supuestos modificados: energía y dinero no son los valores de "
                           "referencia del ETL.", icon="⚠️")


PAGINAS_CON_SUPUESTOS = {"Resumen", "Provincias", "Energía", "Dinero", "Exploración"}
PAGES = Path(__file__).resolve().parent / "vistas"
nav = st.navigation([
    st.Page(PAGES / "inicio.py", title="Inicio", icon="🌾", default=True),
    st.Page(PAGES / "resumen.py", title="Resumen", icon="📊"),
    st.Page(PAGES / "provincias.py", title="Provincias", icon="🗺️"),
    st.Page(PAGES / "energia.py", title="Energía", icon="⚡"),
    st.Page(PAGES / "dinero.py", title="Dinero", icon="💰"),
    st.Page(PAGES / "exploracion.py", title="Exploración", icon="🔍"),
    st.Page(PAGES / "auditoria.py", title="Auditoría de datos", icon="🧾"),
])
if nav.title in PAGINAS_CON_SUPUESTOS:
    _supuestos()
nav.run()
