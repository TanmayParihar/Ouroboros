#!/usr/bin/env python3
"""Generate a C source file that embeds model/sd_export into the ELF.

This keeps the Vitis/JTAG bring-up path independent of SD-card loading.
"""

from __future__ import annotations

import struct
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
EXPORT_DIR = REPO_ROOT / "model" / "sd_export"
OUT_C = REPO_ROOT / "vitis_app" / "src" / "embedded_model_data.c"


def read_file(relpath: str) -> bytes:
    path = EXPORT_DIR / relpath
    if not path.exists():
        raise FileNotFoundError(f"Required model asset not found: {path}")
    return path.read_bytes()


def emit_array(name: str, data: bytes) -> str:
    lines = [
        f"static const unsigned char {name}[{len(data)}] = {{"
    ]
    for idx in range(0, len(data), 12):
        chunk = data[idx:idx + 12]
        body = ", ".join(f"0x{byte:02X}" for byte in chunk)
        suffix = "," if idx + len(chunk) < len(data) else ""
        lines.append(f"    {body}{suffix}")
    lines.append("};")
    return "\n".join(lines)


def main() -> int:
    config_data = read_file("config.bin")

    # model_config_t layout (must stay in sync with sd_loader.h):
    #   12 × u32 header fields
    #   MODEL_MAX_INPUT_CHANNELS × float norm_mean
    #   MODEL_MAX_INPUT_CHANNELS × float norm_std
    MAX_CH = 4  # == MODEL_MAX_INPUT_CHANNELS in sd_loader.h
    EXPECTED = 12 * 4 + 2 * MAX_CH * 4
    if len(config_data) != EXPECTED:
        raise ValueError(
            f"config.bin must be {EXPECTED} bytes "
            f"(12 u32 + 2×{MAX_CH} float); got {len(config_data)}. "
            f"Re-run model/quantize_export.py."
        )

    header_bytes = 12 * 4
    (magic, num_layers, d_model, d_inner, patch_size, image_h, image_w,
     channels, num_classes, seq_len, patch_dim, conv_kernel) = struct.unpack(
        "<12I", config_data[:header_bytes]
    )

    assets: list[tuple[str, str, str]] = [
        ("g_embedded_config_bin", "config.bin", "m->cfg"),
        ("g_embedded_patch_embed_w", "weights/patch_embed_w.bin", "m->pe_w"),
        ("g_embedded_patch_embed_b", "weights/patch_embed_b.bin", "m->pe_b"),
        ("g_embedded_cls_head_w", "weights/cls_head_w.bin", "m->ch_w"),
        ("g_embedded_cls_head_b", "weights/cls_head_b.bin", "m->ch_b"),
    ]

    for layer in range(num_layers):
        assets.extend(
            [
                (f"g_embedded_layer_{layer}_in_proj_w", f"weights/layer_{layer}/in_proj_w.bin", f"m->ip_w[{layer}]"),
                (f"g_embedded_layer_{layer}_in_proj_b", f"weights/layer_{layer}/in_proj_b.bin", f"m->ip_b[{layer}]"),
                (f"g_embedded_layer_{layer}_conv_w", f"weights/layer_{layer}/conv_w.bin", f"m->cv_w[{layer}]"),
                (f"g_embedded_layer_{layer}_conv_b", f"weights/layer_{layer}/conv_b.bin", f"m->cv_b[{layer}]"),
                (f"g_embedded_layer_{layer}_out_proj_w", f"weights/layer_{layer}/out_proj_w.bin", f"m->op_w[{layer}]"),
                (f"g_embedded_layer_{layer}_out_proj_b", f"weights/layer_{layer}/out_proj_b.bin", f"m->op_b[{layer}]"),
                (f"g_embedded_layer_{layer}_A", f"weights/layer_{layer}/A.bin", f"m->ssm_A[{layer}]"),
                (f"g_embedded_layer_{layer}_B", f"weights/layer_{layer}/B.bin", f"m->ssm_B[{layer}]"),
                (f"g_embedded_layer_{layer}_C", f"weights/layer_{layer}/C.bin", f"m->ssm_C[{layer}]"),
            ]
        )

    arrays = []
    total_bytes = 0
    for symbol, relpath, _dst in assets:
        data = read_file(relpath)
        arrays.append(emit_array(symbol, data))
        total_bytes += len(data)

    copy_lines = [
        "    rc = copy_blob(&m->cfg, sizeof(m->cfg),",
        "                   g_embedded_config_bin, sizeof(g_embedded_config_bin),",
        "                   sizeof(model_config_t));",
        "    if (rc != EMBEDDED_MODEL_OK) return rc;",
        "",
        "    if (m->cfg.magic != MODEL_CONFIG_MAGIC) return EMBEDDED_MODEL_ERR_MAGIC;",
        f"    if (m->cfg.num_layers != {num_layers}u) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.num_layers > INF_MAX_LAYERS) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.d_model > INF_MAX_D_MODEL) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.d_inner > INF_MAX_D_INNER) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.patch_dim > INF_MAX_PATCH_DIM) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.num_classes > INF_MAX_CLASSES) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.seq_len > INF_MAX_SEQ) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.conv_kernel > INF_CONV_KERNEL) return EMBEDDED_MODEL_ERR_CONFIG;",
        "    if (m->cfg.d_inner != SSM_STATE_DIM) return EMBEDDED_MODEL_ERR_CONFIG;",
        "",
        "    d2i = 2u * m->cfg.d_inner;",
        "",
        "    rc = copy_blob(m->pe_w, sizeof(m->pe_w),",
        "                   g_embedded_patch_embed_w, sizeof(g_embedded_patch_embed_w),",
        "                   m->cfg.patch_dim * m->cfg.d_model * (u32)sizeof(float));",
        "    if (rc != EMBEDDED_MODEL_OK) return rc;",
        "    rc = copy_blob(m->pe_b, sizeof(m->pe_b),",
        "                   g_embedded_patch_embed_b, sizeof(g_embedded_patch_embed_b),",
        "                   m->cfg.d_model * (u32)sizeof(float));",
        "    if (rc != EMBEDDED_MODEL_OK) return rc;",
        "",
        "    rc = copy_blob(m->ch_w, sizeof(m->ch_w),",
        "                   g_embedded_cls_head_w, sizeof(g_embedded_cls_head_w),",
        "                   m->cfg.d_model * m->cfg.num_classes * (u32)sizeof(float));",
        "    if (rc != EMBEDDED_MODEL_OK) return rc;",
        "    rc = copy_blob(m->ch_b, sizeof(m->ch_b),",
        "                   g_embedded_cls_head_b, sizeof(g_embedded_cls_head_b),",
        "                   m->cfg.num_classes * (u32)sizeof(float));",
        "    if (rc != EMBEDDED_MODEL_OK) return rc;",
        "",
    ]

    for layer in range(num_layers):
        copy_lines.extend(
            [
                f"    rc = copy_blob(m->ip_w[{layer}], sizeof(m->ip_w[{layer}]),",
                f"                   g_embedded_layer_{layer}_in_proj_w, sizeof(g_embedded_layer_{layer}_in_proj_w),",
                "                   m->cfg.d_model * d2i * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->ip_b[{layer}], sizeof(m->ip_b[{layer}]),",
                f"                   g_embedded_layer_{layer}_in_proj_b, sizeof(g_embedded_layer_{layer}_in_proj_b),",
                "                   d2i * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->cv_w[{layer}], sizeof(m->cv_w[{layer}]),",
                f"                   g_embedded_layer_{layer}_conv_w, sizeof(g_embedded_layer_{layer}_conv_w),",
                "                   m->cfg.d_inner * m->cfg.conv_kernel * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->cv_b[{layer}], sizeof(m->cv_b[{layer}]),",
                f"                   g_embedded_layer_{layer}_conv_b, sizeof(g_embedded_layer_{layer}_conv_b),",
                "                   m->cfg.d_inner * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->op_w[{layer}], sizeof(m->op_w[{layer}]),",
                f"                   g_embedded_layer_{layer}_out_proj_w, sizeof(g_embedded_layer_{layer}_out_proj_w),",
                "                   m->cfg.d_inner * m->cfg.d_model * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->op_b[{layer}], sizeof(m->op_b[{layer}]),",
                f"                   g_embedded_layer_{layer}_out_proj_b, sizeof(g_embedded_layer_{layer}_out_proj_b),",
                "                   m->cfg.d_model * (u32)sizeof(float));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->ssm_A[{layer}], sizeof(m->ssm_A[{layer}]),",
                f"                   g_embedded_layer_{layer}_A, sizeof(g_embedded_layer_{layer}_A),",
                "                   m->cfg.d_inner * SSM_STATE_DIM * (u32)sizeof(s16));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->ssm_B[{layer}], sizeof(m->ssm_B[{layer}]),",
                f"                   g_embedded_layer_{layer}_B, sizeof(g_embedded_layer_{layer}_B),",
                "                   m->cfg.d_inner * SSM_STATE_DIM * (u32)sizeof(s16));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                f"    rc = copy_blob(m->ssm_C[{layer}], sizeof(m->ssm_C[{layer}]),",
                f"                   g_embedded_layer_{layer}_C, sizeof(g_embedded_layer_{layer}_C),",
                "                   m->cfg.d_inner * SSM_STATE_DIM * (u32)sizeof(s16));",
                "    if (rc != EMBEDDED_MODEL_OK) return rc;",
                "",
            ]
        )

    source = f"""/* Auto-generated by vitis_app/generate_embedded_model.py.
 * Source model export: model/sd_export
 * Do not edit this file manually.
 */

#include "embedded_model.h"

#include <string.h>

{chr(10).join(arrays)}

static int copy_blob(void *dst, u32 dst_size,
                     const unsigned char *src, u32 src_size,
                     u32 expected_size) {{
    if (src_size != expected_size || src_size > dst_size) {{
        return EMBEDDED_MODEL_ERR_SIZE;
    }}
    memcpy(dst, src, src_size);
    return EMBEDDED_MODEL_OK;
}}

u32 embedded_model_total_bytes(void) {{
    return {total_bytes}u;
}}

int embedded_model_load(model_t *m) {{
    u32 d2i;
    int rc;

    if (m == 0) return EMBEDDED_MODEL_ERR_CONFIG;

    memset(m, 0, sizeof(*m));

{chr(10).join(copy_lines)}
    return EMBEDDED_MODEL_OK;
}}
"""

    OUT_C.write_text(source, encoding="ascii", newline="\n")

    print("Generated embedded model source:")
    print(f"  output: {OUT_C}")
    print(f"  layers: {num_layers}")
    print(f"  config: magic=0x{magic:08X} d_model={d_model} d_inner={d_inner} seq={seq_len}")
    print(f"  bytes : {total_bytes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
