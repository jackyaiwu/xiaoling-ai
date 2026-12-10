# XiaoLing (AI小灵)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![GitHub Repo](https://img.shields.io/badge/GitHub-xiaoling--ai-181717?logo=github)](https://github.com/jackyaiwu/xiaoling-ai)
[![Gitee Repo](https://img.shields.io/badge/Gitee-xiaoling--ai-C71D23?logo=gitee)](https://gitee.com/jackyaiwu/xiaoling-ai)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](./xiaoling-server)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg)](./xiaoling-admin)
[![ESP-IDF](https://img.shields.io/badge/ESP--IDF-v6.1-E7352C.svg)](./xiaoling-esp32)

**简体中文** | **[English](./README_EN.md)** &nbsp;·&nbsp; 📦 **代码仓库**：[GitHub](https://github.com/jackyaiwu/xiaoling-ai) | [Gitee（国内高速镜像）](https://gitee.com/jackyaiwu/xiaoling-ai) &nbsp;·&nbsp; 💬 **[关注公众号「AI杰克号」](#wechat-official-account)**

**XiaoLing（AI小灵）** 是一套专注于 **全双工流式语音大模型交互、ESP32 嵌入式硬件固件、以及企业级管理控制台（内置烧录前 ESP32 全协议 Web 仿真演练场）** 的软硬一体全栈开源系统（Monorepo）。

<p align="center">
  <img src="./docs/assets/xiaoling_emotions_animated.gif" alt="AI小灵 Muse 零贴图动态像素灵魂 10 种情绪实机渲染" width="660" />
  <br/>
  <sub>✨ <b>「小灵」Muse 赛博像素灵魂</b>：0 外部贴图占用 · 纯 C 语言 20~30 FPS 实时数学光栅渲染 · TTS 振幅实时对口型 · 10 种全息微表情与粒子特效</sub>
</p>

---

## ✨ 核心特性 (Key Highlights)

- **🎙️ 双管道全双工实时语音网关**：原生支持 **级联管道（VAD + ASR + LLM + TTS）** 与 **端到端实时语音模型（S2S / Realtime）** 双模式无缝切换，基于 16kHz / 60ms Opus 帧流式传输与硬件级 AEC 回声消除实现随时自然打断（`abort`）。
- **👾 Muse 赛博像素灵魂「小灵」**：纯 C 语言过程化数学光栅渲染引擎（[`avatar_pixel.c`](./xiaoling-esp32/main/display/avatar/avatar_pixel.c) · [角色系统指南](./xiaoling-esp32/docs/avatar-system-guide.md)），**0 KB 外部贴图占用、20~30 FPS** 实时驱动呼吸律动、TTS 振幅对口型与 10 种全息微表情。
- **🧪 免烧录浏览器全协议仿真演练场**：`xiaoling-admin` 内置 `Playground/` 硬件仿真器，利用 WebAssembly Opus 编解码与 Sherpa-ONNX 浏览器离线唤醒，在刷写物理板卡前即可 1:1 验证 OTA 发现、6 位码配对、全双工对话、情绪反馈与摄像头视觉抓拍。
- **📢 内嵌 MQTT 主动通知与插播告警**：服务端内置 MQTT Broker（默认端口 `2883`），支持外部业务系统通过 `POST /dev/notify` 向指定在线硬件下发普通排队播报或紧急打断告警。
- **🧩 云端 + 设备端双 MCP 工具编排**：支持按智能体动态隔离挂载云端 MCP 服务，同时支持通过硬件端 MCP 协议直接控制设备音量、屏幕亮度、GPIO 外设与状态查询。
- **🛡️ 企业级多模态调度与权限治理**：基于 PostgreSQL（独立 `xiaoling` Schema 共 20 张核心表）、UUIDv7 主键体系、密码/Microsoft Entra ID SSO 双认证及 Casbin RBAC 细粒度接口权限控制，支持管理后台可视化热切换各槽位模型服务商。

---

## 🚀 快速上手：1 分钟免编译网页刷机体验（硬件新手推荐）

不想折腾后端与 5GB 编译环境？只需 4 步即可让 ESP32 开发板开口对话：

1. **下载预编译固件**：前往 **[GitHub Releases](https://github.com/jackyaiwu/xiaoling-ai/releases)** 或 **[Gitee 发行版（国内高速直连）](https://gitee.com/jackyaiwu/xiaoling-ai/releases)** 下载对应板型 `.zip` 压缩包，解压得到单个 `merged-binary.bin`：
   - `v1.0.2_espressif-esp-box-3.zip`：适配 **乐鑫 ESP32-S3-BOX-3**（板载硬件 AEC + 320×240 彩屏）
   - `v1.0.2_bread-compact-wifi-lcd-240x240.zip`：适配 **ESP32-S3 面包板 + ST7789 240×240 彩屏**
   - `v1.0.2_bread-compact-wifi-s3cam-240x320.zip`：适配 **ESP32-S3 面包板 + 摄像头 + ST7789 240×320 彩屏**
2. **浏览器免装软件直刷**：使用 Chrome / Edge 打开 **[乐鑫官方网页烧录工具 (Web ESPTool)](https://espressif.github.io/esptool-js/)** ➔ USB 连接开发板点击 **Connect** ➔ **Flash Address 填入 `0x0`**，选择 `merged-binary.bin` 点击 **Program** 烧录。
3. **手机热点配网**：烧录完成后按复位键重启，手机连接 `Xiaoling-XXXX` Wi-Fi 热点完成配网（默认直连官方体验服，亦可在配网页面填入自建后端 `/dev/ota` 地址）。
4. **关注测试公众号发 6 位码激活**：微信扫码关注下方 **设备激活测试公众号**，直接发送设备屏幕显示或语音播报的 **6 位数字验证码**（10 分钟内有效）即可解锁对话；后续可随时发送 **`状态`**（查看已绑设备与配额）或 **`解绑`**（多台发送 `解绑 序号` / `解绑 设备MAC`）自助管理。

<a id="wechat-official-account"></a>

| 🔑 体验服激活测试号（发 6 位码绑定） | 📲 微信公众号「AI杰克号」（欢迎关注） | 🎬 微信视频号「AI杰克号」（看实机效果） |
| :---: | :---: | :---: |
| <img src="./docs/assets/wechat_mp_test_qrcode.jpg" width="160" alt="小灵体验服设备激活测试公众号二维码" /> | <img src="./docs/assets/wechat_mp_qrcode.jpg" width="160" alt="AI杰克号微信公众号二维码" /> | <img src="./docs/assets/wechat_channels_qrcode.png" width="160" alt="AI杰克号微信视频号二维码" /> |
| 扫码关注并发送 **6 位码** 激活设备<br/>发送 `状态` / `解绑` 自助管理 | **欢迎关注「AI杰克号」**（`jackyxywu`）<br/>获取项目更新、AI 硬件教程与实战分享 | **想看具体的实机语音交互效果？**<br/>微信扫码观看双硬件有声对话与打断实测视频 |

> 🛠️ **需要自建私有后端、Docker 一键部署或本地源码编译？**  
> 请参阅 **[《自建全栈快速启动指南》](./docs/QUICKSTART_SELF_HOSTING.md)**（含 Git 克隆、Docker Compose 与三端源码启动命令）及 **[《全栈部署与配置指南（中文）》](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)**。

---

## 🏛 系统架构全貌 (Subsystem Matrix)

| 系统目录 | 语言与技术栈 | 核心定位与职责 | 维护状态 |
| :--- | :--- | :--- | :--- |
| [**`xiaoling-server/`**](./xiaoling-server) | Python 3.10+ / FastAPI / PostgreSQL (`xiaoling` 20 表) / amqtt | **AI小灵智能硬件全双工语音网关后端**（默认端口 `8010` + MQTT `2883`）。统一承载 `/dev/ws` 60ms Opus 双管道（Cascade + S2S）、OTA 发现、设备 6 位码绑定、视觉分析与内嵌 MQTT 主动通知。 | **[活跃开发核心]** |
| [**`xiaoling-admin/`**](./xiaoling-admin) | React 19 / Vite 6 / TypeScript / WASM Opus / Sherpa-ONNX | **小灵硬件管理台 & ESP32 全协议仿真演练场**（默认端口 `8019`）。承接设备配对雷达、全模态服务商与多槽位智能体热切换、MQTT 通知管理及 `Playground/` Web 硬件仿真验证。 | **[活跃开发核心]** |
| [**`xiaoling-esp32/`**](./xiaoling-esp32) | C/C++ / ESP-IDF v6.1 / FreeRTOS / LVGL 9.5 | **ESP32 硬件前端固件**（基于 `78/xiaozhi-esp32` 二次开发演进）。当前首要目标板为 **ESP32-S3-BOX-3**，负责硬件回声消除（AEC）、本地离线唤醒、屏幕像素角色/表情渲染、麦克风拾音与扬声器推流。 | **[活跃开发核心]** |

---

## 📚 文档导航体系 (Documentation)

- **[自建全栈快速启动指南（中文）](./docs/QUICKSTART_SELF_HOSTING.md)** / **[Self-Hosting Quickstart (EN)](./docs/QUICKSTART_SELF_HOSTING_EN.md)**：Git 克隆、Docker Compose 一键启动与三端本地源码联调速查。
- **[全栈部署与配置指南（中文）](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)** / **[Setup & Configuration Guide (EN)](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)**：PostgreSQL 建库与默认账号改密、机密注入、`config.yaml` 真机联调端点、本地离线模型权重放置、前端 HTTPS 安全上下文、Microsoft Entra ID SSO 与 ESP32 切换自建后端完整指引。
- **[xiaoling-server (小灵智能硬件语音网关)](./xiaoling-server/README.md)**：[工程架构与路由说明](./xiaoling-server/README.md) · [数据库初始化规范](./xiaoling-server/db/README.md)
- **[xiaoling-admin (小灵硬件管理台 & 仿真演练场)](./xiaoling-admin/README.md)**：[工程架构与启动说明](./xiaoling-admin/README.md)
- **[xiaoling-esp32 (硬件前端固件)](./xiaoling-esp32/README.md)**：[固件工程说明](./xiaoling-esp32/README.md) · [硬件文档索引](./xiaoling-esp32/docs/README.md) · [赛博像素角色系统](./xiaoling-esp32/docs/avatar-system-guide.md) · [设备主动通知协议](./xiaoling-esp32/docs/notify.md) · [硬件 MCP 协议](./xiaoling-esp32/docs/mcp-protocol_zh.md)

---

## 📄 开源许可证与致谢 (License & Acknowledgments)

本项目采用宽松的 **[MIT License](./LICENSE)** 开源许可证发布，允许个人与商业项目自由使用、修改和分发（需保留版权与许可声明）。

### 致谢与上游组件合规声明

- **[78/xiaozhi-esp32](https://github.com/78/xiaozhi-esp32)**：本仓库硬件端固件子系统 [`xiaoling-esp32/`](./xiaoling-esp32) 基于虾哥团队开源的 `xiaozhi-esp32`（[MIT License](./xiaoling-esp32/LICENSE)）二次开发演进，特此向原作者及社区贡献者致谢。本项目与原小智官方团队及 `xiaozhi.me` 服务无商业隶属或官方背书关系。
- **乐鑫官方组件 (`ESP-IDF` / `ESP-SR` / `esp_audio_codec`)**：ESP-IDF 框架遵循 `Apache-2.0` 协议；编译时通过 IDF 组件管理器拉取的乐鑫语音唤醒（WakeNet/AFE）及音频编解码库遵循 `Espressif (Modified) MIT License`，**仅限在乐鑫（Espressif）芯片硬件上运行使用**；ESP-SR 内置唤醒词涉及的相关品牌名称归各自权利人所有，商业量产前请使用自有授权唤醒词或通用唤醒词。
- **开源生态组件**：感谢 [`LVGL`](https://lvgl.io/)（MIT）、[`FreeType`](https://freetype.org/)（FTL）、[`Sherpa-ONNX`](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）、[`FunASR / SenseVoice`](https://github.com/modelscope/FunASR)（MIT）、[`Silero VAD`](https://github.com/snakers4/silero-vad)（MIT）及 [`FastAPI`](https://fastapi.tiangolo.com/)（MIT）等优秀开源项目提供的底层支撑。
