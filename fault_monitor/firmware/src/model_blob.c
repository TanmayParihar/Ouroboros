// model_blob.c — see model_blob.h
#include "model_blob.h"
#include <string.h>

u32 model_crc32(const u8 *data, u32 len) {
    u32 crc = 0xFFFFFFFFu;
    for (u32 i = 0; i < len; i++) {
        crc ^= data[i];
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xEDB88320u & (u32)(-(int)(crc & 1u)));
    }
    return ~crc;
}

static int cfg_ok(const model_config_t *c) {
    if (c->magic != MODEL_CONFIG_MAGIC)            return MODEL_BLOB_ERR_MAGIC;
    if (c->num_layers == 0 || c->num_layers > INF_MAX_LAYERS) return MODEL_BLOB_ERR_CONFIG;
    if (c->d_model == 0 || c->d_model > INF_MAX_D_MODEL)      return MODEL_BLOB_ERR_CONFIG;
    if (c->d_inner != SSM_STATE_DIM)                          return MODEL_BLOB_ERR_CONFIG;
    if (c->patch_dim == 0 || c->patch_dim > INF_MAX_PATCH_DIM) return MODEL_BLOB_ERR_CONFIG;
    if (c->num_classes == 0 || c->num_classes > INF_MAX_CLASSES) return MODEL_BLOB_ERR_CONFIG;
    if (c->seq_len == 0 || c->seq_len > INF_MAX_SEQ)          return MODEL_BLOB_ERR_CONFIG;
    if (c->conv_kernel == 0 || c->conv_kernel > INF_CONV_KERNEL) return MODEL_BLOB_ERR_CONFIG;
    if (c->image_channels == 0 || c->image_channels > MODEL_MAX_INPUT_CHANNELS) return MODEL_BLOB_ERR_CONFIG;
    if (c->patch_size == 0) return MODEL_BLOB_ERR_CONFIG;
    if (c->image_height == 1) {
        // MineBoros 1-D spectrum model: image_width bands, patch_size bands per token
        if (c->image_width % c->patch_size) return MODEL_BLOB_ERR_CONFIG;
        if (c->seq_len != c->image_width / c->patch_size) return MODEL_BLOB_ERR_CONFIG;
        if (c->patch_dim != c->patch_size * c->image_channels) return MODEL_BLOB_ERR_CONFIG;
    } else {
        if (c->image_height % c->patch_size || c->image_width % c->patch_size) return MODEL_BLOB_ERR_CONFIG;
        if (c->seq_len != (c->image_height / c->patch_size) * (c->image_width / c->patch_size))
            return MODEL_BLOB_ERR_CONFIG;
        if (c->patch_dim != c->patch_size * c->patch_size * c->image_channels) return MODEL_BLOB_ERR_CONFIG;
    }
    return MODEL_BLOB_OK;
}

// Number of bytes the blob must have for this config.
static u32 expected_len(const model_config_t *c) {
    u32 dm = c->d_model, di = c->d_inner, d2i = 2u * di;
    u32 f = c->patch_dim * dm + dm;
    u32 per = dm * d2i + d2i + di * c->conv_kernel + di + di * dm + dm;   // floats
    u32 ssm = 3u * di * SSM_STATE_DIM;                                    // s16s
    f += c->num_layers * per + dm * c->num_classes + c->num_classes;
    return (u32)sizeof(model_config_t) + f * 4u + c->num_layers * ssm * 2u;
}

int model_parse_blob(model_t *m, const u8 *blob, u32 len) {
    model_config_t cfg;
    if (len < sizeof(cfg)) return MODEL_BLOB_ERR_SIZE;
    memcpy(&cfg, blob, sizeof(cfg));
    int rc = cfg_ok(&cfg);
    if (rc != MODEL_BLOB_OK) return rc;
    if (expected_len(&cfg) != len) return MODEL_BLOB_ERR_SIZE;

    // All checks passed: from here on the copy cannot fail.
    const u8 *p = blob + sizeof(cfg);
    u32 dm = cfg.d_model, di = cfg.d_inner, d2i = 2u * di;

#define TAKE(dst, bytes) do { memcpy((dst), p, (bytes)); p += (bytes); } while (0)
    memset(m, 0, sizeof(*m));
    m->cfg = cfg;
    TAKE(m->pe_w, cfg.patch_dim * dm * 4u);
    TAKE(m->pe_b, dm * 4u);
    for (u32 l = 0; l < cfg.num_layers; l++) {
        TAKE(m->ip_w[l], dm * d2i * 4u);
        TAKE(m->ip_b[l], d2i * 4u);
        TAKE(m->cv_w[l], di * cfg.conv_kernel * 4u);
        TAKE(m->cv_b[l], di * 4u);
        TAKE(m->op_w[l], di * dm * 4u);
        TAKE(m->op_b[l], dm * 4u);
        TAKE(m->ssm_A[l], di * SSM_STATE_DIM * 2u);
        TAKE(m->ssm_B[l], di * SSM_STATE_DIM * 2u);
        TAKE(m->ssm_C[l], di * SSM_STATE_DIM * 2u);
    }
    TAKE(m->ch_w, dm * cfg.num_classes * 4u);
    TAKE(m->ch_b, cfg.num_classes * 4u);
#undef TAKE
    return MODEL_BLOB_OK;
}
