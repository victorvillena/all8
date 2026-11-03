/*
 * Carbon8 slave glue for the Argon8 wavetable oscillators (see NOTES.md, "Argon oscillators on Carbon").
 *
 * Types 96..131 are Argon's 36 wavetable banks (132..135 are reserved for Argon's PWM and noises).
 * Argon's bank renderer (0x419228), WavMod (0x414038) and mip builder (0x41AA48) are copied
 * verbatim from the Argon8 3.2 slave with their tables; the
 * build points the builder's two output functions at ar_level() and ar_fixed() below, which store
 * the levels in a smaller layout than Argon's (12 levels x 1024 int16 per wave):
 *
 *   level 0 (= Argon levels 0, 1 and 2, which the builder always makes identical)  1024 samples
 *   levels 3, 4                                                                    1024 samples
 *   levels 5..10, every second sample (they hold at most 64 harmonics)             512 samples
 *   level 11 is never read by Argon and isn't kept
 *
 * That is 12 KB per wave, 60 KB per oscillator. The reader below is Argon's (level pair chosen by
 * the octave of the frequency, crossfaded linearly in Hz; the two neighbouring waves crossfaded by
 * Wave; linear interpolation), run at Carbon's 96 kHz instead of Argon's 44.1 kHz.
 *
 * Parameters: Contour is Argon's Wave (0..127 over the 5 waves), with Carbon's modulation. Param B
 * (patch +0x66 / +0x67) picks the WavMod, 0..32 over 0..127; changing it rebuilds the tables.
 *
 * Types above 127: the type's bit 7 travels separately (IDs 0xDA / 0xDB, and bits 4 / 5 of the
 * XCore byte +0x65 in patches). This file keeps the two bits; the slave's own patch copy keeps
 * the plain XCore mode, so Carbon's combine stage is unchanged.
 */
#include <stdint.h>

#define N_VOICES     4
#define BLOCK        128
#define FIRST_COBALT 56
#define FIRST_ARGON  96
#define N_BANKS      36
#define LAST_TYPE    131                        /* 132..135 (PWM, noises) reserved */
#define N_WAVES      5
#define WAVE_WORDS   (3 * 1024 + 6 * 512)       /* int16 per wave */
#define N_SLOTS_B    8                          /* wave slots in this file's .bss, the rest at ar_tab_a */

#define ID_PARAM_B1  0xB4
#define ID_PARAM_B2  0xB7
#define ID_XCORE     0xC6
#define ID_HI1       0xDA
#define ID_HI2       0xDB

/* ---- Carbon 1.1 slave ---- */
extern volatile int32_t ca_core[2];
extern volatile int32_t ca_core_dirty[2];
extern volatile uint8_t ca_patch[128];
extern volatile uint8_t ca_reload[2];          /* 0x20406F57: main loop reloads osc 1 / osc 2 */
extern volatile float   ca_mod_ctrl[];
extern volatile float   ca_mod_a[];
extern volatile float   ca_mod_b[];
extern volatile int16_t ca_route[];
extern volatile uint8_t ca_contour_mod_on[];
extern volatile uint8_t ca_unipolar[];

/* ---- relocated Argon 3.2 slave code and data ---- */
extern void ar_builder(int len, int osc, int bank);                     /* 0x41AA48 */
extern void ar_cfft(const void *inst, float *buf, int ifft, int bitrev); /* 0x44AE3C */
extern const uint8_t ar_fft_inst[];                                      /* 0x49366C */
extern void ar_norm(float *cbuf, int len);                               /* 0x41A894 */
extern volatile uint8_t ar_mode[2];                                      /* 0x2040A0D4 */
extern const float ar_fixed_first;                                       /* 0x41A988 */
extern const float ar_fixed_rest[1023];                                  /* 0x483D18 */
extern int16_t ar_tab_a[][WAVE_WORDS];                                   /* free RAM */

static int16_t tab_b[N_SLOTS_B][WAVE_WORDS] __attribute__((aligned(8)));
static volatile uint8_t hi;               /* bit 0: osc 1 type bit 7, bit 1: osc 2 */
static volatile int16_t built[2];         /* bank * 64 + WavMod in the tables, -1 none */
static volatile uint8_t ready[2];
static volatile uint32_t magic;

#define MAGIC 0xA4609B11u

static const float note_oct[12] = {       /* Argon's note table at notes 0, 12, ..., 132 */
    8.175799f, 16.351598f, 32.703196f, 65.406391f, 130.812783f, 261.625565f,
    523.251131f, 1046.502261f, 2093.004522f, 4186.009045f, 8372.018090f, 16744.036179f,
};

static void init(void)
{
    hi = 0;
    built[0] = built[1] = -1;
    ready[0] = ready[1] = 0;
    magic = MAGIC;
}

static int16_t *wave_table(int osc, int wave)
{
    int k = osc * N_WAVES + wave;
    return k < N_SLOTS_B ? tab_b[k] : ar_tab_a[k - N_SLOTS_B];
}

/* level -> offset in the wave's table, and log2 of its length */
static int level_offset(int level)
{
    if (level < 3)
        return 0;
    if (level < 5)
        return (level - 2) * 1024;
    return 3 * 1024 + (level - 5) * 512;
}

static int wavmod_of(int b)
{
    return (b & 0x7F) * 33 >> 7;
}

/* Argon 0x41A99C: one level from the builder's spectrum (cbuf, complex interleaved) */
void ar_level(int len, float *cbuf, int osc, int wave, int level)
{
    if (level == 1 || level == 2 || level > 10)
        return;
    ar_cfft(ar_fft_inst, cbuf, 1, 1);
    ar_norm(cbuf, len);
    int16_t *t = wave_table(osc, wave) + level_offset(level);
    int step = level < 5 ? 1 : 2;
    for (int i = 0, j = 0; i < len; i += step, j++)
        t[j] = (int16_t)(int32_t)(cbuf[2 * i + 1] * 32500.0f);
}

/* Argon 0x41A8F4: the fixed wave (first sample folded into a literal) on every level */
void ar_fixed(int len, int osc, int wave)
{
    int16_t *t = wave_table(osc, wave);
    for (int level = 0; level <= 10; level++) {
        if (level == 1 || level == 2)
            continue;
        int16_t *d = t + level_offset(level);
        int step = level < 5 ? 1 : 2;
        for (int i = 0, j = 0; i < len; i += step, j++)
            d[j] = (int16_t)(int32_t)((i ? ar_fixed_rest[i - 1] : ar_fixed_first) * 32500.0f);
    }
}

static void build(int osc, int bank, int wm)
{
    int key = bank * 64 + wm;
    if (built[osc] == key && ready[osc])
        return;
    ready[osc] = 0;
    ar_mode[osc] = (uint8_t)wm;
    ar_builder(1024, osc, bank);
    built[osc] = (int16_t)key;
    ready[osc] = 1;
}

static int full_type(int core, int osc)
{
    return (core & 0x7F) | ((hi >> osc) & 1) << 7;
}

/* Core loader hook (0x411DE0). Returns the Carbon Core for the stock loader, or -1 when done here. */
int ar_set_core(int core, int load, int osc)
{
    if (magic != MAGIC)
        init();
    osc &= 1;
    int t = full_type(core, osc);
    if (t < FIRST_COBALT)
        return t;
    if (t > LAST_TYPE)
        t = LAST_TYPE;
    ca_core[osc] = t;
    ca_core_dirty[osc] = 1;
    if (t >= FIRST_ARGON && t < FIRST_ARGON + N_BANKS && load)
        build(osc, t - FIRST_ARGON, wavmod_of(ca_patch[0x66 + osc]));
    return -1;
}

static void reload(int osc)
{
    ca_reload[osc] = 1;
}

/* setter hook (0x429720): returns the value for the stock setter, or -1 when done here */
int ar_setter(int id, int val)
{
    if (magic != MAGIC)
        init();
    switch (id) {
    case ID_PARAM_B1:
    case ID_PARAM_B2: {
        int osc = id == ID_PARAM_B2;
        ca_patch[0x66 + osc] = (uint8_t)val;
        int t = ca_core[osc];
        if (t >= FIRST_ARGON && t < FIRST_ARGON + N_BANKS && built[osc] != (t - FIRST_ARGON) * 64 + wavmod_of(val))
            reload(osc);
        return -1;
    }
    case ID_HI1:
    case ID_HI2: {
        int osc = id == ID_HI2;
        int h = val ? hi | 1 << osc : hi & ~(1 << osc);
        if (h != hi) {
            hi = (uint8_t)h;
            reload(osc);
        }
        return -1;
    }
    case ID_XCORE: {
        int h = val >> 4 & 3;
        int changed = h ^ hi;
        hi = (uint8_t)h;
        for (int osc = 0; osc < 2; osc++)
            if (changed >> osc & 1)
                reload(osc);
        return val & 0x0F;
    }
    }
    return val;
}

static float clamp01(float x)
{
    return x < 0.0f ? 0.0f : x > 1.0f ? 1.0f : x;
}

static void clear(float *p, int n)
{
    while (n--)
        *p++ = 0.0f;
}

/* one table read: level offset/shift, phase (32 bits), linear interpolation */
static inline float rd(const int16_t *t, int sh, uint32_t ph)
{
    uint32_t i = ph >> sh;
    uint32_t j = (i + 1) & ((1u << (32 - sh)) - 1);
    float fr = (float)((ph << (32 - sh)) >> 8) * (1.0f / 16777216.0f);
    float a = t[i], b = t[j];
    return a + fr * (b - a);
}

void argon_render(uint8_t *cstate, float *out, const float *contour, int osc)
{
    int voice = cstate[0xe4] & (N_VOICES - 1);
    if (magic != MAGIC)
        init();
    osc &= 1;
    int t = ca_core[osc];
    if (t < FIRST_ARGON || t >= FIRST_ARGON + N_BANKS || !ready[osc]) {
        clear(out, 2 * BLOCK);
        return;
    }

    /* Argon's level choice: count of octave thresholds below f; crossfade linear in Hz */
    float f = *(float *)(cstate + 0x10);
    if (f > 18000.0f)
        f = 18000.0f;
    if (f < 0.0f)
        f = 0.0f;
    int cnt = 0;
    while (cnt < 11 && note_oct[cnt] < f)
        cnt++;
    int lh = cnt < 10 ? cnt : 10, ll = lh ? lh - 1 : 0;
    float w = 0.0f;
    if (cnt) {
        float a = note_oct[cnt - 1], b = note_oct[cnt];
        w = clamp01(1.0f - (f - a) / (b - a));
    }
    int oh = level_offset(lh), ol = level_offset(ll);
    int sh_h = lh < 5 ? 22 : 23, sh_l = ll < 5 ? 22 : 23;
    uint32_t inc = (uint32_t)(f * (4294967296.0f / 96000.0f));

    /* Wave: Carbon's contour with Carbon's modulation, as its own cores compute it */
    float wv[BLOCK];
    if (ca_contour_mod_on[2 * osc]) {
        int slot = ca_route[osc];
        int base = (slot * N_VOICES + voice) * BLOCK;
        float ctrl = ca_mod_ctrl[slot * N_VOICES + voice];
        float depth = clamp01(contour[0] + ctrl);
        if (!ca_unipolar[osc])
            depth = 1.0f - depth;
        for (int i = 0; i < BLOCK; i++)
            wv[i] = clamp01(contour[i] + ctrl + ca_mod_a[base + i] + depth * ca_mod_b[base + i]);
    } else {
        for (int i = 0; i < BLOCK; i++)
            wv[i] = clamp01(contour[i]);
    }

    uint32_t ph = *(uint32_t *)cstate;
    for (int n = 0; n < 2 * BLOCK; n++) {
        float pos = wv[n >> 1] * (127.0f / 32.0f);
        int c = (int)pos;
        if (c > 3)
            c = 3;
        float fw = pos - (float)c;
        const int16_t *t0 = wave_table(osc, c), *t1 = wave_table(osc, c + 1);
        float h0 = rd(t0 + oh, sh_h, ph), l0 = rd(t0 + ol, sh_l, ph);
        float h1 = rd(t1 + oh, sh_h, ph), l1 = rd(t1 + ol, sh_l, ph);
        float s0 = h0 + w * (l0 - h0), s1 = h1 + w * (l1 - h1);
        out[n] = (s0 + fw * (s1 - s0)) * (1.0f / 32768.0f);
        ph += inc;
    }
    *(uint32_t *)cstate = ph;
}
