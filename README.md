# 端口监控（port-monitor）

IP:PORT TCP 可达性监控子项目：WebUI 管理监听项，探测失败时通过飞书自定义机器人推送告警，恢复时推送恢复通知。

## 功能

- 新增监听：别名 / IP（或域名）/ 端口 / 监听间隔（秒，最小 5s）
- 每个监听项独立调度，支持编辑、暂停/恢复、删除、立即检测
- 状态实时展示：正常 / 异常 / 已暂停 / 待检测，附延迟与连续失败次数
- 飞书机器人 webhook URL 与加签 secret 可在 WebUI 中动态修改，持久化到 SQLite
- 探测历史保留最近 300 条/项（`PORT_MONITOR_HISTORY_KEEP` 可调）

## 告警逻辑

- 探测失败先累计连续失败次数，达到「告警阈值」（默认 3 次，新增/编辑监听时可按项设置）才推送 🔴 告警（含错误信息、连续失败次数/阈值）
- 已告警的项从 DOWN 恢复 → 推送 🟢 恢复通知（含中断时长）；未达阈值的抖动恢复默认静默，避免刷屏
- 超时退避：上次探测是超时类失败时，本次重试自动加大超时（默认每次 +2s，上限 15s），减少临界超时接口的误报；服务恢复且延迟明显低于基础超时后退避自动归零
- 状态无变化时不重复推送

## 运行（Docker Compose）

```bash
cd port-monitor
docker compose up -d --build
```

访问 http://localhost:18850

首次启动的飞书配置来自 docker-compose.yml 中的环境变量；之后以 WebUI「飞书配置」弹窗中保存的 SQLite 值为准（重启容器不丢失，数据在 `./data/`）。

## API 速查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/items` | 列表 / 新增 |
| PATCH/DELETE | `/api/items/{id}` | 编辑 / 删除 |
| POST | `/api/items/{id}/toggle` | 暂停/恢复 |
| POST | `/api/items/{id}/probe` | 立即检测 |
| GET | `/api/items/{id}/history` | 探测历史 |
| GET/PUT | `/api/feishu` | 读/改飞书配置 |
| POST | `/api/feishu/test` | 发送测试消息 |

## 结构

```
port-monitor/
├── app/
│   ├── config.py    # 路径与常量
│   ├── models.py    # Pydantic 请求模型
│   ├── db.py        # SQLite 持久层
│   ├── prober.py    # TCP 探测
│   ├── notifier.py  # 飞书 webhook（加签）
│   ├── monitor.py   # 后台调度 + 告警状态机
│   └── web.py       # FastAPI 路由与入口
├── static/          # 前端（原生 HTML/CSS/JS，无构建）
├── tests/           # pytest
├── Dockerfile
└── docker-compose.yml
```

## 相关截图
<img width="1151" height="445" alt="image" src="https://github.com/user-attachments/assets/f4c15dd1-648e-4319-919f-3cd2cf742abe" />
<img width="1150" height="697" alt="image" src="https://github.com/user-attachments/assets/600cce33-2158-4896-83d4-016212ce5b4e" />
<img width="1143" height="651" alt="image" src="https://github.com/user-attachments/assets/d003ed5d-7fba-4933-8456-8be516626dfa" />


