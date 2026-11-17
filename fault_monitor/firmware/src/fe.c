// fe.c - see fe.h.  Float32 radix-2 FFT on a Cortex-A9: about 1 ms per 1024-sample frame.
#include "fe.h"
#include <math.h>

#define N FE_N_FFT

static float s_re[N], s_im[N];
static float s_cos[N / 2], s_sin[N / 2];
static uint16_t s_rev[N];
static int s_ready = 0;

void fe_init(void) {
    const double two_pi = 6.283185307179586476925286766559;
    for (int k = 0; k < N / 2; k++) {
        s_cos[k] = (float)cos(two_pi * k / N);
        s_sin[k] = (float)(-sin(two_pi * k / N));
    }
    int bits = 0;
    while ((1 << bits) < N) bits++;
    for (int i = 0; i < N; i++) {
        int r = 0;
        for (int b = 0; b < bits; b++)
            if (i & (1 << b)) r |= 1 << (bits - 1 - b);
        s_rev[i] = (uint16_t)r;
    }
    s_ready = 1;
}

static void fft(void) {
    for (int len = 2; len <= N; len <<= 1) {
        const int half = len >> 1, step = N / len;
        for (int i = 0; i < N; i += len) {
            for (int j = 0; j < half; j++) {
                const float wr = s_cos[j * step], wi = s_sin[j * step];
                const int a = i + j, b = a + half;
                const float tr = s_re[b] * wr - s_im[b] * wi;
                const float ti = s_re[b] * wi + s_im[b] * wr;
                s_re[b] = s_re[a] - tr;
                s_im[b] = s_im[a] - ti;
                s_re[a] += tr;
                s_im[a] += ti;
            }
        }
    }
}

void fe_frame(const int16_t *codes, uint8_t q[FE_N_MELS]) {
    if (!s_ready) fe_init();
    long sum = 0;
    for (int n = 0; n < N; n++) sum += codes[n];
    const float mean = (float)sum / (float)N;
    for (int n = 0; n < N; n++) {
        s_re[s_rev[n]] = ((float)codes[n] - mean) * (1.0f / 8192.0f) * FE_HANN[n];
        s_im[s_rev[n]] = 0.0f;
    }
    fft();
    static float p[N / 2 + 1];
    for (int k = 0; k <= N / 2; k++)
        p[k] = (s_re[k] * s_re[k] + s_im[k] * s_im[k]) * (1.0f / 65536.0f);
    for (int b = 0; b < FE_N_MELS; b++) {
        float acc = 0.0f;
        const float *w = &FE_MEL_W[FE_MEL_OFF[b]];
        const float *pk = &p[FE_MEL_START[b]];
        for (int i = 0; i < FE_MEL_LEN[b]; i++) acc += w[i] * pk[i];
        const float db = 10.0f * log10f(acc + 1e-10f);
        long v = lrintf((db + 100.0f) / 0.4f);
        q[b] = (uint8_t)(v < 0 ? 0 : (v > FE_Q_MAX ? FE_Q_MAX : v));
    }
}

void fe_window_u16(const uint8_t *rows, int n, int t_out, uint16_t *out) {
    const int total = t_out * FE_N_MELS;
    long long sum = 0;
    for (int t = 0; t < t_out; t++) {
        const uint8_t *r = &rows[(t % n) * FE_N_MELS];
        for (int b = 0; b < FE_N_MELS; b++) sum += r[b];
    }
    for (int t = 0; t < t_out; t++) {
        const uint8_t *r = &rows[(t % n) * FE_N_MELS];
        for (int b = 0; b < FE_N_MELS; b++) {
            const long long d = (long long)r[b] * total - sum;              // total * (q - mean)
            long long v = 32768 + (d * 65535) / ((long long)total * 300);   // C division truncates toward zero
            out[t * FE_N_MELS + b] = (uint16_t)(v < 0 ? 0 : (v > 65535 ? 65535 : v));
        }
    }
}
