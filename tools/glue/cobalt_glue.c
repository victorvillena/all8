/*
 * Carbon8 slave glue for the Cobalt8 oscillator algorithms (see NOTES.md, "Cobalt oscillators on Carbon").
 *
 * Carbon renders each oscillator through a dispatcher (0x41A130) that calls
 *   render(state, out[256], contour[128], osc)
 * with 256 float samples at 96 kHz per 128-sample block. The build hooks that dispatcher so Cores
 * 56..95 land in cobalt_render() below instead.
 *
 * The 40 Cobalt algorithms are copied verbatim from the Cobalt8 2.1 slave. Each one is
 *   alg(out[128], voice_state, alg_index, osc)
 * and renders 128 samples at 48 kHz. Besides its voice state, an algorithm reads a handful of Cobalt
 * globals: the patch (Param A at +6/+7, Param B at +9/+10), the mod-routing table and mod buffers,
 * and four "modulation active" flags. The build points those literals at the cv_* objects here, so the
 * algorithms see a small Cobalt-shaped view that this file fills from Carbon's state on every call.
 *
 * Parameter A is Carbon's Contour, fed per sample through the algorithm's own modulation input,
 * computed exactly as Carbon's cores do (contour + control mod + audio mod A + depth * audio mod B).
 * The six RM algorithms are the exception: they take RM Coarse from the patch byte itself (A >> 3 picks a ratio)
 * and use A's modulation only to bend that ratio, so they get the byte and the modulation apart (param_a_rm).
 * Parameter B comes from patch +0x66 (osc 1) / +0x67 (osc 2). Its modulation (Iron's destinations 61, 62) goes in
 * the view's slot 0, and the algorithms take it through Cobalt's own flags and routes 3, 4 (NOTES.md, "Param B as
 * a mod destination").
 * The output is upsampled 2x with a halfband FIR into Carbon's 96 kHz buffer.
 *
 * Spread (oscmod_glue.c) runs a second instance of each oscillator: with co_sub set, the render uses the
 * second set of voice state and interpolator history. The view above is refilled on every call, so it is shared.
 */
#include <stdint.h>
#include "filter_sleep.h"

#define N_VOICES   4
#define N_ALGS     40
#define CORE_BASE  56
#define BLOCK      128
#define COBALT_STATE_SIZE 0x290
#define ENTRY      0x44            /* one phase accumulator: 8 per voice, osc 0/1 interleaved */
#define HB_TAPS    8               /* halfband taps per side */
#define DEST_PARAM_B 61            /* Iron's mod destination for osc 1's Param B, osc 2's after it (Cobalt: 3, 4) */
#define ROUTE_PARAM_B 3            /* Cobalt's */
#define ALG_RM     23              /* RM Saw ... RM Saw Tri: Param A is read from the patch byte, in steps of 8 */
#define N_RM       6
#define XCORE_CONTOUR 5            /* Carbon's Contour Single: osc 2's contour array carries a sine */

typedef void (*cobalt_alg)(float *out, uint8_t *state, int alg, int osc);

/* ---- addresses resolved by the build (Carbon 1.1 slave) ---- */
extern volatile int32_t ca_core[2];          /* selected Core per oscillator */
extern volatile uint8_t ca_patch[128];       /* slave patch copy */
extern volatile float   ca_mod_ctrl[];       /* control-rate mod values [slot*4 + voice] */
extern volatile float   ca_mod_a[];          /* audio-rate mod buffers [(slot*4 + voice)*128 + i] */
extern volatile float   ca_mod_b[];
extern volatile int16_t ca_route[];          /* mod destination -> slot, Contour 1/2 at [0]/[1] */
extern volatile uint8_t ca_contour_mod_on[]; /* [0] osc 1, [2] osc 2 */
extern volatile uint8_t ca_unipolar[];       /* [destination] */

/* ---- relocated Cobalt 2.1 slave tables ---- */
extern const cobalt_alg co_algs[N_ALGS];     /* built by the tool: the 40 relocated algorithms */
extern const float   co_ratio[3 * 128];      /* 0x455D4C: sub-oscillator ratio per Param B */
extern const uint8_t co_nsub[N_ALGS];        /* 0x456998: phase accumulators used per algorithm */
extern const uint8_t co_spread[N_ALGS];      /* 0x456970: algorithm randomizes sub-osc phases */
extern const uint8_t co_b_aligned[128];      /* 0x4511BC: Param B values that keep sub-oscs aligned */

/* ---- Spread's second instances: free RAM, outside this file's .bss ---- */
extern uint8_t co_state2[N_VOICES][COBALT_STATE_SIZE];
extern float   co_hist2[N_VOICES][2][2 * HB_TAPS];

/* ---- the Cobalt-shaped view the relocated algorithms read ---- */
uint8_t cv_patch[128];
int16_t cv_route[64];
uint8_t cv_unipolar[8];
uint8_t cv_mod_on_a1, cv_mod_on_b1, cv_mod_on_a2, cv_mod_on_b2;
/* Slot 0 is Param B, of the oscillator being rendered: an algorithm only reads its own, so the two can share it.
   Slot 1 is osc 1's Param A, slot 2 osc 2's, and they stay zero in cv_mod_b and cv_mod_ctrl. */
float   cv_mod_ctrl[3 * N_VOICES];
float   cv_mod_a[3 * N_VOICES * BLOCK];
float   cv_mod_b[3 * N_VOICES * BLOCK];

static uint8_t  cv_state[N_VOICES][COBALT_STATE_SIZE] __attribute__((aligned(8)));
static int8_t   cv_alg[2 * N_VOICES][2];     /* [voice + N_VOICES]: the second instances */
static float    cv_hist[N_VOICES][2][2 * HB_TAPS];
static uint32_t cv_rand;
uint8_t co_sub;                              /* rendering a second instance */
volatile uint8_t ar_free_run;                /* Free Run: argon_glue.c sets it, here as Cobalt's glue links first */
/* filter sleep (filter_sleep.h): here for the same reason */
volatile uint8_t fs_open[FS_VOICES];
uint8_t fs_rest[FS_VOICES], fs_type[FS_VOICES];
volatile uint32_t fs_magic;
/* Carbon's startup doesn't clear this RAM, so the view is set up on first use, keyed on a magic word.
   volatile keeps the full 32-bit compare: as a plain static, clang assumes it starts at zero and shrinks
   it to a one-byte flag, which random RAM after power-on almost always passes. */
static volatile uint32_t cv_magic;

#define MAGIC 0xC0BA1708u

/* 2x halfband interpolator, odd phase: y = sum h[k] * (x[c+1+k] + x[c-k]).
   Kaiser-windowed sinc (beta 5): -0.17 dB at 20 kHz, < -34 dB above 28 kHz, < -53 dB above 30 kHz. */
static const float hb[HB_TAPS] = {
    0.63184326f, -0.19629739f, 0.10200048f, -0.05823378f,
    0.03299897f, -0.01752942f, 0.00820151f, -0.00298363f,
};

/* The oscillators' interpolator: the same form with UP_TAPS taps a side, and still HB_TAPS input samples of
   delay, so nothing that counts on the latency changes. Equiripple to 15 kHz: within 0.02 dB there, -0.1 dB at
   16 kHz, -0.5 dB at 18 kHz, -1.5 dB at 20 kHz; images under -55 dB up to 15 kHz, -39 dB at 16 kHz, -24 dB at
   18 kHz. It halves the taps of the slave's most called loop (notes/slave-cpu.md, "The oscillators' upsampler").
   The filters' decimator keeps hb. */
#define UP_TAPS 4
static const float up[UP_TAPS] = {
    0.61729634f, -0.15965063f, 0.05508536f, -0.01461038f,
};

static void clear(void *p, uint32_t n)
{
    uint32_t *w = p;
    for (n >>= 2; n; n--)
        *w++ = 0;
}

static float clamp01(float x)
{
    return x < 0.0f ? 0.0f : x > 1.0f ? 1.0f : x;
}

static uint32_t rnd(void)
{
    cv_rand = cv_rand * 1664525u + 1013904223u;
    return cv_rand;
}

static void init_view(void)
{
    clear(cv_patch, sizeof cv_patch);
    clear(cv_route, sizeof cv_route);
    clear(cv_unipolar, sizeof cv_unipolar);
    clear(cv_mod_ctrl, sizeof cv_mod_ctrl);
    clear(cv_mod_a, sizeof cv_mod_a);
    clear(cv_mod_b, sizeof cv_mod_b);
    clear(cv_state, sizeof cv_state);
    clear(cv_hist, sizeof cv_hist);
    clear(co_state2, sizeof co_state2);
    clear(co_hist2, sizeof co_hist2);
    cv_route[0] = 1;                   /* Param A osc 1 -> slot 1 */
    cv_route[1] = 2;                   /* Param A osc 2 -> slot 2 */
    cv_route[ROUTE_PARAM_B] = cv_route[ROUTE_PARAM_B + 1] = 0;
    cv_mod_on_a1 = cv_mod_on_a2 = 1;   /* Param A arrives through the mod input (the render sets it per call) */
    cv_mod_on_b1 = cv_mod_on_b2 = 0;
    for (int v = 0; v < N_VOICES; v++) {
        cv_state[v][0x234] = co_state2[v][0x234] = (uint8_t)v;
        cv_alg[v][0] = cv_alg[v][1] = cv_alg[v + N_VOICES][0] = cv_alg[v + N_VOICES][1] = -1;
    }
    co_sub = 0;
    cv_rand = 0x1234567u;
    cv_magic = MAGIC;
}

/* Cobalt 0x4161E0: clear one oscillator's four phase accumulators */
static void reset_osc(uint8_t *st, int osc)
{
    for (int k = osc; k < 8; k += 2) {
        uint8_t *e = st + k * ENTRY;
        *(float *)(e + 0x08) = 0.0f;
        *(float *)(e + 0x2c) = 0.0f;
        e[0x10] = e[0x11] = e[0x12] = 0;
        for (int o = 0x14; o <= 0x28; o += 4)
            *(float *)(e + o) = 0.0f;
    }
}

/* Cobalt 0x416550 with Free Run off: note-on phase reset for one oscillator. b_mod: Param B is modulated, so
   an aligned value won't stay aligned */
static void note_reset(uint8_t *st, int osc, int alg, int b, int b_mod)
{
    for (int k = osc; k < 8; k += 2) {
        uint8_t *e = st + k * ENTRY;
        *(float *)(e + 0x08) = 0.0f;
        *(float *)(e + 0x2c) = 0.0f;
        e[0x10] = 0;
        e[0x12] = 0;
        *(float *)(e + 0x28) = 0.0f;
        *(float *)(e + 0x24) = 0.0f;
        e[0x11] = 1;
        for (int o = 0x14; o <= 0x20; o += 4)
            *(float *)(e + o) = 0.0f;
    }
    if (co_spread[alg] && (!co_b_aligned[b] || b_mod))
        for (int k = osc + 2; k < 8; k += 2)
            *(float *)(st + k * ENTRY + 0x08) = (float)(rnd() >> 8) * (1.0f / 16777216.0f) * 0.25f;
}

/* Spread starts on this voice: the second instances carry on from the first */
void co_sub_sync(int voice)
{
    if (cv_magic != MAGIC)
        init_view();
    const uint32_t *s = (const uint32_t *)cv_state[voice], *h = (const uint32_t *)cv_hist[voice];
    uint32_t *d = (uint32_t *)co_state2[voice], *e = (uint32_t *)co_hist2[voice];
    for (uint32_t i = 0; i < COBALT_STATE_SIZE / 4; i++)
        d[i] = s[i];
    for (uint32_t i = 0; i < sizeof cv_hist[0] / 4; i++)
        e[i] = h[i];
    cv_alg[voice + N_VOICES][0] = cv_alg[voice][0];
    cv_alg[voice + N_VOICES][1] = cv_alg[voice][1];
}

/* The buffers that carry Param B's modulation for this oscillator and voice, or -1 when it has none. The slave sets
   no flag for this destination and route[] goes stale when its last slot goes, so the slots decide. */
static int param_b_row(int osc, int voice)
{
    for (int n = 0; n < 8; n++)
        if (ca_patch[0x68 + 3 * n] != 0x7F && ca_patch[0x69 + 3 * n] == DEST_PARAM_B + osc) {
            int route = ca_route[DEST_PARAM_B + osc];
            return route >= 0 && route < 8 ? route * N_VOICES + voice : -1;
        }
    return -1;
}

/* Cobalt's voice function (0x43A008, 0x43A200) on an algorithm with sub-oscillators and Param B modulated: their
   ratios, sampled once a block. Below 64 they stay in 0-63 and interpolate; from 64 they stay in 64-127 in steps */
static void param_b_ratios(float *r, int b, int row, int unipolar)
{
    float ctrl = ca_mod_ctrl[row], lfo_a = ca_mod_a[row * BLOCK], lfo_b = ca_mod_b[row * BLOCK];
    float p = (float)(b < 64 ? b : b - 64) * (1.0f / 63.0f);
    float depth = clamp01(p + ctrl);
    if (!unipolar)
        depth = 1.0f - depth;
    if (b < 64) {
        float x = clamp01(ctrl + (p + depth * lfo_b) + lfo_a) * 63.0f;
        int i = (int)x, i1 = i + 1 < 63 ? i + 1 : 63;
        float fr = x - (float)i;
        for (int j = 0; j < 3; j++) {
            const float *t = co_ratio + j * 128;
            r[j] = t[i] + fr * (t[i1] - t[i]);
        }
    } else {
        int i = (int)((float)b + (ctrl + depth * lfo_b + lfo_a) * 63.0f);
        i = i > 127 ? 127 : i < 64 ? 64 : i;
        for (int j = 0; j < 3; j++)
            r[j] = co_ratio[j * 128 + i];
    }
}

/* Param A of an RM algorithm (Cobalt 0x4319E8 and the five after it). RM Coarse is the patch byte: A >> 3 picks one
   of 16 ratios (0x450178), and RM Fine moves from it to the next. A's modulation never reaches that index: with
   the flag on, the ratio is multiplied by an exponential table (0x449CE8) read at
   0.5 + 0.5 * (ctrl + mod A + clamp01(1 - ctrl) * mod B), without A itself. So the byte goes in as it is, and the
   sum goes into the audio input alone (control and B inputs of the slot stay zero, as the other algorithms need).
   XCore 5 writes its sine into osc 2's contour array: what it adds to the Contour counts as modulation.
   Returns the flag. */
static int param_a_rm(float *pa, const float *contour, int osc, int voice)
{
    int a = ca_patch[6 + osc] & 0x7f;
    int mod = ca_contour_mod_on[2 * osc];
    int x5 = osc == 1 && (ca_patch[0x65] & 0x0f) == XCORE_CONTOUR;
    cv_patch[6 + osc] = (uint8_t)a;
    if (!mod && !x5)
        return 0;
    float base = (float)a * (1.0f / 127.0f);
    float ctrl = 0.0f, depth = 0.0f;
    const float *ma = contour, *mb = contour;      /* unused without mod */
    if (mod) {
        int row = ca_route[osc] * N_VOICES + voice;
        ctrl = ca_mod_ctrl[row];
        depth = clamp01(1.0f - ctrl);
        ma = (const float *)&ca_mod_a[row * BLOCK];
        mb = (const float *)&ca_mod_b[row * BLOCK];
    }
    for (int i = 0; i < BLOCK; i++) {
        float v = x5 ? contour[i] - base : 0.0f;
        if (mod)
            v += ctrl + ma[i] + depth * mb[i];
        pa[i] = v;
    }
    return 1;
}

void cobalt_render(uint8_t *cstate, float *out, const float *contour, int osc)
{
    float x[BLOCK + 2 * HB_TAPS];
    int voice = cstate[0xe4] & (N_VOICES - 1);
    int alg = ca_core[osc] - CORE_BASE;
    uint8_t *st;

    if (cv_magic != MAGIC)
        init_view();
    if (alg < 0 || alg >= N_ALGS) {
        clear(out, 2 * BLOCK * sizeof(float));
        return;
    }
    st = co_sub ? co_state2[voice] : cv_state[voice];
    int8_t *cur_alg = cv_alg[voice + (co_sub ? N_VOICES : 0)];

    int b = ca_patch[0x66 + osc] & 0x7f;
    cv_patch[9 + osc] = (uint8_t)b;
    st[0x23c + osc] = (uint8_t)b;
    st[0x25c + osc] = (uint8_t)alg;
    st[0x264 + osc] = co_spread[alg];

    /* Param B's modulation: this oscillator's, into slot 0 of the view */
    int row = param_b_row(osc, voice);
    int b_mod = row >= 0;
    int unipolar = ca_unipolar[DEST_PARAM_B + osc];
    *(osc ? &cv_mod_on_b2 : &cv_mod_on_b1) = (uint8_t)b_mod;
    if (b_mod) {
        const float *a = (const float *)&ca_mod_a[row * BLOCK], *m = (const float *)&ca_mod_b[row * BLOCK];
        float *da = &cv_mod_a[voice * BLOCK], *dm = &cv_mod_b[voice * BLOCK];
        cv_unipolar[ROUTE_PARAM_B + osc] = (uint8_t)unipolar;
        cv_mod_ctrl[voice] = ca_mod_ctrl[row];
        for (int i = 0; i < BLOCK; i++) {
            da[i] = a[i];
            dm[i] = m[i];
        }
    }

    if (cur_alg[osc] != alg) {
        reset_osc(st, osc);
        cur_alg[osc] = (int8_t)alg;
    }
    /* Carbon zeroes the oscillator state on note-on unless Free Run is set (0x410F88); the marker
       written at the end of every call tells us when that happened. */
    if (*(float *)cstate != 0.5f && !ar_free_run)
        note_reset(st, osc, alg, b, b_mod);

    /* phase increments: Carbon's final frequency (Hz, +0x10) times Cobalt's sub-oscillator ratios */
    float f = *(float *)(cstate + 0x10);
    float ratio[4] = { 1.0f, co_ratio[b], co_ratio[128 + b], co_ratio[256 + b] };
    if (b_mod && co_spread[alg])
        param_b_ratios(ratio + 1, b, row, unipolar);
    for (int j = 0; j < 4; j++) {
        float fj = f * ratio[j];
        uint8_t *e = st + (osc + 2 * j) * ENTRY;
        *(float *)(e + 0x04) = fj;
        *(float *)(e + 0x0c) = fj < 10000.0f ? fj * (1.0f / 48000.0f) : 0.2083333f;
    }

    /* Param A: Carbon's per-sample contour with Carbon's modulation, into Cobalt mod slot osc+1 */
    float *pa = &cv_mod_a[((osc + 1) * N_VOICES + voice) * BLOCK];
    uint8_t *a_on = osc ? &cv_mod_on_a2 : &cv_mod_on_a1;
    *a_on = 1;
    cv_patch[6 + osc] = 0;
    if (alg >= ALG_RM && alg < ALG_RM + N_RM) {
        *a_on = (uint8_t)param_a_rm(pa, contour, osc, voice);
    } else if (ca_contour_mod_on[2 * osc]) {
        int slot = ca_route[osc];
        int base = (slot * N_VOICES + voice) * BLOCK;
        float ctrl = ca_mod_ctrl[slot * N_VOICES + voice];
        float depth = clamp01(contour[0] + ctrl);
        if (!ca_unipolar[osc])
            depth = 1.0f - depth;
        for (int i = 0; i < BLOCK; i++)
            pa[i] = clamp01(contour[i] + ctrl + ca_mod_a[base + i] + depth * ca_mod_b[base + i]);
    } else {
        for (int i = 0; i < BLOCK; i++)
            pa[i] = contour[i];
    }

    /* render 128 samples at 48 kHz after the interpolator's history */
    float *h = co_sub ? co_hist2[voice][osc] : cv_hist[voice][osc];
    for (int i = 0; i < 2 * HB_TAPS; i++)
        x[i] = h[i];
    co_algs[alg](x + 2 * HB_TAPS, st, alg, osc);
    /* Some algorithms emit a few huge samples right after a phase reset (e.g. Fold Tri: ~-3900 on
       the first sample, FM Squ Squ: ~1e6 for 4 samples at Param B 127), which stock Cobalt does too.
       Normal output stays within +-1, so clip at +-2 (NaN -> +2) to keep Carbon's filters sane. */
    for (int i = 2 * HB_TAPS; i < BLOCK + 2 * HB_TAPS; i++) {
        float v = x[i] < 2.0f ? x[i] : 2.0f;
        x[i] = v > -2.0f ? v : -2.0f;
    }
    for (int i = 0; i < 2 * HB_TAPS; i++)
        h[i] = x[BLOCK + i];

    /* 2x halfband upsampling, delay HB_TAPS input samples */
    for (int n = 0; n < BLOCK; n++) {
        const float *c = x + n + HB_TAPS;
        float y = 0.0f;
        for (int k = 0; k < UP_TAPS; k++)
            y += up[k] * (c[1 + k] + c[-k]);
        out[2 * n] = c[0];
        out[2 * n + 1] = y;
    }

    *(float *)cstate = 0.5f;
}

/*
 * Cobalt filters (see NOTES.md, "Cobalt filters on Carbon").
 *
 * Cobalt types 0..3 (Reso LP, Balanced LP, Balanced HP, Balanced Phase) are one engine, copied
 * verbatim from the Cobalt8 2.1 slave (0x43A648) with its literals pointed at Carbon's globals.
 * It is filter(buf[128], state, voice) on 128 samples at 48 kHz, in place. Carbon's voice buffers
 * hold 256 samples at 96 kHz and its filters leave 128 samples at 48 kHz at the start of each
 * buffer, so the build points Carbon's dispatch for types > 7 at cobalt_filter_block(), which
 * handles types 34..37 and passes everything else on to Carbon's own wrapper.
 */
#define FILTER_BASE   34           /* Carbon types 34..37 = Cobalt types 0..3 */
#define N_FILTERS     4
#define FILTER_STATE  0x24         /* Cobalt 0x2040B738 + 0x24 * voice; +0x20 = type */
#define VOICE_BUF     (2 * BLOCK)  /* Carbon voice buffer: 256 samples at 96 kHz */
#define DEC_HIST      (4 * HB_TAPS)

extern void ca_filter_upper(float *buf);                       /* 0x423409: Carbon's types 8..33 */
/* what the engine reads to keep its control state moving (filter sleep) */
extern volatile int32_t ca_aft[];            /* 0x204046D8: aftertouch per voice */
extern volatile uint8_t ca_vintage_on[];     /* 0x2040328C: [1] = 0 when Vintage is off */
extern volatile uint8_t ca_vintage_row;      /* 0x20403CD4 */
extern volatile float   ca_vintage_amount;   /* 0x204115C8 */
extern const float      ca_vintage[];        /* 0x4692D0 */
extern volatile float   ca_glide[];          /* 0x20406F2C: glide progress per voice */
extern volatile float   ca_kt_b[];           /* 0x20402068: its step */
extern void co_reso_filter(float *buf, uint8_t *state, int voice);  /* relocated Cobalt 0x43A648 */

/* Cobalt 0x2040B3F0, "Cutoff Scaling != 0". Carbon's Cutoff Scaling has two values that behave
   like Cobalt's 1 and 2 (its table 0x20402170 = Cobalt's 0x20400174 without entry 0), and
   Carbon's filters never take Cobalt's scaling-0 path, so this stays 1. */
uint8_t cf_scaling_on;

static uint8_t  cf_state[N_VOICES][FILTER_STATE] __attribute__((aligned(4)));
static float    cf_hist[N_VOICES][DEC_HIST];
static float    cf_work[DEC_HIST + VOICE_BUF];
static int8_t   cf_type;
static volatile uint32_t cf_magic;

#define FILTER_MAGIC 0xC0BAF117u

/* Cobalt calls newlib's sqrtf (0x445BB0) only when vsqrt gave NaN (negative input). With
   _LIB_VERSION = _XOPEN_ (Cobalt's) that returns NaN as well, so vsqrt alone is equivalent. */
float cf_sqrtf(float x)
{
    float r;
    __asm__("vsqrt.f32 %0, %1" : "=t"(r) : "t"(x));
    return r;
}

/* 2x halfband decimator (the same filter as the interpolator above): 256 samples at 96 kHz in
   buf -> 128 samples at 48 kHz at the start of buf. Delay 16 input samples. */
static void decimate(float *buf, float *hist)
{
    for (int i = 0; i < DEC_HIST; i++)
        cf_work[i] = hist[i];
    for (int i = 0; i < VOICE_BUF; i++)
        cf_work[DEC_HIST + i] = buf[i];
    for (int i = 0; i < DEC_HIST; i++)
        hist[i] = cf_work[VOICE_BUF + i];
    for (int n = 0; n < BLOCK; n++) {
        const float *c = cf_work + 2 * n + 2 * HB_TAPS;
        float y = 0.0f;
        for (int k = 0; k < HB_TAPS; k++)
            y += hb[k] * (c[1 + 2 * k] + c[-1 - 2 * k]);
        buf[n] = 0.5f * (c[0] + y);
    }
}

/* Filter sleep (filter_sleep.h). The engine's state, 0x24 bytes a voice: +4..+0x10 audio, +0x14 audio in types 1-3
   (passed through in type 0, and cleared on a type change), +0 Reso / 127, +0x18 the cutoff smoother, +0x1C a Warp
   smoother (0.01 Warp / 127 + 0.99 s per sample, in all four types), +0x20 the type. Like Carbon's SVF it rests at
   zero on zero input, in all four types, so a sleeping voice's audio state and decimator history are zeroed, and
   it outputs zeros. The control state moves as the engine moves it (0x43A648, 0x43A89C, 0x43AAE2, 0x43ACE6), its
   Cutoff and Warp taken as int x (1 / 127) where Carbon's engines divide. */
static void cf_sleep(float *b, int v)
{
    float *w = (float *)cf_state[v];
    if (fs_rest[v] == FS_BLOCKS) {
        for (int i = 1; i <= 5; i++)
            w[i] = 0.0f;
        for (int i = 0; i < DEC_HIST; i++)
            cf_hist[v][i] = 0.0f;
        fs_rest[v] = FS_ASLEEP;
    }
    const float k = 0.0078740157f;
    w[0] = (float)(int)ca_patch[0x19] * k;
    float t = (float)(int)ca_patch[0x18] * k;
    w[6] = fs_smooth(w[6], fs_cut_step(t, ca_patch[0x5A], ca_aft[v], ca_vintage_on[1],
                                       ca_vintage[16 + ((v + ca_vintage_row * 4) & 0xFF)], ca_vintage_amount));
    float warp = (float)(int)ca_patch[0x17] * k;
    w[7] = fs_pole(w[7], warp * 0.01f, 0.99f);
    ca_glide[v] = fs_glide(ca_glide[v], ca_kt_b[v]);
    for (int i = 0; i < BLOCK; i++)
        b[i] = 0.0f;
}

void cobalt_filter_block(float *buf)
{
    int type = ca_patch[0x33] - FILTER_BASE;

    if (type < 0 || type >= N_FILTERS) {
        cf_type = -1;
        ca_filter_upper(buf);
        return;
    }
    if (cf_magic != FILTER_MAGIC) {
        clear(cf_state, sizeof cf_state);
        cf_type = -1;
        cf_magic = FILTER_MAGIC;
    }
    cf_scaling_on = 1;
    if (cf_type != type) {
        /* Cobalt 0x43A5E8 (type change): store the type, clear the filter memory (+4..+0x14).
           Coming from another filter family also restarts the decimator. */
        for (int v = 0; v < N_VOICES; v++) {
            cf_state[v][0x20] = (uint8_t)type;
            for (int o = 0x04; o <= 0x14; o += 4)
                *(float *)(cf_state[v] + o) = 0.0f;
        }
        if (cf_type < 0)
            clear(cf_hist, sizeof cf_hist);
        cf_type = (int8_t)type;
    }
    for (int v = 0; v < N_VOICES; v++) {
        float *b = buf + v * VOICE_BUF;
        if (!fs_awake(v) && fs_sleeps(v, FILTER_BASE + type)) {
            cf_sleep(b, v);
            continue;
        }
        decimate(b, cf_hist[v]);
        co_reso_filter(b, cf_state[v], v);
        if (!fs_open[v])
            fs_after(v, fs_small((const float *)(cf_state[v] + 4), 5) && fs_small(cf_hist[v], DEC_HIST));
    }
}
