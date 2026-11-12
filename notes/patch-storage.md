# Patch storage, Iron's patch layout, mod matrix

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Patch storage (all three masters)

**Where:** a 128 KB I2C EEPROM on the master's TWIHS0 (0x40018000). It's a 24M01-style part: 7-bit address
`0x50 | A16`, two address bytes and 256-byte pages. Primitives (Argon 3.2): read byte 0x412F40, read buffer
0x412F98, write byte 0x412FE0, write page 0x41363C, plus a write helper 0x4133AC. The constants below are
the same in all three masters, so the EEPROM layout is shared.

| EEPROM range | Contents |
|---|---|
| 0x00000–0x0F9FF | **500 patches × 128 B**, address = `idx << 7`, `idx = bank·100 + slot` (5 banks × 100) |
| 0x0FA00–0x1193F | 500 patch names × 16 B, `(idx + 0xFA0) << 4` |
| 0x11940–0x12FFC | other tables and settings (16-B records at 0x11942 + 16·n and 0x1281B + 16·n, a block at 0x11F83, single bytes 0x12E5B–0x12E9A, 0x12F00–0x12FFC). Not mapped further |
| 0x13000–0x1FFFA | **no references found: ~52 KB apparently unused** |
| 0x1FFFB–0x1FFFF | flag and version bytes |

The factory reset rewrites only 0x11942–0x11F81 of the EEPROM (from a table in flash). It doesn't touch the
patches.

**Save path** (Argon 0x438A1A): 0x42AF7C copies the 128-byte edit buffer, **masking every byte with
0x7F**, then writes it to `idx << 7` and the name to `(idx + 0xFA0) << 4`. So each byte carries 7 bits.
Edit buffer: master RAM 0x2043A088 (Argon) / 0x2043A028 (Cobalt) / 0x2043B9E4 (Carbon). The slave keeps a
copy with the **same offsets** (Carbon slave: 0x20413134; its setter switch is at 0x42972E). The panel has
its own copy as well.

**Mapping method:** parameter IDs come from the panel tables (Argon @ 0x453374, Cobalt @ 0x4483CC, Carbon
@ 0x449234; 32-byte records `01 00 id16 min max f6 f7 grp name`). When `max` < `min`, the record is a bit
field: `min` is the bit position. The ID → offset mapping comes from each master's parameter setter
(`tbh` switch: Argon 0x42B8F4, Cobalt 0x43129C, Carbon 0x43183E) and getter (Argon 0x4384A4, Cobalt
0x43DECE, Carbon 0x43DFE2).

**Layout.** Bytes are the same in all three models unless a column says otherwise. Format: name (panel ID, range).

| Offset | Argon 3.2 | Cobalt 2.1 | Carbon 1.1 |
|---|---|---|---|
| +00, +01 | Glide (0x05), Voice Mode (0x09) | = | = |
| +02 | Distortion (0x0C) | Free Run (0xC3, 0–1) | Free Run (0xC3, 0–1) |
| +03, +04 | Osc1 Tune, Fine (0x0E, 0x0F) | = | = |
| +05 | Voice Drift (0x97) | Drift (0x97) | Drift (0x97) |
| **+06, +07** | **Osc1/2 Wave** (0x10/0x11) | **Osc1/2 Param A** (0x10/0x11) | **Osc1/2 Contour** (0x10/0x11) |
| +08 | Mix (0x12) | Mix (0x12) | XMod (0x12) |
| **+09, +0A** | OscMod, Spread (0x13/0x14, shared) | **Osc1/2 Param B** (0x13/0x14) | Osc1/2 Level (0x13/0x14) |
| +0B | Osc Mode (0x15, 0–112) | LFO3 Depth (0x0D) | LFO3 Depth (0x0D) |
| +0C–+16 | FEG ADSR, AEG ADSR, Osc2 Tune/Fine, FEG Amount | = | = |
| +17–+19 | Filter Morph / Cutoff / Reso (0x21–0x23) | = | Warp / Cutoff / Reso |
| +1A–+26 | LFO1 Rate, Depth, AEG Amt, LFO1 Shape (+1D), Octave, MEG ADSR, LFO2 Rate, Depth, MEG Amt, LFO2 Shape (+26) | = (shape max 108) | = (shape max 126) |
| +27 | LFO1 Sync (0x34) | LFO1/2/3 Sync, bits 0/1/2 (0x34) | same as Cobalt |
| +28 | LFO2 Sync (0x36) | LFO3 Mode (0x36, 0–84) | LFO1/2/3 Mode, 2 bits each at bits 0/2/4 (0x36) |
| +29 | FX Clock Sync (0x37) | = | = |
| +2A, +2B | LFO1/2 Mode (0x38/0x39, 0–84) | = | **LFO1/2 Transform** (0x38/0x39) |
| +2C–+30 | Arp Status, Octave (0–3), Direction (0–14), Division (0–15), Swing | = | = |
| **+31, +32** | **Osc1/2 Bank** (0x3E 0–35, 0x3F 0–126) | **Osc1/2 Alg** (0x3E/0x3F, 0–39) | **Osc1/2 Core** (0x3E/0x3F, 0–55) |
| +33 | Filter Type (0x2A, 0–7) | 0–30 | 0–33 |
| +34–+36 | FEG/AEG/MEG Type (0x50–0x52, 0–7) | = | = |
| +37, +38, +39 | Out Level (0x49), Chord Invert (0xBD, 0–36), Patch Gain (0x77) | = | = |
| +3A–+4F | FX Mode (0x29, 0–2), then 3 × FX {Type 0–26, A–F} (0x80–0x94) | = | = |
| +50–+5C | Note/Velo/AftT/Expr Depth, X+/X−/Y+/Y− Depth, Note>Cutoff, Y+>LFO1, AftT>Cutoff, Velo>AEG, Arp Gate | = | = |
| +5D | Pitch Bend (0x99) | = | = |
| +5E, +5F | **Osc1/2 WavMod** (0x03/0x0D, 0–32) | Voice Width (0x98), Linked Sequence (0xB6) | same as Cobalt |
| +60, +61 | Voice Width (0x98), Linked Sequence (0xB6) | LFO3 Rate (0x03), Shape (0x15) | same as Cobalt |
| +62 | Osc2 Tune Mode (0xC2, 0–1) | Vintage (0xC4) | Vintage (0xC4) |
| +63 | Free Run (0xC3) | Cutoff Scaling (0xC5, 0–2) | Cutoff Scaling (0xC5, 0–1) |
| +64 | Vintage (0xC4) | **unused** | LFO3 Transform (0x0C) |
| +65 | Cutoff Scaling (0xC5) | **unused** | XCore (0xC6, 0–5) |
| **+66** | **unused** | **unused** | **unused** |
| **+67** | **free**: ID 0xB7 is written by the master setter only, never read | = | = |
| +68–+7F | mod matrix: 8 slots × 3 bytes (Source/Dest/Depth, IDs 0x58–0x73) | = | = |

- **Iron** changes Carbon's layout in a few places: see "Iron's patch layout" below.
- **+0x66 and +0x67 are unused by all three stock firmwares** (Iron's Param B). Checked on Carbon 1.1; Argon and
  Cobalt have the same setter case.
  - +0x66: no master or slave code reads or writes it through the edit-buffer base. It is still saved, so stock
    patches hold 0 there. The stock offset → ID table has 0 for it (skipped on load).
  - +0x67, master: the only writer is the setter case for ID 0xB7 (Carbon 0x432022: `strb r6,[r3,#0x67]`, then
    return). The getter returns 0 for 0xB7, and no code reads +0x67. The other `[#0x67]` hits are whole-record
    byte copies (0x41CD5E, 0x41CDE6…) or other structs.
  - +0x67, slave: the setter ignores 0xB7 (default case). Nothing accesses +0x67.
  - +0x67, panel: none of the 265 parameter records (flash 0x449234, copied to RAM 0x20000678 as `.data` from
    0x448BBC) has ID 0xB7, so the panel never sends it. The panel's own patch copy (0x2000D528, same offsets)
    gets +0x67 from incoming patch dumps (0x43083C, 0x430F16), but nothing reads it there.
  - Don't confuse ID 0xB7 with panel *record index* #0xB7, "Loop" (Seq Loop), whose parameter ID is **0x47**.
    Its handler 0x42CAF6 cycles a 0–2 state (0x2000A10E: Off / "Start point set" / On) and sends `B0 47 vv` to
    the master and CC 71 to MIDI out; the master's setter case 0x47 (0x431C1A → 0x432DA8) only changes
    sequencer state in RAM and sends ID 0x48 (Record) back. The edit buffer isn't touched.
  - Master patch load (0x4409C2) applies the record through the setter using the offset → ID table at
    0x452EE8. The mutate loop (0x43E724, per-offset mode table 0x452F68) has mode 0 for +0x66/+0x67, so
    Randomise Patch leaves them alone.
  - All 300 Carbon factory patches have +0x66 = +0x67 = 0 ("Carbon Factory Set V1, May 24"). An old user patch
    might hold junk at +0x67 if something external ever reached ID 0xB7 (the master's MIDI-in map wasn't traced).
- **SysEx patch dump** (from the factory set): `F0 00 21 07 1D 02 <bank> <slot> <128 raw bytes> F7`, 137 bytes,
  bank = n / 100, slot = n % 100, no name. The record goes out unchanged, so +0x66/+0x67 travel with dumps
  without a format change.
- Audio In → FX (0x95), XY Lock (0x9A) and Audio In Volume (0x53) are global RAM variables, not patch
  bytes, even though the same setter handles them.
- Modal already bit-packs in Cobalt/Carbon (+0x27, +0x28), and the panel record format supports bit fields.
  Many bytes have spare high bits: +0x02 and +0x63 (0–1), the EG types (0–7), FX Mode (0–2), Arp
  Octave/Direction/Division, and XCore (0–5). Using them means masking in every master, slave and panel
  reader of that byte.

## Iron's patch layout

Iron keeps the 128-byte, 7-bit record and changes Carbon's layout in these places:

| Offset | Carbon 1.1 | Iron |
|---|---|---|
| +0x02 | Free Run | Distortion (ID 0xC1), for the Argon filters |
| +0x27 | LFO1/2/3 Sync, bits 0–2 | bits 0–2 the Syncs (ID 0x34), bit 3 Cutoff Scaling (ID 0xC5), bit 4 the **layout bit**, bit 5 Osc2 Tune Mode (ID 0xBF), bit 6 free |
| +0x31, +0x32 | Osc1/2 Core, 0–55 | the oscillator type's bits 0–6 |
| +0x63 | Cutoff Scaling | Spread (ID 0xC2) |
| +0x65 | XCore, 0–5 | bits 0–3 XCore 0–11, bit 4 Osc1 type bit 7, bit 5 Osc2 type bit 7, bit 6 Free Run (ID 0xC3) |
| +0x66, +0x67 | unused | Osc1/2 Param B (IDs 0xB4, 0xB7) |

**Oscillator types** are one flat list: 0–55 Carbon's Cores, 56–95 Cobalt's algorithms 0–39, 96–131 Argon's banks
0–35, 132–135 PWM, Clocked Noise, Sine Noise and Square Noise. 136–255 are free (custom banks). Carbon patches
keep their numbers.
- The type can't simply be 8 bits wide: patch bytes are saved masked to 0x7F, dumps are SysEx, and panel → master
  → slave send `B0 id val`. So bit 7 lives in +0x65 and travels as link IDs 0xDA / 0xDB (Osc1 / Osc2), sent before
  the type ID; the type setter does the load using the stored bit. External CC 62/63 select 0–127 (the panel
  clears bit 7); the full range is NRPN 36:15 / 36:16.
- Parameter 1 is +0x06/+0x07 on every engine (Contour / Param A / Wave). Parameter 2 (Cobalt's Param B, Argon's
  WavMod as `B·33 >> 7`) is Param B. Carbon's XMod (+0x08) and Levels (+0x09/+0x0A) stay; Cobalt's and Argon's Mix
  have no byte and become Levels on import.
- Readers of +0x65 must mask. The Carbon slave reads it at 0x41F072, 0x41F492, 0x4298DE, 0x42AE16 and 0x42B358,
  and the types at 0x42A1B4/D4, 0x42AE98/9E and 0x42B456/5C.

**The layout bit** says a saved record is in Iron's layout. Stock patches, and those from Iron builds older than
the bit, have it clear and are converted when they are applied. A value test alone can't work: Spread 1 and a
stock Cutoff Scaling on are both +0x63 = 1. Spread got a whole byte because that needs no masked readers, and the
offset → ID tables, the panel's cases and patch dumps treat it like any parameter. +0x63 was the byte to free
because it carries one bit in stock (0 in 232 of the 300 factory patches, 1 in 68); +0x5F (Linked Sequence) is
127 in 270 of them, and +0x66/+0x67 were the only constant ones.

**Only saved records changed.** The panel's and the slaves' RAM copies keep Cutoff Scaling at their own +0x63, so
their 26 accesses (19 panel, 7 slave, filters included) are untouched, and their +0x27 keeps only the Syncs.
This means Spread needs another home in those two copies (a glue variable on the slave, a RAM byte on the panel).
- *Master.*
  - `am_convert` (argon_master.c): a record without the layout bit gets Free Run into +0x65, Cutoff Scaling
    into +0x27 and the layout bit, and +0x63 = 0. Patch apply and the multi's part loader both call it. It does
    nothing to a converted record, so the two chained hooks are safe.
  - Setter table: 0xC5 → stub setting bit 3 of +0x27. It goes on to the slaves as ID 0xC5, as before.
  - `am_cc_in`: an edit of ID 0x34 keeps bits 3–4. The stock case stores the whole byte, and the panel sends the
    three Syncs as one value.
  - Last-value getter: 0x34 → bits 0–2, 0xC5 → bit 3.
  - Offset → ID table: +0x63 → 0, skipped by apply and `soft_apply`. Mutate already has mode 0 for both bytes.
  - The multi's patch-ID bitmap is built from that table, so 0xC5 is added by hand. So is 0xC3, which had dropped
    out when Free Run moved: Free Run edits in a multi went to both slaves.
- *Slave.* `ar_setter`, ID 0x34: with the layout bit, calls the setter with 0xC5 and bit 3 (which also sets
  0x204115C4), then returns the Syncs alone. Offset → ID table: +0x63 → 0.
- *Panel.* `ap_setter`, ID 0x34 with flag 1: the same split. Offset → ID table: +0x63 → 0.
- *App.* `argon_dump`: with the layout bit, its copy gets Cutoff Scaling back at +0x63 and the Syncs alone at
  +0x27. Otherwise the record is decoded as before, so old files still load. The patch import writes the new
  layout itself: see "Argon patch import".

**Master readers left alone.** The other +0x63 and +0x27 readers can't get these IDs:
- 0x4139A8, 0x43D406, 0x43F2EA, 0x43FABE, 0x4317B6, 0x432466: sequencer parameter lanes. 0x34 and 0xC5 have
  0 in the lanes' eligibility table 0x44CE7C.
- 0x43C5A8, 0x43CBE2: mod-slot value restore. Neither ID is in the mod destination table.
- 0x414210, called with the new +0x27: masks with `& 1` itself.

**Free Run's misread.** Stock Free Run on, "+0x02 = 1 and bit 6 clear", is only looked for without the
layout bit, so Distortion 1 with Free Run off survives a save. A patch saved by an Iron older than the layout
bit with those values still loads as Free Run on, Distortion 0.

**Free Run on the slave's two note-on paths.** Every note-on enters 0x41E9C4. A voice whose amp envelope is
idle (state 0: free, or gone silent) starts there: it loads Free Run at 0x41EAB6 (`ldrb r5,[r5,#2]`, r5 = the
patch copy) and resets the oscillator phases at 0x41EAE2 if it is 0. A voice still sounding goes into the steal
fade (state 1) instead, and the note starts afterwards in 0x41ED84, which tests Free Run at 0x41ED8C. Both loads
read +0x02, Distortion in Iron's layout, so both are `bl`s to stubs reading `ar_free_run` (`stub_free_run`, and
`stub_free_run_idle`, which also does the `add r2,r0` it replaces). Checked in emulation through patch receive
and through a link edit of 0xC3, Free Run off/on × Distortion 0/50, on a note to an idle voice, a stolen one and
one gone silent: the phase reset follows Free Run alone. Without the second stub 8 of the 24 cases go wrong
(every note on an idle voice follows Distortion). Not checked on hardware.

**Limits.** Going back to an older Iron or stock Carbon, a patch saved here loses Cutoff Scaling (they read
+0x63), and a stock Carbon would read Spread as Cutoff Scaling. +0x63 is Spread now (ID 0xC2 in the three offset →
ID tables; see "Argon Spread on Iron").
**Checked (emulation).** All 300 factory patches through master apply (both builds, a fresh emulator per record,
SDRAM mapped) and then the slave's patch receive 0x42B8A8: the slave's patch copy and scaling flag are what
stock gets from the same patches. Panel: setter split, patch receive, the encoder on Cutoff Scaling and the three
Syncs. Multi: edits of 0xC5, 0xC3 and 0x34 reach only the focused part's slave.

## Mod matrix (Argon 3.2)

Mapped to judge whether more than 8 slots can be added. Not attempted yet. Addresses are Argon 3.2.

**Slot data.** A slot is 3 patch bytes at +0x68 + 3·n: Source (0–10: LFO1, LFO2, MEG, Note, Velo, Expr, AftT,
JS X+, X−, Y+, Y−), Dest (0–52; 0x35 = none) and Depth (0x3F = zero). 0x7F in Source or Dest marks the slot
empty. Parameter IDs: Depth 0x58+n, Source 0x64+n, Dest 0x6C+n (0x60–0x63 belong to other parameters,
e.g. 0x60 Chord Latch). Status (mute) is ID 0xB1 and Clear is ID 0xB2, both with value = slot. Allowed
source/dest pairs: flash table 0x475200 (slave), 53 × 11 words, nonzero = allowed.

**Slave.** There is no separate routing table: the engine works directly on the 8 slots in its patch copy
(0x2042289C + 0x68). 0x2042291C, right after the 128-byte copy, is used by other code (25 refs).
- Setter switch (case stubs 0x447F4E–0x448062): 0x58+n → 0x441A8C(n, depth), 0x64+n → 0x449CEC(n, src), 0x6C+n → 0x449DAC(n, dst).
- Route add 0x4417F8(src, dst, depth, add, slot): updates an existing (src, dst) slot, else writes the slot
  it is given, or (slot ≥ 8) the first empty one. The active-route count 0x20405B4C is capped at 8.
  Remove 0x449844(slot); "pair exists" 0x410F88; MEG polarity flags 0x44178C. All loop exactly 8 × 3 bytes.
- Dest → slot map 0x204002BC (s16 × 54): the first slot routed to each destination; 8 = none.
- Per-block compute 0x442444: for each slot, source × depth is added (saturating) into the accumulator
  of map[dst], so several slots on one destination sum. Accumulators are indexed by slot number:
  LFO1/LFO2 (audio rate, 4 voices × 128 samples) into 0x20405B50 + map·0x400 and 0x20407B50 + map·0x400
  (8 KB each); control-rate sources into 0x20409BAC + map·8 (4 voices × s16). Consumers read
  `*(s16 *)(0x20409BAC + map[dst]·8)`: 43 literal refs to 0x20409BAC, 85 to 0x204002BC.

**Master.** It runs a copy of the same engine on its own edit buffer: find 0x4229E4, add 0x422CBC, remove
0x436B44, compute 0x422F88, MEG polarity 0x422C50, depth-only update 0x422F48, slot mute 0x422A20 (8-entry
state and saved-depth arrays). It also derives the slot IDs arithmetically (`slot + 0x58/0x64/0x6C`) in
0x437108, 0x437250 and the quick-assign handler 0x43AB08. The FX swap code 0x437718 rewrites slots that
target FX dests.

**Panel.** 5 records per slot (Depth #0x49+n, Source #0x51+n, Dest #0x59+n, Status #0x8B+n, Clear
#0x93+n), menu groups 0x0C–0x13. Handlers test the record index with `rec − base < 8` (0x429AFC,
0x42D110). Clear sends 0xB2/n, then Dest 0x7F and Depth 0x7F. Strings: "All Mod Slots" (full), "This mod
assignment already exists in slot %d", "Slot %d cleared!".

**What more slots would take.**
- Storage: the 128-byte record has only +0x66/+0x67 spare on Argon (14 bits). One slot needs ~17 bits, so
  extra slots need the EEPROM extension table (0x13000+, 3 B × N × 500 patches) with load/save/copy/init and
  SysEx dump hooks.
- Slave and master: a new N-slot array outside the patch copy, the ~7 loop functions rewritten for N, the
  sentinel 8 and the cap 8 changed, and the accumulators relocated to N+1 entries (~2 KB RAM per extra slot
  per MCU for the audio-rate buffers).
- IDs: 0xC7–0xFF (57) are unused by panel records. Whether the master's CC/NRPN paths special-case any of
  them is not checked.
- Panel: new records, groups and menus, plus the range checks above.
