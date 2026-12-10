# XiaoLing 全栈部署与配置指南 (Setup & Configuration Guide)

**简体中文** | **[English](./SETUP_AND_CONFIGURATION_GUIDE_EN.md)** &nbsp;·&nbsp; 📦 **代码仓库**：[GitHub](https://github.com/jackyaiwu/xiaoling-ai) | [Gitee（国内高速镜像）](https://gitee.com/jackyaiwu/xiaoling-ai) &nbsp;·&nbsp; 🏠 [返回主页 README](../README.md)

本文档面向社区开发者与私有化部署团队，完整说明 **XiaoLing（AI小灵）** 三大子系统（`xiaoling-server` 语音网关、`xiaoling-admin` 硬件管理台与 Web 仿真演练场、`xiaoling-esp32` 嵌入式固件）从零初始化、核心配置项、本地离线模型部署、企业 SSO 接入到真机联调的全流程。

---

## 1. 环境前置要求 (Prerequisites)

> **一键容器化快捷方式**：克隆仓库（GitHub: `git clone https://github.com/jackyaiwu/xiaoling-ai.git` 或国内 Gitee: `git clone https://gitee.com/jackyaiwu/xiaoling-ai.git`）后，若你希望跳过本地 Python / Node / PostgreSQL 环境搭建，可直接在仓库根目录执行 `cp .env.example .env && docker compose up -d --build`（详见根目录 [`docker-compose.yml`](../docker-compose.yml) 与 [`.env.example`](../.env.example)），首次启动会自动挂载 `db/full/` 完成 20 张表结构与基础种子初始化。接入实体 ESP32 时只需修改 `.env` 中的 `VOICEAI_WEBSOCKET_URL` 与 `VOICEAI_NOTIFY_BASE_URL` 为宿主机局域网 IP 即可。

| 子系统 / 基础组件 | 版本要求 | 用途说明 |
| :--- | :--- | :--- |
| **PostgreSQL** | `15+`（推荐 `16`） | 存储独立 Schema `xiaoling` 下的 20 张核心业务表（原生 PL/pgSQL `uuid_generate_v7()`，无需安装额外 C 插件） |
| **Python & uv** | Python `3.10 ~ 3.12` + [`uv`](https://docs.astral.sh/uv/) | 运行 `xiaoling-server` 异步全双工语音网关与本地 ONNX / PyTorch 模型推理 |
| **FFmpeg & Opus** | 系统级 `ffmpeg` / `libopus` | 音频重采样与 16kHz / 60ms Opus 实时编解码（macOS: `brew install ffmpeg opus`；Ubuntu: `apt install ffmpeg libopus0 libopus-dev`） |
| **Node.js** | `20+`（含 `npm`） | 构建与运行 `xiaoling-admin` 管理控制台及浏览器 WebAssembly 硬件演练场 |
| **ESP-IDF** | `v6.1`（最低 `v6.0.1`） | （仅自行编译固件时需安装）编译与烧录 `xiaoling-esp32` 硬件端固件 |

---

## 2. 数据库初始化与安全基线 (`PostgreSQL`)

### 2.1 创建数据库并执行全量初始化脚本

假设已在 PostgreSQL 中创建数据库用户 `xiaoling` 与空数据库 `xiaoling`，在仓库根目录按顺序执行以下两个脚本：

```bash
# 1) 初始化全量表结构（自动创建独立 Schema xiaoling、uuid_generate_v7() 函数及 4 大域 20 张核心表）
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling \
  -f xiaoling-server/db/full/full_01_DDL.sql

# 2) 写入开源基础种子数据（基础字典、模型占位、默认智能体、Casbin RBAC 规则与初始管理员）
PGPASSWORD=<your_db_password> psql -h 127.0.0.1 -p 5432 -U xiaoling -d xiaoling \
  -f xiaoling-server/db/full/full_02_Seed_local.sql
```

### 2.2 默认超级管理员账号与首次登录改密（重要）

`full_02_Seed_local.sql` 内置了一个仅用于首次初始化登录的超级管理员账号：

- **默认邮箱**：`admin@example.com`
- **初始密码**：`123456`

> **安全强提醒**：将服务暴露至局域网或公网前，**请务必在首次登录 `xiaoling-admin` 后立即修改默认管理员密码**，或创建自有管理员账号后禁用 `admin@example.com`。

### 2.3 设备准入白名单字典 (`device_client_id`)

`xiaoling.sys_dictionaries` 表中通过 `dict_type = 'device_client_id'` 控制允许接入 `/dev/ota` 与 `/dev/ws` 的客户端类型标识（请求头 `Client-Id`）。种子脚本默认启用以下 3 项：

- `Public`：ESP32 开源固件默认携带的公共客户端标识
- `xiaoling-esp32`：自建私有固件常用的硬件客户端标识
- `xiaoling-web`：`xiaoling-admin` 内置浏览器仿真演练场（`Playground/`）标识

若你在自定义固件中修改了 `CONFIG_CLIENT_ID`，需同步在管理后台「系统字典」或 `xiaoling.sys_dictionaries` 表中新增对应的 `device_client_id` 记录并设为启用（`is_active = TRUE`），否则网关将拒绝握手。

---

## 3. 后端语音网关配置 (`xiaoling-server`)

`xiaoling-server` 采用 **“YAML 非机密全量配置 + 环境变量/机密文件注入”** 的两层配置机制，严禁在 YAML 中硬编码明文密码或私钥。

### 3.1 配置敏感环境变量 (`config/secrets.local.env`)

进入 `xiaoling-server` 目录并复制机密模板：

```bash
cd xiaoling-server
cp config/secrets.env.example config/secrets.local.env
```

编辑 `config/secrets.local.env`（容器化部署时可直接通过系统环境变量注入同名变量）：

| 环境变量名 | 是否必填 | 校验规则与用途说明 |
| :--- | :--- | :--- |
| `VOICEAI_DB_PASSWORD` | **必填** | PostgreSQL 数据库连接密码（未配置时启动直接 Fail-Fast 退出） |
| `VOICEAI_JWT_SECRET` | **必填** | 管理后台登录态 JWT 签名密钥，长度 **至少 32 字符**（可用 `openssl rand -hex 32` 生成） |
| `VOICEAI_DEVICE_AUTH_KEY` | **必填** | 硬件设备 `/dev/ws`、`/dev/vision` HMAC 鉴权密钥，长度 **至少 32 字符**，且 **严禁与 `VOICEAI_JWT_SECRET` 相同** |
| `VOICEAI_NOTIFY_API_KEY` | 按需 | 外部业务系统调用 `POST /dev/notify` 主动语音播报接口时的 `X-API-Key` 凭证 |
| `VOICEAI_SMTP_PASSWORD` | 按需 | SMTP 发信邮箱密码或客户端授权码（用于发送邮箱验证码） |
| `VOICEAI_AZURE_CLIENT_SECRET` | 按需 | 启用 Microsoft Entra ID 企业单点登录（SSO）时的应用客户端密钥 |

### 3.2 核心配置文件详解 (`config/config.yaml`)

默认基础配置位于 `xiaoling-server/config/config.yaml`（多环境部署可通过设置环境变量 `APP_ENV=dev` 或 `APP_ENV=prd` 自动叠加合并同目录下的 `config.{APP_ENV}.yaml` 与 `secrets.{APP_ENV}.env`）：

#### 1) 硬件网关下发端点 (`endpoints.*`) —— 实体 ESP32 联调必改项

```yaml
endpoints:
  websocket_url: "ws://192.168.1.100:8010/dev/ws"         # 请勿在真机联调时保留 localhost！
  notify_base_url: "http://192.168.1.100:8010/pbl/notify" # 供 ESP32 拉取主动通知音频的 HTTP 地址
  vision_url: ""                                          # 留空则默认使用网关内置 /dev/vision
```

> **常见踩坑提醒**：默认配置中的 `ws://localhost:8010/dev/ws` 仅适用于本机浏览器 `Playground` 演练场。**当接入实体 ESP32 开发板时，ESP32 会把服务端 `/dev/ota` 返回的 `websocket_url` 当作连接目标**——若仍为 `localhost`，ESP32 会尝试连接它自己导致连接失败。请务必改为宿主机局域网 IP（如 `ws://192.168.x.x:8010/dev/ws`）或公网反向代理域名（如 `wss://voice.example.com/dev/ws`）。

#### 2) 数据库连接 (`database.*`)

```yaml
database:
  host: "localhost"      # 可由环境变量 VOICEAI_DB_HOST 覆盖
  port: 5432             # 可由环境变量 VOICEAI_DB_PORT 覆盖
  user: "xiaoling"       # 可由环境变量 VOICEAI_DB_USER 覆盖
  password: ""           # 留空，统一由 VOICEAI_DB_PASSWORD 注入
  database: "xiaoling"   # 可由环境变量 VOICEAI_DB_NAME 覆盖
  schema_name: "xiaoling"# 可由环境变量 VOICEAI_DB_SCHEMA 覆盖
```

#### 3) 跨域与反向代理白名单 (`server.*`)

当 `xiaoling-admin` 通过独立域名（如 `https://portal.example.com`）部署时，需将该前端源站加入 `server.cors_allowed_origins`，并确保反向代理网段包含在 `server.trusted_proxies` 中：

```yaml
server:
  ip: "0.0.0.0"
  port: 8010
  skip_model_warmup: false   # 若仅使用云端 S2S/ASR/TTS 且未放置本地模型，可设为 true 跳过启动预热
  cors_allowed_origins:
    - "http://localhost:8019"
    - "https://portal.example.com"
```

#### 4) 内嵌 MQTT 主动通知网关 (`mqtt.*`)

若需向在线 ESP32 推送主动语音通知或紧急打断告警（`POST /dev/notify`），请开启内置 MQTT Broker 并将 `external_endpoint` 改为 ESP32 可达的宿主机地址：

```yaml
mqtt:
  enabled: true
  port: 2883
  bind: "0.0.0.0"
  external_endpoint: "192.168.1.100:2883"
```

### 3.3 本地离线语音模型权重放置 (`storage/models/`)

`config.yaml` 中 `storage.root_dir` 默认指向 `./storage`（可通过环境变量 `VOICEAI_STORAGE_ROOT_DIR` 指定宿主机持久化挂载目录）。为保证运行时零外网探测阻塞，后端默认开启离线模式（`HF_HUB_OFFLINE=1` / `MODELSCOPE_OFFLINE=1`），本地模型统一放置在 `{storage.root_dir}/models/` 下：

```text
xiaoling-server/storage/models/
├── snakers4_silero-vad/                     # [本地 VAD] Silero VAD ONNX 权重
│   └── src/silero_vad/data/silero_vad.onnx
├── SenseVoiceSmall/                         # [本地 ASR] 阿里 FunASR SenseVoiceSmall 多语种识别与情绪模型
│   ├── config.yaml
│   ├── model.pt
│   └── chn_jpn_yue_eng_ko_spectok.bpe.model
├── MeloTTS-Chinese/                         # [可选·本地 TTS] MeloTTS 中文离线语音合成权重
│   ├── config.json
│   └── checkpoint.pth
└── chinese-roberta-wwm-ext-large/           # [可选·MeloTTS 依赖] 中文 BERT 韵律特征模型
```

快速拉取常用本地模型命令示例（在 `xiaoling-server/` 目录下执行）：

```bash
mkdir -p storage/models

# 1) 拉取 Silero VAD (轻量级 CPU 毫秒级语音活动检测)
git clone --depth 1 https://github.com/snakers4/silero-vad.git storage/models/snakers4_silero-vad

# 2) 拉取 SenseVoiceSmall (通过 ModelScope 或 HuggingFace CLI)
uv run modelscope download --model iic/SenseVoiceSmall --local_dir storage/models/SenseVoiceSmall

# 3) [可选] 若使用本地离线 MeloTTS-Chinese (需先安装仓库自带 wheel: uv pip install wheels/melotts-0.1.2-py3-none-any.whl)
uv run huggingface-cli download myshell-ai/MeloTTS-Chinese --local-dir storage/models/MeloTTS-Chinese
uv run huggingface-cli download hfl/chinese-roberta-wwm-ext-large --local-dir storage/models/chinese-roberta-wwm-ext-large
```

> **纯云端轻量运行提示**：若你使用云端 TTS（如 Azure Speech、火山引擎、阿里云 CosyVoice）或端到端实时语音模型（`OpenAI-Realtime` / `Qwen-Omni-Realtime`），无需下载 `MeloTTS-Chinese`，只需在登录管理后台后将默认智能体的 TTS 槽位切换至云端模型即可。

### 3.4 安装依赖并启动后端服务

```bash
cd xiaoling-server
uv sync
uv run python main.py
```

启动成功后可访问健康检查端点验证：`curl http://127.0.0.1:8010/pbl/health`。

### 3.5 在管理后台配置云端大模型 API Key

种子数据中的云端模型（如 `OpenAI-GPT-4o-mini`、`DeepSeek-Chat`、`Azure-TTS-Xiaoxiao`、`OpenAI-Realtime`）均未包含任何密钥：
1. 登录 `xiaoling-admin` 管理控制台；
2. 进入 **「模型管理 (Model Providers)」**，编辑对应模型服务商，填入你的 `API URL` 与 `API Key`，点击「连通性测试」确认绿灯；
3. 进入 **「智能体管理 (Agents)」**，按需选择 **级联模式（VAD + ASR + LLM + TTS）** 或 **端到端实时模式（S2S）** 并保存立即生效。

---

## 4. 前端管理台与 Web 仿真演练场配置 (`xiaoling-admin`)

### 4.1 环境变量配置 (`.env`)

```bash
cd xiaoling-admin
cp .env.example .env
npm install
npm run dev
```

`.env` 参数说明：
- `VITE_API_BASE_URL`：本地开发或同域 Nginx 反代部署时**保持留空**（自动使用同源相对路径）；仅当前后端跨域分离部署时填写后端完整地址（如 `https://api.example.com`）。
- `VITE_DEV_PROXY_TARGET`：本地执行 `npm run dev`（默认端口 `8019`）时，Vite 开发服务器自动将 `/pbl`、`/usr`、`/adm`、`/dev`（含 WebSocket）反向代理至该地址（默认 `http://127.0.0.1:8010`）。

### 4.2 浏览器麦克风与摄像头安全上下文 (`Playground/` 必读)

`xiaoling-admin` 内置的「硬件仿真演练场」依赖浏览器 `navigator.mediaDevices.getUserMedia` 与 `AudioWorklet`：
- **本机开发**：通过 `http://localhost:8019` 或 `http://127.0.0.1:8019` 访问时，浏览器视为安全上下文（Secure Context），可直接授权使用麦克风、摄像头与 Sherpa-ONNX 离线唤醒。
- **局域网 / 公网部署**：若通过非回环地址（如 `http://192.168.x.x:8019` 或公网域名）访问，现代浏览器（Chrome / Edge / Safari）**强制要求启用 `HTTPS`（TLS 证书）**，否则浏览器会屏蔽 `navigator.mediaDevices` 导致演练场无法拾音。生产环境请使用 Nginx / Caddy / Ingress 配置 HTTPS 证书，并为 `/dev/ws` 开启 WebSocket `Upgrade` 头透传。

---

## 5.（可选）Microsoft Entra ID 企业单点登录 (SSO) 配置

系统除账号密码登录外，原生内置标准 OIDC / OAuth2 授权码模式的 **Microsoft Entra ID（原 Azure AD）单租户企业 SSO**。若不需要企业 SSO，保持相关字段为空即可（登录页会自动隐藏或禁用 SSO 入口）。

如需启用，按以下 3 步完成配置：

1. **在 Microsoft Entra ID 注册单租户应用**：
   - 登录 Azure Portal -> `Microsoft Entra ID` -> `App registrations` -> `New registration`；
   - **Supported account types** 选择 **Single tenant**（仅限本组织目录内账号）；
   - **Redirect URI**（平台选择 `Web`）添加：`http://localhost:8019/auth/callback`（以及生产环境域名 `https://<your-portal-domain>/auth/callback`）；
   - 在 `Certificates & secrets` 中创建 `New client secret` 并复制其 **Value**；记录概览页的 **Application (client) ID** 与 **Directory (tenant) ID**（标准 UUID 格式）。
2. **配置前端 `xiaoling-admin/.env`**：
   ```dotenv
   VITE_AZURE_TENANT_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
   VITE_AZURE_CLIENT_ID=yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy
   ```
3. **配置后端 `xiaoling-server/config/config.yaml` 与机密**：
   ```yaml
   azure_auth:
     tenant_id: "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" # 必须为合法单租户 UUID（禁止填 common / organizations）
     client_id: "yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy"
     redirect_uris:
       - "http://localhost:8019/auth/callback"
       - "https://<your-portal-domain>/auth/callback"
   ```
   并在 `xiaoling-server/config/secrets.local.env` 中填入：
   ```dotenv
   VOICEAI_AZURE_CLIENT_SECRET=<your_client_secret_value>
   ```

---

## 6. ESP32 硬件固件编译、配网与切换自建后端 (`xiaoling-esp32`)

### 6.1 两种接入模式说明：官方体验服 vs 自建私有后端

为降低硬件爱好者的上手门槛，开源仓库的 `xiaoling-esp32` 固件默认预置了官方公共体验网关地址：

| 模式 | OTA 地址 (`CONFIG_OTA_URL`) | 6 位绑定码激活方式 |
| :--- | :--- | :--- |
| **模式 A：直连官方体验服（默认开箱即用）** | 默认指向 `https://jw-xiaoling.temvo.com/dev/ota`（`Client-Id: Public`） | 无需部署后端。设备联网后屏幕显示 **体验服激活测试公众号二维码 + 6 位验证码**（无屏板卡会直接语音播报 6 位验证码），用手机微信扫码关注下方 **设备激活测试公众号** 并发送该 6 位数字，设备即自动激活进入对话态。 |
| **模式 B：切换至自建开源后端** | 改为你的自建地址（如 `http://192.168.1.100:8010/dev/ota` 或 `https://voice.example.com/dev/ota`） | 设备联网后播报并显示同一组 **6 位验证码**（无需理会屏幕上的默认公众号二维码）；打开你自建的 `xiaoling-admin` 管理后台 -> **「设备管理」->「添加/绑定设备」**，输入该 6 位数字点击确认即可立即解锁激活。 |

#### 官方体验服（模式 A）：设备激活测试公众号扫码与自助管理指令

在模式 A 下（特别是使用无屏幕开发板仅靠扬声器听取 6 位数字验证码时），可直接扫描下方 **设备激活测试公众号** 二维码，通过向测试公众号发送纯文本指令完成设备绑定、查询与解绑（欢迎同时关注官方公众号 **「AI杰克号」**（微信号：`jackyxywu`）获取项目更新）：

| 🔑 体验服激活测试号（发 6 位码绑定与管理） | 📲 微信公众号「AI杰克号」（欢迎关注） |
| :---: | :---: |
| <img src="./assets/wechat_mp_test_qrcode.jpg" width="160" alt="小灵体验服设备激活测试公众号二维码" /> | <img src="./assets/wechat_mp_qrcode.jpg" width="160" alt="AI杰克号微信公众号二维码" /> |

| 发送给公众号的文本消息 | 功能说明与行为逻辑 |
| :--- | :--- |
| **`123456`**（6 位数字验证码） | **绑定并激活设备**：发送设备屏幕显示或语音播报的 6 位数字（支持中间带空格如 `123 456`，验证码 10 分钟内有效），校验通过后设备屏幕自动解锁进入待命对话态。 |
| **`状态`**（或 `我的设备` / `设备` / `status`） | **查看已绑设备与配额**：返回当前微信号名下已绑定的所有设备序号、设备标识（MAC）、开发板型号，以及当前已用/最大可绑台数配额。 |
| **`解绑`**（或 `unbind`） | **快捷解绑（单设备）**：当名下仅绑定了 1 台设备时直接解除绑定；若名下有多台设备，公众号会列出带序号的设备清单提示指定目标。 |
| **`解绑 序号`** 或 **`解绑 设备MAC`** | **指定解绑（多设备）**：例如发送 `解绑 1`（或 `unbind 1`）或 `解绑 aa:bb:cc:dd:ee:ff`，精准解除本人名下对应设备的绑定关系以释放配额（仅允许操作本人微信号绑定的设备）。 |

### 6.2 切换 ESP32 连接自建后端的 3 种方法

任选以下最适合你工作流的方式即可：

1. **方式一：免重编固件，在热点配网页面直接填入（最快）**
   - 设备首次上电（或长按/重置清除配网进入热点配网模式 `WIFI_CONFIG_MODE`）时，手机连接设备发出的 `Xiaoling-XXXX` Wi-Fi 热点；
   - 在弹出的配网网页中配置家庭/办公 2.4GHz Wi-Fi 账号密码，并在高级设置 / OTA 地址栏直接填入自建后端地址 `http://<宿主机局域网IP>:8010/dev/ota`，保存重启即可（持久化保存在设备 NVS `wifi.ota_url` 中，优先级高于编译期默认值）。
2. **方式二：修改目标开发板 `config.json` 后使用一键打包脚本编译（推荐团队固化）**
   - 若使用 `scripts/build.py` 编译（例如 `ESP32-S3-BOX-3` 或 `bread-compact-wifi-lcd-240x240`），板级 `config.json` 中的 `sdkconfig_append` 会覆盖全局默认值。编辑对应板级配置（如 `xiaoling-esp32/main/boards/espressif/esp32-s3-box-3/config.json`）：
     ```json
     "sdkconfig_append": [
         "CONFIG_OTA_URL=\"http://192.168.1.100:8010/dev/ota\"",
         "CONFIG_CLIENT_ID=\"Public\""
     ]
     ```
   - 执行编译并烧录：
     ```bash
     source ~/.espressif/v6.1/esp-idf/export.sh
     cd xiaoling-esp32
     rm -f sdkconfig
     python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3
     idf.py -p <你的串口设备如 /dev/cu.usbmodem101> flash
     ```
3. **方式三：通过 `idf.py menuconfig` 图形界面修改**
   - 在 `xiaoling-esp32` 目录运行 `idf.py set-target esp32s3 && idf.py menuconfig`；
   - 进入 `Xiaoling Assistant` 菜单：
     - 修改 `Default OTA URL` 为自建服务端 `/dev/ota` 地址；
     - 按需修改或自定义 `Activation QR Code URL`（留空或改为自有指引链接）。

---

## 7. 端到端自检清单 (Checklist)

完成自建部署后，可按以下顺序快速排障验收：

- [ ] `GET http://<server-ip>:8010/pbl/health` 返回 HTTP `200` 且数据库连接正常；
- [ ] 登录 `xiaoling-admin` 后已修改默认管理员 `admin@example.com` 的初始密码 `123456`；
- [ ] 在「模型管理」中至少已配置好 1 个可用的 LLM（及云端/本地 ASR、TTS，或 1 个 S2S 实时语音模型）并通过连通性测试；
- [ ] 先在 `xiaoling-admin` 的 **「硬件演练场 (Playground)」** 点击开机，在「设备管理」输入 6 位码完成绑定并成功进行双向语音对话；
- [ ] 接入实体 ESP32 前，已确认 `xiaoling-server/config/config.yaml` 中的 `endpoints.websocket_url` 与 `endpoints.notify_base_url` **已改为宿主机局域网 IP 或公网域名（非 `localhost` / `127.0.0.1`）**，且宿主机防火墙已放行 TCP `8010`（及启用 MQTT 时的 `2883`）端口。
