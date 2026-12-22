@echo off
setlocal
rem ======================================================================
rem  Lanza la interfaz grafica de caracterizacion de maquinas PMSM.
rem  Busca un Python que tenga tkinter, pyfemm, numpy y matplotlib:
rem  primero el "python" del PATH, luego el lanzador "py" (3.11 y 3).
rem ======================================================================
cd /d "%~dp0"
set "CHEQUEO=import tkinter, femm, numpy, matplotlib"

call :probar python   && goto lanzar
call :probar py -3.11 && goto lanzar
call :probar py -3    && goto lanzar
goto sin_python

:probar
set "PY=%*"
call %PY% -c "%CHEQUEO%" >nul 2>&1
exit /b %errorlevel%

:lanzar
for /f "delims=" %%E in ('%PY% -c "import sys; print(sys.executable)"') do set "PYEXE=%%E"
echo Usando Python: %PYEXE%
call %PY% app.py
if errorlevel 1 pause
exit /b

:sin_python
echo.
echo  No se encontro un Python con tkinter, pyfemm, numpy y matplotlib.
echo.
echo  Python que se encuentra en el PATH:
where python 2>nul
where py 2>nul
echo.
echo  Detalle (que modulo falta en el "python" del PATH):
call python -c "import sys; print(sys.executable, sys.version)"
call python -c "%CHEQUEO%"
echo.
echo  Soluciones:
echo   - Falta tkinter: en "Agregar o quitar programas" elegir Python,
echo     Modificar, y marcar "tcl/tk and IDLE" (o reinstalar Python desde
echo     python.org con esa opcion marcada).
echo   - Falta femm, numpy o matplotlib:
echo       python -m pip install pyfemm numpy matplotlib
echo   - O usar el ejecutable compilado (no necesita Python).
echo.
pause
exit /b 1
