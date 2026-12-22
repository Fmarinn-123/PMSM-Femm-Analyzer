# -*- coding: utf-8 -*-
"""
=============================================================================
  Interfaz grafica de caracterizacion de maquinas PMSM con FEMM 4.2
=============================================================================

Permite seleccionar cualquier archivo .FEM (con circuitos A, B y C),
definir los parametros de la maquina (corriente, radio de interfaz del
airgap, pares de polos, profundidad axial, etc.) y ejecutar en paralelo
las tres simulaciones del kit "caracterizacion de motores":

  - Curva de torque T(delta)
  - Curva de voltaje inducido (back-EMF) + analisis THD
  - Identificacion de parametros dq (lambda_M, Ld, Lq, R)

Los archivos auxiliares y los resultados se guardan en una carpeta cuyo
nombre y ubicacion define el usuario antes de iniciar la simulacion.

Uso:  python app.py   (o doble clic en lanzar_interfaz.bat)
Requisitos: Windows + FEMM 4.2 + pip install pyfemm numpy matplotlib
"""
import importlib.util
import multiprocessing as mp
import os
import queue
import shutil
import sys
import threading
import time
import traceback

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import ayuda
from simulaciones import comunes, parametros, torque, voltaje

APP_TITULO = "Caracterización de máquinas PMSM — FEMM"

SIMULACIONES = {
    "torque": dict(
        titulo="Curva de torque",
        modulo=torque,
        subcarpeta="Simulacion_Torque",
        descripcion=(
            "Curva T(δ): el rotor queda fijo y el vector de corriente "
            "del estator gira un periodo eléctrico completo. Dos solves "
            "en vacío previos calibran el eje d, así el eje x es el "
            "ángulo de carga real δ (90° = corriente en el eje q). Usa la "
            "corriente de fase [A RMS] definida arriba. Genera "
            "torque_resultados.txt, torque_vs_delta.png y "
            "corrientes_trifasicas.png."),
        nota=("Prueba rápida (smoke): solo 2 pasos + calibración. Si el "
              "tensor de Maxwell necesita otro radio que la rotación (p. ej. "
              "la etiqueta de aire del gap cae justo en el radio de "
              "interfaz), usa el campo opcional: la calibración sigue "
              "usando el radio de interfaz general."),
    ),
    "voltaje": dict(
        titulo="Curva de voltaje",
        modulo=voltaje,
        subcarpeta="Simulacion_FEM",
        descripcion=(
            "FEM inducida: el ROTOR gira un periodo eléctrico completo "
            "(el estator queda fijo) y se registra el flujo enlazado por "
            "fase; el voltaje se obtiene por derivada central periódica "
            "y se analiza el THD por FFT. Con id = iq = 0 simula el "
            "vacío. Si defines corrientes dq, el vector (id, iq) gira "
            "sincronizado con el rotor (Park inversa) y se obtiene la "
            "FEM interna en carga."),
        nota=("Ángulo del eje d vacío = se calibra automáticamente con "
              "una pasada previa en vacío (duplica los solves, agrega la "
              "comparación vacío/carga y detecta sola la secuencia). Con "
              "ángulo manual debes elegir también la secuencia correcta "
              "(el log de una calibración previa la informa). Corrientes "
              "en A RMS (internamente ×√2). El voltaje reportado es "
              "dλ/dt, sin caída R·i. Muestras por periodo: número par."),
    ),
    "parametros": dict(
        titulo="Parámetros dq",
        modulo=parametros,
        subcarpeta="Parametros_Maquina",
        descripcion=(
            "Identificación del modelo dq (λM, Ld, Lq, R) en dos "
            "pasadas: vacío (calibración del ángulo eléctrico) e "
            "inyección de corriente en los ejes d y q. Usa la corriente "
            "de fase y la frecuencia mecánica definidas arriba. Genera "
            "parametros_maquina.txt y parametros_maquina.png."),
        nota=("Prueba rápida (smoke): máximo 4 posiciones. Ld y Lq "
              "dependen de la corriente por saturación: repetir con "
              "distintas corrientes para mapear."),
    ),
}

CARACTERES_INVALIDOS = '<>:"/\\|?*'


class Aplicacion(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITULO)
        self.geometry("1340x860")
        self.minsize(1150, 600)

        self._hilo = None
        self._cola = None
        self._cancelar_evt = None
        self._img_actual = None          # evita que el GC borre la imagen
        self._rutas_resultados = []
        self._carpeta_ultima = None
        self._botones_ejecutar = {}
        self._cfg_actual = None
        self._ruta_log_actual = None
        self._after_cola = None
        self._ventana_ayuda = None
        ttk.Style(self).configure("Ayuda.TButton", padding=(0, 0),
                                  font=("Segoe UI", 8, "bold"))

        self._crear_variables()
        self._crear_ui()
        self._comprobar_dependencias()
        self.protocol("WM_DELETE_WINDOW", self._al_cerrar)

    # ------------------------------------------------------------------
    # Variables
    # ------------------------------------------------------------------
    def _crear_variables(self):
        self.v_fem = tk.StringVar()
        self.v_ubicacion = tk.StringVar()
        self.v_nombre = tk.StringVar(
            value=f"caracterizacion_{time.strftime('%Y%m%d')}")

        self.v_polos = tk.StringVar(value="23")
        self.v_irms = tk.StringVar(value="50")
        self.v_rinterfaz = tk.StringVar(value="149.5")
        self.v_rdominio = tk.StringVar(value="1000")
        self.v_profundidad = tk.StringVar(value="30")
        self.v_frecuencia = tk.StringVar(value="9")
        self.v_workers = tk.StringVar(value="9")
        self.v_imanes_polo = tk.StringVar(value="1")
        self.v_rotor = tk.StringVar(value="externo")
        self.v_timeout = tk.StringVar(value="1800")
        self.v_omitir_polos = tk.BooleanVar(value=False)
        self.v_keep = tk.BooleanVar(value=False)
        self.v_smoke = tk.BooleanVar(value=False)

        self.v_pasos = {
            "torque": tk.StringVar(value="18"),
            "voltaje": tk.StringVar(value="36"),
            "parametros": tk.StringVar(value="12"),
        }
        self.v_offset_torque = tk.StringVar(value="0.0")
        self.v_ri_torque = tk.StringVar(value="")   # override opcional
        self.v_id_voltaje = tk.StringVar(value="0")
        self.v_iq_voltaje = tk.StringVar(value="0")
        self.v_psi_voltaje = tk.StringVar(value="")  # vacio = auto
        self.v_seq_voltaje = tk.StringVar(value="ABC")

    # ------------------------------------------------------------------
    # Construccion de la interfaz
    # ------------------------------------------------------------------
    def _crear_ui(self):
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        izq = self._crear_columna_desplazable()
        der = ttk.Frame(self, padding=(0, 8, 10, 8))
        der.grid(row=0, column=1, sticky="nsew")
        der.columnconfigure(0, weight=1)
        der.rowconfigure(0, weight=1)

        self._crear_seccion_archivos(izq)
        self._crear_seccion_parametros(izq)
        self._crear_seccion_simulaciones(izq)
        self._crear_seccion_progreso(izq)
        self._crear_panel_derecho(der)

    def _crear_columna_desplazable(self):
        """Columna izquierda dentro de un Canvas con barra vertical: en
        pantallas bajas (o con la ventana achicada) todo sigue accesible."""
        cont = ttk.Frame(self)
        cont.grid(row=0, column=0, sticky="nsw")
        cont.rowconfigure(0, weight=1)
        lienzo = tk.Canvas(cont, highlightthickness=0, borderwidth=0)
        barra = ttk.Scrollbar(cont, orient="vertical", command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        lienzo.grid(row=0, column=0, sticky="ns")
        barra.grid(row=0, column=1, sticky="ns")
        interior = ttk.Frame(lienzo, padding=(10, 8))
        lienzo.create_window((0, 0), window=interior, anchor="nw")

        def ajustar(_evento=None):
            lienzo.configure(scrollregion=lienzo.bbox("all"),
                             width=interior.winfo_reqwidth())

        def rueda(evento):
            if lienzo.winfo_height() < interior.winfo_reqheight():
                lienzo.yview_scroll(int(-evento.delta / 120), "units")

        interior.bind("<Configure>", ajustar)
        lienzo.bind("<Enter>", lambda _e: lienzo.bind_all("<MouseWheel>",
                                                          rueda))
        lienzo.bind("<Leave>", lambda _e: lienzo.unbind_all("<MouseWheel>"))
        return interior

    def _crear_seccion_archivos(self, padre):
        marco = ttk.LabelFrame(padre, text=" 1. Archivo y carpeta de salida ",
                               padding=8)
        marco.pack(fill="x", pady=(0, 8))
        marco.columnconfigure(1, weight=1)

        filas = [("Archivo .FEM:", self.v_fem, self._elegir_fem, "fem"),
                 ("Ubicación de salida:", self.v_ubicacion,
                  self._elegir_ubicacion, "ubicacion"),
                 ("Nombre de la carpeta:", self.v_nombre, None, "nombre")]
        for fila, (texto, var, examinar, ayuda_clave) in enumerate(filas):
            ttk.Label(marco, text=texto).grid(row=fila, column=0,
                                              sticky="w", pady=2)
            ttk.Entry(marco, textvariable=var, width=40).grid(
                row=fila, column=1, sticky="ew", padx=4)
            if examinar is not None:
                ttk.Button(marco, text="Examinar...", width=12,
                           command=examinar).grid(row=fila, column=2)
            self._boton_ayuda(marco, ayuda_clave).grid(
                row=fila, column=3, padx=(4, 0))

        self.lbl_destino = ttk.Label(marco, text="", foreground="gray")
        self.lbl_destino.grid(row=3, column=0, columnspan=4, sticky="w",
                              pady=(4, 0))
        ttk.Label(marco, text="El .FEM se copia a la carpeta de salida y "
                  "la simulación trabaja sobre esa copia: el archivo "
                  "original no se modifica.", foreground="gray",
                  wraplength=470, justify="left").grid(
            row=4, column=0, columnspan=4, sticky="w")
        self.v_ubicacion.trace_add("write", self._actualizar_destino)
        self.v_nombre.trace_add("write", self._actualizar_destino)
        self._actualizar_destino()

    def _actualizar_destino(self, *_args):
        ubi = self.v_ubicacion.get().strip()
        nom = self.v_nombre.get().strip()
        if ubi and nom:
            self.lbl_destino.config(
                text=f"Los resultados se guardarán en:  "
                     f"{os.path.join(ubi, nom)}")
        else:
            self.lbl_destino.config(
                text="Selecciona la ubicación y el nombre de la carpeta "
                     "de salida antes de ejecutar.")

    def _crear_seccion_parametros(self, padre):
        marco = ttk.LabelFrame(padre, text=" 2. Parámetros de la máquina ",
                               padding=8)
        marco.pack(fill="x", pady=(0, 8))

        # (texto, variable, clave de ayuda, valores del combo o None)
        campos = [
            [("Pares de polos:", self.v_polos, "polos", None),
             ("Corriente de fase [A RMS]:", self.v_irms, "irms", None)],
            [("Radio interfaz airgap [mm]:", self.v_rinterfaz, "rinterfaz",
              None),
             ("Radio del dominio [mm]:", self.v_rdominio, "rdominio", None)],
            [("Profundidad axial [mm]:", self.v_profundidad, "profundidad",
              None),
             ("Frecuencia mecánica [Hz]:", self.v_frecuencia, "frecuencia",
              None)],
            [("Imanes por polo:", self.v_imanes_polo, "imanes_polo", None),
             ("Tipo de rotor:", self.v_rotor, "rotor",
              ("externo", "interno"))],
            [("Instancias FEMM (workers):", self.v_workers, "workers", None),
             ("Timeout sin avance [s]:", self.v_timeout, "timeout", None)],
        ]
        for fila, pares in enumerate(campos):
            for k, (texto, var, ayuda_clave, valores) in enumerate(pares):
                col = 3 * k
                ttk.Label(marco, text=texto).grid(row=fila, column=col,
                                                  sticky="w", pady=2)
                if valores:
                    campo = ttk.Combobox(marco, textvariable=var,
                                         values=valores, state="readonly",
                                         width=8)
                else:
                    campo = ttk.Entry(marco, textvariable=var, width=10)
                campo.grid(row=fila, column=col + 1, sticky="w", padx=(4, 2))
                self._boton_ayuda(marco, ayuda_clave).grid(
                    row=fila, column=col + 2, sticky="w",
                    padx=(0, 12 if k == 0 else 0))

        opciones = ttk.Frame(marco)
        opciones.grid(row=len(campos), column=0, columnspan=6, sticky="w",
                      pady=(6, 0))
        for texto, var, ayuda_clave in (
                ("Conservar temporales", self.v_keep, "keep"),
                ("Prueba rápida (smoke)", self.v_smoke, "smoke"),
                ("Omitir chequeo de polos", self.v_omitir_polos,
                 "omitir_polos")):
            ttk.Checkbutton(opciones, text=texto, variable=var).pack(
                side="left")
            self._boton_ayuda(opciones, ayuda_clave).pack(
                side="left", padx=(2, 10))
        ttk.Label(marco, text="Pulsa  ?  junto a cada campo para ver qué "
                  "significa. Rotor interno = dentro del radio de interfaz; "
                  "externo = fuera.", foreground="gray", wraplength=470,
                  justify="left").grid(row=len(campos) + 1, column=0,
                                       columnspan=6, sticky="w", pady=(4, 0))

    def _crear_seccion_simulaciones(self, padre):
        marco = ttk.LabelFrame(padre, text=" 3. Simulaciones ", padding=4)
        marco.pack(fill="x", pady=(0, 8))

        nb = ttk.Notebook(marco)
        nb.pack(fill="x")

        for clave, meta in SIMULACIONES.items():
            tab = ttk.Frame(nb, padding=10)
            nb.add(tab, text=f"  {meta['titulo']}  ")

            ttk.Label(tab, text=meta["descripcion"], wraplength=470,
                      justify="left").pack(anchor="w")

            campos = ttk.Frame(tab)
            campos.pack(anchor="w", pady=(8, 0))
            etiquetas = {
                "torque": "Pasos por periodo eléctrico:",
                "voltaje": "Muestras por periodo eléctrico (par):",
                "parametros": "Posiciones por periodo eléctrico:",
            }
            filas = [(etiquetas[clave], self.v_pasos[clave],
                      f"pasos_{clave}", None)]
            if clave == "torque":
                filas += [
                    ("Desfase inicial de corriente [° eléc.]:",
                     self.v_offset_torque, "offset_torque", None),
                    ("Radio interfaz SOLO para torque [mm] (opcional):",
                     self.v_ri_torque, "ri_torque", None)]
            if clave == "voltaje":
                filas += [
                    ("Corriente eje d, id [A RMS] (0 = vacío):",
                     self.v_id_voltaje, "id", None),
                    ("Corriente eje q, iq [A RMS] (0 = vacío):",
                     self.v_iq_voltaje, "iq", None),
                    ("Ángulo inicial eje d [° eléc.] (vacío = auto):",
                     self.v_psi_voltaje, "psi", None),
                    ("Secuencia de fases (solo con ángulo manual):",
                     self.v_seq_voltaje, "seq", ("ABC", "ACB"))]
            for fila, (texto, var, ayuda_clave, valores) in enumerate(filas):
                ttk.Label(campos, text=texto).grid(row=fila, column=0,
                                                   sticky="w", pady=2)
                if valores:
                    campo = ttk.Combobox(campos, textvariable=var,
                                         values=valores, state="readonly",
                                         width=6)
                else:
                    campo = ttk.Entry(campos, textvariable=var, width=8)
                campo.grid(row=fila, column=1, sticky="w", padx=(4, 2))
                self._boton_ayuda(campos, ayuda_clave).grid(
                    row=fila, column=2, sticky="w")

            ttk.Label(tab, text=meta["nota"], wraplength=470,
                      justify="left", foreground="gray").pack(
                anchor="w", pady=(8, 0))

            boton = ttk.Button(
                tab, text=f"▶  Ejecutar {meta['titulo'].lower()}",
                command=lambda c=clave: self._ejecutar(c))
            boton.pack(anchor="e", pady=(10, 2))
            self._botones_ejecutar[clave] = boton

    # ------------------------------------------------------------------
    # Ayuda contextual (boton "?")
    # ------------------------------------------------------------------
    def _boton_ayuda(self, padre, clave):
        if clave not in ayuda.AYUDA:
            raise KeyError(f"falta el texto de ayuda '{clave}'")
        return ttk.Button(padre, text="?", width=2, style="Ayuda.TButton",
                          takefocus=False,
                          command=lambda: self._mostrar_ayuda(clave))

    def _mostrar_ayuda(self, clave):
        """Ventanita con la explicacion del campo (una sola abierta)."""
        titulo, texto = ayuda.AYUDA[clave]
        if self._ventana_ayuda is not None:
            try:
                self._ventana_ayuda.destroy()
            except tk.TclError:
                pass
        ventana = tk.Toplevel(self)
        ventana.title(f"Ayuda: {titulo}")
        ventana.transient(self)
        ventana.resizable(False, False)
        marco = ttk.Frame(ventana, padding=(16, 12))
        marco.pack(fill="both", expand=True)
        ttk.Label(marco, text=titulo, font=("Segoe UI", 11, "bold")).pack(
            anchor="w")
        ttk.Label(marco, text=texto, wraplength=500, justify="left").pack(
            anchor="w", pady=(8, 12))
        boton = ttk.Button(marco, text="Cerrar", command=ventana.destroy)
        boton.pack(anchor="e")
        ventana.bind("<Escape>", lambda _e: ventana.destroy())
        ventana.bind("<Return>", lambda _e: ventana.destroy())
        ventana.update_idletasks()
        ancho, alto = ventana.winfo_reqwidth(), ventana.winfo_reqheight()
        x = min(self.winfo_pointerx() + 16,
                ventana.winfo_screenwidth() - ancho - 10)
        y = min(self.winfo_pointery() + 10,
                ventana.winfo_screenheight() - alto - 60)
        ventana.geometry(f"+{max(0, x)}+{max(0, y)}")
        boton.focus_set()
        self._ventana_ayuda = ventana

    def _crear_seccion_progreso(self, padre):
        marco = ttk.LabelFrame(padre, text=" Progreso ", padding=8)
        marco.pack(fill="x")
        marco.columnconfigure(0, weight=1)

        self.barra = ttk.Progressbar(marco, mode="determinate")
        self.barra.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.btn_cancelar = ttk.Button(marco, text="Cancelar",
                                       state="disabled",
                                       command=self._cancelar)
        self.btn_cancelar.grid(row=0, column=1)

        self.lbl_estado = ttk.Label(marco, text="Listo.", wraplength=470,
                                    justify="left")
        self.lbl_estado.grid(row=1, column=0, columnspan=2, sticky="w",
                             pady=(6, 0))

    def _crear_panel_derecho(self, padre):
        self.nb_derecho = ttk.Notebook(padre)
        self.nb_derecho.grid(row=0, column=0, sticky="nsew")

        # --- pestaña Registro ------------------------------------------
        tab_log = ttk.Frame(self.nb_derecho)
        self.nb_derecho.add(tab_log, text="  Registro  ")
        tab_log.columnconfigure(0, weight=1)
        tab_log.rowconfigure(0, weight=1)
        self.txt_log = tk.Text(tab_log, wrap="none", state="disabled",
                               font=("Consolas", 9))
        self.txt_log.grid(row=0, column=0, sticky="nsew")
        sc_y = ttk.Scrollbar(tab_log, orient="vertical",
                             command=self.txt_log.yview)
        sc_y.grid(row=0, column=1, sticky="ns")
        sc_x = ttk.Scrollbar(tab_log, orient="horizontal",
                             command=self.txt_log.xview)
        sc_x.grid(row=1, column=0, sticky="ew")
        self.txt_log.config(yscrollcommand=sc_y.set, xscrollcommand=sc_x.set)

        # --- pestaña Resultados ----------------------------------------
        tab_res = ttk.Frame(self.nb_derecho, padding=6)
        self.nb_derecho.add(tab_res, text="  Resultados  ")
        tab_res.columnconfigure(0, weight=1)
        tab_res.rowconfigure(2, weight=1)

        barra = ttk.Frame(tab_res)
        barra.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Button(barra, text="Abrir carpeta de resultados",
                   command=self._abrir_carpeta).pack(side="left")
        ttk.Label(barra, text="  (doble clic en un archivo para abrirlo a "
                  "tamaño completo)", foreground="gray").pack(side="left")

        lista_marco = ttk.Frame(tab_res)
        lista_marco.grid(row=1, column=0, sticky="ew")
        lista_marco.columnconfigure(0, weight=1)
        self.lista = tk.Listbox(lista_marco, height=6,
                                font=("Segoe UI", 9))
        self.lista.grid(row=0, column=0, sticky="ew")
        sc_l = ttk.Scrollbar(lista_marco, orient="vertical",
                             command=self.lista.yview)
        sc_l.grid(row=0, column=1, sticky="ns")
        self.lista.config(yscrollcommand=sc_l.set)
        self.lista.bind("<<ListboxSelect>>", self._al_seleccionar)
        self.lista.bind("<Double-Button-1>", self._abrir_seleccionado)

        previa = ttk.LabelFrame(tab_res, text=" Vista previa ", padding=4)
        previa.grid(row=2, column=0, sticky="nsew", pady=(6, 0))
        previa.columnconfigure(0, weight=1)
        previa.rowconfigure(0, weight=1)
        self.marco_previa = previa

        self.previa_imagen = ttk.Label(previa, anchor="center")
        self.previa_texto = tk.Text(previa, wrap="none", state="disabled",
                                    font=("Consolas", 9))
        self.previa_scroll = ttk.Scrollbar(previa, orient="vertical",
                                           command=self.previa_texto.yview)
        self.previa_texto.config(yscrollcommand=self.previa_scroll.set)

    # ------------------------------------------------------------------
    # Acciones de la barra de archivos
    # ------------------------------------------------------------------
    def _elegir_fem(self):
        ruta = filedialog.askopenfilename(
            title="Selecciona el archivo .FEM de la máquina",
            filetypes=[("Archivos FEMM", "*.fem *.FEM"),
                       ("Todos los archivos", "*.*")])
        if ruta:
            self.v_fem.set(os.path.normpath(ruta))

    def _elegir_ubicacion(self):
        ruta = filedialog.askdirectory(
            title="Selecciona dónde crear la carpeta de resultados")
        if ruta:
            self.v_ubicacion.set(os.path.normpath(ruta))

    # ------------------------------------------------------------------
    # Registro y dependencias
    # ------------------------------------------------------------------
    def _log(self, texto):
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", texto + "\n")
        self.txt_log.config(state="disabled")
        self.txt_log.see("end")

    def _comprobar_dependencias(self):
        self._log(f"{APP_TITULO}")
        self._log("=" * 70)
        faltan = []
        for modulo, paquete in (("femm", "pyfemm"), ("numpy", "numpy"),
                                ("matplotlib", "matplotlib")):
            if importlib.util.find_spec(modulo) is None:
                faltan.append((modulo, paquete))
                self._log(f"[deps] FALTA el módulo '{modulo}': "
                          f"instalar con  pip install {paquete}")
            else:
                self._log(f"[deps] {modulo}: OK")
        self._log("[deps] Recuerda: FEMM 4.2 debe estar instalado "
                  "(https://www.femm.info)")
        self._log("[nota] El archivo .FEM debe tener circuitos llamados "
                  "A, B y C.")
        self._log("")
        if faltan:
            messagebox.showwarning(
                "Dependencias faltantes",
                "Faltan módulos de Python:\n\n" +
                "\n".join(f"  pip install {p}" for _m, p in faltan) +
                "\n\nLas simulaciones fallarán hasta instalarlos.")

    # ------------------------------------------------------------------
    # Lectura y validacion de la configuracion
    # ------------------------------------------------------------------
    def _num(self, var, nombre, es_entero=False, minimo=None,
             estricto=False):
        texto = var.get().strip().replace(",", ".")
        try:
            valor = int(float(texto)) if es_entero else float(texto)
            if es_entero and float(texto) != valor:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(f"'{nombre}' debe ser un número"
                             + (" entero." if es_entero else "."))
        if minimo is not None:
            if estricto and valor <= minimo:
                raise ValueError(f"'{nombre}' debe ser mayor que {minimo}.")
            if not estricto and valor < minimo:
                raise ValueError(f"'{nombre}' debe ser al menos {minimo}.")
        return valor

    def _leer_configuracion(self, clave):
        fem = self.v_fem.get().strip()
        if not fem:
            raise ValueError("Selecciona primero el archivo .FEM.")
        if not os.path.isfile(fem):
            raise ValueError(f"No existe el archivo:\n{fem}")
        if not fem.lower().endswith(".fem"):
            raise ValueError("El archivo seleccionado no es un .FEM.")

        ubicacion = self.v_ubicacion.get().strip()
        if not ubicacion or not os.path.isdir(ubicacion):
            raise ValueError("Selecciona una ubicación de salida válida.")
        nombre = self.v_nombre.get().strip()
        if not nombre:
            raise ValueError("Escribe el nombre de la carpeta de salida.")
        if any(c in nombre for c in CARACTERES_INVALIDOS):
            raise ValueError("El nombre de la carpeta no puede contener "
                             f"los caracteres  {CARACTERES_INVALIDOS}")

        pp = self._num(self.v_polos, "Pares de polos", es_entero=True,
                       minimo=1)
        irms = self._num(self.v_irms, "Corriente de fase", minimo=0)
        ri = self._num(self.v_rinterfaz, "Radio interfaz airgap",
                       minimo=0, estricto=True)
        rd = self._num(self.v_rdominio, "Radio del dominio",
                       minimo=0, estricto=True)
        prof = self._num(self.v_profundidad, "Profundidad axial",
                         minimo=0, estricto=True)
        frec = self._num(self.v_frecuencia, "Frecuencia mecánica",
                         minimo=0, estricto=True)
        workers = self._num(self.v_workers, "Instancias FEMM",
                            es_entero=True, minimo=1)
        imanes = self._num(self.v_imanes_polo, "Imanes por polo",
                           es_entero=True, minimo=1)
        timeout_s = self._num(self.v_timeout, "Timeout sin avance",
                              minimo=10)
        if ri >= rd:
            raise ValueError("El radio de interfaz debe ser menor que el "
                             "radio del dominio.")

        etiquetas = {
            "torque": "Pasos por periodo",
            "voltaje": "Muestras por periodo",
            "parametros": "Posiciones por periodo",
        }
        pasos = self._num(self.v_pasos[clave], etiquetas[clave],
                          es_entero=True, minimo=4)
        if clave == "voltaje" and pasos % 2 != 0:
            raise ValueError("Las muestras por periodo deben ser un "
                             "número par (para la FFT).")
        if clave in ("torque", "parametros") and irms <= 0:
            raise ValueError("Esta simulación necesita una corriente de "
                             "fase mayor que 0 A RMS.")

        offset = 0.0
        ri_torque = None
        if clave == "torque":
            offset = self._num(self.v_offset_torque, "Desfase inicial")
            if self.v_ri_torque.get().strip():
                ri_torque = self._num(self.v_ri_torque,
                                      "Radio interfaz para torque",
                                      minimo=0, estricto=True)
                if ri_torque >= rd:
                    raise ValueError("El radio de interfaz para torque "
                                     "debe ser menor que el del dominio.")

        id_rms = iq_rms = 0.0
        psi_d = None
        if clave == "voltaje":
            id_rms = self._num(self.v_id_voltaje, "Corriente eje d")
            iq_rms = self._num(self.v_iq_voltaje, "Corriente eje q")
            if self.v_psi_voltaje.get().strip():
                psi_d = self._num(self.v_psi_voltaje,
                                  "Ángulo inicial eje d")

        raiz = os.path.join(ubicacion, nombre)
        carpeta_sim = os.path.join(raiz, SIMULACIONES[clave]["subcarpeta"])
        smoke = bool(self.v_smoke.get())
        if smoke:
            # una prueba rapida nunca pisa los resultados de una corrida real
            carpeta_sim = os.path.join(carpeta_sim, "smoke")

        cfg = dict(
            fem_origen=os.path.abspath(fem),
            etiqueta=os.path.splitext(os.path.basename(fem))[0],
            carpeta_sim=carpeta_sim,
            pole_pairs=pp,
            imanes_por_polo=imanes,
            omitir_chequeo_polos=bool(self.v_omitir_polos.get()),
            rotor=self.v_rotor.get(),
            irms=irms,
            r_interfaz=ri,
            r_dominio=rd,
            profundidad_mm=prof,
            frec_mec_hz=frec,
            workers=workers,
            timeout_s=timeout_s,
            keep_tmp=bool(self.v_keep.get()),
            smoke=smoke,
            pasos=pasos,
            phase_offset=offset,
        )
        if clave == "torque":
            cfg["r_interfaz_torque"] = ri_torque if ri_torque else ri
        if clave == "voltaje":
            cfg["id_rms"] = id_rms
            cfg["iq_rms"] = iq_rms
            cfg["psi_d_deg"] = psi_d
            cfg["seq_fases"] = self.v_seq_voltaje.get()
        return cfg, raiz

    # ------------------------------------------------------------------
    # Ejecucion
    # ------------------------------------------------------------------
    def _ejecutar(self, clave):
        if self._hilo is not None and self._hilo.is_alive():
            return
        try:
            cfg, raiz = self._leer_configuracion(clave)
        except ValueError as exc:
            messagebox.showerror("Configuración incompleta", str(exc))
            return

        cfg["prechequeo"] = []
        if not self._chequear_polos(cfg):
            return
        if not self._chequear_interfaz(cfg, clave):
            return

        if (os.path.isdir(cfg["carpeta_sim"])
                and any(not (n.startswith("tmp") or n == "smoke")
                        for n in os.listdir(cfg["carpeta_sim"]))):
            if not messagebox.askyesno(
                    "La carpeta ya tiene resultados",
                    f"La carpeta\n{cfg['carpeta_sim']}\nya contiene "
                    "archivos de una corrida anterior.\n\n"
                    "¿Continuar y sobrescribirlos?"):
                return

        try:
            os.makedirs(cfg["carpeta_sim"], exist_ok=True)
        except OSError as exc:
            messagebox.showerror(
                "No se pudo crear la carpeta",
                f"No se pudo crear\n{cfg['carpeta_sim']}\n\n{exc}")
            return

        meta = SIMULACIONES[clave]
        self._carpeta_ultima = cfg["carpeta_sim"]
        self._cfg_actual = cfg
        self._ruta_log_actual = os.path.join(raiz, f"registro_{clave}.txt")
        self._cancelar_evt = threading.Event()
        self._cola = queue.Queue()
        self.barra["value"] = 0
        self.lbl_estado.config(
            text=f"Ejecutando: {meta['titulo']}  "
                 f"({os.path.basename(cfg['fem_origen'])})")
        for b in self._botones_ejecutar.values():
            b.config(state="disabled")
        self.btn_cancelar.config(state="normal")
        self.nb_derecho.select(0)                    # pestaña Registro

        self._hilo = threading.Thread(
            target=self._trabajador, args=(clave, cfg, raiz), daemon=True)
        self._hilo.start()
        self._after_cola = self.after(100, self._atender_cola)

    def _chequear_polos(self, cfg):
        """Cuenta los imanes del .FEM antes de lanzar nada: unos pares de
        polos equivocados no dan error en FEMM, solo resultados basura."""
        try:
            ok, detalle = comunes.verificar_polos(
                cfg["fem_origen"], cfg["pole_pairs"], cfg["imanes_por_polo"])
        except Exception as exc:             # noqa: BLE001
            ok, detalle = False, f"no se pudo leer el .FEM ({exc!r})"
        linea = f"[polos] {detalle} -> {'OK' if ok else 'NO COINCIDE'}"
        self._log(linea)
        cfg["prechequeo"].append(linea)
        if ok:
            return True
        if cfg.get("omitir_chequeo_polos"):
            linea = "[polos] Chequeo omitido por el usuario: se continúa"
            self._log(linea)
            cfg["prechequeo"].append(linea)
            return True
        messagebox.showerror(
            "Los polos no coinciden con el .FEM",
            f"{detalle}.\n\nRevisa 'Pares de polos' e 'Imanes por polo'. "
            "Si el diseño cuenta los imanes de otra forma (p. ej. un "
            "imán partido en varias etiquetas), ajusta 'Imanes por polo' "
            "o marca 'Omitir chequeo de polos'.")
        return False

    def _chequear_interfaz(self, cfg, clave):
        """Revisa el radio de interfaz contra la geometria del .FEM antes de
        simular: que no corte la geometria, que los imanes queden del lado
        del rotor y (torque) que la etiqueta de aire del gap no caiga
        dentro del rotor, lo que da torque = 0 en todos los pasos."""
        def anotar(texto):
            self._log(texto)
            cfg["prechequeo"].append(texto)

        r_tq = cfg.get("r_interfaz_torque") if clave == "torque" else None
        try:
            diag = comunes.diagnosticar_interfaz(
                cfg["fem_origen"], cfg["rotor"], cfg["r_interfaz"], r_tq)
        except Exception as exc:             # noqa: BLE001
            anotar(f"[gap] No se pudo analizar la geometría ({exc!r}); "
                   "se continúa sin verificar el radio")
            return True
        for texto in diag["info"]:
            anotar(f"[gap] {texto}")
        for texto in diag["errores_rot"]:
            anotar(f"[gap] PROBLEMA: {texto}")

        if diag["errores_rot"]:
            if not messagebox.askyesno(
                    "Radio de interfaz / tipo de rotor dudoso",
                    "Problemas con el radio de interfaz "
                    f"{cfg['r_interfaz']:g} mm (rotor {cfg['rotor']}):\n\n- "
                    + "\n- ".join(diag["errores_rot"])
                    + "\n\n¿Ejecutar de todas formas?"):
                anotar("[gap] Ejecución cancelada por el usuario")
                return False
            anotar("[gap] El usuario decidió ejecutar igual")

        if diag["aviso_tq"]:
            sugerido = diag["r_tq_sugerido"]
            resp = messagebox.askyesnocancel(
                "El torque daría 0",
                diag["aviso_tq"] + f"\n\n¿Usar r = {sugerido:g} mm para el "
                "torque? (se escribe en el campo 'Radio interfaz SOLO para "
                "torque'; la calibración sigue usando el radio general)\n\n"
                "Sí = usar el radio sugerido\n"
                f"No = ejecutar igual con {r_tq:g} mm\n"
                "Cancelar = no ejecutar")
            if resp is None:
                anotar("[gap] Ejecución cancelada por el usuario")
                return False
            if resp:
                self.v_ri_torque.set(f"{sugerido:g}")
                cfg["r_interfaz_torque"] = sugerido
                anotar(f"[gap] Radio de torque corregido a {sugerido:g} mm")
            else:
                anotar(f"[gap] El usuario mantiene r_torque = {r_tq:g} mm")
        return True

    def _trabajador(self, clave, cfg, raiz):
        cola = self._cola
        meta = SIMULACIONES[clave]
        ruta_log = os.path.join(raiz, f"registro_{clave}.txt")
        archivo = open(ruta_log, "a", encoding="utf-8")

        def log(texto):
            archivo.write(str(texto) + "\n")
            archivo.flush()
            cola.put(("log", str(texto)))

        def progreso(hechos, total):
            cola.put(("progreso", hechos, total))

        try:
            log(f"\n===== corrida {time.strftime('%Y-%m-%d %H:%M:%S')} "
                f"- {meta['titulo']} =====")
            for linea in cfg.get("prechequeo", []):
                log(linea)
            cfg = self._copiar_fem_a_salida(cfg, raiz, log)
            self._escribir_configuracion(cfg, meta["titulo"])
            res = meta["modulo"].ejecutar(
                cfg, log=log, progreso=progreso,
                cancelado=self._cancelar_evt)
            cola.put(("fin", res))
        except Exception:                    # noqa: BLE001
            detalle = traceback.format_exc()
            log("ERROR FATAL:\n" + detalle)
            cola.put(("error", detalle))
        finally:
            archivo.close()

    @staticmethod
    def _copiar_fem_a_salida(cfg, raiz, log):
        """Copia el .FEM elegido a la carpeta de salida y hace que toda la
        corrida trabaje sobre esa copia: el archivo original no se toca y
        queda archivado junto a los resultados el .FEM exacto usado."""
        original = cfg["fem_origen"]
        copia = os.path.abspath(os.path.join(raiz,
                                             os.path.basename(original)))
        cfg = dict(cfg, fem_original=original)
        if os.path.normcase(os.path.abspath(original)) == \
                os.path.normcase(copia):
            log("[prep] El .FEM seleccionado ya es la copia de trabajo de "
                "la carpeta de salida; se usa directamente")
        else:
            shutil.copy2(original, copia)
            log(f"[prep] Copia de trabajo del .FEM -> {copia}")
            log("[prep] El archivo original no se modifica; la simulacion "
                "trabaja sobre la copia")
        cfg["fem_origen"] = copia
        return cfg

    @staticmethod
    def _escribir_configuracion(cfg, titulo):
        ruta = os.path.join(cfg["carpeta_sim"], "configuracion_usada.txt")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(f"# Configuracion usada - {titulo}\n")
            f.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            for clave_cfg in ("fem_original", "fem_origen", "carpeta_sim",
                              "pole_pairs", "imanes_por_polo", "rotor",
                              "irms", "r_interfaz", "r_dominio",
                              "profundidad_mm", "frec_mec_hz", "pasos",
                              "phase_offset", "workers", "timeout_s",
                              "smoke", "keep_tmp", "omitir_chequeo_polos"):
                f.write(f"{clave_cfg} = {cfg[clave_cfg]}\n")
            for extra in ("r_interfaz_torque", "id_rms", "iq_rms",
                          "psi_d_deg", "seq_fases"):
                if extra in cfg:
                    valor = cfg[extra]
                    f.write(f"{extra} = "
                            f"{'auto' if valor is None else valor}\n")

    def _atender_cola(self):
        try:
            while True:
                msg = self._cola.get_nowait()
                if msg[0] == "log":
                    self._log(msg[1])
                elif msg[0] == "progreso":
                    self.barra["maximum"] = msg[2]
                    self.barra["value"] = msg[1]
                    self.lbl_estado.config(
                        text=f"Resolviendo caso {msg[1]} de {msg[2]}...")
                elif msg[0] == "fin":
                    self._terminar(msg[1])
                    return
                elif msg[0] == "error":
                    self._terminar_error(msg[1])
                    return
        except queue.Empty:
            pass
        self._after_cola = self.after(100, self._atender_cola)

    def _cancelar(self):
        if self._cancelar_evt is not None:
            self._cancelar_evt.set()
            self.btn_cancelar.config(state="disabled")
            self.lbl_estado.config(
                text="Cancelando... deteniendo los workers y cerrando las "
                     "instancias de FEMM.")

    def _restaurar_botones(self):
        for b in self._botones_ejecutar.values():
            b.config(state="normal")
        self.btn_cancelar.config(state="disabled")

    def _terminar(self, res):
        self._restaurar_botones()
        if res.get("cancelado"):
            estado = "Simulación cancelada por el usuario."
            self.barra["value"] = 0
        elif res.get("estado") == "torque_cero":
            estado = ("Detenida: el torque dio exactamente 0 (radio de "
                      "interfaz de torque); ver el aviso.")
        elif res.get("estado") == "timeout":
            estado = ("Abortada por TIMEOUT (ningún caso terminó en el "
                      "tiempo límite); resultados parciales.")
        elif res.get("errores"):
            estado = (f"Terminó con {res['errores']} casos fallidos "
                      "(revisa el registro).")
        else:
            estado = "Simulación completada."
        if res.get("resumen"):
            estado += f"   {res['resumen']}"
        self.lbl_estado.config(text=estado)
        self._poblar_resultados(res.get("archivos") or [])
        if res.get("aviso"):
            messagebox.showwarning("Revisa los resultados", res["aviso"])

    def _terminar_error(self, detalle):
        self._restaurar_botones()
        self.barra["value"] = 0
        self.lbl_estado.config(text="La simulación falló (revisa el "
                                    "registro).")
        ultima = [l for l in detalle.strip().splitlines() if l.strip()][-1]
        messagebox.showerror(
            "Error en la simulación",
            f"{ultima}\n\nEl detalle completo está en la pestaña Registro "
            "y en el archivo registro_*.txt de la carpeta de salida.")

    # ------------------------------------------------------------------
    # Resultados
    # ------------------------------------------------------------------
    def _poblar_resultados(self, archivos):
        self.lista.delete(0, "end")
        self._rutas_resultados = list(archivos)
        for ruta in archivos:
            self.lista.insert("end", "  " + os.path.basename(ruta))
        if archivos:
            self.nb_derecho.select(1)               # pestaña Resultados
            indice = next((i for i, r in enumerate(archivos)
                           if r.lower().endswith(".png")), 0)
            self.lista.selection_set(indice)
            self.lista.see(indice)
            self._mostrar_archivo(archivos[indice])

    def _al_seleccionar(self, _evento):
        seleccion = self.lista.curselection()
        if seleccion and seleccion[0] < len(self._rutas_resultados):
            self._mostrar_archivo(self._rutas_resultados[seleccion[0]])

    def _abrir_seleccionado(self, _evento):
        seleccion = self.lista.curselection()
        if seleccion and seleccion[0] < len(self._rutas_resultados):
            try:
                os.startfile(self._rutas_resultados[seleccion[0]])
            except OSError:
                pass

    def _abrir_carpeta(self):
        if self._carpeta_ultima and os.path.isdir(self._carpeta_ultima):
            os.startfile(self._carpeta_ultima)
        else:
            messagebox.showinfo(
                "Sin resultados",
                "Todavía no se ha ejecutado ninguna simulación.")

    def _mostrar_archivo(self, ruta):
        # ocultar ambos visores y mostrar el que corresponda
        self.previa_imagen.grid_forget()
        self.previa_texto.grid_forget()
        self.previa_scroll.grid_forget()

        if ruta.lower().endswith(".png"):
            try:
                img = tk.PhotoImage(file=ruta)
                ancho_panel = max(self.marco_previa.winfo_width() - 30, 400)
                factor = max(1, -(-img.width() // ancho_panel))  # techo
                if factor > 1:
                    img = img.subsample(factor, factor)
                self._img_actual = img
                self.previa_imagen.config(image=img)
                self.previa_imagen.grid(row=0, column=0, sticky="nsew")
            except tk.TclError as exc:
                self._mostrar_texto_plano(f"No se pudo mostrar la imagen:"
                                          f"\n{exc}")
        else:
            try:
                with open(ruta, "r", encoding="utf-8",
                          errors="replace") as f:
                    contenido = f.read()
            except OSError as exc:
                contenido = f"No se pudo leer el archivo:\n{exc}"
            self._mostrar_texto_plano(contenido)

    def _mostrar_texto_plano(self, contenido):
        self.previa_texto.grid(row=0, column=0, sticky="nsew")
        self.previa_scroll.grid(row=0, column=1, sticky="ns")
        self.previa_texto.config(state="normal")
        self.previa_texto.delete("1.0", "end")
        self.previa_texto.insert("1.0", contenido)
        self.previa_texto.config(state="disabled")

    # ------------------------------------------------------------------
    # Cierre
    # ------------------------------------------------------------------
    def _al_cerrar(self):
        if self._hilo is not None and self._hilo.is_alive():
            if not messagebox.askyesno(
                    "Simulación en curso",
                    "Hay una simulación ejecutándose. ¿Cancelarla y "
                    "cerrar?\n\nSe detendrán los workers y se cerrarán "
                    "las instancias de FEMM antes de salir."):
                return
            if self._cancelar_evt is not None:
                self._cancelar_evt.set()
            for b in self._botones_ejecutar.values():
                b.config(state="disabled")
            self.btn_cancelar.config(state="disabled")
            self.lbl_estado.config(text="Cerrando: deteniendo FEMM...")
            self._esperar_cierre(time.time() + 60.0)
            return
        self.destroy()

    def _esperar_cierre(self, limite):
        """Espera (sin congelar la ventana) a que el hilo de simulacion
        aborte el pool y mate FEMM; si no lo logra a tiempo, mata los
        femm.exe registrados en la carpeta temporal y cierra igual."""
        if self._hilo is not None and self._hilo.is_alive() \
                and time.time() < limite:
            self.after(200, lambda: self._esperar_cierre(limite))
            return
        if self._hilo is not None and self._hilo.is_alive() \
                and self._cfg_actual is not None:
            dir_pids = os.path.join(comunes.carpeta_tmp(self._cfg_actual),
                                    "pids")
            comunes.matar_femm(comunes._leer_pids(dir_pids))
        if self._after_cola is not None:
            try:
                self.after_cancel(self._after_cola)
            except tk.TclError:
                pass
        self.destroy()

    def report_callback_exception(self, exc, val, tb):
        """Errores de callbacks de Tk: al registro (y al log de la
        corrida si hay una) en vez de perderse en una consola oculta."""
        detalle = "".join(traceback.format_exception(exc, val, tb))
        try:
            self._log("ERROR en la interfaz:\n" + detalle)
            if self._ruta_log_actual:
                with open(self._ruta_log_actual, "a",
                          encoding="utf-8") as f:
                    f.write("ERROR en la interfaz:\n" + detalle)
        except Exception:                    # noqa: BLE001
            pass
        messagebox.showerror("Error inesperado",
                             f"{val!r}\n\nDetalle en la pestaña Registro.")


def _smoke_test(argv):
    """Auto-prueba sin interfaz (para validar el .exe compilado):
        femm_interface.exe --smoke-test <archivo.FEM> <carpeta_salida>
                           [pares_polos] [r_interfaz] [externo|interno]
    (por defecto 23, 149.5, externo = motor_0). Corre 2 solves de torque
    + 2 de calibracion con 2 workers y deja smoke_test_log.txt en la
    carpeta de salida. Codigo de salida 0 = todo OK."""
    from simulaciones import torque as motor_torque
    i = argv.index("--smoke-test")
    fem, salida = argv[i + 1], argv[i + 2]
    extra = argv[i + 3:]
    pp = int(extra[0]) if len(extra) > 0 else 23
    r_int = float(extra[1]) if len(extra) > 1 else 149.5
    rotor = extra[2] if len(extra) > 2 else "externo"
    os.makedirs(salida, exist_ok=True)
    ruta_log = os.path.join(salida, "smoke_test_log.txt")
    with open(ruta_log, "w", encoding="utf-8") as f:
        def log(texto):
            f.write(str(texto) + "\n")
            f.flush()
        log(f"smoke test del ejecutable - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        log(f"ejecutable: {sys.executable}")
        cfg = dict(fem_origen=os.path.abspath(fem), etiqueta="smoke_test",
                   carpeta_sim=os.path.join(salida, "Smoke_Torque"),
                   pole_pairs=pp, imanes_por_polo=1, rotor=rotor,
                   irms=50.0, r_interfaz=r_int, r_interfaz_torque=r_int,
                   r_dominio=1000.0, profundidad_mm=30.0, frec_mec_hz=9.0,
                   workers=2, timeout_s=600.0, keep_tmp=False, smoke=True,
                   pasos=8, phase_offset=0.0)
        try:
            ok_polos, detalle = comunes.verificar_polos(cfg["fem_origen"],
                                                        pp, 1)
            log(f"[polos] {detalle} -> {'OK' if ok_polos else 'NO'}")
            res = motor_torque.ejecutar(cfg, log=log)
            log(f"RESULTADO: {res}")
        except Exception:                    # noqa: BLE001
            log("ERROR FATAL:\n" + traceback.format_exc())
            return 1
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    mp.freeze_support()
    if "--smoke-test" in sys.argv:
        sys.exit(_smoke_test(sys.argv))
    Aplicacion().mainloop()
