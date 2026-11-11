/*
 * Carbon8 slave glue: osc 2's voice body of the block function 0x41EF38, rebuilt (see NOTES.md, "The block
 * function's loops, rebuilt"). The output and everything it leaves in RAM are bit for bit the stock body's.
 *
 * The stock body (0x41EFBC-0x41F4E8 and 0x41F560-0x41FA36) does, for one voice:
 *   1. XMod with its modulation, when a slot is routed to it, into 0x20412F34
 *   2. XCore 5: osc 2's contour plus a sine at the voice's increment times XMod, into 0x20410BA8
 *   3. osc 2's render call (om_render2 here) into 0x2042CDA4
 *   4. both Levels, with their modulation when routed, through the gain curve 0x452298 into 0x2042F530 / 0x2042F730
 *   5. the combine by XCore (om_combine, which om_render2 sets) into the voice's buffer, where osc 1 is
 * A stub-free patch at the head of the body calls bf_voice and goes to the body's tail (the pending note on).
 *
 * What is cheaper here: the combine read both gains and XMod through three computed addresses for every
 * sample, though they change every second sample, and stored osc 1's product only to load it again; the level
 * loop is the compiler's. The arithmetic is the body's own, in its order, with its fused multiply-adds (vfma,
 * vfnms) where it has them and nowhere else, and its clamps on the bits (a negative sign gives 0, so -0 does;
 * an exponent of 0 or more gives the top, so Inf and NaN do).
 *
 * A silent voice doesn't come here for its loops: om_skip (om_block) sends it to om_skip_voice, as before.
 */
#include <stdint.h>

#define N_VOICES    4
#define BLOCK       256                     /* samples per block at 96 kHz */
#define CTRL        128                     /* control samples per block */
#define DEST_XMOD   2                       /* the block function's own destinations in the route table */
#define DEST_LEVEL1 3
#define DEST_LEVEL2 4

/* ---- Carbon 1.1 slave ---- */
extern const uint8_t ca_patch[128];
extern const float ca_xmod[CTRL];           /* 0x20412B34: XMod per control sample */
extern float ca_xmod_mod[CTRL];             /* 0x20412F34: the same with modulation */
extern const uint8_t ca_xmod_mod_on[5];     /* 0x20410AAB: a slot is routed to [0] XMod, [1] Level 1, [3] Level 2 */
extern const int16_t ca_route[];
extern const uint8_t ca_unipolar[];
extern const float ca_mod_ctrl[], ca_mod_a[], ca_mod_b[];
extern float ca_xphase[N_VOICES];           /* 0x20406704: the XCore 4 / 5 sine phase */
extern const float ca_xinc[N_VOICES];       /* 0x2040003C: its increment per control sample */
extern float ca_xcore_lp[N_VOICES];         /* 0x204066F4: XCore 2's filter */
extern const float ca_xcore_lpf[1024];      /* 0x2040217C: its coefficient table */
extern const float ca_contour[CTRL];        /* 0x2042E7E4: osc 2's contour, smoothed */
extern float ca_contour5[CTRL];             /* 0x20410BA8: XCore 5's */
extern float ca_osc2[BLOCK];                /* 0x2042CDA4: osc 2 as rendered */
extern const float ca_level1[CTRL];         /* 0x2042E5E4: Level 1, smoothed */
extern const float ca_level2[CTRL];         /* 0x2042C798 */
extern float ca_gain1[CTRL];                /* 0x2042F530 */
extern float ca_gain2[CTRL];                /* 0x2042F730 */
extern const float ca_gain_curve[257];      /* 0x452298 */
extern const float ca_sine[1024];           /* 0x45C490 */

/* ---- oscmod_glue.c ---- */
extern void om_render2(float *out, int osc, int voice, const float *contour);
extern void om_skip_voice(int voice);
extern uint32_t om_skip;                    /* a byte per voice */
extern uint8_t om_combine;

#pragma clang fp contract(off)

static inline __attribute__((always_inline)) float vfma(float acc, float a, float b)    /* acc + a * b */
{
    __asm__("vfma.f32 %0, %1, %2" : "+t"(acc) : "t"(a), "t"(b));
    return acc;
}

static inline __attribute__((always_inline)) float vfnms(float acc, float a, float b)   /* a * b - acc */
{
    __asm__("vfnms.f32 %0, %1, %2" : "+t"(acc) : "t"(a), "t"(b));
    return acc;
}

static inline int32_t bits(float x)
{
    union { float f; int32_t i; } b = { x };
    return b.i;
}

/* the body's clamp: sign set -> 0, exponent >= 0 -> top */
static inline __attribute__((always_inline)) float clampb(float t, float top)
{
    int32_t b = bits(t);
    if (b < 0)
        return 0.0f;
    if (b >= 0x3F800000)
        return top;
    return t;
}

static inline __attribute__((always_inline)) float lerp(const float *tab, float u)
{
    int32_t n = (int32_t)u;
    float a = tab[n];
    return vfma(a, u - (float)n, tab[n + 1] - a);
}

static inline __attribute__((always_inline)) float sine(float p)
{
    float t = p * 1024.0f;
    int32_t n = (int32_t)t;
    float a = ca_sine[n & 1023];
    return vfma(a, t - (float)n, ca_sine[(n + 1) & 1023] - a);
}

/* a destination's modulation for this voice: the control value, and the depth of the second buffer */
struct mod {
    float ctrl, depth;
    const float *a, *b;
};

static inline __attribute__((always_inline)) struct mod mod_of(int dest, int voice, float first)
{
    int slot = voice + 4 * ca_route[dest];
    struct mod m;
    m.ctrl = ca_mod_ctrl[slot];
    m.depth = clampb(first + m.ctrl, 1.0f);
    if (ca_unipolar[dest] == 0)
        m.depth = 1.0f - m.depth;
    m.a = ca_mod_a + slot * CTRL;
    m.b = ca_mod_b + slot * CTRL;
    return m;
}

/* The three loops every patch runs, by hand: the compiler spends two instructions on each load of a stream and
   moves registers around the fused operations, which the body's own compiler didn't either.

   bf_level_mod(g, lev, a, b, ctrl, depth): a modulated Level through the gain curve, 128 control samples:
       t = (lev[i] + ctrl + a[i]) + depth * b[i] (fused);  g[i] = t < 0 or -0 ? 0 : t >= 1 or NaN ? top : curve(t)
   One unsigned compare of the bits takes both ends out of line.
   bf_mix0(out, o2, g1, g2, x): XCore 0's combine, bf_mix(out, o2, g1, g2): the plain sum. 256 samples. */
extern void bf_level_mod(float *g, const float *lev, const float *a, const float *b, float ctrl, float depth);
extern void bf_mix0(float *out, const float *o2, const float *g1, const float *g2, const float *x);
extern void bf_mix(float *out, const float *o2, const float *g1, const float *g2);
__asm__(
    "    .syntax unified\n"
    "    .text\n"
    "    .p2align 2\n"
    "    .thumb_func\n"
    "    .globl bf_level_mod\n"
    "bf_level_mod:\n"
    "    push    {r4, lr}\n"
    "    movw    r12, #:lower16:ca_gain_curve\n"
    "    movt    r12, #:upper16:ca_gain_curve\n"
    "    add.w   lr, r1, #512\n"
    "    vldr    s2, 5f\n"
    "1:  vldmia  r1!, {s5}\n"
    "    vldmia  r2!, {s6}\n"
    "    vadd.f32 s5, s5, s0\n"
    "    vldmia  r3!, {s7}\n"
    "    vadd.f32 s5, s5, s6\n"
    "    vfma.f32 s5, s1, s7\n"
    "    vmov    r4, s5\n"
    "    cmp.w   r4, #0x3f800000\n"
    "    bhs     3f\n"
    "    vmul.f32 s5, s5, s2\n"
    "    vcvt.s32.f32 s6, s5\n"
    "    vmov    r4, s6\n"
    "    vcvt.f32.s32 s6, s6\n"
    "    add.w   r4, r12, r4, lsl #2\n"
    "    vsub.f32 s5, s5, s6\n"
    "    vldr    s6, [r4]\n"
    "    vldr    s7, [r4, #4]\n"
    "    vsub.f32 s7, s7, s6\n"
    "    vfma.f32 s6, s5, s7\n"
    "2:  vstmia  r0!, {s6}\n"
    "    cmp     r1, lr\n"
    "    bne     1b\n"
    "    pop     {r4, pc}\n"
    "3:  cmp     r4, #0\n"
    "    ite     lt\n"
    "    vldrlt  s6, 6f\n"
    "    vldrge  s6, 7f\n"
    "    b       2b\n"
    "    .p2align 2\n"
    "5:  .long   0x437f0000\n"             /* 255 */
    "6:  .long   0\n"
    "7:  .long   0x3f7d74b4\n"             /* the gain of a Level of 1 or more */

    "    .thumb_func\n"
    "    .globl bf_mix0\n"
    "bf_mix0:\n"
    "    ldr     r12, [sp]\n"
    "    push    {r7, lr}\n"
    "    add.w   lr, r1, #1024\n"
    "1:  vldmia  r2!, {s0}\n"
    "    vldmia  r12!, {s2}\n"
    "    vldmia  r3!, {s1}\n"
    "    vldr    s3, [r0]\n"
    "    vldmia  r1!, {s4}\n"
    "    vmul.f32 s5, s3, s0\n"
    "    vmov.f32 s6, s4\n"
    "    vfnms.f32 s6, s3, s4\n"
    "    vfma.f32 s4, s6, s2\n"
    "    vfma.f32 s5, s4, s1\n"
    "    vstmia  r0!, {s5}\n"
    "    vldr    s3, [r0]\n"
    "    vldmia  r1!, {s4}\n"
    "    vmul.f32 s5, s3, s0\n"
    "    vmov.f32 s6, s4\n"
    "    vfnms.f32 s6, s3, s4\n"
    "    vfma.f32 s4, s6, s2\n"
    "    vfma.f32 s5, s4, s1\n"
    "    vstmia  r0!, {s5}\n"
    "    cmp     r1, lr\n"
    "    bne     1b\n"
    "    pop     {r7, pc}\n"

    "    .thumb_func\n"
    "    .globl bf_mix\n"
    "bf_mix:\n"
    "    add.w   r12, r1, #1024\n"
    "1:  vldmia  r2!, {s0}\n"
    "    vldmia  r3!, {s1}\n"
    "    vldr    s3, [r0]\n"
    "    vldmia  r1!, {s4}\n"
    "    vmul.f32 s5, s3, s0\n"
    "    vldr    s6, [r0, #4]\n"
    "    vfma.f32 s5, s4, s1\n"
    "    vldmia  r1!, {s7}\n"
    "    vmul.f32 s6, s6, s0\n"
    "    vstmia  r0!, {s5}\n"
    "    vfma.f32 s6, s7, s1\n"
    "    vstmia  r0!, {s6}\n"
    "    cmp     r1, r12\n"
    "    bne     1b\n"
    "    bx      lr\n"
);

static void level(float *restrict g, const float *restrict lev, int dest, int voice, int routed)
{
    if (!routed) {
        for (int i = 0; i < CTRL; i++)
            g[i] = lerp(ca_gain_curve, lev[i] * 255.0f);
        return;
    }
    struct mod m = mod_of(dest, voice, lev[0]);
    bf_level_mod(g, lev, m.a, m.b, m.ctrl, m.depth);
}

void bf_voice(int voice, float *restrict out)
{
    voice &= 3;
    if (om_skip >> 8 * voice & 0xFF) {
        om_skip_voice(voice);
        return;
    }
    const float *restrict x = ca_xmod;
    if (ca_xmod_mod_on[0]) {
        struct mod m = mod_of(DEST_XMOD, voice, ca_xmod[0]);
        for (int i = 0; i < CTRL; i++)
            ca_xmod_mod[i] = clampb(vfma(ca_xmod[i] + m.ctrl + m.a[i], m.depth, m.b[i]), 1.0f);
        x = ca_xmod_mod;
    }
    const float *contour = ca_contour;
    if (ca_patch[0x65] == 5) {
        float p = ca_xphase[voice], inc = ca_xinc[voice];
        for (int i = 0; i < CTRL; i++) {
            p = inc + p;
            p = p - (float)(int32_t)p;
            ca_contour5[i] = clampb(vfma(ca_contour[i], sine(p), x[i]), 1.0f);
        }
        ca_xphase[voice] = p;
        contour = ca_contour5;
    }
    om_render2(ca_osc2, 1, voice, contour);

    level(ca_gain1, ca_level1, DEST_LEVEL1, voice, ca_xmod_mod_on[1]);
    level(ca_gain2, ca_level2, DEST_LEVEL2, voice, ca_xmod_mod_on[3]);

    const float *restrict o2 = ca_osc2;
    const float *restrict g1 = ca_gain1, *restrict g2 = ca_gain2;
    switch (om_combine) {
    case 0:                                 /* a * g1 + (b + (a * b - b) * x) * g2 */
        bf_mix0(out, o2, g1, g2, x);
        break;
    case 1:
        for (int j = 0; j < CTRL; j++) {
            float ga = g1[j], gb = g2[j], q = 1.0f - x[j];
            q = q * q;
            for (int i = 2 * j; i < 2 * j + 2; i++) {
                float a = out[i], b = o2[i];
                float c = vfma(a, q, 2.0f);
                if (!(b > c))               /* the body's `le`, which an unordered compare passes too */
                    c = b;
                out[i] = vfma(a * ga, c, gb);
            }
        }
        break;
    case 2: {
        float lp = ca_xcore_lp[voice];
        for (int j = 0; j < CTRL; j++) {
            float ga = g1[j], gb = g2[j], xm = x[j];
            for (int i = 2 * j; i < 2 * j + 2; i++) {
                float a = out[i];
                float u = clampb((a + 1.0f) * 0.5f, 1.0f);
                float c = lerp(ca_xcore_lpf, xm * u * 1022.0f);
                float d = o2[i] - lp;
                lp = vfma(lp, c, d);
                out[i] = vfma(a * ga, lp, gb);
                lp = vfma(lp, c, d);
            }
        }
        ca_xcore_lp[voice] = lp;
        break;
    }
    case 3:
        for (int j = 0; j < CTRL; j++) {
            float ga = g1[j], gb = g2[j], xm = x[j];
            for (int i = 2 * j; i < 2 * j + 2; i++) {
                float a = out[i], b = o2[i];
                float u = clampb((a + 1.0f) * 0.5f, 1.0f);
                out[i] = vfma(a * ga, vfma(b, u * xm, vfnms(b, b, b)), gb);
            }
        }
        break;
    case 4: {
        float p = ca_xphase[voice], inc = ca_xinc[voice] * 0.5f;
        for (int j = 0; j < CTRL; j++) {
            float ga = g1[j], gb = g2[j], xm = x[j];
            for (int i = 2 * j; i < 2 * j + 2; i++) {
                float a = out[i], b = o2[i];
                p = inc + p;
                p = p - (float)(int32_t)p;
                out[i] = vfma(a * ga, vfma(b, vfnms(b, sine(p), b), xm), gb);
            }
        }
        ca_xphase[voice] = p;
        break;
    }
    default:                                /* a * g1 + b * g2 */
        bf_mix(out, o2, g1, g2);
        break;
    }
}
