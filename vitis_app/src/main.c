// main.c
// Ouroboros SSM Accelerator — bare-metal application entry point.
//
// Boot sequence:
//   1. Enable D-cache / I-cache
//   2. Initialise UART1 via EMIO/FTDI at 921600 baud
//   3. Soft-reset the SSM AXI peripheral
//   4. Load embedded model assets from the ELF (JTAG/Vitis path)
//      or fall back to SD card assets if needed
//   5. Main inference loop:
//        a. Receive image over UART (IMG:<w>:<h>:<fmt>\n + pixels)
//        b. Run full Mamba inference pipeline (ARM + PL SSM)
//        c. Send result over UART (RESULT:<...>\n)
//        d. Print benchmark to console (xil_printf -> UART1 after BSP regen)
//
// CIFAR-10 class labels are printed to the console for human-readable output.
// The RESULT line carries the numeric class index so the PC host can decode
// it using its own label table.

#include "xil_cache.h"
#include "xil_printf.h"
#include "xparameters.h"

#include "uart_protocol.h"
#include "embedded_model.h"
#include "ssm_driver.h"
#include "sd_loader.h"
#include "inference.h"

// ---------------------------------------------------------------------------
// Class label tables (choose at runtime based on num_classes in config)
// ---------------------------------------------------------------------------
static const char *MNIST_LABELS[10] = {
    "0","1","2","3","4","5","6","7","8","9"
};

static const char *CIFAR10_LABELS[10] = {
    "airplane","automobile","bird","cat","deer",
    "dog","frog","horse","ship","truck"
};

static const char *label_for(const model_config_t *cfg, int class_id) {
    if (class_id < 0 || class_id >= (int)cfg->num_classes) return "unknown";
    if (cfg->image_height == 28 && cfg->image_width == 28)  // MNIST
        return (class_id < 10) ? MNIST_LABELS[class_id] : "?";
    return (class_id < 10) ? CIFAR10_LABELS[class_id] : "?";
}

// ---------------------------------------------------------------------------
// Static allocation for model weights and pixel buffer
// (avoids dynamic allocation; lives in .bss in DDR)
// ---------------------------------------------------------------------------
static model_t     g_model;
static u8          g_pixel_buf[UART_PIXEL_BUF_SIZE];

// ---------------------------------------------------------------------------
// Banner
// ---------------------------------------------------------------------------
static void print_banner(void) {
    uart_send_str("\r\n");
    uart_send_str("============================================\r\n");
    uart_send_str("  Ouroboros — Vision Mamba SSM Accelerator\r\n");
    uart_send_str("  Zynq-7020 (Numato Styx)  |  PL @ 100 MHz\r\n");
    uart_send_str("============================================\r\n");
    uart_send_str("  SSM core: N=16, SEQ_LEN=196, Q4.12\r\n");
#if INF_SSM_BACKEND == INF_SSM_BACKEND_HW
    uart_send_str("  SSM backend : HW (PL accelerator)\r\n");
#else
    uart_send_str("  SSM backend : SW (ARM float32 reference)\r\n");
#endif
    uart_send_str("  Waiting for IMG frames on UART1 via EMIO (921600 baud)\r\n");
    uart_send_str("  Protocol: IMG:<w>:<h>:<fmt>\\n + raw pixels\r\n");
    uart_send_str("============================================\r\n\r\n");
}

static int load_model_assets(model_t *model) {
    int rc;

    xil_printf("[BOOT] Loading embedded model from ELF...\r\n");
    rc = embedded_model_load(model);
    if (rc == EMBEDDED_MODEL_OK) {
        xil_printf("[BOOT] Embedded model loaded (%lu bytes)\r\n",
                   (unsigned long)embedded_model_total_bytes());
        xil_printf("[BOOT] Model config:\r\n");
        xil_printf("       layers=%u  d_model=%u  d_inner=%u\r\n",
                   (unsigned)model->cfg.num_layers,
                   (unsigned)model->cfg.d_model,
                   (unsigned)model->cfg.d_inner);
        xil_printf("       patch=%u  img=%ux%ux%u  classes=%u  seq=%u\r\n",
                   (unsigned)model->cfg.patch_size,
                   (unsigned)model->cfg.image_width,
                   (unsigned)model->cfg.image_height,
                   (unsigned)model->cfg.image_channels,
                   (unsigned)model->cfg.num_classes,
                   (unsigned)model->cfg.seq_len);
        return 0;
    }

    xil_printf("[BOOT] Embedded model load failed (%d), trying SD fallback...\r\n", rc);

    rc = sd_init();
    if (rc != SD_OK) {
        xil_printf("[BOOT] SD init failed (%d)\r\n", rc);
        return rc;
    }

    rc = sd_load_config(&model->cfg);
    if (rc != SD_OK) {
        xil_printf("[BOOT] config.bin load failed (%d)\r\n", rc);
        return rc;
    }

    rc = model_load_weights(model);
    if (rc != 0) {
        xil_printf("[BOOT] weight load failed (%d)\r\n", rc);
        return rc;
    }

    return 0;
}

// ---------------------------------------------------------------------------
// main
// ---------------------------------------------------------------------------
int main(void) {
    // ---- Cache enable -------------------------------------------------------
    Xil_DCacheEnable();
    Xil_ICacheEnable();

    // ---- UART ---------------------------------------------------------------
    uart_protocol_init();
    print_banner();

    // ---- SSM peripheral reset -----------------------------------------------
    xil_printf("[BOOT] Resetting SSM peripheral at 0x%08X...\r\n",
               (unsigned)SSM_BASE_ADDR);
    ssm_init(SSM_BASE_ADDR);

    // ---- Model assets -------------------------------------------------------
    int rc = load_model_assets(&g_model);
    if (rc != 0) goto error_halt;

    // Verify d_inner matches hardware state dimension
    if (g_model.cfg.d_inner != SSM_STATE_DIM) {
        xil_printf("[BOOT] FATAL: d_inner=%u != SSM_STATE_DIM=%u\r\n",
                   (unsigned)g_model.cfg.d_inner, SSM_STATE_DIM);
        xil_printf("       Retrain with d_inner=%u or modify the RTL.\r\n",
                   SSM_STATE_DIM);
        goto error_halt;
    }

    xil_printf("[BOOT] Ready!  %u layers, d_model=%u, seq=%u\r\n",
               (unsigned)g_model.cfg.num_layers,
               (unsigned)g_model.cfg.d_model,
               (unsigned)g_model.cfg.seq_len);
    uart_send_str("READY\r\n");   // Signal to host_app.py that we are up

    // =========================================================
    // Main inference loop
    // =========================================================
    while (1) {
        u32 img_w, img_h, img_fmt;

        // --- Receive image from PC ----------------------------------------
        rc = uart_receive_image(g_pixel_buf, &img_w, &img_h, &img_fmt);
        if (rc != UART_OK) {
            xil_printf("[LOOP] uart_receive_image error %d\r\n", rc);
            uart_send_str("ERROR:BAD_IMAGE\r\n");
            continue;
        }

        xil_printf("[LOOP] Received %ux%u fmt=%u (%u bytes)\r\n",
                   (unsigned)img_w, (unsigned)img_h, (unsigned)img_fmt,
                   (unsigned)(img_w * img_h *
                              ((img_fmt == IMG_FORMAT_RGB) ? 3u : 1u)));

        // --- Run inference --------------------------------------------------
        inference_result_t result;
        run_inference(&g_model,
                      g_pixel_buf,
                      img_w, img_h, img_fmt,
                      SSM_BASE_ADDR,
                      &result);

        // --- Transmit result to PC ------------------------------------------
        uart_send_result(result.class_id,
                         result.confidence_pct,
                         result.ssm_cycles,
                         result.time_us);

        // --- Human-readable console output ---------------------------------
        xil_printf("\r\n--- Inference result ---\r\n");
        xil_printf("  Prediction : %s (class %d)\r\n",
                   label_for(&g_model.cfg, result.class_id),
                   result.class_id);
        xil_printf("  Confidence : %d%%\r\n", result.confidence_pct);
        xil_printf("  SSM cycles : %lu  (~%.2f ms)\r\n",
                   (unsigned long)result.ssm_cycles,
                   (float)result.ssm_cycles / 100000.0f);  // @100MHz, /1e5 = ms
        xil_printf("  Total time : %lu us\r\n",
                   (unsigned long)result.time_us);

        // Print top-3 predictions
        xil_printf("  Top scores :");
        for (int i = 0; i < (int)g_model.cfg.num_classes; i++) {
            if (result.logits[i] > 0.03f)   // show classes with > 3% confidence
                xil_printf("  %s=%.0f%%",
                           label_for(&g_model.cfg, i),
                           result.logits[i] * 100.0f);
        }
        xil_printf("\r\n------------------------\r\n\r\n");
    }

    /* unreachable */
    return 0;

error_halt:
    uart_send_str("ERROR:BOOT_FAILED\r\n");
    xil_printf("[BOOT] System halted. Check embedded model generation, SD fallback, and rebuild.\r\n");
    while (1) { /* spin */ }
    return 1;
}
