@echo off
chcp 936 >nul
cd /d %~dp0\..\..\backend
if not exist .venv\Scripts\python.exe (
  echo [错误] 未找到 backend\.venv 虚拟环境，请先创建并安装依赖。
  pause
  exit /b 1
)
if not exist data mkdir data
if not exist .env (
  copy .env.example .env >nul
  echo [提示] 已生成初始 .env，请在生产使用前修改 SECRET_KEY。
)
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\python.exe scripts\seed_demo.py
set PORT=8002
echo [启动] 正在启动 antiyOceanBI (http://127.0.0.1:8002) ...
.venv\Scripts\python.exe serve.py
pause
