// ssm_driver.c
// Bare-metal driver for the Ouroboros SSM AXI-Lite peripheral.

#include "ssm_driver.h"

// ---------------------------------------------------------------------------
// ssm_init
// ---------------------------------------------------------------------------
void ssm_init(u32 base) {
    // Issue a soft-clear: resets the SSM core and latches
    SSM_WR(base, SSM_REG_CTRL, SSM_CTRL_CLEAR);

    // Allow a few cycles for the reset to propagate (~10 cycles at 100 MHz)
    for (volatile int i = 0; i < 200; i++) { /* spin */ }

    u32 status = SSM_RD(base, SSM_REG_STATUS);
    xil_printf("[SSM] Init at 0x%08X  status=0x%02X", base, status);

    if (status & SSM_STATUS_BUSY)
        xil_printf("  WARNING: busy after reset!\r\n");
    else
        xil_printf("  OK\r\n");
}

// ---------------------------------------------------------------------------
// ssm_load_params
// ---------------------------------------------------------------------------
void ssm_load_params(u32 base, const s16 *A, const s16 *B, const s16 *C, int n) {
    if (n > SSM_STATE_DIM) n = SSM_STATE_DIM;

    for (int i = 0; i < n; i++) {
        // Write A[i]
        SSM_WR(base, SSM_REG_PARAM_DATA,
               SSM_PACK_PARAM(A[i], i, SSM_PARAM_SEL_A));
        // Write B[i]
        SSM_WR(base, SSM_REG_PARAM_DATA,
               SSM_PACK_PARAM(B[i], i, SSM_PARAM_SEL_B));
        // Write C[i]
        SSM_WR(base, SSM_REG_PARAM_DATA,
               SSM_PACK_PARAM(C[i], i, SSM_PARAM_SEL_C));
    }
}

// ---------------------------------------------------------------------------
// ssm_run_sequence
// ---------------------------------------------------------------------------
int ssm_run_sequence(u32 base, const s16 *x_in, s16 *y_out, int seq_len) {
    if (seq_len <= 0 || seq_len > SSM_SEQ_LEN)
        return SSM_ERR_BAD_PARAM;

    volatile u32 timeout;

    // 1. Wait if core is somehow still busy from a previous unfinished run
    timeout = SSM_POLL_TIMEOUT;
    while ((SSM_RD(base, SSM_REG_STATUS) & SSM_STATUS_BUSY) && --timeout);
    if (!timeout) {
        xil_printf("[SSM] Timeout waiting for core to become idle\r\n");
        return SSM_ERR_TIMEOUT;
    }

    // 2. Clear done/error latches, counters, and flush both FIFOs
    SSM_WR(base, SSM_REG_CTRL, SSM_CTRL_CLEAR);
    for (volatile int i = 0; i < 50; i++) { /* let soft-reset settle */ }

    // 3. Burst-fill the input FIFO BEFORE starting. Depth is 256 >=
    //    SSM_SEQ_LEN so no full-check is needed. No TOKEN_VALID pulses:
    //    once START is asserted the core's processing_seq path auto-consumes
    //    the FIFO back-to-back (~500 cycles/token) with zero AXI handshakes.
    //    (Tokens must be written before START — the core disarms its
    //    auto-consume mode if it ever sees the FIFO empty after the clear.)
    for (int i = 0; i < seq_len; i++)
        SSM_WR(base, SSM_REG_X_DATA, (u32)(u16)x_in[i]);

    // 4. START: clears hidden state, then processes the whole sequence.
    SSM_WR(base, SSM_REG_CTRL, SSM_CTRL_START);

    // 5. Drain the output FIFO (depth 256) as results appear. After the
    //    pipeline fills, results are produced faster than AXI reads them,
    //    so the Y_EMPTY poll rarely spins more than once per token.
    for (int i = 0; i < seq_len; i++) {
        u32 status;
        timeout = SSM_POLL_TIMEOUT;
        do {
            status = SSM_RD(base, SSM_REG_STATUS);
            if (!--timeout) {
                xil_printf("[SSM] Timeout waiting for y[%d]\r\n", i);
                return SSM_ERR_TIMEOUT;
            }
            if (status & SSM_STATUS_ERROR) {
                xil_printf("[SSM] Core reported ERROR (status=0x%02X)\r\n",
                           status);
                return SSM_ERR_CORE_ERROR;
            }
        } while (status & SSM_STATUS_Y_EMPTY);

        y_out[i] = (s16)(u16)(SSM_RD(base, SSM_REG_Y_DATA) & 0xFFFFu);
    }

    return SSM_OK;
}

// ---------------------------------------------------------------------------
// ssm_get_cycles
// ---------------------------------------------------------------------------
u32 ssm_get_cycles(u32 base) {
    return SSM_RD(base, SSM_REG_CYCLE_COUNT);
}

// ---------------------------------------------------------------------------
// ssm_get_status
// ---------------------------------------------------------------------------
u32 ssm_get_status(u32 base) {
    return SSM_RD(base, SSM_REG_STATUS);
}

// ---------------------------------------------------------------------------
// ssm_get_hidden_state
// ---------------------------------------------------------------------------
void ssm_get_hidden_state(u32 base, s16 *h) {
    for (int i = 0; i < SSM_STATE_DIM; i++) {
        h[i] = (s16)(u16)(SSM_RD(base, SSM_REG_H_DATA_BASE + (i * 4)) & 0xFFFFu);
    }
}
