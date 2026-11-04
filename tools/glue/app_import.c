/*
 * MODALapp 3.0 (51, arm64) glue: the Carbon Preset Manager imports Cobalt8 patch files, converted to
 * Iron's format (see modalapp_patch_macos.py, feature cobalt-import, and NOTES.md, "Patch files and
 * their model").
 *
 * cobalt_import(dump) gets the 137-byte file the import has just read, before the import checks that it
 * is a Carbon patch. A Cobalt8 patch dump (F0 00 21 07 19 02 <bank> <slot> <128-byte record> F7) is
 * rewritten in place into a Carbon one; anything else is left alone.
 *
 * Every value mapping below was read from the Cobalt 2.1 and Carbon 1.1 firmwares: names from the panels'
 * own value-to-text code, waveforms and rates from the slaves' LFO code, both run in an emulator.
 * modalapp_patch_macos.py has the same conversion in Python (convert_cobalt_patch) to check this against.
 */
#include <stdint.h>

typedef uint8_t u8;

/* Level1 for each Mix value, then Level2 (built by modalapp_patch_macos.py from Carbon's Level curve), then
 * 1 for Iron's 2026-11-04 patch layout (Free Run in bit 6 of +0x65, Distortion at +0x02), 0 for the older
 * one (Free Run at +0x02) */
extern const u8 import_levels[257];

enum {
	COBALT = 0x19, CARBON = 0x1D,
	N_CARBON_CORES = 56, N_COBALT_ALGS = 40,
	MOD_SLOTS = 0x68, N_SLOTS = 8, EMPTY = 0x7F, DEPTH_ZERO = 63,
	TRANSFORM_ZERO = 63,               /* Carbon LFO Transform: 63 shows as 0, the plain waveform */
};

/* Mod destinations: Carbon's numbers for Cobalt's */
enum {
	DEST_OSC1_LEVEL = 3, DEST_OSC2_LEVEL = 4,
	COBALT_MIX = 2, COBALT_OSC1_B = 3, COBALT_OSC2_B = 4,
	COBALT_LFO_LAST = 15,              /* 5-15: pitches and LFO Rate/Shape/Depth, the same on both */
	COBALT_LAST = 54,                  /* 16-54: Filter Cutoff ... FX3 F, 3 later on Carbon */
	CARBON_SHIFT = 3,                  /* Carbon has LFO1-3 Transform at 16-18 */
};

/* Carbon LFO Shape for each Cobalt waveform. Cobalt picks one of 7 waveforms by Shape / 18 (sine,
 * triangle, square, ramp up, ramp down, stepped S&H with a short slew, S&H gliding linearly to each new
 * value), Carbon one of 15 by Shape / 9. These are Sine-Saw, Tri Vari, Sqr Leaky, Ramp> Shaped, Ramp<
 * Shaped, S+H Ramped and S+H Slewed, which at Transform 0 render the same waveforms, each given as the
 * middle of its range (S+H Slewed has only 126). */
const u8 import_shapes[7] = {4, 22, 58, 67, 94, 121, 126};

static u8 lfo_shape(u8 v)
{
	unsigned k = v / 18;
	return import_shapes[k > 6 ? 6 : k];
}

/* Cobalt LFO Mode 0-84 (Retrig 0-41, Free 42-83, Sngl 84) -> Carbon's 2-bit Mode (0 Retrig, 1 Free, 2 Sngl) */
static u8 lfo_mode(u8 v)
{
	return v < 42 ? 0 : v < 84 ? 1 : 2;
}

/* Filter Type: Cobalt 0-3 (Reso LP, Balanced LP/HP/Phase) are Iron's 34-37, Cobalt 4-5 (SVF) Carbon's
 * 0-1, and the 25 L modes Cobalt 6-30 Carbon 8-32 */
static u8 filter_type(u8 v)
{
	if (v > 30)
		v = 30;
	return v < 4 ? 34 + v : v < 6 ? v - 4 : v + 2;
}

static void clear_slot(u8 *slot)
{
	slot[0] = EMPTY;
	slot[1] = EMPTY;
	slot[2] = DEPTH_ZERO;
}

static int slot_empty(const u8 *slot)
{
	return slot[0] == EMPTY || slot[1] == EMPTY;
}

/* The mod matrix: 8 slots of Source, Dest, Depth. Sources are the same on both models. Mix becomes
 * Osc2 Level, plus Osc1 Level with the opposite depth in a free slot if there is one, so that the
 * modulation still moves the balance between the oscillators. Param B has no destination on Iron:
 * those slots are cleared. */
static void mod_matrix(u8 *r)
{
	int mix[N_SLOTS], n_mix = 0;
	for (int i = 0; i < N_SLOTS; i++) {
		u8 *slot = r + MOD_SLOTS + 3 * i;
		if (slot_empty(slot))
			continue;
		u8 d = slot[1];
		if (d == COBALT_MIX) {
			slot[1] = DEST_OSC2_LEVEL;
			mix[n_mix++] = i;
		} else if (d == COBALT_OSC1_B || d == COBALT_OSC2_B || d > COBALT_LAST) {
			clear_slot(slot);
		} else if (d > COBALT_LFO_LAST) {
			slot[1] = d + CARBON_SHIFT;
		}
	}
	for (int m = 0; m < n_mix; m++) {
		const u8 *from = r + MOD_SLOTS + 3 * mix[m];
		for (int i = 0; i < N_SLOTS; i++) {
			u8 *slot = r + MOD_SLOTS + 3 * i;
			if (!slot_empty(slot))
				continue;
			int depth = 2 * DEPTH_ZERO - from[2];
			slot[0] = from[0];
			slot[1] = DEST_OSC1_LEVEL;
			slot[2] = depth < 0 ? 0 : depth;
			break;
		}
	}
}

void cobalt_import(u8 *d)
{
	if (d[0] != 0xF0 || d[1] != 0x00 || d[2] != 0x21 || d[3] != 0x07 || d[4] != COBALT || d[5] != 0x02
	    || d[136] != 0xF7)
		return;
	u8 *r = d + 8;                     /* the 128-byte record */
	d[4] = CARBON;

	/* oscillators: Alg -> Core 56-95, Param B -> Iron's +0x66/+0x67, Mix -> the two Levels, XMod and
	 * XCore off (a plain sum) */
	for (int o = 0; o < 2; o++) {
		u8 alg = r[0x31 + o];
		r[0x31 + o] = N_CARBON_CORES + (alg < N_COBALT_ALGS ? alg : N_COBALT_ALGS - 1);
	}
	r[0x66] = r[0x09];
	r[0x67] = r[0x0A];
	u8 mix = r[0x08] & 0x7F;
	r[0x09] = import_levels[mix];
	r[0x0A] = import_levels[128 + mix];
	r[0x08] = 0;
	r[0x65] = 0;
	if (import_levels[256]) {          /* Cobalt's Free Run (+0x02, 0 / 1) */
		r[0x65] = r[0x02] ? 0x40 : 0;
		r[0x02] = 0;
	}

	/* filter: Type renumbered, Morph is Warp (+0x17, unchanged), Cutoff Scaling Legacy/Relative/Bipolar ->
	 * Relative/Bipolar */
	r[0x33] = filter_type(r[0x33]);
	r[0x63] = r[0x63] >= 2 ? 1 : 0;

	/* LFOs: Rate (free and synced) and Sync are the same on both. Cobalt's Modes (+0x2A, +0x2B, +0x28 for
	 * LFO1-3) are packed into Carbon's +0x28 (2 bits each), whose LFO1/2 bytes are Transform on Carbon,
	 * as is +0x64 for LFO3: all three Transforms 0 */
	u8 mode = lfo_mode(r[0x2A]) | lfo_mode(r[0x2B]) << 2 | lfo_mode(r[0x28]) << 4;
	r[0x28] = mode;
	r[0x2A] = TRANSFORM_ZERO;
	r[0x2B] = TRANSFORM_ZERO;
	r[0x64] = TRANSFORM_ZERO;
	r[0x1D] = lfo_shape(r[0x1D]);
	r[0x26] = lfo_shape(r[0x26]);
	r[0x61] = lfo_shape(r[0x61]);

	mod_matrix(r);
}
