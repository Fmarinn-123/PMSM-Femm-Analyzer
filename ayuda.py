# -*- coding: utf-8 -*-
"""
Textos de ayuda de cada campo de la interfaz (boton "?").
Clave -> (titulo, texto). El texto admite saltos de linea y vinetas.
"""

AYUDA = {
    # ------------------------------------------------------------------
    # 1. Archivo y carpeta de salida
    # ------------------------------------------------------------------
    "fem": (
        "Archivo .FEM",
        "Modelo de FEMM 4.2 (problema magnetostático) de la máquina.\n\n"
        "Requisitos:\n"
        "  •  Máquina COMPLETA (360°), centrada en el origen (0, 0).\n"
        "  •  Dibujada en milímetros (la app impone mm al resolver).\n"
        "  •  Circuitos de fase llamados exactamente A, B y C.\n"
        "  •  Imanes con un material de H_c > 0 (así los cuenta el "
        "chequeo de polos).\n\n"
        "El archivo original NO se modifica: al ejecutar se copia a la "
        "carpeta de salida y la simulación trabaja sobre esa copia, que "
        "queda archivada junto a los resultados."),
    "ubicacion": (
        "Ubicación de salida",
        "Carpeta donde se creará la carpeta de resultados (la del campo "
        "'Nombre de la carpeta')."),
    "nombre": (
        "Nombre de la carpeta",
        "Carpeta de resultados que se crea dentro de la ubicación. "
        "Contiene:\n"
        "  •  la copia del .FEM simulado,\n"
        "  •  una subcarpeta por simulación: Simulacion_Torque, "
        "Simulacion_FEM y Parametros_Maquina (cada una con su "
        "configuracion_usada.txt y, si hubo pruebas rápidas, smoke\\),\n"
        "  •  los registros registro_torque.txt, registro_voltaje.txt y "
        "registro_parametros.txt.\n\n"
        "Si la simulación ya tiene resultados en esa carpeta, la app "
        "pregunta antes de sobrescribirlos.\n"
        "No se permiten los caracteres  < > : \" / \\ | ? *"),

    # ------------------------------------------------------------------
    # 2. Parametros de la maquina
    # ------------------------------------------------------------------
    "polos": (
        "Pares de polos (p)",
        "Número de pares de polos = número de polos / 2.\n\n"
        "Define el periodo eléctrico: 360°/p mecánicos. Todas las "
        "simulaciones barren exactamente un periodo eléctrico.\n\n"
        "Debe coincidir con el .FEM: antes de simular se cuentan los "
        "imanes (etiquetas con H_c > 0) y deben ser 2 × p × imanes por "
        "polo. Un p equivocado no da error en FEMM: da resultados basura.\n\n"
        "Referencias: motor_0 = 23, motor_1 = 20, diseño rápido = 2."),
    "irms": (
        "Corriente de fase [A RMS]",
        "Amplitud de la corriente de fase en A RMS. Internamente se usa "
        "el valor pico (× √2), porque el modelo dq es invariante en "
        "amplitud.\n\n"
        "  •  Curva de torque: amplitud del vector de corriente que gira.\n"
        "  •  Parámetros dq: corriente de prueba en los ejes d y q (Ld y "
        "Lq dependen de ella por saturación).\n"
        "  •  Curva de voltaje: no se usa (tiene sus propios id e iq)."),
    "rinterfaz": (
        "Radio de interfaz del airgap [mm]",
        "Radio de la circunferencia que separa el ROTOR del ESTATOR. Lo "
        "que queda de un lado pasa al grupo del rotor (y es lo que gira o "
        "sobre lo que se mide el torque); lo del otro lado es el estator.\n\n"
        "TIPO DE ROTOR: hay que indicarlo en 'Tipo de rotor':\n"
        "  •  rotor INTERNO: el rotor es lo que queda DENTRO del radio,\n"
        "  •  rotor EXTERNO: el rotor es lo que queda FUERA del radio.\n\n"
        "El radio debe caer DENTRO del aire del entrehierro: no puede "
        "pasar por nodos ni cortar líneas o arcos (al girar el rotor se "
        "desarmaría el modelo), y todos los imanes deben quedar del lado "
        "del rotor.\n\n"
        "TORQUE: la ETIQUETA de aire del entrehierro (el punto donde se "
        "asignó el material Air a la región del gap) debe quedar del lado "
        "del ESTATOR. Si queda del lado del rotor, el tensor de Maxwell "
        "devuelve torque = 0 en todos los pasos:\n"
        "  •  rotor interno:  superficie del rotor  <  radio  <  etiqueta "
        "de aire del gap\n"
        "  •  rotor externo:  etiqueta de aire del gap  <  radio  <  "
        "superficie del rotor\n\n"
        "La app lo revisa al ejecutar y sugiere el valor correcto. "
        "Ejemplos:\n"
        "  •  diseño rápido (interno; gap 25–25.5 mm, etiqueta en 25.25): "
        "25.125. Con 25.4 rota bien pero el torque da 0.\n"
        "  •  motor_0 (externo; gap 149–150 mm, etiqueta en 149.40003): "
        "149.5. Con 149.4 el torque da 0.\n\n"
        "Si rotar y medir el torque necesitan radios distintos, usa además "
        "'Radio interfaz SOLO para torque' en la pestaña de torque."),
    "rdominio": (
        "Radio del dominio [mm]",
        "Radio de un círculo que contenga TODO el modelo, incluida la "
        "frontera exterior. Se usa para asignar los grupos: primero todo "
        "el dominio a un grupo y luego lo que queda dentro del radio de "
        "interfaz al otro.\n\n"
        "Solo tiene que ser mayor que la máquina: 1000 mm sirve para casi "
        "cualquier diseño."),
    "profundidad": (
        "Profundidad axial [mm]",
        "Largo axial activo de la máquina (largo del paquete). FEMM "
        "resuelve un corte 2D y multiplica por esta profundidad: el "
        "torque, el flujo enlazado, el voltaje y la R de fase escalan con "
        "ella.\n\n"
        "Reemplaza la profundidad guardada en el .FEM. La R reportada "
        "corresponde solo a este largo: las cabezas de bobina se suman "
        "aparte."),
    "frecuencia": (
        "Frecuencia mecánica [Hz]",
        "Velocidad de giro en revoluciones por segundo (rpm = Hz × 60). "
        "Frecuencia eléctrica = p × f_mec.\n\n"
        "Solo se usa para pasar de flujo a voltaje (v = dλ/dt) y para los "
        "valores derivados del reporte de parámetros (voltaje terminal a "
        "esa velocidad). No afecta al torque ni a λM, Ld, Lq o R."),
    "imanes_polo": (
        "Imanes por polo",
        "Cuántas etiquetas de imán (bloques con H_c > 0) tiene cada polo "
        "en el .FEM: 1 si cada polo es un solo bloque, 2 si es un imán en "
        "V o está partido en dos, etc.\n\n"
        "Solo se usa para el chequeo de polos: imanes esperados = 2 × "
        "pares de polos × imanes por polo."),
    "rotor": (
        "Tipo de rotor",
        "  •  INTERNO: el rotor está dentro del estator (lo más común). "
        "Se toma como rotor todo lo que queda DENTRO del radio de "
        "interfaz.\n"
        "  •  EXTERNO (outrunner, p. ej. motores de rueda): el rotor rodea "
        "al estator. Se toma como rotor todo lo que queda FUERA del radio "
        "de interfaz.\n\n"
        "Si se elige mal, la app avisa al ejecutar ('el rotor parece "
        "INTERNO/EXTERNO'), porque los imanes quedan del lado del estator.\n"
        "Referencias: motor_0 y motor_1 externos; diseño rápido interno."),
    "workers": (
        "Instancias FEMM (workers)",
        "Cuántas instancias de FEMM resuelven casos al mismo tiempo. El "
        "solver de FEMM usa un solo núcleo, así que el paralelismo viene "
        "de resolver varios casos simultáneos.\n\n"
        "Valor razonable: el número de núcleos físicos del PC, o menos si "
        "falta RAM (cada instancia carga la malla completa). Más workers "
        "que casos no acelera."),
    "timeout": (
        "Timeout sin avance [s]",
        "Si pasa este tiempo sin que termine NINGÚN caso, se considera que "
        "FEMM se colgó: se cierran todas sus instancias y se conservan y "
        "analizan los resultados parciales.\n\n"
        "Debe ser bastante mayor que lo que tarda un solve (motor_0 ~500 "
        "s, diseño rápido ~7 s). Mínimo 10 s; por defecto 1800 s."),
    "keep": (
        "Conservar temporales",
        "Conserva la carpeta tmp_paralelo al terminar: los archivos base "
        "preparados (con la profundidad, las corrientes en cero y los "
        "grupos rotor/estator ya asignados) y las copias de trabajo.\n\n"
        "Útil para abrir la base en FEMM y revisar qué quedó en el grupo "
        "del rotor. Normalmente se borra."),
    "smoke": (
        "Prueba rápida (smoke)",
        "Corre muy pocos casos para verificar en poco tiempo que todo "
        "funciona: torque 2 pasos + calibración, voltaje 2 posiciones, "
        "parámetros máximo 4 posiciones.\n\n"
        "Los resultados van a la subcarpeta smoke\\ y nunca pisan los de "
        "una corrida completa. No sirven para analizar la máquina."),
    "omitir_polos": (
        "Omitir chequeo de polos",
        "Ejecuta aunque las etiquetas de imán del .FEM no coincidan con "
        "2 × pares de polos × imanes por polo.\n\n"
        "Úsalo solo si estás seguro de los pares de polos y el diseño "
        "cuenta los imanes de otra forma (p. ej. polos con distinta "
        "cantidad de bloques)."),

    # ------------------------------------------------------------------
    # 3. Pestanas de simulacion
    # ------------------------------------------------------------------
    "pasos_torque": (
        "Pasos por periodo eléctrico (torque)",
        "En cuántos pasos gira el vector de corriente a lo largo de un "
        "periodo eléctrico (360° eléctricos). Con 18 hay un punto cada "
        "20°.\n\n"
        "Se resuelve un caso más para cerrar la curva (18 + 1) y 2 casos "
        "en vacío para calibrar el eje d. Más pasos = curva más fina y "
        "más tiempo."),
    "offset_torque": (
        "Desfase inicial de corriente [° eléctricos]",
        "Ángulo donde empieza el barrido del vector de corriente, medido "
        "en el marco de las fases ABC (phi).\n\n"
        "No cambia la curva, solo dónde caen los puntos: el eje x se "
        "calibra y siempre es el ángulo de carga real δ (0° = eje d, 90° = "
        "eje q). Sirve para que un punto caiga justo en un ángulo de "
        "interés."),
    "ri_torque": (
        "Radio de interfaz SOLO para torque [mm]",
        "Radio usado únicamente para medir el torque (tensor de Maxwell). "
        "Déjalo vacío para usar el radio de interfaz general.\n\n"
        "Úsalo cuando el radio que sirve para rotar no sirve para el "
        "torque. La ETIQUETA de aire del entrehierro debe quedar del lado "
        "del ESTATOR:\n"
        "  •  rotor interno:  superficie del rotor  <  radio  <  etiqueta "
        "de aire del gap\n"
        "  •  rotor externo:  etiqueta de aire del gap  <  radio  <  "
        "superficie del rotor\n\n"
        "Como en el torque el rotor no gira, este radio sí puede cortar "
        "la geometría (motor_1: 149.4 mm para rotar y 151.6 mm para "
        "torque). La calibración del ángulo de carga usa siempre el radio "
        "general.\n\n"
        "Si el radio daría torque 0, la app lo detecta al ejecutar y "
        "ofrece escribir aquí el valor correcto."),
    "pasos_voltaje": (
        "Muestras por periodo eléctrico (voltaje)",
        "Cuántas posiciones del rotor se resuelven en un periodo eléctrico "
        "(número par, por la FFT). Con 36 el rotor avanza 10° eléctricos "
        "por paso.\n\n"
        "Se resuelve una posición más que cierra el periodo y verifica "
        "que los pares de polos sean correctos. Los armónicos analizados "
        "llegan hasta la mitad de las muestras (36 → hasta el 17)."),
    "id": (
        "Corriente eje d, id [A RMS]",
        "Corriente en el eje d, fija en el marco del rotor (gira "
        "sincronizada con él). Negativa = desmagnetizante (debilitamiento "
        "de campo).\n\n"
        "Con id = iq = 0 se simula el vacío (FEM de los imanes). El "
        "voltaje reportado es la FEM interna dλ/dt, sin la caída R·i."),
    "iq": (
        "Corriente eje q, iq [A RMS]",
        "Corriente en el eje q, fija en el marco del rotor: es la que "
        "produce torque en una máquina de imanes superficiales.\n\n"
        "Con id = iq = 0 se simula el vacío."),
    "psi": (
        "Ángulo inicial del eje d [° eléctricos]",
        "Ángulo eléctrico del eje d del rotor respecto del eje de la fase "
        "A, en la posición inicial del modelo.\n\n"
        "  •  Vacío = automático: antes se hace una pasada en vacío que lo "
        "calibra y detecta la secuencia (duplica los solves y además "
        "genera la comparación vacío/carga).\n"
        "  •  Manual: si ya lo conoces (el registro de una calibración "
        "anterior lo muestra como psi_A), escríbelo para ahorrar esa "
        "pasada, y elige también la secuencia.\n\n"
        "Referencias: motor_0 −157.5° (ACB), diseño rápido +90° (ABC)."),
    "seq": (
        "Secuencia de fases",
        "Orden en que las fases alcanzan su máximo de flujo cuando el "
        "rotor gira en el sentido positivo de la simulación (antihorario): "
        "ABC o ACB. Depende de cómo está conectado el devanado.\n\n"
        "Solo se usa con ángulo manual (en automático se detecta). "
        "Elegirla mal hace que el vector de corriente gire al revés que "
        "el rotor y el punto de operación no es el pedido.\n"
        "Referencias: motor_0 ACB, diseño rápido ABC."),
    "pasos_parametros": (
        "Posiciones por periodo eléctrico (parámetros)",
        "Posiciones del rotor en un periodo eléctrico. En cada una se "
        "resuelven 3 casos: vacío, corriente en el eje d (−I) y en el eje "
        "q (+I), es decir 3 × N solves.\n\n"
        "Ld, Lq y R se promedian sobre las posiciones (el reporte indica "
        "la dispersión). Con 12 hay un punto cada 30° eléctricos."),
}
