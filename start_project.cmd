@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Missing virtual environment: .venv\Scripts\python.exe
  echo Run: python -m venv .venv
  echo Then: .venv\Scripts\python.exe -m pip install -r requirements.txt
  exit /b 1
)

start "VOC Backend 8000" cmd /k call "%~dp0start_backend.cmd"
timeout /t 3 /nobreak > nul
start "VOC Frontend 8501" cmd /k call "%~dp0start_frontend.cmd"

echo Backend:  http://127.0.0.1:8000
echo Frontend: http://127.0.0.1:8501
