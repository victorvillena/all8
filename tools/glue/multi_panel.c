/*
 * Carbon8 panel glue for the multi mode (see multi_master.c and NOTES.md, "Multi").
 *
 * The sequencer menu is replaced by nine records: Multi (on/off), Part, Patch A, Patch B, Mode, Split
 * Note, Split Velo, FX and Arp Part (Both, A, B: the part the arpeggiator plays). Their values live in
 * mp_vals (one byte per link ID 0xD0-0xD9, and 0xDC for Arp Part; 0xDA / 0xDB are the oscillator types'
 * bit 7 and are passed on). Turning the
 * encoder on one of them updates mp_vals and queues the new value for the master. The master answers a
 * multi load with the same IDs, which arrive through the panel's parameter setter, and reports Multi off
 * when a patch load ends the multi. Pressing Play turns the multi on or off (mp_play, called from Play's
 * press case in place of the sequencer start/stop), and the Play LED shows it (mp_led). Record (its own
 * button, or Shift+Play on panels without one) switches Part between A and B (mp_record, called in place
 * of the sequencer's Record on/off).
 *
 * A connected editor (MODALapp) sees the same values as NRPN 37:0-37:9 and 37:12 (link ID 0xD0 + n,
 * value in CC 38): the panel sends them when they change here or arrive from the master, and after its answer to
 * the editor's state request, with the MIDI out the state answer itself uses (0x42542C, flag 1; it
 * encodes the NRPN with the panel's ID -> NRPN switch, which iron.py extends to these IDs).
 * NRPNs 37:x from the editor come in through the stock MIDI-in path, which runs the setter and forwards
 * them to the master (the NRPN decoder is extended by iron.py too).
 *
 * Load Multi is the stock Load Seq. The panel sets its "sequence load pending" flag when it asks for a
 * load and ignores Load Seq presses until the master's sequence dump has arrived. The master answers a
 * multi load with the multi values instead, ending with Multi, so Multi from the master clears the flag.
 *
 * Hooks (installed by iron.py; mp_orig_* are trampolines to the stock functions):
 *   mp_encoder   0x42CDD0 encoder turned on the current menu record
 *   mp_format    0x41BB4C value text for a record
 *   mp_setter    0x426D2C parameter setter (values from the master, flag 1, or from MIDI in, flag 0)
 *   mp_init      runs once at reset, before main()
 *   mp_led       0x4163E4 LED setter (led, mode): the Play LED follows Multi
 *   mp_play      Play pressed (without Shift, or button 20, held)
 *   mp_record    Record pressed (without Shift, Patch or button 20 held), or Shift+Play where that is Record
 *   mp_dump      the last call of the answer to the editor's state request (0x4211C8)
 */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;

#define FIRST_RECORD  267           /* 265 stock records + the two Param B records */
#define N_RECORDS     9
#define ID_FIRST      0xD0
#define N_IDS         13            /* 0xD0-0xDC, of which 0xDA and 0xDB aren't the multi's */
#define N_PATCHES     500
#define NAME_SIZE     17
#define PLAY_LED      0x15
#define LED_OFF       0
#define LED_ON        1
#define MIDI_OUT_EDITOR 1           /* 0x42542C flag: what the answer to the editor's state request uses */

enum { V_PART, V_A_HI, V_A_LO, V_B_HI, V_B_LO, V_MODE, V_SPLIT_NOTE, V_SPLIT_VELO, V_FX, V_ON, V_ARP = 12 };
enum { R_ON, R_PART, R_PATCH_A, R_PATCH_B, R_MODE, R_SPLIT_NOTE, R_SPLIT_VELO, R_FX, R_ARP };

extern void mp_orig_encoder(int delta);
extern void mp_orig_format(int record, int value, char *out);
extern void mp_orig_setter(int id, int value, int flag);
extern void mp_orig_led(int led, int mode);
extern void mp_send(int id, int value);                     /* 0x425EE4: queue for the master */
extern void mp_redraw(int record);                          /* 0x41EBE0 */
extern void mp_midi_out(int ch, int id, int value, int flags);   /* 0x42542C */
extern void mp_dump_stock(const u8 *msg, int len);          /* 0x4211C8 */
extern volatile u8 mp_midi_ch;                              /* 0x20006C18: MIDI channel, 0x42542C's ch */
extern volatile u16 mp_cur_record;                          /* 0x20000674 */
extern volatile u8 mp_seq_pending;                          /* 0x20005EBF: sequence load pending */
extern const char mp_patch_names[];                         /* 0x20007910: 500 x 17 */
extern const char mp_note_names[];                          /* 0x44846C: 12 x 3 */

u8 mp_vals[N_IDS];

void mp_init(void)
{
    mp_vals[V_PART] = 0;
    mp_vals[V_A_HI] = 0;
    mp_vals[V_A_LO] = 0;
    mp_vals[V_B_HI] = 0;
    mp_vals[V_B_LO] = 1;
    mp_vals[V_MODE] = 0;
    mp_vals[V_SPLIT_NOTE] = 60;
    mp_vals[V_SPLIT_VELO] = 64;
    mp_vals[V_FX] = 0;
    mp_vals[V_ON] = 0;
    mp_vals[V_ARP] = 0;
}

static int is_multi(int v)
{
    return (v >= 0 && v <= V_ON) || v == V_ARP;
}

static int clamp(int v, int lo, int hi)
{
    return v < lo ? lo : v > hi ? hi : v;
}

static char *put_str(char *out, const char *s, int max)
{
    while (max-- && *s)
        *out++ = *s++;
    *out = 0;
    return out;
}

static char *put_num(char *out, int n, int digits)
{
    char buf[4];
    int len = 0;
    do {
        buf[len++] = '0' + n % 10;
        n /= 10;
    } while (n || len < digits);
    while (len)
        *out++ = buf[--len];
    *out = 0;
    return out;
}

/* the two-valued records: Multi (Off/On), Part and FX (A/B) */
static int toggle(int r)
{
    return r == R_ON ? V_ON : r == R_PART ? V_PART : V_FX;
}

/* value v to the connected editor, as NRPN 37:v */
static void to_editor(int v)
{
    mp_midi_out(mp_midi_ch, ID_FIRST + v, mp_vals[v], MIDI_OUT_EDITOR);
}

static void set(int v, int value)
{
    mp_vals[v] = value;
    mp_send(ID_FIRST + v, value);
    to_editor(v);
    if (v == V_ON)
        mp_orig_led(PLAY_LED, value ? LED_ON : LED_OFF);
}

void mp_encoder(int delta)
{
    int r = mp_cur_record - FIRST_RECORD;
    if (r < 0 || r >= N_RECORDS) {
        mp_orig_encoder(delta);
        return;
    }
    switch (r) {
    case R_ON:
    case R_PART:
    case R_FX: {
        int v = toggle(r);
        set(v, clamp(mp_vals[v] + delta, 0, 1));
        break;
    }
    case R_PATCH_A:
    case R_PATCH_B: {
        int hi = r == R_PATCH_A ? V_A_HI : V_B_HI;
        int n = clamp((mp_vals[hi] << 7 | mp_vals[hi + 1]) + delta, 0, N_PATCHES - 1);
        set(hi, n >> 7);
        set(hi + 1, n & 0x7F);
        break;
    }
    case R_MODE:
        set(V_MODE, clamp(mp_vals[V_MODE] + delta, 0, 3));
        break;
    case R_SPLIT_NOTE:
        set(V_SPLIT_NOTE, clamp(mp_vals[V_SPLIT_NOTE] + delta, 0, 127));
        break;
    case R_SPLIT_VELO:
        set(V_SPLIT_VELO, clamp(mp_vals[V_SPLIT_VELO] + delta, 1, 127));
        break;
    case R_ARP:
        set(V_ARP, clamp(mp_vals[V_ARP] + delta, 0, 2));
        break;
    }
    mp_redraw(mp_cur_record);
}

void mp_format(int record, int value, char *out)
{
    static const char *const modes[] = { "Stack", "Key Split", "Vel Split", "Alternate" };
    static const char *const arps[] = { "Both", "A", "B" };
    int r = record - FIRST_RECORD;
    if (r < 0 || r >= N_RECORDS) {
        mp_orig_format(record, value, out);
        return;
    }
    switch (r) {
    case R_ON:
        put_str(out, mp_vals[V_ON] ? "On" : "Off", 3);
        break;
    case R_PART:
    case R_FX:
        out[0] = mp_vals[toggle(r)] ? 'B' : 'A';
        out[1] = 0;
        break;
    case R_PATCH_A:
    case R_PATCH_B: {
        int hi = r == R_PATCH_A ? V_A_HI : V_B_HI;
        int n = clamp(mp_vals[hi] << 7 | mp_vals[hi + 1], 0, N_PATCHES - 1);
        out = put_num(out, n, 3);
        *out++ = ' ';
        put_str(out, mp_patch_names + n * NAME_SIZE, 8);
        break;
    }
    case R_MODE:
        put_str(out, modes[clamp(mp_vals[V_MODE], 0, 3)], 16);
        break;
    case R_SPLIT_NOTE: {
        int n = mp_vals[V_SPLIT_NOTE];
        out = put_str(out, mp_note_names + n % 12 * 3, 2);
        if (n < 12)
            *out++ = '-';
        put_num(out, n < 12 ? 1 : n / 12 - 1, 1);
        break;
    }
    case R_SPLIT_VELO:
        put_num(out, mp_vals[V_SPLIT_VELO], 1);
        break;
    case R_ARP:
        put_str(out, arps[clamp(mp_vals[V_ARP], 0, 2)], 4);
        break;
    }
}

void mp_setter(int id, int value, int flag)
{
    int v = id - ID_FIRST;
    if (!is_multi(v)) {
        mp_orig_setter(id, value, flag);
        return;
    }
    mp_vals[v] = value;
    if (flag)
        to_editor(v);
    if (v == V_ON) {
        mp_orig_led(PLAY_LED, value ? LED_ON : LED_OFF);
        if (flag)
            mp_seq_pending = 0;
    }
    if ((u16)(mp_cur_record - FIRST_RECORD) < N_RECORDS)
        mp_redraw(mp_cur_record);
}

void mp_dump(const u8 *msg, int len)
{
    mp_dump_stock(msg, len);
    for (int v = 0; v < N_IDS; v++)
        if (is_multi(v))
            to_editor(v);
}

void mp_led(int led, int mode)
{
    if (led == PLAY_LED)
        mode = mp_vals[V_ON] ? LED_ON : LED_OFF;
    mp_orig_led(led, mode);
}

static void flip(int v)
{
    set(v, !mp_vals[v]);
    if ((u16)(mp_cur_record - FIRST_RECORD) < N_RECORDS)
        mp_redraw(mp_cur_record);
}

void mp_play(void)
{
    flip(V_ON);
}

void mp_record(void)
{
    flip(V_PART);
}
