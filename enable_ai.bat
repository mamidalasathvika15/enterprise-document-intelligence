@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
if errorlevel 1 (
  echo AI dependency installation failed.
  pause
  exit /b 1
)
if not exist .env copy .env.example .env >nul
echo Set EDIA_MODE=ai and GEMINI_API_KEY in .env. Save it, close both app terminals, then run start_v31.bat.
notepad .env
pause
