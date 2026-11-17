// fe.h - audio front end (must stay identical to faultmon/frontend.py; tests/test_fe_c.py compares them)
//   frame of 1024 raw 14-bit codes -> mean removal -> Hann -> |FFT|^2 / 256^2 -> 16 mel bands -> dB re full scale
//   -> q = round((dB + 100) / 0.4) in 0..250
#ifndef FE_H
#define FE_H
#include <stdint.h>
#include "fe_tables.h"

#define FE_Q_MAX 250

void fe_init(void);                                           // once (builds the FFT twiddles)
void fe_frame(const int16_t *codes /* FE_N_FFT */, uint8_t q[FE_N_MELS]);

// Window normalisation = faultmon.frontend.window_u16 (integer arithmetic).  `rows` = n x 16 q values,
// chronological (oldest first), tiled up to t_out rows when n < t_out.  Writes t_out*16 uint16.
void fe_window_u16(const uint8_t *rows, int n, int t_out, uint16_t *out);
#endif
