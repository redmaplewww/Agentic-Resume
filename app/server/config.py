"""履问 · 运行配置。路径与环境变量集中在这里，其它模块只读取。"""

from __future__ import annotations

import os
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent
APP_DIR = SERVER_DIR.parent
WEB_DIR = APP_DIR / "web"
DATA_DIR = Path(os.environ.get("LUWEN_DATA_DIR", str(APP_DIR / "data")))
AGENTS_DIR = DATA_DIR / "agents"
DB_PATH = DATA_DIR / "app.sqlite"

# 模型：任何 OpenAI 兼容端点。凭据只从环境变量来，不落盘。
LLM_API_KEY = os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or ""
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com")
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat")

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8790"))
# 生成分享链接时用的对外地址；留空则按请求的 Host 拼。
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
# 非本机访问主人模式时必须带的口令；留空表示只允许本机。
STUDIO_TOKEN = os.environ.get("STUDIO_TOKEN", "")

# 对话限制
MAX_TOOL_ROUNDS = int(os.environ.get("MAX_TOOL_ROUNDS", "4"))
HISTORY_TURNS = int(os.environ.get("HISTORY_TURNS", "6"))
PRE_RETRIEVE_K = int(os.environ.get("PRE_RETRIEVE_K", "6"))
SESSION_MAX_MESSAGES = int(os.environ.get("SESSION_MAX_MESSAGES", "60"))
IP_HOURLY_LIMIT = int(os.environ.get("IP_HOURLY_LIMIT", "120"))
QUESTION_MAX_CHARS = 2500
