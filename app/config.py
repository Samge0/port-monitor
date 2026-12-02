"""应用配置：路径、环境变量与常量。"""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.environ.get("PORT_MONITOR_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "port-monitor.db")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# 飞书机器人环境变量（仅作首次启动的初始值，之后以 WebUI 修改的 SQLite 值为准）
ENV_FEISHU_WEBHOOK_URL = "FEISHU_WEBHOOK_URL"
ENV_FEISHU_WEBHOOK_SECRET = "FEISHU_WEBHOOK_SECRET"

# 探测 TCP 连接超时（秒）
PROBE_TIMEOUT_SECONDS = float(os.environ.get("PORT_MONITOR_PROBE_TIMEOUT", "5"))

# 每个监听项保留的最近探测历史条数
HISTORY_KEEP_PER_ITEM = int(os.environ.get("PORT_MONITOR_HISTORY_KEEP", "300"))

# 监听间隔下限（秒），避免过频探测
MIN_INTERVAL_SECONDS = 5
