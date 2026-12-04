# 赛博木棉醒狮 Avatar 系统架构与定制指南 (Avatar System Guide)

本文档针对 **AI小灵（XiaoLing）** 中内置的 **Avatar 系统（“穗小灵” / 赛博醒狮木棉灵）** 进行架构剖析，详细梳理其**状态模式、视觉特性、数据流转与开发定制方法**。

---

## 一、Avatar 设计背景与渲染架构

### 1. 角色设计灵感：“穗小灵” (Sui-Ling / Cyber Yue-Ling)
- **岭南与广州传统文化要素**：
  1. **木棉花冠**：广州市花红棉造型，花冠呈现朱砂霞红与深木棉红，点缀金色花蕊。
  2. **醒狮灵韵**：提取岭南醒狮的卷云眉骨、圆润狮吻与生动神采。
  3. **祥云与镬耳弧线**：传统岭南建筑与祥云纹理融入赛博电路边缘。
- **未来科技与赛博朋克要素**：
  1. **广州塔尖 AI 天线**：头顶微缩广州塔天线，闪烁数据脉冲。
  2. **赛博量子矩阵眼**：高对比青蓝数字屏幕眼，支持眨眼、思索微眯、叉叉眼与弯月笑眼。
  3. **灵石能量核心**：胸口嵌入同心结/翡翠能量徽记，随系统状态呼吸发光。

### 2. 纯代码程序化渲染（Procedural Pixel Art）
传统的动态表情往往依赖 Flash 中存储的庞大 GIF 或图片序列帧。而 Avatar 采用了 **纯数学着色与骨骼运动学演算**：
- **微尺寸绘制**：在 64×64 粗像素网格（`MUSE_PX_W × MUSE_PX_H`）内完成光栅化与有序抖动（Bayer Matrix Dithering）。
- **零外部资源**：完全不依赖外部图像文件，直接通过纯 C 算法在内存中绘制调色板索引（32 色 Palette）。
- **无损整数超采样**：通过 `muse_pixel_scale()` 将 64×64 实时放大至 210×210 屏幕像素（RGB565），保持纯粹硬核的像素艺术风格，且内存占用极低。

---

## 二、架构流转图

```
                  +--------------------------------------------------+
                  |               Application (主应用)               |
                  |  - HandleStateChangedEvent()                     |
                  |  - 实时采集麦克风/喇叭音量 level                  |
                  +--------------------------------------------------+
                                           |
                                           v
                  +--------------------------------------------------+
                  |                  LcdDisplay                      |
                  |  - SetAvatarMode(mode)                           |
                  |  - SetAudioLevel(level)                          |
                  |  - RenderAvatarFrame() (定时器循环渲染)           |
                  +--------------------------------------------------+
                                           |
                                           v
                  +--------------------------------------------------+
                  |           avatar_pixel.c (核心光栅化)             |
                  |  1. update_palette() (状态光晕渐变)              |
                  |  2. 运动学解算: 呼吸 / 托腮 / 踏步 / 粒子 / 波动  |
                  |  3. draw_avatar() + draw_eye() + draw_mouth()    |
                  |  4. muse_pixel_scale() -> RGB565 目标缓冲区      |
                  +--------------------------------------------------+
                                           |
                                           v
                  +--------------------------------------------------+
                  |             LVGL 9.5 / LCD SPI 驱动              |
                  |  - lv_obj_invalidate(avatar_image_) -> 显示上屏  |
                  +--------------------------------------------------+
```

---

## 三、Avatar 状态与情绪形态设计概念全貌

Avatar 架构将视觉形态划分为两大体系：**设备核心状态模式 (`muse_mode_t`)** 与 **生动情绪叠加态 (`muse_emotion_t`)**。所有形态均由纯数学函数、贝塞尔/椭圆旋转方程与程序化像素光栅化实时驱动。

### 1. 运行核心模式设计概念 (Core Operation Modes)

| 模式宏 (`muse_mode_t`) | 映射设备状态 (`DeviceState`) | 代表光色 (Accent) | 眼睛形态 (Eyes) | 嘴型 (Mouth) | 核心设计概念与肢体动态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`AVATAR_MODE_BOOT`** <br>(开机启动) | `kDeviceStateStarting` | 冰蓝天光 <br>`0x00E1FF` | 闭眼缓睁 <br>`EYES_CLOSED` $\rightarrow$ 睁开 | 微笑 <br>`MOUTH_SMILE` | **唤醒展开**：从紧缩球体弹性展开（Pop & Squash 动画），冷白至天蓝渐变光晕凝聚，周围星芒粒子缓缓汇聚。 |
| **`AVATAR_MODE_IDLE`** <br>(静息待机) | `kDeviceStateIdle` | 木棉红霞 <br>`0xFF6150` | 闭目静息 <br>`EYES_CLOSED` | 微笑 <br>`MOUTH_SMILE` | **舒缓呼吸**：广州木棉红暖调氛围，舒缓的身体浮沉呼吸（`breathe` 周期约 2 秒），双臂垂直贴于躯干中段腰侧自然垂落微晃。 |
| **`AVATAR_MODE_LISTENING`** <br>(倾听录音) | `kDeviceStateListening` | 能量青蓝 <br>`0x00F0FF` | 专注微眯 <br>`EYES_SQUINT` | 乖巧微弯 <br>`MOUTH_SMILE` | **专注倾听**：**侧头倾听**（头部与身体侧倾 `lean = 2.4f`）；**耳朵巨幅变大**（木棉花耳 1.65× 向上竖起捕音）；双手微收于腰侧中段；头部周围扩散声波 HUD 能量雷达环。 |
| **`AVATAR_MODE_THINKING`** <br>(深度思考/MCP) | `kDeviceStateThinking`<br>`kDeviceStateConnecting`<br>协议 `llm` / `mcp` 阶段 | 琥珀金蕊 <br>`0xFFBE1A` | 半眯沉思 <br>`EYES_THINKING` | 抿嘴思索 <br>`MOUTH_HMM` | **大头脑暴**：**头部大头化放大**（1.28× 大头思考萌感）；**头顶天线 360° 椭圆轨道飞速转圈**（带青金色能量光轨粒子）；双臂收于躯干腰侧中段；数据星芒盘旋。 |
| **`AVATAR_MODE_SPEAKING`** <br>(语音播报/说话) | `kDeviceStateSpeaking`<br>`kDeviceStateNotifying` | 活力樱粉 <br>`0xFF4273` | 灵动眨眼 <br>`EYES_NORMAL` | 随音量开合 <br>`MOUTH_TALK` | **热情表达**：**双手高高举起并向两侧大方摊开**（金掌朝外上方展开 `\(•◡•)/`），随音频音量振幅（`level`）与语调欢快起伏跳动，双脚小步踏步，环绕发声音波。 |
| **`AVATAR_MODE_ERROR`** <br>(故障异常) | `kDeviceStateFatalError` | 警示赤红 <br>`0xFF3B30` | 叉叉眼 <br>`EYES_X` | 扁嘴委屈 <br>`MOUTH_FLAT` | **警示故障**：身体高频剧烈左右颤抖（Shake），姿态下沉，头部浮现红色叹号警告标志。 |
| **`AVATAR_MODE_OFF`** <br>(休眠关机/配网待命) | `kDeviceStateWifiConfiguring`<br>系统待机睡眠关机 | 暮霭紫灰 <br>`0x756B91` | 缓缓闭合 <br>渐变熄灭 | 微笑 <br>`MOUTH_SMILE` | **挥手告别/静息待配**：单手从腰侧轻抬做挥手再见动作（Wave goodbye），整体画面进入优雅低调的紫灰色沉静闭眼微笑静息状态。 |

---

### 2. 生动情绪形态设计概念与语义 (Emotional Expression Concepts)

> [!IMPORTANT]
> **情绪形态与说话状态统一设计原则**：
> 1. **非 Speaking 模式表情严格固定**：非说话模式（BOOT, IDLE, LISTENING, THINKING, ERROR, OFF）的五官与肢体表情严格固定，不受外部 emotion 干扰；像素光栅化引擎在模式非 `MUSE_MODE_SPEAKING` 时强制 `emotion = MUSE_EMOTION_NEUTRAL`，且在模式切离 Speaking 时自动重置。
> 2. **Speaking 模式下情绪叠加**：所有情绪形态（HAPPY, SAD, ANGRY, CRY, FEARFUL, DISGUSTED, SURPRISED 以及保留兼容的 SHY, WORRY）在业务交互上**均从属于大模型与用户的语音对话播报（Speaking）情境**。嘴部**绝非静止贴图，而是伴随语音节拍与音量开合动态说话（动口对口型）**，并在动口过程中呈现各情绪特有的嘴型语义。
> 3. **默认 Neutral 兜底**：对话播报默认常态为 Neutral（灵动眨眼微抿嘴）。当后端下发非空且非 `"neutral"` 的情绪标识时才叠加特定情绪；播报结束（`tts.stop`）或下发 `"neutral"` 时自动恢复常态。

#### (1) ❤️ 欢跃 (HAPPY)
- **概念意向**：醒狮报喜、兴奋喜悦、雀跃欢欣。
- **色彩氛围**：心动红晕 (`0xFF2A6D`) 亮粉金调。
- **五官设计**：弯月笑眼 (`EYES_HAPPY`) + **动态欢笑开合口型** (`MOUTH_GRIN`：闭口微笑 $\leftrightarrow$ 半张欢笑 $\leftrightarrow$ 大张欢呼对口型）。
- **动作与特效**：醒狮式欢快雀跃小跳步（Lion Bounce Hop，`fabsf(sinf(t * 9.0f)) * 3.2f`），双臂兴奋高举摇摆，头顶不断冒出粉白爱心特效粒子 (`draw_hearts`)，嘴巴随语音开怀欢动。

#### (2) 💧 难过 (SAD)
- **概念意向**：落寞失意、失落沮丧、无精打采。
- **色彩氛围**：忧郁冰靛蓝 (`0x4A90E2`) 低饱和冷色调。
- **五官设计**：八字下垂忧伤眼 (`EYES_SAD`，外侧下搭) + **哀伤下撇唇动态开合** (`MOUTH_SAD`：下弯嘴角 $\leftrightarrow$ 下垂半张 $\leftrightarrow$ 哀愁开合说话) + 八字愁眉。
- **动作与特效**：木棉花耳软绵绵耷拉垂下（`tilt_ear_y += 3.2f`），双臂无力垂于身前腰侧，身体微沉低落叹气，嘴型保持八字下弯并随节拍动口述说。

#### (3) 🌸 害羞 (SHY) *(保留兼容)*
- **概念意向**：脸红腼腆、娇憨掩面、不好意思。
- **色彩氛围**：蜜桃娇粉 (`0xFF758F`) 柔和暖粉。
- **五官设计**：弯弯娇羞眯眯眼 (`EYES_SHY`，视线微斜) + **娇羞小巧开合唇** (`MOUTH_SHY`：`w` 波浪猫咪抿嘴 $\leftrightarrow$ 小巧半启 $\leftrightarrow$ 柔和娇憨开合说话）。
- **动作与特效**：**双颊浮现超大面积浓郁绯红点阵腮红**（`blush = 1.2f`），双手轻抬至脸颊下颌两侧做掩面遮羞姿态，身体害羞左右轻微扭身（`lean = sinf(t * 2.5f) * 1.5f`），嘴巴在遮面之间娇羞细语动口。

#### (4) 😭 哭泣 (CRY / CRYING)
- **概念意向**：委屈抽泣、感动泪崩、大哭宣泄。
- **色彩氛围**：泪滴晶蓝 (`0x00A8FF`) 清澈高亮水蓝色。
- **五官设计**：紧闭泪眼 (`EYES_CRY`) + **抽噎大哭开合大嘴** (`MOUTH_CRY`：扁嘴委屈 $\leftrightarrow$ 抽噎微启 $\leftrightarrow$ 哇哇大张哭泣说话) + 紧蹙八字眉。
- **动作与特效**：**双眼下方有两道动态流水般滚滚流淌的晶蓝瀑布泪流**，在下巴泛起溅射水花 (`draw_tears`)；双手举在眼角边不停抹泪抽泣；身体高频抽噎颤动，嘴型带着哭腔大口动口说话。

#### (5) 💢 生气 (ANGRY)
- **概念意向**：醒狮威严、气急败坏、炸毛红温。
- **色彩氛围**：烈焰燃橙红 (`0xFF3B30`) 强烈的警示赤红色。
- **五官设计**：倒三角锐利怒目 (`EYES_ANGRY`) + **怒斥呲牙动态大开合嘴** (`MOUTH_ANGRY`：咬牙切齿呲牙 $\leftrightarrow$ 怒目叱问獠牙半张 $\leftrightarrow$ 大声训话大张开合) + 倒竖烈焰怒眉。
- **动作与特效**：木棉花耳和醒狮角尖锐倒立竖起，身体气鼓鼓胀大（`j.a *= 1.05f`）并伴随暴怒高频震颤；**双手大叉腰气势汹汹**；额头跳动赛博怒火十字符号 💢 (`draw_anger_symbol`)，嘴巴带着怒火激烈训话开合。

#### (6) 💦 担忧 (WORRY) *(保留兼容)*
- **概念意向**：焦虑不安、流冷汗、纠结迟疑。
- **色彩氛围**：焦虑荧光黄 (`0xE2B714`) 警觉荧光黄。
- **五官设计**：大小眼波动不安眼 (`EYES_WORRY`) + **颤抖结巴动态口型** (`MOUTH_WORRY`：波折颤唇 $\leftrightarrow$ 结巴半张 $\leftrightarrow$ 紧张颤抖开合说话) + 一高一低纠结眉。
- **动作与特效**：**额头右侧挂有一颗硕大的晶莹冷汗滴 💧 缓缓滑落** (`draw_sweat_drop`)；双手紧贴在胸前紧张搓手扭绞；双耳一高一低打颤，嘴型颤颤巍巍、结结巴巴地动口说话。

#### (7) 😨 害怕 (FEARFUL) *(FunASR新增)*
- **概念意向**：惊恐发抖、冷汗直流、畏缩惊惧。
- **色彩氛围**：惊恐幽紫冷调 (`0x8E44AD`) 幽暗紫冷渐变。
- **五官设计**：大小紧缩眼 (`EYES_WORRY`) + 向上紧蹙惊恐八字眉 + **高频发颤结巴口型** (`MOUTH_WORRY`：颤抖唇 $\leftrightarrow$ 惊恐半开)。
- **动作与特效**：双耳惊恐向后外侧极度贴缩倒下，双臂抱于胸前高频哆嗦（`sinf(t * 36.0f) * 1.5f`），身体后缩下沉并挂有晶莹冷汗滴，伴随极度害怕的颤抖语调开合动口。

#### (8) 🤢 厌恶 (DISGUSTED) *(FunASR新增)*
- **概念意向**：嫌弃反感、别过头去、撇嘴嫌弃。
- **色彩氛围**：嫌弃暗青苔绿 (`0x16A085`) 暗浊青绿调。
- **五官设计**：斜视嫌弃大小眼 (`EYES_DISGUSTED`，右眼厌弃眯缝) + 一高一低反感撇眉 + **歪嘴下撇口型** (`MOUTH_DISGUSTED`：歪曲鄙夷唇 $\leftrightarrow$ 嫌弃说话开合)。
- **动作与特效**：身体与脸部嫌弃侧偏避让，单手嫌弃微抬挡在身前，另一手嫌弃后缩，双耳不对称撇斜，体现明显抗拒反感姿态。

#### (9) 😲 惊讶 (SURPRISED) *(FunASR新增)*
- **概念意向**：目瞪口呆、大吃一惊、耳耸惊呼。
- **色彩氛围**：惊奇耀金橙 (`0xFF9F43`) 亮丽闪耀金橙调。
- **五官设计**：滚圆瞪大圆眼 (`EYES_SURPRISED`，放大瞳孔光泽) + 高挑倒八字挑眉 + **圆形大张 O 型惊讶口型** (`MOUTH_O`：大圆口型随说话振动扩张)。
- **动作与特效**：木棉花耳瞬间受惊高高耸起伸长（1.35× 高度），双臂吃惊向后上方高高张开后仰，身体被惊起微仰后退，口型呈大大的惊讶 "O" 型说话。

---

### 3. 肢体与解剖几何结构规范 (Anatomy & Kinematics)

为了保证程序化绘制在任何状态下都比例和谐，肢体运动学遵循严格的基准解剖坐标：

1. **身体黄金中轴与躯干腰线**：
   - 身体中心点坐标为 $(j.cx, j.cy)$，底部双足在 $Y \approx 56$。
   - **双臂基准高度**：固定在身体纵向中点 `ay = j.cy + 10.5f`（世界坐标 $Y \approx 45$），处于头部下方与双足之间的腰身中线，杜绝手部长在头颈两侧的异样感。
2. **手掌肉垫与材质朝向**：
   - 手臂椭圆长半轴为 $ry = 5.0f$，短半轴为 $rx = 3.2f$。
   - 手臂底端局部坐标 `ly > 0.25f` 区域被着色为**醒狮琥珀金肉垫 (`C_GOLD_L`)**，作为手掌掌心。
   - 手掌朝向完全由肢体角度 $\theta$ 决定：
     - **自然垂落**（$\theta \approx \pm 0.15\,\text{rad}$）：金掌朝下/内收拢于腰际。
     - **说话摊开**（$\theta \approx \pm 2.42\,\text{rad}$）：手臂向斜上方 $138^\circ$ 伸展，金掌朝外上方开怀展出。
     - **叉腰生气**（$\theta \approx \pm 0.80\,\text{rad}$）：手肘向外挺起，双掌紧扣腰际。
     - **掩面遮羞/抹泪**：手臂向上抬起至脸颊/眼部高度（$ay \approx j.cy + 2.0f \sim 4.0f$）。

---

## 四、核心源文件导读

| 文件路径 | 职责与关键实现 |
| :--- | :--- |
| [`main/display/avatar/avatar_state.h`](../main/display/avatar/avatar_state.h) | 状态枚举定义（`MUSE_MODE_*`、`AVATAR_MODE_*`）与状态共享接口。 |
| [`main/display/avatar/avatar_pixel.h`](../main/display/avatar/avatar_pixel.h) | 像素渲染器外部 API：`muse_pixel_render(&pose)`、`muse_pixel_scale()` 等。 |
| [`main/display/avatar/avatar_pixel.c`](../main/display/avatar/avatar_pixel.c) | **核心光栅化引擎**：<br>- 调色板与配色方案（`SCHEMES`）<br>- 头部、木棉花冠、耳朵、四肢动作演算（`draw_avatar`）<br>- 眼睛表情解算（`draw_eye`）与嘴型（`draw_mouth`）<br>- 放大至屏幕像素（`muse_pixel_scale`） |
| [`main/display/lcd_display.cc`](../main/display/lcd_display.cc) | 承载 LVGL 渲染管线，在 `style_ == "muse"` 时启动 `RenderAvatarFrame()` 帧循环。 |
| [`main/application.cc`](../main/application.cc) | 状态机分发器：在设备状态流转（`HandleStateChangedEvent`）时调用 `display->SetAvatarMode(...)`。 |

---

## 五、开发与二次定制指南

### 1. 启用 Avatar 主题
在板级配置 `config.json`（如 `main/boards/espressif/esp32-s3-box-3/config.json`）中设置：
```json
{
  "display": {
    "style": "muse"
  }
}
```
当系统检测到 `style` 为 `"muse"` 时，`LcdDisplay` 将自动初始化 Avatar 绘图缓冲区并启动每秒 20-30 帧的渲染任务。

### 2. 状态与情绪联动代码位置

#### (1) 系统运行状态联动 (`main/application.cc`)
在 `HandleStateChangedEvent()` 中根据系统状态切换底模形态：
```cpp
switch (new_state) {
    case kDeviceStateIdle:
        display->SetAvatarMode(AVATAR_MODE_IDLE);
        break;
    case kDeviceStateListening:
        display->SetAvatarMode(AVATAR_MODE_LISTENING);
        break;
    case kDeviceStateThinking:
        display->SetAvatarMode(AVATAR_MODE_THINKING);
        break;
    case kDeviceStateSpeaking:
        display->SetAvatarMode(AVATAR_MODE_SPEAKING);
        break;
    case kDeviceStateFatalError:
        display->SetAvatarMode(AVATAR_MODE_ERROR);
        break;
    // ...
}
```

#### (2) 大模型对话与交互情绪叠加 (`main/display/lcd_display.cc`)
当云端下发 TTS 伴随的 `emotion`（如 `"happy"`, `"sad"`, `"shy"`, `"cry"`, `"angry"`, `"worry"`）或设备触发交互动作时：
```cpp
// 在接收到云端 JSON 或业务交互指令后
display->SetEmotion("sad");   // 支持 "sad", "unhappy", "depressed" 等
display->SetEmotion("shy");   // 脸红遮羞
display->SetEmotion("cry");   // 泪流抽泣
display->SetEmotion("angry"); // 叉腰怒火
display->SetEmotion("worry"); // 紧张冒冷汗
display->SetEmotion("happy"); // 欢跃爱心
display->SetEmotion("neutral"); // 恢复常态
```
在 `LcdDisplay::RenderAvatarFrame()` 中，`pose.mode` 与 `pose.emotion` 会正交融合传入光栅化器：若处于说话状态（`MUSE_MODE_SPEAKING`），嘴部自动保留对口型的音量开合，而眼睛、眉毛、木棉耳姿态与情绪粒子则生动体现当前情绪。

### 3. 自定义新状态或调整色彩
若需修改各状态的光环颜色或新增配色，修改 [`main/display/avatar/avatar_pixel.c#L85-L93`](../main/display/avatar/avatar_pixel.c#L85-L93) 的 `SCHEMES` 数组：
```c
static const scheme_t SCHEMES[MUSE_MODE_COUNT] = {
    [MUSE_MODE_BOOT]      = { { 0xffffff, 0xcff8ff, 0x7be3ff, 0x1ba7d4 }, 0x00e1ff },
    [MUSE_MODE_IDLE]      = { { 0xfff6f2, 0xffd3c7, 0xff8c80, 0xde3535 }, 0xff6150 },
    // 依序为 4 阶光晕渐变 (白到深) 以及 UI 重点色 (accent)
};
```
若需定制某状态下的手臂动作、五官形状，直接在 `avatar_pixel.c` 中针对 `switch (mode)` 分支调整数学公式即可，无需制作贴图。
