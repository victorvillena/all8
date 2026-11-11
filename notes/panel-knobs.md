# Panel knobs and Patch+knob layers

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## How to: put a parameter on a Patch+knob combination (panel)

Worked examples in `iron.py`: panel step 5 (Patch+Contour1/2 → Param B, case starting with the shift
test) and step 5a (Patch+Warp → Distortion, case with no layer at all). Background: "Front-panel knobs"
and "Patch+Warp → Distortion" in the Cobalt chapter.

**How a knob turn works.** The handler 0x435DE0(_, delta) asks 0x435AC0 for the knob index and jumps
(`tbh` at 0x435DFE) to one of 27 cases. A case picks the layer, then loads:
- r9 = the parameter's current value (decoded, for a bit field);
- r0 = its maximum;
- r10 = its parameter ID.

It then branches to KNOB_SET 0x435EA4. That adds the delta and clamps to 0..r0, calls the setter
0x426D2C, sends (MIDI out 0x42542C, internal link 0x425EE4) and shows the parameter's record
(0x42012C(0, id), which finds the record by ID). The Core (shift+Contour) and filter Type (Patch+Cutoff)
cases set a flag byte and enter at 0x435E60 instead.

**The two layers.**
- Shift: UI 0x2000CDB4 +0 points at the shift button's held flag (`ldr r3,=UI ; ldr r3,[r3] ; ldrb r3,[r3]`).
- Patch: UI +0xD is Patch held (`ldrb r3,[r3,#0xd]`). Stock Patch cases test it first. They also set
  PATCH_USED 0x200074D2 = 1, so that releasing Patch (0x433674, case 0x12) skips Patch's own action.
  A new Patch layer must set PATCH_USED too.

**Knob cases in stock Carbon 1.1.** Static scan of the handler: the index is 0x435AC0's, and the knob
names come from the IDs each case sends. Only 2, 5, 6, 15 and 18 were run in emulation. "Iron" marks
layers `iron.py` adds.

| Index | Case | Plain | Shift | Patch |
|---|---|---|---|---|
| 0 | 0x436384 | LFO1 Rate (0x24, +0x1A) | LFO1 Shape (0x27, +0x1D) | — |
| 1 | 0x436300 | LFO Transform etc., by selected LFO | | LFO Mode (0x36, bits of +0x28) |
| 2 | 0x4362A4 | Contour1 (0x10, +0x06) | Core1 (0x3E, +0x31) | Iron: Param B1 (0xB4, +0x66) |
| 3 | 0x43628A | Tune1 (0x0E, +0x03) | Fine1 (0x0F, +0x04) | — |
| 4 | 0x436408 | Tune2 (0x1E, +0x14) | Fine2 (0x1F, +0x15) | — |
| 5 | 0x43639E | Contour2 (0x11, +0x07) | Core2 (0x3F, +0x32) | Iron: Param B2 (0xB7, +0x67) |
| 6 | 0x4363DA | Cutoff (0x22, +0x18) | — | Type (0x2A, +0x33) |
| 7 | 0x4361AA | Out Level (0x49, +0x37) | Audio In Volume (0x53, global) | — |
| 8–10 | 0x436250, 0x436224, 0x4361F8 | FX A/B/C of the FX selected by UI +4 | FX D/E/F | — |
| 11 | 0x4361DA | ID 0x07 (no patch byte) | — | Patch Gain (0x77, +0x39) |
| 12, 13 | 0x436130, 0x43606C | LFO knobs, by the selected LFO (UI +0xE); not mapped | | 13: LFO Mode bits |
| 14 | 0x436004 | Level1 (0x13, +0x09) | Glide (0x05, +0x00) | Iron: Spread (0xC2) |
| 15 | 0x435FE8 | XMod (0x12, +0x08) | XCore (0xC6, +0x65) | Free Run (0xC3) |
| 16 | 0x436190 | Level2 (0x14, +0x0A) | Drift (0x97, +0x05) | — |
| 17 | 0x436174 | Reso (0x23, +0x19) | — | Cutoff Scaling (0xC5, +0x63) |
| 18 | 0x43627C | Warp (0x21, +0x17) | — | Iron: Distortion (0xC1, +0x02) |
| 19–23 | 0x43615E … 0x435FB0 | switch on UI +5, then jump into other cases; not mapped | | |
| 24 | 0x435F82 | switch; not mapped | | Chord Invert (0xBD, +0x38) |
| 25 | 0x435E88 | Arp Swing (0x4E, +0x30) | | Arp Gate (0x35, +0x5C) |
| 26 | 0x435E38 | depends on UI +8; not mapped | | |

The Patch layer is still free on 0, 3, 4, 7, 8–10 and 16.

**Steps.**
1. *The parameter must work without the knob.* It needs an ID that the setter 0x426D2C, the master and
   the slave handle. A new ID needs a case in all 20 panel ID switches (panel step 4) and in the master
   and slave setters. It also needs a parameter record in a menu, or the display call finds nothing. For
   MIDI out, an ID ≥ 0x80 needs an NRPN case in 0x424A68 (panel step 7); otherwise it isn't sent.
2. *Pick a case* from the table and check its stock bytes in `iron.py`:
   - `expect()` the bytes you will move, including the final `b KNOB_SET` if you rely on it;
   - decode the PC-relative literal and `check()` that it is UI or the patch base;
   - `check()` the branch target.
3. *Hook the case.* Replace whole instructions at the case's start, at least 4 bytes, with a `b.w` to
   a stub (`thumb.enc_b_w`). The usual first pair is `ldr r3,=X` plus the next 16-bit instruction. A
   PC-relative `ldr` can't be copied into the stub as it is: reload the address with `mov32`. The stub:
   - `mov32 r3,UI ; ldrb r2,[r3,#0xD] ; cmp r2,#0 ; bne patch`;
   - the stock path redoes the replaced instructions and `b`s back to the case's address + 4;
   - `patch:` `mov32 r3,PATCH ; ldrb r9,[r3,#off] ; mov32 r3,PATCH_USED ; movs r0,#1 ; strb r0,[r3] ;
     movs r0,#max ; movw r10,#id ; b KNOB_SET`.
   - Emit it with `emit()` and record it in `syms`.
4. *Bit fields.* r9 must hold the field's value, not the raw byte. Use a load stub like panel step 4b
   (`post_free_run` = `ubfx`); the setter stores the field.
5. *Mod assign.* While a source is being assigned (UI +0xA ≠ 0x7F), the handler looks up the turned
   ID in 0x444364 (one word per ID) and assigns that destination; 127 means no destination. So Patch+knob
   assigns whatever the new ID maps to. Map it when the parameter is a destination (see the next
   section).
6. *Test in unicorn*:
   - boot to main;
   - write UI +0 = &button 16's held flag (0x200050E0 + 16·12 + 5), UI +0xD, and UI +0xA = 0x7F;
   - open the display gates: 0x200075A7 = 0, 0x2000A174 = 1, 0x2000790A = 0;
   - hook 0x435AC0 to return the knob index, then call 0x435DE0(0, delta).
   Check the patch byte, the clamps at 0 and max, PATCH_USED, the setter / MIDI / send calls and the
   record found. Also check that the knob without Patch, and with shift, behaves as stock.
7. *Document* it in the README's panel controls, the iron.py docstring and these notes.
