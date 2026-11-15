@echo off
REM ============================================================
REM  SwarmUI launcher (port 7801, ComfyUI backend 7821)
REM  Keep this file pure ASCII -- non-ASCII bytes break cmd parsing.
REM
REM  Why the proxy cleanup below matters:
REM  SwarmUI talks to its own ComfyUI backend over HTTP. If
REM  HTTP_PROXY is set in the environment, those loopback requests
REM  get routed through the proxy and the backend never connects.
REM ============================================================
setlocal
cd /d "D:\AI\SwarmUI\SwarmUI"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "http_proxy="
set "https_proxy="
set "ALL_PROXY="
set "all_proxy="
set "NO_PROXY=127.0.0.1,localhost"
set "no_proxy=127.0.0.1,localhost"

set "ASPNETCORE_ENVIRONMENT=Production"
set "ASPNETCORE_URLS=http://*:7801"
set "DOTNET_CLI_UI_LANGUAGE=en"

echo ========================================
echo   SwarmUI  -^>  http://127.0.0.1:7801
echo   (ComfyUI backend is started by SwarmUI)
echo ========================================
echo.
echo Close this window to stop the server.
echo.

"src\bin\live_release\SwarmUI.exe"

echo.
echo SwarmUI exited with code %errorlevel%
pause
