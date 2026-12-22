# -*- coding: utf-8 -*-
"""
Curva T(delta): torque vs angulo de carga, en paralelo.

Rotor fijo: cada paso solo cambia las corrientes de fase. El vector de
corriente gira un periodo electrico completo con angulo phi en el marco
ABC:  i_a = I cos(phi), i_b = I cos(phi - 120), i_c = I cos(phi + 120),
con I = raiz(2) * Irms. El torque se mide con el tensor de Maxwell
ponderado (mo_blockintegral(22)) sobre el grupo del rotor, en una base
preparada con r_interfaz_torque.

phi NO es el angulo de carga. Dos solves en vacio calibran el eje d con
una base preparada con el radio de ROTACION:
  - rotor en 0                    -> theta0 = angulo de Clarke del flujo
  - rotor girado +30 grad elec.   -> sentido s = signo del giro del flujo
  delta = s * (phi - theta0)  mod 360      (delta = 90: corriente en eje q)
Los dos solves de calibracion corren primero, en el mismo pool. Si el
flujo gira mucho menos o mucho mas que 30 grad, los pares de polos o el
radio de rotacion no corresponden al .FEM y se advierte.

Cada caso parte de una copia limpia de su base.

Adaptado de torque_paralelo.py del kit "caracterizacion de motores".
"""
import math
import os
import time

from . import comunes

GIRO_CALIB_ELEC = 30.0       # grados electricos del segundo solve en vacio
TOLERANCIA_GIRO = 0.20       # +-20 % de 30 grados
CEROS_PARA_CORTAR = 3        # casos con corriente y T = 0 exacto -> abortar


class _Corte:
    """Bandera de detencion para el pool: la cancelacion del usuario o un
    corte propio (torque = 0 en los primeros casos con corriente)."""

    def __init__(self, usuario):
        self.usuario = usuario
        self.motivo = None

    def cortar(self, motivo):
        self.motivo = motivo

    def is_set(self):
        return self.motivo is not None or (
            self.usuario is not None and self.usuario.is_set())


def _base_torque(cfg):
    return comunes.base_paralelo(cfg, "base_torque.FEM")


def _base_rotacion(cfg):
    return comunes.base_paralelo(cfg, "base_rotacion.FEM")


# ============================================================================
# Worker
# ============================================================================
def _resolver_caso(job):
    """job = ("C", k, theta_mech)            calibracion en vacio, o
             ("T", paso, phi, i_a, i_b, i_c)  caso de torque."""
    import femm
    cfg = comunes._CFG
    t0 = time.time()
    if job[0] == "C":
        _, k, theta_mech = job
        res = dict(tipo="C", k=k, theta_mech=theta_mech, flujos=None)
        base = _base_rotacion(cfg)
    else:
        _, paso, phi, i_a, i_b, i_c = job
        res = dict(tipo="T", paso=paso, phi=phi, i=(i_a, i_b, i_c),
                   torque=float("nan"))
        base = _base_torque(cfg)
    res["err"] = None
    doc_abierto = mo_abierto = False
    try:
        femm.opendocument(comunes.copia_trabajo(cfg, base))
        doc_abierto = True
        if res["tipo"] == "C":
            if abs(theta_mech) > 1e-12:
                femm.mi_clearselected()
                femm.mi_selectgroup(comunes.GRUPO_ROTOR)
                femm.mi_moverotate(0, 0, theta_mech)
                femm.mi_clearselected()
            femm.mi_analyze(1)
            femm.mi_loadsolution()
            mo_abierto = True
            res["flujos"] = tuple(femm.mo_getcircuitproperties(f)[2]
                                  for f in "ABC")
        else:
            for fase, i in zip("ABC", res["i"]):
                femm.mi_modifycircprop(fase, 1, i)
            femm.mi_analyze(1)
            femm.mi_loadsolution()
            mo_abierto = True
            femm.mo_clearblock()
            femm.mo_groupselectblock(comunes.GRUPO_ROTOR)
            res["torque"] = femm.mo_blockintegral(22)
            femm.mo_clearblock()
    except Exception as exc:                 # noqa: BLE001
        res["err"] = repr(exc)
    finally:
        if mo_abierto:
            try:
                femm.mo_close()
            except Exception:                # noqa: BLE001
                pass
        if doc_abierto:
            try:
                femm.mi_close()
            except Exception:                # noqa: BLE001
                pass
    res["dt"] = time.time() - t0
    return res


# ============================================================================
# Calibracion del angulo de carga
# ============================================================================
def calibrar(flujos_por_k, log):
    """flujos_por_k = {0: (lamA, lamB, lamC) rotor en 0,
                       1: idem con el rotor girado +30 grad elec}.
    Devuelve dict(theta0, s, giro, aviso) o None si no se pudo."""
    if 0 not in flujos_por_k or 1 not in flujos_por_k:
        log("[calib] FALLO: falta algun solve en vacio de calibracion; la "
            "curva se graficara contra phi (NO es el angulo de carga)")
        return None
    f0, f1 = flujos_por_k[0], flujos_por_k[1]
    if max(abs(x) for x in f0) < 1e-12:
        log("[calib] FALLO: flujo en vacio nulo (sin imanes o sin "
            "circuitos A/B/C); se grafica contra phi")
        return None
    theta0 = comunes.clarke_angulo(*f0)
    giro = (comunes.clarke_angulo(*f1) - theta0 + 180.0) % 360.0 - 180.0
    s = 1 if giro > 0 else -1
    aviso = abs(abs(giro) - GIRO_CALIB_ELEC) > TOLERANCIA_GIRO * \
        GIRO_CALIB_ELEC
    log(f"[calib] Eje d: theta0 = {theta0:+.2f} grad elec (marco ABC); "
        f"al girar el rotor +{GIRO_CALIB_ELEC:.0f} grad elec el flujo giro "
        f"{giro:+.2f} grad -> sentido s = {s:+d} "
        f"(secuencia {'A-B-C' if s == 1 else 'A-C-B'})")
    if aviso:
        log("*** ADVERTENCIA: el flujo giro "
            f"{abs(giro):.1f} grad en vez de {GIRO_CALIB_ELEC:.0f}: los "
            "pares de polos no corresponden al .FEM o el radio de "
            "interfaz de rotacion no captura todo el rotor. El angulo de "
            "carga NO es confiable.")
    return dict(theta0=theta0, s=s, giro=giro, aviso=aviso)


def delta_carga(phi, calib):
    return (calib["s"] * (phi - calib["theta0"])) % 360.0


# ============================================================================
# Resultados y graficas
# ============================================================================
def escribir_resultados(cfg, filas, calib, i_rms, i_peak, pasos_pp, log):
    ruta = os.path.join(cfg["carpeta_sim"], "torque_resultados.txt")
    filas = sorted(filas, key=lambda r: r["paso"])
    r_tq = cfg.get("r_interfaz_torque") or cfg["r_interfaz"]
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("# Curva T(delta) - torque vs angulo de carga\n")
        f.write(f"# Archivo FEM: {os.path.basename(cfg['fem_origen'])}\n")
        f.write(f"# Pares de polos: {cfg['pole_pairs']}   rotor "
                f"{'interno' if comunes.es_rotor_interno(cfg) else 'externo'}"
                "\n")
        f.write(f"# Corriente: {i_rms} A RMS ({i_peak:.4f} A pico)\n")
        f.write(f"# Profundidad axial: {cfg['profundidad_mm']} mm\n")
        f.write(f"# Radio interfaz torque: {r_tq} mm   rotacion "
                f"(calibracion): {cfg['r_interfaz']} mm\n")
        f.write(f"# Pasos por periodo: {pasos_pp} "
                f"({360.0 / pasos_pp:g} grad elec por paso), desfase "
                f"inicial phi0 = {cfg.get('phase_offset', 0.0):g} grad\n")
        f.write("# Rotor fijo; i_a = I cos(phi), i_b = I cos(phi-120), "
                "i_c = I cos(phi+120)\n")
        if calib:
            f.write(f"# Calibracion eje d: theta0 = {calib['theta0']:.4f} "
                    f"grad, s = {calib['s']:+d}, giro medido "
                    f"{calib['giro']:+.3f} grad para +{GIRO_CALIB_ELEC:g}"
                    f"{'  *** NO CONFIABLE ***' if calib['aviso'] else ''}"
                    "\n")
            f.write("# delta = s*(phi - theta0) mod 360  (delta = 90 grad: "
                    "corriente en el eje q)\n")
        else:
            f.write("# Calibracion eje d: FALLO -> delta_carga_deg = nan\n")
        f.write("# Generado por femm_interface (curva de torque)\n")
        f.write("# columnas: paso, phi_corriente_deg, delta_carga_deg, "
                "I_A_A, I_B_A, I_C_A, Torque_Nm\n")
        for r in filas:
            if r["err"] is None:
                d = r.get("delta")
                ia, ib, ic = r["i"]
                f.write(f"{r['paso']}\t{r['phi']:.4f}\t"
                        f"{'nan' if d is None else f'{d:.4f}'}\t"
                        f"{ia:.4f}\t{ib:.4f}\t{ic:.4f}\t{r['torque']:.6f}\n")
            else:
                f.write(f"# paso {r['paso']} FALLO: {r['err']}\n")
    log(f"[out] Resultados -> {ruta}")
    return ruta


def _serie_cerrada(filas, pasos_pp, con_delta):
    """Puntos (x, T) ordenados en [0, 360) sin el punto duplicado del
    cierre del periodo, extendidos un punto a cada lado para cerrar la
    curva sobre 0..360."""
    vistos = {}
    for r in filas:
        x = (r["delta"] if con_delta else r["phi"]) % 360.0
        clave = round(x, 6)
        if clave not in vistos:
            vistos[clave] = (x, r["torque"])
    pts = sorted(vistos.values())
    if len(pts) >= 2:
        pts = [(pts[-1][0] - 360.0, pts[-1][1])] + pts + \
              [(pts[0][0] + 360.0, pts[0][1])]
    return pts


def graficar(cfg, filas, calib, i_rms, pasos_pp, log):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in filas if r["err"] is None]
    if not ok:
        return []
    con_delta = calib is not None
    mejor = max(ok, key=lambda r: r["torque"])
    x_mejor = (mejor["delta"] if con_delta else mejor["phi"]) % 360.0
    pts = _serie_cerrada(ok, pasos_pp, con_delta)

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot([p[0] for p in pts], [p[1] for p in pts], "b-o", markersize=3,
            linewidth=1.2, label="Torque")
    ax.axhline(0, color="k", linewidth=0.6)
    if con_delta:
        ax.axvline(90.0, color="g", linestyle=":", linewidth=1.0,
                   label="eje q (delta = 90 grad)")
    ax.axvline(x_mejor, color="r", linestyle="--", linewidth=0.9,
               label=f"T_max = {mejor['torque']:.3f} N.m en "
                     f"{x_mejor:.1f} grad")
    if con_delta:
        ax.set_xlabel("Angulo de carga delta [grad electricos] "
                      "(0 = eje d, 90 = eje q)")
        titulo = "Curva T(delta)"
        if calib["aviso"]:
            titulo += "  [calibracion NO confiable]"
    else:
        ax.set_xlabel("phi: angulo de la corriente en el marco ABC [grad] "
                      "- SIN calibracion, NO es el angulo de carga")
        titulo = "Curva T(phi) SIN calibracion del eje d"
    ax.set_ylabel("Torque [N.m]")
    ax.set_title(f"{titulo} - {cfg['etiqueta']} - {i_rms:g} A RMS - "
                 f"{cfg['pole_pairs']} pares de polos")
    ax.set_xlim(0, 360)
    ax.set_xticks(range(0, 361, 45))
    ax.grid(True, alpha=0.4)
    ax.legend(loc="best")
    fig.tight_layout()
    ruta_t = os.path.join(cfg["carpeta_sim"], "torque_vs_delta.png")
    fig.savefig(ruta_t, dpi=150)
    plt.close(fig)

    orden = sorted(ok, key=lambda r: r["phi"])
    phi = [r["phi"] for r in orden]
    fig2, ax2 = plt.subplots(figsize=(10, 5))
    for k, (nom, col) in enumerate(zip("ABC", "rgb")):
        ax2.plot(phi, [r["i"][k] for r in orden], f"{col}-",
                 label=f"Fase {nom}")
    ax2.axhline(0, color="k", linewidth=0.6)
    ax2.set_xlabel("phi: angulo del vector de corriente en el marco ABC "
                   "[grad electricos]")
    ax2.set_ylabel("Corriente de fase [A]")
    ax2.set_title(f"Corrientes trifasicas aplicadas - {i_rms:g} A RMS")
    ax2.grid(True, alpha=0.4)
    ax2.legend(loc="best")
    fig2.tight_layout()
    ruta_c = os.path.join(cfg["carpeta_sim"], "corrientes_trifasicas.png")
    fig2.savefig(ruta_c, dpi=150)
    plt.close(fig2)
    log(f"[out] Graficas -> {ruta_t}")
    return [ruta_t, ruta_c]


def _aviso_torque_cero(cfg, r_tq, estado):
    """Explica el torque = 0 con el diagnostico de la geometria."""
    interno = comunes.es_rotor_interno(cfg)
    lineas = [
        "ATENCION: el torque dio EXACTAMENTE 0 con corriente aplicada"
        + (" (se detuvo la corrida tras los primeros casos para no gastar "
           "el barrido completo)." if estado == "torque_cero" else "."),
        "Causa: la etiqueta de aire del entrehierro quedo dentro del grupo "
        "del rotor y el tensor de Maxwell ponderado devuelve 0.",
        f"Radio usado para torque: {r_tq:g} mm (rotor "
        f"{'interno' if interno else 'externo'}).",
    ]
    try:
        diag = comunes.diagnosticar_interfaz(cfg["fem_origen"], cfg["rotor"],
                                             cfg["r_interfaz"], r_tq)
        lineas += diag["info"]
        if diag["r_tq_sugerido"] is not None:
            lineas.append(f"-> Escribe {diag['r_tq_sugerido']:g} en 'Radio "
                          "interfaz SOLO para torque' y vuelve a ejecutar.")
    except Exception:                        # noqa: BLE001
        lineas.append("Con rotor externo el radio debe quedar por ENCIMA de "
                      "la etiqueta de aire del gap; con rotor interno, por "
                      "DEBAJO (y siempre dentro del entrehierro).")
    return "\n".join(lineas)


# ============================================================================
# Orquestador (lo llama la interfaz en un hilo aparte)
# ============================================================================
def ejecutar(cfg, log=print, progreso=None, cancelado=None):
    """Corre la simulacion completa. Devuelve un dict con:
    ok, cancelado, estado, errores, resumen, archivos."""
    pp = int(cfg["pole_pairs"])
    pasos_pp = int(cfg["pasos"])
    i_rms = float(cfg["irms"])
    i_peak = i_rms * math.sqrt(2.0)
    offset = float(cfg.get("phase_offset", 0.0))
    paso_elec = 360.0 / pasos_pp
    r_rot = cfg["r_interfaz"]
    r_tq = cfg.get("r_interfaz_torque") or r_rot

    if cfg.get("smoke"):
        lista = [0, max(1, pasos_pp // 4)]
        log(f"[smoke] Prueba rapida: solo pasos {lista} (+ calibracion)")
    else:
        lista = list(range(pasos_pp + 1))

    jobs = [("C", 0, 0.0), ("C", 1, GIRO_CALIB_ELEC / pp)]
    for p in lista:
        phi = p * paso_elec + offset
        rad = math.radians(phi)
        jobs.append(("T", p, phi,
                     i_peak * math.cos(rad),
                     i_peak * math.cos(rad - 2.0 * math.pi / 3.0),
                     i_peak * math.cos(rad + 2.0 * math.pi / 3.0)))

    log("=" * 70)
    log(f"Curva T(delta): {len(jobs) - 2} solves de torque + 2 de "
        f"calibracion, I = {i_rms:g} A RMS, profundidad = "
        f"{cfg['profundidad_mm']} mm, r_interfaz torque = {r_tq} mm, "
        f"rotacion = {r_rot} mm")
    log("=" * 70)

    t0 = time.time()
    os.makedirs(cfg["carpeta_sim"], exist_ok=True)
    comunes.preparar_bases(cfg, log, [(_base_torque(cfg), r_tq),
                                      (_base_rotacion(cfg), r_rot)])

    corte = _Corte(cancelado)
    ceros = [0, False]                     # [n con T = 0, hubo T != 0]

    def al_recibir(i, total, r):
        if r["tipo"] == "T" and r["err"] is None and i_rms > 0:
            if abs(r["torque"]) < 1e-9:
                ceros[0] += 1
            else:
                ceros[1] = True
            if ceros[0] >= CEROS_PARA_CORTAR and not ceros[1] \
                    and corte.motivo is None:
                corte.cortar(f"Corte: los primeros {ceros[0]} casos con "
                             "corriente dieron torque exactamente 0")
        if r["tipo"] == "C":
            est = "ok" if r["err"] is None else f"FALLO: {r['err']}"
            log(f"  calibracion {r['k']} (rotor +{r['theta_mech']:.4f} grad "
                f"mec, vacio)  {est}  ({r['dt']:.0f} s)  [{i}/{total}]")
        elif r["err"] is None:
            log(f"  paso {r['paso']:2d}  phi={r['phi']:7.1f} grad  "
                f"T={r['torque']:+9.3f} N.m  ({r['dt']:.0f} s)  "
                f"[{i}/{total}]")
        else:
            log(f"  paso {r['paso']:2d} FALLO: {r['err']}  [{i}/{total}]")
        if progreso:
            progreso(i, total)

    resultados, _pend, estado = comunes.correr_pool(
        cfg, _resolver_caso, jobs, al_recibir, corte, log)
    if estado == "cancelado" and corte.motivo is not None:
        estado = "torque_cero"

    cal = {r["k"]: r["flujos"] for r in resultados
           if r["tipo"] == "C" and r["err"] is None and r["flujos"]}
    filas = [r for r in resultados if r["tipo"] == "T"]
    calib = calibrar(cal, log) if filas else None
    for r in filas:
        r["delta"] = (delta_carga(r["phi"], calib)
                      if calib and r["err"] is None else None)

    errores = [r for r in resultados if r["err"] is not None]
    archivos = []
    resumen = ""
    aviso = None
    if filas:
        archivos.append(escribir_resultados(cfg, filas, calib, i_rms,
                                            i_peak, pasos_pp, log))
        try:
            archivos += graficar(cfg, filas, calib, i_rms, pasos_pp, log)
        except Exception as exc:             # noqa: BLE001
            log(f"[out] No se pudo graficar ({exc!r})")
        ok_filas = [r for r in filas if r["err"] is None]
        if ok_filas:
            mejor = max(ok_filas, key=lambda r: r["torque"])
            if calib:
                resumen = (f"T_max = {mejor['torque']:.3f} N.m en delta = "
                           f"{mejor['delta']:.1f} grad (phi = "
                           f"{mejor['phi']:.1f})")
            else:
                resumen = (f"T_max = {mejor['torque']:.3f} N.m en phi = "
                           f"{mejor['phi']:.1f} grad (SIN calibracion)")
            # mo_blockintegral(22) devuelve exactamente 0 si la etiqueta
            # de aire del entrehierro queda dentro del grupo del rotor
            if i_rms > 0 and all(abs(r["torque"]) < 1e-9 for r in ok_filas):
                resumen = "TODOS los torques dieron 0 (revisa r_interfaz)"
                aviso = _aviso_torque_cero(cfg, r_tq, estado)
                log("*" * 70)
                for linea in aviso.splitlines():
                    log(linea)
                log("*" * 70)

    comunes.limpiar_tmp(cfg, log)
    comunes.log_tiempos(log, t0, [r["dt"] for r in resultados])
    if errores:
        log(f"ATENCION: {len(errores)} casos fallaron:")
        for e in errores:
            nombre = (f"calibracion {e['k']}" if e["tipo"] == "C"
                      else f"paso {e['paso']}")
            log(f"  {nombre}: {e['err']}")

    return dict(ok=(estado == "ok" and not errores and aviso is None),
                estado=estado, cancelado=(estado == "cancelado"),
                errores=len(errores), resumen=resumen, aviso=aviso,
                archivos=[a for a in archivos if a and os.path.exists(a)])
