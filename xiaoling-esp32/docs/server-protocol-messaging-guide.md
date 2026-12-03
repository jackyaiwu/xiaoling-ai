# 服务端通信协议与下发数据结构指南 (Server Protocol & Messaging Guide)

本文档针对 AI 小智硬件端（`xiaozhi-esp32`）与云端语音网关服务（`xiaozhi-server`）之间的通信协议进行全面解析，详细记录**服务端向硬件端下发的全部消息类型、JSON 数据结构规范、表情（Emotion）流转机制与默认值成因、动态字形扩展（Glyph Push）以及底层二进制音频流规格**。

---

## 一、通信架构与信道划分

硬件端（ESP32）与服务端采用**双通道（控制信道与数据信道）**解耦设计，支持 **WebSocket** 或 **MQTT + UDP** 两种传输链路：

```
+-------------------------------------------------------------------------------+
|                                  云端服务端                                    |
|                      (Python FastAPI / xiaozhi-server)                       |
+-------------------------------------------------------------------------------+
       |                                                    |
       | 1. 控制信道 (JSON 文本帧)                           | 2. 数据信道 (二进制帧 / UDP)
       | - 握手协商 (hello)                                  | - 下行 TTS Opus 音频帧
       | - 状态同步 (tts: start/sentence_start/stop)        | - 上行 MIC Opus 音频帧
       | - 情绪驱动 (llm: emotion)                           | - 服务端 AEC 时间戳对齐
       | - 识别呈现 (stt)                                    |
       | - 设备工具调用 (mcp: JSON-RPC)                      |
       | - 远程提醒与告警 (notify, alert)                     |
       v                                                    v
+-------------------------------------------------------------------------------+
|                                小智 AI 硬件端                                 |
|                               (xiaozhi-esp32)                                 |
|  - main/protocols/ (WebsocketProtocol / MqttProtocol)                         |
|  - main/application.cc (OnIncomingJson / OnIncomingAudio)                     |
|  - main/display/ (LcdDisplay / LvglDisplay / Avatar)                          |
+-------------------------------------------------------------------------------+
```

- **控制信道**：传输 UTF-8 JSON 文本，负责会话生命周期、大模型文本、实时字幕、情绪表情、MCP 工具调用与告警。
- **数据信道**：传输 Opus 编码的高保真语音数据（16kHz/24kHz 单声道），低延迟双向流转。

---

## 二、服务端下发消息类型与完整数据结构

在 [`main/application.cc`](../main/application.cc) 的 `OnIncomingJson` 回调及协议层中，服务端下发的消息根据 `"type"` 字段分流处理。

---

### 1. `hello` —— 会话握手与传输参数协商

- **触发时机**：硬件端开机连接或唤醒发送客户端 `hello` 之后，服务端立即下发 `hello` 完成双向握手。
- **业务行为**：硬件端记录 `session_id`，协商音频采样率与帧长，触发 `on_audio_channel_opened_()` 进入可通话状态。

#### WebSocket 传输模式：
```json
{
  "type": "hello",
  "transport": "websocket",
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "audio_params": {
    "format": "opus",
    "sample_rate": 24000,
    "channels": 1,
    "frame_duration": 60
  }
}
```

#### MQTT + UDP 传输模式：
服务端会在握手响应中指定 UDP 音频专线地址与 AES 加密凭证：
```json
{
  "type": "hello",
  "transport": "udp",
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "audio_params": {
    "format": "opus",
    "sample_rate": 24000,
    "channels": 1,
    "frame_duration": 60
  },
  "udp": {
    "server": "192.168.1.100",
    "port": 8888,
    "key": "0123456789ABCDEF0123456789ABCDEF",
    "nonce": "0123456789ABCDEF0123456789ABCDEF"
  }
}
```

---

### 2. `stt` —— 语音转文字识别结果

- **触发时机**：云端 ASR 模块对用户拾音分段识别完毕时下发。
- **业务行为**：硬件端将当前状态从“倾听中（Listening）”转入“思考中（Thinking）”，并在屏幕聊天组件中以 `user` 角色添加消息气泡。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "stt",
  "text": "今天广州的天气怎么样？"
}
```

---

### 3. `llm` —— 大模型情绪与表情通知

- **触发时机**：大模型生成回答首句时下发（通常一轮对话只触发一次）。
- **业务行为**：调用 `display->SetEmotion(...)` 驱动屏幕居中 Emoji、GIF 动画或程序化 Avatar（如穗小灵）切换面部表情。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "llm",
  "text": "🙂",
  "emotion": "happy"
}
```

#### 常见 `emotion` 类型映射表：
> 💡 **归一化与兜底原则**：硬件端在接收到 `emotion` 字段后，先统一转换为全小写。未识别的标签或缺失的表情一律回退至 `neutral` 常态，杜绝无效状态渲染。

| 情绪名 (`emotion`) | 状态来源 | 对应 Emoji | 穗小灵 Avatar 枚举 (`LcdDisplay`) | 视觉与动画呈现 |
| :--- | :--- | :--- | :--- | :--- |
| `neutral` *(默认/兜底)* | FunASR 标准 / 缺省兜底 | `😶` | `AVATAR_EMOTION_NEUTRAL` | 灵动眨眼微抿嘴、舒缓木棉暖红光 |
| `happy` | FunASR 标准 | `🙂` | `AVATAR_EMOTION_HAPPY` | 弯月笑眼、欢笑大笑口型、欢快雀跃小跳步、心动红光与爱心 |
| `sad` | FunASR 标准 | `😔` | `AVATAR_EMOTION_SAD` | 八字下垂忧伤眼、嘴角下撇、木棉耳耷拉低落 |
| `angry` | FunASR 标准 | `😠` | `AVATAR_EMOTION_ANGRY` | 倒三角怒目、双手大叉腰、暴怒红温颤动与怒火符号 |
| `cry` / `crying` | FunASR / 别名兼容 | `😭` | `AVATAR_EMOTION_CRY` | 紧闭泪眼、晶蓝瀑布流泪、抽泣颤动大哭口型 |
| `fearful` | FunASR 新增 | `😨` | `AVATAR_EMOTION_FEARFUL` | 惊恐大小眼、耳向后缩、双臂抱胸高频发抖冷汗 |
| `disgusted` | FunASR 新增 | `🤢` | `AVATAR_EMOTION_DISGUSTED` | 斜视嫌弃眯眼、单手前挡抗拒、撇嘴嫌弃暗青苔绿 |
| `surprised` | FunASR 新增 | `😲` | `AVATAR_EMOTION_SURPRISED` | 滚圆瞪大眼、耳朵受惊伸长、大张 O 型惊讶口型 |
| `shy` | 保留兼容 | `😳` | `AVATAR_EMOTION_SHY` | 娇羞斜眯眼、波浪猫咪嘴、蜜桃腮红双手遮面 |
| `worry` | 保留兼容 | `🤔` | `AVATAR_EMOTION_WORRY` | 担忧半眯、波浪抖动唇、额角冷汗滴缓缓滑落 |

---

### 4. `tts` —— 语音合成生命周期与实时字幕

控制 TTS 下行音频播放的各个阶段，硬件端基于此状态机管理音频解码与字幕流动。

#### (1) `start` —— 开始发声
- 设备状态切换至 `kDeviceStateSpeaking`，重置中止标志，准备接收下行音频包。
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "tts",
  "state": "start"
}
```

#### (2) `sentence_start` —— 分句开始与字幕展示
- 推送当前朗读的句子文本。硬件端在屏幕底部字幕栏同步打字显示，并在对话气泡中追加 `assistant` 内容。
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "tts",
  "state": "sentence_start",
  "text": "广州今天晴空万里，温度适宜，非常适合出门踏青哦。"
}
```

#### (3) `stop` —— 发声结束
- TTS 音频流推送完毕。自动判断监听模式：自动模式切回 `kDeviceStateListening`（等待用户接话）；手动模式切回 `kDeviceStateIdle`（休眠待命）。
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "tts",
  "state": "stop"
}
```

---

### 5. `mcp` —— 硬件设备控制（Model Context Protocol）

- **触发时机**：大模型决策需要调用硬件端外设（调音量、拍照、调节背光、读取传感器等）。
- **协议规范**：遵循标准 **JSON-RPC 2.0** 规范。
- **业务行为**：硬件端切入 `kDeviceStateThinking`（思考中），交由单例 `McpServer::GetInstance().ParseMessage()` 解析并执行具体工具函数。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "mcp",
  "payload": {
    "jsonrpc": "2.0",
    "method": "tools/call",
    "params": {
      "name": "self.audio_speaker.set_volume",
      "arguments": {
        "volume": 75
      }
    },
    "id": 1001
  }
}
```

---

### 6. `notify` —— 异步提醒播报（闹钟/日程/新闻）

- **触发时机**：服务端主动推送定时提醒，不需要先进入对话状态。
- **业务行为**：硬件端状态切换至 `kDeviceStateNotifying`，使用 `NotifyPlayer` 模块播放指定音频 URL，并按时间戳精准同步各段字幕。
- **数据结构**：
```json
{
  "type": "notify",
  "audio_url": "https://cdn.example.com/audio/alarm_bell.mp3",
  "subtitles": [
    {
      "start_ms": 0,
      "text": "叮咚！下午三点半了。"
    },
    {
      "start_ms": 2500,
      "text": "主人，该起来活动一下、喝杯水啦！"
    }
  ]
}
```
*注：如果不传 `subtitles` 数组，也可直接传单句 `"text": "提醒内容"`。*

---

### 7. `alert` —— 系统级弹窗警报

- **触发时机**：设备电量过低、网络断开告警、异常过温或服务器内部故障。
- **业务行为**：播放振动提示音（`Lang::Sounds::OGG_VIBRATION`），在屏幕居中弹出警示框，并切换指定的警示表情。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "alert",
  "status": "电池电量低",
  "message": "电量不足 15%，请尽快连接充电器。",
  "emotion": "sad"
}
```

---

### 8. `system` —— 固件与系统级控制指令

- **触发时机**：服务端对设备进行远程运维、升级后自动重启等管理动作。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "system",
  "command": "reboot"
}
```

---

### 9. `goodbye` —— 会话终止指示（主要用于 MQTT）

- **触发时机**：用户长时间静默超时、或服务端主动挂断关闭对话。
- **业务行为**：硬件端关闭 UDP 传输通道并重置到待机状态。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "goodbye"
}
```

---

### 10. `custom` —— 开发者透传自定义业务数据

- **开启条件**：固件编译配置开启 `CONFIG_RECEIVE_CUSTOM_MESSAGE=y`。
- **业务行为**：将整个 JSON 透传给屏幕显示组件或开发者自定义处理器，用于私有协议拓展。
- **数据结构**：
```json
{
  "session_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "type": "custom",
  "payload": {
    "action": "open_door",
    "user_id": 9527,
    "timestamp": 1718000000
  }
}
```

---

## 三、表情流转机制与“默认转用 Happy”底层深度剖析

### 1. 硬件端自身的设计：基准中性 (`neutral`)
在固件源代码中，硬件本地未收到情绪指令时的所有默认值均为 `neutral`：
- `lcd_display.h`: `avatar_emotion_ = 0; (AVATAR_EMOTION_NEUTRAL)`，`is_happy_ = false;`
- `application.cc`: `kDeviceStateIdle`（待机）、`kDeviceStateListening`（聆听）、`kDeviceStateConnecting`（连接）均显式调用 `SetEmotion("neutral")`。
- `lcd_display.cc`: `SetEmotion` 遇到无法识别的表情名时，`else` 分支统一归位为 `neutral`。

### 2. 早期开源服务端“默认总是转为 Happy”的历史成因
早期上游开源参考服务端（`core/utils/textUtils.py`）曾存在硬编码默认情绪的逻辑：
```python
async def get_emotion(conn: "ConnectionHandler", text):
    """获取文本内的情绪消息"""
    emoji = "🙂"
    emotion = "happy"       # <--- 早期实现初始赋了硬编码默认值 "happy"！
    for char in text:
        if char in EMOJI_MAP:
            emoji = char
            emotion = EMOJI_MAP[char]
            break

    # 当大模型回复的开头没有匹配到特定 Emoji 时，直接下发默认的 "happy"
    await conn.websocket.send(json.dumps({
        "type": "llm",
        "text": emoji,
        "emotion": emotion,  # 结果为 "happy"
        "session_id": conn.session_id,
    }))
```
**现象剖析**：
大模型在绝大多数日常对话中并未显式输出 `😭`、`😠`、`😔` 等情绪 Emoji，旧实现触发 fallback 后将 `happy` 推送给小智，导致硬件端一收到 `llm` 指令就立即切成了微笑或开心表情。

### 3. 当前规范与定制方案
- **服务端规范（`xiaozhi-server` 已落地）**：
  默认情绪统一保持全小写中性 `"neutral"`（`emoji = "😶"`），并在级联管道中由 FunASR 语音情绪识别直接驱动小写标签，避免无故跳转 `happy`。
- **硬件端过滤改法**：
  在 [`main/application.cc`](../main/application.cc#L693) 收到 `llm` 消息处增加映射过滤，当收到异常情绪标签时统一归位至 `neutral`。

---

## 四、动态扩展：字形点阵实时推送 (`glyph_push`)

为解决嵌入式设备 Flash 容量有限、无法容纳完整数万字中文字体库的问题，小智协议原生支持了 `glyph_push` 扩展（详见 [`docs/glyph-push.md`](./glyph-push.md)）。

服务端可在下发 `stt` 或 `tts:sentence_start` 消息时，将缺字点阵打包推送给硬件：

```json
{
  "type": "tts",
  "state": "sentence_start",
  "text": "𠮷野家",
  "glyph_push": {
    "v": 1,
    "bundle": "noto-v1",
    "size": 20,
    "bpp": 4,
    "glyphs": [
      {
        "codepoint": 134071,
        "adv_w": 320,
        "box_w": 20,
        "box_h": 20,
        "ofs_x": 0,
        "ofs_y": 0,
        "bitmap": "AAABAQEB..."
      }
    ]
  }
}
```
硬件端调用 `TextGlyphPayload::Parse()` 解码 Base64 点阵并存入 `DynamicGlyphCache` 运行时字形缓存，实现无需重启动态渲染罕见字与 Emoji。

---

## 五、底层二进制音频数据流 (Audio Stream)

下行语音数据不走 JSON 文本，而是通过底层二进制专线传输：

### 1. 音频编码规格
- **格式**：Opus
- **采样率**：16,000 Hz 或 24,000 Hz（握手时动态协商）
- **通道数**：单声道 (Mono), 16-bit PCM
- **帧时长**：默认 60ms（`OPUS_FRAME_DURATION_MS`）

### 2. WebSocket 帧封装协议版本
- **Version 1 (Default)**：直接发送纯裸 Opus 编码数据包。
- **Version 2 (`BinaryProtocol2`)**：附加时间戳，用于云端进行精准回声消除（AEC）：
  ```c
  struct BinaryProtocol2 {
      uint16_t version;        // 2
      uint16_t type;           // 0: OPUS, 1: JSON
      uint32_t reserved;       // 保留
      uint32_t timestamp;      // 毫秒时间戳
      uint32_t payload_size;   // 有效载荷大小
      uint8_t payload[];       // Opus 数据
  } __attribute__((packed));
  ```
- **Version 3 (`BinaryProtocol3`)**：精简长度头部结构。

### 3. MQTT + UDP 加密封包格式
在 UDP 通道传输时，音频包经过 AES-CTR 加密，包头结构如下：
```
+-------------+--------------+------------------+--------------+----------------+----------------+--------------------------+
| type (1B)   | flags (1B)   | payload_len (2B) | ssrc (4B)    | timestamp (4B) | sequence (4B)  | payload (Opus 加密数据)  |
+-------------+--------------+------------------+--------------+----------------+----------------+--------------------------+
```
硬件接收后按 `sequence` 排序，送入解码队列进入硬件 DAC 扬声器播放。
