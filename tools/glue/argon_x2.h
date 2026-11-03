/*
 * Argon8 3.2 osc 2 extras: PWM, Clocked Noise, Sine Noise and Square Noise (see NOTES.md, "Argon
 * oscillators on Carbon"). Ported from the Argon slave's Ring Mod renderers (PWM 0x420F54, noises
 * 0x428DF0), whose osc 2 path is the plain oscillator. Included by argon_glue.c; also compiled on its
 * own by the emulation test, so it uses nothing but its arguments.
 *
 * Argon runs at 44.1 kHz. The PWM and the sine / square parts follow the pitch, so they run at the
 * caller's rate. The noise part (the clocked sample and hold, and the noise filter) is clocked per sample
 * in Argon, so x2_tick() is one Argon sample and the caller runs it at 44.1 kHz.
 */
#ifndef ARGON_X2_H
#define ARGON_X2_H
#include <stdint.h>

struct x2 {
    /* PWM: naive state (+1 / -1), 4-tap delay of the naive wave plus its BLEP residuals, width of the
       previous sample; hi = the rising edge of this cycle is done (Argon voice +0xE0..+0xF8) */
    float st, t0, t1, t2, t3, w_prev;
    int32_t hi;
    /* clocked noise: clock accumulator, held value (Argon 0x2043AA8C) */
    float acc;
    int32_t held;
    /* noise filter: Argon's per-voice fixed-point SVF (0x20421464: +0x10 low, +0x14 band, +0x20 input) */
    int32_t low, band, prev;
};

#define X2_SVF_Q 0x5A66002C                 /* damping (Argon 0x412DC4), Q30 */

/* Osc 2 Wave as Argon's renderers see it: the 0..0x7FFF parameter times 0x86C4 >> 15 (0..34498) */
static inline int x2_u38(int w16)
{
    int u = (int)((uint32_t)(w16 * 0x86C4) >> 15);
    return u < 0 ? 0 : u > 0xFFFF ? 0xFFFF : u;
}

/* the PWM's width: 0.5 .. 0.983 */
static inline float x2_width(int u38)
{
    int w = (int)(((float)u38 * 3.0517578125e-05f * 0.474f + 0.5f) * 65535.0f);
    if (w > 65535)
        w = 65535;
    if (w < -65536)
        w = -65536;
    return (float)w * 1.5259021893143654e-05f;
}

/* the noise / tone balance of Sine and Square Noise: 0 (tone) .. 1 (noise), full from Wave 64 */
static inline float x2_mix(int u38)
{
    int m = u38 * 2;
    return (float)(m > 0x7FFF ? 0x7FFF : m) * 3.0518509447574615e-05f;
}

#define X2_C6  0.16666659712791443f
#define X2_C3  0.33333298563957214f
#define X2_C24 0.041666001081466675f
#define X2_C12 0.08333300054073334f

/* add Argon's 4-tap BLEP residual for a step of +2 * sign at fraction d of the sample */
static inline void x2_blep(float *c0, float *c1, float *c2, float *c3, float d, float sign)
{
    float d2 = d * d, d3 = d * d2, d4 = d * d3;
    float k = 2.0f * sign;
    *c0 += k * (d4 * X2_C24 - X2_C12 * d2);
    *c1 += k * ((d3 * X2_C6 - d4 * 0.125f + d2 * 0.5f) - X2_C24);
    *c2 += k * ((-(X2_C3 * d3) + d4 * 0.125f - d2 * 0.25f + d) - 0.5f);
    *c3 += k * (d3 * X2_C6 - d4 * X2_C24 - d2 * X2_C6 + X2_C24);
}

/* one PWM sample: phase in 0..1 (advanced here), increment in cycles per sample, width from x2_width.
   Low from the cycle start, high from the width on. Returns the output in Argon's int16 scale (+-30000). */
static inline float x2_pwm(struct x2 *s, float *phase, float inc, float w)
{
    float p = *phase + inc;
    float c0 = s->t0, c1 = s->t1, c2 = s->t2, c3 = s->t3;
    float den = (s->w_prev - w) + inc;
    if ((int)p == 0) {
        *phase = p;
        if (!(p < w) && !s->hi) {            /* rising edge in this sample */
            s->st = 1.0f;
            s->hi = 1;
            x2_blep(&c0, &c1, &c2, &c3, den > 0.0f ? (p - w) / den : 0.0f, 1.0f);
        }
    } else {
        if (!s->hi && !(p < w))              /* the rising edge came before the wrap */
            x2_blep(&c0, &c1, &c2, &c3, den > 0.0f ? (p - w) / den : 0.0f, 1.0f);
        float t = inc > 0.0f ? (p - 1.0f) / inc : 0.0f;
        *phase = p - 1.0f;
        s->hi = 0;
        s->st = -1.0f;
        x2_blep(&c0, &c1, &c2, &c3, t, -1.0f);
    }
    s->t0 = c1;
    s->t1 = s->st + c2;
    s->t2 = c3;
    s->t3 = 0.0f;
    s->w_prev = w;
    return c0 * 30000.0f;
}

static inline int32_t x2_mulh(int32_t a, int32_t b)    /* smmulr */
{
    return (int32_t)(((int64_t)a * b + 0x80000000ll) >> 32);
}

/* one Argon sample of the noise part. kind 0 Clocked, 1 Sine, 2 Square; noise = this sample's white
   noise (int16). Clocked returns the held value; the others the filtered noise (int16 scale). */
static inline float x2_tick(struct x2 *s, int kind, int u38, int noise)
{
    if (kind == 0) {
        float x = (float)u38;
        float inc = 1.0f / (x * 3.0518509447574615e-05f * x * 3.0518509447574615e-05f * 150.0f + 1.0f);
        float a = inc + s->acc;
        int n = (int)a;
        s->held = n ? (int16_t)noise : s->held;             /* n is 0 or 1 */
        s->acc = a - (float)n;
        return (float)s->held;
    }
    int m = 0xFFFF - 2 * u38;
    int32_t f = m < 0 ? 0 : m > 0x7FFF ? 0x7FFF : m;
    int32_t f2 = f * f;
    int32_t in = noise * 0x1000;
    /* two steps per sample, the first on the mean of the last two inputs; 32-bit wrapping as on the
       Cortex-M (uint32_t sums) */
    int32_t low1 = (int32_t)((uint32_t)s->low + 4u * (uint32_t)x2_mulh(f2, s->band));
    int32_t e1 = (int32_t)((uint32_t)((in + s->prev) >> 1) - 4u * (uint32_t)x2_mulh(X2_SVF_Q, s->band) - (uint32_t)low1);
    int32_t band1 = (int32_t)((uint32_t)s->band + 4u * (uint32_t)x2_mulh(f2, e1));
    int32_t low2 = (int32_t)((uint32_t)low1 + 4u * (uint32_t)x2_mulh(f2, band1));
    int32_t e2 = (int32_t)((uint32_t)in - 4u * (uint32_t)x2_mulh(X2_SVF_Q, band1) - (uint32_t)low2);
    s->band = (int32_t)((uint32_t)band1 + 4u * (uint32_t)x2_mulh(f2, e2));
    s->low = low2;
    s->prev = in;
    return (float)((int32_t)(((uint32_t)low1 + (uint32_t)low2) * 8u) >> 16);
}

/* Argon's noise source (0x412DD0): xorshift32, top half offset to a signed sample */
static inline int x2_noise(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return (int16_t)(0x8001 + (x >> 16));
}

#endif
