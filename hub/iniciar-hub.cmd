@echo off
rem Liga o hub de tally. Dois cliques neste arquivo.
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -B "%~dp0hub.py" %*
pause
