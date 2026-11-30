"""打包干净的本地可分发软件包（dist/luwen-agentic-resume-v1.0.zip）。"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
DIST = ROOT / "dist"
ZIP_PATH = DIST / "luwen-agentic-resume-v1.0.zip"
PREFIX = "luwen-agentic-resume"

SKIP_DIRS = {"__pycache__", ".git", "shots", ".pytest_cache"}
SKIP_FILES = {"app.sqlite", "build-draft.json", "build-draft.json.tmp", "run_server_twin.cmd", "restart_twin.sh"}

ENV_EXAMPLE = """# 复制为 .env 并填入你的模型 API Key（兼容所有 OpenAI 协议端点）
LLM_API_KEY=your_api_key_here
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
HOST=127.0.0.1
PORT=8790
"""

QUICK_START_CMD = r"""@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 首次运行：正在创建 Python 虚拟环境并安装依赖...
  py -3.12 -m venv .venv || python -m venv .venv
  .venv\Scripts\python.exe -m pip install --upgrade pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  echo [2/3] 正在安装 Playwright Chromium（用于导出标准 A4 PDF）...
  .venv\Scripts\python.exe -m playwright install chromium
)

if exist ".env" (
  for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
    if not "%%a"=="" if not "%%a:~0,1%"=="#" set "%%a=%%b"
  )
)

if "%LLM_API_KEY%"=="" (
  echo [提示] 未检测到 LLM_API_KEY（可复制 .env.example 为 .env 填入密钥；未配置仍可编辑简历、使用实时规则辅导与导出 PDF）
)
if "%LLM_BASE_URL%"=="" set "LLM_BASE_URL=https://api.deepseek.com"
if "%LLM_MODEL%"=="" set "LLM_MODEL=deepseek-chat"
if "%HOST%"=="" set "HOST=127.0.0.1"
if "%PORT%"=="" set "PORT=8790"

echo.
echo   履问 · Agentic Resume 已启动
echo   简历工作台（新建/编辑/优化）：http://%HOST%:%PORT%/studio
echo   示例发布页（HR 视角）：       http://%HOST%:%PORT%/a/lin-yizhou
echo.
start "" "http://%HOST%:%PORT%/studio"
.venv\Scripts\python.exe -m uvicorn server.main:app --host %HOST% --port %PORT%
endlocal
"""


def main() -> None:
    DIST.mkdir(exist_ok=True)
    count = 0
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_dir in ("server", "web", "skills", "data/agents/lin-yizhou"):
            base = APP / rel_dir
            for p in sorted(base.rglob("*")):
                if not p.is_file():
                    continue
                if any(part in SKIP_DIRS for part in p.parts) or p.name in SKIP_FILES or p.suffix == ".pyc":
                    continue
                zf.write(p, f"{PREFIX}/{p.relative_to(APP).as_posix()}")
                count += 1
        for fname in ("requirements.txt", "README.md", "run_server.cmd"):
            p = APP / fname
            if p.exists():
                zf.write(p, f"{PREFIX}/{fname}")
                count += 1
        if (ROOT / "PRODUCT.md").exists():
            zf.write(ROOT / "PRODUCT.md", f"{PREFIX}/PRODUCT.md")
            count += 1
        zf.writestr(f"{PREFIX}/.env.example", ENV_EXAMPLE)
        zf.writestr(f"{PREFIX}/一键安装并启动.cmd", QUICK_START_CMD.replace("\n", "\r\n"))
        count += 2

    # 校验压缩包完整性并确认不含敏感/脏文件
    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        bad = zf.testzip()
        assert bad is None, f"Corrupted zip entry: {bad}"
        names = zf.namelist()
        assert not any("sqlite" in n or "build-draft" in n or "twin" in n or "__pycache__" in n for n in names)

    print(f"PACKAGED_OK: {ZIP_PATH} | files={count} | size={ZIP_PATH.stat().st_size} bytes")


if __name__ == "__main__":
    main()
