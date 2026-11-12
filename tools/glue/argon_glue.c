/*
 * Carbon8 slave glue for the Argon8 wavetable oscillators (see NOTES.md, "Argon oscillators on Carbon").
 *
 * Types 96..131 are Argon's 36 wavetable banks, 132..135 Argon's osc 2 extras (PWM, Clocked Noise,
 * Sine Noise, Square Noise; argon_x2.h, below). Argon's bank renderer (0x419228), WavMod (0x414038)
 * and mip builder (0x41AA48) are copied verbatim from the Argon8 3.2 slave with their tables; the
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
 * Parameters: Contour is Argon's Wave (0..127 over the 5 waves, the last one from 122 as in Argon's
 * renderers), with Carbon's modulation. Param B
 * (patch +0x66 / +0x67) picks the WavMod, 0..32 over 0..127; changing it rebuilds the tables.
 *
 * The osc 2 extras (Argon slave 0x420F54 / 0x428DF0, Ring Mod path, which leaves osc 2 plain): Contour
 * is Argon's Osc2 Wave again. PWM: the pulse width, 50 % .. 98 %, with Argon's 4-tap BLEP. Clocked
 * Noise: the sample-and-hold clock, from every Argon sample down to about 260 changes a second. Sine /
 * Square Noise: from the tone (Wave 0) to noise (Wave 61 up), then the noise filter closes (silent from
 * Wave 122). The
 * square is Argon's bank 0x7E built by the builder, so Param B's WavMod applies to it. The noise part
 * runs on a 44.1 kHz clock as in Argon (linearly interpolated, except the sample and hold); the PWM and
 * tones run at 96 kHz.
 *
 * Types above 127: the type's bit 7 travels separately (IDs 0xDA / 0xDB, and bits 4 / 5 of the
 * XCore byte +0x65 in patches). This file keeps the two bits; the slave's own patch copy keeps
 * the plain XCore mode, so Carbon's combine stage is unchanged.
 *
 * Free Run is bit 6 of +0x65 in patches (patch +0x02 holds the Argon filters' Distortion, ID 0xC1):
 * this file keeps it in ar_free_run, from ID 0xC3 and from XCore's byte, for the note-on tests.
 *
 * Spread is patch +0x63 in records. The slave's own copy keeps Cutoff Scaling there, so ID 0xC2 lands in
 * ar_spread (read by oscmod_glue.c, which runs the second instances). With co_sub set, the osc 2 extras
 * use the second instance's state; the banks keep theirs in the state Carbon's dispatcher hands them.
 *
 * Osc2 Tune Mode is bit 5 of ID 0x34's byte, for edits as well as patches: the panel's ID 0xBF stops at the master,
 * since the CC handler here (0x42B69C) takes ID 0xBF as the mod wheel and it would never reach this setter.
 *
 * Tables: wave slots 8 and 9 (osc 2's last two waves) sit in Carbon's mip pool, in the part of osc 2's half
 * that no Carbon Core touches (see iron.py). ready[] is cleared on leaving for a Carbon type all the same, so
 * coming back rebuilds rather than trusting what is there.
 */
#include <stdint.h>
#include "argon_x2.h"

#define N_VOICES     4
#define BLOCK        128
#define FIRST_COBALT 56
#define FIRST_ARGON  96
#define N_BANKS      36
#define FIRST_X2     (FIRST_ARGON + N_BANKS)    /* 132 PWM, 133 Clocked, 134 Sine, 135 Square Noise */
#define LAST_TYPE    135
#define BANK_SQUARE  0x7E                       /* Argon's Square Noise bank: a square in wave 0 */
#define N_WAVES      5
#define WAVE_WORDS   (3 * 1024 + 6 * 512)       /* int16 per wave */
#define WAVE_POS     (32512.0f * 34500.0f / 32768.0f * 4.0f / 32767.0f)   /* Contour -> wave position */
#define WAVE_POS_MAX (34498.0f * 4.0f / 32767.0f)                          /* Contour 1 (W = 0x7FFF) */
#define N_SLOTS_B    8                          /* wave slots in this file's .bss, the rest at ar_tab_a */

#define ID_PARAM_B1  0xB4
#define ID_PARAM_B2  0xB7
#define ID_XCORE     0xC6
#define ID_HI1       0xDA
#define ID_HI2       0xDB
#define ID_DIST      0xC1                       /* Distortion: patch +0x02 (Argon filters) */
#define ID_FREE_RUN  0xC3                       /* Free Run: bit 6 of +0x65 in patches */
#define FREE_RUN_BIT 0x40
#define ID_SPREAD    0xC2                       /* Spread: patch +0x63 in records, ar_spread here */
#define ID_LFO_SYNC  0x34                       /* LFO Syncs, with Cutoff Scaling in patches: +0x27 */
#define ID_CUTOFF_SCALING 0xC5                  /* edits; this slave keeps it at +0x63 of its own copy */
#define LFO_SYNC_BITS 0x07
#define CUTOFF_SCALING_BIT 0x08
#define LAYOUT_BIT   0x10
#define TUNE_MODE_BIT 0x20                      /* Osc2 Tune Mode: comes only in ID 0x34's byte, ar_tune_mode here */

/* ---- Carbon 1.1 slave ---- */
extern void ca_setter(int id, int val);        /* 0x429720, through the hook */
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
extern const float ar_sine[1024];                                        /* 0x483D14 */
extern uint8_t co_sub;                                                   /* cobalt_glue.c */

static int16_t tab_b[N_SLOTS_B][WAVE_WORDS] __attribute__((aligned(8)));
static volatile uint8_t hi;               /* bit 0: osc 1 type bit 7, bit 1: osc 2 */
static volatile int16_t built[2];         /* bank * 64 + WavMod in the tables, -1 none */
static volatile uint8_t ready[2];
static volatile uint32_t magic;
extern volatile uint8_t ar_free_run;      /* read by the note-on tests (0x41EAB6, 0x41ED8C) instead of +0x02, and by Cobalt's glue */
volatile uint8_t ar_spread;               /* Spread 0..127 */
volatile uint8_t ar_tune_mode;            /* Osc2 Tune Mode: 0 Semitones, 1 Ratios (read by oscmod_glue.c) */
#define N_INST       (2 * N_VOICES)       /* [voice]: first instance, [voice + N_VOICES]: Spread's second */
static struct x2 xs[N_INST][2];           /* osc 2 extras, per instance and osc */
static uint8_t xs_type[N_INST][2];        /* the type xs was last used for (0xFF none) */
static float xs_clock[N_INST][2];         /* 44.1 kHz clock: fraction of an Argon sample */
static float xs_n0[N_INST][2], xs_n1[N_INST][2];   /* the noise part's last two Argon samples */
uint32_t xs_rng;                          /* oscmod_glue.c replays it for the second instances */

#define MAGIC 0xA4609B11u

static const float note_oct[12] = {       /* Argon's note table at notes 0, 12, ..., 132 */
    8.175799f, 16.351598f, 32.703196f, 65.406391f, 130.812783f, 261.625565f,
    523.251131f, 1046.502261f, 2093.004522f, 4186.009045f, 8372.018090f, 16744.036179f,
};

static void init(void)
{
    hi = 0;
    ar_free_run = 0;
    ar_spread = 0;
    ar_tune_mode = 0;
    built[0] = built[1] = -1;
    ready[0] = ready[1] = 0;
    for (int v = 0; v < N_INST; v++)
        for (int o = 0; o < 2; o++)
            xs_type[v][o] = 0xFF;
    xs_rng = 1;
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

/* the Argon bank whose tables a type plays: banks 0..35, Square Noise's 0x7E; -1 for none */
static int table_bank(int t)
{
    if (t >= FIRST_ARGON && t < FIRST_ARGON + N_BANKS)
        return t - FIRST_ARGON;
    return t == LAST_TYPE ? BANK_SQUARE : -1;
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
    if (t < FIRST_COBALT) {
        ready[osc] = 0;
        return t;
    }
    if (t > LAST_TYPE)
        t = LAST_TYPE;
    ca_core[osc] = t;
    ca_core_dirty[osc] = 1;
    int bank = table_bank(t);
    if (bank >= 0 && load)
        build(osc, bank, wavmod_of(ca_patch[0x66 + osc]));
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
        int bank = table_bank(ca_core[osc]);
        if (bank >= 0 && built[osc] != bank * 64 + wavmod_of(val))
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
    case ID_DIST:
        ca_patch[0x02] = (uint8_t)(val & 0x7F);
        return -1;
    case ID_FREE_RUN:
        ar_free_run = val > 0;
        return -1;
    case ID_SPREAD:
        ar_spread = (uint8_t)(val & 0x7F);
        return -1;
    case ID_LFO_SYNC:
        if (val & LAYOUT_BIT) {
            ca_setter(ID_CUTOFF_SCALING, (val & CUTOFF_SCALING_BIT) != 0);
            ar_tune_mode = (val & TUNE_MODE_BIT) != 0;
        }
        return val & LFO_SYNC_BITS;
    case ID_XCORE: {
        ar_free_run = (val & FREE_RUN_BIT) != 0;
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

/* Argon's level choice for a frequency: count of octave thresholds below f; crossfade linear in Hz */
struct levels {
    int oh, ol, sh_h, sh_l;
    float w;
};

static void levels_for(struct levels *L, float f)
{
    int cnt = 0;
    while (cnt < 11 && note_oct[cnt] < f)
        cnt++;
    int lh = cnt < 10 ? cnt : 10, ll = lh ? lh - 1 : 0;
    L->w = 0.0f;
    if (cnt) {
        float a = note_oct[cnt - 1], b = note_oct[cnt];
        L->w = clamp01(1.0f - (f - a) / (b - a));
    }
    L->oh = level_offset(lh);
    L->ol = level_offset(ll);
    L->sh_h = lh < 5 ? 22 : 23;
    L->sh_l = ll < 5 ? 22 : 23;
}

/* wave 0 of the osc's tables at phase ph, both levels crossfaded (Argon's int16 scale) */
static inline float table_read(const int16_t *t, const struct levels *L, uint32_t ph)
{
    float h = rd(t + L->oh, L->sh_h, ph), l = rd(t + L->ol, L->sh_l, ph);
    return h + L->w * (l - h);
}

/* Argon's Osc2 Wave parameter (0..0x7FFF) from Carbon's contour 0..1: Wave << 8, 127 -> 0x7FFF */
static inline int wave16(float c)
{
    return c >= 1.0f ? 0x7FFF : (int)(c * 32512.0f);
}

#define X2_CLOCK (44100.0f / 96000.0f)

/* Spread starts on this voice: the second instances carry on from the first */
void ar_sub_sync(int voice)
{
    if (magic != MAGIC)
        init();
    int v2 = voice + N_VOICES;
    for (int o = 0; o < 2; o++) {
        xs[v2][o] = xs[voice][o];
        xs_type[v2][o] = xs_type[voice][o];
        xs_clock[v2][o] = xs_clock[voice][o];
        xs_n0[v2][o] = xs_n0[voice][o];
        xs_n1[v2][o] = xs_n1[voice][o];
    }
}

/* types 132..135: PWM and the three noises (argon_x2.h); voice here is the instance */
static void render_x2(uint8_t *cstate, float *out, const float *wv, int osc, int voice, int t, float f)
{
    struct x2 *s = &xs[voice][osc];
    if (xs_type[voice][osc] != t) {
        uint8_t *p = (uint8_t *)s;
        for (unsigned i = 0; i < sizeof *s; i++)
            p[i] = 0;
        xs_clock[voice][osc] = 0.0f;
        xs_n0[voice][osc] = xs_n1[voice][osc] = 0.0f;
        xs_type[voice][osc] = (uint8_t)t;
    }
    /* the phase in state word 0, which Carbon zeroes on note-on unless Free Run is on: PWM keeps it as a
       float 0..1 (Argon's BLEP works on that), which other types' integer phases may not be, so anything
       out of range starts again from 0; the tones keep it as 32 bits, as the bank reader does */
    if (t == FIRST_X2) {
        float *phase = (float *)cstate;
        if (!(*phase >= 0.0f && *phase < 1.0f))
            *phase = 0.0f;
        float inc = f * (1.0f / 96000.0f);
        for (int i = 0; i < BLOCK; i++) {
            float w = x2_width(x2_u38(wave16(wv[i])));
            out[2 * i] = x2_pwm(s, phase, inc, w) * (1.0f / 32768.0f);
            out[2 * i + 1] = x2_pwm(s, phase, inc, w) * (1.0f / 32768.0f);
        }
        return;
    }

    int kind = t - FIRST_X2 - 1;                  /* 0 Clocked, 1 Sine, 2 Square */
    float clk = xs_clock[voice][osc], n0 = xs_n0[voice][osc], n1 = xs_n1[voice][osc];
    uint32_t ph = *(uint32_t *)cstate, inc = (uint32_t)(f * (4294967296.0f / 96000.0f));
    /* one Argon sample of noise per 44.1 kHz tick; nz: the noise part now (one Argon sample late, linear) */
#define TICK(u38)                                                   \
    clk += X2_CLOCK;                                                \
    if (clk >= 1.0f) {                                              \
        clk -= 1.0f;                                                \
        n0 = n1;                                                    \
        n1 = x2_tick(s, kind, u38, x2_noise(&xs_rng));              \
    }
    if (kind == 0) {
        for (int i = 0; i < BLOCK; i++) {
            int u38 = x2_u38(wave16(wv[i]));
            for (int h = 0; h < 2; h++) {
                TICK(u38)
                out[2 * i + h] = n1 * (1.0f / 32768.0f);      /* sample and hold: no interpolation */
            }
        }
    } else if (kind == 1) {
        for (int i = 0; i < BLOCK; i++) {
            int u38 = x2_u38(wave16(wv[i]));
            float wn = x2_mix(u38);
            for (int h = 0; h < 2; h++) {
                TICK(u38)
                float nz = n0 + (n1 - n0) * clk;
                ph += inc;
                uint32_t k = ph >> 22;
                float fr = (float)((ph << 10) >> 8) * (1.0f / 16777216.0f);
                float tone = ar_sine[k] + fr * (ar_sine[(k + 1) & 0x3FF] - ar_sine[k]);
                out[2 * i + h] = (wn * (nz + -tone * 32500.0f) + tone * 32500.0f) * (1.0f / 32768.0f);
            }
        }
    } else {
        struct levels L;
        levels_for(&L, f);
        const int16_t *th = wave_table(osc, 0) + L.oh, *tl = wave_table(osc, 0) + L.ol;
        for (int i = 0; i < BLOCK; i++) {
            int u38 = x2_u38(wave16(wv[i]));
            float wn = x2_mix(u38), wt = 1.0f - wn;
            for (int h = 0; h < 2; h++) {
                TICK(u38)
                float nz = n0 + (n1 - n0) * clk;
                ph += inc;
                float a = rd(th, L.sh_h, ph), b = rd(tl, L.sh_l, ph);
                out[2 * i + h] = (wn * nz + (a + L.w * (b - a)) * wt) * (1.0f / 32768.0f);
            }
        }
    }
#undef TICK
    *(uint32_t *)cstate = ph;
    xs_clock[voice][osc] = clk;
    xs_n0[voice][osc] = n0;
    xs_n1[voice][osc] = n1;
}

void argon_render(uint8_t *cstate, float *out, const float *contour, int osc)
{
    int voice = cstate[0xe4] & (N_VOICES - 1);
    if (magic != MAGIC)
        init();
    osc &= 1;
    int t = ca_core[osc];
    int bank = table_bank(t);
    if (t < FIRST_ARGON || t > LAST_TYPE || (bank >= 0 && (!ready[osc] || built[osc] >> 6 != bank))) {
        clear(out, 2 * BLOCK);
        return;
    }

    float f = *(float *)(cstate + 0x10);
    if (f > 18000.0f)
        f = 18000.0f;
    if (f < 0.0f)
        f = 0.0f;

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

    if (t >= FIRST_X2) {
        render_x2(cstate, out, wv, osc, voice + (co_sub ? N_VOICES : 0), t, f);
        return;
    }

    struct levels L;
    levels_for(&L, f);
    uint32_t inc = (uint32_t)(f * (4294967296.0f / 96000.0f));
    uint32_t ph = *(uint32_t *)cstate;
    for (int i = 0; i < BLOCK; i++) {
        /* Argon's position u38 * 4 / 32767 (0..4.21; to 1e-4, without its integer steps): waves c and
           c + 1, 4 and 4 from 4 up; one per control sample */
        float w = wv[i];
        float pos = w >= 1.0f ? WAVE_POS_MAX : w * WAVE_POS;
        int c = (int)pos;
        float fw = pos - (float)c;
        const int16_t *ta = wave_table(osc, c), *tb = wave_table(osc, c < 3 ? c + 1 : 4);
        for (int n = 2 * i; n < 2 * i + 2; n++) {
            float s0 = table_read(ta, &L, ph), s1 = table_read(tb, &L, ph);
            out[n] = (s0 + fw * (s1 - s0)) * (1.0f / 32768.0f);
            ph += inc;
        }
    }
    *(uint32_t *)cstate = ph;
}
