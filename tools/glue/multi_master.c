/*
 * Carbon8 master glue for the 2-part multi mode that replaces the sequencer (see NOTES.md, "Multi").
 *
 * The master owns 8 voices. Voice v plays on slave channel [0,4,1,5,2,6,3,7][v], so even voices sound
 * on slave 1 and odd voices on slave 2. Each slave keeps one patch for its 4 voices. A multi puts
 * patch A on slave 1 and patch B on slave 2 and routes notes to the even (A) or odd (B) voices:
 *   Stack       every note plays on both parts
 *   Note split  notes below the split note play A, the rest B
 *   Velo split  velocities below the split velocity play A, the rest B
 *   Alternating notes go to A and B in turn
 *
 * A multi is stored in the flash slot of the sequence with the same number (0x49C000 + n * 0x1000,
 * the first 12 bytes of the slot), written by the stock "save sequence" code through the image
 * builder hook below. Loading a slot without the magic (a stock sequence or an empty slot) does
 * nothing; the master only resends the current fields, so the panel's Load Seq isn't left blocked.
 *
 * "Multi" turns the multi on and off; the other fields can be set while it is off and take effect
 * when it is turned on. Loading a multi turns it on, loading any patch turns it off. Turning it off
 * keeps the part being edited (with its own FX) as the current patch, on both slaves. Turning it on
 * or off leaves the arpeggiator's status as it was.
 *
 * While a multi is active, the edit buffer holds the part chosen by "Part" (A or B). Edits to patch
 * parameters reach only that part's slave (multi_cc_send); master-level settings such as Voice Width
 * follow the edit buffer, so they come from the part being edited. The FX and the arpeggiator's
 * settings don't (below).
 *
 * The FX run on the master, on the mix of both slaves, and are computed from the edit buffer's FX
 * bytes (FX Clock Sync +0x29, FX Mode and the three FX +0x3A-+0x4F). So is Patch Gain (+0x39), the
 * master's gain on that mix (the slaves ignore it), and it is handled as one of the FX bytes. "FX"
 * picks the part whose FX are heard: the edit buffer's FX bytes always hold that part's FX,
 * whichever part is being edited, so the panel's FX menu shows and edits the FX that are heard. Each
 * part's own FX bytes stay in its part_buf; capture() copies the edit buffer's FX there before they
 * are replaced, and multi_pack puts the edited part's own FX back when the patch is saved.
 *
 * Each part keeps its patch's Voice Mode, within its slave's 4 voices. The master's own mode stays Poly
 * while a multi is on, so the stock code that walks the voice table (release all, sustain, pressure)
 * keeps working; the glue keeps that table true for every mode.
 *   Poly        the stock path, on the part's voices
 *   Mono        one voice, with a stack of held notes as in stock Mono
 *   Unison 2/4  the same stack, on 2 or 4 voices; Unison 8 plays as Unison 4, all the slave has
 *   Stack 2/4   each note takes 2 or 4 voices, so 2 notes or 1 note at a time
 * Glide and Legato need nothing more: each slave has its own patch's Glide and Voice Mode, and glides
 * or skips the envelope itself when a note arrives on a held voice. The master's part is to send a
 * note off first when Glide is off, which is what makes Mono and Unison retrigger then.
 *
 * The arpeggiator's settings (Status, Octave, Direction, Division, Swing, Gate) are handled the same
 * way: the edit buffer's arp bytes always hold those of the arp part, Arp Part's part (A for Both),
 * whichever part is being edited, so switching Part leaves the arpeggiator alone and its menu edits
 * the arp part. capture() keeps them in that part's part_buf and multi_pack puts the edited part's own
 * back. Changing Arp Part, or the arp part's patch, loads that part's settings, Status included.
 *
 * Switching Part, or changing a part's patch, must not cut the sound. Stock patch apply releases
 * every voice and resets the FX, so those changes use soft_apply instead: it runs the setters only
 * for the patch bytes that differ and leaves the FX and arp bytes alone, so Part switches don't touch the
 * arpeggiator. Loading a multi still uses patch apply.
 *
 * "Arp" picks what the arpeggiator plays: Both (the stock behaviour: its notes are routed like keys), A or
 * B. With A or B only the keys that the mode routes to that part reach the arpeggiator, and its notes play
 * on that part alone; the keys of the other part play it directly, arpeggiator on or not. The stock key
 * handler gives every key to the arpeggiator (multi_arp_add) and plays none itself while Arp Status is on,
 * so the glue plays the other part's keys from there and keeps them out of the arpeggiator's list. Chord
 * Latch holds keys with the sustain flag: the other part's keys are released at key up all the same, and
 * only the arpeggiator's keys start a new latched chord.
 *
 * Spread (Iron's, patch +0x63) has room on a slave for the newest of 3 voices sounding and none of 4, so while a
 * patch has it on, notes keep to 6 voices: voices 0-5 without a multi (Poly, Stack 2), 3 of a Poly part's 4 in one.
 *
 * Hooks (all installed by iron.py; ma_orig_* are trampolines to the stock functions):
 *   multi_note_on      0x4367BC note on (note, velocity, source, voice or 0xFF, x)
 *   multi_note_off     0x42B480 note off (same arguments)
 *   multi_voice_mode   0x42C654 voice mode setter: sets the edited part's mode while a multi is active,
 *                      and the master stays in Poly
 *   multi_cc_send      0x42AF48 parameter send to slave / panel links
 *   multi_cc_in        0x44027C parameter received from the panel (IDs 0xD0-0xD9, 0xAB Load Seq)
 *   multi_apply        0x440980 patch apply: turns the multi off unless the multi itself is loading
 *   multi_load_cmd     replaces the Load Seq calls (CC 0xAB and the panel's "#" message)
 *   multi_noop         replaces the boot and linked-sequence loads
 *   multi_boot         replaces the boot sequence load: clears the sequencer instead
 *   multi_build        replaces the sequence image builder used by "save sequence"
 *   multi_save         wraps the save call so slot 99 (overlapping the settings page) is refused
 *   multi_init_cmd     replaces the "Init Seq" call
 *   multi_pack         replaces the edit buffer pack in "save patch"
 *   multi_arp_add      0x4381A8 a key goes down: add it to the arpeggiator's notes (note, velocity, x)
 *   multi_arp_remove   0x436700 a key goes up: remove it from the arpeggiator's notes
 *   multi_arp_unsustain  replaces 0x437794, which removes a sustained key at pedal up
 *   multi_sustain_add  replaces the key handler's call of 0x4378BC: key up with the sustain flag set
 *   multi_relatch      replaces the key handler's calls of the sustain setter 0x437890, which drop the
 *                      latched chord when a key goes down with no other key held
 *   multi_init         runs once at reset, before main()
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;

/* parameter IDs on the panel <-> master link (unused by the stock firmware) */
#define ID_PART       0xD0
#define ID_A_HI       0xD1
#define ID_A_LO       0xD2
#define ID_B_HI       0xD3
#define ID_B_LO       0xD4
#define ID_MODE       0xD5
#define ID_SPLIT_NOTE 0xD6
#define ID_SPLIT_VELO 0xD7
#define ID_FX         0xD8
#define ID_ON         0xD9
#define ID_ARP        0xDC          /* 0xDA / 0xDB are the oscillator types' bit 7 */
#define ID_LOAD_SEQ   0xAB
#define ID_ARP_STATUS 0x3A
#define OFF_ARP_STATUS 0x2C          /* its patch byte */
#define OFF_SPREAD   0x63           /* Spread, 0-127 */
#define DEST_SPREAD  60             /* Iron's mod destination for Spread */
#define SPREAD_VOICES 6             /* voices below this take notes while Spread is on: 3 a slave */

enum { MODE_STACK, MODE_NOTE_SPLIT, MODE_VELO_SPLIT, MODE_ALTERNATE, N_MODES };

#define MAGIC        0x31544C4Du    /* "MLT1" */
#define N_PATCHES    500
#define N_SLOTS      99             /* 0-98: slot 99 would overlap the settings page */
#define SLOT_SIZE    0x1000
#define VOICE_SIZE   0x18
#define N_VOICES     8
#define POLY_MODE    0x10           /* Voice Mode value for Poly */
#define GLIDE_OFF    0x3F           /* Glide value for Off: below it Legato n, above it Auto n */
#define N_HELD       32             /* held notes per part, as in stock's stack */
#define NO_VOICE     0x10           /* to stock note off: release nothing, only pass the note to MIDI out */
#define FLAG_SLAVE1  1
#define FLAG_SLAVE2  2
#define FLAG_PANEL   4
#define SRC_KEY      1              /* note sources: a key, from the panel or MIDI in */
#define SRC_ARP      2              /* the arpeggiator; stock passes this and the next on to MIDI out, */
#define SRC_SEQ      3              /* each on its own settings */
#define SYST_VAL     (*(volatile u32 *)0xE000E018)

/* Voice Mode value / 16, as the stock setter reads it */
enum { VM_MONO, VM_POLY, VM_UNISON2, VM_UNISON4, VM_UNISON8, VM_STACK2, VM_STACK4 };

/* ---- stock functions (trampolines for hooked ones) ---- */
extern void ma_orig_note_on(int note, int vel, int src, int voice, int x);
extern void ma_orig_note_off(int note, int vel, int src, int voice, int x);
extern void ma_orig_voice_mode(int value);
extern void ma_orig_cc_send(int ch, int id, int val, int flags);
extern void ma_orig_cc_in(int port, const u8 *msg);
extern int  ma_orig_apply(const u8 *patch);
extern void ma_convert(u8 *patch);          /* am_convert (argon_master.c): a stock record into Iron's layout */
extern void ma_seq_save(int n, int build);                     /* 0x43E874 */
extern void ma_seq_init(void);                                 /* 0x43BCF8 */
extern void ma_send_patch(const u8 *patch, int bank, int slot, int flags);   /* 0x42F8D4 */
extern void ma_pack_edit(u8 *out);                             /* 0x42F878 */
extern void ma_setter(int id, int val, int direct);            /* 0x43014C */
extern void ma_fx_reset(void);                                 /* 0x426B24: all three FX off */
extern void ma_mod_reset(void);                                /* 0x43BFFC: clear the 8 mod slots */
extern int  ma_mod_add(int src, int dest, int depth, int x, int y);   /* 0x42DDC4 */
extern void ma_eeprom_read(u32 addr, void *buf, u32 len);      /* 0x412FA4 */
extern int  ma_name_msg(int bank, int slot, u8 *out, const u8 *name, int is_patch);   /* 0x42A9A4 */
extern void ma_sysex_send(const u8 *msg, int len, int flags);  /* 0x42D940 */
extern void ma_note_send(int on, int ch, int note, int vel, int flags);   /* 0x42AC84 */
extern void ma_mpe_on(int x, int voice);                       /* 0x42B20C: voice takes the note's MPE channel */
extern void ma_mpe_off(int x, int voice, int note);            /* 0x426A4C */
extern void ma_orig_arp_add(int note, int vel, int x);
extern void ma_orig_arp_remove(int note, int flag);
extern void ma_arp_unsustain(int note);                        /* 0x437794 */
extern void ma_sustain_add(int note, int src);                 /* 0x4378BC */
extern void ma_sustain_set(int value);                         /* 0x437890: pedal, down above 0x3F */
extern void ma_arp_note(int on, int note, int vel, int x, int flag);   /* 0x436288: the arpeggiator plays or ends a note */

/* ---- stock RAM and flash ---- */
extern volatile u8 ma_eeprom_busy;          /* set while the interrupt-driven EEPROM queue runs */
extern volatile u8 ma_voices[];             /* 16 x 0x18: +0 note, +8 u64 start time, +0x10 0xFF = free */
extern volatile u8 ma_voice_mode;           /* 0 Mono, 1 Poly, 2-4 Unison, 5-6 Stack */
extern volatile u8 ma_stack;                /* 0x20403385: voices per note, the allocation's step */
extern volatile u8 ma_poly;                 /* 0x2040337C: voices the allocation walks (8; 16 with polychain) */
extern volatile u8 ma_sustain;              /* 0x20420689: pedal down */
extern volatile u8 ma_latch;                /* 0x20420688: the sustain flag is Chord Latch's, not a pedal's */
extern volatile u8 ma_keys_down;            /* 0x204170C8: keys held, as the key handler counts them */
extern volatile u8 ma_arp_notes[8];         /* 0x20400208: the notes the arpeggiator has sounding, 0xFF = none */
extern volatile u8 ma_mpe;                  /* 0x204168AA: MPE on */
extern volatile u8 ma_lfo[];                /* 0x204460F8: the master's LFO state */
extern volatile u32 ma_ms[2];               /* 0x2040A368: u64 milliseconds */
extern volatile u32 ma_ticks_us;            /* 0x2040E61C: SysTick counts per microsecond */
extern volatile u8 ma_midi_mode, ma_midi_local, ma_midi_ch;   /* 0x204049BC, 0x2040E628, 0x2043CF0C */
extern volatile u8 ma_cur_bank, ma_cur_slot, ma_cur_seq;
extern volatile u8 ma_cur_name[16];
extern volatile u8 ma_edit[128];            /* 0x2043B9E4: edit buffer, patch layout */
extern const u8 ma_offset_ids[0x68];        /* 0x452EE8: parameter ID of each patch byte (0 = none) */
extern const u8 ma_apply_mask[256];         /* 0x4531E8: IDs patch apply sets while ma_apply_masked */
extern volatile u8 ma_apply_masked;         /* 0x20417C60 */
extern const u8 ma_seq_flash[];             /* 0x49C000 */
extern const u8 ma_patch_ids[32];           /* bitmap of IDs that edit the patch (built by the tool) */

struct multi {
    u32 magic;
    u16 a, b;                               /* patch numbers 0-499 */
    u8 mode, split_note, split_velo;
    u8 fx;                                  /* part whose FX are heard (0 in multis saved before FX) */
    u8 arp;                                 /* ARP_*: the arpeggiator's part (0xFF in multis saved before it) */
};

enum { ARP_BOTH, ARP_A, ARP_B };

/* the patch's FX bytes (with Patch Gain, +0x39) in the order patch apply sets them, and their
 * parameter IDs */
#define N_FX 24
#define MOD_SLOTS 0x68                      /* 8 mod slots of 3 bytes: source, destination, depth */
static const u8 fx_off[N_FX] = { 0x29, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43,
                                 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F };
static const u8 fx_id[N_FX] = { 0x37, 0x77, 0x29, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88,
                                0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0x8E, 0x8F, 0x90, 0x91, 0x92, 0x93, 0x94 };

/* the arpeggiator's patch bytes (Status, Octave, Direction, Division, Swing, Gate) and their IDs; the arp
 * engine 0x437E6C stores each in the edit buffer */
#define N_ARP 6
static const u8 arp_off[N_ARP] = { OFF_ARP_STATUS, 0x2D, 0x2E, 0x2F, 0x30, 0x5C };
static const u8 arp_id[N_ARP] = { ID_ARP_STATUS, 0x3B, 0x3C, 0x3D, 0x4E, 0x35 };

static struct multi cur;
static u8 active, focus, alt_next, loading, a_hi, a_lo, b_hi, b_lo;
static int keep_arp;                /* Arp Status for the next full load_part, or -1 for the patch's */
static u16 part_patch[2];
static u8 part_buf[2][128];
static u8 part_name[2][16];
static u8 part_vm[2];               /* VM_*: the patches' Voice Mode, the edited part's as edited */

/* notes held on a Mono or Unison part, the sounding one last */
struct held {
    u8 note, vel, src, x;
};
static struct held held[2][N_HELD];
static u8 n_held[2];

/* keys, while the arpeggiator has one part (cur.arp) */
#define K_DIRECT 1                  /* sounds on the other part, played by the glue */
#define K_BYPASS 2                  /* not among the arpeggiator's notes */
#define K_ARP    4                  /* down, and among the arpeggiator's notes */
static u8 key[128];
static u8 key_note, key_parts;      /* the last routed note on and its parts */
static u8 no_relatch;               /* the key that just went down isn't the arpeggiator's */

static const u8 vm_voices[] = { 1, 1, 2, 4, 4, 2, 4 };   /* voices per note, of the 4 on a part's slave */

static void copy(void *dst, const void *src, u32 n)
{
    u8 *d = dst;
    const u8 *s = src;
    while (n--)
        *d++ = *s++;
}

static void set_defaults(void)
{
    cur.magic = MAGIC;
    cur.a = 0;
    cur.b = 1;
    cur.mode = MODE_STACK;
    cur.split_note = 60;
    cur.split_velo = 64;
    cur.fx = 0;
    cur.arp = ARP_BOTH;
}

static int valid(const struct multi *m)
{
    return m->magic == MAGIC && m->a < N_PATCHES && m->b < N_PATCHES && m->mode < N_MODES &&
           m->split_note < 128 && m->split_velo < 128 && m->fx < 2;
}

void multi_init(void)
{
    u8 *p = (u8 *)&cur;
    for (u32 i = 0; i < sizeof cur; i++)
        p[i] = 0;
    active = focus = alt_next = loading = 0;
    keep_arp = -1;
    set_defaults();
    a_hi = 0; a_lo = 0; b_hi = 0; b_lo = 1;
    part_vm[0] = part_vm[1] = VM_POLY;
    n_held[0] = n_held[1] = 0;
    for (int i = 0; i < 128; i++)
        key[i] = 0;
    key_note = 0xFF;
    key_parts = 3;
    no_relatch = 0;
}

/* ---- note routing ---- */

static int older(volatile u8 *v, u32 hi, u32 lo)
{
    u32 vlo = *(volatile u32 *)(v + 8), vhi = *(volatile u32 *)(v + 12);
    return vhi < hi || (vhi == hi && vlo < lo);
}

/* slave voice k of part p is master voice 2k + p (see the channel table at the top) */
#define VOICE(v) (ma_voices + (v) * VOICE_SIZE)

/* Spread is on in a patch: its value, or a mod slot routed to it, as the slave's om_block decides */
static int spread_on(const volatile u8 *patch)
{
    if (patch[OFF_SPREAD] & 0x7F)
        return 1;
    for (int n = 0; n < 8; n++)
        if ((patch[MOD_SLOTS + 3 * n] & 0x7F) != 0x7F && (patch[MOD_SLOTS + 3 * n + 1] & 0x7F) == DEST_SPREAD)
            return 1;
    return 0;
}

/* the stock policy: the oldest free voice of first, first + step, ... below end, else the oldest of them */
static int pick_from(int first, int step, int end)
{
    int any = first, free = -1;
    u32 any_hi = ~0u, any_lo = ~0u, free_hi = ~0u, free_lo = ~0u;
    for (int v = first; v < end; v += step) {
        volatile u8 *e = VOICE(v);
        u32 lo = *(volatile u32 *)(e + 8), hi = *(volatile u32 *)(e + 12);
        if (older(e, any_hi, any_lo)) {
            any = v;
            any_hi = hi;
            any_lo = lo;
        }
        if (e[0x10] == 0xFF && older(e, free_hi, free_lo)) {
            free = v;
            free_hi = hi;
            free_lo = lo;
        }
    }
    return free >= 0 ? free : any;
}

/* a part's patch: the edit buffer for the part being edited */
static const volatile u8 *part_rec(int p)
{
    return p == focus ? ma_edit : part_buf[p];
}

/* the stock policy within one part: a note of n voices starts on every nth voice of the part. A Poly part
 * with Spread on keeps to 3 of its 4 voices (SPREAD_VOICES), so its newest has a second instance */
static int pick_voice(int part, int n)
{
    int end = n == 1 && spread_on(part_rec(part)) ? SPREAD_VOICES : N_VOICES;
    return pick_from(part, 2 * n, end);
}

/* Without a multi, a note that stock would allocate (Poly, Stack 2) keeps to voices 0-5 while Spread is on,
 * 3 a slave: with 4 voices sounding a slave has no time for any second instance, with 3 it has for the newest.
 * Stack 4 (2 notes of 4) and polychain are left as stock. Returns the voice to give stock note on */
static int spread_voice(int voice)
{
    if (voice <= NO_VOICE || ma_poly != N_VOICES || ma_stack < 1 || ma_stack > 2 || !spread_on(ma_edit))
        return voice;
    if (ma_voice_mode != VM_POLY && ma_voice_mode != VM_STACK2)
        return voice;
    return pick_from(0, ma_stack, SPREAD_VOICES);
}

/* stock note off's search: the newest voice playing the note, or -1 */
static int newest(int first, int step, int note)
{
    int best = -1;
    u32 hi = 0, lo = 0;
    for (int v = first; v < N_VOICES; v += step) {
        volatile u8 *e = VOICE(v);
        if (e[0] == note && (best < 0 || !older(e, hi, lo))) {
            best = v;
            lo = *(volatile u32 *)(e + 8);
            hi = *(volatile u32 *)(e + 12);
        }
    }
    return best;
}

/* The slaves take channels 0xD (voices 0-1), 0xE (2-3) and 0xF (all four), which start a note on its
 * voices together, as stock Unison and Stack need. Only messages stock sends in the same voice mode:
 * Stack 4 is 0xD and 0xE as in stock, Unison 4 is 0xF as stock Unison 8. */
static void group_send(int on, int p, int k, int n, int note, int vel)
{
    int flag = p ? FLAG_SLAVE2 : FLAG_SLAVE1;
    if (n == 1)
        ma_note_send(on, p * 4 + k, note, vel, flag);
    else if (n == 4 && part_vm[p] < VM_STACK2)
        ma_note_send(on, 0xF, note, vel, flag);
    else
        for (int i = k; i < k + n; i += 2)
            ma_note_send(on, i < 2 ? 0xD : 0xE, note, vel, flag);
}

static void voices_on(int p, int k, int n, int note, int vel, int src, int x)
{
    u32 ms_lo = ma_ms[0], ms_hi = ma_ms[1];
    uint64_t t = ((uint64_t)ms_hi << 32 | ms_lo) * 1000 + (1000 - SYST_VAL / ma_ticks_us);
    if (ma_mpe)
        for (int i = k; i < k + n; i++)
            ma_mpe_on(x, 2 * i + p);
    group_send(1, p, k, n, note, vel);
    for (int i = k; i < k + n; i++) {
        int v = 2 * i + p;
        volatile u8 *e = VOICE(v);
        e[0] = note;
        e[1] = vel;
        *(volatile u32 *)(e + 8) = (u32)t;
        *(volatile u32 *)(e + 12) = (u32)(t >> 32);
        e[0x10] = v >> 2;
        e[0x11] = src;
    }
}

static void voices_off(int p, int k, int n, int note, int x)
{
    group_send(0, p, k, n, note, 0);
    for (int i = k; i < k + n; i++) {
        int v = 2 * i + p;
        volatile u8 *e = VOICE(v);
        e[0] = 0xFF;
        e[1] = 0;
        e[0x10] = 0xFF;
        e[0x11] = 6;
        if (ma_mpe)
            ma_mpe_off(x, v, note);
    }
}

/* the end of stock note on and off: does this source go to MIDI out? */
static int to_midi_out(int src)
{
    if (src == SRC_ARP)
        return (ma_midi_mode & 0xFD) == 1 && ma_midi_local;
    return src == SRC_SEQ && (u8)(ma_midi_mode - 2) < 2;
}

/* the master's LFO restarts on a new note, if it is in a mode that does */
static void lfo_retrigger(void)
{
    if (!(ma_lfo[0x194] & 0xFD) && ma_lfo[0x19E])
        ma_lfo[0x19D] = 1;
}

static int glide_off(int p)
{
    return ((p == focus ? ma_edit[0] : part_buf[p][0]) & 0x7F) == GLIDE_OFF;
}

static int find_held(int p, int note)
{
    for (int i = 0; i < n_held[p]; i++)
        if (held[p][i].note == note)
            return i;
    return -1;
}

static void drop_held(int p, int i)
{
    n_held[p]--;
    for (; i < n_held[p]; i++)
        held[p][i] = held[p][i + 1];
}

/* stock's release all (panic, arp on, patch apply) frees voices without knowing about held notes */
static void check_held(int p)
{
    if (VOICE(p)[0] == 0xFF)
        n_held[p] = 0;
}

/* stock Mono and Unison: a new note takes over the voices. It's legato unless Glide is off. */
static void held_on(int p, int n, int note, int vel, int src, int x)
{
    check_held(p);
    int i = find_held(p, note);
    if (i >= 0) {
        if (!ma_sustain)
            return;
        drop_held(p, i);
    }
    int sounding = VOICE(p)[0], retrigger = sounding == 0xFF || glide_off(p);
    if (sounding != 0xFF && retrigger)
        group_send(0, p, 0, n, sounding, 0);
    if (n_held[p] == N_HELD)
        drop_held(p, 0);
    held[p][n_held[p]++] = (struct held){ note, vel, src, x };
    voices_on(p, 0, n, note, vel, src, x);
    if (retrigger)
        lfo_retrigger();
}

/* releasing the sounding note goes back to the last one still held */
static void held_off(int p, int n, int note, int x)
{
    check_held(p);
    int i = find_held(p, note);
    if (i < 0)
        return;
    drop_held(p, i);
    int sounding = VOICE(p)[0];
    if (!n_held[p]) {
        voices_off(p, 0, n, sounding, x);
        return;
    }
    const struct held *h = &held[p][n_held[p] - 1];
    if (h->note != sounding || glide_off(p))
        voices_on(p, 0, n, h->note, h->vel, h->src, h->x);
}

static void part_note_on(int p, int note, int vel, int src, int x)
{
    int vm = part_vm[p], n = vm_voices[vm];
    if (vm == VM_POLY) {
        ma_orig_note_on(note, vel, src, pick_voice(p, 1), x);
        return;
    }
    if (vm >= VM_STACK2) {
        voices_on(p, pick_voice(p, n) >> 1, n, note, vel, src, x);
        lfo_retrigger();
    } else
        held_on(p, n, note, vel, src, x);
    if (to_midi_out(src))
        ma_note_send(1, ma_midi_ch, note, vel, FLAG_PANEL);
}

static void part_note_off(int p, int note, int vel, int src, int x)
{
    int vm = part_vm[p], n = vm_voices[vm];
    if (vm == VM_POLY) {
        int v = newest(p, 2, note);
        ma_orig_note_off(note, vel, src, v < 0 ? NO_VOICE : v, x);
        return;
    }
    if (vm >= VM_STACK2) {
        int v = newest(p, 2 * n, note);
        if (v >= 0)
            voices_off(p, v >> 1, n, note, x);
    } else
        held_off(p, n, note, x);
    if (to_midi_out(src))
        ma_note_send(0, ma_midi_ch, note, 0, FLAG_PANEL);
}

/* every note off but in Stack: the part the note went to. A held note may not be on any voice. */
static int note_part(int note)
{
    int v = newest(0, 1, note);
    if (v >= 0)
        return v & 1;
    check_held(0);
    return find_held(0, note) >= 0 ? 0 : 1;
}

static int has_note(int p, int note)
{
    if (newest(p, 2, note) >= 0)
        return 1;
    check_held(p);
    return find_held(p, note) >= 0;
}

static void release_part(int p)
{
    for (int k = 0; k < N_VOICES / 2; k++) {
        int note = VOICE(2 * k + p)[0];
        if (note != 0xFF)
            voices_off(p, k, 1, note, 0xFF);
    }
    n_held[p] = 0;
}

/* the slave resets its voices on the same change, when it gets the patch or the edit */
static void set_part_mode(int p, int value)
{
    int vm = value >> 4;
    if (vm > VM_STACK4)
        vm = VM_STACK4;
    if (vm != part_vm[p]) {
        release_part(p);
        part_vm[p] = vm;
    }
}

static int parts_for(int note, int vel)
{
    switch (cur.mode) {
    case MODE_NOTE_SPLIT:
        return note < cur.split_note ? 1 : 2;
    case MODE_VELO_SPLIT:
        return vel < cur.split_velo ? 1 : 2;
    case MODE_ALTERNATE: {
        int p = alt_next;
        alt_next ^= 1;
        return 1 << p;
    }
    default:
        return 3;
    }
}

static int routing(int voice)
{
    return active && voice > 0x10 && ma_voice_mode == 1;
}

/* a note of the arpeggiator while it has one part: it plays there, wherever the mode would send it */
static int arp_only(int src)
{
    return cur.arp != ARP_BOTH && src == SRC_ARP;
}

void multi_note_on(int note, int vel, int src, int voice, int x)
{
    if (!routing(voice)) {
        ma_orig_note_on(note, vel, src, active ? voice : spread_voice(voice), x);
        return;
    }
    int parts = arp_only(src) ? 1 << (cur.arp - 1) : parts_for(note, vel);
    key_note = note;
    key_parts = parts;
    for (int p = 0; p < 2; p++)
        if (parts >> p & 1)
            part_note_on(p, note, vel, src, x);
}

void multi_note_off(int note, int vel, int src, int voice, int x)
{
    if (!routing(voice)) {
        ma_orig_note_off(note, vel, src, voice, x);
        return;
    }
    if (arp_only(src) && (has_note(cur.arp - 1, note) || (key[note & 0x7F] & K_DIRECT)))
        part_note_off(cur.arp - 1, note, vel, src, x);
    else if (cur.mode == MODE_STACK) {      /* also an arpeggiator note started before Arp Part changed */
        part_note_off(0, note, vel, src, x);
        part_note_off(1, note, vel, src, x);
    } else
        part_note_off(note_part(note), note, vel, src, x);
}

/* ---- the arpeggiator on one part ---- */

static int arp_on(void)
{
    return (ma_edit[OFF_ARP_STATUS] & 0x7F) != 0;
}

/* a key is up, or no longer sustained: release it if the glue played it. Returns whether the arpeggiator
 * has it among its notes. */
static int key_release(int note)
{
    int k = key[note &= 0x7F];
    key[note] = 0;
    if ((k & K_DIRECT) && active && cur.arp != ARP_BOTH)
        part_note_off(2 - cur.arp, note, 0, SRC_KEY, 0xFF);
    return !(k & K_BYPASS);
}

/* before the arpeggiator's part changes: the keys played on the other part end, and so do the
 * arpeggiator's sounding notes, as its gate does it, while their note offs still find them */
static void release_direct(void)
{
    for (int i = 0; i < 8; i++)
        if (active && ma_arp_notes[i] != 0xFF)
            ma_arp_note(0, ma_arp_notes[i], 0, 0, 1);
    for (int n = 0; n < 128; n++)
        if (key[n] & K_DIRECT) {
            key[n] &= ~K_DIRECT;
            if (active && cur.arp != ARP_BOTH)
                part_note_off(2 - cur.arp, n, 0, SRC_KEY, 0xFF);
        }
}

/* The key handler calls this for every key down: alone while Arp Status is on, after its own note on
 * otherwise (the arpeggiator knows the held keys when it is turned on). */
void multi_arp_add(int note, int vel, int x)
{
    no_relatch = 0;
    if (!active || cur.arp == ARP_BOTH || note > 127) {
        ma_orig_arp_add(note, vel, x);
        return;
    }
    int on = arp_on(), ap = cur.arp - 1, parts;
    if (on)
        parts = parts_for(note, vel);
    else
        parts = key_note == note ? key_parts : 3;       /* stock has just played it: the parts it took */
    key_note = 0xFF;
    if (key[note] & K_DIRECT)                           /* down again while sustained */
        part_note_off(ap ^ 1, note, 0, SRC_KEY, 0xFF);
    key[note] = 0;
    if (on && (parts >> (ap ^ 1) & 1)) {
        key[note] = K_DIRECT;
        part_note_on(ap ^ 1, note, vel, SRC_KEY, x);
    }
    if (!(parts >> ap & 1)) {
        key[note] |= K_BYPASS;
        no_relatch = on;
        return;
    }
    /* Chord Latch: stock drops the latched chord when a key goes down with no other key held. Here that
       is no other key of the arpeggiator's, so playing the other part doesn't keep the old chord. */
    int others = 0;
    for (int n = 0; n < 128; n++)
        others |= key[n] & K_ARP;
    key[note] |= K_ARP;
    ma_orig_arp_add(note, vel, x);
    if (on && ma_latch && ma_sustain && !others && ma_keys_down) {
        ma_sustain_set(0);
        ma_sustain_set(0x7F);
    }
}

void multi_arp_remove(int note, int flag)
{
    if (key_release(note))
        ma_orig_arp_remove(note, flag);
}

void multi_arp_unsustain(int note)
{
    if (key_release(note))
        ma_arp_unsustain(note);
}

/* key up with the sustain flag set. Under Chord Latch a key of the other part ends here. */
void multi_sustain_add(int note, int src)
{
    int n = note & 0x7F, k = key[n] & ~K_ARP;
    key[n] = k;
    if ((k & K_DIRECT) && ma_latch && arp_on() && !key_release(n))
        return;
    ma_sustain_add(note, src);
}

/* the key handler's own new-chord test, after multi_arp_add: not for a key of the other part */
void multi_relatch(int value)
{
    if (no_relatch && arp_on()) {
        if (value > 0x3F)
            no_relatch = 0;
        return;
    }
    ma_sustain_set(value);
}

void multi_voice_mode(int value)
{
    if (active) {
        set_part_mode(focus, value);
        value = POLY_MODE;
    }
    ma_orig_voice_mode(value);
}

/* edits of patch parameters go only to the slave of the part being edited */
void multi_cc_send(int ch, int id, int val, int flags)
{
    if (active && (flags & (FLAG_SLAVE1 | FLAG_SLAVE2)) && (ma_patch_ids[(id & 0xFF) >> 3] >> (id & 7) & 1)) {
        flags &= (focus ? FLAG_SLAVE2 : FLAG_SLAVE1) | FLAG_PANEL;
        if (!flags)
            return;
    }
    ma_orig_cc_send(ch, id, val, flags);
}

/* ---- parts ---- */

static void wait_eeprom(void)
{
    for (u32 i = 0; ma_eeprom_busy && i < 4000000; i++)
        ;
}

/* ---- FX ---- */

/* the part whose arpeggiator settings are used: Arp Part's, A for Both */
static int arp_src(void)
{
    return cur.arp == ARP_B;
}

/* keep the FX part's and the arp part's edits: copy the edit buffer's FX and arp bytes to their part_buf */
static void capture(void)
{
    if (!active)
        return;
    for (int i = 0; i < N_FX; i++)
        part_buf[cur.fx][fx_off[i]] = ma_edit[fx_off[i]] & 0x7F;
    for (int i = 0; i < N_ARP; i++)
        part_buf[arp_src()][arp_off[i]] = ma_edit[arp_off[i]] & 0x7F;
}

/* run the FX from src's FX bytes, the way patch apply sets them up */
static void fx_load(const u8 *src)
{
    ma_fx_reset();
    for (int i = 0; i < N_FX; i++)
        ma_setter(fx_id[i], src[fx_off[i]] & 0x7F, 1);
}

static void fx_to_panel(void)
{
    for (int i = 0; i < N_FX; i++)
        ma_orig_cc_send(0, fx_id[i], ma_edit[fx_off[i]] & 0x7F, FLAG_PANEL);
}

/* "save patch" packs the edit buffer: give it the edited part's own FX and arp settings */
void multi_pack(u8 *out)
{
    u8 own_fx[N_FX], own_arp[N_ARP];
    int swap_fx = active && focus != cur.fx, swap_arp = active && focus != arp_src();
    for (int i = 0; i < N_FX; i++)
        own_fx[i] = part_buf[focus][fx_off[i]];
    for (int i = 0; i < N_ARP; i++)
        own_arp[i] = part_buf[focus][arp_off[i]];
    ma_pack_edit(out);
    if (swap_fx)
        for (int i = 0; i < N_FX; i++)
            out[fx_off[i]] = own_fx[i];
    if (swap_arp)
        for (int i = 0; i < N_ARP; i++)
            out[arp_off[i]] = own_arp[i];
}

static int is_fx(int off)
{
    return off == 0x29 || (off >= 0x39 && off <= 0x4F);
}

static int is_arp(int off)
{
    for (int i = 0; i < N_ARP; i++)
        if (off == arp_off[i])
            return 1;
    return 0;
}

/* the arpeggiator takes src's settings. A change of Arp Status goes through its setter, which releases
 * the key and arp voices as pressing Arp does: with the arp on, a key up sends no note off. */
static void arp_load(const u8 *src)
{
    for (int i = 0; i < N_ARP; i++) {
        int id = arp_id[i], v = src[arp_off[i]] & 0x7F;
        if ((ma_edit[arp_off[i]] & 0x7F) != v && !(ma_apply_masked && !ma_apply_mask[id]))
            ma_setter(id, v, 1);
    }
}

static void arp_to_panel(void)
{
    for (int i = 0; i < N_ARP; i++)
        ma_orig_cc_send(0, arp_id[i], ma_edit[arp_off[i]] & 0x7F, FLAG_PANEL);
}

/* patch apply without its voice release, FX reset and arp release: only changed bytes, FX and arp
 * settings untouched */
static void soft_apply(const u8 *rec)
{
    for (int off = 0; off < 0x68; off++) {
        int id = ma_offset_ids[off], v = rec[off] & 0x7F;
        if (!id || is_fx(off) || is_arp(off) || (ma_edit[off] & 0x7F) == v ||
            (ma_apply_masked && !ma_apply_mask[id]))
            continue;
        ma_setter(id, v, 1);
    }
    int mods = 0;
    for (int i = MOD_SLOTS; i < MOD_SLOTS + 24; i++)
        mods |= (ma_edit[i] ^ rec[i]) & 0x7F;
    if (mods) {
        ma_mod_reset();
        for (int k = 0; k < 8; k++) {
            const u8 *m = rec + MOD_SLOTS + 3 * k;
            if ((m[0] & 0x7F) != 0x7F)
                ma_mod_add(m[0] & 0x7F, m[1] & 0x7F, m[2] & 0x7F, 0, 0x7F);
        }
    }
}

/* show part p (in the edit buffer) on the panel, with the FX and the arp settings in use */
static void show_part(int p)
{
    u8 msg[48], shown[128];
    int n = part_patch[p], bank = n / 100, slot = n % 100;
    ma_cur_bank = bank;
    ma_cur_slot = slot;
    for (int i = 0; i < 16; i++)
        ma_cur_name[i] = part_name[p][i];
    copy(shown, part_buf[p], sizeof shown);
    for (int i = 0; i < N_FX; i++)
        shown[fx_off[i]] = ma_edit[fx_off[i]] & 0x7F;
    for (int i = 0; i < N_ARP; i++)
        shown[arp_off[i]] = ma_edit[arp_off[i]] & 0x7F;
    ma_send_patch(shown, bank, slot, FLAG_PANEL);
    ma_sysex_send(msg, ma_name_msg(bank, slot, msg, part_name[p], 1), FLAG_PANEL);
}

/* full: patch apply (loading a multi); otherwise soft_apply, so the other part keeps sounding */
static void load_part(int p, int n, int full)
{
    capture();                      /* the other parts' edits; p's own are replaced below */
    wait_eeprom();
    ma_eeprom_read((u32)n << 7, part_buf[p], 128);
    ma_eeprom_read((u32)(n + 4000) << 4, part_name[p], 16);
    for (int i = 0; i < 128; i++)
        part_buf[p][i] &= 0x7F;
    ma_convert(part_buf[p]);
    part_patch[p] = n;
    set_part_mode(p, part_buf[p][1]);
    ma_send_patch(part_buf[p], n / 100, n % 100, p ? FLAG_SLAVE2 : FLAG_SLAVE1);
    if (p == arp_src() && keep_arp >= 0)
        part_buf[p][OFF_ARP_STATUS] = keep_arp;
    if (p == focus) {
        if (full) {
            /* the arp settings of the other part, if they are the ones in use, are in the edit buffer
               already (activate loads that part first): apply them with this one */
            u8 rec[128];
            copy(rec, part_buf[p], sizeof rec);
            if (p != arp_src())
                for (int i = 0; i < N_ARP; i++)
                    rec[arp_off[i]] = ma_edit[arp_off[i]] & 0x7F;
            loading = 1;
            ma_orig_apply(rec);
            loading = 0;
            if (cur.fx != p)
                fx_load(part_buf[cur.fx]);
        } else {
            soft_apply(part_buf[p]);
            if (cur.fx == p)
                fx_load(part_buf[p]);
            if (arp_src() == p)
                arp_load(part_buf[p]);
        }
        show_part(p);
        return;
    }
    if (p == cur.fx) {
        fx_load(part_buf[p]);
        fx_to_panel();
    }
    if (p == arp_src()) {
        arp_load(part_buf[p]);
        arp_to_panel();
    }
}

static void send_fields(void)
{
    static const u8 ids[] = { ID_PART, ID_A_HI, ID_A_LO, ID_B_HI, ID_B_LO, ID_MODE, ID_SPLIT_NOTE, ID_SPLIT_VELO,
                              ID_FX, ID_ARP, ID_ON };
    u8 vals[11] = { focus, cur.a >> 7, cur.a & 0x7F, cur.b >> 7, cur.b & 0x7F, cur.mode, cur.split_note,
                    cur.split_velo, cur.fx, cur.arp, active };
    for (u32 i = 0; i < sizeof ids; i++)
        ma_orig_cc_send(0, ids[i], vals[i], FLAG_PANEL);
    a_hi = vals[1]; a_lo = vals[2]; b_hi = vals[3]; b_lo = vals[4];
}

static void activate(void)
{
    if (!active) {
        active = 1;
        alt_next = 0;
        ma_orig_voice_mode(POLY_MODE);
    }
    load_part(focus ^ 1, focus ? cur.a : cur.b, 1);
    load_part(focus, focus ? cur.b : cur.a, 1);
}

/* back to one patch: the part being edited, with its own FX and arp settings, on both slaves; the
 * Arp Status stays as it is */
static void deactivate(void)
{
    int n = part_patch[focus];
    release_direct();
    capture();
    multi_pack(part_buf[focus]);
    part_buf[focus][OFF_ARP_STATUS] = ma_edit[OFF_ARP_STATUS] & 0x7F;
    active = 0;
    ma_orig_apply(part_buf[focus]);
    ma_send_patch(part_buf[focus], n / 100, n % 100, FLAG_SLAVE1 | FLAG_SLAVE2);
    show_part(focus);
}

int multi_apply(const u8 *patch)
{
    if (active && !loading) {
        release_direct();
        active = 0;
        ma_orig_cc_send(0, ID_ON, 0, FLAG_PANEL);
    }
    return ma_orig_apply(patch);
}

static void set_patch(int p, int n)
{
    if (n >= N_PATCHES)
        n = N_PATCHES - 1;
    if (p)
        cur.b = n;
    else
        cur.a = n;
    if (active && part_patch[p] != n)
        load_part(p, n, 0);
}

static void multi_param(int id, int v)
{
    switch (id) {
    case ID_ON:
        if (v && !active) {
            keep_arp = ma_edit[OFF_ARP_STATUS] & 0x7F;
            activate();
            keep_arp = -1;
        } else if (!v && active)
            deactivate();
        return;
    case ID_PART:
        v &= 1;
        if (!active)
            focus = v;
        else if (v != focus) {
            capture();
            multi_pack(part_buf[focus]);
            focus = v;
            soft_apply(part_buf[focus]);
            show_part(focus);
        }
        return;
    case ID_FX:
        v &= 1;
        if (!active)
            cur.fx = v;
        else if (v != cur.fx) {
            capture();
            cur.fx = v;
            fx_load(part_buf[v]);
            fx_to_panel();
        }
        return;
    case ID_A_HI: a_hi = v; set_patch(0, a_hi << 7 | a_lo); return;
    case ID_A_LO: a_lo = v; set_patch(0, a_hi << 7 | a_lo); return;
    case ID_B_HI: b_hi = v; set_patch(1, b_hi << 7 | b_lo); return;
    case ID_B_LO: b_lo = v; set_patch(1, b_hi << 7 | b_lo); return;
    case ID_MODE: cur.mode = v < N_MODES ? v : N_MODES - 1; break;
    case ID_SPLIT_NOTE: cur.split_note = v & 0x7F; break;
    case ID_SPLIT_VELO: cur.split_velo = v & 0x7F; break;
    case ID_ARP:
        if (v > ARP_B)
            v = ARP_B;
        if (v != cur.arp) {
            int old = arp_src();
            release_direct();
            capture();
            cur.arp = v;
            if (active && arp_src() != old) {       /* the arpeggiator takes its new part's settings */
                arp_load(part_buf[arp_src()]);
                arp_to_panel();
            }
        }
        break;
    }
}

void multi_load_cmd(int n)
{
    u8 name[16], msg[48];
    if (n >= N_SLOTS)
        n = N_SLOTS - 1;
    const struct multi *m = (const struct multi *)(ma_seq_flash + n * SLOT_SIZE);
    if (!valid(m)) {                /* a stock sequence, or an empty slot: refused */
        send_fields();              /* ends with Multi, which clears the panel's load pending flag */
        return;
    }
    release_direct();
    copy(&cur, m, sizeof cur);
    if (cur.arp > ARP_B)
        cur.arp = ARP_BOTH;
    ma_cur_seq = n;
    wait_eeprom();
    ma_eeprom_read(0x11942 + n * 16, name, 16);
    ma_sysex_send(msg, ma_name_msg(0, n, msg, name, 0), FLAG_PANEL);
    focus = 0;
    activate();
    send_fields();
}

void multi_init_cmd(void)
{
    release_direct();
    set_defaults();
    if (active)
        activate();
    send_fields();
}

void multi_cc_in(int port, const u8 *msg)
{
    int id = msg[1];
    if ((id >= ID_PART && id <= ID_ON) || id == ID_ARP) {
        multi_param(id, msg[2]);
        return;
    }
    if (id == ID_LOAD_SEQ) {
        multi_load_cmd(msg[2]);
        return;
    }
    ma_orig_cc_in(port, msg);
}

void multi_build(u8 *image)
{
    for (u32 i = 0; i < SLOT_SIZE; i++)
        image[i] = 0xFF;
    cur.magic = MAGIC;
    copy(image, &cur, sizeof cur);
}

void multi_save(int n, int build)
{
    (void)build;
    if (n < N_SLOTS)
        ma_seq_save(n, 1);
}

void multi_boot(void)
{
    ma_seq_init();
}

void multi_noop(void)
{
}
