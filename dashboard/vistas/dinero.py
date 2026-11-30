"""Página Dinero: cuánto valdría la electricidad del rastrojo.

Responde: cuánto valdría y cómo se compone (ahorro en la factura + venta a la
red), en qué provincias y departamentos, por qué el mismo kWh vale distinto
según la distribuidora y cómo cambiaron las tarifas.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import estilo as est
from dashboard.charts import choropleth
from dashboard.data_loader import (
    COL_AHORRO,
    COL_BENEFICIO,
    COL_CREDITO,
    COL_KWH,
    COL_KWH_INY,
    SERIE_1,
    SERIE_2,
    load_geojson_departments,
    load_geojson_provinces,
    load_potencial,
    load_tarifas,
    load_tarifas_historial,
    stop_missing_potencial,
    tarifas_table,
)

df_todo = load_potencial()
if df_todo is None or df_todo.empty:
    stop_missing_potencial()
df_todo = est.con_tildes(df_todo)
periodo = (str(df_todo["periodo_referencia"].dropna().iloc[0]).split(" (")[0]
           if "periodo_referencia" in df_todo else "período de referencia")

# =============================================================== filtros
st.title("Dinero")
f1, f2 = st.columns(2)
sel_prov = f1.multiselect("Provincias", sorted(df_todo["Provincia"].unique()),
                          placeholder="Todo el país")
sel_cult = f2.multiselect("Cultivos", sorted(df_todo["Cultivo"].unique()),
                          placeholder="Todos los cultivos")
df = df_todo
if sel_prov:
    df = df[df["Provincia"].isin(sel_prov)]
if sel_cult:
    df = df[df["Cultivo"].isin(sel_cult)]
if df.empty:
    st.warning("Sin datos para los filtros elegidos.")
    st.stop()
donde = "del país" if not sel_prov else "de " + ", ".join(sel_prov)

dinero, ahorro, venta = df[COL_BENEFICIO].sum(), df[COL_AHORRO].sum(), df[COL_CREDITO].sum()
kwh = df[COL_KWH].sum()
con_tarifa = df["tarifa_compra_kwh"].notna()
kwh_con_tarifa = df.loc[con_tarifa, COL_KWH].sum()
sin_tarifa = sorted(set(df.loc[~con_tarifa, "Provincia"]) - set(df.loc[con_tarifa, "Provincia"]))
iny_est = df.loc[df["tarifa_inyeccion_estimada"].fillna(False).astype(bool), COL_KWH_INY].sum()
iny_tot = df[COL_KWH_INY].sum()
precio = dinero / kwh_con_tarifa if kwh_con_tarifa else float("nan")

# =============================================================== titular
avisos = []
if sin_tarifa:
    avisos.append(f"{', '.join(sin_tarifa)} no suma{'n' if len(sin_tarifa) > 1 else ''} dinero: "
                  "su distribuidora no publica la tarifa.")
if iny_tot and iny_est:
    avisos.append(f"El {est.pct(100 * iny_est / iny_tot)} de la energía vendida usa un precio de "
                  "inyección estimado.")
est.titular(
    f"La electricidad del rastrojo {donde} valdría {est.pesos(dinero)} por año.",
    f"{est.pesos(ahorro)} de ahorro en la factura de los establecimientos y "
    f"{est.pesos(venta)} por la venta del excedente a la red, a "
    f"{est.numero(precio, 1)} $/kWh en promedio (tarifas vigentes, promedio anual {periodo}). "
    + " ".join(avisos),
)
est.tarjetas([
    est.tarjeta("Dinero total", est.pesos(dinero), "beneficio bruto por año"),
    est.tarjeta("Ahorro en la factura", est.pesos(ahorro),
                f"{est.pct(100 * ahorro / dinero) if dinero else '—'} del total", SERIE_1),
    est.tarjeta("Venta a la red", est.pesos(venta),
                f"{est.pct(100 * venta / dinero) if dinero else '—'} del total", SERIE_2),
    est.tarjeta("Energía con tarifa", est.pct(100 * kwh_con_tarifa / kwh) if kwh else "—",
                "del total que se puede valuar"),
])
est.nota("Beneficio <b>bruto</b>: no descuenta la inversión en equipos, la operación ni la "
         "recolección y el flete del rastrojo. Tarifas sin impuestos, en pesos del último "
         "cuadro tarifario. El reparto entre ahorro y venta depende del autoconsumo elegido en la "
         "barra lateral.")

# =============================================================== 1. provincias
por_prov = (df.groupby(["Provincia", "_prov_key"], as_index=False)
            [[COL_BENEFICIO, COL_AHORRO, COL_CREDITO]].sum())
por_prov = por_prov[por_prov[COL_BENEFICIO] > 0]
mitad = est.mitad(por_prov[COL_BENEFICIO], por_prov["Provincia"])
pct_mitad = (100 * por_prov.set_index("Provincia").loc[mitad, COL_BENEFICIO].sum() / dinero
             if mitad else 0)
nombres = ", ".join(mitad[:-1]) + " y " + mitad[-1] if len(mitad) > 1 else "".join(mitad)
est.seccion(
    "¿Dónde vale más?",
    f"{nombres} reúnen el {est.pct(pct_mitad)} del dinero." if mitad
    else "Sin dinero con estos filtros (sin tarifa disponible).",
)
if len(por_prov):
    izq, der = st.columns([1.1, 1])
    with izq:
        top = por_prov.nlargest(12, COL_BENEFICIO).iloc[::-1]
        fig = go.Figure()
        for col_, nombre, color in ((COL_AHORRO, "Ahorro en la factura", SERIE_1),
                                    (COL_CREDITO, "Venta a la red", SERIE_2)):
            fig.add_trace(go.Bar(
                x=top[col_] / 1e9, y=top["Provincia"], orientation="h", name=nombre,
                marker={"color": color, "line": {"color": est.SUPERFICIE, "width": 1}},
                hovertemplate=f"%{{y}} · {nombre}: $ %{{x:,.1f}} mil millones<extra></extra>"))
        fig.add_trace(go.Scatter(
            x=top[COL_BENEFICIO] / 1e9, y=top["Provincia"], mode="text", showlegend=False,
            text=[est.pct(100 * v / dinero, 1) for v in top[COL_BENEFICIO]],
            textposition="middle right", textfont={"color": est.TINTA_2}, hoverinfo="skip"))
        fig.update_layout(barmode="stack", height=480, title="Dinero por provincia y origen",
                          xaxis={"title": "miles de millones de $ por año", "showgrid": True,
                                 "range": [0, top[COL_BENEFICIO].max() / 1e9 * 1.2]},
                          yaxis={"showgrid": False},
                          legend={"traceorder": "normal", "y": -0.15})
        est.grafico(fig)
    with der:
        fig = choropleth(por_prov.assign(_v=por_prov[COL_BENEFICIO] / 1e9),
                         load_geojson_provinces(), "provincia", "_prov_key", "_v",
                         "miles de millones de $", "Provincia", "Dinero por provincia",
                         value_format=",.1f")
        est.encuadre_agricola(fig, 480)
        est.grafico(fig)
    est.nota("Azul: lo que se ahorra al no comprar esa energía a la distribuidora. Naranja: lo "
             "que se cobra por el excedente inyectado (Ley 27.424). Gris en el mapa: provincia "
             "sin cultivos relevados o sin tarifa.")

# =============================================================== 2. tarifas
cfg, ruta_tarifas = load_tarifas()
if cfg is not None:
    tabla = tarifas_table(cfg).dropna(subset=["Compra ($/kWh)"])
    tabla = tabla[tabla["Compra ($/kWh)"] > 0]
    if len(tabla) >= 2:
        alta = tabla.loc[tabla["Compra ($/kWh)"].idxmax()]
        baja = tabla.loc[tabla["Compra ($/kWh)"].idxmin()]
        veces = alta["Compra ($/kWh)"] / baja["Compra ($/kWh)"]
        est.seccion(
            "¿Por qué el mismo kWh vale distinto?",
            f"Por la tarifa: comprar un kWh cuesta de $ {est.numero(baja['Compra ($/kWh)'], 0)} "
            f"({baja['Distribuidora']}) a $ {est.numero(alta['Compra ($/kWh)'], 0)} "
            f"({alta['Distribuidora']}), {est.numero(veces, 1)} veces más.",
        )
        izq, der = st.columns([1.15, 1])
        with izq:
            extremos = {alta["Distribuidora"], baja["Distribuidora"]}
            est.grafico(est.ranking(
                tabla["Distribuidora"], tabla["Compra ($/kWh)"],
                "Tarifa de compra por distribuidora", "$/kWh",
                textos=[f"$ {est.numero(v)}" for v in tabla["Compra ($/kWh)"]],
                resaltar=extremos, formato=",.1f"))
        with der:
            ambas = tabla.dropna(subset=["Inyección ($/kWh)"])
            ambas = ambas[ambas["Inyección ($/kWh)"] > 0].sort_values("Compra ($/kWh)")
            fig = go.Figure()
            for _, r in ambas.iterrows():
                fig.add_trace(go.Scatter(
                    x=[r["Inyección ($/kWh)"], r["Compra ($/kWh)"]], y=[r["Distribuidora"]] * 2,
                    mode="lines", line={"color": est.GRILLA, "width": 4}, hoverinfo="skip",
                    showlegend=False))
            fig.add_trace(go.Scatter(
                x=ambas["Compra ($/kWh)"], y=ambas["Distribuidora"], mode="markers",
                name="Compra (ahorro)", marker={"size": 12, "color": SERIE_1,
                                                "line": {"color": "white", "width": 2}},
                hovertemplate="%{y} · compra: $ %{x:,.1f}/kWh<extra></extra>"))
            fig.add_trace(go.Scatter(
                x=ambas["Inyección ($/kWh)"], y=ambas["Distribuidora"], mode="markers",
                name="Inyección (venta)", marker={"size": 12, "color": SERIE_2,
                                                  "line": {"color": "white", "width": 2}},
                hovertemplate="%{y} · inyección: $ %{x:,.1f}/kWh<extra></extra>"))
            fig.update_layout(title="Compra vs. inyección, donde se publican las dos",
                              height=max(300, 30 * len(ambas) + 120),
                              xaxis={"title": "$/kWh", "showgrid": True, "rangemode": "tozero"},
                              yaxis={"showgrid": False}, legend={"y": -0.2})
            est.grafico(fig)
        est.nota("En azul, la distribuidora más cara y la más barata. Vender a la red paga menos "
                 "que lo que cuesta comprar: por eso el autoconsumo rinde más por kWh. Donde la "
                 "inyección no se publica, el ETL la estima con la relación observada en las "
                 "que publican ambas.")

# =============================================================== 3. historial
hist = load_tarifas_historial()
if hist is not None and not hist.empty:
    hist = hist.dropna(subset=["tarifa_compra_kwh"]).copy()
    hist["fecha"] = pd.to_datetime(hist["vigencia"], format="%Y-%m", errors="coerce")
    hist = hist.dropna(subset=["fecha"]).sort_values("fecha")
    cambios = []
    for _, h in hist.groupby("distribuidora"):
        ult = h.iloc[-1]
        antes = h[h["fecha"] <= ult["fecha"] - pd.DateOffset(months=12)]
        if len(antes):
            cambios.append(100 * (ult["tarifa_compra_kwh"] / antes.iloc[-1]["tarifa_compra_kwh"]
                                  - 1))
    mediana = pd.Series(cambios).median() if cambios else float("nan")
    est.seccion(
        "¿Cómo cambiaron las tarifas?",
        (f"En los últimos doce meses la tarifa de compra subió un {est.pct(mediana)} (mediana de "
         f"{len(cambios)} distribuidoras con datos para comparar)." if cambios
         else "Historial de cuadros tarifarios publicados."),
    )
    codes = sorted(hist["distribuidora"].unique())
    por_dist = (df.groupby("distribuidora")[COL_KWH].sum().sort_values(ascending=False)
                if "distribuidora" in df else pd.Series(dtype=float))
    sugeridas = [c for c in por_dist.index if c in codes][:3] or codes[:3]
    sel = st.multiselect("Distribuidoras a resaltar", codes, default=sugeridas,
                         max_selections=4, key="din_dist",
                         help="Por defecto, las de más energía en la vista. Las demás quedan "
                              "en gris como referencia.")
    fig = go.Figure()
    for code in codes:  # contexto en gris
        if code in sel:
            continue
        h = hist[hist["distribuidora"] == code]
        fig.add_trace(go.Scatter(
            x=h["fecha"], y=h["tarifa_compra_kwh"], mode="lines", showlegend=False,
            line={"color": est.GRILLA, "width": 1.5},
            hovertemplate=f"{code} %{{x|%m/%Y}}: $ %{{y:,.1f}}<extra></extra>"))
    for code, color in zip(sel, est.PALETA, strict=False):
        h = hist[hist["distribuidora"] == code]
        fig.add_trace(go.Scatter(
            x=h["fecha"], y=h["tarifa_compra_kwh"], mode="lines+markers", name=code,
            line={"width": 2.5, "color": color}, marker={"size": 7},
            hovertemplate=f"{code} %{{x|%m/%Y}}: $ %{{y:,.1f}}/kWh<extra></extra>"))
        fig.add_annotation(x=h["fecha"].iloc[-1], y=h["tarifa_compra_kwh"].iloc[-1], text=code,
                           showarrow=False, xanchor="left", xshift=6,
                           font={"color": est.TINTA_2, "size": 11})
    fig.update_layout(height=440, title="Tarifa de compra por mes de vigencia",
                      yaxis={"title": "$/kWh"}, xaxis={"title": ""}, legend={"y": -0.15},
                      margin={"r": 60})
    est.grafico(fig)
    est.nota("Un cuadro tarifario por mes (`data/reference/tarifas_historial.csv`). Los saltos "
             "son actualizaciones tarifarias; los meses sin punto no tienen cuadro publicado.")

# =============================================================== 4. departamentos
por_dep = (df.groupby(["Provincia", "Departamento", "_geo_dept"], as_index=False)
           [COL_BENEFICIO].sum())
por_dep = por_dep[por_dep[COL_BENEFICIO] > 0].sort_values(COL_BENEFICIO, ascending=False,
                                                           ignore_index=True)
if len(por_dep):
    por_dep["nombre"] = por_dep["Departamento"] + " (" + por_dep["Provincia"] + ")"
    primero = por_dep.iloc[0]
    est.seccion("¿Y por departamento?",
                f"{primero['nombre']} encabeza con {est.pesos(primero[COL_BENEFICIO])} por año; "
                f"los 20 primeros reúnen el "
                f"{est.pct(100 * por_dep[COL_BENEFICIO].head(20).sum() / dinero)}.")
    mapa, rank = st.columns([1, 1.05])
    with mapa:
        fig = choropleth(por_dep.assign(_v=por_dep[COL_BENEFICIO] / 1e9),
                         load_geojson_departments(), "departamento", "_geo_dept", "_v",
                         "miles de millones de $", "nombre", "Dinero por departamento",
                         value_format=",.2f")
        est.encuadre_agricola(fig, 600)
        est.grafico(fig)
    with rank:
        top = por_dep.head(15)
        est.grafico(est.ranking(top["nombre"], top[COL_BENEFICIO] / 1e9,
                                "Los 15 departamentos con más dinero", "miles de millones de $",
                                textos=[est.pct(100 * v / dinero, 1) for v in top[COL_BENEFICIO]],
                                alto=600, formato=",.2f"))

# =============================================================== datos
if cfg is not None:
    with st.expander("Tabla de tarifas por distribuidora"):
        t = tarifas_table(cfg).sort_values("Compra ($/kWh)", ascending=False,
                                           na_position="last")
        st.dataframe(t, hide_index=True, use_container_width=True, column_config={
            "Compra ($/kWh)": st.column_config.NumberColumn(format="%.2f"),
            "Inyección ($/kWh)": st.column_config.NumberColumn(format="%.2f"),
            "Documento": st.column_config.LinkColumn("Documento"),
        })
        st.caption(f"`{ruta_tarifas.name}`. Compra: medianas o grandes demandas en baja tensión, "
                   "banda horaria «Resto», sin impuestos. Provincias con varias distribuidoras "
                   "usan el promedio (Buenos Aires: EDEN, EDEA, EDES).")
with st.expander("Tabla por provincia y descarga"):
    t = por_prov.drop(columns="_prov_key").sort_values(COL_BENEFICIO, ascending=False)
    st.dataframe(t, hide_index=True, use_container_width=True, column_config={
        COL_BENEFICIO: st.column_config.NumberColumn("Dinero ($/año)", format="localized"),
        COL_AHORRO: st.column_config.NumberColumn("Ahorro ($/año)", format="localized"),
        COL_CREDITO: st.column_config.NumberColumn("Venta a la red ($/año)",
                                                   format="localized"),
    })
    st.download_button("Descargar CSV", t.to_csv(index=False).encode("utf-8"),
                       file_name="dinero_por_provincia.csv", mime="text/csv")
