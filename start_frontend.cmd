@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Missing virtual environment: .venv\Scripts\python.exe
  echo Run: python -m venv .venv
  echo Then: .venv\Scripts\python.exe -m pip install -r requirements.txt
  exit /b 1
)

echo Starting frontend: http://127.0.0.1:8501
".venv\Scripts\python.exe" -m streamlit run frontend\Home.py --server.address 127.0.0.1 --server.port 8501
