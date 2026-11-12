# Multi: 2-part multitimbral mode

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Multi: 2-part multitimbral mode on Carbon (`tools/iron.py`)

Carbon 1.1 addresses. The multi replaces the sequencer; `--no-multi` leaves it out.

**Voices (master).** 8 voice slots at 0x2043CF10, 0x18 bytes each: +0 note, +1 velocity, +8 u64 start
time, +0x10 0xFF = free, +0x11 source. Voice v plays on slave channel `[0,4,1,5,2,6,3,7][v]` (table
0x480494), so even voices sound on slave 1 (channels 0–3) and odd voices on slave 2 (4–7). Slots 8–15 are
the polychain partner's.
- Voice mode 0x20403384 (0 Mono, 1 Poly, 2–4 Unison 2/4/8, 5–6 Stack 2/4) is set by 0x42C654(Voice Mode
  value; value/16 picks the mode). Stack count 0x20403385, polyphony 0x2040337C (8; 16 with polychain).
- Note on 0x4367BC(note, vel, source, voice, x): voice > 0x10 means allocate (oldest free voice, else the
  oldest, stepping by the stack count). Note off 0x42B480 (same arguments) releases the newest voice that
  plays the note; voice 0x10 releases nothing and only passes the note to MIDI out.
- Spread cap: with Spread on (+0x63, or a mod slot to destination 60), `multi_note_on` picks the voice itself
  for an allocating note in Poly and Stack 2 at polyphony 8, with stock's policy over voices 0–5 (`spread_voice`),
  and a multi's Poly part with Spread over its first 3 (`pick_voice`). Stack 4, Mono, Unison and polychain are left
  as stock. Why: `notes/slave-cpu.md`, "Spread and the block deadline". Checked in emulation: Poly and Stack 2 give
  the same link messages and voice table as stock's own allocator with 0x2040337C set to 6 (random playing, Spread
  set, modulated, both ranges), Spread 0 and the other modes the same as without the cap. `--no-multi` has no cap.
- Mono and Unison don't use that allocation. They keep one stack of held notes (32 × note, vel, source at
  0x20445A94, top index 0x20403380, index per note 0x204032FC) and play the top on voice 0 up, with a note
  on and no note off, so the slave treats it as legato. With Glide Off (0x3F) note on sends the note off
  first, which makes it retrigger. Releasing the top note goes back to the one under it, without a retrigger;
  with Glide Off it resends the top even when that hasn't changed.
- Channels for a note: Mono 0 (flags 1); Unison 2 0 and 4 (flags 1, 2); Unison 4 0xD, Unison 8 0xF (flags 3);
  Poly the voice's channel (flags 3); Stack 2 the channels of voices v, v + 1 (flags 1, 2); Stack 4 0xD or
  0xE (flags 3). On a slave 0xD is voices 0–1, 0xE 2–3, 0xF all four: the same per-voice code unrolled, for
  note on, note off and pressure. 0x42AC84(on, ch, note, vel, flags) sends these. With a stack count over 1,
  0x426910 can turn on its queue, flushed at the block tick by 0x42ACEC, so the slaves start together.
- Each slave has its own Voice Mode and Glide: patch receive runs the setter for every byte, and ID 9 sets
  0x2040332C (1 for Poly and Stack, 0 for Mono and Unison) and 0x2040332D (stack count, used only by the
  chord tracking). It alone decides glide and envelope per voice: on a held voice it glides and leaves the
  envelope alone; on a free voice Legato n (< 0x3F) snaps and Auto n (> 0x3F) glides, and both gate. In
  Poly and Stack only Auto glides.
- Sustain: 0x437890(value). Key ups go to a list (0x4378BC); pedal up calls note off for each in Poly and
  Stack, and release all in Mono and Unison. The master's mix centres Mono (Voice Width counts as 0), and
  0x4280B4's Patch Gain curve depends on the mode. 0x204213D4, added to Mono's notes, is never written.
- Link senders (router 0x42AAC8(cin, msg, flags); flags bit 0 slave 1, bit 1 slave 2, bit 2 panel): note on
  0x42AC34(ch, note, vel, flags), note off 0x42AC5C(ch, note, flags), parameter 0x42AF48(ch, id, val, flags)
  (status 0xB0 + ch), pressure 0x42B084, pitch bend 0x42B1E4, realtime 0x42D918, SysEx 0x42D940(msg, len,
  flags).

**Parameters and patches (master).** The panel sends `B0 id val` (8-bit IDs). 0x44027C(port, msg) applies it
with setter 0x43014C(id, val, 0), then forwards it to both slaves (0x42AF48(0, …, 1) and (4, …, 2)).
- Patch apply 0x440980(record) calls setter(id, val, 1) for every byte (no forwarding). The caller then sends
  the whole record as `F0 00 21 07 1D 02 bank slot <128> F7` with 0x42F8D4(record or NULL = edit buffer,
  bank, slot, flags), flags 7 = both slaves and the panel. 0x42F878 packs the edit buffer into a record.
- 0x42A9A4(bank, slot, out, name, kind) builds a name message: `F0 00 21 07 1D <03 patch | 11 sequence>
  bank slot len name F7`.
- EEPROM: blocking read 0x412FA4(addr, buf, len). The interrupt-driven queue (0x413114, completion in the
  TWIHS0 handler 0x440C04) holds 0x2041FCA0 set while it runs.
- Current patch: bank 0x20408E30, slot 0x20408E49, name 0x20408E38 (16 B). Current sequence 0x20408E5D,
  name 0x20408E4C.

**Sequence storage (master).** 100 slots at 0x49C000 + n·0x1000: 0xC00 bytes of events, then a 0x213-byte
header (4 lanes × 0x83 from RAM 0x204455A0 + 0x8E·lane, then 7 global bytes; packed by 0x42FC14). Names are
in EEPROM 0x11942 + 16·n; the last sequence number is at EEPROM 0x11F82.
- Save 0x43E874(n, build) copies flash block n/2 (8 KB) to RAM 0x2045D000. If `build` is set, it builds the
  4 KB image at 0x2045F000 with 0x42F954. It then erases and rewrites the block. 0x43EAC8(n, name, build)
  also writes the name. Slot 99's half of its block is the settings page 0x4FF000, so saving slot 99 would
  overwrite the settings.
- Load 0x4400C0(n) → 0x43F8CC(n) (flash → RAM). Callers: CC 0xAB (the panel's Load Seq), the panel's "#"
  message (0x4406B4), boot (0x4433B8), a patch's Linked Sequence (end of 0x440980) and a deferred retry
  (0x440848). Init 0x43BCF8 (SysEx `1C 01`). Factory reset writes slots 0–29 from flash 0x45D148 and inits
  30–98.

**Panel.** Menus are 60-byte slots of record indices at 0x44BA50 + 60·n (.data image). Menu 27 is
Load/Save/Init Seq, 28 the sequencer menu, and the patch file menu (Load/Save/Init/Randomise Patch,
Linked Sequence) sits at 0x44BA14. Group titles: 0x447FDC + 25·group (Seq is group 0x1B).
- Menu table 0x447D1C (.rodata), 6 bytes per menu, indexed from the patch file menu at 0x44BA14 (entry 0),
  so menu n above is entry n + 1: display type (u8), the record shown on arriving at the menu (u16 at +2), flag (u8 at +4).
  Section navigation 0x420278(delta) steps the menu index (0x2000790B, clamped 0–35) and calls go-to-record
  0x41F1FC with that record. The sequencer menu's entry (0x447DCA) names Play (186), so the tool sets it to
  the first Multi record (267); without that, arriving at the Multi menu shows Play until the encoder scrolls.
- Encoder on the current record (0x20000674): 0x42CDD0(delta). For an ordinary parameter it ends with
  setter 0x426D2C(id, val, 0), MIDI out 0x42542C(ch, id, val, 3) and 0x425EE4(id, val), which queues the value
  for the master (values 0x20006B18[id], list 0x2000026C, sent by 0x425654 as `B0 id val`). Then
  0x41EBE0(record) requests a redraw.
- Value text: 0x41BB4C(record, value, out). The item draw 0x421428 calls it for any record outside its
  special ranges.
- Values from the master arrive in 0x428FF4(ch, msg, source), which ends in setter 0x426D2C(id, val,
  source == 3).
- Caches: patch names 0x20007910 (500 × 17 B), sequence names 0x20009A58 (× 17 B). Note names 0x44846C
  (3 B each, shown as `%s%d` with octave note/12 − 1).

**What the tool builds.**
- Panel records 267–275 (Multi, Part, Patch A, Patch B, Mode, Split Note, Split Velo, FX, Arp Part) replace
  menu 28. Link IDs: 0xD0 Part, 0xD1/0xD2 Patch A hi/lo, 0xD3/0xD4 Patch B hi/lo, 0xD5 Mode, 0xD6 Split Note,
  0xD7 Split Velo, 0xD8 FX, 0xD9 Multi (on/off), 0xDC Arp Part (0xDA / 0xDB are the oscillator types' bit 7).
  No stock master, slave or panel code uses them, and they lie above the ID switches' range (≤ 0xC6), so no
  MIDI CC maps to them. The panel keeps their values at 0x2001FF00.
- A multi is the first 13 bytes of its sequence slot: "MLT1", Patch A, Patch B (u16 each), mode, split note,
  split velocity, FX part (0 in multis saved before FX existed), Arp Part (0xFF in multis saved before it,
  loaded as Both). Loading anything else (a stock sequence,
  an empty slot) is refused: the master changes nothing and only resends the current fields, whose last
  value (Multi) clears the panel's load pending flag. Init Seq sets the default multi (A 0, B 1, Stack,
  C4, 64, FX A); Save Seq then writes it with the magic.
- Multi on/off (0xD9): the other fields only store their value while the multi is off. On runs the same
  activation as a multi load (both parts with stock apply). Off packs the edited part with its own FX
  (multi_pack), runs stock apply on it and sends it to both slaves (0x42F8D4 flags 3) and the panel. A
  multi load sends 0xD9 = 1 to the panel with the other fields; a patch apply that ends the multi sends
  0xD9 = 0. On keeps the Arp Status: the glue writes the edit buffer's byte 0x2C (ID 0x3A) into the arp
  part's record before it is applied, so a patch with the arp on doesn't start it (Load Multi still takes the
  patches' own). Off applies the edited part with its own arp settings but the current Arp Status.
- Part switch and patch changes without a cut: stock apply 0x440980 starts with 0x42C0BC (releases every
  voice), the mod reset 0x43BFFC and the FX reset 0x426B24, and its Arp Status setter (ID 0x3A) calls
  0x42C77C(1,1,1,0), which releases keyboard/MIDI voices; turning a latched arp off runs 0x4377CC, which
  calls 0x42C0BC. The other patch setters (direct path, flag 1) only update master state and send nothing.
  soft_apply runs setter(id, val, 1) for the bytes that differ, in offset order and with apply's
  0x20417C60/0x4531E8 mask. It skips the FX and arp bytes and re-adds the mod slots (0x43BFFC, then 0x42DDC4
  per slot) only when they differ. In emulation it leaves the edit buffer exactly as stock apply does outside
  those bytes. Loading a multi still uses stock apply.
- Arp settings: Status, Octave, Direction, Division, Swing (+0x2C–+0x30, IDs 0x3A–0x3D, 0x4E) and Gate (+0x5C,
  0x35). The arp engine 0x437E6C stores each in the edit buffer. They are handled like the FX bytes: the edit
  buffer always holds the arp part's (Arp Part's part, A for Both), the glue copies them to that part's buffer
  before replacing them, show_part shows them, and multi_pack puts the edited part's own back. Part switches
  don't touch them. Changing Arp Part, or the arp part's patch, sets them from that part through setter(id,
  val, 1). For Arp Status that is the stock case 0x430CB0: with [0x20420573] set it releases key, arp and
  sequencer voices (0x42C77C(1,1,1,0)), runs the arp engine, then with the value ≤ 0x3E and the sustain flag
  set calls 0x4377CC. The release is needed: with Arp Status on, a key up sends no note off, so a key held
  across the arp turning on would stay sounding. The arp engine alone (what soft_apply used to call on Part
  switches) skips it.
- Arp Part (Both, A, B): which part the arpeggiator plays. Both is stock: the arpeggiator takes every key and
  its notes are routed like keys. With A or B, only the keys the mode routes to that part reach the
  arpeggiator, its notes play on that part wherever the mode would send them (octaves across the split
  included), and the other part's keys play it directly. In Stack a key is arpeggiated on one part and held
  on the other.
  - Stock key handler 0x434F90(ch, msg, source): a key down calls arp add 0x4381A8(note, vel, x), alone while
    Arp Status (edit buffer +0x2C) is on and after its own note on otherwise; a key up calls arp remove
    0x436700(note, 0), or with the sustain flag 0x20420689 set, the sustain list 0x4378BC(note, source), whose
    entries leave the arpeggiator at pedal up through 0x437794(note). The arpeggiator's tick 0x437FB0 plays
    through 0x436288(on, note, vel, x, flag): note on 0x4367BC and note off 0x4348A0 → 0x42B480, both with
    source 2; its sounding notes are the 8 bytes at 0x20400208. Keys arrive with source 1.
  - The glue hooks arp add and remove and repoints the literals of 0x437794 (0x437888, 0x43792C), of the key
    handler's sustain list call (0x4352CC) and of its sustain setter calls (0x435294). It keeps a flag byte
    per key: played directly, not in the arpeggiator, down and in the arpeggiator. The note hooks send
    source 2 to the arpeggiator's part.
  - Chord Latch (0x20420688, with the sustain flag held on): stock drops the latched chord when a key goes
    down with none held (0x204170C8), by sustain off then on. Here the other part's keys end at key up, don't
    drop the chord, and don't count as held when one of the arpeggiator's keys starts a new chord. A real
    pedal sustains the other part's keys as usual.
  - Changing Arp Part ends the directly played keys and the arpeggiator's sounding notes first, then loads
    the new arp part's settings (above).
  - Limit: the other part's keys aren't sent to MIDI out while Arp Status is on (stock sends keys there only
    with it off; the arpeggiator's notes go out as before).
  - Checked in emulation only (`local_tools/tarp*.py`: the real key handler and arpeggiator tick on the
    patched master, link bytes captured): the cases above in all four modes, with a build without the
    setting as the failing control (18 of the checks fail on it); Both gives the same link bytes as that
    build over 40 random runs (27,352 messages); 96 random runs with A / B, pedal, latch, Arp Status and
    setting changes leave no note sounding; the stored byte and old multis; on the panel the record, encoder,
    value text and a value from the master. Not run: the NRPN stubs for 37:12, and the app's menu (the app
    builds). **Not yet tried on hardware.**
  - Arp settings (`local_tools/tarp_params.py`, emulation): Part switches keep them and the panel is shown
    them, edits go to the arp part, Arp Part changes, a patch change of either part, the save-patch pack and
    Multi off; the build before it (22ba5a5) fails 15 of the 16 checks. `tarp_stress.py` with OPT=P (Part
    switches mid-play, Arp Part Both / A / B): 0 of 96 runs with Arp Status changed or notes left sounding,
    where 22ba5a5 fails nearly all of them.
- The FX run on the master only. The slaves render voices; the master's audio block 0x42876C mixes the 8
  voice streams (128 floats each from 0x2045B800; the first four average to one side and the last four to
  the other, blended by Voice Width +0x5E), then runs the three FX slots (types 0x20400705–707, one state
  object per type) and drives the codec over SSC. The FX state is computed from the edit buffer's FX bytes
  by the setter (type 0x43CF48(slot, type), parameters 0x426B54(slot, n), FX Mode 0x41D4F4).
- Patch Gain (+0x39, ID 0x77) is a master gain on the mix: its setter case (0x43171C) stores the byte and
  calls 0x4280B4, which computes the float at 0x204008CC from it, the voice mode (0x20403384) and
  0x2040E517 (clamped to 0–9.5). The slave setter ignores ID 0x77 (default case). So in a multi it can only
  come from one part; the glue handles it as an FX byte, so it follows the FX part.
- FX part: the edit buffer's FX bytes (+0x29, +0x39 Patch Gain, +0x3A–+0x4F) always hold the FX part's FX. They are re-run the
  way patch apply does: FX reset 0x426B24, then setter 0x43014C(id, val, 1) in offset order. The glue
  copies the edit buffer's FX to the FX part's buffer before replacing them. The save-patch pack
  (literal 0x43E6BC → multi_pack) puts the edited part's own FX back. The patch dumps that send the edit
  buffer (0x42F8D4 with a null record) still carry the FX part's FX.
- Play turns the multi on or off: the press handler 0x432B78's case 21 (Play) reaches the sequencer
  start/stop at 0x432C08 for a plain press, or Patch+Play when [0x20000208] != 2; the tool puts
  `bl mp_play ; b 0x432C34` there. mp_play flips Multi and queues 0xD9. Play with button 20 held (UI+8;
  Arp Status on) and Patch+Play when [0x20000208] == 2 (0x433432) keep their stock code.
- Record switches Part. Case 22 (Record) returns at once when [0x20000208] == 2. Otherwise, with button 20
  held it sets ID 0x47 (0x433400), with Patch held it goes to 0x433432, with Shift held it does nothing, and
  else it turns seq Record on or off at 0x432F6A (setter 0x426D2C(0x48, 0 or 127), then 0x42542C and a popup).
  On press, with Shift held and [0x20000208] == 2, case 21 does the same seq Record toggle at 0x4331D6.
  The tool puts `bl mp_record ; b 0x432C34` at both. mp_record flips Part and queues 0xD0. Shift+Play with
  [0x20000208] != 2 still ends at the stock test before 0x4331D6, doing nothing. So [0x20000208] == 2 is
  the 8M, which has no Record button and uses Shift+Play for Record. The
  release of Record (case 22 at 0x433B5C) is untouched: with button 20 held it clears ID 0x47, with Shift
  it toggles seq lane 3's Status, as before.
- Shift+Play's release: on release (0x433674, case 21 at 0x4336C6), with Shift held, [0x20000208] != 2,
  button 20 not held, [0x200050B1] == 0 and [0x2000CBA8+0x84] != 0xFE, it toggles seq lane 2's Status
  (0x2000016C+1 into ID 0x44, records 169–172) and shows record 170; the tool puts `b 0x43373E` at
  0x4336EE. [0x20000208] is 1 in .data and selects one of two button maps in 0x432AC4 (0x4434A0 /
  0x443504), so it looks like a panel hardware variant.
- Load Multi (the stock Load Seq, record 166): the enter handler 0x42C00C calls 0x425D58, which sends NRPN
  35:0 (CC 99/98/38/6 through 0x425BA8; the master's NRPN parser 0x44079C passes it to 0x4406B4, whose
  "#" case calls the literal at 0x440794, multi_load_cmd) and sets the panel's sequence load pending flag
  0x20005EBF. While it is set, the handler ignores Load Seq. The flag is also set by setter ID 0xAB
  (0x42709A) and by a patch from the master whose Linked Sequence (+0x5F) is 0–99 (patch receive 0x428D34, at
  0x428D84). Only the end of the master's sequence dump clears it (0x428962). The stock load sends the name,
  CCs 0x44/0x43/0xA7–0xAA and that dump (0xC00 events + 0x213 header). The multi master sends the name and the
  multi values instead, which would block Load Multi after one load, or from boot when the current
  patch has a Linked Sequence. So mp_setter clears the flag when Multi (0xD9) comes from the master, the
  last value of every load answer, and the tool branches past the Linked Sequence test (`b 0x428D98`). The
  name message (0x4307C6) still sees the flag set, so the panel records the loaded multi's number. Its
  "loaded" popup also needs [0x2000A10B] = 1, and no code was found that sets it.
- LEDs: 0x4163E4(led, mode) sets one (mode 0 off, 1–3 on, 4–6 blink; state at 0x2000D5F0 + 16·led: +0
  mode, +1 lit, +8 blink time). The Play LED is 0x15; the stock refresh 0x41660C sets it from the
  sequencer state (0x2000A117). mp_led hooks 0x4163E4 and replaces the mode for LED 0x15 with Multi
  (1 or 0), so every stock write to it shows Multi; the glue also sets it whenever Multi changes (the
  encoder, Play, a value from the master).
- Master glue RAM 0x20454000. Hooks and repointed literals: `CarbonMaster.HOOKS` / `LITERALS` in the tool.
- Editors (MODALapp): the multi settings travel as NRPN 37:n = link ID 0xD0 + n, n = 0–9 and 12 (MSB 37 is
  outside the stock decoder's 32–36). Out: the panel glue calls 0x42542C([0x20006C18] channel, id, value, 1), what the answer to
  `64 01 03` uses for its values (flag 1: 0x415784(0xB, msg) per CC, gated by [0x2000A3A4]), with the NRPN
  encoder stub extended to 0xD0–0xD9 and 0xDC -> 37:0–9 and 37:12: from the encoder and Play, from values the master sends (setter
  flag 1) and after that answer (literal 0x430700 of its last call, 0x4211C8(msg, len), points at mp_dump).
  Values from MIDI in (setter flag 0) aren't echoed. Not the per-ID table 0x44568C: it only matters while
  [0x200074EA] is set, which is normally 0 (it is compared with counts elsewhere, not an editor flag), and its
  output 0x424F68 queues CCs with status (r0 − 0x50), B8 for the r0 = 8 it gets there; a build that
  sent through it reached the app with nothing. The table is also 0xC8 bytes, followed by a 4-byte table and
  the 17-byte name table 0x445758. In: the NRPN decoder stub maps 37:0–9 and 37:12 to 0xD0–0xD9 and 0xDC; the stock MIDI-in
  handler (0x428E0C) then runs setter(id, value, 0) and forwards `B0 id value` to the master
  (0x41F134(0xB, msg)). Its parameter popup (0x42012C(0, id, 1)) searches only the 265 stock records, so it
  shows nothing for them.
- Status: the multi has been played on hardware (the stuck notes below were found there). Checked in emulation
  (unicorn): multi load, note routing in all four modes, edit masking per part, part switch, patch change,
  leaving the multi, boot, the slot 99 guard, the FX part and Patch Gain, Multi on/off with the Arp Status kept;
  on the panel the encoder, value text, values from the master (no echo), Play, Record and Shift+Play with
  0x20000208 = 1 and 2, and the Play LED.
- Voice modes: each part keeps its patch's Voice Mode, within the 4 voices of its slave. The master's mode
  stays Poly (multi_voice_mode), because too much stock code reads it: release all, release by source,
  sustain and pressure then walk the voice table, which the glue keeps true in every mode. A Poly part
  takes the stock path as before
  (the same bytes as without per-part modes). The others send from the glue with 0x42AC84, only to the part's slave
  and only messages stock sends in that slave's mode, so a note starts on its voices together:

  | Voice Mode | Voices per note | Notes at once | Channels on the part's slave |
  |---|---|---|---|
  | Mono | 1 | 1, with a stack of held notes | 0 (B: 4) |
  | Unison 2 | 2 | 1, with the stack | 0xD |
  | Unison 4, Unison 8 | 4 | 1, with the stack | 0xF |
  | Stack 2 | 2 | 2 | 0xD or 0xE |
  | Stack 4 | 4 | 1 | 0xD and 0xE |

  Each part has its own 32-note stack, which does what stock's does; Glide Off is read from the part's own
  patch (the edit buffer for the edited part, its part_buf otherwise). Glide and Legato need nothing else,
  since the slave has the part's patch. Stock's release all empties the voice table under a stack, so a stack
  whose voices are free counts as empty; otherwise a key up after a panic would bring a note back. Changing a
  part's Voice Mode, by editing it or by a patch with another one, releases that part only, as the slave
  resets its voices then. Switching Part changes nothing. A note off goes to both parts in Stack, otherwise to
  the part of the newest voice with the note, or the one holding it silently in its stack.
- Checked in emulation, the real patched master with its link bytes captured: the same key sequences as stock's
  own modes at Glide Off, Legato and Auto give the same notes on the same number of voices on either part (294
  runs). Random playing on all 49 pairs of modes in the 4 multi modes (23,520 events) keeps the voice table equal
  to what the slaves were told, with no stuck notes. Those bytes fed to two Iron slaves, with Carbon and Cobalt
  patches: the voices render bit for bit what stock's mode renders on them, in Mono, Unison 2/4/8 and Stack 2/4.
  Pitch itself wasn't measured (the partial boot leaves the table empty).
- Lost note offs (slave): a note on for a voice that is still sounding puts its envelopes in state 1
  (+0x1C; start 0x41E9C4), a one-block fade that runs into the attack, and release 0x41EBC4 does nothing in
  states 1 and 5. So a note on and its note off inside one block (2.7 ms) on a ringing voice leave the note
  playing. A part's 4 voices make that easy to hit with doubled notes (on, off, on at one tick): with one voice
  held the other 3 rotate out of step and the on/off pair lands on the last release tail. `late_release`
  (`oscmod_glue.c`, from the block hook) releases a voice that the note handler marked as released (+0x11 = 1
  in the voice table 0x20413508) while its amp envelope 0x2042F930 is in states 2-4. Checked in emulation
  with the envelope init 0x41E838 run (it sets the fade rate +0x10). **Not yet tried on hardware.** See
  `BUG_MULTI_STUCK_NOTES.md`.
- Limits: Unison 8 plays 4 voices, Stack 4 one note at a time, and polychain voices 8–15 stay unused. A Mono
  part isn't centred as stock Mono is: like any part it sits on its slave's side as far as Voice Width says.
  Patch Gain keeps Poly's curve. Both are single settings on the mix. Multi mode Stack sends two copies of a
  note to MIDI out, as before. Master-level settings other than the FX, Patch Gain and the arp settings (Voice
  Width, …) follow the edit buffer, so they come from the part chosen by Part. The sequencer engine is still
  there without a menu; at boot it is initialised instead of loaded.
  Part edits live in RAM until saved with Save Patch.
