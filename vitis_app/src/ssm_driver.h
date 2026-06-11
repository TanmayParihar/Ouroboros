// ssm_driver.h
// Bare-metal driver for the Ouroboros SSM AXI-Lite peripheral.
//
// Register map (matches ssm_axi_wrapper.sv):
//   0x00  CTRL        W    bit[0]=start (W1P), bit[1]=clear (W1P)
//   0x04  STATUS      R    bit[0]=busy  bit[1]=done  bit[2]=error
//                          bit[3]=x_fifo_full  bit[4]=y_fifo_empty
//   0x08  X_DATA      W    [15:0] one Q4.12 token → input FIFO
//   0x0C  Y_DATA      R    [15:0] one Q4.12 token ← output FIFO
//   0x10  PARAM_DATA  W    [15:0]=data  [19:16]=addr  [21:20]=sel
//   0x14  SEQ_COUNT   R    tokens consumed since last start
//   0x18  CYCLE_COUNT R    clock cycles from start to done/error

#ifndef SSM_DRIVER_H
#define SSM_DRIVER_H

#include "xil_types.h"
#include "xil_io.h"
#include "xil_printf.h"

// ---------------------------------------------------------------------------
// AXI base address  (must match the address assigned in create_bd.tcl)
// ---------------------------------------------------------------------------
#define SSM_BASE_ADDR         0x43C00000u

// ---------------------------------------------------------------------------
// Register offsets (byte)
// ---------------------------------------------------------------------------
#define SSM_REG_CTRL          0x00u
#define SSM_REG_STATUS        0x04u
#define SSM_REG_X_DATA        0x08u
#define SSM_REG_Y_DATA        0x0Cu
#define SSM_REG_PARAM_DATA    0x10u
#define SSM_REG_SEQ_COUNT     0x14u
#define SSM_REG_CYCLE_COUNT   0x18u
#define SSM_REG_H_DATA_BASE   0x40u  // 0x40..0x7F: hidden state h[0..15]

// ---------------------------------------------------------------------------
// CTRL bit-fields
// ---------------------------------------------------------------------------
#define SSM_CTRL_START        (1u << 0)   // write-1-to-pulse: begin processing
#define SSM_CTRL_CLEAR        (1u << 1)   // write-1-to-pulse: soft-reset core
#define SSM_CTRL_TOKEN_VALID  (1u << 2)   // write-1-to-pulse: process one token

// ---------------------------------------------------------------------------
// STATUS bit-fields
// ---------------------------------------------------------------------------
#define SSM_STATUS_BUSY       (1u << 0)
#define SSM_STATUS_DONE       (1u << 1)   // sticky; cleared by CTRL_CLEAR
#define SSM_STATUS_ERROR      (1u << 2)   // sticky; cleared by CTRL_CLEAR
#define SSM_STATUS_X_FULL     (1u << 3)
#define SSM_STATUS_Y_EMPTY    (1u << 4)

// ---------------------------------------------------------------------------
// PARAM_DATA field encoding
//   word = (data & 0xFFFF) | ((addr & 0xF) << 16) | ((sel & 0x3) << 20)
// ---------------------------------------------------------------------------
#define SSM_PARAM_SEL_A       0u
#define SSM_PARAM_SEL_B       1u
#define SSM_PARAM_SEL_C       2u

#define SSM_PACK_PARAM(data, addr, sel) \
    (((u32)(u16)(data)) | (((u32)(addr) & 0xFu) << 16) | (((u32)(sel) & 0x3u) << 20))

// ---------------------------------------------------------------------------
// Hardware constants (must match fixed_point_pkg.sv)
// ---------------------------------------------------------------------------
#define SSM_STATE_DIM         16    // N — number of hidden states
#define SSM_SEQ_LEN           196   // SEQ_LEN — maximum tokens per sequence

// ---------------------------------------------------------------------------
// Driver timeouts  (cycles at 100 MHz fabric clock)
// ---------------------------------------------------------------------------
// Worst-case cycles per sequence:
//   16 clear + (9 disc + 128 recur + 68 output + ~30 overhead) × 196 ≈ 45k
// Add generous margin for full FIFO + polling overhead.
#define SSM_POLL_TIMEOUT      20000000u   // 200 ms @ 100 MHz

// ---------------------------------------------------------------------------
// Return codes
// ---------------------------------------------------------------------------
#define SSM_OK                0
#define SSM_ERR_TIMEOUT       1
#define SSM_ERR_CORE_ERROR    2
#define SSM_ERR_BAD_PARAM     3

// ---------------------------------------------------------------------------
// Register accessors
// ---------------------------------------------------------------------------
#define SSM_RD(base, off)         Xil_In32 ((base) + (off))
#define SSM_WR(base, off, val)    Xil_Out32((base) + (off), (val))


// ===========================================================================
// API
// ===========================================================================

/**
 * ssm_init() — Soft-reset the SSM and verify it is idle.
 *
 * Must be called once at startup, after the bitstream has been loaded and
 * before any ssm_load_params / ssm_run_sequence calls.
 *
 * @base : AXI base address (SSM_BASE_ADDR)
 */
void ssm_init(u32 base);

/**
 * ssm_load_params() — Write A, B, C parameter vectors into the SSM BRAMs.
 *
 * Each array must contain exactly @n elements in Q2.14 format (int16_t).
 * The hardware stores one scalar per state element i = 0..n-1.
 *
 * Writes are issued as three consecutive PARAM_DATA writes per element
 * (one for A[i], one for B[i], one for C[i]).
 *
 * @base : AXI base address
 * @A    : A parameter array [n]  Q2.14
 * @B    : B parameter array [n]  Q2.14
 * @C    : C parameter array [n]  Q2.14
 * @n    : number of elements (clamped to SSM_STATE_DIM if larger)
 */
void ssm_load_params(u32 base, const s16 *A, const s16 *B, const s16 *C, int n);

/**
 * ssm_run_sequence() — Feed seq_len Q4.12 tokens and collect outputs.
 *
 * Sequence of operations:
 *   1. Soft-clear to reset done/error latches from any previous run.
 *   2. Write all @seq_len tokens to the input FIFO.
 *   3. Assert START.
 *   4. Poll STATUS until DONE or ERROR (with timeout).
 *   5. Drain the output FIFO into @y_out.
 *
 * @base    : AXI base address
 * @x_in   : input token array [seq_len]  Q4.12
 * @y_out  : output token array [seq_len] Q4.12 — caller must allocate
 * @seq_len: token count (≤ SSM_SEQ_LEN)
 *
 * Returns SSM_OK on success, SSM_ERR_* on failure.
 */
int ssm_run_sequence(u32 base, const s16 *x_in, s16 *y_out, int seq_len);

/**
 * ssm_get_cycles() — Read the CYCLE_COUNT register.
 *
 * Valid after ssm_run_sequence() returns SSM_OK.
 * Value = fabric clock cycles from START pulse to DONE pulse.
 * Divide by FCLK_HZ (100e6) to get seconds.
 */
u32 ssm_get_cycles(u32 base);

/**
 * ssm_get_status() — Read the raw STATUS register.
 */
u32 ssm_get_status(u32 base);

/**
 * ssm_get_hidden_state() — Read back the internal state h[0..15].
 * @base : AXI base address
 * @h    : array [16] to store the result
 */
void ssm_get_hidden_state(u32 base, s16 *h);

#endif // SSM_DRIVER_H
