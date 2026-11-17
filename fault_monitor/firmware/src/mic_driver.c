#include "mic_driver.h"
#include "xil_io.h"
#include "xparameters.h"

#ifdef XPAR_MIC_AXI_0_BASEADDR
#define MIC_BASE XPAR_MIC_AXI_0_BASEADDR
#else
#define MIC_BASE 0x43C10000u                     // address assigned by rtl/add_mic_to_bd.tcl
#endif
#define R_CTRL 0x00u
#define R_STAT 0x04u
#define R_DATA 0x08u
#define R_CNT  0x0Cu
#define R_OVR  0x10u
#define R_PEAK 0x14u
#define R_ID   0x1Cu

int mic_present(void) { return Xil_In32(MIC_BASE + R_ID) == MIC_ID_VALUE; }

void mic_start(int ramp_test) {
    Xil_Out32(MIC_BASE + R_CTRL, 0x2u);                                  // clear
    Xil_Out32(MIC_BASE + R_CTRL, 0x1u | (ramp_test ? 0x4u : 0u));        // enable
}

void mic_stop(void) { Xil_Out32(MIC_BASE + R_CTRL, 0x0u); }
uint32_t mic_count(void) { return Xil_In32(MIC_BASE + R_CNT); }
int mic_alive(void) { return (int)(Xil_In32(MIC_BASE + R_STAT) & 1u); }
uint32_t mic_overruns(void) { return Xil_In32(MIC_BASE + R_OVR); }
uint32_t mic_peak(void) { return Xil_In32(MIC_BASE + R_PEAK); }

int mic_read(int16_t *out, int max) {
    int n = 0;
    while (n < max) {
        const uint32_t v = Xil_In32(MIC_BASE + R_DATA);
        if (v & 0x80000000u) break;                                      // empty
        out[n++] = (int16_t)(v & 0x3FFFu);
    }
    return n;
}
