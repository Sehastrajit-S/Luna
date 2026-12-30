#include "ui.h"
#include <ArduinoJson.h>
#include <lvgl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#include <vector>

#define C(hex) lv_color_hex(hex)
static const uint32_t BG = 0x000000, CARD = 0x1A1A1A, PRESSED = 0x3A3A3A, TXT = 0xF4F3EF, MUTED = 0x9A9995, UNLIT = 0x161616,
                      GOOD = 0x68E389, WARN = 0xFB923C, BAD = 0xF87171;
static uint32_t ACCENT = 0xC4B5FD;   // the phone can change it
static const lv_font_t *const F12 = &lv_font_montserrat_12, *const F14 = &lv_font_montserrat_14, *const F16 = &lv_font_montserrat_16,
                       *const F20 = &lv_font_montserrat_20, *const F28 = &lv_font_montserrat_28, *const F48 = &lv_font_montserrat_48;
static const int W = 320, H = 240, FOOT = 18;  // the page dots sit in the bottom FOOT pixels
static const uint32_t STALE_MS = 120000, HOME_AFTER_MS = 90000;

static void (*sendFn)(const char *);
static void (*saveFn)(const char *);

// ── Layout, set from the phone ──
static const char *const PAGE_ID[] = {"tasks", "home", "work", "luna", "away"};
static int order[PAGES] = {PAGE_TASKS, PAGE_HOME, PAGE_WORK, PAGE_LUNA, PAGE_AWAY}, shownPages = 5;   // left to right
static std::string cardId[CARDS], layoutText;       // which plugin fills each card page
static std::string homeFirst = "focus,job,event,tasks";   // what Home's card prefers, in order
static int brightness = 100;
static bool plainClock = false;
struct CardRow { std::string s, v; int p; };
static std::string cardTitle[CARDS];
static std::vector<CardRow> cardRows[CARDS];
static lv_obj_t *cardBox[CARDS];
static lv_obj_t *tiles, *page[PAGES], *dots[PAGES], *status;
static lv_obj_t *clockBox, *ampm, *topLeft, *topRight, *nowCard, *nowIcon, *nowTitle, *nowSub, *nowBar;
static lv_obj_t *taskList, *taskCount, *lunaBox, *lunaEmpty, *bubbleText, *replyL;
static lv_obj_t *awayIdle, *awayOn, *awayNote, *awayTitle, *awayTime, *awayBackL;
static lv_obj_t *alertBox, *alertIcon, *alertTitle, *alertBody, *alertYes, *alertYesL, *alertNo, *alertNoL;
static lv_obj_t *pair, *pairCode;
static bool online = false, gotData = false, h24 = false;
static uint32_t noticeAt = 0, lastData = 0, clockAt = 0, awayAt = 0;
static long clockBase = -1, armed = -1, awayBase = 0;
static int question = -1, taskTotal = 0, mail = 0, jobPct = -1;
static std::string notice, taskSig, awayMode, nextEvent, jobName, alertId;
static char digits[6] = "--:--", timerDigits[6] = "0:00";
static lv_obj_t *workIdle, *workOn, *workMins, *workTitle, *timerBox, *timerBar;
static std::string focusKind;
static long focusLeft = 0, focusOf = 0;
static uint32_t focusAt = 0;
static int jobCard = 0;
static bool focusEnded = false;

// ── Building blocks ──

static lv_obj_t *box(lv_obj_t *p, int x, int y, int w, int h, uint32_t color, int radius) {
  lv_obj_t *o = lv_obj_create(p);
  lv_obj_remove_style_all(o);
  lv_obj_set_pos(o, x, y);
  lv_obj_set_size(o, w, h);
  lv_obj_set_style_bg_color(o, C(color), 0);
  lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
  lv_obj_set_style_radius(o, radius, 0);
  lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
  return o;
}

static lv_obj_t *label(lv_obj_t *p, const lv_font_t *f, uint32_t color, const char *s) {
  lv_obj_t *l = lv_label_create(p);
  lv_obj_set_style_text_font(l, f, 0);
  lv_obj_set_style_text_color(l, C(color), 0);
  lv_label_set_text(l, s);
  return l;
}

static void oneLine(lv_obj_t *l, int w) {
  lv_obj_set_width(l, w);
  lv_obj_set_height(l, lv_font_get_line_height(lv_obj_get_style_text_font(l, LV_PART_MAIN)));
  lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
}

static void show(lv_obj_t *o, bool on) { on ? lv_obj_remove_flag(o, LV_OBJ_FLAG_HIDDEN) : lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN); }

static lv_obj_t *button(lv_obj_t *p, int x, int y, int w, int h, uint32_t color, lv_event_cb_t cb, void *data) {
  lv_obj_t *b = box(p, x, y, w, h, color, 14);
  lv_obj_set_style_bg_color(b, color == ACCENT ? lv_color_darken(C(color), 50) : C(PRESSED), LV_STATE_PRESSED);
  lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, data);
  return b;
}

static void moon(lv_obj_t *p, int size, uint32_t behind, lv_align_t align, int dx, int dy) {
  lv_obj_t *m = box(p, 0, 0, size + 2, size + 2, behind, 0);
  lv_obj_set_style_bg_opa(m, LV_OPA_TRANSP, 0);
  lv_obj_align(m, align, dx, dy);
  lv_obj_t *disc = box(m, 0, 2, size, size, ACCENT, LV_RADIUS_CIRCLE);
  lv_obj_t *cut = box(m, size * 3 / 10, 2 - size / 8, size * 9 / 10, size * 9 / 10, behind, LV_RADIUS_CIRCLE);
  for (lv_obj_t *o : {m, disc, cut}) lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
}

static void column(lv_obj_t *o, int gap) {
  lv_obj_set_flex_flow(o, LV_FLEX_FLOW_COLUMN);
  lv_obj_set_style_pad_row(o, gap, 0);
  lv_obj_set_style_pad_bottom(o, FOOT + 6, 0);
  lv_obj_add_flag(o, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_scroll_dir(o, LV_DIR_VER);
  lv_obj_set_style_width(o, 3, LV_PART_SCROLLBAR);
  lv_obj_set_style_bg_color(o, C(0x5A5A5A), LV_PART_SCROLLBAR);
  lv_obj_set_style_bg_opa(o, LV_OPA_COVER, LV_PART_SCROLLBAR);
}

// ── Status and pages ──

static void refreshStatus() {
  static std::string shown;
  if (notice != shown) { shown = notice; noticeAt = lv_tick_get(); }
  else if (!notice.empty() && lv_tick_elaps(noticeAt) > 25000) { notice.clear(); shown.clear(); }  // no answer came
  bool stale = gotData && lv_tick_elaps(lastData) > STALE_MS;
  const char *s = !online ? "Open the iPhone app" : !notice.empty() ? notice.c_str() : stale ? "Out of date" : !gotData ? "Waiting for data" : "";
  lv_label_set_text(status, s);
  lv_obj_set_style_text_color(status, C(!online ? BAD : (stale || !notice.empty()) ? WARN : MUTED), 0);
  show(status, *s != 0);   // nothing to say, nothing on screen
  for (int i = 0; i < PAGES; i++) show(dots[i], *s == 0 && i < shownPages);
}

static int place(int p);

static int currentPage() {
  lv_obj_t *t = lv_tileview_get_tile_active(tiles);
  for (int i = 0; i < PAGES; i++) if (page[i] == t) return i;
  return PAGE_HOME;
}

// Where a page sits, or -1 when it's switched off.
static int place(int p) {
  for (int i = 0; i < shownPages; i++) if (order[i] == p) return i;
  return -1;
}

static void refreshDots() {
  int now = place(currentPage());
  for (int i = 0; i < PAGES; i++) {
    lv_obj_set_width(dots[i], i == now ? 16 : 6);
    lv_obj_set_style_bg_color(dots[i], C(i == now ? ACCENT : 0x4A4A4A), 0);
  }
}

void ui_show(int p, bool animate) {
  if (place(p) < 0) return;
  lv_tileview_set_tile(tiles, page[p], animate ? LV_ANIM_ON : LV_ANIM_OFF);
  refreshDots();
}

// A short sideways flick turns the page as soon as it's clear, without waiting for the finger to lift.
void ui_touch(lv_indev_t *in, bool down, int x, int y) {
  static const int FLICK = 24;
  static bool was = false, spent = false;
  static int x0, y0, past;
  if (!down) { was = false; return; }
  if (!was) { was = true; spent = false; x0 = x; y0 = y; past = 0; return; }
  if (spent || lv_indev_get_scroll_obj(in) || !lv_obj_has_flag(alertBox, LV_OBJ_FLAG_HIDDEN) || !lv_obj_has_flag(pair, LV_OBJ_FLAG_HIDDEN)) return;
  int dx = x - x0, dy = y - y0;
  if (abs(dx) < FLICK || abs(dx) * 2 < abs(dy) * 3) { past = 0; return; }
  if (++past < 2) return;            // two readings in a row, so one bad reading can't turn the page
  spent = true;
  lv_indev_wait_release(in);         // the flick must not also press a button
  int to = place(currentPage()) + (dx < 0 ? 1 : -1);
  if (to >= 0 && to < shownPages) ui_show(order[to]);
}

// ── Home: a dot-matrix clock and the one thing that matters now ──

static const uint8_t GLYPH[11][7] = {
  {14, 17, 17, 17, 17, 17, 14}, {4, 12, 4, 4, 4, 4, 14}, {14, 17, 1, 6, 8, 16, 31}, {14, 17, 1, 6, 1, 17, 14}, {2, 6, 10, 18, 31, 2, 2},
  {31, 16, 30, 1, 1, 17, 14}, {6, 8, 16, 30, 17, 17, 14}, {31, 1, 2, 4, 8, 8, 8}, {14, 17, 17, 14, 17, 17, 14}, {14, 17, 17, 15, 1, 2, 12},
  {0, 0, 0, 14, 0, 0, 0}};
static const int PITCH = 11, DOT = 9, COLS = 27;

static void drawClock(lv_event_t *e) {
  lv_layer_t *layer = lv_event_get_layer(e);
  lv_area_t a;
  lv_obj_get_coords((lv_obj_t *)lv_event_get_target(e), &a);
  const char *text = (const char *)lv_event_get_user_data(e);
  if (plainClock) {                    // the simple style: large plain digits
    lv_draw_label_dsc_t t;
    lv_draw_label_dsc_init(&t);
    t.font = F48;
    t.color = C(TXT);
    t.text = text;
    t.align = LV_TEXT_ALIGN_CENTER;
    a.y1 += 12;
    lv_draw_label(layer, &t, &a);
    return;
  }
  uint8_t lit[7][COLS] = {};
  int x = strlen(text) == 4 ? 3 : 0;   // "9:05" stays centered
  for (const char *c = text; *c; c++) {
    if (*c == ':') { lit[2][x] = lit[4][x] = 2; x += 2; continue; }
    const uint8_t *g = GLYPH[*c == '-' ? 10 : *c - '0'];
    for (int r = 0; r < 7; r++) for (int k = 0; k < 5; k++) if (g[r] >> (4 - k) & 1) lit[r][x + k] = 1;
    x += 6;
  }
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  d.radius = 3;
  for (int r = 0; r < 7; r++) for (int k = 0; k < COLS; k++) {
    d.bg_color = C(lit[r][k] == 2 ? ACCENT : lit[r][k] ? TXT : UNLIT);
    lv_area_t p = {a.x1 + k * PITCH, a.y1 + r * PITCH, a.x1 + k * PITCH + DOT - 1, a.y1 + r * PITCH + DOT - 1};
    lv_draw_rect(layer, &d, &p);
  }
}

static void refreshClock() {
  if (clockBase < 0) return;
  long s = (clockBase + lv_tick_elaps(clockAt) / 1000) % 86400;
  int h = s / 3600, m = s / 60 % 60;
  char b[16];
  snprintf(b, sizeof b, "%d:%02d", h24 ? h : (h % 12 ? h % 12 : 12), m);
  if (!strcmp(b, digits)) return;
  strncpy(digits, b, 5);
  lv_label_set_text(ampm, h24 ? "" : h < 12 ? "AM" : "PM");
  lv_obj_invalidate(clockBox);
}

static long focusNow() {
  long s = focusLeft - (long)(lv_tick_elaps(focusAt) / 1000);
  return focusKind.empty() || s < 0 ? 0 : s;
}

static std::string nowShows;

static void refreshNow() {
  char t[64], s[64] = "";
  const char *icon = LV_SYMBOL_OK;
  uint32_t color = GOOD;
  // The first thing in the chosen order that has something to say.
  std::string want;
  for (size_t i = 0; i <= homeFirst.size() && want.empty();) {
    size_t end = homeFirst.find(',', i);
    if (end == std::string::npos) end = homeFirst.size();
    std::string k = homeFirst.substr(i, end - i);
    if ((k == "focus" && !focusKind.empty()) || (k == "job" && !jobName.empty()) || (k == "event" && !nextEvent.empty()) || (k == "tasks" && taskTotal > 0)) want = k;
    i = end + 1;
  }
  nowShows = want;
  bool focus = want == "focus", job = want == "job";
  int pct = job ? jobPct : focus && focusOf > 0 ? (int)(100 - focusNow() * 100 / focusOf) : -1;
  if (focus) {
    icon = LV_SYMBOL_PLAY; color = ACCENT;
    snprintf(t, sizeof t, focusKind == "work" ? "Focus" : "Break");
    snprintf(s, sizeof s, "%ld min left", (focusNow() + 59) / 60);
  } else if (job) {
    icon = LV_SYMBOL_CHARGE; color = ACCENT;
    snprintf(t, sizeof t, "%s", jobName.c_str());
    if (jobPct >= 0) snprintf(s, sizeof s, "%d%% done", jobPct); else snprintf(s, sizeof s, "Running");
  } else if (want == "event") {
    icon = LV_SYMBOL_BELL; color = ACCENT;
    snprintf(t, sizeof t, "%s", nextEvent.c_str());
    snprintf(s, sizeof s, "Next on your calendar");
  } else if (want == "tasks") {
    icon = LV_SYMBOL_LIST; color = ACCENT;
    snprintf(t, sizeof t, "%d open task%s", taskTotal, taskTotal == 1 ? "" : "s");
    snprintf(s, sizeof s, mail > 0 ? "%d unread mail" : "Tap to see them", mail);
  } else {
    snprintf(t, sizeof t, gotData ? "You're all clear" : "Hello");
    if (!gotData) { icon = LV_SYMBOL_BLUETOOTH; color = ACCENT; }
    if (mail > 0) snprintf(s, sizeof s, "%d unread mail", mail); else snprintf(s, sizeof s, gotData ? "Nothing needs you right now" : "Waiting for your iPhone");
  }
  lv_label_set_text(nowIcon, icon);
  lv_obj_set_style_text_color(nowIcon, C(color), 0);
  lv_label_set_text(nowTitle, t);
  lv_label_set_text(nowSub, s);
  show(nowBar, pct >= 0);
  if (pct >= 0) lv_obj_set_width(nowBar, 3 + 297 * (pct > 100 ? 100 : pct) / 100);
}

static void onNow(lv_event_t *) {
  if (nowShows == "focus") ui_show(PAGE_WORK);
  else if (nowShows == "tasks") ui_show(PAGE_TASKS);
  else if (nowShows == "job") ui_show(PAGE_CARD + jobCard);
}

static void onRefresh(lv_event_t *) {
  if (!online) return;
  notice = "Refreshing";
  refreshStatus();
  sendFn("{\"c\":\"refresh\"}");
}

static void buildHome(lv_obj_t *p) {
  topLeft = label(p, F16, MUTED, "");
  oneLine(topLeft, 180);
  lv_obj_set_pos(topLeft, 12, 14);
  topRight = label(p, F16, ACCENT, "");
  oneLine(topRight, 110);
  lv_obj_set_style_text_align(topRight, LV_TEXT_ALIGN_RIGHT, 0);
  lv_obj_set_pos(topRight, W - 122, 14);
  clockBox = box(p, (W - (COLS * PITCH - 2)) / 2, 50, COLS * PITCH - 2, 7 * PITCH - 2, BG, 0);
  lv_obj_add_event_cb(clockBox, drawClock, LV_EVENT_DRAW_MAIN_END, digits);
  lv_obj_add_event_cb(clockBox, onRefresh, LV_EVENT_CLICKED, NULL);
  ampm = label(p, F12, MUTED, "");
  lv_obj_set_pos(ampm, W - 35, 130);

  nowCard = box(p, 10, 152, 300, 60, CARD, 14);
  lv_obj_set_style_clip_corner(nowCard, true, 0);
  lv_obj_add_event_cb(nowCard, onNow, LV_EVENT_CLICKED, NULL);
  nowIcon = label(nowCard, F20, ACCENT, "");
  lv_obj_align(nowIcon, LV_ALIGN_CENTER, -124, 0);
  nowTitle = label(nowCard, F16, TXT, "");
  oneLine(nowTitle, 236);
  lv_obj_set_pos(nowTitle, 52, 10);
  nowSub = label(nowCard, F12, MUTED, "");
  oneLine(nowSub, 236);
  lv_obj_set_pos(nowSub, 52, 33);
  nowBar = box(nowCard, 0, 56, 10, 4, ACCENT, 0);
  refreshNow();
}

// ── Work: opens the saved setup on the PC and counts down ──

static void refreshWork() {
  if (focusKind.empty()) return;
  long s = focusNow();
  char b[8];
  if (s >= 6000) snprintf(b, sizeof b, "%ld:%02ld", s / 3600, s / 60 % 60); else snprintf(b, sizeof b, "%ld:%02ld", s / 60, s % 60);  // hours, then minutes
  if (strcmp(b, timerDigits)) { strncpy(timerDigits, b, 5); lv_obj_invalidate(timerBox); }
  if (focusOf > 0) lv_obj_set_width(timerBar, 4 + (int)(292 * (focusOf - s) / focusOf));
  if (s % 60 == 59 || s == 0) refreshNow();
  if (s == 0 && !focusEnded && online) { focusEnded = true; sendFn("{\"c\":\"work\",\"a\":\"end\"}"); }  // the iPhone answers with an alert
}

static void onWork(lv_event_t *e) {
  if (!online) return;
  char b[40];
  const char *a = (const char *)lv_event_get_user_data(e);
  snprintf(b, sizeof b, "{\"c\":\"work\",\"a\":\"%s\"}", a);
  if (!strcmp(a, "start")) notice = "Opening your setup";
  refreshStatus();
  sendFn(b);
}

static void buildWork(lv_obj_t *p) {
  workIdle = box(p, 0, 0, W, H - FOOT, BG, 0);
  lv_obj_t *b = button(workIdle, 10, 14, 300, 126, ACCENT, onWork, (void *)"start");
  lv_obj_align(label(b, F28, 0x000000, LV_SYMBOL_PLAY), LV_ALIGN_TOP_MID, 0, 16);
  lv_obj_align(label(b, F20, 0x000000, "Start work"), LV_ALIGN_TOP_MID, 0, 56);
  workMins = label(b, F14, 0x000000, "Opens your setup, 25 min focus");
  lv_obj_align(workMins, LV_ALIGN_TOP_MID, 0, 88);
  b = button(workIdle, 10, 150, 300, 56, CARD, onWork, (void *)"timer");
  lv_obj_center(label(b, F16, TXT, "Timer only"));

  workOn = box(p, 0, 0, W, H - FOOT, BG, 0);
  workTitle = label(workOn, F16, MUTED, "");
  lv_obj_set_pos(workTitle, 12, 14);
  timerBox = box(workOn, (W - (COLS * PITCH - 2)) / 2, 48, COLS * PITCH - 2, 7 * PITCH - 2, BG, 0);
  lv_obj_add_event_cb(timerBox, drawClock, LV_EVENT_DRAW_MAIN_END, timerDigits);
  lv_obj_t *track = box(workOn, 12, 138, 296, 4, CARD, 2);
  timerBar = box(track, 0, 0, 4, 4, ACCENT, 2);
  lv_obj_center(label(button(workOn, 10, 156, 147, 52, CARD, onWork, (void *)"more"), F16, TXT, "+5 min"));
  lv_obj_center(label(button(workOn, 163, 156, 147, 52, CARD, onWork, (void *)"stop"), F16, TXT, "Stop"));
  show(workOn, false);
}

// ── Tasks ──

static void setArmed(long id) {
  armed = id;
  for (uint32_t i = 0; i < lv_obj_get_child_count(taskList); i++) {
    lv_obj_t *row = lv_obj_get_child(taskList, i);
    if (lv_obj_get_child_count(row) < 3) continue;
    bool on = id >= 0 && (long)(intptr_t)lv_obj_get_user_data(row) == id;
    show(lv_obj_get_child(row, 2), on);
    lv_obj_set_width(lv_obj_get_child(row, 1), on ? 158 : 240);
  }
}

static void onRow(lv_event_t *e) {
  long id = (long)(intptr_t)lv_event_get_user_data(e);
  setArmed(armed == id ? -1 : id);
}

static void onDone(lv_event_t *e) {
  char b[48];
  snprintf(b, sizeof b, "{\"c\":\"done\",\"id\":%ld}", (long)(intptr_t)lv_event_get_user_data(e));
  setArmed(-1);
  if (!online) return;
  notice = "Completing";
  refreshStatus();
  sendFn(b);
}

static void emptyTasks(const char *title) {
  lv_obj_t *o = box(taskList, 0, 0, 300, 140, BG, 0);
  lv_obj_t *r = box(o, 0, 0, 56, 56, CARD, LV_RADIUS_CIRCLE);
  lv_obj_align(r, LV_ALIGN_CENTER, 0, -18);
  lv_obj_center(label(r, F20, GOOD, LV_SYMBOL_OK));
  lv_obj_align(label(o, F16, TXT, title), LV_ALIGN_CENTER, 0, 34);
}

static void fillTasks(JsonArray items) {
  std::string sig;
  serializeJson(items, sig);
  if (sig == taskSig) return;  // keep scroll position and an open Done button
  taskSig = sig;
  armed = -1;
  lv_obj_clean(taskList);
  if (items.size() == 0) { emptyTasks("All done"); return; }
  for (JsonObject t : items) {
    void *id = (void *)(intptr_t)(t["i"] | 0L);
    lv_obj_t *row = box(taskList, 0, 0, 300, 48, CARD, 12);
    lv_obj_set_user_data(row, id);
    lv_obj_add_event_cb(row, onRow, LV_EVENT_CLICKED, id);
    lv_obj_t *ring = box(row, 0, 0, 20, 20, CARD, LV_RADIUS_CIRCLE);
    lv_obj_set_style_border_width(ring, 2, 0);
    lv_obj_set_style_border_color(ring, C(ACCENT), 0);
    lv_obj_remove_flag(ring, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_align(ring, LV_ALIGN_LEFT_MID, 14, 0);
    lv_obj_t *s = label(row, F16, TXT, t["s"] | "");
    oneLine(s, 240);
    lv_obj_align(s, LV_ALIGN_LEFT_MID, 48, 0);
    lv_obj_t *b = button(row, 0, 0, 76, 38, GOOD, onDone, id);
    lv_obj_set_style_radius(b, 10, 0);
    lv_obj_align(b, LV_ALIGN_RIGHT_MID, -5, 0);
    lv_obj_center(label(b, F16, 0x000000, "Done"));
    show(b, false);
  }
}

static void buildTasks(lv_obj_t *p) {
  lv_obj_set_pos(label(p, F20, TXT, "Tasks"), 12, 12);
  taskCount = label(p, F20, MUTED, "");
  lv_obj_align(taskCount, LV_ALIGN_TOP_RIGHT, -14, 12);
  taskList = box(p, 10, 46, 308, H - 46, BG, 0);
  column(taskList, 6);
  emptyTasks("Waiting for data");
}

// ── Luna ──

static void buildLuna(lv_obj_t *p) {
  lunaEmpty = box(p, 0, 0, W, H - FOOT, BG, 0);
  moon(lunaEmpty, 64, BG, LV_ALIGN_CENTER, 0, -34);
  lv_obj_align(label(lunaEmpty, F20, TXT, "Ask Luna"), LV_ALIGN_CENTER, 0, 28);
  lv_obj_align(label(lunaEmpty, F14, MUTED, "From your iPhone or PC"), LV_ALIGN_CENTER, 0, 54);
  lunaBox = box(p, 12, 0, 306, H, BG, 0);
  column(lunaBox, 8);
  lv_obj_set_style_pad_top(lunaBox, 14, 0);
  bubbleText = label(lunaBox, F14, ACCENT, "");
  lv_obj_set_width(bubbleText, 292);
  replyL = label(lunaBox, F16, TXT, "");
  lv_obj_set_width(replyL, 292);
  lv_obj_set_style_text_line_space(replyL, 4, 0);
  show(lunaBox, false);
}

// ── Cards: a list from any Luna plugin, such as ClearML's jobs ──

static void fillCard(int n) {
  lv_obj_clean(cardBox[n]);
  if (cardRows[n].empty()) {
    lv_obj_t *o = box(cardBox[n], 0, 0, 300, 130, BG, 0);
    lv_obj_center(label(o, F16, MUTED, gotData ? "Nothing here right now" : "Waiting for data"));
    return;
  }
  for (const CardRow &r : cardRows[n]) {
    lv_obj_t *row = box(cardBox[n], 0, 0, 300, 48, CARD, 12);
    lv_obj_set_style_clip_corner(row, r.p >= 0, 0);
    lv_obj_t *v = label(row, F14, ACCENT, r.v.c_str());
    lv_obj_align(v, LV_ALIGN_RIGHT_MID, -14, 0);
    lv_obj_update_layout(v);
    int vw = lv_obj_get_width(v);
    if (vw > 130) { vw = 130; oneLine(v, vw); }
    lv_obj_t *s = label(row, F16, TXT, r.s.c_str());
    oneLine(s, 300 - 28 - (vw ? vw + 10 : 0));
    lv_obj_align(s, LV_ALIGN_LEFT_MID, 14, 0);
    if (r.p >= 0) box(row, 0, 45, 3 + 297 * (r.p > 100 ? 100 : r.p) / 100, 3, ACCENT, 0);
  }
}

static void buildCard(lv_obj_t *p, int n) {
  lv_obj_t *t = label(p, F20, TXT, cardTitle[n].c_str());
  oneLine(t, 296);
  lv_obj_set_pos(t, 12, 12);
  cardBox[n] = box(p, 10, 46, 308, H - 46, BG, 0);
  column(cardBox[n], 6);
  fillCard(n);
}

// ── Away ──

static void refreshAway() {
  if (awayMode.empty()) return;
  long m = (awayBase + lv_tick_elaps(awayAt) / 1000) / 60;
  char b[24];
  if (m < 60) snprintf(b, sizeof b, "%ld min", m); else snprintf(b, sizeof b, "%ldh %02ldm", m / 60, m % 60);
  if (strcmp(b, lv_label_get_text(awayTime))) lv_label_set_text(awayTime, b);
}

static void onAway(lv_event_t *e) {
  if (!online) return;
  char b[40];
  const char *m = (const char *)lv_event_get_user_data(e);
  snprintf(b, sizeof b, "{\"c\":\"away\",\"m\":\"%s\"}", m ? m : "back");
  notice = m ? "Starting away mode" : "Ending away mode";
  refreshStatus();
  sendFn(b);
}

static void buildAway(lv_obj_t *p) {
  awayIdle = box(p, 0, 0, W, H - FOOT, BG, 0);
  const char *title[] = {"I'm leaving", "Good night"}, *mode[] = {"out", "sleep"};
  for (int i = 0; i < 2; i++) {
    lv_obj_t *b = button(awayIdle, 10 + i * 153, 14, 147, 134, CARD, onAway, (void *)mode[i]);
    if (i) moon(b, 40, CARD, LV_ALIGN_TOP_MID, 0, 26); else lv_obj_align(label(b, F48, ACCENT, LV_SYMBOL_GPS), LV_ALIGN_TOP_MID, 0, 18);
    lv_obj_align(label(b, F16, TXT, title[i]), LV_ALIGN_BOTTOM_MID, 0, -18);
  }
  awayNote = label(awayIdle, F12, MUTED, "Shows the away clock on your PC");
  lv_obj_set_size(awayNote, 296, 58);
  lv_label_set_long_mode(awayNote, LV_LABEL_LONG_DOT);
  lv_obj_set_style_text_align(awayNote, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_set_pos(awayNote, 12, 160);

  awayOn = box(p, 0, 0, W, H - FOOT, BG, 0);
  awayTitle = label(awayOn, F16, MUTED, "");
  lv_obj_align(awayTitle, LV_ALIGN_TOP_MID, 0, 28);
  awayTime = label(awayOn, F48, TXT, "");
  lv_obj_align(awayTime, LV_ALIGN_TOP_MID, 0, 56);
  lv_obj_t *b = button(awayOn, 10, 144, 300, 64, ACCENT, onAway, NULL);
  awayBackL = label(b, F20, 0x000000, "");
  lv_obj_center(awayBackL);
  show(awayOn, false);
}

bool ui_dim() { return awayMode == "sleep" && alertId.empty(); }

// ── Alerts and pairing, over everything ──

static void onAlert(lv_event_t *e) {
  JsonDocument d;
  d["c"] = "alert";
  d["id"] = alertId;
  d["a"] = lv_event_get_user_data(e) ? 1 : 0;
  std::string out;
  serializeJson(d, out);
  if (online) sendFn(out.c_str());
  alertId.clear();
  show(alertBox, false);
}

static void buildOverlays(lv_obj_t *s) {
  alertBox = box(s, 0, 0, W, H, BG, 0);
  lv_obj_add_flag(alertBox, LV_OBJ_FLAG_CLICKABLE);
  alertIcon = label(alertBox, F20, ACCENT, "");
  lv_obj_set_pos(alertIcon, 14, 17);
  alertTitle = label(alertBox, F20, TXT, "");
  oneLine(alertTitle, 260);
  lv_obj_set_pos(alertTitle, 46, 16);
  lv_obj_t *scroll = box(alertBox, 14, 52, 300, 118, BG, 0);
  column(scroll, 0);
  lv_obj_set_style_pad_bottom(scroll, 0, 0);
  alertBody = label(scroll, F16, 0xD0CFCB, "");
  lv_obj_set_width(alertBody, 288);
  lv_obj_set_style_text_line_space(alertBody, 4, 0);
  alertNo = button(alertBox, 10, 180, 147, 50, CARD, onAlert, NULL);
  alertNoL = label(alertNo, F16, TXT, "");
  lv_obj_center(alertNoL);
  alertYes = button(alertBox, 163, 180, 147, 50, ACCENT, onAlert, (void *)1);
  alertYesL = label(alertYes, F16, 0x000000, "");
  lv_obj_center(alertYesL);
  show(alertBox, false);

  pair = box(s, 0, 0, W, H, BG, 0);
  lv_obj_add_flag(pair, LV_OBJ_FLAG_CLICKABLE);
  moon(pair, 36, BG, LV_ALIGN_TOP_MID, 0, 24);
  lv_obj_align(label(pair, F16, TXT, "Pair with your iPhone"), LV_ALIGN_TOP_MID, 0, 74);
  lv_obj_t *c = box(pair, 0, 0, 250, 70, CARD, 14);
  lv_obj_align(c, LV_ALIGN_TOP_MID, 0, 104);
  pairCode = label(c, F48, TXT, "");
  lv_obj_center(pairCode);
  lv_obj_align(label(pair, F12, MUTED, "Enter this code when your iPhone asks"), LV_ALIGN_TOP_MID, 0, 190);
  show(pair, false);
}

static void onSecond(lv_timer_t *) {
  refreshClock();
  refreshStatus();
  refreshAway();
  refreshWork();
  // Left alone, it goes back to the clock (or to the away page while you're away).
  int rest = !awayMode.empty() ? PAGE_AWAY : focusKind.empty() ? PAGE_HOME : PAGE_WORK;
  if (place(rest) < 0) rest = PAGE_HOME;
  if (lv_display_get_inactive_time(NULL) > HOME_AFTER_MS && lv_tick_elaps(lastData) < STALE_MS && currentPage() != rest && currentPage() != PAGE_LUNA) ui_show(rest);
}

static void build() {
  lv_obj_t *s = lv_screen_active();
  lv_obj_clean(s);
  lv_obj_set_style_bg_color(s, C(BG), 0);
  lv_obj_remove_flag(s, LV_OBJ_FLAG_SCROLLABLE);
  tiles = lv_tileview_create(s);
  lv_obj_set_style_bg_color(tiles, C(BG), 0);
  lv_obj_set_scrollbar_mode(tiles, LV_SCROLLBAR_MODE_OFF);
  for (int i = 0; i < PAGES; i++) {
    // Pages that are switched off sit past the end, where no swipe reaches. ui_touch turns the pages.
    int at = place(i);
    page[i] = lv_tileview_add_tile(tiles, at < 0 ? PAGES + i : at, 0, LV_DIR_NONE);
    lv_obj_remove_flag(page[i], LV_OBJ_FLAG_SCROLLABLE);
    if (at < 0) show(page[i], false);
  }
  buildTasks(page[PAGE_TASKS]);
  buildHome(page[PAGE_HOME]);
  buildWork(page[PAGE_WORK]);
  buildLuna(page[PAGE_LUNA]);
  buildAway(page[PAGE_AWAY]);
  for (int i = 0; i < CARDS; i++) buildCard(page[PAGE_CARD + i], i);
  lv_obj_add_event_cb(tiles, [](lv_event_t *) { refreshDots(); }, LV_EVENT_VALUE_CHANGED, NULL);

  lv_obj_t *foot = box(s, 0, H - FOOT, W, FOOT, BG, 0);
  lv_obj_remove_flag(foot, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_flex_flow(foot, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(foot, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
  lv_obj_set_style_pad_column(foot, 6, 0);
  for (auto &d : dots) d = box(foot, 0, 0, 6, 6, 0x4A4A4A, LV_RADIUS_CIRCLE);
  status = label(foot, F12, MUTED, "");
  buildOverlays(s);
  ui_show(PAGE_HOME, false);
  refreshStatus();
}

// Pages as ids: the built-in ones, or "card:<plugin>". Home is always there, so the display is never empty.
static bool readLayout(const char *text) {
  JsonDocument d;
  if (!*text || deserializeJson(d, text)) return false;
  int n = 0, cards = 0;
  bool used[PAGES] = {};
  std::string ids[CARDS];
  for (JsonVariant v : d["pages"].as<JsonArray>()) {
    std::string id = v | "";
    int p = -1;
    for (int i = 0; i < PAGE_CARD; i++) if (id == PAGE_ID[i]) p = i;
    if (id.rfind("card:", 0) == 0 && cards < CARDS) { ids[cards] = id.substr(5); p = PAGE_CARD + cards++; }
    if (p >= 0 && !used[p]) { used[p] = true; order[n++] = p; }
  }
  if (!used[PAGE_HOME]) { memmove(order + 1, order, n * sizeof *order); order[0] = PAGE_HOME; n++; }
  shownPages = n;
  for (int i = 0; i < CARDS; i++) if (ids[i] != cardId[i]) { cardId[i] = ids[i]; cardTitle[i].clear(); cardRows[i].clear(); }
  if (d["home"].is<JsonArray>()) {
    homeFirst.clear();
    for (JsonVariant v : d["home"].as<JsonArray>()) homeFirst += (homeFirst.empty() ? "" : ",") + std::string(v | "");
  }
  ACCENT = d["accent"] | 0xC4B5FDu;
  brightness = d["bright"] | 100;
  if (brightness < 5) brightness = 5; else if (brightness > 100) brightness = 100;
  plainClock = !strcmp(d["clock"] | "", "plain");
  layoutText = text;
  return true;
}

int ui_brightness() { return brightness; }

void ui_init(void (*send)(const char *), void (*save)(const char *), const char *layout) {
  sendFn = send;
  saveFn = save;
  readLayout(layout);
  build();
  lv_timer_create(onSecond, 1000, NULL);
}

// Builds the pages again, back on the page that was showing if it's still there. The phone then sends everything afresh.
static void applyLayout(const char *text) {
  if (layoutText == text) return;
  int was = currentPage();
  std::string card = was >= PAGE_CARD ? cardId[was - PAGE_CARD] : "";
  if (!readLayout(text)) return;
  if (was >= PAGE_CARD) { was = PAGE_HOME; for (int i = 0; i < CARDS; i++) if (!card.empty() && cardId[i] == card) was = PAGE_CARD + i; }
  taskSig.clear();
  armed = -1;
  question = -1;
  strcpy(digits, "--:--");
  strcpy(timerDigits, "0:00");
  awayMode.clear();
  focusKind.clear();
  alertId.clear();
  build();
  refreshClock();
  if (place(was) >= 0) ui_show(was, false);
  if (saveFn) saveFn(text);
  if (online) sendFn("{\"c\":\"refresh\",\"all\":1}");
}

void ui_set_connected(bool on) { online = on; if (!on) notice.clear(); refreshStatus(); }

void ui_set_passkey(uint32_t key) {
  char b[16];
  snprintf(b, sizeof b, "%03u %03u", (unsigned)(key / 1000), (unsigned)(key % 1000));
  lv_label_set_text(pairCode, b);
  show(pair, key != 0);
}

bool ui_handle(const char *json) {
  JsonDocument d;
  if (deserializeJson(d, json)) return false;
  std::string t = d["t"] | "";
  if (t == "error") { notice = d["msg"] | "Can't reach Luna"; refreshStatus(); return true; }
  if (t == "layout") { applyLayout(json); return true; }
  if (t == "today") {
    if (d["now"].is<long>()) { clockBase = d["now"]; clockAt = lv_tick_get(); h24 = d["h24"] | false; refreshClock(); }
    lv_label_set_text(topLeft, d["date"] | (d["greeting"] | ""));
    char w[24] = "";
    if (d["temp"].is<float>()) snprintf(w, sizeof w, "%d\xC2\xB0", (int)(d["temp"].as<float>() + 0.5f));
    lv_label_set_text(topRight, w);
    nextEvent = d["next"] | "";
    mail = d["mail"] | 0;
    gotData = true;
    refreshNow();
  } else if (t == "tasks") {
    taskTotal = d["n"] | 0;
    char n[12] = "";
    if (taskTotal) snprintf(n, sizeof n, "%d", taskTotal);
    lv_label_set_text(taskCount, n);
    fillTasks(d["items"].as<JsonArray>());
    refreshNow();
  } else if (t == "job") {            // the running job, or no name when there isn't one
    jobName = d["s"] | "";
    jobPct = d["p"] | -1;
    jobCard = 0;
    for (int i = 0; i < CARDS; i++) if (!cardId[i].empty() && cardId[i] == (d["from"] | "")) jobCard = i;
    refreshNow();
  } else if (t == "card") {          // id, title s, and rows of s text, v value, p percent (optional)
    std::string id = d["id"] | "";
    for (int n = 0; n < CARDS; n++) {
      if (id.empty() || cardId[n] != id) continue;
      cardTitle[n] = d["s"] | "";
      std::vector<CardRow> rows;
      for (JsonObject r : d["rows"].as<JsonArray>()) if (rows.size() < 8) rows.push_back({r["s"] | "", r["v"] | "", r["p"] | -1});
      bool same = rows.size() == cardRows[n].size() && lv_obj_get_child_count(cardBox[n]) == rows.size();
      for (size_t i = 0; same && i < rows.size(); i++) same = rows[i].s == cardRows[n][i].s && rows[i].v == cardRows[n][i].v && rows[i].p == cardRows[n][i].p;
      lv_label_set_text(lv_obj_get_child(page[PAGE_CARD + n], 0), cardTitle[n].c_str());
      if (!same) { cardRows[n] = rows; gotData = true; fillCard(n); }   // unchanged rows keep their scroll position
    }
  } else if (t == "focus") {          // k "work", "break" or "" for off; left and of in seconds
    std::string k = d["k"] | "";
    bool started = !k.empty() && k != focusKind;
    focusKind = k;
    focusLeft = d["left"] | 0L;
    focusOf = d["of"] | 0L;
    focusAt = lv_tick_get();
    if (focusLeft > 0) focusEnded = false;
    char b[48];
    snprintf(b, sizeof b, "Opens your setup, %d min focus", d["mins"] | 25);
    lv_label_set_text(workMins, b);
    lv_label_set_text(workTitle, k == "work" ? "Focus" : "Break");
    show(workIdle, k.empty());
    show(workOn, !k.empty());
    refreshWork();
    refreshNow();
    if (started && awayMode.empty()) ui_show(PAGE_WORK);
    return true;   // leaves "Opening your setup" up until it times out or the next update
  } else if (t == "alert") {          // s title, b text, y / x button labels (y optional), k "warn"
    alertId = d["id"] | "";
    if (alertId.empty()) { show(alertBox, false); return true; }   // answered on another device
    bool warn = !strcmp(d["k"] | "", "warn");
    const char *yes = d["y"] | "";
    lv_label_set_text(alertIcon, warn ? LV_SYMBOL_WARNING : LV_SYMBOL_BELL);
    lv_obj_set_style_text_color(alertIcon, C(warn ? WARN : ACCENT), 0);
    lv_label_set_text(alertTitle, d["s"] | "");
    lv_label_set_text(alertBody, d["b"] | "");
    lv_obj_scroll_to_y(lv_obj_get_parent(alertBody), 0, LV_ANIM_OFF);
    lv_label_set_text(alertNoL, d["x"] | "OK");
    lv_label_set_text(alertYesL, yes);
    show(alertYes, *yes);
    lv_obj_set_width(alertNo, *yes ? 147 : 300);
    show(alertBox, true);
    lv_display_trigger_activity(NULL);
    return true;
  } else if (t == "luna") {
    int n = d["n"] | 0;
    const char *a = d["a"] | "";
    show(lunaEmpty, false);
    show(lunaBox, true);
    lv_label_set_text(bubbleText, d["q"] | "");
    lv_label_set_text(replyL, *a ? a : "Thinking...");
    lv_obj_set_style_text_color(replyL, C(*a ? TXT : MUTED), 0);
    if (n != question) { question = n; lv_obj_scroll_to_y(lunaBox, 0, LV_ANIM_OFF); ui_show(PAGE_LUNA); }
    return true;
  } else if (t == "away") {
    std::string m = d["mode"] | "";
    bool changed = m != awayMode, pc = d["pc"] | false;
    awayMode = m;
    awayBase = d["secs"] | 0L;
    awayAt = lv_tick_get();
    show(awayIdle, m.empty());
    show(awayOn, !m.empty());
    const char *say = d["say"] | "";
    lv_label_set_text(awayNote, *say ? say : pc ? "Shows the away clock on your PC" : "Your PC isn't connected to Luna, so its clock won't show");
    lv_label_set_text(awayTitle, m == "sleep" ? "Sleeping" : "You're out");
    lv_label_set_text(awayBackL, m == "sleep" ? "Good morning" : "I'm back");
    refreshAway();
    if (changed) ui_show(PAGE_AWAY);
  } else return false;
  notice.clear();
  gotData = true;
  lastData = lv_tick_get();
  refreshStatus();
  return true;
}
