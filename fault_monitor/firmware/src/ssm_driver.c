// ssm_driver.c
// Bare-metal driver for the Ouroboros SSM AXI-Lite peripheral.

#include "ssm_driver.h"
#include "xiltimer.h"

ssm_prof_t g_ssm_prof;
int g_ssm_n_active = SSM_STATE_DIM;

void ssm_prof_reset(void) {
    g_ssm_prof.params = g_ssm_prof.feed = g_ssm_prof.wait = g_ssm_prof.drain = 0;
}

#define PROF_BEGIN(v) XTime v; XTime_GetTime(&v)
#define PROF_END(field, v) do { XTime _e; XTime_GetTime(&_e); g_ssm_prof.field += (u64)(_e - (v)); } while (0)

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
// ssm_set_n_active
// ---------------------------------------------------------------------------
int ssm_set_n_active(u32 base, int n) {
    if (n < 1) n = 1;
    if (n > SSM_STATE_DIM) n = SSM_STATE_DIM;
    SSM_WR(base, SSM_REG_N_ACTIVE, (u32)n);
    if ((SSM_RD(base, SSM_REG_N_ACTIVE) & 0x1Fu) == (u32)n) {
        g_ssm_n_active = n;
        return 1;
    }
    g_ssm_n_active = SSM_STATE_DIM;      // no such register: legacy 16-element behaviour
    return 0;
}

// ---------------------------------------------------------------------------
// ssm_load_params
// ---------------------------------------------------------------------------
void ssm_load_params(u32 base, const s16 *A, const s16 *B, const s16 *C, int n) {
    if (n > SSM_STATE_DIM) n = SSM_STATE_DIM;
    if (n > g_ssm_n_active) n = g_ssm_n_active;   // slots beyond N_ACTIVE are never read by the core

    PROF_BEGIN(t_params);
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
    PROF_END(params, t_params);
}

// ---------------------------------------------------------------------------
// ssm_run_sequence
// ---------------------------------------------------------------------------
int ssm_run_sequence(u32 base, const s16 *x_in, s16 *y_out, int seq_len) {
    if (seq_len <= 0 || seq_len > SSM_SEQ_LEN)
        return SSM_ERR_BAD_PARAM;

    volatile u32 timeout;
    PROF_BEGIN(t_feed);

    // 1. Wait if core is somehow still busy from a previous unfinished run
    timeout = SSM_POLL_TIMEOUT;
    while ((SSM_RD(base, SSM_REG_STATUS) & SSM_STATUS_BUSY) && --timeout);
    if (!timeout) {
        xil_printf("[SSM] Timeout waiting for core to become idle\r\n");
        return SSM_ERR_TIMEOUT;
    }

    // 2. Clear done/error latches and counters from any previous run
    SSM_WR(base, SSM_REG_CTRL, SSM_CTRL_CLEAR);

    // 3. Feed input FIFO with all tokens
    //    The input FIFO is 256-deep; SSM_SEQ_LEN=256 fits without blocking,
    //    but we still poll x_fifo_full defensively.
    for (int i = 0; i < seq_len; i++) {
        // Busy-wait if FIFO is full (should never happen for seq_len ≤ 196)
        timeout = SSM_POLL_TIMEOUT;
        while ((SSM_RD(base, SSM_REG_STATUS) & SSM_STATUS_X_FULL) && --timeout);
        if (!timeout) {
            xil_printf("[SSM] Timeout filling input FIFO at token %d\r\n", i);
            return SSM_ERR_TIMEOUT;
        }
        SSM_WR(base, SSM_REG_X_DATA, (u32)(u16)x_in[i]);
    }

    PROF_END(feed, t_feed);

    // 4. Start the SSM
    PROF_BEGIN(t_wait);
    SSM_WR(base, SSM_REG_CTRL, SSM_CTRL_START);

    // 5. Poll until DONE or ERROR
    timeout = SSM_POLL_TIMEOUT;
    u32 status;
    do {
        status = SSM_RD(base, SSM_REG_STATUS);
        if (!--timeout) {
            xil_printf("[SSM] Timeout waiting for DONE\r\n");
            return SSM_ERR_TIMEOUT;
        }
    } while (!(status & (SSM_STATUS_DONE | SSM_STATUS_ERROR)));

    if (status & SSM_STATUS_ERROR) {
        xil_printf("[SSM] Core reported ERROR (status=0x%02X)\r\n", status);
        return SSM_ERR_CORE_ERROR;
    }

    PROF_END(wait, t_wait);

    // 6. Drain output FIFO
    PROF_BEGIN(t_drain);
    for (int i = 0; i < seq_len; i++) {
        // Wait until output FIFO has data
        timeout = SSM_POLL_TIMEOUT;
        while ((SSM_RD(base, SSM_REG_STATUS) & SSM_STATUS_Y_EMPTY) && --timeout);
        if (!timeout) {
            xil_printf("[SSM] Timeout draining output FIFO at token %d\r\n", i);
            return SSM_ERR_TIMEOUT;
        }
        // Y_DATA read pops one token (one-cycle FIFO read in the AXI wrapper)
        y_out[i] = (s16)(u16)(SSM_RD(base, SSM_REG_Y_DATA) & 0xFFFFu);
    }
    PROF_END(drain, t_drain);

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
