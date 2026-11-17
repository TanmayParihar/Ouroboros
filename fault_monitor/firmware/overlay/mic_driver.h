// mic_driver.h - the MAX9814 / XADC sample FIFO (rtl/mic_axi_core.v) as seen from the ARM
#ifndef MIC_DRIVER_H
#define MIC_DRIVER_H
#include <stdint.h>

#define MIC_ID_VALUE   0x4D490001u

int      mic_present(void);                      // 1 if the bitstream has the microphone block
void     mic_start(int ramp_test);               // clear + enable (ramp_test: counter instead of audio)
void     mic_stop(void);
uint32_t mic_count(void);                        // samples waiting in the FIFO
int      mic_read(int16_t *out, int max);        // pops up to max samples (14-bit codes, DC ~ 8192); returns how many
int      mic_alive(void);                        // the XADC delivered a sample within the last ~5 ms
uint32_t mic_overruns(void);
uint32_t mic_peak(void);
#endif
