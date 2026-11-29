@echo off
echo Dang mo link Online (HTTPS) cho Web Dashboard tai cong 8000...
echo Hay dam bao ban da chay start_dashboard.bat truoc!
echo.
ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R 80:127.0.0.1:8000 nokey@localhost.run
pause
