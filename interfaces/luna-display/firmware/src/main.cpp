// Luna Display: shows JSON sent by the iPhone app over Bluetooth LE.
// Packets: 1 flag byte (bit0 = first, bit1 = last) + a piece of UTF-8 JSON.
// This file is the hardware: screen, touch and Bluetooth. The interface is in ui.cpp.
#include <Arduino.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <SPI.h>
#include <TFT_eSPI.h>
#include <lvgl.h>
#include "ui.h"

static const char *SERVICE = "6c756e61-0001-4d5a-9c1e-2f8a51d0c001";
static const char *RX_CHAR = "6c756e61-0002-4d5a-9c1e-2f8a51d0c001";  // phone -> display
static const char *TX_CHAR = "6c756e61-0003-4d5a-9c1e-2f8a51d0c001";  // display -> phone
static const size_t MAX_MSG = 2048;
static const uint32_t TICK_MS = 30000;
static const int TFT_BL = 21;

TFT_eSPI tft;
SPIClass touchSPI(VSPI);
static const int TOUCH_PIN = 33;  // touch chip select
NimBLECharacteristic *tx = nullptr;
QueueHandle_t inbox;
volatile bool connected = false;
volatile uint32_t passkey = 0;  // non-zero while pairing
static uint16_t drawBuf[320 * 24];

struct ServerCB : NimBLEServerCallbacks {
  void onConnect(NimBLEServer *, NimBLEConnInfo &) override { connected = true; }
  void onDisconnect(NimBLEServer *, NimBLEConnInfo &, int) override {
    connected = false;
    passkey = 0;
    NimBLEDevice::startAdvertising();
  }
  uint32_t onPassKeyDisplay() override {
    uint32_t k = 100000 + esp_random() % 900000;
    passkey = k;
    return k;
  }
  void onAuthenticationComplete(NimBLEConnInfo &info) override {
    passkey = 0;
    Serial.printf("pairing: encrypted=%d authenticated=%d\n", info.isEncrypted(), info.isAuthenticated());
  }
} serverCB;

struct RxCB : NimBLECharacteristicCallbacks {
  std::string buf;
  bool open = false;
  void onWrite(NimBLECharacteristic *c, NimBLEConnInfo &) override {
    std::string v = c->getValue();
    if (v.empty()) return;
    uint8_t f = v[0];
    if (f & 1) { buf.clear(); open = true; }
    if (!open) return;
    if (buf.size() + v.size() > MAX_MSG) { open = false; buf.clear(); return; }
    buf.append(v, 1, std::string::npos);
    if (f & 2) {
      open = false;
      char *msg = strdup(buf.c_str());
      if (msg && xQueueSend(inbox, &msg, 0) != pdTRUE) free(msg);
    }
  }
} rxCB;

void send(const char *json) {
  if (connected && tx) { tx->setValue((const uint8_t *)json, strlen(json)); tx->notify(); }
}

// The layout chosen on the phone, kept across restarts.
static Preferences saved;
static void saveLayout(const char *json) { saved.putString("layout", json); }

static uint32_t tickMs() { return millis(); }

static void flush(lv_display_t *d, const lv_area_t *a, uint8_t *px) {
  uint32_t w = a->x2 - a->x1 + 1, h = a->y2 - a->y1 + 1;
  tft.startWrite();
  tft.setAddrWindow(a->x1, a->y1, w, h);
  tft.pushColors((uint16_t *)px, w * h, true);
  tft.endWrite();
  lv_display_flush_ready(d);
}

// Reads the XPT2046 directly: its library ignores light touches, which cut swipes short.
static bool touchPoint(int &x, int &y) {
  static const int LIGHT = 180;   // the library needs 300
  int16_t d[6];
  touchSPI.beginTransaction(SPISettings(2000000, MSBFIRST, SPI_MODE0));
  digitalWrite(TOUCH_PIN, LOW);
  touchSPI.transfer(0xB1);
  int z = (touchSPI.transfer16(0xC1) >> 3) + 4095;
  z -= touchSPI.transfer16(0x91) >> 3;
  touchSPI.transfer16(0x91);      // the first position is always noisy
  for (int i = 0; i < 5; i++) d[i] = touchSPI.transfer16(i == 4 ? 0xD0 : i % 2 ? 0x91 : 0xD1) >> 3;
  d[5] = touchSPI.transfer16(0) >> 3;
  digitalWrite(TOUCH_PIN, HIGH);
  touchSPI.endTransaction();
  if (z < LIGHT) return false;
  auto middle = [](int a, int b, int c) { return max(min(a, b), min(max(a, b), c)); };
  x = middle(d[0], d[2], d[4]);
  y = middle(d[1], d[3], d[5]);
  return true;
}

static void readTouch(lv_indev_t *in, lv_indev_data_t *data) {
  static uint32_t seen = 0;
  static lv_point_t last = {0, 0};
  static bool down = false;
  int x, y;
  if (touchPoint(x, y)) {
    seen = millis();
    down = true;
    last.x = constrain(map(x, 200, 3700, 0, 320), 0, 319);
    last.y = constrain(map(y, 240, 3800, 0, 240), 0, 239);
  } else if (down && millis() - seen > 60) down = false;   // a shorter gap is the finger skipping, not lifting
  data->point = last;
  data->state = down ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
  ui_touch(in, down, last.x, last.y);
}

void setup() {
  Serial.begin(115200);
  inbox = xQueueCreate(10, sizeof(char *));
  ledcSetup(0, 5000, 8);
  ledcAttachPin(TFT_BL, 0);
  ledcWrite(0, 0);  // stay dark until the first frame is drawn
  tft.init();
  tft.setRotation(1);
  touchSPI.begin(25, 39, 32, 33);
  pinMode(TOUCH_PIN, OUTPUT);
  digitalWrite(TOUCH_PIN, HIGH);

  lv_init();
  lv_tick_set_cb(tickMs);
  lv_display_t *d = lv_display_create(320, 240);
  lv_display_set_flush_cb(d, flush);
  lv_display_set_buffers(d, drawBuf, nullptr, sizeof(drawBuf), LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_indev_t *in = lv_indev_create();
  lv_indev_set_type(in, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(in, readTouch);
  saved.begin("luna");
  ui_init(send, saveLayout, saved.getString("layout", "").c_str());
  lv_refr_now(d);
  ledcWrite(0, 255 * ui_brightness() / 100);

  NimBLEDevice::init("Luna Display");
  NimBLEDevice::setMTU(247);
  NimBLEDevice::setSecurityAuth(true, true, true);  // bond, passkey, secure connections
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_DISPLAY_ONLY);
  NimBLEServer *s = NimBLEDevice::createServer();
  s->setCallbacks(&serverCB);
  NimBLEService *svc = s->createService(SERVICE);
  auto *rx = svc->createCharacteristic(
      RX_CHAR, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_ENC | NIMBLE_PROPERTY::WRITE_AUTHEN);
  rx->setCallbacks(&rxCB);
  tx = svc->createCharacteristic(TX_CHAR, NIMBLE_PROPERTY::NOTIFY);
  s->start();
  NimBLEAdvertising *adv = NimBLEDevice::getAdvertising();
  adv->addServiceUUID(SERVICE);
  adv->enableScanResponse(true);
  adv->setName("Luna Display");
  adv->start();
  Serial.printf("Luna Display ready, free heap %u\n", ESP.getFreeHeap());
}

void loop() {
  static bool wasConnected = false;
  static uint32_t lastKey = 0, lastTick = 0;
  char *msg;
  while (xQueueReceive(inbox, &msg, 0) == pdTRUE) {
    bool ok = ui_handle(msg);
    Serial.printf("%s %.12s heap %u\n", ok ? "received" : "ignored", msg, ESP.getFreeHeap());
    free(msg);
  }
  if (connected != wasConnected) {
    wasConnected = connected;
    Serial.println(wasConnected ? "connected" : "disconnected");
    ui_set_connected(wasConnected);
  }
  if (passkey != lastKey) { lastKey = passkey; ui_set_passkey(lastKey); }
  // The notification also gives iOS a reason to wake the app in the background.
  if (connected && millis() - lastTick > TICK_MS) { lastTick = millis(); send("{\"c\":\"tick\"}"); }
  // Nearly dark while asleep; a touch lights it for 10 seconds.
  static int level = -1;
  int want = ui_dim() && lv_display_get_inactive_time(NULL) > 10000 ? 6 : 255 * ui_brightness() / 100;
  if (want != level) { level = want; ledcWrite(0, level); }
  lv_timer_handler();
  delay(5);
}
