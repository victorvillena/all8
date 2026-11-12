#!/usr/bin/env python3
"""Build Iron: a Carbon8 1.1 firmware set with the 40 Cobalt8 2.1 oscillator algorithms and the
Argon8 3.2 oscillators (36 wavetable banks, PWM and three noises) as extra oscillator types, and the four
Cobalt filters Carbon lacks and Argon's eight filters as extra filter types.

Cores 0-55 stay Carbon's own. Cores 56-95 are Cobalt's algorithms in Cobalt's order (VA Sweep ...
Filt Noise). Each oscillator's Contour drives the algorithm's Param A, and a new "Param B" per
oscillator (patch +0x66 / +0x67, parameter IDs 0xB4 / 0xB7) drives Param B. Carbon's Level, XMod,
XCore, Drift, mod matrix and filters apply to Cobalt cores as they do to Carbon's.

Types 96-131 are Argon's wavetable banks 0-35 (VA ... Retro 2). Contour is Argon's Wave (it crossfades
the bank's 5 waves) and Param B picks Argon's WavMod (0-127 over its 33 values, shown by name).
Types 132-135 are Argon's PWM, Clocked Noise, Sine Noise and Square Noise (Argon has them on osc 2 only);
Contour is Argon's Wave for them too, and Param B is the WavMod of Square Noise's square. A type
above 127 can't be one 7-bit patch byte: patches keep bit 7 of each oscillator's type in XCore's byte
(+0x65 bit 4 = Osc1, bit 5 = Osc2), the panel sends it as IDs 0xDA / 0xDB before the type, and MIDI
carries types above 127 as NRPN 36:15 / 36:16 (CC 6 = bit 7, CC 38 = bits 0-6; CC 62 / 63 still select
0-127).

XCore 6-11 are Argon's OscMod modes, on every oscillator type: Phase Mod, Hard Sync, Wind Sync, Poly
Shaper (Argon's "Shaper"), Inverter and Sync RM. As Carbon's XCore modes do, they change Osc2 (Argon's
Osc1), with XMod as Argon's OscMod amount; Osc1 is the modulator or the sync source (Argon's Osc2) and is
added by its Level. Argon's Ring Mod and Amp Mod are XCore 0 (RM) with the oscillators swapped.

Filter types 0-33 stay Carbon's own. Types 34-37 are Cobalt's Reso LP, Balanced LP, Balanced HP and
Balanced Phase (Cobalt types 0-3). Types 38-45 are Argon's Standard, Standard Notch, Classic, Classic
Notch, Ladder, Ladder Hybrid, Ladder Phaser and Sallen-Key (Argon types 0-7), with Warp as Argon's Morph and
a new Distortion parameter (patch +0x02, ID 0xC1, Filter menu, Patch+Warp, NRPN 36:17): Argon's drive into
the ladders and the Sallen-Key, and its Distortion stage after Standard and Classic. Distortion is mod
destination 59 (after Filter Warp in the Dest list; Carbon's per-destination tables grow to 63 entries
on all three processors, with Spread's and Param B's). Free Run, which held
+0x02, is bit 6 of XCore's byte +0x65 now (ID 0xC3 as before); a patch with +0x02 = 1 and that bit clear (a
stock Carbon patch with Free Run on) loads as Free Run on, Distortion 0. Cutoff, Reso, Warp, their mod
destinations, key tracking, Cutoff Scaling and Vintage drive types 34-45 as on Carbon's types.

Cutoff Scaling is bit 3 of the LFO Syncs' byte +0x27 (ID 0xC5 as before), and +0x27 bit 4 marks a record as
being in Iron's layout. Patch apply converts a record without that bit (stock, or from an older Iron): Cutoff
Scaling and Free Run go to their bits, and +0x63 becomes 0.

Patch byte +0x63 is Argon's Spread (ID 0xC2, 0-127, Osc menu after XMod, Patch+Level1, NRPN 36:18, mod destination
60 "Osc Spread"), on every oscillator type and XCore: a second instance of both oscillators at t0[Spread] times
the pitch, averaged with the first per pair, as on Argon. 1-63 detune, 64-127 are 8 intervals.

Osc2 Tune Mode is Argon's (bit 5 of +0x27, ID 0xBF as Spread has Argon's 0xC2, Osc2 menu after Fine, NRPN 36:19),
on every oscillator type: Semitones is Carbon's own tuning, and in Ratios Osc2 follows Osc1's pitch at a ratio that
Tune picks (x0.25-x4, x1 at 64), with Fine on top; Osc2's own pitch modulation has no effect.

Param B is mod destinations 61 "Osc1 Param B" and 62 "Osc2 Param B" (after each Contour in the Dest list), for the
Cobalt algorithms, which take the modulation as they do on Cobalt. It has no effect on Argon's types: a WavMod is a
table build, so it stays the one Param B picks. Nor on Carbon's Cores, which have no Param B.

How it works (details in NOTES.md, "Cobalt oscillators on Carbon"):
  slave   The Cobalt algorithms (0x416B44-0x439490 of the Cobalt slave) and their tables are copied
          into free flash unchanged except for 578 literal words: Cobalt RAM globals are pointed at a
          small "Cobalt view" in free RAM, flash tables at their copies, and four libgcc helpers at
          Carbon's identical copies. The glue (tools/glue/cobalt_glue.c) fills that view from Carbon's
          oscillator state, runs the algorithm at 48 kHz and upsamples it into Carbon's 96 kHz buffer.
          Hooks: the render dispatcher, the Core loader, the parameter setter (IDs 0xB4/0xB7), the
          Core clamps, and the patch offset -> ID table.
          Filters: Cobalt's filter engine for types 0-3 (0x43A648) is copied the same way with its
          two tables. Carbon's dispatch for types > 7 goes to the glue, which decimates each voice's
          96 kHz buffer to 48 kHz and runs the engine for types 34-37 (Carbon's own wrapper for the
          rest). The Type clamp goes up to 37.
          Argon filters (tools/glue/argon_filter.c, NOTES.md "Argon filters on Iron"): Argon's six filter
          algorithms and its Distortion stage ported to C, run on the 96 kHz voice buffers, with Carbon's
          own filter front end (cutoff smoother, AftT, Vintage, envelope, key tracking, mod destinations)
          in C; Argon's coefficient and gain tables copied. The dispatch for types > 7 goes to the glue,
          which hands types below 38 on to the Cobalt glue. Type clamp 45. Distortion (0xC1) sets +0x02;
          Free Run (0xC3, or XCore's bit 6) is kept by the Argon oscillator glue for the note-on test.
          Argon (NOTES.md, "Argon oscillators on Carbon"): its bank renderer, WavMod and mip builder
          (154 functions) are copied with their tables (250 KB) and 359 literal words relocated. The
          glue (tools/glue/argon_glue.c) takes the builder's level outputs into a 12 KB-per-wave
          layout, reads them at 96 kHz the way Argon does, and keeps the types' bit 7. The PWM and
          noises are Argon's generators ported to C (tools/glue/argon_x2.h). The Core
          loader, setter and render hooks above go through it.
          OscMod (tools/glue/oscmod_glue.c, NOTES.md "Argon OscMod on Iron"): osc 2's render calls in
          the block function go through the glue, which applies XCore 6-11 to the rendered buffer
          (a per-voice history of osc 2 read at a moving or jumping position plays it at any phase).
          Hooks: the block function's entry, the note-on reset's callers, the dispatcher's pitch setup
          (Hard / Wind Sync play osc 2 at 1-6 times its pitch); XCore clamp raised to 11.
          Spread (same glue, NOTES.md "Argon Spread on Iron"): the pitch stub gives the dispatcher a second state,
          and Cobalt's and the extras' glue a second set, for the second instances, which om_render2 renders
          during osc 2's pass; osc 1's render call goes through om_render1 for its contour. XCore 0-3 run in
          the glue on both pairs, and a stub at the combine's XCore read then asks for a plain sum. There's only
          time for four pairs a block, so with Spread on silent voices don't render and sounding ones share that.
          Osc2 Tune Mode (same glue): a stub after the last multiply of the pitch setup hands the pitch to om_final,
          which notes osc 1's and in Ratios replaces osc 2's. Argon's ratio table is in the copied data.
          Argon's wave slots 8, 9 moved to the part of Carbon's mip pool it doesn't use, which is the RAM for all this.
          Param B's modulation (cobalt_glue.c, NOTES.md "Param B as a mod destination"): the view gets the routed slot's
          mod in its slot 0 on each render, and turns on Cobalt's own Param B mod flags and modulated ratios.
          Filter sleep (tools/glue/filter_sleep.h, NOTES.md "Filter sleep"): a voice whose amp envelope is shut and
          whose filter has come to rest doesn't run its filter, only the control state the engine keeps moving.
          sub_plan publishes the envelope test; Carbon's two wrappers call their engines through shims (the four
          engine literals), and the Cobalt and Argon loops in their glue do the same per voice.
          Silent voices in the block function (same glue, NOTES.md "Silent voices in the block function"): osc 1's
          copy is skipped by a stub and osc 2's voice body by bf_voice, the note-on handling at its tail still runs,
          and om_skip_voice moves on the XCore 4 / 5 phase; XCore 2's filter has to be at rest first.
          The block function's loops (tools/glue/block_glue.c, NOTES.md "The block function's loops, rebuilt"): osc 2's
          voice body (XMod and Level modulation, XCore 5's contour, the render call, the combine) runs in the glue, bit
          for bit as stock; its head calls bf_voice and goes to its tail. The glue is in the stock SVF engine's room.
  master  Core clamps raised to 127; ID 0xB4 stores +0x66 (0xB7 already stores +0x67); both are
          readable through the parameter getter; patch loads apply +0x66 like any other byte.
          Filter Type clamp raised to 45. XCore clamp raised to 11. ID 0xC1 stores +0x02, ID 0xC3 bit 6
          of +0x65 (XCore edits and patch loads keep it); patch apply converts a stock Free Run (glue
          am_apply, and the multi's part loader); the last-value getter follows; mutate leaves +0x65 alone.
          ID 0xC5 stores bit 3 of +0x27; panel edits of ID 0x34 keep bits 3-6 (am_cc_in), and a panel edit of
          ID 0xBF becomes ID 0x34 with bit 5 changed, as a slave takes ID 0xBF for the mod wheel. ID 0xC2 stores +0x63.
          Argon (tools/glue/argon_master.c): IDs 0xDA / 0xDB set the type bits in +0x65 and go on
          to the slaves; XCore edits keep them; previews of types 96-135 come from Argon's panel table,
          through Argon's panel WavMod (copied) when Param B sets one on a bank; PWM's is a pulse.
  panel   Type range 0-135 with Cobalt's and Argon's names; "Param B" entries in the Osc1/Osc2 menus; IDs
          0xB4/0xB7 handled like an ordinary 0-127 parameter everywhere the panel switches on IDs;
          Patch+Contour1 / Patch+Contour2 turn Param B of Osc1 / Osc2, showing the waveform as Contour
          does. Param B goes out and comes in over
          MIDI as NRPN 36:13 / 36:14 (value in CC 38), and is among the parameters sent to a connected
          editor.
          XCore range 0-11 with the OscMod modes' names.
          Filter Type range 0-45 with Cobalt's and Argon's names; the filter graph draws types 34-45 with
          Cobalt's and Argon's own curve renderers. Distortion record in the Filter menu (after Warp),
          and Patch+Warp turns Distortion; every ID switch reads Free Run from bit 6 of +0x65 and XCore
          from bits 0-3 (the setter's stores are put back by ap_setter), the knob handler too.
          ap_setter splits a patch's ID 0x34 into the LFO Syncs and Cutoff Scaling, which stays at +0x63
          of the panel's copy, as it does on the slaves (ar_setter). So Spread is a RAM byte here (SPREAD_RAM),
          with cases of its own in the ID switches; Patch+Level1 turns it, and ap_format names the intervals.
          Osc2 Tune Mode comes out of ID 0x34 the same way into a RAM byte of its own (TUNE_MODE_RAM).
          Argon (tools/glue/argon_panel.c): the panel keeps 8-bit types; hooks on the queue to the
          master, the setter, MIDI out and the value text convert them (see the glue). The answer to the
          editor's state request is put in a saved record's layout, with Spread and Osc2 Tune Mode.

Multi (replaces the sequencer; leave it out with --no-multi). Details in NOTES.md, "Multi":
  A multi puts patch A on slave 1 (voices 0, 2, 4, 6) and patch B on slave 2 (voices 1, 3, 5, 7), with
  a mode (Stack, Note split, Velo split, Alternating) and split points. Multis live in the sequence
  slots (Load/Save/Init Seq become Load/Save/Init Multi); the Seq menu becomes the Multi menu (Multi,
  Part, Patch A, Patch B, Mode, Split Note, Split Velo, FX, Arp Part). "Multi" (also Play) turns the multi
  on or off; loading a multi turns it on and loading a patch turns it off. "Part" picks which part the
  edit buffer and the panel's edits address; "FX" picks the part whose FX (one chain on the master,
  after the mix) are heard; "Arp Part" (Both, A, B) gives the arpeggiator one part, leaving the other
  part's keys to play it directly. Each part keeps its patch's Voice Mode and Glide on its 4 voices (Unison 8 as
  Unison 4), while the master itself stays in Poly.
  master  tools/glue/multi_master.c: hooks on note on/off, the voice mode setter, the parameter
          send to the slaves, the parameter receive from the panel and the patch apply; the
          sequence load, save, init, boot load and linked-sequence calls and the save-patch pack
          repointed; for Arp Part, hooks on the arpeggiator's key add and remove, and the key handler's
          sustain calls repointed.
  panel   tools/glue/multi_panel.c: nine new records in the Seq menu; hooks on the encoder, the
          value text, the parameter setter and the LED setter; Seq strings renamed to Multi; Play
          turns the multi on or off and its LED shows it; Record (Shift+Play on the 8M) switches Part
          between A and B; Shift+Play does nothing elsewhere. A connected editor gets and sets the multi settings as NRPN 37:0-37:9 and 37:12 (link IDs 0xD0-0xD9 and 0xDC, value in CC 38).

The panel boots as IRON8 (8M, 8X on those units) over "Carbon+Cobalt+Argon v1.1", through boot_screen.py, which can
change that on the built set.

Usage:
  iron.py build [--no-multi] <Carbon8 1.1 syx dir> <Cobalt8 2.1 syx dir> <Argon8 3.2 syx dir> <out dir>
  iron.py cores
  iron.py filters
"""
import argparse
import hashlib
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot_screen  # noqa: E402
import modal_fw  # noqa: E402
import thumb  # noqa: E402
from thumb import Asm  # noqa: E402

BASE = modal_fw.LOAD_ADDRESS
CARBON_DEV = 0x1D
PAGE = 512

SHA256 = {
    ("carbon", "panel"): "64c179fb654ad5b61bc99e681e27962da139ae7e4dbe2e573ae3ca42362434c6",
    ("carbon", "master"): "c87014f99e61df90d868ac16b33c7beb0c922772e75f6673525ea53a6d18a368",
    ("carbon", "slave"): "52e8420742d18482e25edc8bff1f4c83be6808d2cf57c6c5ec3c9139921a70bb",
    ("cobalt", "panel"): "2bf96abfc7114188416900ede3102a58eae56385d034258c68919a68040bce7a",
    ("cobalt", "master"): "916b66a848e74231465d85e16077d330ef28dc26decfa1f68a8be8ebaa88115f",
    ("cobalt", "slave"): "cebc71da42281624cdaeab2efb7a2eb1e05ca4f6349b48a0da8582ac5676b915",
    ("argon", "panel"): "d0919b01df9e203b068e2d7576a7f1016552ea8c33d5e0585475ed03d56f7d4e",
    ("argon", "master"): "c2c6e8f46ecc8d8b9a43017691eddbe8c07e4f4c006e0ed8b7b7926aa519f701",
    ("argon", "slave"): "31bf0dd43de5c4b6d5087ca7164923fb10e00bfa9d8a419531978a7c412c7f16",
}
FILES = {"carbon": "Carbon8_{}_1-1.syx", "cobalt": "Cobalt8_{}_2-1.syx", "argon": "Argon8_{}_3-2.syx"}
TARGET = {"panel": 0, "master": 1, "slave": 2}
BOOT_NAME, BOOT_SUBTITLE = "IRON", "Carbon+Cobalt+Argon"

N_CARBON_CORES = 56
COBALT_NAMES = [
    "VA Sweep", "VA Crushed", "Spread Saw", "Spread Sqr", "Spread Tri", "PWM", "PWM Dual", "PWM Tri Sqr",
    "PWM Saw Erase", "PWM Tri Pinch", "H-Sync Saw", "H-Sync Sqr", "H-Sync Tri", "Fractal Saw", "Fractal Sqr",
    "Fractal Tri", "Reverse Saw", "Reverse Sqr", "Reverse Tri", "Wind Amp Sync", "Metal Saw", "Metal Sqr",
    "Metal Tri", "RM Saw", "RM Sqr", "RM Tri", "RM Tri Sqr", "RM Saw Sqr", "RM Saw Tri", "FM Saw Squ",
    "FM Squ Squ", "FM Tri Squ", "Noise AM Saw", "Noise AM Squ", "Noise AM Tri", "Chaos Saw", "Chaos Sqr",
    "Chaos Tri", "Fold Tri", "Filt Noise",
]
N_CORES = N_CARBON_CORES + len(COBALT_NAMES)
FIRST_ARGON = N_CORES                      # types 96-131: Argon banks 0-35
N_ARGON_BANKS = 36
ARGON_X2_NAMES = ["PWM", "Clocked Noise", "Sine Noise", "Square Noise"]   # Argon's osc 2 extras: types 132-135
FIRST_X2 = FIRST_ARGON + N_ARGON_BANKS     # 132
N_TYPES = FIRST_X2 + len(ARGON_X2_NAMES)   # 136
MAX_TYPE = N_TYPES - 1                     # 135
ID_TYPE_HI = (0xDA, 0xDB)                  # osc 1 / osc 2 type bit 7 (value 0/1), sent before the type
ID_XCORE = 0xC6                            # XCore, patch +0x65
XCORE_HI_BITS = 0x30                       # patch +0x65 bits 4 / 5: osc 1 / osc 2 type bit 7
XCORE_NAMES = ["RM", "Min", "Mod LP", "Shaper", "RM Single", "Contour Single",       # Carbon's 0-5
               "Phase Mod", "Hard Sync", "Wind Sync", "Poly Shaper", "Inverter", "Sync RM"]   # Argon's OscMod
MAX_XCORE = len(XCORE_NAMES) - 1           # 11
NRPN_TYPE = ((0x24, 15), (0x24, 16))       # osc 1 / osc 2 type above 127 on MIDI: CC 6 = bit 7, CC 38 = bits 0-6
ARGON_BANK_NAMES = [
    "VA", "002 1", "002 2", "002 3", "002 4", "Retro", "Math", "Formant", "Terrain", "Peaks", "Complex 1",
    "Complex 2", "Harmonic 1", "Harmonic 2", "Jumble", "Perc", "Reso 1", "Reso 2", "Sweep", "Fold 1", "Fold 2",
    "Fold 3", "Min", "Chaos", "Chew", "Grit", "Gnar", "Wicked", "Transient", "Feedback", "FM Organ", "Metal",
    "Fat", "Filter", "Vsync", "Retro 2",
]
ARGON_WAVMODS = [                          # Argon's WavMod values 0-32 (Param B 0-127 maps onto them)
    "Off", "Derez 1", "Derez 2", "Derez 3", "Crush 1", "Crush 2", "Resample 1", "Resample 2", "Resample 3",
    "Simplify 1", "Simplify 2", "Dual Rect 1", "Dual Rect 2", "Tri Fold", "Sine Fold", "Shaper 1", "Shaper 2",
    "Shaper 3", "Cubic PS", "Scrunch PS", "SineReadPS", "Ror PS", "Rubber", "WinAmpSyn", "Reso Sync", "HalfRect",
    "HalfRectInv", "Shaped RM", "Symm Signs", "Mirror", "Half Rev", "Digital Wrap", "Sign Sub",
]
ID_DIST = 0xC1                             # Distortion (Argon filters), patch +0x02; unused by Carbon 1.1
OFF_DIST = 0x02
# Distortion as mod destination 59. Carbon's destinations are 0-57 and 58 is "-" (no destination: the
# panel lists it first, the slave's mod engine skips it); its per-destination tables have 59 entries.
# Spread (60) and Param B (61, 62) follow it.
DEST_DIST = 0x3B
N_DESTS = 0x3B                             # Carbon's entries per destination table
NRPN_DIST = (0x24, 17)                     # (MSB, LSB) on MIDI out and in
# Spread: Argon's second oscillator pair at a pitch ratio. Patch +0x63 in records; the panel's and the slaves'
# copies keep Cutoff Scaling there, so it has a RAM byte on the panel and a glue variable on the slaves
ID_SPREAD = 0xC2                           # Argon's Osc2 Tune Mode; unused by Carbon 1.1
OFF_SPREAD = 0x63
DEST_SPREAD = 0x3C                         # mod destination 60 (Argon's 0x1F, "Osc Spread")
DEST_PARAM_B = (0x3D, 0x3E)                # mod destinations 61, 62: osc 1, osc 2 (Cobalt's 3, 4, "Osc1 B" / "Osc2 B")
EXTRA_DESTS = 4                            # Distortion, Spread, Param B 1 and 2
NRPN_SPREAD = (0x24, 18)
SPREAD_INTERVALS = ["Maj 3rd", "4th", "5th", "Oct", "Oct 5th", "5th-", "Oct-", "Oct--"]   # 64-71, ... 120-127
# Osc2 Tune Mode: Argon's Semitones / Ratios. A bit of +0x27 in records; the panel keeps it in a RAM byte and the
# slaves in a glue variable, as they keep +0x27 for the Syncs
ID_TUNE_MODE = 0xBF                        # panel to master only (Argon's 0xC2 is Spread here): to a slave it's the
                                           # mod wheel, so am_cc_in sends the edit on as ID 0x34 with bit 5 changed
TUNE_MODE_BIT = 0x20
NRPN_TUNE_MODE = (0x24, 19)
TUNE_MODE_NAMES = ["Semitones", "Ratios"]
ID_FREE_RUN = 0xC3                         # Free Run: was patch +0x02, now bit 6 of +0x65
FREE_RUN_BIT = 0x40
OFF_LFO_SYNC = 0x27                        # bits 0-2: LFO1/2/3 Sync (ID 0x34); 3: Cutoff Scaling; 4: LAYOUT_BIT;
                                           # 5: Osc2 Tune Mode
ID_LFO_SYNC = 0x34
LFO_SYNC_BITS = 0x07
ID_CUTOFF_SCALING = 0xC5                   # Cutoff Scaling: was patch +0x63, now bit 3 of +0x27
CUTOFF_SCALING_BIT = 0x08
ID_PARAM_B = (0xB4, 0xB7)                  # osc 1, osc 2
OFF_PARAM_B = (0x66, 0x67)
NRPN_PARAM_B = ((0x24, 13), (0x24, 14))    # (MSB, LSB) on MIDI out and in; unused by Carbon 1.1
PREVIEW_MAGIC = 0xC0BA1709                 # master: preview scratch RAM has been cleared

N_CARBON_FILTERS = 34
COBALT_FILTERS = ["Reso LP", "Balanced LP", "Balanced HP", "Balanced Phase"]   # Cobalt types 0-3
FIRST_ARGON_FILTER = N_CARBON_FILTERS + len(COBALT_FILTERS)                  # 38
ARGON_FILTERS = ["Standard", "Standard Notch", "Classic", "Classic Notch", "Ladder", "Ladder Hybrid",
                 "Ladder Phaser", "Sallen-Key"]                                # Argon types 0-7
MAX_FILTER = FIRST_ARGON_FILTER + len(ARGON_FILTERS) - 1                     # 45

# multi: parameter IDs on the panel <-> master link (Part, Patch A hi/lo, Patch B hi/lo, Mode, Split
# Note, Split Velo, FX, Multi on/off), and the nine menu records (Patch A/B each show their hi/lo pair)
MULTI_IDS = (0xD0, 0xD9)
MULTI_ARP_ID = 0xDC                        # Arp Part (Both, A, B); 0xDA / 0xDB are ID_TYPE_HI
NRPN_MULTI = 37                            # NRPN 37:n = multi ID 0xD0 + n, to and from editors; unused by Carbon 1.1
MULTI_RECORDS = (("Multi", 0xD9, 0, 1), ("Part", 0xD0, 0, 1), ("Patch A", 0xD2, 0, 127),
                 ("Patch B", 0xD4, 0, 127), ("Mode", 0xD5, 0, 3), ("Split Note", 0xD6, 0, 127),
                 ("Split Velo", 0xD7, 1, 127), ("FX", 0xD8, 0, 1), ("Arp Part", MULTI_ARP_ID, 0, 2))
MULTI_FIRST_RECORD = 267                   # after the 265 stock records and the two Param B records
MULTI_SLOTS = 99                           # multis 0-98 (N_SLOTS in multi_master.c)


# ------------------------------------------------------------------------------------------- slave

class CobaltSlave:
    """Addresses in the Cobalt8 2.1 slave."""
    CODE = (0x416B44, 0x439490)            # the 40 algorithms, back to back, with their literal pools
    DATA = (0x449CE8, 0x456E80)            # their tables (+ the .data image of two FM tables)
    DATA_LMA, DATA_VMA = 0x456DDC, 0x20400000
    ALG_SWITCH = 0x4394EC                  # case stubs: ldr r4,=alg; movs r2,#idx; ...
    RATIO, NSUB, SPREAD, B_ALIGNED = 0x455D4C, 0x456998, 0x456970, 0x4511BC
    # literal value -> (kind, target); kind "ram" = Cobalt view symbol, "flash" = copied data,
    # "carbon" = absolute Carbon address. Count = number of literal words with that value.
    LITERALS = {
        0x2040B7C8: ("ram", "cv_patch", 55),
        0x204000C4: ("ram", "cv_route", 82),
        0x2040299C: ("ram", "cv_mod_a", 49),
        0x2040699C: ("ram", "cv_mod_b", 50),
        0x2040A99C: ("ram", "cv_unipolar", 44),
        0x2040A9F8: ("ram", "cv_mod_ctrl", 44),
        0x2040AAD9: ("ram", "cv_mod_on_a1", 40),
        0x2040AADA: ("ram", "cv_mod_on_b1", 34),
        0x2040AADB: ("ram", "cv_mod_on_a2", 40),
        0x2040AADC: ("ram", "cv_mod_on_b2", 34),
        0x20400014: ("flash", 0x456DDC + 0x14, 3),      # FM detune table (.data, never written)
        0x20400054: ("flash", 0x456DDC + 0x54, 6),      # FM ratio table (.data, never written)
        0x4477E1: ("carbon", 0x42E099, 12),             # libgcc __aeabi_dsub (identical code in Carbon)
        0x4477E5: ("carbon", 0x42E09D, 11),             # __aeabi_dadd
        0x447AA1: ("carbon", 0x42E359, 11),             # __aeabi_f2d
        0x4480A9: ("carbon", 0x42E961, 12),             # __aeabi_d2f
        **{t: ("flash", t, n) for t, n in (
            (0x449CE8, 6), (0x44A2E0, 1), (0x44A4E4, 3), (0x44E960, 4), (0x4500F8, 3), (0x450138, 4),
            (0x450178, 6), (0x4501BC, 3), (0x45123C, 3), (0x452B44, 3), (0x456998, 15))},
    }
    LIBGCC = {0x4477E0: 0x42E098, 0x4477E4: 0x42E09C, 0x447AA0: 0x42E358, 0x4480A8: 0x42E960}

    # Filter types 0-3: filter(buf[128], state, voice), with its literal pool. No calls besides
    # sqrtf's error path; RAM globals are the cutoff/key tracking/mod globals every engine reads.
    RESO = (0x43A648, 0x43C7AC)
    RESO_TABLES = ((0x44A90C, 0x44AB10), (0x44EC64, 0x44FC68))     # 129 and 1025 floats
    # literal value -> (kind, target, count); kind "carbon" = Carbon address, "glue" = glue symbol,
    # "table" = copied table. Carbon's routing and unipolar tables put the filter destinations three
    # entries later (cutoff/reso/warp at +0x26/+0x28/+0x2A, Cobalt +0x20/+0x22/+0x24; unipolar
    # +0x14/+0x15, Cobalt +0x11/+0x12), and the engine reads nothing else from them.
    RESO_LITERALS = {
        0x2040B7C8: ("carbon", 0x20413134, 1),          # patch
        0x204000C4: ("carbon", 0x204020B8 + 6, 1),      # mod routing (int16 per destination)
        0x2040A99C: ("carbon", 0x20410964 + 3, 2),      # unipolar flags per destination
        0x2040A9F8: ("carbon", 0x204109C4, 1),          # control-rate mod values
        0x2040299C: ("carbon", 0x20408964, 4),          # audio-rate mod buffers A / B
        0x2040699C: ("carbon", 0x2040C964, 4),
        0x20401F78: ("carbon", 0x20406F28, 1),          # cutoff / warp / reso mod active
        0x20401F79: ("carbon", 0x20406F29, 1),
        0x20401F7A: ("carbon", 0x20406F2A, 1),
        0x20401F7C: ("carbon", 0x20406F2C, 1),          # float per voice
        0x20400084: ("carbon", 0x20402058, 1),          # key tracking: float per voice x3
        0x20400094: ("carbon", 0x20402068, 1),
        0x204000A4: ("carbon", 0x20402078, 1),
        0x20400170: ("carbon", 0x2040216C, 1),          # Cutoff Scaling 0 path (unused, see glue)
        0x2040AB50: ("carbon", 0x20410B20, 1),
        0x20400174: ("carbon", 0x20402170, 1),          # Cutoff Scaling factors
        0x2040AB30: ("carbon", 0x20410B00, 1),          # note per voice -> 0x20400D50 table
        0x20400D50: ("carbon", 0x20403CD8, 1),
        0x20401750: ("carbon", 0x204046D8, 1),          # int per voice (AftT>Cutoff source)
        0x20401778: ("carbon", 0x20406728, 3),          # 128 floats per voice
        0x204003B8: ("carbon", 0x2040328C, 1),          # +1: Vintage off
        0x20400D4C: ("carbon", 0x20403CD4, 1),          # Vintage: table row, amount, table
        0x2040B3F4: ("carbon", 0x204115C8, 1),
        0x456450: ("carbon", 0x4692D0, 1),
        0x2040B3F0: ("glue", "cf_scaling_on", 2),
        0x445BB1: ("glue", "cf_sqrtf", 2),
        0x44A90C: ("table", 0x44A90C, 4),
        0x44EC64: ("table", 0x44EC64, 4),
    }
    VINTAGE = (0x456450, 0x4692D0, 0x500)  # Cobalt, Carbon, bytes compared


class CarbonSlave:
    """Addresses in the Carbon8 1.1 slave."""
    END = 0x46E980
    CODE_AT = 0x470000                     # Cobalt algorithms
    DATA_AT = 0x493000                     # Cobalt tables
    GLUE_AT = 0x4A1000                     # glue + stubs
    RAM_AT = 0x20440000                    # Cobalt view (free RAM: .bss + stack end at 0x20431AA8)
    RAM_END = 0x2045B000
    CORE = 0x20406714                      # int[2]: Core per oscillator
    CORE_DIRTY = 0x2040004C                # int[2]: set by the Core loader
    PATCH = 0x20413134
    MOD_CTRL, MOD_A, MOD_B = 0x204109C4, 0x20408964, 0x2040C964
    ROUTE = 0x204020B8
    CONTOUR_MOD_ON = 0x20410AAD            # [0] osc 1, [2] osc 2
    UNIPOLAR = 0x20410964
    KIND_TABLE = 0x4521B8                  # Core -> loader kind
    RENDER_HOOK = 0x41A164                 # after the pitch setup: ldr r3,=CORE ; ldr r2,=KIND_TABLE
    RENDER_RESUME = 0x41A168
    SET_CORE = 0x411DE0                    # set_core(core, load, osc): cmp r0,#0x37 ; ldr r3,=KIND_TABLE
    SET_CORE_RESUME = 0x411DE4             # it ge ; movge r0,#0x37
    SETTER = 0x429720                      # setter(id, value): subs r0,#3 ; push.w {r4-r8,lr}
    SETTER_RESUME = 0x429726
    CORE_CLAMPS = (0x42A1AC, 0x42A1CC)     # cmp r1,#0x37 ; ldr ; it ge ; movge r4,#0x37 (IDs 0x3F, 0x3E)
    OFFSET_TO_ID = 0x45278C
    RESO_AT = 0x4A4000                     # Cobalt filter engine, then its tables
    FILTER_UPPER = 0x423409                # Carbon's wrapper for types 8-33 (L modes, Adj Phaser)
    FILTER_DISPATCH = 0x42601C             # block function: type <= 7 ? 0x424CFD : ldr r3,=FILTER_UPPER
    TYPE_CLAMP = 0x42A500                  # cmp r1,#0x21 ; ldr ; it ge ; movge r4,#0x21
    RELOAD = 0x20406F57                    # u8[2]: set by the Core setters, the main loop then calls
                                           # set_core(patch +0x31 / +0x32, 1, osc) (0x425FD2, 0x426002)
    # Argon oscillators
    ARGON_AT = 0x4A8000                    # glue, then the copied Argon code and data
    ARGON_GLUE_SIZE = 0x2000
    FLASH_END = 0x500000                   # 1 MB part (ATSAMV70Q20)
    ARGON_RAM = (0x20431AB0, 0x2043F3C0)   # builder scratch, then free (above the stack top 0x20431AA8)
    ARGON_BSS = (0x20445000, 0x2045F000)   # glue .bss: 8 wave slots (audio DMA buffer at 0x2045F000)
    # Carbon's mip pool 0x20413594: 50 KB per osc, of which it only ever reads and writes the first 10 KB
    # (+ 2 bytes): all 55 loading Cores on both oscs at Contours 0-127 and pitches 30 Hz-8 kHz. The Argon slots
    # 8, 9 (osc 2's waves 3, 4) go in the rest of osc 2's half, which frees 24 KB for Spread
    MIP_POOL, MIP_HALF, MIP_USED = 0x20413594, 0xC800, 0x2802
    ARGON_TAB = (MIP_POOL + MIP_HALF + 0x2800 + 0xF) & ~0xF
    # Argon OscMod modes as XCore 6-11 (tools/glue/oscmod_glue.c)
    BLOCK_FN = 0x41EF38                    # block function(out[4][256]): push.w {r4-r11,lr}
    OSC2_RENDERS = (0x41F274, 0x41F654)    # literals = dispatcher 0x41A131, used only by osc 2's two render
                                           # calls (XCore 5 / the others)
    DISPATCH = 0x41A130
    NOTE_RESET = 0x410F88                  # note-on reset(voice): zeroes both oscillators' phases
    NOTE_RESET_LITERALS = (0x41EBBC, 0x41EF30)
    PITCH_CALL = 0x41A15C                  # vldr s0,[r3,#32] ; mov r0,r4 ; blx r2 (pitch setup 0x412594(f, state, osc))
    PITCH_RESUME = 0x41A164
    PITCH_FINAL = 0x412692                 # in the pitch setup, r4 = osc, r5 = state: vmul.f32 s0,s16,s0 (the last factor)
    XMOD, XMOD_MOD, XMOD_MOD_ON = 0x20412B34, 0x20412F34, 0x20410AAB   # XMod per control sample (with mod)
    XCORE_CLAMP = 0x4298D6                 # cmp r1,#5 ; ldr ; it ge ; movge r4,#5 (ID 0xC6)
    OSCMOD_HIST = 1792 * 2 * 2             # int16 history of 2 voices
    # Spread (tools/glue/oscmod_glue.c)
    OSC1_RENDER = 0x41FA90                 # the third literal = dispatcher: osc 1's render call
    # silent voices skip the block function's per-voice loops (oscmod_glue.c, NOTES.md "Silent voices in the
    # block function")
    OSC1_COPY = 0x41FA4A                   # osc 1's pass, after its render: ldr r3,=OSC1_TMP ; ldr r2,[sp,#8]
    OSC1_TMP = 0x2042C9A4                  # (the voice's buffer), then the copy loop
    VOICE_NEXT = 0x41F510                  # the voice loop's increment
    OSC2_VOICE = 0x41EFBC                  # osc 2's voice body: ldr r3,=XMOD_MOD_ON ; ldrb r3,[r3]
    VOICE_TAIL = 0x41F4E8                  # its tail: the pending note on (0x41ED84), from the stack alone
    # osc 2's voice body rebuilt in C (tools/glue/block_glue.c), in the room of the stock SVF engine, which
    # nothing calls since fs_svf runs svf_run (NOTES.md, "The block function's loops, rebuilt")
    SVF_ROOM = (0x423558, 0x424118)
    BLOCK_EXTERNS = {
        "ca_contour": 0x2042E7E4, "ca_contour5": 0x20410BA8, "ca_osc2": 0x2042CDA4, "ca_level1": 0x2042E5E4,
        "ca_level2": 0x2042C798, "ca_gain1": 0x2042F530, "ca_gain2": 0x2042F730, "ca_gain_curve": 0x452298,
        "ca_sine": 0x45C490,
    }
    XPHASE, XINC = 0x20406704, 0x2040003C  # XCore 4 / 5: sine phase and increment per voice
    XCORE_LP, XCORE_LPF = 0x204066F4, 0x2040217C   # XCore 2: filter per voice, coefficient table
    AMP_ENV = 0x20403ED8                   # float[4][128]: the VCA's gain of this block, before the block function
    VOICES = 0x20413508                    # 4 x 0x18: +0 note (0xFF free), +0x11 set to 1 by a note off, 0 by a note on
    AMP_EG = 0x2042F930                    # amp envelopes, 4 x 0x54: +0x1C state (1 steal fade, 2-4 attack to sustain, 5 release)
    RELEASE = 0x41EBC4                     # release(voice): does nothing in states 1 and 5
    COBALT_SUB = 0x2043F3C0                # Cobalt's second instances: 4 x 0x290 state, 4 x 0x80 history
    FREE_RUN_TEST = 0x41ED8C               # note-on 0x41ED84: ldrb r3,[r4,#2] ; cmp r3,#0 (Free Run off: reset phases)
    FREE_RUN_IDLE = 0x41EAB6               # note-on 0x41E9C4, idle voice: ldrb r5,[r5,#2] ; add r2,r0 (r5 = PATCH,
    FREE_RUN_IDLE_BASE = 0x41EA3E          # loaded here: ldr r5,=PATCH); r5 tested at 0x41EAE2 (cmp r5,#0)
    # mod engine: per-destination tables (59 entries, destinations 0-58)
    MOD_PAIRS = 0x44B5A8                   # allowed (source, destination): word [src + 12 * dst]
    MOD_FLAGS = 0x44B444                   # word per destination; bit 1: computed per voice (filter, osc ...)
    MOD_DEST_IDS = 0x44B530                # parameter ID per destination, re-applied when its last slot goes
    MOD_PASSES = (0x44B3CC, 0x44B56C)      # byte per destination (compute passes): 0 for the filter ones
    MOD_RAM_AT_59 = (0x20410964, 0x20410A44)   # MEG polarity bytes per destination (0x424FD4 writes them)
    MOD_ROUTE = 0x204020B8                 # int16 per destination: the first slot routed to it (.data)
    MOD_ROUTE59_LITERALS = (0x429C28, 0x42B7C0)   # the int16 after it (patch +0x53's depth, .data 0x7FFF)
    MOD_ROUTE60_VAR = (0x20402130, 13)     # the int16 route[60] overlaps, [61] its padding (.data), its literals
    MOD_ROUTE62_VAR = (0x20402134, 13, 16)  # the float[4], one per voice, route[62] overlaps: literals, size
    MOD_POLARITY_VARS = ((0x204109A0, 2), (0x20410A80, 2))   # .bss variables at polarity[60] of the two arrays
    MOD_POLARITY62_VAR = (0x204109A2, 3)   # the int16 at polarity[62] of the first (.bss); the second's is padding
    MOD_LIMITS = (                         # destination <= 0x3A -> <= 0x3E
        (0x4250E0, "3a2d", "3e2d"),        # route add 0x425040: cmp r5,#0x3a
        (0x42B562, "3a2e", "3e2e"),        # source setter: cmp r6,#0x3a (re-adds the route)
        (0x42B5FC, "3a29", "3e29"),        # destination setter 0x42B5FC: cmp r1,#0x3a
        (0x42ADB0, "03f17602", "03f17e02"),   # clear all: route[0..58] = 0x7F -> [0..62] (add.w r2,r3,#0x76)
        (0x42BC24, "03f17602", "03f17e02"),   # mod init 0x42BC18: the same loop
    )
    MAIN_LITERAL, MAIN = 0x410248, 0x42BD15   # reset handler: ldr r3,=main ; blx r3
    # Argon filters as types 38-45 (tools/glue/argon_filter.c): Carbon's filter globals, as its L
    # engine 0x421C70 reads them
    FILTER_EXTERNS = {
        "ca_patch": 0x20413134, "ca_route": 0x204020B8, "ca_unipolar": 0x20410964, "ca_mod_ctrl": 0x204109C4,
        "ca_mod_a": 0x20408964, "ca_mod_b": 0x2040C964, "ca_mod_on": 0x20406F28, "ca_cut_in": 0x20406728,
        "ca_aft": 0x204046D8, "ca_vintage_on": 0x2040328C, "ca_vintage_row": 0x20403CD4,
        "ca_vintage_amount": 0x204115C8, "ca_vintage": 0x4692D0, "ca_kt_a": 0x20402058, "ca_kt_b": 0x20402068,
        "ca_kt_c": 0x20402078, "ca_glide": 0x20406F2C, "ca_note": 0x20410B00, "ca_note_hz": 0x20403CD8,
        "ca_scaling": 0x20402170, "ca_cutoff": 0x449850, "ca_svf_tab": 0x462B90,
    }
    FILTER_LITERALS = {                    # literal in the L engine -> extern it must equal (checked)
        0x421E94: "ca_patch", 0x421EA0: "ca_aft", 0x421EA8: "ca_vintage_on", 0x421EB0: "ca_mod_on",
        0x421EB4: "ca_route", 0x421EB8: "ca_mod_ctrl", 0x421EC0: "ca_unipolar", 0x421EC4: "ca_vintage_row",
        0x421EC8: "ca_vintage", 0x421ECC: "ca_vintage_amount", 0x4220C8: "ca_kt_a", 0x4220CC: "ca_kt_c",
        0x4220D8: "ca_note", 0x4220DC: "ca_note_hz", 0x4220E0: "ca_kt_b", 0x4220E4: "ca_glide",
        0x4220EC: "ca_scaling", 0x42211C: "ca_cut_in", 0x42253C: "ca_mod_a", 0x422544: "ca_cutoff",
        0x422548: "ca_mod_b",
    }
    # filter sleep (tools/glue/filter_sleep.h): the wrappers' engine literals -> (engine, extern, shim)
    ENGINE_LITERALS = {
        0x424DF8: (0x423558, "ca_svf", "fs_svf"),          # 0x424CFC, types 0-1
        0x424DF4: (0x424244, "ca_dual", "fs_dual"),        # types 2-7
        0x423500: (0x421C70, "ca_l", "fs_l"),              # 0x423408, types 8-32
        0x423504: (0x422858, "ca_phaser", "fs_phaser"),    # type 33
    }
    FILTER_SLEEP = ("fs_open", "fs_rest", "fs_type", "fs_magic")   # cobalt_glue.c's


class ArgonSlave:
    """Addresses in the Argon8 3.2 slave: the bank renderer 0x419228, WavMod 0x414038 and mip builder
    0x41AA48 with everything they call (traced by recursive descent: 154 functions in two spans)."""
    CODE = ((0x412E40, 0x41AC10), (0x44A744, 0x44D210))
    DATA = (0x457BEC, 0x49648C)            # their tables, the 60 stored waves, the FFT instance and tables
    DATA_LMA, DATA_VMA = 0x4964CC, 0x20400000
    BANK_1B = (0x204005E8, 0x20402DEC)     # .data: bank 0x1B's samples (never written), copied from the LMA
    # RAM the code uses: builder spectrum, complex buffer, wave buffer, WavMod scratch, mode per osc
    RAM = ((0x20403920, 0x20405920), (0x2040A17C, 0x2040C180), (0x2040C9C0, 0x2040D9C0),
           (0x2040DA78, 0x2040EA78), (0x2040A0D4, 0x2040A0D8))
    LEVEL_PTRS = (0x2040058C, 0x204005C0)  # .data level pointers, read only by the two replaced outputs
    N_LITERALS = 359                       # literal words pointing into the above (checked)
    NOT_LITERALS = (0x414074, 0x44BB8C)    # words in range by chance: a tbh table, an untraced pool
    BUILDER = 0x41AA48                     # builder(len, osc, bank)
    OUTPUTS = ((0x41AC00, 0x41A99D, "ar_level"), (0x41AC08, 0x41A8F5, "ar_fixed"))   # builder literals
    CFFT, FFT_INST, NORM, MODE = 0x44AE3C, 0x49366C, 0x41A894, 0x2040A0D4
    FIXED_FIRST, FIXED_REST = 0x41A988, 0x483D18
    SINE = 0x483D14                        # 1024 floats: the Sine Noise tone (Argon slave 0x428DF0)
    WINDOW = 0x46CC30                      # 1024 floats sin(pi i / 1024): Wind Sync's window (0x41CFF0)
    TUNE_RATIOS = 0x45BEF0                 # 128 floats: osc 2's ratio to osc 1 by Tune (voice function 0x440BA8)
    # filter tables (tools/glue/argon_filter.c): glue symbol -> (address, bytes)
    FILTER_TABLES = {
        "af_drive_gain": (0x45DF20, 129 * 4),   # ladders: output gain by drive, 1 / (1 + 2.8 d)
        "af_std_gain": (0x486614, 130 * 2),     # Standard, by reso: input gain
        "af_std_blend": (0x47DA0C, 130 * 2),    #   raw / soft-clipped blend
        "af_std_q": (0x47DB10, 130 * 4),        #   damping
        "af_std_w_lp": (0x47231C, 130 * 2),     # Standard, by morph: LP, BP (Notch) and HP weights
        "af_std_w_bp": (0x458FEC, 130 * 2),
        "af_std_w_hp": (0x46DC30, 130 * 2),
        "af_dist_gain": (0x45DC1C, 130 * 2),    # Distortion stage after Standard / Classic: gain by drive
    }


def check(cond, what):
    if not cond:
        raise RuntimeError(f"unexpected firmware contents: {what}")


def put(image, addr, data):
    off = addr - BASE
    if off + len(data) > len(image):
        image.extend(bytes(off + len(data) - len(image)))
    image[off:off + len(data)] = data


def get(image, addr, n):
    return bytes(image[addr - BASE:addr - BASE + n])


def u32(image, addr):
    return struct.unpack_from("<I", image, addr - BASE)[0]


def expect(image, addr, hexbytes, what):
    check(get(image, addr, len(bytes.fromhex(hexbytes))) == bytes.fromhex(hexbytes), what)


def cobalt_alg_addresses(cobalt):
    """The 40 algorithm entry points, read from the Cobalt alg switch (0x439490)."""
    algs = {}
    a = CobaltSlave.ALG_SWITCH
    while a < 0x4396CC:
        h1, h2 = struct.unpack_from("<HH", cobalt, a - BASE)
        if h1 >> 11 == 0b01001 and h2 >> 8 == 0x22:                    # ldr r4,[pc,#..] ; movs r2,#idx
            algs[h2 & 0xFF] = u32(cobalt, ((a + 4) & ~3) + (h1 & 0xFF) * 4)
        a += 2
    check(sorted(algs) == list(range(40)), "Cobalt alg switch")
    return [algs[i] for i in range(40)]


def hook(img, func, first, target, tramp_at, hooked=None):
    """Send calls of the stock function at func to target (same arguments). The stock function's
    first instruction(s), `first` (4 bytes, position independent), move to a trampoline at tramp_at
    that then continues the stock code. Returns the trampoline's (Thumb) address.
    With `hooked` (a dict kept per image), a function hooked before is chained instead: calls go to
    the new target, and the returned address is the previous one, which the new target calls on."""
    if hooked is not None and func in hooked:
        prev = hooked[func]
        put(img, func, thumb.enc_b_w(func, target & ~1))
        hooked[func] = target | 1
        return prev
    if hooked is not None:
        hooked[func] = target | 1
    expect(img, func, first, f"hooked function {func:#x}")
    s = Asm(tramp_at)
    s.raw(bytes.fromhex(first))
    s.b(func + 4)
    put(img, tramp_at, s.assemble())
    put(img, func, thumb.enc_b_w(func, target & ~1))
    return tramp_at | 1


def repoint(img, literal, old, new, what):
    """Change the code pointer in the literal word at `literal` from old to new."""
    check(u32(img, literal) == old, what)
    struct.pack_into("<I", img, literal - BASE, new)


def literal_refs(img, value, end):
    """Addresses of the aligned words equal to `value` in [BASE, end) (the stock image)."""
    return [BASE + i for i in range(0, end - BASE, 4) if struct.unpack_from("<I", img, i)[0] == value]


def extend_table(img, at, base, size, extra, n_refs, end, what):
    """Copy the flash table [base, base + size) to `at` with `extra` appended and point its n_refs
    literal words (in the stock image, below `end`) at the copy. Returns the next free address."""
    refs = literal_refs(img, base, end)
    check(len(refs) == n_refs, f"{what}: {len(refs)} literals to {base:#x}, expected {n_refs}")
    put(img, at, get(img, base, size) + bytes(extra))
    for r in refs:
        struct.pack_into("<I", img, r - BASE, at)
    return (at + size + len(extra) + 15) & ~15


def bump(img, addr, old, new, what):
    """Replace the bytes `old` (hex) at addr with `new` (hex)."""
    expect(img, addr, old, what)
    put(img, addr, bytes.fromhex(new))


def load_glue(name="cobalt_glue"):
    with open(os.path.join(HERE, "glue", name + ".json")) as f:
        g = json.load(f)
    sections = {".text": (1, bytes.fromhex(g["text"]), len(g["text"]) // 2), ".bss": (8, b"", g["bss_size"])}
    obj = {"sections": sections, "symbols": [tuple(s) for s in g["symbols"]],
           "relocs": {".text": [tuple(r) for r in g["relocs"]]}}
    return obj


def place(at, src_addr, align=16):
    """The first address >= at with the same offset as src_addr modulo align."""
    return at + ((src_addr - at) % align)


def copy_argon_slave(img, argon, cobalt_syms):
    """Copy Argon's wavetable code and data into free flash, link the Argon glue, and relocate.
    Returns the glue's symbols (and a few more)."""
    C, A = CarbonSlave, ArgonSlave
    syms = {}
    # where each Argon range goes
    at = C.ARGON_AT + C.ARGON_GLUE_SIZE              # glue text first, at ARGON_AT
    moved = []
    for lo, hi in A.CODE + (A.DATA,):
        new = place(at, lo)
        moved.append((lo, hi, new))
        put(img, new, get(argon, lo, hi - lo))
        at = new + hi - lo
    lo, hi = A.BANK_1B
    new = place(at, lo)
    put(img, new, get(argon, A.DATA_LMA + lo - A.DATA_VMA, hi - lo))
    moved.append((lo, hi, new))
    at = new + hi - lo
    check(at <= C.FLASH_END, "slave flash (Argon)")
    syms["argon_end"] = at

    ram = C.ARGON_RAM[0]
    for lo, hi in A.RAM:
        new = place(ram, lo)
        moved.append((lo, hi, new))
        ram = new + hi - lo
    tab_size = 2 * 2 * (3 * 1024 + 6 * 512)
    tab_a = C.ARGON_TAB
    check(tab_a >= C.MIP_POOL + C.MIP_HALF + C.MIP_USED and tab_a + tab_size <= C.MIP_POOL + 2 * C.MIP_HALF,
          "slave RAM (Argon tables in the mip pool)")
    check(ram <= C.ARGON_RAM[1], "slave RAM (Argon scratch)")

    def relocate(v):
        for lo, hi, new in moved:
            if lo <= v < hi:
                return new + v - lo
        return None

    # literal words of the copied code
    n = 0
    for (lo, hi), (_, _, new) in zip(A.CODE, moved):
        for a in range(lo, hi, 4):
            if a in A.NOT_LITERALS:
                continue
            v = u32(argon, a)
            r = relocate(v)
            if r is None and A.LEVEL_PTRS[0] <= v < A.LEVEL_PTRS[1]:
                r = v                                    # only in the two outputs the glue replaces
            if r is not None:
                struct.pack_into("<I", img, new + a - lo - BASE, r)
                n += 1
    check(n == A.N_LITERALS, f"Argon literal count {n}")
    # the FFT instance's two table pointers
    inst = relocate(A.FFT_INST)
    for off in (4, 8):
        struct.pack_into("<I", img, inst + off - BASE, relocate(u32(argon, A.FFT_INST + off)))

    glue = load_glue("argon_glue")
    externs = {
        "ca_core": C.CORE, "ca_core_dirty": C.CORE_DIRTY, "ca_patch": C.PATCH, "ca_reload": C.RELOAD,
        "ca_setter": C.SETTER | 1,
        "ca_mod_ctrl": C.MOD_CTRL, "ca_mod_a": C.MOD_A, "ca_mod_b": C.MOD_B, "ca_route": C.ROUTE,
        "ca_contour_mod_on": C.CONTOUR_MOD_ON, "ca_unipolar": C.UNIPOLAR,
        "ar_builder": relocate(A.BUILDER | 1), "ar_cfft": relocate(A.CFFT | 1), "ar_fft_inst": inst,
        "ar_norm": relocate(A.NORM | 1), "ar_mode": relocate(A.MODE), "ar_fixed_first": relocate(A.FIXED_FIRST),
        "ar_fixed_rest": relocate(A.FIXED_REST), "ar_tab_a": tab_a, "ar_sine": relocate(A.SINE), "co_sub": cobalt_syms["co_sub"],
        "ar_free_run": cobalt_syms["ar_free_run"],
    }
    text, gsyms = thumb.link_object(glue, C.ARGON_AT, C.ARGON_BSS[0], externs)
    check(len(text) <= C.ARGON_GLUE_SIZE, "Argon glue size")
    check(C.ARGON_BSS[0] + glue["sections"][".bss"][2] <= C.ARGON_BSS[1], "slave RAM (Argon glue)")
    put(img, C.ARGON_AT, text)
    # the builder's two level outputs -> the glue
    for lit, old, name in A.OUTPUTS:
        repoint(img, relocate(lit), relocate(old), gsyms[name] | 1, f"Argon builder output {lit:#x}")
    syms.update(gsyms)
    syms.update(externs)
    syms["ar_window"] = relocate(A.WINDOW)
    syms["ar_tune_ratio"] = relocate(A.TUNE_RATIOS)
    syms["ram_free"] = ((ram + 15) & ~15, C.ARGON_RAM[1])
    syms["bss_free"] = ((C.ARGON_BSS[0] + glue["sections"][".bss"][2] + 15) & ~15, C.ARGON_BSS[1])
    return syms


def patch_slave(carbon, cobalt, argon):
    """Return (patched Carbon slave image, {name: address}) with the Cobalt algorithms as Cores 56-95
    and the Argon oscillators as types 96-135."""
    C, K = CarbonSlave, CobaltSlave
    img = bytearray(carbon)
    check(len(img) == C.END - BASE, "Carbon slave size")
    for a, b in K.LIBGCC.items():
        check(get(cobalt, a, 64) == get(img, b, 64), f"libgcc helper {a:#x}")
    code_delta = C.CODE_AT - K.CODE[0]
    data_delta = C.DATA_AT - K.DATA[0]
    check(code_delta % 4 == 0 and data_delta % 4 == 0, "copy alignment")

    # glue: text after a 40-entry table of algorithm pointers
    glue = load_glue()
    syms = {}
    algs_at = C.GLUE_AT
    text_at = C.GLUE_AT + 0x100
    alg_ptrs = [a + code_delta for a in cobalt_alg_addresses(cobalt)]
    check(all(K.CODE[0] <= (a - code_delta) & ~1 < K.CODE[1] for a in alg_ptrs), "alg range")
    externs = {
        "ca_core": C.CORE, "ca_patch": C.PATCH, "ca_mod_ctrl": C.MOD_CTRL, "ca_mod_a": C.MOD_A,
        "ca_mod_b": C.MOD_B, "ca_route": C.ROUTE, "ca_contour_mod_on": C.CONTOUR_MOD_ON,
        "ca_unipolar": C.UNIPOLAR, "co_algs": algs_at,
        "co_ratio": K.RATIO + data_delta, "co_nsub": K.NSUB + data_delta,
        "co_spread": K.SPREAD + data_delta, "co_b_aligned": K.B_ALIGNED + data_delta,
        "ca_filter_upper": C.FILTER_UPPER, "co_reso_filter": C.RESO_AT | 1,
        "co_state2": C.COBALT_SUB, "co_hist2": C.COBALT_SUB + 4 * 0x290,
        **{k: C.FILTER_EXTERNS[k] for k in ("ca_aft", "ca_vintage_on", "ca_vintage_row", "ca_vintage_amount",
                                            "ca_vintage", "ca_glide", "ca_kt_b")},
    }
    check(C.COBALT_SUB >= C.ARGON_RAM[1] and C.COBALT_SUB + 4 * (0x290 + 0x80) <= C.RAM_AT, "slave RAM (Cobalt Spread)")
    text, gsyms = thumb.link_object(glue, text_at, C.RAM_AT, externs)
    check(C.RAM_AT + glue["sections"][".bss"][2] <= C.RAM_END, "glue RAM")
    syms.update(externs)
    syms.update(gsyms)

    # Cobalt code and tables
    code = bytearray(get(cobalt, K.CODE[0], K.CODE[1] - K.CODE[0]))
    counts = {}
    for off in range(0, len(code), 4):
        v, = struct.unpack_from("<I", code, off)
        if v not in K.LITERALS:
            continue
        kind, target, _ = K.LITERALS[v]
        if kind == "flash":
            check(K.DATA[0] <= target < K.DATA[1], f"table {target:#x} outside the copy")
        new = gsyms[target] if kind == "ram" else target + data_delta if kind == "flash" else target
        struct.pack_into("<I", code, off, new)
        counts[v] = counts.get(v, 0) + 1
    check(counts == {v: n for v, (_, _, n) in K.LITERALS.items()}, "Cobalt literal counts")
    put(img, C.CODE_AT, code)
    put(img, C.DATA_AT, get(cobalt, K.DATA[0], K.DATA[1] - K.DATA[0]))
    put(img, algs_at, struct.pack("<40I", *alg_ptrs))
    put(img, text_at, text)

    # stubs after the glue
    stub_at = (text_at + len(text) + 0xFF) & ~0xFF
    render = gsyms["cobalt_render"]

    asyms = copy_argon_slave(img, argon, gsyms)
    syms["argon"] = asyms

    # 1. render dispatcher: Cores 56-95 go to cobalt_render(state=r4, out=r7, contour=r8, osc=r6),
    # types 96-135 to argon_render (same arguments)
    expect(img, C.RENDER_HOOK, "744b754a", "render dispatcher")
    s = Asm(stub_at)
    s.mov32("r3", C.CORE)
    s.ldr_lsl2("r3", "r3", "r6")
    s.cmp("r3", N_CARBON_CORES)
    s.bcond("ge", "cobalt")
    s.mov32("r3", C.CORE)
    s.mov32("r2", C.KIND_TABLE)
    s.b(C.RENDER_RESUME)
    s.label("cobalt")
    s.cmp("r3", FIRST_ARGON)
    s.mov("r0", "r4")
    s.mov("r1", "r7")
    s.mov("r2", "r8")
    s.mov("r3", "r6")
    s.bcond("ge", "argon")
    s.bl(render)
    s.pop(["r4", "r5", "r6", "r7", "r8", "pc"])
    s.label("argon")
    s.bl(asyms["argon_render"])
    s.pop(["r4", "r5", "r6", "r7", "r8", "pc"])
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.RENDER_HOOK, thumb.enc_b_w(C.RENDER_HOOK, stub_at))
    syms["stub_render"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15

    # 2. Core loader: ar_set_core adds the type's bit 7, stores types 56-135 itself (and builds the
    # Argon tables), and returns the Core for Carbon's loader, or -1
    expect(img, C.SET_CORE, "37281c4ba8bf3720", "Core loader")
    s = Asm(stub_at)
    s.push(["r1", "r2", "r3", "lr"])
    s.bl(asyms["ar_set_core"])
    s.pop(["r1", "r2", "r3", "lr"])
    s.cmp("r0", 0)
    s.bcond("ge", "carbon")
    s.bx("lr")
    s.label("carbon")
    s.mov32("r3", C.KIND_TABLE)
    s.cmp("r0", 0x37)
    s.b(C.SET_CORE_RESUME)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.SET_CORE, thumb.enc_b_w(C.SET_CORE, stub_at))
    syms["stub_set_core"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15

    # 3. setter: ar_setter handles Param B (0xB4/0xB7), the type bits (0xDA/0xDB) and XCore's (0xC6),
    # and returns the value for the stock setter, or -1
    expect(img, C.SETTER, "03382de9f041", "slave setter")
    s = Asm(stub_at)
    s.push(["r0", "lr"])
    s.bl(asyms["ar_setter"])
    s.mov("r1", "r0")
    s.pop(["r0", "lr"])
    s.cmp("r1", 0)
    s.bcond("ge", "stock")
    s.bx("lr")
    s.label("stock")
    s.h(0x3803)                                       # subs r0,#3
    s.push(["r4", "r5", "r6", "r7", "r8", "lr"])
    s.b(C.SETTER_RESUME)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.SETTER, thumb.enc_b_w(C.SETTER, stub_at))
    syms["stub_setter"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15

    # 4. Core clamps 55 -> 127 (the setters store the type's low 7 bits)
    for a in C.CORE_CLAMPS:
        expect(img, a, "3729", "Core clamp")
        expect(img, a + 4, "a8bf3724", "Core clamp")
        put(img, a, bytes([0x7F, 0x29]))
        put(img, a + 6, bytes([0x7F, 0x24]))

    # 5. patch load applies +0x66 through ID 0xB4 (+0x67 is already ID 0xB7)
    check(img[C.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] == 0 and img[C.OFFSET_TO_ID + OFF_PARAM_B[1] - BASE] == 0xB7,
          "slave offset -> ID table")
    img[C.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] = ID_PARAM_B[0]

    # 6. Argon's OscMod modes as XCore 6-11 and Spread: glue after the Argon copy, its .bss and the history
    # buffers in the free RAM after the Argon scratch, one buffer after the Argon glue's .bss
    om = load_glue("oscmod_glue")
    om_at = (asyms["argon_end"] + 0xFF) & ~0xFF
    hist_a = (asyms["ram_free"][0] + 15) & ~15
    hist_c = hist_a + C.OSCMOD_HIST
    om_bss = hist_c + 2 * C.OSCMOD_HIST
    hist_b = (asyms["bss_free"][0] + 15) & ~15
    check(om_bss + om["sections"][".bss"][2] <= asyms["ram_free"][1], "slave RAM (OscMod glue)")
    check(hist_b + C.OSCMOD_HIST <= asyms["bss_free"][1], "slave RAM (OscMod history b)")
    om_tramp = stub_at
    om_externs = {
        "ca_patch": C.PATCH, "ca_core": C.CORE, "ca_xmod": C.XMOD, "ca_xmod_mod": C.XMOD_MOD,
        "ca_xmod_mod_on": C.XMOD_MOD_ON, "ca_dispatch": C.DISPATCH | 1, "ca_note_reset": C.NOTE_RESET | 1,
        "om_orig_block": om_tramp | 1, "ar_window": asyms["ar_window"], "om_hist_a": hist_a, "om_hist_b": hist_b,
        "om_hist_c": hist_c, "co_ratio": externs["co_ratio"], "ca_xcore_lp": C.XCORE_LP, "ca_xcore_lpf": C.XCORE_LPF, "ca_amp_env": C.AMP_ENV,
        "ca_route": C.ROUTE, "ca_unipolar": C.UNIPOLAR, "ca_mod_ctrl": C.MOD_CTRL, "ca_mod_a": C.MOD_A,
        "ca_mod_b": C.MOD_B, "ar_spread": asyms["ar_spread"], "xs_rng": asyms["xs_rng"], "co_sub": gsyms["co_sub"],
        "co_sub_sync": gsyms["co_sub_sync"] | 1, "ar_sub_sync": asyms["ar_sub_sync"] | 1,
        "ar_tune_mode": asyms["ar_tune_mode"], "ar_tune_ratio": asyms["ar_tune_ratio"],
        "ca_voices": C.VOICES, "ca_amp_eg": C.AMP_EG, "ca_release": C.RELEASE | 1, "fs_open": gsyms["fs_open"],
        "ca_xphase": C.XPHASE, "ca_xinc": C.XINC,
        **{k: C.FILTER_EXTERNS[k] for k in ("ca_vintage_on", "ca_vintage_row", "ca_vintage_amount", "ca_vintage")},
    }
    text, osyms = thumb.link_object(om, om_at, om_bss, om_externs)
    check(om_at + len(text) <= C.FLASH_END, "slave flash (OscMod glue)")
    put(img, om_at, text)
    syms.update({k: v for k, v in osyms.items()})
    syms.update(om_hist_a=hist_a, om_hist_b=hist_b, om_hist_c=hist_c, oscmod_end=om_at + len(text))
    # block function entry -> om_block, which calls the trampoline
    stub_at = (hook(img, C.BLOCK_FN, "2de9f04f", osyms["om_block"], om_tramp) & ~1) + 8
    stub_at = (stub_at + 15) & ~15
    # osc 2's render calls -> om_render2; the note-on reset's callers -> om_note
    for lit in C.OSC2_RENDERS:
        repoint(img, lit, C.DISPATCH | 1, osyms["om_render2"] | 1, f"osc 2 render literal {lit:#x}")
    repoint(img, C.OSC1_RENDER, C.DISPATCH | 1, osyms["om_render1"] | 1, "osc 1 render literal")
    for lit in C.NOTE_RESET_LITERALS:
        repoint(img, lit, C.NOTE_RESET | 1, osyms["om_note"] | 1, f"note-on reset literal {lit:#x}")
    # the dispatcher's pitch setup gets the note frequency through om_pitch(f, osc, state), and from here on
    # the dispatcher works on om_sub_state instead of its own state when that is set (Spread)
    expect(img, C.PITCH_CALL, "93ed080a20469047", "dispatcher pitch setup call")
    s = Asm(stub_at)
    s.raw(bytes.fromhex("93ed080a"))                  # vldr s0, [r3, #32]
    s.push(["r1", "r2"])
    s.mov("r0", "r6")                                 # osc
    s.mov("r1", "r4")                                 # state
    s.bl(osyms["om_pitch"])
    s.pop(["r1", "r2"])
    s.mov32("r0", osyms["om_sub_state"])
    s.ldr("r0", "r0")
    s.cmp("r0", 0)
    s.h(0xBF18, 0x4604)                               # it ne ; movne r4, r0
    s.mov("r0", "r4")
    s.blx("r2")
    s.b(C.PITCH_RESUME)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.PITCH_CALL, thumb.enc_b_w(C.PITCH_CALL, stub_at) + b"\x00\xbf\x00\xbf")
    syms["stub_pitch"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15
    # Osc2 Tune Mode: the pitch setup's result goes through om_final(f, osc, state), before its cap
    expect(img, C.PITCH_FINAL, "28ee000a", "pitch setup's last multiply")
    s = Asm(stub_at)
    s.raw(bytes.fromhex("28ee000a"))                  # vmul.f32 s0, s16, s0
    s.mov("r0", "r4")                                 # osc
    s.mov("r1", "r5")                                 # state
    s.bl(osyms["om_final"])
    s.b(C.PITCH_FINAL + 4)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.PITCH_FINAL, thumb.enc_b_w(C.PITCH_FINAL, stub_at))   # the function saved lr on entry
    syms["stub_pitch_final"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15
    # om_render1 returns 1 when it has written the voice's buffer itself (zeros for a silent voice, the render
    # for a sounding one), and the copy is skipped. The stub runs for every voice: 16-bit forms throughout
    expect(img, C.OSC1_COPY, "134b029a", "osc 1's copy")
    check(u32(img, ((C.OSC1_COPY + 4) & ~3) + 0x13 * 4) == C.OSC1_TMP, "osc 1's copy literal")
    s = Asm(stub_at)
    s.cbnz("r0", "skip")
    s.ldr_lit("r3", "tmp")
    s.h(0x9A02)                                       # ldr r2, [sp, #8]
    s.b(C.OSC1_COPY + 4)
    s.label("skip")
    s.b(C.VOICE_NEXT)
    s.align()
    s.label("tmp")
    s.word(C.OSC1_TMP)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.OSC1_COPY, thumb.enc_b_w(C.OSC1_COPY, stub_at))
    syms["stub_osc1_copy"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15
    # XCore clamp 5 -> 11
    expect(img, C.XCORE_CLAMP, "0529", "slave XCore clamp")
    expect(img, C.XCORE_CLAMP + 4, "a8bf0524", "slave XCore clamp")
    put(img, C.XCORE_CLAMP, bytes([MAX_XCORE, 0x29]))
    put(img, C.XCORE_CLAMP + 6, bytes([MAX_XCORE, 0x24]))
    check(stub_at <= C.RESO_AT, "slave stubs")

    # 7. Cobalt filter types 0-3 as types 34-37: engine and tables, then the dispatch and the clamp
    a, b, n = K.VINTAGE
    check(get(cobalt, a, n) == get(img, b, n), "vintage table")
    check(C.RESO_AT % 8 == K.RESO[0] % 8, "filter alignment")
    table_at = (C.RESO_AT + K.RESO[1] - K.RESO[0] + 0xF) & ~0xF
    tables = {}
    for lo, hi in K.RESO_TABLES:
        tables[lo] = table_at
        put(img, table_at, get(cobalt, lo, hi - lo))
        table_at = (table_at + hi - lo + 0xF) & ~0xF
    code = bytearray(get(cobalt, K.RESO[0], K.RESO[1] - K.RESO[0]))
    counts = {}
    for off in range(0, len(code), 4):
        v, = struct.unpack_from("<I", code, off)
        if v not in K.RESO_LITERALS:
            continue
        kind, target, _ = K.RESO_LITERALS[v]
        new = target if kind == "carbon" else gsyms[target] if kind == "glue" else tables[target]
        struct.pack_into("<I", code, off, new)
        counts[v] = counts.get(v, 0) + 1
    check(counts == {v: n for v, (_, _, n) in K.RESO_LITERALS.items()}, "Cobalt filter literal counts")
    put(img, C.RESO_AT, code)
    syms.update(reso_filter=C.RESO_AT, reso_tables=tables, filter_block=gsyms["cobalt_filter_block"])

    h, = struct.unpack_from("<H", img, C.FILTER_DISPATCH - BASE)
    check(h >> 8 == 0x4B, "filter dispatch")                          # ldr r3,[pc,#imm]
    dispatch_lit = ((C.FILTER_DISPATCH + 4) & ~3) + (h & 0xFF) * 4
    check(u32(img, dispatch_lit) == C.FILTER_UPPER, "filter dispatch literal")

    expect(img, C.TYPE_CLAMP, "2129", "slave Type clamp")
    expect(img, C.TYPE_CLAMP + 4, "a8bf2124", "slave Type clamp")
    put(img, C.TYPE_CLAMP, bytes([MAX_FILTER, 0x29]))
    put(img, C.TYPE_CLAMP + 6, bytes([MAX_FILTER, 0x24]))

    # 8. Argon filters as types 38-45: the glue after the OscMod glue, then Argon's tables; its .bss after the
    # Cobalt glue's. The filter dispatch goes to af_filter_block, which sends types below 38 on.
    A = ArgonSlave
    for lit, name in C.FILTER_LITERALS.items():
        check(u32(img, lit) == C.FILTER_EXTERNS[name], f"Carbon L engine literal {lit:#x} ({name})")
    af = load_glue("argon_filter")
    af_at = (syms["oscmod_end"] + 0xFF) & ~0xFF
    af_bss = (C.RAM_AT + glue["sections"][".bss"][2] + 15) & ~15
    check(af_bss + af["sections"][".bss"][2] + 16 <= C.ARGON_BSS[0], "slave RAM (Argon filter glue)")
    tab_at = (af_at + af["sections"][".text"][2] + 15) & ~15
    af_externs = dict(C.FILTER_EXTERNS, af_next=gsyms["cobalt_filter_block"],
                      **{n: gsyms[n] for n in C.FILTER_SLEEP},
                      **{name: engine | 1 for engine, name, _ in C.ENGINE_LITERALS.values()})
    for name, (addr, n) in A.FILTER_TABLES.items():
        put(img, tab_at, get(argon, addr, n))
        af_externs[name] = tab_at
        tab_at = (tab_at + n + 15) & ~15
    check(tab_at <= C.FLASH_END, "slave flash (Argon filters)")
    text, fsyms = thumb.link_object(af, af_at, af_bss, af_externs)
    put(img, af_at, text)
    struct.pack_into("<I", img, dispatch_lit - BASE, fsyms["af_filter_block"] | 1)
    for lit, (engine, _, shim) in C.ENGINE_LITERALS.items():   # Carbon's engines sleep with their voices
        repoint(img, lit, engine | 1, fsyms[shim] | 1, f"filter engine literal {lit:#x}")
    syms.update(argon_filter=fsyms, argon_filter_at=af_at, argon_filter_tables=af_externs)

    # 8b. osc 2's voice body of the block function runs in C (block_glue.c): the head of the stock body calls
    # bf_voice(voice, out) and goes to its tail, so the rest of the body is never run. A silent voice goes to
    # om_skip_voice from there. The glue takes the stock SVF engine's room, which has to be dead by now
    check(not any(r[2] == "ca_svf" for r in af["relocs"][".text"]), "argon_filter.c still calls the stock SVF engine")
    check(not literal_refs(img, C.SVF_ROOM[0] | 1, C.GLUE_AT), "a literal still points at the stock SVF engine")
    bg = load_glue("block_glue")
    check(bg["sections"][".bss"][2] == 0, "block glue .bss")
    bg_externs = dict(C.BLOCK_EXTERNS, **{k: om_externs[k] for k in (
        "ca_patch", "ca_xmod", "ca_xmod_mod", "ca_xmod_mod_on", "ca_route", "ca_unipolar", "ca_mod_ctrl", "ca_mod_a",
        "ca_mod_b", "ca_xphase", "ca_xinc", "ca_xcore_lp", "ca_xcore_lpf")},
        om_render2=osyms["om_render2"] | 1, om_skip_voice=osyms["om_skip_voice"] | 1, om_skip=osyms["om_skip"],
        om_combine=osyms["om_combine"])
    text, bsyms = thumb.link_object(bg, C.SVF_ROOM[0], 0, bg_externs)
    check(C.SVF_ROOM[0] + len(text) <= C.SVF_ROOM[1], "the stock SVF engine's room (block glue)")
    put(img, C.SVF_ROOM[0], text + b"\xff" * (C.SVF_ROOM[1] - C.SVF_ROOM[0] - len(text)))
    expect(img, C.OSC2_VOICE, "9f4b1b78002b", "osc 2's voice body")
    check(u32(img, ((C.OSC2_VOICE + 4) & ~3) + 0x9F * 4) == C.XMOD_MOD_ON, "osc 2's voice body literal")
    put(img, C.OSC2_VOICE, bytes.fromhex("0098" "0299")                      # ldr r0, [sp] ; ldr r1, [sp, #8]
        + thumb.enc_bl(C.OSC2_VOICE + 4, bsyms["bf_voice"])                  # the block function saved lr on entry
        + thumb.enc_b_w(C.OSC2_VOICE + 8, C.VOICE_TAIL))
    syms.update(block_glue=bsyms, block_glue_end=C.SVF_ROOM[0] + len(text))

    # 9. Distortion takes patch +0x02 (ID 0xC1, set by ar_setter); Free Run moves to +0x65 bit 6, which
    # ar_setter keeps in ar_free_run: the note-on test reads that, and patch loads apply +0x02 as 0xC1
    expect(img, C.FREE_RUN_TEST, "a378002b", "note-on Free Run test")
    stub_at = (tab_at + 15) & ~15
    s = Asm(stub_at)
    s.mov32("r3", syms["ar_free_run"])
    s.ldrb("r3", "r3", 0)
    s.cmp("r3", 0)
    s.bx("lr")
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.FREE_RUN_TEST, thumb.enc_bl(C.FREE_RUN_TEST, stub_at))   # the function saved lr on entry
    syms["stub_free_run"] = stub_at
    # a note on an idle voice starts in 0x41E9C4, which keeps Free Run in r5 until its reset test at 0x41EAE2
    expect(img, C.FREE_RUN_IDLE, "ad780244", "idle-voice note-on Free Run load")
    expect(img, C.FREE_RUN_IDLE_BASE, "504d", "idle-voice note-on: ldr r5, =PATCH")
    check(u32(img, ((C.FREE_RUN_IDLE_BASE + 4) & ~3) + 0x140) == C.PATCH, "idle-voice note-on: r5 = the patch copy")
    stub_at = (stub_at + len(stub) + 15) & ~15
    s = Asm(stub_at)
    s.h(0x4402)                                                      # add r2, r0 (the instruction replaced)
    s.mov32("r5", syms["ar_free_run"])
    s.ldrb("r5", "r5", 0)
    s.bx("lr")
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, C.FREE_RUN_IDLE, thumb.enc_bl(C.FREE_RUN_IDLE, stub_at))   # lr saved on entry, free until 0x41EAC2
    syms["stub_free_run_idle"] = stub_at
    check(img[C.OFFSET_TO_ID + OFF_DIST - BASE] == ID_FREE_RUN, "slave offset -> ID table: +0x02")
    img[C.OFFSET_TO_ID + OFF_DIST - BASE] = ID_DIST
    # Cutoff Scaling comes with the LFO Syncs' byte in patches (ar_setter), and as ID 0xC5 from edits; +0x63 is
    # Spread, which ar_setter keeps out of this copy
    check(img[C.OFFSET_TO_ID + OFF_SPREAD - BASE] == ID_CUTOFF_SCALING, "slave offset -> ID table: +0x63")
    img[C.OFFSET_TO_ID + OFF_SPREAD - BASE] = ID_SPREAD
    tab_at = stub_at + len(stub)
    check(tab_at <= C.FLASH_END, "slave flash (Free Run stub)")

    # 10. Distortion, Spread and Param B as mod destinations 59-62 (see NOTES.md, "Distortion as a mod destination",
    # "Argon Spread on Iron" and "Param B as a mod destination")
    end = BASE + len(carbon)
    at = (tab_at + 15) & ~15
    n = N_DESTS + EXTRA_DESTS
    at = extend_table(img, at, C.MOD_PAIRS, 12 * 4 * N_DESTS, struct.pack("<12I", *[1] * 12) * EXTRA_DESTS, 1, end,
                      "slave mod pairs")
    at = extend_table(img, at, C.MOD_FLAGS, 4 * N_DESTS, struct.pack("<I", 2) * EXTRA_DESTS, 1, end, "slave mod flags")
    at = extend_table(img, at, C.MOD_DEST_IDS, N_DESTS, [0x7F] * EXTRA_DESTS, 2, end, "slave mod dest -> ID")
    for t in C.MOD_PASSES:                                # [59] is padding, but [60] isn't free
        check(img[t + DEST_DIST - BASE] == 0, f"slave mod table {t:#x}[59]")
        at = extend_table(img, at, t, N_DESTS + 1, [0] * (EXTRA_DESTS - 1), 1, end, f"slave mod table {t:#x}")
    for t in C.MOD_RAM_AT_59:                             # RAM bytes [59]: padding, not referenced
        check(not literal_refs(img, t + DEST_DIST, end) and not literal_refs(img, t + DEST_DIST - 3, end),
              f"slave RAM {t:#x}[59]")
    for a, old, new in C.MOD_LIMITS:
        bump(img, a, old, new, f"slave mod destination limit at {a:#x}")
    # the routing array (int16 per destination) is followed by an int16 that the setter of patch +0x53
    # writes (.data value 0x7FFF), then another int16 and a float per voice, and bytes [60] and [62] of the polarity
    # arrays are variables too: all move to free RAM, so route[59-62] and those bytes are what they leave
    md_ram = (af_bss + af["sections"][".bss"][2] + 15) & ~15
    md_voice = 20                                         # the float[4]'s offset in md_ram
    check(md_ram + md_voice + C.MOD_ROUTE62_VAR[2] <= C.ARGON_BSS[0], "slave RAM (mod destinations 59-62)")
    route59 = C.MOD_ROUTE + 2 * DEST_DIST
    route60 = C.MOD_ROUTE + 2 * DEST_SPREAD
    refs = literal_refs(img, route59, end)
    check(refs == list(C.MOD_ROUTE59_LITERALS), f"slave literals to {route59:#x}")
    for r in refs:
        struct.pack_into("<I", img, r - BASE, md_ram)
    moved = [(C.MOD_ROUTE60_VAR, md_ram + 4)] + [(v, md_ram + 8 + 4 * i) for i, v in enumerate(C.MOD_POLARITY_VARS)]
    moved += [(C.MOD_POLARITY62_VAR, md_ram + 16), (C.MOD_ROUTE62_VAR[:2], md_ram + md_voice)]
    check(C.MOD_ROUTE60_VAR[0] == route60, "slave route[60]")
    check(C.MOD_ROUTE62_VAR[0] == C.MOD_ROUTE + 2 * DEST_PARAM_B[1], "slave route[62]")
    for t, (var, _) in zip(C.MOD_RAM_AT_59, C.MOD_POLARITY_VARS):
        check(var == t + DEST_SPREAD, f"slave polarity[60] of {t:#x}")
    check(C.MOD_POLARITY62_VAR[0] == C.MOD_RAM_AT_59[0] + DEST_PARAM_B[1], "slave polarity[62]")
    check(not literal_refs(img, C.MOD_RAM_AT_59[1] + DEST_PARAM_B[1], end), "slave polarity[62] of the second array")
    for (var, count), new in moved:
        refs = literal_refs(img, var, end)
        check(len(refs) == count, f"slave literals to {var:#x}")
        for r in refs:
            struct.pack_into("<I", img, r - BASE, new)
    check(u32(img, C.MAIN_LITERAL) == C.MAIN, "slave reset handler main literal")
    boot = at
    s = Asm(boot)
    s.mov32("r0", md_ram)
    s.movw("r1", 0x7FFF)
    s.h(0x8001)                                           # strh r1, [r0]
    s.movs("r1", 0)                                       # the polarity variables were .bss
    s.str("r1", "r0", 8)
    s.str("r1", "r0", 12)
    s.str("r1", "r0", 16)
    s.mov32("r2", route60)                                # the .data values are there at boot
    s.ldr("r1", "r2")
    s.str("r1", "r0", 4)
    for i in range(0, C.MOD_ROUTE62_VAR[2], 4):
        s.ldr("r1", "r2", 4 + i)
        s.str("r1", "r0", md_voice + i)
    s.movs("r1", 0x7F)
    s.h(0x8011, 0x8051, 0x8091)                           # strh r1, [r2] ; [r2, #2] ; [r2, #4]: route[60-62]
    s.mov32("r0", route59)
    s.h(0x8001)
    s.b(C.MAIN & ~1)
    stub = s.assemble()
    put(img, boot, stub)
    struct.pack_into("<I", img, C.MAIN_LITERAL - BASE, boot | 1)
    tab_at = boot + len(stub)
    check(tab_at <= C.FLASH_END, "slave flash (mod destinations 59-62)")
    syms.update(mod_dest_boot=boot, mod_dest_ram=md_ram)

    syms["end"] = tab_at
    pad = (-len(img)) % PAGE
    img.extend(b"\xff" * pad)
    return bytes(img), syms


# ------------------------------------------------------------------------------------------ master

class CobaltMaster:
    """Addresses in the Cobalt8 2.1 master: the oscillator preview renderers (the 128-point
    waveform the panel draws). Each is preview(out[128], param_a, param_b), a leaf function."""
    SWITCH = 0x42D41C                      # tbh table, 40 cases: add r0,sp,#0x88 ; ldr r3,=fn ; blx r3
    CODE = (0x423C18, 0x427808)
    TABLES = ((0x44D4E4, 0x44D8EC), (0x453CE8, 0x453EEC), (0x46D2CC, 0x46F008), (0x470804, 0x4710CC),
              (0x4730CC, 0x4736D0))
    DATA = (0x204001B0, 0x20400AB4)        # constant .data tables (never written), image at DATA_LMA
    DATA_LMA, DATA_VMA = 0x4741E4, 0x20400000
    SCRATCH = ((0x20414EA8, 0x20414EC4), (0x2041EB58, 0x2041ED7C))   # .bss written before read
    LITERALS = {                           # value -> number of literal words (checked)
        0x44D4E4: 1, 0x44D6E8: 3, 0x453CE8: 4, 0x46D2CC: 3, 0x46D300: 3, 0x46D334: 2, 0x46E388: 6,
        0x46E3D4: 5, 0x46EE04: 4, 0x470804: 3, 0x470A08: 4, 0x470CC4: 3, 0x470EC8: 12, 0x4730CC: 7,
        0x204001B0: 3, 0x204001F0: 3, 0x204008D4: 6, 0x20400940: 3, 0x20400A94: 6,
        **{a: 1 for a in range(0x20414EA8, 0x20414EC4, 4)},
        **{a: 1 for a in (0x2041EB58, 0x2041EB5C, 0x2041EB60, 0x2041EB64, 0x2041EB68, 0x2041EB6C, 0x2041EB70,
                          0x2041EB74, 0x2041EB78, 0x2041EB84, 0x2041EB88, 0x2041EB8C, 0x2041EB90, 0x2041EB94,
                          0x2041EB98, 0x2041EB9C, 0x2041EBA0, 0x2041EC88, 0x2041EC94, 0x2041ECA0, 0x2041ECAC,
                          0x2041ECB0, 0x2041ECB4, 0x2041ECB8, 0x2041ECBC, 0x2041ED44, 0x2041ED48, 0x2041ED4C,
                          0x2041ED64, 0x2041ED68, 0x2041ED6C, 0x2041ED70, 0x2041ED74, 0x2041ED78)},
        0x2041EC84: 2,
    }


class CarbonMaster:
    END = 0x484E00
    STUB_AT = 0x485000
    PREVIEW_AT = 0x486000                  # Cobalt preview code, then its tables
    FREE_END = 0x49C000                    # user storage starts here
    RAM_AT = 0x20452000                    # preview scratch (free: stack ends 0x2044FFF0, heap limit 0x2045AFFC)
    EDIT = 0x2043B9E4                      # edit buffer
    SETTER_TABLE = 0x431844                # ldr pc,[table, (id-3)*4]; value in r6
    SETTER_DONE = 0x430426                 # common exit
    CORE_CLAMPS = (0x4305CA, 0x430606)     # cmp r6,#0x37 ; it ge ; movge r6,#0x37 (IDs 0x3E, 0x3F)
    OFFSET_TO_ID = 0x452EE8
    PREVIEW_HOOK = 0x42DB24                # ldr r3,=CORE_KIND ; ldr.w r6,[r3,r5,lsl #2] (r5 = Core, r4 = osc)
    PREVIEW_RESUME = 0x42DB2A
    PREVIEW_SEND = 0x42DBD8                # builds and sends the 0x7A message from sp+0x88
    CORE_KIND = 0x4806A4
    TYPE_CLAMP = 0x430D9C                  # cmp r6,#0x21 ; it ge ; movge r6,#0x21 (filter Type, ID 0x2A)
    XCORE_CLAMP = 0x430642                 # cmp r6,#5 ; it ge ; movge r6,#5 (XCore, ID 0xC6, +0x65)
    APPLY = (0x440980, "2de9f047")         # patch apply(record): push.w {r4-r10,lr}
    GETTER_TABLE = 0x43DFE8                # last-value getter: ldr pc,[table,(id-3)*4]; cases ldrb.w r2,[r10,#off]
    GETTER_DONE = 0x43DFC0                 #   then b here (r10 = edit buffer)
    GETTER_NONE = 0x43E544                 # its default case: movs r2,#0
    MUTATE_MODES = 0x452F68                # per patch byte: 0 keep, 1-3 random steps (0x43E724)
    CC_IN = (0x44027C, "38b50c46")         # parameter from the panel (msg): push {r3-r5,lr} ; mov r4,r1
    CC_SEND = 0x42AF48                     # send(ch, id, val, flags) to the slave / panel links
    DOUBLE_SPAN = 0x446078                 # libgcc soft-double helpers (Argon panel 0x43BE64, same bytes)
    WAVMOD_RAM = 0x20453000                # Argon WavMod scratch and points (free, below MULTI_RAM)

    # multi (tools/glue/multi_master.c)
    MULTI_RAM = 0x20454000                 # glue .bss (free RAM, above the preview scratch)
    MOD_RAM = MULTI_RAM - 0x10             # moved out of the routing array: route[59]'s int16 (+0), route[60]'s word
                                           # (+4), route[62]'s slot status array (+8)
    # mod engine (a copy of the slave's on the edit buffer): per-destination tables, 59 entries
    MOD_PAIRS = 0x4521F8                   # allowed (source, destination): word [src + 12 * dst]
    MOD_FLAGS = 0x452070                   # word per destination; bit 0: computed here (FX destinations)
    MOD_DEST_IDS = 0x45215C                # parameter ID per destination
    MOD_PASSES = (0x452198,)               # byte per destination: [59] is padding, a string starts at [60]
    MOD_ROUTE = 0x2040075C                 # int16 per destination (.data)
    MOD_ROUTE59_LITERALS = (0x43162C, 0x435CD8, 0x4391F8, 0x439AF8, 0x440664)   # the int16 after it
    MOD_ROUTE60_VAR = (0x204007D4, 20)     # the word route[60] and [61] overlap (.data), its literals
    MOD_ROUTE62_VAR = (0x204007D8, 4, 8)   # the slot status byte per slot route[62] overlaps: literals, size
    MOD_STATUS_WALK = 0x204007D7           # one literal to the byte before them: 0x43DD90 ldrb r6,[r5,#1]!
    MOD_LIMITS = (
        (0x4260FA, "3a29", "3e29"),        # find slot (source, destination) 0x4260F4: cmp r1,#0x3a
        (0x42DE6C, "3a2f", "3e2f"),        # route add 0x42DDC4: cmp r7,#0x3a
        (0x43CD5C, "3a29", "3e29"),        # destination setter: cmp r1,#0x3a
    )
    SEQ_LANE_IDS = 0x44CE7C                # per parameter ID: nonzero = sequencer parameter lanes may record it
    MAIN_LITERAL = 0x410374                # reset handler: ldr r3,=main ; blx r3
    MAIN = 0x443A09
    HOOKS = {                              # glue function: (stock function, its first 4 bytes, trampoline)
        "multi_note_on": (0x4367BC, "2de9f04f", "ma_orig_note_on"),      # push.w {r4-r11,lr}
        "multi_note_off": (0x42B480, "2de9f04f", "ma_orig_note_off"),    # push.w {r4-r11,lr}
        "multi_voice_mode": (0x42C654, "08b50f28", "ma_orig_voice_mode"),   # push {r3,lr} ; cmp r0,#0xf
        "multi_cc_send": (0x42AF48, "00b583b0", "ma_orig_cc_send"),      # push {lr} ; sub sp,#0xc
        "multi_cc_in": (0x44027C, "38b50c46", "ma_orig_cc_in"),          # push {r3-r5,lr} ; mov r4,r1
        "multi_apply": (0x440980, "2de9f047", "ma_orig_apply"),          # push.w {r4-r10,lr}
        "multi_arp_add": (0x4381A8, "f0b583b0", "ma_orig_arp_add"),      # push {r4-r7,lr} ; sub sp,#0xc
        "multi_arp_remove": (0x436700, "f8b50546", "ma_orig_arp_remove"),   # push {r3-r7,lr} ; mov r5,r0
    }
    LOAD_SEQ = 0x4400C1
    LITERALS = (                           # (literal word, stock function, glue function)
        (0x440794, LOAD_SEQ, "multi_load_cmd"),     # the panel's "#" message (load sequence n)
        (0x440928, LOAD_SEQ, "multi_noop"),         # deferred sequence load (never queued now)
        (0x440AF8, LOAD_SEQ, "multi_noop"),         # patch apply: load the patch's Linked Sequence
        (0x4433BC, LOAD_SEQ, "multi_boot"),         # boot: load the last sequence
        (0x43EAC0, 0x42F955, "multi_build"),        # save: build the 4 KB sequence image
        (0x43EB98, 0x43E875, "multi_save"),         # save with name -> save
        (0x441FDC, 0x43BCF9, "multi_init_cmd"),     # SysEx 0x1C 01: Init Seq
        (0x43E6BC, 0x42F879, "multi_pack"),         # save patch: pack the edit buffer
        (0x437888, 0x437795, "multi_arp_unsustain"),   # pedal up: a sustained key leaves the arpeggiator
        (0x43792C, 0x437795, "multi_arp_unsustain"),   # sustain list full: so does the key it drops
        (0x4352CC, 0x4378BD, "multi_sustain_add"),  # key handler: key up with the sustain flag set
        (0x435294, 0x437891, "multi_relatch"),      # key handler: Chord Latch's new chord (sustain off, on)
    )
    EXTERNS = {
        "ma_seq_save": 0x43E875, "ma_seq_init": 0x43BCF9, "ma_send_patch": 0x42F8D5, "ma_pack_edit": 0x42F879,
        "ma_eeprom_read": 0x412FA5, "ma_name_msg": 0x42A9A5, "ma_sysex_send": 0x42D941,
        "ma_eeprom_busy": 0x2041FCA0, "ma_voices": 0x2043CF10, "ma_voice_mode": 0x20403384,
        "ma_stack": 0x20403385, "ma_poly": 0x2040337C,
        "ma_cur_bank": 0x20408E30, "ma_cur_slot": 0x20408E49, "ma_cur_seq": 0x20408E5D, "ma_cur_name": 0x20408E38,
        "ma_seq_flash": 0x49C000, "ma_edit": 0x2043B9E4, "ma_setter": 0x43014D, "ma_fx_reset": 0x426B25,
        "ma_mod_reset": 0x43BFFD, "ma_mod_add": 0x42DDC5, "ma_offset_ids": 0x452EE8,
        "ma_apply_mask": 0x4531E8, "ma_apply_masked": 0x20417C60,
        "ma_note_send": 0x42AC85, "ma_mpe_on": 0x42B20D, "ma_mpe_off": 0x426A4D, "ma_sustain": 0x20420689,
        "ma_mpe": 0x204168AA, "ma_lfo": 0x204460F8, "ma_ms": 0x2040A368, "ma_ticks_us": 0x2040E61C,
        "ma_midi_mode": 0x204049BC, "ma_midi_local": 0x2040E628, "ma_midi_ch": 0x2043CF0C,
        "ma_arp_unsustain": 0x437795, "ma_sustain_add": 0x4378BD, "ma_sustain_set": 0x437891,
        "ma_latch": 0x20420688, "ma_keys_down": 0x204170C8, "ma_arp_note": 0x436289, "ma_arp_notes": 0x20400208,
    }
    MOD_IDS = (*range(0x58, 0x60), *range(0x64, 0x74), 0xB1, 0xB2)   # mod slot depth/source/dest, status, clear
    DEFAULT_NAME = 0x44D5F0                # "User Seq ": name prefix of a sequence saved without a name


def cobalt_preview_addresses(cobalt_master):
    fns = []
    for k in range(40):
        case = CobaltMaster.SWITCH + 2 * struct.unpack_from("<H", cobalt_master, CobaltMaster.SWITCH - BASE + 2 * k)[0]
        h0, h1 = struct.unpack_from("<HH", cobalt_master, case - BASE)
        check(h0 == 0xA822 and h1 >> 8 == 0x4B, f"Cobalt preview case {k}")
        fns.append(u32(cobalt_master, ((case + 6) & ~3) + (h1 & 0xFF) * 4))
    check(all(CobaltMaster.CODE[0] <= f & ~1 < CobaltMaster.CODE[1] for f in fns), "Cobalt preview range")
    return fns


def patch_master(master, cobalt_master, argon_panel, multi=True):
    M, K = CarbonMaster, CobaltMaster
    img = bytearray(master)
    check(len(img) == M.END - BASE, "Carbon master size")
    syms = {}
    hooked = {}

    # Cobalt preview renderers: code, tables, constant .data, scratch RAM
    at = M.PREVIEW_AT
    code_delta = at - K.CODE[0]
    check(code_delta % 4 == 0, "preview alignment")
    moved = [(K.CODE[0], K.CODE[1], at)]
    at = (at + K.CODE[1] - K.CODE[0] + 0xFF) & ~0xFF
    for lo, hi in K.TABLES:
        at += lo % 4
        moved.append((lo, hi, at))
        put(img, at, get(cobalt_master, lo, hi - lo))
        at = (at + hi - lo + 0xF) & ~0xF
    data_at = at
    put(img, data_at, get(cobalt_master, K.DATA_LMA + K.DATA[0] - K.DATA_VMA, K.DATA[1] - K.DATA[0]))
    moved.append((K.DATA[0], K.DATA[1], data_at))
    at = (data_at + K.DATA[1] - K.DATA[0] + 0xF) & ~0xF
    ram = M.RAM_AT
    for lo, hi in K.SCRATCH:
        moved.append((lo, hi, ram))
        ram = (ram + hi - lo + 0xF) & ~0xF
    scratch_end = ram
    magic_at = ram                         # scratch is zeroed on first use, keyed on this word
    table_at = at
    at += 4 * 40
    check(at <= M.FREE_END, "master free flash")

    def relocate(v):
        for lo, hi, new in moved:
            if lo <= v < hi:
                return new + v - lo
        raise RuntimeError(f"no mapping for {v:#x}")

    code = bytearray(get(cobalt_master, K.CODE[0], K.CODE[1] - K.CODE[0]))
    counts = {}
    for off in range(0, len(code), 4):
        v, = struct.unpack_from("<I", code, off)
        if v in K.LITERALS:
            struct.pack_into("<I", code, off, relocate(v))
            counts[v] = counts.get(v, 0) + 1
    check(counts == K.LITERALS, "Cobalt preview literal counts")
    put(img, M.PREVIEW_AT, code)
    put(img, table_at, struct.pack("<40I", *(f + code_delta for f in cobalt_preview_addresses(cobalt_master))))
    syms.update(preview_table=table_at, preview_ram=M.RAM_AT, preview_magic=magic_at, preview_end=at)

    # Argon: its panel's preview table (36 banks x 5 waves x 128 points, then entries 37-39 for Clocked,
    # Sine and Square Noise; entry 36 is empty) and the glue
    entry = 5 * 128
    waves = get(argon_panel, ArgonPanel.PREVIEWS, N_ARGON_BANKS * entry)
    waves += get(argon_panel, ArgonPanel.PREVIEWS + (N_ARGON_BANKS + 1) * entry, 3 * entry)
    check(get(argon_panel, ArgonPanel.PREVIEWS + N_ARGON_BANKS * entry, entry) == bytes(entry), "Argon preview entry 36")
    waves_at = (at + 0xF) & ~0xF
    put(img, waves_at, waves)
    at = (waves_at + len(waves) + 0xF) & ~0xF
    # Argon's panel WavMod for the previews: its code, tables and scratch RAM; the soft-double helpers it
    # calls are already in the master, its tan is the glue's
    A = ArgonPanel
    lo, hi = A.DOUBLE_SPAN
    double_at = M.DOUBLE_SPAN
    check(get(img, double_at, hi - lo) == get(argon_panel, lo, hi - lo), "master soft-double helpers")
    lo, hi = A.WAVMOD_CODE
    wavmod_at = place(at, lo)
    wm_moved = [(lo, hi, wavmod_at)]
    put(img, wavmod_at, get(argon_panel, lo, hi - lo))
    at = wavmod_at + hi - lo
    for lo, hi in A.WAVMOD_TABLES:
        at = place(at, lo)
        wm_moved.append((lo, hi, at))
        put(img, at, get(argon_panel, lo, hi - lo))
        at += hi - lo
    lo, hi = A.WAVMOD_RAM
    wm_moved.append((lo, hi, place(M.WAVMOD_RAM, lo)))
    points = (place(M.WAVMOD_RAM, lo) + hi - lo + 0xF) & ~0xF
    check(points + 4 * 128 <= M.MOD_RAM, "master RAM (Argon WavMod)")
    tan_literals = []
    lo, hi = A.WAVMOD_CODE
    n = 0
    for a in range(lo, hi, 4):
        v = u32(argon_panel, a)
        r = next((new + v - l for l, h, new in wm_moved if l <= v < h), None)
        if v in A.DOUBLE_HELPERS:
            r = double_at + v - A.DOUBLE_SPAN[0]
        elif v == A.TAN:
            r = 0
            tan_literals.append(wavmod_at + a - lo)
        if r is not None:
            struct.pack_into("<I", img, wavmod_at + a - lo - BASE, r)
            n += 1
    check(n == A.WAVMOD_LITERALS and len(tan_literals) == 1, f"Argon WavMod literal count {n}")
    at = (at + 0xF) & ~0xF

    cc_in_tramp = at
    apply_tramp = at + 8
    at += 16
    glue = load_glue("argon_master")
    externs = {"am_edit": M.EDIT, "am_cc_send": M.CC_SEND | 1, "am_waves": waves_at, "am_orig_cc_in": cc_in_tramp | 1,
               "am_orig_apply": apply_tramp | 1,
               "am_wavmod": (wavmod_at + A.WAVMOD - A.WAVMOD_CODE[0]) | 1, "am_points": points}
    text, asyms = thumb.link_object(glue, at, 0, externs)
    check(glue["sections"][".bss"][2] == 0, "Argon master glue has no RAM")
    put(img, at, text)
    for a in tan_literals:
        struct.pack_into("<I", img, a - BASE, asyms["am_tan"] | 1)
    at = (at + len(text) + 0xF) & ~0xF
    check(at <= M.FREE_END, "master free flash (Argon)")
    func, first = M.CC_IN
    hook(img, func, first, asyms["am_cc_in"], cc_in_tramp, hooked)
    func, first = M.APPLY                  # before the multi's hook, which then chains to this one
    hook(img, func, first, asyms["am_apply"], apply_tramp, hooked)
    syms.update(argon_glue=asyms, argon_waves=waves_at, argon_wavmod=wavmod_at + A.WAVMOD - A.WAVMOD_CODE[0],
                argon_points=points)

    # stubs
    stub_at = M.STUB_AT

    # 1. setter: ID 0xB4 stores +0x66 (ID 0xB7 already stores +0x67 at 0x432022)
    entry = M.SETTER_TABLE + 4 * (ID_PARAM_B[0] - 3)
    check(u32(img, entry) == M.SETTER_DONE | 1, "master setter: ID 0xB4 unused")
    b2 = u32(img, M.SETTER_TABLE + 4 * (ID_PARAM_B[1] - 3)) & ~1
    expect(img, b2 + 2, "83f86760", "master setter: ID 0xB7 stores +0x67")
    s = Asm(stub_at)
    s.mov32("r3", M.EDIT)
    s.strb("r6", "r3", OFF_PARAM_B[0])
    s.b(M.SETTER_DONE)
    stub = s.assemble()
    put(img, stub_at, stub)
    struct.pack_into("<I", img, entry - BASE, stub_at | 1)
    syms["stub_setter_b1"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15

    # 2. oscillator preview: the type gets its bit 7 from +0x65; Cores 56-95 use Cobalt's renderer with
    # Param A (Contour) and Param B, types 96-131 Argon's preview table
    expect(img, M.PREVIEW_HOOK, "6c4b53f82560", "master preview generator")
    s = Asm(stub_at)
    s.mov("r0", "r4")
    s.mov("r1", "r5")
    s.bl(asyms["am_full_type"])
    s.mov("r5", "r0")
    s.cmp("r5", FIRST_ARGON)
    s.bcond("ge", "argon")
    s.cmp("r5", N_CARBON_CORES)
    s.bcond("ge", "cobalt")
    s.mov32("r3", M.CORE_KIND)
    s.ldr_lsl2("r6", "r3", "r5")
    s.b(M.PREVIEW_RESUME)
    s.label("cobalt")
    # Some renderers keep state in their scratch RAM between calls (Cobalt's .bss, zero at boot). Carbon's
    # startup doesn't clear this RAM, so clear it once here (r1-r3 and r6 are free at the hook).
    s.mov32("r3", magic_at)
    s.ldr("r1", "r3")
    s.mov32("r2", PREVIEW_MAGIC)
    s.h(0x4291)                                       # cmp r1, r2
    s.bcond("eq", "ready")
    s.str("r2", "r3")
    s.mov32("r3", M.RAM_AT)
    s.mov32("r1", 0)
    s.mov32("r2", scratch_end)
    s.label("clear")
    s.h(0xF843, 0x1B04)                               # str.w r1, [r3], #4
    s.h(0x4293)                                       # cmp r3, r2
    s.bcond("ne", "clear")
    s.label("ready")
    s.h(0xA822)                                       # add r0, sp, #0x88
    s.mov32("r3", M.EDIT)
    s.h(0x4423)                                       # add r3, r4
    s.ldrb("r1", "r3", 6)
    s.ldrb("r2", "r3", OFF_PARAM_B[0])
    s.h(0x3D00 | N_CARBON_CORES)                      # subs r5, #56
    s.mov32("r3", table_at)
    s.ldr_lsl2("r3", "r3", "r5")
    s.blx("r3")
    s.b(M.PREVIEW_SEND)
    s.label("argon")
    s.h(0xA822)                                       # add r0, sp, #0x88
    s.mov("r1", "r5")
    s.mov("r2", "r4")
    s.bl(asyms["am_preview"])
    s.b(M.PREVIEW_SEND)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, M.PREVIEW_HOOK, thumb.enc_b_w(M.PREVIEW_HOOK, stub_at))
    syms["stub_preview"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15
    check(stub_at <= M.PREVIEW_AT, "master stubs")

    # 3. XCore setter: keep the type bits 4-5 and Free Run (bit 6) of +0x65, the mode in bits 0-3 clamped
    # to 11 (Argon's OscMod modes are 6-11)
    expect(img, M.XCORE_CLAMP, "052ea8bf0526", "master XCore clamp")
    s = Asm(stub_at)
    s.h(0xF006, 0x030F)                               # and r3, r6, #0xF
    s.cmp("r3", MAX_XCORE)
    s.h(0xBFC8, 0x2300 | MAX_XCORE)                   # it gt ; movgt r3, #11
    s.h(0xF006, 0x0600 | XCORE_HI_BITS | FREE_RUN_BIT)   # and r6, r6, #0x70
    s.h(0x431E)                                       # orrs r6, r3
    s.b(M.XCORE_CLAMP + 6)
    stub = s.assemble()
    put(img, stub_at, stub)
    put(img, M.XCORE_CLAMP, thumb.enc_b_w(M.XCORE_CLAMP, stub_at) + b"\x00\xbf")
    syms["stub_xcore"] = stub_at
    stub_at = (stub_at + len(stub) + 15) & ~15
    check(stub_at <= M.PREVIEW_AT, "master stubs")

    # Core clamps 55 -> 127 (the type's low 7 bits)
    for a in M.CORE_CLAMPS:
        expect(img, a, "372ea8bf3726", "master Core clamp")
        put(img, a, bytes([0x7F, 0x2E]))
        put(img, a + 4, bytes([0x7F, 0x26]))

    # 4. patch load applies +0x66 through ID 0xB4
    check(img[M.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] == 0 and img[M.OFFSET_TO_ID + OFF_PARAM_B[1] - BASE] == 0xB7,
          "master offset -> ID table")
    img[M.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] = ID_PARAM_B[0]

    # 5. filter Type clamp 33 -> 45
    expect(img, M.TYPE_CLAMP, "212ea8bf2126", "master Type clamp")
    put(img, M.TYPE_CLAMP, bytes([MAX_FILTER, 0x2E]))
    put(img, M.TYPE_CLAMP + 4, bytes([MAX_FILTER, 0x26]))

    # 5b. Distortion (ID 0xC1) stores +0x02; Free Run (0xC3) sets bit 6 of +0x65 instead; patch loads
    # apply +0x02 as 0xC1 (Free Run comes with XCore's byte); the getter follows; mutate leaves +0x65 alone
    # (a random step on the whole byte would change the type bits and Free Run)
    stub_at = (at + 15) & ~15
    entry = M.SETTER_TABLE + 4 * (ID_DIST - 3)
    check(u32(img, entry) == M.SETTER_DONE | 1, "master setter: ID 0xC1 unused")
    s = Asm(stub_at)
    s.mov32("r3", M.EDIT)
    s.strb("r6", "r3", OFF_DIST)
    s.b(M.SETTER_DONE)
    s.label("free_run")
    s.mov32("r3", M.EDIT)
    s.ldrb("r2", "r3", 0x65)
    s.h(0xF022, 0x0200 | FREE_RUN_BIT)                # bic r2, r2, #0x40
    s.cmp("r6", 0)
    s.h(0xBFC8, 0xF042, 0x0200 | FREE_RUN_BIT)        # it gt ; orrgt r2, r2, #0x40
    s.strb("r2", "r3", 0x65)
    s.b(M.SETTER_DONE)
    s.label("cutoff_scaling")
    s.mov32("r3", M.EDIT)
    s.ldrb("r2", "r3", OFF_LFO_SYNC)
    s.h(0xF022, 0x0200 | CUTOFF_SCALING_BIT)          # bic r2, r2, #8
    s.cmp("r6", 0)
    s.h(0xBFC8, 0xF042, 0x0200 | CUTOFF_SCALING_BIT)  # it gt ; orrgt r2, r2, #8
    s.strb("r2", "r3", OFF_LFO_SYNC)
    s.b(M.SETTER_DONE)
    s.label("spread")
    s.mov32("r3", M.EDIT)
    s.strb("r6", "r3", OFF_SPREAD)
    s.b(M.SETTER_DONE)
    s.label("get_dist")
    s.h(0xF89A, 0x2000 | OFF_DIST)                    # ldrb.w r2, [r10, #2]
    s.b(M.GETTER_DONE)
    s.label("get_spread")
    s.h(0xF89A, 0x2000 | OFF_SPREAD)                  # ldrb.w r2, [r10, #0x63]
    s.b(M.GETTER_DONE)
    s.label("get_free_run")
    s.h(0xF89A, 0x2065, 0xF3C2, 0x1280)               # ldrb.w r2, [r10, #0x65] ; ubfx r2, r2, #6, #1
    s.b(M.GETTER_DONE)
    s.label("get_xcore")
    s.h(0xF89A, 0x2065, 0xF002, 0x020F)               # ldrb.w r2, [r10, #0x65] ; and r2, r2, #0xF
    s.b(M.GETTER_DONE)
    s.label("get_lfo_sync")
    s.h(0xF89A, 0x2000 | OFF_LFO_SYNC, 0xF002, 0x0200 | LFO_SYNC_BITS)   # ldrb.w r2, [r10, #0x27] ; and r2, r2, #7
    s.b(M.GETTER_DONE)
    s.label("get_cutoff_scaling")
    s.h(0xF89A, 0x2000 | OFF_LFO_SYNC, 0xF3C2, 0x02C0)   # ldrb.w r2, [r10, #0x27] ; ubfx r2, r2, #3, #1
    s.b(M.GETTER_DONE)
    s.label("get_tune_mode")
    s.h(0xF89A, 0x2000 | OFF_LFO_SYNC, 0xF3C2, 0x1240)   # ldrb.w r2, [r10, #0x27] ; ubfx r2, r2, #5, #1
    s.b(M.GETTER_DONE)
    stub = s.assemble()
    fr_case = u32(img, M.SETTER_TABLE + 4 * (ID_FREE_RUN - 3)) & ~1
    expect(img, fr_case, "012ea8bf0126254b9e70", "master Free Run case")   # cmp r6,#1 ; ... ; strb r6,[r3,#2]
    put(img, stub_at, stub)
    struct.pack_into("<I", img, entry - BASE, stub_at | 1)
    struct.pack_into("<I", img, M.SETTER_TABLE + 4 * (ID_FREE_RUN - 3) - BASE, s.labels["free_run"] | 1)
    cs_case = u32(img, M.SETTER_TABLE + 4 * (ID_CUTOFF_SCALING - 3)) & ~1
    expect(img, cs_case, "012ea8bf01260e4b83f86360", "master Cutoff Scaling case")   # ... ; strb.w r6,[r3,#0x63]
    struct.pack_into("<I", img, M.SETTER_TABLE + 4 * (ID_CUTOFF_SCALING - 3) - BASE, s.labels["cutoff_scaling"] | 1)
    entry = M.SETTER_TABLE + 4 * (ID_SPREAD - 3)
    check(u32(img, entry) == M.SETTER_DONE | 1, "master setter: ID 0xC2 unused")
    struct.pack_into("<I", img, entry - BASE, s.labels["spread"] | 1)
    check(img[M.SEQ_LANE_IDS + ID_SPREAD - BASE] == 0, "master: ID 0xC2 not recorded by the sequencer's lanes")
    for pid, off, label in ((ID_DIST, None, "get_dist"), (ID_SPREAD, None, "get_spread"),
                            (ID_TUNE_MODE, None, "get_tune_mode"),
                            (ID_FREE_RUN, OFF_DIST, "get_free_run"),
                            (ID_XCORE, 0x65, "get_xcore"), (ID_LFO_SYNC, OFF_LFO_SYNC, "get_lfo_sync"),
                            (ID_CUTOFF_SCALING, OFF_SPREAD, "get_cutoff_scaling")):
        g = M.GETTER_TABLE + 4 * (pid - 3)
        case = u32(img, g) & ~1
        if off is None:
            check(case == M.GETTER_NONE, f"master getter: ID {pid:#x} unused")
        else:
            expect(img, case, bytes([0x9A, 0xF8, off, 0x20]).hex(), f"master getter case {pid:#x}")
        struct.pack_into("<I", img, g - BASE, s.labels[label] | 1)
    syms["stub_dist"] = stub_at
    at = stub_at + len(stub)
    check(at <= M.FREE_END, "master free flash (Distortion)")
    check(img[M.OFFSET_TO_ID + OFF_DIST - BASE] == ID_FREE_RUN, "master offset -> ID table: +0x02")
    img[M.OFFSET_TO_ID + OFF_DIST - BASE] = ID_DIST
    # 5c. Cutoff Scaling (ID 0xC5) sets bit 3 of +0x27, which patch loads apply with the LFO Syncs (ID 0x34), and
    # +0x63 is Spread (ID 0xC2). Mutate leaves both bytes alone already
    check(img[M.OFFSET_TO_ID + OFF_SPREAD - BASE] == ID_CUTOFF_SCALING, "master offset -> ID table: +0x63")
    img[M.OFFSET_TO_ID + OFF_SPREAD - BASE] = ID_SPREAD
    check(img[M.MUTATE_MODES + OFF_LFO_SYNC - BASE] == 0 and img[M.MUTATE_MODES + OFF_SPREAD - BASE] == 0,
          "master mutate modes of +0x27, +0x63")
    check(img[M.MUTATE_MODES + 0x65 - BASE] == 2, "master mutate mode of +0x65")
    img[M.MUTATE_MODES + 0x65 - BASE] = 0

    # 6. multi
    if multi:
        syms.update(patch_master_multi(img, (at + 0xFF) & ~0xFF, hooked, asyms["am_convert"]))
        at = syms["multi_end"]

    # 7. Distortion, Spread and Param B as mod destinations 59-62: the master accepts and keeps them (its own mod
    # engine only computes the FX destinations, flag bit 0)
    end = BASE + len(master)
    at = (at + 15) & ~15
    at = extend_table(img, at, M.MOD_PAIRS, 12 * 4 * N_DESTS, struct.pack("<12I", *[1] * 12) * EXTRA_DESTS, 1, end,
                      "master mod pairs")
    at = extend_table(img, at, M.MOD_FLAGS, 4 * N_DESTS, struct.pack("<I", 2) * EXTRA_DESTS, 1, end, "master mod flags")
    at = extend_table(img, at, M.MOD_DEST_IDS, N_DESTS, [0x7F] * EXTRA_DESTS, 2, end, "master mod dest -> ID")
    for t in M.MOD_PASSES:
        check(img[t + DEST_DIST - BASE] == 0, f"master mod table {t:#x}[59]")
        at = extend_table(img, at, t, N_DESTS + 1, [0] * (EXTRA_DESTS - 1), 1, end, f"master mod table {t:#x}")
    for a, old, new in M.MOD_LIMITS:
        bump(img, a, old, new, f"master mod destination limit at {a:#x}")
    route59 = M.MOD_ROUTE + 2 * DEST_DIST
    route60 = M.MOD_ROUTE + 2 * DEST_SPREAD
    refs = literal_refs(img, route59, end)
    check(refs == list(M.MOD_ROUTE59_LITERALS), f"master literals to {route59:#x}")
    for r in refs:
        struct.pack_into("<I", img, r - BASE, M.MOD_RAM)
    var, count = M.MOD_ROUTE60_VAR
    check(var == route60, "master route[60]")
    refs = literal_refs(img, var, end)
    check(len(refs) == count, f"master literals to {var:#x}")
    for r in refs:
        struct.pack_into("<I", img, r - BASE, M.MOD_RAM + 4)
    var, count, size = M.MOD_ROUTE62_VAR
    check(var == M.MOD_ROUTE + 2 * DEST_PARAM_B[1] and M.MOD_STATUS_WALK == var - 1, "master route[62]")
    check(8 + size <= 0x10, "master RAM (mod destinations 59-62)")
    refs = literal_refs(img, var, end)
    check(len(refs) == count, f"master literals to {var:#x}")
    for r in refs:
        struct.pack_into("<I", img, r - BASE, M.MOD_RAM + 8)
    refs = literal_refs(img, M.MOD_STATUS_WALK, end)
    check(len(refs) == 1, f"master literals to {M.MOD_STATUS_WALK:#x}")
    struct.pack_into("<I", img, refs[0] - BASE, M.MOD_RAM + 8 - 1)
    boot, main = at, u32(img, M.MAIN_LITERAL)             # main, or the multi's boot stub
    s = Asm(boot)
    s.mov32("r0", M.MOD_RAM)
    s.movw("r1", 0x7FFF)
    s.h(0x8001)                                           # strh r1, [r0]
    s.mov32("r2", route60)                                # the .data values are there at boot
    for i in range(0, 4 + size, 4):
        s.ldr("r1", "r2", i)
        s.str("r1", "r0", 4 + i)
    s.movs("r1", 0x7F)
    s.h(0x8011, 0x8051, 0x8091)                           # strh r1, [r2] ; [r2, #2] ; [r2, #4]: route[60-62]
    s.mov32("r0", route59)
    s.h(0x8001)
    s.b(main & ~1)
    stub = s.assemble()
    put(img, boot, stub)
    struct.pack_into("<I", img, M.MAIN_LITERAL - BASE, boot | 1)
    at = boot + len(stub)
    check(at <= M.FREE_END, "master free flash (mod destinations 59-62)")
    syms.update(mod_dest_boot=boot)

    img.extend(b"\xff" * ((-len(img)) % PAGE))
    return bytes(img), syms


def patch_master_multi(img, at, hooked, convert):
    """The multi glue (tools/glue/multi_master.c) and its hooks, from `at` in free flash. Functions
    already in `hooked` are chained (the multi hook calls the earlier one)."""
    M = CarbonMaster
    syms = {}

    # trampolines, the patch-ID bitmap and the boot stub come first, then the glue
    tramps = {name: (func, first, at + 8 * i) for i, (name, (func, first, _)) in enumerate(M.HOOKS.items())}
    at += 8 * len(M.HOOKS)
    ids = ({v for v in get(img, M.OFFSET_TO_ID, 0x68) if v} | set(M.MOD_IDS) | set(ID_TYPE_HI)
           | {ID_FREE_RUN, ID_CUTOFF_SCALING})     # these live in bits of other IDs' bytes
    check(not ids & {*range(MULTI_IDS[0], MULTI_IDS[1] + 1), MULTI_ARP_ID}, "multi IDs collide with patch IDs")
    check(get(img, M.OFFSET_TO_ID + 0x2C, 1) == b"\x3a", "Arp Status at patch byte 0x2C (OFF_ARP_STATUS)")
    bitmap = bytearray(32)
    for v in ids:
        bitmap[v >> 3] |= 1 << (v & 7)
    patch_ids = at
    put(img, at, bytes(bitmap))
    at += 32
    boot = at
    at += 16

    glue = load_glue("multi_master")
    externs = dict(M.EXTERNS, ma_patch_ids=patch_ids, ma_convert=convert | 1)
    externs.update({M.HOOKS[name][2]: hooked.get(func, addr | 1) for name, (func, _, addr) in tramps.items()})
    text, gsyms = thumb.link_object(glue, at, M.MULTI_RAM, externs)
    check(M.MULTI_RAM + glue["sections"][".bss"][2] <= 0x20455000, "multi RAM")
    put(img, at, text)
    at += len(text)
    check(at <= M.FREE_END, "master free flash (multi)")

    for name, (func, first, tramp_at) in tramps.items():
        hook(img, func, first, gsyms[name], tramp_at, hooked)
    for literal, old, new in M.LITERALS:
        repoint(img, literal, old, gsyms[new] | 1, f"master literal {literal:#x}")

    expect(img, M.DEFAULT_NAME, b"User Seq \0".hex(), "master default sequence name")
    put(img, M.DEFAULT_NAME, b"Multi \0\0\0\0")

    # reset: multi_init, then main
    s = Asm(boot)
    s.bl(gsyms["multi_init"])
    s.b(M.MAIN & ~1)
    put(img, boot, s.assemble())
    repoint(img, M.MAIN_LITERAL, M.MAIN, boot | 1, "master reset handler main literal")

    syms.update(multi_glue=gsyms, multi_patch_ids=patch_ids, multi_boot=boot, multi_end=at)
    return syms


# ------------------------------------------------------------------------------------------- panel

class CobaltPanel:
    CORE_NAMES = 0x446E08                  # 40 x 17 bytes: algorithm names
    PARAM_NAMES = 0x44447C                 # 40 x (13 + 13) bytes: Param A name, Param B name
    FILTER_NAMES = 0x4461BC                # "Reso LP\0Balanced LP\0..." (types 0-3)
    # filter graph renderers for types 0-1, 2 and 3, back to back with their literal pools. Each
    # computes the curve from the patch into the graph buffer, as Carbon's renderers do.
    CURVES = (0x419A68, 0x41A310)
    CURVE_FNS = (0x419A69, 0x419A69, 0x419CB9, 0x41A061)       # per Cobalt type
    CURVE_LITERALS = {                     # value -> (Carbon value, count)
        0x2000D318: (0x2000D528, 3),       # patch
        0x445A58: (0x4467C4, 3),           # cutoff -> Hz table (identical)
        0x445A5C: (0x4467C8, 1),
        0x20007547: (0x2000773F, 3),       # graph buffer
        0x4391A5: (0x439ECD, 3),           # libm / libgcc helpers (identical code)
        0x43924D: (0x439F75, 3),
        0x43983D: (0x43A565, 3),
    }
    SAME_CODE = ((0x445A58, 0x4467C4, 0x204), (0x4391A4, 0x439ECC, 0xA8), (0x43924C, 0x439F74, 0xA8),
                 (0x43983C, 0x43A564, 0xA8))


class ArgonPanel:
    PREVIEWS = 0x44AAA8                    # 36 banks x 5 waves x 128 points (0-62, 31 = zero): the wave display
    NAME_BLOCK = (0x449ED8, 0x44A036 - 0x449ED8)   # bank name strings, then PWM and the three noises
    # the wave display's WavMod: wavmod(float *pts, int len, int mode) on the 128 points of each wave
    WAVMOD = 0x418AA0
    WAVMOD_CODE = (0x4176E8, 0x418D8C)     # it and the 23 mode functions it reaches through its literals
    WAVMOD_TABLES = ((0x446518, 0x447518), (0x451600, 0x452600))   # 1024 floats each: half sine, sine
    WAVMOD_RAM = (0x2000B92C, 0x2000BB2C)  # scratch copy of the points (len <= 128)
    WAVMOD_LITERALS = 51                   # literal words pointing into the above, at the helpers or tan
    # libgcc soft-double helpers the code calls through literals (f2d 0x43C124, dmul 0x43C1CC, ddiv 0x43C420,
    # d2f 0x43C7BC), in a span the Carbon master has byte for byte at DOUBLE_HELPERS
    DOUBLE_SPAN = (0x43BE64, 0x43C85A)
    DOUBLE_HELPERS = (0x43C125, 0x43C1CD, 0x43C421, 0x43C7BD)
    TAN = 0x4391A5                         # newlib tan (Simplify only): replaced by the glue's am_tan
    # filter graph renderers (switch in 0x41FC??: types 0/2/7, 1/3, 4, 5, 6), back to back with their pools.
    # Each computes the curve from the patch into the graph buffer, as Carbon's do.
    CURVES = (0x41AB28, 0x41B9DC)
    CURVE_FNS = (0x41AB29, 0x41AEE9, 0x41AB29, 0x41AEE9, 0x41B121, 0x41B509, 0x41B769, 0x41AB29)   # per Argon type
    CURVE_LITERALS = {                     # value -> (Carbon value, count)
        0x2000E3A8: (0x2000D528, 5),       # patch
        0x449704: (0x4467C4, 5),           # cutoff -> Hz table (identical)
        0x200076E3: (0x2000773F, 5),       # graph buffer
        0x43C125: (0x439ECD, 5),           # libgcc helpers (identical code)
        0x43C1CD: (0x439F75, 5),
        0x43C7BD: (0x43A565, 5),
    }
    SAME_CODE = ((0x449704, 0x4467C4, 0x204), (0x43C124, 0x439ECC, 0xA8), (0x43C1CC, 0x439F74, 0xA8),
                 (0x43C7BC, 0x43A564, 0xA8))
    CURVE_SK_TEST = 0x41AB52               # cmp r0,#7 (Sallen-Key halves Morph): the type is 45 on Iron


class CarbonPanel:
    END = 0x44CD80
    NEW_AT = 0x44CE00                      # appended tables and stubs
    DATA_LMA, DATA_VMA = 0x448BBC, 0x20000000
    RECORDS = 0x20000678                   # parameter records (.data), 32 bytes each
    N_RECORDS = 265
    RECORD_LITERALS = 31                   # literal words holding RECORDS
    RECORD_204_MIN = 0x20001FFC            # the one literal pointing inside the table (record 204 + 4)
    RECORD_COUNTS = (0x41B134, 0x42020E)   # movw rX, #0x109
    NEW_RECORDS = 0x2001DC00               # top of the newlib heap
    SBRK_LIMIT = 0x415430                  # literal 0x2001FFFC used by _sbrk (0x41540C)
    MAIN_LITERAL = 0x4152A4                # reset handler: ldr r3,=main ; blx r3
    MAIN = 0x437EAD
    MENUS = {1: 0x44BA8C, 2: 0x44BAC8}     # Osc1 / Osc2 menus (.data image): halfword record indices
    MENU_SLOT = 60
    CORE_RECORDS = (9, 10)
    CORE_NAMES = 0x4478FC                  # 56 x 17 bytes
    CORE_NAME_CLAMP = 0x41BD6E             # cmp r1,#0x37 ; it ge ; movge r3,#0x37
    CORE_NAME_LITERAL = 0x41BF4C
    CONTOUR_NAMES = 0x445254               # 56 x 13 bytes: what Contour is called for each Core
    CONTOUR_NAME_LITERALS = (0x41E12C, 0x422554)
    CORE_SETTER_CLAMPS = (0x427702, 0x42771A)   # cmp r6,#0x37 ; ldrb.w ; it ge ; movge r6,#0x37
    CORE_KNOB_MAX = (0x4362CA, 0x4363C4)   # Shift+Contour knob cases (IDs 0x3E / 0x3F): movs r0,#0x7f
    SETTER = 0x426D2C                      # setter(id, value, flag)
    MIDI_OUT = 0x42542C                    # midi_out(ch, id, value, flags)
    FORMAT = 0x41BB4C                      # value text (record, value, out)
    SEND = (0x425EE4, 0x425F44)            # send(id, value) to the master; its first ldr's literal
    TITLE_NAME = 0x421604                  # add.w r1,sb,r1,lsl #5 ; adds r1,#9 ; ldr r0,=title ; blx r5 (strcpy)
    TITLE_NAME_RESUME = 0x421608           # (r1 = record index, sb = record table)
    TITLE_NAME_COPY = 0x42160A
    PATCH = 0x2000D528
    # every switch on parameter ID (`cmp rN,#0xC3` before the dispatch); IDs 0xB4/0xB7 fall to the
    # default case in all of them and get a copy of ID 0x12's case (XMod, +0x08) with the offset changed
    ID_SWITCHES = (0x41D624, 0x41E16C, 0x41F258, 0x41F492, 0x41FDE4, 0x420BC8, 0x421840, 0x421C68,
                   0x422582, 0x42272A, 0x4233B0, 0x426D3E, 0x4277EE, 0x427E82, 0x42AE7A, 0x42B19C,
                   0x42D63A, 0x42D854, 0x42DB0A, 0x42DE2E)
    TEMPLATE_ID, TEMPLATE_OFFSET = 0x12, 0x08
    SETTER_SWITCH = 0x426D3E               # the setter's ID switch: its 0xC3 / 0xC6 cases store (ap_setter fixes them up)
    OFFSET_TO_ID = 0x4455EC                # patch receive 0x428D34: setter(id of byte, value, 1)
    FILTER_MENU = 0x44BB40                 # Filter menu (.data image): Cutoff, Reso, Warp, Type, Cutoff Scaling
    WARP_RECORD, FILTER_GROUP = 13, 4
    OSC_MENU = 0x44BB04                    # Osc menu (.data image): XCore, XMod, Drift, Free Run
    XMOD_RECORD, OSC_GROUP = 4, 3
    SPREAD_RAM = 0x2001FFF0                # Spread: +0x63 of this panel's copy is Cutoff Scaling (old heap top, free)
    TUNE_MODE_RAM = 0x2001FFF1             # Osc2 Tune Mode: this panel's +0x27 keeps only the Syncs
    # 0x426370(record, bank, slot, flags) sends a patch dump; a null record (only the editor's state request,
    # 0x4304AE) copies this panel's patch & 0x7F to sp + 4, then add r4,sp,#4 ; b DUMP_SEND here
    DUMP_NULL_DONE = 0x426452
    DUMP_SEND = 0x426382
    FREE_RUN_KNOB = 0x435FF6               # knob handler, Patch+XMod: ldrb.w r9,[r2,#2] (Free Run), then ID 0xC3
    XCORE_KNOB = 0x436972                  # knob handler, XCore: ldrb.w r9,[r3,#0x65]
    # knob handler 0x435DE0: one case per knob loads r9 = value, r0 = max, r10 = ID, then goes to KNOB_SET
    UI = 0x2000CDB4                        # UI state: +0 -> shift button's held flag, +0xD Patch held
    UI_PATCH_HELD = 0x0D
    PATCH_USED = 0x200074D2                # set by Patch+knob cases; Patch's release then does nothing else
    CONTOUR_KNOBS = (0x4362A4, 0x43639E)   # Contour1/Contour2 cases: ldr r3,=UI ; ldr r3,[r3] ; ldrb r3,[r3] ;
                                           # cmp r3,#0 ; beq.w Contour (else the shift layer: Core)
    CONTOUR_IDS = (0x10, 0x11)
    # mod destinations: 0-57, 58 = "-"; per-destination tables have 59 entries
    MOD_PAIRS = 0x444698                   # allowed (source, destination): word [src + 12 * dst]
    MOD_ORDER = 0x446A08                   # encoder: position -> destination (58 "-" first, then Filter ...)
    MOD_POSITION = 0x446490                # destination -> position
    MOD_ORDER_AT = 4                       # Distortion's position: after Filter Cutoff, Reso, Warp
    MOD_ORDER_AFTER = 2                    # Spread's: after Osc XMod, the last oscillator destination
    MOD_ORDER_PARAM_B = (0, 1)             # Param B's: after Osc1 Contour, Osc2 Contour
    MOD_DEST_OF_ID = 0x444364              # word per parameter ID: its destination (knob mod assign)
    MOD_DEST_NAME = 0x41B420               # (destination, out): push {r4,r5} ; mov r3,r1 ; cmp r0,#0x7f
    MOD_LIMITS = (
        (0x4161CC, "3a29", "3e29"),        # allowed(source, destination) 0x4161C8: cmp r1,#0x3a
        (0x42663C, "3a29", "3e29"),        # destination setter: cmp r1,#0x3a (else only 0x7F)
        (0x435ECE, "3a2e", "3e2e"),        # knob handler, mod assign: cmp r6,#0x3a
        (0x42D54E, "3a28a8bf3a20", "3e28a8bf3e20"),   # encoder: cmp r0,#0x3a ; it ge ; movge r0,#0x3a
    )
    WARP_KNOB = 0x43627C                   # Warp case (knob 18): ldr r3,=patch ; movs r0,#0x7f ;
                                           # ldrb.w r9,[r3,#0x17] ; mov.w r10,#0x21 ; b KNOB_SET (no other layer)
    LEVEL1_KNOB = 0x436004                 # Level1 case (knob 14): ldr r3,=UI ; ldr r3,[r3] ; ldrb r3,[r3] ;
                                           # cmp r3,#0 ; beq.w Level1 (else the shift layer: Glide)
    KNOB_SET = 0x435EA4
    # wave screen: records of display type 4 (Contour, Core) draw the 128-point wave the master sends.
    # Record change 0x41F1FC (r4 = new record, [r5] = current one): stock wave records are 2, 3, 4, 9, 10,
    # 12 (mask 0x587 on record - 2). Leaving them for another record sends B0 C0 00 (stop); entering 2 / 9
    # sends B0 C0 01 (osc 1's wave), 3 / 10 / 4 / 12 B0 C0 02.
    WAVE_LEAVE = 0x41F6F6                  # subs r3,#2 ; uxth r3,r3 (r3 = current record), then the mask
    WAVE_STOP = 0x41F71E                   # send B0 C0 00
    WAVE_KEEP = 0x41F440                   # both wave records: go on to the new record's cases
    WAVE_NONE = 0x41F436                   # the current record is no wave record
    WAVE_ENTER = 0x41F468                  # bic r3,r4,#8 ; cmp r3,#4 ; beq.w WAVE_OSC2
    WAVE_OSC2 = 0x41F686                   # unless current: send B0 C0 02
    WAVE_OSC1 = 0x41FDA6                   # send B0 C0 01
    WAVE_ENTERED = 0x41F472
    # wave screen draw 0x41D5EC (r2 = record, r3 = patch, r0 = 0): osc 2 for 3 / 10 here, 4 / 12 below
    WAVE_DRAW_OSC = 0x41D60E               # bic r1,r2,#8 ; cmp r1,#4 ; beq.w WAVE_DRAW_OSC2
    WAVE_DRAW_OSC2 = 0x41D7B6              # [sp+0xc] = type +0x32, [sp+8] = 1
    WAVE_DRAW_OSC1 = 0x41D618              # str r0,[sp,#8]
    WAVE_TITLE = 0x41D8B6                  # subs r3,r1,#2 ; cmp r3,#1 ; bls.w (r1 = record): the title of
    WAVE_TITLE_NEXT = 0x41D8BE             # Contour is "%d - <Contour name>", of Core "%d - Core", others
    WAVE_TITLE_DONE = 0x41D8D8             # the record name; the text goes to sp+0x24, r7 points at it
    TITLE_FORMAT = 0x44675C                # "%d - %s"
    SPRINTF = 0x43AE31
    # XCore (record 12, ID 0xC6, patch +0x65): value text 0x41BB4C's case 12 strcpy's from 17-byte names
    XCORE_RECORD = 12
    XCORE_NAMES = 0x447CB4                 # 6 x 17 bytes: RM ... Contour Single
    XCORE_NAME_CLAMP = 0x41BCE8            # cmp r1,#5 ; it ge ; movge r3,#5
    XCORE_NAME_LITERAL = 0x41BF3C
    XCORE_SETTER_CLAMP = 0x4274D8          # cmp r6,#5 ; ldrb.w r1,[r3,#0x65] ; it ge ; movge r6,#5
    # filter Type (record 16, ID 0x2A, patch +0x33)
    TYPE_RECORD = 16
    TYPE_NAMES = 0x41BD00                  # value-to-text: cmp r1,#0x21 ; bhi.w TYPE_NAMES_DEFAULT ; tbh
    TYPE_NAMES_DEFAULT = 0x41C730          # (r1 = value, r4 = out, frame push {r4-r6,lr})
    STRCPY = 0x43AED9
    TYPE_SETTER_CLAMP = 0x4276C2           # cmp r1,#0x21 ; it ge ; movge r6,#0x21
    TYPE_KNOB = 0x4363F6                   # Patch+Cutoff case: mov.w sl,#0x2a ; ... ; movs r0,#0x21 (max)
    TYPE_KNOB_MAX = 0x436404
    GRAPH = 0x4242B4                       # filter graph: cmp r3,#0x21 ; bhi GRAPH_DEFAULT ; tbh (r3 = type)
    GRAPH_DEFAULT = 0x42430C               # cache the inputs and draw the buffer as it is
    GRAPH_DONE = 0x4244BC                  # after a renderer call: ldrb.w r2,[sl,#0x18] ; ldrb.w r3,[sl,#0x33] ; b
    # MIDI out (USB and DIN) of IDs >= 0x80: 0x424A68(msg {status, id, value}, out[12]) fills a
    # CC 99/98/6/38 sequence and returns 1, or returns 0 for IDs without an NRPN. It starts
    # push {r4,r5} ; ldrb r3,[r0,#1], and all its cases end at NRPN_OUT_FILL with r4 = MSB, r2 = LSB,
    # r3 = data MSB.
    NRPN_OUT = 0x424A68
    NRPN_OUT_FILL = 0x424B0C
    # MIDI in: 0x4248F8(nrpn[12] as above, out {_, id, value}) returns 1 with the ID, or 0. It starts
    # ldrb r3,[r0,#2] ; subs r3,#0x20 (switch on the MSB).
    NRPN_IN = 0x4248F8
    # one byte per ID: 1 = also forward it, while [0x200074EA] is set, from the knobs and encoder
    # (0x42542C), the queue to the master (0x425654) and values coming back from the master (0x428FF4),
    # through 0x424F68 with status B8. [0x200074EA] is normally 0; the MIDI-in handler also forwards
    # messages for channels above 8 there, so this is probably the polychain partner, not an editor.
    # Editors (MODALapp) get parameters from 0x42542C's flag-1 output whatever this table says.
    FORWARD_IDS = 0x44568C

    # multi (tools/glue/multi_panel.c)
    MULTI_RAM = 0x2001FF00                 # glue .bss: above the record copy, below the old _sbrk limit
    SEQ_GROUP = 0x1B                       # record group of the sequencer records: title "Seq"
    GROUP_TITLES = 0x447FDC                # 25 bytes per group
    SEQ_MENU = 0x44C0E0                    # menu 28 (.data image): Play, Record, Mode, Length, ...
    SEQ_MENU_ENTRY = 0x447DCA              # menu 28's entry in the 6-byte menu table at 0x447D1C:
                                           # display type, record shown on arriving at the menu, flag
    PATCH_FILE_MENU = 0x44BA14             # Load/Save/Init/Randomise Patch, Linked Sequence
    LINKED_SEQ_RECORD = 159
    LOAD_SEQ_RECORD = 166                  # ID 0xAB, 0-99
    RENAMES = {166: ("Load Seq", "Load Multi"), 247: ("Save Seq", "Save Multi"), 248: ("Init Seq", "Init Multi")}
    MESSAGES = {                           # literal: (stock string, new text)
        0x431100: (0x4441F0, "Multi %03d\n'%s'\nloaded"),
        0x4311E8: (0x4441BC, "Multi %03d\n'%s'\nsaved"),
        0x430DA0: (0x4441D8, "Multi %d\nsave error!"),
        0x4310BC: (0x444230, "Multi\nInitialised"),
    }
    DEFAULT_NAMES = {0x4484A8: ("User Seq ", "Multi "), 0x4484B4: ("Init Seq ", "Init Multi ")}   # 12-byte slots
    HOOKS = {                              # glue function: (stock function, its first 4 bytes, trampoline)
        "mp_encoder": (0x42CDD0, "2de9f04f", "mp_orig_encoder"),     # push.w {r4-r11,lr}
        "mp_format": (0x41BB4C, "70b50b46", "mp_orig_format"),       # push {r4-r6,lr} ; mov r3,r1
        "mp_setter": (0x426D2C, "2de9f043", "mp_orig_setter"),       # push.w {r4-r9,lr}
        "mp_led": (0x4163E4, "f8b50d46", "mp_orig_led"),             # push {r3-r7,lr} ; mov r5,r1
    }
    EXTERNS = {"mp_send": 0x425EE5, "mp_redraw": 0x41EBE1, "mp_cur_record": 0x20000674,
               "mp_patch_names": 0x20007910, "mp_note_names": 0x44846C, "mp_midi_out": 0x42542D,
               "mp_dump_stock": 0x4211C9, "mp_midi_ch": 0x20006C18, "mp_seq_pending": 0x20005EBF}
    # patch receive 0x428D34: a patch whose Linked Sequence (+0x5F) is 0-99 sets the sequence load pending
    # flag (ldrb.w r3,[r7,#0x5f] ; cmp r3,#0x63 ; bhi), as the stock master then loads and sends that
    # sequence. The multi master doesn't, so the tool branches past it; otherwise Load Multi stays blocked.
    LINKED_SEQ_PENDING = 0x428D84
    LINKED_SEQ_DONE = 0x428D98
    # the answer to the editor's state request (`64 01 03`, 0x4304AE) ends with ldr r3,=0x4211C9 ; blx r3
    # (literal 0x430700, used only there); the tool points the literal at mp_dump, which then sends the
    # multi values
    DUMP_LAST_CALL = 0x430700
    # button press handler 0x432B78, case 21 (Play): without Shift or button 20 held it reaches the
    # sequencer start/stop here (ldr r3,=seq state ; ldrb r3,[r3] ; cmp r3,#0 ; beq.w); the tool
    # replaces it with bl mp_play ; b PRESS_DONE
    PLAY_PRESS = 0x432C08
    PRESS_DONE = 0x432C34
    # the same case with Shift held: on panels where 0x20000208 is 2 (no Record button: 8M) it toggles
    # seq Record (ID 0x48) here, after that test (ldr r7,=seq Record ; ldr r3,=setter); the tool
    # replaces it with bl mp_record ; b PRESS_DONE. Elsewhere Shift+Play still does nothing.
    SHIFT_PLAY_PRESS = 0x4331D6
    # case 22 (Record; it does nothing where 0x20000208 is 2): with no Shift, Patch or button 20 held it
    # toggles seq Record here (ldr r7,=seq Record ; ldr r3,=setter); the tool puts bl mp_record ;
    # b PRESS_DONE there
    RECORD_PRESS = 0x432F6A
    # button release handler 0x433674, case 21 (Play): with Shift held (and the stock guards passed)
    # it toggles seq lane 2's Status here (ldr r3,=0x2000016C ; ldrb r2,[r3,#1]); the tool branches
    # to RELEASE_DONE instead
    SHIFT_PLAY_RELEASE = 0x4336EE
    RELEASE_DONE = 0x43373E


def id_switch(img, cmp_addr):
    """Decode `cmp rN,#0xC3 ; bhi.w default ; (tbh [pc,rN,lsl #1] | adr rT,#4 ; ldr.w pc,[rT,rN,lsl #2])`.
    Returns (rN, default, dispatch address, kind, table address)."""
    h, = struct.unpack_from("<H", img, cmp_addr - BASE)
    check(h & 0xF8FF == 0x28C3, f"ID switch cmp at {cmp_addr:#x}")
    rn = h >> 8 & 7
    h1, h2 = struct.unpack_from("<HH", img, cmp_addr + 2 - BASE)
    default = thumb.decode_branch(h1, h2, cmp_addr + 2)
    check(default is not None and h1 >> 6 & 0xF == thumb.CONDS["hi"], f"ID switch bhi at {cmp_addr:#x}")
    disp = cmp_addr + 6
    d1, d2 = struct.unpack_from("<HH", img, disp - BASE)
    if d1 == 0xE8DF and d2 & 0xFFF0 == 0xF010 and d2 & 0xF == rn:
        return rn, default, disp, "tbh", disp + 4
    rt = d1 >> 8 & 7
    d3, = struct.unpack_from("<H", img, disp + 4 - BASE)
    check(d1 & 0xF8FF == 0xA001 and d2 == 0xF850 | rt and d3 == 0xF020 | rn,   # adr rT,#4 ; ldr.w pc,[rT,rN,lsl #2]
          f"ID switch dispatch at {disp:#x}")
    return rn, default, disp, "ldr", ((disp + 4) & ~3) + 4


def id_case(img, kind, table, pid):
    if kind == "tbh":
        return table + 2 * struct.unpack_from("<H", img, table - BASE + 2 * (pid - 3))[0]
    return u32(img, table + 4 * (pid - 3)) & ~1


def clone_case(img, src, s, offset, src_offset=CarbonPanel.TEMPLATE_OFFSET, post=None, ram=None):
    """Copy the case at src into Asm s, changing its patch offset `src_offset` (default: the template's
    0x08) to `offset`, up to and including its first unconditional branch. With `post`, the case must
    load that byte, and post(s, rt) adds instructions after the load. With `ram`, the byte is at that
    address instead of in the patch; a load goes through its own target register, and a store puts the
    patch's address back, so the case leaves the registers as the original does. Only the instruction
    forms the panel's cases use are accepted; anything else stops the build."""
    def access(load, rt, rn):
        if ram is None:
            (s.ldrb if load else s.strb)(rt, rn, offset)
        elif load:
            s.mov32(rt, ram)
            s.ldrb(rt, rt)
        else:
            s.mov32(rn, ram)
            s.strb(rt, rn)
            s.mov32(rn, CarbonPanel.PATCH)
    a, changed = src, 0
    while True:
        h1, = struct.unpack_from("<H", img, a - BASE)
        h2 = struct.unpack_from("<H", img, a + 2 - BASE)[0]
        if h1 >> 11 == 0b01001:                                       # ldr rX,[pc,#imm]
            s.mov32(h1 >> 8 & 7, u32(img, ((a + 4) & ~3) + (h1 & 0xFF) * 4))
            a += 2
        elif h1 & 0xF800 == 0x7800 and h1 >> 6 & 0x1F == src_offset:   # ldrb rt,[rn,#off]
            access(True, h1 & 7, h1 >> 3 & 7)
            if post:
                post(s, h1 & 7)
            a += 2
            changed += 1
        elif h1 & 0xF800 == 0x7000 and h1 >> 6 & 0x1F == src_offset:   # strb rt,[rn,#off]
            check(post is None, f"store in case at {src:#x}")
            access(False, h1 & 7, h1 >> 3 & 7)
            a += 2
            changed += 1
        elif h1 & 0xFFF0 in (0xF890, 0xF880) and h2 & 0xFFF == src_offset:   # ldrb.w/strb.w
            load = h1 & 0xFFF0 == 0xF890
            check(post is None or load, f"store in case at {src:#x}")
            access(load, h2 >> 12, h1 & 0xF)
            if post:
                post(s, h2 >> 12)
            a += 4
            changed += 1
        elif h1 & 0xFF00 == 0xB200 or h1 & 0xFF00 == 0x4600:          # sxth/sxtb/uxth/uxtb, mov
            s.h(h1)
            a += 2
        elif h1 == 0xFA1F and h2 & 0xF0F0 == 0xF080:                  # uxth.w rd, rm
            s.h(h1, h2)
            a += 4
        elif h1 >> 11 == 0b11100:                                     # b (16-bit)
            off = (h1 & 0x7FF) << 1
            s.b(a + 4 + (off - 0x1000 if off & 0x800 else off))
            break
        else:
            t = thumb.decode_branch(h1, h2, a)
            if (t is None or not h2 & 0x1000) and changed == 1 and post:
                s.b(a)                                                # the case falls through into the join
                break
            check(t is not None and h2 & 0x1000, f"unsupported instruction {h1:04x} in case at {src:#x}")
            s.b(t)
            break
    check(changed == 1, f"template case at {src:#x}")


def patch_panel(panel, cobalt_panel, argon_panel, multi=True):
    P = CarbonPanel
    img = bytearray(panel)
    check(len(img) == P.END - BASE, "Carbon panel size")
    syms = {}
    hooked = {}
    lma = lambda vma: P.DATA_LMA + vma - P.DATA_VMA
    at = P.NEW_AT

    def emit(data, align=4):
        nonlocal at
        at = (at + align - 1) & ~(align - 1)
        addr = at
        put(img, addr, data)
        at += len(data)
        return addr

    # 1. parameter records: copy to the top of the heap at boot, with "Param B" for each oscillator
    recs = bytearray(get(img, lma(P.RECORDS), 32 * P.N_RECORDS))
    for i in P.CORE_RECORDS:
        check(recs[32 * i + 5] == N_CARBON_CORES - 1 and recs[32 * i + 9:32 * i + 14] == b"Core\0", "Core records")
        recs[32 * i + 5] = MAX_TYPE
    t = 32 * P.TYPE_RECORD
    check(recs[t + 2] == 0x2A and recs[t + 5] == N_CARBON_FILTERS - 1 and recs[t + 9:t + 14] == b"Type\0", "Type record")
    recs[t + 5] = MAX_FILTER
    t = 32 * P.XCORE_RECORD
    check(recs[t + 2] == ID_XCORE and recs[t + 5] == 5 and recs[t + 9:t + 15] == b"XCore\0", "XCore record")
    recs[t + 5] = MAX_XCORE
    new_index = {}
    for osc, (pid, off) in enumerate(zip(ID_PARAM_B, OFF_PARAM_B), 1):
        rec = bytes([1, 0, pid, 0, 0, 127, 4, 3, osc]) + b"Param B".ljust(23, b"\0")   # display type 4: wave
        new_index[osc] = len(recs) // 32
        recs += rec
    if multi:
        check(len(recs) // 32 == MULTI_FIRST_RECORD, "multi record index")
        for name, pid, lo, hi in MULTI_RECORDS:
            recs += bytes([1, 0, pid, 0, lo, hi, 3, 0xFF, P.SEQ_GROUP]) + name.encode().ljust(23, b"\0")
        for i, (old, new) in P.RENAMES.items():
            check(recs[32 * i + 9:32 * i + 32].split(b"\0")[0] == old.encode(), f"record {i}")
            recs[32 * i + 9:32 * i + 32] = new.encode().ljust(23, b"\0")
        i = P.LOAD_SEQ_RECORD                                 # slot 99 shares a flash block with the settings
        check(recs[32 * i + 2] == 0xAB and recs[32 * i + 5] == 99, "Load Seq record")
        recs[32 * i + 5] = MULTI_SLOTS - 1
    dist_index = len(recs) // 32                          # Distortion (Filter menu, after Warp)
    recs += bytes([1, 0, ID_DIST, 0, 0, 127, 3, 0xFF, P.FILTER_GROUP]) + b"Distortion".ljust(23, b"\0")
    spread_index = len(recs) // 32                        # Spread (Osc menu, after XMod)
    recs += bytes([1, 0, ID_SPREAD, 0, 0, 127, 3, 0xFF, P.OSC_GROUP]) + b"Spread".ljust(23, b"\0")
    tune_mode_index = len(recs) // 32                     # Osc2 Tune Mode (Osc2 menu, after Fine)
    recs += bytes([1, 0, ID_TUNE_MODE, 0, 0, 1, 3, 0xFF, 2]) + b"Tune Mode".ljust(23, b"\0")
    n_records = len(recs) // 32
    rec_image = emit(bytes(recs))
    check(P.NEW_RECORDS + len(recs) <= P.MULTI_RAM, "record RAM")
    syms["record_image"] = rec_image

    # Argon types: the panel keeps the 8-bit type; the glue converts where it leaves and enters
    names = b"".join(n.encode().ljust(13, b"\0") for n in ARGON_WAVMODS)
    wavmod_names = emit(names)
    b_records = emit(struct.pack("<2H", new_index[1], new_index[2]))
    check(all(len(n) < 8 for n in SPREAD_INTERVALS), "Spread interval name length")
    spread_names = emit(b"".join(n.encode().ljust(8, b"\0") for n in SPREAD_INTERVALS))
    spread_record = emit(struct.pack("<H", spread_index))
    check(all(len(n) < 10 for n in TUNE_MODE_NAMES), "Tune Mode name length")
    tune_mode_names = emit(b"".join(n.encode().ljust(10, b"\0") for n in TUNE_MODE_NAMES))
    tune_mode_record = emit(struct.pack("<H", tune_mode_index))
    send_tramp = emit(bytes(16), 16)
    tramps = {name: emit(bytes(8), 8) for name in ("setter", "midi_out", "format")}
    glue = load_glue("argon_panel")
    externs = {"ap_patch": P.PATCH, "ap_wavmod_names": wavmod_names, "ap_param_b_records": b_records,
               "ap_orig_send": send_tramp | 1, "ap_spread_names": spread_names, "ap_spread_record": spread_record,
               "ap_tune_mode_names": tune_mode_names, "ap_tune_mode_record": tune_mode_record,
               "ap_spread_ram": P.SPREAD_RAM, "ap_tune_mode_ram": P.TUNE_MODE_RAM}
    hooks = {"setter": (P.SETTER, "2de9f043", "ap_setter", "ap_orig_setter"),
             "midi_out": (P.MIDI_OUT, "2de9f043", "ap_midi_out", "ap_orig_midi_out"),
             "format": (P.FORMAT, "70b50b46", "ap_format", "ap_orig_format")}
    externs.update({orig: tramps[k] | 1 for k, (_, _, _, orig) in hooks.items()})
    text_at = (at + 15) & ~15
    text, asyms = thumb.link_object(glue, text_at, 0, externs)
    check(glue["sections"][".bss"][2] == 0, "Argon panel glue has no RAM")
    emit(text, 16)
    for k, (func, first, name, _) in hooks.items():
        hook(img, func, first, asyms[name], tramps[k], hooked)
    # 0x425EE4 starts push {r4-r7,lr} ; ldr r6,[pc,#0x5c]: the trampoline redoes the load
    func, lit = P.SEND
    h1, h2 = struct.unpack_from("<HH", img, func - BASE)
    check(h1 == 0xB5F0 and h2 >> 8 == 0x4E and ((func + 6) & ~3) + (h2 & 0xFF) * 4 == lit, "panel send to master")
    s = Asm(send_tramp)
    s.push(["r4", "r5", "r6", "r7", "lr"])
    s.mov32("r6", u32(img, lit))
    s.b(func + 4)
    put(img, send_tramp, s.assemble())
    put(img, func, thumb.enc_b_w(func, asyms["ap_send"] & ~1))
    hooked[func] = asyms["ap_send"] | 1
    syms.update(argon_glue=asyms, argon_send_tramp=send_tramp)

    # the answer to the editor's state request goes in a saved record's layout (ap_state_record)
    a = P.DUMP_NULL_DONE
    expect(img, a, "01ac95e7", "patch dump: end of the null record's copy")   # add r4,sp,#4 ; b DUMP_SEND
    check(a + 6 - 0xD6 == P.DUMP_SEND, "patch dump: b DUMP_SEND")
    s = Asm((at + 15) & ~15)
    s.h(0xA801)                                           # add r0,sp,#4
    s.bl(asyms["ap_state_record"])
    s.h(0xAC01)                                           # add r4,sp,#4
    s.b(P.DUMP_SEND)
    stub_at = emit(s.assemble(), 16)
    put(img, a, thumb.enc_b_w(a, stub_at))
    syms["state_record"] = stub_at

    # multi glue: trampolines, then the glue (its init runs at boot, below)
    if multi:
        tramps = {name: emit(bytes(8), 8) for name in P.HOOKS}
        glue = load_glue("multi_panel")
        externs = dict(P.EXTERNS)
        externs.update({P.HOOKS[name][2]: hooked.get(P.HOOKS[name][0], addr | 1) for name, addr in tramps.items()})
        text_at = (at + 15) & ~15
        text, gsyms = thumb.link_object(glue, text_at, P.MULTI_RAM, externs)
        check(P.MULTI_RAM + glue["sections"][".bss"][2] <= 0x2001FFF0, "multi RAM")
        emit(text, 16)
        for name, (func, first, _) in P.HOOKS.items():
            hook(img, func, first, gsyms[name], tramps[name], hooked)
        syms["multi_glue"] = gsyms
        check(u32(img, P.DUMP_LAST_CALL) == P.EXTERNS["mp_dump_stock"], "editor dump literal")
        struct.pack_into("<I", img, P.DUMP_LAST_CALL - BASE, gsyms["mp_dump"] | 1)
        for addr, old, func, what in ((P.PLAY_PRESS, "744b1b78002b", "mp_play", "Play press"),
                                      (P.RECORD_PRESS, "594f4d4b", "mp_record", "Record press"),
                                      (P.SHIFT_PLAY_PRESS, "774f6e4b", "mp_record", "Shift+Play press")):
            expect(img, addr, old, what)
            s = Asm(addr)
            s.bl(gsyms[func])
            s.b(P.PRESS_DONE)
            put(img, addr, s.assemble())
        for addr, done, old, what in ((P.SHIFT_PLAY_RELEASE, P.RELEASE_DONE, "814b5a78", "Shift+Play release"),
                                      (P.LINKED_SEQ_PENDING, P.LINKED_SEQ_DONE, "97f85f30", "Linked Sequence")):
            expect(img, addr, old, what)
            s = Asm(addr)
            s.b(done)
            put(img, addr, s.assemble())

    words = [a for a in range(BASE, BASE + len(panel) - 3, 4) if u32(panel, a) == P.RECORDS]
    check(len(words) == P.RECORD_LITERALS, "record table literals")
    for a in words:
        struct.pack_into("<I", img, a - BASE, P.NEW_RECORDS)
    words = [a for a in range(BASE, BASE + len(panel) - 3, 4) if u32(panel, a) == P.RECORD_204_MIN]
    check(len(words) == 1, "record 204 literal")
    struct.pack_into("<I", img, words[0] - BASE, P.NEW_RECORDS + P.RECORD_204_MIN - P.RECORDS)
    for a in P.RECORD_COUNTS:
        h1, h2 = struct.unpack_from("<HH", img, a - BASE)
        imm = (h1 & 0xF) << 12 | (h1 >> 10 & 1) << 11 | (h2 >> 12 & 7) << 8 | h2 & 0xFF
        check(h1 & 0xFBF0 == 0xF240 and imm == P.N_RECORDS, f"record count at {a:#x}")
        rd = h2 >> 8 & 0xF
        s = Asm(a)
        s.movw(rd, n_records)
        put(img, a, s.assemble())
    check(u32(img, P.SBRK_LIMIT) == 0x2001FFFC, "_sbrk limit")
    struct.pack_into("<I", img, P.SBRK_LIMIT - BASE, P.NEW_RECORDS - 4)

    # boot: copy the record image to RAM, then main()
    check(u32(img, P.MAIN_LITERAL) == P.MAIN, "reset handler main literal")
    s = Asm((at + 15) & ~15)
    s.mov32("r0", P.NEW_RECORDS)
    s.mov32("r1", rec_image)
    s.mov32("r2", rec_image + len(recs))
    s.label("copy")
    s.h(0xF851, 0x3B04)                                   # ldr.w r3,[r1],#4
    s.h(0xF840, 0x3B04)                                   # str.w r3,[r0],#4
    s.h(0x4291)                                           # cmp r1, r2
    s.bcond("ne", "copy")
    if multi:
        s.bl(syms["multi_glue"]["mp_init"])
    s.mov32("r0", P.SPREAD_RAM)
    s.movs("r1", 0)
    s.strb("r1", "r0")
    s.strb("r1", "r0", P.TUNE_MODE_RAM - P.SPREAD_RAM)
    s.b(P.MAIN & ~1)
    init = emit(s.assemble(), 16)
    struct.pack_into("<I", img, P.MAIN_LITERAL - BASE, init | 1)
    syms["init"] = init

    # 2. menus: Param B after Contour in the Osc1 / Osc2 menus
    for osc, menu in P.MENUS.items():
        items = []
        a = menu
        while True:
            v, = struct.unpack_from("<H", img, a - BASE)
            if v == 0xFFFF:
                break
            items.append(v)
            a += 2
        contour = P.CORE_RECORDS[osc - 1] - 7                   # records 2 / 3
        check(items[:2] == [P.CORE_RECORDS[osc - 1], contour], f"Osc{osc} menu")
        items.insert(2, new_index[osc])
        if osc == 2:
            items.append(tune_mode_index)                   # after Fine, the menu's last entry
        check(2 * len(items) + 2 <= P.MENU_SLOT, "menu slot")
        put(img, menu, struct.pack(f"<{len(items)}H", *items) + b"\xff\xff")

    items = list(struct.unpack_from("<6H", img, P.FILTER_MENU - BASE))
    check(items == [14, 15, P.WARP_RECORD, P.TYPE_RECORD, 17, 0xFFFF], "Filter menu")
    check(get(img, P.FILTER_MENU + 12, 2) == bytes(2), "Filter menu slot")
    put(img, P.FILTER_MENU, struct.pack("<7H", 14, 15, P.WARP_RECORD, dist_index, P.TYPE_RECORD, 17, 0xFFFF))
    syms["dist_record"] = dist_index
    items = list(struct.unpack_from("<5H", img, P.OSC_MENU - BASE))
    check(items == [P.XCORE_RECORD, P.XMOD_RECORD, 127, 11, 0xFFFF], "Osc menu")
    put(img, P.OSC_MENU, struct.pack("<6H", P.XCORE_RECORD, P.XMOD_RECORD, spread_index, 127, 11, 0xFFFF))
    syms["spread_record"] = spread_index
    syms["tune_mode_record"] = tune_mode_index

    # 3. type names and per-type Contour names for types 56-135 (Argon: the bank name, Contour = Wave)
    core_names = get(img, P.CORE_NAMES, 17 * N_CARBON_CORES)
    contour_names = get(img, P.CONTOUR_NAMES, 13 * N_CARBON_CORES)
    for k in range(len(COBALT_NAMES)):
        name = get(cobalt_panel, CobaltPanel.CORE_NAMES + 17 * k, 17)
        check(name.split(b"\0")[0].decode() == COBALT_NAMES[k], f"Cobalt name {k}")
        core_names += name
        contour_names += get(cobalt_panel, CobaltPanel.PARAM_NAMES + 26 * k, 13)
    block = b"\0" + get(argon_panel, *ArgonPanel.NAME_BLOCK)
    for name in ARGON_BANK_NAMES + ARGON_X2_NAMES:
        check(b"\0" + name.encode() + b"\0" in block, f"Argon bank name {name}")
        core_names += name.encode().ljust(17, b"\0")
        contour_names += b"Wave".ljust(13, b"\0")
    syms["core_names"] = emit(core_names)
    syms["contour_names"] = emit(contour_names)
    check(u32(img, P.CORE_NAME_LITERAL) == P.CORE_NAMES, "Core name literal")
    struct.pack_into("<I", img, P.CORE_NAME_LITERAL - BASE, syms["core_names"])
    for a in P.CONTOUR_NAME_LITERALS:
        check(u32(img, a) == P.CONTOUR_NAMES, "Contour name literal")
        struct.pack_into("<I", img, a - BASE, syms["contour_names"])
    expect(img, P.CORE_NAME_CLAMP, "3729a8bf3723", "Core name clamp")
    put(img, P.CORE_NAME_CLAMP, bytes([MAX_TYPE, 0x29]))
    put(img, P.CORE_NAME_CLAMP + 4, bytes([MAX_TYPE, 0x23]))
    for a in P.CORE_SETTER_CLAMPS:
        expect(img, a, "372e", "panel Core clamp")
        expect(img, a + 6, "a8bf3726", "panel Core clamp")
        put(img, a, bytes([MAX_TYPE, 0x2E]))
        put(img, a + 8, bytes([MAX_TYPE, 0x26]))
    for a in P.CORE_KNOB_MAX:                             # Shift+Contour: movs r0,#0x7f (max)
        expect(img, a, "7f20", "Core knob max")
        put(img, a, bytes([MAX_TYPE, 0x20]))

    # XCore 6-11: Argon's OscMod modes (names, value text clamp, setter clamp)
    stock = [get(img, P.XCORE_NAMES + 17 * k, 17).split(b"\0")[0].decode() for k in range(6)]
    check(stock == XCORE_NAMES[:6], f"XCore names {stock}")
    syms["xcore_names"] = emit(b"".join(n.encode().ljust(17, b"\0") for n in XCORE_NAMES))
    check(u32(img, P.XCORE_NAME_LITERAL) == P.XCORE_NAMES, "XCore name literal")
    struct.pack_into("<I", img, P.XCORE_NAME_LITERAL - BASE, syms["xcore_names"])
    expect(img, P.XCORE_NAME_CLAMP, "0529a8bf0523", "XCore name clamp")
    put(img, P.XCORE_NAME_CLAMP, bytes([MAX_XCORE, 0x29]))
    put(img, P.XCORE_NAME_CLAMP + 4, bytes([MAX_XCORE, 0x23]))
    expect(img, P.XCORE_SETTER_CLAMP, "052e", "panel XCore clamp")
    expect(img, P.XCORE_SETTER_CLAMP + 6, "a8bf0526", "panel XCore clamp")
    put(img, P.XCORE_SETTER_CLAMP, bytes([MAX_XCORE, 0x2E]))
    put(img, P.XCORE_SETTER_CLAMP + 8, bytes([MAX_XCORE, 0x26]))

    # the Param B title is the algorithm's own name for it (Spread, Sub, Asym, ...) on Cores 56-95
    b_names = b"".join(get(cobalt_panel, CobaltPanel.PARAM_NAMES + 26 * k + 13, 13) for k in range(len(COBALT_NAMES)))
    b_names += b"WavMod".ljust(13, b"\0") * N_ARGON_BANKS
    b_names += b"Param B".ljust(13, b"\0") * 3 + b"WavMod".ljust(13, b"\0")    # only Square Noise uses it
    syms["param_b_names"] = emit(b_names)
    expect(img, P.TITLE_NAME, "09eb41110931", "parameter title")
    s = Asm((at + 15) & ~15)
    for osc in (1, 2):
        s.movw("r2", new_index[osc])
        s.h(0x4291)                                       # cmp r1, r2
        s.bcond("eq", f"osc{osc}")
    s.h(0xEB09, 0x1141)                                   # add.w r1, sb, r1, lsl #5
    s.b(P.TITLE_NAME_RESUME)
    for osc in (1, 2):
        s.label(f"osc{osc}")
        s.mov32("r3", P.PATCH)
        s.ldrb("r3", "r3", 0x30 + osc)                    # Core
        s.cmp("r3", N_CARBON_CORES)
        s.bcond("ge", f"cobalt{osc}")
        s.h(0xEB09, 0x1141)                               # add.w r1, sb, r1, lsl #5
        s.b(P.TITLE_NAME_RESUME)
        s.label(f"cobalt{osc}")
        s.h(0x3B00 | N_CARBON_CORES)                      # subs r3, #56
        s.h(0xEB03, 0x0243)                               # add.w r2, r3, r3, lsl #1    (3k)
        s.h(0xEB03, 0x0282)                               # add.w r2, r3, r2, lsl #2    (13k)
        s.mov32("r1", syms["param_b_names"])
        s.h(0x4411)                                       # add r1, r2
        s.b(P.TITLE_NAME_COPY)
    syms["title_stub"] = emit(s.assemble(), 16)
    put(img, P.TITLE_NAME, thumb.enc_b_w(P.TITLE_NAME, syms["title_stub"]))

    # 4. ID switches: 0xB4 / 0xB7 / 0xC1 behave like an ordinary 0-127 parameter at +0x66 / +0x67 / +0x02
    # (copies of ID 0x12's case, XMod +0x08), and 0xC2 at SPREAD_RAM. Free Run (0xC3) reads bit 6 of +0x65 and
    # XCore (0xC6) its bits 0-3 (copies of their own cases); the setter's switch stores them, and ap_setter
    # fixes that up.
    plain = list(zip(ID_PARAM_B, OFF_PARAM_B)) + [(ID_DIST, OFF_DIST)]
    def post_free_run(s, rt):                             # ubfx rt, rt, #6, #1
        s.h(0xF3C0 | thumb.reg(rt), 1 << 12 | thumb.reg(rt) << 8 | 2 << 6)
    def post_xcore(s, rt):                                # and rt, rt, #0xF
        s.h(0xF000 | thumb.reg(rt), thumb.reg(rt) << 8 | 0x0F)
    for sw in P.ID_SWITCHES:
        rn, default, disp, kind, table = id_switch(img, sw)
        template = id_case(img, kind, table, P.TEMPLATE_ID)
        cases = []
        for pid, off in plain:
            check(id_case(img, kind, table, pid) == default, f"switch {sw:#x}: ID {pid:#x} in use")
            cases.append((pid, template, P.TEMPLATE_OFFSET, off, None, None))
        check(id_case(img, kind, table, ID_SPREAD) == default, f"switch {sw:#x}: ID {ID_SPREAD:#x} in use")
        cases.append((ID_SPREAD, template, P.TEMPLATE_OFFSET, None, None, P.SPREAD_RAM))
        check(id_case(img, kind, table, ID_TUNE_MODE) == default, f"switch {sw:#x}: ID {ID_TUNE_MODE:#x} in use")
        cases.append((ID_TUNE_MODE, template, P.TEMPLATE_OFFSET, None, None, P.TUNE_MODE_RAM))
        if sw != P.SETTER_SWITCH:
            cases.append((ID_FREE_RUN, id_case(img, kind, table, ID_FREE_RUN), OFF_DIST, 0x65, post_free_run, None))
            cases.append((ID_XCORE, id_case(img, kind, table, ID_XCORE), 0x65, 0x65, post_xcore, None))
        s = Asm((at + 15) & ~15)
        if kind == "tbh":
            for pid, *_ in cases:
                s.cmp(rn, pid - 3)
                s.bcond("eq", f"id{pid:x}")
            s.cmp(rn, 0xC3)
            s.bcond("hi", default)
            s.b(disp)
        for pid, src, src_off, off, post, ram in cases:
            s.label(f"id{pid:x}")
            clone_case(img, src, s, off, src_off, post, ram)
        stub = s.assemble()
        stub_at = emit(stub, 16)
        if kind == "tbh":
            put(img, sw, thumb.enc_b_w(sw, stub_at) + b"\x00\xbf")
        else:
            for pid, *_ in cases:
                struct.pack_into("<I", img, table + 4 * (pid - 3) - BASE, s.labels[f"id{pid:x}"] | 1)
        syms[f"switch_{sw:x}"] = stub_at

    # 4b. the knob handler's own loads: Patch+XMod (Free Run) and XCore
    for a, old, reg, base, post in ((P.FREE_RUN_KNOB, "92f80290", "r9", "r2", post_free_run),
                                    (P.XCORE_KNOB, "93f86590", "r9", "r3", post_xcore)):
        expect(img, a, old, f"knob load at {a:#x}")         # the handler (0x435DE0) saved lr on entry
        s = Asm((at + 15) & ~15)
        s.ldrb(reg, base, 0x65)
        post(s, reg)
        s.bx("lr")
        stub_at = emit(s.assemble(), 16)
        put(img, a, thumb.enc_bl(a, stub_at))
        syms[f"knob_load_{a:x}"] = stub_at

    # 4c. patch receive applies +0x02 as Distortion (Free Run comes with XCore's byte)
    check(img[P.OFFSET_TO_ID + OFF_DIST - BASE] == ID_FREE_RUN and img[P.OFFSET_TO_ID + 0x65 - BASE] == ID_XCORE,
          "panel offset -> ID table")
    img[P.OFFSET_TO_ID + OFF_DIST - BASE] = ID_DIST
    # and +0x66 as Osc1's Param B, as on the slaves and the master (+0x67 is 0xB7 already)
    check(img[P.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] == 0 and img[P.OFFSET_TO_ID + OFF_PARAM_B[1] - BASE] == ID_PARAM_B[1],
          "panel offset -> ID table: Param B")
    img[P.OFFSET_TO_ID + OFF_PARAM_B[0] - BASE] = ID_PARAM_B[0]
    # Cutoff Scaling comes with the LFO Syncs' byte (ap_setter); it stays at +0x63 of the panel's copy, and a
    # record's +0x63 is Spread, which goes to SPREAD_RAM
    check(img[P.OFFSET_TO_ID + OFF_SPREAD - BASE] == ID_CUTOFF_SCALING, "panel offset -> ID table: +0x63")
    img[P.OFFSET_TO_ID + OFF_SPREAD - BASE] = ID_SPREAD

    # 5. Patch+Contour1 / Patch+Contour2 turn Param B, like the stock Patch+XMod (Free Run) case
    for a, knob_id, pid, off in zip(P.CONTOUR_KNOBS, P.CONTOUR_IDS, ID_PARAM_B, OFF_PARAM_B):
        h, = struct.unpack_from("<H", img, a - BASE)
        check(h >> 8 == 0x4B and u32(img, ((a + 4) & ~3) + (h & 0xFF) * 4) == P.UI, f"Contour knob at {a:#x}")
        expect(img, a + 2, "1b681b78002b", f"Contour knob at {a:#x}")
        plain = thumb.decode_branch(*struct.unpack_from("<HH", img, a + 8 - BASE), a + 8)
        expect(img, plain + 8, bytes([0x4F, 0xF0, knob_id, 0x0A]).hex(), f"Contour knob at {a:#x}: ID")  # mov.w r10,#id
        s = Asm((at + 15) & ~15)
        s.mov32("r3", P.UI)
        s.ldrb("r2", "r3", P.UI_PATCH_HELD)
        s.cmp("r2", 0)
        s.bcond("ne", "patch")
        s.ldr("r3", "r3")
        s.b(a + 4)
        s.label("patch")
        s.mov32("r3", P.PATCH)
        s.ldrb("r9", "r3", off)
        s.mov32("r3", P.PATCH_USED)
        s.movs("r0", 1)
        s.strb("r0", "r3")
        s.movs("r0", 127)
        s.movw("r10", pid)
        s.b(P.KNOB_SET)
        stub_at = emit(s.assemble(), 16)
        put(img, a, thumb.enc_b_w(a, stub_at))
        syms[f"contour_knob_{pid:x}"] = stub_at

    # 5a. Patch+Warp turns Distortion (+0x02, ID 0xC1), like Patch+XMod (Free Run); Warp alone is unchanged
    a = P.WARP_KNOB
    h, = struct.unpack_from("<H", img, a - BASE)
    check(h >> 8 == 0x4B and u32(img, ((a + 4) & ~3) + (h & 0xFF) * 4) == P.PATCH, "Warp knob: ldr r3,=patch")
    expect(img, a + 2, "7f2093f817904ff0210a0ce6", "Warp knob")   # ... ; mov.w r10,#0x21 ; b KNOB_SET
    check(a + 16 - 0x3E8 == P.KNOB_SET, "Warp knob: b KNOB_SET")
    s = Asm((at + 15) & ~15)
    s.mov32("r3", P.UI)
    s.ldrb("r2", "r3", P.UI_PATCH_HELD)
    s.mov32("r3", P.PATCH)
    s.cmp("r2", 0)
    s.bcond("ne", "patch")
    s.movs("r0", 127)                                     # the stock case
    s.b(a + 4)
    s.label("patch")
    s.ldrb("r9", "r3", OFF_DIST)
    s.mov32("r3", P.PATCH_USED)
    s.movs("r0", 1)
    s.strb("r0", "r3")
    s.movs("r0", 127)
    s.movw("r10", ID_DIST)
    s.b(P.KNOB_SET)
    stub_at = emit(s.assemble(), 16)
    put(img, a, thumb.enc_b_w(a, stub_at))
    syms["warp_knob"] = stub_at

    # 5a'. Patch+Level1 turns Spread, as Patch+Contour turns Param B; Level1 and Shift+Level1 are unchanged
    a = P.LEVEL1_KNOB
    h, = struct.unpack_from("<H", img, a - BASE)
    check(h >> 8 == 0x4B and u32(img, ((a + 4) & ~3) + (h & 0xFF) * 4) == P.UI, "Level1 knob: ldr r3,=UI")
    expect(img, a + 2, "1b681b78002b", "Level1 knob")
    plain = thumb.decode_branch(*struct.unpack_from("<HH", img, a + 8 - BASE), a + 8)
    expect(img, plain + 8, bytes([0x4F, 0xF0, 0x13, 0x0A]).hex(), "Level1 knob: ID")     # mov.w r10,#0x13
    s = Asm((at + 15) & ~15)
    s.mov32("r3", P.UI)
    s.ldrb("r2", "r3", P.UI_PATCH_HELD)
    s.cmp("r2", 0)
    s.bcond("ne", "patch")
    s.ldr("r3", "r3")
    s.b(a + 4)
    s.label("patch")
    s.mov32("r3", P.SPREAD_RAM)
    s.ldrb("r9", "r3")
    s.mov32("r3", P.PATCH_USED)
    s.movs("r0", 1)
    s.strb("r0", "r3")
    s.movs("r0", 127)
    s.movw("r10", ID_SPREAD)
    s.b(P.KNOB_SET)
    stub_at = emit(s.assemble(), 16)
    put(img, a, thumb.enc_b_w(a, stub_at))
    syms["level1_knob"] = stub_at

    # 5b'. Distortion, Spread and Param B as mod destinations 59-62: allowed for every source (as on Argon and
    # Cobalt), listed after Filter Warp, Osc XMod and each Contour; Patch+Warp's, Patch+Level1's and Patch+Contour's
    # mod assign go to them
    end = BASE + len(panel)
    at = (at + 15) & ~15
    at = extend_table(img, at, P.MOD_PAIRS, 12 * 4 * N_DESTS, struct.pack("<12I", *[1] * 12) * EXTRA_DESTS, 2, end,
                      "panel mod pairs")
    order = list(get(img, P.MOD_ORDER, N_DESTS))
    position = list(get(img, P.MOD_POSITION, N_DESTS))
    check(sorted(order) == list(range(N_DESTS)) and all(position[d] == i for i, d in enumerate(order)),
          "panel mod destination order")
    order.insert(P.MOD_ORDER_AT, DEST_DIST)
    order.insert(order.index(P.MOD_ORDER_AFTER) + 1, DEST_SPREAD)
    for after, dest in zip(P.MOD_ORDER_PARAM_B, DEST_PARAM_B):
        order.insert(order.index(after) + 1, dest)
    position = [order.index(d) for d in range(N_DESTS + EXTRA_DESTS)]
    at = extend_table(img, at, P.MOD_ORDER, 0, order, 1, end, "panel mod destination order")
    at = extend_table(img, at, P.MOD_POSITION, 0, position, 2, end, "panel mod destination positions")
    for a, old, new in P.MOD_LIMITS:
        bump(img, a, old, new, f"panel mod destination limit at {a:#x}")
    for pid, dest in ((ID_DIST, DEST_DIST), (ID_SPREAD, DEST_SPREAD), *zip(ID_PARAM_B, DEST_PARAM_B)):
        e = P.MOD_DEST_OF_ID + 4 * pid
        check(img[e - BASE] == 0x7F, f"panel mod destination of ID {pid:#x}")
        img[e - BASE] = dest
    expect(img, P.MOD_DEST_NAME, "30b40b467f28", "panel mod destination names")
    name_at = at
    names = (DEST_DIST, "Distortion"), (DEST_SPREAD, "Osc Spread"), (DEST_PARAM_B[0], "Osc1 Param B"), \
            (DEST_PARAM_B[1], "Osc2 Param B")
    put(img, name_at, b"".join(n.encode().ljust(16, b"\0") for _, n in names))
    at = name_at + 16 * len(names)
    s = Asm(at)
    for dest, name in names:
        s.cmp("r0", dest)
        s.bcond("eq", name)
    s.b("stock")
    for i, (_, name) in enumerate(names):
        s.label(name)
        s.mov("r0", "r1")
        s.mov32("r1", name_at + 16 * i)
        s.b(P.STRCPY & ~1)
    s.label("stock")
    s.h(0xB430, 0x460B)                                   # push {r4, r5} ; mov r3, r1
    s.b(P.MOD_DEST_NAME + 4)
    stub = s.assemble()
    put(img, at, stub)
    put(img, P.MOD_DEST_NAME, thumb.enc_b_w(P.MOD_DEST_NAME, at))
    syms["mod_dest_name"] = at
    at += len(stub)

    # 5b. Param B shows the oscillator's wave, as Contour does (and as Param B does on Cobalt): its records
    # have display type 4 (set above), they ask the master for the wave like Contour1 / Contour2, the wave
    # screen draws osc 2's wave for Param B 2, and the title is "1 - <Param B name>"
    b1, b2 = new_index[1], new_index[2]
    cmp_rr = lambda rn, rm: 0x4280 | thumb.reg(rm) << 3 | thumb.reg(rn)   # cmp rn, rm (low registers)
    expect(img, P.WAVE_LEAVE, "023b9bb2", "wave record mask")
    expect(img, P.WAVE_LEAVE + 4, "0a2b", "wave record mask")
    expect(img, P.WAVE_LEAVE + 10, "40f28752", "wave record mask")             # movw r2,#0x587
    s = Asm((at + 15) & ~15)
    for rec in (b1, b2):                                  # current record (r3)
        s.movw("r2", rec)
        s.h(cmp_rr("r3", "r2"))
        s.bcond("eq", "current")
    s.h(0x3B02, 0xB29B)                                   # subs r3,#2 ; uxth r3,r3
    s.cmp("r3", 10)
    s.bcond("hi", P.WAVE_NONE)
    s.movw("r2", 0x587)
    s.h(0xFA22, 0xF303, 0x07D9)                           # lsr.w r3,r2,r3 ; lsls r1,r3,#31
    s.bcond("pl", P.WAVE_NONE)
    s.label("current")
    for rec in (b1, b2):                                  # new record (r4)
        s.movw("r2", rec)
        s.h(cmp_rr("r4", "r2"))
        s.bcond("eq", "keep")
    s.h(0x1EA3, 0xB29B)                                   # subs r3,r4,#2 ; uxth r3,r3
    s.cmp("r3", 10)
    s.bcond("hi", P.WAVE_STOP)
    s.movw("r2", 0x587)
    s.h(0x40DA, 0x07D3)                                   # lsrs r2,r3 ; lsls r3,r2,#31
    s.bcond("mi", "keep")
    s.b(P.WAVE_STOP)
    s.label("keep")
    s.b(P.WAVE_KEEP)
    stub_at = emit(s.assemble(), 16)
    put(img, P.WAVE_LEAVE, thumb.enc_b_w(P.WAVE_LEAVE, stub_at))
    syms["wave_leave"] = stub_at

    expect(img, P.WAVE_ENTER, "24f00803042b", "wave request")
    check(thumb.decode_branch(*struct.unpack_from("<HH", img, P.WAVE_ENTER + 6 - BASE), P.WAVE_ENTER + 6)
          == P.WAVE_OSC2, "wave request: osc 2")
    expect(img, P.WAVE_OSC1, "b027c0260122", "wave request: osc 1")          # movs r7,#0xb0 ; movs r6,#0xc0 ; movs r2,#1
    s = Asm((at + 15) & ~15)
    s.movw("r2", b1)
    s.h(cmp_rr("r4", "r2"))
    s.bcond("eq", "osc1")
    s.movw("r2", b2)
    s.h(cmp_rr("r4", "r2"))
    s.bcond("eq", P.WAVE_OSC2)
    s.h(0xF024, 0x0308)                                   # bic r3,r4,#8
    s.cmp("r3", 4)
    s.bcond("eq", P.WAVE_OSC2)
    s.b(P.WAVE_ENTERED)
    s.label("osc1")                                       # as Contour1: ask unless it is the current record
    s.h(0x882B, cmp_rr("r3", "r4"))                       # ldrh r3,[r5] ; cmp r3,r4
    s.bcond("eq", P.WAVE_ENTERED)
    s.b(P.WAVE_OSC1)
    stub_at = emit(s.assemble(), 16)
    put(img, P.WAVE_ENTER, thumb.enc_b_w(P.WAVE_ENTER, stub_at))
    syms["wave_enter"] = stub_at

    expect(img, P.WAVE_DRAW_OSC, "22f008010429", "wave screen osc")
    check(thumb.decode_branch(*struct.unpack_from("<HH", img, P.WAVE_DRAW_OSC + 6 - BASE), P.WAVE_DRAW_OSC + 6)
          == P.WAVE_DRAW_OSC2, "wave screen osc 2")
    expect(img, P.WAVE_DRAW_OSC2, "93f832100391", "wave screen osc 2")       # ldrb.w r1,[r3,#0x32] ; str r1,[sp,#0xc]
    s = Asm((at + 15) & ~15)
    s.movw("r1", b2)
    s.h(cmp_rr("r2", "r1"))
    s.bcond("eq", P.WAVE_DRAW_OSC2)
    s.h(0xF022, 0x0108)                                   # bic r1,r2,#8
    s.cmp("r1", 4)
    s.bcond("eq", P.WAVE_DRAW_OSC2)
    s.b(P.WAVE_DRAW_OSC1)
    stub_at = emit(s.assemble(), 16)
    put(img, P.WAVE_DRAW_OSC, thumb.enc_b_w(P.WAVE_DRAW_OSC, stub_at))
    syms["wave_draw_osc"] = stub_at

    expect(img, P.WAVE_TITLE, "8b1e012b", "wave screen title")
    expect(img, P.TITLE_FORMAT, b"%d - %s\0".hex(), "wave screen title format")
    s = Asm((at + 15) & ~15)
    for rec in (b1, b2):
        s.movw("r2", rec)
        s.h(cmp_rr("r1", "r2"))
        s.bcond("eq", "param_b")
    s.h(0x1E8B, 0x2B01)                                   # subs r3,r1,#2 ; cmp r3,#1
    s.bcond("ls", thumb.decode_branch(*struct.unpack_from("<HH", img, P.WAVE_TITLE + 4 - BASE), P.WAVE_TITLE + 4))
    s.b(P.WAVE_TITLE_NEXT)
    s.label("param_b")                                    # the same name as the parameter's own title
    s.h(0x9B03)                                           # ldr r3,[sp,#0xc] (the osc's type)
    s.cmp("r3", N_CARBON_CORES)
    s.bcond("ge", "named")
    s.mov32("r3", P.NEW_RECORDS)
    s.h(0xEB03, 0x1341, 0x3309)                           # add.w r3,r3,r1,lsl #5 ; adds r3,#9 (record name)
    s.b("print")
    s.label("named")
    s.h(0x3B00 | N_CARBON_CORES)                          # subs r3, #56
    s.h(0xEB03, 0x0243)                                   # add.w r2, r3, r3, lsl #1    (3k)
    s.h(0xEB03, 0x0282)                                   # add.w r2, r3, r2, lsl #2    (13k)
    s.mov32("r3", syms["param_b_names"])
    s.h(0x4413)                                           # add r3, r2
    s.label("print")
    s.h(0xAF09, 0x4638, 0x9A02, 0x3201)                   # add r7,sp,#0x24 ; mov r0,r7 ; ldr r2,[sp,#8] ; adds r2,#1
    s.mov32("r1", P.TITLE_FORMAT)
    s.mov32("r4", P.SPRINTF)
    s.blx("r4")
    s.b(P.WAVE_TITLE_DONE)
    stub_at = emit(s.assemble(), 16)
    put(img, P.WAVE_TITLE, thumb.enc_b_w(P.WAVE_TITLE, stub_at))
    syms["wave_title"] = stub_at

    # 6. filter types 34-45: names, setter and knob range, graph
    K = CobaltPanel
    names = get(cobalt_panel, K.FILTER_NAMES, 64).split(b"\0")[:len(COBALT_FILTERS)]
    check([n.decode() for n in names] == COBALT_FILTERS, "Cobalt filter names")
    for n in ARGON_FILTERS:
        check(b"\0" + n.encode() + b"\0" in argon_panel, f"Argon filter name {n}")
        names.append(n.encode())
    check(all(len(n) < 16 for n in names), "filter name length")
    syms["filter_names"] = emit(b"".join(n.ljust(16, b"\0") for n in names))
    expect(img, P.TYPE_NAMES, "2129", "Type names switch")
    check(thumb.decode_branch(*struct.unpack_from("<HH", img, P.TYPE_NAMES + 2 - BASE), P.TYPE_NAMES + 2)
          == P.TYPE_NAMES_DEFAULT, "Type names switch default")
    s = Asm((at + 15) & ~15)
    s.cmp("r1", N_CARBON_FILTERS - 1)
    s.bcond("ls", P.TYPE_NAMES + 6)                       # Carbon's own names (tbh)
    s.cmp("r1", MAX_FILTER)
    s.bcond("hi", P.TYPE_NAMES_DEFAULT)
    s.h(0x3900 | N_CARBON_FILTERS)                        # subs r1, #34
    s.mov("r0", "r4")
    s.mov32("r2", syms["filter_names"])
    s.h(0xEB02, 0x1101)                                   # add.w r1, r2, r1, lsl #4
    s.pop(["r4", "r5", "r6", "lr"])
    s.mov32("r2", P.STRCPY)
    s.bx("r2")
    syms["type_names_stub"] = emit(s.assemble(), 16)
    put(img, P.TYPE_NAMES, thumb.enc_b_w(P.TYPE_NAMES, syms["type_names_stub"]) + b"\x00\xbf")

    expect(img, P.TYPE_SETTER_CLAMP, "2129a8bf2126", "panel Type clamp")
    put(img, P.TYPE_SETTER_CLAMP, bytes([MAX_FILTER, 0x29]))
    put(img, P.TYPE_SETTER_CLAMP + 4, bytes([MAX_FILTER, 0x26]))
    expect(img, P.TYPE_KNOB, "4ff02a0a", "Type knob ID")
    expect(img, P.TYPE_KNOB_MAX, "2120", "Type knob max")
    put(img, P.TYPE_KNOB_MAX, bytes([MAX_FILTER, 0x20]))

    # the graph: Cobalt's renderers for its types 0-3 (Carbon's default case would leave the old curve)
    for a, b, n in K.SAME_CODE:
        check(get(cobalt_panel, a, n) == get(img, b, n), f"Cobalt panel {a:#x} = Carbon {b:#x}")
    code = bytearray(get(cobalt_panel, K.CURVES[0], K.CURVES[1] - K.CURVES[0]))
    counts = {}
    for off in range(0, len(code), 4):
        v, = struct.unpack_from("<I", code, off)
        if v in K.CURVE_LITERALS:
            struct.pack_into("<I", code, off, K.CURVE_LITERALS[v][0])
            counts[v] = counts.get(v, 0) + 1
    check(counts == {v: n for v, (_, n) in K.CURVE_LITERALS.items()}, "Cobalt curve literal counts")
    check(K.CURVES[0] % 8 == 0, "curve alignment")                  # adr'd doubles in the pools
    curves = emit(bytes(code), 8)
    syms["curves"] = curves
    fns = [f - K.CURVES[0] + curves for f in K.CURVE_FNS]
    # and Argon's for its types 0-7 (38-45 here)
    A = ArgonPanel
    for a, b, n in A.SAME_CODE:
        check(get(argon_panel, a, n) == get(img, b, n), f"Argon panel {a:#x} = Carbon {b:#x}")
    code = bytearray(get(argon_panel, A.CURVES[0], A.CURVES[1] - A.CURVES[0]))
    counts = {}
    for off in range(0, len(code), 4):
        v, = struct.unpack_from("<I", code, off)
        if v in A.CURVE_LITERALS:
            struct.pack_into("<I", code, off, A.CURVE_LITERALS[v][0])
            counts[v] = counts.get(v, 0) + 1
    check(counts == {v: n for v, (_, n) in A.CURVE_LITERALS.items()}, "Argon curve literal counts")
    o = A.CURVE_SK_TEST - A.CURVES[0]
    check(code[o:o + 2] == b"\x07\x28", "Argon curve: Sallen-Key test")    # cmp r0,#7
    code[o] = MAX_FILTER                                                 # Sallen-Key is the last type
    check(A.CURVES[0] % 8 == 0, "Argon curve alignment")
    acurves = emit(bytes(code), 8)
    syms["argon_curves"] = acurves
    fns += [f - A.CURVES[0] + acurves for f in A.CURVE_FNS]
    syms["curve_table"] = emit(struct.pack(f"<{len(fns)}I", *fns))

    expect(img, P.GRAPH, "212b29d8", "filter graph switch")            # cmp r3,#0x21 ; bhi GRAPH_DEFAULT
    expect(img, P.GRAPH_DONE, "9af818209af83330", "filter graph case tail")
    s = Asm((at + 15) & ~15)
    s.cmp("r3", N_CARBON_FILTERS - 1)
    s.bcond("ls", P.GRAPH + 4)                            # Carbon's own renderers (tbh)
    s.cmp("r3", MAX_FILTER)
    s.bcond("hi", P.GRAPH_DEFAULT)
    s.h(0x3B00 | N_CARBON_FILTERS)                        # subs r3, #34
    s.mov32("r2", syms["curve_table"])
    s.ldr_lsl2("r3", "r2", "r3")
    s.blx("r3")
    s.b(P.GRAPH_DONE)
    syms["graph_stub"] = emit(s.assemble(), 16)
    put(img, P.GRAPH, thumb.enc_b_w(P.GRAPH, syms["graph_stub"]))

    # 7. MIDI: Param B, Distortion, Spread and Osc2 Tune Mode go out and come in as NRPN 36:13 / 36:14 / 36:17 /
    # 36:18 / 36:19 (value in CC 38), so editors see them; they are also forwarded like the stock parameters
    # (FORWARD_IDS, where 0xC2 is set already)
    for pid in ID_PARAM_B + (ID_DIST, ID_TUNE_MODE):
        check(img[P.FORWARD_IDS + pid - BASE] == 0, f"forward ID table: ID {pid:#x}")
        img[P.FORWARD_IDS + pid - BASE] = 1
    check(img[P.FORWARD_IDS + ID_SPREAD - BASE] == 1, "forward ID table: ID 0xC2")
    nrpn_out = ((ID_PARAM_B[0], NRPN_PARAM_B[0], 0), (ID_PARAM_B[1], NRPN_PARAM_B[1], 0), (ID_DIST, NRPN_DIST, 0),
                (ID_SPREAD, NRPN_SPREAD, 0), (ID_TUNE_MODE, NRPN_TUNE_MODE, 0),
                (ID_TYPE_HI[0], NRPN_TYPE[0], 1), (ID_TYPE_HI[1], NRPN_TYPE[1], 1))   # a type sent as 0xDA/0xDB is >= 128
    nrpn_in = ((ID_PARAM_B[0], NRPN_PARAM_B[0]), (ID_PARAM_B[1], NRPN_PARAM_B[1]), (ID_DIST, NRPN_DIST),
               (ID_SPREAD, NRPN_SPREAD), (ID_TUNE_MODE, NRPN_TUNE_MODE))
    expect(img, P.NRPN_OUT, "30b44378", "NRPN out")
    s = Asm((at + 15) & ~15)
    s.ldrb("r3", "r0", 1)
    for pid, (_, lsb), _ in nrpn_out:
        s.cmp("r3", pid)
        s.bcond("eq", f"out{lsb}")
    if multi:                                                 # multi ID 0xD0 + n -> 37:n
        s.cmp("r3", MULTI_IDS[0])
        s.bcond("lo", "out-stock")
        s.cmp("r3", MULTI_ARP_ID)                             # 0xDA / 0xDB (ID_TYPE_HI) were taken above
        s.bcond("hi", "out-stock")
        s.push(["r4", "r5"])
        s.movs("r4", NRPN_MULTI)
        s.mov("r2", "r3")
        s.h(0x3A00 | MULTI_IDS[0])                            # subs r2, #0xD0
        s.movs("r3", 0)
        s.b(P.NRPN_OUT_FILL)
        s.label("out-stock")
    s.push(["r4", "r5"])
    s.b(P.NRPN_OUT + 4)
    for _, (msb, lsb), data_msb in nrpn_out:
        s.label(f"out{lsb}")
        s.push(["r4", "r5"])
        s.movs("r4", msb)
        s.movs("r2", lsb)
        s.movs("r3", data_msb)
        s.b(P.NRPN_OUT_FILL)
    syms["nrpn_out"] = emit(s.assemble(), 16)
    put(img, P.NRPN_OUT, thumb.enc_b_w(P.NRPN_OUT, syms["nrpn_out"]))
    expect(img, P.NRPN_IN, "8378203b", "NRPN in")
    s = Asm((at + 15) & ~15)
    s.ldrb("r3", "r0", 2)
    s.cmp("r3", NRPN_PARAM_B[0][0])
    s.bcond("ne", "multi" if multi else "stock")
    s.ldrb("r3", "r0", 5)
    for pid, (_, lsb) in nrpn_in:
        s.cmp("r3", lsb)
        s.bcond("eq", f"in{pid:x}")
    for k, (_, lsb) in enumerate(NRPN_TYPE):
        s.cmp("r3", lsb)
        s.bcond("eq", f"type{k}")
    if multi:                                                 # 37:n -> multi ID 0xD0 + n
        s.b("stock")
        s.label("multi")
        s.cmp("r3", NRPN_MULTI)
        s.bcond("ne", "stock")
        s.ldrb("r3", "r0", 5)
        s.cmp("r3", MULTI_ARP_ID - MULTI_IDS[0])
        s.bcond("eq", "multi-id")
        s.cmp("r3", MULTI_IDS[1] - MULTI_IDS[0])
        s.bcond("hi", "stock")
        s.label("multi-id")
        s.h(0x3300 | MULTI_IDS[0])                            # adds r3, #0xD0
        s.b("found")
    s.label("stock")
    s.ldrb("r3", "r0", 2)
    s.h(0x3B20)                                               # subs r3,#0x20
    s.b(P.NRPN_IN + 4)
    for pid, _ in nrpn_in:
        s.label(f"in{pid:x}")
        s.movs("r3", pid)
        s.b("found")
    s.label("found")
    s.strb("r3", "r1", 1)
    s.ldrb("r3", "r0", 0xB)
    s.strb("r3", "r1", 2)
    s.movs("r0", 1)
    s.bx("lr")
    for k in range(len(NRPN_TYPE)):                           # type = CC 6 (bit 7) : CC 38 (bits 0-6)
        s.label(f"type{k}")
        s.movs("r3", 0x3E + k)
        s.strb("r3", "r1", 1)
        s.ldrb("r2", "r0", 8)
        s.ldrb("r3", "r0", 0xB)
        s.cmp("r2", 0)
        s.h(0xBF18, 0xF043, 0x0380)                           # it ne ; orrne r3, r3, #0x80
        s.strb("r3", "r1", 2)
        s.movs("r0", 1)
        s.bx("lr")
    syms["nrpn_in"] = emit(s.assemble(), 16)
    put(img, P.NRPN_IN, thumb.enc_b_w(P.NRPN_IN, syms["nrpn_in"]))

    # 8. multi: the Seq menu becomes the Multi menu, and the Seq texts say Multi
    if multi:
        items = list(struct.unpack_from("<4H", img, P.SEQ_MENU - BASE))
        check(items == [186, 184, 187, 167], "Seq menu")
        menu = [MULTI_FIRST_RECORD + i for i in range(len(MULTI_RECORDS))]
        put(img, P.SEQ_MENU, struct.pack(f"<{len(menu)}H", *menu) + b"\xff\xff")
        expect(img, P.SEQ_MENU_ENTRY, "0300ba000000", "Seq menu entry")
        put(img, P.SEQ_MENU_ENTRY + 2, struct.pack("<H", menu[0]))
        items = list(struct.unpack_from("<6H", img, P.PATCH_FILE_MENU - BASE))
        check(items == [242, 243, 244, 245, P.LINKED_SEQ_RECORD, 0xFFFF], "patch file menu")
        put(img, P.PATCH_FILE_MENU + 8, b"\xff\xff")
        title = P.GROUP_TITLES + 25 * P.SEQ_GROUP
        expect(img, title, b"Seq\0".hex(), "Seq group title")
        put(img, title, b"Multi\0")
        for literal, (old, text) in P.MESSAGES.items():
            check(u32(img, literal) == old, f"message literal {literal:#x}")
            struct.pack_into("<I", img, literal - BASE, emit(text.encode() + b"\0"))
        for a, (old, new) in P.DEFAULT_NAMES.items():
            expect(img, a, old.encode().hex(), f"default name at {a:#x}")
            put(img, a, new.encode().ljust(12, b"\0"))

    syms["end"] = at
    img.extend(b"\xff" * ((-len(img)) % PAGE))
    return bytes(img), syms


# -------------------------------------------------------------------------------------------- I/O

def load_component(src_dir, model, role):
    path = os.path.join(src_dir, FILES[model].format(role))
    if not os.path.exists(path):
        sys.exit(f"missing {path}")
    dev, tgt, image, bad = modal_fw.decode(open(path, "rb").read())
    if bad:
        sys.exit(f"{path}: checksum errors in blocks {bad[:10]}")
    if hashlib.sha256(image).hexdigest() != SHA256[(model, role)]:
        sys.exit(f"{path}: not the stock {model.title()}8 {role} this tool was mapped against (SHA-256 mismatch)")
    return image


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write a patched Carbon8 set")
    b.add_argument("--no-multi", action="store_true", help="keep the sequencer (leave out the multi mode)")
    b.add_argument("carbon_dir")
    b.add_argument("cobalt_dir")
    b.add_argument("argon_dir")
    b.add_argument("out_dir")
    sub.add_parser("cores", help="list the type numbers of the Cobalt algorithms and Argon banks")
    sub.add_parser("filters", help="list the filter Type numbers of the Cobalt and Argon filters")
    a = ap.parse_args()
    if a.cmd == "cores":
        for i, n in enumerate(COBALT_NAMES):
            print(f"{N_CARBON_CORES + i:3d}  {n} (Cobalt)")
        for i, n in enumerate(ARGON_BANK_NAMES):
            print(f"{FIRST_ARGON + i:3d}  {n} (Argon bank {i})")
        for i, n in enumerate(ARGON_X2_NAMES):
            print(f"{FIRST_X2 + i:3d}  {n} (Argon)")
        return
    if a.cmd == "filters":
        for i, n in enumerate(COBALT_FILTERS):
            print(f"{N_CARBON_FILTERS + i:3d}  {n} (Cobalt)")
        for i, n in enumerate(ARGON_FILTERS):
            print(f"{FIRST_ARGON_FILTER + i:3d}  {n} (Argon)")
        return
    carbon = {r: load_component(a.carbon_dir, "carbon", r) for r in ("panel", "master", "slave")}
    cobalt = {r: load_component(a.cobalt_dir, "cobalt", r) for r in ("panel", "master", "slave")}
    argon = {r: load_component(a.argon_dir, "argon", r) for r in ("panel", "master", "slave")}
    slave, _ = patch_slave(carbon["slave"], cobalt["slave"], argon["slave"])
    master, _ = patch_master(carbon["master"], cobalt["master"], argon["panel"], multi=not a.no_multi)
    panel, _ = patch_panel(carbon["panel"], cobalt["panel"], argon["panel"], multi=not a.no_multi)
    panel = boot_screen.patch(panel, boot_screen.identify(panel), BOOT_NAME, subtitle=BOOT_SUBTITLE)
    out = {"slave": slave, "master": master, "panel": panel}
    os.makedirs(a.out_dir, exist_ok=True)
    for role, image in out.items():
        path = os.path.join(a.out_dir, FILES["carbon"].format(role))
        with open(path, "wb") as f:
            f.write(modal_fw.encode(image, CARBON_DEV, TARGET[role]))
        print(f"{path}: {len(image)} bytes")


if __name__ == "__main__":
    main()
