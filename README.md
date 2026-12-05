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
- **👾 Muse 赛博像素灵魂「小灵」（Zero-Asset Procedural Avatar）**：致敬极客桌宠 Muse 像素美学，摒弃占满 Flash 的静态贴图与预置视频，端侧采用纯 C 语言数学几何光栅引擎以 **0 KB 图片资产占用、20~30 FPS** 实时驱动「小灵」全身呼吸律动、TTS 语音包络实时对口型、10 种全息情绪微动作与交互粒子特效。
- **🧪 免烧录浏览器全协议仿真演练场**：`xiaoling-admin` 内置 `Playground/` 硬件仿真器，利用 WebAssembly Opus 编解码与 Sherpa-ONNX 浏览器离线唤醒，在刷写物理板卡前即可 1:1 验证 OTA 发现、6 位码配对、全双工对话、情绪反馈与摄像头视觉抓拍。
- **📢 内嵌 MQTT 主动通知与插播告警**：服务端内置 MQTT Broker（默认端口 `2883`），支持外部业务系统通过 `POST /dev/notify` 向指定在线硬件下发普通排队播报或紧急打断告警。
- **🧩 云端 + 设备端双 MCP 工具编排**：支持按智能体动态隔离挂载云端 MCP 服务，同时支持通过硬件端 MCP 协议直接控制设备音量、屏幕亮度、GPIO 外设与状态查询。
- **🛡️ 企业级多模态调度与权限治理**：基于 PostgreSQL（独立 `xiaoling` Schema 共 20 张核心表）、UUIDv7 主键体系、密码/Microsoft Entra ID SSO 双认证及 Casbin RBAC 细粒度接口权限控制，支持管理后台可视化热切换各槽位模型服务商。

---

## 👾 Muse 赛博灵魂：零贴图动态像素表情引擎

真正好玩的 AI 语音硬件不该只是一个冷冰冰的“会说话喇叭”。**AI小灵** 在 `xiaoling-esp32` 固件层自研了致敬 **Muse 赛博像素美学** 的全栈过程化像素角色引擎——屏幕上的数字生命 **「小灵」** 不依赖任何一张外部 PNG/GIF 图片资源，全部由 ESP32-S3 通过纯 C 语言数学几何函数在 PSRAM 画布上实时光栅化生成：

| ❤️ 欢跃 (`happy`) | 😭 哭泣 (`sad` / `cry`) | 😲 惊讶 (`surprised`) |
| :---: | :---: | :---: |
| <img src="./docs/assets/xiaoling_happy.gif" alt="小灵欢跃动态像素表情" width="140" /> | <img src="./docs/assets/xiaoling_cry.gif" alt="小灵哭泣动态像素表情" width="140" /> | <img src="./docs/assets/xiaoling_surprised.gif" alt="小灵惊讶动态像素表情" width="140" /> |
| 弯月笑眼 · 醒狮雀跃小跳步<br/>粉红爱心粒子飘升 | 晶蓝瀑布流泪 · 双手抹泪抽噎<br/>哭腔颤音动态口型 | 木棉耳受惊竖起 1.35x · O 型张口<br/>耀金星芒光晕迸发 |

- **🎭 全谱系 10 种全息情绪联动**：除上方特写外，还原生内置 `neutral`（平静呼吸）、`relaxed`（惬意微笑）、`fearful`（😨 36Hz 抱胸高频发抖 + 瞳孔骤缩）、`angry`（💢 倒三角怒目 + 双手叉腰怒火升腾）、`shy`（🌸 蜜桃腮红 + 捂脸扭捏）、`disgusted`（🤢 半眯嫌弃眼 + 侧身推挡）等完整情绪集，与 `/dev/ws` 下发的情绪信令毫秒级同步切换。
- **🔄 四态交互生命周期锁**：`Idle 待机`（正弦波胸腔微呼吸 + 随机自然眨眼）➔ `Listening 聆听`（双耳机警竖起 + 声波脉冲环）➔ `Thinking 思考`（仰望星空 + 耀金粒子环绕飞旋）➔ `Speaking 播报`（TTS 音频振幅实时驱动口型开合 + 情绪动作融合演绎）。

| 对比维度 | 传统静态贴图 / 预置 GIF 方案 | AI小灵 Muse 纯数学像素引擎 |
| :--- | :--- | :--- |
| **面部灵动感与对口型** | 固定帧机械循环，嘴型与语音节奏脱节 | **TTS 实时音频振幅驱动口型开合** + 随机自然眨眼律动 |
| **情绪表现力** | 单调贴图硬切，缺乏细节张力 | **10 种全息微表情 + 实时物理粒子系统**（爱心/泪瀑/怒火/星芒） |
| **肢体微动作** | 仅局部换脸或静止立绘 | **全身骨骼级像素微动作**（呼吸起伏、雀跃跳步、抹泪、抱胸发抖、叉腰） |
| **系统状态流转** | 仅靠状态栏文字提示当前环节 | **`Idle ➔ Listening ➔ Thinking ➔ Speaking` 全屏沉浸式视觉反馈** |
| **Flash 贴图占用与帧率** | 占用数百 KB ~ 数 MB Flash，解码易掉帧 | **`0 KB` 外部贴图占用 · 纯 C 数学光栅稳定 `20~30 FPS`** |

> 🔍 **源码与架构揭秘**：核心纯 C 光栅化渲染引擎详见 [`xiaoling-esp32/main/display/avatar/avatar_pixel.c`](./xiaoling-esp32/main/display/avatar/avatar_pixel.c)，角色状态机与自定义表情开发指南详见 [`xiaoling-esp32/docs/avatar-system-guide.md`](./xiaoling-esp32/docs/avatar-system-guide.md)。

---

## 🏛 系统架构全貌 (Subsystem Matrix)

代码库包含 **3 大核心子系统**，共同构成软硬件一体化的 AI 语音交互闭环：

```text
                                  +-------------------------------------------------+
                                  |                    XiaoLing                      |
                                  |       (AI小灵全双工智能硬件语音交互系统)        |
                                  +-------------------------------------------------+
                                                           |
               +-------------------------------------------+-------------------------------------------+
               |                                           |                                           |
               v                                           v                                           v
  1. xiaoling-server                           2. xiaoling-admin                            3. xiaoling-esp32
  (智能硬件全双工语音网关后端)                (小灵硬件管理台 & ESP32 仿真演练场)         (ESP32 硬件端嵌入式 C/C++ 固件)
```

| 系统目录 | 语言与技术栈 | 核心定位与职责 | 维护状态 |
| :--- | :--- | :--- | :--- |
| [**`xiaoling-server/`**](./xiaoling-server) | Python 3.10+ / FastAPI / PostgreSQL (`xiaoling` 20 表) / amqtt | **AI小灵智能硬件全双工语音网关后端**（默认端口 `8010` + MQTT `2883`）。统一承载 `/dev/ws` 60ms Opus 双管道（Cascade + S2S）、OTA 发现、设备 6 位码绑定、视觉分析与内嵌 MQTT 主动通知。 | **[活跃开发核心]** |
| [**`xiaoling-admin/`**](./xiaoling-admin) | React 19 / Vite 6 / TypeScript / WASM Opus / Sherpa-ONNX | **小灵硬件管理台 & ESP32 全协议仿真演练场**（默认端口 `8019`）。承接设备配对雷达、全模态服务商与多槽位智能体热切换、MQTT 通知管理及 `Playground/` Web 硬件仿真验证。 | **[活跃开发核心]** |
| [**`xiaoling-esp32/`**](./xiaoling-esp32) | C/C++ / ESP-IDF v6.1 / FreeRTOS / LVGL 9.5 | **ESP32 硬件前端固件**（基于 `78/xiaozhi-esp32` 二次开发演进）。当前首要目标板为 **ESP32-S3-BOX-3**，负责硬件回声消除（AEC）、本地离线唤醒、屏幕像素角色/表情渲染、麦克风拾音与扬声器推流。 | **[活跃开发核心]** |

---

## 📡 核心通信协议契约 (Protocol Specifications)

`xiaoling-server`（默认端口 `8010` + MQTT `2883`）统一暴露标准化网络端点：

- **WebSocket 语音主通道**：`/dev/ws`（全双工 16kHz/60ms Opus 音频帧 + JSON 控制与打断信令）
- **OTA 探测与 6 位码激活**：`POST /dev/ota`、`POST /dev/ota/activate`、`GET /dev/ota/download/{filename}`
- **视觉多模态分析**：`POST /dev/vision`
- **主动通知与 MQTT 广播**：`POST /dev/notify`、`GET /pbl/notify/{filename}` 及内嵌 MQTT 主题 `devices/p2p/{mac}`
- **管理认证与系统治理**：`/pbl/auth/*`（密码与 Microsoft SSO）、`/usr/*`、`/adm/*`、`GET /pbl/health`

---

## 🚀 快速启动与部署指南 (Quickstart & Setup)

> 📖 **完整的私有化部署、环境变量机密、本地离线模型下载、Microsoft Entra ID SSO 及 ESP32 真机接入说明，请参阅：**
> 👉 **[《XiaoLing 全栈部署与配置指南（中文）》](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)** | **[《Full-Stack Setup & Configuration Guide (English)》](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)**

### ⚡ 免编译 1 分钟网页刷机体验（硬件新手推荐）

不想在本地折腾 5GB 的 ESP-IDF 编译环境？我们已在 **Releases** 提供开箱即用的一键合并固件包（约 `2.4 MB`，同时兼容官方体验服免部署体验与热点配网切换自建后端）：

- 📥 **预编译固件下载**：**[GitHub Releases](https://github.com/jackyaiwu/xiaoling-ai/releases)** | **[Gitee 发行版（国内高速直连）](https://gitee.com/jackyaiwu/xiaoling-ai/releases)**
  - `v1.0.2_espressif-esp-box-3.zip`：适配 **乐鑫 ESP32-S3-BOX-3**（板载硬件 AEC + 320×240 彩屏）
  - `v1.0.2_bread-compact-wifi-lcd-240x240.zip`：适配 **ESP32-S3 面包板 + ST7789 240×240 彩屏**
  - `v1.0.2_bread-compact-wifi-s3cam-240x320.zip`：适配 **ESP32-S3 面包板 + 摄像头 + ST7789 240×320 彩屏**
- 🔥 **免装软件浏览器 3 步直刷**：
  1. 下载对应板型的 `.zip` 压缩包，解压得到单个 `merged-binary.bin`；
  2. 使用 Chrome / Edge 浏览器打开 **[乐鑫官方网页烧录工具 (Web ESPTool)](https://espressif.github.io/esptool-js/)**，用 USB 数据线连接开发板后点击 **Connect**；
  3. **Flash Address（起始地址）填入 `0x0`**，文件选择 `merged-binary.bin`，点击 **Program** 烧录；完成后按复位键重启，手机连接 `Xiaoling-XXXX` Wi-Fi 热点配网即可（默认直连体验服扫码即用，亦可在配网页面填入自建后端 `/dev/ota` 地址）。

### 0. 克隆代码仓库（GitHub / Gitee 双源同步）

海外及全球网络推荐从 GitHub 克隆；国内开发者可直接从 Gitee 镜像免代理高速拉取：

```bash
# 方式 A：从 GitHub 克隆 (Global)
git clone https://github.com/jackyaiwu/xiaoling-ai.git

# 方式 B：从 Gitee 克隆 (国内高速镜像，实时同步)
git clone https://gitee.com/jackyaiwu/xiaoling-ai.git

cd xiaoling-ai
```

### 方式一：Docker Compose 一键全栈启动（推荐）

自动拉起 `PostgreSQL 16`（首次启动自动建表并写入基础种子数据）、`xiaoling-server` 与 `xiaoling-admin`：

```bash
cp .env.example .env          # 按需修改密钥；接入实体 ESP32 时将 localhost 改为宿主机局域网 IP
docker compose up -d --build
```

启动后访问 `http://localhost:8019`（初始管理员示例账号：`admin@example.com` / 密码：`123456`，首次登录后请立即修改密码）。

### 方式二：本地源码分别启动

#### 1. 初始化数据库与启动语音网关 (`xiaoling-server`)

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

#### 2. 启动硬件管理台与仿真演练场 (`xiaoling-admin`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

#### 3. 编译与烧录 ESP32 硬件固件 (`xiaoling-esp32`)

```bash
cd xiaoling-esp32
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3 --zip
```

> 硬件端默认支持开箱体验模式，如需切换连接自建开源后端（热点配网修改、板级 `config.json` 固化或 `menuconfig` 配置）及局域网 `endpoints.websocket_url` 避坑说明，详见 **[全栈部署与配置指南 - 第 6 节](./docs/SETUP_AND_CONFIGURATION_GUIDE.md#6-esp32-硬件固件编译配网与切换自建后端-xiaoling-esp32)**。

---

<a id="wechat-official-account"></a>

## 📲 关注公众号与免部署真机体验 (Community & Official WeChat)

欢迎微信扫码关注作者公众号 **「AI杰克号」**（微信号：`jackyxywu`），获取 **AI小灵 / ESP32 软硬一体全栈实战连载、架构深度拆解、固件更新动态与更多自研 AI 工具**！

<table>
  <tr>
    <td align="center" width="220">
      <img src="./docs/assets/wechat_mp_qrcode.jpg" width="180" alt="AI杰克号微信公众号二维码" /><br/>
      <sub>微信扫码关注 <b>「AI杰克号」</b></sub>
    </td>
    <td>
      <b>🎁 硬件玩家免搭后端开箱体验 & 公众号自助设备管理</b><br/><br/>
      若你手头已有 ESP32 开发板、想先体验语音交互再决定是否自建后端，刷入本仓固件配网后默认直连官方体验服，直接向 <b>「AI杰克号」</b> 公众号发消息即可自助管理设备：<br/>
      <ul>
        <li><b>绑定激活</b>：直接发送设备屏幕显示或语音播报的 <b>6 位数字验证码</b>（如 <code>123456</code>，10 分钟内有效），设备自动解锁进入对话态；</li>
        <li><b>查看设备</b>：发送 <b><code>状态</code></b>（或 <code>我的设备</code> / <code>status</code>），查看当前微信号已绑设备列表、板卡型号与剩余配额；</li>
        <li><b>自助解绑</b>：单台设备直接发送 <b><code>解绑</code></b>（或 <code>unbind</code>）；多台设备发送 <b><code>解绑 序号</code></b>（如 <code>解绑 1</code>）或 <b><code>解绑 设备MAC</code></b> 即可释放名额。</li>
      </ul>
    </td>
  </tr>
</table>

---

## 📚 文档导航体系 (Documentation)

- **[全栈部署与配置指南（中文）](./docs/SETUP_AND_CONFIGURATION_GUIDE.md)** / **[Setup & Configuration Guide (EN)](./docs/SETUP_AND_CONFIGURATION_GUIDE_EN.md)**：PostgreSQL 建库与默认账号改密、机密注入、`config.yaml` 真机联调端点、本地离线模型权重放置、前端 HTTPS 安全上下文、Microsoft Entra ID SSO 与 ESP32 切换自建后端完整指引。
- **[xiaoling-server (小灵智能硬件语音网关)](./xiaoling-server/README.md)**：[工程架构与路由说明](./xiaoling-server/README.md) · [数据库初始化规范](./xiaoling-server/db/README.md)
- **[xiaoling-admin (小灵硬件管理台 & 仿真演练场)](./xiaoling-admin/README.md)**：[工程架构与启动说明](./xiaoling-admin/README.md)
- **[xiaoling-esp32 (硬件前端固件)](./xiaoling-esp32/README.md)**：[固件工程说明](./xiaoling-esp32/README.md) · [硬件文档索引](./xiaoling-esp32/docs/README.md) · [赛博粤灵角色系统](./xiaoling-esp32/docs/avatar-system-guide.md) · [设备主动通知协议](./xiaoling-esp32/docs/notify.md) · [硬件 MCP 协议](./xiaoling-esp32/docs/mcp-protocol_zh.md)

---

## 📄 开源许可证与致谢 (License & Acknowledgments)

本项目采用宽松的 **[MIT License](./LICENSE)** 开源许可证发布，允许个人与商业项目自由使用、修改和分发（需保留版权与许可声明）。

### 致谢与上游组件合规声明

- **[78/xiaozhi-esp32](https://github.com/78/xiaozhi-esp32)**：本仓库硬件端固件子系统 [`xiaoling-esp32/`](./xiaoling-esp32) 基于虾哥团队开源的 `xiaozhi-esp32`（[MIT License](./xiaoling-esp32/LICENSE)）二次开发演进，特此向原作者及社区贡献者致谢。本项目与原小智官方团队及 `xiaozhi.me` 服务无商业隶属或官方背书关系。
- **乐鑫官方组件 (`ESP-IDF` / `ESP-SR` / `esp_audio_codec`)**：ESP-IDF 框架遵循 `Apache-2.0` 协议；编译时通过 IDF 组件管理器拉取的乐鑫语音唤醒（WakeNet/AFE）及音频编解码库遵循 `Espressif (Modified) MIT License`，**仅限在乐鑫（Espressif）芯片硬件上运行使用**；ESP-SR 内置唤醒词涉及的相关品牌名称归各自权利人所有，商业量产前请使用自有授权唤醒词或通用唤醒词。
- **开源生态组件**：感谢 [`LVGL`](https://lvgl.io/)（MIT）、[`FreeType`](https://freetype.org/)（FTL）、[`Sherpa-ONNX`](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）、[`FunASR / SenseVoice`](https://github.com/modelscope/FunASR)（MIT）、[`Silero VAD`](https://github.com/snakers4/silero-vad)（MIT）及 [`FastAPI`](https://fastapi.tiangolo.com/)（MIT）等优秀开源项目提供的底层支撑。
