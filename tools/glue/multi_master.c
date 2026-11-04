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
 * parameters reach only that part's slave (multi_cc_send); master-level settings such as the
 * arpeggiator follow the edit buffer, so they come from the part being edited.
 *
 * The FX run on the master, on the mix of both slaves, and are computed from the edit buffer's FX
 * bytes (FX Clock Sync +0x29, FX Mode and the three FX +0x3A-+0x4F). So is Patch Gain (+0x39), the
 * master's gain on that mix (the slaves ignore it), and it is handled as one of the FX bytes. "FX"
 * picks the part whose FX are heard: the edit buffer's FX bytes always hold that part's FX,
 * whichever part is being edited, so the panel's FX menu shows and edits the FX that are heard. Each
 * part's own FX bytes stay in its part_buf; capture() copies the edit buffer's FX there before they
 * are replaced, and multi_pack puts the edited part's own FX back when the patch is saved.
 *
 * Switching Part, or changing a part's patch, must not cut the sound. Stock patch apply releases
 * every voice and resets the FX, so those changes use soft_apply instead: it runs the setters only
 * for the patch bytes that differ, leaves the FX bytes alone, and turns the arpeggiator on or off
 * without the voice release the Arp Status setter does. Loading a multi still uses patch apply.
 *
 * Hooks (all installed by iron.py; ma_orig_* are trampolines to the stock functions):
 *   multi_note_on      0x4367BC note on (note, velocity, source, voice or 0xFF, x)
 *   multi_note_off     0x42B480 note off (same arguments)
 *   multi_voice_mode   0x42C654 voice mode setter: forced to Poly while a multi is active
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
#define ID_LOAD_SEQ   0xAB
#define ID_ARP_STATUS 0x3A
#define OFF_ARP_STATUS 0x2C          /* its patch byte */

enum { MODE_STACK, MODE_NOTE_SPLIT, MODE_VELO_SPLIT, MODE_ALTERNATE, N_MODES };

#define MAGIC        0x31544C4Du    /* "MLT1" */
#define N_PATCHES    500
#define N_SLOTS      99             /* 0-98: slot 99 would overlap the settings page */
#define SLOT_SIZE    0x1000
#define VOICE_SIZE   0x18
#define N_VOICES     8
#define POLY_MODE    0x10           /* Voice Mode value for Poly */
#define FLAG_SLAVE1  1
#define FLAG_SLAVE2  2
#define FLAG_PANEL   4

/* ---- stock functions (trampolines for hooked ones) ---- */
extern void ma_orig_note_on(int note, int vel, int src, int voice, int x);
extern void ma_orig_note_off(int note, int vel, int src, int voice, int x);
extern void ma_orig_voice_mode(int value);
extern void ma_orig_cc_send(int ch, int id, int val, int flags);
extern void ma_orig_cc_in(int port, const u8 *msg);
extern int  ma_orig_apply(const u8 *patch);
extern void ma_seq_save(int n, int build);                     /* 0x43E874 */
extern void ma_seq_init(void);                                 /* 0x43BCF8 */
extern void ma_send_patch(const u8 *patch, int bank, int slot, int flags);   /* 0x42F8D4 */
extern void ma_pack_edit(u8 *out);                             /* 0x42F878 */
extern void ma_setter(int id, int val, int direct);            /* 0x43014C */
extern void ma_fx_reset(void);                                 /* 0x426B24: all three FX off */
extern void ma_mod_reset(void);                                /* 0x43BFFC: clear the 8 mod slots */
extern int  ma_mod_add(int src, int dest, int depth, int x, int y);   /* 0x42DDC4 */
extern void ma_arp_param(int id, int val);                     /* 0x437E6C: arp engine side of the arp setters */
extern void ma_eeprom_read(u32 addr, void *buf, u32 len);      /* 0x412FA4 */
extern int  ma_name_msg(int bank, int slot, u8 *out, const u8 *name, int is_patch);   /* 0x42A9A4 */
extern void ma_sysex_send(const u8 *msg, int len, int flags);  /* 0x42D940 */

/* ---- stock RAM and flash ---- */
extern volatile u8 ma_eeprom_busy;          /* set while the interrupt-driven EEPROM queue runs */
extern volatile u8 ma_voices[];             /* 16 x 0x18: +0 note, +8 u64 start time, +0x10 0xFF = free */
extern volatile u8 ma_voice_mode;           /* 0 Mono, 1 Poly, 2-4 Unison, 5-6 Stack */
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
};

/* the patch's FX bytes (with Patch Gain, +0x39) in the order patch apply sets them, and their
 * parameter IDs */
#define N_FX 24
#define MOD_SLOTS 0x68                      /* 8 mod slots of 3 bytes: source, destination, depth */
static const u8 fx_off[N_FX] = { 0x29, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43,
                                 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F };
static const u8 fx_id[N_FX] = { 0x37, 0x77, 0x29, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88,
                                0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0x8E, 0x8F, 0x90, 0x91, 0x92, 0x93, 0x94 };

static struct multi cur;
static u8 active, focus, alt_next, loading, a_hi, a_lo, b_hi, b_lo;
static int keep_arp;                /* Arp Status for the next full load_part, or -1 for the patch's */
static u16 part_patch[2];
static u8 part_buf[2][128];
static u8 part_name[2][16];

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
}

/* ---- note routing ---- */

static int older(volatile u8 *v, u32 hi, u32 lo)
{
    u32 vlo = *(volatile u32 *)(v + 8), vhi = *(volatile u32 *)(v + 12);
    return vhi < hi || (vhi == hi && vlo < lo);
}

/* the stock policy within one part: the oldest free voice, else the oldest voice */
static int pick_voice(int part)
{
    int any = part, free = -1;
    u32 any_hi = ~0u, any_lo = ~0u, free_hi = ~0u, free_lo = ~0u;
    for (int v = part; v < N_VOICES; v += 2) {
        volatile u8 *e = ma_voices + v * VOICE_SIZE;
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

void multi_note_on(int note, int vel, int src, int voice, int x)
{
    if (!routing(voice)) {
        ma_orig_note_on(note, vel, src, voice, x);
        return;
    }
    int parts = parts_for(note, vel);
    for (int p = 0; p < 2; p++)
        if (parts >> p & 1)
            ma_orig_note_on(note, vel, src, pick_voice(p), x);
}

/* note off releases the oldest voice playing the note, so Stack needs a second call */
void multi_note_off(int note, int vel, int src, int voice, int x)
{
    int stack = routing(voice) && cur.mode == MODE_STACK;
    ma_orig_note_off(note, vel, src, voice, x);
    if (stack)
        ma_orig_note_off(note, vel, src, voice, x);
}

void multi_voice_mode(int value)
{
    ma_orig_voice_mode(active ? POLY_MODE : value);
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

/* keep the FX part's edits: copy the edit buffer's FX bytes to its part_buf */
static void capture(void)
{
    if (active)
        for (int i = 0; i < N_FX; i++)
            part_buf[cur.fx][fx_off[i]] = ma_edit[fx_off[i]] & 0x7F;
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

/* "save patch" packs the edit buffer: give it the edited part's own FX */
void multi_pack(u8 *out)
{
    u8 own[N_FX];
    int swap = active && focus != cur.fx;
    if (swap)
        for (int i = 0; i < N_FX; i++)
            own[i] = part_buf[focus][fx_off[i]];
    ma_pack_edit(out);
    if (swap)
        for (int i = 0; i < N_FX; i++)
            out[fx_off[i]] = own[i];
}

static int is_fx(int off)
{
    return off == 0x29 || (off >= 0x39 && off <= 0x4F);
}

/* patch apply without its voice release, FX reset and arp release: only changed bytes, FX untouched */
static void soft_apply(const u8 *rec)
{
    for (int off = 0; off < 0x68; off++) {
        int id = ma_offset_ids[off], v = rec[off] & 0x7F;
        if (!id || is_fx(off) || (ma_edit[off] & 0x7F) == v || (ma_apply_masked && !ma_apply_mask[id]))
            continue;
        if (id == ID_ARP_STATUS)
            ma_arp_param(id, v);
        else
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

/* show part p (in the edit buffer) on the panel, with the FX that are heard */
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
    ma_send_patch(shown, bank, slot, FLAG_PANEL);
    ma_sysex_send(msg, ma_name_msg(bank, slot, msg, part_name[p], 1), FLAG_PANEL);
}

/* full: patch apply (loading a multi); otherwise soft_apply, so the other part keeps sounding */
static void load_part(int p, int n, int full)
{
    if (p != cur.fx)
        capture();
    wait_eeprom();
    ma_eeprom_read((u32)n << 7, part_buf[p], 128);
    ma_eeprom_read((u32)(n + 4000) << 4, part_name[p], 16);
    for (int i = 0; i < 128; i++)
        part_buf[p][i] &= 0x7F;
    if (!(part_buf[p][0x65] & 0x40) && part_buf[p][0x02] == 1) {   /* stock Carbon Free Run (argon_master.c) */
        part_buf[p][0x65] |= 0x40;
        part_buf[p][0x02] = 0;
    }
    part_patch[p] = n;
    ma_send_patch(part_buf[p], n / 100, n % 100, p ? FLAG_SLAVE2 : FLAG_SLAVE1);
    if (p == focus) {
        if (full) {
            if (keep_arp >= 0)
                part_buf[p][OFF_ARP_STATUS] = keep_arp;
            loading = 1;
            ma_orig_apply(part_buf[p]);
            loading = 0;
            if (cur.fx != p)
                fx_load(part_buf[cur.fx]);
        } else {
            soft_apply(part_buf[p]);
            if (cur.fx == p)
                fx_load(part_buf[p]);
        }
        show_part(p);
    } else if (p == cur.fx) {
        fx_load(part_buf[p]);
        fx_to_panel();
    }
}

static void send_fields(void)
{
    static const u8 ids[] = { ID_PART, ID_A_HI, ID_A_LO, ID_B_HI, ID_B_LO, ID_MODE, ID_SPLIT_NOTE, ID_SPLIT_VELO,
                              ID_FX, ID_ON };
    u8 vals[10] = { focus, cur.a >> 7, cur.a & 0x7F, cur.b >> 7, cur.b & 0x7F, cur.mode, cur.split_note,
                    cur.split_velo, cur.fx, active };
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

/* back to one patch: the part being edited, with its own FX, on both slaves */
static void deactivate(void)
{
    int n = part_patch[focus];
    capture();
    multi_pack(part_buf[focus]);
    active = 0;
    ma_orig_apply(part_buf[focus]);
    ma_send_patch(part_buf[focus], n / 100, n % 100, FLAG_SLAVE1 | FLAG_SLAVE2);
    show_part(focus);
}

int multi_apply(const u8 *patch)
{
    if (active && !loading) {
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
    copy(&cur, m, sizeof cur);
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
    set_defaults();
    if (active)
        activate();
    send_fields();
}

void multi_cc_in(int port, const u8 *msg)
{
    int id = msg[1];
    if (id >= ID_PART && id <= ID_ON) {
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
