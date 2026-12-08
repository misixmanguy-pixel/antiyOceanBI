@echo off
chcp 936 >nul
echo [停止] 正在结束运行中的 serve.py Python 进程...
wmic process where "CommandLine like '%%serve.py%%' and Name='python.exe'" call terminate >nul 2>&1
echo [完成] 已尝试停止本地服务进程。
pause
