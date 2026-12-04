# xiaoling-esp32 硬件端技术文档索引 (Hardware Documentation)

本文档归纳 `xiaoling-esp32`（AI小灵 ESP32 硬件前端固件）工程目录下的全部开发文档、板级驱动规格、系统定制指南与协议规范。

---

## 🏛 系统架构与深度定制指南 (Architecture & Customization Guides)

| 文档名称 | 对应文件地址 | 核心内容摘要 |
| :--- | :--- | :--- |
| **设备状态机与思考状态** | [`device-state-machine-thinking-guide.md`](./device-state-machine-thinking-guide.md) | 12 大运行状态、状态流转矩阵与 AI 思考状态（`kDeviceStateThinking`）深度设计。 |
| **屏幕显示与渲染架构** | [`display-system-guide.md`](./display-system-guide.md) | LVGL 9.5 屏幕渲染架构、状态标签、字幕滚屏、气泡展示与表情动画机制。 |
| **表情系统配置指南** | [`emotion-display-guide.md`](./emotion-display-guide.md) | 表情（Emoji/Emo）可见性、待机/开机显示策略与对话中表情响应。 |
| **赛博粤灵像素角色系统** | [`avatar-system-guide.md`](./avatar-system-guide.md) | “穗小灵”赛博木棉舞狮像素角色渲染、7 种生命周期动效与眼嘴运动学。 |
| **Flash 分区与生命周期** | [`flash-partition-system-guide.md`](./flash-partition-system-guide.md) | Flash 分区表（NVS, otadata, App, assets）、二进制打包与读写时序规范。 |
| **服务端协议与消息处理** | [`server-protocol-messaging-guide.md`](./server-protocol-messaging-guide.md) | 10 类入站 JSON 消息、全小写情绪映射、字模降级与 Opus 音频流处理。 |
| **MCP 设备端协议与架构** | [`mcp-guide.md`](./mcp-guide.md) | 设备端 `McpServer` 实现、`AddTool`、内置工具目录与自定义硬件外设 MCP 工具。 |

---

## 📑 硬件通信与外设协议文档

| 文档名称 | 对应文件地址 | 核心内容摘要 |
| :--- | :--- | :--- |
| **音频编解码与输入审计** | [`audio-codec-input-audit.md`](./audio-codec-input-audit.md) | ES8311 DAC、ES7210 ADC 硬件编解码、双麦阵列拾音与回声参考信号（AEC）审计。 |
| **ESP32 硬件端 MCP 协议** | [`mcp-protocol_zh.md`](./mcp-protocol_zh.md) · [`mcp-protocol.md`](./mcp-protocol.md) | 硬件端暴露的 MCP 工具定义、报文结构与执行规范。 |
| **MCP 工具使用说明** | [`mcp-usage_zh.md`](./mcp-usage_zh.md) · [`mcp-usage.md`](./mcp-usage.md) | 如何在硬件端调用与扩展外设控制工具。 |
| **设备主动通知协议** | [`notify.md`](./notify.md) | ESP32 接收云端主动通知、播放门铃音并通过 HTTP GET 异步拉取音频流的规范。 |
| **WebSocket 客户端协议** | [`websocket_zh.md`](./websocket_zh.md) · [`websocket.md`](./websocket.md) | 硬件端 WebSocket 通信与 Opus 音频流传输实现。 |
| **自定义硬件开发板适配** | [`custom-board_zh.md`](./custom-board_zh.md) · [`custom-board.md`](./custom-board.md) | 如何适配新的 ESP32-S3 / C3 / P4 硬件开发板、引脚定义与外设注册。 |
| **蓝牙配网指南 (BluFi)** | [`blufi_zh.md`](./blufi_zh.md) · [`blufi.md`](./blufi.md) | 硬件通过手机蓝牙进行 Wi-Fi 配网的协议与操作指引。 |
| **字库与字体推送** | [`glyph-push_zh.md`](./glyph-push_zh.md) · [`glyph-push.md`](./glyph-push.md) | 屏幕字库字形动态下发与推送规范。 |
| **代码与架构规范** | [`code_style_zh.md`](./code_style_zh.md) · [`code_style.md`](./code_style.md) | C/C++ 嵌入式编码规范与设计约束。 |

---

## 🎯 首要开发目标板指引
- **ESP32-S3-BOX-3**：
  - 源码板级驱动目录：`main/boards/espressif/esp32-s3-box-3/`
  - 编译命令：`python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3`
