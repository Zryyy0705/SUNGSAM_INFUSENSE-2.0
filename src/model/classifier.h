#pragma once
// Slot model ML. Fahrian/Miftah cukup menaruh file hasil micromlgen di src/model/model.h,
// lalu classify() otomatis memakainya. Sebelum model ada, kelas diambil dari simulasi
// atau dipaksa lewat Serial ('0'..'4').

#include "types.h"

namespace classifier {
Prediction classify(const FeatureWindow& f);
bool hasModel();
void force(int cls);           // -1 = matikan paksaan
int forced();
void setFallback(InfusClass c); // dipakai mode simulasi
}  // namespace classifier
