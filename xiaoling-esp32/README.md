# XiaoLing ESP32 Firmware (小灵智能硬件嵌入式固件)

`xiaoling-esp32` 是 [`XiaoLing`](../README.md) 智能硬件全栈系统的嵌入式硬件端 C/C++ 固件（基于 [78/xiaozhi-esp32](https://github.com/78/xiaozhi-esp32) 以 [MIT License](./LICENSE) 二次开发演进），无缝对接 [`xiaoling-server`](../xiaoling-server) 全双工语音网关与 [`xiaoling-admin`](../xiaoling-admin) 管理控制台。

---

## ✨ 核心特性

- **🎙️ 全双工流式语音与硬件打断**：基于 16kHz / 60ms Opus 实时音频流，配合硬件级回声消除（AEC）与乐鑫 `ESP-SR` 本地离线语音唤醒，支持边听边说随时自然打断。
- **📲 6 位动态配对码与扫码激活**：设备联网后自动向 `/dev/ota` 探测并展示 6 位动态绑定码与二维码指引，支持在官方公众号或自建 `xiaoling-admin` 控制台一键绑定激活。
- **🎨 屏幕交互与像素角色系统**：基于 `LVGL 9.5` 构建多分辨率屏幕渲染架构，内置对话字幕滚屏、多情绪表情响应、“穗小灵”像素角色动效及服务端动态缺字字模推送（`glyph_push`）。
- **📢 MQTT 主动语音通知与插播**：支持订阅服务端 `2883` 端口 MQTT 广播信令，接收外部系统主动下发的排队语音播报与紧急告警拉流播放。
- **🧩 设备端 MCP 外设控制**：内置硬件端 `McpServer`，允许云端大模型按需安全调用设备音量调节、屏幕亮度、灯光、GPIO 外设与传感器状态查询工具。
- **🔌 多芯片与多板卡生态支持**：要求 **ESP-IDF v6.1**（最低 `v6.0.1`），支持 ESP32-S3、ESP32-P4、ESP32-C3、ESP32-C5、ESP32-C6 等平台及百余款主流开源开发板（当前首要维护与验证目标板为 **乐鑫 ESP32-S3-BOX-3**）。

---

## 🚀 开发环境与编译烧录

### 1. 环境准备

- **ESP-IDF**：请安装 **ESP-IDF v6.1**（最低要求 `v6.0.1`，不再兼容 ESP-IDF 5.x）
- **开发工具**：推荐 VS Code / Cursor 配合官方 ESP-IDF 插件（macOS / Linux 编译体验最佳）

### 2. 编译与烧录固件（以 `ESP32-S3-BOX-3` 为例）

```bash
# 激活 ESP-IDF v6.1 环境变量后执行
cd xiaoling-esp32

# 使用一键打包构建脚本编译目标开发板
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3

# 连接开发板串口并烧录监听日志
idf.py -p <你的串口设备如 /dev/cu.usbmodem101> flash monitor
```

---

## 🔄 接入模式：官方体验服 vs 自建开源后端

固件默认预置了开箱体验地址（`CONFIG_OTA_URL="https://jw-xiaoling.temvo.com/dev/ota"`，`CONFIG_CLIENT_ID="Public"`）。若你部署了自己的 [`xiaoling-server`](../xiaoling-server)，可通过以下任一方式将设备指向自建服务端（完整图文排障说明详见 **[《全栈部署与配置指南 - 第 6 节》](../docs/SETUP_AND_CONFIGURATION_GUIDE.md#6-esp32-硬件固件编译配网与切换自建后端-xiaoling-esp32)**）：

1. **免重编配网页面直填（最快）**：设备进入 `Xiaoling-XXXX` 热点配网模式时，在手机配网网页中填入 2.4GHz Wi-Fi 信息及自建 OTA 地址 `http://<宿主机局域网IP>:8010/dev/ota`（写入 NVS `wifi.ota_url`，优先级最高）。
2. **修改板级 `config.json` 固化编译**：在 `main/boards/<厂商>/<开发板>/config.json` 的 `sdkconfig_append` 中设置 `"CONFIG_OTA_URL=\"http://<宿主机局域网IP>:8010/dev/ota\""` 后删除旧 `sdkconfig` 重新执行 `scripts/build.py`。
3. **通过 `menuconfig` 修改**：执行 `idf.py menuconfig` -> `Xiaoling Assistant` -> 修改 `Default OTA URL` 与 `Client ID`。

> **重要避坑**：接入实体 ESP32 开发板时，请确保自建后端 `xiaoling-server/config/config.yaml`（或根目录 `.env`）中的 `websocket_url` 已改为 ESP32 可访问的宿主机局域网 IP 或公网域名，切勿保留 `localhost`！

---

## 📚 硬件端详细开发文档

全部固件架构、状态机、屏幕渲染、MCP 扩展与自定义开发板移植文档均归档于 [`docs/`](./docs/README.md) 目录：

- **[硬件端技术文档总索引 (`docs/README.md`)](./docs/README.md)**
- [设备状态机与思考状态设计](./docs/device-state-machine-thinking-guide.md) · [LVGL 9.5 屏幕渲染架构](./docs/display-system-guide.md) · [像素角色系统](./docs/avatar-system-guide.md)
- [服务端协议与消息处理](./docs/server-protocol-messaging-guide.md) · [设备主动通知协议](./docs/notify.md) · [硬件端 MCP 协议与扩展指南](./docs/mcp-guide.md)
- [自定义开发板适配指南](./docs/custom-board_zh.md) · [音频编解码与 AEC 审计](./docs/audio-codec-input-audit.md) · [Flash 分区规范](./docs/flash-partition-system-guide.md)

---

## 📄 开源许可证与致谢

本目录源码遵循 **[MIT License](./LICENSE)** 发布：
- 感谢上游开源项目 [78/xiaozhi-esp32](https://github.com/78/xiaozhi-esp32) 原作者与社区贡献者奠定的优秀嵌入式工程基础；
- 编译期拉取的乐鑫语音识别与音频组件（`ESP-SR`、`esp_audio_codec` 等）遵循乐鑫硬件限定协议，仅限运行于乐鑫（Espressif）芯片产品上；内置唤醒词相关品牌权利归各自所有权人所有。
