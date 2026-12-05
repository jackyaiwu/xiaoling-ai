# XiaoLing (AI小灵) 自建全栈快速启动指南

**[简体中文](./QUICKSTART_SELF_HOSTING.md)** | **[English](./QUICKSTART_SELF_HOSTING_EN.md)** &nbsp;·&nbsp; ⬅️ **[返回项目主页 README](../README.md)**

> 📖 如需了解完整的 PostgreSQL 密码加固、环境变量机密注入、本地离线模型权重放置、前端 HTTPS 安全上下文、Microsoft Entra ID SSO 及 ESP32 切换自建后端配置，请参阅 **[《全栈部署与配置指南（中文）》](./SETUP_AND_CONFIGURATION_GUIDE.md)**。

---

## 0. 克隆代码仓库（GitHub / Gitee 双源同步）

海外及全球网络推荐从 GitHub 克隆；国内开发者可直接从 Gitee 镜像免代理高速拉取：

```bash
# 方式 A：从 GitHub 克隆 (Global)
git clone https://github.com/jackyaiwu/xiaoling-ai.git

# 方式 B：从 Gitee 克隆 (国内高速镜像，实时同步)
git clone https://gitee.com/jackyaiwu/xiaoling-ai.git

cd xiaoling-ai
```

---

## 方式一：Docker Compose 一键全栈启动（推荐）

自动拉起 `PostgreSQL 16`（首次启动自动建表并写入基础种子数据）、`xiaoling-server` 与 `xiaoling-admin`：

```bash
cp .env.example .env          # 按需修改密钥；接入实体 ESP32 时将 localhost 改为宿主机局域网 IP
docker compose up -d --build
```

启动后访问 `http://localhost:8019`（初始管理员示例账号：`admin@example.com` / 密码：`123456`，首次登录后请立即修改密码）。

---

## 方式二：本地源码分别启动

### 1. 初始化数据库与启动语音网关 (`xiaoling-server`)

```bash
# 1) 初始化 PostgreSQL 15+ 数据库 (假设已创建用户 xiaoling 与数据库 xiaoling)
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f xiaoling-server/db/full/full_01_DDL.sql
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f xiaoling-server/db/full/full_02_Seed_local.sql

# 2) 配置本地机密并启动语音网关 (默认端口 8010 + 内嵌 MQTT 2883)
cd xiaoling-server
cp config/secrets.env.example config/secrets.local.env   # 编辑填入数据库密码及 >=32 位密钥
uv sync
uv run python main.py
```

### 2. 启动硬件管理台与仿真演练场 (`xiaoling-admin`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

### 3. 编译与烧录 ESP32 硬件固件 (`xiaoling-esp32`)

```bash
cd xiaoling-esp32
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3 --zip
```

> 硬件端默认支持开箱体验模式，如需切换连接自建开源后端（热点配网修改、板级 `config.json` 固化或 `menuconfig` 配置）及局域网 `endpoints.websocket_url` 避坑说明，详见 **[全栈部署与配置指南 - 第 6 节](./SETUP_AND_CONFIGURATION_GUIDE.md#6-esp32-硬件固件编译配网与切换自建后端-xiaoling-esp32)**。
