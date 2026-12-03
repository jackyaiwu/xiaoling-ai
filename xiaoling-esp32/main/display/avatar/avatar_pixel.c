// Copyright (c) Meta Platforms, Inc. and affiliates.
/*
 * Avatar: "穗小灵" (Sui-Ling) / "Cyber Yue-Ling" (赛博醒狮木棉灵)
 *
 * Design Concept:
 * - City / Origin: Guangzhou (广州 / 羊城 / 穗城 / 花城)
 * - Chinese & Lingnan Heritage:
 *   1. 木棉花冠 (Kapok Flower Crest): Guangzhou's iconic city flower, featuring
 *      flame-crimson curved petals with radiant golden stamens.
 *   2. 醒狮灵韵 (Lingnan Lion Dance Essence): Characteristic auspicious lion brows,
 *      expressive gaze, and playful bouncy movements.
 *   3. 镬耳与祥云 (Wok-Ear Gables & Cloud Circuit): Lingnan architectural curves
 *      and auspicious cloud patterns etched into cybernetic circuitry.
 * - AI & Futuristic Cyber Aesthetic:
 *   1. 广州塔尖科技天线 (Canton Spire AI Antenna): Central micro-spire beacon
 *      emitting data pulses and communication rings.
 *   2. 赛博量子矩阵眼 (Cyan Matrix Display Eyes): High-contrast cyan digital eyes
 *      with holographic scanlines, dynamic expression shifts, and audio-reactive HUD.
 *   3. 灵石能量核心 (Chest Cyber Power Core): Auspicious jade/knot emblem pulsating
 *      with system energy on a sleek porcelain-chassis robot body.
 */

#include "avatar_pixel.h"

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define W MUSE_PX_W
#define H MUSE_PX_H
#define TAU 6.2831853f

/* ---------------------------------------------------------------------------
 * Palette (Strictly 32 entries)
 * ------------------------------------------------------------------------- */

enum {
    C_BG = 0,
    C_OUT,       /* Outer lacquer ink outline */
    C_OUT2,      /* Soft seam outline */
    C_BD,        /* Titanium ceramic dark shade */
    C_BM,        /* Titanium ceramic midtone */
    C_BL,        /* Titanium ceramic clean light */
    C_BH,        /* Specular white highlight */
    C_RIM,       /* State-tinted rim light */
    C_KAPOK_D,   /* Deep kapok petal crimson (深木棉红) */
    C_KAPOK_M,   /* Vibrant kapok petal red (广州木棉红) */
    C_KAPOK_L,   /* Bright kapok vermilion (朱砂霞红) */
    C_GOLD_D,    /* Lingnan lion gold / amber shadow */
    C_GOLD_L,    /* Bright golden stamen / tassel gold (木棉金蕊) */
    C_CYAN_DIM,  /* Matrix display dark cyan track */
    C_CYAN_MID,  /* AI quantum cyan neon (赛博青光) */
    C_CYAN_CORE, /* Bright white-cyan energy core */
    C_BROW,      /* Lion brow vermilion */
    C_BLUSH,     /* Neon cloud blush */
    C_BLUSHD,    /* Deep blush shade */
    C_MOUTH,     /* Chassis seam mouth */
    C_TONGUE,    /* Mouth interior */
    C_G0,        /* State glow ramp: bright ... */
    C_G1,
    C_G2,
    C_G3,     /* ... deep */
    C_AURA1,  /* Mode ambient aura outer */
    C_AURA2,  /* Mode ambient aura inner */
    C_SPK,    /* Data sparkle particle */
    C_ACC,    /* Dynamic mode accent */
    C_SHADOW, /* Ground contact shadow */
    C_HEART,  /* Cyber holographic heart */
    C_WHITE,  /* Pure white */
    C_COUNT,
};

typedef struct {
    float r, g, b;
} rgb_t;

/* Per-mode glow ramp (bright -> deep) and accent. */
typedef struct {
    uint32_t f[4];
    uint32_t acc;
} scheme_t;

static const scheme_t SCHEMES[MUSE_MODE_COUNT] = {
    [MUSE_MODE_BOOT] = {{0xffffff, 0xcff8ff, 0x7be3ff, 0x1ba7d4}, 0x00e1ff},
    [MUSE_MODE_IDLE] = {{0xfff6f2, 0xffd3c7, 0xff8c80, 0xde3535}, 0xff6150},
    [MUSE_MODE_LISTENING] = {{0xe8ffff, 0x99f7ff, 0x33e8ff, 0x009ec9}, 0x00f0ff},
    [MUSE_MODE_THINKING] = {{0xfffbe6, 0xffe98f, 0xffc433, 0xd48800}, 0xffbe1a},
    [MUSE_MODE_SPEAKING] = {{0xffeef5, 0xffb3c8, 0xff5984, 0xd91652}, 0xff4273},
    [MUSE_MODE_ERROR] = {{0xffd6d6, 0xff5c5c, 0xc91818, 0x730000}, 0xff3b30},
    [MUSE_MODE_OFF] = {{0xdedbe8, 0x9b95ab, 0x564f6b, 0x272238}, 0x756b91},
};

static const scheme_t EMOTION_SCHEMES[MUSE_EMOTION_COUNT] = {
    [MUSE_EMOTION_NEUTRAL] = {{0xfff6f2, 0xffd3c7, 0xff8c80, 0xde3535}, 0xff6150},
    [MUSE_EMOTION_HAPPY] = {{0xffedf5, 0xffb3cf, 0xff5c93, 0xd91652}, 0xff2a6d},
    [MUSE_EMOTION_SAD] = {{0xeef3fc, 0xb8d0f5, 0x5b8fe6, 0x2154a3}, 0x4a90e2},
    [MUSE_EMOTION_SHY] = {{0xfff0f5, 0xffc2d4, 0xff759a, 0xd62258}, 0xff758f},
    [MUSE_EMOTION_CRY] = {{0xe6f7ff, 0x91d5ff, 0x1890ff, 0x0050b3}, 0x00a8ff},
    [MUSE_EMOTION_ANGRY] = {{0xffeae6, 0xff9c85, 0xff4522, 0xbf1900}, 0xff3b30},
    [MUSE_EMOTION_WORRY] = {{0xfffae6, 0xffe58f, 0xd4b106, 0x876800}, 0xe2b714},
    [MUSE_EMOTION_FEARFUL] = {{0xf0e6ff, 0xd3b8ff, 0x9254de, 0x531dab}, 0x722ed1},
    [MUSE_EMOTION_DISGUSTED] = {{0xf6ffed, 0xd9f7be, 0x73d13d, 0x389e0d}, 0x52c41a},
    [MUSE_EMOTION_SURPRISED] = {{0xfff7e6, 0xffd591, 0xfa8c16, 0xd46b08}, 0xff7a45},
};

/* Porcelain white, Guangzhou Kapok vermilion, and Lingnan lion gold */
static const uint32_t FIXED[C_COUNT] = {
    [C_BG] = 0x000000,       [C_OUT] = 0x241d24,      [C_OUT2] = 0x6e5256,
    [C_BD] = 0xb0bac7,       [C_BM] = 0xdce2ec,       [C_BL] = 0xf0f4f9,
    [C_BH] = 0xffffff,       [C_KAPOK_D] = 0x991724,  [C_KAPOK_M] = 0xd9293a,
    [C_KAPOK_L] = 0xff5968,  [C_GOLD_D] = 0xb57814,   [C_GOLD_L] = 0xffca3a,
    [C_CYAN_DIM] = 0x0d5c66, [C_CYAN_MID] = 0x00d4ff, [C_CYAN_CORE] = 0xccffff,
    [C_BROW] = 0x8a232b,     [C_BLUSH] = 0xff7b6e,    [C_BLUSHD] = 0xd95757,
    [C_MOUTH] = 0x2b1b22,    [C_TONGUE] = 0xff4d6d,   [C_SHADOW] = 0x14101e,
    [C_HEART] = 0xff2a6d,    [C_WHITE] = 0xffffff,
};

static rgb_t s_scheme[5]; /* live blended: f0..f3, acc */
static bool s_scheme_init;
static uint16_t s_pal[C_COUNT];
static uint16_t s_pal_dim[C_COUNT];

static uint8_t s_fb[W * H];
static uint8_t s_mask[W * H];

static const uint8_t BAYER4[4][4] = {
    {0, 8, 2, 10},
    {12, 4, 14, 6},
    {3, 11, 1, 9},
    {15, 7, 13, 5},
};

#define Q 12
#define ONE (1 << Q)
#define QF(v) ((int32_t)((v) * ONE))
#define POW_LUT_N 256
#define POW_LUT_MAX_Q QF(1.2f)
static int16_t s_pow_dome[POW_LUT_N + 1]; /* |u|^2.6 */
static int16_t s_pow_base[POW_LUT_N + 1]; /* |u|^3.4 */

static void init_luts(void) {
    for (int i = 0; i <= POW_LUT_N; i++) {
        float u = (float)i * POW_LUT_MAX_Q / POW_LUT_N / ONE;
        s_pow_dome[i] = (int16_t)(powf(u, 2.6f) * ONE);
        s_pow_base[i] = (int16_t)(powf(u, 3.4f) * ONE);
    }
}

static inline int32_t pow_q(const int16_t* lut, int32_t a) {
    if (a < 0)
        a = 0;
    if (a > POW_LUT_MAX_Q)
        a = POW_LUT_MAX_Q;
    return lut[(a * (POW_LUT_N * 65536 / POW_LUT_MAX_Q)) >> 16];
}

static inline int32_t bayer_q(int x, int y) { return BAYER4[y & 3][x & 3] * (ONE / 16) + ONE / 32; }

static inline float bayer(int x, int y) { return (BAYER4[y & 3][x & 3] + 0.5f) / 16.0f; }

static inline rgb_t hex_rgb(uint32_t c) {
    return (rgb_t){(float)((c >> 16) & 0xff), (float)((c >> 8) & 0xff), (float)(c & 0xff)};
}

static inline rgb_t mix(rgb_t a, rgb_t b, float t) {
    return (rgb_t){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t};
}

static inline rgb_t scale_rgb(rgb_t a, float k) { return (rgb_t){a.r * k, a.g * k, a.b * k}; }

static inline uint16_t to565(rgb_t c) {
    int r = (int)(c.r + 0.5f), g = (int)(c.g + 0.5f), b = (int)(c.b + 0.5f);
    r = r < 0 ? 0 : (r > 255 ? 255 : r);
    g = g < 0 ? 0 : (g > 255 ? 255 : g);
    b = b < 0 ? 0 : (b > 255 ? 255 : b);
    return (uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}

uint32_t muse_pixel_accent(muse_mode_t mode) {
    return SCHEMES[mode < MUSE_MODE_COUNT ? mode : MUSE_MODE_IDLE].acc;
}

uint32_t muse_pixel_emotion_accent(muse_emotion_t emotion) {
    return EMOTION_SCHEMES[emotion < MUSE_EMOTION_COUNT ? emotion : MUSE_EMOTION_NEUTRAL].acc;
}

static void update_palette(const scheme_t* target, float dt) {
    rgb_t tgt[5];
    for (int i = 0; i < 4; i++) {
        tgt[i] = hex_rgb(target->f[i]);
    }
    tgt[4] = hex_rgb(target->acc);

    float k = s_scheme_init ? 1.0f - expf(-dt * 7.0f) : 1.0f;
    for (int i = 0; i < 5; i++) {
        s_scheme[i] = mix(s_scheme[i], tgt[i], k);
    }
    s_scheme_init = true;

    rgb_t pal[C_COUNT];
    for (int i = 0; i < C_COUNT; i++) {
        pal[i] = hex_rgb(FIXED[i]);
    }
    rgb_t acc = s_scheme[4];
    pal[C_G0] = s_scheme[0];
    pal[C_G1] = s_scheme[1];
    pal[C_G2] = s_scheme[2];
    pal[C_G3] = s_scheme[3];
    pal[C_ACC] = acc;
    pal[C_RIM] = mix(pal[C_BL], acc, 0.40f);
    pal[C_AURA1] = scale_rgb(acc, 0.18f);
    pal[C_AURA2] = scale_rgb(acc, 0.38f);
    pal[C_SPK] = mix(acc, pal[C_WHITE], 0.50f);

    for (int i = 0; i < C_COUNT; i++) {
        s_pal[i] = to565(pal[i]);
        s_pal_dim[i] = to565(scale_rgb(pal[i], 0.72f));
    }
}

/* ---------------------------------------------------------------------------
 * Primitive helpers
 * ------------------------------------------------------------------------- */

static inline void px(int x, int y, uint8_t c) {
    if ((unsigned)x < W && (unsigned)y < H) {
        s_fb[y * W + x] = c;
    }
}

static inline int iround(float v) { return (int)floorf(v + 0.5f); }

static inline float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

static inline float fracf(float v) { return v - floorf(v); }

static inline uint16_t hash16(int x, int y) {
    uint32_t h = (uint32_t)x * 374761393u + (uint32_t)y * 668265263u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return (uint16_t)(h ^ (h >> 16));
}

static void stamp(const char* const* rows, int h, int x, int y, uint8_t c_hash, uint8_t c_o) {
    for (int j = 0; j < h; j++) {
        const char* r = rows[j];
        for (int i = 0; r[i]; i++) {
            if (r[i] == '#') {
                px(x + i, y + j, c_hash);
            } else if (r[i] == 'o') {
                px(x + i, y + j, c_o);
            }
        }
    }
}

/* ---------------------------------------------------------------------------
 * Shading & Environment
 * ------------------------------------------------------------------------- */

static void draw_aura(float cx, float cy, float r, float strength) {
    int ir = (int)ceilf(r);
    int x0 = (int)floorf(cx - ir), x1 = (int)ceilf(cx + ir);
    int y0 = (int)floorf(cy - ir), y1 = (int)ceilf(cy + ir);
    x0 = x0 < 0 ? 0 : x0;
    y0 = y0 < 0 ? 0 : y0;
    x1 = x1 >= W ? W - 1 : x1;
    y1 = y1 >= H ? H - 1 : y1;

    float inv_r = 1.0f / r;
    for (int y = y0; y <= y1; y++) {
        float dy = (y + 0.5f - cy) * inv_r;
        for (int x = x0; x <= x1; x++) {
            float dx = (x + 0.5f - cx) * inv_r;
            float d = sqrtf(dx * dx + dy * dy);
            if (d >= 1.0f) {
                continue;
            }
            float b = bayer(x, y);
            float edge = (1.0f - d) * strength;
            if (edge > 0.55f && b < (edge - 0.55f) * 2.2f) {
                px(x, y, C_AURA2);
            } else if (edge > 0.12f && b < (edge - 0.12f) * 1.8f) {
                px(x, y, C_AURA1);
            }
        }
    }
}

static void draw_shadow(float cx, float cy, float rx) {
    float ry = rx * 0.30f;
    int x0 = iround(cx - rx), x1 = iround(cx + rx);
    int y0 = iround(cy - ry), y1 = iround(cy + ry);
    x0 = x0 < 0 ? 0 : x0;
    y0 = y0 < 0 ? 0 : y0;
    x1 = x1 >= W ? W - 1 : x1;
    y1 = y1 >= H ? H - 1 : y1;

    for (int y = y0; y <= y1; y++) {
        float dy = (y + 0.5f - cy) / ry;
        for (int x = x0; x <= x1; x++) {
            float dx = (x + 0.5f - cx) / rx;
            float d2 = dx * dx + dy * dy;
            if (d2 <= 1.0f && bayer(x, y) < (1.0f - d2) * 0.90f) {
                px(x, y, C_SHADOW);
            }
        }
    }
}

static void draw_rings(float cx, float cy, float t, float level, float max_r) {
    float base_r = 14.0f + level * 10.0f;
    for (int k = 0; k < 2; k++) {
        float ph = fracf(t * 1.5f + k * 0.5f);
        float r = base_r + ph * 16.0f;
        int pts = (int)(r * 2.8f);
        for (int i = 0; i < pts; i++) {
            float a = i * TAU / pts;
            int x = iround(cx + cosf(a) * r);
            int y = iround(cy + sinf(a) * r * 0.65f);
            if ((i & 1) == 0 && bayer(x, y) < (1.0f - ph) * max_r) {
                px(x, y, ph < 0.45f ? C_CYAN_MID : C_CYAN_DIM);
            }
        }
    }
}

/* ---------------------------------------------------------------------------
 * Eyes & Expressions
 * ------------------------------------------------------------------------- */

typedef struct {
    float last_t;
    float next_blink;
    float blink_end;
    float next_gaze;
    float gx, gy;
    float tgx, tgy;
} eye_state_t;

static eye_state_t s_eyes;

static float eyes_update(const muse_pose_t* p, float dt) {
    float t = p->t;
    if (s_eyes.next_blink == 0) {
        s_eyes.next_blink = t + 1.2f;
        s_eyes.next_gaze = t + 0.8f;
    }
    if (t >= s_eyes.next_blink) {
        s_eyes.blink_end = t + 0.16f;
        s_eyes.next_blink = t + 2.5f + (hash16((int)(t * 10), 3) % 250) * 0.012f;
    }
    float blink = 0;
    if (t < s_eyes.blink_end) {
        float ph = (s_eyes.blink_end - t) / 0.16f;
        blink = sinf(ph * 3.1416f);
    }
    if (t >= s_eyes.next_gaze) {
        s_eyes.next_gaze = t + 1.5f + (hash16((int)(t * 10), 7) % 200) * 0.01f;
        s_eyes.tgx = ((hash16((int)(t * 10), 11) % 100) - 50) * 0.025f;
        s_eyes.tgy = ((hash16((int)(t * 10), 13) % 100) - 50) * 0.018f;
    }
    float k = 1.0f - expf(-dt * 12.0f);
    s_eyes.gx += (s_eyes.tgx - s_eyes.gx) * k;
    s_eyes.gy += (s_eyes.tgy - s_eyes.gy) * k;
    return blink;
}

typedef enum {
    MOUTH_SMILE,
    MOUTH_O,
    MOUTH_HMM,
    MOUTH_TALK,
    MOUTH_GRIN,
    MOUTH_FLAT,
    MOUTH_SAD,
    MOUTH_SHY,
    MOUTH_CRY,
    MOUTH_ANGRY,
    MOUTH_WORRY,
    MOUTH_DISGUSTED,
} mouth_t;

static void draw_blush(int x, int y, float amount) {
    if (amount <= 0.1f)
        return;
    int thresh = (int)(amount * 12.0f);
    for (int dy = -1; dy <= 1; dy++) {
        for (int dx = -2; dx <= 2; dx++) {
            if (abs(dx) == 2 && abs(dy) == 1)
                continue;
            int b = BAYER4[(y + dy) & 3][(x + dx) & 3];
            if (b < thresh) {
                px(x + dx, y + dy, abs(dx) <= 1 && dy == 0 ? C_BLUSH : C_BLUSHD);
            }
        }
    }
}

static void draw_mouth(int x, int y, mouth_t style, float open) {
    switch (style) {
        case MOUTH_SMILE: {
            static const char* const S[] = {"#...#", ".###."};
            stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            break;
        }
        case MOUTH_O: {
            static const char* const S[] = {".##.", "#..#", "#..#", ".##."};
            stamp(S, 4, x - 2, y - 1, C_MOUTH, C_TONGUE);
            break;
        }
        case MOUTH_HMM: {
            static const char* const S[] = {"..##", "###."};
            stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            break;
        }
        case MOUTH_TALK: {
            int h = 1 + iround(clampf(open, 0, 1) * 3.2f);
            int w = h > 2 ? 4 : 3;
            for (int j = 0; j < h; j++) {
                int inset = (j == 0 || j == h - 1) && h > 2 ? 1 : 0;
                for (int i = inset; i < w - inset; i++) {
                    bool tongue = h >= 3 && j >= h - 2;
                    px(x - w / 2 + i, y + j, tongue ? C_TONGUE : C_MOUTH);
                }
            }
            break;
        }
        case MOUTH_GRIN: {
            /* 欢跃说话口型：闭口微笑 -> 半张欢笑 -> 大张说话开合 */
            if (open < 0.25f) {
                static const char* const S[] = {"#...#", ".###."};
                stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            } else if (open < 0.65f) {
                static const char* const S[] = {"#####", "#ooo#", ".###."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            } else {
                static const char* const S[] = {"#####", "#ooo#", "#ooo#", ".###."};
                stamp(S, 4, x - 2, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
        case MOUTH_FLAT: {
            static const char* const S[] = {"###"};
            stamp(S, 1, x - 1, y + 1, C_MOUTH, C_MOUTH);
            break;
        }
        case MOUTH_SAD: {
            /* 难过说话口型：下弯八字唇 -> 下垂半张口 -> 哀伤动口说话 */
            if (open < 0.25f) {
                static const char* const S[] = {".###.", "#...#"};
                stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            } else if (open < 0.65f) {
                static const char* const S[] = {".###.", "#...#", ".###."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_MOUTH);
            } else {
                static const char* const S[] = {".###.", "#ooo#", "#...#", ".###."};
                stamp(S, 4, x - 2, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
        case MOUTH_SHY: {
            /* 害羞说话口型：娇羞波浪抿嘴 -> 小巧半启说话 -> 柔和娇憨开合 */
            if (open < 0.25f) {
                static const char* const S[] = {"#.#.#", ".#.#."};
                stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            } else if (open < 0.65f) {
                static const char* const S[] = {".###.", ".#o#.", "..#.."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            } else {
                static const char* const S[] = {".###.", "#ooo#", ".###."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
        case MOUTH_CRY: {
            /* 哭泣说话口型：委屈扁嘴 -> 抽噎说话张口 -> 抽泣大哭说话开合 */
            if (open < 0.25f) {
                static const char* const S[] = {".###.", "#...#", "#####"};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            } else if (open < 0.65f) {
                static const char* const S[] = {".###.", "#ooo#", "#...#", "#####"};
                stamp(S, 4, x - 2, y - 1, C_MOUTH, C_TONGUE);
            } else {
                static const char* const S[] = {".#####.", "#ooooo#", "#ooooo#", ".#####."};
                stamp(S, 4, x - 3, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
        case MOUTH_ANGRY: {
            /* 生气说话口型：咬牙切齿 -> 怒目叱问半张露出獠牙 -> 气愤大声训话大张开合 */
            if (open < 0.25f) {
                static const char* const S[] = {"#####", "#.#.#", "#####"};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_WHITE);
            } else if (open < 0.65f) {
                static const char* const S[] = {"#####", "#.#.#", "#ooo#", "#####"};
                stamp(S, 4, x - 2, y - 1, C_MOUTH, C_WHITE);
            } else {
                static const char* const S[] = {".#####.", "#.#.#.#", "#ooooo#", ".#####."};
                stamp(S, 4, x - 3, y - 1, C_MOUTH, C_WHITE);
            }
            break;
        }
        case MOUTH_WORRY: {
            /* 担忧说话口型：波折颤唇 -> 结巴半张口 -> 紧张不安颤抖动口说话 */
            if (open < 0.25f) {
                static const char* const S[] = {".#.#.", "#.#.#"};
                stamp(S, 2, x - 2, y, C_MOUTH, C_MOUTH);
            } else if (open < 0.65f) {
                static const char* const S[] = {".##..", "#..#.", ".###."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_MOUTH);
            } else {
                static const char* const S[] = {".###.", "#ooo#", ".##.."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
        case MOUTH_DISGUSTED: {
            /* 厌恶说话口型：歪嘴下撇 -> 嫌弃抿嘴说话 */
            if (open < 0.35f) {
                static const char* const S[] = {"..###", ".#...", "##..."};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_MOUTH);
            } else {
                static const char* const S[] = {"..###", ".#oo#", "##.##"};
                stamp(S, 3, x - 2, y - 1, C_MOUTH, C_TONGUE);
            }
            break;
        }
    }
}

/* ---------------------------------------------------------------------------
 * Body Model & Geometry
 * ------------------------------------------------------------------------- */

typedef struct {
    float cx, cy;     /* body center */
    float a, b;       /* body semi-axes */
    float fa, fb;     /* face mask semi-axes */
    float fx, fy;     /* face center */
    float head_scale; /* head dome expansion scale */
} avatar_t;

typedef struct {
    float x, y, angle;
} limb_t;

typedef struct {
    int32_t x, y, c, s, inv_rx, inv_ry, r;
} limb_q_t;

typedef struct {
    int32_t v;
    int32_t inv_a;
    const int16_t* lut;
    bool body;
    int32_t v_pow;
    int32_t fv;
    int32_t fv4;
} row_t;

static inline void row_setup(const avatar_t* j, float y, row_t* r) {
    float v = (y - j->cy) / j->b;
    float a = j->a * (1.0f + 0.06f * clampf(v, -1.0f, 1.0f));

    /* Thinking mode: expand upper head dome */
    if (v < 0 && j->head_scale > 0.5f) {
        a *= j->head_scale;
    }

    /* Distinct neck waistline: pinch in width between head and torso */
    float nv = (v - 0.06f) / 0.11f;
    float neck_pinch = 1.0f - 0.38f * expf(-nv * nv);
    a *= neck_pinch;

    r->v = QF(v);
    r->inv_a = QF(1.0f / a);
    r->lut = v < 0 ? s_pow_dome : s_pow_base;
    r->body = abs(r->v) <= POW_LUT_MAX_Q;
    r->v_pow = r->body ? pow_q(r->lut, abs(r->v)) : 0;
    float fv = clampf((y - j->fy) / j->fb, -8.0f, 8.0f);
    r->fv = QF(fv);
    r->fv4 = QF(fminf(fv * fv * fv * fv, 16.0f));
}

static inline int32_t body_field(const row_t* r, int32_t dx, int32_t* ux) {
    int32_t u = (dx * r->inv_a) >> Q;
    *ux = u;
    if (!r->body || abs(u) > POW_LUT_MAX_Q) {
        return 2 * ONE;
    }
    return pow_q(r->lut, abs(u)) + r->v_pow;
}

static inline uint8_t ceramic_body(int32_t ux, int32_t uy, int x, int y, int ox, int oy) {
    /* Light source top-left: calculate Lambertian dot */
    int32_t lx = -QF(0.60f), ly = -QF(0.70f);
    int32_t dot = -((ux * lx + uy * ly) >> Q);
    int32_t b = bayer_q(x, y);

    /* Subtle ceramic titanium sheen */
    int32_t noise = (hash16(x - ox, y - oy) & 0x7f) * (ONE / 384);
    dot += noise;

    if (dot > QF(0.70f)) {
        return b < QF(0.35f) ? C_BH : C_BL;
    } else if (dot > QF(0.42f)) {
        return b < QF(0.60f) ? C_BL : C_BM;
    } else if (dot > QF(0.12f)) {
        return b < QF(0.55f) ? C_BM : C_BD;
    } else {
        /* Rim-light on shadowed rim */
        if (ux > QF(0.72f) && b < QF(0.45f)) {
            return C_RIM;
        }
        return C_BD;
    }
}

static void limb_setup(const limb_t* l, float rx, float ry, limb_q_t* q) {
    q->x = QF(l->x);
    q->y = QF(l->y);
    q->c = QF(cosf(l->angle));
    q->s = QF(sinf(l->angle));
    q->inv_rx = QF(1.0f / rx);
    q->inv_ry = QF(1.0f / ry);
    q->r = QF(rx > ry ? rx : ry);
}

static inline bool in_limb(const limb_q_t* l, int32_t x, int32_t y, int32_t* lx, int32_t* ly) {
    int32_t dx = x - l->x, dy = y - l->y;
    if (abs(dx) > l->r || abs(dy) > l->r) {
        return false;
    }
    int32_t u = ((((dx * l->c) >> Q) + ((dy * l->s) >> Q)) * l->inv_rx) >> Q;
    int32_t v = ((((dy * l->c) >> Q) - ((dx * l->s) >> Q)) * l->inv_ry) >> Q;
    *lx = u;
    *ly = v;
    return u * u + v * v <= ONE * ONE;
}

enum { M_NONE, M_BODY, M_ARM, M_FOOT, M_FACE, M_KAPOK };

/*
 * Draw the stylized Kapok ears / crest petals and Canton Spire antenna
 */
static void draw_kapok_headdress(const avatar_t* j, float t, float level, float mode_t,
                                 muse_mode_t mode, muse_emotion_t emotion) {
    float top_y = j->cy - j->b;
    float petal_sway = sinf(t * 2.2f) * 0.8f;

    /* Left and Right Kapok Ear-Petals */
    bool is_listening = (mode == MUSE_MODE_LISTENING);
    float ear_scale_w = is_listening ? 1.65f : 1.0f;
    float ear_scale_h = is_listening ? 1.65f : 1.0f;
    int max_dx = is_listening ? 10 : 5;
    int min_dy = is_listening ? -12 : -7;
    int max_dy = is_listening ? 10 : 6;

    for (int side = -1; side <= 1; side += 2) {
        float px_c = j->cx + side * (j->a * (is_listening ? 0.90f : 0.78f));
        float tilt_ear_y = is_listening ? (side < 0 ? -2.2f : 1.4f) : 0.0f;
        if (emotion == MUSE_EMOTION_SAD || emotion == MUSE_EMOTION_CRY) {
            tilt_ear_y += 3.2f; /* 难过/哭泣耷拉下垂耳 */
        } else if (emotion == MUSE_EMOTION_ANGRY) {
            tilt_ear_y -= 1.8f; /* 生气竖立怒耳 */
        } else if (emotion == MUSE_EMOTION_WORRY || emotion == MUSE_EMOTION_FEARFUL) {
            tilt_ear_y += (side < 0 ? -1.6f : 2.4f); /* 担忧/恐惧一高一低纠结耳 */
        } else if (emotion == MUSE_EMOTION_SURPRISED) {
            tilt_ear_y -= 2.6f; /* 惊讶双耳高高竖起 */
        } else if (emotion == MUSE_EMOTION_DISGUSTED) {
            tilt_ear_y += 1.8f; /* 嫌弃歪耳后耷 */
        }
        float py_c = top_y + 4.5f + tilt_ear_y + (side > 0 ? petal_sway : -petal_sway) * 0.4f;

        /* Petal shape: tilted teardrop */
        for (int dy = min_dy; dy <= max_dy; dy++) {
            for (int dx = -max_dx; dx <= max_dx; dx++) {
                int xx = iround(px_c + dx);
                int yy = iround(py_c + dy);
                if ((unsigned)xx >= W || (unsigned)yy >= H)
                    continue;

                /* Rotate coordinate */
                float rot = side * (is_listening ? -0.62f : -0.45f);
                if (emotion == MUSE_EMOTION_SAD || emotion == MUSE_EMOTION_CRY) {
                    rot = side * -0.15f; /* 垂下角度 */
                } else if (emotion == MUSE_EMOTION_ANGRY) {
                    rot = side * -0.68f; /* 倒竖怒角 */
                }
                float rx = dx * cosf(rot) - dy * sinf(rot);
                float ry = dx * sinf(rot) + dy * cosf(rot);
                float ell = (rx * rx) / (16.0f * ear_scale_w * ear_scale_w) +
                            (ry * ry) / (36.0f * ear_scale_h * ear_scale_h);

                if (ell <= 1.0f) {
                    s_mask[yy * W + xx] = M_KAPOK;
                    /* Crimson gradient from center to tip */
                    if (ry < -3.2f * ear_scale_h) {
                        px(xx, yy, C_GOLD_L); /* Golden stamen tip */
                    } else if (rx * side < -1.0f * ear_scale_w) {
                        px(xx, yy, C_KAPOK_L);
                    } else if (ell < 0.40f) {
                        px(xx, yy, C_KAPOK_M);
                    } else {
                        px(xx, yy, C_KAPOK_D);
                    }
                }
            }
        }
    }

    /* Central Kapok Crest Petal */
    for (int dy = -6; dy <= 2; dy++) {
        for (int dx = -4; dx <= 4; dx++) {
            int xx = iround(j->cx + dx);
            int yy = iround(top_y + 3.0f + dy);
            if ((unsigned)xx >= W || (unsigned)yy >= H)
                continue;
            float ell = (dx * dx) / 12.0f + (dy * dy) / 20.0f;
            if (ell <= 1.0f) {
                s_mask[yy * W + xx] = M_KAPOK;
                px(xx, yy, dy < -3 ? C_KAPOK_L : (ell < 0.4f ? C_KAPOK_M : C_KAPOK_D));
            }
        }
    }

    /* 醒狮天灵额角与灵镜 (Forehead Lion Horn & Gem) */
    int horn_x = iround(j->fx);
    int horn_root_y = iround(top_y + 4.0f);
    for (int hy = 0; hy < 6; hy++) {
        int sy = horn_root_y - hy;
        int half_w = hy < 2 ? 2 : (hy < 4 ? 1 : 0);
        for (int hx = -half_w; hx <= half_w; hx++) {
            uint8_t c = C_GOLD_L;
            if (hy == 0 && abs(hx) <= 1)
                c = C_CYAN_CORE; /* 天灵宝镜能量核心 */
            else if (abs(hx) == half_w && half_w > 0)
                c = C_GOLD_D;
            else if (hy % 2 == 1)
                c = C_KAPOK_D; /* 红金相间的醒狮角螺纹 */
            px(horn_x + hx, sy, c);
        }
    }

    /* Canton Tower AI Spire Beacon (小蛮腰塔尖天线) */
    bool is_thinking = (mode == MUSE_MODE_THINKING);
    int spire_x, spire_base_y;

    if (is_thinking) {
        /* 思考时天线在头顶环形飞速转圈 */
        float spin_t = t * 6.5f;
        float orbit_rx = 6.2f;
        float orbit_ry = 2.4f;
        spire_x = iround(j->fx + cosf(spin_t) * orbit_rx);
        spire_base_y = iround(top_y + 1.0f + sinf(spin_t) * orbit_ry);

        /* 天线转圈环绕的赛博光迹 */
        for (int a = 0; a < 8; a++) {
            float ang = a * TAU / 8.0f;
            int ox = iround(j->fx + cosf(ang) * orbit_rx);
            int oy = iround(top_y + 1.0f + sinf(ang) * orbit_ry);
            float trail = cosf(ang - spin_t);
            if (trail > 0.2f && (unsigned)ox < W && (unsigned)oy < H) {
                px(ox, oy, trail > 0.7f ? C_CYAN_CORE : C_GOLD_L);
            }
        }
    } else {
        spire_x = iround(is_listening ? j->fx : j->cx);
        spire_base_y = iround(top_y - 2.0f + (is_listening ? 0.6f : 0.0f));
    }

    for (int h = 0; h < 6; h++) {
        int sy = spire_base_y - h;
        if (sy >= 0 && (unsigned)spire_x < W) {
            uint8_t c = (h >= 4) ? C_CYAN_CORE : (h >= 2 ? C_CYAN_MID : C_GOLD_L);
            px(spire_x, sy, c);
            if (h == 4 && (unsigned)(spire_x - 1) < W && (unsigned)(spire_x + 1) < W) {
                px(spire_x - 1, sy, C_CYAN_DIM);
                px(spire_x + 1, sy, C_CYAN_DIM);
            }
        }
    }

    /* Pulse wave from antenna tip when speaking / listening */
    if (mode == MUSE_MODE_LISTENING || mode == MUSE_MODE_SPEAKING) {
        float tip_pulse = fracf(t * 3.0f);
        int ring_r = 1 + (int)(tip_pulse * 4.0f);
        int tip_y = spire_base_y - 5;
        for (int a = 0; a < 8; a++) {
            float ang = a * TAU / 8.0f;
            int rx = iround(spire_x + cosf(ang) * ring_r);
            int ry = iround(tip_y + sinf(ang) * ring_r * 0.7f);
            if ((unsigned)rx < W && (unsigned)ry < H && bayer(rx, ry) < (1.0f - tip_pulse)) {
                px(rx, ry, C_CYAN_MID);
            }
        }
    }
}

static void draw_avatar(const avatar_t* j, const limb_t arms[2], const limb_t feet[2], float t,
                        float level, float mode_t, muse_mode_t mode, muse_emotion_t emotion) {
    memset(s_mask, 0, sizeof(s_mask));
    limb_q_t arm_q[2], foot_q[2];
    for (int i = 0; i < 2; i++) {
        limb_setup(&arms[i], 3.2f, 5.0f, &arm_q[i]);
        limb_setup(&feet[i], 4.2f, 2.6f, &foot_q[i]);
    }

    int x0 = (int)(j->cx - j->a * 1.25f - 8), x1 = (int)(j->cx + j->a * 1.25f + 8);
    int y0 = (int)(j->cy - j->b - 10), y1 = (int)(j->cy + j->b + 6);
    x0 = x0 < 0 ? 0 : x0;
    y0 = y0 < 0 ? 0 : y0;
    x1 = x1 >= W ? W - 1 : x1;
    y1 = y1 >= H ? H - 1 : y1;
    int ox = iround(j->cx), oy = iround(j->cy);
    int32_t cx = QF(j->cx), fcx = QF(j->fx), inv_fa = QF(1.0f / j->fa);

    /* 1. Draw head crest / Kapok first */
    draw_kapok_headdress(j, t, level, mode_t, mode, emotion);

    /* 2. Draw body chassis and limbs */
    for (int y = y0; y <= y1; y++) {
        row_t row;
        row_setup(j, y + 0.5f, &row);
        int32_t fy = y * ONE + ONE / 2;
        for (int x = x0; x <= x1; x++) {
            int32_t fx = x * ONE + ONE / 2;
            int32_t lx, ly;

            /* Floating robot paws sit in front */
            bool arm = false;
            for (int a = 0; a < 2 && !arm; a++) {
                if (in_limb(&arm_q[a], fx, fy, &lx, &ly)) {
                    s_mask[y * W + x] = M_ARM;
                    /* Paws have golden/vermilion pads */
                    if (ly > QF(0.25f)) {
                        px(x, y, C_GOLD_L);
                    } else if (lx * (a ? -1 : 1) > QF(0.35f)) {
                        px(x, y, C_KAPOK_M);
                    } else {
                        px(x, y, ceramic_body(lx, ly, x, y, ox, oy));
                    }
                    arm = true;
                }
            }
            if (arm)
                continue;

            int32_t ux, uy = row.v;
            int32_t v = body_field(&row, fx - cx, &ux);

            /* Slight Wok-ear / Lingnan curved ruff */
            int32_t tuft = 0;
            if (v <= ONE + tuft) {
                int32_t fu = ((fx - fcx) * inv_fa) >> Q;
                fu = fu > 3 * ONE ? 3 * ONE : fu < -3 * ONE ? -3 * ONE : fu;
                int32_t fu2 = (fu * fu) >> Q;
                int32_t ff = ((fu2 * fu2) >> Q) + row.fv4;
                int32_t b = bayer_q(x, y);

                /* Face visor panel (Lingnan mask visor) */
                if (ff <= ONE) {
                    s_mask[y * W + x] = M_FACE;
                    /* Smooth dark-tinted or pale porcelain face panel */
                    int32_t fv = row.fv;
                    uint8_t c = C_BL;
                    if (fv < -QF(0.60f) && b < QF(0.40f)) {
                        c = C_BM;
                    } else if (fv > QF(0.65f) && b < QF(0.45f)) {
                        c = C_BM;
                    }
                    px(x, y, c);
                } else {
                    s_mask[y * W + x] = M_BODY;
                    px(x, y,
                       ceramic_body((ux * QF(0.95f)) >> Q, (uy * QF(0.95f)) >> Q, x, y, ox, oy));
                }
                continue;
            }

            /* Feet */
            for (int f = 0; f < 2; f++) {
                if (in_limb(&foot_q[f], fx, fy, &lx, &ly)) {
                    s_mask[y * W + x] = M_FOOT;
                    px(x, y, ly < -QF(0.2f) ? C_KAPOK_M : C_KAPOK_D);
                    break;
                }
            }
        }
    }

    /* 3. Neck & Collar (头部与身体间的清晰脖子分界、下巴轮廓与赛博金项圈) */
    int neck_y = iround(j->fy + j->fb);
    int neck_hw = iround(j->a * 0.42f);
    for (int dx = -neck_hw; dx <= neck_hw; dx++) {
        int nx = ox + dx;
        /* 下巴暗部轮廓线，划清头部边界 */
        if ((unsigned)nx < W && (unsigned)neck_y < H && s_mask[neck_y * W + nx] == M_BODY) {
            px(nx, neck_y, C_OUT);
        }
        /* 脖子处的金/青赛博项圈 */
        if ((unsigned)nx < W && (unsigned)(neck_y + 1) < H &&
            s_mask[(neck_y + 1) * W + nx] == M_BODY) {
            bool center_gem = (abs(dx) <= 1);
            px(nx, neck_y + 1,
               center_gem ? C_CYAN_CORE : (abs(dx) == neck_hw ? C_GOLD_D : C_GOLD_L));
        }
        /* 项圈下方投影至躯干 */
        if ((unsigned)nx < W && (unsigned)(neck_y + 2) < H &&
            s_mask[(neck_y + 2) * W + nx] == M_BODY) {
            px(nx, neck_y + 2, C_BD);
        }
    }

    /* 4. 肚子的 JW 专属徽章 (清晰标准字形) */
    int jw_x = iround(j->cx) - 5;
    int jw_y = iround(j->cy) + 6;

    /* 徽章底板与金色边缘 */
    for (int dy = -1; dy <= 5; dy++) {
        for (int dx = -2; dx <= 12; dx++) {
            int px_x = jw_x + dx;
            int px_y = jw_y + dy;
            if ((unsigned)px_x < W && (unsigned)px_y < H && s_mask[px_y * W + px_x] == M_BODY) {
                bool border = (dy == -1 || dy == 5 || dx == -2 || dx == 12);
                px(px_x, px_y, border ? C_GOLD_L : C_CYAN_DIM);
            }
        }
    }

    /* 绘制青色发光 JW 字符 (标准字形) */
    static const char* const JW_BADGE[] = {"###...#...#", "..#...#...#", "..#...#.#.#",
                                           "#.#...#.#.#", ".#.....#.#."};
    for (int dy = 0; dy < 5; dy++) {
        const char* row_s = JW_BADGE[dy];
        for (int dx = 0; dx < 11; dx++) {
            if (row_s[dx] == '#') {
                int px_x = jw_x + dx;
                int px_y = jw_y + dy;
                if ((unsigned)px_x < W && (unsigned)px_y < H && s_mask[px_y * W + px_x] == M_BODY) {
                    px(px_x, px_y, C_CYAN_CORE);
                }
            }
        }
    }

    /* Silhouette outlines & seams */
    static const int8_t N4[4][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}};
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            uint8_t m = s_mask[y * W + x];
            if (m == M_NONE || m == M_FACE)
                continue;

            for (int k = 0; k < 4; k++) {
                int xx = x + N4[k][0], yy = y + N4[k][1];
                uint8_t n = ((unsigned)xx < W && (unsigned)yy < H) ? s_mask[yy * W + xx] : M_NONE;
                if (n == M_NONE || (m == M_ARM && (n == M_BODY || n == M_FACE)) ||
                    (m == M_KAPOK && n == M_BODY) || (m == M_BODY && n == M_FOOT)) {
                    px(x, y, C_OUT);
                    break;
                }
            }
        }
    }
}

/* ---------------------------------------------------------------------------
 * Eyes & Matrix Display
 * ------------------------------------------------------------------------- */

typedef enum {
    EYES_NORMAL,
    EYES_WIDE,
    EYES_HAPPY,
    EYES_X,
    EYES_CLOSED,
    EYES_SQUINT,
    EYES_THINKING,
    EYES_SAD,
    EYES_SHY,
    EYES_CRY,
    EYES_ANGRY,
    EYES_WORRY,
    EYES_SURPRISED,
    EYES_DISGUSTED,
} eye_style_t;

/*
 * Cybernetic Quantum Eyes with Lingnan Lion Brows
 */
static void draw_eye(float ex, float ey, float openness, eye_style_t style, float gx, float gy) {
    int cx = iround(ex + gx * 0.8f), cy = iround(ey + gy * 0.7f);

    if (style == EYES_HAPPY) {
        /* Auspicious smiling arches */
        static const char* const HAPPY[] = {".##.", "#oo#", "#..#"};
        stamp(HAPPY, 3, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_X) {
        /* Glitch X_X */
        static const char* const XS[] = {"#..#", ".##.", ".##.", "#..#"};
        stamp(XS, 4, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_SQUINT) {
        /* Attentive listening squint (认真专注微眯细眼) */
        static const char* const SQUINT[] = {".####.", "#oooo#"};
        stamp(SQUINT, 2, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_THINKING) {
        /* Attentive thinking half-squint (半眯认真思考神态) */
        static const char* const THINK[] = {".####.", "#ooo#.", ".####."};
        stamp(THINK, 3, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_SAD) {
        /* Drooping melancholic sad eyes (八字下垂忧郁眼) */
        static const char* const SAD[] = {".##.", ".#o#", "#..#"};
        stamp(SAD, 3, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_DIM);
        return;
    }
    if (style == EYES_SHY) {
        /* Shy blushing glance (娇羞微眯弯月眼) */
        static const char* const SHY[] = {".##.", "#oo."};
        stamp(SHY, 2, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_CRY) {
        /* Weeping eyes with tears (泪目紧闭大哭) */
        static const char* const WEEP[] = {"#..#", ".##.", "####"};
        stamp(WEEP, 3, iround(ex) - 2, iround(ey) - 1, C_CYAN_CORE, C_WHITE);
        return;
    }
    if (style == EYES_ANGRY) {
        /* Sharp fierce angled glare (倒三角严厉怒目) */
        static const char* const ANGRY_L[] = {"####", ".#o#", "..##"};
        static const char* const ANGRY_R[] = {"####", "#o#.", "##.."};
        stamp(ex < 32 ? ANGRY_L : ANGRY_R, 3, iround(ex) - 2, iround(ey) - 1, C_KAPOK_L, C_WHITE);
        return;
    }
    if (style == EYES_WORRY) {
        /* Anxious wobbly eyes (担忧波动不安眼) */
        static const char* const WORRY[] = {".##.", "#oo#", ".##."};
        int jx = (hash16((int)(ex * 10), 3) & 1);
        stamp(WORRY, 3, iround(ex) - 2 + jx, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_SURPRISED) {
        /* Round wide surprised eyes (惊讶圆睁大眼) */
        static const char* const SURP[] = {".####.", "#oooo#", "#oooo#", ".####."};
        stamp(SURP, 4, iround(ex) - 2, iround(ey) - 1, C_CYAN_MID, C_CYAN_CORE);
        return;
    }
    if (style == EYES_DISGUSTED) {
        /* Deadpan / side-eye disgusted look (嫌弃死鱼眼/斜视) */
        static const char* const DISG[] = {"####", "#o..", "####"};
        stamp(DISG, 3, iround(ex) - 2, iround(ey) - 1, C_CYAN_DIM, C_CYAN_MID);
        return;
    }
    if (style == EYES_CLOSED || openness < 0.3f) {
        /* Peaceful sleeping / resting closed eyes (弧形闭目神态) */
        static const char* const SHUT[] = {"#..#", ".##."};
        stamp(SHUT, 2, iround(ex) - 2, iround(ey), C_CYAN_MID, C_CYAN_MID);
        return;
    }

    /* Normal & Wide: Glowing cyan matrix beads */
    int h = style == EYES_WIDE ? 5 : 4;
    int w = 4;
    for (int dy = -h / 2; dy <= h / 2; dy++) {
        for (int dx = -w / 2; dx <= w / 2; dx++) {
            if (abs(dx) == w / 2 && abs(dy) == h / 2)
                continue;
            uint8_t c = C_CYAN_MID;
            if (dx == 0 && dy == -1)
                c = C_CYAN_CORE; /* Specular glint */
            else if (abs(dx) == w / 2 || abs(dy) == h / 2)
                c = C_CYAN_DIM;
            px(cx + dx, cy + dy, c);
        }
    }
}

/* ---------------------------------------------------------------------------
 * Sparkles & Background FX
 * ------------------------------------------------------------------------- */

static void draw_sparkle(int x, int y, float twinkle, bool front) {
    uint8_t arm = front ? C_ACC : C_AURA2;
    uint8_t core = front ? C_WHITE : C_SPK;
    if (twinkle > 0.8f) {
        px(x, y, core);
        for (int k = 1; k <= 2; k++) {
            uint8_t c = k == 1 ? (front ? C_SPK : arm) : arm;
            px(x + k, y, c);
            px(x - k, y, c);
            px(x, y + k, c);
            px(x, y - k, c);
        }
    } else if (twinkle > 0.45f) {
        px(x, y, front ? C_SPK : arm);
        px(x + 1, y, arm);
        px(x - 1, y, arm);
        px(x, y + 1, arm);
        px(x, y - 1, arm);
    } else if (twinkle > 0.15f) {
        px(x, y, arm);
    }
}

static void draw_sparkles(const muse_pose_t* p, float cx, float cy, bool front, float speed,
                          int count) {
    for (int i = 0; i < count; i++) {
        float a = p->t * speed + i * TAU / count;
        float s = sinf(a);
        if ((s > 0) != front)
            continue;

        float rr = 25.0f + 2.0f * sinf(i * 1.9f + p->t * 0.7f);
        int x = iround(cx + cosf(a) * rr);
        int y = iround(cy - 2 + s * rr * 0.42f);
        float tw = 0.5f + 0.5f * sinf(p->t * 5.0f + i * 1.7f);
        draw_sparkle(x, y, tw, front);
    }
}

static void draw_thought_dots(float x, float y, float t) {
    int active = (int)(fracf(t * 1.6f) * 3.0f);
    for (int i = 0; i < 3; i++) {
        int bx = iround(x + i * 4);
        int by = iround(y - i * 3) - (i == active ? 1 : 0);
        uint8_t c = i == active ? C_GOLD_L : C_ACC;
        px(bx, by, c);
        px(bx + 1, by, c);
        px(bx, by + 1, c);
        px(bx + 1, by + 1, i == active ? C_G1 : C_G2);
    }
}

static void draw_hearts(float cx, float top, float t, float amount) {
    static const char* const HEART[] = {".#.#.", "#o###", "#####", ".###.", "..#.."};
    for (int i = 0; i < 2; i++) {
        float ph = fracf(t * 0.9f + i * 0.5f);
        if (ph > amount)
            continue;
        int hx = iround(cx + (i ? 13 : -18) + sinf(ph * TAU + i) * 2);
        int hy = iround(top - ph * 10);
        stamp(HEART, 5, hx, hy, C_HEART, C_WHITE);
    }
}

static void draw_alert(int x, int y) {
    static const char* const BANG[] = {".##.", ".##.", ".##.", ".##.", "....", ".##."};
    stamp(BANG, 6, x - 2, y, C_ACC, C_ACC);
}

static void draw_tears(float left_ex, float right_ex, float ey, float t) {
    for (int side = 0; side < 2; side++) {
        float ex = side ? right_ex : left_ex;
        float flow = fracf(t * 3.2f + side * 0.45f);
        int top = iround(ey) + 2;
        for (int dy = 0; dy < 8; dy++) {
            int y = top + dy;
            int x = iround(ex) + (side ? 1 : -1) * (dy / 3);
            if (y >= 0 && y < H && x >= 0 && x < W) {
                uint8_t c = (dy == (int)(flow * 8.0f)) ? C_WHITE : C_CYAN_CORE;
                px(x, y, c);
                if (dy >= 4 && (side ? x + 1 < W : x - 1 >= 0)) {
                    px(x + (side ? 1 : -1), y, C_CYAN_MID);
                }
            }
        }
        /* Splashing tear droplet */
        int splash_y = top + 8 + iround(sinf(t * 12.0f + side) * 1.0f);
        int splash_x = iround(ex) + (side ? 2 : -2);
        if (splash_y >= 0 && splash_y < H && splash_x >= 0 && splash_x < W) {
            px(splash_x, splash_y, C_CYAN_CORE);
        }
    }
}

static void draw_anger_symbol(int x, int y, float t) {
    float pulse = 0.5f + 0.5f * sinf(t * 8.0f);
    static const char* const ANGER[] = {"#.#.#", ".###.", "#.#.#", ".###.", "#.#.#"};
    stamp(ANGER, 5, x - 2, y - 2, C_KAPOK_D, pulse > 0.4f ? C_GOLD_L : C_KAPOK_L);
}

static void draw_sweat_drop(int x, int y, float t) {
    int drop_y = y + iround(fracf(t * 1.6f) * 4.0f);
    static const char* const SWEAT[] = {"..#..", ".###.", "#####", ".###."};
    stamp(SWEAT, 4, x - 2, drop_y, C_CYAN_CORE, C_WHITE);
}

/* Sound waves either side of the head */
static void draw_waves(float cx, float cy, float body_rx, float level, float t) {
    int n = 1 + (int)(clampf(level, 0, 1) * 3.2f);
    if (n > 3)
        n = 3;
    for (int k = 0; k < n; k++) {
        float r = body_rx + 5.0f + k * 3.0f;
        int span = 2 + k;
        float flick = 0.5f + 0.5f * sinf(t * 12.0f - k * 1.4f);
        for (int side = -1; side <= 1; side += 2) {
            for (int j = -span; j <= span; j++) {
                float xo = r - (float)(j * j) / (2.0f * r) * 3.0f;
                int x = iround(cx + side * xo);
                int y = iround(cy - 2 + j);
                if (k == 0 || bayer(x, y) < 0.35f + flick * 0.65f) {
                    px(x, y, k == 0 ? C_ACC : (k == 1 ? C_G1 : C_G2));
                }
            }
        }
    }
}

/* ---------------------------------------------------------------------------
 * Scaling & API Exports
 * ------------------------------------------------------------------------- */

#define MAP_MAX 512
static uint8_t s_map[MAP_MAX];
static int s_size;

void muse_pixel_set_size(int px) {
    s_size = px < MAP_MAX ? px : MAP_MAX;
    bool grid = s_size >= 3 * W;
    for (int i = 0; i < s_size; i++) {
        int cell = i * W / s_size;
        bool edge = grid && (i + 1) * W / s_size != cell;
        s_map[i] = (uint8_t)(cell | (edge ? 0x80 : 0));
    }
}

void muse_pixel_scale(uint16_t* dst, int stride_px, int x0, int x1, int y0, int y1) {
    int n = x1 - x0 + 1;
    const uint8_t* xmap = &s_map[x0];
    const uint16_t* prev = NULL;
    uint8_t prev_m = 0;
    for (int y = y0; y <= y1; y++, dst += stride_px) {
        uint8_t m = s_map[y];
        if (prev && m == prev_m) {
            memcpy(dst, prev, n * sizeof(uint16_t));
            continue;
        }
        const uint8_t* row = &s_fb[(m & 0x7f) * W];
        if (m & 0x80) {
            for (int i = 0; i < n; i++) {
                dst[i] = s_pal_dim[row[xmap[i] & 0x7f]];
            }
        } else {
            for (int i = 0; i < n; i++) {
                uint8_t xm = xmap[i];
                uint8_t c = row[xm & 0x7f];
                dst[i] = xm & 0x80 ? s_pal_dim[c] : s_pal[c];
            }
        }
        prev = dst;
        prev_m = m;
    }
}

void muse_pixel_render(const muse_pose_t* p) {
    static bool s_luts;
    if (!s_luts) {
        init_luts();
        s_luts = true;
    }
    float dt = s_eyes.last_t > 0 ? clampf(p->t - s_eyes.last_t, 0, 0.2f) : 0.04f;
    s_eyes.last_t = p->t;

    muse_mode_t mode = p->mode;
    muse_emotion_t emotion = p->emotion;

    /* 规则：只有在 SPEAKING 说话状态下才响应外部情感叠加；其他模式一律固定自身表情，不受 emotion
     * 干扰 */
    if (mode != MUSE_MODE_SPEAKING) {
        emotion = MUSE_EMOTION_NEUTRAL;
    } else if (emotion == MUSE_EMOTION_NEUTRAL && p->happy > 0.2f) {
        emotion = MUSE_EMOTION_HAPPY;
    }

    float fade = mode == MUSE_MODE_OFF ? clampf(1.0f - p->mode_t / 1.3f, 0, 1) : 1.0f;
    float happy = (emotion == MUSE_EMOTION_HAPPY) ? 1.0f : p->happy;
    float level = p->level;
    float t = p->t;

    if (emotion != MUSE_EMOTION_NEUTRAL) {
        update_palette(&EMOTION_SCHEMES[emotion], dt);
    } else {
        update_palette(&SCHEMES[mode], dt);
    }
    float blink = eyes_update(p, dt);

    memset(s_fb, C_BG, sizeof(s_fb));

    /* ---- Motion Dynamics ---- */
    float bob, breathe_rate = 2.0f, lean = 0, hop = 0;
    switch (mode) {
        case MUSE_MODE_LISTENING:
            bob = sinf(t * 2.6f) * 0.4f;
            lean = 2.4f; /* 侧着头专注倾听姿态 */
            break;
        case MUSE_MODE_THINKING:
            bob = sinf(t * 2.4f) * 0.8f;
            lean = sinf(t * 1.3f) * 1.2f;
            break;
        case MUSE_MODE_SPEAKING:
            bob = sinf(t * 5.2f) * 0.6f - level * 1.5f;
            break;
        case MUSE_MODE_ERROR:
            bob = 1.0f;
            lean = sinf(t * 18.0f) * (p->mode_t < 0.6f ? 1.0f : 0.0f);
            break;
        default:
            bob = sinf(t * 1.8f) * 1.0f;
            break;
    }

    /* Emotional body dynamics overlay */
    if (emotion == MUSE_EMOTION_HAPPY || happy > 0) {
        hop = fabsf(sinf(t * 9.0f)) * 3.2f * (emotion == MUSE_EMOTION_HAPPY ? 1.0f : happy);
    } else if (emotion == MUSE_EMOTION_SAD) {
        bob = -1.2f + sinf(t * 1.5f) * 0.4f; /* 难过低落叹气 */
    } else if (emotion == MUSE_EMOTION_SHY) {
        lean = sinf(t * 2.5f) * 1.5f; /* 害羞轻微扭身 */
    } else if (emotion == MUSE_EMOTION_CRY) {
        bob = fabsf(sinf(t * 8.5f)) * 1.8f; /* 委屈抽泣发颤 */
    } else if (emotion == MUSE_EMOTION_ANGRY) {
        lean = sinf(t * 26.0f) * 0.8f; /* 愤怒发抖 */
    } else if (emotion == MUSE_EMOTION_WORRY || emotion == MUSE_EMOTION_FEARFUL) {
        lean = sinf(t * (emotion == MUSE_EMOTION_FEARFUL ? 32.0f : 20.0f)) *
               0.6f; /* 恐惧/焦虑高频打颤 */
    } else if (emotion == MUSE_EMOTION_SURPRISED) {
        hop = 2.4f; /* 惊讶身体猛一耸 */
    } else if (emotion == MUSE_EMOTION_DISGUSTED) {
        lean = -1.6f; /* 嫌弃身体后缩侧倾 */
    }

    float boot = mode == MUSE_MODE_BOOT ? clampf(p->mode_t / 1.4f, 0, 1) : 1.0f;
    float pop = mode == MUSE_MODE_BOOT ? clampf(p->mode_t / 0.6f, 0, 1) : 1.0f;
    float squash = 1.0f - (1.0f - pop) * 0.35f + sinf(pop * 3.1416f) * 0.06f;

    float breathe = sinf(t * breathe_rate + 1.0f) * 0.03f;
    float head_scale = (mode == MUSE_MODE_THINKING) ? (1.28f + sinf(t * 2.4f) * 0.03f) : 1.0f;
    avatar_t j;
    j.a = 15.5f * (1 + breathe) * (2.0f - squash) + level * 0.7f;
    if (emotion == MUSE_EMOTION_ANGRY) {
        j.a *= 1.05f; /* 生气气鼓鼓微微胀大 */
    }
    j.b = 22.0f * (1 - breathe) * squash;
    j.cx = 32.0f + lean;
    j.cy = 56.5f - j.b + bob * 0.5f - hop;
    j.head_scale = head_scale;
    j.fa = j.a * 0.66f * head_scale;
    j.fb = 7.4f * squash * (mode == MUSE_MODE_THINKING ? 1.18f : 1.0f);
    j.fx = j.cx + (mode == MUSE_MODE_LISTENING ? 2.4f : lean * 0.3f);
    j.fy = j.cy - j.b * 0.28f + bob * 0.3f;

    /* ---- Aura & Telemetry ---- */
    float aura_r = 29.0f + level * 4.0f + sinf(t * 1.5f) * 1.0f;
    float aura_s = (0.75f * boot + level * 0.4f) * fade;
    draw_aura(j.cx, j.cy - 3, aura_r, aura_s);

    if (mode == MUSE_MODE_LISTENING) {
        draw_rings(j.cx, j.fy + 2, t, level, 0.9f);
    } else if (mode == MUSE_MODE_SPEAKING) {
        draw_rings(j.cx, j.fy + 2, t, level, 0.6f);
    }
    draw_shadow(j.cx, 58.5f, 13.0f - hop * 0.8f);

    float spk_speed = mode == MUSE_MODE_THINKING    ? 2.8f
                      : mode == MUSE_MODE_LISTENING ? 1.2f
                      : mode == MUSE_MODE_SPEAKING  ? 1.5f
                                                    : 0.6f;
    int spk_count = mode == MUSE_MODE_BOOT ? (int)(boot * 6) : (int)(6 * fade);
    draw_sparkles(p, j.cx, j.cy, false, spk_speed, spk_count);

    /* ---- Floating Paws & Feet ---- */
    float base = j.cy + j.b;
    limb_t feet[2];
    float step = mode == MUSE_MODE_SPEAKING ? sinf(t * 5.0f) * 0.6f : 0.0f;
    feet[0] = (limb_t){j.cx - 7.0f, base - 0.5f + (happy > 0 ? hop * 0.3f : step), -0.15f};
    feet[1] = (limb_t){j.cx + 7.0f, base - 0.5f + (happy > 0 ? hop * 0.3f : -step), 0.15f};

    limb_t arms[2];
    float adx = j.a * 0.96f + 0.8f;
    float ay = j.cy + 10.5f; /* 位于身体中间高度的左右两侧 */

    switch (mode) {
        case MUSE_MODE_LISTENING:
            /* 专注倾听：双手置于身体中间两侧，微微向内收拢 */
            arms[0] = (limb_t){j.cx - adx + 0.8f, ay, -0.10f};
            arms[1] = (limb_t){j.cx + adx - 0.8f, ay, 0.10f};
            break;
        case MUSE_MODE_THINKING:
            /* 认真思考：左手在身体中侧自然放置，右手微抬至胸腹上方托思 */
            arms[0] = (limb_t){j.cx - adx, ay, -0.15f};
            arms[1] = (limb_t){j.cx + adx - 2.5f, ay - 3.2f, -0.65f};
            break;
        case MUSE_MODE_OFF: {
            float w = sinf(t * 12.0f) * 0.25f * fade;
            arms[0] = (limb_t){j.cx - adx, ay, -0.15f};
            arms[1] = (limb_t){j.cx + adx + 0.5f, ay - 3.0f, -0.80f - w};
            break;
        }
        case MUSE_MODE_SPEAKING: {
            if (emotion == MUSE_EMOTION_NEUTRAL) {
                /* 纯中性说话播报：双手明显高高举起并向两侧大方摊开，手掌朝上展开，随语调欢快跳跃 */
                float gesture = sinf(t * 6.5f) * 0.8f + level * 1.2f;
                float spk_ay = j.cy + 1.8f - gesture * 0.8f;
                float spk_adx = adx + 2.6f + level * 1.0f;
                float rot = 2.42f + sinf(t * 6.5f) * 0.15f + level * 0.18f;
                arms[0] = (limb_t){j.cx - spk_adx, spk_ay, rot};
                arms[1] = (limb_t){j.cx + spk_adx, spk_ay, -rot};
                break;
            }
            /* 有特定情绪时，进入 default 处理各情绪专属姿态（如害羞捂脸、抹泪、叉腰等） */
            goto handle_emotional_arms;
        }
        default: {
        handle_emotional_arms:;
            float sway = sinf(t * 1.8f + 0.6f) * 0.08f;
            if (emotion == MUSE_EMOTION_HAPPY || happy > 0) {
                float wig = sinf(t * 14.0f) * 0.25f;
                arms[0] = (limb_t){j.cx - adx - 0.6f, ay - 2.5f, 0.45f + wig};
                arms[1] = (limb_t){j.cx + adx + 0.6f, ay - 2.5f, -0.45f - wig};
            } else if (emotion == MUSE_EMOTION_SAD) {
                /* 难过：双臂无力下垂收于腰前 */
                arms[0] = (limb_t){j.cx - adx + 1.2f, ay + 1.5f, 0.05f};
                arms[1] = (limb_t){j.cx + adx - 1.2f, ay + 1.5f, -0.05f};
            } else if (emotion == MUSE_EMOTION_SHY) {
                /* 害羞：双手微抬在脸颊两侧遮面 */
                arms[0] = (limb_t){j.cx - adx + 3.5f, ay - 6.2f, 0.85f};
                arms[1] = (limb_t){j.cx + adx - 3.5f, ay - 6.2f, -0.85f};
            } else if (emotion == MUSE_EMOTION_CRY) {
                /* 哭泣：双手在眼角边抹眼泪抽泣 */
                float sob_rub = sinf(t * 9.0f) * 0.25f;
                arms[0] = (limb_t){j.cx - adx + 2.8f, ay - 8.2f + sob_rub, 0.95f};
                arms[1] = (limb_t){j.cx + adx - 2.8f, ay - 8.2f - sob_rub, -0.95f};
            } else if (emotion == MUSE_EMOTION_ANGRY) {
                /* 生气：双手叉腰气势汹汹 */
                arms[0] = (limb_t){j.cx - adx - 1.8f, ay - 1.2f, -0.80f};
                arms[1] = (limb_t){j.cx + adx + 1.8f, ay - 1.2f, 0.80f};
            } else if (emotion == MUSE_EMOTION_WORRY || emotion == MUSE_EMOTION_FEARFUL) {
                /* 担忧/恐惧：双手紧收在胸口前发抖 */
                float wring = sinf(t * 14.0f) * 0.8f;
                arms[0] = (limb_t){j.cx - 3.8f + wring, ay - 3.2f, -0.35f};
                arms[1] = (limb_t){j.cx + 3.8f - wring, ay - 3.2f, 0.35f};
            } else if (emotion == MUSE_EMOTION_SURPRISED) {
                /* 惊讶：双臂高高举起张开 */
                arms[0] = (limb_t){j.cx - adx - 2.5f, ay - 5.0f, 1.2f};
                arms[1] = (limb_t){j.cx + adx + 2.5f, ay - 5.0f, -1.2f};
            } else if (emotion == MUSE_EMOTION_DISGUSTED) {
                /* 嫌弃：单手抬起推拒挡在身前 */
                arms[0] = (limb_t){j.cx - adx, ay, -0.15f};
                arms[1] = (limb_t){j.cx + adx - 2.0f, ay - 2.0f, -0.55f};
            } else {
                arms[0] = (limb_t){j.cx - adx, ay, -0.15f + sway};
                arms[1] = (limb_t){j.cx + adx, ay, 0.15f - sway};
            }
            break;
        }
    }

    draw_avatar(&j, arms, feet, t, level, p->mode_t, mode, emotion);

    /* ---- Face & AI Eyes ---- */
    float eye_y = j.fy - 0.5f;
    float eye_dx = j.fa * 0.48f;
    eye_style_t style = EYES_NORMAL;
    float open = 1.0f - blink;
    mouth_t mouth = MOUTH_SMILE;
    float mouth_open = 0;

    switch (mode) {
        case MUSE_MODE_IDLE:
            style = EYES_CLOSED;
            open = 0.0f;
            break;
        case MUSE_MODE_BOOT:
            open = p->mode_t < 0.9f ? 0.0f : clampf((p->mode_t - 0.9f) / 0.3f, 0, 1);
            if (open < 0.3f)
                style = EYES_CLOSED;
            break;
        case MUSE_MODE_LISTENING:
            style = EYES_SQUINT; /* 眯着眼睛，在认真听着 */
            mouth = MOUTH_SMILE; /* 乖巧专注微弯嘴角 */
            break;
        case MUSE_MODE_THINKING:
            style = EYES_THINKING; /* 眼睛半眯着的状态，代表在认真思考 */
            mouth = MOUTH_HMM;     /* 抿嘴思索 */
            break;
        case MUSE_MODE_SPEAKING:
            mouth = MOUTH_TALK;
            break;
        case MUSE_MODE_ERROR:
            style = EYES_X;
            mouth = MOUTH_FLAT;
            break;
        case MUSE_MODE_OFF:
            open = clampf((1.0f - p->mode_t / 1.0f) * 1.5f, 0, 1);
            mouth = MOUTH_SMILE;
            if (open < 0.3f)
                style = EYES_CLOSED;
            break;
        default:
            break;
    }

    /* 说话与情绪下的动态音节开合演算 (Speech Syllable Modulation) */
    bool is_speaking_state = (mode == MUSE_MODE_SPEAKING) || (emotion != MUSE_EMOTION_NEUTRAL);
    if (is_speaking_state) {
        /* 多频叠加模拟自然说话停顿与音节开合：主频 ~3.5Hz，伴随自然断句起伏 */
        float speech_cadence =
            0.52f * sinf(t * 13.5f) + 0.32f * sinf(t * 6.8f + 1.2f) + 0.16f * sinf(t * 22.0f);
        float speech_wave = clampf(speech_cadence, 0.0f, 1.0f);
        if (level > 0.05f) {
            mouth_open = clampf(level * 1.4f + speech_wave * 0.25f, 0.0f, 1.0f);
        } else {
            mouth_open = speech_wave;
        }
    }

    /* Emotional expression dispatch: 各情绪状态均属于说话中，采用该情绪专属的动态开合口型 */
    if (emotion != MUSE_EMOTION_NEUTRAL) {
        switch (emotion) {
            case MUSE_EMOTION_HAPPY:
                style = EYES_HAPPY;
                mouth = MOUTH_GRIN;
                break;
            case MUSE_EMOTION_SAD:
                style = EYES_SAD;
                mouth = MOUTH_SAD;
                break;
            case MUSE_EMOTION_SHY:
                style = EYES_SHY;
                mouth = MOUTH_SHY;
                break;
            case MUSE_EMOTION_CRY:
                style = EYES_CRY;
                mouth = MOUTH_CRY;
                break;
            case MUSE_EMOTION_ANGRY:
                style = EYES_ANGRY;
                mouth = MOUTH_ANGRY;
                break;
            case MUSE_EMOTION_WORRY:
                style = EYES_WORRY;
                mouth = MOUTH_WORRY;
                break;
            case MUSE_EMOTION_FEARFUL:
                style = EYES_WORRY;
                mouth = MOUTH_WORRY;
                break;
            case MUSE_EMOTION_DISGUSTED:
                style = EYES_DISGUSTED;
                mouth = MOUTH_DISGUSTED;
                break;
            case MUSE_EMOTION_SURPRISED:
                style = EYES_SURPRISED;
                mouth = MOUTH_O;
                break;
            default:
                break;
        }
    }

    float tilt_eye = (mode == MUSE_MODE_LISTENING) ? 1.4f : 0.0f;
    draw_eye(j.fx - eye_dx, eye_y - tilt_eye, open, style, s_eyes.gx, s_eyes.gy);
    draw_eye(j.fx + eye_dx, eye_y + tilt_eye, open, style, s_eyes.gx, s_eyes.gy);

    /* 醒狮祥云卷曲红金眉骨 (Sculptural Curled Lion Cloud Brows) */
    int bl = iround(j.fx - eye_dx), br = iround(j.fx + eye_dx);
    int by = iround(eye_y) - 3;
    int brow_l_tilt = (mode == MUSE_MODE_THINKING) ? 1 : 0;
    int brow_r_tilt = (mode == MUSE_MODE_THINKING) ? 1 : 0;
    int tilt_b = (mode == MUSE_MODE_LISTENING) ? 2 : 0;

    if (emotion == MUSE_EMOTION_SAD) {
        brow_l_tilt = -1;
        brow_r_tilt = -1;
    } else if (emotion == MUSE_EMOTION_CRY) {
        brow_l_tilt = -2;
        brow_r_tilt = -2;
    } else if (emotion == MUSE_EMOTION_ANGRY) {
        brow_l_tilt = 2;
        brow_r_tilt = 2;
    } else if (emotion == MUSE_EMOTION_WORRY || emotion == MUSE_EMOTION_FEARFUL) {
        brow_l_tilt = 2;
        brow_r_tilt = -1;
    } else if (emotion == MUSE_EMOTION_SURPRISED) {
        brow_l_tilt = 3;
        brow_r_tilt = 3;
    } else if (emotion == MUSE_EMOTION_DISGUSTED) {
        brow_l_tilt = -1;
        brow_r_tilt = 1;
    }

    /* 左眉 (祥云卷纹) - 随侧头略高 */
    px(bl - 3, by - 1 + brow_l_tilt - tilt_b, C_GOLD_L); /* 太阳穴处的金色祥云外卷 */
    px(bl - 3, by + brow_l_tilt - tilt_b, C_GOLD_D);
    px(bl - 2, by - 1 - tilt_b, C_KAPOK_M);
    px(bl - 1, by - 1 - tilt_b, C_KAPOK_L);
    px(bl, by - 1 - tilt_b, C_KAPOK_M);
    px(bl + 1, by - tilt_b, C_GOLD_L);      /* 内眉金尖 */
    px(bl - 1, by - 2 - tilt_b, C_KAPOK_D); /* 眉骨立体阴影 */
    px(bl, by - 2 - tilt_b, C_GOLD_D);

    /* 右眉 (对称镜像卷云) - 随侧头略低 */
    px(br + 3, by - 1 - brow_r_tilt + tilt_b, C_GOLD_L);
    px(br + 3, by - brow_r_tilt + tilt_b, C_GOLD_D);
    px(br + 2, by - 1 + tilt_b, C_KAPOK_M);
    px(br + 1, by - 1 + tilt_b, C_KAPOK_L);
    px(br, by - 1 + tilt_b, C_KAPOK_M);
    px(br - 1, by + tilt_b, C_GOLD_L);
    px(br + 1, by - 2 + tilt_b, C_KAPOK_D);
    px(br, by - 2 + tilt_b, C_GOLD_D);

    /* 醒狮圆浑阔鼻与狮吻 (Lion Nose & Snout) */
    int nose_x = iround(j.fx);
    int nose_y = iround(eye_y) + 1;
    px(nose_x, nose_y - 1, C_BH);      /* 鼻梁高光 */
    px(nose_x, nose_y, C_KAPOK_M);     /* 饱满圆鼻头 */
    px(nose_x - 1, nose_y, C_GOLD_L);  /* 左侧金鼻翼/绒球 */
    px(nose_x + 1, nose_y, C_GOLD_L);  /* 右侧金鼻翼/绒球 */
    px(nose_x, nose_y + 1, C_KAPOK_D); /* 狮唇上方分界 */

    /* 狮腮两颊彩霞纹与阔口 (Lion Muzzle & Wide Mouth) */
    float blush = 0.55f + (emotion == MUSE_EMOTION_HAPPY ? 0.45f : 0.0f) +
                  (emotion == MUSE_EMOTION_SHY ? 0.65f : 0.0f) +
                  (mode == MUSE_MODE_SPEAKING ? 0.15f : 0.0f);
    draw_blush(iround(j.fx - j.fa * 0.70f), iround(eye_y + 2), blush);
    draw_blush(iround(j.fx + j.fa * 0.70f), iround(eye_y + 2), blush);

    draw_mouth(iround(j.fx), iround(eye_y + 3), mouth, mouth_open);

    /* Foreground particles */
    draw_sparkles(p, j.cx, j.cy, true, spk_speed, spk_count);

    float top = j.cy - j.b;
    if (mode == MUSE_MODE_LISTENING || mode == MUSE_MODE_SPEAKING) {
        draw_waves(j.cx, j.fy + 2, j.a, level, t);
    }
    if (mode == MUSE_MODE_THINKING) {
        draw_thought_dots(j.cx + 14, top + 2, t);
    }
    if (emotion == MUSE_EMOTION_HAPPY || happy > 0) {
        draw_hearts(j.cx, top + 1, t, 0.8f);
    }
    if (emotion == MUSE_EMOTION_CRY) {
        draw_tears(j.fx - eye_dx, j.fx + eye_dx, eye_y, t);
    }
    if (emotion == MUSE_EMOTION_ANGRY) {
        draw_anger_symbol(iround(j.fx + 12), iround(top + 4), t);
    }
    if (emotion == MUSE_EMOTION_WORRY || emotion == MUSE_EMOTION_FEARFUL) {
        draw_sweat_drop(iround(j.fx + 11), iround(eye_y - 3), t);
    }
    if (mode == MUSE_MODE_ERROR) {
        draw_alert(iround(j.cx + 18), iround(top - 1));
    }
}
