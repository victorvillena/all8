# Open questions and what awaits a hardware test

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

**Iron.**
- **The slave's real block margin.** It is known only as "between about 580k and 595k emulated instructions on
  RapidEye". The slave's busy pin (0x400E1000 +0x30 / +0x34 around the task) would measure it directly.
  `MAX_INSTANCES` (4) is the one number to raise if there turns out to be room.
- **No hardware result is recorded here for:** Spread's instance budget and the fifth note's wait; silent-voice
  skipping and filter sleep; `late_release` (and the keys-only stuck notes in `BUG_MULTI_STUCK_NOTES.md` are
  unexplained); Osc2 Tune Mode since 0xBF stops at the master; the Cobalt and Argon filters and Distortion; mod
  destinations 59–62; the Argon types' sound against an Argon8; per-part voice modes in the Multi; the patched
  MODALapp's Argon features, imports and Multi page with a synth connected.
- If heavy patches still overrun: the remaining savings are in `PLAN_SLAVE_DSP.md` (Part B). Heavy oscillators
  with all four voices sounding are as close to the deadline as they were.
- Some Cobalt glue state isn't initialised at boot (see "Filter sleep", the harness trap). Whether that matters on
  hardware hasn't been looked at.
- The FPU's flush-to-zero mode on the slave isn't known.
- Which pitch 0x2040003C carries for XCore 4 / 5's sine (osc 1 or the voice note).
- App: the Warp knob's title on Types 34–45, WavMod names on the Param B knob, greying out Distortion.

**Stock firmware.**
- The panel ↔ master link's framing and its `F0 00 21 07 <dev> …` command set. The parameter ID space and the
  master's ID → patch-byte dispatch are mapped (see "Patch storage"). The `f6`/`f7` fields of the panel records
  are only decoded for Carbon (display types, see "Cobalt oscillators on Carbon").
- Where the panel's patch copy is bulk-filled; the master's MIDI CC/NRPN → ID map; the 4 × 0x8E-byte master
  records that the get/set switches iterate over; the sequencer's event format inside each slot (slot layout: see
  "Multi"); what the masters keep in SDRAM (0x70000000).
- Whether the bootloader checks anything, or limits a component's size: it isn't in these files.
- Panel-side handling of the incoming `…7F` start message (entry into update mode).
- Other user-signature fields and the variant differences (8 / 8X / 8M).
- More than 8 mod slots (see "Mod matrix"), and adding wavetable banks rather than replacing them (see "Argon8
  wavetables"; types 136–255 are free in Iron).
