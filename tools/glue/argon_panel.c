/*
 * Carbon8 panel glue for the Argon8 oscillator types (see NOTES.md, "Argon oscillators on Carbon").
 *
 * The panel keeps each oscillator's full type (0..135) in its own patch copy (+0x31 / +0x32 hold all
 * 8 bits here), so its menus, names and knobs work on the whole range. Everywhere else a type is
 * 7 bits plus bit 7 kept apart (master edit buffer and patches: bits 4 / 5 of XCore's byte +0x65;
 * links: IDs 0xDA / 0xDB). The hooks convert at the panel's edges:
 *   ap_send      0x425EE4 queue a value for the master: a type goes as 0xDA / 0xDB (bit 7), then
 *                0x3E / 0x3F (bits 0-6)
 *   ap_setter    0x426D2C parameter setter: XCore from the master (patch loads, flag 1) carries the
 *                type bits; they go to the type bytes and the panel's XCore keeps only the mode.
 *                Free Run is bit 6 of +0x65 here too (+0x02 is Distortion, ID 0xC1): XCore's byte from
 *                the master carries it, and the stock setter's stores of Free Run (+0x02) and XCore
 *                (the whole +0x65) are put back in place. The panel's readers of both are patched
 *                by the tool. Cutoff Scaling stays at +0x63 here: the master's records carry it in
 *                +0x27 with the LFO Syncs, so a patch's ID 0x34 is split into both parameters and
 *                the panel's +0x27 keeps only the Syncs. Osc2 Tune Mode (bit 5) is split off the same way.
 *   ap_midi_out  0x42542C MIDI out: a type above 127 can't be CC 62 / 63, so it goes out as
 *                NRPN 36:15 / 36:16 (CC 6 = bit 7, CC 38 = bits 0-6) through the IDs 0xDA / 0xDB,
 *                which the tool's NRPN encoder maps to those numbers
 *   ap_format    0x41BB4C value text: Param B shows the WavMod's name on Argon wavetable types and
 *                Square Noise (whose square goes through it); Spread shows a number up to 63 and
 *                then the interval's name, 8 values each, as Argon's panel does (0x41CFE0); Osc2 Tune
 *                Mode shows Semitones or Ratios
 *   ap_state_record 0x426370 with a null record (the answer to the editor's state request): its copy of
 *                this panel's patch is put in a saved record's layout, so the editor gets what a patch
 *                load gives it: Spread, Tune Mode, Cutoff Scaling and the types' bit 7 where a record
 *                has them
 */
#include <stdint.h>

typedef uint8_t u8;

#define ID_TYPE1    0x3E
#define ID_TYPE2    0x3F
#define ID_XCORE    0xC6
#define ID_HI1      0xDA
#define ID_FREE_RUN 0xC3
#define FREE_RUN_BIT 0x40
#define ID_LFO_SYNC 0x34
#define ID_CUTOFF_SCALING 0xC5
#define LFO_SYNC_BITS 0x07
#define CUTOFF_SCALING_BIT 0x08
#define LAYOUT_BIT  0x10
#define ID_TUNE_MODE 0xBF
#define TUNE_MODE_BIT 0x20
#define XCORE_BITS  0x0F
#define TYPE1_HI_BIT 0x10                         /* +0x65 of a record: bit 7 of the types */
#define TYPE2_HI_BIT 0x20
#define FIRST_ARGON 96
#define N_BANKS     36
#define SQUARE_NOISE 135
#define SPREAD_FIRST_INTERVAL 64

extern volatile u8 ap_patch[128];                 /* 0x2000D528 */
extern volatile u8 ap_spread_ram[1];              /* SPREAD_RAM */
extern volatile u8 ap_tune_mode_ram[1];           /* TUNE_MODE_RAM */
extern void ap_orig_send(int id, int value);
extern void ap_orig_setter(int id, int value, int flag);
extern void ap_orig_midi_out(int ch, int id, int value, int flags);
extern void ap_orig_format(int record, int value, char *out);
extern const char ap_wavmod_names[33][13];
extern const uint16_t ap_param_b_records[2];      /* record indices of Param B for osc 1 / osc 2 */
extern const uint16_t ap_spread_record[1];        /* record index of Spread */
extern const char ap_spread_names[8][8];
extern const uint16_t ap_tune_mode_record[1];     /* record index of Osc2 Tune Mode */
extern const char ap_tune_mode_names[2][10];

void ap_send(int id, int value)
{
    if (id == ID_TYPE1 || id == ID_TYPE2) {
        ap_orig_send(ID_HI1 + id - ID_TYPE1, value >> 7 & 1);
        value &= 0x7F;
    }
    ap_orig_send(id, value);
}

void ap_setter(int id, int value, int flag)
{
    if (id == ID_XCORE) {
        u8 fr = flag ? (u8)(value & FREE_RUN_BIT) : (u8)(ap_patch[0x65] & FREE_RUN_BIT);
        if (flag) {
            ap_patch[0x31] = (u8)((ap_patch[0x31] & 0x7F) | (value & 0x10) << 3);
            ap_patch[0x32] = (u8)((ap_patch[0x32] & 0x7F) | (value & 0x20) << 2);
            value &= 0x0F;
        }
        ap_orig_setter(id, value, flag);
        ap_patch[0x65] = (u8)((ap_patch[0x65] & ~FREE_RUN_BIT) | fr);
        return;
    }
    if (id == ID_LFO_SYNC) {
        if (flag && (value & LAYOUT_BIT)) {
            ap_orig_setter(ID_CUTOFF_SCALING, (value & CUTOFF_SCALING_BIT) != 0, flag);
            ap_orig_setter(ID_TUNE_MODE, (value & TUNE_MODE_BIT) != 0, flag);
        }
        ap_orig_setter(id, value & LFO_SYNC_BITS, flag);
        return;
    }
    if (id == ID_FREE_RUN) {                      /* the stock case stores 0 / 1 at +0x02 */
        u8 dist = ap_patch[0x02];
        ap_orig_setter(id, value, flag);
        u8 on = ap_patch[0x02] != 0;
        ap_patch[0x02] = dist;
        ap_patch[0x65] = (u8)(on ? ap_patch[0x65] | FREE_RUN_BIT : ap_patch[0x65] & ~FREE_RUN_BIT);
        return;
    }
    ap_orig_setter(id, value, flag);
}

void ap_midi_out(int ch, int id, int value, int flags)
{
    if ((id == ID_TYPE1 || id == ID_TYPE2) && (value & 0xFF) > 0x7F) {
        id = ID_HI1 + id - ID_TYPE1;
        value &= 0x7F;
    }
    ap_orig_midi_out(ch, id, value, flags);
}

/* r: the patch, each byte & 0x7F. This panel's +0x63 is Cutoff Scaling, its +0x27 the LFO Syncs alone, and
 * +0x31 / +0x32 hold all 8 bits of the types. */
void ap_state_record(u8 *r)
{
    r[0x27] = (u8)((r[0x27] & LFO_SYNC_BITS) | LAYOUT_BIT | (r[0x63] ? CUTOFF_SCALING_BIT : 0)
                   | (ap_tune_mode_ram[0] ? TUNE_MODE_BIT : 0));
    r[0x63] = ap_spread_ram[0] & 0x7F;
    r[0x65] = (u8)((r[0x65] & (FREE_RUN_BIT | XCORE_BITS)) | (ap_patch[0x31] & 0x80 ? TYPE1_HI_BIT : 0)
                   | (ap_patch[0x32] & 0x80 ? TYPE2_HI_BIT : 0));
}

void ap_format(int record, int value, char *out)
{
    if (record == ap_tune_mode_record[0]) {
        const char *s = ap_tune_mode_names[value & 1];
        while ((*out++ = *s++))
            ;
        return;
    }
    if (record == ap_spread_record[0] && (value & 0x7F) >= SPREAD_FIRST_INTERVAL) {
        const char *s = ap_spread_names[((value & 0x7F) - SPREAD_FIRST_INTERVAL) >> 3];
        while ((*out++ = *s++))
            ;
        return;
    }
    for (int osc = 0; osc < 2; osc++) {
        int type = ap_patch[0x31 + osc], bank = type - FIRST_ARGON;
        if (record == ap_param_b_records[osc] && ((bank >= 0 && bank < N_BANKS) || type == SQUARE_NOISE)) {
            const char *s = ap_wavmod_names[(value & 0x7F) * 33 >> 7];
            while ((*out++ = *s++))
                ;
            return;
        }
    }
    ap_orig_format(record, value, out);
}
