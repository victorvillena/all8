# Argon Osc2 Tune Mode

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Argon Osc2 Tune Mode on Iron

Status: checked in emulation only, **not yet on hardware**. On every oscillator type and every XCore.

**On Argon.** Patch +0x62, ID 0xC2, 0–1, "Semitones" / "Ratios", in the Osc2 menu. The slave's setter copies it to voice
+0x49C. The voice function reads that at 0x440BA8, once per sub, for the odd (osc 2) entries of the loop over the subs:
- Semitones: `osc 2's own pitch × pitch mod × Drift × Vintage`, as Carbon.
- Ratios: `osc 1's pitch of this sub × ratio[Tune2] × osc 1's Vintage × Fine2` (+0x434). Osc 1's pitch has its Vintage
  already, so that counts twice. Osc 2's semitone Tune, pitch modulation (+0xC8), Drift and Vintage all drop out.

`ratio` is the 128 floats at slave 0x45BEF0, indexed by patch +0x14: a just-intonation chromatic scale (1, 16/15, 9/8,
6/5, 5/4, 4/3, 64/45, 3/2, 8/5, 5/3, 16/9, 15/8) over two octaves each way, ×1 at 62–65, ×1/4 at 0–3, ×4 at 125–127. The
panel shows Tune as a plain number in both modes: nothing on its text path reads +0x62.

**Storage.** One bit, so bit 5 of +0x27 rather than a byte: Argon's +0x62 is Vintage on Carbon, and +0x27 is already split
on all three processors, so it follows Cutoff Scaling. Stock and older Iron records have the bit clear, so they load as
Semitones and `am_convert` needs no change (its mask drops the bit on a record without the layout bit).
- *ID.* Argon's 0xC2 is Spread here. 0xBF is free from panel to master only: master setter and getter, all 20 panel
  switches, the sequencer's lanes (0xC0 isn't free there). **From master to slave it is taken**: the slave's CC handler
  0x42B69C sends it to the mod wheel routine 0x42953C (CC 1 with the flag r2 = 1) and never to the setter, and the master
  sends it itself from 0x42B2CE and 0x42B404. So it stops at the master, and it's not in the multi's patch-ID bitmap.
- *Why not another ID.* Free in every dispatcher of all three processors (master setter, getter, CC handler, lanes, offset
  table; panel switches, forward table, records, offset table; slave CC handler, setter, offset table): only 0x4A, 0x61,
  0x7A, 0x7E and 0xC7. 0xC7 is past the end of the switches, and the others are MIDI CCs 74, 97, 122 and 126, which an
  external controller could then use to change the mode.
- *Master.* `am_cc_in` turns a panel edit of 0xBF into ID 0x34 with bit 5 of +0x27 changed, so the stock path stores it
  and sends it on, and the multi masks it per part as any ID 0x34 edit. Getter `ubfx`. There is no setter case: 0xBF never
  reaches the setter.
- *Slave.* `ar_setter`: bit 5 of ID 0x34 when the layout bit is set, into `ar_tune_mode`, for edits and patches alike. An
  unchanged ID 0x34 mid-note doesn't touch the audio or an LFO's phase: 0x41A4BC only works out the LFOs' rates again.
- *Panel.* `ap_setter` splits it off ID 0x34 into TUNE_MODE_RAM (0x2001FFF1, cleared at boot), with cases in the ID
  switches like Spread's. Record 0xBF after Fine in the Osc2 menu, `ap_format` names the values, NRPN 36:19 both ways.

**Pitch.** It can't go in `om_pitch`, which runs before the pitch setup 0x412594: osc 2's own pitch mod and Vintage are
applied after that, and "Osc Pitch"-style modulation would count twice. A stub at 0x412692, the setup's last multiply
(r4 = osc, r5 = state), gives the result to `om_final` before the setup's cap. Osc 1's pass notes the pitch per voice, and
osc 1 is always rendered first in a block; osc 2 in Ratios replaces its own. The drift walk still runs.
- *Spread.* Argon evaluates Drift once per voice, so its subs differ only by t0. A second instance is therefore the first
  instance's osc 1 pitch × `sub_ratio`, which needs no change to the render order or to Clocked Noise's case.
- *Hard and Wind Sync.* `om_pitch` skips the factor in Ratios and `om_final` applies it through the same `sync_ratio`, so
  the cap and `v->ratio` see the real pitch.

**Test new parameters through the link.** A first build sent 0xBF on to the slaves, so choosing Ratios set the
mod wheel to 1 and left `ar_tune_mode` at 0 (found on hardware), and in a Multi, 0xBF in the bitmap also kept the
master's own wheel sends to the focused part's slave. Emulation missed all of it: the tests called the slave's
setter directly, and "the master forwards it" stopped at the master's send. A new parameter has to be tested
through the slave's CC handler `0x42B800` with the bytes the master actually sends.

**Checked (emulation).**
- *Master to slave, chained:* the master's own sends (0x44027C, a patch applied first) fed to the slave's CC
  handler 0x42B800. Tune2 81, Tune1 64 / 76 / 52 / 100: osc 1 at 220 / 294 / 165 / 494 Hz, osc 2 at 330 / 440 /
  247 / 741 (×3/2 throughout; in Semitones osc 2 stays at 330), on Carbon, Cobalt, Argon and PWM types. In a
  Multi the edit reaches one slave as ID 0x34, and the master's wheel send reaches both.
- *Semitones:* the whole block is bit-identical to a build without the feature (264 cases).
- *Ratios:* all 128 Tunes × 4 voices within 5.6e-8 of the table; Fine; Osc1's Tune followed; a live osc 2 pitch
  route ignored; Spread 30, 64, 80, 112; Hard Sync at the expected factors, capped at 9500 Hz. Argon's voice
  function gives the same osc 2 / osc 1 and sub 1 / sub 0 ratios. Vintage follows the formula above but wasn't
  run on Argon.
- *Block deadline:* Semitones +0.02–0.03% of the task. Ratios at ×4 −0.3 to +1.4%, depending on what the higher
  pitch does to the oscillator: it asks for no more than Tune already could.

**Limits.** Going back to an older Iron or stock Carbon, a patch in Ratios plays as Semitones: its Tune2 then means
semitones. The patched MODALapp has it (`tune-mode`): see "Carbon editor: Spread and
Osc2 Tune Mode". The Argon import maps Argon's +0x62: see "Argon patch import".
