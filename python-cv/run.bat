@echo off
rem RoadPulse CV launcher for Windows.
rem Uses the per-user Python 3.12 install when it is present, otherwise PATH.
setlocal
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0run.py" %*
endlocal
