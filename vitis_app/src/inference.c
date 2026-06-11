// inference.c
// Full Mamba inference pipeline implementation.
//
// Computation on ARM Cortex-A9 (float32 via FPU) except SSM recurrence
// which is offloaded to the PL hardware via the AXI-Lite interface.

#include "inference.h"
#include "xil_printf.h"
#include "xiltimer.h"
#include <string.h>
#include <math.h>

// ---------------------------------------------------------------------------
// Instrumentation switches
//   INF_DBG_VERBOSE 1 : per-channel parameter/output dumps (slow! ~130 UART
//                       lines per image — inflates total latency a lot)
//   INF_PERF_REPORT 1 : per-stage latency breakdown + SSM throughput stats
// ---------------------------------------------------------------------------
#define INF_DBG_VERBOSE  0
#define INF_PERF_REPORT  1

#define TICKS_PER_US (COUNTS_PER_SECOND / 1000000ULL)
static inline u32 ticks_to_us(u64 ticks) { return (u32)(ticks / TICKS_PER_US); }

// ---------------------------------------------------------------------------
// Static scratch buffers (avoid heap; sizes are compile-time constants)
// All 2-D arrays are stored flat (row-major).
// ---------------------------------------------------------------------------

// Patch embeddings and per-layer activations: (seq_len, d_model)
static float g_feat[INF_MAX_SEQ * INF_MAX_D_MODEL];

// Input-projection output: (seq_len, 2*d_inner)
static float g_xz[INF_MAX_SEQ * INF_MAX_2DINNER];

// Post-Conv1D activation: (seq_len, d_inner)
static float g_xconv[INF_MAX_SEQ * INF_MAX_D_INNER];

// SSM output per channel (one channel at a time): (seq_len,)
static s16   g_ssm_in [INF_MAX_SEQ];
static s16   g_ssm_out[INF_MAX_SEQ];

// Gated SSM output: (seq_len, d_inner)
static float g_yssm[INF_MAX_SEQ * INF_MAX_D_INNER];

// Classification logits: (num_classes,)
static float g_logits[INF_MAX_CLASSES];

// Global average-pooled feature: (d_model,)
static float g_pooled[INF_MAX_D_MODEL];

// ---------------------------------------------------------------------------
// Convenience index macros
// ---------------------------------------------------------------------------
#define FEAT(t, d)     g_feat  [(t) * dm + (d)]
#define XZ(t, d)       g_xz    [(t) * d2i + (d)]
#define XCONV(t, c)    g_xconv [(t) * di + (c)]
#define YSSM(t, c)     g_yssm  [(t) * di + (c)]

// ---------------------------------------------------------------------------
// Linear layer: out[o] = sum_i(w[i*out_size + o] * in[i]) + b[o]
// Weight layout: row = input, col = output  →  w has shape (in_size, out_size)
// ---------------------------------------------------------------------------
static void linear(const float *in, int in_size,
                   const float *w, const float *b,
                   float *out, int out_size) {
    for (int o = 0; o < out_size; o++) {
        float acc = b ? b[o] : 0.0f;
        for (int i = 0; i < in_size; i++)
            acc += in[i] * w[i * out_size + o];
        out[o] = acc;
    }
}

// ---------------------------------------------------------------------------
// Depthwise Conv1D (causal, zero-padded on the left):
//   out[t, c] = sum_{k=0}^{K-1}  w[c, k] * x[t - k, c]  +  b[c]
//   t runs left-to-right; token index 0 is the start of the sequence.
//   w has shape (d_inner, conv_kernel), stored flat as w[c * K + k].
//
//   @in_stride is the stride (in floats) between consecutive tokens of @x.
//   Callers that read from the interleaved (x,z) buffer pass 2*d_inner here;
//   callers with a contiguous (seq_len, d_inner) buffer pass d_inner.
//
//   The output buffer @out is always contiguous with stride d_inner.
//
//   NOTE on weight convention: the PyTorch trainer uses nn.Conv1d with
//   padding=(kernel-1) and then trims to the first L outputs. That cross-
//   correlation flips the kernel relative to the causal form written above,
//   so quantize_export.py reverses the kernel along k before writing
//   conv_w.bin. This function therefore receives weights already oriented
//   for the w[c*K + k] * x[t-k] indexing used here.
// ---------------------------------------------------------------------------
static void conv1d_depthwise(const float *x, int seq_len, int d_inner,
                              int in_stride,
                              const float *w, const float *b,
                              int kernel, float *out) {
    for (int t = 0; t < seq_len; t++) {
        for (int c = 0; c < d_inner; c++) {
            float acc = b[c];
            for (int k = 0; k < kernel; k++) {
                int src_t = t - k;   // causal: look back k steps
                float val = (src_t >= 0) ? x[src_t * in_stride + c] : 0.0f;
                acc += val * w[c * kernel + k];
            }
            out[t * d_inner + c] = acc;
        }
    }
}

// ---------------------------------------------------------------------------
// Layer normalisation (RMS variant — no mean subtraction, simpler to implement
// in fixed-point on MCU; adequate for demo inference accuracy)
//   y[i] = x[i] / sqrt(mean(x²) + eps)
// ---------------------------------------------------------------------------
static void rms_norm(float *x, int n, float eps) {
    float mean_sq = 0.0f;
    for (int i = 0; i < n; i++) mean_sq += x[i] * x[i];
    float scale = 1.0f / sqrtf(mean_sq / (float)n + eps);
    for (int i = 0; i < n; i++) x[i] *= scale;
}

static void ssm_run_channel_sw(const s16 *A_row,
                               const s16 *B_row,
                               const s16 *C_row,
                               const float *x_seq,
                               int seq_len,
                               int stride,
                               float *y_seq) {
    float h = 0.0f;
    float A = q214_to_float(A_row[0]);
    float B = q214_to_float(B_row[0]);
    float C = q214_to_float(C_row[0]);

    for (int tok = 0; tok < seq_len; tok++) {
        float x_t = x_seq[tok * stride];
        float delta = log1pf(expf(-fabsf(x_t))) + fmaxf(x_t, 0.0f);
        float a_bar = expf(A * delta);
        float b_bar = delta * B;
        h = a_bar * h + (b_bar * x_t);
        y_seq[tok] = C * h;
    }
}

#if INF_SSM_BACKEND == INF_SSM_BACKEND_HW
static int ssm_run_channel_hw(u32 ssm_base,
                              const s16 *A_row,
                              const s16 *B_row,
                              const s16 *C_row,
                              const float *x_seq,
                              int seq_len,
                              int stride,
                              float *y_seq,
                              u32 *cycle_accum) {
// ssm_load_params expects Q2.14 — the RTL (ssm_datapath.sv) performs
 // the Q2.14 → Q4.12 conversion (>>> 2) internally when reading the BRAMs.
 // Pass the raw Q2.14 values directly; no pre-conversion needed here.
#if INF_DBG_VERBOSE
 xil_printf("[DBG] SSM params A[0]=%d(0x%04X) B[0]=%d(0x%04X) C[0]=%d(0x%04X)\r\n",
  (int)A_row[0], (u16)(u16)A_row[0],
  (int)B_row[0], (u16)(u16)B_row[0],
  (int)C_row[0], (u16)(u16)C_row[0]);
#endif
 ssm_load_params(ssm_base, A_row, B_row, C_row, SSM_STATE_DIM);

 for (int tok = 0; tok < seq_len; tok++)
 g_ssm_in[tok] = float_to_q412(x_seq[tok * stride]);

#if INF_DBG_VERBOSE
 xil_printf("[DBG] x_seq Q4.12: x[0]=%d(0x%04X) x[1]=%d(0x%04X) x[2]=%d(0x%04X) ...\r\n",
  (int)g_ssm_in[0], (u16)g_ssm_in[0],
  (int)g_ssm_in[1], (u16)g_ssm_in[1],
  (int)g_ssm_in[2], (u16)g_ssm_in[2]);
#endif

 if (ssm_run_sequence(ssm_base, g_ssm_in, g_ssm_out, seq_len) != SSM_OK)
 return SSM_ERR_CORE_ERROR;

#if INF_DBG_VERBOSE
 // TEST 1: Print internal state h after the full sequence (for ch 0)
 if (cycle_accum && *cycle_accum == ssm_get_cycles(ssm_base)) {
     s16 h_debug[SSM_STATE_DIM];
     ssm_get_hidden_state(ssm_base, h_debug);
     xil_printf("[DBG] HW h state: ");
     for(int i=0; i<8; i++) xil_printf("h[%d]=%d ", i, (int)h_debug[i]);
     xil_printf("\r\n");
 }

 // TEST 2: Compare 1 step (token 0) with CPU reference
 if (cycle_accum && *cycle_accum == ssm_get_cycles(ssm_base)) {
     float h_sw = 0.0f;
     float A_sw = q214_to_float(A_row[0]);
     float B_sw = q214_to_float(B_row[0]);
     float C_sw = q214_to_float(C_row[0]);
     float x0 = x_seq[0];
     float delta = log1pf(expf(-fabsf(x0))) + fmaxf(x0, 0.0f);
     float a_bar = expf(A_sw * delta);
     float b_bar = delta * B_sw;
     h_sw = a_bar * 0.0f + (b_bar * x0); // step 0
     float y0_sw = C_sw * h_sw;

     xil_printf("[DBG] TEST 2: Step 0 comparison\r\n");
     xil_printf("[DBG] SW: delta=%.4f a_bar=%.4f b_bar=%.4f h0=%.4f y0=%.4f\r\n",
                delta, a_bar, b_bar, h_sw, y0_sw);
     xil_printf("[DBG] HW: y0=%.4f (raw 0x%04X)\r\n",
                q412_to_float(g_ssm_out[0]), (u16)g_ssm_out[0]);
 }
#endif

 if (cycle_accum) *cycle_accum += ssm_get_cycles(ssm_base);

#if INF_DBG_VERBOSE
 xil_printf("[DBG] HW SSM cycles=%u\r\n", ssm_get_cycles(ssm_base));
 xil_printf("[DBG] HW y[0]=%d(0x%04X) y[1]=%d(0x%04X) y[2]=%d(0x%04X) ... y[5]=%d(0x%04X)\r\n",
  (int)g_ssm_out[0], (u16)g_ssm_out[0],
  (int)g_ssm_out[1], (u16)g_ssm_out[1],
  (int)g_ssm_out[2], (u16)g_ssm_out[2],
  (int)g_ssm_out[5], (u16)g_ssm_out[5]);
#endif

 for (int tok = 0; tok < seq_len; tok++)
 y_seq[tok] = q412_to_float(g_ssm_out[tok]);

 return SSM_OK;
}
#endif

// ===========================================================================
// model_load_weights
// ===========================================================================
int model_load_weights(model_t *m) {
    char path[64];
    int  rc;
    const model_config_t *c = &m->cfg;
    int nl  = (int)c->num_layers;
    int dm  = (int)c->d_model;
    int di  = (int)c->d_inner;
    int pd  = (int)c->patch_dim;
    int nc  = (int)c->num_classes;
    int d2i = 2 * di;
    int ck  = (int)c->conv_kernel;

    xil_printf("[INF] Loading weights from SD...\r\n");

    // ---- Patch embedding ----
    rc = sd_load_f32("0:/weights/patch_embed_w.bin", m->pe_w, (u32)(pd * dm));
    if (rc) return rc;
    rc = sd_load_f32("0:/weights/patch_embed_b.bin", m->pe_b, (u32)dm);
    if (rc) return rc;

    // ---- Per-layer ----
    for (int l = 0; l < nl; l++) {
        // in_proj
        sd_layer_path(path, l, "in_proj_w.bin");
        rc = sd_load_f32(path, m->ip_w[l], (u32)(dm * d2i));
        if (rc) return rc;
        sd_layer_path(path, l, "in_proj_b.bin");
        rc = sd_load_f32(path, m->ip_b[l], (u32)d2i);
        if (rc) return rc;

        // conv
        sd_layer_path(path, l, "conv_w.bin");
        rc = sd_load_f32(path, m->cv_w[l], (u32)(di * ck));
        if (rc) return rc;
        sd_layer_path(path, l, "conv_b.bin");
        rc = sd_load_f32(path, m->cv_b[l], (u32)di);
        if (rc) return rc;

        // out_proj
        sd_layer_path(path, l, "out_proj_w.bin");
        rc = sd_load_f32(path, m->op_w[l], (u32)(di * dm));
        if (rc) return rc;
        sd_layer_path(path, l, "out_proj_b.bin");
        rc = sd_load_f32(path, m->op_b[l], (u32)dm);
        if (rc) return rc;

        // SSM params  (Q2.14 int16)
        sd_layer_path(path, l, "A.bin");
        rc = sd_load_s16(path, &m->ssm_A[l][0][0], (u32)(di * SSM_STATE_DIM));
        if (rc) return rc;
        sd_layer_path(path, l, "B.bin");
        rc = sd_load_s16(path, &m->ssm_B[l][0][0], (u32)(di * SSM_STATE_DIM));
        if (rc) return rc;
        sd_layer_path(path, l, "C.bin");
        rc = sd_load_s16(path, &m->ssm_C[l][0][0], (u32)(di * SSM_STATE_DIM));
        if (rc) return rc;

        xil_printf("  layer %d loaded\r\n", l);
    }

    // ---- Classification head ----
    rc = sd_load_f32("0:/weights/cls_head_w.bin", m->ch_w, (u32)(dm * nc));
    if (rc) return rc;
    rc = sd_load_f32("0:/weights/cls_head_b.bin", m->ch_b, (u32)nc);
    if (rc) return rc;

    xil_printf("[INF] All weights loaded OK\r\n");
    return 0;
}

// ===========================================================================
// run_inference
// ===========================================================================
void run_inference(const model_t *m,
                   const u8      *pixels,
                   u32            img_w,
                   u32            img_h,
                   u32            fmt,
                   u32            ssm_base,
                   inference_result_t *result) {

    const model_config_t *c = &m->cfg;
    int nl   = (int)c->num_layers;
    int dm   = (int)c->d_model;
    int di   = (int)c->d_inner;
    int pd   = (int)c->patch_dim;
    int nc   = (int)c->num_classes;
    int seq  = (int)c->seq_len;
    int ps   = (int)c->patch_size;
    int ic   = (int)c->image_channels;
    int d2i  = 2 * di;
    int ck   = (int)c->conv_kernel;

    XTime t_start, t_end;
    XTime_GetTime(&t_start);

#if INF_PERF_REPORT
    XTime t0, t1;
    u64 us_embed = 0, us_inproj = 0, us_conv = 0, us_ssm_wall = 0;
    u64 us_gate = 0, us_outproj = 0, us_head = 0;
    #define PERF_T0()       XTime_GetTime(&t0)
    #define PERF_ACC(acc)   do { XTime_GetTime(&t1); (acc) += (u64)(t1 - t0); } while (0)
#else
    #define PERF_T0()       do {} while (0)
    #define PERF_ACC(acc)   do {} while (0)
#endif

    // =========================================================
    // 1. Patch embedding
    //    Slice the image into non-overlapping ps×ps patches,
    //    flatten each to a pd-vector, apply Linear(pd → dm).
    // =========================================================
    PERF_T0();
    float patch_buf[INF_MAX_PATCH_DIM];
    int patches_per_row = (int)img_w / ps;
    int patches_per_col = (int)img_h / ps;
    int t = 0;  // token index

    for (int pr = 0; pr < patches_per_col && t < seq; pr++) {
        for (int pc = 0; pc < patches_per_row && t < seq; pc++, t++) {
            // Flatten the ps×ps×ic patch into patch_buf
            int pix = 0;
            for (int py = 0; py < ps; py++) {
                for (int px = 0; px < ps; px++) {
                    int row = pr * ps + py;
                    int col = pc * ps + px;
                    for (int ch = 0; ch < ic; ch++) {
                        u8 raw = pixels[(row * (int)img_w + col) * ic + ch];
                        // Per-channel input normalisation, matched to the
                        // T.Normalize() transform used at training time.
                        // Values come from the trained checkpoint and are
                        // carried through config.bin (see quantize_export.py
                        // and sd_loader.h model_config_t).
                        float scaled = (float)raw / 255.0f;
                        patch_buf[pix++] =
                            (scaled - c->norm_mean[ch]) / c->norm_std[ch];
                    }
                }
            }
            // Linear projection: pd → dm
            linear(patch_buf, pd,
                   m->pe_w, m->pe_b,
                   &FEAT(t, 0), dm);
        }
    }

    PERF_ACC(us_embed);
    xil_printf("[INF] Patch embedding done (%d tokens)\r\n", t);

    // =========================================================
    // 2. Mamba layers
    // =========================================================
    u32 total_ssm_cycles = 0;

    for (int layer = 0; layer < nl; layer++) {

        // ----------------------------------------------------------
        // 2a. Input projection:  for each token, dm → 2·d_inner
        // ----------------------------------------------------------
        PERF_T0();
        for (int tok = 0; tok < seq; tok++) {
            linear(&FEAT(tok, 0), dm,
                   m->ip_w[layer], m->ip_b[layer],
                   &XZ(tok, 0), d2i);
        }
        PERF_ACC(us_inproj);

        // Split x = XZ[:, 0:di]   z = XZ[:, di:2di]   (aliased into g_xz)
        // x is in g_xz[t, 0..di-1], z in g_xz[t, di..2di-1]

        // ----------------------------------------------------------
        // 2b. Depthwise Conv1D + SiLU on the x branch
        //     The x-branch sits in the lower half of each (x,z) token row
        //     inside g_xz, so we read with stride d2i (= 2·d_inner) and
        //     start from offset 0 (x is the first half within each token).
        // ----------------------------------------------------------
        PERF_T0();
        conv1d_depthwise(g_xz, seq, di, d2i,
                         m->cv_w[layer], m->cv_b[layer],
                         ck, g_xconv);

        for (int i = 0; i < seq * di; i++)
            g_xconv[i] = silu(g_xconv[i]);
        PERF_ACC(us_conv);

        // ----------------------------------------------------------
        // 2c. SSM recurrence per channel (hardware accelerated)
        //     For each channel c in 0..d_inner-1:
        //       - load A[c], B[c], C[c]  into the hardware
        //       - convert x_channel to Q4.12
        //       - run hardware SSM
        //       - convert output back to float
        // ----------------------------------------------------------
        PERF_T0();
        for (int c = 0; c < di; c++) {
            float y_tmp[INF_MAX_SEQ];
#if INF_SSM_BACKEND == INF_SSM_BACKEND_HW
            int rc = ssm_run_channel_hw(ssm_base,
                                        m->ssm_A[layer][c],
                                        m->ssm_B[layer][c],
                                        m->ssm_C[layer][c],
                                        &XCONV(0, c),
                                        seq,
                                        di,
                                        y_tmp,
                                        &total_ssm_cycles);
            if (rc != SSM_OK) {
                xil_printf("[INF] SSM HW error layer=%d ch=%d rc=%d\r\n",
                           layer, c, rc);
                for (int tok = 0; tok < seq; tok++)
                    y_tmp[tok] = 0.0f;
            }
#else
            (void)ssm_base;
            ssm_run_channel_sw(m->ssm_A[layer][c],
                               m->ssm_B[layer][c],
                               m->ssm_C[layer][c],
                               &XCONV(0, c),
                               seq,
                               di,
                               y_tmp);
#endif
            for (int tok = 0; tok < seq; tok++)
                YSSM(tok, c) = y_tmp[tok];
        }
        PERF_ACC(us_ssm_wall);

        // ----------------------------------------------------------
        // 2d. Gate: y_ssm ⊙ silu(z)
        //     y_ssm is in g_yssm[t, c],  z is in g_xz[t, di+c]
        //     Result goes back into g_yssm (reuse buffer)
        // ----------------------------------------------------------
        PERF_T0();
        for (int tok = 0; tok < seq; tok++) {
            for (int c = 0; c < di; c++) {
                float z_gate = silu(XZ(tok, di + c));
                YSSM(tok, c) *= z_gate;
            }
        }
        PERF_ACC(us_gate);

        // ----------------------------------------------------------
        // 2e. Output projection + residual: (di → dm) + input
        // ----------------------------------------------------------
        PERF_T0();
        for (int tok = 0; tok < seq; tok++) {
            float proj_out[INF_MAX_D_MODEL];
            linear(&YSSM(tok, 0), di,
                   m->op_w[layer], m->op_b[layer],
                   proj_out, dm);
            // Residual connection
            for (int d = 0; d < dm; d++)
                FEAT(tok, d) += proj_out[d];
        }
        PERF_ACC(us_outproj);

        xil_printf("[INF] Layer %d done  cycles_so_far=%u\r\n",
                   layer, (unsigned int)total_ssm_cycles);
    }

    // =========================================================
    // 3. Global average pooling over sequence dimension
    // =========================================================
    PERF_T0();
    for (int d = 0; d < dm; d++) g_pooled[d] = 0.0f;
    for (int tok = 0; tok < seq; tok++)
        for (int d = 0; d < dm; d++)
            g_pooled[d] += FEAT(tok, d);
    float inv_seq = 1.0f / (float)seq;
    for (int d = 0; d < dm; d++) g_pooled[d] *= inv_seq;

    // Optional RMS normalisation before head
    rms_norm(g_pooled, dm, 1e-6f);

    // =========================================================
    // 4. Classification head
    // =========================================================
    linear(g_pooled, dm, m->ch_w, m->ch_b, g_logits, nc);
    softmax_inplace(g_logits, nc);
    PERF_ACC(us_head);

    // =========================================================
    // 5. Collect results
    // =========================================================
    XTime_GetTime(&t_end);
    u64 elapsed_counts = (u64)(t_end - t_start);
    u32 time_us = (u32)(elapsed_counts / (COUNTS_PER_SECOND / 1000000ULL));

    int best = argmax(g_logits, nc);

    result->class_id        = best;
    result->confidence_pct  = (int)(g_logits[best] * 100.0f + 0.5f);
    result->ssm_cycles      = total_ssm_cycles;
    result->time_us         = time_us;
    for (int i = 0; i < nc; i++)
        result->logits[i] = g_logits[i];

    xil_printf("[INF] class=%d conf=%d%%  ssm_cyc=%u  total=%u us\r\n",
               result->class_id, result->confidence_pct,
               (unsigned int)total_ssm_cycles, (unsigned int)time_us);

#if INF_PERF_REPORT
    {
        // tokens pushed through the accelerator = seq * d_inner * n_layers
        u32 hw_tokens   = (u32)seq * (u32)di * (u32)nl;
        u32 ssm_wall_us = ticks_to_us(us_ssm_wall);
        u32 ssm_pl_us   = total_ssm_cycles / 100;          // 100 MHz fabric
        u32 e_us = ticks_to_us(us_embed);
        u32 i_us = ticks_to_us(us_inproj);
        u32 c_us = ticks_to_us(us_conv);
        u32 g_us = ticks_to_us(us_gate);
        u32 o_us = ticks_to_us(us_outproj);
        u32 h_us = ticks_to_us(us_head);

        xil_printf("[PERF] ---- latency breakdown (us) ----\r\n");
        xil_printf("[PERF] patch_embed : %8u\r\n", e_us);
        xil_printf("[PERF] in_proj     : %8u\r\n", i_us);
        xil_printf("[PERF] conv+silu   : %8u\r\n", c_us);
        xil_printf("[PERF] ssm (wall)  : %8u   <- incl. AXI/driver overhead\r\n", ssm_wall_us);
        xil_printf("[PERF] ssm (PL)    : %8u   <- pure fabric compute, %u cycles\r\n",
                   ssm_pl_us, (unsigned int)total_ssm_cycles);
        xil_printf("[PERF] gate        : %8u\r\n", g_us);
        xil_printf("[PERF] out_proj    : %8u\r\n", o_us);
        xil_printf("[PERF] pool+head   : %8u\r\n", h_us);
        xil_printf("[PERF] TOTAL       : %8u\r\n", (unsigned int)time_us);
        xil_printf("[PERF] ---- SSM throughput ----\r\n");
        xil_printf("[PERF] hw token-steps/img    : %u  (seq %d x ch %d x layers %d)\r\n",
                   (unsigned int)hw_tokens, seq, di, nl);
        if (total_ssm_cycles > 0)
            xil_printf("[PERF] cycles/token (PL)     : %u\r\n",
                       (unsigned int)(total_ssm_cycles / hw_tokens));
        if (ssm_pl_us > 0)
            xil_printf("[PERF] token rate (PL only)  : %u ktok/s\r\n",
                       (unsigned int)((u64)hw_tokens * 1000ULL / ssm_pl_us));
        if (ssm_wall_us > 0)
            xil_printf("[PERF] token rate (effective): %u ktok/s  (driver-bound)\r\n",
                       (unsigned int)((u64)hw_tokens * 1000ULL / ssm_wall_us));
        if (time_us > 0)
            xil_printf("[PERF] throughput            : %u.%02u img/s\r\n",
                       (unsigned int)(1000000u / time_us),
                       (unsigned int)((100000000u / time_us) % 100));
    }
#endif
}
