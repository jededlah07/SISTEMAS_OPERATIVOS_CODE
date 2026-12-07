import streamlit as st

from concurrencia import tab_concurrency
from memoria_ram import tab_memoria
from procesos_cpu import tab_scheduler

CSS = """
<style>
[data-testid="stMetric"]{background:rgba(128,128,128,.08);border:1px solid rgba(128,128,128,.25);
  padding:10px 14px;border-radius:12px}
[data-testid="stMetricValue"]{font-size:1.3rem}

[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *){
  background:rgba(100,116,139,.10);
  border-bottom:2px solid rgba(100,116,139,.35);
  border-radius:6px 6px 0 0;
  gap:0;
  padding:0 4px;
}
[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *) button[data-baseweb="tab"]{
  padding:14px 28px;
  border-top:3px solid transparent;
  border-radius:6px 6px 0 0;
  margin:0 2px;
  letter-spacing:.01em;
}
[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *) button[data-baseweb="tab"] p{
  font-size:1.02rem;
  font-weight:600;
}
[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *) button[data-baseweb="tab"][aria-selected="true"]{
  border-top:3px solid #2563eb;
  background:rgba(37,99,235,.12);
}
[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *) button[data-baseweb="tab"][aria-selected="true"] p{
  font-weight:800;
}
[data-baseweb="tab-list"]:not([data-baseweb="tab-panel"] *):not([role="tabpanel"] *) [data-baseweb="tab-highlight"]{
  background-color:#2563eb;
  height:3px;
}
[data-baseweb="tab-panel"] [data-baseweb="tab-list"] button[data-baseweb="tab"] p{font-weight:600}
</style>
"""


def sidebar():
    with st.sidebar:
        st.markdown("## Simulador de Sistemas Operativos")
        st.markdown("**Glosario**")
        st.markdown(
            "- **TLL**: tiempo de llegada\n- **TI / TF**: inicio / finalización\n- **TR** = TF − TLL\n"
            "- **TE**: espera en cola\n- **CC**: cambio de contexto\n- **SC**: sección crítica\n"
            "- **ME**: exclusión mutua")


def main():
    st.set_page_config(page_title="Simulador de Sistemas Operativos", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.title("Simulador de Sistemas Operativos")
    sidebar()
    t1, t2, t3 = st.tabs(["1. Procesos, Planificación de CPU y Monitor", "2. Concurrencia y Sincronización",
                          "3. Gestión de Espacio de Memoria"])
    with t1:
        tab_scheduler()
    with t2:
        tab_concurrency()
    with t3:
        tab_memoria()


if __name__ == "__main__":
    main()