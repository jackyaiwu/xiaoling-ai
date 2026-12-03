#ifndef LCD_DISPLAY_H
#define LCD_DISPLAY_H

#include "gif/lvgl_gif.h"
#include "lvgl_display.h"

#include <esp_lcd_panel_io.h>
#include <esp_lcd_panel_ops.h>
#include <atomic>
#include <memory>

#define PREVIEW_IMAGE_DURATION_MS 5000

class LvglTheme;

class LcdDisplay : public LvglDisplay {
protected:
    esp_lcd_panel_io_handle_t panel_io_ = nullptr;
    esp_lcd_panel_handle_t panel_ = nullptr;

    lv_draw_buf_t draw_buf_;
    lv_obj_t* top_bar_ = nullptr;
    lv_obj_t* status_bar_ = nullptr;
    lv_obj_t* content_ = nullptr;
    lv_obj_t* container_ = nullptr;
    lv_obj_t* side_bar_ = nullptr;
    lv_obj_t* bottom_bar_ = nullptr;
    lv_obj_t* preview_image_ = nullptr;
    lv_obj_t* emoji_label_ = nullptr;
    lv_obj_t* emoji_image_ = nullptr;
    std::unique_ptr<LvglGif> gif_controller_ = nullptr;
    lv_obj_t* emoji_box_ = nullptr;
    lv_obj_t* chat_message_label_ = nullptr;
    esp_timer_handle_t preview_timer_ = nullptr;
    std::unique_ptr<LvglImage> preview_image_cached_ = nullptr;
    bool hide_subtitle_ = false;  // Control whether to hide chat messages/subtitles

    // Activation QR code overlay
    lv_obj_t* activation_card_ = nullptr;
    lv_obj_t* activation_qr_ = nullptr;
    lv_obj_t* activation_code_label_ = nullptr;
    lv_image_dsc_t activation_qr_dsc_{};
    uint16_t* activation_qr_buf_ = nullptr;

    // Avatar2 (穗小灵 210x210)
    lv_obj_t* avatar_image_ = nullptr;
    lv_image_dsc_t avatar_img_dsc_{};
    uint16_t* avatar_buffer_ = nullptr;
    esp_timer_handle_t avatar_timer_ = nullptr;
    int avatar_mode_ = 1;     // AVATAR_MODE_IDLE
    int avatar_emotion_ = 0;  // AVATAR_EMOTION_NEUTRAL
    float avatar_level_ = 0.0f;
    int64_t mode_start_us_ = 0;
    bool is_happy_ = false;

    void RenderAvatarFrame();

    void InitializeLcdThemes();
    virtual bool Lock(int timeout_ms = 0) override;
    virtual void Unlock() override;

protected:
    // Add protected constructor
    LcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel, int width,
               int height);

public:
    ~LcdDisplay();
    virtual void SetEmotion(const char* emotion) override;
    virtual void SetChatMessage(const char* role, const char* content) override;
    virtual void ClearChatMessages() override;
    virtual void ShowActivationQrCode(const char* code, const char* qrcode_url) override;
    virtual void HideActivationQrCode() override;
    virtual void SetPreviewImage(std::unique_ptr<LvglImage> image) override;
    virtual void SetupUI() override;
    // Add theme switching function
    virtual void SetTheme(Theme* theme) override;

    // Set whether to hide chat messages/subtitles
    virtual void SetHideSubtitle(bool hide) override;

    void SetupUI_Default();
    void SetupUI_Muse();
    void SetTheme_Default(LvglTheme* lvgl_theme);
    void SetTheme_Muse(LvglTheme* lvgl_theme);
    void CleanupUI();

    void CreateStatusAndTopBars(lv_obj_t* screen, LvglTheme* lvgl_theme, bool transparent_top_bar,
                                lv_color_t text_color);
    void CreateLowBatteryPopup(lv_obj_t* screen, LvglTheme* lvgl_theme);
    void ApplyCommonTheme(LvglTheme* lvgl_theme, lv_color_t text_color, lv_color_t bg_color,
                          bool transparent_top_bar);

    virtual void SetAvatarMode(int mode) override;
    virtual void SetAudioLevel(float level) override;
    virtual void SetStyle(const std::string& style) override;
};

// SPI LCD display
class SpiLcdDisplay : public LcdDisplay {
public:
    SpiLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel, int width,
                  int height, int offset_x, int offset_y, bool mirror_x, bool mirror_y,
                  bool swap_xy);
};

// RGB LCD display
class RgbLcdDisplay : public LcdDisplay {
public:
    RgbLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel, int width,
                  int height, int offset_x, int offset_y, bool mirror_x, bool mirror_y,
                  bool swap_xy);
};

// MIPI LCD display
class MipiLcdDisplay : public LcdDisplay {
public:
    MipiLcdDisplay(esp_lcd_panel_io_handle_t panel_io, esp_lcd_panel_handle_t panel, int width,
                   int height, int offset_x, int offset_y, bool mirror_x, bool mirror_y,
                   bool swap_xy);
};

#endif  // LCD_DISPLAY_H
