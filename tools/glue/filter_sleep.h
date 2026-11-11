/*
 * Filter sleep (see NOTES.md, "Filter sleep"): the filter of a voice whose amp envelope is shut, and whose filter
 * has come to rest, isn't run. The VCA is after the filter, so a voice stops with its filter at full level: what
 * a resting filter is left with is what the next note starts from, which is why rest is the second condition.
 * A filter that rings, self-oscillates or is moved by a modulation slot doesn't come to rest, and runs as before.
 *
 * A sleeping voice's filter does only what has to keep moving without sound: its cutoff smoother, the glide
 * progress, and any other control state its engine keeps, each copied from that engine so that it stays bit-exact.
 * Its audio state is left alone, or zeroed by an engine that rests at zero, and its output is its rest value.
 * It wakes in the block in which its envelope opens, sub_plan having decided that before the filter runs.
 *
 * Shared by the filter glues (the families of types never run in the same block, so one count per voice does):
 *   cobalt_glue.c   holds the storage, as it links first; Cobalt types 34-37
 *   oscmod_glue.c   sub_plan writes fs_open
 *   argon_filter.c  Carbon's engines (hooked at their wrappers' literals) and the Argon types 38-45
 */
#include <stdint.h>

#define FS_VOICES   4
#define FS_BLOCKS   2               /* blocks at rest, the envelope shut throughout, before a filter sleeps */
#define FS_ASLEEP   (FS_BLOCKS + 1) /* fs_rest of a sleeping voice */
#define FS_QUIET    0x33D6BF95u     /* 1e-7f: a float state word moving by less than this, or below it, rests */
#define FS_MAGIC    0xF5EE9001u

extern volatile uint8_t fs_open[FS_VOICES];  /* sub_plan: the amp envelope is above its floor somewhere in this block */
extern uint8_t fs_rest[FS_VOICES];           /* blocks in a row shut and at rest, or FS_ASLEEP */
extern uint8_t fs_type[FS_VOICES];           /* the filter type that count is for */
extern volatile uint32_t fs_magic;           /* RAM isn't cleared at boot */

/* the voice's envelope opens in this block: it runs as it always did, and its count starts again. Checked first,
   so that a block of four sounding voices, the one closest to the deadline, pays next to nothing for the rest */
static inline int fs_awake(int v)
{
    if (fs_open[v]) {
        fs_rest[v] = 0;
        return 1;
    }
    return 0;
}

/* a shut voice: its count for this block's type (a type change starts it again), and whether it sleeps */
static inline int fs_sleeps(int v, int type)
{
    if (fs_magic != FS_MAGIC) {
        for (int i = 0; i < FS_VOICES; i++)
            fs_rest[i] = 0;
        fs_magic = FS_MAGIC;
    }
    if (fs_type[v] != (uint8_t)type) {
        fs_type[v] = (uint8_t)type;
        fs_rest[v] = 0;
    }
    return fs_rest[v] >= FS_BLOCKS;
}

/* a shut voice after a run: another block at rest, or not */
static inline void fs_after(int v, int rest)
{
    if (!rest)
        fs_rest[v] = 0;
    else if (fs_rest[v] < FS_BLOCKS)
        fs_rest[v]++;
}

static inline uint32_t fs_bits(float x)
{
    union { float f; uint32_t u; } b = { x };
    return b.u;
}

/* every word below FS_QUIET in magnitude (NaN isn't) */
static inline int fs_small(const float *w, int n)
{
    for (int i = 0; i < n; i++)
        if ((fs_bits(w[i]) & 0x7FFFFFFFu) >= FS_QUIET)
            return 0;
    return 1;
}

/* every word moved by less than FS_QUIET since the copy was taken (NaN didn't) */
static inline int fs_still(const float *now, const float *was, int n)
{
    for (int i = 0; i < n; i++)
        if ((fs_bits(now[i] - was[i]) & 0x7FFFFFFFu) >= FS_QUIET)
            return 0;
    return 1;
}

/* Control state the engines keep moving, as they compute it. They fuse their multiply-adds (vfma, vfms), so these
   do too, and nothing else here may be contracted. */
#pragma clang fp contract(off)
static inline float fs_vfma(float acc, float a, float b)    /* acc + a * b, rounded once */
{
    __asm__("vfma.f32 %0, %1, %2" : "+t"(acc) : "t"(a), "t"(b));
    return acc;
}

static inline float fs_vfms(float acc, float a, float b)    /* acc - a * b, rounded once */
{
    __asm__("vfms.f32 %0, %1, %2" : "+t"(acc) : "t"(a), "t"(b));
    return acc;
}

/* the cutoff smoother's step, 0.0005 T: t is Cutoff / 127 as the engine has it, then the AftT>Cutoff term (patch
   +0x5A, off at 63 and 64) with the voice's aftertouch, and with Vintage on (vintage_on) its factor
   1 + (vfac - 1) x amount, the product clamped to 0..1 by its bits. Carbon's four engines and Cobalt's are alike */
static inline float fs_cut_step(float t, unsigned at, int32_t aft, int vintage_on, float vfac, float amount)
{
    if (at - 0x3Fu > 1u) {
        float a = (float)(int)at * 0.0078740157f, x = (float)aft * 3.0518509e-05f;
        if (a < 0.5f) {
            float d = 0.5f - a;
            d = d + d;
            t = fs_vfms(t, d, x);
        } else {
            float d = a - 0.5f;
            d = d + d;
            t = fs_vfma(t, d, x);
        }
    }
    if (!vintage_on)
        return t * 0.0005f;
    float g = fs_vfma(1.0f, vfac - 1.0f, amount) * t;
    uint32_t b = fs_bits(g);
    if ((int32_t)b < 0)
        return 0.0f;
    return ((b >> 23) & 0xFF) <= 0x7E ? g * 0.0005f : 0.0005f;
}

/* a block of a per-sample one-pole smoother, s = step + k s, iterated so it is bit-exact */
static inline float fs_pole(float s, float step, float k)
{
    for (int i = 0; i < 128; i++)
        s = fs_vfma(step, s, k);
    return s;
}

static inline float fs_smooth(float s, float step)          /* the cutoff smoother: 0.0005 T + 0.9995 s */
{
    return fs_pole(s, step, 0.9995f);
}

static inline float fs_glide(float p, float b)              /* the glide progress, once a block, up to 1 */
{
    p = p + b;
    return p >= 1.0f ? 1.0f : p;
}
#pragma clang fp contract(on)
