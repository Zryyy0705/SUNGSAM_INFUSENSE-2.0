#pragma once
// Dibuat otomatis oleh ml/train_model.ipynb. Jangan diedit manual.
// LogisticRegression multinomial; StandardScaler sudah dilebur ke bobot.
// x: drip_interval_mean, drip_interval_cv, drip_count, flow_drip, weight_slope, flow_ratio, weight_remaining
namespace Eloquent { namespace ML { namespace Port {
class LogisticRegression {
 public:
  int predict(float *x) {
    const int NF = 7, NC = 5;
    static const float W[5][7] = {
      {-0.16166017f, -7.1661907f, -0.04109334f, -0.1369778f, -0.10486312f, 0.042251089f, 0.026623244f},
      {0.17527043f, -1.9893881f, -0.28482794f, -0.94942646f, 0.021167095f, 0.14054152f, 0.03141561f},
      {-0.011652929f, -2.1513355f, 0.29140605f, 0.97135349f, -0.45643479f, -0.15307093f, 0.0030307306f},
      {-0.047489999f, 8.0426238f, 0.0067632719f, 0.02254424f, 0.61076495f, 0.041634676f, 0.027125893f},
      {0.045532661f, 3.2642905f, 0.027751961f, 0.092506537f, -0.070634135f, -0.071356351f, -0.088195477f},
    };
    static const float B[5] = {-2.0574753f, -5.6848821f, -4.3190679f, -3.4107561f, 15.472181f};
    float f[NF];
    for (int j = 0; j < NF; j++) f[j] = x[j];
    if (f[6] > 200.0f) f[6] = 200.0f;  // clip weight_remaining
    int best = 0; float bestScore = 0;
    for (int c = 0; c < NC; c++) {
      float s = B[c];
      for (int j = 0; j < NF; j++) s += W[c][j] * f[j];
      if (c == 0 || s > bestScore) { bestScore = s; best = c; }
    }
    return best;
  }
  const char *idxToLabel(int i) {
    switch (i) {
      case 0: return "Normal";
      case 1: return "LambatOklusi";
      case 2: return "TerlaluCepat";
      case 3: return "Tersendat";
      case 4: return "HampirHabis";
      default: return "?";
    }
  }
};
}}}  // namespace
