"""Página Energía: cuánta electricidad saldría del rastrojo con gasificadores PP30.

Responde: cuánta energía y a qué escala (titular), cómo se calcula (cadena de
la biomasa a los equipos), en qué provincias y con qué cultivos, y en qué
departamentos alcanzaría el rastrojo para instalar equipos.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import estilo as est
from dashboard.charts import choropleth
from dashboard.data_loader import (
    COL_BIOMASA,
    COL_EQUIPOS,
    COL_KWH,
    COL_KWH_AUTO,
    COL_KWH_INY,
    COL_RECUPERABLE,
    SERIE_1,
    SERIE_2,
    get_supuestos,
    load_geojson_departments,
    load_geojson_provinces,
    load_potencial,
    load_tarifas,
    norm_key,
    stop_missing_potencial,
)

MAX_CULTIVOS = 6

df_todo = load_potencial()
if df_todo is None or df_todo.empty:
    stop_missing_potencial()
df_todo = est.con_tildes(df_todo)
periodo = (str(df_todo["periodo_referencia"].dropna().iloc[0]).split(" (")[0]
           if "periodo_referencia" in df_todo else "período de referencia")

# =============================================================== filtros
st.title("Energía")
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
if df.empty or df[COL_KWH].sum() <= 0:
    st.warning("Sin datos para los filtros elegidos.")
    st.stop()
donde = "del país" if not sel_prov else "de " + ", ".join(sel_prov)

sup = get_supuestos()
bio, recup, kwh = df[COL_BIOMASA].sum(), df[COL_RECUPERABLE].sum(), df[COL_KWH].sum()
auto, iny, equipos = df[COL_KWH_AUTO].sum(), df[COL_KWH_INY].sum(), df[COL_EQUIPOS].sum()
cfg, _ = load_tarifas()
pp30 = (cfg or {}).get("parametros_pp30", {})
disponibilidad = pp30.get("disponibilidad", 0.8)
potencia = pp30.get("potencia_nominal_kw", 22.0)

# =============================================================== titular
est.titular(
    f"Con el rastrojo {donde} se podrían generar {est.energia(kwh)} por año: "
    f"~{est.pct(100 * kwh / 1e9 / est.DEMANDA_ELECTRICA_TWH)} de la demanda eléctrica "
    f"del país.",
    f"Harían falta <b>{est.numero(equipos)} gasificadores PP30</b> funcionando todo el año. "
    f"Con un autoconsumo del {est.pct(100 * sup.autoconsumo)}, {est.energia(auto)} se usarían "
    f"en los propios establecimientos y {est.energia(iny)} se venderían a la red. Promedio "
    f"anual {periodo}.",
)

# Cadena de cálculo, con los supuestos vigentes.
est.cadena([
    ("Rastrojo (materia seca)", est.toneladas(bio), "lo que queda tras la cosecha"),
    ("Se retira", est.pct(100 * sup.fraccion_recuperable),
     "el resto protege el suelo"),
    ("Residuo recuperable", est.toneladas(recup), "entra al gasificador"),
    ("Consumo del PP30", f"{est.numero(sup.consumo_especifico, 1)} kg/kWh",
     "materia seca por kWh"),
    ("Energía", est.energia(kwh), "por año"),
    ("Equipos PP30", est.numero(equipos),
     f"{est.numero(potencia)} kW al {est.pct(100 * disponibilidad)} del año"),
])
est.nota("La fracción que se retira y el consumo del PP30 son supuestos: se cambian en la barra "
         "lateral y la cadena se recalcula. Es un potencial técnico: no descuenta recolección, "
         "transporte ni la logística de abastecer cada equipo.")

# =============================================================== 1. provincias
por_prov = (df.groupby(["Provincia", "_prov_key"], as_index=False)
            [[COL_KWH, COL_KWH_AUTO, COL_KWH_INY, COL_EQUIPOS]].sum())
mitad = est.mitad(por_prov[COL_KWH], por_prov["Provincia"])
pct_mitad = 100 * por_prov.set_index("Provincia").loc[mitad, COL_KWH].sum() / kwh if mitad else 0
nombres = ", ".join(mitad[:-1]) + " y " + mitad[-1] if len(mitad) > 1 else "".join(mitad)
est.seccion(
    "¿Dónde se generaría?",
    f"{nombres} reúnen el {est.pct(pct_mitad)} de la energía." if mitad
    else "Sin energía con estos filtros.",
)
izq, der = st.columns([1.1, 1])
with izq:
    top = por_prov.nlargest(12, COL_KWH).iloc[::-1]
    fig = go.Figure()
    for col_, nombre, color in ((COL_KWH_AUTO, "Autoconsumo", SERIE_1),
                                (COL_KWH_INY, "Venta a la red", SERIE_2)):
        fig.add_trace(go.Bar(
            x=top[col_] / 1e6, y=top["Provincia"], orientation="h", name=nombre,
            marker={"color": color, "line": {"color": est.SUPERFICIE, "width": 1}},
            hovertemplate=f"%{{y}} · {nombre}: %{{x:,.0f}} GWh<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=top[COL_KWH] / 1e6, y=top["Provincia"], mode="text", showlegend=False,
        text=[est.pct(100 * v / kwh, 1) for v in top[COL_KWH]], textposition="middle right",
        textfont={"color": est.TINTA_2}, hoverinfo="skip"))
    fig.update_layout(barmode="stack", height=480, title="Energía por provincia y destino",
                      xaxis={"title": "GWh/año", "showgrid": True,
                             "range": [0, top[COL_KWH].max() / 1e6 * 1.2]},
                      yaxis={"showgrid": False}, legend={"traceorder": "normal", "y": -0.15})
    est.grafico(fig)
with der:
    fig = choropleth(por_prov.assign(_v=por_prov[COL_KWH] / 1e6), load_geojson_provinces(),
                     "provincia", "_prov_key", "_v", "GWh/año", "Provincia",
                     "Energía generable por provincia", value_format=",.0f")
    est.encuadre_agricola(fig, 480)
    est.grafico(fig)
est.nota("Azul: energía que usaría el propio establecimiento (ahorra la tarifa de compra). "
         "Naranja: excedente que se vende a la red. El porcentaje es la participación en el "
         "total de la vista.")

# =============================================================== 2. cultivos
por_cult = (df.groupby("Cultivo", as_index=False)[COL_KWH].sum()
            .sort_values(COL_KWH, ascending=False, ignore_index=True))
visibles = por_cult["Cultivo"].head(MAX_CULTIVOS).tolist()
colores = est.colores_cultivos(visibles + [est.OTROS], clave=norm_key)
g = (por_cult.assign(grupo=por_cult["Cultivo"].where(por_cult["Cultivo"].isin(visibles),
                                                     est.OTROS))
     .groupby("grupo", as_index=False)[COL_KWH].sum())
primero = por_cult.iloc[0]
est.seccion(
    "¿Con qué rastrojo?",
    f"El rastrojo de {primero['Cultivo'].lower()} daría el "
    f"{est.pct(100 * primero[COL_KWH] / kwh)} de la energía.",
)
izq, der = st.columns([1, 1])
with izq:
    est.grafico(est.ranking(g["grupo"], g[COL_KWH] / 1e6, "Energía por cultivo", "GWh/año",
                            textos=[est.pct(100 * v / kwh) for v in g[COL_KWH]],
                            colores=colores, alto=380, formato=",.0f"))
with der:
    tha = (df[df["Cultivo"].isin(visibles)].groupby("Cultivo")[[COL_BIOMASA, "Superficie (Ha)"]]
           .sum().query("`Superficie (Ha)` > 0"))
    tha = (tha[COL_BIOMASA] / tha["Superficie (Ha)"]).sort_values(ascending=False)
    texto = ""
    if len(tha) >= 2:
        texto = (f"Por hectárea, el {tha.index[0].lower()} es el que más rastrojo deja "
                 f"({est.numero(tha.iloc[0], 1)} t MS/ha) y el {tha.index[-1].lower()} el que "
                 f"menos ({est.numero(tha.iloc[-1], 1)} t MS/ha): el aporte de cada cultivo "
                 "depende de eso y de cuánta superficie ocupa. ")
    est.nota("<br>" + texto + "Todos los rastrojos se valúan igual: un kWh por cada "
             f"{est.numero(sup.consumo_especifico, 1)} kg de materia seca, sin distinguir poder "
             "calorífico ni costo de acondicionamiento por cultivo.")

# =============================================================== 3. departamentos
por_dep = (df.groupby(["Provincia", "Departamento", "_geo_dept"], as_index=False)
           [[COL_KWH, COL_EQUIPOS]].sum())
por_dep = por_dep[por_dep[COL_KWH] > 0].sort_values(COL_EQUIPOS, ascending=False,
                                                     ignore_index=True)
por_dep["nombre"] = por_dep["Departamento"] + " (" + por_dep["Provincia"] + ")"
n100 = int((por_dep[COL_EQUIPOS] >= 100).sum())
n1 = int((por_dep[COL_EQUIPOS] >= 1).sum())
est.seccion(
    "¿Dónde alcanzaría para instalar equipos?",
    f"{n1} departamentos tienen rastrojo para al menos un PP30 todo el año; {n100} alcanzarían "
    f"para 100 o más.",
)
mapa, rank = st.columns([1, 1.05])
with mapa:
    fig = choropleth(por_dep.assign(_v=por_dep[COL_EQUIPOS]), load_geojson_departments(),
                     "departamento", "_geo_dept", "_v", "equipos PP30", "nombre",
                     "Equipos PP30 que sostendría cada departamento", value_format=",.0f")
    est.encuadre_agricola(fig, 600)
    est.grafico(fig)
with rank:
    top = por_dep.head(15)
    est.grafico(est.ranking(top["nombre"], top[COL_EQUIPOS], "Los 15 departamentos con más "
                            "equipos posibles", "equipos PP30",
                            textos=[est.energia(v) for v in top[COL_KWH]], alto=600,
                            formato=",.0f"))
t_por_equipo = potencia * 8760 * disponibilidad * sup.consumo_especifico / 1000
est.nota(f"Un PP30 de {est.numero(potencia)} kW consume unas {est.numero(t_por_equipo)} t de "
         "materia seca por año: el departamento es la escala a la que se resuelve si hay "
         "rastrojo a una distancia razonable. Gris: sin datos con estos filtros o sin polígono "
         "en el mapa.")

# =============================================================== método y datos
with st.expander("Parámetros y método de cálculo"):
    params = pd.DataFrame([
        ("Consumo específico", pp30.get("consumo_especifico_seco_kg_kwh"),
         "kg de materia seca por kWh (ficha de All Power Labs)"),
        ("Humedad operativa", pp30.get("humedad_pct_default"), "%"),
        ("Potencia de referencia", potencia, "kW (PP30 a 50 Hz, conectado a red)"),
        ("Disponibilidad", disponibilidad, "fracción del año"),
        ("Fracción de autoconsumo", pp30.get("factor_autoconsumo_default"), "el resto se inyecta"),
        ("Fracción recuperable", pp30.get("fraccion_recuperable_default"), "del residuo"),
    ], columns=["Parámetro", "Valor del ETL", "Unidad"])
    st.dataframe(params, hide_index=True, use_container_width=True)
    st.markdown(
        """
- **Residuo recuperable** = residuo (t de materia seca) × fracción recuperable.
- **Energía** = residuo recuperable (kg de materia seca) ÷ consumo específico.
- **Masa alimentada** = residuo recuperable ÷ (1 − humedad): lo que entra a la tolva.
- **Equipos PP30 equivalentes** = energía ÷ (22 kW × 8760 h × disponibilidad).

Los supuestos de la barra lateral permiten simular otros valores.
Detalle en `docs/02_metodologia/metodologia.md`.
"""
    )
with st.expander("Tabla por provincia y descarga"):
    t = (df.groupby("Provincia", as_index=False)
         [[COL_RECUPERABLE, COL_KWH, COL_KWH_AUTO, COL_KWH_INY, COL_EQUIPOS]].sum()
         .sort_values(COL_KWH, ascending=False))
    for c in (COL_KWH, COL_KWH_AUTO, COL_KWH_INY):
        t[c] = t[c] / 1e6
    st.dataframe(t, hide_index=True, use_container_width=True, column_config={
        COL_RECUPERABLE: st.column_config.NumberColumn("Residuo recuperable (t MS/año)",
                                                       format="localized"),
        COL_KWH: st.column_config.NumberColumn("Energía (GWh/año)", format="%.1f"),
        COL_KWH_AUTO: st.column_config.NumberColumn("Autoconsumo (GWh/año)", format="%.1f"),
        COL_KWH_INY: st.column_config.NumberColumn("Venta a la red (GWh/año)", format="%.1f"),
        COL_EQUIPOS: st.column_config.NumberColumn("Equipos PP30", format="localized"),
    })
    st.download_button("Descargar CSV", t.to_csv(index=False).encode("utf-8"),
                       file_name="energia_por_provincia.csv", mime="text/csv")
