import os
import random
import sys
import threading
import time
from collections import deque

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from render_svg import (ING, STATE_COLORS, esc, render_barber, render_philosophers, render_prodcons,
                        render_readwriters, render_smokers, svg_img, wide)


KIND_COLORS = {"info": "#1e293b", "cs": "#b91c1c", "wait": "#b45309", "ok": "#15803d",
               "warn": "#c2410c", "error": "#dc2626"}


DIST = [("think", "Procesando"), ("wait", "Esperando"), ("crit", "Sección crítica"),
        ("sleep", "Dormido"), ("done", "Terminado"), ("dead", "Interbloqueado")]


def take(prim, stop, timeout=0.05):
    while not stop.is_set():
        if prim.acquire(timeout=timeout):
            return True
    return False


class Sim:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.done_event = threading.Event()
        self.t0 = time.perf_counter()
        self.t_end = None
        self.threads = []
        self.log = deque(maxlen=60)
        self.status = {}
        self.ops = 0
        self.violations = 0
        self.deadlock = False
        self.wait_sum = 0.0
        self.wait_n = 0
        self.wait_max = 0.0
        self.wait_who = "-"
        self.pending = {}
        self.busy = 0.0
        self.cores = max(1, os.cpu_count() or 1)
        self.last_seen = time.perf_counter()
        self.finished = False
        self.ops_label = "Operaciones acumuladas"
        self.snap = lambda: {}
        self.extra_notes = lambda: []

    def emit(self, actor, msg, kind="info"):
        with self.lock:
            self.log.append((time.perf_counter() - self.t0, actor, msg, kind))

    def count_op(self, n=1):
        with self.lock:
            self.ops += n

    def begin_wait(self, who):
        t = time.perf_counter()
        self.pending[who] = t
        return t

    def record_wait(self, who, secs):
        self.pending.pop(who, None)
        with self.lock:
            self.wait_sum += secs
            self.wait_n += 1
            if secs > self.wait_max:
                self.wait_max, self.wait_who = secs, who

    def work(self, secs):
        time.sleep(secs)
        with self.lock:
            self.busy += secs

    def violation(self, actor, msg):
        with self.lock:
            self.violations += 1
        self.emit(actor, "VIOLACIÓN: " + msg, "error")

    def start(self, targets):
        self.threads = [threading.Thread(target=fn, args=args, daemon=True) for fn, args in targets]
        for th in self.threads:
            th.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        last_ops, last_t = 0, time.perf_counter()
        while not self.stop.is_set():
            time.sleep(0.25)
            now = time.perf_counter()
            if now - self.last_seen > 20 or self.done_event.is_set():
                break
            if not any(th.is_alive() for th in list(self.threads)):
                break
            if self.ops != last_ops:
                last_ops, last_t = self.ops, now
            elif now - last_t > 4.0:
                kinds = [k for k, _ in dict(self.status).values() if k != "done"]
                if kinds and all(k in ("wait", "sleep") for k in kinds):
                    self.deadlock = True
                    self.emit("Sistema", "Sin progreso con todos los hilos bloqueados: deadlock", "error")
                    break
        self.stop.set()
        for th in list(self.threads):
            th.join(1.0)
        for k, (kind, _) in list(self.status.items()):
            if kind != "dead":
                self.status[k] = ("done", "Detenido" if kind != "done" else "Terminado")
        now = time.perf_counter()
        for w, t0 in dict(self.pending).items():
            if now - t0 > self.wait_max:
                self.wait_max, self.wait_who = now - t0, w
        self.pending.clear()
        self.t_end = time.perf_counter()
        self.finished = True

    def metrics(self):
        now = self.t_end if self.t_end else time.perf_counter()
        el = max(now - self.t0, 1e-6)
        with self.lock:
            ops, ws, wn, wm, who, busy, viol = (self.ops, self.wait_sum, self.wait_n, self.wait_max,
                                                self.wait_who, self.busy, self.violations)
        for w, t0 in dict(self.pending).items():
            if now - t0 > wm:
                wm, who = now - t0, w
        counts = {k: 0 for k, _ in DIST}
        for kind, _ in dict(self.status).values():
            kind = "think" if kind == "ok" else kind
            counts[kind] = counts.get(kind, 0) + 1
        return {"elapsed": el, "alive": sum(1 for th in list(self.threads) if th.is_alive()), "ops": ops,
                "tput": ops / el, "viol": viol, "wavg": ws / wn if wn else 0.0, "wmax": wm, "wwho": who,
                "deadlock": self.deadlock, "cpu": min(100.0, 100.0 * busy / (el * self.cores)), "dist": counts}


def launch(key, sim):
    old = st.session_state.get(key)
    if old is not None:
        old.stop.set()
    st.session_state[key] = sim


def halt(key):
    sim = st.session_state.get(key)
    if sim is not None:
        sim.stop.set()


def log_html(events, rows=16):
    lines = []
    for t, actor, msg, kind in events[-rows:]:
        col = KIND_COLORS.get(kind, "#1e293b")
        lines.append(f'<div style="color:{col}"><span style="opacity:.6">[{t:7.2f}s]</span> '
                     f'<b>{esc(actor)}</b> - {esc(msg)}</div>')
    return ('<div style="font-family:Consolas,monospace;font-size:12.3px;line-height:1.45;background:#f8fafc;'
            'border:1px solid #cbd5e1;border-radius:12px;padding:10px;min-height:330px;overflow:auto">'
            + "".join(lines) + "</div>")


def dist_html(counts):
    total = sum(counts.values()) or 1
    bar = "".join(f'<div style="width:{100 * counts[k] / total:.1f}%;background:{STATE_COLORS[k]}"></div>'
                  for k, _ in DIST if counts.get(k))
    leg = "".join(
        f'<span style="margin-right:16px;white-space:nowrap"><span style="display:inline-block;width:10px;height:10px;'
        f'background:{STATE_COLORS[k]};border:1px solid #475569;margin-right:5px"></span>{label}: {counts[k]}'
        f' ({100 * counts[k] / total:.0f}%)</span>' for k, label in DIST if counts.get(k))
    return (f'<div style="display:flex;height:18px;border:1px solid #475569;border-radius:6px;overflow:hidden;'
            f'margin:4px 0 8px 0;background:#e5e7eb">{bar}</div><div style="font-size:13px">{leg}</div>')


def metrics_panel(sim):
    m = sim.metrics()
    a = st.columns(5)
    a[0].metric("Tiempo transcurrido", f"{m['elapsed']:.1f} s")
    a[1].metric("Hilos activos", m["alive"])
    a[2].metric(sim.ops_label, m["ops"])
    a[3].metric("Throughput", f"{m['tput']:.1f} ops/s")
    a[4].metric("Violaciones de exclusión mutua", m["viol"])
    b = st.columns(4)
    b[0].metric("Espera promedio", f"{m['wavg'] * 1000:.0f} ms")
    b[1].metric("Mayor espera registrada", f"{m['wmax'] * 1000:.0f} ms")
    b[1].caption(f"Hilo con el pico: {m['wwho']}")
    b[2].metric("Deadlock", "Detectado" if m["deadlock"] else "No detectado")
    b[3].metric("Uso de CPU simulado", f"{m['cpu']:.1f} %", help=f"Tiempo de trabajo de los hilos sobre {sim.cores} núcleo(s) lógico(s)")
    st.markdown("**Distribución actual de estados de los hilos**")
    st.markdown(dist_html(m["dist"]), unsafe_allow_html=True)
    if m["deadlock"]:
        st.error("Deadlock detectado: existe espera circular entre hilos y ninguno puede avanzar.")
    if m["viol"]:
        st.error(f"{m['viol']} violación(es) de exclusión mutua: hilos simultáneos dentro de una sección crítica "
                 "(condición de carrera).")
    elif m["ops"] > 0:
        st.success("Exclusión mutua respetada: nunca hubo dos hilos a la vez en la sección crítica.")
    for level, text in sim.extra_notes():
        getattr(st, level)(text)
    st.caption("Estado de la simulación: " + ("finalizada" if sim.finished else "en ejecución"))


def _panel(sim, render, width, declared_running):
    sim.last_seen = time.perf_counter()
    left, right = st.columns([3, 2])
    left.markdown(svg_img(render(sim.snap()), width), unsafe_allow_html=True)
    with sim.lock:
        events = list(sim.log)
    right.markdown(log_html(events), unsafe_allow_html=True)
    metrics_panel(sim)
    if declared_running and sim.finished:
        st.rerun()


def live_view(key, render, width):
    sim = st.session_state.get(key)
    if sim is None:
        st.info("Configure los parámetros y pulse Iniciar.")
        return
    running = not sim.finished
    if hasattr(st, "fragment"):
        st.fragment(run_every=0.5 if running else None)(_panel)(sim, render, width, running)
    else:
        st.button("Actualizar", key=f"{key}_refresh")
        _panel(sim, render, width, False)


def controls(prefix, key, factory):
    c1, c2, _ = st.columns([1, 1, 4])
    if c1.button("Iniciar", type="primary", key=f"{prefix}_run"):
        launch(key, factory())
    if c2.button("Detener", key=f"{prefix}_stop"):
        halt(key)


def limit_controls(prefix, label, default):
    c1, c2, _ = st.columns([2, 2, 4])
    on = c1.checkbox("Limitar iteraciones", value=False, key=f"{prefix}_limit")
    n = c2.number_input(label, 1, 100000, default, 1, key=f"{prefix}_iters", disabled=not on)
    return on, int(n)


def make_prodcons(B, P, C, items, op_ms, use_mutex, limit):
    sim, op = Sim(), op_ms / 1000
    empty, full, mutex = threading.Semaphore(B), threading.Semaphore(0), threading.Lock()
    buf, inside = [], [0]
    qlock, quota = threading.Lock(), {"left": P * items}
    cnt = {"prod": 0, "cons": 0, "max": 0}
    sim.ops_label = "Operaciones (producir y consumir)"

    def sem_value(s):
        return getattr(s, "_value", 0)

    def snap():
        return {"buf": list(buf), "B": B, "P": P, "C": C, "status": dict(sim.status), "empty": sem_value(empty),
                "full": sem_value(full), "prod": cnt["prod"], "cons": cnt["cons"],
                "mutex": "sin mutex" if not use_mutex else ("ocupado" if mutex.locked() else "libre")}
    sim.snap = snap

    def critical(name, who, t_req, action, msg):
        sim.status[name] = ("wait", "wait(mutex)")
        if use_mutex and not take(mutex, sim.stop):  # Mutex
            return False
        # SECCIÓN CRÍTICA
        inside[0] += 1
        if inside[0] > 1:
            sim.violation(name, f"{inside[0]} hilos simultáneos en la sección crítica")
        sim.status[name] = ("crit", "En sección crítica")
        sim.record_wait(who, time.perf_counter() - t_req)
        action()
        sim.emit(name, msg(), "cs")
        sim.work(op * 0.6)
        inside[0] -= 1
        if use_mutex:
            mutex.release()
        return True

    def producer(k):
        name, who, j = f"P{k + 1}", f"Productor P{k + 1}", 0
        while not sim.stop.is_set() and (not limit or j < items):
            sim.status[name] = ("think", "Produciendo")
            sim.work(random.uniform(0.3, 1.3) * op)
            j += 1
            item = f"{name}.{j}"
            sim.status[name] = ("wait", "wait(vacíos)")
            t_req = sim.begin_wait(who)
            if not take(empty, sim.stop):  # Semáforo: huecos libres
                return

            def put():
                buf.append(item)
                cnt["prod"] += 1
                cnt["max"] = max(cnt["max"], len(buf))
                sim.count_op()
            if not critical(name, who, t_req, put, lambda: f"inserta {item}; búfer {len(buf)}/{B}"):
                return
            full.release()  # Semáforo: ítem disponible
        sim.status[name] = ("done", "Terminado")

    def consumer(k):
        name, who = f"C{k + 1}", f"Consumidor C{k + 1}"
        while not sim.stop.is_set():
            if limit:
                with qlock:
                    if quota["left"] <= 0:
                        break
                    quota["left"] -= 1
            sim.status[name] = ("wait", "wait(llenos)")
            t_req = sim.begin_wait(who)
            if not take(full, sim.stop):  # Semáforo: ítems disponibles
                return
            got = []

            def get():
                got.append(buf.pop(0))
                cnt["cons"] += 1
                sim.count_op()
            if not critical(name, who, t_req, get, lambda: f"retira {got[-1]}; búfer {len(buf)}/{B}"):
                return
            empty.release()  # Semáforo: hueco liberado
            sim.status[name] = ("think", "Consumiendo")
            sim.work(random.uniform(0.3, 1.3) * op)
        sim.status[name] = ("done", "Terminado")

    for k in range(P):
        sim.status[f"P{k + 1}"] = ("think", "Listo")
    for k in range(C):
        sim.status[f"C{k + 1}"] = ("think", "Listo")
    sim.emit("Sistema", f"Inicio: búfer {B}, {P} productores, {C} consumidores", "info")
    sim.start([(producer, (k,)) for k in range(P)] + [(consumer, (k,)) for k in range(C)])
    return sim


PC_CODE = """semáforo vacíos = N;  semáforo llenos = 0;  mutex m;
Productor:  wait(vacíos); lock(m);  insertar(ítem);  unlock(m); signal(llenos);
Consumidor: wait(llenos); lock(m);  retirar(ítem);   unlock(m); signal(vacíos);"""


def ui_prodcons():
    st.markdown("Búfer acotado compartido entre productores y consumidores.")
    c = st.columns(5)
    B = c[0].number_input("Tamaño del búfer", 1, 30, 5, 1, key="pc_B")
    P = c[1].number_input("Productores", 1, 20, 3, 1, key="pc_P")
    C = c[2].number_input("Consumidores", 1, 20, 2, 1, key="pc_C")
    op = c[3].number_input("Duración de operación (ms)", 5, 500, 40, 5, key="pc_op")
    use_mutex = c[4].checkbox("Usar mutex", True, key="pc_mutex", help="Desmarcar para provocar la condición de carrera")
    limit, items = limit_controls("pc", "Ítems por productor", 10)
    with st.expander("Pseudocódigo de sincronización"):
        st.code(PC_CODE, language="text")
    controls("pc", "sim_pc", lambda: make_prodcons(int(B), int(P), int(C), items, int(op), use_mutex, limit))
    live_view("sim_pc", render_prodcons, 900)


def make_readwriters(R, W, rounds, fair, op_ms, limit):
    sim, op = Sim(), op_ms / 1000
    mutex, room, turn = threading.Lock(), threading.Semaphore(1), threading.Lock()
    rc = {"n": 0}
    db = {"ver": 0, "writing": False, "maxr": 0, "reads": 0}
    wmax = {"v": 0.0, "who": "-"}
    sim.ops_label = "Operaciones (lecturas y escrituras)"

    def snap():
        return {"R": R, "W": W, "status": dict(sim.status), "readers": rc["n"], "writing": db["writing"],
                "ver": db["ver"], "fair": fair}
    sim.snap = snap

    def notes():
        out = [("info", f"Máximo de lectores simultáneos: {db['maxr']}. Escrituras realizadas: {db['ver']}.")]
        now = time.perf_counter()
        cand = [(now - t, w) for w, t in dict(sim.pending).items() if w.startswith("Escritor")] + [(wmax["v"], wmax["who"])]
        peak, who = max(cand)
        if not fair and W and peak > 2.0:
            out.append(("warning", f"Posible inanición de escritores: {who} lleva {peak:.2f} s esperando. "
                                   "Pruebe la política equitativa."))
        return out
    sim.extra_notes = notes

    def reader(k):
        name, who, r = f"L{k + 1}", f"Lector L{k + 1}", 0
        while not sim.stop.is_set() and (not limit or r < rounds):
            r += 1
            sim.status[name] = ("think", "Pensando")
            sim.work(random.uniform(0.1, 0.5) * op)
            sim.status[name] = ("wait", "Quiere leer")
            t_req = sim.begin_wait(who)
            if fair:
                if not take(turn, sim.stop):  # Torniquete: no adelanta a un escritor en espera
                    return
                turn.release()
            if not take(mutex, sim.stop):  # Mutex del contador de lectores
                return
            # SECCIÓN CRÍTICA (contador de lectores)
            rc["n"] += 1
            if rc["n"] == 1 and not take(room, sim.stop):  # Semáforo: el primer lector cierra la sala
                mutex.release()
                return
            db["maxr"] = max(db["maxr"], rc["n"])
            sim.status[name] = ("crit", "Leyendo")
            sim.record_wait(who, time.perf_counter() - t_req)
            sim.emit(name, f"entra a leer; lectores simultáneos = {rc['n']}", "cs")
            mutex.release()
            if db["writing"]:
                sim.violation(name, "lectura mientras un escritor escribe")
            sim.work(random.uniform(1.2, 2.2) * op)
            if not take(mutex, sim.stop):
                return
            # SECCIÓN CRÍTICA (contador de lectores)
            rc["n"] -= 1
            db["reads"] += 1
            sim.count_op()
            sim.status[name] = ("think", "Pensando")
            if rc["n"] == 0:
                room.release()  # Semáforo: el último lector abre la sala
                sim.emit(name, "sale; último lector: signal(sala)", "ok")
            mutex.release()
        sim.status[name] = ("done", "Terminado")

    def writer(k):
        name, who, r = f"E{k + 1}", f"Escritor E{k + 1}", 0
        while not sim.stop.is_set() and (not limit or r < rounds):
            r += 1
            sim.status[name] = ("think", "Pensando")
            sim.work(random.uniform(0.5, 1.5) * op)
            sim.status[name] = ("wait", "Quiere escribir")
            t_req = sim.begin_wait(who)
            if fair and not take(turn, sim.stop):  # Mutex torniquete
                return
            if not take(room, sim.stop):  # Semáforo: acceso exclusivo
                if fair:
                    turn.release()
                return
            # SECCIÓN CRÍTICA (escritura exclusiva)
            w = time.perf_counter() - t_req
            sim.record_wait(who, w)
            if w > wmax["v"]:
                wmax["v"], wmax["who"] = w, who
            if rc["n"] > 0 or db["writing"]:
                sim.violation(name, "escritor con lectores o escritor activos")
            db["writing"] = True
            db["ver"] += 1
            sim.status[name] = ("crit", "Escribiendo")
            sim.emit(name, f"escribe en exclusiva: versión v{db['ver']}", "cs")
            sim.work(random.uniform(1.0, 2.0) * op)
            db["writing"] = False
            sim.count_op()
            sim.status[name] = ("think", "Pensando")
            if fair:
                turn.release()
            room.release()
        sim.status[name] = ("done", "Terminado")

    for k in range(R):
        sim.status[f"L{k + 1}"] = ("think", "Listo")
    for k in range(W):
        sim.status[f"E{k + 1}"] = ("think", "Listo")
    sim.emit("Sistema", "Inicio; política " + ("equitativa (torniquete)" if fair else "prioridad a lectores"), "info")
    sim.start([(reader, (k,)) for k in range(R)] + [(writer, (k,)) for k in range(W)])
    return sim


RW_CODE = """mutex m; semáforo sala = 1; lectores = 0;   (versión equitativa: mutex torniquete)
Lector:    [torniquete]  lock(m); lectores++; si lectores==1: wait(sala); unlock(m)
           LEER          lock(m); lectores--; si lectores==0: signal(sala); unlock(m)
Escritor:  [lock(torniquete)] wait(sala)  ESCRIBIR  signal(sala) [unlock(torniquete)]"""


def ui_readwriters():
    st.markdown("Lectores concurrentes con escritores en acceso exclusivo.")
    c = st.columns(4)
    R = c[0].number_input("Lectores", 1, 20, 5, 1, key="rw_R")
    W = c[1].number_input("Escritores", 1, 10, 2, 1, key="rw_W")
    op = c[2].number_input("Duración de operación (ms)", 5, 500, 60, 5, key="rw_op")
    pol = c[3].radio("Política", ["Prioridad a lectores", "Equitativa (torniquete)"], key="rw_pol")
    limit, rounds = limit_controls("rw", "Iteraciones por hilo", 5)
    with st.expander("Pseudocódigo de sincronización"):
        st.code(RW_CODE, language="text")
    controls("rw", "sim_rw", lambda: make_readwriters(int(R), int(W), rounds, pol.startswith("Equit"), int(op), limit))
    live_view("sim_rw", render_readwriters, 900)


PH_STRATEGIES = {
    "naive": "Ingenuo (izquierdo y luego derecho): puede producir deadlock",
    "ordered": "Jerarquía de recursos (menor índice primero)",
    "waiter": "Mesero: máximo N-1 comensales simultáneos",
}


def make_philosophers(N, strategy, rounds, op_ms, sync_start, limit):
    sim, op = Sim(), op_ms / 1000
    forks = [threading.Lock() for _ in range(N)]
    owner, meals, blocked_on = [None] * N, [0] * N, [None] * N
    flag = {"dead": False}
    waiter = threading.Semaphore(max(1, N - 1))
    barrier = threading.Barrier(N) if (sync_start and N > 1) else None
    sim.ops_label = "Comidas acumuladas"

    def snap():
        return {"N": N, "owner": list(owner), "meals": list(meals), "dead": flag["dead"],
                "status": [sim.status.get(f"F{i}", ("think", "")) for i in range(N)]}
    sim.snap = snap

    def notes():
        out = []
        if meals and min(meals) == 0 and sum(meals) > 5 * N:
            out.append(("warning", "Algún filósofo no ha comido: inanición."))
        if flag["dead"]:
            out.append(("info", "Se cumplieron las 4 condiciones: exclusión mutua, retención y espera, "
                                "no expropiación y espera circular."))
        return out
    sim.extra_notes = notes

    def has_cycle(i):
        seen, cur = set(), i
        while cur is not None and cur not in seen:
            seen.add(cur)
            cur = blocked_on[cur]
        return cur is not None

    def phil(i):
        name, who, r = f"F{i}", f"Filósofo F{i}", 0
        left, right = i, (i + 1) % N
        first, second = (min(left, right), max(left, right)) if strategy == "ordered" else (left, right)
        while not sim.stop.is_set() and (not limit or r < rounds):
            sim.status[name] = ("think", "Pensando")
            sim.work(random.uniform(0.2, 0.8) * op)
            if barrier is not None and r == 0:
                try:
                    barrier.wait(timeout=3)
                except threading.BrokenBarrierError:
                    pass
            r += 1
            sim.status[name] = ("wait", "Hambriento")
            t_req = sim.begin_wait(who)
            if strategy == "waiter" and not take(waiter, sim.stop):  # Semáforo del mesero
                return
            if not take(forks[first], sim.stop):  # Mutex del primer tenedor
                return
            owner[first] = i
            sim.emit(name, f"toma el tenedor {first} y espera el {second}", "cs")
            sim.work(op * 0.8)
            got, polls = False, 0
            while not sim.stop.is_set() and not flag["dead"]:
                if forks[second].acquire(timeout=0.05):  # Mutex del segundo tenedor
                    got = True
                    break
                if strategy == "naive":
                    blocked_on[i] = owner[second]
                    polls = polls + 1 if has_cycle(i) else 0
                    if polls >= 3:
                        flag["dead"] = True
                        sim.deadlock = True
                        sim.emit(name, "espera circular detectada: DEADLOCK", "error")
                        break
            blocked_on[i] = None
            if not got or flag["dead"]:
                if got:
                    forks[second].release()
                if flag["dead"]:
                    time.sleep(0.15)
                    sim.status[name] = ("dead", "Interbloqueado")
                owner[first] = None
                forks[first].release()
                return
            # SECCIÓN CRÍTICA (ambos tenedores)
            owner[second] = i
            sim.status[name] = ("crit", "Comiendo")
            if any(sim.status.get(f"F{j}", ("", ""))[0] == "crit" for j in {(i - 1) % N, (i + 1) % N} if j != i):
                sim.violation(name, "comparte tenedor con un vecino que también come")
            meals[i] += 1
            sim.count_op()
            sim.record_wait(who, time.perf_counter() - t_req)
            sim.emit(name, f"come con los tenedores {first} y {second}; comida n.º {meals[i]}", "cs")
            sim.work(op)
            owner[second] = owner[first] = None
            forks[second].release()
            forks[first].release()
            if strategy == "waiter":
                waiter.release()
        sim.status[name] = ("done", "Satisfecho")

    for i in range(N):
        sim.status[f"F{i}"] = ("think", "Listo")
    sim.emit("Sistema", f"Inicio: N = {N}; {PH_STRATEGIES[strategy]}", "info")
    sim.start([(phil, (i,)) for i in range(N)])
    return sim


PH_CODE = """tenedor[i] = mutex
Ingenuo:   lock(t[i]); lock(t[i+1])                    espera circular: deadlock posible
Jerarquía: lock(t[min(i,i+1)]); lock(t[max(i,i+1)])    rompe la espera circular
Mesero:    wait(mesero = N-1); lock(t[i]); lock(t[i+1]); ...; signal(mesero)"""


def ui_philosophers():
    st.markdown("Cada tenedor es un mutex. La estrategia ingenua puede producir deadlock; las otras lo previenen.")
    c = st.columns(3)
    N = c[0].number_input("Filósofos", 2, 20, 5, 1, key="ph_N")
    op = c[1].number_input("Duración de operación (ms)", 5, 500, 50, 5, key="ph_op")
    sync = c[2].checkbox("Sincronizar arranque", True, key="ph_sync", help="Todos hambrientos a la vez: provoca el deadlock en la estrategia ingenua")
    strat = st.radio("Estrategia", list(PH_STRATEGIES.values()), key="ph_strat")
    key = [k for k, v in PH_STRATEGIES.items() if v == strat][0]
    limit, rounds = limit_controls("ph", "Comidas por filósofo", 5)
    with st.expander("Pseudocódigo de sincronización"):
        st.code(PH_CODE, language="text")
    controls("ph", "sim_ph", lambda: make_philosophers(int(N), key, rounds, int(op), sync, limit))
    live_view("sim_ph", render_philosophers, 680)


def make_barber(chairs, nb, ncust, arrive_ms, cut_ms, limit):
    sim = Sim()
    arrive, cut = arrive_ms / 1000, cut_ms / 1000
    mutex, cust_sem = threading.Lock(), threading.Semaphore(0)
    queue, chair = [], [None] * nb
    arrived_at, done_sems = {}, {}
    cnt = {"served": 0, "rejected": 0, "arrived": 0}
    rej = deque(maxlen=6)
    sim.ops_label = "Cortes realizados"

    def snap():
        return {"chairs": chairs, "nb": nb, "queue": list(queue), "chair": list(chair),
                "bstat": [sim.status.get(f"B{b + 1}", ("sleep", "Durmiendo")) for b in range(nb)],
                "served": cnt["served"], "rejected": cnt["rejected"], "arrived": cnt["arrived"],
                "ncust": ncust if limit else None, "rej": list(rej)}
    sim.snap = snap
    sim.extra_notes = lambda: [("info", f"Clientes llegados: {cnt['arrived']}; atendidos: {cnt['served']}; "
                                        f"rechazados por sala llena: {cnt['rejected']}.")]

    def barber(b):
        name = f"B{b + 1}"
        while not sim.stop.is_set():
            if not cust_sem.acquire(blocking=False):  # Semáforo de clientes
                sim.status[name] = ("sleep", "Durmiendo")
                sim.emit(name, "sin clientes: se duerme en wait(clientes)", "wait")
                if not take(cust_sem, sim.stop):
                    return
            if not take(mutex, sim.stop):  # Mutex de la sala de espera
                return
            # SECCIÓN CRÍTICA (sala de espera)
            c = queue.pop(0)
            chair[b] = c
            sim.status[name] = ("crit", f"Cortando a C{c}")
            sim.record_wait(f"Cliente C{c}", time.perf_counter() - arrived_at.pop(c, time.perf_counter()))
            sim.emit(name, f"atiende a C{c}; sala {len(queue)}/{chairs}", "cs")
            mutex.release()
            sim.work(random.uniform(0.6, 1.4) * cut)
            if not take(mutex, sim.stop):
                return
            # SECCIÓN CRÍTICA (contadores)
            chair[b] = None
            cnt["served"] += 1
            sim.count_op()
            sim.status[name] = ("ok", "Libre")
            mutex.release()
            d = done_sems.get(c)
            if d is not None:
                d.release()

    def customer(c):
        name = f"C{c}"
        done = threading.Semaphore(0)
        done_sems[c] = done
        if not take(mutex, sim.stop):
            return
        # SECCIÓN CRÍTICA (sala de espera)
        cnt["arrived"] += 1
        if len(queue) < chairs:
            queue.append(c)
            arrived_at[c] = sim.begin_wait(f"Cliente C{c}")
            sim.status[name] = ("wait", "En sala")
            sim.emit(name, f"llega y se sienta; sala {len(queue)}/{chairs}", "info")
            cust_sem.release()
            mutex.release()
            take(done, sim.stop)
        else:
            cnt["rejected"] += 1
            rej.append(c)
            sim.emit(name, "llega con la sala llena y se va", "warn")
            mutex.release()
        sim.status.pop(name, None)
        done_sems.pop(c, None)

    def spawner():
        c, cths = 0, []
        while not sim.stop.is_set() and (not limit or c < ncust):
            time.sleep(random.uniform(0.3, 1.7) * arrive)
            c += 1
            th = threading.Thread(target=customer, args=(c,), daemon=True)
            th.start()
            cths = [t for t in cths if t.is_alive()] + [th]
            with sim.lock:
                sim.threads = [t for t in sim.threads if t.is_alive()] + [th]
        if limit:
            for th in cths:
                th.join()
            sim.done_event.set()

    for b in range(nb):
        sim.status[f"B{b + 1}"] = ("sleep", "Durmiendo")
    sim.emit("Sistema", f"Inicio: {nb} barbero(s), {chairs} sillas de espera", "info")
    sim.start([(barber, (b,)) for b in range(nb)] + [(spawner, ())])
    return sim


BB_CODE = """semáforo clientes = 0;  mutex m;  sala (capacidad = sillas)
Cliente:  lock(m); si |sala| < sillas: sala.push(yo); signal(clientes); unlock(m); esperar corte
                   si no: unlock(m); irse
Barbero:  wait(clientes) [duerme si no hay]; lock(m); c = sala.pop(); unlock(m); cortar(c)"""


def ui_barber():
    st.markdown("El barbero duerme si no hay clientes; con la sala llena, los clientes se van.")
    c = st.columns(4)
    chairs = c[0].number_input("Sillas de espera", 1, 20, 3, 1, key="bb_chairs")
    nb = c[1].number_input("Barberos", 1, 5, 1, 1, key="bb_nb")
    arrive = c[2].number_input("Llegada media (ms)", 10, 2000, 150, 10, key="bb_arrive")
    cut = c[3].number_input("Corte medio (ms)", 10, 2000, 300, 10, key="bb_cut")
    limit, ncust = limit_controls("bb", "Clientes totales", 20)
    with st.expander("Pseudocódigo de sincronización"):
        st.code(BB_CODE, language="text")
    controls("bb", "sim_bb", lambda: make_barber(int(chairs), int(nb), ncust, int(arrive), int(cut), limit))
    live_view("sim_bb", render_barber, 900)


def make_smokers(rounds, per_type, op_ms, limit):
    sim, op = Sim(), op_ms / 1000
    agent_sem = threading.Semaphore(1)
    ing = [threading.Semaphore(0) for _ in range(3)]
    smk = [threading.Semaphore(0) for _ in range(3)]
    mutex, slock = threading.Lock(), threading.Lock()
    flags, table, smoked, cnt = [False] * 3, [], [0, 0, 0], {"round": 0}
    sim.ops_label = "Cigarros fumados"

    def snap():
        return {"table": list(table), "status": dict(sim.status), "smoked": list(smoked), "flags": list(flags),
                "round": cnt["round"], "rounds": rounds if limit else None, "per": per_type}
    sim.snap = snap

    def agent():
        r = 0
        while not sim.stop.is_set() and (not limit or r < rounds):
            sim.status["Agente"] = ("wait", "Espera agente_sem")
            if not take(agent_sem, sim.stop):  # Semáforo del agente
                return
            r += 1
            pair = random.sample(range(3), 2)
            table[:] = [ING[p] for p in pair]
            cnt["round"] = r
            sim.status["Agente"] = ("crit", "Coloca ingredientes")
            sim.emit("Agente", f"ronda {r}: coloca {ING[pair[0]]} y {ING[pair[1]]}", "cs")
            ing[pair[0]].release()
            ing[pair[1]].release()
        sim.status["Agente"] = ("done", "Terminado")

    def pusher(k):
        name = f"Pusher {ING[k]}"
        a, b = [j for j in range(3) if j != k]
        sim.status[name] = ("sleep", "Espera ingrediente")
        while not sim.stop.is_set():
            if not take(ing[k], sim.stop) or not take(mutex, sim.stop):  # Mutex de flags
                return
            # SECCIÓN CRÍTICA (flags de ingredientes)
            if flags[a]:
                flags[a] = False
                smk[b].release()
                msg = f"{ING[k]} y {ING[a]} en mesa: despierta al fumador con {ING[b]}"
            elif flags[b]:
                flags[b] = False
                smk[a].release()
                msg = f"{ING[k]} y {ING[b]} en mesa: despierta al fumador con {ING[a]}"
            else:
                flags[k] = True
                msg = f"registra {ING[k]}; falta el otro ingrediente"
            sim.emit(name, msg, "ok")
            mutex.release()

    def smoker(k, j):
        name, who = f"F {ING[k]} {j + 1}", f"Fumador {ING[k]} {j + 1}"
        while not sim.stop.is_set():
            sim.status[name] = ("wait", "Espera ingredientes")
            t_req = sim.begin_wait(who)
            if not take(smk[k], sim.stop):  # Semáforo del fumador
                return
            sim.record_wait(who, time.perf_counter() - t_req)
            sim.status[name] = ("crit", "Arma el cigarro")
            table.clear()
            sim.emit(name, "toma los ingredientes y arma el cigarro", "cs")
            sim.work(op * 0.6)
            agent_sem.release()
            sim.status[name] = ("ok", "Fumando")
            sim.work(op)
            with slock:
                smoked[k] += 1
                total = sum(smoked)
            sim.count_op()
            if limit and total >= rounds:
                sim.done_event.set()

    for k in range(3):
        for j in range(per_type):
            sim.status[f"F {ING[k]} {j + 1}"] = ("wait", "Espera ingredientes")
    sim.emit("Sistema", f"Inicio: {per_type} fumador(es) por ingrediente", "info")
    sim.start([(agent, ())] + [(pusher, (k,)) for k in range(3)]
              + [(smoker, (k, j)) for k in range(3) for j in range(per_type)])
    return sim


SM_CODE = """agente_sem = 1;  ing[k] = 0;  smk[k] = 0;  mutex;  flags[k] = falso
Agente:    wait(agente_sem); coloca 2 ingredientes distintos: signal(ing[a]); signal(ing[b])
Pusher k:  wait(ing[k]); lock(mutex);
           si flags[a]: flags[a]=falso; signal(smk[b])  si no, si flags[b]: flags[b]=falso; signal(smk[a])
           si no: flags[k]=verdadero;  unlock(mutex)
Fumador k: wait(smk[k]); armar; signal(agente_sem); fumar"""


def ui_smokers():
    st.markdown("El agente coloca dos ingredientes; solo puede continuar el fumador al que le falta el tercero.")
    c = st.columns(2)
    per = c[0].number_input("Fumadores por ingrediente", 1, 5, 1, 1, key="sm_per")
    op = c[1].number_input("Duración de operación (ms)", 5, 500, 50, 5, key="sm_op")
    limit, rounds = limit_controls("sm", "Rondas del agente", 10)
    with st.expander("Pseudocódigo de sincronización"):
        st.code(SM_CODE, language="text")
    controls("sm", "sim_sm", lambda: make_smokers(rounds, int(per), int(op), limit))
    live_view("sim_sm", render_smokers, 900)


def run_race(mode, T, N):
    counter = [0]
    lock, sem = threading.Lock(), threading.Semaphore(1)

    def worker():
        for _ in range(N):
            if mode == "lock":
                lock.acquire()  # Mutex
            elif mode == "sem":
                sem.acquire()  # Semáforo binario
            # SECCIÓN CRÍTICA (LOAD, ADD, STORE)
            tmp = counter[0]
            time.sleep(0)
            counter[0] = tmp + 1
            if mode == "lock":
                lock.release()
            elif mode == "sem":
                sem.release()

    ths = [threading.Thread(target=worker, daemon=True) for _ in range(T)]
    t0 = time.perf_counter()
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    return counter[0], time.perf_counter() - t0


RACE_MODES = [("none", "Sin exclusión mutua"), ("lock", "Mutex (Lock)"), ("sem", "Semáforo binario")]


def ui_race_lab():
    st.markdown("Varios hilos incrementan un contador compartido. Sin exclusión mutua, la secuencia LOAD, ADD, STORE "
                "se intercala entre hilos y se pierden actualizaciones.")
    c = st.columns(4)
    T = c[0].number_input("Hilos", 2, 16, 4, 1, key="rl_T")
    N = c[1].number_input("Incrementos por hilo", 100, 5000, 1000, 100, key="rl_N")
    reps = c[2].number_input("Repeticiones", 1, 10, 3, 1, key="rl_reps")
    c[3].metric("Intervalo de conmutación (GIL)", f"{sys.getswitchinterval() * 1000:.1f} ms")
    if st.button("Ejecutar comparación", type="primary", key="rl_run"):
        rows = []
        with st.spinner("Ejecutando hilos"):
            for mode, label in RACE_MODES:
                for rep in range(int(reps)):
                    val, dt = run_race(mode, int(T), int(N))
                    exp = int(T) * int(N)
                    rows.append({"Variante": label, "Repetición": rep + 1, "Esperado": exp, "Obtenido": val,
                                 "Perdidas": exp - val, "Pérdida %": round(100 * (exp - val) / exp, 2),
                                 "Tiempo (s)": round(dt, 3)})
        st.session_state["res_rl"] = pd.DataFrame(rows)
    df = st.session_state.get("res_rl")
    if df is None:
        st.info("Pulse Ejecutar comparación para lanzar las tres variantes.")
    else:
        avg = df.groupby("Variante", sort=False).agg(Esperado=("Esperado", "first"), Obtenido=("Obtenido", "mean"),
                                                     Perdidas=("Perdidas", "mean"), Tiempo=("Tiempo (s)", "mean")).reset_index()
        avg["Pérdida %"] = (100 * avg["Perdidas"] / avg["Esperado"]).round(2)
        avg = avg.round({"Obtenido": 1, "Perdidas": 1, "Tiempo": 3})
        wide(st.dataframe, avg, hide_index=True)
        fig = go.Figure()
        fig.add_bar(x=avg["Variante"], y=avg["Esperado"], name="Esperado", marker_color="#94a3b8")
        fig.add_bar(x=avg["Variante"], y=avg["Obtenido"], name="Obtenido (promedio)", marker_color="#3b82f6")
        fig.update_layout(barmode="group", height=300, margin=dict(l=10, r=10, t=30, b=30), title="Valor final del contador")
        wide(st.plotly_chart, fig, key="g_race")
        lost = float(avg.loc[0, "Perdidas"])
        if lost > 0:
            st.error(f"Sin exclusión mutua se perdieron en promedio {lost:.0f} actualizaciones: condición de carrera. "
                     "Con mutex o semáforo binario el resultado es exacto.")
        else:
            st.warning("No se observó pérdida en esta ejecución; la condición de carrera es no determinista. "
                       "Aumente hilos o incrementos.")
        with st.expander("Detalle por repetición"):
            wide(st.dataframe, df, hide_index=True)
    with st.expander("Intercalado de hilos que pierde una actualización"):
        st.markdown(
            """
| Paso | Hilo A | Hilo B | contador |
|---|---|---|---|
| 1 | LOAD: tmp = 5 | | 5 |
| 2 | cambio de contexto | LOAD: tmp = 5 | 5 |
| 3 | STORE: 6 | | 6 |
| 4 | | STORE: 6 | 6 (debía ser 7) |

La sección crítica LOAD, ADD, STORE debe ejecutarse en exclusión mutua: `Lock` o `Semaphore(1)` serializan el acceso.
            """)


def tab_concurrency():
    st.markdown("### Concurrencia y sincronización")
    with st.expander("Conceptos que se evidencian en cada simulación"):
        st.markdown(
            """
- **Concurrencia vs. paralelismo**: los hilos de Python se intercalan (el GIL permite un solo hilo ejecutando
  bytecode a la vez); entre hilos ocurren cambios de contexto.
- **Sección crítica y exclusión mutua**: garantizadas con `Lock` (mutex) o `Semaphore(1)`. Cada simulación cuenta las
  violaciones, es decir, hilos simultáneos dentro de una sección crítica (debe ser 0).
- **Condición de carrera**: el resultado depende del intercalado; se demuestra sin mutex y en el laboratorio.
- **Semáforos**: `Semaphore(n)` para contar recursos y señalizar eventos.
- **Deadlock**: exclusión mutua, retención y espera, no expropiación y espera circular. Los filósofos lo provocan y lo previenen.
- **Inanición**: un hilo nunca obtiene el recurso (escritores con prioridad a lectores).
- Cada ejecución lanza hilos reales y se actualiza en tiempo real hasta pulsar Detener, salvo que se limite el número de iteraciones.
            """)
    tabs = st.tabs(["Productor-Consumidor", "Lectores-Escritores", "Filósofos Comensales",
                    "Barbero Dormilón", "Los Fumadores", "Lab: Race Condition"])
    with tabs[0]:
        ui_prodcons()
    with tabs[1]:
        ui_readwriters()
    with tabs[2]:
        ui_philosophers()
    with tabs[3]:
        ui_barber()
    with tabs[4]:
        ui_smokers()
    with tabs[5]:
        ui_race_lab()
