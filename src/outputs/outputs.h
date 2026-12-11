#pragma once
// Penulis pin LED, buzzer, relay.
#include "output_plan.h"

namespace outputs {
void begin();
void selfTest();               // LED berurutan + 1 beep saat boot (uji T1)
void apply(const OutputPlan& p);
}  // namespace outputs
