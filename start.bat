@echo off
cd /d "%~dp0"
if exist .venv\ready goto run
echo First start: installing. This takes a few minutes.
python -m venv .venv
if errorlevel 1 goto nopython
.venv\Scripts\python -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo ok> .venv\ready
:run
start "" /min cmd /c "timeout /t 6 >nul & start http://127.0.0.1:8100"
.venv\Scripts\python main.py serve
pause
exit /b
:nopython
echo Python was not found. Install Python 3.12 from python.org and tick "Add python.exe to PATH".
pause
exit /b 1
:failed
echo The installation failed. Check your internet connection and start this file again.
pause
exit /b 1
