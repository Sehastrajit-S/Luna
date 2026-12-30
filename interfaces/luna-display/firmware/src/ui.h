#pragma once
#include <lvgl.h>
#include <stdint.h>
// Hardware-independent UI, so the same code also renders on a computer for previews.
enum { PAGE_TASKS, PAGE_HOME, PAGE_WORK, PAGE_LUNA, PAGE_AWAY, PAGE_CARD, CARDS = 3, PAGES = PAGE_CARD + CARDS };
// The layout says which pages show, in what order, and how they look. It comes from the phone; `save` keeps it for the next start.
void ui_init(void (*send)(const char *json), void (*save)(const char *layout) = nullptr, const char *layout = "");
int ui_brightness();                // percent
bool ui_handle(const char *json);  // one message from the phone
void ui_set_connected(bool on);
void ui_set_passkey(uint32_t key);  // 0 hides the pairing screen
void ui_show(int page, bool animate = true);  // does nothing for a page that's switched off
void ui_touch(lv_indev_t *in, bool down, int x, int y);  // every touch reading: turns pages
bool ui_dim();                      // true while asleep: turn the backlight down
