@echo off
REM ============================================================
REM  TT AutoManga launcher
REM  Keep this file pure ASCII. Non-ASCII bytes in a .bat can be
REM  mis-parsed by cmd.exe (multi-byte lead bytes swallow the
REM  following ASCII chars), which breaks labels such as :try_py.
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=5180"
set "BASE=http://127.0.0.1:%PORT%"

echo ========================================
echo   TT AutoManga
echo ========================================
echo.

REM ------------------------------------------------------------
REM 1) Already running? Open the UI instead of fighting for port.
REM ------------------------------------------------------------
powershell -NoProfile -Command "try{$r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 '%BASE%/api/health';if($r.StatusCode -eq 200){exit 0}}catch{};exit 1" >nul 2>&1
if not errorlevel 1 (
    echo [i] Server already running, opening UI...
    start "" "%BASE%"
    goto :end
)

REM ------------------------------------------------------------
REM 2) Find an interpreter that really has fastapi + uvicorn.
REM    Do NOT rely on bare "python": the 0-byte App Execution
REM    Alias in WindowsApps shadows the real install and drops
REM    you on an interpreter without the dependencies.
REM ------------------------------------------------------------
set "PY="
call :try_py "py" "-3.10"
call :try_py "py" "-3.12"
call :try_py "py" "-3"
call :try_py "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try_py "python"
call :try_py "python3"

if not defined PY goto :no_python

echo [i] interpreter: !PY!
echo [i] address    : %BASE%
echo [i] storyboard+pages work without SwarmUI; for image generation
echo     also run: start-swarmui.bat
echo.

REM ------------------------------------------------------------
REM 3) Port taken by something else (health check failed above).
REM ------------------------------------------------------------
netstat -ano | findstr ":%PORT% " | findstr "LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [x] Port %PORT% is occupied, but it is not this service:
    netstat -ano ^| findstr ":%PORT% " ^| findstr "LISTENING"
    echo.
    echo     Stop that process, or start on another port:
    echo         run.bat 5181
    echo.
    pause
    goto :end
)

!PY! -m backend.main %PORT%
set "RC=!errorlevel!"

echo.
if not "!RC!"=="0" (
    echo [x] Service exited with code !RC!
    pause
) else (
    echo [i] Service stopped.
)
goto :end


:try_py
if defined PY exit /b 0
"%~1" %~2 -c "import fastapi,uvicorn" >nul 2>&1
if errorlevel 1 exit /b 0
set PY="%~1" %~2
exit /b 0

:no_python
echo [x] No usable Python found (need 3.10+ with fastapi and uvicorn).
echo.
echo     The "python" on PATH is the WindowsApps alias stub, which
echo     points at an interpreter without these packages. Fix any one:
echo.
echo      1. Settings -^> Apps -^> Advanced app settings -^>
echo         App execution aliases: turn OFF python.exe and python3.exe
echo      2. Move the Python310 folder ahead of WindowsApps in PATH
echo      3. Launch with the absolute path:
echo         "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" -m backend.main %PORT%
echo.
pause

:end
endlocal
