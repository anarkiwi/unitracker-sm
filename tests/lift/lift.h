#ifndef CGEN_DATA_H
#define CGEN_DATA_H
#include <stdint.h>
#define B0_LEN 24
#define B0_INIT                                                                \
  0x10, 0x00, 0x21, 0x02, 0x11, 0x05, 0xFE, 0x41, 0x03, 0xFF, 0x00, 0x00,      \
      0x16, 0x01, 0x27, 0x02, 0x4E, 0x04, 0x9C, 0x08, 0x05, 0x0B, 0x09, 0x0C
#define R0_ORG 0x00FA
#define R0_LEN 2
#define R0_INIT 0x00, 0x00
#define R1_ORG 0x1100
#define R1_LEN 12
#define R1_INIT                                                                \
  0x02, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
#define R2_ORG 0x1200
#define R2_LEN 4
#define R2_INIT 0x03, 0x01, 0x04, 0x01
#define K_SPEED 0x02
#define CGEN_STORAGE                                                           \
  uint8_t B0[B0_LEN] = {B0_INIT};                                              \
  uint8_t R0[R0_LEN] = {R0_INIT};                                              \
  uint8_t R1[R1_LEN] = {R1_INIT};                                              \
  uint8_t R2[R2_LEN] = {R2_INIT};
#define CGEN_REGIONS R0, R1, R2
#define CGEN_REGIONS_ORG R0_ORG, R1_ORG, R2_ORG
#define CGEN_REGIONS_LEN R0_LEN, R1_LEN, R2_LEN
#define counter0_ORG 0x1100
#define counter0_LEN 2
#define counter0 ((uint8_t *)(R1 + (counter0_ORG - R1_ORG)))
#define pos0_ORG 0x1102
#define pos0_LEN 2
#define pos0 ((uint8_t *)(R1 + (pos0_ORG - R1_ORG)))
#define freq0_lo_ORG 0x1104
#define freq0_lo_LEN 2
#define freq0_lo ((uint8_t *)(R1 + (freq0_lo_ORG - R1_ORG)))
#define freq0_hi_ORG 0x1106
#define freq0_hi_LEN 2
#define freq0_hi ((uint8_t *)(R1 + (freq0_hi_ORG - R1_ORG)))
#define flag0_ORG 0x1108
#define flag0_LEN 2
#define flag0 ((uint8_t *)(R1 + (flag0_ORG - R1_ORG)))
#define array0_ORG 0x110A
#define array0_LEN 2
#define array0 ((uint8_t *)(R1 + (array0_ORG - R1_ORG)))
#define table0_ORG 0x180C
#define table0_LEN 8
#define table0 ((const uint8_t *)(B0 + 12))
#define table1_ORG 0x180E
#define table1_LEN 4
#define table1 ((const uint8_t *)(B0 + 14))
#define O0_0_ORG 0x1800
#define O0_0_LEN 12
#define O0_0 ((const uint8_t *)(B0 + 0))
struct row0 {
  uint8_t f00, f01;
};
#define row0(at) ((struct row0 *)((uintptr_t)(R2 + 0) + (at)))
#define CGEN_IO_INIT io_write(0xD418, 0x0F);
#define word(w, i) ((uint16_t)((uint16_t)w##_hi[i] << 8 | w##_lo[i]))
#define word_set(w, i, x)                                                      \
  do {                                                                         \
    uint16_t w##_x = (x);                                                      \
    w##_lo[i] = (uint8_t)w##_x;                                                \
    w##_hi[i] = (uint8_t)(w##_x >> 8);                                         \
  } while (0)
#define word_at(a, i) ((uint16_t)((a)[i] | (a)[(i) + 1] << 8))
#define data_at(o, a) (o[(uint16_t)((a) - o##_ORG)])
#endif
