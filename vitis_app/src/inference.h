// inference.h
// Full Mamba inference pipeline for the Ouroboros demo.
//
// Model architecture (simplified Vision Mamba, non-selective scan):
//
//   Input image  (H × W × C)
//       │
//   Patch embedding          Linear(patch_dim → d_model)
//       │
//   ┌── Mamba layer × N ─────────────────────────────────────┐
//   │   Input projection      Linear(d_model → 2·d_inner)    │
//   │   ├── x branch          Conv1D(d_inner, k=4) + SiLU    │
//   │   │       └── SSM       hardware accelerator (PL!)      │
//   │   └── z branch          SiLU gate                       │
//   │   Gating                y_ssm ⊙ silu(z)                 │
//   │   Output projection     Linear(d_inner → d_model)       │
//   │   Residual              + input                         │
//   └────────────────────────────────────────────────────────┘
//       │
//   Global average pool       mean over sequence dimension
//       │
//   Classification head       Linear(d_model → num_classes) + softmax
//       │
//   Predicted class + confidence
//
// Key constraint:
//   d_inner MUST equal SSM_STATE_DIM (16) so that each Mamba channel
//   maps 1-to-1 to one SSM hardware run.  For d_inner channels, the
//   hardware is driven d_inner times per layer.
//
// Memory:
//   All weight arrays are stored inside model_t (stack / global).
//   Activation scratch buffers are static globals (no malloc).

#ifndef INFERENCE_H
#define INFERENCE_H

#include "xil_types.h"
#include "sd_loader.h"    // model_config_t
#include "ssm_driver.h"   // SSM_STATE_DIM, SSM_SEQ_LEN
#include "fixed_point.h"  // float_to_q412, q412_to_float

// ---------------------------------------------------------------------------
// Compile-time capacity limits (increase if you use a larger model)
// ---------------------------------------------------------------------------
#define INF_MAX_LAYERS     4
#define INF_MAX_D_MODEL    64
#define INF_MAX_D_INNER    64    // must equal SSM_STATE_DIM = 16 for 1-to-1 HW
#define INF_MAX_PATCH_DIM  16    // 4×4 greyscale patch
#define INF_MAX_CLASSES    10
#define INF_CONV_KERNEL    4     // depthwise Conv1D kernel width

// SSM backend selection:
//   0 = software scalar recurrence on the ARM (accuracy-first default)
//   1 = PL hardware accelerator path
#define INF_SSM_BACKEND_SW  0
#define INF_SSM_BACKEND_HW  1

// Default to the PL hardware accelerator, but allow build-level override.
// Example override: -DINF_SSM_BACKEND=INF_SSM_BACKEND_SW
#ifndef INF_SSM_BACKEND
#define INF_SSM_BACKEND     INF_SSM_BACKEND_HW
#endif

// Derived limits
#define INF_MAX_2DINNER    (2 * INF_MAX_D_INNER)
#define INF_MAX_SEQ        SSM_SEQ_LEN    // 196

// ---------------------------------------------------------------------------
// Model weight struct  (loaded from SD card by model_load_weights)
// ---------------------------------------------------------------------------
typedef struct {
    model_config_t cfg;    // metadata (num_layers, d_model, etc.)

    // Patch embedding:  (patch_dim, d_model)
    float pe_w[INF_MAX_PATCH_DIM * INF_MAX_D_MODEL];
    float pe_b[INF_MAX_D_MODEL];

    // Per-layer weights
    // in_proj:  (d_model, 2·d_inner)
    float ip_w[INF_MAX_LAYERS][INF_MAX_D_MODEL * INF_MAX_2DINNER];
    float ip_b[INF_MAX_LAYERS][INF_MAX_2DINNER];

    // depthwise conv1d:  (d_inner, conv_kernel)
    float cv_w[INF_MAX_LAYERS][INF_MAX_D_INNER * INF_CONV_KERNEL];
    float cv_b[INF_MAX_LAYERS][INF_MAX_D_INNER];

    // out_proj:  (d_inner, d_model)
    float op_w[INF_MAX_LAYERS][INF_MAX_D_INNER * INF_MAX_D_MODEL];
    float op_b[INF_MAX_LAYERS][INF_MAX_D_MODEL];

    // SSM parameters:  (d_inner, SSM_STATE_DIM)  in Q2.14
    s16 ssm_A[INF_MAX_LAYERS][INF_MAX_D_INNER][SSM_STATE_DIM];
    s16 ssm_B[INF_MAX_LAYERS][INF_MAX_D_INNER][SSM_STATE_DIM];
    s16 ssm_C[INF_MAX_LAYERS][INF_MAX_D_INNER][SSM_STATE_DIM];

    // Classification head:  (d_model, num_classes)
    float ch_w[INF_MAX_D_MODEL * INF_MAX_CLASSES];
    float ch_b[INF_MAX_CLASSES];
} model_t;

// ---------------------------------------------------------------------------
// Inference result
// ---------------------------------------------------------------------------
typedef struct {
    int   class_id;         // Winning class index
    int   confidence_pct;   // Confidence as integer percentage (0–100)
    u32   ssm_cycles;       // Last ssm_get_cycles() reading
    u32   time_us;          // Total inference time in microseconds
    float logits[INF_MAX_CLASSES];  // Raw output scores (after softmax)
} inference_result_t;


// ===========================================================================
// API
// ===========================================================================

/**
 * model_load_weights() — Load all weights from the SD card.
 *
 * Must be called after sd_init() and sd_load_config().
 * Fills @m->cfg and all weight arrays in @m.
 *
 * @m    : pointer to a statically- or globally-allocated model_t
 * Returns 0 on success, non-zero on any SD error.
 */
int model_load_weights(model_t *m);

/**
 * run_inference() — End-to-end inference on a raw image.
 *
 * Converts pixels → patches → embeddings → Mamba layers → classification.
 * The SSM hardware accelerator is called from inside this function.
 *
 * @m       : loaded model (from model_load_weights)
 * @pixels  : raw pixel bytes, row-major, channel-last (H×W×C)
 * @w       : image width in pixels
 * @h       : image height in pixels
 * @fmt     : IMG_FORMAT_GRAY (1 ch) or IMG_FORMAT_RGB (3 ch)
 * @ssm_base: AXI base address of the SSM peripheral (SSM_BASE_ADDR)
 * @result  : output struct filled with class_id, confidence, timing
 */
void run_inference(const model_t *m,
                   const u8      *pixels,
                   u32            w,
                   u32            h,
                   u32            fmt,
                   u32            ssm_base,
                   inference_result_t *result);

#endif // INFERENCE_H
