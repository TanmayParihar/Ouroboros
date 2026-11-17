// inference.c
// Full Mamba inference pipeline implementation.
//
// Computation on ARM Cortex-A9 (float32 via FPU) except SSM recurrence
// which is offloaded to the PL hardware via the AXI-Lite interface.

#include "inference.h"
#include "xil_printf.h"
int g_inf_quiet = 0;
#include "xiltimer.h"
#include <string.h>
#include <math.h>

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
// Per-stage profiling (XTime ticks, converted to microseconds at the end)
// ---------------------------------------------------------------------------
static u64 g_stage_ticks[INF_ST_COUNT];
#define TBEGIN(v)       XTime v; XTime_GetTime(&v)
#define TEND(st, v)     do { XTime _e; XTime_GetTime(&_e); g_stage_ticks[st] += (u64)(_e - (v)); } while (0)

static const char *const g_stage_names[INF_ST_COUNT] = {
    "patch", "inproj", "conv", "ssm_params", "ssm_conv", "ssm_feed", "ssm_wait", "ssm_drain",
    "gate", "outproj", "head", "debug"
};

const char *inf_stage_name(int stage) {
    return (stage >= 0 && stage < INF_ST_COUNT) ? g_stage_names[stage] : "?";
}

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
    // Output-blocked: 8 outputs are accumulated together while walking down the weight
    // matrix, so (1) the weights are read as contiguous 32-byte runs (one cache line) instead of
    // one float per strided row, and (2) the 8 multiply-add chains are independent, so the VFP
    // pipeline is not stalled waiting for the previous add.  Each output still sums its terms in
    // the same order (bias, then i = 0..in_size-1) as the original loop, so the result is
    // bit-identical to the plain version.
    int o = 0;
    for (; o + 8 <= out_size; o += 8) {
        float a0, a1, a2, a3, a4, a5, a6, a7;
        if (b) {
            a0 = b[o];     a1 = b[o + 1]; a2 = b[o + 2]; a3 = b[o + 3];
            a4 = b[o + 4]; a5 = b[o + 5]; a6 = b[o + 6]; a7 = b[o + 7];
        } else {
            a0 = a1 = a2 = a3 = a4 = a5 = a6 = a7 = 0.0f;
        }
        const float *wp = w + o;
        for (int i = 0; i < in_size; i++, wp += out_size) {
            const float x = in[i];
            a0 += x * wp[0]; a1 += x * wp[1]; a2 += x * wp[2]; a3 += x * wp[3];
            a4 += x * wp[4]; a5 += x * wp[5]; a6 += x * wp[6]; a7 += x * wp[7];
        }
        out[o]     = a0; out[o + 1] = a1; out[o + 2] = a2; out[o + 3] = a3;
        out[o + 4] = a4; out[o + 5] = a5; out[o + 6] = a6; out[o + 7] = a7;
    }
    for (; o < out_size; o++) {            // remainder (e.g. the 10-class head)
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
    ssm_load_params(ssm_base, A_row, B_row, C_row, SSM_STATE_DIM);

    TBEGIN(t_in);
    for (int tok = 0; tok < seq_len; tok++)
        g_ssm_in[tok] = float_to_q412(x_seq[tok * stride]);
    TEND(INF_ST_SSM_CONV, t_in);

    if (ssm_run_sequence(ssm_base, g_ssm_in, g_ssm_out, seq_len) != SSM_OK)
        return SSM_ERR_CORE_ERROR;

    if (cycle_accum) *cycle_accum += ssm_get_cycles(ssm_base);

    TBEGIN(t_out);
    for (int tok = 0; tok < seq_len; tok++)
        y_seq[tok] = q412_to_float(g_ssm_out[tok]);
    TEND(INF_ST_SSM_CONV, t_out);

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

    INF_PRINT("[INF] Loading weights from SD...\r\n");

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

    INF_PRINT("[INF] All weights loaded OK\r\n");
    return 0;
}

// ===========================================================================
// finish_inference - everything after the patch/band embedding (shared by images and spectra):
// Mamba layers on g_feat, pooling, classifier, result.  @t_start = start of the whole inference.
// ===========================================================================
static void finish_inference(const model_t *m, u32 ssm_base, XTime t_start, inference_result_t *result) {
    const model_config_t *c = &m->cfg;
    int nl   = (int)c->num_layers;
    int dm   = (int)c->d_model;
    int di   = (int)c->d_inner;
    int nc   = (int)c->num_classes;
    int seq  = (int)c->seq_len;
    int d2i  = 2 * di;
    int ck   = (int)c->conv_kernel;
    XTime t_end;

    // =========================================================
    // 2. Mamba layers
    // =========================================================
    u32 total_ssm_cycles = 0;

    for (int layer = 0; layer < nl; layer++) {

        // ----------------------------------------------------------
        // 2a. Input projection:  for each token, dm → 2·d_inner
        // ----------------------------------------------------------
        TBEGIN(t_ip);
        for (int tok = 0; tok < seq; tok++) {
            linear(&FEAT(tok, 0), dm,
                   m->ip_w[layer], m->ip_b[layer],
                   &XZ(tok, 0), d2i);
        }
        TEND(INF_ST_INPROJ, t_ip);

        // Split x = XZ[:, 0:di]   z = XZ[:, di:2di]   (aliased into g_xz)
        // x is in g_xz[t, 0..di-1], z in g_xz[t, di..2di-1]

        // ----------------------------------------------------------
        // 2b. Depthwise Conv1D + SiLU on the x branch
        //     The x-branch sits in the lower half of each (x,z) token row
        //     inside g_xz, so we read with stride d2i (= 2·d_inner) and
        //     start from offset 0 (x is the first half within each token).
        // ----------------------------------------------------------
        TBEGIN(t_cv);
        conv1d_depthwise(g_xz, seq, di, d2i,
                         m->cv_w[layer], m->cv_b[layer],
                         ck, g_xconv);

        for (int i = 0; i < seq * di; i++)
            g_xconv[i] = silu(g_xconv[i]);
        TEND(INF_ST_CONV, t_cv);

        // ----------------------------------------------------------
        // 2c. SSM recurrence per channel (hardware accelerated)
        //     For each channel c in 0..d_inner-1:
        //       - load A[c], B[c], C[c]  into the hardware
        //       - convert x_channel to Q4.12
        //       - run hardware SSM
        //       - convert output back to float
        // ----------------------------------------------------------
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
                INF_PRINT("[INF] SSM HW error layer=%d ch=%d rc=%d\r\n",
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

        // ----------------------------------------------------------
        // 2d. Gate: y_ssm ⊙ silu(z)
        //     y_ssm is in g_yssm[t, c],  z is in g_xz[t, di+c]
        //     Result goes back into g_yssm (reuse buffer)
        // ----------------------------------------------------------
        TBEGIN(t_gt);
        for (int tok = 0; tok < seq; tok++) {
            for (int c = 0; c < di; c++) {
                float z_gate = silu(XZ(tok, di + c));
                YSSM(tok, c) *= z_gate;
            }
        }
        TEND(INF_ST_GATE, t_gt);

        // ----------------------------------------------------------
        // 2e. Output projection + residual: (di → dm) + input
        // ----------------------------------------------------------
        TBEGIN(t_op);
        for (int tok = 0; tok < seq; tok++) {
            float proj_out[INF_MAX_D_MODEL];
            linear(&YSSM(tok, 0), di,
                   m->op_w[layer], m->op_b[layer],
                   proj_out, dm);
            // Residual connection
            for (int d = 0; d < dm; d++)
                FEAT(tok, d) += proj_out[d];
        }
        TEND(INF_ST_OUTPROJ, t_op);

        {
            TBEGIN(t_dbg2);
            INF_PRINT("[INF] Layer %d done  cycles_so_far=%lu\r\n",
                       layer, (unsigned long)total_ssm_cycles);
            TEND(INF_ST_DEBUG, t_dbg2);
        }
    }

    // =========================================================
    // 3. Global average pooling over sequence dimension
    // =========================================================
    TBEGIN(t_hd);
    if (c->image_height == 1 && c->norm_mean[MODEL_MAX_INPUT_CHANNELS - 1] > 0.5f) {
        // spectrum model with last-token pooling (flag stored in the bundle header)
        for (int d = 0; d < dm; d++) g_pooled[d] = FEAT(seq - 1, d);
    } else {
        for (int d = 0; d < dm; d++) g_pooled[d] = 0.0f;
        for (int tok = 0; tok < seq; tok++)
            for (int d = 0; d < dm; d++)
                g_pooled[d] += FEAT(tok, d);
        float inv_seq = 1.0f / (float)seq;
        for (int d = 0; d < dm; d++) g_pooled[d] *= inv_seq;
    }

    // Optional RMS normalisation before head
    rms_norm(g_pooled, dm, 1e-6f);

    // =========================================================
    // 4. Classification head
    // =========================================================
    linear(g_pooled, dm, m->ch_w, m->ch_b, g_logits, nc);
    softmax_inplace(g_logits, nc);
    TEND(INF_ST_HEAD, t_hd);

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
    {
        // accelerator phases are accumulated inside the driver
        const u64 per_us = (u64)(COUNTS_PER_SECOND / 1000000ULL);
        g_stage_ticks[INF_ST_SSM_PARAMS] = g_ssm_prof.params;
        g_stage_ticks[INF_ST_SSM_FEED]   = g_ssm_prof.feed;
        g_stage_ticks[INF_ST_SSM_WAIT]   = g_ssm_prof.wait;
        g_stage_ticks[INF_ST_SSM_DRAIN]  = g_ssm_prof.drain;
        for (int i = 0; i < INF_ST_COUNT; i++)
            result->prof.us[i] = (u32)(g_stage_ticks[i] / per_us);
    }
    for (int i = 0; i < nc; i++)
        result->logits[i] = g_logits[i];

    INF_PRINT("[INF] class=%d conf=%d%%  ssm_cyc=%lu  total=%lu us\r\n",
               result->class_id, result->confidence_pct,
               (unsigned long)total_ssm_cycles, (unsigned long)time_us);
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
    for (int i = 0; i < INF_ST_COUNT; i++) g_stage_ticks[i] = 0;
    ssm_prof_reset();
    TBEGIN(t_patch);

    // =========================================================
    // 1. Patch embedding
    //    Slice the image into non-overlapping ps×ps patches,
    //    flatten each to a pd-vector, apply Linear(pd → dm).
    // =========================================================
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

    TEND(INF_ST_PATCH, t_patch);
    {
        TBEGIN(t_dbg);
        INF_PRINT("[INF] Patch embedding done (%d tokens)\r\n", t);
        TEND(INF_ST_DEBUG, t_dbg);
    }

    finish_inference(m, ssm_base, t_start, result);
}

// ===========================================================================
// run_spectrum (MineBoros): band samples -> tokens -> Linear(patch_dim -> d_model), then the shared body
// ===========================================================================
void run_spectrum(const model_t *m,
                  const u16     *q,
                  u32            n_bands,
                  u32            ssm_base,
                  inference_result_t *result) {
    const model_config_t *c = &m->cfg;
    int dm  = (int)c->d_model;
    int pd  = (int)c->patch_dim;
    int seq = (int)c->seq_len;
    (void)n_bands;                              // validated by the caller: == pd * seq

    XTime t_start;
    XTime_GetTime(&t_start);
    for (int i = 0; i < INF_ST_COUNT; i++) g_stage_ticks[i] = 0;
    ssm_prof_reset();

    TBEGIN(t_patch);
    float patch_buf[INF_MAX_PATCH_DIM];
    for (int tok = 0; tok < seq; tok++) {
        for (int k = 0; k < pd; k++)
            patch_buf[k] = ((float)q[tok * pd + k] / 65535.0f - c->norm_mean[0]) / c->norm_std[0];
        linear(patch_buf, pd, m->pe_w, m->pe_b, &FEAT(tok, 0), dm);
    }
    TEND(INF_ST_PATCH, t_patch);

    finish_inference(m, ssm_base, t_start, result);
}
