#include "lcd_display.h"
#include "assets/lang_config.h"
#include "gif/lvgl_gif.h"
#include "lvgl_theme.h"
#include "settings.h"

#include <esp_err.h>
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_lvgl_port.h>
#include <esp_psram.h>
#include <esp_timer.h>
#include <material_symbols.h>
#include <noto_emoji.h>
#include <src/misc/cache/lv_cache.h>
#include <strings.h>
#include <algorithm>
#include <cstring>
#include <vector>
#include "avatar/avatar_pixel.h"
#include "avatar/avatar_state.h"

#include "application.h"
#include "board.h"

#define TAG "LcdDisplay"

LV_FONT_DECLARE(BUILTIN_TEXT_FONT);
LV_FONT_DECLARE(BUILTIN_ICON_FONT);
LV_FONT_DECLARE(font_material_symbols_30_4);
LV_FONT_DECLARE(font_noto_emoji_30_4);

void LcdDisplay::InitializeLcdThemes() {
    auto text_font = std::make_shared<LvglBuiltInFont>(&BUILTIN_TEXT_FONT);
    auto icon_font = std::make_shared<LvglBuiltInFont>(&BUILTIN_ICON_FONT);
    auto large_icon_font = std::make_shared<LvglBuiltInFont>(&font_material_symbols_30_4);
    auto emoji_font = std::make_shared<LvglBuiltInFont>(&font_noto_emoji_30_4);

    // light theme
    auto light_theme = new LvglTheme("light");
    light_theme->set_background_color(lv_color_hex(0xFFFFFF));
    light_theme->set_text_color(lv_color_hex(0x000000));
    light_theme->set_chat_background_color(lv_color_hex(0xE0E0E0));
    light_theme->set_user_bubble_color(lv_color_hex(0x00FF00));
    light_theme->set_assistant_bubble_color(lv_color_hex(0xDDDDDD));
    light_theme->set_system_bubble_color(lv_color_hex(0xFFFFFF));
    light_theme->set_system_text_color(lv_color_hex(0x000000));
    light_theme->set_border_color(lv_color_hex(0x000000));
    light_theme->set_low_battery_color(lv_color_hex(0x000000));
    light_theme->set_text_font(text_font);
    light_theme->set_icon_font(icon_font);
    light_theme->set_large_icon_font(large_icon_font);
    light_theme->set_emoji_font(emoji_font);

    // dark theme
    auto dark_theme = new LvglTheme("dark");
    dark_theme->set_background_color(lv_color_hex(0x000000));
    dark_theme->set_text_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_chat_background_color(lv_color_hex(0x1F1F1F));
    dark_theme->set_user_bubble_color(lv_color_hex(0x00FF00));
    dark_theme->set_assistant_bubble_color(lv_color_hex(0x222222));
    dark_theme->set_system_bubble_color(lv_color_hex(0x000000));
    dark_theme->set_system_text_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_border_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_low_battery_color(lv_color_hex(0xFF0000));
    dark_theme->set_text_font(text_font);
    dark_theme->set_icon_font(icon_font);
    dark_theme->set_large_icon_font(large_icon_font);
    dark_theme->set_emoji_font(emoji_font);

    auto& theme_manager = LvglThemeManager::GetInstance();
    theme_manager.RegisterTheme("light", light_theme);
    theme_manager.RegisterTheme("dark", dark_theme);
}

LcdDisplay::LcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel, int width,
                       int height)
    : panel_io_(panel_io), panel_(panel) {
    width_ = width;
    height_ = height;

    // Initialize LCD themes
    InitializeLcdThemes();

    // 仅使用穗小灵 (Muse Avatar) 唯一显示模式，清理经典图文模式
    style_ = "muse";

    // Load theme from settings (default to dark)
    Settings settings("display", false);
    std::string theme_name = settings.GetString("theme", "dark");
    current_theme_ = LvglThemeManager::GetInstance().GetTheme(theme_name);
    if (current_theme_ == nullptr) {
        current_theme_ = LvglThemeManager::GetInstance().GetTheme("dark");
    }

    // Create a timer to hide the preview image
    esp_timer_create_args_t preview_timer_args = {
        .callback =
            [](void* arg) {
                LcdDisplay* display = static_cast<LcdDisplay*>(arg);
                display->SetPreviewImage(nullptr);
            },
        .arg = this,
        .dispatch_method = ESP_TIMER_TASK,
        .name = "preview_timer",
        .skip_unhandled_events = false,
    };
    esp_timer_create(&preview_timer_args, &preview_timer_);
}

SpiLcdDisplay::SpiLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel,
                             int width, int height, int offset_x, int offset_y, bool mirror_x,
                             bool mirror_y, bool swap_xy)
    : LcdDisplay(panel_io, panel, width, height) {
    // draw black
    std::vector<uint16_t> buffer(width_, 0x0000);
    for (int y = 0; y < height_; y++) {
        esp_lcd_panel_draw_bitmap(panel_, 0, y, width_, y + 1, buffer.data());
    }

    // Set the display to on
    ESP_LOGI(TAG, "Turning display on");
    {
        esp_err_t __err = esp_lcd_panel_disp_on_off(panel_, true);
        if (__err == ESP_ERR_NOT_SUPPORTED) {
            ESP_LOGW(TAG, "Panel does not support disp_on_off; assuming ON");
        } else {
            ESP_ERROR_CHECK(__err);
        }
    }

    ESP_LOGI(TAG, "Initialize LVGL library");
    lv_init();

#if CONFIG_SPIRAM
    // lv image cache, currently only PNG is supported
    size_t psram_size_mb = esp_psram_get_size() / 1024 / 1024;
    if (psram_size_mb >= 8) {
#if CONFIG_LV_USE_BUILTIN_MALLOC
        // Base TLSF pool is CONFIG_LV_MEM_SIZE_KILOBYTES in PSRAM; grow it so
        // the 2MB decoded-image cache does not exhaust a 2MB-PSRAM-safe pool.
        // TLSF rejects any single pool larger than LV_MEM_SIZE when
        // LV_MEM_POOL_EXPAND_SIZE is 0 (block_size_max = 1 << ceil(log2(LV_MEM_SIZE))).
        const size_t extra_total = 2560 * 1024;
        const size_t chunk_size = LV_MEM_SIZE;
        size_t added = 0;
        while (added < extra_total) {
            size_t this_chunk = extra_total - added;
            if (this_chunk > chunk_size) {
                this_chunk = chunk_size;
            }
            void* pool = heap_caps_malloc(this_chunk, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
            if (pool == nullptr || lv_mem_add_pool(pool, this_chunk) == nullptr) {
                if (pool != nullptr) {
                    heap_caps_free(pool);
                }
                ESP_LOGE(TAG, "Failed to add %uKB LVGL PSRAM pool (added %uKB)",
                         (unsigned)(this_chunk / 1024), (unsigned)(added / 1024));
                break;
            }
            added += this_chunk;
        }
        if (added == extra_total) {
            ESP_LOGI(TAG, "Added %uKB LVGL pool in PSRAM", (unsigned)(added / 1024));
        }
#endif
        lv_image_cache_resize(2 * 1024 * 1024, true);
        ESP_LOGI(TAG, "Use 2MB of PSRAM for image cache");
    } else if (psram_size_mb >= 2) {
        lv_image_cache_resize(512 * 1024, true);
        ESP_LOGI(TAG, "Use 512KB of PSRAM for image cache");
    }
#endif

    ESP_LOGI(TAG, "Initialize LVGL port");
    lvgl_port_cfg_t port_cfg = ESP_LVGL_PORT_INIT_CONFIG();
    port_cfg.task_priority = 1;
#if CONFIG_SOC_CPU_CORES_NUM > 1
    port_cfg.task_affinity = 1;
#endif
    lvgl_port_init(&port_cfg);

    ESP_LOGI(TAG, "Adding LCD display");
    // SPI LCD still needs an internal DMA bounce buffer for PSRAM sources.
    // A full-frame transfer (~150KB) cannot allocate that bounce buffer, so
    // keep a small DMA strip in internal SRAM and partial refresh.
    const lvgl_port_display_cfg_t display_cfg = {
        .io_handle = panel_io_,
        .panel_handle = panel_,
        .control_handle = nullptr,
        .buffer_size = static_cast<uint32_t>(width_ * 20),
        .double_buffer = false,
        .trans_size = 0,
        .hres = static_cast<uint32_t>(width_),
        .vres = static_cast<uint32_t>(height_),
        .monochrome = false,
        .rotation =
            {
                .swap_xy = swap_xy,
                .mirror_x = mirror_x,
                .mirror_y = mirror_y,
            },
        .color_format = LV_COLOR_FORMAT_RGB565,
        .flags =
            {
                .buff_dma = 1,
                .buff_spiram = 0,
                .sw_rotate = 0,
                .swap_bytes = 1,
                .full_refresh = 0,
                .direct_mode = 0,
            },
    };

    display_ = lvgl_port_add_disp(&display_cfg);
    if (display_ == nullptr) {
        ESP_LOGE(TAG, "Failed to add display");
        return;
    }

    if (offset_x != 0 || offset_y != 0) {
        lv_display_set_offset(display_, offset_x, offset_y);
    }
}

// RGB LCD implementation
RgbLcdDisplay::RgbLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel,
                             int width, int height, int offset_x, int offset_y, bool mirror_x,
                             bool mirror_y, bool swap_xy)
    : LcdDisplay(panel_io, panel, width, height) {
    // draw black
    std::vector<uint16_t> buffer(width_, 0x0000);
    for (int y = 0; y < height_; y++) {
        esp_lcd_panel_draw_bitmap(panel_, 0, y, width_, y + 1, buffer.data());
    }

    ESP_LOGI(TAG, "Initialize LVGL library");
    lv_init();

    ESP_LOGI(TAG, "Initialize LVGL port");
    lvgl_port_cfg_t port_cfg = ESP_LVGL_PORT_INIT_CONFIG();
    port_cfg.task_priority = 1;
    port_cfg.timer_period_ms = 50;
    lvgl_port_init(&port_cfg);

    ESP_LOGI(TAG, "Adding LCD display");
    const lvgl_port_display_cfg_t display_cfg = {
        .io_handle = panel_io_,
        .panel_handle = panel_,
        .buffer_size = static_cast<uint32_t>(width_ * 20),
        .double_buffer = true,
        .hres = static_cast<uint32_t>(width_),
        .vres = static_cast<uint32_t>(height_),
        .rotation =
            {
                .swap_xy = swap_xy,
                .mirror_x = mirror_x,
                .mirror_y = mirror_y,
            },
        .flags =
            {
                .buff_dma = 1,
                .swap_bytes = 0,
                .full_refresh = 1,
                .direct_mode = 1,
            },
    };

    const lvgl_port_display_rgb_cfg_t rgb_cfg = {.flags = {
                                                     .bb_mode = true,
                                                     .avoid_tearing = true,
                                                 }};

    display_ = lvgl_port_add_disp_rgb(&display_cfg, &rgb_cfg);
    if (display_ == nullptr) {
        ESP_LOGE(TAG, "Failed to add RGB display");
        return;
    }

    if (offset_x != 0 || offset_y != 0) {
        lv_display_set_offset(display_, offset_x, offset_y);
    }
}

MipiLcdDisplay::MipiLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel,
                               int width, int height, int offset_x, int offset_y, bool mirror_x,
                               bool mirror_y, bool swap_xy)
    : LcdDisplay(panel_io, panel, width, height) {
    ESP_LOGI(TAG, "Initialize LVGL library");
    lv_init();

    ESP_LOGI(TAG, "Initialize LVGL port");
    lvgl_port_cfg_t port_cfg = ESP_LVGL_PORT_INIT_CONFIG();
    lvgl_port_init(&port_cfg);

    ESP_LOGI(TAG, "Adding LCD display");
    const lvgl_port_display_cfg_t disp_cfg = {
        .io_handle = panel_io,
        .panel_handle = panel,
        .control_handle = nullptr,
        .buffer_size = static_cast<uint32_t>(width_ * 50),
        .double_buffer = false,
        .hres = static_cast<uint32_t>(width_),
        .vres = static_cast<uint32_t>(height_),
        .monochrome = false,
        /* Rotation values must be same as used in esp_lcd for initial settings of the screen */
        .rotation =
            {
                .swap_xy = swap_xy,
                .mirror_x = mirror_x,
                .mirror_y = mirror_y,
            },
        .flags =
            {
                .buff_dma = true,
                .buff_spiram = false,
                .sw_rotate = true,
            },
    };

    const lvgl_port_display_dsi_cfg_t dpi_cfg = {.flags = {
                                                     .avoid_tearing = false,
                                                 }};
    display_ = lvgl_port_add_disp_dsi(&disp_cfg, &dpi_cfg);
    if (display_ == nullptr) {
        ESP_LOGE(TAG, "Failed to add display");
        return;
    }

    if (offset_x != 0 || offset_y != 0) {
        lv_display_set_offset(display_, offset_x, offset_y);
    }
}

void LcdDisplay::CleanupUI() {
    SetPreviewImage(nullptr);

    // Clean up GIF controller
    if (gif_controller_) {
        gif_controller_->Stop();
        gif_controller_.reset();
    }

    if (avatar_timer_ != nullptr) {
        esp_timer_stop(avatar_timer_);
        esp_timer_delete(avatar_timer_);
        avatar_timer_ = nullptr;
    }
    if (avatar_image_ != nullptr) {
        lv_obj_del(avatar_image_);
        avatar_image_ = nullptr;
    }
    if (avatar_buffer_ != nullptr) {
        free(avatar_buffer_);
        avatar_buffer_ = nullptr;
    }

    if (activation_card_ != nullptr) {
        lv_obj_del(activation_card_);
        activation_card_ = nullptr;
        activation_qr_ = nullptr;
        activation_code_label_ = nullptr;
    }
    if (activation_qr_buf_ != nullptr) {
        free(activation_qr_buf_);
        activation_qr_buf_ = nullptr;
    }

    if (preview_image_ != nullptr) {
        lv_obj_del(preview_image_);
        preview_image_ = nullptr;
    }
    if (chat_message_label_ != nullptr) {
        lv_obj_del(chat_message_label_);
        chat_message_label_ = nullptr;
    }
    if (emoji_label_ != nullptr) {
        lv_obj_del(emoji_label_);
        emoji_label_ = nullptr;
    }
    if (emoji_image_ != nullptr) {
        lv_obj_del(emoji_image_);
        emoji_image_ = nullptr;
    }
    if (emoji_box_ != nullptr) {
        lv_obj_del(emoji_box_);
        emoji_box_ = nullptr;
    }
    if (content_ != nullptr) {
        lv_obj_del(content_);
        content_ = nullptr;
    }
    if (bottom_bar_ != nullptr) {
        lv_obj_del(bottom_bar_);
        bottom_bar_ = nullptr;
    }
    if (status_bar_ != nullptr) {
        lv_obj_del(status_bar_);
        status_bar_ = nullptr;
    }
    if (top_bar_ != nullptr) {
        lv_obj_del(top_bar_);
        top_bar_ = nullptr;
    }
    if (side_bar_ != nullptr) {
        lv_obj_del(side_bar_);
        side_bar_ = nullptr;
    }
    if (low_battery_popup_ != nullptr) {
        lv_obj_del(low_battery_popup_);
        low_battery_popup_ = nullptr;
    }
    if (container_ != nullptr) {
        lv_obj_del(container_);
        container_ = nullptr;
    }

    // Reset status bar label pointers and cached states
    network_label_ = nullptr;
    status_label_ = nullptr;
    notification_label_ = nullptr;
    mute_label_ = nullptr;
    battery_label_ = nullptr;
    low_battery_label_ = nullptr;
    network_icon_ = nullptr;
    battery_icon_ = nullptr;
    last_displayed_clock_min_ = -1;
}

LcdDisplay::~LcdDisplay() {
    CleanupUI();

    if (preview_timer_ != nullptr) {
        esp_timer_stop(preview_timer_);
        esp_timer_delete(preview_timer_);
        preview_timer_ = nullptr;
    }

    if (display_ != nullptr) {
        lv_display_delete(display_);
        display_ = nullptr;
    }

    if (panel_ != nullptr) {
        esp_lcd_panel_del(panel_);
        panel_ = nullptr;
    }
    if (panel_io_ != nullptr) {
        esp_lcd_panel_io_del(panel_io_);
        panel_io_ = nullptr;
    }
}

bool LcdDisplay::Lock(int timeout_ms) { return lvgl_port_lock(timeout_ms); }

void LcdDisplay::Unlock() { lvgl_port_unlock(); }

#if CONFIG_USE_WECHAT_MESSAGE_STYLE
void LcdDisplay::SetupUI_Default() {
    auto lvgl_theme = static_cast<LvglTheme*>(current_theme_);
    auto text_font = lvgl_theme->text_font()->font();
    auto icon_font = lvgl_theme->icon_font()->font();
    auto large_icon_font = lvgl_theme->large_icon_font()->font();

    auto screen = lv_screen_active();
    lv_obj_set_style_text_font(screen, text_font, 0);
    lv_obj_set_style_text_color(screen, lvgl_theme->text_color(), 0);
    lv_obj_set_style_bg_color(screen, lvgl_theme->background_color(), 0);

    /* Container */
    container_ = lv_obj_create(screen);
    lv_obj_set_size(container_, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_radius(container_, 0, 0);
    lv_obj_set_flex_flow(container_, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_all(container_, 0, 0);
    lv_obj_set_style_border_width(container_, 0, 0);
    lv_obj_set_style_pad_row(container_, 0, 0);
    lv_obj_set_style_bg_color(container_, lvgl_theme->background_color(), 0);
    lv_obj_set_style_border_color(container_, lvgl_theme->border_color(), 0);

    /* Layer 1: Top bar - for status icons */
    top_bar_ = lv_obj_create(container_);
    lv_obj_set_size(top_bar_, LV_HOR_RES, LV_SIZE_CONTENT);
    lv_obj_set_style_radius(top_bar_, 0, 0);
    lv_obj_set_style_bg_opa(top_bar_, LV_OPA_50, 0);  // 50% opacity background
    lv_obj_set_style_bg_color(top_bar_, lvgl_theme->background_color(), 0);
    lv_obj_set_style_border_width(top_bar_, 0, 0);
    lv_obj_set_style_pad_all(top_bar_, 0, 0);
    lv_obj_set_style_pad_top(top_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_bottom(top_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_left(top_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_pad_right(top_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_flex_flow(top_bar_, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(top_bar_, LV_FLEX_ALIGN_SPACE_BETWEEN, LV_FLEX_ALIGN_CENTER,
                          LV_FLEX_ALIGN_CENTER);
    lv_obj_set_scrollbar_mode(top_bar_, LV_SCROLLBAR_MODE_OFF);

    // Left icon
    network_label_ = lv_label_create(top_bar_);
    lv_label_set_text(network_label_, "");
    lv_obj_set_style_text_font(network_label_, icon_font, 0);
    lv_obj_set_style_text_color(network_label_, lvgl_theme->text_color(), 0);

    // Right icons container
    lv_obj_t* right_icons = lv_obj_create(top_bar_);
    lv_obj_set_size(right_icons, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_style_bg_opa(right_icons, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(right_icons, 0, 0);
    lv_obj_set_style_pad_all(right_icons, 0, 0);
    lv_obj_set_flex_flow(right_icons, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(right_icons, LV_FLEX_ALIGN_END, LV_FLEX_ALIGN_CENTER,
                          LV_FLEX_ALIGN_CENTER);

    mute_label_ = lv_label_create(right_icons);
    lv_label_set_text(mute_label_, "");
    lv_obj_set_style_text_font(mute_label_, icon_font, 0);
    lv_obj_set_style_text_color(mute_label_, lvgl_theme->text_color(), 0);

    battery_label_ = lv_label_create(right_icons);
    lv_label_set_text(battery_label_, "");
    lv_obj_set_style_text_font(battery_label_, icon_font, 0);
    lv_obj_set_style_text_color(battery_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_margin_left(battery_label_, lvgl_theme->spacing(2), 0);

    /* Layer 2: Status bar - for center text labels */
    status_bar_ = lv_obj_create(screen);
    lv_obj_set_size(status_bar_, LV_HOR_RES, LV_SIZE_CONTENT);
    lv_obj_set_style_radius(status_bar_, 0, 0);
    lv_obj_set_style_bg_opa(status_bar_, LV_OPA_TRANSP, 0);  // Transparent background
    lv_obj_set_style_border_width(status_bar_, 0, 0);
    lv_obj_set_style_pad_all(status_bar_, 0, 0);
    lv_obj_set_style_pad_top(status_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_bottom(status_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_scrollbar_mode(status_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_style_layout(status_bar_, LV_LAYOUT_NONE, 0);  // Use absolute positioning
    lv_obj_align(status_bar_, LV_ALIGN_TOP_MID, 0, 0);        // Overlap with top_bar_

    notification_label_ = lv_label_create(status_bar_);
    lv_obj_set_width(notification_label_, LV_HOR_RES * 0.8);
    lv_obj_set_style_text_align(notification_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(notification_label_, lvgl_theme->text_color(), 0);
    lv_label_set_text(notification_label_, "");
    lv_obj_align(notification_label_, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(notification_label_, LV_OBJ_FLAG_HIDDEN);

    status_label_ = lv_label_create(status_bar_);
    lv_obj_set_width(status_label_, LV_HOR_RES * 0.8);
    lv_label_set_long_mode(status_label_, LV_LABEL_LONG_SCROLL_CIRCULAR);
    lv_obj_set_style_text_align(status_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(status_label_, lvgl_theme->text_color(), 0);
    lv_label_set_text(status_label_, Lang::Strings::INITIALIZING);
    lv_obj_align(status_label_, LV_ALIGN_CENTER, 0, 0);

    /* Content - Chat area */
    content_ = lv_obj_create(container_);
    lv_obj_set_style_radius(content_, 0, 0);
    lv_obj_set_width(content_, LV_HOR_RES);
    lv_obj_set_flex_grow(content_, 1);
    lv_obj_set_style_pad_all(content_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_border_width(content_, 0, 0);
    lv_obj_set_style_bg_color(content_, lvgl_theme->chat_background_color(),
                              0);  // Background for chat area

    // Enable scrolling for chat content
    lv_obj_set_scrollbar_mode(content_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_scroll_dir(content_, LV_DIR_VER);

    // Create a flex container for chat messages
    lv_obj_set_flex_flow(content_, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(content_, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
    lv_obj_set_style_pad_row(content_, lvgl_theme->spacing(4), 0);  // Space between messages

    // We'll create chat messages dynamically in SetChatMessage
    chat_message_label_ = nullptr;

    low_battery_popup_ = lv_obj_create(screen);
    lv_obj_set_scrollbar_mode(low_battery_popup_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_size(low_battery_popup_, LV_HOR_RES * 0.9, text_font->line_height * 2);
    lv_obj_align(low_battery_popup_, LV_ALIGN_BOTTOM_MID, 0, -lvgl_theme->spacing(4));
    lv_obj_set_style_bg_color(low_battery_popup_, lvgl_theme->low_battery_color(), 0);
    lv_obj_set_style_radius(low_battery_popup_, lvgl_theme->spacing(4), 0);
    low_battery_label_ = lv_label_create(low_battery_popup_);
    lv_label_set_text(low_battery_label_, Lang::Strings::BATTERY_NEED_CHARGE);
    lv_obj_set_style_text_color(low_battery_label_, lv_color_white(), 0);
    lv_obj_center(low_battery_label_);
    lv_obj_add_flag(low_battery_popup_, LV_OBJ_FLAG_HIDDEN);

    emoji_image_ = lv_img_create(screen);
    lv_obj_align(emoji_image_, LV_ALIGN_TOP_MID, 0,
                 text_font->line_height + lvgl_theme->spacing(8));

    // Display AI logo while booting
    emoji_label_ = lv_label_create(screen);
    lv_obj_center(emoji_label_);
    lv_obj_set_style_text_font(emoji_label_, large_icon_font, 0);
    lv_obj_set_style_text_color(emoji_label_, lvgl_theme->text_color(), 0);
    lv_label_set_text(emoji_label_, MATERIAL_SYMBOLS_ROBOT_2);
}
#if CONFIG_IDF_TARGET_ESP32P4
#define MAX_MESSAGES 40
#else
#define MAX_MESSAGES 20
#endif
void LcdDisplay::SetChatMessage(const char* role, const char* content) {
    if (!setup_ui_called_) {
        ESP_LOGW(TAG, "SetChatMessage('%s', '%s') called before SetupUI() - message will be lost!",
                 role, content);
    }
    DisplayLockGuard lock(this);
    if (content_ == nullptr) {
        if (setup_ui_called_) {
            ESP_LOGW(TAG,
                     "SetChatMessage('%s', '%s') failed: content_ is nullptr (SetupUI() was called "
                     "but container not created)",
                     role, content);
        }
        return;
    }

    // Check if message count exceeds limit
    uint32_t child_count = lv_obj_get_child_cnt(content_);
    if (child_count >= MAX_MESSAGES) {
        // Delete the oldest message (first child object)
        lv_obj_t* first_child = lv_obj_get_child(content_, 0);
        if (first_child != nullptr) {
            lv_obj_del(first_child);
            // Refresh child count after deletion
            child_count = lv_obj_get_child_cnt(content_);
        }
        // Scroll to the last message immediately (get last_child after deletion)
        if (child_count > 0) {
            lv_obj_t* last_child = lv_obj_get_child(content_, child_count - 1);
            if (last_child != nullptr && lv_obj_is_valid(last_child)) {
                lv_obj_scroll_to_view_recursive(last_child, LV_ANIM_OFF);
            }
        }
    }

    // Collapse system messages (if it's a system message, check if the last message is also a
    // system message)
    if (strcmp(role, "system") == 0) {
        // Refresh child count to get accurate count after potential deletion above
        child_count = lv_obj_get_child_cnt(content_);
        if (child_count > 0) {
            // Get the last message container
            lv_obj_t* last_container = lv_obj_get_child(content_, child_count - 1);
            if (last_container != nullptr && lv_obj_is_valid(last_container) &&
                lv_obj_get_child_cnt(last_container) > 0) {
                // Get the bubble inside the container
                lv_obj_t* last_bubble = lv_obj_get_child(last_container, 0);
                if (last_bubble != nullptr && lv_obj_is_valid(last_bubble)) {
                    // Check if bubble type is system message
                    void* bubble_type_ptr = lv_obj_get_user_data(last_bubble);
                    if (bubble_type_ptr != nullptr &&
                        strcmp((const char*)bubble_type_ptr, "system") == 0) {
                        // If the last message is also a system message, delete it
                        lv_obj_del(last_container);
                    }
                }
            }
        }
    } else {
        // Hide the centered AI logo
        lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
    }

    // Avoid empty message boxes
    if (strlen(content) == 0) {
        return;
    }

    auto lvgl_theme = static_cast<LvglTheme*>(current_theme_);

    // Create a message bubble
    lv_obj_t* msg_bubble = lv_obj_create(content_);
    lv_obj_set_style_radius(msg_bubble, 8, 0);
    lv_obj_set_scrollbar_mode(msg_bubble, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_style_border_width(msg_bubble, 0, 0);
    lv_obj_set_style_pad_all(msg_bubble, lvgl_theme->spacing(4), 0);

    // Create the message text
    lv_obj_t* msg_text = lv_label_create(msg_bubble);
    lv_label_set_text(msg_text, content);

    // Calculate bubble width constraints
    lv_coord_t max_width = LV_HOR_RES * 85 / 100 - 16;  // 85% of screen width
    lv_coord_t min_width = 20;

    // Let LVGL calculate the natural text width first
    lv_obj_set_width(msg_text, LV_SIZE_CONTENT);
    lv_obj_update_layout(msg_text);
    lv_coord_t text_width = lv_obj_get_width(msg_text);

    // Ensure text width is not less than minimum width
    if (text_width < min_width) {
        text_width = min_width;
    }

    // Constrain to max width
    lv_coord_t bubble_width = (text_width < max_width) ? text_width : max_width;

    // Set message text width
    lv_obj_set_width(msg_text, bubble_width);
    lv_label_set_long_mode(msg_text, LV_LABEL_LONG_WRAP);

    // Set bubble width
    lv_obj_set_width(msg_bubble, bubble_width);
    lv_obj_set_height(msg_bubble, LV_SIZE_CONTENT);

    // Set alignment and style based on message role
    if (strcmp(role, "user") == 0) {
        // User messages are right-aligned with green background
        lv_obj_set_style_bg_color(msg_bubble, lvgl_theme->user_bubble_color(), 0);
        lv_obj_set_style_bg_opa(msg_bubble, LV_OPA_70, 0);
        // Set text color for contrast
        lv_obj_set_style_text_color(msg_text, lvgl_theme->text_color(), 0);

        // Set custom attribute to mark bubble type
        lv_obj_set_user_data(msg_bubble, (void*)"user");

        // Set appropriate width for content
        lv_obj_set_width(msg_bubble, LV_SIZE_CONTENT);
        lv_obj_set_height(msg_bubble, LV_SIZE_CONTENT);

        // Don't grow
        lv_obj_set_style_flex_grow(msg_bubble, 0, 0);
    } else if (strcmp(role, "assistant") == 0) {
        // Assistant messages are left-aligned with white background
        lv_obj_set_style_bg_color(msg_bubble, lvgl_theme->assistant_bubble_color(), 0);
        lv_obj_set_style_bg_opa(msg_bubble, LV_OPA_70, 0);
        // Set text color for contrast
        lv_obj_set_style_text_color(msg_text, lvgl_theme->text_color(), 0);

        // Set custom attribute to mark bubble type
        lv_obj_set_user_data(msg_bubble, (void*)"assistant");

        // Set appropriate width for content
        lv_obj_set_width(msg_bubble, LV_SIZE_CONTENT);
        lv_obj_set_height(msg_bubble, LV_SIZE_CONTENT);

        // Don't grow
        lv_obj_set_style_flex_grow(msg_bubble, 0, 0);
    } else if (strcmp(role, "system") == 0) {
        // System messages are center-aligned with light gray background
        lv_obj_set_style_bg_color(msg_bubble, lvgl_theme->system_bubble_color(), 0);
        lv_obj_set_style_bg_opa(msg_bubble, LV_OPA_70, 0);
        // Set text color for contrast
        lv_obj_set_style_text_color(msg_text, lvgl_theme->system_text_color(), 0);

        // Set custom attribute to mark bubble type
        lv_obj_set_user_data(msg_bubble, (void*)"system");

        // Set appropriate width for content
        lv_obj_set_width(msg_bubble, LV_SIZE_CONTENT);
        lv_obj_set_height(msg_bubble, LV_SIZE_CONTENT);

        // Don't grow
        lv_obj_set_style_flex_grow(msg_bubble, 0, 0);
    }

    // Create a full-width container for user messages to ensure right alignment
    if (strcmp(role, "user") == 0) {
        // Create a full-width container
        lv_obj_t* container = lv_obj_create(content_);
        lv_obj_set_width(container, LV_HOR_RES);
        lv_obj_set_height(container, LV_SIZE_CONTENT);

        // Make container transparent and borderless
        lv_obj_set_style_bg_opa(container, LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_width(container, 0, 0);
        lv_obj_set_style_pad_all(container, 0, 0);

        // Move the message bubble into this container
        lv_obj_set_parent(msg_bubble, container);

        // Right align the bubble in the container
        lv_obj_align(msg_bubble, LV_ALIGN_RIGHT_MID, -25, 0);

        // Auto-scroll to this container
        lv_obj_scroll_to_view_recursive(container, LV_ANIM_ON);
    } else if (strcmp(role, "system") == 0) {
        // Create full-width container for system messages to ensure center alignment
        lv_obj_t* container = lv_obj_create(content_);
        lv_obj_set_width(container, LV_HOR_RES);
        lv_obj_set_height(container, LV_SIZE_CONTENT);

        lv_obj_set_style_bg_opa(container, LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_width(container, 0, 0);
        lv_obj_set_style_pad_all(container, 0, 0);

        lv_obj_set_parent(msg_bubble, container);
        lv_obj_align(msg_bubble, LV_ALIGN_CENTER, 0, 0);
        lv_obj_scroll_to_view_recursive(container, LV_ANIM_ON);
    } else {
        // For assistant messages
        // Left align assistant messages
        lv_obj_align(msg_bubble, LV_ALIGN_LEFT_MID, 0, 0);

        // Auto-scroll to the message bubble
        lv_obj_scroll_to_view_recursive(msg_bubble, LV_ANIM_ON);
    }

    // Store reference to the latest message label
    chat_message_label_ = msg_text;
}

void LcdDisplay::SetPreviewImage(std::unique_ptr<LvglImage> image) {
    DisplayLockGuard lock(this);
    if (content_ == nullptr) {
        return;
    }

    if (image == nullptr) {
        return;
    }

    auto lvgl_theme = static_cast<LvglTheme*>(current_theme_);
    // Create a message bubble for image preview
    lv_obj_t* img_bubble = lv_obj_create(content_);
    lv_obj_set_style_radius(img_bubble, 8, 0);
    lv_obj_set_scrollbar_mode(img_bubble, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_style_border_width(img_bubble, 0, 0);
    lv_obj_set_style_pad_all(img_bubble, lvgl_theme->spacing(4), 0);

    // Set image bubble background color (similar to system message)
    lv_obj_set_style_bg_color(img_bubble, lvgl_theme->assistant_bubble_color(), 0);
    lv_obj_set_style_bg_opa(img_bubble, LV_OPA_70, 0);

    // Set custom attribute to mark bubble type
    lv_obj_set_user_data(img_bubble, (void*)"image");

    // Create the image object inside the bubble
    lv_obj_t* preview_image = lv_image_create(img_bubble);

    // Calculate appropriate size for the image
    lv_coord_t max_width = LV_HOR_RES * 70 / 100;   // 70% of screen width
    lv_coord_t max_height = LV_VER_RES * 50 / 100;  // 50% of screen height

    // Calculate zoom factor to fit within maximum dimensions
    auto img_dsc = image->image_dsc();
    lv_coord_t img_width = img_dsc->header.w;
    lv_coord_t img_height = img_dsc->header.h;
    if (img_width == 0 || img_height == 0) {
        img_width = max_width;
        img_height = max_height;
        ESP_LOGW(TAG, "Invalid image dimensions: %ld x %ld, using default dimensions: %ld x %ld",
                 img_width, img_height, max_width, max_height);
    }

    lv_coord_t zoom_w = (max_width * 256) / img_width;
    lv_coord_t zoom_h = (max_height * 256) / img_height;
    lv_coord_t zoom = (zoom_w < zoom_h) ? zoom_w : zoom_h;

    // Ensure zoom doesn't exceed 256 (100%)
    if (zoom > 256)
        zoom = 256;

    // Set image properties
    lv_image_set_src(preview_image, img_dsc);
    lv_image_set_scale(preview_image, zoom);

    // Add event handler to clean up LvglImage when image is deleted
    // We need to transfer ownership of the unique_ptr to the event callback
    LvglImage* raw_image = image.release();  // Release ownership of smart pointer
    lv_obj_add_event_cb(
        preview_image,
        [](lv_event_t* e) {
            LvglImage* img = (LvglImage*)lv_event_get_user_data(e);
            if (img != nullptr) {
                delete img;  // Properly release memory by deleting LvglImage object
            }
        },
        LV_EVENT_DELETE, (void*)raw_image);

    // Calculate actual scaled image dimensions
    lv_coord_t scaled_width = (img_width * zoom) / 256;
    lv_coord_t scaled_height = (img_height * zoom) / 256;

    // Set bubble size to be 16 pixels larger than the image (8 pixels on each side)
    lv_obj_set_width(img_bubble, scaled_width + 16);
    lv_obj_set_height(img_bubble, scaled_height + 16);

    // Don't grow in flex layout
    lv_obj_set_style_flex_grow(img_bubble, 0, 0);

    // Center the image within the bubble
    lv_obj_center(preview_image);

    // Left align the image bubble like assistant messages
    lv_obj_align(img_bubble, LV_ALIGN_LEFT_MID, 0, 0);

    // Auto-scroll to the image bubble
    lv_obj_scroll_to_view_recursive(img_bubble, LV_ANIM_ON);
}

void LcdDisplay::ClearChatMessages() {
    DisplayLockGuard lock(this);
    if (content_ == nullptr) {
        return;
    }

    // Use lv_obj_clean to delete all children of content_ (chat message bubbles)
    lv_obj_clean(content_);

    // Reset chat_message_label_ as it has been deleted
    chat_message_label_ = nullptr;

    // Show the centered AI logo (emoji_label_) again
    if (emoji_label_ != nullptr) {
        lv_obj_remove_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
    }

    ESP_LOGI(TAG, "Chat messages cleared");
}
#else
void LcdDisplay::CreateStatusAndTopBars(lv_obj_t* screen, LvglTheme* lvgl_theme,
                                        bool transparent_top_bar, lv_color_t text_color) {
    auto text_font = lvgl_theme->text_font()->font();
    auto icon_font = lvgl_theme->icon_font()->font();
    auto large_icon_font = lvgl_theme->large_icon_font()->font();

    /* Status bar - for center text labels */
    status_bar_ = lv_obj_create(screen);
    lv_obj_set_size(status_bar_, LV_HOR_RES, LV_SIZE_CONTENT);
    lv_obj_set_style_radius(status_bar_, 0, 0);
    lv_obj_set_style_bg_opa(status_bar_, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(status_bar_, 0, 0);
    lv_obj_set_style_pad_all(status_bar_, 0, 0);
    lv_obj_set_style_pad_top(status_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_bottom(status_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_scrollbar_mode(status_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_style_layout(status_bar_, LV_LAYOUT_NONE, 0);
    lv_obj_align(status_bar_, LV_ALIGN_TOP_MID, 0, 0);

    notification_label_ = lv_label_create(status_bar_);
    lv_obj_set_width(notification_label_, LV_HOR_RES * 0.75);
    lv_obj_set_style_text_align(notification_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(notification_label_, text_color, 0);
    lv_label_set_text(notification_label_, "");
    lv_obj_align(notification_label_, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(notification_label_, LV_OBJ_FLAG_HIDDEN);

    status_label_ = lv_label_create(status_bar_);
    lv_obj_set_width(status_label_, LV_HOR_RES * 0.75);
    lv_label_set_long_mode(status_label_, LV_LABEL_LONG_SCROLL_CIRCULAR);
    lv_obj_set_style_text_align(status_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(status_label_, text_color, 0);
    lv_label_set_text(status_label_, Lang::Strings::INITIALIZING);
    lv_obj_align(status_label_, LV_ALIGN_CENTER, 0, 0);

    /* Top bar - for status icons */
    top_bar_ = lv_obj_create(screen);
    lv_obj_set_size(top_bar_, LV_HOR_RES, LV_SIZE_CONTENT);
    lv_obj_set_style_radius(top_bar_, 0, 0);
    lv_obj_set_style_bg_opa(top_bar_, transparent_top_bar ? LV_OPA_TRANSP : LV_OPA_50, 0);
    lv_obj_set_style_bg_color(
        top_bar_, transparent_top_bar ? lv_color_black() : lvgl_theme->background_color(), 0);
    lv_obj_set_style_border_width(top_bar_, 0, 0);
    lv_obj_set_style_pad_all(top_bar_, 0, 0);
    lv_obj_set_style_pad_top(top_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_bottom(top_bar_, lvgl_theme->spacing(2), 0);
    lv_obj_set_style_pad_left(top_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_pad_right(top_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_flex_flow(top_bar_, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(top_bar_, LV_FLEX_ALIGN_SPACE_BETWEEN, LV_FLEX_ALIGN_CENTER,
                          LV_FLEX_ALIGN_CENTER);
    lv_obj_set_scrollbar_mode(top_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_align(top_bar_, LV_ALIGN_TOP_MID, 0, 0);

    // Left icon
    network_label_ = lv_label_create(top_bar_);
    auto& board = Board::GetInstance();
    const char* net_icon = board.GetNetworkStateIcon();
    if (net_icon != nullptr) {
        network_icon_ = net_icon;
        lv_label_set_text(network_label_, network_icon_);
    } else {
        lv_label_set_text(network_label_, "");
    }
    lv_obj_set_style_text_font(network_label_,
                               (text_font->line_height >= 40) ? large_icon_font : icon_font, 0);
    lv_obj_set_style_text_color(network_label_, text_color, 0);

    // Right icons container
    lv_obj_t* right_icons = lv_obj_create(top_bar_);
    lv_obj_set_size(right_icons, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_style_bg_opa(right_icons, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(right_icons, 0, 0);
    lv_obj_set_style_pad_all(right_icons, 0, 0);
    lv_obj_set_flex_flow(right_icons, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(right_icons, LV_FLEX_ALIGN_END, LV_FLEX_ALIGN_CENTER,
                          LV_FLEX_ALIGN_CENTER);

    mute_label_ = lv_label_create(right_icons);
    lv_label_set_text(mute_label_, "");
    lv_obj_set_style_text_font(mute_label_,
                               (text_font->line_height >= 40) ? large_icon_font : icon_font, 0);
    lv_obj_set_style_text_color(mute_label_, text_color, 0);

    battery_label_ = lv_label_create(right_icons);
    lv_label_set_text(battery_label_, "");
    lv_obj_set_style_text_font(battery_label_,
                               (text_font->line_height >= 40) ? large_icon_font : icon_font, 0);
    lv_obj_set_style_text_color(battery_label_, text_color, 0);
    lv_obj_set_style_margin_left(battery_label_, lvgl_theme->spacing(2), 0);
}

void LcdDisplay::CreateLowBatteryPopup(lv_obj_t* screen, LvglTheme* lvgl_theme) {
    auto text_font = lvgl_theme->text_font()->font();
    low_battery_popup_ = lv_obj_create(screen);
    lv_obj_set_scrollbar_mode(low_battery_popup_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_size(low_battery_popup_, LV_HOR_RES * 0.9, text_font->line_height * 2);
    lv_obj_align(low_battery_popup_, LV_ALIGN_BOTTOM_MID, 0, -lvgl_theme->spacing(4));
    lv_obj_set_style_bg_color(low_battery_popup_, lvgl_theme->low_battery_color(), 0);
    lv_obj_set_style_radius(low_battery_popup_, lvgl_theme->spacing(4), 0);

    low_battery_label_ = lv_label_create(low_battery_popup_);
    lv_label_set_text(low_battery_label_, Lang::Strings::BATTERY_NEED_CHARGE);
    lv_obj_set_style_text_color(low_battery_label_, lv_color_white(), 0);
    lv_obj_center(low_battery_label_);
    lv_obj_add_flag(low_battery_popup_, LV_OBJ_FLAG_HIDDEN);
}

void LcdDisplay::SetupUI_Default() {
    LvglTheme* lvgl_theme = static_cast<LvglTheme*>(current_theme_);
    auto text_font = lvgl_theme->text_font()->font();
    auto large_icon_font = lvgl_theme->large_icon_font()->font();

    auto screen = lv_screen_active();
    lv_obj_set_style_text_font(screen, text_font, 0);
    lv_obj_set_style_text_color(screen, lvgl_theme->text_color(), 0);
    lv_obj_set_style_bg_color(screen, lvgl_theme->background_color(), 0);

    /* Container - used as background */
    container_ = lv_obj_create(screen);
    lv_obj_set_size(container_, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_radius(container_, 0, 0);
    lv_obj_set_style_pad_all(container_, 0, 0);
    lv_obj_set_style_border_width(container_, 0, 0);
    lv_obj_set_style_bg_color(container_, lvgl_theme->background_color(), 0);
    lv_obj_set_style_border_color(container_, lvgl_theme->border_color(), 0);

    /* Bottom layer: emoji_box_ - centered display */
    emoji_box_ = lv_obj_create(screen);
    lv_obj_set_size(emoji_box_, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_style_bg_opa(emoji_box_, LV_OPA_TRANSP, 0);
    lv_obj_set_style_pad_all(emoji_box_, 0, 0);
    lv_obj_set_style_border_width(emoji_box_, 0, 0);
    lv_obj_align(emoji_box_, LV_ALIGN_CENTER, 0, 0);

    emoji_label_ = lv_label_create(emoji_box_);
    lv_obj_set_style_text_font(emoji_label_, large_icon_font, 0);
    lv_obj_set_style_text_color(emoji_label_, lvgl_theme->text_color(), 0);
    lv_label_set_text(emoji_label_, MATERIAL_SYMBOLS_ROBOT_2);

    emoji_image_ = lv_img_create(emoji_box_);
    lv_obj_center(emoji_image_);
    lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);

    /* Middle layer: preview_image_ - centered display */
    preview_image_ = lv_image_create(screen);
    lv_obj_set_size(preview_image_, width_ / 2, height_ / 2);
    lv_obj_align(preview_image_, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(preview_image_, LV_OBJ_FLAG_HIDDEN);

    /* Status bar & Top bar */
    CreateStatusAndTopBars(screen, lvgl_theme, false, lvgl_theme->text_color());

#if CONFIG_USE_MULTILINE_CHAT_MESSAGE
    /* Bottom bar - auto height, grows upward with wrapped text */
    bottom_bar_ = lv_obj_create(screen);
    lv_obj_set_width(bottom_bar_, LV_HOR_RES);
    lv_obj_set_height(bottom_bar_, LV_SIZE_CONTENT);
    lv_obj_set_style_radius(bottom_bar_, 0, 0);
    lv_obj_set_style_bg_color(bottom_bar_, lvgl_theme->background_color(), 0);
    lv_obj_set_style_bg_opa(bottom_bar_, LV_OPA_50, 0);
    lv_obj_set_style_text_color(bottom_bar_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_pad_all(bottom_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_border_width(bottom_bar_, 0, 0);
    lv_obj_set_scrollbar_mode(bottom_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_align(bottom_bar_, LV_ALIGN_BOTTOM_MID, 0, 0);

    chat_message_label_ = lv_label_create(bottom_bar_);
    lv_label_set_text(chat_message_label_, "");
    lv_obj_set_width(chat_message_label_, LV_HOR_RES - lvgl_theme->spacing(8));
    lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(chat_message_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(chat_message_label_, lvgl_theme->text_color(), 0);
    lv_obj_align(chat_message_label_, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
#else
    /* Top layer: Bottom bar - fixed height at bottom */
    bottom_bar_ = lv_obj_create(screen);
    lv_obj_set_size(bottom_bar_, LV_HOR_RES, text_font->line_height + lvgl_theme->spacing(8));
    lv_obj_set_style_radius(bottom_bar_, 0, 0);
    lv_obj_set_style_bg_color(bottom_bar_, lvgl_theme->background_color(), 0);
    lv_obj_set_style_text_color(bottom_bar_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_pad_all(bottom_bar_, 0, 0);
    lv_obj_set_style_pad_left(bottom_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_pad_right(bottom_bar_, lvgl_theme->spacing(4), 0);
    lv_obj_set_style_border_width(bottom_bar_, 0, 0);
    lv_obj_set_scrollbar_mode(bottom_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_align(bottom_bar_, LV_ALIGN_BOTTOM_MID, 0, 0);

    chat_message_label_ = lv_label_create(bottom_bar_);
    lv_label_set_text(chat_message_label_, "");
    lv_obj_set_width(chat_message_label_, LV_HOR_RES - lvgl_theme->spacing(8));
    lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_SCROLL_CIRCULAR);
    lv_obj_set_style_text_align(chat_message_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(chat_message_label_, lvgl_theme->text_color(), 0);
    lv_obj_align(chat_message_label_, LV_ALIGN_CENTER, 0, 0);

    static lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_delay(&a, 1000);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_obj_set_style_anim(chat_message_label_, &a, LV_PART_MAIN);
    lv_obj_set_style_anim_duration(chat_message_label_, lv_anim_speed_clamped(60, 300, 60000),
                                   LV_PART_MAIN);
    lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
#endif

    CreateLowBatteryPopup(screen, lvgl_theme);
}

static lv_anim_t s_anim_chat_once;
static lv_anim_t s_anim_loop;
static bool s_anims_inited = false;

static bool IsPersistentSubtitleState(int avatar_mode) {
    auto state = Application::GetInstance().GetDeviceState();
    return state == kDeviceStateWifiConfiguring || state == kDeviceStateActivating ||
           avatar_mode == AVATAR_MODE_OFF;
}

static std::string NormalizeSingleLineText(const char* content) {
    std::string result;
    if (content == nullptr) {
        return result;
    }
    result.reserve(strlen(content));
    bool pending_space = false;
    for (const char* p = content; *p != '\0'; ++p) {
        if (*p == '\r' || *p == '\n') {
            if (!result.empty()) {
                pending_space = true;
            }
        } else {
            if (pending_space) {
                if (result.back() != ' ' && *p != ' ') {
                    result.push_back(' ');
                }
                pending_space = false;
            }
            result.push_back(*p);
        }
    }
    return result;
}

static void InitChatMessageAnimations() {
    if (s_anims_inited) {
        return;
    }
    // Chat subtitle: scroll once and hide
    lv_anim_init(&s_anim_chat_once);
    lv_anim_set_delay(&s_anim_chat_once, 1000);
    lv_anim_set_repeat_count(&s_anim_chat_once, 1);
    lv_anim_set_completed_cb(&s_anim_chat_once, [](lv_anim_t* a) {
        // Never hide bottom bar in WiFi config or device activation mode
        auto state = Application::GetInstance().GetDeviceState();
        if (state == kDeviceStateWifiConfiguring || state == kDeviceStateActivating) {
            return;
        }
        lv_obj_t* label = static_cast<lv_obj_t*>(a->var);
        if (label != nullptr) {
            lv_obj_t* parent = lv_obj_get_parent(label);
            if (parent != nullptr) {
                lv_obj_add_flag(parent, LV_OBJ_FLAG_HIDDEN);
            }
        }
    });

    // WiFi config / activation continuous looping mode: loop indefinitely with delay, never hide
    lv_anim_init(&s_anim_loop);
    lv_anim_set_delay(&s_anim_loop, 1000);
    lv_anim_set_repeat_delay(&s_anim_loop, 1000);
    lv_anim_set_repeat_count(&s_anim_loop, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_completed_cb(&s_anim_loop, nullptr);

    s_anims_inited = true;
}

void LcdDisplay::SetupUI_Muse() {
    LvglTheme* lvgl_theme = static_cast<LvglTheme*>(current_theme_);
    auto text_font = lvgl_theme->text_font()->font();

    auto screen = lv_screen_active();
    lv_obj_set_style_text_font(screen, text_font, 0);
    lv_obj_set_style_text_color(screen, lv_color_white(), 0);
    lv_obj_set_style_bg_color(screen, lv_color_black(), 0);

    /* Container - used as pure black background */
    container_ = lv_obj_create(screen);
    lv_obj_set_size(container_, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_radius(container_, 0, 0);
    lv_obj_set_style_pad_all(container_, 0, 0);
    lv_obj_set_style_border_width(container_, 0, 0);
    lv_obj_set_style_bg_color(container_, lv_color_black(), 0);
    lv_obj_set_style_border_color(container_, lv_color_black(), 0);

    /* Avatar 2 (穗小灵 210x210) centered display */
    const int AVATAR_SIZE = 210;
    muse_pixel_set_size(AVATAR_SIZE);

    avatar_buffer_ = (uint16_t*)heap_caps_malloc(AVATAR_SIZE * AVATAR_SIZE * sizeof(uint16_t),
                                                 MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (avatar_buffer_ == nullptr) {
        avatar_buffer_ = (uint16_t*)malloc(AVATAR_SIZE * AVATAR_SIZE * sizeof(uint16_t));
    }
    if (avatar_buffer_ != nullptr) {
        memset(avatar_buffer_, 0, AVATAR_SIZE * AVATAR_SIZE * sizeof(uint16_t));

        avatar_img_dsc_.header.magic = LV_IMAGE_HEADER_MAGIC;
        avatar_img_dsc_.header.cf = LV_COLOR_FORMAT_RGB565;
        avatar_img_dsc_.header.w = AVATAR_SIZE;
        avatar_img_dsc_.header.h = AVATAR_SIZE;
        avatar_img_dsc_.header.stride = AVATAR_SIZE * sizeof(uint16_t);
        avatar_img_dsc_.data_size = AVATAR_SIZE * AVATAR_SIZE * sizeof(uint16_t);
        avatar_img_dsc_.data = (const uint8_t*)avatar_buffer_;

        avatar_image_ = lv_image_create(screen);
        lv_image_set_src(avatar_image_, &avatar_img_dsc_);
        lv_obj_align(avatar_image_, LV_ALIGN_CENTER, 0, 10);
    } else {
        ESP_LOGE(TAG, "Failed to allocate memory for Avatar buffer");
    }

    mode_start_us_ = esp_timer_get_time();

    esp_timer_create_args_t timer_args = {
        .callback = [](void* arg) { static_cast<LcdDisplay*>(arg)->RenderAvatarFrame(); },
        .arg = this,
        .dispatch_method = ESP_TIMER_TASK,
        .name = "avatar_timer"};
    esp_timer_create(&timer_args, &avatar_timer_);
    esp_timer_start_periodic(avatar_timer_, 33000);  // ~30 FPS

    /* Middle layer: preview_image_ - centered display */
    preview_image_ = lv_image_create(screen);
    lv_obj_set_size(preview_image_, width_ / 2, height_ / 2);
    lv_obj_align(preview_image_, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(preview_image_, LV_OBJ_FLAG_HIDDEN);

    /* Status bar & Top bar (transparent overlay for avatar) */
    CreateStatusAndTopBars(screen, lvgl_theme, true, lv_color_white());

    /* Bottom subtitle capsule for Avatar mode */
    bottom_bar_ = lv_obj_create(screen);
    lv_obj_set_size(bottom_bar_, LV_HOR_RES * 0.9, text_font->line_height + lvgl_theme->spacing(8));
    lv_obj_set_style_radius(bottom_bar_, (text_font->line_height + lvgl_theme->spacing(8)) / 2, 0);
    lv_obj_set_style_bg_color(bottom_bar_, lv_color_hex(0x182230), 0);  // Dark navy translucent
    lv_obj_set_style_bg_opa(bottom_bar_, LV_OPA_80, 0);
    lv_obj_set_style_border_color(bottom_bar_, lv_color_hex(0x3282B8), 0);  // Cyan/blue border glow
    lv_obj_set_style_border_width(bottom_bar_, 1, 0);
    lv_obj_set_style_pad_all(bottom_bar_, 0, 0);
    lv_obj_set_style_pad_left(bottom_bar_, lvgl_theme->spacing(6), 0);
    lv_obj_set_style_pad_right(bottom_bar_, lvgl_theme->spacing(6), 0);
    lv_obj_set_scrollbar_mode(bottom_bar_, LV_SCROLLBAR_MODE_OFF);
    lv_obj_align(bottom_bar_, LV_ALIGN_BOTTOM_MID, 0, -lvgl_theme->spacing(4));

    chat_message_label_ = lv_label_create(bottom_bar_);
    lv_label_set_text(chat_message_label_, "");
    lv_obj_set_width(chat_message_label_, (LV_HOR_RES * 0.9) - lvgl_theme->spacing(12));
    lv_label_set_long_mode(chat_message_label_, LV_LABEL_LONG_SCROLL_CIRCULAR);
    lv_obj_set_style_text_align(chat_message_label_, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(chat_message_label_, lv_color_white(), 0);
    lv_obj_align(chat_message_label_, LV_ALIGN_CENTER, 0, 0);

    InitChatMessageAnimations();
    lv_obj_set_style_anim(chat_message_label_, &s_anim_chat_once, LV_PART_MAIN);
    lv_obj_set_style_anim_duration(chat_message_label_, lv_anim_speed_clamped(60, 300, 60000),
                                   LV_PART_MAIN);
    lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);

    // Emojis are disabled in Avatar mode
    emoji_box_ = nullptr;
    emoji_label_ = nullptr;
    emoji_image_ = nullptr;

    CreateLowBatteryPopup(screen, lvgl_theme);
}

void LcdDisplay::SetupUI() {
    // Prevent duplicate calls - if already called, return early
    if (setup_ui_called_) {
        ESP_LOGW(TAG, "SetupUI() called multiple times, skipping duplicate call");
        return;
    }

    Display::SetupUI();  // Mark SetupUI as called
    DisplayLockGuard lock(this);

    // 仅初始化穗小灵 (Muse Avatar) UI 架构
    SetupUI_Muse();
}

void LcdDisplay::SetPreviewImage(std::unique_ptr<LvglImage> image) {
    DisplayLockGuard lock(this);
    if (preview_image_ == nullptr) {
        ESP_LOGE(TAG, "Preview image is not initialized");
        return;
    }

    if (image == nullptr) {
        esp_timer_stop(preview_timer_);
        lv_obj_remove_flag(emoji_box_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(preview_image_, LV_OBJ_FLAG_HIDDEN);
        preview_image_cached_.reset();
        if (gif_controller_) {
            gif_controller_->Start();
        }
        return;
    }

    preview_image_cached_ = std::move(image);
    auto img_dsc = preview_image_cached_->image_dsc();
    lv_image_set_src(preview_image_, img_dsc);
    if (img_dsc->header.w > 0 && img_dsc->header.h > 0) {
        // zoom factor 0.5
        lv_image_set_scale(preview_image_, 128 * width_ / img_dsc->header.w);
    }

    // Hide emoji_box_
    if (gif_controller_) {
        gif_controller_->Stop();
    }
    lv_obj_add_flag(emoji_box_, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(preview_image_, LV_OBJ_FLAG_HIDDEN);
    esp_timer_stop(preview_timer_);
    ESP_ERROR_CHECK(esp_timer_start_once(preview_timer_, PREVIEW_IMAGE_DURATION_MS * 1000));
}

void LcdDisplay::SetChatMessage(const char* role, const char* content) {
    if (!setup_ui_called_) {
        ESP_LOGW(TAG, "SetChatMessage('%s', '%s') called before SetupUI() - message will be lost!",
                 role, content);
    }
    DisplayLockGuard lock(this);
    if (chat_message_label_ == nullptr) {
        return;
    }
    InitChatMessageAnimations();

#if CONFIG_USE_MULTILINE_CHAT_MESSAGE
    const bool single_line = (style_ == "muse");
#else
    const bool single_line = true;
#endif
    std::string normalized =
        single_line ? NormalizeSingleLineText(content) : (content != nullptr ? content : "");
    const char* display_text = normalized.c_str();
    const bool is_loop_mode = IsPersistentSubtitleState(avatar_mode_);

    // Keep ongoing circular marquee smooth when the same persistent prompt is refreshed
    if (is_loop_mode && display_text[0] != '\0' && bottom_bar_ != nullptr &&
        !lv_obj_has_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN)) {
        const char* current_text = lv_label_get_text(chat_message_label_);
        if (current_text != nullptr && strcmp(current_text, display_text) == 0 &&
            lv_obj_get_style_anim(chat_message_label_, LV_PART_MAIN) == &s_anim_loop) {
            return;
        }
    }

    lv_anim_delete(chat_message_label_, nullptr);

    if (is_loop_mode) {
        lv_obj_set_style_anim(chat_message_label_, &s_anim_loop, LV_PART_MAIN);
    } else {
        lv_obj_set_style_anim(chat_message_label_, &s_anim_chat_once, LV_PART_MAIN);
    }

    lv_label_set_text(chat_message_label_, display_text);
    // Show bottom_bar_ only when there is content (and subtitle is not globally hidden)
    if (bottom_bar_ != nullptr) {
        if (display_text[0] == '\0') {
            lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
        } else if (!hide_subtitle_ || is_loop_mode) {
            lv_obj_remove_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
        }
    }
#if CONFIG_USE_MULTILINE_CHAT_MESSAGE
    // Re-align bottom_bar_ after text change so it stays anchored to the bottom
    // as its height adapts to the wrapped content.
    if (bottom_bar_ != nullptr && style_ != "muse") {
        lv_obj_align(bottom_bar_, LV_ALIGN_BOTTOM_MID, 0, 0);
    }
#endif
}

void LcdDisplay::ClearChatMessages() {
    DisplayLockGuard lock(this);
    // In non-wechat mode, just clear the chat message label and hide the bar
    if (chat_message_label_ != nullptr) {
        lv_label_set_text(chat_message_label_, "");
    }
    if (bottom_bar_ != nullptr) {
        lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
    }
}
#endif

void LcdDisplay::SetEmotion(const char* emotion) {
    if (!setup_ui_called_) {
        ESP_LOGW(TAG, "SetEmotion('%s') called before SetupUI() - emotion will not be displayed!",
                 emotion);
    }
    if (emotion != nullptr) {
        if (strcasecmp(emotion, "happy") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_HAPPY;
            is_happy_ = true;
        } else if (strcasecmp(emotion, "sad") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_SAD;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "shy") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_SHY;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "cry") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_CRY;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "angry") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_ANGRY;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "worry") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_WORRY;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "fearful") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_FEARFUL;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "disgusted") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_DISGUSTED;
            is_happy_ = false;
        } else if (strcasecmp(emotion, "surprised") == 0) {
            avatar_emotion_ = AVATAR_EMOTION_SURPRISED;
            is_happy_ = false;
        } else {
            avatar_emotion_ = AVATAR_EMOTION_NEUTRAL;
            is_happy_ = false;
        }
    } else {
        avatar_emotion_ = AVATAR_EMOTION_NEUTRAL;
        is_happy_ = false;
    }
    if (style_ == "muse" || emoji_image_ == nullptr) {
        return;
    }

    // 非穗小灵模式（普通Emoji图片/Noto矢量字体模式）：统一小写处理
    std::string emo_lower = emotion != nullptr ? emotion : "neutral";
    std::transform(emo_lower.begin(), emo_lower.end(), emo_lower.begin(), ::tolower);

    // 针对后端词汇与内置资源名称对齐（cry -> crying）
    if (emo_lower == "cry") {
        emo_lower = "crying";
    }

    auto emoji_collection = static_cast<LvglTheme*>(current_theme_)->emoji_collection();
    auto image =
        emoji_collection != nullptr ? emoji_collection->GetEmojiImage(emo_lower.c_str()) : nullptr;
    if (image == nullptr) {
        auto lvgl_theme = static_cast<LvglTheme*>(current_theme_);
        const char* utf8 = noto_emoji_get_utf8(emo_lower.c_str());
        const lv_font_t* emotion_font = lvgl_theme->emoji_font()->font();
        if (utf8 == nullptr) {
            utf8 = material_symbols_get_utf8(emo_lower.c_str());
            emotion_font = lvgl_theme->large_icon_font()->font();
        }
        // 若依然未找到匹配（例如缺失的 fearful / disgusted 且 Material Symbols 也没有），则使用默认
        // (neutral)
        if (utf8 == nullptr) {
            utf8 = noto_emoji_get_utf8("neutral");
            emotion_font = lvgl_theme->emoji_font()->font();
            if (utf8 == nullptr) {
                utf8 = material_symbols_get_utf8("robot_2");
                emotion_font = lvgl_theme->large_icon_font()->font();
            }
        }
        if (utf8 != nullptr && emoji_label_ != nullptr) {
            DisplayLockGuard lock(this);
            if (gif_controller_) {
                gif_controller_->Stop();
                gif_controller_.reset();
            }
            lv_obj_set_style_text_font(emoji_label_, emotion_font, 0);
            lv_label_set_text(emoji_label_, utf8);
            lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_remove_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
        }
        return;
    }

    DisplayLockGuard lock(this);
    // Stop any running GIF animation in the same lock scope as setting new image
    // to prevent LVGL from accessing freed image data between operations
    if (gif_controller_) {
        gif_controller_->Stop();
        gif_controller_.reset();
    }
    if (image->IsGif()) {
        // Create new GIF controller
        gif_controller_ = std::make_unique<LvglGif>(image->image_dsc());

        if (gif_controller_->IsLoaded()) {
            // Set up frame update callback
            gif_controller_->SetFrameCallback(
                [this]() { lv_image_set_src(emoji_image_, gif_controller_->image_dsc()); });

            // Set initial frame and start animation
            lv_image_set_src(emoji_image_, gif_controller_->image_dsc());
            gif_controller_->Start();

            // Show GIF, hide others
            lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_remove_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
        } else {
            ESP_LOGE(TAG, "Failed to load GIF for emotion: %s", emotion);
            gif_controller_.reset();
        }
    } else {
        lv_image_set_src(emoji_image_, image->image_dsc());
        lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
    }

#if CONFIG_USE_WECHAT_MESSAGE_STYLE
    // In WeChat message style, if emotion is neutral, don't display it
    uint32_t child_count = lv_obj_get_child_cnt(content_);
    if (strcmp(emotion, "neutral") == 0 && child_count > 0) {
        // Stop GIF animation if running
        if (gif_controller_) {
            gif_controller_->Stop();
            gif_controller_.reset();
        }

        lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
    }
#endif
}

void LcdDisplay::ApplyCommonTheme(LvglTheme* lvgl_theme, lv_color_t text_color, lv_color_t bg_color,
                                  bool transparent_top_bar) {
    lv_obj_t* screen = lv_screen_active();
    auto text_font = lvgl_theme->text_font()->font();
    auto icon_font = lvgl_theme->icon_font()->font();
    auto large_icon_font = lvgl_theme->large_icon_font()->font();
    const lv_font_t* font_to_use = (text_font->line_height >= 40) ? large_icon_font : icon_font;

    if (mute_label_ != nullptr)
        lv_obj_set_style_text_font(mute_label_, font_to_use, 0);
    if (battery_label_ != nullptr)
        lv_obj_set_style_text_font(battery_label_, font_to_use, 0);
    if (network_label_ != nullptr)
        lv_obj_set_style_text_font(network_label_, font_to_use, 0);

    if (screen != nullptr) {
        lv_obj_set_style_text_font(screen, text_font, 0);
        lv_obj_set_style_text_color(screen, text_color, 0);
        lv_obj_set_style_bg_color(screen, bg_color, 0);
    }

    if (top_bar_ != nullptr) {
        lv_obj_set_style_bg_opa(top_bar_, transparent_top_bar ? LV_OPA_TRANSP : LV_OPA_50, 0);
        lv_obj_set_style_bg_color(
            top_bar_, transparent_top_bar ? lv_color_black() : lvgl_theme->background_color(), 0);
    }

    if (network_label_ != nullptr)
        lv_obj_set_style_text_color(network_label_, text_color, 0);
    if (status_label_ != nullptr)
        lv_obj_set_style_text_color(status_label_, text_color, 0);
    if (notification_label_ != nullptr)
        lv_obj_set_style_text_color(notification_label_, text_color, 0);
    if (mute_label_ != nullptr)
        lv_obj_set_style_text_color(mute_label_, text_color, 0);
    if (battery_label_ != nullptr)
        lv_obj_set_style_text_color(battery_label_, text_color, 0);
    if (low_battery_popup_ != nullptr) {
        lv_obj_set_style_bg_color(low_battery_popup_, lvgl_theme->low_battery_color(), 0);
    }
}

void LcdDisplay::SetTheme_Default(LvglTheme* lvgl_theme) {
    ApplyCommonTheme(lvgl_theme, lvgl_theme->text_color(), lvgl_theme->background_color(), false);

    if (container_ != nullptr) {
        if (lvgl_theme->background_image() != nullptr) {
            lv_obj_set_style_bg_image_src(container_, lvgl_theme->background_image()->image_dsc(),
                                          0);
        } else {
            lv_obj_set_style_bg_image_src(container_, nullptr, 0);
            lv_obj_set_style_bg_color(container_, lvgl_theme->background_color(), 0);
        }
        lv_obj_set_style_border_color(container_, lvgl_theme->border_color(), 0);
    }

    if (emoji_label_ != nullptr) {
        lv_obj_set_style_text_color(emoji_label_, lvgl_theme->text_color(), 0);
    }

#if CONFIG_USE_WECHAT_MESSAGE_STYLE
    lv_obj_set_style_bg_opa(content_, LV_OPA_TRANSP, 0);
    uint32_t child_count = lv_obj_get_child_cnt(content_);
    for (uint32_t i = 0; i < child_count; i++) {
        lv_obj_t* obj = lv_obj_get_child(content_, i);
        if (obj == nullptr)
            continue;
        lv_obj_t* bubble = nullptr;
        if (lv_obj_get_child_cnt(obj) > 0) {
            lv_opa_t bg_opa = lv_obj_get_style_bg_opa(obj, LV_PART_MAIN);
            if (bg_opa == LV_OPA_TRANSP) {
                bubble = lv_obj_get_child(obj, 0);
            } else {
                bubble = obj;
            }
        } else {
            continue;
        }
        if (bubble == nullptr)
            continue;
        void* bubble_type_ptr = lv_obj_get_user_data(bubble);
        if (bubble_type_ptr != nullptr) {
            const char* bubble_type = static_cast<const char*>(bubble_type_ptr);
            if (strcmp(bubble_type, "user") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->user_bubble_color(), 0);
            } else if (strcmp(bubble_type, "assistant") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->assistant_bubble_color(), 0);
            } else if (strcmp(bubble_type, "system") == 0 || strcmp(bubble_type, "image") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->system_bubble_color(), 0);
            }
            lv_obj_set_style_border_color(bubble, lvgl_theme->border_color(), 0);
            if (lv_obj_get_child_cnt(bubble) > 0) {
                lv_obj_t* text = lv_obj_get_child(bubble, 0);
                if (text != nullptr) {
                    if (strcmp(bubble_type, "system") == 0) {
                        lv_obj_set_style_text_color(text, lvgl_theme->system_text_color(), 0);
                    } else {
                        lv_obj_set_style_text_color(text, lvgl_theme->text_color(), 0);
                    }
                }
            }
        }
    }
#else
    if (chat_message_label_ != nullptr) {
        lv_obj_set_style_text_color(chat_message_label_, lvgl_theme->text_color(), 0);
    }
    if (bottom_bar_ != nullptr) {
        lv_obj_set_style_bg_opa(bottom_bar_, LV_OPA_50, 0);
        lv_obj_set_style_bg_color(bottom_bar_, lvgl_theme->background_color(), 0);
        lv_obj_set_style_text_color(bottom_bar_, lvgl_theme->text_color(), 0);
    }
#endif
}

void LcdDisplay::SetTheme_Muse(LvglTheme* lvgl_theme) {
    ApplyCommonTheme(lvgl_theme, lv_color_white(), lv_color_black(), true);

    if (container_ != nullptr) {
        lv_obj_set_style_bg_image_src(container_, nullptr, 0);
        lv_obj_set_style_bg_color(container_, lv_color_black(), 0);
        lv_obj_set_style_border_color(container_, lv_color_black(), 0);
    }

    if (bottom_bar_ != nullptr) {
        auto text_font = lvgl_theme->text_font()->font();
        lv_coord_t bar_height = text_font->line_height + lvgl_theme->spacing(8);
        lv_obj_set_size(bottom_bar_, LV_HOR_RES * 0.9, bar_height);
        lv_obj_set_style_radius(bottom_bar_, bar_height / 2, 0);
        lv_obj_set_style_bg_color(bottom_bar_, lv_color_hex(0x182230), 0);
        lv_obj_set_style_bg_opa(bottom_bar_, LV_OPA_80, 0);
        lv_obj_set_style_border_color(bottom_bar_, lv_color_hex(0x3282B8), 0);
        lv_obj_set_style_border_width(bottom_bar_, 1, 0);
        lv_obj_align(bottom_bar_, LV_ALIGN_BOTTOM_MID, 0, -lvgl_theme->spacing(4));
    }
    if (chat_message_label_ != nullptr) {
        lv_obj_set_style_text_color(chat_message_label_, lv_color_white(), 0);
    }
}

void LcdDisplay::SetTheme(Theme* theme) {
    DisplayLockGuard lock(this);

    auto lvgl_theme = static_cast<LvglTheme*>(theme);
    if (lvgl_theme == nullptr) {
        return;
    }

    SetTheme_Muse(lvgl_theme);

    Display::SetTheme(lvgl_theme);
}

void LcdDisplay::SetStyle(const std::string& style) {
    // 仅保留穗小灵唯一显示模式，禁用模式切换
    style_ = "muse";
}

void LcdDisplay::SetHideSubtitle(bool hide) {
    DisplayLockGuard lock(this);
    hide_subtitle_ = hide;

    auto state = Application::GetInstance().GetDeviceState();
    bool is_persistent = state == kDeviceStateWifiConfiguring || state == kDeviceStateActivating ||
                         avatar_mode_ == AVATAR_MODE_OFF;

    // Immediately update UI visibility based on the setting
    if (bottom_bar_ != nullptr) {
        if (hide && !is_persistent) {
            lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
        } else {
            // Only show if there is actual content to display
            const char* text =
                (chat_message_label_ != nullptr) ? lv_label_get_text(chat_message_label_) : nullptr;
            if (text != nullptr && text[0] != '\0') {
                lv_obj_remove_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
            }
        }
    }
}

void LcdDisplay::RenderAvatarFrame() {
    if (style_ != "muse") {
        return;
    }
    if (avatar_buffer_ == nullptr || avatar_image_ == nullptr) {
        return;
    }
    if (activation_card_ != nullptr) {
        return;
    }

    int64_t now_us = esp_timer_get_time();
    float now_s = (float)now_us / 1000000.0f;
    float mode_s = (float)(now_us - mode_start_us_) / 1000000.0f;

    muse_pose_t pose = {
        .mode = (muse_mode_t)avatar_mode_,
        .emotion = (muse_emotion_t)avatar_emotion_,
        .t = now_s,
        .mode_t = mode_s,
        .level = avatar_level_,
        .happy = (avatar_emotion_ == AVATAR_EMOTION_HAPPY || is_happy_) ? 1.0f : 0.0f,
    };

    muse_pixel_render(&pose);
    const int AVATAR_SIZE = 210;
    muse_pixel_scale(avatar_buffer_, AVATAR_SIZE, 0, AVATAR_SIZE - 1, 0, AVATAR_SIZE - 1);

    if (Lock(10)) {
        if (avatar_image_ != nullptr) {
            lv_obj_invalidate(avatar_image_);
        }
        Unlock();
    }
}

void LcdDisplay::SetAvatarMode(int mode) {
    if (style_ != "muse") {
        return;
    }
    if (avatar_mode_ != mode) {
        avatar_mode_ = mode;
        mode_start_us_ = esp_timer_get_time();
        // 离开说话状态或进入新状态时，将情绪重置为中性，确保非speaking模式表情固定
        if (avatar_mode_ != AVATAR_MODE_SPEAKING) {
            avatar_emotion_ = AVATAR_EMOTION_NEUTRAL;
            is_happy_ = false;
        }
        if (avatar_mode_ == AVATAR_MODE_OFF) {
            // In OFF mode (WiFi config), ensure bottom bar is visible and looping if it has text
            DisplayLockGuard lock(this);
            if (chat_message_label_ != nullptr && bottom_bar_ != nullptr) {
                const char* txt = lv_label_get_text(chat_message_label_);
                if (txt != nullptr && txt[0] != '\0') {
                    InitChatMessageAnimations();
                    lv_obj_set_style_anim(chat_message_label_, &s_anim_loop, LV_PART_MAIN);
                    lv_obj_remove_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
                }
            }
        }
    }
}

void LcdDisplay::SetAudioLevel(float level) {
    if (style_ != "muse") {
        return;
    }
    avatar_level_ = level;
}

extern "C" {
enum qrcodegen_Ecc {
    qrcodegen_Ecc_LOW = 0,
    qrcodegen_Ecc_MEDIUM,
    qrcodegen_Ecc_QUARTILE,
    qrcodegen_Ecc_HIGH,
};
enum qrcodegen_Mask {
    qrcodegen_Mask_AUTO = -1,
};
bool qrcodegen_encodeText(const char* text, uint8_t tempBuffer[], uint8_t qrcode[],
                          enum qrcodegen_Ecc ecl, int minVersion, int maxVersion,
                          enum qrcodegen_Mask mask, bool boostEcl);
int qrcodegen_getSize(const uint8_t qrcode[]);
bool qrcodegen_getModule(const uint8_t qrcode[], int x, int y);
}

static constexpr int kQrMaxVersion = 10;
static constexpr size_t kQrBufLen = ((((kQrMaxVersion)*4 + 17) * ((kQrMaxVersion)*4 + 17) + 7) / 8 + 1);

static std::string FormatActivationCodeForDisplay(const char* code) {
    if (code == nullptr) {
        return "";
    }
    std::string raw(code);
    if (raw.size() == 6) {
        return raw.substr(0, 3) + " " + raw.substr(3, 3);
    }
    return raw;
}

static uint16_t* RenderQrRgb565Buffer(const char* qrcode_url, int max_px, int* out_px) {
    if (qrcode_url == nullptr || qrcode_url[0] == '\0' || max_px < 42 || out_px == nullptr) {
        return nullptr;
    }
    uint8_t temp_buf[kQrBufLen];
    uint8_t qr_data[kQrBufLen];
    if (!qrcodegen_encodeText(qrcode_url, temp_buf, qr_data, qrcodegen_Ecc_MEDIUM, 1,
                              kQrMaxVersion, qrcodegen_Mask_AUTO, true)) {
        return nullptr;
    }
    const int modules = qrcodegen_getSize(qr_data);
    if (modules <= 0) {
        return nullptr;
    }
    const int scale = std::max(2, max_px / modules);
    const int img_px = modules * scale;
    const size_t total_bytes =
        static_cast<size_t>(img_px) * static_cast<size_t>(img_px) * sizeof(uint16_t);

    uint16_t* buf =
        static_cast<uint16_t*>(heap_caps_malloc(total_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (buf == nullptr) {
        buf = static_cast<uint16_t*>(malloc(total_bytes));
    }
    if (buf == nullptr) {
        return nullptr;
    }

    for (int my = 0; my < modules; ++my) {
        for (int mx = 0; mx < modules; ++mx) {
            const uint16_t color = qrcodegen_getModule(qr_data, mx, my) ? 0x0000 : 0xFFFF;
            const int base_y = my * scale;
            const int base_x = mx * scale;
            for (int dy = 0; dy < scale; ++dy) {
                uint16_t* row = buf + (base_y + dy) * img_px + base_x;
                for (int dx = 0; dx < scale; ++dx) {
                    row[dx] = color;
                }
            }
        }
    }
    *out_px = img_px;
    return buf;
}

void LcdDisplay::ShowActivationQrCode(const char* code, const char* qrcode_url) {
    if (!setup_ui_called_ || width_ < 120 || height_ < 120 || code == nullptr || code[0] == '\0' ||
        qrcode_url == nullptr || qrcode_url[0] == '\0') {
        return;
    }

    DisplayLockGuard lock(this);
    if (!lock) {
        return;
    }

    std::string formatted_code = FormatActivationCodeForDisplay(code);

    // Update in place without flickering if the activation card is already shown
    if (activation_card_ != nullptr) {
        if (activation_code_label_ != nullptr) {
            lv_label_set_text(activation_code_label_, formatted_code.c_str());
        }
        if (avatar_image_ != nullptr) {
            lv_obj_add_flag(avatar_image_, LV_OBJ_FLAG_HIDDEN);
        }
        if (bottom_bar_ != nullptr) {
            lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
        }
        lv_obj_remove_flag(activation_card_, LV_OBJ_FLAG_HIDDEN);
        return;
    }

    auto lvgl_theme = static_cast<LvglTheme*>(current_theme_);
    if (lvgl_theme == nullptr) {
        return;
    }
    const lv_font_t* text_font = lvgl_theme->text_font()->font();
    lv_coord_t line_h = (text_font != nullptr) ? text_font->line_height : 20;
    lv_coord_t top_offset = line_h + lvgl_theme->spacing(4);
    lv_coord_t avail_h = height_ - top_offset;
    if (avail_h < 90) {
        return;
    }

    const bool is_landscape = (width_ >= height_ + 40);
    lv_coord_t qr_pad = is_landscape ? 8 : 6;
    lv_coord_t target_max_qr = 0;
    if (is_landscape) {
        lv_coord_t max_qr_box = std::min<lv_coord_t>(avail_h - 14, width_ * 46 / 100);
        target_max_qr = std::max<lv_coord_t>(72, max_qr_box - qr_pad * 2);
    } else {
        lv_coord_t reserved_h = line_h * 2 + 28;
        lv_coord_t max_qr_box = std::min<lv_coord_t>(width_ - 24, avail_h - reserved_h);
        target_max_qr = std::max<lv_coord_t>(68, max_qr_box - qr_pad * 2);
    }

    int qr_px = 0;
    uint16_t* new_qr_buf = RenderQrRgb565Buffer(qrcode_url, target_max_qr, &qr_px);
    if (new_qr_buf == nullptr || qr_px <= 0) {
        ESP_LOGE(TAG, "Failed to encode activation QR code");
        return;
    }
    if (activation_qr_buf_ != nullptr) {
        free(activation_qr_buf_);
    }
    activation_qr_buf_ = new_qr_buf;

    memset(&activation_qr_dsc_, 0, sizeof(activation_qr_dsc_));
    activation_qr_dsc_.header.magic = LV_IMAGE_HEADER_MAGIC;
    activation_qr_dsc_.header.cf = LV_COLOR_FORMAT_RGB565;
    activation_qr_dsc_.header.w = qr_px;
    activation_qr_dsc_.header.h = qr_px;
    activation_qr_dsc_.header.stride = qr_px * sizeof(uint16_t);
    activation_qr_dsc_.data_size =
        static_cast<uint32_t>(qr_px) * static_cast<uint32_t>(qr_px) * sizeof(uint16_t);
    activation_qr_dsc_.data = reinterpret_cast<const uint8_t*>(activation_qr_buf_);

    if (avatar_image_ != nullptr) {
        lv_obj_add_flag(avatar_image_, LV_OBJ_FLAG_HIDDEN);
    }
    if (bottom_bar_ != nullptr) {
        lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
    }

    lv_obj_t* screen = lv_screen_active();
    activation_card_ = lv_obj_create(screen);
    lv_obj_set_size(activation_card_, width_, avail_h);
    lv_obj_align(activation_card_, LV_ALIGN_BOTTOM_MID, 0, 0);
    lv_obj_set_style_radius(activation_card_, 0, 0);
    lv_obj_set_style_border_width(activation_card_, 0, 0);
    lv_obj_set_style_bg_color(activation_card_, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa(activation_card_, LV_OPA_COVER, 0);
    lv_obj_set_scrollbar_mode(activation_card_, LV_SCROLLBAR_MODE_OFF);

    const lv_coord_t qr_box_size = qr_px + qr_pad * 2;

    if (is_landscape) {
        // Landscape layout (e.g. 320x240 ESP32-S3-BOX-3): Left QR code + Right 6-digit code & hints
        lv_obj_set_flex_flow(activation_card_, LV_FLEX_FLOW_ROW);
        lv_obj_set_flex_align(activation_card_, LV_FLEX_ALIGN_SPACE_EVENLY, LV_FLEX_ALIGN_CENTER,
                              LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_left(activation_card_, 8, 0);
        lv_obj_set_style_pad_right(activation_card_, 8, 0);
        lv_obj_set_style_pad_top(activation_card_, 2, 0);
        lv_obj_set_style_pad_bottom(activation_card_, 6, 0);
        lv_obj_set_style_pad_column(activation_card_, 8, 0);

        lv_obj_t* qr_box = lv_obj_create(activation_card_);
        lv_obj_set_size(qr_box, qr_box_size, qr_box_size);
        lv_obj_set_style_radius(qr_box, 8, 0);
        lv_obj_set_style_border_width(qr_box, 0, 0);
        lv_obj_set_style_pad_all(qr_box, 0, 0);
        lv_obj_set_style_bg_color(qr_box, lv_color_white(), 0);
        lv_obj_set_style_bg_opa(qr_box, LV_OPA_COVER, 0);
        lv_obj_set_scrollbar_mode(qr_box, LV_SCROLLBAR_MODE_OFF);

        activation_qr_ = lv_image_create(qr_box);
        lv_image_set_src(activation_qr_, &activation_qr_dsc_);
        lv_obj_center(activation_qr_);

        lv_coord_t right_w = std::max<lv_coord_t>(96, width_ - qr_box_size - 28);
        lv_obj_t* info_col = lv_obj_create(activation_card_);
        lv_obj_set_size(info_col, right_w, LV_SIZE_CONTENT);
        lv_obj_set_style_bg_opa(info_col, LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_width(info_col, 0, 0);
        lv_obj_set_style_pad_all(info_col, 0, 0);
        lv_obj_set_style_pad_row(info_col, 8, 0);
        lv_obj_set_scrollbar_mode(info_col, LV_SCROLLBAR_MODE_OFF);
        lv_obj_set_flex_flow(info_col, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_flex_align(info_col, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER,
                              LV_FLEX_ALIGN_CENTER);

        lv_obj_t* title_lbl = lv_label_create(info_col);
        lv_obj_set_width(title_lbl, right_w);
        lv_label_set_long_mode(title_lbl, LV_LABEL_LONG_WRAP);
        lv_obj_set_style_text_align(title_lbl, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(title_lbl, lv_color_hex(0xE2E8F0), 0);
        lv_label_set_text(title_lbl, Lang::Strings::ACTIVATION_QR_TITLE);

        lv_obj_t* code_pill = lv_obj_create(info_col);
        lv_obj_set_size(code_pill, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
        lv_obj_set_style_radius(code_pill, 10, 0);
        lv_obj_set_style_bg_color(code_pill, lv_color_hex(0x132238), 0);
        lv_obj_set_style_bg_opa(code_pill, LV_OPA_COVER, 0);
        lv_obj_set_style_border_color(code_pill, lv_color_hex(0x38BDF8), 0);
        lv_obj_set_style_border_width(code_pill, 1, 0);
        lv_obj_set_style_pad_left(code_pill, 12, 0);
        lv_obj_set_style_pad_right(code_pill, 12, 0);
        lv_obj_set_style_pad_top(code_pill, 6, 0);
        lv_obj_set_style_pad_bottom(code_pill, 6, 0);
        lv_obj_set_scrollbar_mode(code_pill, LV_SCROLLBAR_MODE_OFF);

        activation_code_label_ = lv_label_create(code_pill);
        lv_obj_set_style_text_color(activation_code_label_, lv_color_hex(0x38BDF8), 0);
        lv_obj_set_style_text_letter_space(activation_code_label_, 2, 0);
        lv_label_set_text(activation_code_label_, formatted_code.c_str());

        lv_obj_t* hint_lbl = lv_label_create(info_col);
        lv_obj_set_width(hint_lbl, right_w);
        lv_label_set_long_mode(hint_lbl, LV_LABEL_LONG_WRAP);
        lv_obj_set_style_text_align(hint_lbl, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(hint_lbl, lv_color_hex(0x94A3B8), 0);
        lv_label_set_text(hint_lbl, Lang::Strings::ACTIVATION_QR_HINT);
    } else {
        // Square / Portrait layout (e.g. 240x240, 240x280, 240x320): Top QR code + Bottom 6-digit code
        lv_obj_set_flex_flow(activation_card_, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_flex_align(activation_card_, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER,
                              LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_all(activation_card_, 4, 0);
        lv_obj_set_style_pad_row(activation_card_, 6, 0);

        lv_obj_t* qr_box = lv_obj_create(activation_card_);
        lv_obj_set_size(qr_box, qr_box_size, qr_box_size);
        lv_obj_set_style_radius(qr_box, 8, 0);
        lv_obj_set_style_border_width(qr_box, 0, 0);
        lv_obj_set_style_pad_all(qr_box, 0, 0);
        lv_obj_set_style_bg_color(qr_box, lv_color_white(), 0);
        lv_obj_set_style_bg_opa(qr_box, LV_OPA_COVER, 0);
        lv_obj_set_scrollbar_mode(qr_box, LV_SCROLLBAR_MODE_OFF);

        activation_qr_ = lv_image_create(qr_box);
        lv_image_set_src(activation_qr_, &activation_qr_dsc_);
        lv_obj_center(activation_qr_);

        lv_obj_t* code_pill = lv_obj_create(activation_card_);
        lv_obj_set_size(code_pill, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
        lv_obj_set_style_radius(code_pill, 8, 0);
        lv_obj_set_style_bg_color(code_pill, lv_color_hex(0x132238), 0);
        lv_obj_set_style_bg_opa(code_pill, LV_OPA_COVER, 0);
        lv_obj_set_style_border_color(code_pill, lv_color_hex(0x38BDF8), 0);
        lv_obj_set_style_border_width(code_pill, 1, 0);
        lv_obj_set_style_pad_left(code_pill, 10, 0);
        lv_obj_set_style_pad_right(code_pill, 10, 0);
        lv_obj_set_style_pad_top(code_pill, 3, 0);
        lv_obj_set_style_pad_bottom(code_pill, 3, 0);
        lv_obj_set_scrollbar_mode(code_pill, LV_SCROLLBAR_MODE_OFF);

        activation_code_label_ = lv_label_create(code_pill);
        lv_obj_set_style_text_color(activation_code_label_, lv_color_hex(0x38BDF8), 0);
        lv_obj_set_style_text_letter_space(activation_code_label_, 2, 0);
        lv_label_set_text(activation_code_label_, formatted_code.c_str());

        std::string single_line_title = NormalizeSingleLineText(Lang::Strings::ACTIVATION_QR_TITLE);
        lv_obj_t* hint_lbl = lv_label_create(activation_card_);
        lv_obj_set_width(hint_lbl, width_ - 12);
        lv_label_set_long_mode(hint_lbl, LV_LABEL_LONG_SCROLL_CIRCULAR);
        lv_obj_set_style_text_align(hint_lbl, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(hint_lbl, lv_color_hex(0xCBD5E1), 0);
        lv_label_set_text(hint_lbl, single_line_title.c_str());
    }

    if (low_battery_popup_ != nullptr) {
        lv_obj_move_foreground(low_battery_popup_);
    }
}

void LcdDisplay::HideActivationQrCode() {
    if (!setup_ui_called_) {
        return;
    }
    DisplayLockGuard lock(this);
    if (!lock) {
        return;
    }
    if (activation_card_ != nullptr) {
        lv_obj_del(activation_card_);
        activation_card_ = nullptr;
        activation_qr_ = nullptr;
        activation_code_label_ = nullptr;
    }
    if (activation_qr_buf_ != nullptr) {
        free(activation_qr_buf_);
        activation_qr_buf_ = nullptr;
    }
    if (avatar_image_ != nullptr) {
        lv_obj_remove_flag(avatar_image_, LV_OBJ_FLAG_HIDDEN);
    }
}
