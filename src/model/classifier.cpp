#include <Arduino.h>
#include "classifier.h"

// micromlgen menghasilkan class seperti Eloquent::ML::Port::RandomForest / DecisionTree
// dengan method int predict(float *x). Ganti MODEL_CLASS lewat build_flags kalau beda.
#if __has_include("model.h")
#include "model.h"
#define HAS_MODEL 1
#ifndef MODEL_CLASS
#define MODEL_CLASS Eloquent::ML::Port::RandomForest
#endif
static MODEL_CLASS model;
#else
#define HAS_MODEL 0
#endif

namespace classifier {

static volatile int forcedCls = -1;
static volatile uint8_t fallbackCls = (uint8_t)InfusClass::Normal;

bool hasModel() { return HAS_MODEL; }
void force(int cls) { forcedCls = (cls >= 0 && cls < NUM_CLASSES) ? cls : -1; }
int forced() { return forcedCls; }
void setFallback(InfusClass c) { fallbackCls = (uint8_t)c; }

Prediction classify(const FeatureWindow& f) {
  Prediction p;
  if (forcedCls >= 0) {
    p.cls = (InfusClass)forcedCls;
    return p;  // conf NAN: kelas dummy, bukan dari model
  }
#if HAS_MODEL
  float x[NUM_FEATURES];
  featuresToArray(f, x);
  const int y = model.predict(x);
  if (y >= 0 && y < NUM_CLASSES) {
    p.cls = (InfusClass)y;
    // TODO(Fahrian/Miftah): isi p.conf kalau model bisa memberi proporsi vote.
    return p;
  }
#else
  (void)f;
#endif
  p.cls = (InfusClass)fallbackCls;
  return p;
}

}  // namespace classifier
