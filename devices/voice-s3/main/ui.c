/* The screen: the call's state, big, a line under it, and the whole screen a button (a tap starts or ends the call). */
#include "bsp/esp-bsp.h"
#include "lvgl.h"
#include "orbit.h"

static lv_obj_t *s_big, *s_small, *s_ring;

static void on_tap(lv_event_t *e) { call_toggle(); }

void ui_init(void)
{
    bsp_display_start();
    bsp_display_brightness_set(60);
    bsp_display_lock(0);
    lv_obj_t *scr = lv_screen_active();
    lv_obj_set_style_bg_color(scr, lv_color_black(), 0);
    lv_obj_set_clickable(scr, true);
    lv_obj_add_event_cb(scr, on_tap, LV_EVENT_CLICKED, NULL);
    s_ring = lv_obj_create(scr);
    lv_obj_set_size(s_ring, 220, 220);
    lv_obj_center(s_ring);
    lv_obj_set_style_radius(s_ring, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_opa(s_ring, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(s_ring, 6, 0);
    lv_obj_set_style_border_color(s_ring, lv_color_hex(0x444444), 0);
    lv_obj_set_clickable(s_ring, false);
    s_big = lv_label_create(scr);
    lv_obj_set_style_text_color(s_big, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_big, &lv_font_montserrat_28, 0);
    lv_obj_align(s_big, LV_ALIGN_CENTER, 0, -8);
    s_small = lv_label_create(scr);
    lv_obj_set_style_text_color(s_small, lv_color_hex(0x9a9a9a), 0);
    lv_obj_set_style_text_font(s_small, &lv_font_montserrat_20, 0);
    lv_obj_set_width(s_small, 300);
    lv_obj_set_style_text_align(s_small, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(s_small, LV_ALIGN_CENTER, 0, 150);
    bsp_display_unlock();
}

void ui_status(const char *big, const char *small)
{
    if (!s_big || !bsp_display_lock(100)) return;
    lv_label_set_text(s_big, big);
    lv_obj_align(s_big, LV_ALIGN_CENTER, 0, -8);
    if (small) lv_label_set_text(s_small, small);
    call_state_t st = call_state();
    lv_obj_set_style_border_color(s_ring, lv_color_hex(st == CALL_LIVE ? 0x2ecc71 : st == CALL_IDLE ? 0x444444 : 0xf1c40f), 0);
    bsp_display_unlock();
}
