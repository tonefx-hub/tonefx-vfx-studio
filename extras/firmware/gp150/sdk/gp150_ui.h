/* GP-150 screen SDK (app V1.1.1): write a screen of the pedal's own interface in C.
 *
 * The interface is LVGL v8.3 (code in SDRAM) driven by a screen manager in the app (ITCM). A screen is
 * three functions, registered by id (docs/telas.md):
 *
 *     void init(void *ctx, unsigned param);   entering: build the LVGL objects, register the events
 *     int  leave(void *ctx);                  leaving: delete them (return 0)
 *     int  tick(void *ctx);                   every 1000/hz ms while shown (ui_tick_hz), return 0
 *
 * ctx is the screen manager's work area (0x800 bytes, cleared on every screen change). A screen keeps
 * its state there: the code runs from the flash (XIP) and has no RAM of its own, so static variables
 * are refused by the build. Use SCREEN_STATE(type, ctx).
 *
 * Events: ui_set_events(table, n) in init. Each entry is (code, handler); a handler gets (ctx, msg)
 * and returns 0 when it took the event. Keys the table does not list are dropped.
 *
 * Build and install: python -m core screen-build FW.bin screen.c OUT.bin --id 0x0a
 * Every address below is V1.1.1's; the build refuses another version.
 */
#ifndef GP150_UI_H
#define GP150_UI_H

#include <stdint.h>

typedef struct lv_obj_t lv_obj_t;
typedef struct lv_font_t lv_font_t;

#define GP_FN(addr, ret, args) ((ret(*) args)(addr))

/* ---- LVGL v8.3 (SDRAM) ---------------------------------------------------------------------- */
#define lv_disp_get_scr_act  GP_FN(0x8001fb0d, lv_obj_t *, (void *disp))       /* NULL = default */
#define lv_obj_create        GP_FN(0x8002a09d, lv_obj_t *, (lv_obj_t *parent))
#define lv_obj_del           GP_FN(0x8002a0b5, void, (lv_obj_t *obj))
#define lv_obj_get_child     GP_FN(0x8002aaab, lv_obj_t *, (lv_obj_t *obj, int32_t idx))
#define lv_obj_remove_style  GP_FN(0x8002d279, void, (lv_obj_t *obj, void *style, uint32_t selector))
#define lv_obj_set_pos       GP_FN(0x8002d9d3, void, (lv_obj_t *obj, int x, int y))
#define lv_obj_set_size      GP_FN(0x8002da99, void, (lv_obj_t *obj, int w, int h))
#define lv_obj_align         GP_FN(0x80029671, void, (lv_obj_t *obj, int align, int x, int y))
/* lv_obj_set_local_style_prop: every lv_obj_set_style_* is this with a property id */
#define lv_obj_set_style     GP_FN(0x8002d9ab, void, (lv_obj_t *obj, uint32_t prop, uint32_t value, uint32_t selector))
#define lv_label_create      GP_FN(0x80027cf5, lv_obj_t *, (lv_obj_t *parent))
#define lv_label_set_text_fmt GP_FN(0x800289bf, void, (lv_obj_t *obj, const char *fmt, ...))   /* fmt never NULL */
#define lv_img_create        GP_FN(0x80026dc5, lv_obj_t *, (lv_obj_t *parent))
#define lv_img_set_src       GP_FN(0x80027919, void, (lv_obj_t *obj, const void *src))      /* an lv_img_dsc_t */
#define lv_obj_remove_style_all(o) lv_obj_remove_style((o), 0, 0xfffff)

/* style property ids (LVGL v8.3, checked against the setters at 0x8002dd56..0x8002defa) */
enum {
    LV_PROP_WIDTH = 1, LV_PROP_HEIGHT = 4, LV_PROP_X = 7, LV_PROP_Y = 8, LV_PROP_ALIGN = 9,
    LV_PROP_PAD_TOP = 0x10, LV_PROP_PAD_BOTTOM = 0x11, LV_PROP_PAD_LEFT = 0x12, LV_PROP_PAD_RIGHT = 0x13,
    LV_PROP_BG_COLOR = 0x20, LV_PROP_BG_OPA = 0x21,
    LV_PROP_BORDER_COLOR = 0x30, LV_PROP_BORDER_OPA = 0x31, LV_PROP_BORDER_WIDTH = 0x32,
    LV_PROP_TEXT_COLOR = 0x55, LV_PROP_TEXT_OPA = 0x56, LV_PROP_TEXT_FONT = 0x57, LV_PROP_TEXT_ALIGN = 0x5b,
    LV_PROP_RADIUS = 0x0b,       /* wrapper 0x8002de8e (the 0x60 listed before was not checked: it is the opacity) */
};
enum { LV_ALIGN_TOP_LEFT = 1, LV_ALIGN_TOP_MID = 2, LV_ALIGN_BOTTOM_MID = 5, LV_ALIGN_CENTER = 9 };
enum { LV_TEXT_ALIGN_LEFT = 1, LV_TEXT_ALIGN_CENTER = 2, LV_TEXT_ALIGN_RIGHT = 3 };
#define LV_SIZE_CONTENT 0x27d1     /* LV_COORD_SET_SPEC(2001): the label class's default (0x8025a1a8) */
#define LV_RGB565(r, g, b) ((uint32_t)((((r) >> 3) << 11) | (((g) >> 2) << 5) | ((b) >> 3)))

/* the firmware's own icons (lv_img_dsc_t, RGB565 + alpha), found by scanning the SDRAM image for descriptors */
#define IMG_CHIP ((const void *)0x8007e150)      /* 24x24: the DSP chip of the headers */
#define IMG_CARD ((const void *)0x80084bb8)      /* 32x32: a memory card */

/* the firmware's fonts (lv_font_t; FINDINGS §32 lists their descriptors, font = descriptor ref - 0x10) */
#define FONT_14 ((const lv_font_t *)0x80035428)
#define FONT_18 ((const lv_font_t *)0x800361e8)
#define FONT_21 ((const lv_font_t *)0x80049628)
#define FONT_29 ((const lv_font_t *)0x80037f88)
#define FONT_38 ((const lv_font_t *)0x8003ae38)
#define FONT_63 ((const lv_font_t *)0x80059740)      /* 74 glyphs: the home screen's preset number */

/* ---- screen manager (ITCM) ------------------------------------------------------------------- */
typedef struct {
    uint8_t type;          /* 2 key, 3 encoder, 4 analog knob, 0x10 MIDI CC */
    uint8_t key;           /* key bit (8 = foot A, 9 = foot B, 0x88 = both), encoder 0..3 */
    uint16_t ev;           /* key: 1 down, 2 held, 3 up after a short press, 4 long (1.5 s), 5 very long (2.5 s), 6 up after long */
    int32_t value;         /* encoder: signed steps */
} ui_msg_t;
typedef int (*ui_handler_t)(void *ctx, const ui_msg_t *msg);
typedef struct { uint32_t code; ui_handler_t fn; } ui_event_t;
#define UI_KEY(key, ev) ((uint32_t)(2 | (key) << 8 | (ev) << 16))
#define UI_ENC(i)       ((uint32_t)(3 | (i) << 8))

#define ui_set_events  GP_FN(0x2a715, void, (const ui_event_t *table, uint32_t n))   /* n <= 128, copied */
#define ui_go_to       GP_FN(0x2a905, void, (uint32_t id, uint32_t param))   /* leave() of this one, then init() of id */
#define ui_go_back     GP_FN(0x29a31, void, (uint32_t param))                 /* to the previous screen */
#define ui_tick_hz     GP_FN(0x29bb9, void, (int hz))                         /* tick() period = 1000 / hz ms */
#define ui_screen_id   GP_FN(0x2a7a9, uint32_t, (void))
#define lv_tick_ms()   (*(volatile uint32_t *)0x20258fe8)

enum { SCREEN_SPLASH = 0x00, SCREEN_HOME = 0x01, SCREEN_SETTINGS = 0x06, SCREEN_TUNER = 0x0a };

/* what the build reads: put exactly one SCREEN(init, leave, tick) in the source */
typedef struct { uint32_t magic; void (*init)(void *, unsigned); int (*leave)(void *); int (*tick)(void *); } gp_screen_t;
#define SCREEN(i, l, t) \
    __attribute__((section(".screen"), used)) const gp_screen_t gp_screen = {0x4e524353, (i), (l), (t)}

/* state in the manager's work area; 0x100 leaves the first bytes alone (the factory screens start at 0x28) */
#define SCREEN_STATE(type, ctx) ((type *)((uint8_t *)(ctx) + 0x100))

#endif
