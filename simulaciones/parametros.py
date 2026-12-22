# -*- coding: utf-8 -*-
"""
Identificacion de parametros PMSM (lambda_M, Ld, Lq, R) en paralelo.

Metodo (dos pasadas, ambas paralelizadas):

  PASADA 1 - VACIO: rota el rotor un periodo electrico en N posiciones con
  I = 0. De la FFT del flujo enlazado se obtiene lambda_M (fundamental) y
  la calibracion del angulo electrico theta_e, ademas de la secuencia de
  fases.

  PASADA 2 - CORRIENTE ALINEADA: en cada posicion se inyectan corrientes
  trifasicas correspondientes a un vector espacial fijo en el marco del
  rotor (Park inversa, invariante en amplitud):
     caso "d":  i_d = -I_pico, i_q = 0   (desmagnetizante)
     caso "q":  i_d = 0,       i_q = +I_pico
  Con Park directa sobre los flujos:  Ld = (lam_d - lam_d_vacio)/i_d
                                      Lq = (lam_q - lam_q_vacio)/i_q
  restando el caso en vacio EN LA MISMA POSICION (cancela rizado de
  ranura). R sale del voltaje resistivo que FEMM reporta en los circuitos
  (solo la longitud activa: sumar cabezas de bobina aparte).

Adaptado de parametros_paralelo.py del kit "caracterizacion de motores".
"""
import math
import os
import time

from . import comunes


# ============================================================================
# Worker
# ============================================================================
def _resolver_caso(job):
    """job = (paso, caso, theta_mech_deg, i_a, i_b, i_c).
    Copia la base, rota el rotor, aplica corrientes y devuelve por fase
    (corriente, voltaje_resistivo, flujo_enlazado)."""
    import femm
    cfg = comunes._CFG
    paso, caso, theta, i_a, i_b, i_c = job
    t0 = time.time()
    try:
        femm.opendocument(comunes.copia_trabajo(cfg,
                                                comunes.base_paralelo(cfg)))
        if abs(theta) > 1e-12:
            femm.mi_clearselected()
            femm.mi_selectgroup(comunes.GRUPO_ROTOR)
            femm.mi_moverotate(0, 0, theta)
            femm.mi_clearselected()
        femm.mi_modifycircprop("A", 1, i_a)
        femm.mi_modifycircprop("B", 1, i_b)
        femm.mi_modifycircprop("C", 1, i_c)
        femm.mi_analyze(1)
        femm.mi_loadsolution()
        props = [femm.mo_getcircuitproperties(f) for f in "ABC"]
        femm.mo_close()
        femm.mi_close()
        return (paso, caso, theta, props, time.time() - t0, None)
    except Exception as exc:                 # noqa: BLE001
        for cerrar in (femm.mo_close, femm.mi_close):
            try:
                cerrar()
            except Exception:                # noqa: BLE001
                pass
        return (paso, caso, theta, None, time.time() - t0, repr(exc))


# ============================================================================
# Analisis
# ============================================================================
def _park(lam_abc, th_e, seq):
    la, lb, lc = lam_abc
    s = seq * 2.0 * math.pi / 3.0
    d = (2.0 / 3.0) * (la * math.cos(th_e) + lb * math.cos(th_e - s)
                       + lc * math.cos(th_e + s))
    q = -(2.0 / 3.0) * (la * math.sin(th_e) + lb * math.sin(th_e - s)
                        + lc * math.sin(th_e + s))
    return d, q


def calibrar_angulo(lam_a, lam_b):
    """FFT de lam_A sobre 1 periodo: fase inicial del eje d y secuencia."""
    import numpy as np
    n = len(lam_a)
    Xa = np.fft.rfft(lam_a)
    Xb = np.fft.rfft(lam_b)
    psi_a = float(np.angle(Xa[1]))
    dpsi = float(np.angle(Xb[1]) - np.angle(Xa[1]))
    dpsi = (dpsi + math.pi) % (2 * math.pi) - math.pi
    seq = 1 if dpsi < 0 else -1          # B retrasa 120 grados -> sec. ABC
    fuga = float(np.abs(Xa[2]) / max(np.abs(Xa[1]), 1e-30))
    lam_m = float(2.0 * np.abs(Xa[1]) / n)
    return psi_a, seq, lam_m, fuga


def procesar(cfg, res, n_pos, i_peak, i_rms, log):
    """Calcula lambda_M, Ld, Lq y R; escribe parametros_maquina.txt/.png.
    Devuelve (archivos, resumen)."""
    import numpy as np
    pp = cfg["pole_pairs"]
    frec = float(cfg["frec_mec_hz"])
    omega_mec = 2.0 * math.pi * frec
    w_e = omega_mec * pp
    dth_e = 2.0 * math.pi / n_pos

    tab = {}                       # (paso, caso) -> props
    for (paso, caso, _th, props, _dt, err) in res:
        if err is None and props is not None:
            tab[(paso, caso)] = props
    # la calibracion (FFT) necesita el vacio completo; Ld/Lq/R se promedian
    # sobre las posiciones que tengan los tres casos 0, d y q
    if not all((p, "0") in tab for p in range(n_pos)):
        log("[!] Pasada en vacio incompleta: se omite el analisis")
        return [], ""
    usables = [p for p in range(n_pos)
               if all((p, c) in tab for c in ("0", "d", "q"))]
    if not usables:
        log("[!] Ninguna posicion tiene los casos 0, d y q: se omite el "
            "analisis de parametros")
        return [], ""
    parcial = len(usables) < n_pos
    if parcial:
        log(f"[!] Ld, Lq y R se calculan con solo {len(usables)}/{n_pos} "
            "posiciones (faltan casos d/q en las demas)")

    lam0 = [[tab[(p, "0")][f][2] for p in range(n_pos)] for f in range(3)]
    psi_a, seq, lam_m, fuga = calibrar_angulo(lam0[0], lam0[1])

    ld_list, lq_list, lq0_list, r_list = [], [], [], []
    for p in usables:
        th_e = p * dth_e + psi_a
        l0 = _park([lam0[f][p] for f in range(3)], th_e, seq)
        ld_d, _ = _park([tab[(p, "d")][f][2] for f in range(3)], th_e, seq)
        _, lq_q = _park([tab[(p, "q")][f][2] for f in range(3)], th_e, seq)
        ld_list.append((ld_d - l0[0]) / (-i_peak))
        lq_list.append((lq_q - l0[1]) / (+i_peak))
        lq0_list.append(l0[1])
        for caso in ("d", "q"):
            for f in range(3):
                i, v, _ = tab[(p, caso)][f]
                if abs(i) > 0.3 * i_peak:
                    r_list.append(v / i)

    Ld = float(np.mean(ld_list)); sLd = float(np.std(ld_list))
    Lq = float(np.mean(lq_list)); sLq = float(np.std(lq_list))
    R = float(np.mean(r_list))
    lq0 = float(np.mean(np.abs(lq0_list)))

    # derivados a la velocidad de referencia (id = 0, iq = i_peak)
    T_dq = 1.5 * pp * lam_m * i_peak
    v_d = -w_e * Lq * i_peak
    v_q = R * i_peak + w_e * lam_m
    v_pico = math.hypot(v_d, v_q)

    out = []
    a = out.append
    a("=" * 72)
    a(f"PARAMETROS PMSM (modelo dq) - {cfg['etiqueta']}")
    a(f"Archivo FEM: {os.path.basename(cfg['fem_origen'])}")
    a("=" * 72)
    a(f"Posiciones por periodo elec : {n_pos}   corriente de prueba: "
      f"{i_rms:.1f} A RMS ({i_peak:.2f} A pico)")
    if parcial:
        a(f"  *** Ld, Lq y R con solo {len(usables)}/{n_pos} posiciones "
          f"(usadas: {usables})")
    a(f"Pares de polos              : {pp}   "
      f"(f_e = {pp*frec:.0f} Hz a {frec:g} Hz mec)")
    a(f"Secuencia de fases          : {'A-B-C' if seq==1 else 'A-C-B'}")
    a(f"Fuga espectral k=2/k=1      : {100*fuga:.3f} %")
    if fuga > 0.05:
        a("  *** ADVERTENCIA: fuga alta -> el numero de pares de polos")
        a("  *** configurado probablemente NO corresponde al archivo FEM.")
    a("")
    a(f"lambda_M  = {lam_m*1e3:10.4f} mWb   (flujo del iman, pico fund.)")
    a(f"Ld        = {Ld*1e6:10.2f} uH    (+-{sLd*1e6:.2f} uH entre "
      f"posiciones, a i_d = {-i_peak:.1f} A)")
    a(f"Lq        = {Lq*1e6:10.2f} uH    (+-{sLq*1e6:.2f} uH, a "
      f"i_q = {+i_peak:.1f} A)")
    a(f"saliencia Lq/Ld = {Lq/Ld:8.3f}")
    a(f"R_fase    = {R*1e3:10.3f} mohm  (SOLO longitud activa "
      f"{cfg['profundidad_mm']:g} mm; sumar cabezas de bobina aparte)")
    a("")
    a(f"ke (fase, pico) = lambda_M = {lam_m:.6f} V/(rad/s elec)   "
      f"= {lam_m*w_e/(frec*60):.4f} V/rpm-mec (pico)")
    a(f"kt (id=0)       = 1.5*p*lambda_M = {1.5*pp*lam_m:.4f} N.m/A_pico "
      f"= {1.5*pp*lam_m*math.sqrt(2):.4f} N.m/A_rms")
    a("")
    a(f"--- Derivados a {frec*60:.0f} rpm, id=0, iq={i_peak:.1f} A ---")
    a(f"Torque dq estimado    : {T_dq:8.2f} N.m   "
      f"(validar contra la curva T(delta))")
    a(f"V terminal fase pico  : {v_pico:8.2f} V  "
      f"({v_pico/math.sqrt(2):.2f} V rms fase, "
      f"{v_pico*math.sqrt(3)/math.sqrt(2):.2f} V rms linea-linea)")
    a("")
    a("Chequeos de consistencia:")
    a(f"  lambda_q en vacio / lambda_M = {100*lq0/lam_m:.3f} %  "
      f"(~0 si la calibracion de angulo es correcta)")
    a("Notas: Park invariante en amplitud; Ld medido con id "
      "desmagnetizante; con saturacion Ld,Lq dependen de la corriente "
      "(repetir con otra corriente para mapear).")

    reporte = "\n".join(out)
    log(reporte)
    ruta_txt = os.path.join(cfg["carpeta_sim"], "parametros_maquina.txt")
    with open(ruta_txt, "w", encoding="utf-8") as fh:
        fh.write(reporte + "\n")
    log(f"[out] Parametros -> {ruta_txt}")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    th_mech = [p * comunes.periodo_elec_deg(cfg) / n_pos
               for p in range(n_pos)]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.6))
    for f, nom in enumerate("ABC"):
        ax1.plot(th_mech, lam0[f], "o-", ms=3, label=f"Fase {nom}")
    ax1.set_xlabel("theta mecanico [grad]")
    ax1.set_ylabel("Flujo enlazado en vacio [Wb]")
    ax1.set_title(f"{cfg['etiqueta']}: vacio  "
                  f"(lambda_M = {lam_m*1e3:.3f} mWb)")
    ax1.grid(alpha=0.4); ax1.legend()
    ax2.plot(usables, [x * 1e6 for x in ld_list], "o-",
             label=f"Ld (media {Ld*1e6:.1f} uH)")
    ax2.plot(usables, [x * 1e6 for x in lq_list], "s-",
             label=f"Lq (media {Lq*1e6:.1f} uH)")
    ax2.axhline(Ld * 1e6, ls="--", lw=0.8, color="C0")
    ax2.axhline(Lq * 1e6, ls="--", lw=0.8, color="C1")
    ax2.set_xlabel("posicion (paso)")
    ax2.set_ylabel("Inductancia [uH]")
    ax2.set_title(f"{cfg['etiqueta']}: Ld/Lq por posicion  "
                  f"(Lq/Ld = {Lq/Ld:.3f})")
    ax2.grid(alpha=0.4); ax2.legend()
    fig.tight_layout()
    ruta_png = os.path.join(cfg["carpeta_sim"], "parametros_maquina.png")
    fig.savefig(ruta_png, dpi=150)
    plt.close(fig)
    log(f"[out] Grafica -> {ruta_png}")

    resumen = (f"lambda_M = {lam_m*1e3:.3f} mWb, Ld = {Ld*1e6:.1f} uH, "
               f"Lq = {Lq*1e6:.1f} uH, R = {R*1e3:.2f} mohm")
    if parcial:
        resumen += f" (solo {len(usables)}/{n_pos} posiciones)"
    return [ruta_txt, ruta_png], resumen


# ============================================================================
# Orquestador (lo llama la interfaz en un hilo aparte)
# ============================================================================
def ejecutar(cfg, log=print, progreso=None, cancelado=None):
    """Corre la identificacion completa (2 pasadas, cada una en el pool
    robusto de comunes). Devuelve un dict con: ok, cancelado, estado,
    errores, resumen, archivos (lista de rutas)."""
    n_pos = int(cfg["pasos"])
    if cfg.get("smoke"):
        n_pos = min(n_pos, 4)
        log(f"[smoke] Prueba rapida: posiciones reducidas a {n_pos}")
    i_rms = float(cfg["irms"])
    i_peak = i_rms * math.sqrt(2.0)
    dth_mech = comunes.periodo_elec_deg(cfg) / n_pos
    total = 3 * n_pos

    log("=" * 70)
    log(f"Identificacion de parametros dq: {n_pos} posiciones x 3 casos = "
        f"{total} solves, {i_rms:g} A RMS, "
        f"profundidad = {cfg['profundidad_mm']} mm")
    log("=" * 70)

    t0 = time.time()
    os.makedirs(cfg["carpeta_sim"], exist_ok=True)
    comunes.preparar_base(cfg, log)

    def hacer_al_recibir(base):
        def al_recibir(i, _total_local, fila):
            paso, caso, _th, _props, dt, err = fila
            est = "ok" if err is None else f"FALLO: {err}"
            log(f"  pos {paso:2d} caso {caso}  {est}  ({dt:.0f} s)  "
                f"[{base + i}/{total}]")
            if progreso:
                progreso(base + i, total)
        return al_recibir

    resultados = []
    calib = None

    # ---- pasada 1: vacio -------------------------------------------------
    jobs1 = [(p, "0", p * dth_mech, 0.0, 0.0, 0.0) for p in range(n_pos)]
    log(f"[pasada 1/2] vacio: {len(jobs1)} solves")
    filas1, _pend, estado = comunes.correr_pool(
        cfg, _resolver_caso, jobs1, hacer_al_recibir(0), cancelado, log)
    resultados += filas1

    if estado == "ok":
        lamA = [None] * n_pos
        lamB = [None] * n_pos
        for (paso, caso, _t, props, _d, err) in filas1:
            if caso == "0" and err is None and props is not None:
                lamA[paso] = props[0][2]
                lamB[paso] = props[1][2]
        if any(x is None for x in lamA):
            log("[!] Pasada en vacio incompleta: se aborta la pasada de "
                "inyeccion d/q")
        else:
            psi_a, seq, lam_m, fuga = calibrar_angulo(lamA, lamB)
            calib = (psi_a, seq)
            log(f"[calib] psi_A = {math.degrees(psi_a):+.2f} grad elec, "
                f"secuencia {'ABC' if seq == 1 else 'ACB'}, "
                f"lambda_M ~ {lam_m*1e3:.3f} mWb, fuga k2 {100*fuga:.2f} %")
            if fuga > 0.05:
                log("  *** ADVERTENCIA: fuga espectral alta, los pares de "
                    "polos podrian no corresponder al archivo FEM")

    # ---- pasada 2: casos d y q -------------------------------------------
    if estado == "ok" and calib is not None:
        psi_a, seq = calib
        s = seq * 2.0 * math.pi / 3.0
        jobs2 = []
        for p in range(n_pos):
            th_e = p * (2.0 * math.pi / n_pos) + psi_a
            for caso, (i_d, i_q) in (("d", (-i_peak, 0.0)),
                                     ("q", (0.0, +i_peak))):
                ia = i_d * math.cos(th_e) - i_q * math.sin(th_e)
                ib = i_d * math.cos(th_e - s) - i_q * math.sin(th_e - s)
                ic = i_d * math.cos(th_e + s) - i_q * math.sin(th_e + s)
                jobs2.append((p, caso, p * dth_mech, ia, ib, ic))
        log(f"[pasada 2/2] inyeccion d/q: {len(jobs2)} solves")
        filas2, _pend, estado = comunes.correr_pool(
            cfg, _resolver_caso, jobs2, hacer_al_recibir(n_pos), cancelado,
            log)
        resultados += filas2

    errores = [r for r in resultados if r[5] is not None]
    archivos = []
    resumen = ""
    # un timeout en la pasada 2 deja posiciones parciales: se analizan;
    # una cancelacion del usuario no
    if calib is not None and estado != "cancelado":
        try:
            archivos, resumen = procesar(cfg, resultados, n_pos,
                                         i_peak, i_rms, log)
        except Exception as exc:             # noqa: BLE001
            log(f"[out] Fallo el analisis ({exc!r})")

    comunes.limpiar_tmp(cfg, log)
    comunes.log_tiempos(log, t0, [r[4] for r in resultados])
    if errores:
        log(f"ATENCION: {len(errores)} casos fallaron")

    return dict(ok=(estado == "ok" and not errores and bool(archivos)),
                estado=estado, cancelado=(estado == "cancelado"),
                errores=len(errores), resumen=resumen,
                archivos=[a for a in archivos if a and os.path.exists(a)])
