# -*- coding: utf-8 -*-
"""
Utilidades comunes a los tres motores de simulacion (torque, voltaje,
parametros dq): verificacion de polos, preparacion de bases, pool de
workers FEMM robusto (timeout, limpieza de procesos) y limpieza de
temporales.

Claves esperadas en cfg (todas serializables: viajan a los workers):
    fem_origen         ruta absoluta del .FEM a simular (copia de trabajo)
    etiqueta           nombre corto de la maquina (titulos de graficas)
    carpeta_sim        carpeta absoluta de salida de ESTA simulacion
    pole_pairs         pares de polos (int)
    imanes_por_polo    etiquetas de iman por polo en el .FEM (int, def. 1)
    rotor              "externo" (def.) o "interno"
    irms               corriente de fase [A RMS]
    r_interfaz         radio de la interfaz rotor/estator para ROTAR el
                       rotor (voltaje, parametros, calibracion del torque)
    r_interfaz_torque  radio para medir torque con el tensor de Maxwell
                       (si falta se usa r_interfaz) [mm]
    r_dominio          radio que abarca todo el dominio [mm]
    profundidad_mm     profundidad axial de la maquina [mm]
    frec_mec_hz        frecuencia mecanica de giro [Hz]
    workers            instancias FEMM simultaneas
    timeout_s          segundos sin que termine ningun caso antes de abortar
    keep_tmp           conservar tmp_paralelo al terminar (bool)
    smoke              prueba rapida de pocos pasos (bool)
    pasos              pasos/muestras/posiciones por periodo electrico
    phase_offset       desfase inicial del vector de corriente [grad elec]
"""
import atexit
import ctypes
import math
import multiprocessing as mp
import os
import shutil
import subprocess
import time

GRUPO_ROTOR = 1
GRUPO_ESTATOR = 0
TIMEOUT_DEFECTO_S = 1800.0
NOMBRE_FEMM = "femm.exe"
# procesos que femm.exe lanza como hijos: sobreviven si se mata solo el padre
HIJOS_FEMM = ("fkn.exe", "triangle.exe")
_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# estado por proceso worker (lo fija _init_worker)
_CFG = None
_ERROR_INIT = None


def periodo_elec_deg(cfg):
    """Un periodo electrico en grados mecanicos."""
    return 360.0 / cfg["pole_pairs"]


def carpeta_tmp(cfg):
    return os.path.join(cfg["carpeta_sim"], "tmp_paralelo")


def base_paralelo(cfg, nombre="base_paralelo.FEM"):
    return os.path.join(carpeta_tmp(cfg), nombre)


def copia_trabajo(cfg, base):
    """Copia limpia de la base para UN caso: un caso que falla no deja el
    documento en un estado que contamine al siguiente."""
    work = os.path.join(carpeta_tmp(cfg), f"w{os.getpid()}.FEM")
    shutil.copy(base, work)
    return work


def es_rotor_interno(cfg):
    return str(cfg.get("rotor", "externo")).strip().lower() == "interno"


# ============================================================================
# Verificacion de polos (lectura del .FEM como texto, sin FEMM)
# ============================================================================
def leer_fem(ruta_fem):
    """Lee la geometria del .FEM como texto (sin FEMM). Devuelve dict con
    materiales [dict(nombre, hc, sigma)], nodos [(x, y)], segmentos
    [(n1, n2)], arcos [(n1, n2, angulo_deg)] y etiquetas
    [dict(x, y, r, mat (1-based, 0 = sin material), circuito)]."""
    with open(ruta_fem, encoding="latin-1") as f:
        lineas = f.read().splitlines()
    materiales = []
    en_bloques = False
    secciones = {}
    for i, linea in enumerate(lineas):
        s = linea.strip()
        if s.startswith("["):
            en_bloques = s.startswith("[BlockProps]")
            for tag in ("[NumPoints]", "[NumSegments]", "[NumArcSegments]",
                        "[NumBlockLabels]"):
                if s.startswith(tag):
                    secciones[tag] = i
            continue
        if not en_bloques or "=" not in s:
            continue
        clave, valor = (x.strip() for x in s.split("=", 1))
        if clave == "<BlockName>":
            materiales.append(dict(nombre=valor.strip('"'), hc=0.0,
                                   sigma=0.0))
        elif clave in ("<H_c>", "<Sigma>") and materiales:
            try:
                materiales[-1]["hc" if clave == "<H_c>" else "sigma"] = \
                    float(valor)
            except ValueError:
                pass
    if "[NumBlockLabels]" not in secciones:
        raise ValueError("el archivo no tiene seccion [NumBlockLabels]")

    def filas(tag):
        if tag not in secciones:
            return []
        i = secciones[tag]
        n = int(lineas[i].split("=", 1)[1])
        return [l.split() for l in lineas[i + 1: i + 1 + n] if l.split()]

    nodos = [(float(c[0]), float(c[1])) for c in filas("[NumPoints]")]
    segmentos = [(int(c[0]), int(c[1])) for c in filas("[NumSegments]")]
    arcos = [(int(c[0]), int(c[1]), float(c[2]))
             for c in filas("[NumArcSegments]")]
    etiquetas = []
    for c in filas("[NumBlockLabels]"):
        x, y = float(c[0]), float(c[1])
        etiquetas.append(dict(x=x, y=y, r=math.hypot(x, y),
                              mat=int(float(c[2])),
                              circuito=int(float(c[4])) if len(c) > 4 else 0))
    return dict(materiales=materiales, nodos=nodos, segmentos=segmentos,
                arcos=arcos, etiquetas=etiquetas)


def _material(geo, etiqueta):
    k = etiqueta["mat"]
    return geo["materiales"][k - 1] if 0 < k <= len(geo["materiales"]) \
        else None


def _es_iman(geo, etiqueta):
    m = _material(geo, etiqueta)
    return m is not None and m["hc"] > 0


def _es_aire(geo, etiqueta):
    m = _material(geo, etiqueta)
    return (m is not None and m["hc"] == 0 and m["sigma"] == 0
            and etiqueta["circuito"] == 0)


def contar_imanes(ruta_fem):
    """Cuenta las etiquetas de bloque cuyo material tiene H_c > 0.
    Devuelve (n_etiquetas, nombres_de_materiales_iman)."""
    geo = leer_fem(ruta_fem)
    cuenta = sum(1 for e in geo["etiquetas"] if _es_iman(geo, e))
    nombres = [m["nombre"] for m in geo["materiales"] if m["hc"] > 0]
    return cuenta, nombres


def verificar_polos(ruta_fem, pole_pairs, imanes_por_polo):
    """Compara las etiquetas de iman del .FEM con 2 x pares x imanes/polo.
    Devuelve (ok, mensaje)."""
    encontrados, materiales = contar_imanes(ruta_fem)
    esperado = 2 * int(pole_pairs) * int(imanes_por_polo)
    if not materiales:
        return False, ("el .FEM no tiene ningun material con H_c > 0 "
                       "(no se encontraron imanes)")
    detalle = (f"{encontrados} etiquetas de iman (materiales con H_c > 0: "
               f"{', '.join(materiales)}); esperado 2 x {pole_pairs} pares "
               f"x {imanes_por_polo} iman(es)/polo = {esperado}")
    return encontrados == esperado, detalle


# ============================================================================
# Diagnostico del radio de interfaz (lectura del .FEM, sin FEMM)
# ============================================================================
def _radios_arco(p1, p2, ang_deg, n=48):
    """Radios (respecto al origen) muestreados a lo largo de un arco FEMM,
    que va de p1 a p2 en sentido antihorario abarcando ang_deg."""
    (x1, y1), (x2, y2) = p1, p2
    a = math.radians(ang_deg)
    d = math.hypot(x2 - x1, y2 - y1)
    if d == 0 or abs(a) < 1e-12:
        return [math.hypot(x1, y1), math.hypot(x2, y2)]
    radio = d / (2.0 * math.sin(a / 2.0))
    h = math.sqrt(max(radio * radio - (d / 2.0) ** 2, 0.0))
    if a > math.pi:
        h = -h
    cx = (x1 + x2) / 2.0 - (y2 - y1) / d * h
    cy = (y1 + y2) / 2.0 + (x2 - x1) / d * h
    t1 = math.atan2(y1 - cy, x1 - cx)
    return [math.hypot(cx + radio * math.cos(t1 + a * k / n),
                       cy + radio * math.sin(t1 + a * k / n))
            for k in range(n + 1)]


def _rango_segmento(p1, p2):
    """(radio minimo, radio maximo) de un segmento recto."""
    (x1, y1), (x2, y2) = p1, p2
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / l2))
    r_min = math.hypot(x1 + t * dx, y1 + t * dy)
    return r_min, max(math.hypot(x1, y1), math.hypot(x2, y2))


def _mm(x):
    """Radio con todos sus decimales utiles (149.40003, no 149.4)."""
    return f"{x:.5f}".rstrip("0").rstrip(".")


def diagnosticar_interfaz(ruta_fem, rotor, r_rot, r_tq=None):
    """Revisa el radio de interfaz contra la geometria del .FEM.

    Rotacion (r_rot): no debe pasar por nodos ni cortar segmentos/arcos
    (si no, al girar se desarma la geometria) y todos los imanes deben
    quedar del lado del rotor (si no, el tipo de rotor esta mal).

    Torque (r_tq): el tensor de Maxwell ponderado da EXACTAMENTE 0 si la
    etiqueta de aire del entrehierro queda dentro del grupo del rotor. El
    entrehierro se toma como el anillo libre de nodos alrededor de r_rot;
    sus etiquetas de aire deben quedar del lado del estator.

    Devuelve dict(errores_rot=[...], aviso_tq=str|None,
    r_tq_sugerido=float|None, info=[...])."""
    geo = leer_fem(ruta_fem)
    interno = str(rotor).strip().lower() == "interno"
    nodos = geo["nodos"]
    errores, info = [], []
    tol = 1e-4

    # --- radio de rotacion ------------------------------------------------
    radios_nodos = sorted(math.hypot(x, y) for x, y in nodos)
    en_circulo = sum(1 for r in radios_nodos if abs(r - r_rot) < tol)
    if en_circulo:
        errores.append(f"el radio de interfaz {r_rot:g} mm pasa justo por "
                       f"{en_circulo} nodos de la geometria")
    cortes = 0
    for n1, n2 in geo["segmentos"]:
        if n1 < len(nodos) and n2 < len(nodos):
            r_min, r_max = _rango_segmento(nodos[n1], nodos[n2])
            if r_min < r_rot - tol and r_max > r_rot + tol:
                cortes += 1
    for n1, n2, ang in geo["arcos"]:
        if n1 < len(nodos) and n2 < len(nodos):
            rs = _radios_arco(nodos[n1], nodos[n2], ang)
            if min(rs) < r_rot - tol and max(rs) > r_rot + tol:
                cortes += 1
    if cortes:
        errores.append(f"el circulo r = {r_rot:g} mm corta {cortes} lineas "
                       "o arcos de la geometria: al girar el rotor se "
                       "desarma el modelo (debe caer en el aire del "
                       "entrehierro)")

    imanes = [e["r"] for e in geo["etiquetas"] if _es_iman(geo, e)]
    if imanes:
        mal = [r for r in imanes if (r > r_rot if interno else r < r_rot)]
        if mal:
            if len(mal) == len(imanes):
                otro = "externo" if interno else "interno"
                errores.append(
                    f"TODOS los imanes (r = {min(imanes):g}..{max(imanes):g}"
                    f" mm) quedan {'fuera' if interno else 'dentro'} del "
                    f"radio de interfaz {r_rot:g} mm: el rotor parece "
                    f"{otro.upper()}; revisa 'Tipo de rotor'")
            else:
                errores.append(
                    f"{len(mal)} de {len(imanes)} imanes quedan del lado "
                    f"del estator con r_interfaz = {r_rot:g} mm")

    # --- entrehierro y radio de torque -------------------------------------
    # (solo si el radio de rotacion es valido: si no, el anillo alrededor
    # de r_rot no es el entrehierro y la sugerencia no tendria sentido)
    abajo = [r for r in radios_nodos if r < r_rot - tol]
    arriba = [r for r in radios_nodos if r > r_rot + tol]
    aviso_tq = sugerido = None
    if errores:
        info.append("radio de rotacion invalido: no se analiza el radio de "
                    "torque hasta corregirlo")
    elif abajo and arriba:
        lo, hi = abajo[-1], arriba[0]
        gap = sorted(e["r"] for e in geo["etiquetas"]
                     if _es_aire(geo, e) and lo < e["r"] < hi)
        info.append(f"entrehierro (anillo sin nodos alrededor de r_interfaz)"
                    f": {_mm(lo)} .. {_mm(hi)} mm; etiquetas de aire en el "
                    f"gap: {', '.join(_mm(r) for r in gap) or 'ninguna'}")
        if gap:
            if interno:
                sugerido = round((lo + gap[0]) / 2.0, 4)
                lado = (f"ENTRE la superficie del rotor ({_mm(lo)} mm) y la "
                        f"etiqueta de aire del gap ({_mm(gap[0])} mm)")
            else:
                sugerido = round((gap[-1] + hi) / 2.0, 4)
                lado = (f"ENTRE la etiqueta de aire del gap ({_mm(gap[-1])} "
                        f"mm) y la superficie del rotor ({_mm(hi)} mm)")
            info.append(f"radio para torque: debe quedar {lado}; "
                        f"sugerido {sugerido:g} mm")
            if r_tq is not None:
                malas = [r for r in gap
                         if (r <= r_tq if interno else r >= r_tq)]
                if malas:
                    aviso_tq = (
                        f"Con r_interfaz de torque = {r_tq:g} mm la etiqueta "
                        f"de aire del entrehierro (r = {_mm(malas[0])} mm) "
                        "queda dentro del grupo del ROTOR y el tensor de "
                        "Maxwell devuelve torque = 0 en todos los pasos. "
                        f"Con rotor {'interno' if interno else 'externo'} el "
                        f"radio debe quedar {lado}.")
        else:
            info.append("no hay etiqueta de aire en el entrehierro: no se "
                        "puede verificar el radio de torque")
    return dict(errores_rot=errores, aviso_tq=aviso_tq,
                r_tq_sugerido=sugerido, info=info)


# ============================================================================
# Utilidades electricas
# ============================================================================
def clarke_angulo(fa, fb, fc):
    """Angulo [grad] del vector espacial de (fa, fb, fc) con la convencion
    A-B-C: fa = cos(t), fb = cos(t - 120), fc = cos(t + 120) -> t."""
    alfa = (2.0 / 3.0) * (fa - 0.5 * fb - 0.5 * fc)
    beta = (2.0 / 3.0) * (math.sqrt(3.0) / 2.0) * (fb - fc)
    return math.degrees(math.atan2(beta, alfa))


def log_tiempos(log, t0, tiempos):
    total = time.time() - t0
    n = len(tiempos)
    suma = sum(tiempos)
    prom = suma / n if n else 0.0
    log("-" * 70)
    log(f"Listo en {total:.0f} s de reloj: {n} solves, promedio "
        f"{prom:.1f} s por solve, suma {suma:.0f} s -> aceleracion "
        f"efectiva ~x{suma / max(total, 1e-9):.1f}")


# ============================================================================
# Preparacion de bases (proceso principal)
# ============================================================================
def preparar_bases(cfg, log, bases):
    """Prepara una o varias bases a partir del .FEM: probdef con la
    profundidad pedida, corrientes de fase a cero y grupos rotor/estator
    partidos por el radio de interfaz de cada base.
    bases: lista de (ruta_destino, r_interfaz).
    Rotor externo: todo el dominio -> rotor, r < r_interfaz -> estator.
    Rotor interno: todo el dominio -> estator, r < r_interfaz -> rotor."""
    import femm
    interno = es_rotor_interno(cfg)
    os.makedirs(carpeta_tmp(cfg), exist_ok=True)
    log("[prep] Abriendo FEMM (oculto) para preparar los archivos base...")
    log(f"[prep] Origen: {cfg['fem_origen']}")
    femm.openfemm(1)
    try:
        for destino, r_int in bases:
            shutil.copy(cfg["fem_origen"], destino)
            femm.opendocument(destino)
            femm.mi_probdef(0, "millimeters", "planar", 1.0e-8,
                            cfg["profundidad_mm"], 30, 0)
            for fase in "ABC":           # el .FEM debe tener circuitos A, B, C
                femm.mi_modifycircprop(fase, 1, 0.0)
            femm.mi_clearselected()
            femm.mi_selectcircle(0, 0, cfg["r_dominio"], 4)
            femm.mi_setgroup(GRUPO_ESTATOR if interno else GRUPO_ROTOR)
            femm.mi_clearselected()
            femm.mi_selectcircle(0, 0, r_int, 4)
            femm.mi_setgroup(GRUPO_ROTOR if interno else GRUPO_ESTATOR)
            femm.mi_clearselected()
            femm.mi_saveas(destino)
            femm.mi_close()
            log(f"[prep] {os.path.basename(destino)} lista "
                f"(r_interfaz = {r_int} mm)")
        log(f"[prep] Rotor {'interno' if interno else 'externo'}, "
            f"{cfg['pole_pairs']} pares de polos, periodo electrico = "
            f"{periodo_elec_deg(cfg):.4f} grad mec, profundidad = "
            f"{cfg['profundidad_mm']} mm")
    finally:
        femm.closefemm()


def preparar_base(cfg, log):
    """Base unica con el radio de rotacion (voltaje y parametros)."""
    preparar_bases(cfg, log, [(base_paralelo(cfg), cfg["r_interfaz"])])


# ============================================================================
# Procesos de FEMM: registro de PIDs y limpieza del arbol completo
# ============================================================================
def _procesos_toolhelp():
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD),
                    ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = [wintypes.HANDLE,
                                    ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [wintypes.HANDLE,
                                   ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snap is None or snap == ctypes.c_void_p(-1).value:
        raise OSError("CreateToolhelp32Snapshot fallo")
    try:
        entrada = PROCESSENTRY32W()
        entrada.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        procesos = []
        ok = k32.Process32FirstW(snap, ctypes.byref(entrada))
        while ok:
            procesos.append((int(entrada.th32ProcessID),
                             int(entrada.th32ParentProcessID),
                             entrada.szExeFile.lower()))
            ok = k32.Process32NextW(snap, ctypes.byref(entrada))
        return procesos
    finally:
        k32.CloseHandle(snap)


def _procesos_tasklist():
    salida = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                            capture_output=True, text=True,
                            creationflags=_SIN_VENTANA).stdout
    procesos = []
    for linea in salida.splitlines():
        cols = [c.strip('"') for c in linea.split('","')]
        if len(cols) >= 2 and cols[1].isdigit():
            procesos.append((int(cols[1]), None, cols[0].lower()))
    return procesos


def listar_procesos():
    """Lista de (pid, pid_padre, nombre_en_minusculas)."""
    try:
        return _procesos_toolhelp()
    except Exception:                        # noqa: BLE001
        return _procesos_tasklist()


def pids_femm():
    return {pid for pid, _pp, nombre in listar_procesos()
            if nombre == NOMBRE_FEMM}


def _femm_vivos(pids):
    pids = set(pids or ())
    return {pid for pid, _pp, nom in listar_procesos()
            if pid in pids and nom in (NOMBRE_FEMM,) + HIJOS_FEMM}


def esperar_salida_femm(pids, espera_s=10.0):
    """closefemm() pide a FEMM que salga pero no espera a que el proceso
    termine: se le da un margen antes de forzar nada."""
    limite = time.time() + espera_s
    while time.time() < limite:
        if not _femm_vivos(pids):
            return True
        time.sleep(0.25)
    return False


def matar_femm(pids, log=None):
    """Mata con taskkill /F /T el arbol de cada femm.exe registrado y los
    fkn.exe/triangle.exe que hayan quedado huerfanos de esos PIDs. Solo
    toca procesos que HOY se llaman femm.exe (un PID reutilizado por otro
    programa no se toca). Devuelve cuantos procesos se terminaron."""
    pids = set(pids or ())
    if not pids:
        return 0
    procesos = listar_procesos()
    femm_vivos = {pid for pid, _pp, nom in procesos
                  if nom == NOMBRE_FEMM and pid in pids}
    huerfanos = {pid for pid, pp, nom in procesos
                 if nom in HIJOS_FEMM and pp in pids and pp not in femm_vivos}
    for pid in femm_vivos | huerfanos:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, creationflags=_SIN_VENTANA)
    n = len(femm_vivos) + len(huerfanos)
    if n and log is not None:
        log(f"[pool] Procesos FEMM terminados a la fuerza: {len(femm_vivos)} "
            f"femm.exe (con su arbol) y {len(huerfanos)} solver/mallador "
            "huerfanos")
    return n


def _leer_pids(dir_pids):
    pids = set()
    if os.path.isdir(dir_pids):
        for nombre in os.listdir(dir_pids):
            if nombre.endswith(".pid"):
                try:
                    with open(os.path.join(dir_pids, nombre)) as f:
                        pids.update(int(x) for x in f.read().split())
                except (OSError, ValueError):
                    pass
    return pids


# ============================================================================
# Pool de workers
# ============================================================================
def _init_worker(cfg, lock, dir_pids):
    """Inicializador de cada worker: guarda el cfg, abre su instancia oculta
    de FEMM y registra el PID del femm.exe que le toco (diferencia de la
    lista de procesos antes/despues, bajo un lock para no confundirse con
    los demas workers)."""
    global _CFG, _ERROR_INIT
    _CFG = cfg
    try:
        import femm
        with lock:
            antes = pids_femm()
            femm.openfemm(1)
            nuevos = pids_femm() - antes
        atexit.register(femm.closefemm)
        with open(os.path.join(dir_pids, f"w{os.getpid()}.pid"), "w") as f:
            f.write(" ".join(str(p) for p in sorted(nuevos)))
    except Exception as exc:                 # noqa: BLE001
        # si el initializer lanzara, el Pool relanzaria workers sin fin
        _ERROR_INIT = repr(exc)


def _llamar(args):
    worker, idx, job = args
    if _ERROR_INIT is not None:
        return idx, None, _ERROR_INIT
    return idx, worker(job), None


def _abortar(pool, dir_pids, log):
    """pool.terminate() NO ejecuta el atexit de los workers (closefemm), asi
    que despues se matan explicitamente los FEMM registrados."""
    try:
        pool.terminate()
        pool.join()
    except Exception:                        # noqa: BLE001
        pass
    matar_femm(_leer_pids(dir_pids), log)


def _cerrar_normal(pool, dir_pids, log, espera_s=90.0):
    """Final normal: close()/join() para que cada worker salga limpio y
    corra su atexit (closefemm); luego se matan los que hayan quedado."""
    pool.close()
    limite = time.time() + espera_s
    try:
        for proc in list(pool._pool):
            proc.join(max(0.0, limite - time.time()))
        if any(p.is_alive() for p in pool._pool):
            log("[pool] Algun worker no termino a tiempo: se fuerza el cierre")
            _abortar(pool, dir_pids, log)
            return
    except AttributeError:
        pass
    pool.join()
    pids = _leer_pids(dir_pids)
    if not esperar_salida_femm(pids):
        log("[pool] Alguna instancia de FEMM no cerro sola en 10 s")
        matar_femm(pids, log)


def correr_pool(cfg, worker, jobs, al_recibir, cancelado, log):
    """Reparte los jobs entre N instancias FEMM y llama
    al_recibir(n_recibidos, total, fila) por cada resultado.

    - Timeout de inactividad: si ningun caso termina en cfg['timeout_s']
      segundos, se aborta (FEMM colgado) conservando lo ya recibido.
    - Al abortar (cancelacion, timeout o error) se ejecuta terminate() y se
      matan con taskkill /F /T los femm.exe registrados y sus hijos.

    Devuelve (resultados, pendientes, estado): resultados en el orden de
    los jobs, los jobs sin resultado, y estado = "ok", "cancelado" o
    "timeout"."""
    jobs = list(jobs)
    total = len(jobs)
    if total == 0:
        return [], [], "ok"
    if cancelado is not None and cancelado.is_set():
        return [], jobs, "cancelado"
    timeout_s = float(cfg.get("timeout_s") or TIMEOUT_DEFECTO_S)
    n = max(1, min(int(cfg["workers"]), total))
    dir_pids = os.path.join(carpeta_tmp(cfg), "pids")
    shutil.rmtree(dir_pids, ignore_errors=True)
    os.makedirs(dir_pids, exist_ok=True)
    log(f"[pool] Lanzando {n} instancias de FEMM (ocultas); timeout sin "
        f"avance = {timeout_s:.0f} s")

    lock = mp.Lock()
    pool = mp.Pool(processes=n, initializer=_init_worker,
                   initargs=(cfg, lock, dir_pids))
    recibidos = {}
    estado = "ok"
    error_init = None
    try:
        it = pool.imap_unordered(_llamar, [(worker, i, job)
                                           for i, job in enumerate(jobs)])
        ultimo = time.time()
        while len(recibidos) < total:
            if cancelado is not None and cancelado.is_set():
                estado = "cancelado"
                break
            try:
                idx, fila, err = it.next(timeout=1.0)
            except mp.TimeoutError:
                if time.time() - ultimo > timeout_s:
                    estado = "timeout"
                    break
                continue
            except StopIteration:
                break
            if err is not None:
                estado, error_init = "error", err
                break
            ultimo = time.time()
            recibidos[idx] = fila
            al_recibir(len(recibidos), total, fila)
    except BaseException:
        _abortar(pool, dir_pids, log)
        raise

    if estado == "ok":
        _cerrar_normal(pool, dir_pids, log)
    else:
        if estado == "cancelado":
            motivo = getattr(cancelado, "motivo", None) or \
                "Cancelado por el usuario"
            log(f"[pool] {motivo}: deteniendo workers y FEMM")
        elif estado == "timeout":
            log(f"[pool] TIMEOUT: ningun caso termino en {timeout_s:.0f} s "
                "(FEMM colgado o caso demasiado lento): se aborta y se "
                "conservan los resultados parciales")
        _abortar(pool, dir_pids, log)
    if error_init is not None:
        raise RuntimeError(f"No se pudo abrir FEMM en un worker: "
                           f"{error_init}")

    resultados = [recibidos[i] for i in sorted(recibidos)]
    pendientes = [jobs[i] for i in range(total) if i not in recibidos]
    if pendientes:
        log(f"[pool] {len(pendientes)} de {total} casos quedaron sin "
            f"resultado; los analisis usan los {len(resultados)} "
            "disponibles")
    return resultados, pendientes, estado


def limpiar_tmp(cfg, log, intentos=5, espera_s=2.0):
    """Borra tmp_paralelo reintentando: un fkn.exe que tarda en morir
    mantiene archivos bloqueados ("Device or resource busy")."""
    tmp = carpeta_tmp(cfg)
    if cfg.get("keep_tmp"):
        log(f"[tmp] Se conservan los temporales en {tmp}")
        return
    for intento in range(intentos):
        shutil.rmtree(tmp, ignore_errors=True)
        if not os.path.exists(tmp):
            return
        if intento < intentos - 1:
            time.sleep(espera_s)
    log(f"[tmp] No se pudo borrar {tmp} (archivos en uso): se puede "
        "borrar a mano")
