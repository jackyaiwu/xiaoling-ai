# 表情显示与交互修改指南 (Emotion Display Guide)

本文档针对 **AI小灵（XiaoLing，以 ESP32-S3-BOX-3 为主要参考硬件）** 的表情（emo/emoji）显示架构进行剖析，并提供**“仅在开机与待机等待时显示 emo，其余交互过程隐藏 emo”**的完整代码修改指南。

---

## 一、表情显示架构与数据流

小智 AI 的表情显示由 **显示驱动层（LcdDisplay）**、**主业务状态机（Application）** 与 **云端大模型协议（WebSocket/MQTT）** 协同驱动：

```
                    +----------------------------------------+
                    |             Application                |
                    |   (HandleStateChangedEvent / Protocol) |
                    +----------------------------------------+
                             /                      \
                            v                        v
          [设备状态机: Idle / Listening / ...]    [云端消息: type="llm", emotion="..."]
                            \                        /
                             v                      v
                    +----------------------------------------+
                    |        Display::SetEmotion(...)        |
                    +----------------------------------------+
                                         |
                                         v
                    +----------------------------------------+
                    |          LcdDisplay (LVGL 9.5)         |
                    |  - emoji_box_ (居中容器)                |
                    |  - emoji_image_ (静态图/GIF)           |
                    |  - emoji_label_ (矢量表情字体)          |
                    |  - bottom_bar_ (底栏字幕)              |
                    +----------------------------------------+
```

### 核心组件职责

1. **[`main/display/lcd_display.cc`](../main/display/lcd_display.cc)**:
   - `SetupUI()`: 创建了居中的 `emoji_box_` 容器，容纳 `emoji_image_`（支持普通图片和 `LvglGif` 动图）与 `emoji_label_`（支持 Material/Noto 字体图标）。默认开机显示 `robot_2`。
   - `SetEmotion(const char* emotion)`: 接收情绪字符串（如 `"neutral"`, `"happy"`, `"sad"` 等），查找资产包中的对应 GIF 或静态图；找不到时回退到 Noto Emoji 或 Material Symbols 矢量字体。
2. **[`main/application.cc`](../main/application.cc)**:
   - `CheckAssetsVersion()`: 开机自检通过后调用 `display->SetEmotion("robot_2")`。
   - `HandleStateChangedEvent()`: 在状态转换时同步 UI：
     - `kDeviceStateIdle`: 调用 `display->SetEmotion("neutral")`（进入待机表情）。
     - `kDeviceStateConnecting` / `kDeviceStateListening`: 原生代码也调用了 `display->SetEmotion("neutral")`。
   - 协议接收回调（第 670 行左右）：
     - 解析云端下发的 `{"type": "llm", "emotion": "happy"}`，实时调用 `display->SetEmotion(...)`，在说话过程中动态切换表情。

---

## 二、目标需求

- **保留场景**：
  1. **开机启动阶段（Boot）**：展示机器人开机欢迎表情。
  2. **等待待机阶段（Standby / Idle）**：展示待命/平静表情（如睁眼、眨眼动画或 `neutral` 图标）。
- **隐藏场景**：
  - **连接服务器（Connecting）**、**用户讲话聆听中（Listening）**、**AI TTS 说话回复中（Speaking）**：隐藏屏幕中央的表情，屏幕中央留白，仅显示顶部状态栏与底部文字字幕。

---

## 三、完整修改步骤

### 步骤 1：让显示驱动支持“隐藏表情”

在 [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) 的 `LcdDisplay::SetEmotion` 函数中：
- 增加对空字符串 `""`、`nullptr` 或 `"none"` 的判断：停止正在运行的 GIF 控制器，并为 `emoji_box_` 添加 `LV_OBJ_FLAG_HIDDEN` 隐藏标志。
- 当传入有效表情时，移除 `LV_OBJ_FLAG_HIDDEN` 恢复显示。

#### 修改代码：
```cpp
void LcdDisplay::SetEmotion(const char* emotion) {
    if (!setup_ui_called_) {
        ESP_LOGW(TAG, "SetEmotion('%s') called before SetupUI() - emotion will not be displayed!",
                 emotion);
    }
    if (emoji_image_ == nullptr) {
        if (setup_ui_called_) {
            ESP_LOGW(TAG,
                     "SetEmotion('%s') failed: emoji_image_ is nullptr (SetupUI() was called but "
                     "emoji image not created)",
                     emotion);
        }
        return;
    }

    // === 新增：支持传入空或 "none" 隐藏表情 ===
    if (emotion == nullptr || emotion[0] == '\0' || strcmp(emotion, "none") == 0) {
        DisplayLockGuard lock(this);
        if (gif_controller_) {
            gif_controller_->Stop();
            gif_controller_.reset();
        }
        if (emoji_box_ != nullptr) {
            lv_obj_add_flag(emoji_box_, LV_OBJ_FLAG_HIDDEN);
        }
        return;
    }

    // === 新增：传入正常表情时，确保 emoji_box_ 可见 ===
    if (emoji_box_ != nullptr) {
        lv_obj_remove_flag(emoji_box_, LV_OBJ_FLAG_HIDDEN);
    }

    auto emoji_collection = static_cast<LvglTheme*>(current_theme_)->emoji_collection();
    // ... 后续原有逻辑保持不变 ...
```

---

### 步骤 2：在状态机切换中控制显隐

在 [`main/application.cc`](../main/application.cc) 的 `Application::HandleStateChangedEvent()` 中：
- `kDeviceStateIdle`（等待唤醒）：保持 `display->SetEmotion("neutral");`。
- `kDeviceStateConnecting`、`kDeviceStateListening`、`kDeviceStateSpeaking`：调用 `display->SetEmotion("");` 隐藏表情。

#### 修改代码：
```cpp
    switch (new_state) {
        case kDeviceStateUnknown:
        case kDeviceStateIdle:
            if (last_error_message_.empty()) {
                display->SetStatus(Lang::Strings::STANDBY);
                display->ClearChatMessages();
                display->SetEmotion("neutral");  // <-- 等待时显示表情
            }
            audio_service_.EnableVoiceProcessing(false);
            audio_service_.EnableWakeWordDetection(true);
            break;
        case kDeviceStateConnecting:
            display->SetStatus(Lang::Strings::CONNECTING);
            display->SetEmotion("");             // <-- 连接时隐藏表情
            display->SetChatMessage("system", "");
            break;
        case kDeviceStateListening:
            display->SetStatus(Lang::Strings::LISTENING);
            display->SetEmotion("");             // <-- 聆听时隐藏表情
            // ...
            break;
        case kDeviceStateSpeaking:
            display->SetStatus(Lang::Strings::SPEAKING);
            display->SetEmotion("");             // <-- 回答时隐藏表情
            // ...
            break;
```

---

### 步骤 3：屏蔽云端下发的动态表情更新

在 [`main/application.cc`](../main/application.cc) 的 WebSocket/MQTT 接收回调中，注释掉大模型下发的 `llm` 情绪指令，避免在说话中途又触发表情显示：

#### 修改代码（约 670 行）：
```cpp
        } else if (strcmp(type->valuestring, "llm") == 0) {
            // 注释或移除对 emotion 的响应，保持对话期间无表情呈现：
            /*
            auto emotion = cJSON_GetObjectItem(root, "emotion");
            if (cJSON_IsString(emotion)) {
                Schedule([display, emotion_str = std::string(emotion->valuestring)]() {
                    display->SetEmotion(emotion_str.c_str());
                });
            }
            */
        }
```

---

## 四、编译与硬件验证

在 ESP32-S3-BOX-3 上编译验证：

```bash
# 1. 激活 ESP-IDF 环境 (v6.1 推荐)
source $HOME/.espressif/v6.1/esp-idf/export.sh

# 2. 编译 ESP32-S3-BOX-3 固件
python3 scripts/build.py espressif/esp32-s3-box-3 --name esp-box-3

# 3. 烧录并打开串口监视
idf.py -p /dev/tty.usbmodem101 flash monitor
```

### 验证检查清单：
1. **开机自检**：屏幕中央能正常看到机器人开机表情。
2. **待机静止**：屏幕显示“待机”，中央显示平静待机表情。
3. **唤醒对话**：说出唤醒词“你好小智”，状态切换为“正在聆听”，中央表情立即消失，居中留白。
4. **语音回答**：AI 回答过程中，底栏显示实时字幕，中央无多余表情干扰。
5. **对话结束**：回到“待机”，待机表情平滑重新显现。
