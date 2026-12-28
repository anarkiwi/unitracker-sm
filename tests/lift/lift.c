#include "lift.h"
#include <stdint.h>
uint8_t io_read(uint16_t a);
void io_write(uint16_t a, uint8_t v);
__attribute__((noreturn, leaf)) void trap(uint16_t k);
#define SID_V_FREQ_LO(k) (0xD400 + 7 * (k))
#define SID_V_CTRL(k) (0xD404 + 7 * (k))
enum { S_GATE = 0x01, S_SAW = 0x20 };
CGEN_STORAGE
uint8_t S_100 = 0x40;
static uint8_t rv0;
static const uint8_t K0[] = {0, 7};
static const uint16_t starts[] = {0x1800, 0x1806};
static const uint8_t *const parts[] = {R2, R0};
void cgen_init(void) { CGEN_IO_INIT }
static uint8_t f1(uint8_t v1, uint8_t v2) {
  uint8_t v3 = parts[v1 & 1][v2 & 1];
  if (v3 == 0 || (v1 != 0 && v2 > 1)) {
    return 0;
  }
  return v3 + sizeof starts / sizeof *starts;
}
static void cgen_play_update(uint8_t v3, uint8_t v8) {
  switch (v8 & 3) {
  case 0:
    flag0[v3] = flag0[v3] ^ 0xFF;
    break;
  case 1:
    array0[v3] += row0(2 * v3)->f01;
  case 2:
    array0[v3]--;
    break;
  default:
    array0[v3] = (int8_t)v8 < 0 ? S_SAW : S_GATE | S_SAW;
  }
}
static void cgen_play_step(uint8_t v3) {
  uint8_t v4 = pos0[v3];
  uint16_t v5 = starts[v3];
  for (;;) {
    uint8_t v6 = data_at(O0_0, v5 + v4);
    if (v6 == 0xFF) {
      v4 = 0;
      ++S_100;
      continue;
    }
    if (v6 == 0xFE) {
      v4 = v4 + 1;
      rv0 = f1(v3, v4);
      goto L1;
    }
    uint8_t v7 = data_at(O0_0, v5 + (v4 + 1));
    word_set(freq0, v3,
             word_at(table0, 2 * (v7 & 3)) + (rv0 = table1[v7 & 3], v6));
    cgen_play_update(v3, v6);
    io_write(SID_V_CTRL(0) + K0[v3], array0[v3] | S_GATE);
    v4 = v4 + 2;
    break;
  }
L1:;
  pos0[v3] = v4;
  counter0[v3] = row0(2 * v3)->f00;
}
void cgen_play(uint8_t a) {
  (void)a;
  if ((int8_t)--R0[0] >= 0) {
    return;
  }
  R0[0] = K_SPEED;
  for (uint8_t v3 = 0; v3 != 2; v3++) {
    uint8_t v9 = counter0[v3];
    while (v9 != 0 && K0[v3] < 0x80) {
      v9 = v9 - 1;
      if (v9 == 1) {
        break;
      }
    }
    do {
      counter0[v3] = v9;
    } while (0);
    if (v9 == 0) {
      cgen_play_step(v3);
    }
    uint16_t v10 = word(freq0, v3) + (flag0[v3] ? rv0 : io_read(0xD41B));
    io_write(SID_V_FREQ_LO(0) + K0[v3], v10);
    io_write(SID_V_FREQ_LO(0) + K0[v3] + 1, v10 >> 8);
  }
  io_write(0xD418, S_100 & 0xF);
}
#include "driver.h"
void tune_init(uint8_t song) {
  (void)song;
  cgen_init();
}
void tune_play(void) { cgen_play(0); }
