"""Generate Windows GBK + CRLF (.bat) launchers under ops/launchers/ (Handbook 03 §2.9)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHERS_DIR = ROOT / "ops" / "launchers"

SCRIPTS: dict[str, list[str]] = {
    "启动服务.bat": [
        "@echo off",
        "chcp 936 >nul",
        "cd /d %~dp0\\..\\..\\backend",
        "if not exist .venv\\Scripts\\python.exe (",
        "  echo [错误] 未找到 backend\\.venv 虚拟环境，请先创建并安装依赖。",
        "  pause",
        "  exit /b 1",
        ")",
        "if not exist data mkdir data",
        "if not exist .env (",
        "  copy .env.example .env >nul",
        "  echo [提示] 已生成初始 .env，请在生产使用前修改 SECRET_KEY。",
        ")",
        ".venv\\Scripts\\alembic.exe upgrade head",
        ".venv\\Scripts\\python.exe scripts\\seed_demo.py",
        "set PORT=8002",
        "echo [启动] 正在启动 antiyOceanBI (http://127.0.0.1:8002) ...",
        ".venv\\Scripts\\python.exe serve.py",
        "pause",
    ],
    "停止服务.bat": [
        "@echo off",
        "chcp 936 >nul",
        "echo [停止] 正在结束运行中的 serve.py Python 进程...",
        "wmic process where \"CommandLine like '%%serve.py%%' and Name='python.exe'\" call terminate >nul 2>&1",
        "echo [完成] 已尝试停止本地服务进程。",
        "pause",
    ],
    "预检门禁.bat": [
        "@echo off",
        "chcp 936 >nul",
        "cd /d %~dp0\\..\\..",
        "echo [门禁] 正在执行 17 项全链路发布前预检...",
        "backend\\.venv\\Scripts\\python.exe ops\\preflight.py",
        "pause",
    ],
}


def main() -> None:
    LAUNCHERS_DIR.mkdir(parents=True, exist_ok=True)
    for filename, lines in SCRIPTS.items():
        target = LAUNCHERS_DIR / filename
        payload = ("\r\n".join(lines) + "\r\n").encode("gbk")
        target.write_bytes(payload)
        # Verify strict GBK decode and zero bare LF
        raw = target.read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""), f"Bare LF found in {target}"
        raw.decode("gbk")
        print(f"[OK] Generated GBK+CRLF launcher: {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
