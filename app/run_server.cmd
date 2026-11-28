@echo off
setlocal
cd /d "%~dp0"
rem Start the app. Model credentials come from environment variables, never from this file.
if "%LLM_API_KEY%"=="" echo [hint] LLM_API_KEY is not set; chat and AI extraction will be unavailable.
if "%LLM_BASE_URL%"=="" set "LLM_BASE_URL=https://api.deepseek.com"
if "%LLM_MODEL%"=="" set "LLM_MODEL=deepseek-chat"
set "PORT=8790"
set "HOST=127.0.0.1"
echo.
echo   Agentic Resume / luwen   http://%HOST%:%PORT%/
echo   HR chat page             http://%HOST%:%PORT%/a/lin-yizhou
echo   Resume workbench         http://%HOST%:%PORT%/studio
echo.
py -3.12 -m uvicorn server.main:app --host %HOST% --port %PORT%
endlocal
