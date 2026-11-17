// audio_harness.c - host build of firmware/overlay/audio_loop.c with the hardware stubbed out:
// the mic FIFO is fed from a buffer, UART output is captured, the accelerator is replaced by run_spectrum() that
// records the payload it was given.  tests/test_audio_loop.py compares everything with the Python engine.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "audio_loop.h"
#include "mic_driver.h"
#include "uart_protocol.h"
#include "fe.h"

static const int16_t *g_audio;
static long g_n_audio, g_pos;
static int g_exhausted;
static char *g_out;
static long g_out_n, g_out_cap;
#define MAXCALLS 64
static u16 g_payloads[MAXCALLS][AU_T * FE_N_MELS];
static int g_calls;
int g_inf_quiet = 0;

void harness_set_audio(const int16_t *a, long n) { g_audio = a; g_n_audio = n; g_pos = 0; g_exhausted = 0; g_calls = 0; g_out_n = 0; }
const char *harness_output(long *n) { *n = g_out_n; return g_out ? g_out : ""; }
int harness_calls(void) { return g_calls; }
const u16 *harness_payload(int i) { return g_payloads[i]; }

// ---- stubs
int mic_present(void) { return 1; }
void mic_start(int r) { (void)r; }
void mic_stop(void) {}
int mic_alive(void) { return 1; }
uint32_t mic_overruns(void) { return 0; }
uint32_t mic_peak(void) { return 7; }
uint32_t mic_count(void) { return 0; }
int mic_read(int16_t *out, int max) {
    int n = 0;
    while (n < max && g_pos < g_n_audio) out[n++] = g_audio[g_pos++];
    if (n == 0) g_exhausted = 1;
    return n;
}
void uart_send_str(const char *s) {
    long l = (long)strlen(s);
    if (g_out_n + l + 1 > g_out_cap) { g_out_cap = (g_out_n + l + 1) * 2; g_out = realloc(g_out, g_out_cap); }
    memcpy(g_out + g_out_n, s, l + 1);
    g_out_n += l;
}
int uart_try_read_line(char *buf, int max) {
    if (g_exhausted) { strncpy(buf, "MIC:0", max); return 1; }
    return 0;
}
const char *inf_stage_name(int i) { static char b[INF_ST_COUNT][8]; snprintf(b[i], 8, "s%d", i); return b[i]; }

void run_spectrum(const model_t *m, const u16 *q, u32 n_bands, u32 base, inference_result_t *r) {
    (void)m; (void)base;
    if (n_bands != AU_T * FE_N_MELS) abort();
    if (g_calls < MAXCALLS) memcpy(g_payloads[g_calls], q, sizeof(g_payloads[0]));
    unsigned long sum = 0;
    for (u32 i = 0; i < n_bands; i++) sum += q[i];
    memset(r, 0, sizeof(*r));
    r->class_id = (int)(sum % 9);
    r->confidence_pct = 60;
    for (int i = 0; i < 9; i++) r->logits[i] = (i == r->class_id) ? 0.6f : 0.05f;
    r->ssm_cycles = 1234;
    r->time_us = 4321;
    for (int i = 0; i < INF_ST_COUNT; i++) r->prof.us[i] = 100 + i;
    g_calls++;
}

static model_t g_model;
int harness_run(void) { g_model.cfg.image_height = 1; g_model.cfg.num_classes = 9; return audio_stream(&g_model, 0); }
