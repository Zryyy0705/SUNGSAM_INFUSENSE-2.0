#include <Arduino.h>
#include "display.h"
#include "config.h"

#if DISPLAY_DRIVER == 3
#include <Wire.h>
#include <Adafruit_SSD1306.h>
static Adafruit_SSD1306 dev(128, 64, &Wire, -1);
static const bool MONO = true;
#endif

#if DISPLAY_DRIVER != 0 && DISPLAY_DRIVER != 3
#error "Hanya DISPLAY_DRIVER 0 (tanpa layar) atau 3 (OLED SSD1306) yang didukung"
#endif

#if DISPLAY_DRIVER != 0
#include "../alarm/diagnosis.h"

// Warna RGB565
constexpr uint16_t C_BLACK = 0x0000, C_WHITE = 0xFFFF, C_GREEN = 0x07E0, C_YELLOW = 0xFFE0,
                   C_RED = 0xF800, C_GRAY = 0x8410;

static String lastHeader, lastMid, lastBottom;

static uint16_t col(uint16_t c) { return MONO ? (c == C_BLACK ? 0 : 1) : c; }

static void flush() {
#if DISPLAY_DRIVER == 3
  dev.display();
#endif
}

static uint16_t sevColor(Severity s) {
  switch (s) {
    case Severity::NORMAL:  return C_GREEN;
    case Severity::WASPADA: return C_YELLOW;
    case Severity::BAHAYA:  return C_RED;
  }
  return C_GRAY;
}

static void textAt(int x, int y, const String& s, uint8_t size, uint16_t fg, uint16_t bg) {
  dev.setTextSize(size);
  dev.setTextColor(col(fg), col(bg));
  dev.setCursor(x, y);
  dev.print(s);
}
#endif

namespace display {

void begin() {
#if DISPLAY_DRIVER == 3
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  if (!dev.begin(SSD1306_SWITCHCAPVCC, 0x3C)) Serial.println("WARN OLED tidak terdeteksi");
#endif
#if DISPLAY_DRIVER != 0
  dev.fillScreen(col(C_BLACK));
  flush();
#endif
}

void splash(bool sim) {
#if DISPLAY_DRIVER != 0
  dev.fillScreen(col(C_BLACK));
  textAt(4, 10, "InfuSense 2.0", MONO ? 1 : 2, C_WHITE, C_BLACK);
  textAt(4, 40, String("BED ") + BED_ID + (sim ? "  [SIMULASI]" : ""), 1, C_WHITE, C_BLACK);
  flush();
#else
  (void)sim;
#endif
}

void update(const Telemetry& t, bool hasWindow, bool wifi, bool mqtt) {
#if DISPLAY_DRIVER != 0
  const int W = dev.width(), H = dev.height();
  const int headerH = 12;
  const int midH = MONO ? 26 : (H * 45) / 100;
  const int bottomY = headerH + midH + 2;
  bool dirty = false;

  // --- Header: BED, koneksi, ack ---
  String header = String("BED ") + BED_ID + "  " + (mqtt ? "MQTT" : (wifi ? "WIFI" : "OFFLINE")) +
                  (t.a.acked ? "  ACK" : "") + (t.sim ? "  SIM" : "");
  if (header != lastHeader) {
    lastHeader = header;
    dev.fillRect(0, 0, W, headerH, col(C_BLACK));
    textAt(2, 2, header, 1, mqtt ? C_WHITE : C_YELLOW, C_BLACK);
    dirty = true;
  }

  // --- Tengah: diagnosis besar dengan latar warna severity ---
  const bool init = t.a.initializing;
  String label = init ? "MENYIAPKAN" : diagnosisLabel(t.a.diagnosis);
  String sub = init ? "tunggu 30 s" : (isnan(t.a.confidence) ? String(severityName(t.a.severity))
                                                              : String("conf ") + String(t.a.confidence, 2));
  String mid = label + "|" + sub + "|" + (int)t.a.severity;
  if (mid != lastMid) {
    lastMid = mid;
    const uint16_t bg = init ? C_GRAY : sevColor(t.a.severity);
    const uint16_t fg = (bg == C_RED || bg == C_GRAY) ? C_WHITE : C_BLACK;
    if (MONO) {
      dev.fillRect(0, headerH, W, midH, col(C_BLACK));
      dev.drawRect(0, headerH, W, midH, col(C_WHITE));
      textAt(4, headerH + 4, label, 1, C_WHITE, C_BLACK);
      textAt(4, headerH + 15, sub, 1, C_WHITE, C_BLACK);
    } else {
      const uint8_t size = (label.length() * 12 <= (unsigned)W - 8) ? 2 : 1;
      dev.fillRect(0, headerH, W, midH, bg);
      textAt(4, headerH + midH / 2 - 12, label, size, fg, bg);
      textAt(4, headerH + midH - 12, sub, 1, fg, bg);
    }
    dirty = true;
  }

  // --- Bawah: laju vs target, sisa, estimasi habis ---
  String l1 = hasWindow ? String("Laju ") + String(lajuMlJam(t), 0) + "/" + String(t.a.targetMlH, 0) + " ml/j"
                        : String("Menunggu data...");
  String l2 = hasWindow ? String("Sisa ") + String(sisaMl(t), 0) + " ml" : String("");
  const float th = tHabisMenit(t);
  String l3 = (hasWindow && !isnan(th)) ? String("Habis ~") + String(th, 0) + " menit" : String("");
  String bottom = l1 + "|" + l2 + "|" + l3;
  if (bottom != lastBottom) {
    lastBottom = bottom;
    dev.fillRect(0, bottomY, W, H - bottomY, col(C_BLACK));
    const uint8_t size = (MONO || H < 200) ? 1 : 2;
    const int lh = 10 * size;
    textAt(2, bottomY + 2, l1, size, C_WHITE, C_BLACK);
    textAt(2, bottomY + 2 + lh, l2, size, C_WHITE, C_BLACK);
    textAt(2, bottomY + 2 + 2 * lh, l3, size, C_WHITE, C_BLACK);
    dirty = true;
  }
  if (dirty) flush();
#else
  (void)t; (void)hasWindow; (void)wifi; (void)mqtt;
#endif
}

}  // namespace display
