# 设备状态机与 AI 思考状态改造指南 (Device State Machine & Thinking State Guide)

本文档针对 **AI小灵（XiaoLing）** 的系统级设备状态机（`DeviceStateMachine`）进行全方位解析，详细对比**当前状态转换机制**与**引入 `kDeviceStateThinking`（AI 思考/工具执行）后的全新状态转移机制**，并提供清晰的 State Flow Diagram 与落地改造方案。

---

## 一、概述与改造背景

### 1.1 现状与交互痛点
在当前的对话流程中，从用户说完话到 AI 真正开始语音播放（TTS）之间，存在一个**明显的交互真空期**：
1. **用户说话结束**：服务端完成 ASR（语音识别），回传 `{"type": "stt", "text": "..."}`，设备显示用户文本气泡。
2. **AI 推理与工具执行**：服务端大模型进行思考，或通过 MCP 下发硬件工具调用指令 `{"type": "mcp", "method": "tools/call", ...}`，设备执行硬件操作并回传结果，大模型继续生成回复文字。
3. **TTS 语音合成与下发**：服务端生成首个音频分片并发送 `{"type": "tts", "state": "start"}`。

**在这个长达 1 ~ 4 秒（甚至更长）的过程中：**
- 自动断句模式（Auto Mode）下，设备状态依然保持为 `kDeviceStateListening`（状态栏显示“聆听中...”），但用户早已停止说话，界面毫无动态反馈；
- 按键模式下，按键松开后设备直接跳回 `kDeviceStateIdle`（状态栏显示“待命”或时间），看起来如同会话被挂断；
- 穗小灵像素头像底层明明预留了精美的思考动画 `AVATAR_MODE_THINKING`（金色粒子围绕旋转、挑眉），但完全未被激活。
- **用户体感**：由于没有声音、界面又停在“聆听”或“待命”，会误以为设备卡死、网络丢包或指令被忽略。

### 1.2 改造目标
引入正式的系统状态 **`kDeviceStateThinking`**，使设备在“用户表达完毕”与“AI 出声表达”之间，拥有明确的系统级思考状态，联动顶部状态栏提示“思考中...”与穗小灵金色粒子动效，并在 MCP 执行期间提供清晰的交互反馈。

---

## 二、当前现存状态机架构 (Current State Machine)

当前系统定义在 [`main/device_state.h`](../main/device_state.h) 与 [`main/device_state_machine.cc`](../main/device_state_machine.cc) 中，包含 **12 种合法状态**。

### 2.1 现存状态全景对照表

| 序号 | 状态枚举 (`DeviceState`) | 状态语义 | 允许流向的目标状态 (`to`) | 触发条件与代码位置 | 状态栏显示 | 穗小灵头像模式 |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `kDeviceStateUnknown` | 未知初始态 | `Starting` | 上电开机，`Application::Start()` | - | - |
| 2 | `kDeviceStateStarting` | 外设初始化中 | `WifiConfiguring`<br>`Activating` | • 首次开机无配网信息或长按 Boot 键<br>• Wi-Fi 连网成功 (`HandleNetworkConnectedEvent`) | `等待网络...` | `BOOT` (黄色待机) |
| 3 | `kDeviceStateWifiConfiguring` | 配网模式 | `Activating`<br>`AudioTesting` | • BluFi / Web 配网完成并连接 Wi-Fi<br>• 按键触发音频回环测试 | `配网模式` | `OFF` (紫灰静息闭眼) |
| 4 | `kDeviceStateAudioTesting` | 硬件回路自测 | `WifiConfiguring` | 音频自测完成退出 | `音频测试...` | `BOOT` |
| 5 | `kDeviceStateActivating` | 设备激活/OTA自检 | `Upgrading`<br>`Idle`<br>`WifiConfiguring` | • 发现新固件 (`NeedUpgrade`)<br>• 激活完成 (`MAIN_EVENT_ACTIVATION_DONE`)<br>• 激活超时/失败重配 | `激活设备` / `检查新版本...` | `BOOT` |
| 6 | `kDeviceStateUpgrading` | 固件 OTA 升级中 | `Idle`<br>`Activating` | • 固件刷写完成重启或失败退出<br>• 资源包更新完成 | `OTA 升级` | `BOOT` |
| 7 | `kDeviceStateIdle` | 待命等待唤醒 | `Connecting`<br>`Listening`<br>`Speaking`<br>`Notifying`<br>`Upgrading`<br>`WifiConfiguring` | • 唤醒词命中 / 点击对话键<br>• 按住说话模式 (`ManualStop`)<br>• 服务端下发语音播放<br>• 服务端异步推送通知 (`notify`)<br>• 远程升级指令 / 长按配网 | `待命` (或当前时间 `12:30`) | `IDLE` (绿色呼吸/眨眼) |
| 8 | `kDeviceStateConnecting` | 建立会话连接 | `Listening`<br>`Idle` | • 协议握手成功 (`hello` 确认)<br>• 握手失败或连接超时 | `连接中...` | `THINKING` *(仅此处占用几十毫秒)* |
| 9 | `kDeviceStateListening` | 采集麦克风输入 | **`Speaking`**<br>`Idle` | • **服务端返回 `tts: start` 开始播放**<br>• 松开按键 / 静音超时 / 用户取消 | `聆听中...` | `LISTENING` (蓝色波形动效) |
| 10 | `kDeviceStateSpeaking` | 播放 TTS 回复 | `Listening`<br>`Idle` | • 服务端下发 `tts: stop`<br>• 唤醒词打断 (Barge-in) 或按键打断 | `说话中...` | `SPEAKING` (粉色张嘴动效) |
| 11 | `kDeviceStateNotifying` | 播放通知铃声 | `Idle` | 铃声播完或被用户打断 | `说话中...` | `SPEAKING` |
| 12 | `kDeviceStateFatalError` | 致命硬件故障 | *(无出边)* | 硬件不可逆错误（不可恢复） | `错误` | `ERROR` (红色受惊) |

---

### 2.2 现存状态转换流向图 (Current State Flow Diagram)

```mermaid
stateDiagram-v2
    [*] --> Unknown
    Unknown --> Starting

    Starting --> WifiConfiguring: 未配网/长按配网键
    Starting --> Activating: Wi-Fi 已连通

    WifiConfiguring --> AudioTesting: 触发音频自测
    AudioTesting --> WifiConfiguring: 退出自测
    WifiConfiguring --> Activating: 配网成功并联网

    Activating --> Upgrading: 发现新固件版本
    Activating --> Idle: 激活完成
    Activating --> WifiConfiguring: 激活失败/重连

    Upgrading --> Idle: 升级失败退出
    Upgrading --> Activating: 资源更新完毕

    Idle --> Connecting: 唤醒词触发 / 建立音频通道
    Idle --> Listening: 手动按键说话
    Idle --> Speaking: 服务端主动下发语音
    Idle --> Notifying: 服务端推送异步通知
    Idle --> WifiConfiguring: 长按重新配网
    Idle --> Upgrading: 收到远程升级命令

    Connecting --> Listening: WebSocket/UDP握手成功
    Connecting --> Idle: 连接失败/超时

    Listening --> Speaking: 收到 tts.start (直接出声)
    Listening --> Idle: 用户取消 / 超时挂断

    Speaking --> Listening: 收到 tts.stop (自动对话模式)
    Speaking --> Idle: 收到 tts.stop (手动按键模式) / 打断退出

    Notifying --> Idle: 通知播放完毕 / 打断退出

    Starting --> FatalError: 硬件初始化严重失败
    FatalError --> [*]
```

> [!WARNING]
> **当前流向的缺陷**：在 `Listening` 与 `Speaking` 之间只有一条直接转移路径 `Listening --> Speaking`。一旦大模型推理慢或调用 MCP 工具，系统在等待期仍处于 `Listening`，缺乏任何“思考”反馈。

---

## 三、修改后状态机设计 (Proposed State Machine with `Thinking`)

在方案 B 中，我们将 **`kDeviceStateThinking`** 正式增补到系统状态集中，赋予其明确的系统行为和界面动效。

### 3.1 新增状态与转移规则定义表

| 转换路径 (`from -> to`) | 触发条件与事件来源 | 系统行为与音频管线 | 界面与动效表现 |
| :--- | :--- | :--- | :--- |
| **`Listening -> Thinking`** | • 收到服务端 `{"type": "stt"}` 消息（语音识别完毕）<br>• 收到服务端 `{"type": "mcp"}` 消息（触发工具执行）<br>• 本地 VAD 检测到用户静音结束 | • 停止向服务端编码上传音频<br>• 保持音频会话通道开启<br>• 允许唤醒词打断（AFE WakeNet 待命） | • 状态栏显示：**`思考中...`**<br>• 穗小灵切换至：**`AVATAR_MODE_THINKING`**（金色粒子快速旋转、挑眉微眯） |
| **`Thinking -> Speaking`** | • 收到服务端 `{"type": "tts", "state": "start"}`<br>• 首个 Opus 解码包入队准备播放 | • 启动解码器 `ResetDecoder()`<br>• 音频流写入播放队列 | • 状态栏显示：**`说话中...`**<br>• 穗小灵切换至：**`AVATAR_MODE_SPEAKING`**（粉色张嘴动效） |
| **`Thinking -> Listening`** | • 用户在思考期间发声打断（Barge-in 重新发问）<br>• 服务端要求补充信息再次倾听 | • 重新开启音频采集与 Opus 编码发送 | • 状态栏切回：**`聆听中...`**<br>• 穗小灵切回：**`AVATAR_MODE_LISTENING`** |
| **`Thinking -> Idle`** | • 思考超时（120秒超时断连）<br>• 用户按键挂断<br>• 服务端发生错误中断会话 | • 关闭音频传输通道，降低功耗模式 | • 状态栏恢复：**`待命`** (显示时间)<br>• 穗小灵恢复：**`AVATAR_MODE_IDLE`** (绿色呼吸) |
| **`Idle -> Thinking`** | • 收到服务端下发的纯文本任务（免语音交互直接请求设备推理或执行 MCP） | • 唤醒系统执行任务 | • 状态栏显示：**`思考中...`** |

---

### 3.2 修改后状态转换流向图 (Modified State Flow Diagram with `Thinking`)

```mermaid
stateDiagram-v2
    [*] --> Unknown
    Unknown --> Starting

    Starting --> WifiConfiguring: 未配网/长按配网键
    Starting --> Activating: Wi-Fi 已连通

    WifiConfiguring --> AudioTesting: 触发音频自测
    AudioTesting --> WifiConfiguring: 退出自测
    WifiConfiguring --> Activating: 配网成功并联网

    Activating --> Upgrading: 发现新固件版本
    Activating --> Idle: 激活完成
    Activating --> WifiConfiguring: 激活失败/重连

    Upgrading --> Idle: 升级失败退出
    Upgrading --> Activating: 资源更新完毕

    Idle --> Connecting: 唤醒词触发 / 建立通道
    Idle --> Listening: 手动按键说话
    Idle --> Thinking: 接收到直接指令/后台任务
    Idle --> Speaking: 服务端主动下发语音
    Idle --> Notifying: 服务端推送异步通知
    Idle --> WifiConfiguring: 长按重新配网
    Idle --> Upgrading: 收到远程升级命令

    Connecting --> Listening: 握手成功开始倾听
    Connecting --> Idle: 连接失败/超时

    Listening --> Thinking: STT完成 / MCP调用 / VAD停录
    Listening --> Speaking: 极速回复 (跳过思考直接发声)
    Listening --> Idle: 用户取消 / 超时挂断

    Thinking --> Speaking: 收到 tts.start (TTS 首包开始播放)
    Thinking --> Listening: 用户打断重新发问 / 请求补充
    Thinking --> Idle: 思考超时 / 异常中断 / 用户按键退出

    Speaking --> Listening: 收到 tts.stop (多轮连续对话)
    Speaking --> Thinking: 说话被用户打断再次思考
    Speaking --> Idle: 收到 tts.stop (单轮对话结束) / 打断退出

    Notifying --> Idle: 通知播放完毕 / 打断退出

    Starting --> FatalError: 硬件初始化严重失败
    FatalError --> [*]
```

---

### 3.3 状态转移矩阵对比表 (Transition Matrix Comparison)

下表展示了核心交互状态在修改前后的转移权限差异：

| 源状态 | 目标状态（修改前） | 目标状态（修改后方案 B） | 变动说明 |
| :--- | :--- | :--- | :--- |
| **`Idle`** | `Connecting`, `Listening`, `Speaking`, `Notifying`, `Activating`, `Upgrading`, `WifiConfiguring` | `Connecting`, `Listening`, **`Thinking`**, `Speaking`, `Notifying`, `Activating`, `Upgrading`, `WifiConfiguring` | 新增允许从待命直接切入思考（支持纯文本或异步后台 MCP 调度） |
| **`Listening`** | `Speaking`, `Idle` | **`Thinking`**, `Speaking`, `Idle` | **核心变动**：优先切入 `Thinking`，保留直接进入 `Speaking` 的通道以兼容极速响应 |
| **`Thinking`** *(新增)* | *(不存在)* | **`Speaking`**, **`Listening`**, **`Idle`** | **完整支持思考生命周期**：出声 -> 说话；打断 -> 重新听；超时/挂断 -> 待命 |
| **`Speaking`** | `Listening`, `Idle` | `Listening`, **`Thinking`**, `Idle` | 支持在播放过程中被打断后立即转入思考 |

---

## 四、方案 B 涉及代码落地修改清单

### 1. [`main/device_state.h`](../main/device_state.h)
在枚举中新增 `kDeviceStateThinking`：
```cpp
enum DeviceState {
    kDeviceStateUnknown,
    kDeviceStateStarting,
    kDeviceStateWifiConfiguring,
    kDeviceStateIdle,
    kDeviceStateConnecting,
    kDeviceStateListening,
    kDeviceStateThinking,      // <--- 新增 AI 思考与工具调用状态
    kDeviceStateSpeaking,
    kDeviceStateNotifying,
    kDeviceStateUpgrading,
    kDeviceStateActivating,
    kDeviceStateAudioTesting,
    kDeviceStateFatalError
};
```

### 2. [`main/device_state_machine.cc`](../main/device_state_machine.cc)
1. 扩展 `STATE_STRINGS` 字符串数组：加入 `"thinking"`。
2. 更新 `IsValidTransition` 校验逻辑：
```cpp
case kDeviceStateIdle:
    return to == kDeviceStateConnecting ||
           to == kDeviceStateListening ||
           to == kDeviceStateThinking ||     // 新增
           to == kDeviceStateSpeaking || ...;

case kDeviceStateListening:
    return to == kDeviceStateThinking ||     // 新增
           to == kDeviceStateSpeaking ||
           to == kDeviceStateIdle;

case kDeviceStateThinking:                   // 新增分支
    return to == kDeviceStateSpeaking ||
           to == kDeviceStateListening ||
           to == kDeviceStateIdle;

case kDeviceStateSpeaking:
    return to == kDeviceStateListening ||
           to == kDeviceStateThinking ||     // 新增
           to == kDeviceStateIdle;
```

### 3. [`main/assets/lang_config.h`](../main/assets/lang_config.h)
增补多语言文案常量：
```cpp
namespace Strings {
    ...
    constexpr const char* THINKING = "思考中...";
    ...
}
```

### 4. [`main/application.cc`](../main/application.cc)
1. **状态响应处理（`HandleStateChangedEvent()`）**：
```cpp
case kDeviceStateThinking:
    display->SetStatus(Lang::Strings::THINKING);
    display->SetAvatarMode(AVATAR_MODE_THINKING);   // 触发穗小灵金色粒子旋转动效
    audio_service_.EnableVoiceProcessing(false);    // 暂停录音编码上传
    audio_service_.EnableWakeWordDetection(true);   // 保持唤醒词打断能力
    break;
```

2. **协议消息触发逻辑（`OnIncomingJson`）**：
- **收到 STT（语音输入结束）**：
  ```cpp
  } else if (strcmp(type->valuestring, "stt") == 0) {
      ...
      if (GetDeviceState() == kDeviceStateListening) {
          SetDeviceState(kDeviceStateThinking);
      }
  ```
- **收到 MCP 工具调用**：
  ```cpp
  } else if (strcmp(type->valuestring, "mcp") == 0) {
      if (GetDeviceState() == kDeviceStateListening) {
          SetDeviceState(kDeviceStateThinking);
      }
      auto payload = cJSON_GetObjectItem(root, "payload");
      if (cJSON_IsObject(payload)) {
          McpServer::GetInstance().ParseMessage(payload);
      }
  ```
- **收到 TTS 开始播放**：
  ```cpp
  } else if (strcmp(type->valuestring, "tts") == 0) {
      ...
      if (strcmp(state->valuestring, "start") == 0) {
          Schedule([this]() {
              aborted_ = false;
              SetDeviceState(kDeviceStateSpeaking);
          });
      }
  ```

---

## 五、方案优势与验证要点

1. **彻底告别卡死感**：用户一闭麦、STT 一出，屏幕立刻显示“思考中...”，穗小灵立刻进入金色旋转粒子动效，即使大模型推理思考 2~4 秒或执行复杂 MCP 工具，用户体验完全丝滑连贯。
2. **打断保护健全**：在 `Thinking` 状态下仍保持 `EnableWakeWordDetection(true)`，允许用户随时插话打断当前思考。
3. **架构语义完整**：未来任何需要根据设备状态联动的功能（如 LED 灯带、功耗管理策略等），都能直接读取 `kDeviceStateThinking`，具备极佳的工程扩展性。
