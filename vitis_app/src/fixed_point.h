// fixed_point.h
// Q4.12 and Q2.14 fixed-point arithmetic for the ARM Cortex-A9.
// Mirrors the exact saturation semantics of the RTL (fixed_point_pkg.sv)
// so that weight quantisation on the PC produces identical numbers to what
// the hardware will compute.
//
// Q4.12  : 1 sign + 4 integer + 12 fractional bits  range [-8, +7.9998]
// Q2.14  : 1 sign + 2 integer + 14 fractional bits  range [-2, +1.9999]
//
// All intermediate multiplications use int32_t to hold Q8.24 products,
// matching the RTL's wide_t (32-bit) accumulator before saturation.

#ifndef FIXED_POINT_H
#define FIXED_POINT_H

#include <stdint.h>

// ---------------------------------------------------------------------------
// Q4.12
// ---------------------------------------------------------------------------
#define Q412_FRAC_BITS  12
#define Q412_SCALE      4096        // 2^12
#define Q412_MAX_INT    0x7FFF      // +32767  ->  +7.999755859375
#define Q412_MIN_INT    ((int16_t)0x8000u)  // -32768  ->  -8.0

// float  →  Q4.12  (with saturation)
static inline int16_t float_to_q412(float x) {
    float s = x * (float)Q412_SCALE;
    if (s >=  (float)Q412_MAX_INT) return  (int16_t)Q412_MAX_INT;
    if (s <= -(float)32768.0f)     return  (int16_t)Q412_MIN_INT;
    return (int16_t)(int32_t)s;
}

// Q4.12  →  float
static inline float q412_to_float(int16_t x) {
    return (float)x * (1.0f / (float)Q412_SCALE);
}

// Saturating Q4.12 multiply: sat((a * b) >> 12)
static inline int16_t q412_mul_sat(int16_t a, int16_t b) {
    int32_t wide = ((int32_t)a * (int32_t)b) >> Q412_FRAC_BITS;
    if (wide >  Q412_MAX_INT)       return (int16_t)Q412_MAX_INT;
    if (wide < (int32_t)(int16_t)Q412_MIN_INT) return (int16_t)Q412_MIN_INT;
    return (int16_t)wide;
}

// Saturating Q4.12 add
static inline int16_t q412_add_sat(int16_t a, int16_t b) {
    int32_t wide = (int32_t)a + (int32_t)b;
    if (wide >  Q412_MAX_INT)       return (int16_t)Q412_MAX_INT;
    if (wide < (int32_t)(int16_t)Q412_MIN_INT) return (int16_t)Q412_MIN_INT;
    return (int16_t)wide;
}

// Saturating 32-bit accumulator → Q4.12
// Equivalent to the RTL's saturate_to_q412() function (checks guard bits).
// Input wide is a Q8.24 product (result of two Q4.12 multiplied).
static inline int16_t sat_wide_to_q412(int32_t wide) {
    // Guard bits are [31:27]; valid range for Q8.24→Q4.12 is that bits[31:27]
    // are all 0 (positive) or all 1 (negative).
    int32_t guard = (wide >> 27) & 0x1F;
    if (guard == 0x00) return (int16_t)((wide >> 12) & 0xFFFF);
    if (guard == 0x1F) return (int16_t)((wide >> 12) & 0xFFFF);
    return (wide >= 0) ? (int16_t)Q412_MAX_INT : (int16_t)Q412_MIN_INT;
}

// ---------------------------------------------------------------------------
// Q2.14  (used for SSM parameters A, B, C on SD card)
// ---------------------------------------------------------------------------
#define Q214_FRAC_BITS  14
#define Q214_SCALE      16384       // 2^14
#define Q214_MAX_INT    0x7FFF      // +32767  ->  +1.999938964843750
#define Q214_MIN_INT    ((int16_t)0x8000u)  // -32768  ->  -2.0

// float  →  Q2.14  (with saturation)
static inline int16_t float_to_q214(float x) {
    float s = x * (float)Q214_SCALE;
    if (s >=  (float)Q214_MAX_INT) return (int16_t)Q214_MAX_INT;
    if (s <= -(float)32768.0f)     return (int16_t)Q214_MIN_INT;
    return (int16_t)(int32_t)s;
}

// Q2.14  →  float
static inline float q214_to_float(int16_t x) {
    return (float)x * (1.0f / (float)Q214_SCALE);
}

// ---------------------------------------------------------------------------
// Floating-point activations (ARM FPU accelerated)
// ---------------------------------------------------------------------------
#include <math.h>

// SiLU (Swish-1): x * sigmoid(x)
static inline float silu(float x) {
    return x / (1.0f + expf(-x));
}

// Rectified linear unit (fallback)
static inline float relu(float x) {
    return (x > 0.0f) ? x : 0.0f;
}

// Softmax in-place over a float array of length n
static inline void softmax_inplace(float *x, int n) {
    float max_val = x[0];
    for (int i = 1; i < n; i++)
        if (x[i] > max_val) max_val = x[i];
    float sum = 0.0f;
    for (int i = 0; i < n; i++) {
        x[i] = expf(x[i] - max_val);
        sum += x[i];
    }
    float inv = 1.0f / sum;
    for (int i = 0; i < n; i++) x[i] *= inv;
}

// Argmax over a float array of length n
static inline int argmax(const float *x, int n) {
    int idx = 0;
    for (int i = 1; i < n; i++)
        if (x[i] > x[idx]) idx = i;
    return idx;
}

#endif // FIXED_POINT_H
