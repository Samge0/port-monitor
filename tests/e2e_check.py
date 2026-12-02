"""端到端验证脚本：建监听项 → 等探测 → 查状态与飞书推送结果。"""
import json
import sys
import time

import httpx

BASE = "http://localhost:8850"


def main():
    c = httpx.Client(timeout=10)
    # 清掉旧验证项
    for it in c.get(f"{BASE}/api/items").json()["items"]:
        if it["name"].startswith("验证-"):
            c.delete(f"{BASE}/api/items/{it['id']}")
    # 1) down 目标：127.0.0.1:1 必失败 → 应触发真实飞书推送
    r1 = c.post(f"{BASE}/api/items", json={
        "name": "验证-失败项", "host": "127.0.0.1", "port": 1, "interval_seconds": 5})
    print("create down:", r1.status_code, r1.json()["item"]["id"])
    # 2) up 目标：容器自身 8850
    r2 = c.post(f"{BASE}/api/items", json={
        "name": "验证-成功项", "host": "127.0.0.1", "port": 8850, "interval_seconds": 10})
    print("create up:", r2.status_code, r2.json()["item"]["id"])

    time.sleep(15)
    items = c.get(f"{BASE}/api/items").json()["items"]
    for it in items:
        print(f"  #{it['id']} {it['name']} -> {it['status']} "
              f"fail={it['fail_count']} lat={it['last_latency_ms']} err={it['last_error']}")

    # 3) 编辑 + 暂停/恢复 + 立即检测 各走一遍
    down_id = next(i["id"] for i in items if i["name"] == "验证-失败项")
    up_id = next(i["id"] for i in items if i["name"] == "验证-成功项")
    print("edit:", c.patch(f"{BASE}/api/items/{up_id}",
                           json={"name": "验证-改名", "interval_seconds": 20}).status_code)
    print("pause:", c.post(f"{BASE}/api/items/{up_id}/toggle").json()["item"]["enabled"])
    print("resume:", c.post(f"{BASE}/api/items/{up_id}/toggle").json()["item"]["enabled"])
    print("probe-now:", c.post(f"{BASE}/api/items/{up_id}/probe").json()["item"]["status"])
    # 4) 飞书动态配置读写
    fs = c.get(f"{BASE}/api/feishu").json()
    print("feishu url head:", fs["webhook_url"][:60], "has_secret:", fs["has_secret"])
    # 5) 飞书测试消息（真实推送）
    t = c.post(f"{BASE}/api/feishu/test").json()
    print("feishu test:", t)
    # 6) 历史接口
    h = c.get(f"{BASE}/api/items/{down_id}/history").json()["history"]
    print("history rows:", len(h))
    # 收尾：删验证项
    for iid in (down_id, up_id):
        print("delete:", c.delete(f"{BASE}/api/items/{iid}").json())


if __name__ == "__main__":
    main()
