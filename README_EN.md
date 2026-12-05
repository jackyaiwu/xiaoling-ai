# XiaoLing (AI小灵)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![GitHub Repo](https://img.shields.io/badge/GitHub-xiaoling--ai-181717?logo=github)](https://github.com/jackyaiwu/xiaoling-ai)
[![Gitee Repo](https://img.shields.io/badge/Gitee-xiaoling--ai-C71D23?logo=gitee)](https://gitee.com/jackyaiwu/xiaoling-ai)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](./xiaoling-server)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg)](./xiaoling-admin)
[![ESP-IDF](https://img.shields.io/badge/ESP--IDF-v6.1-E7352C.svg)](./xiaoling-esp32)

**[简体中文](./README.md)** | **English** &nbsp;·&nbsp; 📦 **Repositories**: [GitHub](https://github.com/jackyaiwu/xiaoling-ai) | [Gitee (China Mirror)](https://gitee.com/jackyaiwu/xiaoling-ai) &nbsp;·&nbsp; 💬 **[Follow Official WeChat `AI杰克号`](#wechat-official-account)**

**XiaoLing (AI小灵)** is an enterprise-ready, open-source full-stack monorepo for **full-duplex streaming voice AI hardware interaction, ESP32 embedded firmware, and a centralized hardware admin console with a built-in browser-based ESP32 protocol simulator (Playground)**.

<p align="center">
  <img src="./docs/assets/xiaoling_emotions_animated.gif" alt="XiaoLing Muse Cyber Soul - Zero-Asset Procedural Pixel Avatar (10 Emotions)" width="660" />
  <br/>
  <sub>✨ <b>"XiaoLing" Muse Cyber Pixel Soul</b>: 0 KB External Image Assets · 20–30 FPS Pure C Mathematical Rasterization · Real-Time TTS Amplitude Lip-Sync · 10 Procedural Emotions & Particle FX</sub>
</p>

---

## ✨ Key Highlights

- **🎙️ Dual-Pipeline Full-Duplex Voice Gateway**: Natively supports seamless hot-switching between a **Cascade Pipeline (`VAD + ASR + LLM + TTS`)** and **End-to-End Speech-to-Speech (`S2S / Realtime`)** models. Streams 16kHz / 60ms Opus audio frames over WebSocket with hardware Acoustic Echo Cancellation (AEC) and instant natural barge-in (`abort`).
- **👾 Muse Cyber Pixel Soul ("XiaoLing" Zero-Asset Procedural Avatar)**: Inspired by geek desktop cyber-pet aesthetics (Muse), the firmware replaces bulky static PNG/GIF sprites with a pure C mathematical rasterizer running at **20–30 FPS with 0 KB image assets**—driving full-body breathing kinematics, real-time TTS audio-envelope lip-sync, 10 expressive emotions, and dynamic particle effects.
- **🧪 Pre-Flash Browser Protocol Simulator (`Playground/`)**: Built directly into `xiaoling-admin` using WebAssembly Opus codecs and in-browser Sherpa-ONNX keyword spotting. Verify OTA discovery, 6-digit pairing, full-duplex voice turns, emotion tags, and camera vision snapshots 1:1 in your browser before flashing physical ESP32 boards.
- **📢 Embedded MQTT Proactive Notifications & Alerts**: Includes a built-in MQTT Broker (default port `2883`) in `xiaoling-server`, enabling external services to push queued voice broadcasts or high-priority interrupt alerts to online devices via `POST /dev/notify`.
- **🧩 Cloud + On-Device Dual MCP Tool Orchestration**: Dynamically mount isolated cloud MCP servers per AI agent while directly invoking on-device MCP tools to control hardware volume, screen brightness, GPIOs, and device status.
- **🛡️ Enterprise Multi-Modal Routing & RBAC Governance**: Powered by PostgreSQL (`xiaoling` schema with 20 core tables), UUIDv7 primary keys, dual authentication (password + Microsoft Entra ID Single-Tenant SSO), and fine-grained Casbin RBAC permissions with zero-downtime provider slot switching.

---

## 👾 Muse Cyber Soul: Zero-Asset Procedural Pixel Avatar

Great voice AI hardware deserves more than a lifeless speaker box. **XiaoLing (AI小灵)** ships a custom-built, **Muse-inspired procedural pixel avatar engine** inside `xiaoling-esp32`—rendering the on-screen cyber companion **"XiaoLing" (`小灵`)** entirely from pure C geometric math functions onto a PSRAM backbuffer, without a single external PNG, JPG, or GIF asset:

| ❤️ Joyful (`happy`) | 😭 Crying (`sad` / `cry`) | 😲 Startled (`surprised`) |
| :---: | :---: | :---: |
| <img src="./docs/assets/xiaoling_happy.gif" alt="XiaoLing Happy Pixel Avatar" width="140" /> | <img src="./docs/assets/xiaoling_cry.gif" alt="XiaoLing Crying Pixel Avatar" width="140" /> | <img src="./docs/assets/xiaoling_surprised.gif" alt="XiaoLing Surprised Pixel Avatar" width="140" /> |
| Crescent smiling eyes · Lion-dance hops<br/>Floating pink heart particles | Cascading crystal tears · Hand-wiping sobs<br/>Trembling vocal lip-sync | 1.35x perked ears · O-shaped gasp<br/>Golden starburst aura |

- **🎭 Full 10-Emotion Micro-Expression Suite**: Beyond the close-ups above, the engine natively renders `neutral` (calm breathing), `relaxed` (warm smile), `fearful` (😨 36 Hz shivering arms + dilated pupils), `angry` (💢 fierce brows + hands-on-hips flame particles), `shy` (🌸 peach blush + bashful face-cover), and `disgusted` (🤢 squinting side-lean push-away)—reacting in real time to lowercase emotion tags streamed over `/dev/ws`.
- **🔄 4-Stage Interaction Lifecycle Lock**: `Idle` (sine-wave chest breathing + natural random blinking) ➔ `Listening` (perked ears + acoustic pulse rings) ➔ `Thinking` (stargazing + orbiting golden particles) ➔ `Speaking` (real-time TTS amplitude lip-sync blended with emotional kinematics).

| Dimension | Traditional Static Sprites / Prebaked GIFs | XiaoLing Muse Procedural Pixel Engine |
| :--- | :--- | :--- |
| **Facial Liveness & Lip-Sync** | Fixed frame loops; mouth out of sync with speech | **Real-time TTS audio envelope lip-sync** + organic random blinking |
| **Emotional Expressiveness** | Abrupt image swaps with flat visuals | **10 procedural micro-expressions + live particle FX** (hearts, tears, flames, stars) |
| **Body Kinematics** | Static torso or face-only swaps | **Full-body pixel kinematics** (breathing, joyful hops, wiping tears, shivering, akimbo) |
| **Lifecycle Awareness** | Relies on tiny status-bar text labels | **Full-screen `Idle ➔ Listening ➔ Thinking ➔ Speaking` visual state transitions** |
| **Flash Footprint & FPS** | Hundreds of KB to several MB in Flash; prone to frame drops | **`0 KB` external image assets · Smooth `20–30 FPS` pure C rasterization** |

> 🔍 **Source Code & Architecture Deep Dive**: Explore the pure C procedural rasterizer in [`xiaoling-esp32/main/display/avatar/avatar_pixel.c`](./xiaoling-esp32/main/display/avatar/avatar_pixel.c) and the state-machine / custom emotion developer guide in [`xiaoling-esp32/docs/avatar-system-guide.md`](./xiaoling-esp32/docs/avatar-system-guide.md).

---

## 🏛 Subsystem Matrix

The monorepo consists of **3 core subsystems** working together as an end-to-end hardware-software voice AI closed loop:

```text
                                  +-------------------------------------------------+
                                  |                    XiaoLing                      |
                                  |   Full-Duplex Voice AI Smart Hardware Platform   |
                                  +-------------------------------------------------+
                                                           |
               +-------------------------------------------+-------------------------------------------+
               |                                           |                                           |
               v                                           v                                           v
  1. xiaoling-server                           2. xiaoling-admin                            3. xiaoling-esp32
  (Full-Duplex Voice Gateway Backend)          (Admin Console & Web ESP32 Simulator)        (ESP32 Embedded C/C++ Firmware)
```

| Directory | Tech Stack | Core Responsibilities | Status |
| :--- | :--- | :--- | :--- |
| [**`xiaoling-server/`**](./xiaoling-server) | Python 3.10+ / FastAPI / PostgreSQL (`xiaoling` 20 tables) / amqtt | **Full-Duplex Smart Hardware Voice Gateway** (default HTTP/WS port `8010` + MQTT `2883`). Handles `/dev/ws` 60ms Opus dual pipelines (Cascade + S2S), `/dev/ota` discovery, 6-digit device activation, `/dev/vision` multimodal analysis, and embedded MQTT notifications. | **[Active Core]** |
| [**`xiaoling-admin/`**](./xiaoling-admin) | React 19 / Vite 6 / TypeScript / WASM Opus / Sherpa-ONNX | **Hardware Admin Console & ESP32 Web Playground** (default port `8019`). Provides device pairing radar, multi-slot AI provider & agent management, MQTT notification governance, RBAC permissions, and browser-based `Playground/` hardware simulation. | **[Active Core]** |
| [**`xiaoling-esp32/`**](./xiaoling-esp32) | C/C++ / ESP-IDF v6.1 / FreeRTOS / LVGL 9.5 | **ESP32 Embedded Hardware Firmware** (evolved from `78/xiaozhi-esp32`). Primary reference board: **ESP32-S3-BOX-3**. Handles hardware AEC, offline wake-word detection, LVGL pixel avatar/emotion rendering, mic capture, speaker playback, and on-device MCP tools. | **[Active Core]** |

---

## 📡 Core Protocol Endpoints

`xiaoling-server` (default port `8010` + MQTT `2883`) exposes standardized endpoints:

- **WebSocket Full-Duplex Voice Channel**: `/dev/ws` (bidirectional 16kHz / 60ms Opus audio frames + JSON signaling & barge-in control)
- **OTA Discovery & 6-Digit Activation**: `POST /dev/ota`, `POST /dev/ota/activate`, `GET /dev/ota/download/{filename}`
- **Multimodal Vision Analysis**: `POST /dev/vision`
- **Proactive Notifications & MQTT**: `POST /dev/notify`, `GET /pbl/notify/{filename}`, and MQTT topic `devices/p2p/{mac}`
- **Admin Auth & Governance**: `/pbl/auth/*` (Password & Microsoft Entra ID SSO), `/usr/*`, `/adm/*`, `GET /pbl/health`

---

## 🚀 Quickstart & Setup

> 📖 **For complete self-hosting instructions, required secrets, local offline model weights, Microsoft Entra ID SSO, and physical ESP32 LAN/WAN connection setup, read:**
> 👉 **[Full-Stack Setup & Configuration Guide (English)](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)** | **[《全栈部署与配置指南（中文）》](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)**

### ⚡ 1-Minute Prebuilt Firmware Flash (No ESP-IDF Required)

Want to try XiaoLing on your ESP32 board right away without installing the 5 GB ESP-IDF toolchain? Download a prebuilt all-in-one firmware zip (~`2.4 MB`, works with both the official demo gateway and your own self-hosted backend via Wi-Fi captive portal):

- 📥 **Download Prebuilt Firmware**: **[GitHub Releases](https://github.com/jackyaiwu/xiaoling-ai/releases)** | **[Gitee Releases (China Mirror)](https://gitee.com/jackyaiwu/xiaoling-ai/releases)**
  - `v1.0.2_espressif-esp-box-3.zip` — **Espressif ESP32-S3-BOX-3** (Hardware AEC + 320×240 LCD)
  - `v1.0.2_bread-compact-wifi-lcd-240x240.zip` — **ESP32-S3 Breadboard + ST7789 240×240 LCD**
  - `v1.0.2_bread-compact-wifi-s3cam-240x320.zip` — **ESP32-S3 Breadboard + Camera + ST7789 240×320 LCD**
- 🔥 **Flash in 3 Steps from Your Browser**:
  1. Download the `.zip` matching your board and extract `merged-binary.bin`;
  2. Open **[Espressif Web ESPTool](https://espressif.github.io/esptool-js/)** in Chrome or Edge, plug in your board via USB, and click **Connect**;
  3. Set **Flash Address** to **`0x0`**, select `merged-binary.bin`, and click **Program**. After flashing, press Reset, connect to the `Xiaoling-XXXX` Wi-Fi hotspot to configure Wi-Fi (and optionally enter your self-hosted `/dev/ota` URL under Advanced Settings).

### 0. Clone the Repository (GitHub & Gitee Mirrors)

```bash
# Option A: Clone from GitHub (Global)
git clone https://github.com/jackyaiwu/xiaoling-ai.git

# Option B: Clone from Gitee (High-speed mirror for Mainland China)
git clone https://gitee.com/jackyaiwu/xiaoling-ai.git

cd xiaoling-ai
```

### Option 1: One-Command Docker Compose Startup (Recommended)

Automatically launches `PostgreSQL 16` (initializes all 20 tables and baseline seed data on first boot), `xiaoling-server`, and `xiaoling-admin`:

```bash
cp .env.example .env          # Customize secrets; replace localhost with your host LAN IP when connecting physical ESP32 boards
docker compose up -d --build
```

Once running, open `http://localhost:8019` in your browser (default initial super-admin: `admin@example.com` / password: `123456` — **please change this password immediately upon first login**).

### Option 2: Run Subsystems Manually from Source

#### 1. Initialize PostgreSQL & Start Voice Gateway (`xiaoling-server`)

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

#### 2. Start Hardware Admin Console & Web Simulator (`xiaoling-admin`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

#### 3. Build & Flash ESP32 Firmware (`xiaoling-esp32`)

```bash
cd xiaoling-esp32
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3 --zip
```

> By default, the firmware supports an out-of-the-box cloud demo gateway. To point your ESP32 board to your self-hosted backend (via captive Wi-Fi portal, board `config.json`, or `idf.py menuconfig`) and avoid `localhost` WebSocket pitfalls, see **[Section 6 of the Setup & Configuration Guide](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md#6-esp32-firmware-build-wi-fi-provisioning--self-hosted-backend-switching-xiaoling-esp32)**.

---

<a id="wechat-official-account"></a>

## 📲 Community & Official WeChat Account (`AI杰克号`)

Follow the author's official WeChat account **`AI杰克号`** (WeChat ID: `jackyxywu`) for **in-depth XiaoLing / ESP32 full-stack architecture tutorials, firmware release notes, and practical AI agent engineering guides**!

<table>
  <tr>
    <td align="center" width="220">
      <img src="./docs/assets/wechat_mp_qrcode.jpg" width="180" alt="WeChat Official Account AI杰克号 QR Code" /><br/>
      <sub>Scan in WeChat to follow <b>AI杰克号</b></sub>
    </td>
    <td>
      <b>🎁 Zero-Backend ESP32 Demo & Self-Service Device Commands</b><br/><br/>
      Want to test an ESP32 board before deploying your own server? Flash <code>xiaoling-esp32</code>, connect it to Wi-Fi, and send text messages (both English and Chinese commands are supported) to <b>AI杰克号</b> on WeChat to pair and manage your device:<br/>
      <ul>
        <li><b>Activate Device</b>: Send the <b>6-digit pairing code</b> shown on the screen or spoken over the speaker (e.g., <code>123456</code>, valid for 10 minutes) to unlock and start voice chat instantly.</li>
        <li><b>Check Bound Devices</b>: Send <b><code>status</code></b> (or <code>状态</code>) to list your bound devices, board models, and remaining device quota.</li>
        <li><b>Unbind Device</b>: Send <b><code>unbind</code></b> (or <code>解绑</code>) when you have 1 bound device, or <b><code>unbind 1</code></b> / <b><code>unbind &lt;device_mac&gt;</code></b> when managing multiple devices.</li>
      </ul>
    </td>
  </tr>
</table>

---

## 📚 Documentation

- **[Full-Stack Setup & Configuration Guide (English)](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)** / **[《全栈部署与配置指南（中文）》](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)**: PostgreSQL setup & password hardening, secret injection, `config.yaml` LAN/WAN endpoints, offline model weights (`storage/models/`), browser HTTPS Secure Context, Microsoft Entra ID SSO, and ESP32 self-hosted backend switching.
- **[xiaoling-server](./xiaoling-server/README.md)** *(ZH)*: [Gateway Architecture & Routes](./xiaoling-server/README.md) · [Database Baseline & Migrations](./xiaoling-server/db/README.md)
- **[xiaoling-admin](./xiaoling-admin/README.md)** *(ZH)*: [Admin Console & Web Playground Guide](./xiaoling-admin/README.md)
- **[xiaoling-esp32](./xiaoling-esp32/README.md)** *(ZH)*: [Firmware Guide](./xiaoling-esp32/README.md) · [Hardware Docs Index](./xiaoling-esp32/docs/README.md) · [Avatar System](./xiaoling-esp32/docs/avatar-system-guide.md) · [Proactive Notification Protocol](./xiaoling-esp32/docs/notify.md) · [On-Device MCP Protocol](./xiaoling-esp32/docs/mcp-protocol_zh.md)

---

## 📄 License & Acknowledgments

This project is released under the permissive **[MIT License](./LICENSE)**, allowing free personal and commercial use, modification, and distribution (subject to preserving copyright and license notices).

### Upstream Credits & Compliance Notes

- **[78/xiaozhi-esp32](https://github.com/78/xiaozhi-esp32)**: The hardware firmware subsystem [`xiaoling-esp32/`](./xiaoling-esp32) evolved from the open-source `xiaozhi-esp32` project ([MIT License](./xiaoling-esp32/LICENSE)). Sincere thanks to the original authors and community contributors. This project has no commercial affiliation with or official endorsement from the original Xiaozhi team or `xiaozhi.me`.
- **Espressif Official Components (`ESP-IDF` / `ESP-SR` / `esp_audio_codec`)**: ESP-IDF is licensed under `Apache-2.0`. Speech wake-word (`WakeNet` / `AFE`) and audio codec libraries fetched via the IDF Component Manager are governed by the `Espressif (Modified) MIT License` and **may only be used on Espressif hardware chips**. Brand names in built-in ESP-SR wake words belong to their respective owners; please obtain custom or generic wake words before commercial mass production.
- **Open-Source Ecosystem**: Built upon [`LVGL`](https://lvgl.io/) (MIT), [`FreeType`](https://freetype.org/) (FTL), [`Sherpa-ONNX`](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0), [`FunASR / SenseVoice`](https://github.com/modelscope/FunASR) (MIT), [`Silero VAD`](https://github.com/snakers4/silero-vad) (MIT), and [`FastAPI`](https://fastapi.tiangolo.com/) (MIT).
