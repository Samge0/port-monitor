"""TCP 端口探测。"""
import asyncio
import time

DEFAULT_TIMEOUT_SECONDS = 5.0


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
        return False, None, f"连接超时(>{timeout:g}s)"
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
