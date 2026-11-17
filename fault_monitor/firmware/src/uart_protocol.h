// uart_protocol.h
// UART image-transfer and result protocol for the Ouroboros demo.
//
// Wire protocol (ASCII header + binary payload):
//
//   PC  → FPGA:  "IMG:<width>:<height>:<fmt>\n"  followed immediately by
//                width × height × channels raw uint8 pixel bytes
//                (row-major, channels interleaved for RGB)
//
//   FPGA → PC:   "RESULT:<class_id>:<confidence_pct>:<cycles>:<time_us>\n"
//
//   Format codes:
//     0 = IMG_FORMAT_GRAY  (channels = 1)
//     1 = IMG_FORMAT_RGB   (channels = 3)
//
// v2 additions (backwards compatible; a v1 host simply never sends them):
//
//   PC -> FPGA:  "INFO\n"
//   FPGA -> PC:  "INFO:<proto>:<layers>:<d_model>:<d_inner>:<patch>:<h>:<w>:<ch>:<classes>:<crc32hex>:<n_active>\n"
//
//   PC -> FPGA:  "LOADW:<nbytes>:<crc32hex>\n" followed by <nbytes> blob bytes
//   FPGA -> PC:  "OK:LOADW:<crc32hex>\n"  or  "ERROR:LOADW:<CRC|SIZE|MAGIC|CONFIG|TOOBIG>\n"
//
//   After an IMG the board sends  "PROBS:p0,p1,...\n"  (softmax x1000)  before RESULT.
//
// Baud rate: 921600 (configured at startup).
//   At 921600 baud a 28×28 greyscale frame (784 B) transfers in ~8.5 ms.
//   At 115200 baud the same frame takes ~68 ms — use UART_BAUD_FAST for demos.
//
// The implementation uses xuartps (PS UART1 via EMIO -> FTDI) directly for
// byte-level access.
// All calls block; there is no interrupt/DMA in this initial phase.

#ifndef UART_PROTOCOL_H
#define UART_PROTOCOL_H

#include "xil_types.h"
#include "xuartps.h"

// ---------------------------------------------------------------------------
// Hardware
// ---------------------------------------------------------------------------
/*
 * Vitis SDT BSPs may expose this UART using the peripheral name (UART1) while
 * also collapsing the only enabled xuartps instance to canonical index 0.
 * Accept either naming convention as long as the hardware base address maps to
 * PS UART1 on EMIO.
 */
#if defined(XPAR_UART1_BASEADDR)
#define UART_BASEADDR         XPAR_UART1_BASEADDR
#elif defined(XPAR_XUARTPS_1_BASEADDR)
#define UART_BASEADDR         XPAR_XUARTPS_1_BASEADDR
#elif defined(XPAR_XUARTPS_0_BASEADDR)
#define UART_BASEADDR         XPAR_XUARTPS_0_BASEADDR
#else
#error "UART1-on-EMIO UART base address is not present in the BSP."
#endif

/*
 * In the 2025.1 SDT flow, XUartPs_LookupConfig() is keyed by base address.
 */
#define UART_DEVICE_ID        UART_BASEADDR
#define UART_BAUD_FAST        921600u
#define UART_BAUD_SLOW        115200u

// ---------------------------------------------------------------------------
// Image limits (static buffers sized to these)
// ---------------------------------------------------------------------------
#define UART_MAX_WIDTH        128u
#define UART_MAX_HEIGHT       128u
#define UART_MAX_CHANNELS     3u
#define UART_PIXEL_BUF_SIZE   (UART_MAX_WIDTH * UART_MAX_HEIGHT * UART_MAX_CHANNELS)

// ---------------------------------------------------------------------------
// Format codes (must match host_app.py)
// ---------------------------------------------------------------------------
#define IMG_FORMAT_GRAY       0u
#define IMG_FORMAT_RGB        1u

// ---------------------------------------------------------------------------
// Return codes
// ---------------------------------------------------------------------------
#define UART_OK               0
#define UART_ERR_HEADER       1    // malformed / unexpected header
#define UART_ERR_SIZE         2    // image too large for buffer
#define UART_ERR_TIMEOUT      3

#define UART_PROTO_VERSION    2
#define UART_LINE_MAX         64

// MineBoros: "SPEC:<n_bands>:<fmt>\n" + n_bands little-endian uint16 (fmt 0 = x*65535, x in [0,1])
#define UART_SPEC_MAX_BANDS   4096u
#define SPEC_FORMAT_U16       0u


// ===========================================================================
// API
// ===========================================================================

/**
 * uart_protocol_init() — Initialise UART1 at UART_BAUD_FAST (921600).
 *
 * Flushes any pending Rx bytes and configures the PS UART peripheral.
 * Must be called before any other uart_* functions.
 */
void uart_protocol_init(void);

/**
 * uart_receive_image() — Block until a full IMG message is received.
 *
 * Parses the ASCII header, validates dimensions, then reads the raw pixel
 * payload into @pixels.
 *
 * @pixels   : caller-provided buffer, must be ≥ w × h × channels bytes.
 *             Use a static buffer of UART_PIXEL_BUF_SIZE bytes.
 * @out_w    : parsed image width
 * @out_h    : parsed image height
 * @out_fmt  : IMG_FORMAT_GRAY or IMG_FORMAT_RGB
 *
 * Returns UART_OK or UART_ERR_*.
 */
int uart_receive_image(u8 *pixels, u32 *out_w, u32 *out_h, u32 *out_fmt);

/**
 * uart_send_result() — Transmit a RESULT line.
 *
 * @class_id       : predicted class index (0 .. num_classes-1)
 * @confidence_pct : confidence as integer percentage (0 .. 100)
 * @cycles         : SSM hardware cycle count from CYCLE_COUNT register
 * @time_us        : total inference time in microseconds
 */
void uart_send_result(int class_id, int confidence_pct,
                      u32 cycles, u32 time_us);

/**
 * uart_read_line() - Block until a newline-terminated line arrives (CR/LF
 * stripped).  Empty lines are skipped; overlong lines are truncated to max-1.
 */
void uart_read_line(char *buf, int max);

/**
 * uart_parse_image_header() - Parse "IMG:<w>:<h>:<fmt>" (already read with
 * uart_read_line) and validate the size.  Returns UART_OK / UART_ERR_*.
 */
int uart_parse_image_header(const char *hdr, u32 *w, u32 *h, u32 *fmt);

/** uart_try_read_line() - non-blocking: collects bytes, returns 1 once a full line is in buf (CR/LF stripped). */
int uart_try_read_line(char *buf, int max);

/** uart_recv_bytes() - Blocking receive of n bytes into dst. */
void uart_recv_bytes(u8 *dst, u32 n);

/** uart_parse_spec_header() - parse "SPEC:<n_bands>:<fmt>" (already read with uart_read_line). */
int uart_parse_spec_header(const char *hdr, u32 *n_bands, u32 *fmt);

/** uart_send_probs() - "PROBS:p0,...,pN-1\n", values are softmax x 1000. */
void uart_send_probs(const float *probs, int n);

/** uart_send_perf() - "PERF:name=us,...,total=us\n" (per-stage timing, sent before RESULT). */
void uart_send_perf(const char *const *names, const u32 *us, int n, u32 total_us);

/** uart_send_info() - reply to the INFO command. */
void uart_send_info(u32 layers, u32 d_model, u32 d_inner, u32 patch, u32 h, u32 w,
                    u32 ch, u32 classes, u32 model_crc, u32 n_active);

/**
 * uart_send_str() — Blocking transmit of a null-terminated string.
 */
void uart_send_str(const char *s);

/**
 * uart_recv_byte() — Blocking receive of one byte.
 */
u8 uart_recv_byte(void);

/**
 * uart_send_byte() — Blocking transmit of one byte.
 */
void uart_send_byte(u8 b);

#endif // UART_PROTOCOL_H
