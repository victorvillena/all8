/*
 * Carbon8 master glue for the Argon8 oscillator types (see NOTES.md, "Argon oscillators on Carbon").
 *
 * Oscillator types above 127 keep their bit 7 in the XCore byte (+0x65): bit 4 for osc 1, bit 5
 * for osc 2. The panel sends the bit as ID 0xDA / 0xDB (value 0 / 1) before the type itself, and
 * never sends those bits with XCore (ID 0xC6), so:
 *   am_cc_in     0x44027C parameter received from the panel: 0xDA / 0xDB set the bit in the edit
 *                buffer and go on to the slaves; XCore edits get the edit buffer's bits added, so the
 *                stored byte and the slaves keep them
 *   am_preview   the 128-point wave the panel draws, for types 96..131: Argon's own preview table
 *                (Argon8 3.2 panel 0x44AAA8, 36 banks x 5 waves), crossfaded by Contour as Argon's
 *                panel does (wave c = Contour >> 5, weight (Contour & 31) / 32). WavMod isn't shown.
 */
#include <stdint.h>

typedef uint8_t u8;

#define ID_XCORE    0xC6
#define ID_HI1      0xDA
#define ID_HI2      0xDB
#define FIRST_ARGON 96
#define N_BANKS     36

extern volatile u8 am_edit[128];                          /* 0x2043B9E4 */
extern void am_orig_cc_in(int port, u8 *msg);
extern void am_cc_send(int ch, int id, int val, int flags); /* 0x42AF48 */
extern const u8 am_waves[N_BANKS][5][128];

int am_full_type(int osc, int low)
{
    return (low & 0x7F) | (am_edit[0x65] >> (4 + (osc & 1)) & 1) << 7;
}

void am_cc_in(int port, u8 *msg)
{
    int id = msg[1];
    if (id == ID_HI1 || id == ID_HI2) {
        u8 bit = id == ID_HI1 ? 0x10 : 0x20;
        am_edit[0x65] = msg[2] ? am_edit[0x65] | bit : am_edit[0x65] & ~bit;
        am_cc_send(0, id, msg[2] ? 1 : 0, 1);
        am_cc_send(4, id, msg[2] ? 1 : 0, 2);
        return;
    }
    if (id == ID_XCORE)
        msg[2] = (u8)((am_edit[0x65] & 0x30) | (msg[2] & 0x0F));
    am_orig_cc_in(port, msg);
}

void am_preview(u8 *out, int type, int osc)
{
    int bank = type - FIRST_ARGON;
    if (bank < 0 || bank >= N_BANKS) {
        for (int i = 0; i < 128; i++)
            out[i] = 31;
        return;
    }
    int ct = am_edit[6 + (osc & 1)] & 0x7F;
    int c = ct >> 5, f = ct & 31;
    const u8 *a = am_waves[bank][c], *b = am_waves[bank][c + 1 < 5 ? c + 1 : 4];
    for (int i = 0; i < 128; i++)
        out[i] = (u8)((a[i] * (32 - f) + b[i] * f + 16) >> 5);
}
