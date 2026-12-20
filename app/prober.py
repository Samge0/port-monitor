"""TCP 端口探测。"""
import asyncio
import time
from typing import Optional

DEFAULT_TIMEOUT_SECONDS = 5.0

# 超时错误文案前缀（monitor 依据它判断是否对重试加大超时）
TIMEOUT_ERROR_PREFIX = "连接超时"


def is_timeout_error(error: Optional[str]) -> bool:
    """判断一条探测错误是否为超时类型。"""
    return bool(error) and error.startswith(TIMEOUT_ERROR_PREFIX)


async def probe_tcp(host: str, port: int, timeout: float = DEFAULT_TIMEOUT_SECONDS):
    """探测 host:port 的 TCP 可达性。

    返回 (ok, latency_ms, error)：成功时 latency_ms 为连接耗时，error 为 None。
    """
    start = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
    except asyncio.TimeoutError:
        return False, None, f"{TIMEOUT_ERROR_PREFIX}(>{timeout:g}s)"
    except Exception as exc:  # 拒绝连接 / DNS 解析失败等
        return False, None, _short_error(exc)
    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:
        pass
    return True, latency_ms, None


def _short_error(exc: Exception) -> str:
    text = str(exc).strip()
    if not text:
        text = type(exc).__name__
    return text[:120]
