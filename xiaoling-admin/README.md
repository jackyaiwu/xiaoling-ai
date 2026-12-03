# XiaoLing Admin Portal (小灵硬件管理台 & ESP32 仿真演练场)

`xiaoling-admin` 是 `XiaoLing` 智能硬件全栈系统的管理控制台与烧录前全协议 Web 仿真平台，直接对接 [`xiaoling-server`](../xiaoling-server) 语音网关后端。

---

## 🛠️ 技术栈选型

- **核心框架**: React 19 + TypeScript + Vite 6
- **样式系统**: Tailwind CSS v4 (`@theme`，原生深浅主题自适应)
- **路由管理**: React Router 7
- **端侧语音与唤醒仿真**: WebAssembly Opus 60ms 编解码 + Sherpa-ONNX 浏览器离线唤醒引擎

---

## 🧭 核心业务模块

1. **📊 控制台概览 (`/`)**
   - 硬件设备在线状态、待配对雷达统计、AI 智能体与多模态模型服务商总览。
2. **📱 硬件设备与通知管理 (`/devices`)**
   - **待配对设备雷达**: 实时监听 ESP32 硬件或演练场上报的 6 位动态配对码，一键激活绑定。
   - **已绑定设备资产**: 设备 MAC/ID、智能体挂载切换、在线状态、解绑与主动语音通知下发。
3. **🤖 全模态模型与智能体 (`/ai/providers`, `/ai/agents`)**
   - **多槽位动态热切换**: 支持为每个智能体独立配置 `VAD`、`ASR`、`LLM`、`TTS`、`S2S`、`VLM` 模型服务商及欢迎语/告别语缓存预热。
4. **🧪 ESP32 烧录前硬件仿真演练场 (`/playground/hardware-test`)**
   - 免刷物理板卡，直接在浏览器复刻 `/dev/ota` 探测、6 位码激活、`/dev/ws` 16kHz/60ms Opus 全双工推流、离线唤醒打断（`abort`）、全小写情绪反馈与 `/dev/vision` 摄像头视觉抓拍。
5. **⚙️ 权限与系统治理 (`/system/*`)**
   - **Casbin RBAC 权限管理**: 受控 API 端点同步、角色策略与管理员账户授权。
   - **系统配置与数据字典**: `sys_settings` 热更参数与 `sys_dictionaries` 通用字典维护。

---

## 🚀 启动与构建

```bash
cd xiaoling-admin

# 安装依赖
npm install

# 启动本地开发服务 (默认端口 8019，自动代理至 http://127.0.0.1:8010)
npm run dev

# 生产打包 (输出至 dist/)
npm run build
```
