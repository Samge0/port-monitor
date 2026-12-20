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
    # 超时退避：若上次错误是超时类型，则本次在基础超时上加大一定量，
    # 避免临界超时的服务（实际耗时略高于基础超时）被反复误判
    backoff = item["timeout_backoff"]
    if prober.is_timeout_error(item["last_error"]):
        backoff = min(backoff + config.TIMEOUT_BACKOFF_STEP_SECONDS,
                      config.PROBE_TIMEOUT_MAX_SECONDS - config.PROBE_TIMEOUT_SECONDS)
    else:
        backoff = 0.0
    timeout = min(config.PROBE_TIMEOUT_SECONDS + backoff,
                  config.PROBE_TIMEOUT_MAX_SECONDS)

    ok, latency_ms, error = await prober.probe_tcp(item["host"], item["port"], timeout)
    prev_status = item["status"]
    fail_count = item["fail_count"]
    down_since: Optional[float] = item["down_since"]

    if ok:
        new_status = "up"
        last_ok_at = time.time()
        last_down_at = item["last_down_at"]
        fail_count = 0
        new_down_since = None
        # 退避收敛：仅当服务恢复到"明显快于基础超时"时才重置退避；
        # 若成功但延迟仍接近/超过基础超时，保持当前退避，避免慢服务
        # 在加码超时成功与基础超时失败之间反复横跳。
        fast_recovery = (latency_ms is not None
                         and latency_ms < config.PROBE_TIMEOUT_SECONDS * 1000 * 0.8)
        new_backoff = 0.0 if fast_recovery else backoff
    else:
        new_status = "down"
        last_ok_at = item["last_ok_at"]
        last_down_at = time.time()
        fail_count = fail_count + 1
        new_down_since = down_since if down_since else last_down_at
        new_backoff = backoff

    # 告警条件：状态从未知/up 翻转为 down，且连续失败达到阈值后才推送。
    # 阈值未达时仅累计 fail_count（此时不算真正 DOWN，恢复也不通知）。
    baseline_down = prev_status == "unknown" and new_status == "down"
    transition_down = prev_status == "up" and new_status == "down"
    is_down_transition = baseline_down or transition_down
    alerting = is_down_transition and fail_count >= item["alert_threshold"]
    transition_up = prev_status == "down" and new_status == "up"
    # 此前是否处于"已告警"状态（用探测前的累计值判断）
    was_alerting = prev_status == "down" and item["fail_count"] >= item["alert_threshold"]

    db.record_probe(
        item_id, ok, latency_ms, error, new_status,
        last_ok_at, last_down_at, new_down_since, fail_count, new_backoff,
    )
    log.debug("probe #%s %s:%s -> %s (%s)", item_id, item["host"], item["port"],
              new_status, error or f"{latency_ms}ms")

    if alerting:
        await _notify_down(item, error, fail_count)
    elif transition_up and was_alerting and item.get("down_since"):
        # 恢复通知：只对已推送过告警的项发，避免阈值内的抖动刷屏
        await _notify_recover(item, time.time() - item["down_since"])


async def _notify_down(item: Dict, error: Optional[str], fail_count: int) -> None:
    url, secret = db.get_feishu()
    if not url:
        log.warning("item #%s DOWN 但未配置飞书 webhook，跳过推送", item["id"])
        return
    text = notifier.build_down_text(item["name"], item["host"], item["port"],
                                    error, fail_count, time.time(),
                                    item.get("alert_threshold", 1))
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
