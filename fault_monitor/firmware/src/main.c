// main.c
// Ouroboros SSM Accelerator - bare-metal application entry point (v2).
//
// Boot sequence:
//   1. Enable caches, init UART1 (EMIO/FTDI) at 921600 baud
//   2. Soft-reset the SSM AXI peripheral
//   3. Load the model embedded in the ELF (or the SD-card fallback)
//   4. Command loop (one text line per command, see uart_protocol.h):
//        SPEC:<n>:<fmt>      + n x u16  -> PROBS:... / PERF:... / RESULT:...   (MineBoros)
//        IMG:<w>:<h>:<fmt>   + pixels   -> PROBS:... / RESULT:...
//        INFO                           -> INFO:...
//        LOADW:<n>:<crc>     + blob     -> OK:LOADW:<crc> | ERROR:LOADW:<why>
//
// v2 vs v1: INFO/LOADW/PROBS are new; IMG/RESULT are unchanged so the v1
// host_app.py keeps working.  A model pushed with LOADW lives in RAM only: a
// reset falls back to the model embedded in the ELF.

#include "xil_cache.h"
#include "xil_printf.h"
#include "xparameters.h"
#include <string.h>
#include <stdio.h>

#include "uart_protocol.h"
#include "embedded_model.h"
#include "model_blob.h"
#include "ssm_driver.h"
#include "sd_loader.h"
#include "inference.h"
#include "audio_loop.h"

static model_t g_model;
static u32     g_model_crc;                         // CRC-32 of the blob in g_model
static u8      g_pixel_buf[UART_PIXEL_BUF_SIZE];
static u16     g_spec_buf[UART_SPEC_MAX_BANDS];     // SPEC payload (MineBoros)
static u8      g_blob_buf[MODEL_BLOB_MAX_BYTES];    // LOADW staging buffer

static void print_banner(void) {
    uart_send_str("\r\n============================================\r\n");
    uart_send_str("  Ouroboros fault monitor - Mamba on the accelerator, MAX9814 microphone\r\n");
    uart_send_str("  Zynq-7020 (Numato Styx)  |  PL @ 100 MHz\r\n");
    uart_send_str("============================================\r\n");
#if INF_SSM_BACKEND == INF_SSM_BACKEND_HW
    uart_send_str("  SSM backend : HW (PL accelerator)\r\n");
#else
    uart_send_str("  SSM backend : SW (ARM float32 reference)\r\n");
#endif
    uart_send_str("  Commands: MIC / SPEC / IMG / INFO / LOADW  (921600 baud)\r\n");
    uart_send_str("============================================\r\n\r\n");
}

static int load_model_assets(model_t *model) {
    int rc = embedded_model_load(model);
    if (rc == EMBEDDED_MODEL_OK) {
        g_model_crc = embedded_model_crc32();
        xil_printf("[BOOT] Embedded model loaded (%lu bytes, crc %08x)\r\n",
                   (unsigned long)embedded_model_total_bytes(), (unsigned)g_model_crc);
        return 0;
    }

    xil_printf("[BOOT] Embedded model load failed (%d), trying SD fallback...\r\n", rc);
    rc = sd_init();
    if (rc != SD_OK) return rc;
    rc = sd_load_config(&model->cfg);
    if (rc != SD_OK) return rc;
    rc = model_load_weights(model);
    g_model_crc = 0;   // unknown: the host will push its own copy if it wants one
    return rc;
}

// Tell the accelerator how many hidden-state elements this model really uses.  Models exported by
// quantize_export / the training pipeline only populate slot 0 of A/B/C, so the core can skip the other
// 15 elements per token.  The count is derived from the model itself (highest non-zero slot + 1), so a
// model that does use more slots keeps working, just slower.  Old bitstreams (no register) stay at 16.
static void configure_accelerator(const model_t *m) {
    int need = 1;
    for (u32 l = 0; l < m->cfg.num_layers; l++)
        for (u32 c = 0; c < m->cfg.d_inner; c++)
            for (int s = 1; s < SSM_STATE_DIM; s++)
                if ((m->ssm_A[l][c][s] | m->ssm_B[l][c][s] | m->ssm_C[l][c][s]) != 0 && s + 1 > need)
                    need = s + 1;
    if (ssm_set_n_active(SSM_BASE_ADDR, need))
        xil_printf("[SSM] N_ACTIVE=%d of %d elements per token (fast mode)\r\n", need, SSM_STATE_DIM);
    else
        xil_printf("[SSM] bitstream has no N_ACTIVE register: all %d elements per token\r\n", SSM_STATE_DIM);
}

static const char *blob_err_name(int rc) {
    switch (rc) {
    case MODEL_BLOB_ERR_SIZE:   return "SIZE";
    case MODEL_BLOB_ERR_MAGIC:  return "MAGIC";
    default:                    return "CONFIG";
    }
}

static void send_info(void) {
    const model_config_t *c = &g_model.cfg;
    uart_send_info(c->num_layers, c->d_model, c->d_inner, c->patch_size,
                   c->image_height, c->image_width, c->image_channels,
                   c->num_classes, g_model_crc, (u32)g_ssm_n_active);
}

// LOADW:<nbytes>:<crc32hex>  - the blob always has to be drained from the UART
// (even when rejected) or its bytes would be parsed as commands.
static void handle_loadw(const char *hdr) {
    unsigned long nbytes = 0, crc = 0;
    if (sscanf(hdr + 6, "%lu:%lx", &nbytes, &crc) != 2) {
        uart_send_str("ERROR:LOADW:HEADER\n");
        return;
    }
    if (nbytes > MODEL_BLOB_MAX_BYTES) {
        // Too big to buffer: swallow it so the stream stays in sync, then refuse.
        for (unsigned long i = 0; i < nbytes; i++) (void)uart_recv_byte();
        uart_send_str("ERROR:LOADW:TOOBIG\n");
        return;
    }
    uart_recv_bytes(g_blob_buf, (u32)nbytes);

    if (model_crc32(g_blob_buf, (u32)nbytes) != (u32)crc) {
        uart_send_str("ERROR:LOADW:CRC\n");
        return;
    }
    int rc = model_parse_blob(&g_model, g_blob_buf, (u32)nbytes);
    if (rc != MODEL_BLOB_OK) {
        char msg[40];
        snprintf(msg, sizeof(msg), "ERROR:LOADW:%s\n", blob_err_name(rc));
        uart_send_str(msg);
        return;
    }
    g_model_crc = (u32)crc;
    configure_accelerator(&g_model);
    xil_printf("[LOADW] New model active: %u layers d_model=%u classes=%u crc=%08x\r\n",
               (unsigned)g_model.cfg.num_layers, (unsigned)g_model.cfg.d_model,
               (unsigned)g_model.cfg.num_classes, (unsigned)g_model_crc);
    char ok[32];
    snprintf(ok, sizeof(ok), "OK:LOADW:%08x\n", (unsigned)g_model_crc);
    uart_send_str(ok);
}

// SPEC:<n_bands>:<fmt> + n_bands x u16 (LE).  The payload is always drained so the stream stays in sync.
static void handle_spec(const char *hdr) {
    u32 n_bands, fmt;
    if (uart_parse_spec_header(hdr, &n_bands, &fmt) != UART_OK) {
        uart_send_str("ERROR:BAD_SPEC\n");
        return;
    }
    if (n_bands == 0 || n_bands > UART_SPEC_MAX_BANDS) {
        for (u32 i = 0; i < n_bands * 2u; i++) (void)uart_recv_byte();
        uart_send_str("ERROR:BAD_SPEC\n");
        return;
    }
    uart_recv_bytes((u8 *)g_spec_buf, n_bands * 2u);
    if (fmt != SPEC_FORMAT_U16 || g_model.cfg.image_height != 1 || g_model.cfg.image_width != n_bands) {
        uart_send_str("ERROR:WRONG_MODEL\n");       // not a spectrum model, or another band count
        return;
    }

    inference_result_t result;
    run_spectrum(&g_model, g_spec_buf, n_bands, SSM_BASE_ADDR, &result);

    uart_send_probs(result.logits, (int)g_model.cfg.num_classes);
    {
        const char *names[INF_ST_COUNT];
        for (int i = 0; i < INF_ST_COUNT; i++) names[i] = inf_stage_name(i);
        uart_send_perf(names, result.prof.us, INF_ST_COUNT, result.time_us);
    }
    uart_send_result(result.class_id, result.confidence_pct, result.ssm_cycles, result.time_us);
    xil_printf("[LOOP] spec class=%d conf=%d%% total=%u us\r\n", result.class_id,
               result.confidence_pct, (unsigned)result.time_us);
}

// MIC:1 - stream the microphone: F: frames + D: decisions until MIC:0 (see faultmon/protocol.py)
static void handle_mic(void) {
    if (!audio_model_ok(&g_model)) {
        uart_send_str("E:WRONG_MODEL\n");          // push a fault-monitor .ouro first (the app does this itself)
        return;
    }
    if (audio_stream(&g_model, SSM_BASE_ADDR) < 0)
        uart_send_str("E:NO_MIC\n");               // the bitstream has no microphone block (rtl/add_mic_to_bd.tcl)
}

static void handle_image(const char *hdr) {
    u32 img_w, img_h, img_fmt;
    int rc = uart_parse_image_header(hdr, &img_w, &img_h, &img_fmt);
    if (rc != UART_OK) {
        uart_send_str("ERROR:BAD_IMAGE\n");
        return;
    }
    uart_recv_bytes(g_pixel_buf, img_w * img_h * ((img_fmt == IMG_FORMAT_RGB) ? 3u : 1u));
    if (g_model.cfg.image_height == 1) {            // a spectrum model cannot read images
        uart_send_str("ERROR:WRONG_MODEL\n");
        return;
    }

    inference_result_t result;
    run_inference(&g_model, g_pixel_buf, img_w, img_h, img_fmt, SSM_BASE_ADDR, &result);

    uart_send_probs(result.logits, (int)g_model.cfg.num_classes);
    {
        const char *names[INF_ST_COUNT];
        for (int i = 0; i < INF_ST_COUNT; i++) names[i] = inf_stage_name(i);
        uart_send_perf(names, result.prof.us, INF_ST_COUNT, result.time_us);
    }
    uart_send_result(result.class_id, result.confidence_pct, result.ssm_cycles, result.time_us);
    xil_printf("[LOOP] class=%d conf=%d%% total=%u us\r\n", result.class_id,
               result.confidence_pct, (unsigned)result.time_us);
}

int main(void) {
    Xil_DCacheEnable();
    Xil_ICacheEnable();

    uart_protocol_init();
    print_banner();

    xil_printf("[BOOT] Resetting SSM peripheral at 0x%08X...\r\n", (unsigned)SSM_BASE_ADDR);
    ssm_init(SSM_BASE_ADDR);

    int rc = load_model_assets(&g_model);
    if (rc != 0) goto error_halt;

    if (g_model.cfg.d_inner != SSM_STATE_DIM) {
        xil_printf("[BOOT] FATAL: d_inner=%u != SSM_STATE_DIM=%u\r\n",
                   (unsigned)g_model.cfg.d_inner, SSM_STATE_DIM);
        goto error_halt;
    }

    configure_accelerator(&g_model);
    xil_printf("[BOOT] Ready!  %u layers, d_model=%u, seq=%u\r\n",
               (unsigned)g_model.cfg.num_layers, (unsigned)g_model.cfg.d_model,
               (unsigned)g_model.cfg.seq_len);
    uart_send_str("READY\r\n");

    while (1) {
        char hdr[UART_LINE_MAX];
        uart_read_line(hdr, sizeof(hdr));

        if (strcmp(hdr, "MIC:1") == 0)             handle_mic();
        else if (strcmp(hdr, "MIC:0") == 0)        { /* not streaming: nothing to stop */ }
        else if (strncmp(hdr, "SPEC:", 5) == 0)   handle_spec(hdr);
        else if (strncmp(hdr, "IMG:", 4) == 0)    handle_image(hdr);
        else if (strncmp(hdr, "LOADW:", 6) == 0)  handle_loadw(hdr);
        else if (strcmp(hdr, "INFO") == 0)        send_info();
        else {
            xil_printf("[LOOP] unknown command '%s'\r\n", hdr);
            uart_send_str("ERROR:BAD_COMMAND\n");
        }
    }

error_halt:
    uart_send_str("ERROR:BOOT_FAILED\r\n");
    xil_printf("[BOOT] System halted. Check embedded model generation and rebuild.\r\n");
    while (1) { /* spin */ }
    return 1;
}
