# 屏幕显示系统架构与修改指南 (Display System Guide)

本文档系统性地梳理小智 ESP32（以 ESP32-S3-BOX-3 的 320x240 LCD 为主要参考）的**屏幕显示架构**、**文字（状态文字、实时字幕、聊天气泡）与表情（Emotion / Emoji / GIF）的渲染与更新逻辑**，并提供清晰的代码修改实战指南。

---

## 1. 显示子系统整体架构 (Architecture Overview)

小智采用基于 **LVGL 9.5** 的面向对象继承结构。显示抽象被严格分层，核心业务代码（`Application`）只面向抽象基类 `Display` 编程，屏蔽底层屏幕芯片差异。

```
                     +-----------------------+
                     |        Display        |  <-- 抽象接口层 (main/display/display.h)
                     +-----------------------+
                                 ^
                                 | 继承
                     +-----------------------+
                     |      LvglDisplay      |  <-- LVGL 适配基类 (main/display/lvgl_display/lvgl_display.h)
                     | - DisplayLockGuard    |      管理状态栏、字体、主题、动态字模
                     | - DynamicGlyphCache   |
                     +-----------------------+
                                 ^
                                 | 继承
                     +-----------------------+
                     |      LcdDisplay       |  <-- 彩色液晶屏布局与绘制 (main/display/lcd_display.h)
                     | - SetupUI() 视图树构建 |      管理 top_bar, emoji_box, bottom_bar, 气泡
                     +-----------------------+
                                 ^
                                 | 继承
            +--------------------+--------------------+
            |                    |                    |
  +-------------------+  +-------------------+  +-------------------+
  |   SpiLcdDisplay   |  |   RgbLcdDisplay   |  |   MipiLcdDisplay  |
  | (ESP32-S3-BOX-3)  |  |  (RGB并行接口屏)   |  |  (ESP32-P4 DSI屏) |
  | main/display/lcd/ |  +-------------------+  +-------------------+
  | spi_lcd_display.h |
  +-------------------+
```

### 关键源文件索引

| 模块 / 类 | 路径 | 职责说明 |
| :--- | :--- | :--- |
| `Display` | [`main/display/display.h`](../main/display/display.h) | 纯虚基类，定义对外 API：`SetStatus`、`SetEmotion`、`SetChatMessage`、`SetTheme` 等 |
| `LvglDisplay` | [`main/display/lvgl_display/lvgl_display.cc`](../main/display/lvgl_display/lvgl_display.cc) | 封装 LVGL 任务锁 `DisplayLockGuard`、动态字模加载（DynamicGlyphCache）、系统主题风格 |
| `LcdDisplay` | [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) | 屏幕实际 UI 树的创建与维护（顶栏、表情容器、字幕栏、微信气泡、图片弹窗） |
| `SpiLcdDisplay` | [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) | SPI/QSPI LCD 面板硬件驱动接口（ILI9341、ST7789 等） |
| `LvglTheme` | [`main/display/lvgl_display/lvgl_theme.cc`](../main/display/lvgl_display/lvgl_theme.cc) | 主题颜色、字体和资源资产（EmojiCollection）管理 |
| 业务调用端 | [`main/application.cc`](../main/application.cc) | 设备状态机变动、语音识别（STT）、大模型返回（LLM）、语音播放（TTS）时调用 Display 刷新 |

---

## 2. 屏幕布局与 UI 对象树 (Screen Layout & Object Tree)

在 `LcdDisplay::SetupUI()` 中，根据屏幕分辨率构建了一棵 LVGL 控件树：

```
container_ (全屏根容器，背景色)
├── top_bar_ (顶部半透明状态栏容器，高度约 10% 屏幕高)
│   ├── network_label_  (左侧: WiFi / 4G 信号图标)
│   ├── mute_label_     (右侧: 静音图标)
│   └── battery_label_  (右侧: 电池及充电电量图标)
│
├── status_bar_ (居中覆盖层，高度 18px，位于屏幕偏上方)
│   ├── status_label_       (运行状态文字: 如 "待机", "正在聆听...", "正在思考...")
│   └── notification_label_ (临时通知/警报 Toast 提示)
│
├── emoji_box_ (居中表情展示容器，无边框和内边距)
│   ├── emoji_image_ (LVGL Image 控件: 用于显示内置 GIF 动图或位图图片)
│   └── emoji_label_ (LVGL Label 控件: 用于显示矢量图标/Noto Emoji/Material Symbols)
│
├── preview_image_ (中层居中图片展示控件: 拍照后预览或网络下发图片)
│
└── bottom_bar_ (底部字幕栏容器，高度约 18% 屏幕高，或多行自适应)
    └── chat_message_label_ (对话文本: 用户说的话 或 AI 回复的字幕)
```

> [!NOTE]
> **微信气泡模式 (`CONFIG_USE_WECHAT_MESSAGE_STYLE`)**:  
> 若开启了微信风格，`emoji_box_` 和普通 `bottom_bar_` 会被隐藏/替代，改用 `content_` 滚动容器，动态插入带有头像和左右对齐背景框的对话气泡列表。

---

## 3. 文字显示逻辑详解 (Text Rendering Logic)

屏幕上的文字主要分为两部分：**状态文字（Status Text）** 与 **对话字幕（Chat Subtitle）**。

### 3.1 状态文字 (`SetStatus`)

- **对应控件**: `status_label_`
- **更新流程**:
  ```cpp
  void LcdDisplay::SetStatus(const char* status) {
      DisplayLockGuard lock(this);
      if (status_label_ == nullptr) return;
      lv_label_set_text(status_label_, status);
      lv_obj_remove_flag(status_bar_, LV_OBJ_FLAG_HIDDEN);
  }
  ```
- **谁在触发？**
  `Application::HandleStateChangedEvent()` 根据状态机自动驱动：
  - `kDeviceStateStarting` $\rightarrow$ `SetStatus(Lang::Strings::INITIALIZING)` ("正在初始化...")
  - `kDeviceStateWifiConfiguring` $\rightarrow$ `SetStatus(Lang::Strings::CONFIGURING)` ("等待配置网络...")
  - `kDeviceStateIdle` $\rightarrow$ `SetStatus(Lang::Strings::STANDBY)` ("待机")
  - `kDeviceStateConnecting` $\rightarrow$ `SetStatus(Lang::Strings::CONNECTING)` ("连接中...")
  - `kDeviceStateListening` $\rightarrow$ `SetStatus(Lang::Strings::LISTENING)` ("正在聆听...")
  - `kDeviceStateSpeaking` $\rightarrow$ `SetStatus(Lang::Strings::SPEAKING)` ("正在说话...")
  - `kDeviceStateUpgrading` $\rightarrow$ `SetStatus(Lang::Strings::UPGRADING)` ("升级中...")

### 3.2 对话字幕 (`SetChatMessage`)

- **对应控件**: `chat_message_label_`（位于 `bottom_bar_` 内）
- **更新接口**: `SetChatMessage(const char* role, const char* content)`
  - `role`: `"user"`（用户语音输入识别）、`"assistant"`（小智大模型回复）或 `"system"`（配网/激活/系统提示）
  - `content`: 字幕文本内容
- **单行胶囊与滚动动画策略（Muse Avatar 模式）**:
  1. **换行符单行清洗**: 服务端下发的多行提示（如激活提示 `"请登录控制面板绑定设备\n123456"`）在进入单行 `bottom_bar_` 前自动将 `\r` / `\n` 合并为空格，防止在固定单行胶囊高度内产生两行堆叠与顶部裁切。
  2. **常驻循环跑马灯 (`s_anim_loop`)**: 在等待配网（`kDeviceStateWifiConfiguring`）与激活设备（`kDeviceStateActivating`）状态下，使用 `LV_LABEL_LONG_SCROLL_CIRCULAR` + `LV_ANIM_REPEAT_INFINITE` 持续循环滚动且不受 `hide_subtitle_` 隐藏影响，直到联网/激活成功后由 `Application` 清空收起。
  3. **单次滚动自动收起 (`s_anim_chat_once`)**: 普通语音对话字幕滚动 1 次后自动隐藏底部字幕栏。
- **传统模式下的两种渲染分支**:
  1. **单行滚动模式 (默认)**:
     - 控件属性: `lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_SCROLL_CIRCULAR)`
     - 效果: 文字超出屏幕宽度时，以单行形式平滑循环滚动（跑马灯）。
  2. **多行换行模式 (`CONFIG_USE_MULTILINE_CHAT_MESSAGE`)**:
     - 控件属性: `lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_WRAP)`
     - 效果: 自动根据中英文折行，`bottom_bar_` 会自适应高度。
- **谁在触发？**
  在 `main/application.cc` 的网络下发消息处理回调中：
  - **用户说完（STT 识别结果下发）**: 收到 JSON `type == "stt"` $\rightarrow$ `display_->SetChatMessage("user", text)`
  - **AI 开始回复（TTS 文本流下发）**: 收到 JSON `type == "tts", state == "start"` $\rightarrow$ `display_->SetChatMessage("assistant", text)`
  - **对话结束/清除**: 对话回合结束后或用户打断时调用 `display_->ClearChatMessages()`。

### 3.3 动态字模流 (Dynamic Glyph Cache)

- **痛点**: ESP32 Flash 空间有限，内置中文字库不可能包含所有生僻汉字与特殊字符。
- **机制**:
  1. 服务端下发当前回复包含的生僻字点阵位图数据（Binary Text Glyph Payload）。
  2. `Application` 收到协议包后调用 `display_->AddTextGlyphs(payload)`.
  3. `LvglDisplay` 内的 `DynamicGlyphCache` 将位图解压并载入 LVGL 的运行时字模链表。
  4. 随后 `lv_label_set_text` 渲染到这些文字时即可直接命中并正常显示，不会出现乱码方块 `□`。

---

## 4. 表情显示逻辑详解 (Emotion Rendering Logic)

小智的表情不仅包含静态图标，还支持 Flash 资产中的动图（GIF）以及字体图标。

### 4.1 表情解析与匹配优先级 (`SetEmotion`)

在 `LcdDisplay::SetEmotion(const char* emotion)` 中，表情查找采用**三级查找机制**：

```
SetEmotion(emotion)
       |
       v
[第1级: Assets 资源包]
查找当前主题的 EmojiCollection 是否包含名为 emotion 的图片/GIF (如 neutral.gif, happy.gif)
       |---> 匹配成功: 载入 GIF 或 Image (由 LvglGif 控制播放)
       |
       v (未匹配)
[第2级: Noto Emoji 字体]
查找 noto_emoji_get_utf8(emotion) (内置的常用表情符号点阵)
       |---> 匹配成功: 将 emoji_label_ 设置为对应 UTF-8 字符
       |
       v (未匹配)
[第3级: Material Symbols 矢量字体]
查找 material_symbols_get_utf8(emotion) (如 robot_2, volume_up, wifi_off 等)
       |---> 匹配成功: 将 emoji_label_ 设置为 Material Symbol 字符
       |
       v (未匹配)
静默忽略或维持原有状态
```

### 4.2 GIF 动画控制器 (`LvglGif` & `gif_controller_`)

当命中 Flash Assets 里的 GIF 动图时：
1. 隐藏 `emoji_label_`，显示 `emoji_image_`。
2. 实例化/启动 `LvglGif(emoji_image_, ...)`。
3. `LvglGif` 启动定时器，根据 GIF 内部的帧延迟（frame delay）逐帧解码并刷新到 `emoji_image_`。

### 4.3 谁在触发表情更新？

1. **开机与状态机驱动**:
   - 开机启动完成: `SetEmotion("robot_2")` (机器人图标)
   - 进入待机 `kDeviceStateIdle`: `SetEmotion("neutral")` (中性表情)
   - 升级固件 `kDeviceStateUpgrading`: `SetEmotion("upgrade")`
2. **大模型情感驱动 (LLM Driven)**:
   - 大模型在回复时下发 JSON 报文：
     ```json
     {
       "type": "llm",
       "emotion": "happy"
     }
     ```
   - `Application::Schedule` 执行回调：
     ```cpp
     if (cJSON_IsString(emotion)) {
         display_->SetEmotion(emotion->valuestring);
     }
     ```
   - 常见内置表情包括：`neutral`、`happy`、`laughing`、`funny`、`sad`、`angry`、`crying`、`loving`、`embarrassed`、`surprised`、`shocked`、`thinking`、`winking`、`cool`、`relaxed`、`delicious`、`kissy`、`confident`、`sleepy`、`silly`、`confused` 等。

---

## 5. 数据流向全景图 (Data Flow)

从网络事件与设备状态到屏幕像素的完整流动过程：

```
                [ 服务端推送 / 用户按键 / 状态迁移 ]
                                 |
                                 v
                     Application (主事件循环)
                                 |
       +-------------------------+-------------------------+
       |                                                   |
 (状态机变动 HandleStateChangedEvent)              (收到网络 JSON 消息)
       |                                                   |
       |-- kDeviceStateListening                           |-- type == "stt"
       |   => SetStatus("正在聆听...")                      |   => SetChatMessage("user", text)
       |                                                   |
       |-- kDeviceStateIdle                                |-- type == "tts", state == "start"
       |   => SetStatus("待机")                            |   => SetChatMessage("assistant", text)
       |   => SetEmotion("neutral")                        |
       |                                                   |-- type == "llm", emotion == "happy"
       v                                                   |   => SetEmotion("happy")
+-------------------------------------------------------------+
|              Display / LvglDisplay (线程锁保护)             |
|                  DisplayLockGuard lock(this);               |
+-------------------------------------------------------------+
                                 |
                                 v
                     LcdDisplay (UI 控件树更新)
          +----------------------+----------------------+
          |                      |                      |
     status_label_       chat_message_label_       emoji_box_
  lv_label_set_text()    lv_label_set_text()   (切换 GIF/图片/字体)
          |                      |                      |
          +----------------------+----------------------+
                                 |
                                 v
                     LVGL 9.5 渲染引擎 (lvgl_port)
                                 |
                                 v
                     SpiLcdDisplay (SPI/QSPI DMA 刷屏)
                                 |
                                 v
                     硬件液晶屏 (ILI9341 / ST7789)
```

---

## 6. 代码修改实战指南 (How-To Customization Cookbook)

### 场景一：修改状态文字或字幕的字体大小、颜色与对齐方式

- **修改文件**: [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) 的 `SetupUI()` 函数。
- **示例：调整字幕栏样式**:
  ```cpp
  // 查找 chat_message_label_ 初始化代码
  chat_message_label_ = lv_label_create(bottom_bar_);
  lv_obj_set_width(chat_message_label_, LV_PCT(100));
  // 1. 修改对齐: 居中显示
  lv_obj_set_style_text_align(chat_message_label_, LV_TEXT_ALIGN_CENTER, 0);
  // 2. 修改颜色: 设为浅黄色
  lv_obj_set_style_text_color(chat_message_label_, lv_color_hex(0xFFEE88), 0);
  // 3. 修改字体: 使用大号字体 (需在主题中支持)
  // lv_obj_set_style_text_font(chat_message_label_, theme_->chat_font(), 0);
  ```

### 场景二：调整表情（Emoji）的大小与显示位置

- **修改文件**: [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) 的 `SetupUI()` 函数。
- **核心控件**:
  ```cpp
  emoji_box_ = lv_obj_create(container_);
  // 默认是居中对齐并占一定比例:
  lv_obj_set_size(emoji_box_, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_align(emoji_box_, LV_ALIGN_CENTER, 0, 0); // 改变对齐或 Y 偏移
  ```
- **调整尺寸**:
  若要固定表情大小或修改偏移（例如往上移 20px 腾出底部空间给多行字幕）：
  ```cpp
  lv_obj_align(emoji_box_, LV_ALIGN_CENTER, 0, -20);
  ```

### 场景三：在交互时（聆听/说话）隐藏大表情，仅在待机和开机时显示

详见专用指南：[`emotion-display-guide.md`](./emotion-display-guide.md)。
- **思路**: 在 `Application::HandleStateChangedEvent()` 中：
  - 进入 `kDeviceStateListening` / `kDeviceStateSpeaking` 时，调用 `display_->SetEmotion("")` 或在 `LcdDisplay` 中增加 `SetEmotionVisible(false)` 将 `emoji_box_` 设为 `LV_OBJ_FLAG_HIDDEN`。
  - 回到 `kDeviceStateIdle` 时，重新恢复显示 `emoji_box_` 并设置 `"neutral"` 表情。

### 场景四：将底部字幕改为多行自动换行展示

1. **通过 Kconfig 启用配置**:
   - 在项目的 `sdkconfig` 或 `config.json` 关联的 Kconfig 中开启：
     `CONFIG_USE_MULTILINE_CHAT_MESSAGE=y`
2. **源码对应位置**:
   在 `LcdDisplay::SetupUI()` 中：
   ```cpp
   #if CONFIG_USE_MULTILINE_CHAT_MESSAGE
       lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_WRAP);
   #else
       lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_SCROLL_CIRCULAR);
   #endif
   ```

### 场景五：自定义新的静态图标或更换默认开机表情

1. **修改默认开机表情**:
   - 搜索 `main/application.cc` 中的 `SetEmotion("robot_2")`，可以改为其他 Material Symbol（如 `"smart_toy"`）或内置表情名。
2. **扩展 Material Symbols 或 Noto Emoji 映射**:
   - 在 `main/display/lvgl_display/` 下查看 `material_symbols.cc` / `noto_emoji.cc`，其中维护了字符串名称到 UTF-8 字符编码的哈希表/查找表。在此添加新的键值对即可支持新的表情名称。

---

## 7. 调试与排查技巧 (Troubleshooting & Best Practices)

1. **必须注意 LVGL 线程锁**:
   - LVGL 自身**不是线程安全**的。从非 LVGL 任务（如主任务 `Application`、网络接收回调、定时器等）直接操作任何 `lv_obj_*` API 前，**必须**使用 `DisplayLockGuard lock(this);`（底层是 `lvgl_port_lock()` / `lvgl_port_unlock()`）。
   - 否则极易导致随机死机、双重释放或界面撕裂。
2. **文字乱码或不显示（方形方块）**:
   - 检查该文字是否超出了内置字库的字符集。若为网络下发的文字，确认服务端是否开启并支持 Dynamic Glyph Payload（动态字模推送）。
3. **表情显示为空白**:
   - 检查名称拼写是否准确（如 `neutral`、`happy`）。
   - 若使用的是图片资产，确认 assets 分区是否正确烧录，且该主题资源包内存在对应的 `.gif` 或位图。
4. **内存 (PSRAM / Internal RAM) 保护**:
   - LCD 帧缓冲区和 GIF 解码器会占用较多内存。若添加高分辨率的自定义动图，请确保解压后的帧缓冲区不超过内存限额。
