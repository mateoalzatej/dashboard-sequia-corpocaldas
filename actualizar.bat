@echo off
REM ---------------------------------------------------------------------
REM  Actualizacion semanal del dashboard de sequia.
REM
REM  Corre descarga del CDIAC, descarga del ENSO, calculo de indicadores y
REM  generacion del tablero. Devuelve 0 si todo salio bien y 1 si algun paso
REM  fallo, para que el Programador de tareas pueda avisar.
REM
REM  Busca el interprete en dos sitios, en este orden:
REM    1. .venv dentro del propio proyecto  (lo normal al clonar el repo)
REM    2. ..\..\.venv                        (el venv de CORPOCALDAS)
REM  Si no encuentra ninguno usa el python del PATH, y dice cual uso.
REM
REM  Para programarlo los viernes a las 7 am (el CDIAC actualiza los jueves),
REM  desde una consola de administrador:
REM
REM    schtasks /create /tn "Sequia - actualizacion semanal" ^
REM             /tr "\"%~dp0actualizar.bat\"" ^
REM             /sc weekly /d FRI /st 07:00
REM
REM  Para ver como le fue:  salidas\bitacora\historial.csv
REM ---------------------------------------------------------------------
REM Las utilidades de Windows (find, where, timeout) se llaman con su ruta
REM completa a proposito: si el usuario tiene Git o Cygwin en el PATH, los
REM programas con el mismo nombre de esos paquetes se usarian en su lugar y
REM no entienden estos argumentos.
setlocal
set "PROYECTO=%~dp0"
set "PYTHON="

if exist "%PROYECTO%.venv\Scripts\python.exe" (
    set "PYTHON=%PROYECTO%.venv\Scripts\python.exe"
) else if exist "%PROYECTO%..\..\.venv\Scripts\python.exe" (
    set "PYTHON=%PROYECTO%..\..\.venv\Scripts\python.exe"
)

if not defined PYTHON (
    "%SystemRoot%\System32\where.exe" python >nul 2>&1
    if errorlevel 1 (
        echo No se encontro ningun interprete de Python.
        echo Crear el entorno:  python -m venv .venv
        echo                    .venv\Scripts\activate
        echo                    pip install -r requirements.txt
        exit /b 2
    )
    set "PYTHON=python"
    echo AVISO: no hay .venv en el proyecto ni en ..\..\; se usa el python
    echo        del PATH, que puede no tener las librerias necesarias.
)

REM Las credenciales del CDIAC no se exigen aqui: sin ellas los demas pasos
REM igual corren, y corp_cdiac explica mejor que falta y donde ponerlo.
if not exist "%PROYECTO%config\cdiac_credenciales.txt" (
    if not exist "%PROYECTO%config\cdiac_token.txt" (
        echo AVISO: falta config\cdiac_credenciales.txt; la descarga del CDIAC
        echo        va a fallar, el resto de los pasos corre igual.
    )
)

"%PYTHON%" "%PROYECTO%src\corp_actualizar.py"
set "CODIGO=%ERRORLEVEL%"

REM Con doble clic la ventana se cerraria al terminar y no se alcanzaria a
REM leer nada. Se detecta mirando como se invoco a cmd: con doble clic, la
REM linea de comandos trae la ruta de este archivo; desde una terminal, no.
REM
REM Se usa timeout y no pause a proposito. El Programador de tareas lanza
REM el .bat de una forma que esta deteccion no distingue de un doble clic,
REM y un pause ahi dejaria la tarea de los viernes colgada para siempre.
REM timeout se rinde solo: a los 30 segundos, o antes si se oprime una
REM tecla, o de inmediato si no hay consola donde esperar.
echo %cmdcmdline% | "%SystemRoot%\System32\find.exe" /i "%~nx0" >nul
if not errorlevel 1 (
    echo.
    if "%CODIGO%"=="0" (
        echo Termino bien.
    ) else (
        echo Termino con fallos, codigo %CODIGO%. Revisar la bitacora.
    )
    echo El detalle quedo en salidas\bitacora\
    echo.
    REM 2>nul calla el aviso de "redireccion de entradas no compatible"
    REM que sale cuando no hay consola real; ahi timeout sale solo.
    "%SystemRoot%\System32\timeout.exe" /t 30 2>nul
)
exit /b %CODIGO%
