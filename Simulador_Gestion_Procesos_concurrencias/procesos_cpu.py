import io
import math
import time
import unicodedata
from bisect import bisect_right
from collections import deque

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from render_svg import pcolor, wide


COLUMNS = ["ID", "TLL", "Ráfaga", "Prioridad", "Hilos"]


PRESETS = {
    "Clásico FCFS vs SJF (4 procesos)": [
        ("P1", 0, 8, 3, 1), ("P2", 1, 4, 1, 2), ("P3", 2, 9, 4, 1), ("P4", 3, 5, 2, 3)],
    "Efecto convoy (FCFS)": [
        ("P1", 0, 24, 2, 1), ("P2", 1, 3, 1, 1), ("P3", 2, 3, 1, 1)],
    "Round Robin (probar q=4)": [
        ("P1", 0, 24, 3, 1), ("P2", 0, 3, 1, 1), ("P3", 0, 3, 2, 1)],
    "Prioridades (llegada simultánea)": [
        ("P1", 0, 10, 3, 1), ("P2", 0, 1, 1, 1), ("P3", 0, 2, 4, 1),
        ("P4", 0, 1, 5, 1), ("P5", 0, 5, 2, 1)],
    "Inanición por prioridades (probar aging)": [
        ("P1", 0, 6, 9, 1), ("P2", 0, 4, 1, 1), ("P3", 3, 4, 1, 1),
        ("P4", 6, 4, 1, 1), ("P5", 9, 4, 1, 1), ("P6", 12, 4, 1, 1)],
    "CPU ociosa (llegadas con huecos)": [
        ("P1", 2, 3, 1, 1), ("P2", 4, 2, 2, 1), ("P3", 12, 4, 1, 1), ("P4", 13, 2, 3, 1)],
}


PROFILES = ["Equilibrada", "CPU-bound (ráfagas largas)", "I/O-bound (ráfagas cortas)",
            "Mixta con efecto convoy", "Llegada simultánea"]


TEMPLATE_CSV = "ID,TLL,Ráfaga,Prioridad,Hilos\nP1,0,8,3,1\nP2,1,4,1,2\nP3,2,9,4,1\nP4,3,5,2,3\n"


def preset_df(name: str) -> pd.DataFrame:
    return pd.DataFrame(PRESETS[name], columns=COLUMNS)


def random_workload(n: int, profile: str, seed: int) -> pd.DataFrame:

    rng = np.random.default_rng(seed if seed > 0 else None)
    if profile == "CPU-bound (ráfagas largas)":
        burst = rng.integers(10, 31, n); arr = rng.integers(0, n * 3 + 1, n)
    elif profile == "I/O-bound (ráfagas cortas)":
        burst = rng.integers(1, 6, n); arr = rng.integers(0, n * 2 + 1, n)
    elif profile == "Mixta con efecto convoy":
        burst = rng.integers(1, 7, n); arr = rng.integers(1, n + 2, n)
        burst[0] = int(rng.integers(20, 31)); arr[0] = 0
    elif profile == "Llegada simultánea":
        burst = rng.integers(2, 13, n); arr = np.zeros(n, dtype=int)
    else:
        burst = rng.integers(2, 13, n); arr = rng.integers(0, n * 2 + 1, n)
    prio = rng.integers(1, 6, n); thr = rng.integers(1, 5, n)
    order = np.argsort(arr, kind="stable")
    return pd.DataFrame({
        "ID": [f"P{i + 1}" for i in range(n)],
        "TLL": arr[order].astype(int), "Ráfaga": burst[order].astype(int),
        "Prioridad": prio[order].astype(int), "Hilos": thr[order].astype(int)})


def resize_df(df: pd.DataFrame, n: int) -> pd.DataFrame:

    df = df.reset_index(drop=True).copy()
    if len(df) >= n:
        return df.iloc[:n].reset_index(drop=True)
    last = int(pd.to_numeric(df["TLL"], errors="coerce").fillna(0).max()) if len(df) else 0
    rows = [{"ID": f"P{k + 1}", "TLL": last + (k - len(df) + 1), "Ráfaga": 4,
             "Prioridad": 1 + k % 5, "Hilos": 1} for k in range(len(df), n)]
    return pd.concat([df, pd.DataFrame(rows)], ignore_index=True)


def clean_workload(df: pd.DataFrame):

    warns = []
    d = df.copy()
    defaults = {"ID": "", "TLL": 0, "Ráfaga": 1, "Prioridad": 1, "Hilos": 1}
    for c in COLUMNS:
        if c not in d.columns:
            d[c] = defaults[c]
    for c in ["TLL", "Ráfaga", "Prioridad", "Hilos"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    bad = d["TLL"].isna() | d["Ráfaga"].isna() | (d["Ráfaga"] <= 0) | (d["TLL"] < 0)
    if bad.any():
        warns.append(f"Se descartaron {int(bad.sum())} fila(s) con TLL/ráfaga vacíos, negativos o ráfaga ≤ 0.")
        d = d[~bad]
    d["Prioridad"] = d["Prioridad"].fillna(1)
    d["Hilos"] = d["Hilos"].fillna(1).clip(lower=1)
    for c in ["TLL", "Ráfaga", "Prioridad", "Hilos"]:
        d[c] = d[c].round().astype(int)
    seen, ids = {}, []
    for i, v in enumerate(d["ID"].astype(str).str.strip().tolist()):
        if v == "" or v.lower() == "nan":
            v = f"P{i + 1}"
        if v in seen:
            seen[v] += 1
            v = f"{v}_{seen[v]}"
        else:
            seen[v] = 0
        ids.append(v)
    d["ID"] = ids
    return d[COLUMNS].reset_index(drop=True), warns


_SYN = {
    "ID": {"id", "pid", "proceso", "process", "nombre", "name", "p"},
    "TLL": {"tll", "llegada", "arrival", "at", "tiempollegada", "tiempodellegada", "arrivaltime", "tllegada"},
    "Ráfaga": {"rafaga", "burst", "bt", "cpu", "duracion", "cpuburst", "rafagacpu", "bursttime", "tiempocpu", "servicio"},
    "Prioridad": {"prioridad", "priority", "prio", "pri", "prior"},
    "Hilos": {"hilos", "threads", "hilo", "thread", "nhilos", "nthreads"},
}


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in s if ch.isalnum())


def parse_uploaded(f):

    raw = f.getvalue().decode("utf-8-sig", errors="ignore")

    def read(header):
        for sep in (None, r"\s+"):
            try:
                d = pd.read_csv(io.StringIO(raw), sep=sep, engine="python", header=header,
                                comment="#", skip_blank_lines=True)
                if d.shape[1] >= 2:
                    return d
            except Exception:
                continue
        raise ValueError("No se pudo interpretar el archivo: use columnas separadas por coma, ';', tabulador o espacios.")

    d = read(0)
    mapping = {}
    for col in d.columns:
        key = _norm(col)
        for target, syn in _SYN.items():
            if key in syn and target not in mapping.values():
                mapping[col] = target
    if "TLL" not in mapping.values() or "Ráfaga" not in mapping.values():
        d = read(None)
        names = {2: ["TLL", "Ráfaga"], 3: ["ID", "TLL", "Ráfaga"],
                 4: ["ID", "TLL", "Ráfaga", "Prioridad"]}.get(d.shape[1], COLUMNS)
        d = d.iloc[:, :len(names)]
        d.columns = names
        mapping = {c: c for c in names}
    d = d.rename(columns=mapping)
    d = d[[c for c in COLUMNS if c in d.columns]]
    return clean_workload(d)


ALGOS = {
    "FCFS": "FCFS - No expulsivo",
    "SJF": "SJF - No expulsivo",
    "SRTF": "SRTF - Expulsivo",
    "RR": "Round Robin - Expulsivo",
    "PRIO": "Prioridades - Expulsivo",
}


STATES = ["Nuevo", "Preparado", "Ejecución", "Bloqueado", "Terminado"]


STATE_COLOR = {"Nuevo": "#bfdbfe", "Preparado": "#fde68a", "Ejecución": "#bbf7d0",
               "Bloqueado": "#fecaca", "Terminado": "#d1d5db"}


TE_QUEUE = "TE = TR − Ráfaga (espera real en cola)"


TE_COURSE = "TE = TI − TLL (fórmula del curso)"


REASON = {"end": "el anterior terminó", "io": "el anterior se bloqueó (E/S)", "preempt": "expropiación"}


def simulate(df, algo, quantum=4, cs_cost=0, io_on=False, io_len=2, aging=0, low_is_high=True):
    n = len(df)
    ids = df["ID"].tolist()
    arr = [int(x) for x in df["TLL"]]
    burst = [int(x) for x in df["Ráfaga"]]
    prio = [int(x) for x in df["Prioridad"]]
    threads = [int(x) for x in df["Hilos"]]
    rem = burst[:]
    io_at = [b - math.ceil(b / 2) for b in burst]
    io_done = [not (io_on and b >= 2) for b in burst]
    pending = deque(sorted(range(n), key=lambda i: (arr[i], i)))
    ready, blocked = [], []
    ready_since = [0] * n
    first, fin = [None] * n, [None] * n
    segs, switches, io_iv = [], [], []
    t, last, last_reason = 0, None, None
    preemptions = cs_time = busy = idle = done = 0

    def admit(now):
        while pending and arr[pending[0]] <= now:
            i = pending.popleft()
            ready.append(i)
            ready_since[i] = arr[i]
        for w, i in sorted(b for b in blocked if b[0] <= now):
            blocked.remove((w, i))
            ready.append(i)
            ready_since[i] = w

    def next_event():
        c = []
        if pending:
            c.append(arr[pending[0]])
        if blocked:
            c.append(min(b[0] for b in blocked))
        return min(c) if c else None

    while done < n:
        admit(t)
        if not ready:
            nxt = next_event()
            segs.append({"kind": "idle", "idx": None, "start": t, "end": nxt})
            idle += nxt - t
            t = nxt
            continue

        if algo in ("FCFS", "RR"):
            i = ready.pop(0)
        else:
            if algo == "SJF":
                key = lambda j: (rem[j], arr[j], j)
            elif algo == "SRTF":
                key = lambda j: (rem[j], 0 if j == last else 1, arr[j], j)
            else:
                def key(j):
                    score = prio[j] if low_is_high else -prio[j]
                    if aging:
                        score -= (t - ready_since[j]) // aging
                    return (score, 0 if j == last else 1, arr[j], j)
            i = min(ready, key=key)
            ready.remove(i)

        if last is not None and last != i:
            switches.append({"t": t, "De": ids[last], "A": ids[i], "Motivo": REASON[last_reason], "Costo": cs_cost})
            if last_reason == "preempt":
                preemptions += 1
            if cs_cost > 0:
                segs.append({"kind": "cs", "idx": None, "start": t, "end": t + cs_cost,
                             "label": f"{ids[last]}->{ids[i]}"})
                t += cs_cost
                cs_time += cs_cost
                admit(t)
        if first[i] is None:
            first[i] = t

        run = rem[i]
        if not io_done[i] and rem[i] > io_at[i]:
            run = min(run, rem[i] - io_at[i])
        if algo == "RR":
            run = min(run, quantum)
        elif algo in ("SRTF", "PRIO"):
            ev = next_event()
            if ev is not None:
                run = min(run, max(1, ev - t))
            if algo == "PRIO" and aging:
                run = min(run, aging)
        segs.append({"kind": "exec", "idx": i, "start": t, "end": t + run})
        t += run
        rem[i] -= run
        busy += run
        last = i
        admit(t)
        if rem[i] == 0:
            fin[i] = t
            done += 1
            last_reason = "end"
        elif not io_done[i] and rem[i] == io_at[i]:
            io_done[i] = True
            blocked.append((t + io_len, i))
            io_iv.append({"idx": i, "start": t, "end": t + io_len})
            last_reason = "io"
        else:
            ready.append(i)
            ready_since[i] = t
            last_reason = "preempt"

    merged = []
    for s in segs:
        if (merged and s["kind"] in ("exec", "idle") and s["kind"] == merged[-1]["kind"]
                and s["idx"] == merged[-1]["idx"] and s["start"] == merged[-1]["end"]):
            merged[-1]["end"] = s["end"]
        else:
            merged.append(dict(s))
    by_idx = {i: [] for i in range(n)}
    for s in merged:
        if s["kind"] == "exec":
            by_idx[s["idx"]].append((s["start"], s["end"]))
    return {
        "n": n, "ids": ids, "arr": arr, "burst": burst, "prio": prio, "threads": threads,
        "first": first, "fin": fin, "segs": merged, "seg_starts": [s["start"] for s in merged],
        "io": io_iv, "io_total": [io_len if (io_on and b >= 2) else 0 for b in burst],
        "switches": switches, "preemptions": preemptions, "cs_time": cs_time, "busy": busy,
        "idle": idle, "makespan": max(fin), "by_idx": by_idx, "algo": algo, "cs_cost": cs_cost,
    }


def metrics_table(res, te_def) -> pd.DataFrame:
    rows = []
    for i in range(res["n"]):
        tll, tf, ti = res["arr"][i], res["fin"][i], res["first"][i]
        tr = tf - tll
        te = ti - tll if te_def == TE_COURSE else tr - res["burst"][i] - res["io_total"][i]
        rows.append({"ID": res["ids"][i], "PID": 1000 + i, "TLL": tll, "Ráfaga": res["burst"][i],
                     "Prioridad": res["prio"][i], "TI": ti, "TF": tf, "TR": tr, "TE": te,
                     "T. Respuesta": ti - tll})
    return pd.DataFrame(rows)


def summary_stats(m: pd.DataFrame, res) -> dict:
    ms = res["makespan"]
    return {
        "TR prom": float(m["TR"].mean()), "TE prom": float(m["TE"].mean()),
        "Resp prom": float(m["T. Respuesta"].mean()),
        "Var TE": float(np.var(m["TE"])), "Desv TE": float(np.std(m["TE"])),
        "CC": len(res["switches"]), "Expropiaciones": res["preemptions"],
        "Util": res["busy"] / ms if ms else 0.0, "Throughput": res["n"] / ms if ms else 0.0,
        "Makespan": ms, "TE max": int(m["TE"].max()), "Quién max": m.loc[m["TE"].idxmax(), "ID"],
    }


def proc_states(res, t):

    segs, starts = res["segs"], res["seg_starts"]
    running, cpu = None, "-"
    k = bisect_right(starts, t) - 1
    if 0 <= k < len(segs) and segs[k]["start"] <= t < segs[k]["end"]:
        s = segs[k]
        if s["kind"] == "exec":
            running, cpu = s["idx"], f"Ejecutando {res['ids'][s['idx']]}"
        elif s["kind"] == "cs":
            cpu = f"Cambio de contexto ({s['label']})"
        else:
            cpu = "Ociosa (idle)"
    blocked = {iv["idx"] for iv in res["io"] if iv["start"] <= t < iv["end"]}
    out = {}
    for i in range(res["n"]):
        if t < res["arr"][i]:
            out[i] = "Nuevo"
        elif t >= res["fin"][i]:
            out[i] = "Terminado"
        elif i == running:
            out[i] = "Ejecución"
        elif i in blocked:
            out[i] = "Bloqueado"
        else:
            out[i] = "Preparado"
    return out, cpu


def executed_until(res, i, t) -> int:
    return sum(max(0, min(e, t) - s) for s, e in res["by_idx"][i])


def _dtick(ms):
    return 1 if ms <= 40 else (5 if ms <= 150 else None)


def gantt_unified(res) -> go.Figure:

    fig = go.Figure()
    for i in range(res["n"]):
        seg = res["by_idx"][i]
        if not seg:
            continue
        st_, en_ = [s for s, _ in seg], [e for _, e in seg]
        fig.add_bar(x=[e - s for s, e in seg], base=st_, y=["CPU"] * len(seg), orientation="h",
                    name=res["ids"][i], marker=dict(color=pcolor(i), line=dict(color="white", width=1)),
                    text=[res["ids"][i]] * len(seg), textposition="inside", insidetextanchor="middle",
                    customdata=np.column_stack([st_, en_]),
                    hovertemplate="<b>%{text}</b><br>Inicio: %{customdata[0]}<br>Fin: %{customdata[1]}<extra></extra>")
    cs = [s for s in res["segs"] if s["kind"] == "cs"]
    if cs:
        fig.add_bar(x=[s["end"] - s["start"] for s in cs], base=[s["start"] for s in cs], y=["CPU"] * len(cs),
                    orientation="h", name="Cambio de contexto",
                    marker=dict(color="#475569", pattern=dict(shape="x")),
                    text=[s["label"] for s in cs], hovertemplate="<b>CC %{text}</b><extra></extra>")
    idle = [s for s in res["segs"] if s["kind"] == "idle"]
    if idle:
        fig.add_bar(x=[s["end"] - s["start"] for s in idle], base=[s["start"] for s in idle],
                    y=["CPU"] * len(idle), orientation="h", name="CPU ociosa",
                    marker=dict(color="#e2e8f0", line=dict(color="#94a3b8", width=1)),
                    hovertemplate="CPU ociosa<extra></extra>")
    if len(res["switches"]) <= 60:
        for sw in res["switches"]:
            fig.add_vline(x=sw["t"], line=dict(color="#64748b", width=1, dash="dot"))
    if res.get("view_t") is not None:
        fig.add_vline(x=res["view_t"], line=dict(color="#2563eb", width=2))
    fig.update_layout(barmode="overlay", height=230, bargap=0.15, margin=dict(l=10, r=10, t=30, b=40),
                      xaxis=dict(title="Tiempo (u.t.)", range=[0, res["makespan"]], dtick=_dtick(res["makespan"]),
                                 gridcolor="rgba(128,128,128,.25)"),
                      yaxis=dict(title=""), legend=dict(orientation="h", y=-0.35),
                      title="Diagrama de Gantt - CPU unificada (líneas punteadas = cambios de contexto)")
    return fig


def gantt_lanes(res) -> go.Figure:

    fig = go.Figure()
    for i in range(res["n"]):
        seg = res["by_idx"][i]
        if seg:
            fig.add_bar(x=[e - s for s, e in seg], base=[s for s, _ in seg], y=[res["ids"][i]] * len(seg),
                        orientation="h", name=res["ids"][i], showlegend=False,
                        marker=dict(color=pcolor(i), line=dict(color="white", width=1)),
                        customdata=np.column_stack([[s for s, _ in seg], [e for _, e in seg]]),
                        hovertemplate=res["ids"][i] + "<br>Inicio: %{customdata[0]} - Fin: %{customdata[1]}<extra></extra>")
    if res["io"]:
        fig.add_bar(x=[v["end"] - v["start"] for v in res["io"]], base=[v["start"] for v in res["io"]],
                    y=[res["ids"][v["idx"]] for v in res["io"]], orientation="h", name="Bloqueado (E/S)",
                    marker=dict(color="#fecaca", pattern=dict(shape="/"), line=dict(color="#ef4444", width=1)),
                    hovertemplate="Bloqueado por E/S<extra></extra>")
    vt = res.get("view_t", res["makespan"])
    fig.add_trace(go.Scatter(x=[0] * res["n"], y=res["ids"], mode="markers", marker=dict(opacity=0),
                             showlegend=False, hoverinfo="skip"))
    arr_pts = [(a, n) for a, n in zip(res["arr"], res["ids"]) if a <= vt]
    fin_pts = [(f, n) for f, n in zip(res["fin"], res["ids"]) if f <= vt]
    fig.add_trace(go.Scatter(x=[p[0] for p in arr_pts], y=[p[1] for p in arr_pts], mode="markers",
                             name="Llegada (TLL)", marker=dict(symbol="diamond", size=10, color="#0f172a")))
    fig.add_trace(go.Scatter(x=[p[0] for p in fin_pts], y=[p[1] for p in fin_pts], mode="markers",
                             name="Fin (TF)", marker=dict(symbol="x", size=9, color="#dc2626")))
    if res.get("view_t") is not None:
        fig.add_vline(x=res["view_t"], line=dict(color="#2563eb", width=2))
    fig.update_layout(barmode="overlay", height=min(900, 140 + 30 * res["n"]), bargap=0.3,
                      margin=dict(l=10, r=10, t=30, b=40),
                      xaxis=dict(title="Tiempo (u.t.)", range=[0, res["makespan"] + 0.5],
                                 dtick=_dtick(res["makespan"]), gridcolor="rgba(128,128,128,.25)"),
                      yaxis=dict(categoryorder="array", categoryarray=res["ids"][::-1]),
                      legend=dict(orientation="h", y=-0.2), title="Diagrama de Gantt - carriles por proceso")
    return fig


def state_timeline(res) -> go.Figure:

    ms = res["makespan"]
    step = max(1, ms // 300)
    xs = list(range(0, ms + 1, step))
    series = {s: [] for s in STATES}
    for t in xs:
        stt, _ = proc_states(res, t)
        c = {s: 0 for s in STATES}
        for v in stt.values():
            c[v] += 1
        for s in STATES:
            series[s].append(c[s])
    fig = go.Figure()
    for s in STATES:
        fig.add_trace(go.Scatter(x=xs, y=series[s], mode="lines", name=s, stackgroup="one",
                                 line=dict(width=0.5, color="#475569"), fillcolor=STATE_COLOR[s]))
    fig.update_layout(height=260, margin=dict(l=10, r=10, t=30, b=40), title="Procesos por estado vs. tiempo",
                      xaxis=dict(title="Tiempo (u.t.)"), yaxis=dict(title="Procesos"),
                      legend=dict(orientation="h", y=-0.35))
    return fig


SRC_MANUAL = "Manual (tabla editable)"


SRC_FILE = "Archivo CSV / TXT"


SRC_RANDOM = "Generador aleatorio"


def init_state():
    ss = st.session_state
    if "manual_base" not in ss:
        df = preset_df(list(PRESETS)[0])
        ss.manual_base, ss.manual_cur, ss.manual_ver = df, df, 0
        ss.n_proc = len(df)
    ss.setdefault("src", SRC_MANUAL)
    ss.setdefault("file_df", None)
    ss.setdefault("file_warn", [])
    ss.setdefault("file_err", None)


def cb_load_preset():
    ss = st.session_state
    df = preset_df(ss.preset_sel)
    ss.manual_base, ss.manual_cur = df, df
    ss.manual_ver += 1
    ss.n_proc = len(df)


def cb_random():
    ss = st.session_state
    df = random_workload(int(ss.n_proc), ss.rnd_profile, int(ss.rnd_seed))
    ss.manual_base, ss.manual_cur = df, df
    ss.manual_ver += 1
    ss.src = SRC_MANUAL


def cb_file():
    ss = st.session_state
    f = ss.get("uploader")
    if f is None:
        ss.file_df, ss.file_err, ss.file_warn = None, None, []
        return
    try:
        df, warns = parse_uploaded(f)
        if df.empty:
            raise ValueError("El archivo no contiene filas válidas.")
        ss.file_df, ss.file_warn, ss.file_err = df, warns, None
        ss.n_proc = min(len(df), 500)
    except Exception as e:
        ss.file_df, ss.file_err, ss.file_warn = None, str(e), []


def lifecycle_html(counts: dict) -> str:
    boxes = []
    for s in STATES:
        boxes.append(
            f'<div style="flex:1;text-align:center;padding:10px 4px;border-radius:12px;background:{STATE_COLOR[s]};'
            f'color:#0f172a;border:1px solid #475569">'
            f'<b>{s}</b><div style="font-size:26px;font-weight:800">{counts[s]}</div></div>')
    arrow = '<div style="align-self:center;font-size:20px">-></div>'
    return f'<div style="display:flex;gap:6px">{arrow.join(boxes)}</div>'


def theory_scheduler():
    with st.expander("Marco teórico aplicado en este simulador", expanded=False):
        st.markdown(
            """
- **Multiprogramación**: varios procesos residen en memoria; la CPU se reparte entre ellos para no quedar ociosa.
  El *grado de multiprogramación* se muestra en el monitor (procesos admitidos y no terminados).
- **Concurrencia vs. paralelismo**: con **1 CPU** los procesos avanzan de forma *concurrente* (intercalados en el tiempo).
  El *paralelismo* real exige varios núcleos ejecutando a la vez; el monitor compara ambos con una cota teórica.
- **Cambio de contexto (CC)**: la CPU se asigna a un proceso distinto del último que ejecutó; el SO guarda el PCB del
  saliente y restaura el del entrante. Es *trabajo no útil*: tiene un costo configurable (u.t.) que se ve en el Gantt.
- **Expropiación**: SRTF, Round Robin y Prioridades pueden quitar la CPU; FCFS y SJF no (salvo bloqueo voluntario por E/S).
- **Inanición (starvation)**: en Prioridades un proceso de baja prioridad puede esperar indefinidamente; el
  *envejecimiento (aging)* sube su prioridad con la espera.
- **Equidad (fairness)**: se mide con la **varianza del tiempo de espera**; menor varianza implica reparto más justo.
- Métricas: `TR = TF − TLL`; `TE = TR − ráfaga` (equivale a `TI − TLL` en algoritmos no expulsivos sin E/S);
  se muestra también el *tiempo de respuesta* `TI − TLL`.
            """)


def clip_result(res, t):
    r = dict(res)
    segs = []
    for s in res["segs"]:
        if s["start"] >= t:
            break
        s2 = dict(s)
        s2["end"] = min(s["end"], t)
        segs.append(s2)
    r["segs"] = segs
    r["by_idx"] = {i: [(a, min(b, t)) for a, b in v if a < t] for i, v in res["by_idx"].items()}
    r["io"] = [dict(v, end=min(v["end"], t)) for v in res["io"] if v["start"] < t]
    r["switches"] = [s for s in res["switches"] if s["t"] <= t]
    r["view_t"] = t
    return r


def load_workload():
    ss = st.session_state
    st.subheader("1. Carga de trabajo")
    c1, c2 = st.columns([1, 3])
    with c1:
        n = st.number_input("Cantidad de procesos", min_value=1, max_value=500, step=1, key="n_proc")
    with c2:
        src = st.radio("Origen de los datos", [SRC_MANUAL, SRC_FILE, SRC_RANDOM], horizontal=True, key="src")

    raw = None
    if src == SRC_MANUAL:
        if len(ss.manual_cur) != n:
            new = resize_df(ss.manual_cur, int(n))
            ss.manual_base, ss.manual_cur = new, new
            ss.manual_ver += 1
        p1, p2 = st.columns([3, 1])
        p1.selectbox("Casos de prueba de clase", list(PRESETS), key="preset_sel")
        p2.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        p2.button("Cargar caso", on_click=cb_load_preset, key="btn_preset")
        cfg = {
            "ID": st.column_config.TextColumn("ID", required=True),
            "TLL": st.column_config.NumberColumn("TLL (llegada)", min_value=0, step=1, format="%d"),
            "Ráfaga": st.column_config.NumberColumn("Ráfaga CPU", min_value=1, step=1, format="%d"),
            "Prioridad": st.column_config.NumberColumn("Prioridad", step=1, format="%d"),
            "Hilos": st.column_config.NumberColumn("Hilos", min_value=1, max_value=64, step=1, format="%d"),
        }
        edited = wide(st.data_editor, ss.manual_base, key=f"ed_{ss.manual_ver}", num_rows="fixed",
                      hide_index=True, column_config=cfg)
        ss.manual_cur = edited
        raw = edited
    elif src == SRC_FILE:
        st.file_uploader("Archivo CSV o TXT (columnas: ID, TLL, Ráfaga, Prioridad, Hilos)",
                         type=["csv", "txt", "tsv"], key="uploader", on_change=cb_file)
        st.download_button("Descargar plantilla CSV", TEMPLATE_CSV.encode("utf-8"), "plantilla_procesos.csv",
                           "text/csv", key="dl_tpl")
        st.caption("Acepta archivos pequeños o grandes (hasta 500 procesos), con o sin encabezado; separadores "
                   "coma, punto y coma, tabulador o espacios. El control de cantidad usa los primeros N procesos.")
        if ss.file_err:
            st.error(ss.file_err)
        for w in ss.file_warn:
            st.warning(w)
        if ss.file_df is not None:
            if n > len(ss.file_df):
                st.warning(f"El archivo tiene {len(ss.file_df)} procesos; se usarán todos.")
            raw = ss.file_df.iloc[:int(n)]
            st.success(f"Archivo cargado: {len(ss.file_df)} procesos (usando {len(raw)}).")
            wide(st.dataframe, raw, hide_index=True, height=min(300, 60 + 35 * len(raw)))
    else:
        g1, g2, g3 = st.columns([2, 1, 1])
        g1.selectbox("Perfil de carga", PROFILES, key="rnd_profile")
        g2.number_input("Semilla (0 = aleatoria)", min_value=0, max_value=10 ** 6, value=0, step=1, key="rnd_seed")
        g3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        g3.button("Generar carga", on_click=cb_random, key="btn_rnd", type="primary")
        st.caption("El perfil ajusta las distribuciones de llegada y ráfaga. La tabla generada queda editable en el modo Manual.")

    if raw is None or len(raw) == 0:
        st.info("Defina o cargue una carga de trabajo.")
        return None
    work, warns = clean_workload(raw)
    for w in warns:
        st.warning(w)
    if work.empty:
        st.error("No hay procesos válidos.")
        return None
    return work


def algorithm_config():
    st.subheader("2. Algoritmo de planificación")
    a1, a2, a3, a4 = st.columns(4)
    label = a1.selectbox("Algoritmo", list(ALGOS.values()), index=3, key="algo_sel")
    algo = [k for k, v in ALGOS.items() if v == label][0]
    quantum = a2.number_input("Cuanto q (Round Robin)", 1, 100, 4, 1, key="rr_q", disabled=(algo != "RR"))
    cs_cost = a3.number_input("Costo de cada cambio de contexto (u.t.)", 0, 10, 0, 1, key="cs_cost")
    low_is_high = a4.radio("Prioridad", ["Menor número = mayor prioridad", "Mayor número = mayor prioridad"],
                           key="prio_conv", disabled=(algo != "PRIO")).startswith("Menor")
    b1, b2, b3, b4 = st.columns(4)
    io_on = b1.checkbox("Simular 1 operación de E/S por proceso (estado Bloqueado)", value=False, key="io_on")
    io_len = b2.number_input("Duración de la E/S (u.t.)", 1, 20, 2, 1, key="io_len", disabled=not io_on)
    aging = b3.number_input("Aging: subir prioridad cada k u.t. (0 = off)", 0, 50, 0, 1, key="aging",
                            disabled=(algo != "PRIO"))
    te_def = b4.radio("Definición de TE", [TE_QUEUE, TE_COURSE], key="te_def")
    if io_on:
        st.caption("Con E/S: cada proceso de ráfaga mayor o igual a 2 se bloquea tras ejecutar la mitad de su ráfaga y "
                   "vuelve a Preparado al terminar la E/S. TE (cola) descuenta ráfaga y E/S.")
    return {"algo": algo, "quantum": int(quantum), "cs_cost": int(cs_cost), "io_on": bool(io_on),
            "io_len": int(io_len), "aging": int(aging), "low_is_high": bool(low_is_high), "te_def": te_def}


def run_sim(work, cfg, algo=None):
    return simulate(work, algo or cfg["algo"], cfg["quantum"], cfg["cs_cost"], cfg["io_on"], cfg["io_len"],
                    cfg["aging"], cfg["low_is_high"])


def monitor_view(res, t):
    stt, cpu = proc_states(res, t)
    counts = {s: sum(1 for v in stt.values() if v == s) for s in STATES}
    st.markdown(lifecycle_html(counts), unsafe_allow_html=True)
    st.caption("Ciclo de vida: Nuevo -> Preparado -> Ejecución -> (Bloqueado -> Preparado) -> Terminado. "
               "La expropiación devuelve Ejecución -> Preparado.")
    admitted = [i for i, v in stt.items() if v in ("Preparado", "Ejecución", "Bloqueado")]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("CPU", cpu)
    m2.metric("Grado de multiprogramación", len(admitted), help="Procesos admitidos y no terminados")
    m3.metric("Hilos activos", sum(res["threads"][i] for i in admitted),
              help="Hilos de procesos admitidos; comparten el espacio de direcciones de su proceso")
    m4.metric("Cambios de contexto hasta t", sum(1 for s in res["switches"] if s["t"] <= t))
    table = pd.DataFrame([{
        "PID": 1000 + i, "Proceso": res["ids"][i], "Estado": stt[i], "Hilos": res["threads"][i],
        "Prioridad": res["prio"][i], "Ejecutado": executed_until(res, i, t),
        "Restante CPU": res["burst"][i] - executed_until(res, i, t),
    } for i in range(res["n"])])
    wide(st.dataframe, table, hide_index=True, height=min(380, 60 + 35 * len(table)))


def metrics_view(sched, box):
    res, cfg, work = sched["res"], sched["cfg"], sched["work"]
    mt = metrics_table(res, cfg["te_def"])
    sm = summary_stats(mt, res)
    with box:
        st.subheader("5. Métricas automáticas")
        k = st.columns(6)
        k[0].metric("TR promedio", f"{sm['TR prom']:.2f}")
        k[1].metric("TE promedio", f"{sm['TE prom']:.2f}")
        k[2].metric("Varianza de TE", f"{sm['Var TE']:.2f}", help="Equidad: menor varianza = reparto más justo")
        k[3].metric("Desv. estándar TE", f"{sm['Desv TE']:.2f}")
        k[4].metric("Cambios de contexto", sm["CC"], help="Despachos a un proceso distinto del último en ejecutar")
        k[5].metric("Utilización CPU", f"{sm['Util'] * 100:.1f}%")
        k2 = st.columns(6)
        k2[0].metric("T. respuesta prom.", f"{sm['Resp prom']:.2f}")
        k2[1].metric("Expropiaciones", sm["Expropiaciones"])
        k2[2].metric("Tiempo en CC (u.t.)", res["cs_time"])
        k2[3].metric("CPU ociosa (u.t.)", res["idle"])
        k2[4].metric("Throughput", f"{sm['Throughput']:.3f} proc/u.t.")
        k2[5].metric("Makespan", sm["Makespan"])
        wide(st.dataframe, mt, hide_index=True, height=min(420, 60 + 35 * len(mt)))
        st.download_button("Descargar métricas (CSV)", mt.to_csv(index=False).encode("utf-8"),
                           "metricas_planificacion.csv", "text/csv", key="dl_metrics")
        if res["n"] >= 3 and sm["TE max"] >= 2 * max(sm["TE prom"], 1) and sm["TE max"] > 5:
            st.warning(f"Posible inanición o injusticia: {sm['Quién max']} esperó {sm['TE max']} u.t. "
                       "(2 o más veces el promedio). Revise la varianza o active aging en Prioridades.")
        else:
            st.success("Reparto de espera razonablemente equilibrado (sin indicios claros de inanición).")
        with st.expander(f"Registro de cambios de contexto ({len(res['switches'])})"):
            if res["switches"]:
                wide(st.dataframe, pd.DataFrame(res["switches"]), hide_index=True)
            else:
                st.write("No hubo cambios de contexto.")
        with st.expander("Comparar los 5 algoritmos con esta misma carga"):
            rows = []
            for a, lab in ALGOS.items():
                r2 = run_sim(work, cfg, a)
                s2 = summary_stats(metrics_table(r2, cfg["te_def"]), r2)
                rows.append({"Algoritmo": lab, "TR prom": round(s2["TR prom"], 2), "TE prom": round(s2["TE prom"], 2),
                             "Varianza TE": round(s2["Var TE"], 2), "Cambios de contexto": s2["CC"],
                             "Utilización %": round(s2["Util"] * 100, 1)})
            cmp_df = pd.DataFrame(rows)
            wide(st.dataframe, cmp_df, hide_index=True)
            st.caption(f"Menor TE promedio: {cmp_df.loc[cmp_df['TE prom'].idxmin(), 'Algoritmo']}. "
                       f"Mayor equidad (menor varianza): {cmp_df.loc[cmp_df['Varianza TE'].idxmin(), 'Algoritmo']}. "
                       f"Menos cambios de contexto: {cmp_df.loc[cmp_df['Cambios de contexto'].idxmin(), 'Algoritmo']}.")


def parallelism_view(res, box):
    ms = int(res["makespan"])
    with box:
        with st.expander("Concurrencia (1 CPU) vs. paralelismo (k núcleos)"):
            cores = st.slider("Núcleos hipotéticos k", 1, 16, 4, key="cores_k")
            total = sum(res["burst"])
            lb = max(min(res["arr"]) + math.ceil(total / cores), max(a + b for a, b in zip(res["arr"], res["burst"])))
            c1, c2, c3 = st.columns(3)
            c1.metric("Makespan con 1 CPU (concurrencia)", ms)
            c2.metric(f"Cota inferior con {cores} núcleos (paralelismo)", lb)
            c3.metric("Aceleración máxima teórica", f"{ms / lb:.2f}×")
            st.caption("Con 1 CPU los procesos se intercalan (pseudo-paralelismo); con k núcleos pueden ejecutarse "
                       "simultáneamente. Cota: max(primera llegada + ceil(trabajo total / k), max(TLL + ráfaga)).")


def show_results(sched, animate, delay_ms):
    res = sched["res"]
    ms = int(res["makespan"])
    st.subheader("4. Diagramas de Gantt")
    status = st.empty()
    ph_lanes = st.empty() if res["n"] <= 60 else None
    if ph_lanes is None:
        st.info("Con más de 60 procesos se omiten los carriles individuales para mantener la legibilidad.")
    ph_uni = st.empty()
    metrics_box = st.container()
    st.subheader("6. Monitor del sistema (software)")
    mon_head = st.container()
    mon_ph = st.empty()
    tl_ph = st.empty()
    extra_box = st.container()

    def draw_gantt(t):
        view = clip_result(res, t) if t < ms else res
        if ph_lanes is not None:
            wide(ph_lanes.plotly_chart, gantt_lanes(view))
        wide(ph_uni.plotly_chart, gantt_unified(view))

    def draw_monitor(t):
        with mon_ph.container():
            monitor_view(res, t)

    if animate:
        frames = min(ms, 100)
        ticks = sorted({max(1, math.ceil(ms * k / frames)) for k in range(1, frames + 1)})
        for t in [0] + ticks:
            status.caption(f"Simulación en curso: t = {t} de {ms} u.t.")
            draw_gantt(t)
            draw_monitor(t)
            time.sleep(delay_ms / 1000)
        status.caption(f"Simulación completada: {ms} u.t.")
    else:
        draw_gantt(ms)
        status.caption(f"Simulación completada: {ms} u.t.")

    metrics_view(sched, metrics_box)
    with mon_head:
        t_obs = st.slider("Instante de observación t (u.t.)", 0, ms, ms, key=f"mon_t_{sched['id']}")
    if not animate or t_obs != ms:
        draw_monitor(t_obs)
    wide(tl_ph.plotly_chart, state_timeline(res))
    parallelism_view(res, extra_box)


def tab_scheduler():
    init_state()
    theory_scheduler()
    work = load_workload()
    if work is None:
        return
    cfg = algorithm_config()
    st.subheader("3. Ejecución")
    b1, b2, b3 = st.columns([2, 1, 1])
    start = b1.button("Iniciar simulación de procesos", type="primary", key="sim_start")
    animate = b2.checkbox("Animar la ejecución", value=True, key="anim_on")
    delay = b3.number_input("Duración por paso (ms)", 20, 2000, 120, 10, key="anim_ms", disabled=not animate)
    sig = (work.to_csv(index=False), tuple(sorted(cfg.items())))
    if start:
        st.session_state.sched = {"res": run_sim(work, cfg), "cfg": cfg, "work": work, "sig": sig,
                                  "id": time.time_ns()}
    sched = st.session_state.get("sched")
    if sched is None:
        st.info("Los datos están listos. Pulse Iniciar simulación de procesos para ejecutar la planificación.")
        return
    if sched["sig"] != sig:
        st.warning("Los datos o parámetros cambiaron desde la última simulación. Pulse Iniciar simulación de "
                   "procesos para actualizar los resultados.")
    show_results(sched, bool(animate and start), int(delay))
