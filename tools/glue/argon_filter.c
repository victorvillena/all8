/*
 * Argon8 3.2 filters as Iron filter types 38-45 (see NOTES.md, "Argon filters on Iron").
 *
 *   38 Standard        39 Standard Notch    40 Classic       41 Classic Notch
 *   42 Ladder          43 Ladder Hybrid     44 Ladder Phaser 45 Sallen-Key
 *
 * Carbon's block function sends filter types > 7 to one function per block (the dispatch literal);
 * the build points it here, and types below 38 go on to the Cobalt glue (cobalt_filter_block),
 * which hands types below 34 to Carbon's own wrapper.
 *
 * Control: each type takes Cutoff, Reso and Warp the way Carbon's own engines do (front_end() is
 * Carbon's L engine 0x421C70 in C: the cutoff smoother, AftT>Cutoff, Vintage, the filter envelope
 * input, key tracking with Cutoff Scaling, and the cutoff / reso / warp mod destinations). Warp is
 * Argon's Morph. Argon's Distortion is patch +0x02 (Iron moves Free Run to +0x65 bit 6).
 *
 * Audio: Argon's algorithms, ported from its slave (addresses there):
 *   0x43BD68 Ladder, 0x43DD80 Ladder Hybrid, 0x43CDC0 Ladder Phaser: one 4-pole ladder (the same
 *       core as Carbon's "L" engine) with Argon's drive, resonance scale and Morph-driven pole mix;
 *   0x43ED98 Sallen-Key;
 *   0x4396D8 Classic (and Notch), 0x4340B8 Standard (and Notch), both followed by 0x43FD5C, the
 *       per-voice Distortion stage after the filter.
 * Argon runs at 44.1 kHz and feeds its 2x engines (x[n-1] + x[n]) / 2, x[n]; here the 2x engines
 * get Carbon's two 96 kHz samples and the 1x engine (Classic) runs at 48 kHz on the halfband-
 * decimated buffer. Coefficients come from Carbon's cutoff table, which is Argon's (same Hz) for
 * the other rate.
 */
#include <stdint.h>
#include "filter_sleep.h"

#define N_VOICES 4
#define BLOCK 128                       /* output samples per block (48 kHz) */
#define VOICE_BUF 256                   /* Carbon's voice buffer: 256 floats at 96 kHz */
#define FIRST_TYPE 38
#define AF_MAGIC 0xA4F17E45u

enum { T_STANDARD, T_STANDARD_NOTCH, T_CLASSIC, T_CLASSIC_NOTCH, T_LADDER, T_HYBRID, T_PHASER, T_SK };

/* --------------------------------------------------------------------------- Carbon globals */

extern uint8_t ca_patch[];              /* 0x20413134: the patch (Cutoff +0x18, Reso +0x19, Warp +0x17) */
extern int16_t ca_route[];              /* 0x204020B8: mod slot per destination (byte offset 0x26/28/2A) */
extern uint8_t ca_unipolar[];           /* 0x20410964: per destination (+0x14 reso, +0x15 warp) */
extern float ca_mod_ctrl[];             /* 0x204109C4: control-rate value per (slot * 4 + voice) */
extern float ca_mod_a[], ca_mod_b[];    /* 0x20408964 / 0x2040C964: ((slot * 4 + voice) * 128 + i) */
extern uint8_t ca_mod_on[];             /* 0x20406F28: [0] cutoff, [1] warp, [2] reso mod active */
extern float ca_cut_in[];               /* 0x20406728: 128 floats per voice added to the cutoff */
extern int32_t ca_aft[];                /* 0x204046D8: aftertouch per voice */
extern uint8_t ca_vintage_on[];         /* 0x2040328C: [1] = 0 when Vintage is off */
extern uint8_t ca_vintage_row;          /* 0x20403CD4 */
extern float ca_vintage_amount;         /* 0x204115C8 */
extern const float ca_vintage[];        /* 0x4692D0 */
extern float ca_kt_a[], ca_kt_b[], ca_kt_c[];   /* 0x20402058 / 68 / 78: key tracking, float per voice */
extern float ca_glide[];                /* 0x20406F2C: per voice */
extern int32_t ca_note[];               /* 0x20410B00: note per voice */
extern const float ca_note_hz[];        /* 0x20403CD8 */
extern const float ca_scaling[];        /* 0x20402170: Cutoff Scaling factors */
extern const float ca_cutoff[];         /* 0x449850: cutoff -> coefficient at 96 kHz, 1025 floats */
extern void af_next(float *buf);        /* cobalt_filter_block: types 8..37 */

/* ------------------------------------------------------------------------------- utilities */

static inline float vsqrt(float x)
{
    float r;
    __asm__("vsqrt.f32 %0, %1" : "=t"(r) : "t"(x));
    return r;
}
static inline float clamp01(float x) { return x < 0.0f ? 0.0f : x > 1.0f ? 1.0f : x; }
static inline int finite(float x)
{
    union { float f; uint32_t u; } v = { x };
    return (v.u & 0x7F800000u) != 0x7F800000u;
}

/* the 16-tap symmetric decimator of all the 2x engines (Argon 0x43C4D4.., Carbon 0x422554..),
   by age of the 96 kHz sample: newest first */
static const float FIR[8] = { -0.0063566901f, -0.0197123047f, -0.0005263500f, 0.0422717854f,
                              -0.0147928894f, -0.1015522331f, 0.1018861234f, 0.4837936163f };

static inline float fir(const float *h, unsigned pos)   /* pos = index of the newest sample */
{
    float acc = 0.0f;
    for (int a = 0; a < 8; a++)
        acc += (h[(pos - a) & 15] + h[(pos - 15 + a) & 15]) * FIR[a];
    return acc;
}

/* ------------------------------------------------------------------------------ front end */

/* Per voice and block: everything Carbon's L engine computes before its ladder. */
typedef struct {
    float cut_s;                        /* cutoff smoother (Carbon's state +0x64) */
    float reso_s, warp_s;               /* Carbon's wrapper ramps (0.99 per sample) */
    float dist_s;                       /* Distortion (Argon's smoother, 3 ms) */
} ctl_state;

typedef struct {
    float g[BLOCK];                     /* coefficient at 96 kHz (Carbon's table) */
    float reso[BLOCK], warp[BLOCK];
    float d0, dt;                       /* Distortion: d[i] = dt + d[i-1] * DIST_POLE, from d0 */
    int dm;                             /* Distortion is modulated (a mod slot has destination 59) */
    int ds;                             /* then: its mod buffers' index (slot * 4 + voice) */
    float dd, ddep;                     /* its control-rate value and LFO B depth */
} ctl;

#define DEST_DIST 59                    /* Iron's mod destination for Distortion (Carbon: 0-57, 58 "-") */

static inline float dist_mod(const ctl *c, int i)   /* Distortion's modulation at sample i (c->dm set) */
{
    return c->dd + ca_mod_a[c->ds * BLOCK + i] + c->ddep * ca_mod_b[c->ds * BLOCK + i];
}

#define DIST_POLE 0.99236f              /* Argon's Distortion smoother (0xFE0B / 65536, 3 ms) */

static float kt_note(int v)             /* the key-tracked cutoff offset (before Note>Cutoff) */
{
    float x = ca_kt_a[v] * ca_kt_c[v], cur = 0.0f, rel = 0.0f;
    if (x >= 0.0f) {
        cur = 10000.0f; rel = 22.727272f;
        if (x <= 10000.0f) { cur = x; rel = x / 440.0f; }
    }
    float tgt = ca_kt_a[v] * ca_note_hz[ca_note[v]];
    if (!(tgt >= 0.0f)) tgt = 0.0f;
    else if (tgt > 10000.0f) tgt = 10000.0f;
    float p = ca_glide[v], p2 = p + ca_kt_b[v];
    if (!(p2 < 1.0f)) p2 = 1.0f;
    ca_glide[v] = p2;
    float f = ((tgt / cur - 1.0f) * p + 1.0f) * rel;
    union { float f; uint32_t u; } b = { f };
    union { uint32_t u; float f; } mm = { (b.u & 0x807FFFFFu) | 0x3F800000u };
    float m = mm.f - 1.0f, m2 = m * m;
    float e = (float)(int)(((b.u & 0x7FFFFFFFu) >> 23) - 127);
    float poly = (m + m2 * (m * (m * 0.30555555f + m2 * 0.018121693f + 1.3055556f) + 2.0f))
               / ((2.2222222f + m2 * 0.11904762f) * m2 + m * (m2 * (0.83333331f + m2 * 0.0039682540f) + 2.5f) + 1.0f);
    return (69.0f + (e + poly * 1.4426950f) * 12.0f + ca_scaling[ca_patch[0x63] != 0]) / 135.50400f;
}

static void front_end(int v, ctl_state *st, ctl *c, int standard)
{
    const uint8_t *p = ca_patch;
    /* the knob as Argon scales it (Cutoff << 8, 127 -> 0x7FFF, over 32767); Carbon's engines use / 127 */
    float cut = p[0x18] >= 127 ? 1.0f : (float)(p[0x18] << 8) * (1.0f / 32767.0f), tgt;
    if (standard)   /* Standard smooths it with (x * 500 + s * 0xFE0B) >> 16, which settles at 0.998 x - 130.8 */
        cut = cut * 0.99800399f - 0.0039917f;
    unsigned at = p[0x5A];
    if (at - 0x3Fu > 1u) {
        float a = (float)at * 0.0078740157f, t = (float)ca_aft[v];
        if (a >= 0.5f) cut += ((a - 0.5f) + (a - 0.5f)) * t * 3.0518509e-05f;
        else           cut -= ((0.5f - a) + (0.5f - a)) * t * 3.0518509e-05f;
    }
    if (ca_vintage_on[1] == 0) {
        tgt = cut * 0.0005f;
    } else {
        cut = ((ca_vintage[16 + ((v + ca_vintage_row * 4) & 0xFF)] - 1.0f) * ca_vintage_amount + 1.0f) * cut;
        tgt = cut < 0.0f ? 0.0f : cut >= 1.0f ? 0.0005f : cut * 0.0005f;
    }
    unsigned nk = p[0x58];
    float kt_amt = nk < 0x40 ? (float)(0x3F - nk) * -0.015873017f : (float)(nk - 0x40) * 0.015873017f;
    float kt = kt_amt * kt_note(v);

    int cm = ca_mod_on[0], wm = ca_mod_on[1], rm = ca_mod_on[2];
    int cs = ca_route[0x26 / 2] * 4 + v, rs = ca_route[0x28 / 2] * 4 + v, ws = ca_route[0x2A / 2] * 4 + v;
    float cd = cm ? ca_mod_ctrl[cs] : 0.0f;
    float rd = 0.0f, rdep = 0.0f, wd = 0.0f, wdep = 0.0f;
    if (rm) {
        rd = ca_mod_ctrl[rs];
        rdep = clamp01((float)p[0x19] / 127.0f + rd);
        if (ca_unipolar[0x14] == 0) rdep = 1.0f - rdep;
    }
    if (wm) {
        wd = ca_mod_ctrl[ws];
        wdep = clamp01((float)p[0x17] / 127.0f + wd);
        if (ca_unipolar[0x15] == 0) wdep = 1.0f - wdep;
    }
    const float reso_t = (float)p[0x19] * 0.0078740157f * 0.01f, warp_t = (float)p[0x17] * 0.0078740157f * 0.01f;
    const float dist_t = (float)p[0x02] * (1.0f / 127.0f) * (1.0f - DIST_POLE);
    c->d0 = st->dist_s;
    c->dt = dist_t;
    /* Distortion's mod, as Argon applies it (its ladders 0x43BD68.., its Distortion stage 0x43FD5C) and
       as Carbon's engines treat Reso and Warp: control value + LFO A + depth x LFO B, the depth being
       Distortion + control value, mirrored unless the MEG slot is positive. The slave clears no mod
       flag for destinations above 38, and route[] keeps a removed slot, so the slots say whether it's on. */
    int dm = 0;
    for (int n = 0; n < 8; n++)
        if (p[0x68 + 3 * n] != 0x7F && p[0x69 + 3 * n] == DEST_DIST) dm = 1;
    c->dm = dm;
    if (dm) {
        int ds = ca_route[DEST_DIST] * 4 + v;
        float dd = ca_mod_ctrl[ds];
        float ddep = clamp01((float)p[0x02] / 127.0f + dd);
        if (ca_unipolar[DEST_DIST] == 0) ddep = 1.0f - ddep;
        c->ds = ds;
        c->dd = dd;
        c->ddep = ddep;
    }
    const float *in = ca_cut_in + v * BLOCK;
    for (int i = 0; i < BLOCK; i++) {
        st->cut_s = tgt + st->cut_s * 0.9995f;
        float x = st->cut_s + in[i];
        if (cm) x += cd + ca_mod_a[cs * BLOCK + i];
        x += kt;
        float g;
        if (x < 0.0f) g = ca_cutoff[0];
        else if (x >= 1.0f) g = ca_cutoff[1023];
        else {
            float f = x * 1023.0f;
            int k = (int)f;
            g = ca_cutoff[k] + (f - (float)k) * (ca_cutoff[k + 1] - ca_cutoff[k]);
        }
        c->g[i] = g;
        st->reso_s = reso_t + st->reso_s * 0.99f;
        st->warp_s = warp_t + st->warp_s * 0.99f;
        float r = st->reso_s, w = st->warp_s;
        if (rm) r = clamp01(rd + r + ca_mod_a[rs * BLOCK + i] + rdep * ca_mod_b[rs * BLOCK + i]);
        if (wm) w = clamp01(wd + w + ca_mod_a[ws * BLOCK + i] + wdep * ca_mod_b[ws * BLOCK + i]);
        c->reso[i] = r;
        c->warp[i] = w;
        st->dist_s = dist_t + st->dist_s * DIST_POLE;
    }
}

/* Argon smooths Reso, Morph and Distortion in its float engines and in Classic with
   s = (s * 0xFE0B + v * 0x1F400) >> 16 (v the 0-127 byte), which settles below the target:
   s = 255.49 v - 130.8 (127 -> 0.986, 64 -> 0.495 of 32768). The same mapping on Carbon's 0-1 value. */
static inline float argon_scale(float x)
{
    float y = x * 0.99023438f - 0.0039914f;
    return y > 0.0f ? y : 0.0f;
}

/* ---------------------------------------------------------------------------- the ladders */

typedef struct {
    float s[4];                         /* the four stages' states */
    float h[16];                        /* 96 kHz output history for the decimator */
    unsigned pos;
} ladder_t;

/* output gain of the ladders by drive (Argon 0x45DF20: 1 / (1 + 2.8 d)), 129 entries */
extern const float af_drive_gain[];

static inline float ladder_mix(int type, float u, float y1, float y2, float y3, float y4, float m)
{
    if (type == T_LADDER) {             /* 24 LP -> (y2 - 2 y3 + y4) -> 24 HP */
        float bp = y2 + y4 - y3 * 2.0f;
        if (m < 0.5f) return y4 + (m + m) * (bp - y4);
        return bp + ((m - 0.5f) + (m - 0.5f)) * ((u + y4 - (y1 + y3) * 4.0f + y2 * 6.0f) - bp);
    }
    if (type == T_HYBRID) {             /* (0, -1, 2, -2, 0) -> (1, -3, 4, -2, 0) */
        float a = -y1 + (y2 - y3) * 2.0f;
        return a + m * ((u - y1 * 3.0f + y2 * 4.0f - y3 * 2.0f) - a);
    }
    /* Phaser: (1, -4 + m, 6, -4, 0) */
    return u - y1 * 4.0f + m * y1 + y2 * 6.0f - y3 * 4.0f;
}

static void ladder(int type, ladder_t *L, float *buf, const ctl *c)
{
    const float kb = type == T_LADDER ? 0.46f : 0.378f;
    const float ka = type == T_LADDER ? 5.6248031f : 5.6265101f;
    float s1 = L->s[0], s2 = L->s[1], s3 = L->s[2], s4 = L->s[3];
    unsigned pos = L->pos;
    float dr = c->d0;
    for (int i = 0; i < BLOCK; i++) {
        dr = c->dt + dr * DIST_POLE;
        float d = argon_scale(dr), m = c->warp[i], g = c->g[i];
        if (c->dm) d = clamp01(d + dist_mod(c, i));
        float G1 = 1.0f / (g + 1.0f), G = g * G1, G4 = G * G * G * G;
        float k = c->reso[i] * (ka + d * kb);
        float drive = d * 6.0f + 1.0f;
        for (int h = 0; h < 2; h++) {
            float x = buf[2 * i + h] * drive, xn = x;
#ifdef AF_ARGON_INPUT
            /* tests only: Argon feeds its first half-step (x[n-1] + x[n]) / 2, but its unsaturated
               branch uses x[n] (the mean is overwritten); here both get Carbon's 96 kHz sample */
            if (h == 0) xn = buf[2 * i + 1] * drive;
#endif
            float S = (s4 + (s3 + (s2 + s1 * G) * G) * G) * G1, u;
            if (s4 >= -2.0f) {
                if (s4 <= 2.0f) {
                    float kk = (0.75f - 0.0625f * s4 * s4) * k;
                    u = (xn - S * kk) / (kk * G4 + 1.0f);
                } else {
                    u = (x * s4 - S * k) / (s4 + k * G4);
                }
            } else {
                u = (k * S + x * s4) / (s4 - k * G4);
            }
            float y1 = s1 + (u - s1) * G;  s1 = y1 + (u - s1) * G;
            float y2 = s2 + (y1 - s2) * G; s2 = y2 + (y1 - s2) * G;
            float y3 = s3 + (y2 - s3) * G; s3 = y3 + (y2 - s3) * G;
            float y4 = s4 + (y3 - s4) * G; s4 = y4 + (y3 - s4) * G;
            pos = (pos + 1) & 15;
            L->h[pos] = ladder_mix(type, u, y1, y2, y3, y4, m);
        }
        float gi = d * 127.0f;
        int k2 = (int)gi;
        float gain = af_drive_gain[k2] + (gi - (float)k2) * (af_drive_gain[k2 + 1] - af_drive_gain[k2]);
        buf[i] = gain * fir(L->h, pos);
    }
    if (!finite(s1) || !finite(s2) || !finite(s3) || !finite(s4)) {
        for (int i = 0; i < BLOCK; i++) buf[i] = 0.0f;
        for (int i = 0; i < 16; i++) L->h[i] = 0.0f;
        s1 = s2 = s3 = s4 = 0.0f;
    }
    L->s[0] = s1; L->s[1] = s2; L->s[2] = s3; L->s[3] = s4;
    L->pos = pos;
}

/* ---------------------------------------------------------------------------- Sallen-Key */

typedef struct {
    float s0, s1, s2;                   /* input one-pole, second stage, feedback one-pole */
    float h[16];
    unsigned pos;
} sk_t;

static inline float sk_node(float y0, float a, float b, float fb, float G)
{                                       /* the saturated feedback node (Argon 0x43ED98) */
    if (fb >= -2.0f) {
        if (fb <= 2.0f) {
            float sat = 0.75f - fb * fb * 0.0625f;
            return sat * ((y0 + a) / (1.0f - sat * b * G));
        }
        return (y0 + a) / (fb - b * G);
    }
    return (y0 + a) / (-fb - b * G);
}

static void sallen_key(sk_t *K, float *buf, const ctl *c)
{
    float s0 = K->s0, s1 = K->s1, s2 = K->s2;
    unsigned pos = K->pos;
    float dr = c->d0;
    for (int i = 0; i < BLOCK; i++) {
        dr = c->dt + dr * DIST_POLE;
        float d = argon_scale(dr), m = c->warp[i], g = c->g[i];
        if (c->dm) d = clamp01(d + dist_mod(c, i));
        float G1 = 1.0f / (g + 1.0f), G = g * G1, omg = 1.0f - G;
        float k = c->reso[i] * 2.76f;
        float kb = k * omg;
        float drive = 0.7f + d * 1.8f;
        for (int h = 0; h < 2; h++) {
            float x = buf[2 * i + h] * drive;
            float e = x - s0;
            float y0 = s0 + e * G;
            s0 = y0 + e * G;
            float n = -s2 * G1;
            float u = sk_node(y0, s1 * G1 * kb + n, kb, n + s1 * omg, G);
            float y1 = s1 + (u - s1) * G;
            s1 = y1 + (u - s1) * G;
            s2 = s2 + (k * y1 - s2) * G * 2.0f;
            pos = (pos + 1) & 15;
            K->h[pos] = y1 + m * ((u - y1) - y1);
        }
        buf[i] = fir(K->h, pos) * 1.25f;
    }
    if (!finite(s0) || !finite(s1) || !finite(s2)) {
        for (int i = 0; i < BLOCK; i++) buf[i] = 0.0f;
        for (int i = 0; i < 16; i++) K->h[i] = 0.0f;
        s0 = s1 = s2 = 0.0f;
    }
    K->s0 = s0; K->s1 = s1; K->s2 = s2;
    K->pos = pos;
}

/* --------------------------------------------------------------------- Classic (1x, 48 kHz) */

typedef struct {
    float lp, bp, xprev;                /* Argon state +0x34, +0x30, +0x04 */
    float h[16];                        /* the 96 kHz input history for the decimator */
    unsigned pos;
} classic_t;

static void decimate(float *h, unsigned *pos, float *buf)   /* 96 kHz pairs -> 48 kHz, in place */
{
    unsigned p = *pos;
    for (int i = 0; i < BLOCK; i++) {
        p = (p + 1) & 15; h[p] = buf[2 * i];
        p = (p + 1) & 15; h[p] = buf[2 * i + 1];
        buf[i] = fir(h, p);
    }
    *pos = p;
}

static void classic(int notch, classic_t *S, float *buf, const ctl *c)   /* buf: 128 samples at 48 kHz */
{
    float lp = S->lp, bp = S->bp, xp = S->xprev;
    for (int i = 0; i < BLOCK; i++) {
        float x = buf[i];
        /* Argon's table is tan(2 pi f / fs) at its own rate (0x486B18), Carbon's tan(2 pi f / 96000):
           at 48 kHz that is tan(2 atan(g)) */
        float g96 = c->g[i];
        float g = (g96 + g96) / (1.0f - g96 * g96);
        if (g > 5.7112732f) g = 5.7112732f;
        float r = 1.0f - c->reso[i];
        r = 1.0f - r * r;                                   /* 0x7fff - (0x7fff - r)^2 */
        float R2 = 2.0f - (r + r);
        float D = 1.0f / ((R2 + g) * g + 1.0f);
        float a = ((R2 + g) * g - 1.0f) * D, b = D * g;
        float t = (x - lp * 2.0f + xp) * b;
        float bpr = t - a * bp;
        float lpn = t * g + b * bp + b * bp + lp;
        float bpc = bpr < -1.0f ? -1.0f : bpr > 1.0f ? 1.0f : bpr;
        bpc = bpc - bpc * bpc * bpc * 0.33333001f;
        float n = x - R2 * bpc;
        float out[3] = { lpn, notch ? n : bpc, n - lpn };
        lp = lpn; bp = bpc; xp = x;
        float mi = c->warp[i] * 1.99f;
        int k = (int)mi;
        float y = (1.0f - r * 0.293f) * (out[k] + (mi - (float)k) * (out[k + 1] - out[k])) * 32000.0f;
        if (y > 32767.0f) y = 32767.0f;                     /* Argon stores int16 */
        if (y < -32768.0f) y = -32768.0f;
        buf[i] = y;                                         /* int16 units until the Distortion stage */
    }
    if (!finite(lp) || !finite(bp)) {
        for (int i = 0; i < BLOCK; i++) buf[i] = 0.0f;
        lp = bp = xp = 0.0f;
    }
    S->lp = lp; S->bp = bp; S->xprev = xp;
}

/* -------------------------------------------------------------------- Standard (2x, Q fixed) */

/* Argon's reso- and morph-indexed tables (copied by the build): 129 entries each */
extern const uint16_t af_std_gain[];    /* 0x486614: input gain */
extern const uint16_t af_std_blend[];   /* 0x47DA0C: raw / soft-clipped output blend */
extern const int32_t af_std_q[];        /* 0x47DB10: damping (upper 16 bits used) */
extern const uint16_t af_std_w_lp[], af_std_w_bp[], af_std_w_hp[];   /* 0x47231C, 0x458FEC, 0x46DC30 */

typedef struct {
    int32_t lp, bp;                     /* Argon state +0x34, +0x38 */
    int32_t sr, sq, s_lp, s_bp, s_hp;   /* the per-sample int smoothers (563 / 32204) */
} std_t;

static inline int32_t sat(int32_t x, int bits)
{
    int32_t hi = (1 << (bits - 1)) - 1, lo = -(1 << (bits - 1));
    return x > hi ? hi : x < lo ? lo : x;
}
static inline int32_t mulhi4(int32_t a, int32_t b)
{
    return (int32_t)(((int64_t)a * b + 0x80000000LL) >> 32) * 4;
}
static inline int32_t soft(int32_t v)  /* Argon's output shaper: 1.5 v - 0.5 v^3 inside +-1 */
{
    if (v <= -0x8001) return -0x8000;
    if (v >= 0x8000) return 0x7FFF;
    return (v * 0xBFFE >> 15) - (v * (v * v >> 15) >> 16);
}
static inline int32_t smooth(int32_t s, int32_t x) { return (563 * x + 32204 * s) >> 15; }
static inline int32_t interp16(const uint16_t *t, uint32_t x, int lo_weight)
{                                       /* x: 0..0x7FFF; Argon interpolates by the low byte */
    uint32_t i = (x & 0xFFFF) >> 8, f = x & 0xFF;
    if (lo_weight)                      /* the block function's form: ((0xff - f) a + f b) >> 8 */
        return (int32_t)(((0xFF - f) * t[i] + f * t[i + 1]) >> 8);
    return (int32_t)t[i] + ((int32_t)(f * (uint32_t)(t[i + 1] - t[i])) >> 8);
}

/* Standard's per-sample control smoothers, which a sleeping voice keeps running (filter sleep). They are
   standard()'s statements, the float ones character for character so that they round alike; standard() keeps its
   own copy, as factoring them out costs it 11 instructions a sample (scheduling) */
static void std_smooth(std_t *S, const ctl *c, int i)
{
    /* Argon: (Reso << 8) * 0x7FFF >> 15 and a per-block Morph smoother that approaches Morph << 8 from
       below: both settle one below Reso / Morph << 8, which picks the table entries */
    int32_t r = (int32_t)(c->reso[i] * 32512.0f - 0.01f);
    if (r < 0) r = 0;
    S->sr = smooth(S->sr, r);
    S->sq = smooth(S->sq, (int32_t)((uint32_t)af_std_q[(uint32_t)r >> 8] >> 16));
    int32_t m = (int32_t)(c->warp[i] * 32512.0f - 0.01f);
    if (m < 0) m = 0;
    int32_t wl = 0, wb = 0, wh = 0xFEFF;
    if (m <= 0x7D00) {
        wl = interp16(af_std_w_lp, (uint32_t)m, 1);
        wb = interp16(af_std_w_bp, (uint32_t)m, 1);
        wh = interp16(af_std_w_hp, (uint32_t)m, 1);
    }
    S->s_lp = smooth(S->s_lp, wl);
    S->s_bp = smooth(S->s_bp, wb);
    S->s_hp = smooth(S->s_hp, wh);
}

static void standard(int notch, std_t *S, float *buf, const ctl *c)
{
    int32_t lp = S->lp, bp = S->bp;
    /* Argon caps the cutoff at F = 0.5 (7350 Hz in its units at 88.2 kHz); the same frequency here */
    const float fmax = 0.46278f;
    for (int i = 0; i < BLOCK; i++) {
        /* Argon: (Reso << 8) * 0x7FFF >> 15 and a per-block Morph smoother that approaches Morph << 8 from
           below: both settle one below Reso / Morph << 8, which picks the table entries */
        int32_t r = (int32_t)(c->reso[i] * 32512.0f - 0.01f);
        if (r < 0) r = 0;
        S->sr = smooth(S->sr, r);
        int32_t gain = interp16(af_std_gain, (uint32_t)S->sr, 0);
        int32_t blend = interp16(af_std_blend, (uint32_t)S->sr, 0), unblend = 0x7FFF - blend;
        S->sq = smooth(S->sq, (int32_t)((uint32_t)af_std_q[(uint32_t)r >> 8] >> 16));
        int32_t Q = S->sq << 16;
        int32_t m = (int32_t)(c->warp[i] * 32512.0f - 0.01f);
        if (m < 0) m = 0;
        int32_t wl = 0, wb = 0, wh = 0xFEFF;
        if (m <= 0x7D00) {
            wl = interp16(af_std_w_lp, (uint32_t)m, 1);
            wb = interp16(af_std_w_bp, (uint32_t)m, 1);
            wh = interp16(af_std_w_hp, (uint32_t)m, 1);
        }
        S->s_lp = smooth(S->s_lp, wl);
        S->s_bp = smooth(S->s_bp, wb);
        S->s_hp = smooth(S->s_hp, wh);
        /* F = sin(2 pi f / fs) (Argon 0x45C0F0); from g = tan(2 pi f / 96000) */
        float g = c->g[i];
        float Ff = g / vsqrt(1.0f + g * g);
        if (Ff > fmax) Ff = fmax;
        int32_t F = (int32_t)(Ff * 2147483648.0f);

        int32_t x0 = (int32_t)(buf[2 * i] * 32768.0f) * gain >> 15;
        int32_t x1 = (int32_t)(buf[2 * i + 1] * 32768.0f) * gain >> 15;
        int32_t b1 = sat(bp, 25);
        int32_t lp1 = lp + mulhi4(F, b1);
        int32_t t1 = x0 * 0x400 - mulhi4(Q, b1);
        int32_t hp1 = t1 - lp1;
        int32_t b1u = b1 + mulhi4(F, hp1);                  /* the BP output uses it unsaturated */
        b1 = sat(b1u, 25);
        int32_t lp2 = lp1 + mulhi4(F, b1);
        int32_t t2 = x1 * 0x400 - mulhi4(Q, b1);
        int32_t hp2 = t2 - lp2;
        int32_t b2 = b1 + mulhi4(F, hp2);
        lp = lp2; bp = b2;
        int32_t vl = (lp1 + lp2) >> 11, vh = (hp1 + hp2) >> 11;
        int32_t vm = notch ? (t1 + t2) >> 11 : (b2 + b1u) >> 11;
        int32_t ol = (soft(vl) * unblend + sat(vl, 16) * blend) >> 15;
        int32_t om = (soft(vm) * unblend + sat(vm, 16) * blend) >> 15;
        int32_t oh = (soft(vh) * unblend + sat(vh, 16) * blend) >> 15;
        buf[i] = (float)(int16_t)((S->s_hp * oh + ol * S->s_lp + om * S->s_bp) >> 16);   /* int16 units */
    }
    S->lp = lp; S->bp = bp;
}

/* --------------------------------------------------------- Distortion after Standard / Classic */

extern const uint16_t af_dist_gain[];   /* 0x45DC1C: output gain by drive, 129 entries */

typedef struct { int32_t sd, sg; } dist_t;

static float pitch_factor(float hz)     /* Argon 0x43FD5C: less drive above 450 Hz */
{
    if (!(hz > 450.0f)) return 1.0f;
    if (hz < 0.0f) return 0.7f;
    if (hz > 10000.0f) return 0.0f;
    union { float f; int32_t i; } b = { hz };
    float x = ((float)(b.i - 0x3F7893F5) * 8.26295832e-08f * 0.1f - 0.611064494f) * 2.57f * 1.3f;
    if (x < 0.3f) return 0.7f;
    if (x > 1.0f) return 0.0f;
    return 1.0f - x;
}

/* its per-sample smoothers, which a sleeping voice keeps running (filter sleep): distortion()'s statements, as for
   std_smooth */
static void dist_ctl(dist_t *D, const ctl *c, float hz)
{
    float pf = pitch_factor(hz), dist = c->d0;
    if (c->dm) {
        for (int i = 0; i < BLOCK; i++) {
            dist = c->dt + dist * DIST_POLE;
            D->sd = (250 * (int32_t)(dist * 32512.0f) + 32517 * D->sd) >> 15;
        }
        return;
    }
    for (int i = 0; i < BLOCK; i++) {
        dist = c->dt + dist * DIST_POLE;
        int32_t d = (int32_t)(dist * 32512.0f * pf);       /* Argon: Distortion << 8 */
        D->sd = (250 * d + 32517 * D->sd) >> 15;
        D->sg = (250 * (int32_t)af_dist_gain[(uint32_t)D->sd >> 8] + 32517 * D->sg) >> 15;
    }
}

static void distortion(dist_t *D, float *buf, const ctl *c, float hz)
{
    float pf = pitch_factor(hz), dist = c->d0;
    if (c->dm) {                        /* Argon's modulated path: no pitch reduction, unsmoothed gain */
        for (int i = 0; i < BLOCK; i++) {
            dist = c->dt + dist * DIST_POLE;
            D->sd = (250 * (int32_t)(dist * 32512.0f) + 32517 * D->sd) >> 15;
            int32_t u = D->sd + (int32_t)(dist_mod(c, i) * 32767.0f);
            u = u < 0 ? 0 : u > 0x7FFF ? 0x7FFF : u;
            int32_t g0 = af_dist_gain[u >> 8];
            int32_t gain = g0 + (((u & 0xFF) * ((int32_t)af_dist_gain[(u >> 8) + 1] - g0)) >> 8);
            int32_t x = (int32_t)buf[i];
            int32_t ax = x < 0 ? -x : x;
            int32_t y = x * (u + 0x800) / ((u * ax >> 15) + 0x800);
            buf[i] = (float)(int16_t)(y * gain >> 15) * (1.0f / 32768.0f);
        }
        return;
    }
    for (int i = 0; i < BLOCK; i++) {
        dist = c->dt + dist * DIST_POLE;
        int32_t d = (int32_t)(dist * 32512.0f * pf);       /* Argon: Distortion << 8 */
        D->sd = (250 * d + 32517 * D->sd) >> 15;
        D->sg = (250 * (int32_t)af_dist_gain[(uint32_t)D->sd >> 8] + 32517 * D->sg) >> 15;
        int32_t x = (int32_t)buf[i];
        int32_t ax = x < 0 ? -x : x;
        int32_t y = x * (D->sd + 0x800) / ((D->sd * ax >> 15) + 0x800);
        buf[i] = (float)(int16_t)(D->sg * y >> 15) * (1.0f / 32768.0f);
    }
}

/* --------------------------------------------------- filter sleep: Carbon's engines, types 0-33 */

/* Carbon's two wrappers (0x424CFC for types 0-7, 0x423408 for 8-33) build the Reso and Warp ramps once for all
   voices, then call engine(buf, state, voice, reso ramp, warp ramp) per voice through a literal, which the build
   points at fs_svf, fs_dual, fs_l, fs_phaser. Each runs the engine, or while the voice sleeps (filter_sleep.h)
   keeps the engine's control state moving exactly as the engine would: its cutoff smoother and the glide. */
typedef void carbon_engine(float *buf, float *st, int v, const float *reso, const float *warp);
extern carbon_engine ca_svf, ca_dual, ca_l, ca_phaser;  /* 0x423558, 0x424244, 0x421C70, 0x422858 */

/* the smoother's step, as the four engines build it (SVF 0x423586..0x423616, 0x423EAE, 0x423F6A, 0x42421C), from
   Cutoff / 127 by a divide */
static float carbon_cut_step(int v)
{
    return fs_cut_step((float)ca_patch[0x18] / 127.0f, ca_patch[0x5A], ca_aft[v], ca_vintage_on[1],
                       ca_vintage[16 + ((v + ca_vintage_row * 4) & 0xFF)], ca_vintage_amount);
}

static float carbon_smooth(float s, float step)
{
    return fs_smooth(s, step);
}

/* the glide progress, once a block (0x423770 in the SVF) */
static void carbon_glide(int v)
{
    ca_glide[v] = fs_glide(ca_glide[v], ca_kt_b[v]);
}

/* SVF (types 0, 1) and Dual (2-7) share a state of 0x78 bytes a voice at 0x2042C594. Audio: +4, +8, +0x70, the
   FIR history +0x2C..+0x68 and Dual's +0xC..+0x14. Control: +0x18 the cutoff smoother, +0x20 the last Warp
   ramp sample, +0x28 the FIR index (+256 a block, so the same mod 16); +0x1C and +0x6C are only passed through.
   Both rest at zero on zero input, so the audio state is zeroed on going to sleep and stays at rest whatever the
   controls do: there is nothing to watch, and the output is zeros. */
static int svf_rest(const float *st, int dual)
{
    return fs_small(st + 1, dual ? 5 : 2) && fs_small(st + 11, 16) && fs_small(st + 28, 1);
}

static __attribute__((noinline)) void carbon_svf(carbon_engine *run, int dual, float *buf, float *st, int v,
                                                  const float *reso, const float *warp)
{
    if (fs_sleeps(v, ca_patch[0x33])) {
        if (fs_rest[v] == FS_BLOCKS) {
            for (int i = 1; i < (dual ? 6 : 3); i++) st[i] = 0.0f;
            for (int i = 11; i < 27; i++) st[i] = 0.0f;
            st[28] = 0.0f;
            fs_rest[v] = FS_ASLEEP;
        }
        st[6] = carbon_smooth(st[6], carbon_cut_step(v));
        st[8] = warp[BLOCK - 1];
        carbon_glide(v);
        for (int i = 0; i < BLOCK; i++) buf[i] = 0.0f;
        return;
    }
    run(buf, st, v, reso, warp);
    fs_after(v, svf_rest(st, dual));
}

/* ---- Carbon's SVF engine 0x423558 (types 0, 1), rebuilt ----
   The same arithmetic, operation for operation and with the engine's own fused multiply-adds, so the output and the
   state are bit for bit the engine's (notes/slave-cpu.md, "The SVF engine, rebuilt"). What it saves is around the
   arithmetic: the engine keeps its 16-tap decimator's history in a ring and masks 18 indices an output sample, and it
   works out each modulation buffer's address again for every sample. Here the history is laid out in line and the
   addresses are found once a block. Called in place of the engine by fs_svf, with the engine's arguments. */
extern const float ca_svf_tab[];        /* 0x462B90: cutoff (0..1) x 1023 -> coefficient, linear between entries */

#pragma clang fp contract(off)
#define FMA(acc, a, b) fs_vfma((acc), (a), (b))            /* acc + a * b, rounded once */
#define FMS(acc, a, b) fs_vfms((acc), (a), (b))            /* acc - a * b, rounded once */

static inline float svf_g(float s)      /* the soft clip's gain: 1.3 / |s| past 2, a parabola inside */
{
    if (s < -2.0f)
        return -1.3f / s;
    if (s > 2.0f)
        return 1.3f / s;
    return FMS(0.975f, s * 0.08125f, s);
}

static inline float svf_in(float x)     /* the input, x 0.6, clipped at 4 by its exponent */
{
    x *= 0.6f;
    uint32_t b = fs_bits(x);
    if (((b >> 23) & 0xFF) > 0x80)
        x = (int32_t)b < 0 ? -4.0f : 4.0f;
    return x;
}

static inline float svf_depth(float knob, float ctrl, int unipolar)     /* a modulation's depth, 0..1 by its bits */
{
    float d = knob / 127.0f + ctrl;
    uint32_t b = fs_bits(d);
    if ((int32_t)b < 0)
        d = 0.0f;
    else if (((b >> 23) & 0xFF) >= 0x7F)
        d = 1.0f;
    return unipolar ? d : 1.0f - d;
}

/* key tracking and Cutoff Scaling, once a block (0x4236D0..0x42387C): the term added to every sample's cutoff.
   It also moves the glide progress on, as the engine does there. */
static float svf_key(int v)
{
    float ka = ca_kt_a[v], ref = ka * ca_kt_c[v], scale;
    if (ref < 0.0f) {
        ref = 0.0f;
        scale = 0.0f;
    } else if (ref <= 10000.0f || ref != ref) {
        scale = ref / 440.0f;
    } else {
        ref = 10000.0f;
        scale = 22.727272f;
    }
    float hz = ka * ca_note_hz[ca_note[v]];
    if (hz < 0.0f)
        hz = 0.0f;
    else if (hz > 10000.0f)
        hz = 10000.0f;
    float ratio = hz / ref;
    float g = ca_glide[v], g1 = g + ca_kt_b[v];
    ca_glide[v] = g1 >= 1.0f ? 1.0f : g1;
    float x = FMA(1.0f, ratio - 1.0f, g) * scale;

    /* log2(x): the exponent plus a rational function of the mantissa - 1 */
    uint32_t xb = fs_bits(x);
    int e = (int)((xb >> 23) & 0xFF) - 0x7F;
    union { uint32_t u; float f; } m = { (xb & 0x807FFFFFu) | 0x3F800000u };
    float f = m.f - 1.0f, f2 = f * f;
    float p6 = FMA(0.833333313f, f2, 0.0039682528f);
    float n1 = FMA(f * 0.305555552f, f2, 0.0181216933f);
    float d1 = FMA(2.22222209f, f2, 0.119047612f);
    float d2 = FMA(2.5f, f2, p6);
    n1 = n1 + 1.30555558f;
    d1 = d1 * f2;
    float n2 = FMA(2.0f, f, n1);
    d1 = FMA(d1, f, d2);
    float num = FMA(f, f2, n2);
    float den = d1 + 1.0f;
    float lg = FMA((float)e, num / den, 1.44269502f);
    float semis = FMA(69.0f, lg, 12.0f);
    float key = ((ca_scaling[ca_patch[0x63] >= 1] + 0.47f) + semis) / 135.503998f;

    int kt = ca_patch[0x58];            /* Note>Cutoff, 63 and 64 around the centre */
    float amt = kt > 0x3F ? (float)(kt - 0x40) * 0.0158730168f : (float)(0x3F - kt) * -0.0158730168f;
    return amt * key;
}

#define SVF_HIST 16
static __attribute__((noinline)) void svf_run(float *buf, float *st, int v, const float *reso, const float *warp)
{
    float fir[SVF_HIST + 2 * BLOCK];
    uint32_t idx = *(uint32_t *)(st + 10) & 15;         /* the ring's next write, so its oldest sample */
    for (int j = 0; j < SVF_HIST; j++)
        fir[j] = st[11 + ((idx + j) & 15)];

    float a = st[1], b = st[2], z = st[28];
    float step = carbon_cut_step(v), s = st[6];

    int cut_mod = ca_mod_on[0], reso_mod = ca_mod_on[2], warp_mod = ca_mod_on[1];
    const float *cut_a = 0, *reso_a = 0, *reso_b = 0, *warp_a = 0, *warp_b = 0;
    float cut_ctrl = 0.0f, reso_ctrl = 0.0f, warp_ctrl = 0.0f, reso_depth = 0.0f, warp_depth = 0.0f;
    if (cut_mod) {
        int row = ca_route[0x26 / 2] * 4 + v;
        cut_ctrl = ca_mod_ctrl[row];
        cut_a = ca_mod_a + row * BLOCK;
    }
    if (reso_mod) {
        int row = ca_route[0x28 / 2] * 4 + v;
        reso_ctrl = ca_mod_ctrl[row];
        reso_depth = svf_depth((float)ca_patch[0x19], reso_ctrl, ca_unipolar[0x14]);
        reso_a = ca_mod_a + row * BLOCK;
        reso_b = ca_mod_b + row * BLOCK;
    }
    if (warp_mod) {
        int row = ca_route[0x2A / 2] * 4 + v;
        warp_ctrl = ca_mod_ctrl[row];
        warp_depth = svf_depth((float)ca_patch[0x17], warp_ctrl, ca_unipolar[0x15]);
        warp_a = ca_mod_a + row * BLOCK;
        warp_b = ca_mod_b + row * BLOCK;
    }
    float bp_gain = ca_patch[0x33] ? 0.0f : 1.0f, notch_gain = ca_patch[0x33] ? 1.0f : 0.0f;
    float key = svf_key(v);
    const float *cut_in = ca_cut_in + v * BLOCK;
    float wv = 0.0f;

    for (int i = 0; i < BLOCK; i++) {
        /* cutoff -> coefficient */
        s = FMA(step, s, 0.9995f);
        float c = s + cut_in[i];
        if (cut_mod)
            c = c + (cut_ctrl + cut_a[i]);
        c = key + c;
        uint32_t cb = fs_bits(c);
        float w;
        if ((int32_t)cb < 0) {
            w = 0.0002676f;
        } else if (((cb >> 23) & 0xFF) > 0x7E) {
            w = 0.785241008f;
        } else {
            float t = c * 1023.0f;
            int n = (int)t;
            float lo = ca_svf_tab[n];
            w = FMA(lo, t - (float)n, ca_svf_tab[n + 1] - lo);
        }
        /* Warp: where between low-pass, band-pass (or notch) and high-pass the output is taken */
        wv = warp[i];
        float m = wv;
        if (warp_mod) {
            m = FMA((warp_ctrl + wv) + warp_a[i], warp_depth, warp_b[i]);
            float m1 = m - 1.0f;
            m = ((__builtin_fabsf(m) - __builtin_fabsf(m1)) + 1.0f) * 0.5f;
        }
        m *= 1.99899995f;
        int sel = (int)m;
        float frac = m - (float)sel;
        /* Reso -> the feedback k */
        float r = reso[i], k;
        int have_k = 0;
        if (reso_mod) {
            r = FMA((reso_ctrl + r) + reso_a[i], reso_depth, reso_b[i]);
            uint32_t rb = fs_bits(r);
            if ((int32_t)rb < 0) {
                k = 1.0f;
                have_k = 1;
            } else if (((rb >> 23) & 0xFF) > 0x7E) {
                k = -1.03999996f;
                have_k = 1;
            }
        }
        if (!have_k)
            k = FMS(2.0f, r * (2.0f - r), 2.03999996f) - 1.0f;

        float out[4];
        float *f = fir + SVF_HIST + 2 * i;
        for (int half = 0; half < 2; half++) {
            float in = svf_in(buf[2 * i + half]);
            float A = svf_g(a) * w, B = svf_g(b) * w;
            float h = FMS(in, B, a) - b;
            float d = 1.0f / FMA(1.0f, A, B);
            float u = FMA(a, d, A * h);
            float q = (A + A) * d;
            z = FMS(z, FMS(u, q, z), k);
            float gz = svf_g(z);
            float mm = gz * k;
            float den = FMA(gz, q, mm) + q;
            float y = FMA(u, u, mm) / den;
            float hp = FMS(h, y, 2.0f) * d;
            float bp = FMA(a, A, hp);
            float lp = FMA(b, B, bp);
            a = FMA(-a, bp, 2.0f);
            b = FMA(-b, lp, 2.0f);
            z = y;
            out[0] = lp;
            out[1] = FMA(FMS(y, bp, k) * bp_gain, notch_gain, hp + lp);
            out[2] = out[3] = hp;
            float lo = out[sel];
            f[half] = FMA(lo, frac, out[sel + 1] - lo);
        }
        /* 16-tap decimator on the last 16 samples, f[1] the newest */
        float acc = (f[0] + f[-13]) * -0.0197122823f;
        acc = FMA(acc, f[1] + f[-14], -0.00635669101f);
        acc = FMA(acc, f[-1] + f[-12], -0.000526349526f);
        acc = FMA(acc, f[-2] + f[-11], 0.0422718413f);
        acc = FMA(acc, f[-3] + f[-10], -0.0147929061f);
        acc = FMA(acc, f[-4] + f[-9], -0.101552226f);
        acc = FMA(acc, f[-5] + f[-8], 0.101886064f);
        acc = FMA(acc, f[-6] + f[-7], 0.483793557f);
        buf[i] = acc * 1.5f;
    }

    if (((fs_bits(a) >> 16) & 0x7F80) == 0x7F80 || ((fs_bits(b) >> 16) & 0x7F80) == 0x7F80) {
        for (int i = 0; i < BLOCK; i++)                 /* blown up: silence, and start again */
            buf[i] = 0.0f;
        for (int j = 11; j < 28; j++)
            st[j] = 0.0f;
        st[1] = st[2] = st[28] = 0.0f;
    } else {
        st[1] = a;
        st[2] = b;
        st[28] = z;
        for (int j = 0; j < SVF_HIST; j++)
            st[11 + ((idx + j) & 15)] = fir[2 * BLOCK + j];
    }
    *(uint32_t *)(st + 10) = idx;
    st[6] = s;
    st[8] = wv;
}
#undef FMA
#undef FMS
#pragma clang fp contract(on)

void fs_svf(float *buf, float *st, int v, const float *reso, const float *warp)
{
    if (fs_awake(v))
        svf_run(buf, st, v, reso, warp);
    else
        carbon_svf(svf_run, 0, buf, st, v, reso, warp);
}

void fs_dual(float *buf, float *st, int v, const float *reso, const float *warp)
{
    if (fs_awake(v))
        ca_dual(buf, st, v, reso, warp);
    else
        carbon_svf(ca_dual, 1, buf, st, v, reso, warp);
}

/* L (types 8-32) and Phaser (33) share a state of 0x68 bytes a voice at 0x20412994. Audio: words 0-3 (the four
   poles) and the FIR history 9-24. Control: word 4 the cutoff smoother, 8 the FIR index (a float, the same mod 16
   every block); 5, 6 and 0x19 are only passed through. The ladder's input has 0.1 added, scaled by the drive
   (Warp), and the feedback is Reso's, so on zero input it rests at a DC level, drive x 0.1 / (1 + k) in exact
   arithmetic, which Cutoff doesn't move: so it sleeps on a state that stopped moving, which it leaves alone, gives
   the output it last had, and wakes when the Reso or Warp it runs on, modulation included, isn't what it slept on. */
static float l_reso[N_VOICES], l_warp[N_VOICES], l_held[N_VOICES];

/* Reso or Warp as the engine takes it at the last sample (0x421C70: control value + ramp + LFO A + depth x LFO B,
   the depth being the knob + control value, mirrored unless the MEG slot is positive), unclamped: only compared */
static float l_mod(float x, int on, int dest, int knob, int uni, int v)
{
    if (!on)
        return x;
    int s = ca_route[dest / 2] * 4 + v;
    float c = ca_mod_ctrl[s], d = clamp01((float)ca_patch[knob] / 127.0f + c);
    if (ca_unipolar[uni] == 0)
        d = 1.0f - d;
    return c + x + ca_mod_a[s * BLOCK + BLOCK - 1] + d * ca_mod_b[s * BLOCK + BLOCK - 1];
}

static __attribute__((noinline)) void carbon_ladder(carbon_engine *run, float *buf, float *st, int v,
                                                     const float *reso, const float *warp)
{
    float r = l_mod(reso[BLOCK - 1], ca_mod_on[2], 0x28, 0x19, 0x14, v);
    float w = l_mod(warp[BLOCK - 1], ca_mod_on[1], 0x2A, 0x17, 0x15, v);
    if (fs_sleeps(v, ca_patch[0x33]) && fs_bits(r) == fs_bits(l_reso[v]) && fs_bits(w) == fs_bits(l_warp[v])) {
        fs_rest[v] = FS_ASLEEP;
        st[4] = carbon_smooth(st[4], carbon_cut_step(v));
        carbon_glide(v);
        float y = l_held[v];
        for (int i = 0; i < BLOCK; i++) buf[i] = y;
        return;
    }
    float was[20];
    for (int i = 0; i < 4; i++) was[i] = st[i];
    for (int i = 0; i < 16; i++) was[4 + i] = st[9 + i];
    run(buf, st, v, reso, warp);
    fs_after(v, fs_still(st, was, 4) && fs_still(st + 9, was + 4, 16));
    l_reso[v] = r;
    l_warp[v] = w;
    l_held[v] = buf[BLOCK - 1];
}

void fs_l(float *buf, float *st, int v, const float *reso, const float *warp)
{
    if (fs_awake(v))
        ca_l(buf, st, v, reso, warp);
    else
        carbon_ladder(ca_l, buf, st, v, reso, warp);
}

void fs_phaser(float *buf, float *st, int v, const float *reso, const float *warp)
{
    if (fs_awake(v))
        ca_phaser(buf, st, v, reso, warp);
    else
        carbon_ladder(ca_phaser, buf, st, v, reso, warp);
}

/* ------------------------------------------------------------------------------ the block */

static struct {
    ctl_state cs;
    dist_t dist;
    union { ladder_t lad; sk_t sk; classic_t cl; std_t st; } f;
} af_voice[N_VOICES];
static ctl af_ctl;
static int8_t af_type;                  /* the type running, + 1 (0: none) */
static volatile uint32_t af_magic;

static void clear(void *p, unsigned n)
{
    uint8_t *b = p;
    while (n--) *b++ = 0;
}

float af_voice_hz(int v)                /* the voice's current pitch, as the key tracking has it */
{
    float x = ca_kt_a[v] * ca_kt_c[v];
    return x > 0.0f ? x : 0.0f;
}

/* Filter sleep (filter_sleep.h). front_end keeps running, as it moves the voice's cutoff, Reso, Warp and Distortion
   smoothers. Classic, the ladders and Sallen-Key rest at zero on zero input, like Carbon's SVF: a sleeping voice's
   state is zeroed and it outputs zeros. Standard is integer and comes to rest at a small state that a rounding
   holds (bitwise still): that is left alone, its own smoothers keep running, the output is the last one, and it
   wakes when its cutoff coefficient, Reso or Q smoother isn't what it slept on, as they move that state. The
   Distortion stage after Standard and Classic has no audio state, only its two smoothers, which keep running.
   Both are out of line and only for shut voices: the loop below stays as it was for the ones that sound. */
static float af_held[N_VOICES], af_g[N_VOICES], af_reso[N_VOICES];
static int32_t af_sq[N_VOICES], af_lp[N_VOICES], af_bp[N_VOICES];
static uint8_t af_slept[N_VOICES];                   /* in this block */

/* a shut voice before its run: 1 if it sleeps in this block (done), else 0 and the run's watch is taken */
static __attribute__((noinline)) int af_sleep(int v, int type, float *b)
{
    std_t *S = &af_voice[v].f.st;
    af_slept[v] = 1;
    if (fs_sleeps(v, FIRST_TYPE + type)) {
        if (type > T_STANDARD_NOTCH) {
            if (fs_rest[v] == FS_BLOCKS) {
                if (type == T_CLASSIC || type == T_CLASSIC_NOTCH) {
                    classic_t *C = &af_voice[v].f.cl;
                    C->lp = C->bp = C->xprev = 0.0f;
                    for (int i = 0; i < 16; i++) C->h[i] = 0.0f;
                } else if (type == T_SK) {
                    sk_t *K = &af_voice[v].f.sk;
                    K->s0 = K->s1 = K->s2 = 0.0f;
                    for (int i = 0; i < 16; i++) K->h[i] = 0.0f;
                } else {
                    ladder_t *L = &af_voice[v].f.lad;
                    for (int i = 0; i < 4; i++) L->s[i] = 0.0f;
                    for (int i = 0; i < 16; i++) L->h[i] = 0.0f;
                }
                fs_rest[v] = FS_ASLEEP;
            }
            if (type <= T_CLASSIC_NOTCH)
                dist_ctl(&af_voice[v].dist, &af_ctl, af_voice_hz(v));
            for (int i = 0; i < BLOCK; i++) b[i] = 0.0f;
            return 1;
        }
        if (fs_bits(af_ctl.g[BLOCK - 1]) == fs_bits(af_g[v]) &&
            fs_bits(af_ctl.reso[BLOCK - 1]) == fs_bits(af_reso[v]) && S->sq == af_sq[v]) {
            fs_rest[v] = FS_ASLEEP;
            for (int i = 0; i < BLOCK; i++) std_smooth(S, &af_ctl, i);
            dist_ctl(&af_voice[v].dist, &af_ctl, af_voice_hz(v));
            float y = af_held[v];
            for (int i = 0; i < BLOCK; i++) b[i] = y;
            return 1;
        }
    }
    af_slept[v] = 0;
    af_lp[v] = S->lp;
    af_bp[v] = S->bp;
    af_g[v] = af_ctl.g[BLOCK - 1];
    af_reso[v] = af_ctl.reso[BLOCK - 1];   /* before the run, which may rescale it */
    return 0;
}

/* a shut voice after its run: another block at rest, or not */
static __attribute__((noinline)) void af_after(int v, int type, const float *b)
{
    if (type <= T_STANDARD_NOTCH) {
        std_t *S = &af_voice[v].f.st;
        fs_after(v, S->lp == af_lp[v] && S->bp == af_bp[v]);
        af_held[v] = b[BLOCK - 1];
        af_sq[v] = S->sq;
    } else if (type == T_CLASSIC || type == T_CLASSIC_NOTCH) {
        fs_after(v, fs_small(&af_voice[v].f.cl.lp, 3) && fs_small(af_voice[v].f.cl.h, 16));
    } else if (type == T_SK) {
        fs_after(v, fs_small(&af_voice[v].f.sk.s0, 3) && fs_small(af_voice[v].f.sk.h, 16));
    } else {
        fs_after(v, fs_small(af_voice[v].f.lad.s, 4) && fs_small(af_voice[v].f.lad.h, 16));
    }
}

void af_filter_block(float *buf)
{
    int type = (int)ca_patch[0x33] - FIRST_TYPE;
    if (type < 0) {
        af_type = 0;
        af_next(buf);
        return;
    }
    if (af_magic != AF_MAGIC) {
        clear(af_voice, sizeof af_voice);
        af_magic = AF_MAGIC;
        af_type = 0;
    }
    if (type > T_SK) type = T_SK;
    if (af_type != type + 1) {              /* a new type starts from silence (Argon's type change does) */
        for (int v = 0; v < N_VOICES; v++) {
            ctl_state cs = af_voice[v].cs;
            clear(&af_voice[v], sizeof af_voice[v]);
            af_voice[v].cs = cs;
        }
        af_type = (int8_t)(type + 1);
    }
    for (int v = 0; v < N_VOICES; v++) {
        float *b = buf + v * VOICE_BUF;
        front_end(v, &af_voice[v].cs, &af_ctl, type <= T_STANDARD_NOTCH);
        if (!fs_awake(v) && af_sleep(v, type, b))
            continue;
        switch (type) {
        case T_STANDARD: case T_STANDARD_NOTCH:
            standard(type == T_STANDARD_NOTCH, &af_voice[v].f.st, b, &af_ctl);
            distortion(&af_voice[v].dist, b, &af_ctl, af_voice_hz(v));
            break;
        case T_CLASSIC: case T_CLASSIC_NOTCH:
            for (int i = 0; i < BLOCK; i++) {
                af_ctl.reso[i] = argon_scale(af_ctl.reso[i]);
                af_ctl.warp[i] = argon_scale(af_ctl.warp[i]);
            }
            decimate(af_voice[v].f.cl.h, &af_voice[v].f.cl.pos, b);
            classic(type == T_CLASSIC_NOTCH, &af_voice[v].f.cl, b, &af_ctl);
            distortion(&af_voice[v].dist, b, &af_ctl, af_voice_hz(v));
            break;
        default:
            for (int i = 0; i < BLOCK; i++) {
                af_ctl.reso[i] = argon_scale(af_ctl.reso[i]);
                af_ctl.warp[i] = argon_scale(af_ctl.warp[i]);
            }
            if (type == T_SK) sallen_key(&af_voice[v].f.sk, b, &af_ctl);
            else ladder(type, &af_voice[v].f.lad, b, &af_ctl);
            break;
        }
    }
    for (int v = 0; v < N_VOICES; v++)     /* after the loop, which then compiles as it did (register pressure) */
        if (!fs_open[v] && !af_slept[v])
            af_after(v, type, buf + v * VOICE_BUF);
}
