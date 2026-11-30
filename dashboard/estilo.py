"""Estilo común de los gráficos y piezas de texto del dashboard.

Criterios (storytelling with data):

- **Un color por cultivo, siempre el mismo** en todas las páginas y gráficos,
  incluida la imagen de INTA. Paleta categórica validada para daltonismo
  (8 tonos, orden fijo); un cultivo sin color propio toma el primer tono libre
  de la vista y el resto se agrupa en «Otros» (gris).
- **Énfasis**: lo que importa en el tono de acento, el contexto en gris.
- **Magnitudes** con una escala de un solo tono (azul, claro → oscuro).
- Ejes y grilla en líneas finas y claras; nunca dos ejes Y en un gráfico.
- Cada sección abre con la conclusión en texto (``titular``/``conclusion``).
"""

from __future__ import annotations

import html

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# --- Tinta y superficies (tema claro, .streamlit/config.toml) ---
SUPERFICIE = "#fcfcfb"
TINTA = "#0b0b0b"
TINTA_2 = "#52514e"
TINTA_SUAVE = "#898781"
GRILLA = "#e1e0d9"
EJE = "#c3c2b7"
GRIS = "#c3c2b7"          # contexto / «Otros»
GRIS_OSCURO = "#898781"
ACENTO = "#2a78d6"

# Paleta categórica (orden fijo, validada: ΔE daltonismo ≥ 9 entre vecinos).
PALETA = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300",
          "#6250d6", "#e34948"]
AZUL, NARANJA, AQUA, AMARILLO, MAGENTA, VERDE, VIOLETA, ROJO = PALETA

# Cultivo (clave normalizada del ETL) → color. Los 8 de más superficie del
# país tienen color propio; los colores evocan el cultivo cuando se puede.
COLOR_CULTIVO = {
    "soja": VERDE, "maiz": AZUL, "trigo": NARANJA, "girasol": AMARILLO,
    "cebada": VIOLETA, "poroto": MAGENTA, "algodon": AQUA, "sorgo": ROJO,
}
OTROS = "Otros"

# Escala secuencial (un solo tono) para mapas de magnitud.
SECUENCIAL = [
    [0.0, "#cde2fb"], [0.17, "#9ec5f4"], [0.33, "#6da7ec"], [0.5, "#3987e5"],
    [0.67, "#256abf"], [0.83, "#184f95"], [1.0, "#0d366b"],
]

FUENTE = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def _plantilla() -> go.layout.Template:
    eje = {"gridcolor": GRILLA, "linecolor": EJE, "zerolinecolor": EJE, "tickcolor": EJE,
           "ticks": "", "title": {"font": {"color": TINTA_2, "size": 12}},
           "tickfont": {"color": TINTA_2, "size": 11}, "showline": True, "automargin": True}
    return go.layout.Template(layout={
        "font": {"family": FUENTE, "color": TINTA, "size": 12},
        "separators": ",.",  # coma decimal y punto de miles
        "paper_bgcolor": SUPERFICIE, "plot_bgcolor": SUPERFICIE,
        "colorway": PALETA,
        "title": {"font": {"size": 15, "color": TINTA}, "x": 0, "xanchor": "left"},
        "xaxis": {**eje, "showgrid": False},
        "yaxis": {**eje, "showgrid": True, "showline": False},
        "legend": {"font": {"color": TINTA_2, "size": 11}, "bgcolor": "rgba(0,0,0,0)",
                   "orientation": "h", "y": -0.18, "x": 0},
        "hoverlabel": {"bgcolor": "white", "bordercolor": GRILLA,
                       "font": {"family": FUENTE, "color": TINTA, "size": 12}},
        "margin": {"l": 10, "r": 10, "t": 50, "b": 10},
        "bargap": 0.3,
    })


def aplicar() -> None:
    """Registra la plantilla de Plotly del dashboard como la predeterminada."""
    pio.templates["biomasa"] = _plantilla()
    pio.templates.default = "plotly_white+biomasa"


def colores_cultivos(cultivos: list[str], clave=lambda c: c) -> dict[str, str]:
    """Color de cada cultivo de la vista.

    Los cultivos con color propio lo conservan siempre; el resto toma, en
    orden, los tonos de la paleta que no usa ningún otro cultivo de la vista
    (así nunca hay dos cultivos del mismo color en un gráfico). «Otros» es gris.
    """
    salida, usados = {}, set()
    for c in cultivos:
        color = COLOR_CULTIVO.get(clave(c))
        if color:
            salida[c] = color
            usados.add(color)
    libres = [p for p in PALETA if p not in usados]
    for c in cultivos:
        if c in salida:
            continue
        salida[c] = GRIS if c == OTROS or not libres else libres.pop(0)
    return salida


def plegar(df, col_cat: str, col_valor: str, n: int):
    """Deja las ``n`` categorías de mayor ``col_valor`` y suma el resto en «Otros»."""
    orden = df.groupby(col_cat)[col_valor].sum().sort_values(ascending=False).index
    top = set(orden[:n])
    out = df.copy()
    out[col_cat] = out[col_cat].where(out[col_cat].isin(top), OTROS)
    return out


# --- Texto ---------------------------------------------------------------------------
def titular(texto: str, bajada: str | None = None) -> None:
    """La idea principal de la página, en grande, con una bajada opcional."""
    st.markdown(
        f"<div style='font-size:1.55rem;line-height:1.3;font-weight:600;color:{TINTA};"
        f"margin:0.2rem 0 0.4rem'>{texto}</div>"
        + (f"<div style='color:{TINTA_2};font-size:1rem;margin-bottom:0.6rem'>{bajada}</div>"
           if bajada else ""),
        unsafe_allow_html=True,
    )


def seccion(pregunta: str, conclusion: str) -> None:
    """Encabezado de sección: la pregunta que responde y la respuesta en una línea."""
    st.markdown(
        f"<div style='margin-top:1.8rem;border-top:1px solid {GRILLA};padding-top:1rem'>"
        f"<div style='color:{TINTA_SUAVE};font-size:0.8rem;text-transform:uppercase;"
        f"letter-spacing:0.06em'>{html.escape(pregunta)}</div>"
        f"<div style='font-size:1.2rem;font-weight:600;color:{TINTA};margin-top:0.2rem'>"
        f"{conclusion}</div></div>",
        unsafe_allow_html=True,
    )


def nota(texto: str) -> None:
    """Texto de apoyo: cómo leer el gráfico o una advertencia sobre los datos."""
    st.markdown(f"<div style='color:{TINTA_2};font-size:0.88rem;margin:0.2rem 0 0.6rem'>"
                f"{texto}</div>", unsafe_allow_html=True)


def tarjeta(etiqueta: str, valor: str, detalle: str = "", color: str = TINTA) -> str:
    """HTML de un indicador (valor grande + contexto). Se combinan con ``tarjetas``."""
    return (
        f"<div style='flex:1;min-width:170px;background:white;border:1px solid {GRILLA};"
        f"border-radius:10px;padding:0.9rem 1rem'>"
        f"<div style='color:{TINTA_2};font-size:0.82rem'>{etiqueta}</div>"
        f"<div style='font-size:1.7rem;font-weight:600;color:{color};line-height:1.25'>"
        f"{valor}</div>"
        f"<div style='color:{TINTA_2};font-size:0.8rem;margin-top:0.15rem'>{detalle}</div>"
        f"</div>"
    )


def tarjetas(items: list[str]) -> None:
    """Fila de indicadores que se acomoda al ancho (en celular quedan apilados)."""
    st.markdown(f"<div style='display:flex;gap:0.75rem;flex-wrap:wrap'>{''.join(items)}"
                "</div>", unsafe_allow_html=True)


def numero(x: float, decimales: int = 0) -> str:
    """Número con separador de miles argentino (punto) y coma decimal."""
    return f"{x:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def pct(x: float, decimales: int = 0) -> str:
    """Porcentaje con coma decimal."""
    return f"{numero(x, decimales)} %"


def toneladas(x: float) -> str:
    """Toneladas en formato argentino: 41,40 M t / 312,5 mil t."""
    if abs(x) >= 1e6:
        return f"{numero(x / 1e6, 2)} M t"
    if abs(x) >= 1e3:
        return f"{numero(x / 1e3, 1)} mil t"
    return f"{numero(x)} t"


def energia(kwh: float) -> str:
    """Energía (en kWh) expresada en TWh, GWh o MWh, con coma decimal."""
    if abs(kwh) >= 1e9:
        return f"{numero(kwh / 1e9, 2)} TWh"
    if abs(kwh) >= 1e6:
        return f"{numero(kwh / 1e6, 1)} GWh"
    return f"{numero(kwh / 1e3)} MWh"


def pesos(x: float) -> str:
    """Pesos con escala (billones = 10¹², mil millones, millones)."""
    if abs(x) >= 1e12:
        return f"$ {numero(x / 1e12, 2)} billones"
    if abs(x) >= 1e9:
        return f"$ {numero(x / 1e9, 1)} mil millones"
    if abs(x) >= 1e6:
        return f"$ {numero(x / 1e6, 1)} millones"
    return f"$ {numero(x)}"


def grafico(fig: go.Figure, **kwargs) -> None:
    """Dibuja una figura con el estilo del dashboard.

    El frontend de Streamlit completa el fondo con su color secundario cuando la
    figura no lo fija (aun con ``theme=None``); por eso se fija acá, en la figura.
    """
    fig.update_layout(paper_bgcolor=SUPERFICIE, plot_bgcolor=SUPERFICIE)
    st.plotly_chart(fig, use_container_width=True, theme=None, **kwargs)


# --- Piezas de análisis reutilizables -----------------------------------------------------
# Demanda de energía eléctrica del MEM (CAMMESA), orden de magnitud de los últimos años.
# Sólo se usa como referencia de escala («equivale a ~X % de la demanda»).
DEMANDA_ELECTRICA_TWH = 140


def mitad(valores, etiquetas) -> list:
    """Etiquetas que, ordenadas de mayor a menor, suman la primera mitad del total."""
    import pandas as pd

    s = pd.Series(list(valores), index=list(etiquetas)).sort_values(ascending=False)
    s = s[s > 0]
    if s.empty:
        return []
    previo = s.cumsum() - s
    return s.index[previo < s.sum() / 2].tolist()


def ranking(etiquetas, valores, titulo: str, unidad: str, textos=None,
            resaltar=None, colores=None, alto: int | None = None,
            formato: str = ",.1f") -> go.Figure:
    """Barras horizontales ordenadas, el mayor arriba.

    ``resaltar``: etiquetas en el color de acento (el resto en gris). ``colores``:
    un color por etiqueta (p. ej. el de cada cultivo); tiene prioridad.
    ``textos``: etiqueta directa al final de cada barra.
    """
    etiquetas, valores = list(etiquetas), list(valores)
    textos = list(textos) if textos is not None else None
    # Plotly dibuja de abajo hacia arriba: el mayor queda arriba y «Otros», siempre al pie.
    orden = sorted(range(len(valores)),
                   key=lambda i: (etiquetas[i] != OTROS, valores[i]))
    et = [etiquetas[i] for i in orden]
    va = [valores[i] for i in orden]
    if colores is not None:
        col = [colores.get(e, GRIS) for e in et]
    elif resaltar is not None:
        col = [ACENTO if e in set(resaltar) else GRIS for e in et]
    else:
        col = [ACENTO] * len(et)
    fig = go.Figure(go.Bar(
        x=va, y=et, orientation="h", marker={"color": col, "line": {"width": 0}},
        text=[textos[i] for i in orden] if textos is not None else None,
        textposition="outside", cliponaxis=False, textfont={"color": TINTA_2},
        hovertemplate="%{y}: %{x:" + formato + "} " + unidad + "<extra></extra>",
    ))
    fig.update_layout(
        title=titulo, height=alto or max(300, 26 * len(et) + 90), showlegend=False,
        margin={"r": 40}, xaxis={"title": unidad, "showgrid": True,
                                 "range": [0, (max(va) if va else 1) * 1.25]},
        yaxis={"showgrid": False},
    )
    return fig


def cadena(pasos: list[tuple[str, str, str]]) -> None:
    """Pasos de un cálculo en fila, unidos por flechas: [(etiqueta, valor, detalle)]."""
    partes = []
    for i, (etq, val, det) in enumerate(pasos):
        if i:
            partes.append(f"<div style='align-self:center;color:{TINTA_SUAVE};"
                          f"font-size:1.1rem'>→</div>")
        partes.append(tarjeta(etq, val, det).replace("min-width:170px", "min-width:110px")
                      .replace("font-size:1.7rem", "font-size:1.35rem"))
    st.markdown(f"<div style='display:flex;gap:0.5rem;flex-wrap:wrap'>{''.join(partes)}</div>",
                unsafe_allow_html=True)



# Nombres para mostrar: el ETL normaliza a minúsculas sin tildes.
_TILDES = {
    "cordoba": "Córdoba", "entrerios": "Entre Ríos", "neuquen": "Neuquén",
    "rionegro": "Río Negro", "tucuman": "Tucumán", "maiz": "Maíz", "algodon": "Algodón",
    "mani": "Maní",
}


def con_tildes(df):
    """Copia de ``df`` con tildes en ``Provincia`` y ``Cultivo`` (sólo para mostrar)."""
    import re
    import unicodedata

    def clave(s: str) -> str:
        t = unicodedata.normalize("NFD", str(s).lower())
        return re.sub(r"[^a-z0-9]+", "", "".join(c for c in t if unicodedata.category(c) != "Mn"))

    out = df.copy()
    for col in ("Provincia", "Cultivo"):
        if col in out.columns:
            out[col] = out[col].map(lambda s: _TILDES.get(clave(s), s))
    return out


def encuadre_agricola(fig: go.Figure, alto: int = 600) -> go.Figure:
    """Encuadra un mapa nacional en la región con cultivos (sin la Patagonia vacía)."""
    fig.update_geos(fitbounds=False, projection_type="mercator", visible=False,
                    lataxis_range=[-41.5, -21.5], lonaxis_range=[-69.5, -53.3])
    fig.update_layout(height=alto)
    return fig
