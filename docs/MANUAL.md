# Manual de uso — PMSM-Femm-Analyzer

Guía detallada de la aplicación. Para una visión general, descarga e
instalación ver el [README](../README.md).

- [1. Requisitos](#1-requisitos)
- [2. Flujo de trabajo](#2-flujo-de-trabajo)
- [3. Parámetros](#3-parámetros)
- [4. Simulaciones](#4-simulaciones)
- [5. Chequeos antes de simular](#5-chequeos-antes-de-simular)
- [6. Salidas](#6-salidas)
- [7. Notas técnicas](#7-notas-técnicas)
- [8. Problemas comunes](#8-problemas-comunes)
- [9. Tiempos de referencia](#9-tiempos-de-referencia)
- [10. Limitaciones conocidas](#10-limitaciones-conocidas)

---

## 1. Requisitos

- **Windows 64 bits con FEMM 4.2** instalado (<https://www.femm.info>).
  La aplicación controla FEMM por COM (igual que pyfemm); FEMM no viene
  incluido. Si aparece el error `Class not registered`, ejecutar
  `registrar_femm.ps1` como administrador (ver
  [Problemas comunes](#8-problemas-comunes)).
- **Ejecutable** (`V01/femm_interface.exe`): no necesita nada más.
- **Desde el código fuente**: Python 3.11 de 64 bits con tkinter y
  `python -m pip install -r requirements.txt` (pyfemm, numpy, matplotlib).
- **El modelo `.FEM`** debe cumplir:
  - máquina completa (360°), centrada en (0, 0), en milímetros;
  - circuitos de fase llamados `A`, `B` y `C`;
  - imanes con un material de H<sub>c</sub> > 0;
  - el entrehierro modelado como aire, con un anillo libre de nodos donde
    pueda caer el radio de interfaz.

## 2. Flujo de trabajo

1. Abrir la aplicación: `femm_interface.exe`, doble clic en
   `lanzar_interfaz.bat` o `python app.py`.
2. **Sección 1 — Archivo y carpeta de salida**: elegir el `.FEM`, la
   ubicación y el nombre de la carpeta donde se guardará todo. Al ejecutar,
   el `.FEM` se **copia** a esa carpeta y la simulación trabaja sobre la
   copia: el original nunca se modifica y junto a los resultados queda
   archivado el modelo exacto que se usó.
3. **Sección 2 — Parámetros de la máquina** (ver [Parámetros](#3-parámetros)).
4. **Sección 3 — Simulaciones**: cada simulación tiene su pestaña, con sus
   propios pasos y su botón *Ejecutar*.
5. El progreso y el registro se ven en vivo. Al terminar, la pestaña
   *Resultados* muestra las gráficas y reportes (doble clic para abrirlos a
   tamaño completo).

Cada campo tiene un botón **?** que abre una ventana con la explicación del
parámetro. Los textos están en [`ayuda.py`](../ayuda.py) y se pueden editar
sin tocar la interfaz.

## 3. Parámetros

### Máquina (sección 2)

| Parámetro | Defecto | Significado |
|---|---|---|
| Pares de polos | 23 | p. Debe coincidir con el modelo (se verifica). |
| Corriente de fase [A RMS] | 50 | Internamente se usa el pico (× √2). |
| Radio interfaz airgap [mm] | 149.5 | Separa rotor y estator (ver [§5.2](#52-radio-de-interfaz)). |
| Radio del dominio [mm] | 1000 | Debe abarcar todo el modelo. |
| Profundidad axial [mm] | 30 | Longitud activa de la máquina. |
| Frecuencia mecánica [Hz] | 9 | Velocidad para calcular la FEM (f<sub>elec</sub> = p · f<sub>mec</sub>). |
| Imanes por polo | 1 | Etiquetas de imán por polo (para el chequeo de polos). |
| Tipo de rotor | externo | `interno`: el rotor queda dentro del radio de interfaz; `externo`: fuera. |
| Instancias FEMM (workers) | 9 | Solves en paralelo. Ajustar según núcleos y RAM. |
| Timeout sin avance [s] | 1800 | Si ningún caso termina en este tiempo, se aborta. |

Opciones:

- **Conservar temporales**: no borra `tmp_paralelo/` al terminar.
- **Prueba rápida (smoke)**: corre solo unos pocos casos y guarda en la
  subcarpeta `smoke/` (nunca pisa una corrida completa).
- **Omitir chequeo de polos**: para modelos que parten cada imán en varias
  etiquetas de forma irregular.

### Por simulación (sección 3)

| Pestaña | Campo | Defecto |
|---|---|---|
| Curva de torque | Pasos por periodo eléctrico | 18 |
| | Desfase inicial de corriente [° eléc.] | 0.0 |
| | Radio interfaz SOLO para torque [mm] (opcional) | vacío = el general |
| Curva de voltaje | Muestras por periodo eléctrico (par) | 36 |
| | Corriente eje d, i<sub>d</sub> [A RMS] | 0 (vacío) |
| | Corriente eje q, i<sub>q</sub> [A RMS] | 0 (vacío) |
| | Ángulo inicial eje d [° eléc.] | vacío = automático |
| | Secuencia de fases (solo con ángulo manual) | ABC |
| Parámetros dq | Posiciones por periodo eléctrico | 12 |

## 4. Simulaciones

### Curva de torque T(δ)

- El rotor queda fijo y el vector de corriente del estator gira un periodo
  eléctrico completo. El torque se obtiene con el tensor de Maxwell
  ponderado (`mo_blockintegral(22)`) sobre el grupo del rotor.
- **Calibración del eje d**: dos solves en vacío previos (rotor en 0 y en
  +30° eléctricos) miden el ángulo del flujo de los imanes, θ<sub>0</sub>,
  y el sentido de giro, s. Con ellos, el eje x de la curva es el **ángulo
  de carga real** δ = s · (φ − θ<sub>0</sub>) mod 360°, donde
  δ = 90° es corriente en el eje q (torque máximo en una máquina sin
  saliencia).
- Si los tres primeros casos con corriente dan torque exactamente 0, la
  corrida se detiene sola y muestra el radio de interfaz sugerido (ver
  [§5.2](#52-radio-de-interfaz)).

### Curva de voltaje (back-EMF)

- El rotor gira y el estator queda fijo. Se calcula el flujo enlazado por
  fase, la FEM interna (dλ/dt, sin caída R·i) y el análisis THD por FFT.
- Con i<sub>d</sub> = i<sub>q</sub> = 0 simula el vacío. Con corrientes dq
  simula la FEM en carga: el vector (i<sub>d</sub>, i<sub>q</sub>) gira
  sincronizado con el rotor (Park inversa). i<sub>d</sub> negativo =
  desmagnetizante.
- El ángulo del eje d se calibra solo (pasada previa en vacío) o se ingresa
  a mano. Con ángulo manual hay que elegir también la secuencia de fases
  (ABC o ACB); la calibración automática la detecta y la escribe en el
  registro. Ante la duda, dejar el ángulo en automático.

### Parámetros dq

- Identifica λ<sub>M</sub>, L<sub>d</sub>, L<sub>q</sub> y R de fase con un
  barrido en vacío y otro con inyección de corriente en los ejes d y q.
- Si faltan casos (por ejemplo por timeout), L<sub>d</sub>, L<sub>q</sub> y
  R se promedian sobre las posiciones completas y el reporte indica
  "solo X/N posiciones".

## 5. Chequeos antes de simular

La aplicación lee el `.FEM` (sin abrir FEMM) antes de lanzar los solves.

### 5.1 Chequeo de polos

Cuenta las etiquetas de bloque cuyo material tiene H<sub>c</sub> > 0. Deben
ser **2 × pares de polos × imanes por polo**; si no, la simulación no
arranca (unos polos equivocados no dan error en FEMM: dan resultados
basura). Si el diseño parte cada imán en varias etiquetas, ajustar
*Imanes por polo* o marcar *Omitir chequeo de polos*.

### 5.2 Radio de interfaz

El radio de interfaz separa el grupo del rotor (lo que gira o sobre lo que
se mide el torque) del grupo del estator.

- **Tipo de rotor**: hay que indicarlo. Rotor **interno** = lo que queda
  dentro del radio; rotor **externo** = lo que queda fuera.
- **Rotación**: el radio debe caer dentro del aire del entrehierro: no puede
  pasar por nodos ni cortar líneas o arcos (al girar el rotor se desarmaría
  el modelo) y todos los imanes deben quedar del lado del rotor. Si quedan
  todos del otro lado, el *Tipo de rotor* está mal elegido y la aplicación
  lo dice.
- **Torque**: la **etiqueta de aire del entrehierro** (el punto donde se
  asignó el material de aire a la región del gap) debe quedar del **lado
  del estator**. Si queda del lado del rotor, el tensor de Maxwell devuelve
  torque = 0 en todos los pasos.

  | Tipo de rotor | Regla para el radio de torque |
  |---|---|
  | interno | superficie del rotor < radio < etiqueta de aire del gap |
  | externo | etiqueta de aire del gap < radio < superficie del rotor |

  Si el radio no cumple la regla, la aplicación avisa antes de simular y
  ofrece el valor sugerido (el punto medio), que escribe en *Radio interfaz
  SOLO para torque*.

Ejemplos verificados:

| Modelo | Rotor | Gap | Etiqueta de aire | Radio correcto | Radio que da torque 0 |
|---|---|---|---|---|---|
| diseño rápido | interno | 25–25.5 mm | 25.25 mm | 25.125 | 25.4 (rota bien) |
| motor_0 | externo | 149–150 mm | 149.40003 mm | 149.7 (149.5 también) | 149.4 |
| motor_1 | externo | 149–152 mm | 151.19 mm | 151.6 para torque + 149.4 para rotar | — (151.6 corta arcos al rotar) |

Cuando rotar y medir el torque necesitan radios distintos (entrehierro
irregular, como en motor_1), se usa el campo opcional *Radio interfaz SOLO
para torque*. La calibración del ángulo de carga usa siempre el radio
general (de rotación).

> **Punto ciego conocido:** un radio de rotación que cae en el aire de otra
> zona (por ejemplo dentro de la culata del estator) pasa los chequeos
> geométricos. Revisar siempre que el radio esté en el entrehierro.

## 6. Salidas

Dentro de la carpeta elegida:

```
<archivo>.FEM                 copia de trabajo del diseño simulado
registro_*.txt                registro con fecha de cada corrida
Simulacion_Torque/            torque_resultados.txt, torque_vs_delta.png,
                              corrientes_trifasicas.png
Simulacion_FEM/               vacío:  flujo_resultados.txt, flujo_voltaje.png,
                                      analisis_THD.txt / .png
                              carga:  flujo_resultados_carga.txt,
                                      flujo_voltaje_carga.png, analisis_THD.*
                                      y, con ángulo automático, además
                                      flujo_resultados_vacio.txt y
                                      comparacion_vacio_carga.png
Parametros_Maquina/           parametros_maquina.txt / .png
*/smoke/                      resultados de las pruebas rápidas
*/configuracion_usada.txt     parámetros exactos de cada corrida
*/tmp_paralelo/               auxiliares (se borran al terminar, salvo que se
                              marque "Conservar temporales")
```

Columnas de `torque_resultados.txt`:

| Columna | Significado |
|---|---|
| `paso` | índice del paso |
| `phi_corriente_deg` | ángulo φ del vector de corriente en el marco ABC: i<sub>a</sub> = I cos φ, i<sub>b</sub> = I cos(φ − 120°), i<sub>c</sub> = I cos(φ + 120°) |
| `delta_carga_deg` | δ = s · (φ − θ<sub>0</sub>) mod 360 (θ<sub>0</sub> y s están en la cabecera) |
| `I_A_A`, `I_B_A`, `I_C_A` | corrientes de fase [A pico] |
| `Torque_Nm` | torque [N·m] |

## 7. Notas técnicas

- **Paralelismo**: el solver de FEMM es mono-hilo, así que se corren N
  instancias ocultas de FEMM a la vez (un `multiprocessing.Pool`). 9 workers
  es un buen punto de partida.
- **Copia limpia por caso**: cada caso parte de una copia del archivo base,
  de modo que un caso que falla no contamina a los siguientes.
- **Procesos**: cada worker registra el PID de su `femm.exe`. Al cancelar,
  al vencer el timeout o al cerrar la ventana con una simulación en curso,
  se terminan esos `femm.exe` y sus hijos (`fkn.exe`) con `taskkill /F /T`:
  no quedan instancias ocultas. Al terminar normalmente los workers cierran
  FEMM por sí mismos.
- **Timeout sin avance**: si ningún caso termina en ese tiempo (FEMM
  colgado) se aborta y se conservan y analizan los resultados parciales.
  Debe ser mayor que la duración de un solve.
- **Grupos**: rotor = grupo 1, estator = grupo 0. Rotor externo: todo el
  dominio pasa al grupo del rotor y lo interior al radio vuelve al estator.
  Rotor interno: al revés.
- **Detección de errores de polos**: además del chequeo de imanes, la
  calibración del torque (el flujo no gira 30°), el cierre de periodo y la
  fuga espectral del voltaje delatan unos pares de polos equivocados.
- **Convención**: transformada de Park invariante en amplitud, valores
  **pico**. T = 1.5 · p · (λ<sub>d</sub> i<sub>q</sub> − λ<sub>q</sub> i<sub>d</sub>)
  con i en A pico. Las corrientes se ingresan en A RMS y se multiplican por
  √2 internamente.
- **R de fase** incluye solo la longitud activa (la profundidad axial
  configurada): la resistencia de las cabezas de bobina se suma aparte.
- **L<sub>d</sub> y L<sub>q</sub>** dependen de la corriente por saturación:
  repetir la identificación con distintas corrientes para mapearlas.
- Referencia motor_0: ψ<sub>A</sub> = −157.5° eléctricos, secuencia ACB.

## 8. Problemas comunes

| Síntoma | Causa / solución |
|---|---|
| `Class not registered` | COM de FEMM no registrado para 64 bits: clic derecho sobre `registrar_femm.ps1` → *Ejecutar con PowerShell* (pide administrador). Si FEMM no está en `D:\Programas\femm42`: `powershell -File registrar_femm.ps1 -FemmExe "C:\ruta\femm.exe"`. |
| `No module named 'tkinter'` | El Python encontrado no tiene tkinter. `lanzar_interfaz.bat` busca uno que tenga todos los módulos; si no hay, reinstalar Python marcando "tcl/tk and IDLE". |
| Torque = 0 en todos los pasos | Radio de torque del lado equivocado de la etiqueta de aire ([§5.2](#52-radio-de-interfaz)); aceptar el radio que sugiere la aplicación. |
| "el rotor parece INTERNO / EXTERNO" | Cambiar *Tipo de rotor*. |
| "Los polos no coinciden" | Pares de polos o imanes por polo mal ingresados. |
| Calibración NO confiable | Pares de polos o radio de rotación incorrectos. |
| TIMEOUT | Subir *Timeout sin avance* o bajar workers (la falta de RAM vuelve lento a FEMM). |
| No se pudo borrar `tmp_paralelo` | Un solver tardó en terminar: borrar la carpeta a mano. |
| SmartScreen bloquea el `.exe` | Ejecutable sin firma digital: *Más información* → *Ejecutar de todas formas*. |

## 9. Tiempos de referencia

| Modelo | Tiempo por solve | Observación |
|---|---|---|
| motor_0 / motor_1 | ~500 s | con 8–9 workers ~×6 de aceleración (curva de torque de 18 pasos + calibración ≈ 30 min) |
| diseño rápido | ~4–5 s | modelo usado para las pruebas de la aplicación |

## 10. Limitaciones conocidas

- R solo de la longitud activa.
- L<sub>d</sub> / L<sub>q</sub> a una sola corriente por corrida.
- Sin mapas de eficiencia, cogging dedicado ni λ(i) completo.
- Solo Windows (FEMM y su interfaz COM).
