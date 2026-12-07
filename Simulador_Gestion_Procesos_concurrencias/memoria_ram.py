import math
import re
import time
from collections import deque

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from render_svg import render_mem_map, render_mem_timeline, svg_img, wide

JCOLS = ["ID", "Tamaño", "Llegada", "Estancia", "Prioridad"]
FITS = {"first": "Primer ajuste (First-Fit)", "best": "Mejor ajuste (Best-Fit)", "worst": "Peor ajuste (Worst-Fit)"}
POLICIES = {"FCFS": "FCFS", "SJF": "SJF", "SRTF": "SRTF", "RR": "Round Robin", "PRIO": "Prioridades"}
SCHEMES = {"fixed": "Particiones fijas", "dynamic": "Particiones dinámicas"}
QUEUES = {"per": "Una cola por partición", "general": "Cola general"}
MODELS = {"stay": "Estancia fija en memoria (como en el taller)", "cpu": "CPU única compartida entre los residentes"}
TICK = 10

CFG_KEYS = ("mem_so", "mem_user", "mem_scheme", "mem_parts", "mem_fit", "mem_policy", "mem_queue", "mem_model")

PRESETS = {
    "Taller de clase (fijas 4-10-16, FCFS, peor ajuste)": {
        "jobs": [("1", 4, 0.0, 0.3, 1), ("2", 2, 0.0, 0.1, 1), ("3", 7, 0.0, 0.5, 1),
                 ("4", 15, 0.0, 0.4, 1), ("5", 8, 0.0, 0.8, 1), ("6", 12, 0.0, 0.2, 1)],
        "cfg": {"mem_so": 10, "mem_user": 30, "mem_scheme": SCHEMES["fixed"], "mem_parts": "4, 10, 16",
                "mem_fit": FITS["worst"], "mem_policy": POLICIES["FCFS"], "mem_queue": QUEUES["per"],
                "mem_model": MODELS["stay"]},
    },
    "Fijas con cola general (mejor ajuste, SJF)": {
        "jobs": [("1", 4, 0.0, 0.3, 2), ("2", 2, 0.0, 0.1, 1), ("3", 7, 0.1, 0.5, 3),
                 ("4", 15, 0.1, 0.4, 2), ("5", 8, 0.2, 0.8, 1), ("6", 12, 0.3, 0.2, 2)],
        "cfg": {"mem_so": 10, "mem_user": 30, "mem_scheme": SCHEMES["fixed"], "mem_parts": "4, 10, 16",
                "mem_fit": FITS["best"], "mem_policy": POLICIES["SJF"], "mem_queue": QUEUES["general"],
                "mem_model": MODELS["stay"]},
    },
    "Dinámicas con fragmentación externa (primer ajuste)": {
        "jobs": [("J1", 8, 0.0, 0.3, 1), ("J2", 6, 0.0, 1.2, 1), ("J3", 8, 0.0, 0.4, 1),
                 ("J4", 8, 0.0, 1.2, 1), ("J5", 14, 0.1, 0.5, 1)],
        "cfg": {"mem_so": 10, "mem_user": 30, "mem_scheme": SCHEMES["dynamic"], "mem_parts": "4, 10, 16",
                "mem_fit": FITS["first"], "mem_policy": POLICIES["FCFS"], "mem_queue": QUEUES["general"],
                "mem_model": MODELS["stay"]},
    },
    "Dinámicas con CPU compartida (Round Robin, mejor ajuste)": {
        "jobs": [("A", 6, 0.0, 0.8, 1), ("B", 9, 0.0, 0.5, 2), ("C", 5, 0.1, 0.6, 1),
                 ("D", 12, 0.2, 0.4, 3), ("E", 7, 0.3, 0.7, 1)],
        "cfg": {"mem_so": 10, "mem_user": 30, "mem_scheme": SCHEMES["dynamic"], "mem_parts": "4, 10, 16",
                "mem_fit": FITS["best"], "mem_policy": POLICIES["RR"], "mem_queue": QUEUES["general"],
                "mem_model": MODELS["cpu"]},
    },
}


def jobs_df(rows):
    return pd.DataFrame(rows, columns=JCOLS)


def parse_parts(text):
    vals = [int(v) for v in re.split(r"[,\s;]+", text.strip()) if v]
    if not vals or any(v <= 0 for v in vals):
        raise ValueError("Ingrese tamaños enteros positivos separados por coma, por ejemplo: 4, 10, 16.")
    return vals


def clean_jobs(df):
    warns = []
    d = df.copy()
    for c in ("Tamaño", "Llegada", "Estancia", "Prioridad"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    bad = (d["Tamaño"].isna() | d["Llegada"].isna() | d["Estancia"].isna() |
           (d["Tamaño"] < 1) | (d["Llegada"] < 0) | (d["Estancia"] < 0.1))
    if bad.any():
        warns.append(
            f"Se descartaron {int(bad.sum())} trabajo(s) con tamaño menor a 1 K, llegada negativa o estancia menor a 0,1 s."
        )
        d = d[~bad]
    seen, ids = {}, []
    for i, v in enumerate(d["ID"].astype(str).str.strip().tolist()):
        v = v if v and v.lower() != "nan" else f"J{i + 1}"
        if v in seen:
            seen[v] += 1
            v = f"{v}_{seen[v]}"
        else:
            seen[v] = 0
        ids.append(v)
    jobs = []
    for i, (_, r) in enumerate(d.iterrows()):
        jobs.append({
            "id": ids[i],
            "size": int(round(r["Tamaño"])),
            "arr": int(round(r["Llegada"] * TICK)),
            "stay": max(1, int(round(r["Estancia"] * TICK))),
            "prio": 1 if pd.isna(r["Prioridad"]) else int(r["Prioridad"]),
        })
    return jobs, warns


def simulate_memory(jobs, cfg, max_ticks=20000):
    so, fixed = cfg["so"], cfg["scheme"] == "fixed"
    per_queue = fixed and cfg["queue"] == "per"
    fit, policy, model, quantum = cfg["fit"], cfg["policy"], cfg["model"], cfg["quantum"]
    if fixed:
        blocks, addr = [], so
        for s in cfg["parts"]:
            blocks.append({"start": addr, "size": s, "job": None, "used": 0})
            addr += s
        user = sum(cfg["parts"])
        biggest = max(cfg["parts"])
    else:
        user = cfg["user"]
        blocks = [{"start": so, "size": user, "job": None, "used": 0}]
        biggest = user
    total = so + user
    n = len(jobs)
    rem = [j["stay"] for j in jobs]
    state = ["new"] * n
    start_t, fin_t, where, fi_at, part_of = [None] * n, [None] * n, [None] * n, [0] * n, [None] * n
    queues = {pi: [] for pi in range(len(blocks))} if per_queue else {}
    general = []
    rr = deque()
    cpu = {"cur": None, "q": 0}

    def okey(i):
        j = jobs[i]
        if policy in ("SJF", "SRTF"):
            return (rem[i], j["arr"], i)
        if policy == "PRIO":
            return (j["prio"], j["arr"], i)
        return (j["arr"], i)

    def choose(cands):
        if fit == "first":
            return min(cands, key=lambda c: c[1]["start"])
        if fit == "best":
            return min(cands, key=lambda c: (c[1]["size"], c[1]["start"]))
        return max(cands, key=lambda c: (c[1]["size"], -c[1]["start"]))

    def place(i, bi, t):
        blk = blocks[bi]
        size = jobs[i]["size"]
        r = blk["size"] - size
        if not fixed and r > 0 and r >= max(1, cfg["min_split"]):
            blocks.insert(bi + 1, {"start": blk["start"] + size, "size": r, "job": None, "used": 0})
            blk["size"] = size
        blk["job"], blk["used"] = i, size
        state[i], start_t[i] = "run", t
        where[i] = f"Partición de {blk['size']} K" if fixed else f"Dirección {blk['start']} K"
        fi_at[i] = blk["size"] - size
        part_of[i] = blk["size"] if fixed else None
        rr.append(i)

    def release(i):
        for blk in blocks:
            if blk["job"] == i:
                blk["job"], blk["used"] = None, 0
        if not fixed:
            k = 0
            while k < len(blocks) - 1:
                if blocks[k]["job"] is None and blocks[k + 1]["job"] is None:
                    blocks[k]["size"] += blocks[k + 1]["size"]
                    del blocks[k + 1]
                else:
                    k += 1

    def allocate(t):
        if per_queue:
            for pi, blk in enumerate(blocks):
                if blk["job"] is None and queues[pi]:
                    i = min(queues[pi], key=okey)
                    queues[pi].remove(i)
                    place(i, pi, t)
        else:
            for i in sorted(general, key=okey):
                cands = [(bi, b) for bi, b in enumerate(blocks) if b["job"] is None and b["size"] >= jobs[i]["size"]]
                if cands:
                    general.remove(i)
                    place(i, choose(cands)[0], t)
                elif not cfg["skip"]:
                    break

    def pick_cpu(residents):
        cur = cpu["cur"]
        if not residents:
            cpu["cur"] = None
            return None
        if policy == "FCFS":
            if cur is None or state[cur] != "run":
                cur = min(residents, key=lambda i: (jobs[i]["arr"], i))
        elif policy == "SJF":
            if cur is None or state[cur] != "run":
                cur = min(residents, key=lambda i: (rem[i], jobs[i]["arr"], i))
        elif policy == "SRTF":
            cur = min(residents, key=lambda i: (rem[i], 0 if i == cur else 1, jobs[i]["arr"], i))
        elif policy == "PRIO":
            cur = min(residents, key=lambda i: (jobs[i]["prio"], 0 if i == cur else 1, jobs[i]["arr"], i))
        else:
            if cur is None or state[cur] != "run":
                cur, cpu["q"] = rr[0], 0
            elif cpu["q"] >= quantum:
                rr.rotate(-1)
                cur, cpu["q"] = rr[0], 0
            cpu["q"] += 1
        cpu["cur"] = cur
        return cur

    order = sorted(range(n), key=lambda i: (jobs[i]["arr"], i))
    snaps, t = [], 0
    while t < max_ticks:
        for i in order:
            if state[i] == "new" and jobs[i]["arr"] <= t:
                if jobs[i]["size"] > biggest:
                    state[i] = "rejected"
                    continue
                state[i] = "wait"
                if per_queue:
                    cands = [(bi, b) for bi, b in enumerate(blocks) if b["size"] >= jobs[i]["size"]]
                    queues[choose(cands)[0]].append(i)
                else:
                    general.append(i)
        allocate(t)
        waiting = list(general) + [i for q in queues.values() for i in q]
        minw = min((jobs[i]["size"] for i in waiting), default=None)
        sblocks = [{"start": b["start"], "size": b["size"], "job": b["job"], "used": b["used"],
                    "fe": b["job"] is None and minw is not None and b["size"] < minw} for b in blocks]
        used = sum(b["used"] for b in sblocks)
        fi = sum(b["size"] - b["used"] for b in sblocks if b["job"] is not None)
        free = sum(b["size"] for b in sblocks if b["job"] is None)
        fe = sum(b["size"] for b in sblocks if b["fe"])
        largest = max((b["size"] for b in sblocks if b["job"] is None), default=0)
        done_ids = [i for i in range(n) if state[i] == "done"]
        mean_tr = (sum(fin_t[i] - jobs[i]["arr"] for i in done_ids) / len(done_ids) / TICK) if done_ids else None
        qview = ([(f"Partición {blocks[pi]['size']} K", [jobs[i]["id"] for i in sorted(q, key=okey)])
                  for pi, q in queues.items()] if per_queue
                 else [("Cola general", [jobs[i]["id"] for i in sorted(general, key=okey)])])
        residents = [i for i in range(n) if state[i] == "run"]
        runner = pick_cpu(residents) if model == "cpu" else None
        snaps.append({
            "blocks": sblocks, "occupied": so + used, "free": free, "fi": fi, "fe": fe, "largest": largest,
            "waiting": len(waiting), "finished": len(done_ids), "mean_tr": mean_tr, "queues": qview,
            "running": None if runner is None else jobs[runner]["id"],
        })
        for i in (residents if model == "stay" else ([runner] if runner is not None else [])):
            rem[i] -= 1
        t += 1
        for i in residents:
            if rem[i] == 0:
                state[i], fin_t[i] = "done", t
                release(i)
                if i in rr:
                    rr.remove(i)
        if all(s in ("done", "rejected") for s in state):
            break

    rows = []
    for i, j in enumerate(jobs):
        rows.append({
            "ID": j["id"], "Tamaño (K)": j["size"], "Llegada (s)": j["arr"] / TICK, "Estancia (s)": j["stay"] / TICK,
            "Partición / dirección": where[i] if where[i] else "-",
            "Inicio en memoria (s)": None if start_t[i] is None else start_t[i] / TICK,
            "Fin (s)": None if fin_t[i] is None else fin_t[i] / TICK,
            "Retorno (s)": None if fin_t[i] is None else (fin_t[i] - j["arr"]) / TICK,
            "Espera en cola (s)": None if start_t[i] is None else (start_t[i] - j["arr"]) / TICK,
            "F.I. al asignar (K)": fi_at[i] if start_t[i] is not None else None,
            "Estado": "Rechazado (no cabe en ninguna partición)" if state[i] == "rejected"
            else ("Terminado" if state[i] == "done" else "Sin terminar"),
        })
    table = pd.DataFrame(rows)
    ok = table.dropna(subset=["Retorno (s)"])
    return {
        "snaps": snaps, "jobs": jobs, "so": so, "user": user, "total": total, "fixed": fixed, "table": table,
        "mean_tr": float(ok["Retorno (s)"].mean()) if len(ok) else None,
        "mean_wait": float(ok["Espera en cola (s)"].mean()) if len(ok) else None,
        "T": len(snaps), "cfg": cfg,
    }


def _bump_cfg_ver():
    ss = st.session_state
    ss.mem_cfg_ver = ss.get("mem_cfg_ver", 0) + 1


def _wkey(base):
    return f"{base}_{st.session_state.get('mem_cfg_ver', 0)}"


def _sync_widget(key_name, default_val, valid_options=None):
    ss = st.session_state
    val = ss.get(key_name, default_val)
    if valid_options is not None and val not in valid_options:
        val = default_val
    ss[key_name] = val
    return val


def mem_init():
    ss = st.session_state
    ss.setdefault("mem_cfg_ver", 0)
    if "mem_base" not in ss:
        name = list(PRESETS)[0]
        df = jobs_df(PRESETS[name]["jobs"])
        ss.mem_base, ss.mem_cur, ss.mem_ver = df, df, 0
        ss.mem_n = len(df)
        for k, v in PRESETS[name]["cfg"].items():
            ss[k] = v


def cb_mem_preset():
    ss = st.session_state
    p = PRESETS[ss.mem_preset_sel]
    df = jobs_df(p["jobs"])
    ss.mem_base, ss.mem_cur = df, df
    ss.mem_ver += 1
    ss.mem_n = len(df)
    for k, v in p["cfg"].items():
        ss[k] = v
    _bump_cfg_ver()


def cb_mem_random():
    ss = st.session_state
    rng = np.random.default_rng(int(ss.mem_seed) if int(ss.mem_seed) > 0 else None)
    n = int(ss.mem_n)
    arr = np.sort(rng.integers(0, int(ss.mem_arr_max * TICK) + 1, n)) / TICK
    rows = [
        (
            f"J{i + 1}",
            int(rng.integers(1, int(ss.mem_size_max) + 1)),
            float(arr[i]),
            float(rng.integers(1, int(ss.mem_stay_max * TICK) + 1) / TICK),
            int(rng.integers(1, 6)),
        )
        for i in range(n)
    ]
    df = jobs_df(rows)
    ss.mem_base, ss.mem_cur = df, df
    ss.mem_ver += 1


def resize_jobs(df, n):
    df = df.reset_index(drop=True).copy()
    if len(df) >= n:
        return df.iloc[:n].reset_index(drop=True)
    last = float(pd.to_numeric(df["Llegada"], errors="coerce").fillna(0).max()) if len(df) else 0.0
    rows = [(f"J{k + 1}", 4, round(last + 0.1 * (k - len(df) + 1), 1), 0.3, 1) for k in range(len(df), n)]
    return pd.concat([df, jobs_df(rows)], ignore_index=True)


def theory_memory():
    with st.expander("Marco teórico aplicado en este apartado"):
        st.markdown(
            """
- **Particiones fijas**: la memoria disponible se divide en bloques de tamaño constante. Un trabajo ocupa una partición completa;
  la parte no usada es **fragmentación interna (F.I.)**. Puede haber una cola por partición o una cola general.
- **Particiones dinámicas**: cada trabajo recibe exactamente su tamaño en un hueco; al terminar, los huecos contiguos se fusionan.
  Solo hay F.I. si el residuo es menor que el tamaño mínimo de división configurado.
- **Políticas de ajuste**: *Primer ajuste* (primer bloque libre por dirección que cabe), *Mejor ajuste* (el menor que cabe) y
  *Peor ajuste* (el mayor disponible).
- **Fragmentación externa (F.E.)**: memoria libre que existe, pero cuyos bloques son todos menores que el trabajo en espera más pequeño.
- **Políticas de atención de trabajos**: FCFS (llegada), SJF y SRTF (menor estancia o menor tiempo restante), Prioridades (menor número primero)
  y Round Robin (orden de llegada con cuanto cuando se comparte la CPU).
- **Indicadores**: Ocupado = S.O. + parte útil de los trabajos; Libre = bloques sin trabajo; F.I. = sobrante dentro de bloques asignados;
  F.E. = parte de Libre inutilizable por los trabajos en espera. Ocupado + Libre + F.I. = memoria total, y cada valor se expresa
  en K y como porcentaje de la memoria total (S.O. incluido).
            """
        )


def mem_jobs_section():
    ss = st.session_state
    st.subheader("1. Trabajos")
    c1, c2 = st.columns([1, 3])
    n = c1.number_input("Cantidad de trabajos", 1, 200, step=1, key="mem_n")
    c2.selectbox("Casos de prueba", list(PRESETS), key="mem_preset_sel")
    c2.button("Cargar caso", on_click=cb_mem_preset, key="mem_btn_preset")
    if len(ss.mem_cur) != n:
        new = resize_jobs(ss.mem_cur, int(n))
        ss.mem_base, ss.mem_cur = new, new
        ss.mem_ver += 1
    cfg = {
        "ID": st.column_config.TextColumn("N.º de trabajo", required=True),
        "Tamaño": st.column_config.NumberColumn("Memoria (K)", min_value=1, step=1, format="%d"),
        "Llegada": st.column_config.NumberColumn("Llegada (s)", min_value=0.0, step=0.1, format="%.1f"),
        "Estancia": st.column_config.NumberColumn("Tiempo de estancia en memoria (s)", min_value=0.1, step=0.1, format="%.1f"),
        "Prioridad": st.column_config.NumberColumn("Prioridad", step=1, format="%d"),
    }
    edited = wide(st.data_editor, ss.mem_base, key=f"mem_ed_{ss.mem_ver}", num_rows="fixed", hide_index=True,
                  column_config=cfg)
    ss.mem_cur = edited
    with st.expander("Generador aleatorio"):
        g = st.columns(5)
        g[0].number_input("Tamaño máximo (K)", 1, 200, 16, 1, key="mem_size_max")
        g[1].number_input("Llegada máxima (s)", 0.0, 60.0, 1.0, 0.1, key="mem_arr_max")
        g[2].number_input("Estancia máxima (s)", 0.1, 60.0, 1.0, 0.1, key="mem_stay_max")
        g[3].number_input("Semilla (0 = aleatoria)", 0, 10 ** 6, 0, 1, key="mem_seed")
        g[4].markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        g[4].button("Generar trabajos", on_click=cb_mem_random, key="mem_btn_rnd")
    jobs, warns = clean_jobs(edited)
    for w in warns:
        st.warning(w)
    if not jobs:
        st.error("No hay trabajos válidos.")
        return None
    return jobs


def mem_config_section():
    ss = st.session_state
    st.subheader("2. Memoria y políticas")

    so_val = _sync_widget("mem_so", 10)
    scheme_opts = list(SCHEMES.values())
    scheme_val = _sync_widget("mem_scheme", SCHEMES["fixed"], scheme_opts)
    parts_val = _sync_widget("mem_parts", "4, 10, 16")
    user_val = _sync_widget("mem_user", 30)

    a = st.columns(4)
    so = a[0].number_input("Memoria del S.O. (K)", 0, 4096, value=int(so_val), step=1, key=_wkey("mem_so"))
    ss.mem_so = int(so)

    scheme_lbl = a[1].radio("Esquema de particiones", scheme_opts, index=scheme_opts.index(scheme_val),
                            key=_wkey("mem_scheme"))
    ss.mem_scheme = scheme_lbl
    scheme = [k for k, v in SCHEMES.items() if v == scheme_lbl][0]

    parts, user = None, None
    if scheme == "fixed":
        txt = a[2].text_input("Particiones fijas (K, separadas por coma)", value=str(parts_val), key=_wkey("mem_parts"))
        ss.mem_parts = txt
        try:
            parts = parse_parts(txt)
        except ValueError as e:
            st.error(str(e))
            return None
        a[3].metric("Memoria libre total", f"{sum(parts)} K")
        user = sum(parts)
    else:
        user = a[2].number_input("Memoria libre para trabajos (K)", 1, 4096, value=int(user_val), step=1,
                               key=_wkey("mem_user"))
        ss.mem_user = int(user)
        a[3].metric("Memoria total", f"{so + user} K")

    fit_opts = list(FITS.values())
    fit_val = _sync_widget("mem_fit", FITS["first"], fit_opts)
    pol_opts = list(POLICIES.values())
    pol_val = _sync_widget("mem_policy", POLICIES["FCFS"], pol_opts)
    q_opts = list(QUEUES.values())
    q_val = _sync_widget("mem_queue", QUEUES["per"], q_opts)
    model_opts = list(MODELS.values())
    model_val = _sync_widget("mem_model", MODELS["stay"], model_opts)

    b = st.columns(4)
    fit_lbl = b[0].selectbox("Política de gestión de memoria", fit_opts, index=fit_opts.index(fit_val),
                             key=_wkey("mem_fit"))
    ss.mem_fit = fit_lbl
    fit = [k for k, v in FITS.items() if v == fit_lbl][0]

    pol_lbl = b[1].selectbox("Política de planificación de trabajos", pol_opts, index=pol_opts.index(pol_val),
                             key=_wkey("mem_policy"))
    ss.mem_policy = pol_lbl
    policy = [k for k, v in POLICIES.items() if v == pol_lbl][0]

    q_lbl = b[2].radio("Esquema de colas", q_opts, index=q_opts.index(q_val),
                       key=_wkey("mem_queue"), disabled=(scheme != "fixed"))
    ss.mem_queue = q_lbl
    queue = [k for k, v in QUEUES.items() if v == q_lbl][0] if scheme == "fixed" else "general"

    model_lbl = b[3].radio("Ejecución de los trabajos", model_opts, index=model_opts.index(model_val),
                           key=_wkey("mem_model"))
    ss.mem_model = model_lbl
    model = [k for k, v in MODELS.items() if v == model_lbl][0]

    c = st.columns(3)
    quantum = c[0].number_input("Cuanto (décimas de segundo, Round Robin)", 1, 100, 2, 1, key="mem_quantum",
                                disabled=not (policy == "RR" and model == "cpu"))
    min_split = c[1].number_input("Residuo mínimo para dividir un hueco (K)", 0, 4096, 0, 1, key="mem_min_split",
                                  disabled=(scheme != "dynamic"),
                                  help="Si el residuo es menor, se entrega el hueco completo y el sobrante es fragmentación interna")
    skip = c[2].checkbox("Permitir que un trabajo posterior ocupe memoria si el primero no cabe", True, key="mem_skip",
                         disabled=(scheme == "fixed" and queue == "per"))
    st.caption(
        "Con una cola por partición, cada trabajo se asigna a su partición al llegar según la política de ajuste y espera en ella. "
        "Con estancia fija, cada trabajo permanece en memoria exactamente su tiempo de estancia; con CPU compartida, "
        "solo avanza el trabajo que la política de planificación elige entre los residentes. Resolución temporal: 0,1 s."
    )
    return {
        "so": int(so), "user": int(user), "scheme": scheme, "parts": tuple(parts) if parts else (),
        "fit": fit, "policy": policy, "queue": queue, "model": model, "quantum": int(quantum),
        "min_split": int(min_split), "skip": bool(skip),
    }


def indicators_table(sim, snap):
    tot = sim["total"]
    rows = [
        ("Ocupado (S.O. + trabajos)", snap["occupied"]),
        ("Libre", snap["free"]),
        ("Fragmentación interna (F.I.)", snap["fi"]),
        ("Fragmentación externa (F.E.)", snap["fe"]),
    ]
    return pd.DataFrame({
        "Indicador": [r[0] for r in rows],
        "Espacio (K)": [r[1] for r in rows],
        "Porcentaje (%)": [round(100 * r[1] / tot, 1) for r in rows],
    })


def state_view(sim, k):
    snap = sim["snaps"][k]
    ids = [j["id"] for j in sim["jobs"]]
    left, right = st.columns([1, 2])
    left.markdown(svg_img(render_mem_map(snap, sim["so"], sim["user"], ids), 320), unsafe_allow_html=True)
    with right:
        st.markdown(
            f"**Instante t = {(k + 1) / TICK:.1f} s**"
            + (f"  |  CPU: {snap['running']}" if sim["cfg"]["model"] == "cpu" else "")
        )
        wide(st.dataframe, indicators_table(sim, snap), hide_index=True)
        m = st.columns(3)
        m[0].metric("Retorno medio hasta t", "-" if snap["mean_tr"] is None else f"{snap['mean_tr']:.3f} s")
        m[1].metric("Mayor bloque libre", f"{snap['largest']} K")
        m[2].metric("Trabajos terminados", f"{snap['finished']} de {len(sim['jobs'])}")
        for label, q in snap["queues"]:
            st.caption(f"{label}: " + (", ".join(q) if q else "vacía"))


def summary_view(sim, box):
    snaps = sim["snaps"]
    T = len(snaps)
    tot = sim["total"]
    with box:
        st.subheader("5. Resultados")
        avg = lambda key: sum(s[key] for s in snaps) / T
        m = st.columns(6)
        m[0].metric("Tiempo de retorno medio", "-" if sim["mean_tr"] is None else f"{sim['mean_tr']:.3f} s")
        m[1].metric("Espera media en cola", "-" if sim["mean_wait"] is None else f"{sim['mean_wait']:.3f} s")
        m[2].metric("Duración total", f"{T / TICK:.1f} s")
        m[3].metric("Ocupación media", f"{100 * avg('occupied') / tot:.1f} %")
        m[4].metric("F.I. media", f"{100 * avg('fi') / tot:.1f} % ({avg('fi'):.1f} K)")
        m[5].metric("F.E. media", f"{100 * avg('fe') / tot:.1f} % ({avg('fe'):.1f} K)")
        xs = [(k + 1) / TICK for k in range(T)]
        fig = go.Figure()
        for key, name, color in (("occupied", "Ocupado", "#2563eb"), ("free", "Libre", "#16a34a"),
                                 ("fi", "F.I.", "#be185d"), ("fe", "F.E.", "#ea580c")):
            fig.add_trace(go.Scatter(
                x=xs, y=[100 * s[key] / tot for s in snaps], mode="lines", name=name,
                line=dict(color=color, shape="hv"),
            ))
        fig.update_layout(
            height=300, margin=dict(l=10, r=10, t=30, b=40), title="Indicadores de memoria en el tiempo",
            xaxis=dict(title="Tiempo (s)"), yaxis=dict(title="% de la memoria total"),
            legend=dict(orientation="h", y=-0.3),
        )
        wide(st.plotly_chart, fig, key="mem_evol")
        wide(st.dataframe, sim["table"], hide_index=True, height=min(420, 60 + 35 * len(sim["table"])))
        st.download_button(
            "Descargar resultados por trabajo (CSV)", sim["table"].to_csv(index=False).encode("utf-8"),
            "resultados_memoria.csv", "text/csv", key="mem_dl",
        )
        rej = sim["table"][sim["table"]["Estado"].str.startswith("Rechazado")]
        if len(rej):
            st.warning(
                "Trabajos rechazados por ser mayores que toda la memoria disponible o que la partición más grande: "
                + ", ".join(rej["ID"]) + "."
            )


def show_mem_results(sched, animate, delay_ms):
    sim = sched["sim"]
    T = sim["T"]
    st.subheader("4. Evolución de la memoria")
    status = st.empty()
    ph_time = st.empty()
    head = st.container()
    ph_state = st.empty()
    box = st.container()

    def draw_time(upto):
        ph_time.markdown(svg_img(render_mem_timeline(sim, upto, 1100), 1100), unsafe_allow_html=True)

    def draw_state(k):
        with ph_state.container():
            state_view(sim, k)

    if animate:
        frames = min(T, 100)
        ticks = sorted({max(1, math.ceil(T * f / frames)) for f in range(1, frames + 1)})
        for upto in [0] + ticks:
            status.caption(f"Simulación en curso: t = {upto / TICK:.1f} s de {T / TICK:.1f} s")
            draw_time(upto)
            if upto > 0:
                draw_state(upto - 1)
            time.sleep(delay_ms / 1000)
        status.caption(f"Simulación completada: {T / TICK:.1f} s")
    else:
        draw_time(T)
        status.caption(f"Simulación completada: {T / TICK:.1f} s")
    with head:
        st.markdown("**Estado de la memoria en un instante**")
        k_sel = st.select_slider(
            "Instante t", options=list(range(1, T + 1)), value=T,
            format_func=lambda v: f"{v / TICK:.1f} s", key=f"mem_t_{sched['id']}",
        )
    if not animate or k_sel != T:
        draw_state(k_sel - 1)
    summary_view(sim, box)


def tab_memoria():
    mem_init()
    theory_memory()
    jobs = mem_jobs_section()
    if jobs is None:
        return
    cfg = mem_config_section()
    if cfg is None:
        return
    st.subheader("3. Ejecución")
    b1, b2, b3 = st.columns([2, 1, 1])
    start = b1.button("Iniciar simulación de memoria", type="primary", key="mem_start")
    animate = b2.checkbox("Animar la ejecución", value=True, key="mem_anim")
    delay = b3.number_input("Duración por paso (ms)", 20, 2000, 150, 10, key="mem_delay", disabled=not animate)
    sig = (repr(jobs), tuple(sorted(cfg.items())))
    if start:
        st.session_state.mem_sched = {"sim": simulate_memory(jobs, cfg), "sig": sig, "id": time.time_ns()}
    sched = st.session_state.get("mem_sched")
    if sched is None:
        st.info("Los datos están listos. Pulse Iniciar simulación de memoria para ejecutar la gestión de espacio.")
        return
    if sched["sig"] != sig:
        st.warning(
            "Los trabajos o parámetros cambiaron desde la última simulación. Pulse Iniciar simulación de "
            "memoria para actualizar los resultados."
        )
    show_mem_results(sched, bool(animate and start), int(delay))