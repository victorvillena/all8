/*
 * Carbon8 slave glue: Argon8 3.2's OscMod modes as XCore 6-11, for every oscillator type (see NOTES.md,
 * "Argon OscMod on Iron").
 *
 *   XCore 6 Phase Mod   7 Hard Sync   8 Wind Sync   9 Poly Shaper (Argon's "Shaper")   10 Inverter   11 Sync RM
 *
 * Argon's modes change its osc 1 and mix osc 2 in plain. Carbon's XCore modes change osc 2 and add osc 1 by
 * Level, so here Carbon's osc 2 is the one changed (Argon's osc 1) and Carbon's osc 1 is the modulator or
 * the sync source (Argon's osc 2); XMod is Argon's OscMod amount. XCore >= 6 makes the stock combine stage a
 * plain sum, o1 * g1 + o2 * g2, so the work is done on osc 2's rendered buffer before that:
 *   om_render2  osc 2's render call in the block function (both XCore 5 and the others): renders through
 *               Carbon's dispatcher, then applies the mode to the 256 samples
 *   om_pitch    called by a stub at the dispatcher's pitch setup with the note frequency: Hard and Wind Sync
 *               render osc 2 at (1 + 5 x XMod) times its pitch, as Argon's slave oscillator
 *   om_note     Carbon's note-on reset 0x410F88 (it zeroes both oscillators' phases): resets the trackers
 *   om_block    the block function's entry: keeps its output buffer, where osc 1's samples are when osc 2
 *               renders
 *
 * Argon's modes need osc 1's phase (Phase Mod, the syncs, Inverter). The engines here don't take one, so
 * every engine's output is treated as a periodic wave at the pitch Carbon gives it (state +0x10): a
 * per-voice history of osc 2's output holds at least its last period, and a read position into it plays
 * the wave at any phase. Phase Mod moves the read position by Argon's phase increment (FM, up to 2205 Hz),
 * the syncs jump it back to the start of a cycle at each master wrap (with Argon's 4-tap BLEP), Inverter
 * flips the sign by the tracked phase. The phase is tracked here from the note-on (when Carbon zeroes the
 * engines' phases), so it is the engine's own as long as the engine starts its cycle at phase 0.
 *
 * The history is int16 (x 16384, +-2) in four fixed buffers of HN samples; for periods longer than HN - 4
 * samples (below 54 Hz) it holds means of 2, 4 or 8 samples. The current block is read as floats.
 * Argon's output gains are kept (Hard Sync 31000 / 32500, Sync RM 30000 / 32500, Shaper 32000 / 32768,
 * Inverter 0.91), and so is Sync RM's ring at half level (an int truncation on Argon, see NOTES.md).
 */
#include <stdint.h>

#define N_VOICES    4
#define BLOCK       256                     /* samples per block at 96 kHz */
#define HN          1792                    /* history samples per voice */
#define HSCALE      16384.0f
#define FIRST_MODE  6
#define PHASE_MOD   6
#define HARD_SYNC   7
#define WIND_SYNC   8
#define SHAPER      9
#define INVERTER    10
#define SYNC_RM     11
#define LAST_MODE   11
#define STATE_BASE  0x2042DBA4u             /* + voice * 0x148 + osc * 0x520 */
#define MAGIC       0x05C3D0D7u
#define TWO32       4294967296.0f
#define INC_SCALE   (4294967296.0f / 96000.0f)
#define FM_DEPTH    (0.05f * 44100.0f / 96000.0f)   /* Argon: 0.05 cycles per 44.1 kHz sample at full amount */
#define MAX_SLAVE   9500.0f                 /* keep the scaled pitch under Carbon's 10 kHz cap */

/* ---- Carbon 1.1 slave ---- */
extern volatile uint8_t ca_patch[128];
extern volatile int32_t ca_core[2];
extern const float ca_xmod[128];            /* 0x20412B34: XMod per control sample */
extern const float ca_xmod_mod[128];        /* 0x20412F34: the same with modulation, when it's on */
extern volatile uint8_t ca_xmod_mod_on;     /* 0x20410AAB */
extern void ca_dispatch(float *out, int osc, int voice, const float *contour);  /* 0x41A130 */
extern void ca_note_reset(int voice);       /* 0x410F88 */
extern void om_orig_block(float *buf);      /* the block function 0x41EF38, past the hook */
extern const float ar_window[1024];         /* Argon 0x46CC30: sin(pi * i / 1024), Wind Sync's window */
extern int16_t om_hist_a[2][HN];            /* free RAM: voices 0, 1 */
extern int16_t om_hist_b[2][HN];            /* voices 2, 3 */

struct om {
    uint32_t alpha;                         /* osc 2's phase, tracked from the note-on in every XCore mode */
    uint32_t beta;                          /* osc 1's phase, the same (Sync RM's master) */
    uint32_t mu;                            /* Hard / Wind Sync's master phase (osc 2's pitch / ratio) */
    uint32_t phi;                           /* Phase Mod's phase offset */
    uint32_t thr;                           /* Inverter's last threshold */
    float d;                                /* read delay of the syncs, samples */
    float t0, t1, t2, t3;                   /* BLEP delay line: output, then the naive signal at t1 */
    float b1, b2;                           /* osc 1's last two samples (Sync RM's ring) */
    float xp;                               /* Shaper: last input */
    float sign;                             /* Inverter: +1 / -1 */
    float acc;                              /* history: sum of the pending samples */
    float ratio;                            /* Hard / Wind Sync: the pitch factor of this block */
    uint16_t w;                             /* history: next write index */
    uint8_t k, cnt;                         /* history: samples per entry, pending samples */
    uint8_t mode, fresh;
};

static struct om om[N_VOICES];
static float tmp[BLOCK + 1];                /* osc 2's block as rendered */
static float *block_buf;                    /* the block function's output buffer: osc 1 per voice */
static float pitch_ratio;                   /* applied by om_pitch to the next osc 2 pitch setup */
static volatile uint32_t magic;

static inline float clampf(float x, float lo, float hi)
{
    return x < lo ? lo : x > hi ? hi : x;
}

static inline int16_t *hist(int voice)
{
    return voice < 2 ? om_hist_a[voice] : om_hist_b[voice - 2];
}

static void clear_hist(struct om *v, int voice)
{
    int16_t *h = hist(voice);
    for (int i = 0; i < HN; i++)
        h[i] = 0;
    v->w = 0;
    v->cnt = 0;
    v->acc = 0.0f;
}

static void reset_mode(struct om *v)
{
    v->phi = 0;
    v->thr = 0;
    v->d = 0.0f;
    v->t0 = v->t1 = v->t2 = v->t3 = 0.0f;
    v->b1 = v->b2 = 0.0f;
    v->xp = 0.0f;
    v->sign = 1.0f;
}

static void init(void)
{
    for (int i = 0; i < N_VOICES; i++) {
        struct om *v = &om[i];
        reset_mode(v);
        v->alpha = v->beta = v->mu = 0;
        v->k = 1;
        v->mode = 0;
        v->fresh = 0;
        v->ratio = 1.0f;
        clear_hist(v, i);
    }
    block_buf = 0;
    pitch_ratio = 1.0f;
    magic = MAGIC;
}

void om_block(float *buf)
{
    if (magic != MAGIC)
        init();
    block_buf = buf;
    om_orig_block(buf);
}

void om_note(int voice)
{
    ca_note_reset(voice);
    if (magic != MAGIC)
        init();
    struct om *v = &om[voice & 3];
    v->alpha = v->beta = v->mu = 0;
    v->fresh = 1;
    reset_mode(v);
    clear_hist(v, voice & 3);
}

float om_pitch(float f, int osc, const uint8_t *state)
{
    if (magic != MAGIC)
        init();
    if (osc != 1 || pitch_ratio == 1.0f)
        return f;
    struct om *v = &om[state[0xE4] & 3];
    float pre = f * *(const float *)(state + 0xE8) * *(const float *)(state + 0xEC);
    float r = pitch_ratio;
    if (pre * r > MAX_SLAVE)
        r = pre > MAX_SLAVE ? 1.0f : MAX_SLAVE / pre;
    v->ratio = r;
    return f * r;
}

/* ---- history ---- */

static void hist_push(struct om *v, int16_t *restrict h, const float *restrict x, int n)
{
    int w = v->w;
    if (v->k == 1) {
        for (int i = 0; i < n; i++) {
            h[w] = (int16_t)__builtin_arm_ssat((int)(x[i] * HSCALE), 16);
            if (++w == HN)
                w = 0;
        }
        v->w = (uint16_t)w;
        return;
    }
    int k = v->k;
    for (int i = 0; i < n; i++) {
        v->acc += x[i];
        if (++v->cnt < k)
            continue;
        h[w] = (int16_t)__builtin_arm_ssat((int)(v->acc * (HSCALE / (float)k)), 16);
        if (++w == HN)
            w = 0;
        v->acc = 0.0f;
        v->cnt = 0;
    }
    v->w = (uint16_t)w;
}

/* the history entry `back` entries before the newest */
static inline float hget(const struct om *v, const int16_t *h, int back)
{
    int i = (int)v->w - 1 - back;
    if (i < 0)
        i += HN;
    return (float)h[i] * (1.0f / HSCALE);
}

/* reading osc 2 at any time of this block or before: this block as rendered (tmp), else the history,
   whose newest entry is centred at c0 (-1 - pending - (k - 1) / 2) */
struct reader {
    const int16_t *h;
    int newest;                             /* index of the newest entry */
    float c0, ik;                           /* its time, 1 / samples per entry */
    float hn;                               /* its value */
    int k1;                                 /* one sample per entry */
};

static void reader_init(struct reader *r, const struct om *v, const int16_t *h)
{
    r->h = h;
    r->newest = v->w ? v->w - 1 : HN - 1;
    r->ik = 1.0f / (float)v->k;
    r->c0 = -1.0f - (float)v->cnt - 0.5f * (float)(v->k - 1);
    r->hn = (float)h[r->newest] * (1.0f / HSCALE);
    r->k1 = v->k == 1;
}

/* osc 2's signal at time t, in samples from this block's first sample (up to 1 past the current one) */
static inline __attribute__((always_inline)) float read_at(const struct reader *r, float t)
{
    if (t >= 0.0f) {
        int i = (int)t;
        float f = t - (float)i;
        return tmp[i] + f * (tmp[i + 1] - tmp[i]);
    }
    float b = (r->c0 - t) * r->ik;
    if (b < 0.0f)                           /* after the newest entry: towards tmp[0], or hold it */
        return r->k1 ? tmp[0] + t * (tmp[0] - r->hn) : r->hn;
    int i = (int)b;
    if (i > HN - 3)
        i = HN - 3;
    float f = b - (float)i;
    int j = r->newest - i;
    if (j < 0)
        j += HN;
    int j2 = j ? j - 1 : HN - 1;
    float a = (float)r->h[j];
    return (a + f * ((float)r->h[j2] - a)) * (1.0f / HSCALE);
}

/* entries per sample for a period of p samples: 1, 2, 4 or 8, with some hysteresis; the history is
   converted in place when it changes */
static void set_span(struct om *v, int16_t *h, float p)
{
    int k = v->k;
    while (k < 8 && p > (float)((HN - 4) * k))
        k <<= 1;
    while (k > 1 && p < 0.45f * (float)((HN - 4) * k))
        k >>= 1;
    while (v->k < k) {                      /* merge pairs, oldest first: the newest HN / 2 entries */
        int o = v->w, rd = o, wr = o;       /* hold the same time span */
        for (int i = 0; i < HN / 2; i++) {
            int a = h[rd];
            if (++rd == HN)
                rd = 0;
            h[wr] = (int16_t)((a + h[rd]) >> 1);
            if (++rd == HN)
                rd = 0;
            if (++wr == HN)
                wr = 0;
        }
        v->w = (uint16_t)wr;
        for (int i = 0; i < HN / 2; i++) {
            h[wr] = 0;
            if (++wr == HN)
                wr = 0;
        }
        v->k <<= 1;
        v->acc = 0.0f;
        v->cnt = 0;
    }
    while (v->k > k) {                      /* repeat each of the newest HN / 2 entries, oldest first */
        int wr = v->w, rd = v->w + HN / 2;
        if (rd >= HN)
            rd -= HN;
        for (int i = 0; i < HN / 2; i++) {
            int16_t x = h[rd];
            if (++rd == HN)
                rd = 0;
            h[wr] = x;
            if (++wr == HN)
                wr = 0;
            h[wr] = x;
            if (++wr == HN)
                wr = 0;
        }
        v->k >>= 1;
        v->acc = 0.0f;
        v->cnt = 0;
    }
}

/* ---- Argon's BLEP (as in argon_x2.h): a step of `step` at e samples before the current one ---- */

#define C6  0.16666659712791443f
#define C3  0.33333298563957214f
#define C24 0.041666001081466675f
#define C12 0.08333300054073334f

static inline __attribute__((always_inline)) void blep(float *c0, float *c1, float *c2, float *c3, float e,
                                                       float step)
{
    float d2 = e * e, d3 = e * d2, d4 = e * d3;
    *c0 += step * (d4 * C24 - C12 * d2);
    *c1 += step * ((d3 * C6 - d4 * 0.125f + d2 * 0.5f) - C24);
    *c2 += step * ((-(C3 * d3) + d4 * 0.125f - d2 * 0.25f + e) - 0.5f);
    *c3 += step * (d3 * C6 - d4 * C24 - d2 * C6 + C24);
}

/* the delay line: c0 is this sample's output, the naive signal enters at c1 (2 samples late) */
#define BLEP_STEP(naive) do { float o_ = c0; c0 = c1; c1 = (naive) + c2; c2 = c3; c3 = 0.0f; out[n] = o_ * gain; } while (0)

static inline uint32_t phase_inc(float f)
{
    return (uint32_t)(f * INC_SCALE);
}

static inline int latency(int type)         /* Cobalt types: the 2x upsampler's 16 samples */
{
    return type >= 56 && type < 96 ? 16 : 0;
}

/* ---- the modes ---- */

__attribute__((noinline)) static void phase_mod(struct om *v, const struct reader *r, float *restrict out,
                                                const float *restrict b, const float *restrict x, float p)
{
    uint32_t phi = v->phi;
    float per = p * (1.0f / TWO32);
    for (int n = 0; n < BLOCK; n += 2) {
        float m = clampf(x[n >> 1], 0.0f, 1.0f);
        float depth = FM_DEPTH * TWO32 * m * m * m;
        for (int j = n; j < n + 2; j++) {
            phi += (uint32_t)(int32_t)(depth * clampf(b[j], -1.0f, 1.0f));
            out[j] = read_at(r, (float)j - (float)(0u - phi) * per);
        }
    }
    v->phi = phi;
}

/* Hard / Wind Sync (master: osc 2's pitch / ratio) and Sync RM (master: osc 1): at each master wrap the
   read delay jumps so that osc 2 restarts its cycle there */
__attribute__((noinline)) static void sync(struct om *v, const struct reader *r, float *restrict out,
                                           const float *restrict b, const float *restrict x, int mode,
                                           uint32_t *master, uint32_t inc, uint32_t inc_m, float p)
{
    float gain = mode == HARD_SYNC ? 31000.0f / 32500.0f : mode == SYNC_RM ? 30000.0f / 32500.0f : 1.0f;
    float per_inc = 1.0f / (float)inc_m, per = p * (1.0f / TWO32);
    uint32_t a = v->alpha, mu = *master;
    float d = v->d;
    float c0 = v->t0, c1 = v->t1, c2 = v->t2, c3 = v->t3;
    for (int n = 0; n < BLOCK; n++, a += inc, mu += inc_m) {
        if (mu < inc_m) {                                   /* the master wrapped in this sample */
            float e = (float)mu * per_inc;                  /* samples since the wrap */
            float dn = (float)a * per - e;                  /* back to osc 2's phase 0 at the wrap */
            if (dn >= p - 0.5f)                             /* (-1, p - 0.5): a phase just below 1 reads */
                dn -= p;                                    /* the next cycle's start, up to 1 sample on */
            if (mode != WIND_SYNC) {
                float tw = (float)n - e;
                blep(&c0, &c1, &c2, &c3, e, read_at(r, tw - dn) - read_at(r, tw - d));
            }
            d = dn;
        }
        float y = read_at(r, (float)n - d);
        if (mode == WIND_SYNC)
            out[n] = y * ar_window[mu >> 22];
        else
            BLEP_STEP(y);
    }
    if (mode == SYNC_RM) {                                  /* the ring with osc 1, as late as the BLEP */
        float b1 = v->b1, b2 = v->b2;
        for (int n = 0; n < BLOCK; n++) {
            float y = out[n], m = clampf(x[n >> 1], 0.0f, 1.0f);
            out[n] = y + m * (0.5f * y * b2 - y);           /* Argon's ring is at half level */
            b2 = b1;
            b1 = b[n];
        }
        v->b1 = b1;
        v->b2 = b2;
    }
    v->d = d;
    v->t0 = c0;
    v->t1 = c1;
    v->t2 = c2;
    v->t3 = c3;
    *master = mu;
}

/* x -> x^3 -> x^5 by XMod, first-order ADAA: (F(x) - F(xp)) / (x - xp) for F = x^2/2, x^4/4, x^6/6, in
   closed form (Argon divides, with the midpoint below a step of 1e-4) */
__attribute__((noinline)) static void shaper(struct om *v, float *restrict out, const float *restrict x)
{
    float xp = v->xp, xp2 = xp * xp;
    for (int n = 0; n < BLOCK; n++) {
        float s = clampf(tmp[n], -1.0f, 1.0f), s2 = s * s;
        float sum = s + xp;
        float p0 = 0.5f * sum;
        float p1 = 0.25f * sum * (s2 + xp2);
        float p2 = 0.16666f * sum * (s2 * s2 + s2 * xp2 + xp2 * xp2);
        float idx = clampf(x[n >> 1], 0.0f, 1.0f) * 1.99f;
        float y = idx < 1.0f ? p0 + idx * (p1 - p0) : p1 + (idx - 1.0f) * (p2 - p1);
        out[n] = y * (32000.0f / 32768.0f);
        xp = s;
        xp2 = s2;
    }
    v->xp = xp;
}

/* + from osc 2's cycle start, - from phase XMod; Argon's BLEP at both, output x 0.91 */
__attribute__((noinline)) static void inverter(struct om *v, const int16_t *h, float *restrict out, const float *restrict x, uint32_t inc)
{
    const float gain = 0.91f;
    uint32_t a = v->alpha, thr_prev = v->thr;
    float per_inc = 1.0f / (float)inc, sign = v->sign;
    float c0 = v->t0, c1 = v->t1, c2 = v->t2, c3 = v->t3;
    float last = hget(v, h, 0);
    for (int n = 0; n < BLOCK; n++, a += inc) {
        uint32_t thr = (uint32_t)(clampf(x[n >> 1], 0.0f, 0.99999f) * TWO32);
        float s = tmp[n], ds = s - last;
        last = s;
        if (a < inc) {                                      /* osc 2's cycle starts in this sample */
            float e = (float)a * per_inc;
            if (sign < 0.0f)
                blep(&c0, &c1, &c2, &c3, e, 2.0f * (s - e * ds));
            sign = 1.0f;
        }
        if (sign > 0.0f && a >= thr) {                      /* past the threshold: inverted */
            float den = (float)(int32_t)(thr_prev - thr) + (float)inc;
            float e = den > 0.0f ? clampf((float)(a - thr) / den, 0.0f, 1.0f) : 0.0f;
            blep(&c0, &c1, &c2, &c3, e, -2.0f * (s - e * ds));
            sign = -1.0f;
        }
        thr_prev = thr;
        BLEP_STEP(sign * s);
    }
    v->thr = thr_prev;
    v->sign = sign;
    v->t0 = c0;
    v->t1 = c1;
    v->t2 = c2;
    v->t3 = c3;
}

void om_render2(float *out, int osc, int voice, const float *contour)
{
    if (magic != MAGIC)
        init();
    voice &= 3;
    struct om *v = &om[voice];
    int mode = ca_patch[0x65] & 0x0F;
    const float *x = ca_xmod_mod_on ? ca_xmod_mod : ca_xmod;
    if (mode == HARD_SYNC || mode == WIND_SYNC)
        pitch_ratio = 1.0f + 5.0f * clampf(x[0], 0.0f, 1.0f);
    v->ratio = 1.0f;
    int known = mode >= FIRST_MODE && mode <= LAST_MODE && block_buf;
    ca_dispatch(known ? tmp : out, osc, voice, contour);
    pitch_ratio = 1.0f;

    const uint8_t *st = (const uint8_t *)(STATE_BASE + voice * 0x148u + 0x520u);
    float fe = *(const float *)(st + 0x10);
    uint32_t inc = phase_inc(fe);
    const uint8_t *st1 = st - 0x520;
    uint32_t inc1 = phase_inc(*(const float *)(st1 + 0x10));
    uint32_t inc_m = phase_inc(fe / v->ratio);
    if (known && v->mode != mode) {         /* entering a mode: Hard / Wind Sync's master starts with osc 2 */
        reset_mode(v);
        v->mu = (uint32_t)(int32_t)((float)(int32_t)v->alpha / v->ratio);
    }
    v->mode = (uint8_t)mode;
    if (v->fresh) {                         /* the first block after a note-on: the engines start at phase 0,
                                               Cobalt's output a few samples late */
        int lat = latency(ca_core[1]);
        v->alpha = 0u - (uint32_t)lat * inc;
        v->beta = 0u - (uint32_t)latency(ca_core[0]) * inc1;
        v->mu = 0u - (uint32_t)lat * inc_m;
        v->fresh = 0;
    }
    if (!known) {
        v->alpha += inc * BLOCK;
        v->beta += inc1 * BLOCK;
        return;
    }
    tmp[BLOCK] = tmp[BLOCK - 1];
    int16_t *h = hist(voice);
    struct reader r;
    const float *b = block_buf + voice * BLOCK;      /* osc 1 */
    float p = 96000.0f / fe;                         /* osc 2's period, samples */

    switch (mode) {
    case PHASE_MOD:
        set_span(v, h, p);
        reader_init(&r, v, h);
        phase_mod(v, &r, out, b, x, p);
        break;
    case HARD_SYNC:
    case WIND_SYNC:
        set_span(v, h, p);
        reader_init(&r, v, h);
        sync(v, &r, out, b, x, mode, &v->mu, inc, inc_m, p);
        break;
    case SYNC_RM:
        set_span(v, h, p);
        reader_init(&r, v, h);
        sync(v, &r, out, b, x, mode, &v->beta, inc, inc1, p);
        inc1 = 0;                           /* beta has moved on */
        break;
    case SHAPER:
        shaper(v, out, x);
        break;
    case INVERTER:
        inverter(v, h, out, x, inc);
        break;
    }
    if (mode == SHAPER || mode == INVERTER) {        /* no history: keep only the last sample */
        int j = v->w ? v->w - 1 : HN - 1;
        h[j] = (int16_t)__builtin_arm_ssat((int)(tmp[BLOCK - 1] * HSCALE), 16);
    } else {
        hist_push(v, h, tmp, BLOCK);
    }
    v->alpha += inc * BLOCK;
    v->beta += inc1 * BLOCK;
}
