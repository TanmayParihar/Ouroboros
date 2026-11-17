// model_blob.h
// Single parser for a model delivered as one byte blob.  Used for both the
// model embedded in the ELF (embedded_model_data.c, generated from a .ouro
// bundle) and models pushed from the PC at run time with LOADW.
//
// Blob layout (little-endian) — must match ouroboros_v2/ouroboros/bundle.py:
//   model_config_t (80 bytes: 12 x u32, 4 x f32 mean, 4 x f32 std)
//   pe_w[patch_dim*d_model] f32, pe_b[d_model] f32
//   per layer: ip_w[d_model*2*d_inner] ip_b[2*d_inner] cv_w[d_inner*conv_k] cv_b[d_inner]
//              op_w[d_inner*d_model] op_b[d_model]  (all f32)
//              A, B, C [d_inner*SSM_STATE_DIM] each s16 (Q2.14)
//   ch_w[d_model*num_classes] f32, ch_b[num_classes] f32

#ifndef MODEL_BLOB_H
#define MODEL_BLOB_H

#include "xil_types.h"
#include "inference.h"

#define MODEL_BLOB_MAX_BYTES   (256u * 1024u)

#define MODEL_BLOB_OK           0
#define MODEL_BLOB_ERR_SIZE     1   // truncated / trailing bytes
#define MODEL_BLOB_ERR_MAGIC    2
#define MODEL_BLOB_ERR_CONFIG   3   // dimensions outside firmware/RTL limits

// zlib-compatible CRC-32 (same value as Python zlib.crc32).
u32 model_crc32(const u8 *data, u32 len);

// Validate then copy @blob into @m.  @m is left untouched on any error.
int model_parse_blob(model_t *m, const u8 *blob, u32 len);

#endif // MODEL_BLOB_H
