# PMSM-Femm-Analyzer

Aplicación de escritorio para caracterizar **máquinas síncronas de imanes
permanentes (PMSM)** usando [FEMM 4.2](https://www.femm.info) como motor de
cálculo. A partir de un modelo `.FEM` calcula la **curva de torque**, la
**curva de voltaje (back-EMF)** y los **parámetros dq** de la máquina,
corriendo varias instancias de FEMM en paralelo.

![Interfaz de la aplicación](docs/img/interfaz.png)

## Características

- **Curva de torque T(δ)** contra el ángulo de carga real: dos solves en
  vacío calibran el eje d, así que δ = 90° es corriente en el eje q.
- **Curva de voltaje**: flujo enlazado, FEM interna y THD, en vacío o en
  carga con corrientes i<sub>d</sub> / i<sub>q</sub> impuestas.
- **Parámetros dq**: λ<sub>M</sub>, L<sub>d</sub>, L<sub>q</sub> y R de fase.
- **Paralelo**: N instancias ocultas de FEMM a la vez (el solver de FEMM es
  mono-hilo), con cancelación, timeout y cierre limpio de todos los procesos.
- **Rotor interno o externo**.
- **Chequeos antes de simular**: número de polos contra los imanes del
  modelo, y radio de interfaz contra la geometría (nodos, cortes, lado de
  los imanes y de la etiqueta de aire). Si el radio daría torque = 0, la
  aplicación lo detecta y sugiere el valor correcto.
- **Ayuda en cada campo**: un botón **?** explica cada parámetro.
- **No toca el modelo original**: el `.FEM` se copia a la carpeta de salida
  y se trabaja sobre la copia.

## Descarga (sin instalar Python)

| Versión | Ejecutable | Fecha | Notas |
|---|---|---|---|
| **V01** (recomendada) | [`V01/femm_interface.exe`](V01/femm_interface.exe) | 2026-12-22 | Versión actual. Ver [`V01/LEEME.txt`](V01/LEEME.txt). |
| V00 | [`V00/femm_interface.exe`](V00/femm_interface.exe) | 2026-07-13 | Primera versión: solo rotor externo, sin chequeos ni ayuda. |

En la página del archivo, usar el botón de descarga (*Download raw file*).
Cada `.exe` es autocontenido (incluye Python, numpy, matplotlib y pyfemm);
**FEMM 4.2 sí debe estar instalado** en el PC.

Al abrirlo por primera vez Windows SmartScreen puede advertir que el
ejecutable no está firmado: *Más información* → *Ejecutar de todas formas*.

## Requisitos

- Windows 64 bits con **FEMM 4.2** instalado.
- Si al simular aparece `Class not registered`, el COM de FEMM no está
  registrado para 64 bits: clic derecho sobre
  [`registrar_femm.ps1`](registrar_femm.ps1) → *Ejecutar con PowerShell*
  (pide administrador). Si FEMM no está en `D:\Programas\femm42`:

  ```powershell
  powershell -File registrar_femm.ps1 -FemmExe "C:\ruta\femm.exe"
  ```

- Para correr desde el código: Python 3.11 de 64 bits con tkinter.

### El modelo `.FEM`

- Máquina completa (360°), centrada en (0, 0), en milímetros.
- Circuitos de fase llamados **`A`, `B` y `C`**.
- Imanes con un material de H<sub>c</sub> > 0 (se cuentan para verificar
  los pares de polos).
- Entrehierro modelado como aire, con un anillo libre de nodos para el
  radio de interfaz.

## Ejecutar desde el código fuente

```powershell
python -m pip install -r requirements.txt
```

```powershell
python app.py
```

O doble clic en [`lanzar_interfaz.bat`](lanzar_interfaz.bat), que busca un
Python que tenga tkinter, pyfemm, numpy y matplotlib e indica qué falta si
no lo encuentra.

## Uso rápido

1. **Sección 1**: elegir el `.FEM`, la ubicación y el nombre de la carpeta de
   salida.
2. **Sección 2**: pares de polos, corriente, radio de interfaz, profundidad,
   frecuencia, tipo de rotor e instancias de FEMM. Pulsar **?** junto a
   cualquier campo para ver qué significa.
3. **Sección 3**: elegir la pestaña de la simulación y pulsar *Ejecutar*.
   *Prueba rápida (smoke)* corre solo unos pocos casos para validar la
   configuración antes de una corrida larga.
4. Las gráficas aparecen en la pestaña *Resultados* y todo queda guardado en
   la carpeta de salida.

El detalle de cada parámetro, las salidas y los problemas comunes está en el
**[manual](docs/MANUAL.md)**.

## El radio de interfaz

Es el parámetro más delicado. Separa el grupo del rotor del grupo del
estator, y hay que indicar si el rotor es **interno** (queda dentro del
radio) o **externo** (queda fuera).

- Para **rotar**, el radio debe caer en el aire del entrehierro, sin pasar
  por nodos ni cortar líneas, y con todos los imanes del lado del rotor.
- Para el **torque**, la **etiqueta de aire del entrehierro debe quedar del
  lado del estator**; si queda del lado del rotor, el tensor de Maxwell da
  torque = 0:
  - rotor interno: superficie del rotor < radio < etiqueta de aire del gap
  - rotor externo: etiqueta de aire del gap < radio < superficie del rotor

La aplicación revisa ambas cosas antes de simular y sugiere el radio
correcto. Si rotar y medir el torque necesitan radios distintos, se usa el
campo *Radio interfaz SOLO para torque*.

<img src="docs/img/ayuda_radio_interfaz.png" alt="Ventana de ayuda del radio de interfaz" width="550">

## Resultados de ejemplo

Modelo de pruebas de 2 pares de polos con rotor interno, a 10 A RMS (el
modelo no está incluido en el repositorio):

![Curva de torque de ejemplo](docs/img/torque_vs_delta.png)

| Resultado | Valor |
|---|---|
| Torque máximo | 0.667 N·m en δ = 90.0° |
| FEM fundamental en vacío (50 Hz eléc.) | 3.63 V RMS, THD 13.9 % |
| λ<sub>M</sub> | 16.26 mWb |
| L<sub>d</sub> / L<sub>q</sub> | 74.7 µH / 67.8 µH |
| R de fase (longitud activa) | 4.72 mΩ |

## Convenciones

- Transformada de Park invariante en amplitud, valores **pico**:
  T = 1.5 · p · (λ<sub>d</sub> i<sub>q</sub> − λ<sub>q</sub> i<sub>d</sub>).
- Las corrientes se ingresan en **A RMS** y se usan × √2 internamente.
- Ángulo de carga δ = s · (φ − θ<sub>0</sub>) mod 360°, con θ<sub>0</sub> el
  ángulo del flujo de los imanes en vacío y s el sentido de giro (ambos
  calibrados y escritos en la cabecera de `torque_resultados.txt`).
- El voltaje reportado es la FEM interna (dλ/dt), sin caída R·i.

## Compilar el ejecutable

```powershell
python -m pip install pyinstaller
```

```powershell
python -m PyInstaller --noconfirm --distpath V02 --workpath build femm_interface.spec
```

Genera `V02/femm_interface.exe` (un solo archivo, sin consola). Copiar
también `registrar_femm.ps1` y un `LEEME.txt` a esa carpeta. Las versiones
publicadas se compilaron con PyInstaller 6.21 y Python 3.11.9 de 64 bits.

Verificación sin interfaz, útil después de compilar:

```powershell
femm_interface.exe --smoke-test <archivo.FEM> <carpeta_salida> [pares_polos] [r_interfaz] [externo|interno]
```

Corre 2 solves de torque + 2 de calibración y deja `smoke_test_log.txt` en
la carpeta de salida.

## Estructura del repositorio

```
app.py                      interfaz gráfica (Tkinter) y modo --smoke-test
ayuda.py                    textos de los botones "?" de cada campo
simulaciones/
    comunes.py              lectura del .FEM, chequeos de polos y radio,
                            preparación de bases, pool de FEMM (PIDs,
                            timeout, limpieza)
    torque.py               curva T(δ) con calibración del eje d
    voltaje.py              back-EMF + THD (vacío o carga dq)
    parametros.py           identificación dq (λM, Ld, Lq, R)
lanzar_interfaz.bat         lanzador con doble clic (código fuente)
registrar_femm.ps1          registro COM de FEMM para 64 bits
femm_interface.spec         configuración de PyInstaller
requirements.txt            dependencias de Python
docs/
    MANUAL.md               manual de uso detallado
    img/                    capturas y gráficas del README
V00/, V01/                  versiones compiladas (exe + LEEME + registrar_femm.ps1)
```

## Historial de versiones

**V01 — 2026-12-22**

- Botón **?** de ayuda en cada campo.
- Soporte de rotor interno (V00 solo soportaba rotor externo).
- Chequeo de polos y del radio de interfaz antes de simular, con radio
  sugerido cuando el torque daría 0, y corte automático si los primeros
  casos dan torque 0.
- Curva de torque contra el ángulo de carga real δ (calibración del eje d).
- Radios de rotación y de torque separados.
- Pool de FEMM robusto: cancelar, timeout o cerrar la ventana terminan
  todas las instancias de FEMM; se conservan los resultados parciales.
- Prueba rápida en subcarpeta `smoke/`, parámetros dq con posiciones
  parciales, copia limpia del modelo por caso, columna izquierda con scroll.

**V00 — 2026-07-13**

- Primera versión: torque, voltaje (vacío y carga dq) y parámetros dq para
  máquinas de rotor externo.

## Limitaciones

- Solo Windows (FEMM y su interfaz COM).
- R de fase solo de la longitud activa (sin cabezas de bobina).
- L<sub>d</sub> / L<sub>q</sub> a una sola corriente por corrida (repetir
  con otras corrientes para ver la saturación).
- Sin mapas de eficiencia, cogging dedicado ni λ(i) completo.
