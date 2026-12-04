@echo off
REM ---------------------------------------------------------------------
REM  Actualizacion semanal del dashboard de sequia.
REM
REM  Corre descarga del CDIAC, descarga del ENSO y calculo de indicadores,
REM  usando el venv de CORPOCALDAS. Devuelve 0 si todo salio bien y 1 si
REM  algun paso fallo, para que el Programador de tareas pueda avisar.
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
set "PYTHON=%PROYECTO%..\..\.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo No se encontro el interprete del venv en: %PYTHON%
    echo Revisar que exista CORPOCALDAS\.venv
    exit /b 2
)
if not exist "%PROYECTO%config\cdiac_token.txt" (
    echo Falta config\cdiac_token.txt con el token del CDIAC.
    exit /b 2
)

"%PYTHON%" "%PROYECTO%src\corp_actualizar.py"
exit /b %ERRORLEVEL%
