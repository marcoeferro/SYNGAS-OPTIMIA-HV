"""Página Resumen: la biomasa residual del país en una página.

Responde, en orden: cuánto rastrojo hay y qué valdría (titular e indicadores),
dónde está (provincias), qué cultivos lo generan, en qué departamentos se
concentra y cómo evolucionó. Cada sección abre con la conclusión en texto.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import estilo as est
from dashboard import mnc
from dashboard.charts import choropleth
from dashboard.data_loader import (
    COL_BENEFICIO,
    COL_BIOMASA,
    COL_EQUIPOS,
    COL_KWH,
    default_campaigns,
    load_biomasa,
    load_geojson_departments,
    load_geojson_provinces,
    norm_key,
)
from etl.transformers.reference_period import campaign_sort_key

SUP = "Superficie (Ha)"
METRICAS = {  # nombre → (columna, unidad, divisor, formato)
    "Biomasa residual": (COL_BIOMASA, "millones de t MS", 1e6, est.toneladas),
    "Energía": (COL_KWH, "GWh", 1e6, est.energia),
    "Dinero": (COL_BENEFICIO, "miles de millones de $", 1e9, est.pesos),
}
PERIODOS = {"Últimas 5 campañas": 5, "Últimas 10 campañas": 10, "Una campaña": 1}
MAX_CULTIVOS = 6

historico = est.con_tildes(load_biomasa())

# =============================================================== filtros
st.title("Resumen")
f1, f2, f3 = st.columns([2.3, 1, 1.9])
periodo = f1.segmented_control("Período", list(PERIODOS), default="Últimas 5 campañas",
                               key="res_periodo") or "Últimas 5 campañas"
todas = sorted(historico["Campaña"].dropna().unique(), key=campaign_sort_key, reverse=True)
completas = default_campaigns(historico, 10)
campana = f2.selectbox("Campaña", todas, disabled=periodo != "Una campaña",
                       index=todas.index(completas[-1]) if completas else 0)
cultivos_todos = sorted(historico["Cultivo"].dropna().unique())
sel_cultivos = f3.multiselect("Cultivos", cultivos_todos, default=[],
                              placeholder="Todos los cultivos")

campanas = ([campana] if periodo == "Una campaña"
            else default_campaigns(historico, PERIODOS[periodo]))
df = historico[historico["Campaña"].isin(campanas)]
if sel_cultivos:
    df = df[df["Cultivo"].isin(sel_cultivos)]
if df.empty or df[COL_BIOMASA].sum() <= 0:
    st.warning("No hay datos con los filtros elegidos.")
    st.stop()
n = len(campanas)  # promedio anual: sumar campañas no es una magnitud física
rango = (campanas[0] if n == 1
         else f"{min(campanas, key=campaign_sort_key)}–{max(campanas, key=campaign_sort_key)}")
cuando = f"en la campaña {rango}" if n == 1 else f"por año (promedio {rango})"
alcance = "" if not sel_cultivos else f" de {', '.join(c.lower() for c in sel_cultivos)}"

bio = df[COL_BIOMASA].sum() / n
kwh = df[COL_KWH].sum() / n
dinero = df[COL_BENEFICIO].sum() / n
por_prov = (df.groupby(["Provincia", "_prov_key"], as_index=False)
            [[COL_BIOMASA, COL_KWH, COL_BENEFICIO, SUP]].sum())
por_prov[[COL_BIOMASA, COL_KWH, COL_BENEFICIO, SUP]] /= n
lideres = est.mitad(por_prov[COL_BIOMASA], por_prov["Provincia"])
pct_lideres = 100 * por_prov.set_index("Provincia").loc[lideres, COL_BIOMASA].sum() / bio

por_cultivo = (df.groupby("Cultivo", as_index=False)[[COL_BIOMASA, SUP]].sum()
               .sort_values(COL_BIOMASA, ascending=False, ignore_index=True))
por_cultivo[[COL_BIOMASA, SUP]] /= n
visibles = por_cultivo["Cultivo"].head(MAX_CULTIVOS).tolist()
COLORES = est.colores_cultivos(visibles + [est.OTROS], clave=norm_key)
dos = por_cultivo.head(2)
pct_dos = 100 * dos[COL_BIOMASA].sum() / bio


def _plegado(c: str) -> str:
    return c if c in visibles else est.OTROS


def _lista(nombres: list[str]) -> str:
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


# =============================================================== titular
est.titular(
    f"Argentina deja {est.toneladas(bio)} de rastrojo{alcance} {cuando}. Con la parte que se "
    f"puede retirar se generarían {est.energia(kwh)}, unos {est.pesos(dinero)}.",
    f"Es el equivalente a ~{est.pct(100 * kwh / 1e9 / est.DEMANDA_ELECTRICA_TWH)} de la "
    f"demanda eléctrica del país (~{est.DEMANDA_ELECTRICA_TWH} TWh/año). "
    f"{_lista(lideres)} reúnen el {est.pct(pct_lideres)} de la biomasa, y "
    f"{_lista([c.lower() for c in dos['Cultivo']])} aportan el {est.pct(pct_dos)}.",
)
deptos = df[["Provincia", "Departamento"]].drop_duplicates().shape[0]
est.tarjetas([
    est.tarjeta("Biomasa residual", est.toneladas(bio), "materia seca por año"),
    est.tarjeta("Energía generable", est.energia(kwh),
                f"{est.numero(df[COL_EQUIPOS].sum() / n)} equipos PP30 todo el año"),
    est.tarjeta("Dinero (ahorro + venta)", est.pesos(dinero),
                f"{est.numero(dinero / kwh, 1)} $/kWh en promedio" if kwh else ""),
    est.tarjeta("Cobertura", f"{por_prov.shape[0]} provincias",
                f"{est.numero(deptos)} departamentos con cultivos relevados"),
])
est.nota("Potenciales técnicos: no descuentan costos de recolección, transporte ni equipos. "
         "Energía y dinero dependen de los supuestos de la barra lateral. Las provincias sin "
         "tarifa publicada (ver Auditoría) no suman dinero.")

# =============================================================== 1. dónde
metrica = st.segmented_control("Ver", list(METRICAS), default="Biomasa residual",
                               key="res_metrica") or "Biomasa residual"
col, unidad, divisor, fmt = METRICAS[metrica]
total_m = por_prov[col].sum()
mitad_m = est.mitad(por_prov[col], por_prov["Provincia"])
est.seccion(
    "¿Dónde está?",
    f"{_lista(mitad_m)} concentran el "
    f"{est.pct(100 * por_prov.set_index('Provincia').loc[mitad_m, col].sum() / total_m)} de "
    f"la {metrica.lower()}; la siguen "
    f"{_lista(por_prov.nlargest(len(mitad_m) + 2, col)['Provincia'].tolist()[len(mitad_m):])}."
    if mitad_m else f"Sin {metrica.lower()} con estos filtros.",
)
mapa, rank = st.columns([1, 1.05])
with mapa:
    fig = choropleth(por_prov.assign(_v=por_prov[col] / divisor), load_geojson_provinces(),
                     "provincia", "_prov_key", "_v", unidad, "Provincia",
                     f"{metrica} por provincia", value_format=",.2f")
    est.encuadre_agricola(fig, 560)
    est.grafico(fig)
with rank:
    top = por_prov[por_prov[col] > 0].nlargest(12, col)
    est.grafico(est.ranking(
        top["Provincia"], top[col] / divisor, f"Provincias con más {metrica.lower()}", unidad,
        textos=[est.pct(100 * v / total_m, 1) for v in top[col]], resaltar=mitad_m,
        alto=560, formato=",.2f"))
est.nota("En azul, las provincias que alcanzan juntas la mitad del total; el porcentaje es su "
         "participación en el país. Para el detalle de una provincia, abrí la página "
         "<b>Provincias</b>.")

# =============================================================== 2. qué cultivos
est.seccion(
    "¿Qué cultivos la generan?",
    f"{dos['Cultivo'].iloc[0]} aporta el {est.pct(100 * dos[COL_BIOMASA].iloc[0] / bio)} de la "
    f"biomasa"
    + (f" y {dos['Cultivo'].iloc[1].lower()} el "
       f"{est.pct(100 * dos[COL_BIOMASA].iloc[1] / bio)}; la mezcla cambia mucho entre "
       f"provincias." if len(dos) > 1 else "."),
)
izq, der = st.columns([1, 1.25])
with izq:
    pc = por_cultivo.assign(grupo=por_cultivo["Cultivo"].map(_plegado))
    g = pc.groupby("grupo", as_index=False)[COL_BIOMASA].sum()
    est.grafico(est.ranking(
        g["grupo"], g[COL_BIOMASA] / 1e6, "Biomasa por cultivo", "millones de t MS",
        textos=[est.pct(100 * v / bio) for v in g[COL_BIOMASA]], colores=COLORES, alto=420,
        formato=",.2f"))
with der:
    top_p = por_prov.nlargest(8, COL_BIOMASA)["Provincia"].tolist()
    mezcla = (df[df["Provincia"].isin(top_p)].assign(grupo=lambda d: d["Cultivo"].map(_plegado))
              .groupby(["Provincia", "grupo"], as_index=False)[COL_BIOMASA].sum())
    mezcla["pct"] = 100 * mezcla[COL_BIOMASA] / mezcla.groupby("Provincia")[COL_BIOMASA] \
        .transform("sum")
    fig = go.Figure()
    for c in [*visibles, est.OTROS]:
        d = mezcla[mezcla["grupo"] == c].set_index("Provincia").reindex(top_p[::-1]).fillna(0)
        if d["pct"].sum() <= 0:
            continue
        fig.add_trace(go.Bar(
            x=d["pct"], y=d.index, orientation="h", name=c,
            marker={"color": COLORES[c], "line": {"color": est.SUPERFICIE, "width": 1}},
            hovertemplate=f"%{{y}} · {c}: %{{x:.0f}} %<extra></extra>"))
    fig.update_layout(barmode="stack", height=420, title="Mezcla de cultivos en las 8 provincias "
                      "con más biomasa", xaxis={"title": "% de la biomasa provincial",
                                                "ticksuffix": " %", "range": [0, 100]},
                      yaxis={"showgrid": False}, legend={"traceorder": "normal", "y": -0.22})
    est.grafico(fig)
est.nota("A la izquierda, cuánto aporta cada cultivo en el país; a la derecha, cómo se reparte "
         "la biomasa dentro de cada provincia. Cada cultivo tiene el mismo color en todo el "
         "dashboard.")

# =============================================================== 2b. ubicación (INTA)
@st.cache_data(show_spinner="Dibujando el mapa de INTA…", max_entries=16)
def _imagen_pais(pedidos: tuple[str, ...], colores: tuple[tuple[str, str], ...],
                 mtime: float) -> bytes | None:
    """PNG del país con la ubicación de los cultivos; ``mtime`` invalida la caché."""
    del mtime
    return mnc.imagen_png(None, set(pedidos), dict(colores), gris=est.GRIS_OSCURO, dpi=150)


if mnc.rasterio_disponible() and mnc.almacen_disponible():
    cabecera = st.container()  # el título va arriba del selector, aunque depende de él
    opciones = por_cultivo["Cultivo"].tolist()
    elegidos = st.multiselect(
        "Cultivos del mapa", opciones, default=visibles,
        key="res_cultivos_inta_" + "-".join(sorted(norm_key(c) for c in sel_cultivos)),
        help="Por defecto, los cultivos con más biomasa. INTA agrupa trigo, cebada, avena y "
             "centeno en «Cereales de invierno».",
    )
    pedidos = {norm_key(c) for c in elegidos}
    paneles, sin_clase = mnc.seleccionar(mnc.leer_catalogo(), pedidos)
    # Conclusión con la superficie que mide INTA para las clases elegidas.
    inta = pd.read_parquet(mnc.SUP_DEPTO)
    clases = {(tp, v) for tp, e in paneles for v in e["valor"]}
    inta = inta[[(tp, v) in clases for tp, v in zip(inta["temporada"], inta["valor"],
                                                       strict=True)]]
    por_prov_inta = (inta[inta["provincia"] != "(fuera de departamentos)"]
                     .groupby("provincia")["superficie_ha"].sum().sort_values(ascending=False))
    if len(por_prov_inta):
        tres = por_prov_inta.head(3)
        conclusion = (f"El {est.pct(100 * tres.sum() / por_prov_inta.sum())} de la superficie de "
                      f"estos cultivos que detecta INTA está en {_lista(tres.index.tolist())}.")
    else:
        conclusion = "Ubicación de cada cultivo según las imágenes satelitales de INTA."
    with cabecera:
        est.seccion("¿Dónde están los cultivos?", conclusion)
    if sin_clase:
        est.nota("Sin ubicación en el mapa de INTA (INTA no los clasifica): "
                 + ", ".join(sorted(c for c in elegidos if norm_key(c) in sin_clase)) + ".")
    if paneles:
        colores_inta = tuple(sorted((norm_key(c), COLORES.get(c) or
                                     est.colores_cultivos([c], norm_key)[c]) for c in elegidos))
        png = _imagen_pais(tuple(sorted(pedidos)), colores_inta, mnc.SUP_DEPTO.stat().st_mtime)
        if png:
            st.image(png, use_container_width=True)
            st.download_button("Descargar imagen (PNG)", png,
                               file_name="distribucion_cultivos_argentina.png",
                               mime="image/png")
        est.nota("Mapa Nacional de Cultivos de INTA, campaña 2022/23 (verano a la izquierda, "
                 "invierno a la derecha), con los mismos colores por cultivo que el resto del "
                 "dashboard. Gris: el resto del área agrícola y el barbecho. Cuanto más intenso el "
                 "color, mayor la parte de cada celda (~480 m) ocupada por el cultivo. Para "
                 "verlo de cerca, abrí una provincia en la página <b>Provincias</b>.")
    else:
        st.info("Ninguno de los cultivos elegidos tiene clase en el mapa de INTA.")
else:
    est.seccion("¿Dónde están los cultivos?",
                "Falta el mapa de INTA para mostrar la ubicación de los cultivos.")
    st.info("Correr `python scripts/mnc_preparar.py` (o `make mnc`); requiere el extra "
            "`[dashboard]` con `rasterio`.")

# =============================================================== 3. departamentos
por_dep = (df.groupby(["Provincia", "Departamento", "_geo_dept"], as_index=False)[col].sum())
por_dep[col] /= n
por_dep = por_dep[por_dep[col] > 0].sort_values(col, ascending=False, ignore_index=True)
por_dep["nombre"] = por_dep["Departamento"] + " (" + por_dep["Provincia"] + ")"
n_dep_mitad = len(est.mitad(por_dep[col], por_dep["nombre"]))
top20 = 100 * por_dep[col].head(20).sum() / por_dep[col].sum() if len(por_dep) else 0
est.seccion(
    "¿En qué departamentos?",
    f"{n_dep_mitad} de {len(por_dep)} departamentos alcanzan la mitad de la "
    f"{metrica.lower()}; los 20 primeros, el {est.pct(top20)}.",
)
mapa, rank = st.columns([1, 1.05])
with mapa:
    fig = choropleth(por_dep.assign(_v=por_dep[col] / divisor), load_geojson_departments(),
                     "departamento", "_geo_dept", "_v", unidad, "nombre",
                     f"{metrica} por departamento", value_format=",.3f")
    est.encuadre_agricola(fig, 600)
    est.grafico(fig)
with rank:
    top = por_dep.head(15)
    est.grafico(est.ranking(
        top["nombre"], top[col] / divisor, "Los 15 departamentos con más " + metrica.lower(),
        unidad, textos=[est.pct(100 * v / por_dep[col].sum(), 1) for v in top[col]],
        alto=600, formato=",.3f"))
est.nota("El departamento es la escala a la que se decide la logística de un gasificador: "
         "cuánto rastrojo hay a una distancia razonable. Departamentos en gris: sin datos "
         "con estos filtros o sin polígono en el mapa (ver Auditoría).")

# =============================================================== 4. evolución
serie = (historico if not sel_cultivos else historico[historico["Cultivo"].isin(sel_cultivos)])
serie = (serie.assign(grupo=lambda d: d["Cultivo"].map(_plegado))
         .groupby(["Campaña", "grupo"], as_index=False)[COL_BIOMASA].sum())
orden_c = sorted(serie["Campaña"].unique(), key=campaign_sort_key)[-20:]
serie = serie[serie["Campaña"].isin(orden_c)]
tot = serie.groupby("Campaña")[COL_BIOMASA].sum().reindex(orden_c).fillna(0)
completas_serie = [c for c in orden_c if c in set(default_campaigns(historico, 25))]
tc = tot.reindex(completas_serie)
cambio = (100 * (tc.iloc[-5:].mean() / tc.iloc[-10:-5].mean() - 1)
          if len(tc) >= 10 and tc.iloc[-10:-5].mean() else np.nan)
minimo = tc.idxmin() if len(tc) else None
est.seccion(
    "¿Cómo evolucionó?",
    (f"Las últimas cinco campañas completas promediaron un {est.pct(abs(cambio))} "
     f"{'más' if cambio >= 0 else 'menos'} que las cinco anteriores; la peor fue {minimo}."
     if np.isfinite(cambio) else "Serie de las últimas campañas."),
)
fig = go.Figure()
for c in [*visibles, est.OTROS]:
    d = serie[serie["grupo"] == c].set_index("Campaña").reindex(orden_c).fillna(0)
    if d[COL_BIOMASA].sum() <= 0:
        continue
    fig.add_trace(go.Bar(
        x=orden_c, y=d[COL_BIOMASA] / 1e6, name=c,
        marker={"color": COLORES[c], "line": {"color": est.SUPERFICIE, "width": 1}},
        hovertemplate=f"{c} · %{{x}}: %{{y:.1f}} Mt<extra></extra>"))
ref = [c for c in orden_c if c in set(campanas)]
if ref:
    fig.add_vrect(x0=ref[0], x1=ref[-1], fillcolor=est.ACENTO, opacity=0.07, line_width=0,
                  layer="below")
    fig.add_annotation(x=ref[len(ref) // 2], y=1.03, yref="paper", showarrow=False,
                       text="período elegido", font={"color": est.TINTA_2, "size": 11})
fig.update_layout(barmode="stack", height=420, title="Biomasa residual por campaña y cultivo",
                  yaxis={"title": "millones de t MS"}, xaxis={"tickangle": -45},
                  legend={"y": -0.3, "traceorder": "normal"}, bargap=0.25)
est.grafico(fig)
est.nota("La campaña en curso puede estar incompleta: el MAGyP publica los departamentos a "
         "medida que cierran la cosecha. Las caídas marcadas coinciden con sequías.")

# =============================================================== datos
with st.expander("Tabla por provincia y descarga"):
    tabla = por_prov.sort_values(COL_BIOMASA, ascending=False)[
        ["Provincia", SUP, COL_BIOMASA, COL_KWH, COL_BENEFICIO]]
    st.dataframe(
        tabla.assign(**{COL_KWH: tabla[COL_KWH] / 1e6, COL_BENEFICIO: tabla[COL_BENEFICIO] / 1e6}),
        hide_index=True, use_container_width=True,
        column_config={
            SUP: st.column_config.NumberColumn("Superficie (ha/año)", format="localized"),
            COL_BIOMASA: st.column_config.NumberColumn("Biomasa (t MS/año)", format="localized"),
            COL_KWH: st.column_config.NumberColumn("Energía (GWh/año)", format="%.1f"),
            COL_BENEFICIO: st.column_config.NumberColumn("Dinero (millones de $/año)",
                                                         format="localized"),
        },
    )
    st.download_button("Descargar CSV", tabla.to_csv(index=False).encode("utf-8"),
                       file_name="resumen_por_provincia.csv", mime="text/csv")
