"""单元测试：探测、加签、状态机转移与 CRUD。运行于项目根目录：python -m pytest tests/ -q"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 独立临时库，避免污染真实数据
_tmpdir = tempfile.mkdtemp(prefix="port-monitor-test-")
os.environ["PORT_MONITOR_DATA_DIR"] = _tmpdir

from app import config, db, monitor, notifier, prober  # noqa: E402


def setup_module(_):
    config.DATA_DIR = _tmpdir
    config.DB_PATH = os.path.join(_tmpdir, "port-monitor.db")
    db.init()


# ---------- prober ----------
def test_probe_open_port():
    """本机回环上起一个真实 TCP listener 验证探测成功路径。"""
    async def run():
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ok, latency, err = await prober.probe_tcp("127.0.0.1", port, timeout=2)
        server.close()
        await server.wait_closed()
        return ok, latency, err

    ok, latency, err = asyncio.run(run())
    assert ok is True
    assert latency is not None and latency >= 0
    assert err is None


def test_probe_closed_port():
    ok, latency, err = asyncio.run(
        prober.probe_tcp("127.0.0.1", 1, timeout=1)  # 端口1基本必拒绝
    )
    assert ok is False and latency is None and err


# ---------- notifier ----------
def test_sign_format():
    import base64
    sig = notifier.gen_sign("secret", 1700000000)
    assert isinstance(sig, str) and base64.b64decode(sig)


def test_build_down_text():
    text = notifier.build_down_text("db", "1.2.3.4", 3306, "超时", 3, 1700000000)
    assert "db" in text and "1.2.3.4:3306" in text and "3 次" in text


# ---------- db / 状态机 ----------
def _mkitem(**kw):
    return db.create_item(
        kw.get("name", "t"), kw.get("host", "127.0.0.1"),
        kw.get("port", 80), kw.get("interval", 30), kw.get("enabled", True),
    )


def test_crud_roundtrip():
    item = _mkitem(name="crud")
    assert item["status"] == "unknown" and item["enabled"] is True
    upd = db.update_item(item["id"], {"name": "crud2", "port": 81, "enabled": False})
    assert upd["name"] == "crud2" and upd["port"] == 81 and upd["enabled"] is False
    assert db.delete_item(item["id"]) is True
    assert db.get_item(item["id"]) is None


def test_probe_state_machine_down_then_up():
    """down→告警路径（推送到空 webhook 应安全跳过），up→恢复。"""
    db.set_feishu("", "")  # 空 webhook：通知静默跳过，不抛异常
    item = _mkitem(name="sm", port=1)  # 端口1探测必失败

    # 第一次探测失败：unknown -> down
    asyncio.run(monitor.probe_once(item["id"]))
    it = db.get_item(item["id"])
    assert it["status"] == "down" and it["fail_count"] == 1
    assert it["down_since"] is not None

    # 连续失败累计
    asyncio.run(monitor.probe_once(item["id"]))
    assert db.get_item(item["id"])["fail_count"] == 2

    # 换成真实可连通端口：down -> up，恢复路径（server 与探测须在同一 loop 内）
    async def _run_up_scenario(item_id):
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            # 经两次失败探测 item 已是 down 状态，仅换端口触发恢复路径
            db.update_item(item_id, {"port": port})
            await monitor.probe_once(item_id)
            return db.get_item(item_id)
        finally:
            server.close()
            await server.wait_closed()

    it = asyncio.run(_run_up_scenario(item["id"]))
    assert it["status"] == "up" and it["fail_count"] == 0 and it["down_since"] is None
    db.delete_item(item["id"])


def test_feishu_settings_roundtrip():
    db.set_feishu("https://example.com/hook", "sec")
    assert db.get_feishu() == ("https://example.com/hook", "sec")
    db.set_feishu("", "")


def test_mask_secret():
    assert db.mask_secret("") == ""
    assert db.mask_secret("short1") == "****"        # ≤8 字符整体遮蔽
    assert db.mask_secret("YourSecretYourSecret") == "5k****3f"  # 前2+****+后2
    # 打码结果不应包含原文中段
    assert "ICrmPoS" not in db.mask_secret("YourSecretYourSecret")
