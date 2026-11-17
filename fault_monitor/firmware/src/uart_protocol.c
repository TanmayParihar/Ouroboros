// uart_protocol.c
// UART image-transfer and result protocol implementation.

#include "uart_protocol.h"
#include "xil_printf.h"
#include "xparameters.h"
#include <string.h>
#include <stdio.h>

// ---------------------------------------------------------------------------
// Module-level UART driver instance
// ---------------------------------------------------------------------------
static XUartPs g_uart;
static int g_uart_ready = 0;

// ---------------------------------------------------------------------------
// uart_protocol_init
// ---------------------------------------------------------------------------
void uart_protocol_init(void) {
    XUartPs_Config *cfg = XUartPs_LookupConfig(UART_DEVICE_ID);
    if (!cfg) {
        xil_printf("[UART] LookupConfig failed\r\n");
        return;
    }

    int rc = XUartPs_CfgInitialize(&g_uart, cfg, cfg->BaseAddress);
    if (rc != XST_SUCCESS) {
        xil_printf("[UART] CfgInitialize failed: %d\r\n", rc);
        return;
    }

    XUartPs_SetBaudRate(&g_uart, UART_BAUD_FAST);

    // 8N1, no flow control
    XUartPs_SetDataFormat(&g_uart, &(XUartPsFormat){
        .BaudRate    = UART_BAUD_FAST,
        .DataBits    = XUARTPS_FORMAT_8_BITS,
        .Parity      = XUARTPS_FORMAT_NO_PARITY,
        .StopBits    = XUARTPS_FORMAT_1_STOP_BIT
    });

    // Flush any stale bytes
    while (XUartPs_IsReceiveData(cfg->BaseAddress))
        (void)XUartPs_RecvByte(cfg->BaseAddress);

    g_uart_ready = 1;
    xil_printf("[UART] Ready at %u baud\r\n", (unsigned)UART_BAUD_FAST);
}

// ---------------------------------------------------------------------------
// Low-level byte I/O
// ---------------------------------------------------------------------------
void uart_send_byte(u8 b) {
    XUartPs_SendByte(g_uart.Config.BaseAddress, b);
}

u8 uart_recv_byte(void) {
    return XUartPs_RecvByte(g_uart.Config.BaseAddress);
}

void uart_send_str(const char *s) {
    while (*s) uart_send_byte((u8)*s++);
}

// ---------------------------------------------------------------------------
// uart_receive_image
// ---------------------------------------------------------------------------
int uart_try_read_line(char *buf, int max) {
    static char acc[UART_LINE_MAX];
    static int n = 0;
    while (XUartPs_IsReceiveData(g_uart.Config.BaseAddress)) {
        char c = (char)XUartPs_RecvByte(g_uart.Config.BaseAddress);
        if (c == '\n' || c == '\r') {
            if (n == 0) continue;
            acc[n] = '\0';
            int len = n < max - 1 ? n : max - 1;
            memcpy(buf, acc, (size_t)len);
            buf[len] = '\0';
            n = 0;
            return 1;
        }
        if (n < UART_LINE_MAX - 1) acc[n++] = c;
    }
    return 0;
}

void uart_read_line(char *buf, int max) {
    int n = 0;
    while (1) {
        char c = (char)uart_recv_byte();
        if (c == '\n' || c == '\r') {
            if (n == 0) continue;           // swallow empty lines / CRLF tails
            break;
        }
        if (n < max - 1) buf[n++] = c;
    }
    buf[n] = '\0';
}

void uart_recv_bytes(u8 *dst, u32 n) {
    for (u32 i = 0; i < n; i++) dst[i] = uart_recv_byte();
}

int uart_parse_image_header(const char *hdr, u32 *out_w, u32 *out_h, u32 *out_fmt) {
    if (hdr[0] != 'I' || hdr[1] != 'M' || hdr[2] != 'G' || hdr[3] != ':') {
        xil_printf("[UART] Bad header: '%s'\r\n", hdr);
        return UART_ERR_HEADER;
    }
    u32 w = 0, h = 0, fmt = 0;
    if (sscanf(hdr + 4, "%lu:%lu:%lu", &w, &h, &fmt) != 3) {
        xil_printf("[UART] Cannot parse header: '%s'\r\n", hdr);
        return UART_ERR_HEADER;
    }
    u32 channels = (fmt == IMG_FORMAT_RGB) ? 3u : 1u;
    if (w == 0 || h == 0 || w > UART_MAX_WIDTH || h > UART_MAX_HEIGHT ||
        w * h * channels > UART_PIXEL_BUF_SIZE) {
        xil_printf("[UART] Image too large: %ux%ux%u\r\n",
                   (unsigned)w, (unsigned)h, (unsigned)channels);
        return UART_ERR_SIZE;
    }
    *out_w = w; *out_h = h; *out_fmt = fmt;
    return UART_OK;
}

int uart_parse_spec_header(const char *hdr, u32 *n_bands, u32 *fmt) {
    unsigned long n = 0, f = 0;
    if (strncmp(hdr, "SPEC:", 5) != 0 || sscanf(hdr + 5, "%lu:%lu", &n, &f) != 2) {
        xil_printf("[UART] Cannot parse SPEC header: '%s'\r\n", hdr);
        return UART_ERR_HEADER;
    }
    *n_bands = (u32)n;       // size is validated by the caller (it also has to drain the payload)
    *fmt = (u32)f;
    return UART_OK;
}

// v1 entry point, kept for compatibility: header + payload in one call.
int uart_receive_image(u8 *pixels, u32 *out_w, u32 *out_h, u32 *out_fmt) {
    char hdr[UART_LINE_MAX];
    uart_read_line(hdr, sizeof(hdr));
    int rc = uart_parse_image_header(hdr, out_w, out_h, out_fmt);
    if (rc != UART_OK) return rc;
    uart_recv_bytes(pixels, *out_w * *out_h * ((*out_fmt == IMG_FORMAT_RGB) ? 3u : 1u));
    return UART_OK;
}

void uart_send_probs(const float *probs, int n) {
    char buf[96];
    int len = snprintf(buf, sizeof(buf), "PROBS:");
    for (int i = 0; i < n && len < (int)sizeof(buf) - 8; i++) {
        int v = (int)(probs[i] * 1000.0f + 0.5f);
        len += snprintf(buf + len, sizeof(buf) - len, i ? ",%d" : "%d", v);
    }
    snprintf(buf + len, sizeof(buf) - len, "\n");
    uart_send_str(buf);
}

void uart_send_perf(const char *const *names, const u32 *us, int n, u32 total_us) {
    char buf[320];
    int len = snprintf(buf, sizeof(buf), "PERF:");
    for (int i = 0; i < n && len < (int)sizeof(buf) - 24; i++)
        len += snprintf(buf + len, sizeof(buf) - len, "%s=%u,", names[i], (unsigned)us[i]);
    snprintf(buf + len, sizeof(buf) - len, "total=%u\n", (unsigned)total_us);
    uart_send_str(buf);
}

void uart_send_info(u32 layers, u32 d_model, u32 d_inner, u32 patch, u32 h, u32 w,
                    u32 ch, u32 classes, u32 model_crc, u32 n_active) {
    char buf[96];
    snprintf(buf, sizeof(buf), "INFO:%d:%u:%u:%u:%u:%u:%u:%u:%u:%08x:%u\n",
             UART_PROTO_VERSION, (unsigned)layers, (unsigned)d_model, (unsigned)d_inner,
             (unsigned)patch, (unsigned)h, (unsigned)w, (unsigned)ch, (unsigned)classes,
             (unsigned)model_crc, (unsigned)n_active);
    uart_send_str(buf);
}

// ---------------------------------------------------------------------------
// uart_send_result
// ---------------------------------------------------------------------------
void uart_send_result(int class_id, int confidence_pct,
                      u32 cycles, u32 time_us) {
    char buf[96];
    // "RESULT:<class_id>:<confidence_pct>:<cycles>:<time_us>\n"
    snprintf(buf, sizeof(buf), "RESULT:%d:%d:%lu:%lu\n",
             class_id, confidence_pct,
             (unsigned long)cycles, (unsigned long)time_us);
    uart_send_str(buf);
}
