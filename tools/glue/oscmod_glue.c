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
 *
 * Spread (see NOTES.md, "Argon Spread on Iron") lives here too, as it needs the same hooks. Argon's Spread is
 * a second copy of the oscillator pair at a pitch ratio, averaged with the first, on every oscillator type:
 *   second instance  each oscillator has a second dispatcher state, picked by the stub at the dispatcher's
 *                    pitch setup (sub_state), with Cobalt's and the osc 2 extras' state picked by co_sub.
 *                    Only Tune and Fine (+0xE8, +0xEC) are written from outside, so they are copied per render
 *   om_render1       osc 1's render call: keeps its contour (osc 2's overwrites it) and the noise generator
 *   om_render2       renders osc 2's and then osc 1's second instances during osc 2's pass, at t0[Spread]
 *   per pair         the two instances combine per pair and then average, as on Argon, so XCore 6-11 run a
 *                    second struct om and history, and XCore 0-3, which aren't linear, run here for both pairs
 *                    and the combine then does a plain sum (om_combine, read by bf_voice in block_glue.c). XCore 4
 *                    and 5 are linear in osc 2 and don't use osc 1, so they stay stock on the means
 * Spread 0 without modulation runs none of this but sub_plan's first loop. Starting it copies the first
 * instances into the second.
 *
 * The slave has no time for a second instance on every voice: a block over its deadline leaves one output half
 * unwritten, so that block repeats until the load drops (see NOTES.md, "Spread and the block deadline"). Stock
 * renders silent voices too. Here they aren't, at any Spread (om_render1, om_render2 output zeros), which takes
 * a heavy patch's load down with the voices it plays, and with Spread on pays for the second instances:
 * sub_plan keeps first and second instances together at MAX_INSTANCES, the work of four voices at Spread 0. So one or
 * two sounding voices have Spread, three have it on the newest, four don't. A voice losing it fades out over a block.
 * That block can't render the voice whose start caused it as well, or it holds a fifth pair and may miss its deadline,
 * which clicks on every voice of the slave: the new voice waits a block and fades in (sub_enter).
 *
 * A silent voice skips the block function's own work as well (see NOTES.md, "Silent voices in the block function"):
 * om_render1 writes straight into the voice's buffer, so osc 1's pass copies nothing, and osc 2's voice body, which is
 * bf_voice in block_glue.c, does nothing but om_skip_voice for it (om_skip) before the note-on handling. What those loops keep
 * from block to block is moved on here as they would (om_skip_voice): the XCore 4 / 5 sine phase, and XCore 2's
 * filter, which a silent voice skips only once it has come to rest, and is then left at 0.
 */
#include <stdint.h>
#include "filter_sleep.h"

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
#define STATE_SIZE  0x148
#define OFF_TUNE    0xE8                    /* the state's Tune and Fine factors, written by the setter */
#define OFF_FINE    0xEC
#define OFF_VOICE   0xE4                    /* the state's voice number */
#define OFF_TUNE2   0x14                    /* patch byte: Osc2 Tune, the ratio's index in Ratios mode */
#define PLAIN_SUM   6                       /* any value above 4 makes the stock combine a plain sum */
#define CTRL_SAMPLES (BLOCK / 2)
#define DEST_SPREAD 60                      /* Iron's mod destination for Spread (Argon: 0x1F) */
#define FIRST_INTERVAL 64                   /* Spread 0: subs equal, 1-63 detune, 64-127 intervals */
#define CLOCKED_NOISE 133                   /* doesn't follow the pitch: Argon's Spread leaves it alone */
#define FIRST_ARGON 96                      /* Argon types keep a 32-bit phase in state word 0 */
#define MAX_INSTANCES 4                     /* oscillator pairs a block can render, as at Spread 0 */
#define ENTER_RAMP  64                      /* samples a voice that waited fades in over: 0.67 ms */
#define SILENT      1e-5f                   /* amp envelope below this: -100 dB */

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
extern int16_t om_hist_c[N_VOICES][HN];     /* free RAM: the second instances */
extern const float co_ratio[128];           /* Cobalt 0x455D4C = Argon 0x48E748: t0, sub 1's ratio by Spread */
extern const float ca_xcore_lpf[1024];      /* 0x2040217C: XCore 2's coefficient by (o1 + 1) / 2 * XMod */
extern float ca_xcore_lp[N_VOICES];         /* 0x204066F4: XCore 2's filter, the stock combine's */
extern const float ca_amp_env[N_VOICES][CTRL_SAMPLES];  /* 0x20403ED8: the VCA's gain, this block's, per voice */
extern volatile int16_t ca_route[];
extern volatile uint8_t ca_unipolar[];
extern volatile float ca_mod_ctrl[], ca_mod_a[], ca_mod_b[];
extern volatile uint8_t ar_spread;          /* argon_glue.c */
extern volatile uint8_t ar_tune_mode;       /* argon_glue.c: Osc2 Tune Mode, 1 = Ratios */
extern const float ar_tune_ratio[128];      /* Argon 0x45BEF0: osc 2's ratio to osc 1 by Tune */
extern const uint8_t ca_vintage_on[];       /* 0x2040328C */
extern const uint8_t ca_vintage_row;        /* 0x20403CD4 */
extern const float ca_vintage_amount;       /* 0x204115C8 */
extern const float ca_vintage[];            /* 0x4692D0 */
extern uint32_t xs_rng;
extern uint8_t co_sub;                      /* cobalt_glue.c */
extern void co_sub_sync(int voice);
extern void ar_sub_sync(int voice);
extern volatile uint8_t ca_voices[];        /* 0x20413508: 4 x 0x18. +0 note (0xFF free), +0x11 1 = note off received */
extern volatile uint8_t ca_amp_eg[];        /* 0x2042F930: the amp envelopes, 4 x 0x54. +0x1C state */
extern void ca_release(int voice);          /* 0x41EBC4 */
extern float ca_xphase[N_VOICES];           /* 0x20406704: the XCore 4 / 5 sine phase, 0-1 (zeroed by 0x410F88) */
extern const float ca_xinc[N_VOICES];       /* 0x2040003C: its increment per control sample */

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
    float lp;                               /* XCore 2's filter on the second pair */
    uint16_t w;                             /* history: next write index */
    uint8_t k, cnt;                         /* history: samples per entry, pending samples */
    uint8_t mode, fresh;
};

static struct om om[2 * N_VOICES];          /* [voice]: the first pair, [voice + N_VOICES]: Spread's second */
static float tmp[BLOCK + 1];                /* osc 2's block as rendered */
static float *block_buf;                    /* the block function's output buffer: osc 1 per voice */
static float pitch_ratio;                   /* applied by om_pitch to the next osc 2 pitch setup */
static struct om *pitch_om;                 /* whose ratio that is */
static volatile uint32_t magic;

/* Spread */
static uint8_t sub_states[2][N_VOICES][STATE_SIZE] __attribute__((aligned(8)));
static float sub_o1[BLOCK], sub_o2[BLOCK];  /* the second pair: osc 1, and osc 2 after its mode */
static float contour1[CTRL_SAMPLES];        /* osc 1's contour of this block */
static uint32_t rng1[N_VOICES];             /* the noise generator before osc 1's render */
static uint8_t sub_index[N_VOICES];         /* the Spread index in force, as Argon's voice +0x12 */
static uint8_t sub_type[N_VOICES][2];       /* the types the second instances were last seeded for */
static uint8_t last_core[2];                /* the types the last block rendered */
static uint8_t sub_on, sub_mod;             /* second instances running; a slot routed to Spread */
static uint8_t sub_sounding[N_VOICES];      /* the amp envelope is open: the voice renders */
static uint8_t sub_live[N_VOICES];          /* it has a second instance */
static uint8_t sub_fade[N_VOICES];          /* it loses that in this block */
static uint8_t sub_enter[N_VOICES];         /* it waited for a fade, and fades in on its first block */
static uint32_t sub_age[N_VOICES], sub_clock;   /* the order the voices started in */
uint8_t *om_sub_state;                      /* read by the pitch stub: the state to render instead */
uint8_t om_combine;                         /* read by the combine's stub instead of XCore */
uint32_t om_skip;                           /* byte [voice], read by the stub at the head of osc 2's voice body:
                                               skip the body */
static float sub_ratio;                     /* applied by om_pitch to the next pitch setup */
static float osc1_pitch[N_VOICES];          /* osc 1's pitch of this block: Ratios mode follows it */

static inline float clampf(float x, float lo, float hi)
{
    return x < lo ? lo : x > hi ? hi : x;
}

static inline int16_t *hist(int voice)
{
    return voice >= N_VOICES ? om_hist_c[voice - N_VOICES] : voice < 2 ? om_hist_a[voice] : om_hist_b[voice - 2];
}

static inline uint8_t *state_of(int osc, int voice)
{
    return (uint8_t *)(STATE_BASE + (uint32_t)voice * STATE_SIZE + (uint32_t)osc * 0x520u);
}

static void copy_words(void *to, const void *from, uint32_t bytes)
{
    uint32_t *d = to;
    const uint32_t *s = from;
    for (bytes >>= 2; bytes; bytes--)
        *d++ = *s++;
}

static void clear_block(float *out)
{
    for (int n = 0; n < BLOCK; n++)
        out[n] = 0.0f;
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
    for (int i = 0; i < 2 * N_VOICES; i++) {
        struct om *v = &om[i];
        reset_mode(v);
        v->alpha = v->beta = v->mu = 0;
        v->k = 1;
        v->mode = 0;
        v->fresh = 0;
        v->ratio = 1.0f;
        v->lp = 0.0f;
        clear_hist(v, i);
    }
    block_buf = 0;
    pitch_ratio = 1.0f;
    pitch_om = om;
    sub_ratio = 1.0f;
    last_core[0] = (uint8_t)ca_core[0];
    last_core[1] = (uint8_t)ca_core[1];
    sub_on = sub_mod = 0;
    sub_clock = 0;
    for (int i = 0; i < N_VOICES; i++)
        sub_sounding[i] = sub_live[i] = sub_fade[i] = sub_enter[i] = 0;
    om_sub_state = 0;
    magic = MAGIC;
}

/* a voice's second instances carry on from the first, so they start in phase */
static void sub_seed(int i)
{
    copy_words(sub_states[0][i], state_of(0, i), STATE_SIZE);
    copy_words(sub_states[1][i], state_of(1, i), STATE_SIZE);
    co_sub_sync(i);
    ar_sub_sync(i);
    copy_words(&om[i + N_VOICES], &om[i], sizeof om[i]);
    om[i + N_VOICES].lp = ca_xcore_lp[i];
    copy_words(hist(i + N_VOICES), hist(i), HN * sizeof(int16_t));
    sub_type[i][0] = sub_type[i][1] = 0xFF;          /* the first instances may not be valid: see om_note */
}

static void sub_start(void)
{
    for (int i = 0; i < N_VOICES; i++) {
        sub_seed(i);
        sub_sounding[i] = sub_live[i] = sub_fade[i] = sub_enter[i] = 0;
    }
}

/* this block's voices: which render, and with Spread on which of those have a second instance. A voice starting
   takes up its second instance where it stopped, as a note-on doesn't reset a detuned one; one already sounding has
   to carry on from the first, as does any after a type change. Only a voice starting takes room from the others, so
   any fade has one to blame, and that one waits: with it silent for a block, the fade's pair takes its place and no
   block goes over MAX_INSTANCES. It counts as starting again in the next block, as sub_sounding says it hasn't yet */
/* the VCA opens anywhere in the block: a short envelope can open and close inside one, with both ends at its
   floor */
static int env_open(const float *e)
{
    for (int n = 0; n < CTRL_SAMPLES; n++)
        if (e[n] > SILENT)
            return 1;
    return 0;
}

/* returns how many voices have their envelope open */
static int sub_plan(void)
{
    int sounding = 0, live = 0;
    uint8_t rose[N_VOICES];
    for (int i = 0; i < N_VOICES; i++) {
        int on = env_open(ca_amp_env[i]);
        fs_open[i] = (uint8_t)on;                    /* the filter glue's, before any voice is kept waiting */
        rose[i] = (uint8_t)(on && !sub_sounding[i]);
        if (rose[i])
            sub_age[i] = ++sub_clock;
        sub_sounding[i] = (uint8_t)on;
        sub_fade[i] = 0;
        if (!on)
            sub_live[i] = sub_enter[i] = 0;
        sounding += on;
        live += sub_live[i];
    }
    if (!sub_on)                                     /* Spread 0: only which voices render */
        return sounding;
    int room = MAX_INSTANCES - sounding;
    for (; live > room; live--) {                    /* the oldest go, most likely in their release */
        int v = -1;
        for (int i = 0; i < N_VOICES; i++)
            if (sub_live[i] && (v < 0 || (int32_t)(sub_age[i] - sub_age[v]) < 0))
                v = i;
        sub_live[v] = 0;
        sub_fade[v] = 1;
        for (int i = 0; i < N_VOICES; i++)
            if (rose[i] && !sub_enter[i]) {          /* one that has already waited goes ahead */
                sub_sounding[i] = 0;
                sub_enter[i] = 1;
            }
    }
    for (; live < room; live++) {                    /* the newest come first */
        int v = -1;
        for (int i = 0; i < N_VOICES; i++)
            if (sub_sounding[i] && !sub_live[i] && !sub_fade[i] && !sub_enter[i] &&
                (v < 0 || (int32_t)(sub_age[i] - sub_age[v]) > 0))
                v = i;
        if (v < 0)
            break;
        if (!rose[v] || sub_type[v][0] != (uint8_t)ca_core[0] || sub_type[v][1] != (uint8_t)ca_core[1])
            sub_seed(v);
        sub_live[v] = 1;
    }
    return sounding;
}

/* An Argon type's 32-bit phase is a huge float to a Carbon Core, which then reads far outside its tables, and only
   a note-on would clear it, if Free Run is off. Going through a Cobalt type doesn't help a voice that isn't rendering
   then, so any way out of the Argon types clears it, in both instances of every voice */
static void leave_argon(void)
{
    for (int osc = 0; osc < 2; osc++) {
        int t = ca_core[osc];
        if (t < FIRST_ARGON && last_core[osc] >= FIRST_ARGON)
            for (int i = 0; i < N_VOICES; i++) {
                *(uint32_t *)state_of(osc, i) = 0;
                *(uint32_t *)sub_states[osc][i] = 0;
            }
        last_core[osc] = (uint8_t)t;
    }
}

/* Stock drops a note off that reaches a voice during its steal fade (envelope state 1, the block after a
 * note on that found the voice still sounding): release 0x41EBC4 does nothing in that state, and the fade
 * then runs into the attack, so the note plays on with no key held. A note on and its note off inside one
 * block do that (see NOTES.md, "Multi": a part has 4 voices, so short notes land on ringing ones). The note
 * handler still marks the voice as released (+0x11), and a note on clears that, so a voice that is marked
 * and is in attack, decay or sustain lost its note off: release it now. */
static void late_release(void)
{
    for (int v = 0; v < N_VOICES; v++) {
        volatile uint8_t *e = ca_voices + v * 0x18;
        uint8_t state = ca_amp_eg[v * 0x54 + 0x1C];
        if (e[0x11] == 1 && e[0] != 0xFF && state >= 2 && state <= 4)
            ca_release(v);
    }
}

void om_block(float *buf)
{
    if (magic != MAGIC)
        init();
    late_release();
    leave_argon();
    block_buf = buf;
    sub_mod = 0;                            /* no flag for this destination, and route[] goes stale */
    for (int n = 0; n < 8; n++)
        if (ca_patch[0x68 + 3 * n] != 0x7F && ca_patch[0x69 + 3 * n] == DEST_SPREAD)
            sub_mod = 1;
    int on = ar_spread || sub_mod;
    if (on && !sub_on)
        sub_start();
    sub_on = (uint8_t)on;
    /* a silent voice's osc 2 body would only combine zeros, unless XCore 2's filter still holds a tail. The combine
       runs what om_render2 sets om_combine to for a silent voice. With every envelope open, which is the block
       closest to the deadline, nothing is looked at: a voice kept waiting then runs its body, as it always did */
    uint32_t skip = 0;
    if (sub_plan() < N_VOICES) {
        int xc2 = (ca_patch[0x65] & 0x0F) == 2;
        for (int i = 0; i < N_VOICES; i++)
            if (!sub_sounding[i] && (!xc2 || fs_small(&ca_xcore_lp[i], 1)))
                skip |= 1u << 8 * i;
    }
    om_skip = skip;
    om_orig_block(buf);
}

/* What the skipped body of a silent voice would have changed, as the block function computes it: the sine phase
   (XCore 5's per control sample before osc 2 renders, XCore 4's at half the increment per sample in the combine),
   and XCore 2's filter, at rest, to 0. The combine's mode is om_render2's for a silent voice. */
#pragma clang fp contract(off)
static float sine_phase(float p, float inc, int n)
{
    for (int i = 0; i < n; i++) {
        p = inc + p;
        p = p - (float)(int32_t)p;
    }
    return p;
}
#pragma clang fp contract(on)

void om_skip_voice(int voice)
{
    voice &= 3;
    int mode = ca_patch[0x65] & 0x0F;
    if (ca_patch[0x65] == 5)                /* the block function's own test (0x41F076) */
        ca_xphase[voice] = sine_phase(ca_xphase[voice], ca_xinc[voice], CTRL_SAMPLES);
    if (mode == 4)
        ca_xphase[voice] = sine_phase(ca_xphase[voice], ca_xinc[voice] * 0.5f, BLOCK);
    else if (mode == 2)
        ca_xcore_lp[voice] = 0.0f;
    om_combine = (uint8_t)mode;
}

static float spread_ratio(int voice, int s);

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
    /* Argon: interval values start both subs at 0, detune values sub 1 anywhere (a pseudo-random phase).
       Here a detuned second instance just runs on: it has drifted from the first since the last note. It can't
       after a type change though: engines read each other's state words differently (an Argon bank's uint32
       phase is a huge float to a Carbon Core), and only a note-on clears that. So then it starts from the
       first instance as well */
    int i = voice & 3;
    sub_age[i] = ++sub_clock;
    if (sub_on)
        spread_ratio(i, ar_spread);         /* sub_index: a voice without a second instance doesn't keep it up */
    if (sub_on && (sub_index[i] == 0 || sub_index[i] >= FIRST_INTERVAL ||
                   sub_type[i][0] != (uint8_t)ca_core[0] || sub_type[i][1] != (uint8_t)ca_core[1])) {
        struct om *s = &om[i + N_VOICES];
        sub_type[i][0] = (uint8_t)ca_core[0];
        sub_type[i][1] = (uint8_t)ca_core[1];
        copy_words(sub_states[0][i], state_of(0, i), STATE_SIZE);
        copy_words(sub_states[1][i], state_of(1, i), STATE_SIZE);
        s->alpha = s->beta = s->mu = 0;
        s->fresh = 1;
        reset_mode(s);
        clear_hist(s, i + N_VOICES);
    }
}

/* Hard / Wind Sync's factor on a pitch of pre, kept under the cap */
static float sync_ratio(float pre)
{
    float r = pitch_ratio;
    if (pre * r > MAX_SLAVE)
        r = pre > MAX_SLAVE ? 1.0f : MAX_SLAVE / pre;
    pitch_om->ratio = r;
    return r;
}

float om_pitch(float f, int osc, const uint8_t *state)
{
    if (magic != MAGIC)
        init();
    f *= sub_ratio;
    if (osc != 1 || pitch_ratio == 1.0f || ar_tune_mode)
        return f;
    return f * sync_ratio(f * *(const float *)(state + OFF_TUNE) * *(const float *)(state + OFF_FINE));
}

/* Called by a stub with the pitch the setup has arrived at, before its cap. In Ratios mode osc 2 throws that away
   and follows osc 1, as Argon's voice function does (0x440BA8): osc 1's pitch x ratio[Tune] x Vintage x Fine, so
   osc 2's own Tune, pitch modulation and drift drop out. Osc 1's Vintage counts twice there, and so it does here.
   Argon's subs share a voice's drift, so a second instance is the first's pitch times Spread's ratio. */
float om_final(float f, int osc, const uint8_t *state)
{
    int voice = state[OFF_VOICE] & 3;
    if (osc != 1) {
        if (!om_sub_state)
            osc1_pitch[voice] = f;
        return f;
    }
    if (!ar_tune_mode)
        return f;
    float vintage = 1.0f;
    if (ca_vintage_on[0])
        vintage = (ca_vintage[(voice + ca_vintage_row * 4) & 0xFF] - 1.0f) * ca_vintage_amount + 1.0f;
    f = osc1_pitch[voice] * sub_ratio * ar_tune_ratio[ca_patch[OFF_TUNE2] & 0x7F] * vintage
        * *(const float *)(state + OFF_FINE);
    return pitch_ratio == 1.0f ? f : f * sync_ratio(f);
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

/* Carbon's XCore 0-3 on one pair (0x41F49A, 0x41F7C0, 0x41F832, 0x41F8EA), on osc 2's samples in place */
static void xcore(float *restrict o2, const float *restrict o1, const float *restrict x, int mode, float *lp)
{
    float st = *lp;
    for (int n = 0; n < BLOCK; n++) {
        float a = o1[n], b = o2[n], m = x[n >> 1];
        switch (mode) {
        case 0:
            o2[n] = b + m * (a * b - b);
            break;
        case 1: {
            float c = a + 2.0f * (1.0f - m) * (1.0f - m);
            o2[n] = b <= c ? b : c;
            break;
        }
        case 2: {
            float p = clampf((a + 1.0f) * 0.5f, 0.0f, 1.0f) * m * 1022.0f;
            int i = (int)p;
            float c = ca_xcore_lpf[i] + (p - (float)i) * (ca_xcore_lpf[i + 1] - ca_xcore_lpf[i]);
            float d = c * (b - st);
            st += d;
            o2[n] = st;
            st += d;
            break;
        }
        default:
            o2[n] = b + clampf((a + 1.0f) * 0.5f, 0.0f, 1.0f) * m * (b * b - b);
            break;
        }
    }
    *lp = st;
}

/* one pair's XCore 6-11 and phase tracking, with osc 2's samples in tmp when `known`; st: the pair's osc 2
   state, st1 its osc 1 state, b its osc 1 samples */
static void pair(struct om *v, int16_t *h, float *out, const float *b, const float *x, int mode, int known,
                 const uint8_t *st, const uint8_t *st1)
{
    float fe = *(const float *)(st + 0x10);
    uint32_t inc = phase_inc(fe);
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
    struct reader r;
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

/* the second instances' pitch ratio for this voice: t0[Spread], or with Argon's modulation (0x4402F8). Below
   64 it stays in 0-63 and interpolates, with Argon's 6-bit fraction of the 8-bit one; from 64 it stays in
   64-127 in steps, and there LFO B counts double */
static float spread_ratio(int voice, int s)
{
    int route = ca_route[DEST_SPREAD];
    if (!sub_mod || route < 0 || route >= 8) {
        sub_index[voice] = (uint8_t)s;
        return co_ratio[s];
    }
    int slot = route * N_VOICES + voice;
    float ctrl = ca_mod_ctrl[slot];
    float depth = clampf((float)s * (1.0f / 128.0f) + ctrl, -1.0f, 1.0f);
    if (ca_unipolar[DEST_SPREAD] == 0)
        depth = 1.0f - depth;
    float lfo_a = ca_mod_a[slot * CTRL_SAMPLES], lfo_b = depth * ca_mod_b[slot * CTRL_SAMPLES];
    if (s >= FIRST_INTERVAL)
        lfo_b *= 2.0f;
    int v = (s << 8) + ((int)(clampf(ctrl + lfo_a + lfo_b, -1.0f, 32767.0f / 32768.0f) * 32768.0f) >> 1);
    if (s >= FIRST_INTERVAL) {
        v = v < 0x4000 ? 0x4000 : v > 0x7FFF ? 0x7FFF : v;
        sub_index[voice] = (uint8_t)(v >> 8);
        return co_ratio[v >> 8];
    }
    v = v < 0 ? 0 : v > 0x3FFF ? 0x3FFF : v;
    int i = v >> 8, fr = v & 0x3F;
    sub_index[voice] = (uint8_t)i;
    if (i == FIRST_INTERVAL - 1)
        return co_ratio[i];
    return (co_ratio[i] * (float)(63 - fr) + co_ratio[i + 1] * (float)fr) * (1.0f / 63.0f);
}

/* a second instance into dst, at the note's pitch times ratio */
static void render_sub(float *dst, int osc, int voice, const float *contour, float ratio)
{
    uint8_t *st = sub_states[osc][voice];
    const uint8_t *first = state_of(osc, voice);
    *(uint32_t *)(st + OFF_TUNE) = *(const uint32_t *)(first + OFF_TUNE);
    *(uint32_t *)(st + OFF_FINE) = *(const uint32_t *)(first + OFF_FINE);
    om_sub_state = st;
    sub_ratio = ratio;
    co_sub = 1;
    ca_dispatch(dst, osc, voice, contour);
    co_sub = 0;
    sub_ratio = 1.0f;
    om_sub_state = 0;
}

/* returns 1 when it has written the voice's buffer itself, and the block function's copy is skipped */
int om_render1(float *out, int osc, int voice, const float *contour)
{
    if (magic != MAGIC)
        init();
    if (sub_on) {
        if (voice == 0)
            copy_words(contour1, contour, sizeof contour1);
        rng1[voice & 3] = xs_rng;
    }
    if (!sub_sounding[voice & 3]) {
        if (block_buf) {
            clear_block(block_buf + (voice & 3) * BLOCK);
            return 1;
        }
        clear_block(out);
        return 0;
    }
    if (block_buf) {                        /* straight into the voice's buffer: the copy only moved it there */
        ca_dispatch(block_buf + (voice & 3) * BLOCK, osc, voice, contour);
        return 1;
    }
    ca_dispatch(out, osc, voice, contour);
    return 0;
}

void om_render2(float *out, int osc, int voice, const float *contour)
{
    if (magic != MAGIC)
        init();
    voice &= 3;
    struct om *v = &om[voice];
    int mode = ca_patch[0x65] & 0x0F;
    if (!sub_sounding[voice]) {             /* the VCA is shut: nothing here can be heard */
        clear_block(out);
        om_combine = (uint8_t)mode;
        return;
    }
    const float *x = ca_xmod_mod_on ? ca_xmod_mod : ca_xmod;
    float slave = mode == HARD_SYNC || mode == WIND_SYNC ? 1.0f + 5.0f * clampf(x[0], 0.0f, 1.0f) : 1.0f;
    int known = mode >= FIRST_MODE && mode <= LAST_MODE && block_buf;
    int spread = sub_on && block_buf && (sub_live[voice] || sub_fade[voice]);
    uint32_t rng2 = xs_rng;

    pitch_ratio = slave;
    pitch_om = v;
    v->ratio = 1.0f;
    ca_dispatch(known ? tmp : out, osc, voice, contour);
    pitch_ratio = 1.0f;

    const float *a1 = block_buf + voice * BLOCK;     /* osc 1 */
    pair(v, hist(voice), out, a1, x, mode, known, state_of(1, voice), state_of(0, voice));
    om_combine = (uint8_t)mode;
    if (sub_on && sub_enter[voice] && block_buf) {   /* the envelope has had a block's start: don't step up to it */
        sub_enter[voice] = 0;
        float *e1 = block_buf + voice * BLOCK;
        for (int n = 0; n < ENTER_RAMP; n++) {
            float g = (1.0f / (float)ENTER_RAMP) * (float)n;
            out[n] *= g;
            e1[n] *= g;
        }
    }
    if (!spread)
        return;

    /* the second pair. Argon's noise part is the same in both subs, so they replay the same random numbers */
    struct om *w = &om[voice + N_VOICES];
    float ratio = spread_ratio(voice, ar_spread);
    uint32_t rng = xs_rng;
    float *o2 = known ? tmp : sub_o2;
    const uint8_t *st2 = sub_states[1][voice], *st1 = sub_states[0][voice];
    if (ca_core[1] == CLOCKED_NOISE) {      /* no second instance: the first stands in, pitch included */
        st2 = state_of(1, voice);
        w->ratio = v->ratio;
        if (!known)
            copy_words(sub_o2, out, sizeof sub_o2);
    } else {
        xs_rng = rng2;
        pitch_ratio = slave;
        pitch_om = w;
        w->ratio = 1.0f;
        render_sub(o2, 1, voice, contour, ratio);
        pitch_ratio = 1.0f;
    }
    if (ca_core[0] == CLOCKED_NOISE) {
        st1 = state_of(0, voice);
        copy_words(sub_o1, a1, sizeof sub_o1);
    } else {
        xs_rng = rng1[voice];
        render_sub(sub_o1, 0, voice, contour1, ratio);
    }
    xs_rng = rng;
    pair(w, hist(voice + N_VOICES), sub_o2, sub_o1, x, mode, known, st2, st1);

    if (mode < 4) {
        xcore(out, a1, x, mode, &ca_xcore_lp[voice]);
        xcore(sub_o2, sub_o1, x, mode, &w->lp);
        om_combine = PLAIN_SUM;
    }
    float *m1 = block_buf + voice * BLOCK;
    if (sub_fade[voice]) {                  /* from the mean to the first pair alone */
        for (int n = 0; n < BLOCK; n++) {
            float g = 0.5f - (0.5f / (float)BLOCK) * (float)n;
            out[n] += g * (sub_o2[n] - out[n]);
            m1[n] += g * (sub_o1[n] - m1[n]);
        }
        return;
    }
    for (int n = 0; n < BLOCK; n++) {
        out[n] = 0.5f * (out[n] + sub_o2[n]);
        m1[n] = 0.5f * (m1[n] + sub_o1[n]);
    }
}
