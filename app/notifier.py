"""飞书自定义机器人 webhook 推送（支持加签）。"""
import base64
import hashlib
import hmac
import time
from typing import Optional, Tuple

import httpx

_TIMEOUT = 10.0


def gen_sign(secret: str, timestamp: int) -> str:
    """飞书官方加签算法：HMAC-SHA256(key=f"{ts}\\n{secret}", msg=b"") 后 base64。"""
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


async def send_text(webhook_url: str, secret: str, text: str) -> Tuple[bool, Optional[str]]:
    """发送文本消息，返回 (是否成功, 错误信息)。webhook_url 为空时跳过。"""
    if not webhook_url:
        return False, "未配置 webhook url"
    payload = {"msg_type": "text", "content": {"text": text}}
    if secret:
        ts = int(time.time())
        payload["timestamp"] = str(ts)
        payload["sign"] = gen_sign(secret, ts)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(webhook_url, json=payload)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code}: {resp.text[:200]}"
    try:
        data = resp.json()
    except Exception:
        return False, f"非 JSON 响应: {resp.text[:200]}"
    # 兼容新版 {"code":0} 与旧版 {"StatusCode":0}
    code = data.get("code", data.get("StatusCode", 0))
    if code not in (0, "0", 200):
        return False, f"飞书返回错误: {data}"
    return True, None


def _fmt_ts(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h}时")
    if h or m:
        parts.append(f"{m}分")
    parts.append(f"{s}秒")
    return "".join(parts)


def build_down_text(name: str, host: str, port: int, error: Optional[str],
                    fail_count: int, ts: float, threshold: int = 1) -> str:
    lines = ["🔴 端口不可达告警", f"别名: {name}", f"目标: {host}:{port}"]
    if error:
        lines.append(f"错误: {error}")
    lines.append(f"连续失败: {fail_count} 次 (阈值 {threshold})")
    lines.append(f"时间: {_fmt_ts(ts)}")
    return "\n".join(lines)


def build_recover_text(name: str, host: str, port: int,
                       down_seconds: Optional[float], ts: float,
                       recovered_without_alert: bool = False) -> str:
    lines = ["🟢 端口恢复通知", f"别名: {name}", f"目标: {host}:{port}"]
    if recovered_without_alert:
        lines.append("说明: 此前抖动未达到告警阈值，未发送过告警")
    elif down_seconds:
        lines.append(f"中断时长: {_fmt_duration(down_seconds)}")
    lines.append(f"时间: {_fmt_ts(ts)}")
    return "\n".join(lines)


def build_test_text() -> str:
    return "✅ 端口监控测试消息\nwebhook 配置有效。\n时间: " + _fmt_ts(time.time())
