# XiaoLing Full-Stack Setup & Configuration Guide

**[简体中文](./SETUP_AND_CONFIGURATION_GUIDE.md)** | **English** &nbsp;·&nbsp; 📦 **Repositories**: [GitHub](https://github.com/jackyaiwu/xiaoling-ai) | [Gitee (China Mirror)](https://gitee.com/jackyaiwu/xiaoling-ai) &nbsp;·&nbsp; 🏠 [Back to Root README](../README_EN.md)

This guide walks community developers and self-hosting teams through setting up **XiaoLing (AI小灵)** end-to-end across all three subsystems: `xiaoling-server` (full-duplex voice gateway), `xiaoling-admin` (hardware admin console & Web Playground simulator), and `xiaoling-esp32` (embedded ESP32 firmware), covering database initialization, secret injection, offline speech models, optional Microsoft Entra ID SSO, and physical board pairing.

---

## 1. Prerequisites

> **One-Command Docker Compose Shortcut**: After cloning the repository (`git clone https://github.com/jackyaiwu/xiaoling-ai.git` or China mirror `git clone https://gitee.com/jackyaiwu/xiaoling-ai.git`), if you want to skip installing Python, Node.js, and PostgreSQL locally, simply run `cp .env.example .env && docker compose up -d --build` in the repo root (see [`docker-compose.yml`](../docker-compose.yml) and [`.env.example`](../.env.example)). On first startup, PostgreSQL automatically mounts `db/full/` to create all 20 tables and baseline seed data. When connecting a physical ESP32 board, update `VOICEAI_WEBSOCKET_URL` and `VOICEAI_NOTIFY_BASE_URL` in `.env` to your host machine's LAN IP.

| Component / Subsystem | Required Version | Purpose |
| :--- | :--- | :--- |
| **PostgreSQL** | `15+` (`16` recommended) | Stores the 20 core tables under the isolated `xiaoling` schema (uses native PL/pgSQL `uuid_generate_v7()`, no external C extensions required) |
| **Python & uv** | Python `3.10 ~ 3.12` + [`uv`](https://docs.astral.sh/uv/) | Runs the `xiaoling-server` async full-duplex voice gateway and local ONNX / PyTorch speech inference |
| **FFmpeg & Opus** | System `ffmpeg` / `libopus` | Audio resampling and real-time 16kHz / 60ms Opus encoding & decoding (macOS: `brew install ffmpeg opus`; Ubuntu: `apt install ffmpeg libopus0 libopus-dev`) |
| **Node.js** | `20+` (with `npm`) | Builds and runs `xiaoling-admin` and the browser WebAssembly hardware Playground |
| **ESP-IDF** | `v6.1` (`v6.0.1` minimum) | *(Only required when compiling firmware from source)* Builds and flashes `xiaoling-esp32` firmware |

---

## 2. Database Initialization & Security Baseline (`PostgreSQL`)

### 2.1 Create Database & Run Baseline SQL Scripts

Assuming you have created a PostgreSQL role `xiaoling` and an empty database `xiaoling`, run the two baseline SQL scripts in order from the repository root:

```bash
# 1) Initialize full schema (creates schema 'xiaoling', uuid_generate_v7() function, and all 20 tables)
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling \
  -f xiaoling-server/db/full/full_01_DDL.sql

# 2) Seed baseline data (system dictionaries, provider placeholders, default agent, Casbin RBAC rules & initial admin)
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling \
  -f xiaoling-server/db/full/full_02_Seed_local.sql
```

### 2.2 Default Super-Admin Account & Mandatory Password Change

`full_02_Seed_local.sql` creates a bootstrap super-admin account for your initial login:

- **Default Email**: `admin@example.com`
- **Initial Password**: `123456`

> **Security Warning**: Before exposing your deployment to a LAN or public internet, **log in to `xiaoling-admin` immediately and change the default password**, or create your own admin user and disable `admin@example.com`.

### 2.3 Device Client Allowlist (`device_client_id`)

`xiaoling.sys_dictionaries` (`dict_type = 'device_client_id'`) controls which `Client-Id` HTTP headers are permitted to access `/dev/ota` and `/dev/ws`. Three client IDs are enabled out of the box:

- `Public`: Default client identifier sent by the open-source ESP32 firmware
- `xiaoling-esp32`: Standard identifier for custom private hardware firmware
- `xiaoling-web`: Identifier used by the built-in browser simulator (`Playground/`) in `xiaoling-admin`

If you customize `CONFIG_CLIENT_ID` in your firmware, add the matching `device_client_id` entry in **System Dictionaries** in `xiaoling-admin` (or `xiaoling.sys_dictionaries` with `is_active = TRUE`), otherwise the gateway will reject handshakes.

---

## 3. Voice Gateway Backend Configuration (`xiaoling-server`)

`xiaoling-server` enforces a strict two-tier configuration model: **non-secret full YAML configuration + environment variable / secret file injection**. Never hardcode plaintext passwords or API keys inside YAML files.

### 3.1 Configure Required Secrets (`config/secrets.local.env`)

Copy the example secrets file inside `xiaoling-server`:

```bash
cd xiaoling-server
cp config/secrets.env.example config/secrets.local.env
```

Edit `config/secrets.local.env` (in Docker/Kubernetes deployments, inject these directly as environment variables):

| Environment Variable | Required | Validation Rules & Purpose |
| :--- | :--- | :--- |
| `VOICEAI_DB_PASSWORD` | **Required** | PostgreSQL password (missing value triggers immediate fail-fast startup exit) |
| `VOICEAI_JWT_SECRET` | **Required** | Admin portal JWT signing secret, **minimum 32 characters** (generate via `openssl rand -hex 32`) |
| `VOICEAI_DEVICE_AUTH_KEY` | **Required** | HMAC signing secret for `/dev/ws` and `/dev/vision` device tokens, **minimum 32 characters**, and **must differ from `VOICEAI_JWT_SECRET`** |
| `VOICEAI_NOTIFY_API_KEY` | Optional | `X-API-Key` credential required when external services call `POST /dev/notify` |
| `VOICEAI_SMTP_PASSWORD` | Optional | SMTP password or app-specific password for sending email verification codes |
| `VOICEAI_AZURE_CLIENT_SECRET` | Optional | Client secret when Microsoft Entra ID Single-Tenant SSO is enabled |

### 3.2 Core YAML Settings (`config/config.yaml`)

Base infrastructure settings live in `xiaoling-server/config/config.yaml` (setting `APP_ENV=dev` or `APP_ENV=prd` overlays `config.{APP_ENV}.yaml` and `secrets.{APP_ENV}.env`):

#### 1) Hardware Gateway Endpoints (`endpoints.*`) — Must Change for Physical ESP32 Boards

```yaml
endpoints:
  websocket_url: "ws://192.168.1.100:8010/dev/ws"         # Do NOT keep 'localhost' when testing physical ESP32 boards!
  notify_base_url: "http://192.168.1.100:8010/pbl/notify" # HTTP base URL for ESP32 to fetch proactive notification audio
  vision_url: ""                                          # Leave empty to use the gateway's built-in /dev/vision endpoint
```

> **Common Pitfall**: The default `ws://localhost:8010/dev/ws` works **only** when running the browser `Playground` on the same machine. **Physical ESP32 boards connect to whatever `websocket_url` is returned by `/dev/ota`** — if left as `localhost`, the ESP32 will try to connect to itself (`127.0.0.1`) and fail. Always change this to your host machine's LAN IP (e.g., `ws://192.168.x.x:8010/dev/ws`) or public reverse-proxy domain (e.g., `wss://voice.example.com/dev/ws`).

#### 2) Database Connection (`database.*`)

```yaml
database:
  host: "localhost"      # Overridable via VOICEAI_DB_HOST
  port: 5432             # Overridable via VOICEAI_DB_PORT
  user: "xiaoling"       # Overridable via VOICEAI_DB_USER
  password: ""           # Keep empty; injected via VOICEAI_DB_PASSWORD
  database: "xiaoling"   # Overridable via VOICEAI_DB_NAME
  schema_name: "xiaoling"# Overridable via VOICEAI_DB_SCHEMA
```

#### 3) CORS & Reverse Proxy Allowlist (`server.*`)

When serving `xiaoling-admin` under a separate domain (e.g., `https://portal.example.com`), add that origin to `server.cors_allowed_origins` and ensure your reverse-proxy subnet is listed in `server.trusted_proxies`:

```yaml
server:
  ip: "0.0.0.0"
  port: 8010
  skip_model_warmup: false   # Set to true if you only use cloud S2S/ASR/TTS without local model weights
  cors_allowed_origins:
    - "http://localhost:8019"
    - "https://portal.example.com"
```

#### 4) Embedded MQTT Broker for Proactive Notifications (`mqtt.*`)

To push proactive voice notifications or interrupt alerts (`POST /dev/notify`) to online ESP32 devices, enable the embedded MQTT broker and set `external_endpoint` to a host/IP reachable by your ESP32 boards:

```yaml
mqtt:
  enabled: true
  port: 2883
  bind: "0.0.0.0"
  external_endpoint: "192.168.1.100:2883"
```

### 3.3 Local Offline Speech Model Weights (`storage/models/`)

`storage.root_dir` in `config.yaml` defaults to `./storage` (overridable via `VOICEAI_STORAGE_ROOT_DIR`). To avoid runtime network stalls, the backend enables offline hub flags (`HF_HUB_OFFLINE=1` / `MODELSCOPE_OFFLINE=1`) by default and loads local weights from `{storage.root_dir}/models/`:

```text
xiaoling-server/storage/models/
├── snakers4_silero-vad/                     # [Local VAD] Silero VAD ONNX weights
│   └── src/silero_vad/data/silero_vad.onnx
├── SenseVoiceSmall/                         # [Local ASR] FunASR SenseVoiceSmall multilingual ASR & emotion model
│   ├── config.yaml
│   ├── model.pt
│   └── chn_jpn_yue_eng_ko_spectok.bpe.model
├── MeloTTS-Chinese/                         # [Optional · Local TTS] MeloTTS offline TTS weights
│   ├── config.json
│   └── checkpoint.pth
└── chinese-roberta-wwm-ext-large/           # [Optional · MeloTTS dependency] BERT prosody feature model
```

Example commands to download local models (run inside `xiaoling-server/`):

```bash
mkdir -p storage/models

# 1) Download Silero VAD (lightweight millisecond CPU voice activity detection)
git clone --depth 1 https://github.com/snakers4/silero-vad.git storage/models/snakers4_silero-vad

# 2) Download SenseVoiceSmall (via HuggingFace CLI or ModelScope)
uv run huggingface-cli download FunAudioLLM/SenseVoiceSmall --local-dir storage/models/SenseVoiceSmall
# Or in Mainland China via ModelScope:
# uv run modelscope download --model iic/SenseVoiceSmall --local_dir storage/models/SenseVoiceSmall

# 3) [Optional] Local offline MeloTTS-Chinese (first install bundled wheel: uv pip install wheels/melotts-0.1.2-py3-none-any.whl)
uv run huggingface-cli download myshell-ai/MeloTTS-Chinese --local-dir storage/models/MeloTTS-Chinese
uv run huggingface-cli download hfl/chinese-roberta-wwm-ext-large --local-dir storage/models/chinese-roberta-wwm-ext-large
```

> **Cloud-Only Lightweight Tip**: If you use cloud TTS providers (e.g., Azure Speech, OpenAI TTS, Volcengine, Alibaba CosyVoice) or end-to-end Speech-to-Speech models (`OpenAI-Realtime` / `Qwen-Omni-Realtime`), you do **not** need `MeloTTS-Chinese` — simply switch the default agent's TTS/S2S slot in `xiaoling-admin` (and set `server.skip_model_warmup: true` if skipping local VAD/ASR as well).

### 3.4 Install Dependencies & Start Backend

```bash
cd xiaoling-server
uv sync
uv run python main.py
```

Verify the server is healthy: `curl http://127.0.0.1:8010/pbl/health`.

### 3.5 Configure Cloud AI Provider API Keys in Admin Console

Seeded provider records (`OpenAI-GPT-4o-mini`, `DeepSeek-Chat`, `Azure-TTS-Xiaoxiao`, `OpenAI-Realtime`, etc.) ship without API keys:
1. Log in to `xiaoling-admin`;
2. Open **Model Providers (模型管理)**, edit your desired provider(s), fill in your `API URL` and `API Key`, and click **Connectivity Test**;
3. Open **Agents (智能体管理)**, select **Cascade Mode (`VAD + ASR + LLM + TTS`)** or **Realtime S2S Mode**, assign your tested providers, and save (changes apply immediately without restarting the server).

---

## 4. Admin Console & Web Simulator Setup (`xiaoling-admin`)

### 4.1 Environment Configuration (`.env`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

Key `.env` variables:
- `VITE_API_BASE_URL`: **Keep empty** for local development or same-origin Nginx reverse-proxy deployments; set a full URL (e.g., `https://api.example.com`) only when frontend and backend are hosted on separate origins.
- `VITE_DEV_PROXY_TARGET`: During `npm run dev` (port `8019`), Vite automatically proxies `/pbl`, `/usr`, `/adm`, and `/dev` (including WebSocket upgrades) to this target (default: `http://127.0.0.1:8010`).

### 4.2 Browser Microphone & Camera Secure Context (`Playground/` Requirement)

The built-in **Hardware Simulator (`Playground/`)** relies on `navigator.mediaDevices.getUserMedia` and `AudioWorklet`:
- **Localhost Development**: Accessing via `http://localhost:8019` or `http://127.0.0.1:8019` is treated as a Secure Context by browsers, allowing microphone, camera, and Sherpa-ONNX wake-word access over HTTP.
- **LAN / Remote Deployments**: When accessed over a non-loopback IP (e.g., `http://192.168.x.x:8019`) or public domain, modern browsers (Chrome, Edge, Safari) **strictly require `HTTPS` (TLS)**; otherwise `navigator.mediaDevices` is blocked. In LAN/production setups, terminate TLS via Nginx / Caddy / Ingress and enable WebSocket `Upgrade` header forwarding on `/dev/ws`.

---

## 5. (Optional) Microsoft Entra ID Enterprise SSO

In addition to email/password login, XiaoLing natively supports OIDC / OAuth2 authorization-code **Microsoft Entra ID (formerly Azure AD) Single-Tenant SSO**. Leave these fields blank if you do not need SSO (the login page will automatically hide/disable the SSO button).

To enable Microsoft Entra ID SSO:

1. **Register a Single-Tenant App in Microsoft Entra ID**:
   - In Azure Portal -> `Microsoft Entra ID` -> `App registrations` -> `New registration`;
   - Set **Supported account types** to **Single tenant**;
   - Add **Redirect URI** (platform: `Web`): `http://localhost:8019/auth/callback` (and `https://<your-portal-domain>/auth/callback` for production);
   - Under `Certificates & secrets`, create a **New client secret** and copy its **Value**; record the **Application (client) ID** and **Directory (tenant) ID** (UUIDs) from the Overview blade.
2. **Configure `xiaoling-admin/.env`**:
   ```dotenv
   VITE_AZURE_TENANT_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
   VITE_AZURE_CLIENT_ID=yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy
   ```
3. **Configure `xiaoling-server/config/config.yaml` & Secrets**:
   ```yaml
   azure_auth:
     tenant_id: "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" # Must be a single-tenant UUID ('common' / 'organizations' are rejected)
     client_id: "yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy"
     redirect_uris:
       - "http://localhost:8019/auth/callback"
       - "https://<your-portal-domain>/auth/callback"
   ```
   And add the client secret to `xiaoling-server/config/secrets.local.env`:
   ```dotenv
   VOICEAI_AZURE_CLIENT_SECRET=<your_client_secret_value>
   ```

---

## 6. ESP32 Firmware Build, Wi-Fi Provisioning & Self-Hosted Backend Switching (`xiaoling-esp32`)

### 6.1 Two Connection Modes: Official Demo Gateway vs. Self-Hosted Backend

To help makers evaluate hardware quickly, `xiaoling-esp32` ships with an out-of-the-box public demo gateway URL by default, while supporting full self-hosted switching:

| Mode | OTA Endpoint (`CONFIG_OTA_URL`) | How to Activate with the 6-Digit Pairing Code |
| :--- | :--- | :--- |
| **Mode A: Official Public Demo Gateway (Default)** | `https://jw-xiaoling.temvo.com/dev/ota` (`Client-Id: Public`) | No backend deployment required. Once connected to Wi-Fi, the board displays the **WeChat Test Account QR code + 6-digit code** (headless boards announce the 6 digits via speaker). Scan the **Device Activation WeChat Test Account** QR code below and send the 6 digits to unlock automatically. |
| **Mode B: Self-Hosted Open-Source Backend** | Your own server URL (e.g., `http://192.168.1.100:8010/dev/ota` or `https://voice.example.com/dev/ota`) | No WeChat required! After Wi-Fi provisioning, read/listen to the **6-digit pairing code** from your ESP32 (ignore the default QR code on screen), open your own `xiaoling-admin` console -> **Device Management -> Add / Pair Device**, and enter the 6 digits to unlock immediately. |

#### Mode A Reference: Activation WeChat Test Account QR Code & Self-Service Commands

When testing against the official demo gateway (especially on headless ESP32 boards without an LCD screen), scan the **Device Activation WeChat Test Account** QR code below and send plain-text commands in **English or Chinese** (you are also welcome to follow our official WeChat account **`AI杰克号`** / ID: `jackyxywu` for project updates):

| 🔑 Activation Test Account (Send 6-Digit Code) | 📲 Official WeChat (`AI杰克号`) — Follow Us |
| :---: | :---: |
| <img src="./assets/wechat_mp_test_qrcode.jpg" width="160" alt="XiaoLing Demo Gateway Activation WeChat Test Account QR Code" /> | <img src="./assets/wechat_mp_qrcode.jpg" width="160" alt="Official WeChat AI杰克号 QR Code" /> |

| Message Sent to Official WeChat | Action & Behavior |
| :--- | :--- |
| **`123456`** (6-digit pairing code) | **Pair & Activate Device**: Send the 6-digit code displayed or spoken by the device (spaces such as `123 456` are accepted; valid for 10 minutes). Unlocks the device into standby conversation mode immediately. |
| **`status`** (or `状态` / `我的设备`) | **List Bound Devices & Quota**: Returns all devices bound to your WeChat account (index number, MAC address, board type) along with your used/maximum device quota. |
| **`unbind`** (or `解绑`) | **Quick Unbind (Single Device)**: Immediately unbinds your device if only 1 device is bound; if multiple devices are bound, replies with a numbered list prompting you to choose one. |
| **`unbind <index>`** or **`unbind <MAC>`** | **Targeted Unbind (Multiple Devices)**: e.g., `unbind 1` (or `解绑 1`) or `unbind aa:bb:cc:dd:ee:ff` to unbind a specific device under your account and free up quota. |

### 6.2 Three Ways to Point ESP32 to Your Self-Hosted Backend

Choose whichever method best fits your workflow:

1. **Method 1: Set OTA URL Directly in the Wi-Fi Captive Portal (Fastest — No Firmware Rebuild)**
   - On first boot (or after resetting Wi-Fi credentials to enter `WIFI_CONFIG_MODE`), connect your phone/laptop to the `Xiaoling-XXXX` Wi-Fi hotspot broadcast by the ESP32;
   - In the captive portal page, enter your 2.4GHz Wi-Fi SSID/password and set the **OTA URL** under Advanced Settings to `http://<your-host-lan-ip>:8010/dev/ota`, then save & reboot (persisted in NVS `wifi.ota_url`, overriding compile-time defaults).
2. **Method 2: Bake into Board `config.json` & Build via `scripts/build.py` (Recommended for Teams)**
   - When building via `scripts/build.py` (e.g., for `ESP32-S3-BOX-3`), `sdkconfig_append` in the board's `config.json` overrides global defaults. Edit your target board file (e.g., `xiaoling-esp32/main/boards/espressif/esp32-s3-box-3/config.json`):
     ```json
     "sdkconfig_append": [
         "CONFIG_OTA_URL=\"http://192.168.1.100:8010/dev/ota\"",
         "CONFIG_CLIENT_ID=\"Public\""
     ]
     ```
   - Build and flash:
     ```bash
     source ~/.espressif/v6.1/esp-idf/export.sh
     cd xiaoling-esp32
     rm -f sdkconfig
     python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3
     idf.py -p <your-serial-port-e.g.-/dev/cu.usbmodem101> flash
     ```
3. **Method 3: Configure via `idf.py menuconfig`**
   - Inside `xiaoling-esp32`, run `idf.py set-target esp32s3 && idf.py menuconfig`;
   - Navigate to `Xiaoling Assistant`:
     - Set `Default OTA URL` to your self-hosted `/dev/ota` endpoint;
     - Optionally clear or customize `Activation QR Code URL`.

---

## 7. End-to-End Verification Checklist

After completing your self-hosted setup, verify each stage in order:

- [ ] `GET http://<server-ip>:8010/pbl/health` returns HTTP `200` with healthy database status;
- [ ] Default super-admin password (`admin@example.com` / `123456`) has been changed after first login;
- [ ] At least one LLM provider (plus cloud/local ASR & TTS, or an S2S Realtime provider) is configured in **Model Providers** and passes connectivity testing;
- [ ] Power on the **Web Hardware Simulator (`Playground`)** in `xiaoling-admin`, pair it using the 6-digit code in **Device Management**, and complete a two-way voice conversation;
- [ ] Before connecting a physical ESP32 board, confirm `endpoints.websocket_url` and `endpoints.notify_base_url` in `xiaoling-server/config/config.yaml` (or `.env` in Docker Compose) use your **host LAN IP or public domain (NOT `localhost` / `127.0.0.1`)**, and TCP port `8010` (plus `2883` if MQTT is enabled) is open in your host firewall.
