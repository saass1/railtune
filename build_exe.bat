@echo off
chcp 65001 >nul
echo === Railtune: exe olusturuluyor ===
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
%PY% --version || (echo Python bulunamadi. python.org'dan kur ve "Add to PATH" kutusunu isaretle. & pause & exit /b 1)
%PY% -m pip install --upgrade pip mido numpy soundfile pyinstaller
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name Railtune --version-file version.txt --collect-submodules mido --collect-submodules railtune --add-data "ui;ui" --add-data "demos;demos" --add-data "vocal_melody.py;." app.py
echo.
echo Bitti! Programin: dist\Railtune.exe
pause
