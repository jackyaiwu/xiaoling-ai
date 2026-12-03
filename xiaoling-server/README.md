# XiaoLing Server (小灵智能硬件全双工语音网关后端)

`xiaoling-server` 是 [`XiaoLing`](../README.md) 智能硬件全栈系统的核心语音与物联网网关后端，直接服务于 [`xiaoling-esp32`](../xiaoling-esp32) 实体硬件与 [`xiaoling-admin`](../xiaoling-admin) 管理控制台（含 Web 仿真演练场）。

---

## 🛠️ 技术栈选型

- **Web 与异步运行时**: Python 3.10+ + FastAPI + Uvicorn + AsyncPG
- **数据存储与权限治理**: PostgreSQL 15+（独立 Schema `xiaoling`，UUIDv7 主键体系，共 20 张核心表）+ Casbin RBAC + JWT / Microsoft Entra ID SSO
- **实时音频与离线模型**: 16kHz / 60ms Opus 编解码 + Silero VAD + FunASR (`SenseVoiceSmall`) + MeloTTS（可选本地离线合成）
- **云端多模态与协议生态**: OpenAI / DeepSeek / 通义千问 / 火山引擎 / Azure Speech / Realtime S2S + 云端与设备端双 MCP 编排 + 内嵌 `amqtt` Broker（端口 `2883`）

---

## 📂 目录结构

```text
xiaoling-server/
├── main.py                     # Uvicorn 服务启动入口 (默认端口 8010)
├── Dockerfile                  # 生产级 Python 3.10 离线运行镜像构建定义
├── pyproject.toml              # uv 项目依赖与 pytest 配置
├── config/
│   ├── config.yaml             # 全量非机密公共基线配置 (支持 config.{APP_ENV}.yaml 增量合并)
│   └── secrets.env.example     # 敏感环境变量配置模板 (复制为 secrets.local.env 使用)
├── db/
│   ├── full/                   # 全量建库脚本 (full_01_DDL.sql + full_02_Seed_local.sql)
│   └── README.md               # 数据库初始化说明
├── src/
│   ├── app.py                  # FastAPI 应用工厂与路由挂载
│   ├── config/                 # Pydantic 强类型配置校验与统一日志系统
│   ├── core/                   # 数据库连接池、AI 模型适配器、HMAC/JWT 安全鉴权与生命周期容器
│   └── features/
│       ├── device/             # 硬件侧核心域 (/dev/ws 全双工会话、/dev/ota、/dev/vision、/dev/notify、MQTT)
│       ├── admin/              # 管理控制台接口 (/adm/* 设备、模型、智能体、RBAC 角色与系统字典)
│       └── user/               # 身份认证与个人中心 (/pbl/auth/*、/usr/*)
└── tests/                      # 分层自动化测试套件 (unit / api / integration / scenario / security)
```

---

## 📡 对外路由前缀矩阵

| 路由 / 端口前缀 | 面向调用方 | 鉴权机制 | 核心职责 |
| :--- | :--- | :--- | :--- |
| `/dev/*` | ESP32 固件 / Web 演练场 | `Client-Id` 白名单 + 设备 HMAC Token / `X-API-Key` | `/dev/ws` 全双工语音通道、`/dev/ota` 探测与 6 位码激活、`/dev/vision` 视觉分析、`/dev/notify` 主动语音推送 |
| `/pbl/*` | 公开 / 登录前客户端 | 免鉴权（含限流保护） | `/pbl/health` 健康检查、`/pbl/auth/*` 密码与 SSO 登录、`/pbl/notify/{filename}` 通知音频拉流 |
| `/usr/*` | 已登录用户 | Bearer JWT | 当前登录账号资料、密码修改与会话状态 |
| `/adm/*` | 管理控制台 (`xiaoling-admin`) | Bearer JWT + Casbin RBAC | 设备雷达与绑定管理、AI 服务商与多槽位智能体配置、系统参数、字典与角色权限治理 |
| `TCP 2883` | ESP32 硬件 MQTT 客户端 | 设备凭证校验 | 内嵌 MQTT Broker，向 `devices/p2p/{mac}` 推送主动播报与紧急插播信令 |

---

## 🚀 本地启动与测试

> 完整的数据库建库、本地离线模型权重放置（`storage/models/`）、局域网真机 `endpoints.websocket_url` 配置及 Docker 一键编排说明，请参阅 **[《XiaoLing 全栈部署与配置指南》](../docs/SETUP_AND_CONFIGURATION_GUIDE.md)**。

```bash
# 1. 初始化 PostgreSQL 数据库 (详见 db/README.md)
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f db/full/full_01_DDL.sql
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f db/full/full_02_Seed_local.sql

# 2. 配置本地敏感机密并安装依赖
cp config/secrets.env.example config/secrets.local.env   # 编辑填入数据库密码及 >=32 位密钥
uv sync

# 3. 启动网关服务 (默认 HTTP/WS 8010 + MQTT 2883)
uv run python main.py

# 4. 运行自动化测试 (默认排除带 @pytest.mark.live 的外部真实云 API 联调测试)
uv run pytest
```
