@echo off
cd /d "%~dp0"
echo Dang khoi dong ESP32-S3 Web Dashboard tai http://127.0.0.1:8000 ...
start "" "http://127.0.0.1:8000"
python -m uvicorn main:app --host 0.0.0.0 --port 8000
pause
