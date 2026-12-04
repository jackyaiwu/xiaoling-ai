# MCP (Model Context Protocol) 架构与开发指南

本文档全面梳理 **AI小灵（XiaoLing）** 中关于 **MCP（模型上下文协议，Model Context Protocol）** 的技术架构、设备端实现原理、内置工具清单、自定义硬件工具添加方法以及第三方 MCP Server 的端云协同生态。

---

## 一、MCP 核心架构与角色定位

在小智 AI 系统中，MCP 协议采用标准 **JSON-RPC 2.0** 报文规范，并通过基础通信协议（WebSocket 或 MQTT）进行封装传输。

### 1. 角色分工架构图

```
                       +---------------------------------------+
                       |           大模型 (LLM / Agent)        |
                       +---------------------------------------+
                                           |
                                           v
                       +---------------------------------------+
                       |       小智后台 (MCP Host / Client)    |
                       +---------------------------------------+
                                     /           \
                                    /             \ (挂接海量第三方能力)
                                   v               v
            +--------------------------+     +-------------------------------+
            |  ESP32 设备 (MCP Server) |     |  第三方 MCP Server (云端服务)  |
            |  - self.set_volume       |     |  - 高德天气 / 降雨预警 MCP     |
            |  - self.set_brightness   |     |  - Home Assistant (全屋家电)  |
            |  - self.set_theme        |     |  - 飞书 / 谷歌日历日程 MCP     |
            |  - self.camera.take_photo|     |  - 联网搜索 / 股票 / 数据库   |
            +--------------------------+     +-------------------------------+
```

### 2. 为什么这样设计？
- **ESP32 端作为 MCP Server**：ESP32 算力与内存有限，专职负责将板载的物理硬件（音频 Codec、屏幕背光、摄像头、GPIO、传感器）封装并暴露为标准化工具。
- **云端作为 MCP Host / Client**：负责汇总和编排工具。大模型既能调用 ESP32 设备的硬件能力，又能同时调用云端的成千上万个第三方 MCP Server。

---

## 二、设备端 MCP Server 核心实现解析

代码位置：[`main/mcp_server.h`](../main/mcp_server.h) 与 [`main/mcp_server.cc`](../main/mcp_server.cc)。

### 1. 类型系统与数据结构

- **`Property`**：参数定义单元。
  - 支持类型：`kPropertyTypeBoolean`、`kPropertyTypeInteger`、`kPropertyTypeString`。
  - 支持数值上下限（`min_value` / `max_value`）、默认值（`default_value`）以及字符串最大长度（`max_length`）约束。
- **`PropertyList`**：参数容器，能自动生成符合标准的 JSON Schema (`inputSchema`)。
- **`ReturnValue` 与 `ToolResult`**：
  ```cpp
  using ReturnValue = std::variant<bool, int, std::string, cJSON*, ImageContent*>;
  using ToolResult = std::expected<ReturnValue, std::string>;
  using ToolCallback = std::function<ToolResult(const PropertyList&)>;
  ```
  支持返回布尔、整数、字符串、原生 cJSON 对象或 Base64 编码的图片。

### 2. 工具注册核心接口：`AddTool` vs `AddUserOnlyTool`

在 [`McpServer`](../main/mcp_server.h#L434-L437) 单例中提供两种注册方式：

```cpp
// 1. 面向 AI 大模型的公开工具
void AddTool(const std::string& name, const std::string& description,
             const PropertyList& properties, ToolCallback callback);

// 2. 用户 / 后台专用工具（大模型不可见）
void AddUserOnlyTool(const std::string& name, const std::string& description,
                     const PropertyList& properties, ToolCallback callback);
```

#### 两者对比：

| 接口 | 权限与可见性 | 典型应用场景 |
| :--- | :--- | :--- |
| **`AddTool`** | **对大模型完全可见**，进入大模型的系统提示词工具集，大模型可根据用户语音自主意图识别并调用。 | 调节音量、调节屏幕亮度、切换 UI 主题、摄像头拍照、开关灯光、电机控制等。 |
| **`AddUserOnlyTool`** | **对大模型隐藏**（JSON 会被标记 `audience: ["user"]`）。只有后台传递 `withUserTools=true` 才能获取。大模型不会自主调用。 | 涉及高危或管理性质的操作：重启设备 (`self.reboot`)、OTA 升级 (`self.upgrade_firmware`)、截屏上传等。 |

### 3. 底层调用与线程安全调度

当大模型下发 `tools/call` 请求时，[`McpServer::DoToolCall`](../main/mcp_server.cc#L564-L627) 的处理流程：
1. **参数校验**：依据 `PropertyList` 规则自动校验参数类型、必填项与取值范围。
2. **线程切换**：通过 `Application::GetInstance().Schedule(...)` 将工具回调调度到主任务（Main Event Loop）线程执行，杜绝跨线程操作硬件产生竞态。
3. **结果封装**：执行完毕后自动组装成标准 JSON-RPC 结果返回给大模型。

---

## 三、内置 MCP 工具清单

系统启动时，由 `McpServer::AddCommonTools()` 与 `AddUserOnlyTools()` 自动初始化以下内置工具：

### 1. AI 可调用的通用工具 (Common Tools)

| 工具名称 | 参数 | 说明 |
| :--- | :--- | :--- |
| **`self.get_device_status`** | 无 | 查询设备实时状态（音量、亮度、电量、网络等）。大模型常以此作为控制硬件的先验步骤。 |
| **`self.audio_speaker.set_volume`** | `volume`: 整数 (0 ~ 100) | 调节扬声器输出音量。 |
| **`self.screen.set_brightness`** | `brightness`: 整数 (0 ~ 100) | 调节屏幕背光亮度（仅在具备背光硬件的设备生效）。 |
| **`self.screen.set_theme`** | `theme`: 字符串 (`"light"` 或 `"dark"`) | 切换屏幕 UI 主题风格（在使能 LVGL 的设备生效）。 |
| **`self.camera.take_photo`** | `question`: 字符串（提问内容） | 唤起板载摄像头拍照，并回传图像分析结果（仅在具备摄像头硬件的设备生效）。 |

### 2. 用户 / 运维管理工具 (User-Only Tools)

| 工具名称 | 参数 | 说明 |
| :--- | :--- | :--- |
| **`self.get_system_info`** | 无 | 返回系统遥测信息（堆内存剩余、Flash 空间、芯片温度、开机运行时间）。 |
| **`self.reboot`** | 无 | 延时 1 秒后软重启设备。 |
| **`self.upgrade_firmware`** | `url`: 固件 bin 地址 | 执行 HTTP OTA 远程固件下载与更新。 |
| **`self.screen.get_info`** | 无 | 查询屏幕宽度、高度及是否为单色屏。 |
| **`self.screen.snapshot`** | `url`: 接收接口<br>`quality`: 1~100 | 将当前显示画面截取为 JPEG 并 POST 上传。 |
| **`self.screen.preview_image`** | `url`: 图片地址 | 下载指定 URL 图片并在屏幕中央弹窗预览。 |
| **`self.assets.set_download_url`** | `url`: 资源包地址 | 动态写入 assets 分区的下载源地址。 |

---

## 四、如何添加自定义硬件控制工具（实操指南）

如果您要在开发板上外接传感器、继电器、RGB 灯带或舵机，并在大模型中实现语音控制，**标准实现路径如下**：

### 步骤说明
在开发板实现文件（例如 [`main/boards/espressif/esp32-s3-box-3/esp_box3_board.cc`](../main/boards/espressif/esp32-s3-box-3/esp_box3_board.cc)）的 `InitializeTools()` 方法中，调用 `AddTool`：

```cpp
void InitializeTools() {
    auto& mcp_server = McpServer::GetInstance();

    // 示例 1：无参数工具 —— 获取温湿度数据
    mcp_server.AddTool(
        "self.environment.get_temperature",
        "Get the ambient temperature and humidity in the room.",
        PropertyList(),
        [this](const PropertyList&) -> ReturnValue {
            float temp = 25.5f; // 此处调用硬件传感器驱动读取
            return "Current temperature is " + std::to_string(temp) + " Celsius.";
        }
    );

    // 示例 2：带参数工具 —— 控制外接继电器/开关
    mcp_server.AddTool(
        "self.switch.set_state",
        "Turn on or off the power switch/relay.",
        PropertyList({
            Property("state", kPropertyTypeBoolean, false /*默认关闭*/)
        }),
        [this](const PropertyList& properties) -> ReturnValue {
            bool state = properties["state"].value<bool>();
            gpio_set_level(RELAY_GPIO, state ? 1 : 0);
            return state ? "Switch is now ON" : "Switch is now OFF";
        }
    );
}
```

---

## 五、第三方 MCP Server 生态与端云协同

### 1. 第三方 MCP 运行在哪里？
- **不在 ESP32 上运行**：第三方的网络型 MCP（如天气、智能家居 Home Assistant、高德地图、搜索、Bilibili、GitHub 等）基于 Node.js 或 Python 开发，运行在**小智的云端服务器 / 私有化网关**中。
- **统一聚合**：小智服务端作为 MCP Host，同时对接 ESP32 设备的本地工具（`self.*`）和云端第三方 MCP 工具（如 `weather.*`、`homeassistant.*`）。

### 2. 优质第三方 MCP 资源库
- **[Smithery.ai](https://smithery.ai)**：全球最大、最全面的 MCP 注册中心，支持检索与一键集成。
- **[Glama MCP Directory](https://glama.ai/mcp/servers)**：官方与社区精选的 MCP 工具目录。
- **[GitHub: Awesome-MCP-Servers](https://github.com/punkpeye/awesome-mcp-servers)**：开源 MCP 工具合集。

### 3. 端云联动典型案例

> **场景**：“小智，帮我查查今天北京冷不冷，冷的话把我的小智主题切换成暗黑模式。”
>
> 1. 大模型识别意图，首先调用 **第三方天气 MCP**（`weather.get_temperature`）获取气温数据为 2°C；
> 2. 大模型通过条件逻辑判断偏冷，紧接着调用 **ESP32 端侧 MCP**（`self.screen.set_theme(theme="dark")`）；
> 3. ESP32 屏幕执行切肤，小智语音反馈：“今天北京气温仅 2 度，比较寒冷，已为您把屏幕切换为暗黑模式。”
