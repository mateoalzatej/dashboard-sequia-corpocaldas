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
setlocal
set "PROYECTO=%~dp0"
set "PYTHON="

if exist "%PROYECTO%.venv\Scripts\python.exe" (
    set "PYTHON=%PROYECTO%.venv\Scripts\python.exe"
) else if exist "%PROYECTO%..\..\.venv\Scripts\python.exe" (
    set "PYTHON=%PROYECTO%..\..\.venv\Scripts\python.exe"
)

if not defined PYTHON (
    where python >nul 2>&1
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
exit /b %ERRORLEVEL%
