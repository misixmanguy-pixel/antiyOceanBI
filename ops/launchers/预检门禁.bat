@echo off
chcp 936 >nul
cd /d %~dp0\..\..
echo [门禁] 正在执行 17 项全链路发布前预检...
backend\.venv\Scripts\python.exe ops\preflight.py
pause
