@echo off
setlocal
pushd "%~dp0.."
if errorlevel 1 exit /b 1
python -B -X utf8 -c "from urllib.request import urlopen;import json;assert 'upstream_port' in json.load(urlopen('http://127.0.0.1:8786/api/demo/status',timeout=2))" >nul 2>&1
if not errorlevel 1 (
    start "" "http://127.0.0.1:8786/"
) else (
    python -B -X utf8 server\scripts\serve_demo.py --open
    if errorlevel 1 pause
)
popd
endlocal
