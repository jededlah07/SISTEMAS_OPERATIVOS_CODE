import base64
import html
import math

import plotly.express as px
import streamlit as st


_V = tuple(int(p) for p in st.__version__.split(".")[:2] if p.isdigit())


def wide(fn, *args, **kwargs):

    first = {"width": "stretch"} if _V >= (1, 50) else {"use_container_width": True}
    second = {"use_container_width": True} if "width" in first else {"width": "stretch"}
    try:
        return fn(*args, **first, **kwargs)
    except Exception:
        return fn(*args, **second, **kwargs)


def esc(x) -> str:
    return html.escape(str(x), quote=True)


PALETTE = (px.colors.qualitative.Plotly + px.colors.qualitative.Set2
           + px.colors.qualitative.Dark24 + px.colors.qualitative.Pastel)


def pcolor(i: int) -> str:
    return PALETTE[i % len(PALETTE)]


STATE_COLORS = {"think": "#bfdbfe", "wait": "#fde68a", "crit": "#fca5a5", "done": "#d1d5db",
                "sleep": "#c4b5fd", "ok": "#bbf7d0", "dead": "#f87171"}


def svg_wrap(w, h, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="Segoe UI, Arial, sans-serif">'
            f'<rect width="{w}" height="{h}" rx="14" fill="#f8fafc" stroke="#cbd5e1"/>{body}</svg>')


def svg_img(svg, w):
    b64 = base64.b64encode(svg.encode("utf-8")).decode()
    return f'<img src="data:image/svg+xml;base64,{b64}" style="width:100%;max-width:{w}px;border-radius:12px"/>'


def txt(x, y, s, size=12, weight="400", fill="#0f172a", anchor="middle"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}">{esc(s)}</text>')


def chip(x, y, w, h, title, kind, sub=""):
    col = STATE_COLORS.get(kind, "#e5e7eb")
    out = f'<rect x="{x}" y="{y:.1f}" width="{w}" height="{h:.1f}" rx="8" fill="{col}" stroke="#475569" stroke-width="1"/>'
    if sub:
        out += txt(x + w / 2, y + h / 2 - 3, title, 13, "700") + txt(x + w / 2, y + h / 2 + 12, sub, 10, "400", "#334155")
    else:
        out += txt(x + w / 2, y + h / 2 + 5, title, 12 if h < 26 else 13, "700")
    return out


def column(x, w, prefix, count, status, y0=44, maxh=560):
    rowh = min(54.0, maxh / max(count, 1))
    hh = rowh - 8
    out = []
    for k in range(count):
        kind, sub = status.get(f"{prefix}{k + 1}", ("think", ""))
        out.append(chip(x, y0 + k * rowh, w, hh, f"{prefix}{k + 1}", kind, sub if hh >= 38 else ""))
    return "".join(out), rowh


def legend(items, x, y):
    out, cx = "", x
    for kind, label in items:
        out += (f'<rect x="{cx}" y="{y}" width="14" height="14" rx="3" fill="{STATE_COLORS[kind]}" stroke="#475569"/>'
                + txt(cx + 20, y + 11, label, 11, "400", "#334155", "start"))
        cx += 34 + 7 * len(label)
    return out


ING = ["Tabaco", "Papel", "Fósforos"]


def render_prodcons(s):
    W = 900
    pc, rowh = column(20, 170, "P", s["P"], s["status"])
    cc, _ = column(W - 190, 170, "C", s["C"], s["status"])
    rows = max(s["P"], s["C"])
    rows_b = math.ceil(s["B"] / 15)
    per = math.ceil(s["B"] / rows_b)
    bx, bw = 245, W - 490
    sw = bw / per
    sem_y = 70 + rows_b * 56 + 40
    H = int(max(380, 60 + rows * min(54.0, 560 / rows) + 40, sem_y + 100))
    b = [txt(105, 28, "Productores", 14, "700"), txt(W - 105, 28, "Consumidores", 14, "700"),
         txt(W / 2, 28, f"Búfer acotado, N = {s['B']}", 14, "700"), pc, cc]
    for k in range(s["P"]):
        b.append(f'<line x1="190" y1="{44 + k * rowh + (rowh - 8) / 2:.1f}" x2="{bx}" y2="{70 + rows_b * 28}" stroke="#cbd5e1"/>')
    for k in range(s["C"]):
        b.append(f'<line x1="{W - 190}" y1="{44 + k * rowh + (rowh - 8) / 2:.1f}" x2="{bx + bw}" y2="{70 + rows_b * 28}" stroke="#cbd5e1"/>')
    for i in range(s["B"]):
        x, y = bx + (i % per) * sw, 70 + (i // per) * 56
        if i < len(s["buf"]):
            item = s["buf"][i]
            pid = int(item[1:item.index(".")]) - 1
            b.append(f'<rect x="{x + 2:.1f}" y="{y}" width="{sw - 4:.1f}" height="48" rx="6" fill="{pcolor(pid)}" stroke="#0f172a"/>')
            if sw >= 34:
                b.append(txt(x + sw / 2, y + 29, item, 11, "700", "#ffffff"))
        else:
            b.append(f'<rect x="{x + 2:.1f}" y="{y}" width="{sw - 4:.1f}" height="48" rx="6" fill="#f1f5f9" '
                     f'stroke="#94a3b8" stroke-dasharray="4 3"/>')
    llenos = len(s["buf"])
    b.append(txt(W / 2, sem_y - 12, f"Llenos: {llenos}   Vacíos: {s['B'] - llenos}", 13, "700"))
    b.append(f'<rect x="{W / 2 - 215}" y="{sem_y}" width="430" height="64" rx="10" fill="#ffffff" stroke="#cbd5e1"/>')
    b.append(txt(W / 2, sem_y + 24, f"Semáforos: vacíos = {s['empty']}   llenos = {s['full']}", 12, "600"))
    b.append(txt(W / 2, sem_y + 46, f"Mutex del búfer: {s['mutex']}   producidos {s['prod']}   consumidos {s['cons']}", 12))
    b.append(legend([("think", "Procesando"), ("wait", "Esperando"), ("crit", "Sección crítica"), ("done", "Terminado")], 20, H - 28))
    return svg_wrap(W, H, "".join(b))


def render_readwriters(s):
    W_, R, W = 900, s["R"], s["W"]
    lc, _ = column(20, 170, "L", R, s["status"])
    ec, _ = column(W_ - 190, 170, "E", W, s["status"])
    H = int(max(340, 60 + max(R, W) * min(54.0, 560 / max(R, W)) + 40))
    b = [txt(105, 28, "Lectores", 14, "700"), txt(W_ - 105, 28, "Escritores", 14, "700"),
         txt(W_ / 2, 28, "Recurso compartido", 14, "700"), lc, ec]
    if s["writing"]:
        col, label, sub = "#fca5a5", "Escritura exclusiva", "nadie más puede entrar"
    elif s["readers"] > 0:
        col, label, sub = "#bbf7d0", f"{s['readers']} lector(es) concurrente(s)", "acceso compartido de solo lectura"
    else:
        col, label, sub = "#e2e8f0", "Sala libre", "sin accesos"
    b.append(f'<rect x="290" y="95" width="320" height="130" rx="16" fill="{col}" stroke="#334155" stroke-width="2"/>')
    b.append(txt(W_ / 2, 140, f"Datos v{s['ver']}", 18, "700"))
    b.append(txt(W_ / 2, 170, label, 13, "700"))
    b.append(txt(W_ / 2, 192, sub, 11, "400", "#334155"))
    b.append(txt(W_ / 2, 255, "Política: " + ("equitativa (torniquete)" if s["fair"] else "prioridad a lectores"), 12, "600"))
    b.append(legend([("think", "Procesando"), ("wait", "Esperando"), ("crit", "Sección crítica"), ("done", "Terminado")], 20, H - 28))
    return svg_wrap(W_, H, "".join(b))


def render_philosophers(s):
    N, W, H = s["N"], 680, 650
    cx, cy, R, rt = W / 2, 305, 245, 115
    pr = min(40.0, R * math.sin(math.pi / N) * 0.85)
    b = [f'<circle cx="{cx}" cy="{cy}" r="{rt}" fill="#fef3c7" stroke="#b45309" stroke-width="3"/>',
         txt(cx, cy - 4, "MESA", 15, "700", "#92400e"), txt(cx, cy + 16, f"N = {N}", 12, "400", "#92400e")]
    ang = [-math.pi / 2 + 2 * math.pi * i / N for i in range(N)]
    for i in range(N):
        a = ang[i] + math.pi / N
        color = "#64748b" if s["owner"][i] is None else "#dc2626"
        x1, y1 = cx + (rt - 8) * math.cos(a), cy + (rt - 8) * math.sin(a)
        x2, y2 = cx + (rt + 20) * math.cos(a), cy + (rt + 20) * math.sin(a)
        b.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="6" stroke-linecap="round"/>')
        if N <= 12:
            b.append(txt(cx + (rt + 38) * math.cos(a), cy + (rt + 38) * math.sin(a) + 4, f"t{i}", 10, "600", "#475569"))
    for i in range(N):
        x, y = cx + R * math.cos(ang[i]), cy + R * math.sin(ang[i])
        kind, label = s["status"][i]
        b.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{pr:.1f}" fill="{STATE_COLORS[kind]}" stroke="#334155" stroke-width="2"/>')
        b.append(txt(x, y - 2 if pr >= 26 else y + 4, f"F{i}", 15 if pr >= 30 else 11, "700"))
        if pr >= 26:
            b.append(txt(x, y + 14, f"n={s['meals'][i]}", 11, "600", "#334155"))
        if N <= 12:
            b.append(txt(cx + (R + pr + 16) * math.cos(ang[i]), cy + (R + pr + 16) * math.sin(ang[i]) + 4, label, 10, "400", "#334155"))
    if s["dead"]:
        b.append(f'<rect x="{cx - 130}" y="{cy + 30}" width="260" height="34" rx="8" fill="#dc2626"/>')
        b.append(txt(cx, cy + 52, "DEADLOCK DETECTADO", 14, "700", "#ffffff"))
    b.append(legend([("think", "Pensando"), ("wait", "Hambriento"), ("crit", "Comiendo"), ("dead", "Interbloqueado"),
                     ("done", "Satisfecho")], 16, H - 26))
    return svg_wrap(W, H, "".join(b))


def render_barber(s):
    W = 900
    chairs, nb = s["chairs"], s["nb"]
    cols_ = min(chairs, 5)
    rows_ = math.ceil(chairs / cols_)
    H = max(400, 150 + max(rows_ * 70, nb * 110))
    b = [txt(250, 28, f"Sala de espera ({len(s['queue'])}/{chairs})", 14, "700"),
         txt(W - 230, 28, "Zona de corte", 14, "700"),
         f'<rect x="20" y="45" width="460" height="{rows_ * 70 + 20}" rx="12" fill="#eef2ff" stroke="#a5b4fc"/>']
    for k in range(chairs):
        x, y = 40 + (k % cols_) * 86, 60 + (k // cols_) * 70
        occ = k < len(s["queue"])
        b.append(f'<rect x="{x}" y="{y}" width="72" height="56" rx="8" fill="{"#fde68a" if occ else "#f1f5f9"}" '
                 f'stroke="#64748b"' + ("" if occ else ' stroke-dasharray="4 3"') + "/>")
        b.append(txt(x + 36, y + 35, f"C{s['queue'][k]}" if occ else "libre", 13 if occ else 11,
                     "700" if occ else "400", "#0f172a" if occ else "#94a3b8"))
    for j in range(nb):
        y = 50 + j * 110
        kind, t_ = s["bstat"][j]
        b.append(f'<rect x="530" y="{y}" width="350" height="96" rx="12" fill="{STATE_COLORS[kind]}" stroke="#334155"/>')
        b.append(txt(600, y + 46, f"B{j + 1}", 26, "700"))
        b.append(txt(600, y + 72, f"Barbero {j + 1}", 12, "700"))
        b.append(txt(765, y + 36, "Durmiendo (Zzz)" if kind == "sleep" else t_, 14, "700"))
        occ = s["chair"][j]
        b.append(f'<rect x="690" y="{y + 50}" width="170" height="36" rx="8" fill="#ffffff" stroke="#64748b"/>')
        b.append(txt(775, y + 73, f"Silla: C{occ}" if occ is not None else "Silla vacía", 12, "600"))
    yb = 85 + rows_ * 70
    total = f" / {s['ncust']}" if s["ncust"] else ""
    b.append(f'<rect x="20" y="{yb + 15}" width="460" height="80" rx="12" fill="#fff7ed" stroke="#fdba74"/>')
    b.append(txt(250, yb + 40, f"Llegaron {s['arrived']}{total}   Atendidos {s['served']}", 13, "700"))
    rej = ", ".join(f"C{c}" for c in s["rej"]) or "ninguno"
    b.append(txt(250, yb + 66, f"Rechazados: {s['rejected']} (últimos: {rej})", 12, "600", "#9a3412"))
    b.append(legend([("sleep", "Durmiendo"), ("crit", "Cortando"), ("ok", "Libre"), ("wait", "En espera")], 20, H - 28))
    return svg_wrap(W, H, "".join(b))


def render_smokers(s):
    W, per = 900, s["per"]
    H = 262 + 50 + per * 52 + 60
    b = [chip(W / 2 - 100, 20, 200, 50, "Agente", *s["status"].get("Agente", ("think", "")))]
    b.append(f'<rect x="{W / 2 - 170}" y="110" width="340" height="110" rx="16" fill="#fef3c7" stroke="#b45309" stroke-width="2"/>')
    b.append(txt(W / 2, 134, "MESA", 13, "700", "#92400e"))
    if s["table"]:
        for k, name in enumerate(s["table"]):
            x = W / 2 - 130 + k * 140
            b.append(f'<rect x="{x}" y="150" width="120" height="50" rx="8" fill="#ffffff" stroke="#b45309"/>')
            b.append(txt(x + 60, 181, name, 14, "700"))
    else:
        b.append(txt(W / 2, 178, "(vacía)", 13, "400", "#92400e"))
    b.append(f'<line x1="{W / 2}" y1="70" x2="{W / 2}" y2="110" stroke="#94a3b8" stroke-width="2"/>')
    rnd = f"{s['round']}/{s['rounds']}" if s["rounds"] else str(s["round"])
    b.append(txt(W / 2, 244, f"Ronda {rnd}; flags de pushers: " +
                 ", ".join(f"{ING[k]} = {'sí' if s['flags'][k] else 'no'}" for k in range(3)), 11, "400", "#475569"))
    for k in range(3):
        x0 = 40 + k * 285
        b.append(f'<rect x="{x0}" y="262" width="260" height="{40 + per * 52}" rx="12" fill="#ffffff" stroke="#cbd5e1"/>')
        b.append(txt(x0 + 130, 285, f"Fumadores con {ING[k]}", 13, "700"))
        for j in range(per):
            kind, t_ = s["status"].get(f"F {ING[k]} {j + 1}", ("wait", ""))
            b.append(chip(x0 + 15, 296 + j * 52, 230, 44, f"F {ING[k]} {j + 1}", kind, t_))
        b.append(txt(x0 + 130, 300 + per * 52 + 2, f"Cigarros fumados: {s['smoked'][k]}", 11, "600", "#334155"))
    b.append(legend([("wait", "Esperando"), ("crit", "Armando o agente"), ("ok", "Fumando"), ("sleep", "Pusher"),
                     ("done", "Terminado")], 20, H - 22))
    return svg_wrap(W, H, "".join(b))
