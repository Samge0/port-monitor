"""FastAPI 路由与入口。"""
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, monitor
from .models import FeishuSettings, ItemCreate, ItemUpdate
from .notifier import build_test_text, send_text

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    await monitor.start()
    yield
    await monitor.stop()


app = FastAPI(title="端口监控", lifespan=lifespan)


# ---------- 页面 ----------
@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(f"{config.STATIC_DIR}/index.html")


# ---------- 监听项 CRUD ----------
@app.get("/api/items")
async def api_list_items() -> Dict[str, Any]:
    return {"items": db.list_items()}


@app.post("/api/items")
async def api_create_item(payload: ItemCreate) -> Dict[str, Any]:
    item = db.create_item(payload.name, payload.host, payload.port,
                          payload.interval_seconds, payload.enabled,
                          payload.alert_threshold)
    return {"item": item}


@app.patch("/api/items/{item_id}")
async def api_update_item(item_id: int, payload: ItemUpdate) -> Dict[str, Any]:
    if db.get_item(item_id) is None:
        raise HTTPException(404, "监听项不存在")
    item = db.update_item(item_id, payload.provided())
    return {"item": item}


@app.delete("/api/items/{item_id}")
async def api_delete_item(item_id: int) -> Dict[str, Any]:
    if not db.delete_item(item_id):
        raise HTTPException(404, "监听项不存在")
    return {"ok": True}


@app.post("/api/items/{item_id}/toggle")
async def api_toggle_item(item_id: int) -> Dict[str, Any]:
    item = db.get_item(item_id)
    if item is None:
        raise HTTPException(404, "监听项不存在")
    updated = db.update_item(item_id, {"enabled": not item["enabled"]})
    return {"item": updated}


@app.post("/api/items/{item_id}/probe")
async def api_probe_now(item_id: int) -> Dict[str, Any]:
    item = db.get_item(item_id)
    if item is None:
        raise HTTPException(404, "监听项不存在")
    if not item["enabled"]:
        raise HTTPException(400, "监听已暂停，请先恢复")
    await monitor.probe_once(item_id)
    return {"item": db.get_item(item_id)}


@app.get("/api/items/{item_id}/history")
async def api_history(item_id: int, limit: int = 100) -> Dict[str, Any]:
    if db.get_item(item_id) is None:
        raise HTTPException(404, "监听项不存在")
    return {"history": db.list_history(item_id, limit)}


# ---------- 飞书配置 ----------
def _feishu_payload(url: str, secret: str) -> Dict[str, Any]:
    """返回给前端的飞书配置：secret 只给打码形式，原文永不出后端。"""
    return {
        "webhook_url": url,
        "masked_secret": db.mask_secret(secret),
        "has_secret": bool(secret),
    }


@app.get("/api/feishu")
async def api_get_feishu() -> Dict[str, Any]:
    url, secret = db.get_feishu()
    return _feishu_payload(url, secret)


@app.put("/api/feishu")
async def api_set_feishu(payload: FeishuSettings) -> Dict[str, Any]:
    _url, old_secret = db.get_feishu()
    # Secret 语义：留空 = 保留原值；勾选清除 = 清空；填了新值 = 覆盖
    # 打码值（含 ****）也视为未修改，兼容浏览器缓存的旧版前端回填
    if payload.clear_secret:
        new_secret = ""
    elif not payload.webhook_secret or "****" in payload.webhook_secret:
        new_secret = old_secret
    else:
        new_secret = payload.webhook_secret
    db.set_feishu(payload.webhook_url, new_secret)
    url, secret = db.get_feishu()
    return _feishu_payload(url, secret)


@app.post("/api/feishu/test")
async def api_test_feishu() -> Dict[str, Any]:
    url, secret = db.get_feishu()
    if not url:
        raise HTTPException(400, "请先配置 webhook url")
    ok, err = await send_text(url, secret, build_test_text())
    return {"ok": ok, "error": err}


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


def main() -> None:
    import os

    import uvicorn

    uvicorn.run("app.web:app", host="0.0.0.0",
                port=int(os.environ.get("PORT_MONITOR_PORT", "8850")),
                log_level="info")
