# -*- coding: utf-8 -*-
"""
FEM inducida (back-EMF) en paralelo, en vacio o en carga.

Barre UN periodo electrico completo con N muestras de rotacion mecanica
del ROTOR (N+1 puntos: el ultimo cierra el periodo y sirve de
verificacion). El estator con los devanados A, B, C queda fijo. En cada
punto captura el flujo enlazado por fase; el voltaje se deriva como
v = dlam/dt por diferencia central periodica y se analiza el THD por FFT.

Modo VACIO (id = iq = 0): identico al script original del kit.

Modo CARGA (id o iq distintos de 0): en cada posicion se inyectan
corrientes trifasicas de un vector espacial (id, iq) FIJO en el marco del
rotor (Park inversa, invariante en amplitud), girando sincronizadas con la
rotacion. El angulo electrico inicial del eje d respecto al eje magnetico
de la fase A puede:
  - calibrarse automaticamente con una pasada previa en vacio (FFT del
    flujo, igual que la identificacion de parametros): 2x solves, y de
    regalo la comparacion vacio vs carga en las mismas posiciones, o
  - fijarse manualmente (se asume secuencia ABC): 1x solves.
El voltaje reportado es la FEM interna (dlam/dt): no incluye la caida
resistiva R*i.

Adaptado de voltaje_paralelo.py del kit "caracterizacion de motores".
"""
import math
import os
import time

from . import comunes
from .parametros import calibrar_angulo


def _dth_deg(cfg):
    return comunes.periodo_elec_deg(cfg) / int(cfg["pasos"])


# ============================================================================
# Workers
# ============================================================================
def _resolver_paso(paso):
    """Vacio: copia la base, rota el rotor el angulo total del paso,
    resuelve con I = 0 y devuelve los flujos enlazados."""
    import femm
    cfg = comunes._CFG
    theta = paso * _dth_deg(cfg)
    t0 = time.time()
    try:
        femm.opendocument(comunes.copia_trabajo(cfg,
                                                comunes.base_paralelo(cfg)))
        if paso > 0:
            femm.mi_clearselected()
            femm.mi_selectgroup(comunes.GRUPO_ROTOR)
            femm.mi_moverotate(0, 0, theta)
            femm.mi_clearselected()
        femm.mi_analyze(1)
        femm.mi_loadsolution()
        _, _, fl_a = femm.mo_getcircuitproperties("A")
        _, _, fl_b = femm.mo_getcircuitproperties("B")
        _, _, fl_c = femm.mo_getcircuitproperties("C")
        femm.mo_close()
        femm.mi_close()
        return (paso, theta, fl_a, fl_b, fl_c, time.time() - t0, None)
    except Exception as exc:                 # noqa: BLE001
        _cerrar_docs(femm)
        return (paso, theta, float("nan"), float("nan"), float("nan"),
                time.time() - t0, repr(exc))


def _cerrar_docs(femm):
    for cerrar in (femm.mo_close, femm.mi_close):
        try:
            cerrar()
        except Exception:                    # noqa: BLE001
            pass


def _resolver_paso_carga(job):
    """Carga: job = (paso, i_a, i_b, i_c). Igual que el caso en vacio pero
    ademas inyecta las corrientes de fase (ya calculadas con Park inversa
    para la posicion del rotor de este paso)."""
    import femm
    cfg = comunes._CFG
    paso, i_a, i_b, i_c = job
    theta = paso * _dth_deg(cfg)
    t0 = time.time()
    try:
        femm.opendocument(comunes.copia_trabajo(cfg,
                                                comunes.base_paralelo(cfg)))
        if paso > 0:
            femm.mi_clearselected()
            femm.mi_selectgroup(comunes.GRUPO_ROTOR)
            femm.mi_moverotate(0, 0, theta)
            femm.mi_clearselected()
        femm.mi_modifycircprop("A", 1, i_a)
        femm.mi_modifycircprop("B", 1, i_b)
        femm.mi_modifycircprop("C", 1, i_c)
        femm.mi_analyze(1)
        femm.mi_loadsolution()
        _, _, fl_a = femm.mo_getcircuitproperties("A")
        _, _, fl_b = femm.mo_getcircuitproperties("B")
        _, _, fl_c = femm.mo_getcircuitproperties("C")
        femm.mo_close()
        femm.mi_close()
        return (paso, theta, fl_a, fl_b, fl_c, time.time() - t0, None,
                i_a, i_b, i_c)
    except Exception as exc:                 # noqa: BLE001
        _cerrar_docs(femm)
        return (paso, theta, float("nan"), float("nan"), float("nan"),
                time.time() - t0, repr(exc), i_a, i_b, i_c)


# ============================================================================
# Post-procesado
# ============================================================================
def _voltaje_central_periodico(lam, dth_rad, omega_mec):
    """v = dlam/dt por diferencia central usando la periodicidad de las n
    muestras unicas. Devuelve lista de n+1 valores (el ultimo repite el
    primero)."""
    n = len(lam)
    v = []
    for i in range(n):
        d = (lam[(i + 1) % n] - lam[(i - 1) % n]) / (2.0 * dth_rad)
        v.append(d * omega_mec)
    v.append(v[0])
    return v


def procesar(cfg, filas, log, nombre_txt="flujo_resultados.txt",
             condicion="I_A = I_B = I_C = 0 A (vacio)",
             con_corrientes=False):
    """Escribe el archivo de resultados. Si el barrido esta completo
    devuelve ademas las series lam (n+1 por fase) y v para graficas y
    THD."""
    n = int(cfg["pasos"])
    n_puntos = n + 1
    frec = float(cfg["frec_mec_hz"])
    omega = 2.0 * math.pi * frec
    filas = sorted(filas, key=lambda r: r[0])
    ok = [f for f in filas if f[6] is None]
    completo = len(ok) == n_puntos

    dth_deg = _dth_deg(cfg)
    dth_rad = math.radians(dth_deg)
    f_e = frec * cfg["pole_pairs"]

    ruta_txt = os.path.join(cfg["carpeta_sim"], nombre_txt)
    lam = v = None
    with open(ruta_txt, "w") as f:
        f.write("# Flujo enlazado y voltaje inducido por fase\n")
        f.write(f"# Archivo FEM: {os.path.basename(cfg['fem_origen'])}\n")
        f.write(f"# Frecuencia mecanica: {frec:g} Hz "
                f"(omega_m = {omega:.4f} rad/s)\n")
        f.write(f"# Pares de polos: {cfg['pole_pairs']} "
                f"(f_electrica = {f_e:.1f} Hz)\n")
        f.write(f"# Pasos: {n_puntos} de {dth_deg:.6f} grad mec "
                f"(1 periodo electrico = "
                f"{comunes.periodo_elec_deg(cfg):.4f} grad)\n")
        f.write(f"# Corrientes: {condicion}\n")
        f.write(f"# Profundidad axial: {cfg['profundidad_mm']} mm\n")
        f.write(f"# Radio interfaz rotor/estator: {cfg['r_interfaz']} mm\n")
        f.write("# Generado por femm_interface (curva de voltaje)\n")
        if con_corrientes:
            f.write("# columnas: paso, theta_mech_deg, lam_A_Wb, lam_B_Wb, "
                    "lam_C_Wb, I_A_A, I_B_A, I_C_A\n")
        else:
            f.write("# columnas: paso, theta_mech_deg, lam_A_Wb, lam_B_Wb, "
                    "lam_C_Wb\n")
        for fila in filas:
            (paso, th, la, lb, lc, _dt, err) = fila[:7]
            if err is None:
                linea = f"{paso}\t{th:.4f}\t{la:.6e}\t{lb:.6e}\t{lc:.6e}"
                if con_corrientes:
                    linea += (f"\t{fila[7]:.4f}\t{fila[8]:.4f}"
                              f"\t{fila[9]:.4f}")
                f.write(linea + "\n")
            else:
                f.write(f"# paso {paso} FALLO: {err}\n")

        if completo:
            lam = [[f_[2] for f_ in ok], [f_[3] for f_ in ok],
                   [f_[4] for f_ in ok]]
            v = [_voltaje_central_periodico(l[:n], dth_rad, omega)
                 for l in lam]
            f.write("\n# --- voltaje inducido por fase (dif. central "
                    "periodica) ---\n")
            f.write("# FEM interna v = dlam/dt: NO incluye la caida "
                    "resistiva R*i\n")
            f.write("# theta_mech_deg, v_A_V, v_B_V, v_C_V\n")
            for i in range(n_puntos):
                f.write(f"{i * dth_deg:.4f}\t{v[0][i]:.6f}\t"
                        f"{v[1][i]:.6f}\t{v[2][i]:.6f}\n")
    log(f"[out] Resultados -> {ruta_txt}")
    return ruta_txt, completo, lam, v, ok


def graficar_flujo(cfg, ok, v, log, nombre_png="flujo_voltaje.png",
                   condicion="vacio"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    frec = float(cfg["frec_mec_hz"])
    th = [f_[1] for f_ in ok]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 8), sharex=True)
    for i, (col, nom) in enumerate(zip("012", "ABC")):
        ax1.plot(th, [f_[2 + i] for f_ in ok], "o-", ms=3,
                 label=f"Fase {nom}", color=f"C{col}")
        ax2.plot(th, v[i], "o-", ms=3, label=f"$v_{nom}$", color=f"C{col}")
    ax1.set_ylabel("Flujo enlazado [Wb]")
    ax1.set_title(f"{cfg['etiqueta']} - {condicion}, {frec:g} Hz mec, "
                  f"{cfg['pole_pairs']} pares de polos")
    ax2.set_xlabel("Angulo mecanico [grad]")
    ax2.set_ylabel("Voltaje inducido [V]")
    for ax in (ax1, ax2):
        ax.grid(alpha=0.4)
        ax.legend(loc="upper right")
    fig.tight_layout()
    ruta = os.path.join(cfg["carpeta_sim"], nombre_png)
    fig.savefig(ruta, dpi=140)
    plt.close(fig)
    log(f"[out] Grafica -> {ruta}")
    return ruta


def graficar_comparacion(cfg, ok0, v0, okc, vc, condicion, log):
    """Fase A en vacio vs en carga (flujo y voltaje)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    th0 = [f_[1] for f_ in ok0]
    thc = [f_[1] for f_ in okc]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 8), sharex=True)
    ax1.plot(th0, [f_[2] for f_ in ok0], "o--", ms=3, color="C0",
             label="vacio")
    ax1.plot(thc, [f_[2] for f_ in okc], "o-", ms=3, color="C3",
             label=condicion)
    ax2.plot(th0, v0[0], "o--", ms=3, color="C0", label="vacio")
    ax2.plot(thc, vc[0], "o-", ms=3, color="C3", label=condicion)
    ax1.set_ylabel("Flujo enlazado fase A [Wb]")
    ax1.set_title(f"{cfg['etiqueta']} - fase A: vacio vs carga")
    ax2.set_xlabel("Angulo mecanico [grad]")
    ax2.set_ylabel("Voltaje inducido fase A [V]")
    for ax in (ax1, ax2):
        ax.grid(alpha=0.4)
        ax.legend(loc="upper right")
    fig.tight_layout()
    ruta = os.path.join(cfg["carpeta_sim"], "comparacion_vacio_carga.png")
    fig.savefig(ruta, dpi=140)
    plt.close(fig)
    log(f"[out] Comparacion vacio/carga -> {ruta}")
    return ruta


def analizar_thd(cfg, lam, v, log, condicion="vacio"):
    """FFT sobre las n muestras (1 periodo exacto). Escribe
    analisis_THD.txt y analisis_THD.png. Devuelve (archivos, resumen)."""
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = int(cfg["pasos"])
    frec = float(cfg["frec_mec_hz"])
    f_e = frec * cfg["pole_pairs"]
    w_e = 2 * np.pi * f_e
    kmax = n // 2 - 1 if n % 2 == 0 else n // 2
    dth_deg = _dth_deg(cfg)
    per_deg = comunes.periodo_elec_deg(cfg)

    lam_n = np.array([l[:n] for l in lam])                # (3, n)

    # chequeo de periodicidad: el punto n debe repetir el 0
    err_per = 0.0
    for l in lam:
        amp_ = (max(l) - min(l)) / 2.0
        if amp_ > 0:
            err_per = max(err_per, abs(l[n] - l[0]) / amp_)

    X = np.fft.rfft(lam_n, axis=1)
    amp = np.abs(X) / (n / 2.0)
    amp[:, 0] /= 2.0
    if n % 2 == 0:
        amp[:, -1] /= 2.0
    k = np.arange(amp.shape[1])
    amp_v = amp * (k * w_e)          # |V_k| = k*w_e*|Lam_k| (exacto)

    # linea-linea por fasores (el triplen se cancela en estrella)
    Vfas = 1j * k * w_e * X / (n / 2.0)
    Vll = np.array([Vfas[0] - Vfas[1], Vfas[1] - Vfas[2],
                    Vfas[2] - Vfas[0]])
    amp_ll = np.abs(Vll)

    def thd(a):
        return float(np.sqrt(np.sum(a[2:kmax + 1] ** 2)) / a[1])

    out = []
    p = out.append
    p("=" * 72)
    p(f"ANALISIS DE DISTORSION ARMONICA - {cfg['etiqueta']} ({condicion}, "
      f"{frec:g} Hz mec)")
    p("=" * 72)
    p(f"Pares de polos            : {cfg['pole_pairs']}")
    p(f"Frecuencia electrica fund.: {f_e:.1f} Hz (w_e = {w_e:.1f} rad/s)")
    p(f"Muestras por periodo      : {n} (armonicos 2..{kmax})")
    p(f"Cierre del periodo        : error {100*err_per:.3f} % de la amplitud")
    if err_per > 0.02:
        p("  *** ADVERTENCIA: el periodo NO cierra. El numero de pares de")
        p("  *** polos configurado probablemente no corresponde al archivo")
        p("  *** FEM simulado. THD y espectro NO son confiables.")
    p("")
    p("--- Fundamental ------------------------------------------------")
    p(f"{'Fase':<5}{'Lam1 [mWb]':>12}{'V1 pico [V]':>13}{'V1 rms [V]':>12}")
    for i, nom in enumerate("ABC"):
        p(f"{nom:<5}{amp[i,1]*1e3:>12.4f}{amp_v[i,1]:>13.3f}"
          f"{amp_v[i,1]/math.sqrt(2):>12.3f}")
    p("")
    p("--- Espectro (% de la fundamental, promedio 3 fases) ------------")
    m_l = amp.mean(axis=0)
    m_v = amp_v.mean(axis=0)
    m_ll = amp_ll.mean(axis=0)
    p(f"{'k':>3}{'f [Hz]':>8}{'flujo %':>10}{'voltaje %':>11}"
      f"{'linea-linea %':>15}")
    for kk in range(2, kmax + 1):
        p(f"{kk:>3}{kk*f_e:>8.0f}{100*m_l[kk]/m_l[1]:>10.4f}"
          f"{100*m_v[kk]/m_v[1]:>11.4f}{100*m_ll[kk]/m_ll[1]:>15.4f}")
    p("")
    p(f"--- THD por fase (k = 2..{kmax}) -----------------------------------")
    p(f"{'Fase':<6}{'THD flujo %':>12}{'THD voltaje %':>15}"
      f"{'THD linea-linea %':>19}")
    for i, (nom, ll) in enumerate(zip("ABC", ("AB", "BC", "CA"))):
        p(f"{nom:<6}{100*thd(amp[i]):>12.3f}{100*thd(amp_v[i]):>15.3f}"
          f"{100*thd(amp_ll[i]):>17.3f} ({ll})")
    thd_v_medio = 100 * float(sum(thd(a) for a in amp_v) / 3.0)
    p(f"{'medio':<6}{100*sum(thd(a) for a in amp)/3.0:>12.3f}"
      f"{thd_v_medio:>15.3f}"
      f"{100*sum(thd(a) for a in amp_ll)/3.0:>17.3f}")
    p("")
    p("Notas: 'voltaje' derivado espectralmente (|V_k| = k*w_e*|Lam_k|).")
    p("La resta linea-linea cancela los triplens (3, 9, 15) en estrella.")
    p("El voltaje es la FEM interna (dlam/dt): no incluye R*i.")

    reporte = "\n".join(out)
    log(reporte)
    ruta_txt = os.path.join(cfg["carpeta_sim"], "analisis_THD.txt")
    with open(ruta_txt, "w", encoding="utf-8") as fh:
        fh.write(reporte + "\n")

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))
    ks = np.arange(2, kmax + 1)
    axes[0].bar(ks - 0.2, 100 * m_l[2:kmax+1] / m_l[1], 0.4,
                label="flujo enlazado", color="tab:blue")
    axes[0].bar(ks + 0.2, 100 * m_v[2:kmax+1] / m_v[1], 0.4,
                label="voltaje inducido", color="tab:red")
    axes[0].set_yscale("log")
    axes[0].set_xticks(ks)
    axes[0].set_xlabel("orden armonico (electrico)")
    axes[0].set_ylabel("% de la fundamental")
    axes[0].set_title(f"Espectro armonico {cfg['etiqueta']} "
                      f"(promedio 3 fases)")
    axes[0].grid(True, which="both", alpha=0.3)
    axes[0].legend()

    th = np.arange(n + 1) * dth_deg
    thf = np.linspace(0, per_deg, 720)
    fase1 = np.angle(1j * w_e * X[0, 1] / (n / 2.0))
    v_fund = amp_v[0, 1] * np.cos(2 * np.pi * thf / per_deg + fase1)
    axes[1].plot(th, v[0], "o-", ms=3, lw=1, color="tab:red",
                 label="v_A simulada")
    axes[1].plot(thf, v_fund, "--", lw=1.2, color="k",
                 label=f"fundamental ({f_e:.0f} Hz)")
    axes[1].set_xlabel("theta mecanico [grad]")
    axes[1].set_ylabel("V")
    axes[1].set_title(f"Fase A ({condicion}): "
                      f"THD_v = {100*thd(amp_v[0]):.2f} %")
    axes[1].grid(alpha=0.3)
    axes[1].legend()
    fig.tight_layout()
    ruta_png = os.path.join(cfg["carpeta_sim"], "analisis_THD.png")
    fig.savefig(ruta_png, dpi=150)
    plt.close(fig)
    log(f"[out] Analisis THD -> {ruta_txt}")

    v1_rms = float(sum(amp_v[i, 1] for i in range(3)) / 3.0) / math.sqrt(2)
    resumen = (f"V1 = {v1_rms:.2f} V rms/fase a {f_e:.0f} Hz, "
               f"THD_v medio = {thd_v_medio:.2f} %")
    return [ruta_txt, ruta_png], resumen


# ============================================================================
# Orquestador (lo llama la interfaz en un hilo aparte)
# ============================================================================
def _jobs_carga(cfg, pasos, id_pk, iq_pk, psi_rad, seq):
    """Corrientes trifasicas de cada paso: vector (id, iq) fijo en el marco
    del rotor, Park inversa invariante en amplitud. El angulo electrico
    avanza 2*pi/n por paso, sincronizado con la rotacion del rotor."""
    n = int(cfg["pasos"])
    s = seq * 2.0 * math.pi / 3.0
    jobs = []
    for p in pasos:
        th_e = p * (2.0 * math.pi / n) + psi_rad
        ia = id_pk * math.cos(th_e) - iq_pk * math.sin(th_e)
        ib = id_pk * math.cos(th_e - s) - iq_pk * math.sin(th_e - s)
        ic = id_pk * math.cos(th_e + s) - iq_pk * math.sin(th_e + s)
        jobs.append((p, ia, ib, ic))
    return jobs


def ejecutar(cfg, log=print, progreso=None, cancelado=None):
    """Corre la simulacion completa (vacio, o carga con corrientes dq).
    Devuelve un dict con: ok, cancelado, errores, resumen, archivos."""
    n = int(cfg["pasos"])
    n_puntos = n + 1
    id_rms = float(cfg.get("id_rms", 0.0) or 0.0)
    iq_rms = float(cfg.get("iq_rms", 0.0) or 0.0)
    con_corriente = abs(id_rms) > 1e-12 or abs(iq_rms) > 1e-12
    psi_manual = cfg.get("psi_d_deg", None)
    auto_calibrar = con_corriente and psi_manual is None

    if cfg.get("smoke"):
        pasos = [0, 1]
        log("[smoke] Prueba rapida: pasos 0 y 1 (sin THD ni graficas)")
        if auto_calibrar:
            auto_calibrar = False
            psi_manual = 0.0
            log("[smoke] Con corriente y angulo automatico: se usa "
                "angulo 0 y la secuencia seleccionada SOLO para probar "
                "que corre")
    else:
        pasos = list(range(n_puntos))

    condicion = (f"id = {id_rms:g} A RMS, iq = {iq_rms:g} A RMS "
                 "(marco del rotor)" if con_corriente
                 else "I_A = I_B = I_C = 0 A (vacio)")
    total_solves = len(pasos) * (2 if auto_calibrar else 1)

    log("=" * 70)
    log(f"Barrido de FEM inducida: {total_solves} solves, {condicion}, "
        f"{cfg['frec_mec_hz']:g} Hz mec, "
        f"profundidad = {cfg['profundidad_mm']} mm")
    if con_corriente:
        log("El vector (id, iq) gira sincronizado con el rotor "
            "(Park inversa, invariante en amplitud; A pico = A RMS * raiz2)")
    log("=" * 70)

    t0 = time.time()
    os.makedirs(cfg["carpeta_sim"], exist_ok=True)
    comunes.preparar_base(cfg, log)

    hechos_previos = [0]

    def hacer_al_recibir():
        base = hechos_previos[0]

        def al_recibir(i, _total_local, fila):
            paso, th, la = fila[0], fila[1], fila[2]
            err = fila[6]
            dt = fila[5]
            if err is None:
                log(f"  paso {paso:2d}  theta={th:7.4f} grad  "
                    f"lam_A={la:+.4e} Wb  ({dt:.0f} s)  "
                    f"[{base + i}/{total_solves}]")
            else:
                log(f"  paso {paso:2d} FALLO: {err}  "
                    f"[{base + i}/{total_solves}]")
            if progreso:
                progreso(base + i, total_solves)
        return al_recibir

    archivos = []
    resumen = ""
    errores_total = 0
    cancel = False
    estado = "ok"
    filas_vacio = None
    ok0 = v0 = None
    psi_rad = math.radians(float(psi_manual)) if psi_manual is not None \
        else 0.0
    # secuencia para el modo manual (el modo auto la detecta y la pisa)
    seq_texto = str(cfg.get("seq_fases", "ABC")).upper()
    seq = -1 if seq_texto == "ACB" else 1

    # ---- pasada en vacio (siempre en modo vacio; en carga solo si se
    # ---- calibra automaticamente el angulo del eje d) --------------------
    if not con_corriente or auto_calibrar:
        if auto_calibrar:
            log(f"[pasada 1/2] vacio (calibracion del eje d): "
                f"{len(pasos)} solves")
        filas_vacio, _pend, estado = comunes.correr_pool(
            cfg, _resolver_paso, pasos, hacer_al_recibir(), cancelado, log)
        cancel = estado != "ok"
        hechos_previos[0] += len(filas_vacio)
        errores_total += sum(1 for r in filas_vacio if r[6] is not None)

        if filas_vacio:
            nombre0 = ("flujo_resultados_vacio.txt" if con_corriente
                       else "flujo_resultados.txt")
            ruta0, completo0, lam0, v0, ok0 = procesar(
                cfg, filas_vacio, log, nombre_txt=nombre0)
            archivos.append(ruta0)
            if not con_corriente:
                if completo0:
                    try:
                        archivos.append(graficar_flujo(cfg, ok0, v0, log))
                    except Exception as exc:     # noqa: BLE001
                        log(f"[out] No se pudo graficar ({exc!r})")
                    try:
                        arch_thd, resumen = analizar_thd(cfg, lam0, v0, log)
                        archivos += arch_thd
                    except Exception as exc:     # noqa: BLE001
                        log(f"[out] No se pudo analizar THD ({exc!r})")
                else:
                    log(f"[out] Barrido incompleto ({len(ok0)}/{n_puntos} "
                        "puntos): se omiten graficas y THD")
            elif not cancel:
                if completo0:
                    psi_rad, seq, lam_m, fuga = calibrar_angulo(
                        lam0[0][:n], lam0[1][:n])
                    log(f"[calib] psi_A = {math.degrees(psi_rad):+.2f} grad "
                        f"elec, secuencia {'ABC' if seq == 1 else 'ACB'}, "
                        f"lambda_M ~ {lam_m*1e3:.3f} mWb, "
                        f"fuga k2 {100*fuga:.2f} %")
                    if fuga > 0.05:
                        log("  *** ADVERTENCIA: fuga espectral alta, los "
                            "pares de polos podrian no corresponder al "
                            "archivo FEM: la alineacion d/q no es "
                            "confiable")
                else:
                    log("[!] Pasada en vacio incompleta: no se puede "
                        "calibrar el eje d, se aborta la pasada en carga")
                    con_corriente = False

    # ---- pasada en carga -------------------------------------------------
    filas_carga = None
    if con_corriente and not cancel:
        id_pk = id_rms * math.sqrt(2.0)
        iq_pk = iq_rms * math.sqrt(2.0)
        if psi_manual is not None:
            log(f"[carga] Angulo inicial del eje d manual: "
                f"{float(psi_manual):+.2f} grad elec, secuencia "
                f"{'ABC' if seq == 1 else 'ACB'} (definida por el usuario)")
        jobs = _jobs_carga(cfg, pasos, id_pk, iq_pk, psi_rad, seq)
        if auto_calibrar:
            log(f"[pasada 2/2] carga: {len(jobs)} solves")
        filas_carga, _pend, estado = comunes.correr_pool(
            cfg, _resolver_paso_carga, jobs, hacer_al_recibir(),
            cancelado, log)
        cancel = estado != "ok"
        errores_total += sum(1 for r in filas_carga if r[6] is not None)

        if filas_carga:
            ruta_c, completo_c, lam_c, v_c, ok_c = procesar(
                cfg, filas_carga, log,
                nombre_txt="flujo_resultados_carga.txt",
                condicion=condicion, con_corrientes=True)
            archivos.append(ruta_c)
            if completo_c:
                try:
                    archivos.append(graficar_flujo(
                        cfg, ok_c, v_c, log,
                        nombre_png="flujo_voltaje_carga.png",
                        condicion=f"carga ({condicion})"))
                except Exception as exc:         # noqa: BLE001
                    log(f"[out] No se pudo graficar ({exc!r})")
                try:
                    arch_thd, resumen = analizar_thd(
                        cfg, lam_c, v_c, log, condicion=condicion)
                    archivos += arch_thd
                    resumen = (f"(id={id_rms:g}, iq={iq_rms:g} A RMS) "
                               + resumen)
                except Exception as exc:         # noqa: BLE001
                    log(f"[out] No se pudo analizar THD ({exc!r})")
                if ok0 is not None and v0 is not None \
                        and len(ok0) == n_puntos:
                    try:
                        archivos.append(graficar_comparacion(
                            cfg, ok0, v0, ok_c, v_c,
                            f"id={id_rms:g}, iq={iq_rms:g} A RMS", log))
                    except Exception as exc:     # noqa: BLE001
                        log(f"[out] No se pudo graficar la comparacion "
                            f"({exc!r})")
            else:
                log(f"[out] Barrido en carga incompleto "
                    f"({len(ok_c)}/{n_puntos} puntos): se omiten "
                    "graficas y THD")

    comunes.limpiar_tmp(cfg, log)

    todas = (filas_vacio or []) + (filas_carga or [])
    comunes.log_tiempos(log, t0, [r[5] for r in todas])
    if errores_total:
        log(f"ATENCION: {errores_total} pasos fallaron (ver detalle "
            "arriba)")

    return dict(ok=(estado == "ok" and not errores_total), estado=estado,
                cancelado=(estado == "cancelado"),
                errores=errores_total, resumen=resumen,
                archivos=[a for a in archivos if a and os.path.exists(a)])
