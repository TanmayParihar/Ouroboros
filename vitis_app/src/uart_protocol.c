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
int uart_receive_image(u8 *pixels, u32 *out_w, u32 *out_h, u32 *out_fmt) {
    // ---- Read the ASCII header line: "IMG:<w>:<h>:<fmt>\n" ----
    char hdr[64];
    int  hdr_len = 0;

    while (1) {
        char c = (char)uart_recv_byte();
        if (c == '\n' || c == '\r') break;
        if (hdr_len < (int)sizeof(hdr) - 1)
            hdr[hdr_len++] = c;
    }
    hdr[hdr_len] = '\0';

    // Expect "IMG:<w>:<h>:<fmt>"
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
    u32 pixel_count = w * h * channels;

    if (w > UART_MAX_WIDTH || h > UART_MAX_HEIGHT || pixel_count > UART_PIXEL_BUF_SIZE) {
        xil_printf("[UART] Image too large: %ux%ux%u\r\n",
                   (unsigned)w, (unsigned)h, (unsigned)channels);
        return UART_ERR_SIZE;
    }

    // ---- Read raw pixel payload ----
    for (u32 i = 0; i < pixel_count; i++)
        pixels[i] = uart_recv_byte();

    *out_w   = w;
    *out_h   = h;
    *out_fmt = fmt;
    return UART_OK;
}

// ---------------------------------------------------------------------------
// uart_send_result
// ---------------------------------------------------------------------------
void uart_send_result(int class_id, int confidence_pct,
                      u32 cycles, u32 time_us) {
    char buf[96];
    // "RESULT:<class_id>:<confidence_pct>:<cycles>:<time_us>\n"
    snprintf(buf, sizeof(buf), "RESULT:%d:%d:%u:%u\n",
             class_id, confidence_pct,
             (unsigned int)cycles, (unsigned int)time_us);
    uart_send_str(buf);
}
