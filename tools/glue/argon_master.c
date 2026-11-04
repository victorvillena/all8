/*
 * Carbon8 master glue for the Argon8 oscillator types (see NOTES.md, "Argon oscillators on Carbon").
 *
 * Oscillator types above 127 keep their bit 7 in the XCore byte (+0x65): bit 4 for osc 1, bit 5
 * for osc 2. The panel sends the bit as ID 0xDA / 0xDB (value 0 / 1) before the type itself, and
 * never sends those bits with XCore (ID 0xC6), so:
 *   am_cc_in     0x44027C parameter received from the panel: 0xDA / 0xDB set the bit in the edit
 *                buffer and go on to the slaves; XCore edits get the edit buffer's bits added (the type
 *                bits and Free Run, bit 6), so the stored byte and the slaves keep them
 *   am_apply     0x440980 patch apply: a stock Carbon patch keeps Free Run at +0x02 (0 / 1), where Iron
 *                keeps Distortion; +0x02 = 1 with bit 6 of +0x65 clear is read as Free Run on, Distortion 0
 *                (the record is changed in place when it is in RAM, else applied from a copy)
 *   am_preview   the 128-point wave the panel draws, for types 96..135: Argon's own preview table
 *                (Argon8 3.2 panel 0x44AAA8: 36 banks x 5 waves, then the noises' entries 37..39),
 *                crossfaded by Contour as Argon's panel does (wave c = Contour >> 5, weight
 *                (Contour & 31) / 32). With a WavMod (Param B * 33 >> 7, as on the slave) a bank's
 *                waves first go through Argon's panel WavMod (am_wavmod, copied from the Argon8 panel
 *                0x418AA0) on floats, converted as that panel does: (63 - point) / 31.5 - 1 in,
 *                (x + 1) * 0.5 * 63 out (truncated). Argon's panel draws the noises without the
 *                WavMod, and PWM as a pulse, high for (Wave >> 1) + 64 of the 128 points.
 *   am_tan       the newlib tan the copied WavMod calls (soft double in r0:r1), only from Simplify
 *                (modes 9 and 10) with the cutoffs 3200 and 1600 Hz: tan(fc * pi / 44100), the same
 *                bits as newlib's.
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint64_t u64;

#define ID_XCORE    0xC6
#define ID_HI1      0xDA
#define ID_HI2      0xDB
#define FREE_RUN_BIT 0x40                                 /* Free Run in +0x65 (stock Carbon: +0x02) */
#define FIRST_ARGON 96
#define N_BANKS     36
#define FIRST_X2    (FIRST_ARGON + N_BANKS)              /* 132 PWM, 133..135 the noises */
#define N_ENTRIES   (N_BANKS + 3)                         /* + Clocked, Sine and Square Noise */

extern volatile u8 am_edit[128];                          /* 0x2043B9E4 */
extern void am_orig_cc_in(int port, u8 *msg);
extern int am_orig_apply(const u8 *record);
extern void am_cc_send(int ch, int id, int val, int flags); /* 0x42AF48 */
extern const u8 am_waves[N_ENTRIES][5][128];
extern void am_wavmod(float *buf, int len, int mode);    /* Argon8 panel 0x418AA0, copied */
extern float am_points[128];                             /* free RAM */

u64 am_tan(u64 x)
{
    if (x == 0x3FCD2DD69613F104ull)                       /* 3200 * pi / 44100 */
        return 0x3FCDB1FAAA8E2F02ull;
    if (x == 0x3FBD2DD69613F104ull)                       /* 1600 * pi / 44100 */
        return 0x3FBD4E5B083A8890ull;
    return x;                                             /* not called with anything else */
}

static inline float fma(float a, float b, float c)        /* c + a * b, one rounding (vfma, as Argon) */
{
    __asm__("vfma.f32 %0, %1, %2" : "+t"(c) : "t"(a), "t"(b));
    return c;
}

__attribute__((noinline)) static void wavmod_wave(u8 *out, const u8 *in, int mode)
{
    float *f = am_points;
    for (int i = 0; i < 128; i++)
        f[i] = fma((float)(63 - in[i]), 1.0f / 31.5f, -1.0f);
    am_wavmod(f, 128, mode);
    for (int i = 0; i < 128; i++) {
        float y = (f[i] + 1.0f) * 0.5f * 63.0f;
        unsigned u = y >= 63.0f ? 63 : y > 0.0f ? (unsigned)y : 0;
        out[i] = (u8)(63 - u);
    }
}

int am_full_type(int osc, int low)
{
    return (low & 0x7F) | (am_edit[0x65] >> (4 + (osc & 1)) & 1) << 7;
}

void am_cc_in(int port, u8 *msg)
{
    int id = msg[1];
    if (id == ID_HI1 || id == ID_HI2) {
        u8 bit = id == ID_HI1 ? 0x10 : 0x20;
        am_edit[0x65] = msg[2] ? am_edit[0x65] | bit : am_edit[0x65] & ~bit;
        am_cc_send(0, id, msg[2] ? 1 : 0, 1);
        am_cc_send(4, id, msg[2] ? 1 : 0, 2);
        return;
    }
    if (id == ID_XCORE)
        msg[2] = (u8)((am_edit[0x65] & (0x30 | FREE_RUN_BIT)) | (msg[2] & 0x0F));
    am_orig_cc_in(port, msg);
}

int am_apply(const u8 *record)
{
    if ((record[0x65] & FREE_RUN_BIT) || record[0x02] != 1)
        return am_orig_apply(record);
    if ((uintptr_t)record >= 0x20000000u) {
        u8 *w = (u8 *)(uintptr_t)record;
        w[0x65] |= FREE_RUN_BIT;
        w[0x02] = 0;
        return am_orig_apply(record);
    }
    u8 copy[128];
    for (int i = 0; i < 128; i++)
        copy[i] = record[i];
    copy[0x65] |= FREE_RUN_BIT;
    copy[0x02] = 0;
    return am_orig_apply(copy);
}

void am_preview(u8 *out, int type, int osc)
{
    int bank = type - FIRST_ARGON;
    int ct = am_edit[6 + (osc & 1)] & 0x7F;
    if (type == FIRST_X2) {
        int w = (ct >> 1) + 64;
        for (int i = 0; i < 128; i++)
            out[i] = i < w ? 63 : 0;
        return;
    }
    if (type > FIRST_X2)
        bank = N_BANKS + type - FIRST_X2 - 1;
    if (bank < 0 || bank >= N_ENTRIES) {
        for (int i = 0; i < 128; i++)
            out[i] = 31;
        return;
    }
    int c = ct >> 5, f = ct & 31;
    const u8 *a = am_waves[bank][c], *b = am_waves[bank][c + 1 < 5 ? c + 1 : 4];
    int mode = bank < N_BANKS ? (am_edit[0x66 + (osc & 1)] & 0x7F) * 33 >> 7 : 0;
    u8 wa[128], wb[128];
    if (mode) {
        wavmod_wave(wa, a, mode);
        wavmod_wave(wb, b, mode);
        a = wa;
        b = wb;
    }
    for (int i = 0; i < 128; i++)
        out[i] = (u8)((a[i] * (32 - f) + b[i] * f + 16) >> 5);
}
