// sd_loader.h
// SD card weight loader for the Ouroboros bare-metal application.
//
// Uses the Xilinx FatFs library (xilffs BSP component, ff.h / ff.c).
// Enable Long Filename (LFN) support in the BSP settings so paths like
// "/weights/layer_0/in_proj_w.bin" work correctly.
//
// SD card layout expected:
//   /config.bin               — model_config_t binary struct
//   /weights/
//     patch_embed_w.bin       — float32 (patch_dim × d_model)
//     patch_embed_b.bin       — float32 (d_model)
//     cls_head_w.bin          — float32 (d_model × num_classes)
//     cls_head_b.bin          — float32 (num_classes)
//     layer_<N>/
//       in_proj_w.bin         — float32 (d_model × 2*d_inner)
//       in_proj_b.bin         — float32 (2*d_inner)
//       conv_w.bin            — float32 (d_inner × conv_kernel)
//       conv_b.bin            — float32 (d_inner)
//       out_proj_w.bin        — float32 (d_inner × d_model)
//       out_proj_b.bin        — float32 (d_model)
//       A.bin                 — int16  Q2.14  (d_inner × SSM_STATE_DIM)
//       B.bin                 — int16  Q2.14  (d_inner × SSM_STATE_DIM)
//       C.bin                 — int16  Q2.14  (d_inner × SSM_STATE_DIM)
//
// All binary files are stored in native byte order (little-endian).

#ifndef SD_LOADER_H
#define SD_LOADER_H

#include "xil_types.h"
#include "ff.h"     // Xilinx FatFs

// ---------------------------------------------------------------------------
// Model configuration struct (must match the Python export script exactly)
// ---------------------------------------------------------------------------
#define MODEL_CONFIG_MAGIC   0x0EB050B0u

// Upper bound on image_channels that the normalisation arrays below can hold.
// Raise if you ever train with more than 4-channel input (e.g. RGBA, depth).
#define MODEL_MAX_INPUT_CHANNELS  4u

typedef struct __attribute__((packed)) {
    u32 magic;           // Sanity check: MODEL_CONFIG_MAGIC
    u32 num_layers;      // Number of Mamba layers
    u32 d_model;         // Embedding dimension
    u32 d_inner;         // Inner (SSM input) dimension; must equal SSM_STATE_DIM
    u32 patch_size;      // Patch side length in pixels
    u32 image_height;    // Expected input image height
    u32 image_width;     // Expected input image width
    u32 image_channels;  // 1 = greyscale, 3 = RGB (≤ MODEL_MAX_INPUT_CHANNELS)
    u32 num_classes;     // Number of output classes
    u32 seq_len;         // (image_height / patch_size) × (image_width / patch_size)
    u32 patch_dim;       // patch_size × patch_size × image_channels
    u32 conv_kernel;     // Conv1D kernel size (typically 4)

    // Per-channel input normalisation (applied after x/255 in patch embedding).
    // Mirrors torchvision.transforms.Normalize(mean, std) used at train time.
    // Only the first image_channels entries are meaningful; trailing slots
    // are written as 0 (mean) / 1 (std) by the exporter so an RGB model
    // remains well-defined even if the firmware is built with a larger
    // MODEL_MAX_INPUT_CHANNELS.
    float norm_mean[MODEL_MAX_INPUT_CHANNELS];
    float norm_std [MODEL_MAX_INPUT_CHANNELS];
} model_config_t;

// ---------------------------------------------------------------------------
// SD/FAT paths
// ---------------------------------------------------------------------------
#define SD_DRIVE            "0:"
#define SD_CONFIG_PATH      "0:/config.bin"
#define SD_WEIGHTS_DIR      "0:/weights"

// ---------------------------------------------------------------------------
// Return codes
// ---------------------------------------------------------------------------
#define SD_OK               0
#define SD_ERR_MOUNT        1
#define SD_ERR_OPEN         2
#define SD_ERR_READ         3
#define SD_ERR_SIZE         4
#define SD_ERR_MAGIC        5


// ===========================================================================
// API
// ===========================================================================

/**
 * sd_init() — Mount the FAT filesystem on the SD card.
 *
 * Must be called once before any other sd_* functions.
 * Returns SD_OK on success, SD_ERR_MOUNT on failure.
 */
int sd_init(void);

/**
 * sd_load_config() — Load and validate model_config_t from /config.bin.
 *
 * Verifies the magic number before copying to @cfg.
 * Returns SD_OK or an SD_ERR_* code.
 */
int sd_load_config(model_config_t *cfg);

/**
 * sd_load_f32() — Load @count float32 values from an SD file into @buf.
 *
 * @path  : full FatFs path (e.g. "0:/weights/patch_embed_w.bin")
 * @buf   : caller-allocated float buffer of at least @count elements
 * @count : number of floats to read
 */
int sd_load_f32(const char *path, float *buf, u32 count);

/**
 * sd_load_s16() — Load @count int16_t values from an SD file into @buf.
 *
 * Used for Q2.14 SSM parameters (A, B, C).
 */
int sd_load_s16(const char *path, s16 *buf, u32 count);

/**
 * sd_layer_path() — Write a layer-specific weight file path into @out.
 *
 * Example: sd_layer_path(buf, 0, "A.bin")  →  "0:/weights/layer_0/A.bin"
 * @out must be at least 64 bytes.
 */
void sd_layer_path(char *out, int layer_idx, const char *filename);

#endif // SD_LOADER_H
