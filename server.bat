@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"

:: ============================================
:: == PROJECT CONFIG ==
:: ============================================
set TITLE=MKG Chatbot Server
set PORT=8090
set APP_CMD=-m uvicorn src.server:app --host 0.0.0.0 --port 8090 --reload --log-level info
set BROWSER_URL=http://localhost:8090
set LOG_FILE=server_error.log

title %TITLE%

:: ============================================
:: == Python 자동 탐색 ==
:: ============================================
set PYTHON=
if exist "%USERPROFILE%\anaconda3\python.exe" set PYTHON=%USERPROFILE%\anaconda3\python.exe
if "%PYTHON%"=="" if exist "%USERPROFILE%\miniconda3\python.exe" set PYTHON=%USERPROFILE%\miniconda3\python.exe
if "%PYTHON%"=="" if exist "%~dp0conda\python.exe" set PYTHON=%~dp0conda\python.exe
if "%PYTHON%"=="" where python >nul 2>&1 && set PYTHON=python
if "%PYTHON%"=="" (
    echo [ERROR] Python을 찾을 수 없습니다.
    pause
    exit /b 1
)

:: ============================================
:: == 포트 충돌 체크 & 자동 해제 ==
:: ============================================
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT% " ^| findstr "LISTENING"') do (
    echo [WARN] 포트 %PORT%가 PID %%a에서 사용 중 — 자동 종료합니다.
    taskkill /F /PID %%a >nul 2>&1
    timeout /t 1 >nul
)

:: 최초 실행 시 브라우저 열기
set FIRST_RUN=1

:start
cls
echo.
echo  +---------------------------------------------------+
echo  ^|  %TITLE%                                ^|
echo  +---------------------------------------------------+
echo  ^|  URL:     %BROWSER_URL%                       ^|
echo  ^|  Python:  %PYTHON%
echo  ^|  Reload:  Enabled (auto-restart on file change)   ^|
echo  +---------------------------------------------------+
echo.
echo  Press Ctrl+C to stop the server
echo  ---------------------------------------------------
echo.

if "%FIRST_RUN%"=="1" (
    set FIRST_RUN=0
    start "" cmd /c "timeout /t 2 >nul && start chrome %BROWSER_URL%"
)

echo [%DATE% %TIME%] Starting server >> %LOG_FILE%
"%PYTHON%" %APP_CMD% 2>> %LOG_FILE%

if %errorlevel% neq 0 (
    echo.
    echo [%DATE% %TIME%] Server crashed with exit code %errorlevel% >> %LOG_FILE%
    echo  [ERROR] 서버가 비정상 종료되었습니다. %LOG_FILE% 확인.
)

echo.
echo  Server stopped. Restarting in 1 second...
timeout /t 1 >nul
goto start
