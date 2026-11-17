// audio_loop.c - see audio_loop.h and faultmon/protocol.py for the wire format.
#include "audio_loop.h"
#include "fe.h"
#include "mic_driver.h"
#include "uart_protocol.h"
#include "ssm_driver.h"
#include "xil_printf.h"
#include <stdio.h>
#include <string.h>

static uint8_t  g_frames[AU_T][FE_N_MELS];        // ring buffer of the last AU_T frames, slot = seq % AU_T
static int16_t  g_sbuf[2 * FE_N_FFT + 2048];      // raw samples waiting for the next frame
static int      g_have;
static uint8_t  g_rows[AU_T * FE_N_MELS];         // the window, oldest frame first
static u16      g_win[AU_T * FE_N_MELS];          // SPEC payload

int audio_model_ok(const model_t *m) {
    const model_config_t *c = &m->cfg;
    return c->image_height == 1 && c->image_width == (u32)(AU_T * FE_N_MELS) && c->patch_size == FE_N_MELS &&
           c->seq_len == AU_T && c->num_classes <= INF_MAX_CLASSES;
}

static void send_frame(u32 seq, const uint8_t *q) {
    static const char hex[] = "0123456789abcdef";
    char line[8 + 12 + 2 * FE_N_MELS + 2];
    int n = snprintf(line, sizeof(line), "F:%lu:", (unsigned long)seq);
    for (int i = 0; i < FE_N_MELS; i++) {
        line[n++] = hex[q[i] >> 4];
        line[n++] = hex[q[i] & 15];
    }
    line[n++] = '\n';
    line[n] = 0;
    uart_send_str(line);
}

static void send_decision(u32 seq, const inference_result_t *r, int nc) {
    char buf[200];
    int n = snprintf(buf, sizeof(buf), "D:%lu:%d:%d:%lu:%lu:", (unsigned long)seq, r->class_id, r->confidence_pct,
                     (unsigned long)r->ssm_cycles, (unsigned long)r->time_us);
    for (int i = 0; i < nc && n < (int)sizeof(buf) - 8; i++) {
        int v = (int)(r->logits[i] * 1000.0f + 0.5f);
        n += snprintf(buf + n, sizeof(buf) - n, i ? ",%d" : "%d", v);
    }
    buf[n++] = '\n';
    buf[n] = 0;
    uart_send_str(buf);
    // per-stage timing (names from inference.c), same idea as the digits firmware's PERF line
    char p[260];
    int k = snprintf(p, sizeof(p), "P:");
    for (int i = 0; i < INF_ST_COUNT && k < (int)sizeof(p) - 24; i++)
        k += snprintf(p + k, sizeof(p) - k, "%s=%lu,", inf_stage_name(i), (unsigned long)r->prof.us[i]);
    k += snprintf(p + k, sizeof(p) - k, "total=%lu\n", (unsigned long)r->time_us);
    uart_send_str(p);
}

// the window of the last min(n_frames, AU_T) frames, oldest first, tiled by fe_window_u16 while warming up
static int build_window(u32 n_frames) {
    int navail = n_frames < AU_T ? (int)n_frames : AU_T;
    u32 first = n_frames - (u32)navail;
    for (int i = 0; i < navail; i++) memcpy(&g_rows[i * FE_N_MELS], g_frames[(first + i) % AU_T], FE_N_MELS);
    fe_window_u16(g_rows, navail, AU_T, g_win);
    return navail;
}

int audio_stream(const model_t *m, u32 ssm_base) {
    if (!mic_present()) return -1;
    fe_init();
    g_have = 0;
    mic_start(0);
    g_inf_quiet = 1;                                    // no debug text between frames: the UART is the bottleneck
    u32 seq = 0;                                        // frames produced
    int stop = 0;
    uint32_t last_ovr = 0;
    char line[UART_LINE_MAX];

    while (!stop) {
        // ---- microphone samples -> frames
        int got = mic_read(&g_sbuf[g_have], 1024);
        g_have += got;
        while (g_have >= FE_N_FFT) {
            uint8_t *q = g_frames[seq % AU_T];
            fe_frame(g_sbuf, q);
            memmove(g_sbuf, g_sbuf + FE_HOP, (size_t)(g_have - FE_HOP) * sizeof(int16_t));
            g_have -= FE_HOP;
            send_frame(seq, q);
            seq++;
            if (seq >= AU_WARM_FRAMES && seq % AU_DECIDE_EVERY == 0) {
                build_window(seq);
                inference_result_t r;
                run_spectrum(m, g_win, AU_T * FE_N_MELS, ssm_base, &r);
                send_decision(seq - 1, &r, (int)m->cfg.num_classes);
            }
            if (seq % 64 == 0) {                         // health: FIFO overruns, peak fill, XADC alive
                char h[64];
                snprintf(h, sizeof(h), "M:%lu:%lu:%lu:%d\n", (unsigned long)(seq - 1), (unsigned long)mic_overruns(),
                         (unsigned long)mic_peak(), mic_alive());
                uart_send_str(h);
                last_ovr = mic_overruns();
            }
        }
        // ---- commands from the host
        if (uart_try_read_line(line, sizeof(line))) {
            if (strcmp(line, "MIC:0") == 0) stop = 1;
        }
        if (got == 0) {                                 // nothing waiting: do not hammer the AXI bus
            for (volatile int i = 0; i < 400; i++) { }
        }
    }
    (void)last_ovr;
    mic_stop();
    g_inf_quiet = 0;
    uart_send_str("OK:MIC:0\n");
    return 0;
}
