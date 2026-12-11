#pragma once
#include "types.h"

// Kelas model -> diagnosis (nama field "diagnosis" di payload)
inline Diagnosis diagnosisFromClass(InfusClass c) {
  switch (c) {
    case InfusClass::Normal:       return Diagnosis::NORMAL;
    case InfusClass::LambatOklusi: return Diagnosis::LAMBAT_OKLUSI;
    case InfusClass::TerlaluCepat: return Diagnosis::TERLALU_CEPAT;
    case InfusClass::Tersendat:    return Diagnosis::TERSENDAT;
    case InfusClass::HampirHabis:  return Diagnosis::HAMPIR_HABIS;
  }
  return Diagnosis::NORMAL;
}

// Tabel 2.1 rancangan. Prioritas mengikuti IEC 60601-2-24:
// oklusi & overinfusion = high (BAHAYA), menjelang habis = low (WASPADA).
inline Severity severityOf(Diagnosis d) {
  switch (d) {
    case Diagnosis::NORMAL:            return Severity::NORMAL;
    case Diagnosis::TERSENDAT:         return Severity::WASPADA;
    case Diagnosis::HAMPIR_HABIS:      return Severity::WASPADA;
    case Diagnosis::SENSOR_BERMASALAH: return Severity::WASPADA;
    case Diagnosis::LAMBAT_OKLUSI:     return Severity::BAHAYA;
    case Diagnosis::TERLALU_CEPAT:     return Severity::BAHAYA;
  }
  return Severity::NORMAL;
}

inline const char* diagnosisName(Diagnosis d) {
  switch (d) {
    case Diagnosis::NORMAL:            return "NORMAL";
    case Diagnosis::LAMBAT_OKLUSI:     return "LAMBAT_OKLUSI";
    case Diagnosis::TERLALU_CEPAT:     return "TERLALU_CEPAT";
    case Diagnosis::TERSENDAT:         return "TERSENDAT";
    case Diagnosis::HAMPIR_HABIS:      return "HAMPIR_HABIS";
    case Diagnosis::SENSOR_BERMASALAH: return "SENSOR_BERMASALAH";
  }
  return "NORMAL";
}

// Teks pendek untuk layar
inline const char* diagnosisLabel(Diagnosis d) {
  switch (d) {
    case Diagnosis::NORMAL:            return "NORMAL";
    case Diagnosis::LAMBAT_OKLUSI:     return "LAMBAT/OKLUSI";
    case Diagnosis::TERLALU_CEPAT:     return "TERLALU CEPAT";
    case Diagnosis::TERSENDAT:         return "TERSENDAT";
    case Diagnosis::HAMPIR_HABIS:      return "HAMPIR HABIS";
    case Diagnosis::SENSOR_BERMASALAH: return "CEK SENSOR";
  }
  return "NORMAL";
}

inline const char* severityName(Severity s) {
  switch (s) {
    case Severity::NORMAL:  return "NORMAL";
    case Severity::WASPADA: return "WASPADA";
    case Severity::BAHAYA:  return "BAHAYA";
  }
  return "NORMAL";
}
