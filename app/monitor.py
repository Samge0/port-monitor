"""后台调度器：按各监听项的间隔独立调度 TCP 探测并推送飞书告警。"""
import asyncio
import logging
import time
from typing import Dict, List, Optional

from . import config, db, notifier, prober

log = logging.getLogger("port-monitor")

_task: Optional[asyncio.Task] = None
# item_id -> 该项本轮已调度/完成标记（避免同轮重复触发）
_next_run: Dict[int, float] = {}


async def start() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop(), name="port-monitor-loop")
        log.info("监控调度器已启动")


async def stop() -> None:
    global _task
    if _task and not _task.done():
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    _task = None


async def probe_once(item_id: int) -> None:
    """立即探测单个监听项一次（API“立即检测”按钮复用）。"""
    item = db.get_item(item_id)
    if item is None:
        return
    await _probe_item(item)


async def _loop() -> None:
    log.info("调度循环运行中")
    while True:
        try:
            await _tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("调度 tick 异常")
        await asyncio.sleep(1.0)


async def _tick() -> None:
    now = time.time()
    for item in db.list_items():
        if not item["enabled"]:
            _next_run.pop(item["id"], None)
            continue
        nxt = _next_run.get(item["id"])
        if nxt is None or nxt <= now:
            _next_run[item["id"]] = now + max(item["interval_seconds"], config.MIN_INTERVAL_SECONDS)
            await _probe_item(item)


async def _probe_item(item: Dict) -> None:
    item_id = item["id"]
    ok, latency_ms, error = await prober.probe_tcp(
        item["host"], item["port"], config.PROBE_TIMEOUT_SECONDS
    )
    prev_status = item["status"]
    fail_count = item["fail_count"]
    down_since: Optional[float] = item["down_since"]

    if ok:
        new_status = "up"
        last_ok_at = time.time()
        last_down_at = item["last_down_at"]
        fail_count = 0
        new_down_since = None
    else:
        new_status = "down"
        last_ok_at = item["last_ok_at"]
        last_down_at = time.time()
        fail_count = fail_count + 1
        new_down_since = down_since if down_since else last_down_at

    # 首次探测（unknown）视为基线，只告警“从 up 掉到 down”或基线即 down 的情况
    baseline_down = prev_status == "unknown" and new_status == "down"
    transition_down = prev_status == "up" and new_status == "down"
    transition_up = prev_status == "down" and new_status == "up"

    db.record_probe(
        item_id, ok, latency_ms, error, new_status,
        last_ok_at, last_down_at, new_down_since, fail_count,
    )
    log.debug("probe #%s %s:%s -> %s (%s)", item_id, item["host"], item["port"],
              new_status, error or f"{latency_ms}ms")

    if transition_down or baseline_down:
        await _notify_down(item, error, fail_count)
    elif transition_up and item.get("down_since"):
        await _notify_recover(item, time.time() - item["down_since"])


async def _notify_down(item: Dict, error: Optional[str], fail_count: int) -> None:
    url, secret = db.get_feishu()
    if not url:
        log.warning("item #%s DOWN 但未配置飞书 webhook，跳过推送", item["id"])
        return
    text = notifier.build_down_text(item["name"], item["host"], item["port"],
                                    error, fail_count, time.time())
    sent, err = await notifier.send_text(url, secret, text)
    if sent:
        log.info("item #%s DOWN 告警已推送飞书", item["id"])
    else:
        log.error("item #%s 飞书推送失败: %s", item["id"], err)


async def _notify_recover(item: Dict, down_seconds: float) -> None:
    url, secret = db.get_feishu()
    if not url:
        return
    text = notifier.build_recover_text(item["name"], item["host"], item["port"],
                                       down_seconds, time.time())
    sent, err = await notifier.send_text(url, secret, text)
    if sent:
        log.info("item #%s 恢复通知已推送飞书", item["id"])
    else:
        log.error("item #%s 飞书恢复推送失败: %s", item["id"], err)
