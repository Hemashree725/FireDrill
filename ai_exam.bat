@echo off
cd /d "%~dp0"
if not exist .venv\ready goto setup
if exist .env goto run
copy .env.example .env >nul
echo Put your Gemini key in the file that opens now, save it and close Notepad.
notepad .env
:run
findstr /c:"put-your-key-here" .env >nul
if not errorlevel 1 goto nokey
.venv\Scripts\python main.py exam --engineer llm
pause
exit /b
:nokey
echo The key is still missing. Save your key in the .env file, then start this again.
notepad .env
pause
exit /b 1
:setup
echo Run start.bat once first. It installs what is needed.
pause
exit /b 1
