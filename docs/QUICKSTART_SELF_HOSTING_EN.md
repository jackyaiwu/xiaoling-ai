# XiaoLing (AI小灵) Self-Hosting Quickstart Guide

**[简体中文](./QUICKSTART_SELF_HOSTING.md)** | **[English](./QUICKSTART_SELF_HOSTING_EN.md)** &nbsp;·&nbsp; ⬅️ **[Back to Project README](../README_EN.md)**

> 📖 For full PostgreSQL password hardening, secret injection, offline model weights (`storage/models/`), browser HTTPS Secure Context, Microsoft Entra ID SSO, and ESP32 self-hosted backend switching, see the **[Full-Stack Setup & Configuration Guide (English)](./SETUP_AND_CONFIGURATION_GUIDE_EN.md)**.

---

## 0. Clone the Repository (GitHub / Gitee)

```bash
# Option A: Clone from GitHub (Global)
git clone https://github.com/jackyaiwu/xiaoling-ai.git

# Option B: Clone from Gitee (China high-speed mirror)
git clone https://gitee.com/jackyaiwu/xiaoling-ai.git

cd xiaoling-ai
```

---

## Option 1: One-Command Docker Compose Stack (Recommended)

Automatically starts `PostgreSQL 16` (initializing schema and baseline seed data on first boot), `xiaoling-server`, and `xiaoling-admin`:

```bash
cp .env.example .env          # Update secrets; replace localhost with LAN IP when connecting physical ESP32 boards
docker compose up -d --build
```

Open `http://localhost:8019` once running (default demo admin account: `admin@example.com` / `123456` — change it immediately after first login).

---

## Option 2: Run Subsystems Manually from Source

### 1. Initialize PostgreSQL & Start Voice Gateway (`xiaoling-server`)

```bash
# 1) Initialize PostgreSQL 15+ schema and baseline seed data (assuming user 'xiaoling' and database 'xiaoling' exist)
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f xiaoling-server/db/full/full_01_DDL.sql
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling -f xiaoling-server/db/full/full_02_Seed_local.sql

# 2) Configure local secrets and start the voice gateway (HTTP/WS :8010 + MQTT :2883)
cd xiaoling-server
cp config/secrets.env.example config/secrets.local.env   # Fill in DB password and >=32-char secrets
uv sync
uv run python main.py
```

### 2. Start Hardware Admin Console & Web Simulator (`xiaoling-admin`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

### 3. Build & Flash ESP32 Firmware (`xiaoling-esp32`)

```bash
cd xiaoling-esp32
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3 --zip
```

> By default, the firmware supports an out-of-the-box cloud demo gateway. To point your ESP32 board to your self-hosted backend (via captive Wi-Fi portal, board `config.json`, or `idf.py menuconfig`) and avoid `localhost` WebSocket pitfalls, see **[Section 6 of the Setup & Configuration Guide](./SETUP_AND_CONFIGURATION_GUIDE_EN.md#6-esp32-firmware-build-wi-fi-provisioning--self-hosted-backend-switching-xiaoling-esp32)**.
