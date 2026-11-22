@echo off
REM Run TicketDesk locally (Windows cmd). Usage: scripts\run_local.cmd [port]
setlocal
set PORT=%~1
if "%PORT%"=="" set PORT=8000

if not exist ".venv\Scripts\python.exe" (
  echo [setup] creating virtual environment
  python -m venv .venv || goto :error
  ".venv\Scripts\python.exe" -m pip install -q -r requirements-dev.txt || goto :error
)

if not exist ".env" (
  echo [setup] creating .env from .env.example
  copy /y ".env.example" ".env" >nul
)

echo [seed] ensuring bootstrap account
".venv\Scripts\python.exe" -m scripts.seed || goto :error

echo [serve] http://127.0.0.1:%PORT%
".venv\Scripts\python.exe" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port %PORT% --reload
goto :eof

:error
echo [error] startup failed with code %errorlevel%
exit /b %errorlevel%
