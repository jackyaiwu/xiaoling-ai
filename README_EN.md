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
- **👾 Muse Cyber Pixel Soul ("XiaoLing")**: Pure C mathematical rasterizer ([`avatar_pixel.c`](./xiaoling-esp32/main/display/avatar/avatar_pixel.c) · [Avatar System Guide](./xiaoling-esp32/docs/avatar-system-guide.md)) running at **20–30 FPS with 0 KB external image assets**—driving full-body breathing kinematics, real-time TTS lip-sync, and 10 procedural emotions.
- **🧪 Pre-Flash Browser Protocol Simulator (`Playground/`)**: Built directly into `xiaoling-admin` using WebAssembly Opus codecs and in-browser Sherpa-ONNX keyword spotting. Verify OTA discovery, 6-digit pairing, full-duplex voice turns, emotion tags, and camera vision snapshots 1:1 in your browser before flashing physical ESP32 boards.
- **📢 Embedded MQTT Proactive Notifications & Alerts**: Includes a built-in MQTT Broker (default port `2883`) in `xiaoling-server`, enabling external services to push queued voice broadcasts or high-priority interrupt alerts to online devices via `POST /dev/notify`.
- **🧩 Cloud + On-Device Dual MCP Tool Orchestration**: Dynamically mount isolated cloud MCP servers per AI agent while directly invoking on-device MCP tools to control hardware volume, screen brightness, GPIOs, and device status.
- **🛡️ Enterprise Multi-Modal Routing & RBAC Governance**: Powered by PostgreSQL (`xiaoling` schema with 20 core tables), UUIDv7 primary keys, dual authentication (password + Microsoft Entra ID Single-Tenant SSO), and fine-grained Casbin RBAC permissions with zero-downtime provider slot switching.

---

## 🚀 Quickstart: 1-Minute Zero-Build Web Flashing (Hardware Beginners)

No backend server or 5 GB ESP-IDF toolchain required—get your ESP32 board talking in 4 steps:

1. **Download Prebuilt Firmware**: Grab the `.zip` package for your board from **[GitHub Releases](https://github.com/jackyaiwu/xiaoling-ai/releases)** or **[Gitee Releases](https://gitee.com/jackyaiwu/xiaoling-ai/releases)** and extract the single `merged-binary.bin`:
   - `v1.0.2_espressif-esp-box-3.zip`: **Espressif ESP32-S3-BOX-3** (hardware AEC + 320×240 LCD)
   - `v1.0.2_bread-compact-wifi-lcd-240x240.zip`: **ESP32-S3 Breadboard + ST7789 240×240 LCD**
   - `v1.0.2_bread-compact-wifi-s3cam-240x320.zip`: **ESP32-S3 Breadboard + Camera + ST7789 240×320 LCD**
2. **Flash Directly in Your Browser**: Open **[Espressif Web ESPTool](https://espressif.github.io/esptool-js/)** in Chrome / Edge ➔ connect your board via USB and click **Connect** ➔ set **Flash Address to `0x0`**, pick `merged-binary.bin`, and click **Program**.
3. **Provision Wi-Fi**: Reset the board, connect your phone to the `Xiaoling-XXXX` Wi-Fi hotspot, and configure Wi-Fi (connects to the public demo gateway out of the box, or enter your own self-hosted `/dev/ota` URL).
4. **Activate via WeChat Test Account**: Scan the **Device Activation WeChat Test Account** QR code below and send the **6-digit pairing code** spoken/displayed by the board (valid for 10 minutes) to unlock voice chat immediately. Send **`status`** to list bound devices or **`unbind`** (`unbind 1` / `unbind <device_mac>`) to release slots anytime.

<a id="wechat-official-account"></a>

| 🔑 Activation Test Account (Send 6-Digit Code) | 📲 Official WeChat (`AI杰克号`) — Follow Us | 🎬 WeChat Channels (`AI杰克号`) — Live Demo |
| :---: | :---: | :---: |
| <img src="./docs/assets/wechat_mp_test_qrcode.jpg" width="160" alt="XiaoLing Demo Gateway Activation WeChat Test Account QR Code" /> | <img src="./docs/assets/wechat_mp_qrcode.jpg" width="160" alt="WeChat Official Account AI杰克号 QR Code" /> | <img src="./docs/assets/wechat_channels_qrcode.png" width="160" alt="WeChat Channels AI杰克号 QR Code" /> |
| Scan to follow & send **6-digit code** to activate<br/>Send `status` / `unbind` to manage boards | **Follow `AI杰克号`** (ID: `jackyxywu`)<br/>Project releases, AI hardware tutorials & updates | **Want to hear the real-world voice & barge-in demo?**<br/>Scan in WeChat to watch live dual-hardware videos |

> 🛠️ **Want to self-host the full stack, deploy via Docker Compose, or build from source?**  
> See **[Self-Hosting Quickstart Guide](./docs/QUICKSTART_SELF_HOSTING_EN.md)** (Git clone, Docker Compose & local source commands) and the **[Full-Stack Setup & Configuration Guide](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)**.

---

## 🏛 Subsystem Matrix

| Subsystem | Tech Stack | Core Responsibilities | Status |
| :--- | :--- | :--- | :--- |
| [**`xiaoling-server/`**](./xiaoling-server) | Python 3.10+ / FastAPI / PostgreSQL (`xiaoling` 20 tables) / amqtt | **Full-Duplex Voice AI Hardware Gateway** (HTTP/WS `8010` + MQTT `2883`). Handles `/dev/ws` 60ms Opus dual pipelines (Cascade + S2S), OTA discovery, 6-digit pairing, vision analysis, and embedded MQTT proactive notifications. | **[Active Core]** |
| [**`xiaoling-admin/`**](./xiaoling-admin) | React 19 / Vite 6 / TypeScript / WASM Opus / Sherpa-ONNX | **Hardware Admin Console & ESP32 Web Simulator** (default port `8019`). Manages device pairing radar, multi-modal provider & agent slot hot-switching, MQTT notifications, and the `Playground/` browser hardware simulator. | **[Active Core]** |
| [**`xiaoling-esp32/`**](./xiaoling-esp32) | C/C++ / ESP-IDF v6.1 / FreeRTOS / LVGL 9.5 | **ESP32 Embedded Firmware** (evolved from `78/xiaozhi-esp32`). Primary target: **ESP32-S3-BOX-3**, providing hardware AEC, offline wake-word detection, procedural pixel avatar rendering, microphone capture, and speaker streaming. | **[Active Core]** |

---

## 📚 Documentation

- **[Self-Hosting Quickstart (English)](./docs/QUICKSTART_SELF_HOSTING_EN.md)** / **[《自建全栈快速启动指南（中文）》](./docs/QUICKSTART_SELF_HOSTING.md)**: Git clone, one-command Docker Compose, and manual source startup commands.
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
