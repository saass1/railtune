@echo off
setlocal
cd /d "%~dp0"
title Railtune setup

if not exist app.py (
  echo Unzip the whole folder first, then run install.bat from there.
  pause
  exit /b 1
)

call :findpython
if defined PY goto packages

echo Python 3.11 is missing, installing it now.
where winget >nul 2>&1 || goto nopython
winget install -e --id Python.Python.3.11 --source winget --scope user
call :findpython
if not defined PY goto nopython

:packages
echo.
echo Downloading what Railtune needs. About 600 MB, so it can take a while.
echo.
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -c "" >nul 2>&1 || goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-audio.txt || goto noaudio

echo.
echo Done. From now on just open railtune.bat.
if not "%~1"=="/quiet" (
  call "%~dp0railtune.bat"
  pause
)
exit /b 0

:noaudio
echo.
echo The MP3 and WAV part could not be installed. MIDI and NBS files will work.
echo Run install.bat again to retry.
if not "%~1"=="/quiet" pause
exit /b 2

:nopython
echo.
echo Could not install Python. Get 3.11 from https://www.python.org/downloads/release/python-3119/
echo and run install.bat again.
if not "%~1"=="/quiet" pause
exit /b 1

:failed
echo.
echo Something went wrong, the lines above say what. Check your internet connection and try again.
if not "%~1"=="/quiet" pause
exit /b 1

:findpython
set "PY="
for %%v in (3.11 3.10) do if not defined PY (
  py -%%v -c "" >nul 2>&1 && set "PY=py -%%v"
)
if not defined PY if exist "%LocalAppData%\Programs\Python\Python311\python.exe" set PY="%LocalAppData%\Programs\Python\Python311\python.exe"
exit /b 0
