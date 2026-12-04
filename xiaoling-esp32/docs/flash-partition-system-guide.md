# Flash 分区系统架构与生命周期指南 (Flash Partition System Guide)

本文档针对 **AI小灵（`xiaoling-esp32`）** 的 **Flash 分区表（Partition Table）系统**进行全面深入的架构剖析，详细梳理其**分配机制、各分区存储内容、二进制数据组织格式、以及各存储信息的读写时机与生命周期**。

---

## 一、Flash 分区系统概述与设计背景

ESP32 固件不仅需要容纳程序代码，还需要管理运行期配置、射频参数、双备份容灾升级，以及体积庞大的离线神经网络模型、字体和多媒体资源。XiaoZhi 的分区系统旨在解决以下关键问题：

1. **高可靠 A/B 双固件升级与回滚**：防止 OTA 中断或固件崩溃导致设备变砖。
2. **海量多媒体与 AI 模型资产动态热更新**：支持在线更换唤醒词模型、字体和 UI 皮肤，无需重新烧录完整固件。
3. **断电安全的资产写入**：防止网络中断或意外掉电损坏资产导致系统不可用。
4. **出厂设备身份隔离**：将用户配置与出厂生产凭证物理隔离。

### v1 到 v2 分区架构演进

| 特性 | v1 分区结构 (`partitions/v1/`) | v2 分区结构 (`partitions/v2/`) |
| :--- | :--- | :--- |
| **模型存储** | 固定的 960KB `model` 分区（仅存静态离线唤醒词） | **废弃** `model` 分区，由 `assets` 分区统一承载 |
| **应用分区** | 双 6MB `ota_0` / `ota_1` | 压缩至 3MB ~ 4MB，腾出空间给动态资产 |
| **资产分区** | 无 | **新增 `assets` 分区**（2MB ~ 16MB），支持网络热更新 |
| **内容加载** | 仅支持编译期静态打包资源 | 完整支持字体、离线唤醒词、表情、皮肤等在线下载 |

---

## 二、分区分配机制与配置流水线

### 1. 配置生效流水线

```
+------------------------------------+
|  main/boards/<vendor>/config.json  |  (板级自定义覆盖)
+------------------------------------+
                   │
                   ▼
+------------------------------------+
|        sdkconfig.defaults*         |  (SoC 芯片架构默认配置)
+------------------------------------+
                   │
                   ▼
+------------------------------------+
|         scripts/build.py           |  (编译构建调度器)
+------------------------------------+
                   │
                   ▼
+------------------------------------+
|        partitions/v2/*.csv         |  (最终生成的 Flash 分区布局)
+------------------------------------+
```

- **默认基准**：在 [`sdkconfig.defaults`](../sdkconfig.defaults#L14-L16) 中，工程默认采用 **16MB Flash** 的 v2 自定义分区表：
  ```ini
  CONFIG_PARTITION_TABLE_CUSTOM=y
  CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions/v2/16m.csv"
  CONFIG_PARTITION_TABLE_OFFSET=0x8000
  ```
- **芯片级特化**：
  - ESP32 原版（4MB Flash）：[`sdkconfig.defaults.esp32`](../sdkconfig.defaults.esp32#L2) $\rightarrow$ `"partitions/v2/4m.csv"`
  - ESP32-C3 / C6（MMU 寻址页受限）：[`sdkconfig.defaults.esp32c3`](../sdkconfig.defaults.esp32c3#L1) $\rightarrow$ `"partitions/v2/16m_c3.csv"`
- **板级特化**：具体的开发板可以在自己的 `config.json` 中覆盖 `CONFIG_PARTITION_TABLE_CUSTOM_FILENAME`（如 8MB Flash 设备配置为 `"partitions/v2/8m.csv"`，32MB 设备配置为 `"partitions/v2/32m.csv"`）。

---

### 2. 分区布局规格表（按 Flash 容量划分）

| 分区名 (`Name`) | 分区类型 (`Type / SubType`) | 4MB (`4m.csv`) | 8MB (`8m.csv`) | 16MB 标准 (`16m.csv`) | 16MB-C3 (`16m_c3.csv`) | 32MB (`32m.csv`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`nvsfactory`** | `data / nvs` | — | — | — | — | 200 KB |
| **`nvs`** | `data / nvs` | 16 KB | 16 KB | 16 KB | 16 KB | 840 KB |
| **`otadata`** | `data / ota` | 8 KB | 8 KB | 8 KB | 8 KB | 8 KB |
| **`phy_init`** | `data / phy` | 4 KB | 4 KB | 4 KB | 4 KB | 4 KB |
| **`factory`** | `app / factory` | ~3 MB (`0x2F0000`) | — | — | — | — |
| **`ota_0`** | `app / ota_0` | — | 3 MB | 4 MB (`0x3F0000`) | 4 MB | 4 MB |
| **`ota_1`** | `app / ota_1` | — | 3 MB | 4 MB (`0x3F0000`) | 4 MB | 4 MB |
| **`assets`** | `data / spiffs` | 1 MB | 2 MB | **8 MB** | **4 MB** | **16 MB** |

> [!IMPORTANT]
> **关键设计细节**：
> 1. **4MB Flash 无 OTA 双备份**：由于固件体积通常需要 2.5MB 以上，4MB Flash 放不下两个 App 分区，因此只分配单个 `factory` 分区加 1MB `assets` 分区，固件更新需通过串口重新烧录。
> 2. **ESP32-C3 / C6 的 MMU 映射限制**：ESP32-C3 的内部 MMU 数据虚存页数量有限（`spi_flash_mmap_get_free_pages` 较少），若 `assets` 分区过大将导致 `esp_partition_mmap` 失败。因此 C3/C6 采用专用的 `16m_c3.csv`，将 `assets` 严格限制在 4MB 以内。

---

## 三、每个分区各自存储的内容详解

### 1. `nvs` 与 `nvsfactory` (Non-Volatile Storage)
- **`nvs`（普通运行期配置区）**：
  ESP-IDF 标准的键值对数据库，通过 [`Settings`](../main/settings.h) 类进行统一封装访问。
  - `wifi` 命名空间：Wi-Fi SSID、密码、配网状态、自定义 OTA 检查 URL（`ota_url`）。
  - `audio` 命名空间：喇叭音量（`volume`）。
  - `display` 命名空间：背光亮度（`brightness`）、UI 主题名（`theme`）。
  - `assets` 命名空间：待下载的资产包 URL（`download_url`）。
  - `websocket` / `mqtt` 命名空间：Token、认证凭证、服务器端点。
  - 板级控制：舵机/机械臂中位校准参数（`*_trims`）、LED 灯效模式等。
- **`nvsfactory`（出厂产测工厂区）**：
  仅存在于特定 32MB 商用板卡（如 SenseCAP Watcher）。与普通 `nvs` 分区物理隔离，存储出厂烧录的设备硬件唯一标识（MAC、EUI、出厂预置私钥）。用户恢复出厂设置或擦除 `nvs` 时不会丢失设备出厂身份。

### 2. `otadata` (OTA 状态引导记录)
- 占用 8KB（包含两个互为备份的 4KB 扇区）。
- 存储当前运行哪个固件分区（`ota_0` 还是 `ota_1`）的计数序号以及状态标记（如 `ESP_OTA_IMG_VALID`、`ESP_OTA_IMG_PENDING_VERIFY`）。
- Bootloader 在上电瞬间读取此分区决定加载哪个 App 分区。

### 3. `phy_init` (RF 物理层初始化数据)
- 占用 4KB。
- 存储 Wi-Fi 和 Bluetooth 射频前端在出厂初次校准时测得的频偏、发射功率等模拟校准参数。避免每次冷启动都重新执行耗时的全套 RF 校准。

### 4. `ota_0` / `ota_1` (`factory`) (固件代码分区)
- 存储编译生成的原始固件镜像（可执行二进制）：
  - ESP-IDF App Image 头部元数据（Magic Byte、段数量、入口地址、安全签名）。
  - 代码段（`.text`）、只读数据段（`.rodata`）、初始化数据段（`.data`）。
  - 嵌入固件内部的备用资源（如默认提示音、极简英文字体等）。

### 5. `assets` (动态打包资源容器)
采用专有的打包二进制格式组织（参见 [`main/assets.cc`](../main/assets.cc) 与 `scripts/build_default_assets.py`），利用 `esp_partition_mmap` 直接进行零拷贝只读映射：

```
+---------------------------------------------------------------------------------+
| Offset 0..11: Assets Header (12 Bytes)                                          |
|   uint32_t stored_files   | uint32_t stored_chksum   | uint32_t stored_len      |
+---------------------------------------------------------------------------------+
| Offset 12..N: File Index Table (stored_files * 44 Bytes)                        |
|   char asset_name[32]     | uint32_t asset_size      | uint32_t asset_offset    |
|   uint16_t asset_width    | uint16_t asset_height                               |
+---------------------------------------------------------------------------------+
| Payload Data: 各资产文件内容实体（各文件以 'Z' 'Z' (0x5a 0x5a) 魔数开头）          |
|   - index.json          : 资源清单声明（版本号、字体名、模型名、表情包配置、皮肤）  |
|   - srmodels.bin        : ESP-SR 神经网络离线语音唤醒模型文件                   |
|   - text_font (CBin)    : 点阵字库文件（中文、英文、符号）                      |
|   - emoji_collection    : 表情包图片/动画 (Raw RGB565 / EAF 格式)               |
|   - skin                : UI 主题皮肤背景图、配色方案                           |
|   - sounds              : 系统本地提示音与特效音 (OGG/WAV)                      |
+---------------------------------------------------------------------------------+
```

---

## 四、生命周期与读写时机时序分析

分区系统在设备生命周期的各个阶段具有严格的读写权限和执行顺序：

```mermaid
sequenceDiagram
    autonumber
    participant Host as 电脑/烧录器 (Host)
    participant Boot as 二级引导程序 (Bootloader)
    participant Kernel as 应用程序 (Application)
    participant Server as 云端服务器 (Server)
    participant Flash as Flash 存储介质 (Partitions)

    Note over Host,Flash: 阶段 1：出厂烧录
    Host->>Flash: 烧录 bootloader, partition-table, otadata, ota_0, assets

    Note over Boot,Flash: 阶段 2：上电引导
    Boot->>Flash: 读取 otadata (确认活跃固件槽位)
    Boot->>Flash: 校验 ota_0/ota_1 头部与签名
    Boot->>Kernel: 跳转执行活跃固件

    Note over Kernel,Flash: 阶段 3：系统启动初始化
    Kernel->>Flash: nvs_flash_init() (若损坏则自动 Erase 重建)
    Kernel->>Flash: 读取 assets 头部 12 字节校验和并执行 esp_partition_mmap
    Kernel->>Flash: 若处于 PENDING_VERIFY 则标记 VALID (取消回滚)

    Note over Kernel,Flash: 阶段 4：日常运行 (Runtime)
    Kernel->>Flash: 读写 Settings (音量、亮度、Wi-Fi 凭证实时存入 nvs)
    Kernel->>Flash: 零拷贝内存映射读取 assets 中的字体、图片、唤醒词

    Note over Kernel,Server: 阶段 5：OTA 固件与资产热更新
    Server-->>Kernel: 下发新固件 URL / 新 assets URL
    Kernel->>Flash: 边下载固件边写入闲置分区 (ota_1) -> 更新 otadata
    Kernel->>Flash: 边下载资产边擦除写入 assets -> 校验通过后写 Header
```

### 1. 阶段 1：出厂 / 编译烧录期（Build & Flashing）
- **操作者**：Host 端 `esptool.py` 烧录工具。
- **触发时机**：生产线初始刷机或开发者 USB 烧录。
- **行为**：
  - `otadata`：写入初始值，指向 `ota_0`。
  - `ota_0`：写入完整的编译固件。
  - `assets`：写入预生成的默认资产包（包含中文字体、唤醒词模型 `srmodels.bin` 等）。
  - `nvsfactory`：仅在出厂产测时一次性烧录硬件序列号等凭据。

### 2. 阶段 2：系统引导期（Bootloader Execution）
- **操作者**：ESP-IDF 二级引导程序（Bootloader）。
- **触发时机**：每次芯片上电冷启动或复位（Reset）。
- **行为**：
  - 读取 `otadata` 分区确定启动目标（`ota_0` 或 `ota_1`）。
  - 检查目标 App 分区的有效性，验证 SHA256。
  - 配置 Flash MMU 映射，跳转到目标固件的入口执行。

### 3. 阶段 3：应用程序初始化期（`app_main`）
- **操作者**：固件主任务。
- **触发时机**：固件启动初期。
- **行为**：
  1. **NVS 初始化**（[`main/main.cc#L17-L23`](../main/main.cc#L17-L23)）：调用 `nvs_flash_init()`。若遇到 `ESP_ERR_NVS_NO_FREE_PAGES` 或版本不匹配，自动调用 `nvs_flash_erase()` 擦除重置，确保配置区自愈。
  2. **资产映射**（[`main/assets.cc#L149-L226`](../main/assets.cc#L149-L226)）：
     - 读取 `assets` 头部 12 字节（文件数、校验和、有效长度）。
     - 通过 `spi_flash_mmap_get_free_pages()` 检查可用 MMU 页大小，防止溢出。
     - 调用 `esp_partition_mmap()` 建立虚存只读映射。
     - 计算校验和，校验通过后解析文件索引表并加载 `index.json`、离线语音模型及字体。
  3. **OTA 状态确认**（[`main/ota.cc#L260-L270`](../main/ota.cc#L260-L270)）：
     - 若当前固件由新升级启动，处于 `ESP_OTA_IMG_PENDING_VERIFY` 状态，调用 `esp_ota_mark_app_valid_cancel_rollback()` 确认固件健康，更新 `otadata` 取消安全回滚。

### 4. 阶段 4：日常运行期（Runtime）
- **`nvs`**：**频繁读写**。
  - 用户调节音量、亮度、开关功能时，立即写入 NVS。
  - 首次配网或修改 Wi-Fi 时，由底层 Wi-Fi 栈持久化写入。
- **`assets`**：**只读**。
  - 界面刷新文字、绘制图标、语音引擎识别唤醒词时，直接访问 mmap 虚拟内存指针，不占用 DRAM 物理内存，也不发生任何 Flash 写入。

### 5. 阶段 5：OTA 固件与资源升级期（Update & Hot Reload）
在此阶段 Flash 会发生大面积擦除与写入：

#### (1) 固件 OTA 升级
- **调用入口**：[`Ota::Upgrade()`](../main/ota.cc#L272)
- **寻找写入槽**：调用 `esp_ota_get_next_update_partition(NULL)` 自动选择**非当前运行**的空闲应用分区（运行 `ota_0` 则选择 `ota_1`）。
- **流式写入**：通过 HTTP 流式拉取数据，以 4KB 扇区为单位调用 `esp_ota_write()` 写入 Flash。
- **提交引导**：整包写入并完成签名校验后，调用 `esp_ota_set_boot_partition(update_partition)` 修改 `otadata`，下次重启即加载新系统。

#### (2) 资产包热更新（Assets Progressive Download）
- **调用入口**：[`Assets::Download()`](../main/assets.cc#L489)
- **触发方式**：MCP 工具 `self.assets.set_download_url` 写入 NVS，在启动时由 [`Application::CheckAssetsVersion()`](../main/application.cc#L396) 自动触发。
- **原子性断电安全设计**：
  1. 调用 `UnApplyPartition()` 解除原有的 mmap 映射。
  2. **跳过前 12 字节 Header**，边下载边擦除并写入从偏移量 12 开始的 Payload 实体数据。
  3. 当且仅当下载完全结束、总长度完全一致时，才将**最前方的 12 字节 Header 写入 offset 0**。
  4. 重新执行 `InitializePartition()` 和 `Apply()`，实现无需重启的字体、模型、主题热替换。
  > [!TIP]
  > **为什么跳过前 12 字节写入？**
  > 如果中途掉电或网络断开，由于 Header 尚未写入（或内容不合法），校验和必定不匹配。系统在下次开机时会判定资产损坏并优雅降级使用内置基础字体，绝不会因残缺资产导致崩溃变砖。

### 6. 阶段 6：故障回滚与恢复出厂设置（Rollback & Reset）
- **固件回滚（Rollback）**：
  升级新固件后若发生死循环、看门狗超时或 Crash，无法执行到确认健康代码。硬件复位后，Bootloader 会在 `otadata` 中将新固件标记为无效，并自动切回旧固件分区启动。
- **配置重置（Factory Reset）**：
  用户通过按键触发恢复出厂设置时，系统仅擦除 `nvs` 分区。`assets` 资产文件、系统固件以及 `nvsfactory` 出厂身份不受任何影响。

---

## 五、开发与维护关键指南

1. **绝对禁止修改既有板卡的固定引脚与分区偏移**：
   已出厂设备的 OTA 依赖固定的分区偏移与大小。若调整 `ota_0` / `ota_1` 尺寸，会导致旧设备无法跨版本 OTA。如需调整，应新增独立的开发板或变体名称。
2. **分区边界 64KB 对齐**：
   Flash MMU 映射是以 64KB 为一个 Page。`ota_*` 和 `assets` 分区的 Offset 及 Size 必须严格按 64KB（`0x10000`）对齐，否则会导致 MMU 映射失败。
3. **ESP32-C3 / C6 的 Assets 尺寸上限**：
   为 C3 或 C6 添加自定义分区时，`assets` 分区最大不要超过 4MB，避免因内部可用 MMU 页不足导致开机初始化失败。
