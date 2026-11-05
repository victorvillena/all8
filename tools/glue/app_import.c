/*
 * MODALapp 3.0 (51, arm64) glue: the Carbon Preset Manager imports Carbon8, Cobalt8 and Argon8 patch files,
 * converted to Iron's format (see modalapp_patch_macos.py, features cobalt-import and argon-import, and
 * NOTES.md, "Patch files and their model").
 *
 * patch_import(dump) gets the 137-byte file the import has just read, before the import checks that it is a
 * Carbon patch. A patch dump (F0 00 21 07 <model> 02 <bank> <slot> <128-byte record> F7) is rewritten in place
 * into a Carbon one in Iron's layout; anything else is left alone.
 *
 * Every value mapping below was read from the three firmwares: names from the panels' own value-to-text
 * code, waveforms and rates from the slaves' LFO code, both run in an emulator. modalapp_patch_macos.py has
 * the same conversions in Python (convert_patch) to check this against, and builds the tables.
 */
#include <stdint.h>

typedef uint8_t u8;

enum { N_DESTS = 63 };                 /* Iron's mod destinations, "-" included (MOD_ROWS in the tool) */

/* Built by modalapp_patch_macos.py (import_tables), in this order */
struct import_tab {
	u8 flags;                          /* FLAG_*, below */
	u8 level[2][128];                  /* Cobalt's Mix -> Level 1, Level 2 */
	u8 argon_level[2][128];            /* Argon's Mix -> the Level of its Osc1, of its Osc2 */
	u8 pairs[N_DESTS][2];              /* Iron's destination -> the sources it allows, a bit each */
	u8 xmod[128];                      /* Argon's OscMod amount -> XMod */
	u8 xmod_amp[128];                  /* the same in Amp Mod */
	u8 rate[2][128];                   /* Argon's LFO1 / LFO2 Rate, Sync off -> Iron's */
	u8 shape[128];                     /* Argon's LFO Shape -> Carbon's Shape */
	u8 transform[128];                 /* and its Transform */
	u8 aeg[128];                       /* Argon's AEG Amount -> Carbon's */
	u8 dest[54];                       /* Argon's mod destination -> Iron's, or DEST_* */
	u8 semis[128];                     /* Tune -> semitones + 24 */
	u8 tune[49];                       /* semitones + 24 -> Tune */
	u8 ratio_inverse[128];             /* Tune in Ratios -> the Tune of the inverse ratio */
	u8 ratio_fine[128];                /* Tune in Ratios -> Fine steps from the semitones + FINE_BIAS */
};
extern const struct import_tab import_tab;

enum {
	ARGON = 0x18, COBALT = 0x19, CARBON = 0x1D,
	FLAG_LAYOUT = 1,                   /* Iron's 2026-11-04 layout (Distortion, Free Run, the layout bit) */
	FLAG_ARGON = 2,                    /* convert Argon files */
	FLAG_PARAM_B = 4,                  /* Iron's Param B mod destinations */
	N_CARBON_CORES = 56, N_COBALT_ALGS = 40,
	MOD_SLOTS = 0x68, N_SLOTS = 8, EMPTY = 0x7F, DEPTH_ZERO = 63,
	TRANSFORM_ZERO = 63,               /* Carbon LFO Transform: 63 shows as 0, the plain waveform */
	FINE_ZERO = 63, FINE_BIAS = 16,
};

/* Iron's layout, in a saved record */
enum {
	SYNC_BITS = 0x07, SCALING_BIT = 0x08, LAYOUT_BIT = 0x10, TUNE_MODE_BIT = 0x20,   /* +0x27 */
	FREE_RUN_BIT = 0x40, TYPE_BIT_SHIFT = 4,                                         /* +0x65 */
};

/* Mod destinations: Carbon's numbers for Cobalt's */
enum {
	DEST_OSC1_LEVEL = 3, DEST_OSC2_LEVEL = 4, DEST_OSC1_PITCH = 5, DEST_PARAM_B = 61,
	COBALT_MIX = 2, COBALT_OSC1_B = 3, COBALT_OSC2_B = 4,
	COBALT_LFO_LAST = 15,              /* 5-15: pitches and LFO Rate/Shape/Depth, the same on both */
	COBALT_LAST = 54,                  /* 16-54: Filter Cutoff ... FX3 F, 3 later on Carbon */
	CARBON_SHIFT = 3,                  /* Carbon has LFO1-3 Transform at 16-18 */
};

/* Argon's oscillators and mod slots */
enum {
	FIRST_BANK_TYPE = 96, LAST_BANK = 35, TYPE_PWM = 132, TYPE_CLOCKED = 133,
	BANK_PWM = 123, BANK_SPARE = 127,  /* Osc2's bank 123-126 are the extras; 127 plays Clocked Noise */
	ARGON_LAST_SOURCE = 10,            /* no LFO3: sources after LFO2 are 1 lower than Carbon's */
	ARGON_OSC2_PITCH = 4, ARGON_OSC_MOD = 5, ARGON_OSC1_PITCH = 33,
	DEST_CLEAR = 0xFF, DEST_MIX = 0xFE,
	ARGON_FIRST_FILTER = 38, ARGON_LAST_FILTER = 7,
	LFO3_DEPTH = 127, LFO3_RATE = 30,  /* Carbon's usual values: nothing routes LFO3 in an Argon patch */
	LFO2_KEYED = 64,                   /* Argon's LFO2 Rate from here on follows the note */
	SYNC_ON = 64,
};

/* Carbon LFO Shape for each Cobalt waveform. Cobalt picks one of 7 waveforms by Shape / 18 (sine,
 * triangle, square, ramp up, ramp down, stepped S&H with a short slew, S&H gliding linearly to each new
 * value), Carbon one of 15 by Shape / 9. These are Sine-Saw, Tri Vari, Sqr Leaky, Ramp> Shaped, Ramp<
 * Shaped, S+H Ramped and S+H Slewed, which at Transform 0 render the same waveforms, each given as the
 * middle of its range (S+H Slewed has only 126). */
const u8 import_shapes[7] = {4, 22, 58, 67, 94, 121, 126};

/* XCore for each Argon Osc Mode: Phase Mod, Ring Mod, Amp Mod, Hard Sync, Wind Sync, Shaper, Inverter, Sync
 * RM. Ring Mod and Amp Mod are XCore 0 with the oscillators swapped. */
const u8 import_xcores[8] = {6, 0, 0, 7, 8, 9, 10, 11};

static u8 lfo_shape(u8 v)
{
	unsigned k = v / 18;
	return import_shapes[k > 6 ? 6 : k];
}

/* Cobalt and Argon LFO Mode 0-84 (Retrig 0-41, Free 42-83, Sngl 84) -> Carbon's 2-bit Mode (0 Retrig, 1 Free,
 * 2 Sngl) */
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

/* Cutoff Scaling: Cobalt and Argon's Legacy, Relative, Bipolar -> Carbon's Relative, Bipolar */
static u8 cutoff_scaling(u8 v)
{
	return v >= 2 ? 1 : 0;
}

static u8 clamp7(int v)
{
	return v < 0 ? 0 : v > 127 ? 127 : (u8)v;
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

/* The panel can't show or edit a pair its table doesn't allow */
static int pair_allowed(u8 source, u8 dest)
{
	return dest < N_DESTS && source < 12 && import_tab.pairs[dest][source >> 3] >> (source & 7) & 1;
}

/* The second half of a Mix slot: the same source on the other oscillator's Level, with the opposite depth, in
 * a free slot if there is one, so that the modulation still moves the balance between the oscillators. */
static void add_mix_slots(u8 *r, const int *mix, int n_mix, u8 dest)
{
	for (int m = 0; m < n_mix; m++) {
		const u8 *from = r + MOD_SLOTS + 3 * mix[m];
		for (int i = 0; i < N_SLOTS; i++) {
			u8 *slot = r + MOD_SLOTS + 3 * i;
			if (!slot_empty(slot))
				continue;
			int depth = 2 * DEPTH_ZERO - from[2];
			slot[0] = from[0];
			slot[1] = dest;
			slot[2] = depth < 0 ? 0 : depth;
			break;
		}
	}
}

/* The mod matrix: 8 slots of Source, Dest, Depth. Sources are the same on both models. Mix becomes
 * Osc2 Level, plus Osc1 Level with the opposite depth where a slot is free. Param B goes to Iron's own
 * destinations, or is cleared on a build without them. */
static void cobalt_mod_matrix(u8 *r)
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
		} else if ((d == COBALT_OSC1_B || d == COBALT_OSC2_B) && import_tab.flags & FLAG_PARAM_B) {
			slot[1] = DEST_PARAM_B + d - COBALT_OSC1_B;
		} else if (d == COBALT_OSC1_B || d == COBALT_OSC2_B || d > COBALT_LAST) {
			clear_slot(slot);
		} else if (d > COBALT_LFO_LAST) {
			slot[1] = d + CARBON_SHIFT;
		}
		if (!slot_empty(slot) && !pair_allowed(slot[0], slot[1]))
			clear_slot(slot);
	}
	add_mix_slots(r, mix, n_mix, DEST_OSC1_LEVEL);
}

/* A stock record's Free Run and Cutoff Scaling in Iron's places. On a Carbon record this is the synth's own
 * am_convert (glue/argon_master.c), which would do the same when the patch is loaded. */
static void iron_layout(u8 *r)
{
	r[0x27] = (u8)((r[0x27] & SYNC_BITS) | LAYOUT_BIT | (r[0x63] ? SCALING_BIT : 0));
	r[0x63] = 0;
}

static void carbon_import(u8 *r)
{
	if (r[0x27] & LAYOUT_BIT)          /* already Iron's: an export from this app, say */
		return;
	if (!(r[0x65] & FREE_RUN_BIT) && r[0x02] == 1) {
		r[0x65] |= FREE_RUN_BIT;
		r[0x02] = 0;
	}
	iron_layout(r);
}

static void cobalt_import(u8 *r)
{
	/* oscillators: Alg -> Core 56-95, Param B -> Iron's +0x66/+0x67, Mix -> the two Levels, XMod and
	 * XCore off (a plain sum) */
	for (int o = 0; o < 2; o++) {
		u8 alg = r[0x31 + o];
		r[0x31 + o] = N_CARBON_CORES + (alg < N_COBALT_ALGS ? alg : N_COBALT_ALGS - 1);
	}
	r[0x66] = r[0x09];
	r[0x67] = r[0x0A];
	u8 mix = r[0x08] & 0x7F;
	r[0x09] = import_tab.level[0][mix];
	r[0x0A] = import_tab.level[1][mix];
	r[0x08] = 0;
	r[0x65] = 0;
	if (import_tab.flags & FLAG_LAYOUT) {          /* Cobalt's Free Run (+0x02, 0 / 1) */
		r[0x65] = r[0x02] ? FREE_RUN_BIT : 0;
		r[0x02] = 0;
	}

	/* filter: Type renumbered, Morph is Warp (+0x17, unchanged) */
	r[0x33] = filter_type(r[0x33]);
	r[0x63] = cutoff_scaling(r[0x63]);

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

	cobalt_mod_matrix(r);
	if (import_tab.flags & FLAG_LAYOUT)
		iron_layout(r);
}

/* Argon's Osc1 and Osc2 Bank -> Iron's oscillator type. Argon's setters keep Bank 1 to 0-35; Bank 2 plays bank
 * 35 from 36 to 122. */
static int argon_type(u8 bank)
{
	if (bank == BANK_SPARE)
		return TYPE_CLOCKED;
	if (bank >= BANK_PWM)
		return TYPE_PWM + bank - BANK_PWM;
	return FIRST_BANK_TYPE + (bank > LAST_BANK ? LAST_BANK : bank);
}

/* The lowest Param B that picks a WavMod (Iron reads Param B * 33 >> 7) */
static u8 param_b(u8 wavmod)
{
	return (u8)(((wavmod > 32 ? 32 : wavmod) * 128 + 32) / 33);
}

/* The mod matrix. In Ratios, Argon's Osc2 follows Osc1 and ignores its own pitch modulation; so does Iron's
 * Osc2, but there it's Argon's Osc1 that is Iron's Osc2, so Osc1 Pitch goes to Iron's Osc1 (which is the one
 * that moves both). */
static void argon_mod_matrix(u8 *r, int ratios)
{
	int mix[N_SLOTS], n_mix = 0;
	for (int i = 0; i < N_SLOTS; i++) {
		u8 *slot = r + MOD_SLOTS + 3 * i;
		if (slot_empty(slot)) {
			clear_slot(slot);
			continue;
		}
		u8 s = slot[0], d = slot[1];
		u8 to = d < sizeof import_tab.dest ? import_tab.dest[d] : DEST_CLEAR;
		if (ratios && d == ARGON_OSC2_PITCH)
			to = DEST_CLEAR;
		if (ratios && d == ARGON_OSC1_PITCH)
			to = DEST_OSC1_PITCH;
		if (s > ARGON_LAST_SOURCE || to == DEST_CLEAR) {
			clear_slot(slot);
			continue;
		}
		slot[0] = s < 2 ? s : s + 1;
		if (to == DEST_MIX) {          /* more Mix is more of Argon's Osc2, which is Iron's Osc1 */
			slot[1] = DEST_OSC1_LEVEL;
			mix[n_mix++] = i;
		} else {
			slot[1] = to;
		}
		if (!pair_allowed(slot[0], slot[1]))
			clear_slot(slot);
	}
	add_mix_slots(r, mix, n_mix, DEST_OSC2_LEVEL);
}

/* An Argon record, into Iron's layout. Argon's OscMod changes Osc1 and Mix adds Osc2; Iron's XCore changes
 * Osc2 and Level 1 adds Osc1. So the two oscillators swap: Argon's Osc1 is Iron's Osc2. */
static void argon_import(u8 *r)
{
	const struct import_tab *t = &import_tab;
	u8 a[128];
	for (int i = 0; i < 128; i++)
		a[i] = r[i] &= 0x7F;
	int ratios = a[0x62] != 0;

	/* OscMod: Phase Mod at nothing is a plain sum, which XCore 0 does for much less of the slave's time */
	int mode = a[0x0B] >> 4, routed = 0;
	for (int i = 0; i < N_SLOTS; i++) {
		const u8 *slot = a + MOD_SLOTS + 3 * i;
		if (!slot_empty(slot) && slot[1] == ARGON_OSC_MOD)
			routed = 1;
	}
	u8 xcore = import_xcores[mode];
	if (mode == 0 && a[0x09] == 0 && !routed)
		xcore = 0;
	r[0x08] = mode == 2 ? t->xmod_amp[a[0x09]] : t->xmod[a[0x09]];

	/* oscillators */
	int type1 = argon_type(a[0x32]), type2 = argon_type(a[0x31] > LAST_BANK ? LAST_BANK : a[0x31]);
	r[0x31] = type1 & 0x7F;
	r[0x32] = type2 & 0x7F;
	r[0x65] = (u8)(xcore | (type1 >> 7) << TYPE_BIT_SHIFT | (type2 >> 7) << (TYPE_BIT_SHIFT + 1)
	               | (a[0x63] ? FREE_RUN_BIT : 0));
	r[0x06] = a[0x07];
	r[0x07] = a[0x06];
	r[0x66] = param_b(a[0x5F]);
	r[0x67] = param_b(a[0x5E]);
	r[0x09] = t->argon_level[1][a[0x08]];
	r[0x0A] = t->argon_level[0][a[0x08]];
	r[0x63] = a[0x0A];                 /* Spread: the same table on both */

	/* tuning. In Ratios, Argon's Osc2 is Osc1 x ratio. Iron's Osc2 (Argon's Osc1) can only follow Iron's Osc1,
	 * so that gets the upper pitch and Osc2 the inverse ratio. */
	if (ratios) {
		int semis = t->semis[a[0x03]] + t->semis[a[0x14]] - 48;
		r[0x03] = t->tune[semis < -24 ? 0 : semis > 24 ? 48 : semis + 24];
		r[0x04] = clamp7(a[0x04] + a[0x15] - FINE_ZERO + t->ratio_fine[a[0x14]] - FINE_BIAS);
		r[0x14] = t->ratio_inverse[a[0x14]];
		r[0x15] = clamp7(2 * FINE_ZERO - a[0x15]);
	} else {
		r[0x03] = a[0x14];
		r[0x04] = a[0x15];
		r[0x14] = a[0x03];
		r[0x15] = a[0x04];
	}

	/* filter and envelope: Distortion (+0x02) and Morph (+0x17) are where Iron has them */
	r[0x33] = ARGON_FIRST_FILTER + (a[0x33] > ARGON_LAST_FILTER ? ARGON_LAST_FILTER : a[0x33]);
	r[0x1C] = t->aeg[a[0x1C]];

	/* LFOs: Argon has two, each morphing through its waves, with Rate on its own curve. Sync is a byte each,
	 * and LFO2 divides its range twice as finely. From 64 LFO2 follows the note, Sync or not. */
	int sync1 = a[0x27] >= SYNC_ON, sync2 = a[0x28] >= SYNC_ON && a[0x23] < LFO2_KEYED;
	r[0x1A] = sync1 ? a[0x1A] : t->rate[0][a[0x1A]];
	r[0x23] = sync2 ? (u8)(a[0x23] * 2) : t->rate[1][a[0x23]];
	r[0x1D] = t->shape[a[0x1D]];
	r[0x26] = t->shape[a[0x26]];
	r[0x2A] = t->transform[a[0x1D]];
	r[0x2B] = t->transform[a[0x26]];
	r[0x28] = lfo_mode(a[0x2A]) | lfo_mode(a[0x2B]) << 2;
	r[0x27] = (u8)(sync1 | sync2 << 1 | (cutoff_scaling(a[0x65]) ? SCALING_BIT : 0) | LAYOUT_BIT
	               | (ratios ? TUNE_MODE_BIT : 0));
	r[0x0B] = LFO3_DEPTH;
	r[0x60] = LFO3_RATE;
	r[0x61] = 0;
	r[0x64] = TRANSFORM_ZERO;

	/* the tail, in Carbon's places */
	r[0x5E] = a[0x60];                 /* Voice Width */
	r[0x5F] = a[0x61];                 /* Linked Sequence */
	r[0x62] = a[0x64];                 /* Vintage */

	argon_mod_matrix(r, ratios);
}

void patch_import(u8 *d)
{
	if (d[0] != 0xF0 || d[1] != 0x00 || d[2] != 0x21 || d[3] != 0x07 || d[5] != 0x02 || d[136] != 0xF7)
		return;
	u8 *r = d + 8;                     /* the 128-byte record */
	switch (d[4]) {
	case CARBON:
		if (import_tab.flags & FLAG_LAYOUT)
			carbon_import(r);
		break;
	case COBALT:
		d[4] = CARBON;
		cobalt_import(r);
		break;
	case ARGON:
		if (import_tab.flags & FLAG_ARGON) {
			d[4] = CARBON;
			argon_import(r);
		}
		break;
	default:
		break;
	}
}
