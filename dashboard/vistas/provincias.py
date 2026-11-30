"""Página Provincias: la historia de la biomasa residual de una provincia.

Cada sección responde una pregunta y abre con la respuesta en texto (calculada
con los datos), seguida de los gráficos que la sostienen:

1. Cuánto: superficie, biomasa, energía y dinero, con el puesto en el país.
2. Qué cultivos aportan la biomasa (y cuáles dejan más rastrojo por hectárea).
3. Dónde se concentra, por departamento, y qué cultivo domina en cada uno.
4. Cómo evolucionó en las últimas campañas.
5. Dónde están los lotes (Mapa Nacional de Cultivos de INTA, 2022/23).

Colores: cada cultivo tiene siempre el mismo color (``dashboard/estilo.py``),
también en la imagen de INTA; lo que no es el foco va en gris.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import estilo as est
from dashboard import mnc
from dashboard.charts import categorical_choropleth, choropleth
from dashboard.data_loader import (
    COL_BENEFICIO,
    COL_BIOMASA,
    COL_EQUIPOS,
    COL_KWH,
    load_biomasa,
    load_geojson_departments,
    load_potencial,
    norm_key,
)
from etl.transformers.reference_period import campaign_sort_key

SUP, PROD = "Superficie (Ha)", "Produccion (Tn)"
METRICAS = {  # nombre → (columna, unidad, divisor)
    "Biomasa residual": (COL_BIOMASA, "t MS", 1),
    "Energía": (COL_KWH, "GWh", 1e6),
    "Dinero": (COL_BENEFICIO, "millones de $", 1e6),
    "Superficie": (SUP, "ha", 1),
}
MAX_CULTIVOS = 6  # gráficos por cultivo: los 6 primeros y el resto en «Otros»


def _ha(x: float) -> str:
    if abs(x) >= 1e6:
        return f"{est.numero(x / 1e6, 2)} M ha"
    if abs(x) >= 1e3:
        return f"{est.numero(x / 1e3, 0)} mil ha"
    return f"{est.numero(x)} ha"


def _puesto(nacional: pd.DataFrame, provincia: str, col: str) -> tuple[int, int, float]:
    """(puesto, provincias con dato, % del país) de la provincia en ``col``."""
    por_prov = nacional.groupby("Provincia")[col].sum()
    por_prov = por_prov[por_prov > 0].sort_values(ascending=False)
    if provincia not in por_prov.index:
        return 0, len(por_prov), 0.0
    return (int(por_prov.index.get_loc(provincia)) + 1, len(por_prov),
            100 * por_prov[provincia] / por_prov.sum())


def _detalle(puesto: tuple[int, int, float], con_puesto: bool = True) -> str:
    p, n, share = puesto
    if not p:
        return "sin dato"
    pais = f"{est.pct(share, 1)} del país"
    return f"{p}.º de {n} provincias · {pais}" if con_puesto else pais


def _campanas_del_periodo(periodo: str, campanas: list[str]) -> set[str]:
    """Campañas dentro de un texto como ``2021/22–2025/26 (N=5)``."""
    m = re.findall(r"\d{4}/\d{2}", periodo)
    if len(m) < 2:
        return set()
    desde, hasta = campaign_sort_key(m[0]), campaign_sort_key(m[1])
    return {c for c in campanas if desde <= campaign_sort_key(c) <= hasta}


@st.cache_data(show_spinner="Dibujando el mapa de INTA…", max_entries=32)
def _imagen_inta(provincia: str, pedidos: tuple[str, ...], colores: tuple[tuple[str, str], ...],
                 mtime: float) -> bytes | None:
    """PNG de la ubicación de los cultivos (INTA); ``mtime`` invalida la caché."""
    del mtime
    return mnc.imagen_png(provincia, set(pedidos), dict(colores), gris=est.GRIS_OSCURO)


# =============================================================== datos y filtros
historico = est.con_tildes(load_biomasa())

st.title("Provincias")
f1, f2, f3 = st.columns([2, 2, 1.4])
modo = f2.segmented_control("Período", ["Promedio anual", "Una campaña"],
                            default="Promedio anual", key="prov_modo") or "Promedio anual"
campanas = sorted(historico["Campaña"].dropna().unique().tolist(), key=campaign_sort_key,
                  reverse=True)
campana = f3.selectbox("Campaña", campanas,
                       index=campanas.index("2022/23") if "2022/23" in campanas else 0,
                       disabled=modo != "Una campaña",
                       help="2022/23 es la campaña del mapa de INTA.")

if modo == "Promedio anual":
    nacional = load_potencial()
    if nacional is None or nacional.empty:
        st.warning("No hay potencial anual: elegí «Una campaña» o corré el ETL.")
        st.stop()
    nacional = est.con_tildes(nacional)
    periodo = str(nacional["periodo_referencia"].dropna().iloc[0])
    cuando = f"por año (promedio {periodo.split(' (')[0]})"
    campanas_ref = _campanas_del_periodo(periodo, campanas)
else:
    nacional = historico[historico["Campaña"] == campana]
    cuando = f"en la campaña {campana}"
    campanas_ref = {campana}

# Sólo las provincias con cultivos relevados en el período (las patagónicas y
# cuyanas no tienen cultivos extensivos en las estadísticas).
con_datos = nacional.groupby("Provincia")[COL_BIOMASA].sum()
provincias = sorted(con_datos[con_datos > 0].index.tolist())
if not provincias:
    st.warning("No hay datos para el período elegido.")
    st.stop()
previa = st.session_state.get("prov_provincia")
provincia = f1.selectbox(
    "Provincia", provincias,
    index=provincias.index(previa) if previa in provincias
    else (provincias.index("Córdoba") if "Córdoba" in provincias else 0),
    help=f"{len(provincias)} provincias con cultivos relevados en el período.",
)
st.session_state["prov_provincia"] = provincia

datos = nacional[nacional["Provincia"] == provincia]
if datos.empty or datos[COL_BIOMASA].sum() <= 0:
    st.warning(f"{provincia} no tiene cultivos relevados en el período elegido.")
    st.stop()

# Orden y colores de los cultivos: por biomasa, iguales en toda la página.
por_cultivo = (datos.groupby("Cultivo", as_index=False)
               .agg({SUP: "sum", PROD: "sum", COL_BIOMASA: "sum", COL_KWH: "sum",
                     COL_BENEFICIO: "sum"})
               .sort_values(COL_BIOMASA, ascending=False, ignore_index=True))
orden_cultivos = por_cultivo["Cultivo"].tolist()
visibles = orden_cultivos[:MAX_CULTIVOS]
COLORES = est.colores_cultivos(visibles + [est.OTROS], clave=norm_key)


def _plegado(c: str) -> str:
    return c if c in visibles else est.OTROS


def _color(c: str) -> str:
    return COLORES.get(c) or est.colores_cultivos([c], norm_key)[c]


# =============================================================== 1. cuánto
bio, kwh, dinero = datos[COL_BIOMASA].sum(), datos[COL_KWH].sum(), datos[COL_BENEFICIO].sum()
sup = datos[SUP].sum()
p_bio = _puesto(nacional, provincia, COL_BIOMASA)
top = por_cultivo.iloc[0]
est.titular(
    f"{provincia} deja {est.toneladas(bio)} de rastrojo {cuando}: el "
    f"{est.pct(p_bio[2], 1)} de la biomasa residual del país ({p_bio[0]}.º de {p_bio[1]}).",
    f"Con la parte que se puede retirar alcanzaría para generar <b>{est.energia(kwh)}</b> de "
    f"electricidad, unos <b>{est.pesos(dinero)}</b> entre ahorro en la factura y venta a la "
    f"red. El {est.pct(100 * top[COL_BIOMASA] / bio)} de esa biomasa viene del "
    f"<b>{top['Cultivo'].lower()}</b>.",
)
precio_medio = dinero / kwh if kwh else np.nan
est.tarjetas([
    est.tarjeta("Superficie cosechada", _ha(sup), _detalle(_puesto(nacional, provincia, SUP))),
    est.tarjeta("Biomasa residual", est.toneladas(bio), _detalle(p_bio)),
    est.tarjeta("Energía generable", est.energia(kwh),
              f"{est.numero(datos[COL_EQUIPOS].sum())} equipos PP30 · "
              + _detalle(_puesto(nacional, provincia, COL_KWH), con_puesto=False)),
    est.tarjeta("Dinero (ahorro + venta)", est.pesos(dinero),
              f"{est.numero(precio_medio, 1)} $/kWh en promedio · "
              + _detalle(_puesto(nacional, provincia, COL_BENEFICIO), con_puesto=False)),
])
est.nota("Biomasa: materia seca del rastrojo que queda tras la cosecha. Energía y dinero dependen "
       "de los supuestos de la barra lateral (fracción retirada, autoconsumo, tarifas) y son "
       "potenciales técnicos: no descuentan costos de recolección, transporte ni equipos.")

# =============================================================== 2. qué cultivos
por_cultivo["% sup"] = 100 * por_cultivo[SUP] / sup
por_cultivo["% bio"] = 100 * por_cultivo[COL_BIOMASA] / bio
por_cultivo["t/ha"] = por_cultivo[COL_BIOMASA] / por_cultivo[SUP]
promedio_tha = bio / sup
top = por_cultivo.iloc[0]
relevantes = por_cultivo[por_cultivo["% bio"] >= 3].sort_values("t/ha", ascending=False)
destacado = relevantes.iloc[0] if len(relevantes) else top
est.seccion(
    "¿Qué cultivos aportan la biomasa?",
    f"{top['Cultivo']} aporta el {est.pct(top['% bio'])} de la biomasa con el "
    f"{est.pct(top['% sup'])} de la superficie"
    + (f"; el {destacado['Cultivo'].lower()} es el que más rastrojo deja por hectárea "
       f"({est.numero(destacado['t/ha'], 1)} t)." if destacado["Cultivo"] != top["Cultivo"]
       else "."),
)
pc = por_cultivo.assign(grupo=por_cultivo["Cultivo"].map(_plegado))
barras = (pc.groupby("grupo", as_index=False)[[COL_BIOMASA]].sum()
          .assign(pct=lambda d: 100 * d[COL_BIOMASA] / bio,
                  es_otros=lambda d: d["grupo"] == est.OTROS)
          .sort_values(["es_otros", COL_BIOMASA], ascending=[True, False])
          .iloc[::-1])  # Plotly dibuja de abajo hacia arriba: el mayor arriba, «Otros» al pie
izq, der = st.columns([1.05, 1])
with izq:
    fig = go.Figure(go.Bar(
        x=barras[COL_BIOMASA], y=barras["grupo"], orientation="h",
        marker={"color": [_color(c) for c in barras["grupo"]], "line": {"width": 0}},
        text=[f"{est.toneladas(v)} · {est.pct(p)}"
              for v, p in zip(barras[COL_BIOMASA], barras["pct"], strict=True)],
        textposition="outside", cliponaxis=False, textfont={"color": est.TINTA_2},
        hovertemplate="%{y}: %{x:,.0f} t MS<extra></extra>",
    ))
    fig.update_layout(title="Biomasa residual por cultivo", height=360, showlegend=False,
                      xaxis={"title": "t de materia seca", "showgrid": True,
                             "range": [0, barras[COL_BIOMASA].max() * 1.4]},
                      yaxis={"showgrid": False}, margin={"r": 30})
    est.grafico(fig)
with der:
    d = pc[pc["Cultivo"].isin(visibles)].sort_values("% bio")
    fig = go.Figure()
    for _, r in d.iterrows():
        fig.add_trace(go.Scatter(x=[r["% sup"], r["% bio"]], y=[r["Cultivo"]] * 2, mode="lines",
                                 line={"color": est.GRILLA, "width": 4}, hoverinfo="skip",
                                 showlegend=False))
    fig.add_trace(go.Scatter(
        x=d["% sup"], y=d["Cultivo"], mode="markers", name="% de la superficie",
        marker={"size": 11, "color": est.GRIS, "line": {"color": "white", "width": 2}},
        hovertemplate="%{y}: %{x:.1f} % de la superficie<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=d["% bio"], y=d["Cultivo"], mode="markers", name="% de la biomasa",
        marker={"size": 13, "color": [_color(c) for c in d["Cultivo"]],
                "line": {"color": "white", "width": 2}}, showlegend=False,
        hovertemplate="%{y}: %{x:.1f} % de la biomasa<extra></extra>"))
    # Leyenda neutra: el color del punto es el del cultivo, no una serie.
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers",
                             name="% de la biomasa (color del cultivo)",
                             marker={"size": 12, "color": est.TINTA_2}))
    fig.update_layout(title="Peso en la superficie (gris) y en la biomasa (color)", height=360,
                      xaxis={"title": "% del total provincial", "showgrid": True,
                             "ticksuffix": " %", "rangemode": "tozero"},
                      yaxis={"showgrid": False}, legend={"y": -0.28})
    est.grafico(fig)
est.nota(f"Cómo leerlo: si el punto de color queda a la derecha del gris, el cultivo deja más "
       f"rastrojo por hectárea que el promedio de la provincia "
       f"({est.numero(promedio_tha, 1)} t MS/ha). La energía y el dinero siguen a la biomasa: "
       f"salen de la misma materia seca, valuada con la tarifa de cada distribuidora.")
with st.expander("Ver la tabla por cultivo (superficie, producción, biomasa, energía y dinero)"):
    st.dataframe(
        por_cultivo.assign(gwh=por_cultivo[COL_KWH] / 1e6, mill=por_cultivo[COL_BENEFICIO] / 1e6)
        [["Cultivo", SUP, PROD, COL_BIOMASA, "t/ha", "% bio", "gwh", "mill"]],
        hide_index=True, use_container_width=True,
        column_config={
            SUP: st.column_config.NumberColumn("Superficie (ha)", format="localized"),
            PROD: st.column_config.NumberColumn("Producción (t)", format="localized"),
            COL_BIOMASA: st.column_config.NumberColumn("Biomasa (t MS)", format="localized"),
            "t/ha": st.column_config.NumberColumn("Rastrojo (t MS/ha)", format="%.2f"),
            "% bio": st.column_config.ProgressColumn("% de la biomasa", format="%.1f %%",
                                                     min_value=0, max_value=100),
            "gwh": st.column_config.NumberColumn("Energía (GWh)", format="%.1f"),
            "mill": st.column_config.NumberColumn("Dinero (millones de $)", format="localized"),
        },
    )

# =============================================================== 3. dónde
geo_todos = load_geojson_departments()
clave_prov = norm_key(provincia)
geo = {"type": "FeatureCollection",
       "features": [f for f in geo_todos["features"] if f["id"].split("|")[0] == clave_prov]}
seccion_donde = st.container()
c1, c2 = st.columns([1.2, 1])
metrica = c1.segmented_control("Métrica", list(METRICAS), default="Biomasa residual",
                               key="prov_metrica") or "Biomasa residual"
cultivo_mapa = c2.selectbox("Cultivo", ["Todos", *orden_cultivos], key="prov_cultivo_mapa")
col, unidad, divisor = METRICAS[metrica]
sel = datos if cultivo_mapa == "Todos" else datos[datos["Cultivo"] == cultivo_mapa]
por_depto = (sel.groupby(["Departamento", "_geo_dept"], as_index=False)[col].sum()
             .sort_values(col, ascending=False, ignore_index=True))
por_depto = por_depto[por_depto[col] > 0]
total_m = por_depto[col].sum()
por_depto["pct"] = 100 * por_depto[col] / total_m if total_m else 0.0
por_depto["acum"] = por_depto["pct"].cumsum()
que = "todos los cultivos" if cultivo_mapa == "Todos" else cultivo_mapa.lower()
with seccion_donde:
    if len(por_depto):
        n_mitad = int((por_depto["acum"] - por_depto["pct"] < 50).sum())
        primero = por_depto.iloc[0]
        est.seccion(
            "¿Dónde se concentra?",
            f"{n_mitad} de {len(por_depto)} departamentos alcanzan la mitad de la "
            f"{metrica.lower()} ({que}); {primero['Departamento']} encabeza con el "
            f"{est.pct(primero['pct'])}.",
        )
    else:
        est.seccion("¿Dónde se concentra?", f"Sin {metrica.lower()} para {que}.")

if not geo["features"]:
    st.info("No hay polígonos de departamentos para esta provincia.")
elif len(por_depto):
    mapa, ranking = st.columns([1.1, 1])
    with mapa:
        fig = choropleth(por_depto.assign(_v=por_depto[col] / divisor), geo, "departamento",
                         "_geo_dept", "_v", unidad, "Departamento",
                         f"{metrica} por departamento", value_format=",.1f")
        fig.update_traces(colorscale=est.SECUENCIAL, selector={"name": unidad})
        fig.update_geos(fitbounds="geojson", projection_type="mercator", visible=False)
        fig.update_layout(height=540)
        est.grafico(fig)
    with ranking:
        top_d = por_depto.head(12).iloc[::-1]
        en_mitad = (top_d["acum"] - top_d["pct"]) < 50
        fig = go.Figure(go.Bar(
            x=top_d[col] / divisor, y=top_d["Departamento"], orientation="h",
            marker={"color": [est.ACENTO if m else est.GRIS for m in en_mitad]},
            text=[est.pct(p, 1) for p in top_d["pct"]], textposition="outside", cliponaxis=False,
            textfont={"color": est.TINTA_2},
            hovertemplate="%{y}: %{x:,.1f} " + unidad + "<extra></extra>",
        ))
        fig.update_layout(title=f"Departamentos con más {metrica.lower()}", height=540,
                          showlegend=False, margin={"r": 40},
                          xaxis={"title": unidad, "showgrid": True,
                                 "range": [0, (top_d[col] / divisor).max() * 1.2]},
                          yaxis={"showgrid": False})
        est.grafico(fig)
    est.nota("En azul, los departamentos que alcanzan juntos la mitad del total; en gris, el "
             "resto. "
           "El porcentaje es la participación de cada departamento en la provincia.")

    # Cultivo dominante: un color por cultivo (hasta 3; el resto, «Otros»).
    dep_cult = (datos.groupby(["Departamento", "_geo_dept", "Cultivo"], as_index=False)[SUP]
                .sum())
    dep_cult["pct"] = 100 * dep_cult[SUP] / dep_cult.groupby("_geo_dept")[SUP].transform("sum")
    dominante = dep_cult.sort_values(SUP, ascending=False).drop_duplicates("_geo_dept")
    conteo = dominante["Cultivo"].value_counts()
    tres = conteo.index[:3].tolist()
    dominante["grupo"] = dominante["Cultivo"].where(dominante["Cultivo"].isin(tres), est.OTROS)
    dominante["hover"] = (dominante["Departamento"] + "<br>" + dominante["Cultivo"] + ": "
                          + dominante["pct"].round().astype(int).astype(str)
                          + " % de la superficie")
    texto, mapa_dom = st.columns([0.8, 1.2])
    with texto:
        est.seccion("¿Qué se siembra en cada departamento?",
                  f"{conteo.index[0]} es el cultivo con más superficie en {conteo.iloc[0]} de "
                  f"{len(dominante)} departamentos.")
        otros_txt = [f"{c.lower()} en {n}" for c, n in conteo.iloc[1:4].items()]
        est.nota(("Le siguen " + ", ".join(otros_txt) + ". " if otros_txt else "")
               + "Pasá el cursor por un departamento para ver qué parte de su superficie "
               "ocupa el cultivo principal.")
    with mapa_dom:
        colores_dom = {c: _color(c) for c in tres} | {est.OTROS: est.GRIS}
        fig = categorical_choropleth(dominante, geo, "departamento", "_geo_dept", "grupo",
                                     colores_dom, "Departamento",
                                     "Cultivo con más superficie por departamento",
                                     hover_text_col="hover")
        fig.update_geos(fitbounds="geojson", projection_type="mercator", visible=False)
        fig.update_layout(height=480, legend={"title": {"text": ""}, "orientation": "h",
                                              "y": -0.05})
        est.grafico(fig)
    ids = {f["id"] for f in geo["features"]}
    sin_poligono = sorted(set(datos.loc[~datos["_geo_dept"].isin(ids), "Departamento"]))
    if sin_poligono:
        est.nota("Sin polígono en el mapa (GADM 4.1), no aparecen en los mapas: "
               + ", ".join(sin_poligono) + ".")

# =============================================================== 4. evolución
hist = historico[historico["Provincia"] == provincia].assign(
    grupo=lambda d: d["Cultivo"].map(_plegado))
serie = hist.groupby(["Campaña", "grupo"], as_index=False)[COL_BIOMASA].sum()
orden_c = sorted(serie["Campaña"].unique(), key=campaign_sort_key)[-20:]
serie = serie[serie["Campaña"].isin(orden_c)]
tot = serie.groupby("Campaña")[COL_BIOMASA].sum().reindex(orden_c).fillna(0)
ult5, prev5 = tot.iloc[-6:-1].mean(), tot.iloc[-11:-6].mean()  # sin la campaña en curso
cambio = 100 * (ult5 / prev5 - 1) if prev5 else np.nan
maximo = tot.iloc[:-1].idxmax() if len(tot) > 1 else tot.idxmax()  # sin la campaña en curso
est.seccion(
    "¿Cómo evolucionó?",
    (f"En las últimas cinco campañas completas promedió {est.toneladas(ult5)} por año, un "
     f"{est.pct(abs(cambio))} {'más' if cambio >= 0 else 'menos'} que en las cinco anteriores; "
     f"el máximo fue en {maximo}." if np.isfinite(cambio)
     else f"El máximo de la serie fue en {maximo}."),
)
fig = go.Figure()
for c in [*[v for v in visibles if v in set(serie["grupo"])], est.OTROS]:
    d = serie[serie["grupo"] == c].set_index("Campaña").reindex(orden_c).fillna(0)
    if d[COL_BIOMASA].sum() <= 0:
        continue
    fig.add_trace(go.Bar(
        x=orden_c, y=d[COL_BIOMASA] / 1e6, name=c,
        marker={"color": _color(c), "line": {"color": est.SUPERFICIE, "width": 1}},
        hovertemplate=f"{c} · %{{x}}: %{{y:.2f}} Mt<extra></extra>"))
ref = [c for c in orden_c if c in campanas_ref]
if ref:
    fig.add_vrect(x0=ref[0], x1=ref[-1], fillcolor=est.ACENTO, opacity=0.07, line_width=0,
                  layer="below")
    fig.add_annotation(x=ref[len(ref) // 2], y=1.03, yref="paper", showarrow=False,
                       text="campaña elegida" if modo == "Una campaña" else "período promediado",
                       font={"color": est.TINTA_2, "size": 11})
fig.update_layout(barmode="stack", height=420, title="Biomasa residual por campaña y cultivo",
                  yaxis={"title": "millones de t MS"}, xaxis={"tickangle": -45},
                  legend={"y": -0.32, "traceorder": "normal"}, bargap=0.25)
est.grafico(fig)
est.nota("La última campaña puede estar incompleta: el MAGyP publica los departamentos a medida "
       "que cierran la cosecha. Las caídas marcadas suelen coincidir con sequías (2022/23).")

# =============================================================== 5. INTA
est.seccion("¿Dónde están los lotes?",
          "La ubicación de cada cultivo según las imágenes satelitales de INTA (campaña "
          "2022/23), con los mismos colores que el resto de la página.")
if not mnc.rasterio_disponible():
    st.info("Falta `rasterio` para dibujar el mapa de INTA: `pip install -e '.[dashboard]'`.")
elif not mnc.almacen_disponible():
    st.info("Falta el almacén del Mapa Nacional de Cultivos: correr "
            "`python scripts/mnc_preparar.py` (o `make mnc`).")
else:
    elegidos = st.multiselect(
        "Cultivos a mostrar", orden_cultivos, default=visibles, key="prov_cultivos_inta",
        help="Por defecto, los cultivos con más biomasa de la provincia. INTA agrupa trigo, "
             "cebada, avena y centeno en «Cereales de invierno».",
    )
    pedidos = {norm_key(c) for c in elegidos}
    paneles, sin_clase = mnc.seleccionar(mnc.leer_catalogo(), pedidos)
    if sin_clase:
        est.nota("Sin ubicación en el mapa de INTA (INTA no los clasifica): "
               + ", ".join(sorted(c for c in elegidos if norm_key(c) in sin_clase)) + ".")
    if not paneles:
        st.info("Ninguno de los cultivos elegidos tiene clase en el mapa de INTA.")
    else:
        colores_inta = tuple(sorted((norm_key(c), _color(c)) for c in elegidos))
        png = _imagen_inta(provincia, tuple(sorted(pedidos)), colores_inta,
                           mnc.SUP_DEPTO.stat().st_mtime)
        if png is None:
            st.info("No se pudo ubicar la provincia en los límites de GADM.")
        else:
            st.image(png, use_container_width=True)
            st.download_button("Descargar imagen (PNG)", png,
                               file_name=f"cultivos_inta_{clave_prov}.png", mime="image/png")
            est.nota("Gris: el resto del área agrícola y el barbecho. Cuanto más intenso el "
                   "color, mayor la parte de cada celda (~480 m) ocupada por el cultivo. INTA "
                   "clasifica píxeles de 30 m; en 2022/23 su error fue mayor por la sequía.")

# =============================================================== datos
with st.expander("Datos de la página (departamento × cultivo) y descarga"):
    tabla = (datos.groupby(["Departamento", "Cultivo"], as_index=False)
             [[SUP, PROD, COL_BIOMASA, COL_KWH, COL_BENEFICIO]].sum()
             .sort_values(COL_BIOMASA, ascending=False))
    st.dataframe(tabla, hide_index=True, use_container_width=True,
                 column_config={c: st.column_config.NumberColumn(format="localized")
                                for c in [SUP, PROD, COL_BIOMASA, COL_KWH, COL_BENEFICIO]})
    st.download_button("Descargar CSV", tabla.to_csv(index=False).encode("utf-8"),
                       file_name=f"provincia_{clave_prov}.csv", mime="text/csv")
