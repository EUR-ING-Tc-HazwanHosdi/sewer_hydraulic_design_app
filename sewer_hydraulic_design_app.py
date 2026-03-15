
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from scipy.interpolate import griddata
from io import BytesIO
import math

st.set_page_config(page_title="Sewer Hydraulic Design Software", layout="wide")

# =========================================================
# CONSTANTS
# =========================================================
DEFAULT_N = 0.013
DEFAULT_HW_C = 120.0
DEFAULT_ROUGHNESS = 0.00015
KINEMATIC_VISCOSITY = 1.0e-6
G = 9.81

MIN_V = 0.8
MAX_V = 4.0

STANDARD_DIAMETERS = [0.150, 0.225, 0.300, 0.375, 0.450, 0.525, 0.600, 0.750, 0.900, 1.050, 1.200]

# =========================================================
# BASIC FUNCTIONS
# =========================================================
def velocity_color(v):
    if pd.isna(v):
        return "gray"
    return "green" if MIN_V <= v <= MAX_V else "red"

def compliance_label(v):
    if pd.isna(v):
        return "No Selection"
    if v < MIN_V:
        return "Below Minimum"
    if v > MAX_V:
        return "Above Maximum"
    return "Compliant"

def recommendation(v):
    if pd.isna(v):
        return "Check input"
    if v < MIN_V:
        return "Increase slope or reduce diameter"
    if v > MAX_V:
        return "Reduce slope or increase diameter"
    return "OK"

def full_flow_area(d):
    return math.pi * d**2 / 4

def hydraulic_radius_full(d):
    return d / 4

# =========================================================
# HYDRAULIC EQUATIONS
# =========================================================
def velocity_manning(d, slope, n=DEFAULT_N):
    r = hydraulic_radius_full(d)
    return (1/n) * (r ** (2/3)) * (slope ** 0.5)

def velocity_hazen(d, slope, C=DEFAULT_HW_C):
    r = hydraulic_radius_full(d)
    return 0.849 * C * (r ** 0.63) * (slope ** 0.54)

def colebrook_f(Re, roughness, d):
    if Re <= 0:
        return np.nan
    if Re < 2000:
        return 64/Re
    f = 0.02
    for _ in range(20):
        rhs = -2*np.log10((roughness/(3.7*d))+(2.51/(Re*np.sqrt(f))))
        f = 1/(rhs**2)
    return f

def velocity_colebrook(d, slope, roughness=DEFAULT_ROUGHNESS):
    r = hydraulic_radius_full(d)
    v = np.sqrt(8*G*r*slope/0.02)
    for _ in range(20):
        Re = (v*d)/KINEMATIC_VISCOSITY
        f = colebrook_f(Re, roughness, d)
        v = np.sqrt((8*G*r*slope)/f)
    return v

def compute_velocity(d, slope, method):
    if method == "Manning":
        return velocity_manning(d, slope)
    if method == "Hazen-Williams":
        return velocity_hazen(d, slope)
    if method == "Colebrook-White":
        return velocity_colebrook(d, slope)
    return np.nan

def pipe_capacity(d, v):
    return full_flow_area(d) * v

# =========================================================
# PIPE SELECTION
# =========================================================
def select_pipe(Q, slope, method):
    for d in STANDARD_DIAMETERS:
        v = compute_velocity(d, slope, method)
        cap = pipe_capacity(d, v)
        if cap >= Q and MIN_V <= v <= MAX_V:
            return d, v, cap, "Compliant"
    for d in STANDARD_DIAMETERS:
        v = compute_velocity(d, slope, method)
        cap = pipe_capacity(d, v)
        if cap >= Q:
            return d, v, cap, compliance_label(v)
    return None, None, None, "No Suitable Pipe"

# =========================================================
# RECALCULATE
# =========================================================
def recalc(df, gradient, flow_per_pe, method, auto_size=True, diameter=0.225):

    df = df.copy()
    df["Index"] = range(1, len(df)+1)
    df["Design_Flow_m3s"] = df["PE_on_Line"] * flow_per_pe * df["Peak_Factor"]

    diam = []
    vel = []
    cap = []
    comp = []

    for _, r in df.iterrows():
        Q = r["Design_Flow_m3s"]

        if auto_size:
            d, v, c, s = select_pipe(Q, gradient, method)
        else:
            d = diameter
            v = compute_velocity(d, gradient, method)
            c = pipe_capacity(d, v)
            s = compliance_label(v)

        diam.append(d)
        vel.append(v)
        cap.append(c)
        comp.append(s)

    df["Pipe_Diameter_m"] = diam
    df["Velocity_ms"] = vel
    df["Pipe_Capacity_m3s"] = cap
    df["Utilisation"] = df["Design_Flow_m3s"] / df["Pipe_Capacity_m3s"]
    df["Compliance"] = comp
    df["Velocity_Color"] = df["Velocity_ms"].apply(velocity_color)
    df["Recommendation"] = df["Velocity_ms"].apply(recommendation)

    return df

# =========================================================
# HGL
# =========================================================
def compute_hgl(df):
    if {"Invert_Level_m","Velocity_ms"}.issubset(df.columns):
        df["Velocity_Head_m"] = (df["Velocity_ms"]**2)/(2*G)
        df["HGL_m"] = df["Invert_Level_m"] + df["Velocity_Head_m"] + 0.2
    return df

# =========================================================
# STREAMLIT UI
# =========================================================
st.title("Sewer Hydraulic Design Software")

file = st.sidebar.file_uploader("Upload Excel File", type=["xlsx"])

method = st.sidebar.selectbox("Hydraulic Equation", ["Manning","Hazen-Williams","Colebrook-White"])

auto = st.sidebar.checkbox("Auto Pipe Sizing", value=True)

diameter = st.sidebar.slider("Pipe Diameter",0.150,1.5,0.225)

gradient = st.sidebar.slider("Pipe Gradient",0.001,0.05,0.01)

flow_per_pe = st.sidebar.number_input("Flow per PE",value=0.0000027,format="%.7f")

if file is None:
    st.info("Upload sewer design Excel file")
else:

    df = pd.read_excel(file)

    required = ["Manhole","PE_on_Line","Peak_Factor"]

    for c in required:
        if c not in df.columns:
            st.error(f"Missing column: {c}")
            st.stop()

    res = recalc(df,gradient,flow_per_pe,method,auto,diameter)
    res = compute_hgl(res)

    st.subheader("Results Table")
    st.dataframe(res,use_container_width=True)

    st.subheader("Velocity Graph")

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=res["Manhole"],
        y=res["Velocity_ms"],
        mode="lines+markers",
        marker=dict(color=res["Velocity_Color"])
    ))

    fig.add_hline(y=MIN_V,line_dash="dash")
    fig.add_hline(y=MAX_V,line_dash="dash")

    st.plotly_chart(fig,use_container_width=True)

    if {"Ground_Level_m","Invert_Level_m","HGL_m"}.issubset(res.columns):

        st.subheader("Hydraulic Grade Line")

        hgl = go.Figure()

        hgl.add_trace(go.Scatter(x=res["Manhole"],y=res["Ground_Level_m"],name="Ground"))
        hgl.add_trace(go.Scatter(x=res["Manhole"],y=res["Invert_Level_m"],name="Invert"))
        hgl.add_trace(go.Scatter(x=res["Manhole"],y=res["HGL_m"],name="HGL"))

        st.plotly_chart(hgl,use_container_width=True)

    if {"Latitude","Longitude"}.issubset(res.columns):

        st.subheader("GIS Sewer Network Map")

        mapfig = go.Figure(go.Scattermapbox(
            lat=res["Latitude"],
            lon=res["Longitude"],
            text=res["Manhole"],
            mode="markers+text"
        ))

        mapfig.update_layout(
            mapbox_style="open-street-map",
            mapbox_zoom=14,
            mapbox_center=dict(lat=res["Latitude"].mean(),lon=res["Longitude"].mean())
        )

        st.plotly_chart(mapfig,use_container_width=True)

    output = BytesIO()
    with pd.ExcelWriter(output,engine="openpyxl") as writer:
        res.to_excel(writer,index=False)

    st.download_button("Download Results Excel",output.getvalue(),"sewer_results.xlsx")
