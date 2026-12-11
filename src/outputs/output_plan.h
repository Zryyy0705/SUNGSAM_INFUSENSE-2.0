#pragma once
// Menerjemahkan AlarmState -> level LED/buzzer/relay pada waktu tertentu (tabel 2.1).
// Murni C++ supaya pola kedip/beep bisa dites tanpa hardware.

#include "../alarm/alarm_manager.h"

struct OutputPlan {
  bool green = false;
  bool yellow = false;
  bool red = false;
  bool buzzer = false;
  bool relay = false;
};

OutputPlan planOutputs(const AlarmState& s, uint32_t nowMs);
