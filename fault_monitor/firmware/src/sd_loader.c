// sd_loader.c
// SD card weight loader implementation using Xilinx FatFs.

#include "sd_loader.h"
#include "xil_printf.h"
#include <string.h>
#include <stdio.h>

// ---------------------------------------------------------------------------
// Module-level FatFs objects (static — no heap needed)
// ---------------------------------------------------------------------------
static FATFS g_fs;          // File system object (mounted once)
static int   g_mounted = 0; // Mount state

// ---------------------------------------------------------------------------
// sd_init
// ---------------------------------------------------------------------------
int sd_init(void) {
    FRESULT res = f_mount(&g_fs, SD_DRIVE, 1 /* mount now */);
    if (res != FR_OK) {
        xil_printf("[SD] Mount failed  res=%d\r\n", (int)res);
        return SD_ERR_MOUNT;
    }
    g_mounted = 1;
    xil_printf("[SD] FAT filesystem mounted on %s\r\n", SD_DRIVE);
    return SD_OK;
}

// ---------------------------------------------------------------------------
// Internal helper: open + read exactly byte_count bytes + close
// ---------------------------------------------------------------------------
static int sd_read_file(const char *path, void *buf, u32 byte_count) {
    if (!g_mounted) {
        xil_printf("[SD] Not mounted — call sd_init() first\r\n");
        return SD_ERR_MOUNT;
    }

    FIL   fil;
    FRESULT res = f_open(&fil, path, FA_READ);
    if (res != FR_OK) {
        xil_printf("[SD] Cannot open '%s'  res=%d\r\n", path, (int)res);
        return SD_ERR_OPEN;
    }

    // Verify the file is exactly the expected size
    u32 fsize = (u32)f_size(&fil);
    if (fsize < byte_count) {
        xil_printf("[SD] '%s': expected %lu B, got %lu B\r\n",
                   path, (unsigned long)byte_count, (unsigned long)fsize);
        f_close(&fil);
        return SD_ERR_SIZE;
    }

    UINT br = 0;
    res = f_read(&fil, buf, byte_count, &br);
    f_close(&fil);

    if (res != FR_OK || br != byte_count) {
        xil_printf("[SD] Read error on '%s'  res=%d  br=%u\r\n",
                   path, (int)res, (unsigned)br);
        return SD_ERR_READ;
    }

    return SD_OK;
}

// ---------------------------------------------------------------------------
// sd_load_config
// ---------------------------------------------------------------------------
int sd_load_config(model_config_t *cfg) {
    int rc = sd_read_file(SD_CONFIG_PATH, cfg, sizeof(model_config_t));
    if (rc != SD_OK) return rc;

    if (cfg->magic != MODEL_CONFIG_MAGIC) {
        xil_printf("[SD] config.bin: bad magic 0x%08X (expected 0x%08X)\r\n",
                   (unsigned)cfg->magic, (unsigned)MODEL_CONFIG_MAGIC);
        return SD_ERR_MAGIC;
    }

    xil_printf("[SD] Model config:\r\n");
    xil_printf("       layers=%u  d_model=%u  d_inner=%u\r\n",
               (unsigned)cfg->num_layers, (unsigned)cfg->d_model,
               (unsigned)cfg->d_inner);
    xil_printf("       patch=%u  img=%ux%ux%u  classes=%u  seq=%u\r\n",
               (unsigned)cfg->patch_size,
               (unsigned)cfg->image_width, (unsigned)cfg->image_height,
               (unsigned)cfg->image_channels,
               (unsigned)cfg->num_classes, (unsigned)cfg->seq_len);
    return SD_OK;
}

// ---------------------------------------------------------------------------
// sd_load_f32
// ---------------------------------------------------------------------------
int sd_load_f32(const char *path, float *buf, u32 count) {
    return sd_read_file(path, buf, count * sizeof(float));
}

// ---------------------------------------------------------------------------
// sd_load_s16
// ---------------------------------------------------------------------------
int sd_load_s16(const char *path, s16 *buf, u32 count) {
    return sd_read_file(path, buf, count * sizeof(s16));
}

// ---------------------------------------------------------------------------
// sd_layer_path
// ---------------------------------------------------------------------------
void sd_layer_path(char *out, int layer_idx, const char *filename) {
    // Produces e.g. "0:/weights/layer_3/conv_w.bin"
    snprintf(out, 64, "0:/weights/layer_%d/%s", layer_idx, filename);
}
