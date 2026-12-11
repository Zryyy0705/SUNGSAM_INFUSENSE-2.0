#include "output_plan.h"
#include "config.h"

OutputPlan planOutputs(const AlarmState& s, uint32_t nowMs) {
  OutputPlan o;
  if (s.initializing) {
    o.green = (nowMs / 500) % 2 == 0;  // hijau kedip = menyiapkan
    return o;
  }

  switch (s.severity) {
    case Severity::NORMAL:
      o.green = true;
      break;
    case Severity::WASPADA:
      o.yellow = true;
      o.buzzer = !s.acked && (nowMs % BEEP_WASPADA_PERIOD) < BEEP_WASPADA_ON_MS;  // berdenyut lambat
      break;
    case Severity::BAHAYA:
      o.red = true;
      o.buzzer = !s.acked;  // kontinu
      break;
  }
  o.relay = s.relay;
  return o;
}
