# Modal Argon8 / Cobalt8 / Carbon8 firmware notes

**Focus:** this project builds new features and ports features from one firmware to another. Patching
firmware to run on a different model, and flashing it, is handled by `../../crossflash-8` (see
its README and `docs/USING.md`). The model-gate notes below are background only.

**Dev loop:** `modal_fw.py decode` → edit the image → `modal_fw.py encode --dev <target model byte>`
(the packet format follows `dev`: 0x18 → legacy 165-byte packets, others → 167-byte) → flash the
directory with `python3 -m crossflash8.flash_alsa --dir <dir> --pace-ms 20`. That flasher only checks
that the set's model byte matches what the bootloader reports. Per crossflash-8, the bootloader checks
no signature and no whole-image checksum, and it is never rewritten, so a bad image can be recovered
by re-flashing the stock set.

Inputs: `firmwares/{argon,cobalt,carbon}/*_{panel,master,slave}_*.syx` (Argon 3.2, Cobalt 2.1, Carbon 1.1).
Decoder/encoder: `tools/modal_fw.py` (decodes all 9 files with 0 checksum errors; re-encoding reproduces
every file byte-for-byte).

**Goal and base (decided 2026-10-21):** one firmware with the features of all three, built on **Carbon 1.1**.
Carbon is the newest, but that isn't the reason. The reasons:
- Carbon's unique features are modulation and voice-structure changes that span panel, master and slave:
  LFO1–3 Transform, S+H Ramped/Slewed, per-osc Level and Contour, and Filter Warp. Moving them would be
  harder than moving DSP engines in, since the filter engines are leaf functions (see "Filters").
- Carbon already contains most of Cobalt: the third LFO, the "L" filters, SVF, Drift and the Keyboard menu.
  It shares Cobalt's 48 kHz float voice path and its patch layout (see "Patch storage"). Carbon and Cobalt
  share the most byte-identical code of any pair.
- Its slave has ~181 KB of free RAM; Argon's has ~61 KB (see "Memory budget").

Risks: (1) slave CPU headroom is unmeasured, and Carbon's 2× voice buffers probably make it the
tightest of the three; (2) Argon features (int16 path, 44.1 kHz, stored wavetables, which Carbon doesn't
contain) need adapting for any base; (3) Carbon's master has the least free RAM (~44 KB).

## SysEx container

| Msg | Bytes |
|---|---|
| start | `F0 00 21 07 <dev> 00 <tgt> 7F <count lo7> <count hi7> F7` |
| data  | `F0 00 21 07 <dev> 00 <tgt> 00 <idx lo7> <idx hi7> <152 packed> <cksum> F7` |
| end   | `F0 00 21 07 <dev> 00 <tgt> 7E F7` |

- `dev`: 0x18 Argon8, 0x19 Cobalt8, 0x1D Carbon8. `tgt`: 0 panel, 1 master, 2 slave.
- Payload: 128 image bytes + 5 zero pad = 133 = 19 groups of (7 data bytes, 1 MSB byte; bit 6 → first byte).
- Checksum = sum of the 128 bytes. Argon: low 8 bits, 2 nibbles low-first. Cobalt/Carbon: 16 bits,
  4 nibbles, high byte first, each byte low-nibble-first.
- No image-level CRC/signature/encryption in the container. (Whether the bootloader checks one is unknown:
  the bootloader is not in these files.)

## Images

All three roles are linked at **0x00410000** (the bootloader presumably occupies 0x00400000–0x0040FFFF).

| Role | MCU (inferred) | SRAM | Reset |
|---|---|---|---|
| panel | Atmel SAM4 (Cortex-M4; EFC @ 0x400E0A00, SRAM @ 0x20000000) | ~80 KB used | 0x004151E9 in all 3 |
| master | SAM E70/S70 (Cortex-M7; EFC @ 0x400E0C00, SRAM @ 0x20400000) | | 0x004102F5 in all 3 |
| slave | SAM E70/S70 | | 0x004101CD in all 3 |

For each role, the set of interrupt vectors with non-default handlers is identical across all three
products. That points strongly to one shared hardware platform, though it is not proof.

Disassemble with: `objdump -d --triple=thumbv7em-none-eabi <file>.elf` (use `modal_fw.py decode --elf`).
Ghidra via REA (raw ARM:LE:32:v7 @ 0x410000) works but misses some functions, including panel `main`.

## Product gate: panel reads the SAM4 *user signature* page

Panel `main` (Argon 3.2 @ 0x438EFC) calls ASF `flash_read_user_signature(buf=0x20005A50, 128 words)`
(@ 0x411484: EFC STUS 0x14 / SPUS 0x15). This page is factory data and SysEx updates do not
rewrite it. Fields seen so far:

| Offset | Meaning | Evidence |
|---|---|---|
| 0x01 | "enter updater on next boot" flag; app sets it to 1 then SYSRESETREQ | sig write @ 0x415E3C (erase + rewrite), called from 0x438DD0 ("Rebooting for update...") |
| 0x04 | model variant: 2 → "…8M", 4 → "…8X", else plain | boot screen @ 0x41C10C; strings `8M`/`8X` @ 0x449580 |
| 0x0C | **product ID** | see below |

Product ID check on `sig[0x0C]`:

- Argon8 3.2 panel: OK iff `== 0xFF` (0x438F3A `cmp r3,#0xff`). Argon units apparently ship with this byte erased.
- Cobalt8 2.1 panel: OK iff `== 0x19` (0x4371B8).
- Carbon8 1.1 panel: OK iff `== 0x1D` (0x437EDA).

On mismatch the panel sets 0x20009FFC and 0x20005A4F (Argon addresses), shows
`ERROR: / Incorrect Firmware / (%02Xh) / Please contact support` with the byte it read, and skips the
normal startup handshake. In Argon that handshake is a SysEx sent to the DSP: `F0 00 21 07 18 xx 7B yy F7`
@ 0x439092.

## Device ID is also compiled into the DSP images

- Master builds outgoing `F0 00 21 07 18 …` in many places (e.g. 0x4261F6, 0x4292E4).
- Slave's SysEx parser @ 0x44A09C rejects anything but `00 21 07 18` and dispatches on byte 5
  (0x02, 0x22, 0x25, 0x2E, 0x37, 0x3C, 0x7F).
- Master/slave never read the user signature. The master only erases/writes flash pages (EPA/WP/EWP),
  probably for preset storage. Slaves touch the EFC only in startup (wait-state setup).

So a consistent set (panel+master+slave all from one product) agrees internally. Mixing products would break
inter-MCU messaging.

## Memory budget (Argon8 3.2)

From each reset handler (`.data`/`.bss` bounds), the initial SP, the `_sbrk` limits and code-referenced
addresses. App images start at 0x410000; the bootloader sits below.

| | panel | master | slave |
|---|---|---|---|
| MCU (inferred) | SAM4E (AFEC @ 0x400B0000/0x400B4000, RAM end 0x2001FFFC) | SAM E70/S70, 1 MB flash, 384 KB SRAM | SAM E70/S70, 384 KB SRAM, ≥1 MB flash |
| flash used by app | 0x410000–0x456D8C | 0x410000–0x486F7C | 0x410000–0x499B00 |
| other flash use | user signature only | user storage 0x49C000–0x4FFFFF (factory reset erases it; sequencer data 0x49C000–0x4BA000, settings 0x4FF000). Patches are **not** here: see "Patch storage" | none seen |
| **free flash** | ≥164 KB (to 0x480000 on a 512 KB SAM4E8; ~676 KB if SAM4E16) | **84 KB** (0x486F80–0x49BFFF) | **~409 KB** (to 0x500000 if 1 MB) |
| RAM used (data+bss+stack) | 0x20000000–0x20012B20 (stack 12 KB) | 0x20400000–0x2044ED50 (stack 8 KB) | 0x20400000–0x2044FD08 (stack 8 KB) |
| fixed buffers near RAM top | none | 0x2045B000–0x2045FFFF (20 KB) | 0x2045F000–0x2045FFFF (4 KB) |
| heap (`_sbrk`) | 0x20012B20–0x2001FFFC (live newlib heap) | start 0x20460000 > limit 0x2045AFFC, so it always fails | same pattern (limit 0x2045EFFC) |
| **free RAM** | ≤ ~53 KB, shared with any runtime `malloc` | **~48.7 KB** (0x2044ED50–0x2045AFFF) | **~60.7 KB** (0x2044FD08–0x2045EFFF) |

"Free RAM" on master/slave means no literal-pool reference into that range and no working heap. Addresses
computed from other bases can't be fully excluded. The master's 1 MB size comes from its factory-reset loop
erasing up to exactly 0x500000. The slave's flash size is inferred (same family; its 630 KB image rules out
512 KB parts). Whether the bootloader limits a component's size is unknown.

**All three models.** Same method: the reset handler's `.data`/`.bss` literals; the initial SP is `.bss` end +
8 KB on master and slave. Cobalt and Carbon have the same fixed buffers and `_sbrk` limits as Argon
(master 0x2045AFFC / 0x2045B000+, slave 0x2045EFFC / 0x2045F000+). Masters assume user storage starts at
0x49C000 in all three; slaves assume 1 MB flash.

| | Argon 3.2 | Cobalt 2.1 | Carbon 1.1 |
|---|---|---|---|
| panel image / SP | 0x46E00 / 0x20012B20 | 0x3BE80 / 0x20010688 | 0x3CD80 / 0x20010898 |
| master image / `.bss` end | 0x76F80 / 0x2044CD4C | 0x66580 / 0x2044C48C | 0x74E00 / 0x2044DFF0 |
| master free RAM | ~48.7 KB | ~50.9 KB | **~44.0 KB** |
| master free flash (to 0x49C000) | 84 KB | 150 KB | 92.5 KB |
| slave image / `.bss` end | 0x89B00 / 0x2044DD04 | 0x47B00 / 0x2040DB6C | 0x5E980 / 0x2042FAA8 |
| slave free RAM | ~60.7 KB | ~317 KB | **~181 KB** |
| slave free flash (to 0x500000) | ~409 KB | ~674 KB | ~581 KB |

Cobalt's master factory reset differs from the other two: its sequencer region is 0x49C000–0x4AA000, filled
through a helper (0x446AF5) rather than copied page by page.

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

- **Iron** (`tools/iron.py`) changes Carbon's layout in five places. +0x02 is Distortion (ID 0xC1, Argon
  filters). +0x65 holds XCore (bits 0–3), the oscillator types' bit 7 (bits 4/5) and Free Run (bit 6,
  ID 0xC3). +0x66/+0x67 are Param B. +0x27 also holds Cutoff Scaling (bit 3, ID 0xC5) and a layout bit
  (bit 4) and Osc2 Tune Mode (bit 5, ID 0xBF). +0x63 is Spread (ID 0xC2). See "Freeing +0x63" for how stock
  patches are read.
- **+0x66 is free in all three.** No master or slave code reads or writes it through the edit-buffer base.
  It is still saved, so stock patches hold 0 there.
- **+0x67 is usable** (checked on Carbon 1.1; Argon and Cobalt have the same setter case):
  - Master: the only writer is the setter case for ID 0xB7 (Carbon 0x432022: `strb r6,[r3,#0x67]`, then
    return). The getter returns 0 for 0xB7, and no code reads +0x67. The other `[#0x67]` hits are whole-record
    byte copies (0x41CD5E, 0x41CDE6…) or other structs.
  - Slave: the setter ignores 0xB7 (default case). Nothing accesses +0x67.
  - Panel: none of the 265 parameter records (flash 0x449234, copied to RAM 0x20000678 as `.data` from
    0x448BBC) has ID 0xB7, so the panel never sends it. The panel's own patch copy (0x2000D528, same offsets)
    gets +0x67 from incoming patch dumps (0x43083C, 0x430F16), but nothing reads it there.
  - **Seq Loop doesn't touch +0x67.** Earlier this note called 0xB7 a panel sequencer function; that was the
    *record index* (#0xB7 = "Loop"), not the parameter ID. Handler 0x42CAF6: with the sequencer stopped it
    shows "Function not available when sequencer isn't running"; otherwise it cycles a 0–2 state
    (0x2000A10E: Off / "Start point set" / On, strings via 0x41CC44) and calls 0x42542C(ch, record#0xB7.id =
    **0x47**, value, 7). That sends `B0 47 vv` to the master over the internal link (port 0xB) and CC 71 to
    MIDI out. The master's setter case 0x47 (0x431C1A) calls 0x432DA8, which only changes sequencer state in
    RAM (0x20420573/76/7D/8A, 0x20400AEC–0x20400B80) and sends ID 0x48 (Record) back. The edit buffer isn't
    touched, so using Seq Loop can't change B2.
  - Master patch load (0x4409C2) applies the record through the setter using the offset → ID table at
    0x452EE8 (+0x66 → 0x00 = skipped, +0x67 → 0xB7), so +0x67 gets the loaded patch's own value. The
    mutate loop (0x43E724, per-offset mode table 0x452F68) has mode 0 for +0x66/+0x67, so it leaves them
    alone. In the new firmware, give +0x66 a real ID in 0x452EE8 so B1 is applied on load like B2, and set
    the mode-table entries if B1/B2 should take part in mutation.
  - Data: **all 300 Carbon factory patches have +0x66 = +0x67 = 0** ("Carbon Factory Set V1, May 24").
  - Residual: the master stores whatever arrives as ID 0xB7 (e.g. an external NRPN, if the master's MIDI-in
    map reaches it; not traced).
    So old user patches might hold junk there. That's harmless: only non-Carbon engines (types 56–127) would
    read it, and no stock patch selects those. The new firmware repoints the setter case anyway.
- **SysEx patch dump** (from the factory set): `F0 00 21 07 1D 02 <bank> <slot> <128 raw bytes> F7`, 137 bytes,
  bank = n / 100, slot = n % 100, no name. The record goes out unchanged, so +0x66/+0x67 travel with dumps
  without a format change.
- Audio In → FX (0x95), XY Lock (0x9A) and Audio In Volume (0x53) are global RAM variables, not patch
  bytes, even though the same setter handles them.
- Modal already bit-packs in Cobalt/Carbon (+0x27, +0x28), and the panel record format supports bit fields.
  Many bytes have spare high bits: +0x02 and +0x63 (0–1), the EG types (0–7), FX Mode (0–2), Arp
  Octave/Direction/Division, and XCore (0–5). Using them means masking in every master, slave and panel
  reader of that byte.

**Oscillator type and parameters on a Carbon base** (what has to fit, 7 bits per byte):
- Type: the three models use the same bytes, +0x31/+0x32. Carbon has 56 Cores, Cobalt 40 Algs, and Argon
  36 banks plus 4 Osc2-only noise/PWM types, so 136 values per oscillator, more than 7 bits. Options:
  (a) a family selector, 2 bits per oscillator, in +0x66; stock patches read 0 = Carbon; or (b) one flat
  list 0–127 (Carbon 0–55, Cobalt 56–95, Argon 96–127), which leaves out 8 of Argon's 40 entries.
- Parameter 1 per osc fits in +0x06/+0x07 (Contour / Param A / Wave), interpreted per engine.
- **Parameter 2 per osc** (Cobalt Param B 0–127, Argon WavMod 0–32): Carbon uses +0x09/+0x0A for Level,
  which has to stay. This needs 2 × 7 bits that the record doesn't have spare. With (a) the total is 18
  bits; with (b) it is 14. Supply: +0x66 (7 bits, verified free), +0x67 (7 bits if ID 0xB7 is dead), and
  spare high bits. So (b) fits exactly in +0x66/+0x67. (a) also needs 4 bits taken from a 0–1 or 0–7 byte.
- Fallback that keeps the 128-byte record: an extension table (e.g. 500 × 4 B) in the unused EEPROM range
  0x13000+. Load, save, copy/swap and SysEx dump/receive all need hooking, and dumps lose the data unless
  the SysEx format is extended too.
- Argon's other oscillator controls (Osc Mode 0–112, OscMod, Spread, Mix, Osc2 Tune Mode) overlap Carbon's
  XMod/XCore and aren't counted above.
- **Decided (2026-10-21):** (b), a flat type list in +0x31/+0x32. The engines share some duplicate types,
  which won't be ported, so 128 entries are enough. Cobalt's Mix (+0x08) is dropped: Carbon keeps XMod there
  and its per-osc Levels at +0x09/+0x0A (see "Oscillator combine stage"). Parameter 2 (Cobalt Param B1/B2, Argon
  WavMod) goes in +0x66 (Osc1: B1) and +0x67 (Osc2: B2), one full 7-bit byte each, so B1 and B2 keep their
  independent 0–127 ranges as in Cobalt (+0x09/+0x0A there). +0x67 was checked: it's usable (see above). Nothing
  but the new Param B record sends ID 0xB7, so B2 keeps it; B1 gets ID 0xB4 (see "Cobalt oscillators on
  Carbon"). Implemented by `tools/iron.py`. Porting all of Argon needs more than 128 types: see
  "Room for all of Argon's oscillators on Iron".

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

## Oscillator combine stage and XMod (Carbon 1.1 slave)

Source: the Ghidra slave decompiles from the filters work, with literal pools resolved. All addresses are Carbon
1.1 slave unless marked otherwise.

**Block function 0x41EF38.** The outer loop runs over the oscillators and the inner loop over the 4 voices.
1. Control smoothing (one-pole, 0.006 per sample, 128 values per block): Osc1 Contour +0x06, Osc1 Level
   +0x09, Osc2 Level +0x0A, and XMod +0x08 (patch copy 0x20413134). When osc2's pass starts, Contour +0x07
   is smoothed into the same contour array 0x2042E7E4.
2. Osc1 pass: for each voice, `render(state, out, osc, contour[])` writes osc1 into the voice's output buffer.
3. Osc2 pass, for each voice:
   - add the mod-matrix contributions to XMod and both Levels (mod buffers 0x20408964/0x2040C964, routing
     slots in 0x204020B8);
   - render osc2 into 0x2042CDA4;
   - map Level1 and Level2 through a 256-entry gain curve (0x452298) to get g1 and g2;
   - combine according to **XCore (+0x65)**, written back into the voice buffer.
4. Note-on bookkeeping. The voice buffer then goes to the filter.

Oscillator buffers hold **256 samples per 128-sample block (96 kHz, 2× oversampled)**, and the control arrays
hold 128 values (read with index `i >> 1`). Note-on also uses 96000.

**Render dispatch** (0x41A130): `render(state, out[256], contour[128], osc)`. The state is
`0x2042DBA4 + voice·0x148 + osc·0x520`. The selected Core at 0x20406714[osc] indexes two flash tables: a render
family (0x4526AC) and a kind (0x4521B8, where kind 2 selects a second switch). Together they select one of 22
render functions. A ported engine family is one more case here.

**XCore modes** (o1/o2 = osc outputs, x = XMod 0–1, g1/g2 = level gains; the output is `o1·g1 + f(o2)·g2`):

| XCore | f(o2) | effect |
|---|---|---|
| 0 | `o2 + x·(o1·o2 − o2)` | crossfade osc2 → ring mod o1·o2 |
| 1 | `min(o2, o1 + 2(1−x)²)` | osc2 clipped from above by osc1 |
| 2 | one-pole smoother on o2; coefficient = table 0x2040217C[(o1+1)/2 · x · 1022] (RAM, from .data) | osc1 drives a lowpass on osc2 |
| 3 | `o2 + u·x·(o2² − o2)`, u = (o1+1)/2 clamped to 0–1 | osc1-gated squaring of osc2 |
| 4 | `o2 + x·(s·o2 − o2)`, s = sine at **half** the per-voice increment 0x2040003C | sub-octave sine ring mod on osc2 |
| 5 | before osc2 renders: `contour2[i] += s·x`, clamped to 0–1, s = sine at the full increment; then a plain sum | sine modulation of osc2's Contour |

The sine table is 0x45C490 (1024 floats), and the phase is per voice (0x20406704). Values ≥ 6 would give a
plain sum, but the slave clamps XCore to 5. Which pitch 0x2040003C carries (osc1 or the voice note) is not
verified.

**Consequence for ported oscillators.** XCore modes 0–4 work only on the two rendered buffers, so **they work
with any engine** that renders into Carbon's format (float, 256 samples at 96 kHz). A port has to produce that
format anyway to pass through the Levels. Mode 5 is the only engine-specific mode: it feeds the per-sample
parameter-1 array (Contour → Param A / Wave), so the ported engine must read parameter 1 from that array
rather than from the patch byte.

**Cobalt 2.1 for comparison.** The voice function is 0x439774. It calls `alg(out[128], voice_state, osc)` through the 40-case
switch at 0x439490 for each oscillator, then crossfades `o1 + mix·(o2 − o1)` with Mix +0x08 (≥ 0x7E → 1.0)
plus mod. There's no cross-mod stage, so Carbon's Level + XCore stage replaces this whole crossfade. Porting
a Cobalt algorithm into Carbon's render switch needs:
- **Rate.** Cobalt algs loop exactly 128 samples at 48 kHz. The caller computes phase increments as `f/48000`
  into the voice state (8 × 0x44 B entries alternating osc1/osc2, i.e. 4 per osc; more fields follow up to
  +0x280). Options: call twice per
  block with `f/96000` (2× CPU, and the per-sample smoothing constants 0.999/0.001 must be adjusted), or
  render at 48 kHz and upsample 2×.
- **Parameters.** Algs read Param A themselves from patch +0x06/+0x07, smooth it per sample and add the float
  mod buffers (0x2040299C/0x2040699C, routing 0x204000C4). Carbon's buffers have the same shape at different
  addresses (0x20408964/0x2040C964, 0x204020B8). Param B reads (+0x09/+0x0A) must move to +0x66/+0x67.
  Wrapping the alg to take Carbon's contour array also makes XCore 5 work.
- **State.** Cobalt's per-voice state is larger than Carbon's 0x148 slot, so it needs its own RAM. That's
  fine, since the slave has 181 KB free.

## Cobalt oscillators on Carbon (`tools/iron.py`)

Status: works on hardware (Argon8 crossflashed to Carbon, 2026-10-21) after the uninitialised-RAM fix
below; checked in emulation (unicorn) throughout. Cores 56–95 = Cobalt algorithms 0–39; Param B per
oscillator at +0x66 (ID **0xB4**) / +0x67 (ID **0xB7**).

**Choosing the B1 ID.** It has to fall to the default case in the panel records, the master setter
(0x431844 table), the slave setter (0x42972E), the slave CC handler's special IDs (0x42B69C: 0x01, 0x0B,
0x74–0x78, 0x7F, 0xAC–0xAF, 0xBE, 0xBF) and the master's generic CC handler (0x44027C, a `tbh` on ID).
That handler special-cases 0xB5 (and 0x00, 0x01, 0x0B, 0x74–0x7D, 0x7F, 0x96, 0xAB–0xB0, 0xB3, 0xB8, 0xBD,
0xC0), which rules out the first choice. Remaining free IDs: 0x04, 0x08, 0x0A, 0x41, 0x42, 0x4A, 0x61, 0x7A,
0x7E, **0xB4**, 0xC1. The generic path calls setter(id, val, 0) and then forwards the CC to both slave links
(`0x42AF48(0, id, val, 1)` and `0x42AF48(4, id, val, 2)`), so any default-case ID reaches the slaves.

**Master ↔ slave link.** Router 0x42AAC8(cin, msg, flags) builds a 4-byte USB-MIDI-style packet
(byte 0 = CIN, 0xB = CC) and queues it per flag bit: bit 0 → UART1 TX ring (0x20409AF0), bit 1 → UART3 TX
ring (+0x408), bit 2 → UART4 ring (0x20417500). Each slave uses only UART4 on its side (the same image runs on
two slaves, 4 voices each). The slave's CC handler 0x42B800 does NRPN (0x06/0x26/0x62/0x63) itself and passes
everything else to setter(id = cc, val). Whole patches go through the slave's own offset → ID table
0x45278C (identical to the master's 0x452EE8) in 0x42B8A8.

**Slave (Carbon 1.1).**
- Cobalt 2.1 slave: the 40 algorithms are back to back at 0x416B44–0x439490 (switch 0x439490, case stubs
  `ldr r4,=alg ; movs r2,#idx`). Each is `alg(out[128], voice_state, alg, osc)`, a leaf function. They read
  12 RAM globals: patch 0x2040B7C8 (+6/+7 Param A, +9/+0xA Param B), routing 0x204000C4, audio mod buffers
  0x2040299C/0x2040699C, bipolar flags 0x2040A99C, control mod 0x2040A9F8, "mod on" flags 0x2040AAD9 (A1),
  0xAADA (B1), 0xAADB (A2), 0xAADC (B2), and two constant `.data` FM tables 0x20400014/0x20400054
  (LMA 0x456DDC). Flash tables lie in 0x449CE8–0x456E80; the only calls are libgcc dsub/dadd/f2d/d2f
  (0x4477E0/E4, 0x447AA0, 0x4480A8), byte-identical to Carbon's 0x42E098/09C/358/960. All 578 literal words
  holding these values are relocated by value; recursive-descent analysis found exactly the same 578.
- Voice state (0x290 per voice): 8 phase accumulators of 0x44 bytes, osc 0/1 interleaved (entry k =
  osc + 2j). Inputs written by Cobalt's voice function every block: +0x0C increment = f·ratio/48000 (capped at
  10 kHz → 0.2083333), ratio j = 1, 0x455D4C[B], [B+128], [B+256]. +0x234 = voice. Some algorithms rewrite
  +0x0C, so it must be set every block. Alg change (0x4161E0) and note-on with Free Run off (0x416550)
  clear the osc's entries and set +0x11 = 1; algorithms with 0x456970[alg] ≠ 0 also randomize sub-osc phases
  ×0.25 unless 0x4511BC[B] ≠ 0.
- Carbon render dispatcher 0x41A130(out, osc, voice, contour): computes the osc frequency into the state
  (0x412594: state +0x10 = Hz after tune, pitch mod, vintage and drift; +0xE4 = voice), then calls
  `core(state, out[256], contour[128], osc)` by Core (0x20406714[osc]). Contour arrays are 128 control values
  without modulation; cores add it themselves: `clamp01(contour[i] + ctrl + modA[i] + depth·modB[i])` with
  depth = clamp01(contour[0] + ctrl), inverted unless unipolar (flags 0x20410AAD/AAF, routing 0x204020B8[osc],
  buffers 0x204109C4/0x20408964/0x2040C964). Note-on reset 0x410F88(voice) zeroes state word 0 of both oscs.
- The glue (`tools/glue/cobalt_glue.c`) fills a Cobalt-shaped view in free RAM (0x20440000, 15.4 KB) on each
  call: Param A goes in per sample through the mod input (flags A on, routing osc → slot osc+1) using
  Carbon's formula above, B from +0x66/+0x67, increments from state +0x10. It detects Carbon's note-on reset
  with a marker (it writes 0.5 to state word 0 after each call), runs the algorithm, clips to ±2, and
  upsamples with a 16-tap halfband (−0.17 dB at 20 kHz, < −34 dB above 28 kHz; 8 input samples of delay).
- Hooks: dispatcher 0x41A164 (Core ≥ 56 → glue), Core loader 0x411DE0 (Cores ≥ 56 only store the Core
  and set 0x2040004C[osc]), setter entry 0x429720 (0xB4/0xB7 → +0x66/+0x67), Core clamps 0x42A1AC/0x42A1CC
  (55 → 95), offset → ID table +0x66 = 0xB4. Code at 0x470000, tables 0x493000, glue 0x4A1000.
- Checked: all 40 algorithms × 2 oscillators through the patched dispatcher match stock Cobalt bit for bit
  (even samples) and the reference interpolation within 1e-5 (odd samples). Carbon Cores 0–55 render
  identically to stock. Contour mod path, note-on reset and patch load work.
- Cost (emulated instructions per render call, glue included): Cobalt mean 17.9k, max 25.7k (Spread Sqr);
  Carbon Cores mean 13.7k, max 19.5k. Real cycle headroom is unknown.
- Stock Cobalt behaviour kept: Fold Tri emits ~−3900 on the first sample after a phase reset, FM Squ/Tri Squ
  ~1e6 for 4 samples at B 127. The ±2 clip covers these.
- **Hardware bug (Argon8 unit with crossflashed Carbon, 2026-10-21): selecting any Cobalt Core killed the
  sound engine for good.** Cause: the glue sets up its view on first use, keyed on `cv_magic`. Carbon's startup
  doesn't clear 0x20440000+. clang compiled the plain `static uint32_t cv_magic` (only ever assigned MAGIC)
  as a one-byte flag (`ldrb [0x20440000]; cmp #0`), since C lets it assume the static starts at zero. At
  power-on, RAM is random, so the flag almost always read nonzero and the view was never set up.
  The algorithms then indexed with garbage (voice +0x234 = 0x57 instead of 0–3) and took a BusFault.
  The slave has no fault handler (HardFault is `bkpt`), so it stopped.
  Fix: `static volatile uint32_t cv_magic` (full 32-bit compare). In unicorn with 0x20440000–0x20444000
  filled randomly (3 seeds), the old build crashed on all 40 Cores and the fixed one matches the
  zeroed-RAM output. **Any state in RAM that Carbon's startup doesn't clear must be keyed on a volatile
  magic word**, and emulator tests should start from random RAM.
- How it was found: flash probes showed the image was written correctly. A diagnostic build then wrapped
  each algorithm call and replaced the fault vectors (3–6) and the XDMAC vector with handlers that record
  the stacked frame and CFSR/BFAR to RAM that survives a reset, then unwind the call. The record was read
  back by ear, as beeps on Cores 56–63 with Param B choosing the word. Result: BusFault (CFSR 0x8200),
  PC 0x478BC2 in PWM Saw Erase (alg 8, `vldr s9,[r3]`), BFAR 0x203873E8, r12 = 0x57.
  Ruled out on the way: DMA (one XDMAC channel, audio buffer 0x2045F000 only), MPU/cache attributes (RAM
  0x20400000–0x2045FFFF is write-back, D-cache invalidated only at boot), stack depth (a full audio block
  on a Cobalt Core needs ≤ 5.4 KB of the 8 KB stack, against 4.8 KB for Carbon), and the interrupt handlers.
  Carbon and Cobalt slaves have identical MPU/cache/vector setup.

**Master (Carbon 1.1).**
- Setter table entry 0xB4 → stub storing +0x66; Core clamps 0x4305CA/0x430606 → 95; offset → ID +0x66 = 0xB4.
- Other ID switches (0x430270/0x4324A0/0x43DFDA: sequencer parameter lanes; 0x43C068/0x43C760: mod-slot value
  restore; 0x43D494/0x43D7CA/0x43F35C/0x43FB46: stack arrays) are left alone, so B1/B2 can't be recorded in
  sequencer lanes.
- The oscillator waveform shown on the panel is computed by the **master** (0x42DAE4, from Core, Contour and
  per-Core tables 0x4806A4/0x452E08 of 56 entries) and sent as `F0 00 21 07 1D 7A <osc> <128 × 0–63> F7`
  (0x42AA28). The panel requests it with CC 0xC0 (value 1/2 = osc, 0 = stop; stored at 0x20420557). While
  one is requested, the audio-block code (0x42910A) counts blocks in 0x20420558 and every 11th sets 0x20420559,
  and the main loop (0x444078) then rebuilds and resends the preview, so the display follows any parameter the
  renderer reads (Param B included) without a change notification. Cobalt's master has its own 40
  renderers `preview(out, A, B)` (switch 0x42D41C, code 0x423C18–0x427808, leaf functions). They are copied
  with their tables (traced over all A/B values: 0x44D4E4, 0x453CE8, 0x46D2CC–0x46F008, 0x470804–0x4710CC,
  0x4730CC–0x4736D0), constant `.data` 0x204001B0–0x20400AB4 (LMA 0x4741E4) and 0.3 KB of scratch RAM
  (→ 0x20452000). Hook 0x42DB24: Core ≥ 56 → Cobalt renderer → the normal send at 0x42DBD8. All 320
  checked cases match Cobalt's output.
- The scratch RAM isn't only written before read: 24 renderers carry state in it between calls. These are
  58–62, 76–93 and 95 (read-before-write at e.g. 0x4867C2, 0x488144, 0x4894E6). In Cobalt it is zero at boot;
  in Carbon's master it holds power-on garbage, which changed 103 of 120 tested previews. The hook clears
  0x20452000–0x20452250 on first use, keyed on the word after it (`PREVIEW_MAGIC`). With random scratch
  RAM, the previews now match the old build's zeroed-RAM output (414 cases, two calls each).

**Panel (Carbon 1.1).**
- Records are written at runtime (enable flags of #38–43), so the table stays in RAM. The tool moves it to
  the top of the newlib heap (0x2001DC00, 267 records), lowers the `_sbrk` limit (literal 0x415430) and copies
  it there from flash before `main` (reset handler literal 0x4152A4). References: 31 literal words of
  0x20000678, one of 0x20001FFC (record 204 + 4), counts `movw #0x109` at 0x41B134/0x42020E.
- Menus are `.data` halfword lists of record indices, 60-byte slots, 0xFFFF-terminated (Osc1 0x44BA8C,
  Osc2 0x44BAC8, list at 0x44BA14 + 0x3C·n). New records 265/266 "Param B" (grp 1/2) go after Contour.
- Record bytes: +0 enabled, +2 ID (u16), +5 max, **+6 display type when shown by a knob** (0x42012C finds the
  record by ID), **+7 display type when edited in the menu** (encoder 0x42CDD0; 0xFF = use +6), +8 osc / group,
  +9 name. Display types (switch in 0x424574): 3 value (0x421428), 4 oscillator wave (0x41D5EC), 5 envelope,
  6 filter graph (0x424260), 7 0x41E130. Contour and Core are `04 03`: the wave from a knob, the value from the
  menu; Cobalt's Param A and Param B records are `04 03` too. The Param B records were `03 FF` (the value
  only) until 2026-11-03 and are now `04 03`.
- Wave screen 0x41D5EC draws the 128 bytes at 0x200077F8 + osc·0x80 (the master's last preview for that
  osc). Osc 2 for records 3 / 10 (0x41D5FA) and 4 / 12 (0x41D60E); the value comes from an ID switch
  (0x41D624, one of the 20 below); the title (0x41D8B6) is `"%d - %s"` (0x44675C) with the Contour name for
  2/3, the record name for 9/10, else the name alone. Record change 0x41F1FC(new): leaving a wave record
  (2, 3, 4, 9, 10, 12: mask 0x587 on record − 2, at 0x41F6F6) for a non-wave one sends B0 C0 00; entering
  2 / 9 sends B0 C0 01, 3 / 10 / 4 / 12 B0 C0 02 (0x41F450–0x41F46E), unless already current. The tool hooks
  all three: records 265/266 count as wave records, ask for osc 1 / osc 2, draw osc 2's wave for 266, and are
  titled `"%d - <B name>"` with the same names as the value screen's title hook below.
- Value-to-text 0x41BB4C(record index, value, out): Core names (records 9/10) from 17-byte table 0x4478FC with
  a clamp at 0x41BD6E; extended to 96 names. The title for Contour (records 2/3) comes from 13-byte table
  0x445254 indexed by Core (literals 0x41E12C, 0x422554); extended with Cobalt's Param A names (Cobalt panel
  0x44447C: 40 × {A name, B name}). Hook 0x421604 titles records 265/266 with the B name on Cobalt Cores.
  Core setter clamps 0x427702/0x42771A → 95.
- 20 ID switches (`cmp rN,#0xC3`; list in `CarbonPanel.ID_SWITCHES`) get 0xB4/0xB7 cases cloned from ID 0x12
  (XMod, +0x08) with the offset changed: `tbh` switches through a pre-dispatch stub, the two `ldr pc` tables
  (0x41FDE4, 0x42DB0A) by table entry.
- Front-panel knobs: handler 0x435DE0(_, delta) gets the knob index from 0x435AC0 and switches over 27 cases
  (`tbh` at 0x435DFE). Each case loads r9 = current value, r0 = max, r10 = ID and branches to 0x435EA4, which
  clamps, calls setter 0x426D2C, sends (0x42542C, 0x425EE4) and shows the parameter (0x42012C). Two modifier
  layers: UI state 0x2000CDB4 +0 points at the **shift** button's held flag (button 16, 0x200050E0 + 16·12 + 5;
  shift+Level1 = Glide, shift+Level2 = Drift, shift+Contour = Core, shift+Tune1 = Fine) and +0xD is **Patch**
  held (button 0x12; Patch+XMod = Free Run, Patch+Cutoff = Type). Patch cases are tested first, and they set
  0x200074D2 so that releasing Patch (release handler 0x433674, case 0x12) skips its own action. Buttons
  are 12-byte objects at 0x200050E0 (+0 press time, +4 handled, +5 held); press handler 0x432B78, matrix scan
  0x435108.
- Patch+Contour1/2 → Param B (until 2026-11-03 Patch+Level1/2, knob cases 14 / 16 at 0x436004 / 0x436190):
  the Contour1 (knob 2, 0x4362A4) and Contour2 (knob 5, 0x43639E) cases begin `ldr r3,=UI ; ldr r3,[r3]`,
  as the Level cases do (their shift layer is Core); stock has no Patch+Contour case. The tool replaces those
  two instructions with a `b.w` to a stub. If UI+0xD is set, the stub loads +0x66/+0x67, sets 0x200074D2, max 127, ID 0xB4/0xB7 → 0x435EA4. Otherwise it redoes the two
  loads and returns. The mod-destination table 0x444364 has 127 (none) for 0xB4/0xB7, as for Free Run.
- Wave screen checked in unicorn (2026-11-03, scratchpad `test_wave.py`, both builds): record changes among
  Tune1, Contour1/2, Core1, Warp and Param B 1/2 send the stock requests (Param B 1 like Contour1, 2 like
  Contour2, B0 C0 00 on leaving for a non-wave record, nothing when staying); Patch+Contour1/2 through the knob
  handler select record 265/266 with display type 4 and send B0 C0 01/02; the draw picks osc 2 only for 266
  and titles `1 - Param B` (Carbon Core), `2 - Spread` (Cobalt), `2 - WavMod` with the WavMod name as value.
  Not checked end to end: the panel ↔ master preview loop with a Param B change (on hardware).
- Checked: boot copy, menus, names, title hook, and encoder edits of records 265/266 through the encoder
  handler 0x42CDD0 (updates +0x66/+0x67 and sends 0xB4/0xB7 through 0x42542C and 0x425EE4 exactly as a Core
  edit does). Knob handler in unicorn: Patch+Contour1/2 update +0x66/+0x67 (clamped 0–127), send 0xB4/0xB7 and
  set 0x200074D2; without Patch, Contour1/2 and Core (shift) behave exactly as stock.
- Patch+Warp → Distortion (2026-11-04): the Warp case (knob 18, 0x43627C: `ldr r3,=patch ; movs r0,#0x7f ;
  ldrb.w r9,[r3,#0x17] ; mov.w r10,#0x21 ; b 0x435EA4`) has no shift or Patch layer. The tool replaces its
  first two instructions with a `b.w` to a stub: with UI+0xD set it loads +0x02, sets 0x200074D2, max 127,
  ID 0xC1 → 0x435EA4; otherwise it redoes them and returns to 0x436280. The mod-destination table 0x444364
  had 127 (none) for 0xC1; since Distortion became mod destination 59 it has 59, so Patch+Warp while
  assigning a source assigns Distortion (see "Distortion as a mod destination").
  - Checked in unicorn (2026-11-04, both builds; boot to main, then the knob handler with knob index 18 and
    UI+0xA = 0x7F, no mod source): Warp alone sets +0x17 (clamped 0–127) through the setter, MIDI out and
    send with ID 0x21 and leaves 0x200074D2 clear; Patch+Warp sets +0x02 (clamped 0–127) with ID 0xC1,
    leaves +0x17 and +0x65 (Free Run bit) alone and sets 0x200074D2. The display call 0x42012C(0, id) finds
    record 13 (Warp) or the Distortion record (275, 267 without multi) at Filter menu 5 position 2 / 3.
    Not checked: the Patch release and the screen drawing on hardware.
- MIDI (`iron.py` panel step 7, checked on hardware 2026-10-30): MIDI out 0x42542C(ch, id, val, flags)
  sends IDs < 0x80 as CC id. IDs ≥ 0x80 go through 0x424A68(msg, out[12]), a `tbh` on ID − 0x80 (0x47 cases)
  that fills CC 99/98/6/38 (r4 = MSB, r2 = LSB, r3 = data MSB, value in CC 38; common tail 0x424B0C) or returns
  0. It sends them in the order 99, 98, 38, 6. MIDI in (USB 0x429724, DIN 0x4297F4) collects the CCs and on
  CC 6 calls 0x428E0C → 0x4248F8(nrpn, out), the reverse map (switch on MSB 0x20–0x24), then setter 0x426D2C
  and `B0 id val` to the master. Neither knew 0xB4/0xB7. The tool hooks both entries: out 0xB4/0xB7 → 36:13
  / 36:14, in 36:13 / 36:14 → 0xB4 / 0xB7. Stock Carbon 1.1 uses MSB 36 LSB 0–3 and 5–12.
- While [0x200074EA] is set, the panel also forwards a parameter if its byte in 0x44568C (one per ID,
  0–0xC6) is 1. That table is read by MIDI out (0x42542C), the queue to the master (0x425654), values coming
  back from the master (0x4290CC; the forward comes before that handler's own ID cases) and a loop over the
  patch's IDs at 0x428D34. The forward goes to 0x424F68 (a 0x400-byte ring buffer, status r0 − 0x50; these
  callers pass 8, so B8), where the MIDI-in handler also forwards messages for channels above 8, so it is
  probably the polychain partner. [0x200074EA] is normally 0: it isn't an editor-session flag (an earlier
  reading here). The app gets parameters from 0x42542C's flag-1 output (0x415784, gated by [0x2000A3A4])
  whether or not the table has them: with [0x200074EA] clear, 0x42542C falls through to it for flags 3, which
  is how Param B from the panel reached the app. The tool sets 0xB4/0xB7 in the table anyway, so Param B is
  forwarded like the stock parameters.

## Argon8 wavetables (slave 3.2)

Tool: `tools/argon_wavetables.py` (`extract` dumps the stored banks as WAV, `build` writes a flashable
set with replaced banks). On hardware (2026-10-20): custom names display and bank changes work once the
panel is padded to whole flash pages (see the hang report below). The wave display fix is not yet tested.

- **Renderer** `0x419228(float *out, int len, uint bank, int wave)`: `bank` 0x00–0x23 (36 banks) plus 0x7E
  (a special square; 0x24–0x7D render nothing), `wave` 0–4 (5 waves per bank; wave 4 is the switch default).
  - Banks 0x00–0x17 call generator functions (procedural, not yet mapped). Banks 9 and 10 also copy
    3 stored waves.
  - Banks **0x18–0x23 (60 waves)** copy 1024 int16 samples from flash × 1/32767.
  - Bank 0x1B's samples live in `.data` (RAM 0x204005EC, copied at boot from flash 0x4964CC+0x5EC).
  - The compiler folded each wave's first sample into a `vldr` literal. 33 of these are single-use
    (safe to patch). Four (0x419944, 0x41A4A0, 0x41A7B8, 0x41A104; all 0) are shared by 6/7/3/6 waves,
    so those slots need sample 0 = 0.
- **Mip builder** `0x41aa48(len=1024, osc, bank)`: renders the 5 waves into RAM 0x2040C9C0. Each one
  goes through an FFT (complex FFT @ 0x44AE3D, instance @ 0x49366C), and 12 band-limited levels are
  built by halving the harmonic count. A per-oscillator mode byte (RAM 0x2040A0D4[osc]) of 9 or 10
  caps the harmonics at 256 or 128. So the firmware band-limits any single cycle it is given.
- Only the slave renders waves (the master has no bank switch). Within the scanned literal pools,
  nothing besides the renderer references the stored samples. Pointer arithmetic from other
  bases can't be fully ruled out statically.
- The slave also holds 34 cycles of 256 interpolation-pair words, `(x[n+1], x[n])` per 32-bit word, at
  0x44F3EC–0x4573EC (sine @ 0x451FEC, saw @ 0x44F3EC, …). These are probably the basic/LFO shapes, not yet traced.
- Panel parameter table @ 0x453374 (260 × 32-byte records: `01 00 id16 min max f6 f7 grp name`).
  Osc1 Bank = id 62, max 35. Osc2 Bank = id 63, max 126 (the meaning of 126 vs 35 isn't known yet).
  Osc Wave = id 16/17 (0–127), WavMod = id 3/13 (0–32).
- **Bank names are panel-only.** They are not in the wave data, the slave, or the master. The panel's
  parameter display routine `0x41CFE0(kind, value, out)` handles `kind` 10 (Osc1 Bank) and 11 (Osc2 Bank)
  as a chain of `if (value == n)` branches. Each branch copies a literal string with an **inlined,
  fixed-length strcpy** (strlen+1 bytes). Strings sit at 0x449ED8–0x44A01C. Values 0x00–0x23 = the 36
  factory names. Osc2 only: 0x7B "PWM", 0x7C "Clocked Noise", 0x7D "Sine Noise", 0x7E "Square Noise"
  (hence its max of 126). 0x24–0x7A display an empty string.
  - Renaming in place means a new name can't be longer than the old one; shorter names are padded with NULs.
  - The tails "1" (0x449EE0) and "2" (0x449EE8) of "002 1"/"002 2" are also used by unrelated code
    (0x419BB2, 0x419BC4, 0x41EA56, 0x419BF6, 0x419C08), so don't edit them in place.
  - Each bank's pointer literal is loaded once, so pointing it at a new string in free panel flash is safe,
    but the copy length stays fixed. Longer names, or names for added banks, need the branch replaced by a table lookup.
  - **What `argon_wavetables.py build` does:** at 0x41D010 the routine runs `bls.w 0x41D1E8` (taken for kinds
    10/11). At that point r3 = value, r4 = output buffer, `{r4,r5,r6,lr}` has been pushed, and every case returns
    with `pop {r4,r5,r6,pc}`. The tool retargets that branch to a 32-byte stub appended at the old image end
    (0x456E00):
    - `value ≤ 0x23` → strcpy from a 36-entry pointer table (stock entries keep their original strings);
    - otherwise → `b.w 0x41D1E8`, so the Osc2 extras and blanks behave as before.
    - 0x41D1E8 has no other entry. Names are capped at 13 characters ("Clocked Noise" already uses this path)
      and limited to the panel's name-entry charset @ 0x452694.
    - Assumption: the panel's Bank value is the same number the slave renderer switches on. The panel's wave
      display indexes its table by the same value (below).
  - **Hardware report (2026-10-20): the first named build hung as soon as the bank was changed. Fixed by
    padding the panel image to whole 512-byte pages** (confirmed on hardware). Ruled out offline first:
    - name-buffer overflow (all 5 callers of 0x41CFE0 pass 20–30-byte buffers);
    - MPU/CMCC execute restrictions (the panel configures neither);
    - stub encoding (disassembly checked).
    That build's panel image ended half-way through a 512-byte SAM4E page (0x46F00); the stock Argon panel is an
    exact page multiple (0x46E00). Inference: the Argon panel bootloader doesn't program a partial final page, so
    the stub stayed erased and faulted. **Keep every patched Argon panel a whole number of 512-byte pages.**
- **The panel draws the oscillator wave from its own copy**, not from the slave. Table @ 0x44AAA8: 36 banks ×
  5 waves × 128 bytes (to 0x4504A8), entry `bank * 5 + wave`, read only by the draw code at 0x41F136/0x41F290
  (pool word 0x41F348). Each byte is 0–62 with 31 = zero; it is drawn as `63 - b`, so positive is up. The draw
  routine crossfades entry `c` and `c + 1` with `c = Wave >> 5` and weight `(Wave & 31) / 32`. One path first
  converts the 128 points to floats (`(63 - b) / 31.5 - 1`, RAM 0x2000E434 + slot·0x200) and runs them through
  0x418AA1, the WavMod (`wavmod(pts, 128, mode)`, ported to Iron's master: see "Argon oscillators on Carbon").
  - Factory entries for banks 0x18 and 0x1A–0x1F match the slave samples as `round((s / 32767 + 1) * 31)` at
    every 8th sample (±1). Entries for **0x19 and 0x20–0x23 don't match their slave waves or any other slave
    data**, so the stock display already differs from the sound there. The slave renderer copies those banks
    straight from the addresses in the tool, so the sound side is right.
  - The build rewrites the entries of replaced banks in place (no size change). `--stock-names` still does this.
- Free slave flash: image ends at 0x499B00. The MCU must be a 384 KB-SRAM SAM E70/S70 (SP = 0x2044FD08),
  which come with ≥1 MB flash, so there is ≥ ~360 KB free for added banks.

Next steps for *adding* banks (instead of replacing): hook the renderer's `0x24–0x7D` default case to
read from a table appended after 0x499B00. Then raise the panel's Bank max (record @ 0x4534B4/0x4534D4)
and check whether the master clamps or rescales the bank value on its way to the slave.

## Argon oscillators compared with Carbon and Cobalt (2026-11-03)

First step of porting Argon features to Iron: which Argon oscillators already exist on Carbon or Cobalt.
Method: headless Ghidra decompiles of the three slaves, plus unicorn runs of the firmwares' own code:
- Argon: bank renderer 0x419228 (all 36 × 5 waves) and WavMod 0x414038 (all 32 modes on every wave).
- Carbon: wave generator 0x411950 (its 53 source waves), and Cores through the real dispatcher 0x41A130 after
  0x4114B0 / 0x411E9C init and the Core loader 0x411DE0. Pitch 93.75 Hz (voice pitch 0x2042E9E4 + v·40 + 32),
  so one cycle is 1024 samples at 96 kHz. Contour 0–127.
- Cobalt: its algorithms, run through an Iron slave (Cores 56–95, Contour = Param A, Param B 0).
Waves were compared with DC removed, band-limited to 200 harmonics, at the best circular shift (also tried
inverted and reversed).

**Argon's oscillator engine (slave 3.2).**
- Each oscillator plays a bank's 5 waves, crossfaded by Wave. WavMod is a **static** transform of each
  1024-sample wave (`wavmod(buf, len, mode)` 0x414038, no amount). The mip builder 0x41AA48 applies it before
  the FFT band-limiting. The int16 mip tables are reached through .data pointers 0x2040058C (osc 1) and
  0x204005BC (osc 2).
- Osc2 extras, per voice (voice structs at 0x204214F8, stride 0x4A0): +0 noise on, +1 noise kind (0 Clocked,
  1 Sine, 2 Square), +2 PWM on. The Bank setter (ID 0x3F, 0x44796C) sets them.
- OscMod Mode (+0x470, the panel value >> 4) selects one of 8 renderers. There are three sets: Osc2 wavetable
  (switch 0x440B58), PWM (0x441022) and noise (0x440C7A). Each oscillator is two detuned sub-oscillators
  (Spread), averaged. The path is int16, and Mix crossfades Osc1 and Osc2.

  | Mode | WT | PWM | Noise |
  |---|---|---|---|
  | 0 Phase Mod | 0x41F6CC | 0x426EA8 | 0x42E5D0 |
  | 1 Ring Mod | 0x41AD74 | 0x420F54 | 0x428DF0 |
  | 2 Amp Mod | 0x41B720 | 0x421CE0 | 0x429A2C |
  | 3 Hard Sync | 0x41C0DC | 0x422A70 | 0x42A674 |
  | 4 Wind Sync | 0x41CFF0 | 0x423CF0 | 0x42B7AC |
  | 5 Shaper | 0x41DA54 | 0x424B34 | 0x42C4C0 |
  | 6 Inverter | 0x41E57C | 0x425A3C | 0x42D278 |
  | 7 Sync RM | 0x420070 | 0x427C48 | 0x42F220 |

- **The panel's value order is not the string order** (the strings at 0x449E84 / 0x44A544 are in another
  order). Mode (switch 0x41D190): 0 Phase Mod, 1 Ring Mod, 2 Amp Mod, 3 Hard Sync, 4 Wind Sync, 5 Shaper,
  6 Inverter, 7 Sync RM. WavMod (switch 0x41E40A): 0 off, 1–3 Derez 1–3, 4–5 Crush 1–2, 6–8 Resample 1–3,
  9–10 Simplify 1–2, 11–12 Dual Rect 1–2, 13 Tri Fold, 14 Sine Fold, 15–17 Shaper 1–3, 18 Cubic PS, 19 Scrunch
  PS, 20 SineReadPS, 21 Ror PS, 22 Rubber, 23 WinAmpSyn, 24 Reso Sync, 25 HalfRect, 26 HalfRectInv, 27 Shaped
  RM, 28 Symm Signs, 29 Mirror, 30 Half Rev, 31 Digital Wrap, 32 Sign Sub. The code agrees: mode 13 is a
  triangle fold, 18 reads the wave at phase³, 29 compresses the cycle into its first half and mirrors it.
  Simplify (9/10) is also the mode byte the mip builder tests to cap harmonics.

**Carbon's wavetables.** Each Core loads one source wave (Core → wave number table 0x4697F0; loader kind
0x4521B8). Waves 0–5 are computed: sine, tri, saw, square, random, tri+saw. Wave 6 is none (PWM, noise and
Reso Cores). Waves 7–52 are 46 stored float tables of 1024 samples, through .data pointer table 0x20403340
(flash 0x430BA0–0x4698D0). 0x411B3C builds int16 mips from them, 13 levels in 5 slots per oscillator (pointer
table 0x20412620, buffers from 0x20413594 in .bss). This is the same design as Argon's mip builder.

**Results.**

| Argon | Carbon / Cobalt counterpart | Verdict |
|---|---|---|
| VA bank (0x00): sine, tri, square, saw | Carbon waves 0–3; Cobalt VA Sweep passes through sine (A 0), tri (A 32) and saw (A ≈ 64) | exact for the 4 shapes. VA Sweep's path between them differs from Argon's crossfade, and it goes on to pulses above A ≈ 100 |
| the other 35 banks (procedural 0x01–0x17, stored 0x18–0x23) | none. None of Argon's 60 stored waves are in Carbon or Cobalt as int16 or float. Against Carbon's 46 stored waves the best scores (including WavMods and morph positions) are at chance level | none |
| WavMod 13 Tri Fold | Carbon Fold family (Fold Tri, the three Lofi Folds, Lofi Fld WT 1/2): same formula `|g·x − 3 − 4·floor((g·x − 1)/4)| − 1`, with g from Contour instead of 2.5. Fold Tri at Contour 19 = Tri Fold within 0.5% | exact, as one setting |
| WavMod 1–3 Derez | Carbon Derez family: same idea (hold the wave for N steps per cycle). Argon: 128 / 64 / 32 steps, raw. Carbon: 2–2047 steps from Contour, BLEP anti-aliased | close |
| WavMod 19 Scrunch PS | Carbon Scrunch WT 2 / 4 at Contour ≈ 72–75 (corr 0.97–0.98, ~20% error); not WT 1 / 3 | related |
| WavMod 30 Half Rev | Carbon stored wave 51 (Dual Inv WT 1's source) = Argon saw + Half Rev, reversed (max error 0.002) | one table |
| the other 25 WavMods | none. The Carbon families with similar names (Shaper WT, Rev WT, Win Sync, Alt Sync, Squash, Pinch) don't reproduce them at any Contour | none |
| Mode Ring Mod | Carbon XCore 0, `o2 + x·(o1·o2 − o2)`, with the oscillators swapped (see "Argon OscMod vs Carbon XCore") | exact, checked |
| Mode Amp Mod: osc 1 → `o1·(o2 + 1)/2` | Carbon XCore 0 at XMod ≤ ½, oscillators swapped (same section) | exact, checked |
| Mode Phase Mod: osc 2 output · amount³ added to osc 1's phase | none between two oscillators. Carbon PM WT / PM Tri and Cobalt FM Saw/Squ/Tri modulate themselves | none |
| Mode Hard Sync, Wind Sync | osc 1 syncs **itself** (same section). Carbon Hard Sync / Win Sync Cores and Cobalt H-Sync / Wind Amp Sync do the same on their own waves. Not compared numerically | same family, not on Argon's banks |
| Mode Shaper, Inverter, Sync RM | none (same section) | none |
| Osc2 Clocked Noise | Carbon Clocked Noise: same sample-and-hold design, clock `1/(150·k + 1)` per sample. Argon's k is (Osc2 Wave)², Carbon's is Contour³. Different random source: Carbon and Cobalt share an LCG (×0xB5F99 + 0xF75) that Argon doesn't use | close |
| Osc2 PWM, Sine Noise, Square Noise | Carbon PWM Basic and Reso Noise, Cobalt PWM, Filt Noise and Noise AM. Not compared | unverified |

What this means for a port: Argon's tables (35 banks), most WavMods, and the two-oscillator modes other
than Ring Mod don't exist on Iron. Carbon already has wavetable playback infrastructure of the same
shape (a 1024-float wave → int16 mips, 5 slots per oscillator), which may be reusable for Argon banks.

## Room for all of Argon's oscillators on Iron (2026-11-03)

Offline estimates only: Iron images decoded from a built set, Argon sizes from call-graph closures over
the Ghidra decompile (literal pools included), Carbon's mip layout read from RAM after its init in unicorn.

**Type numbering.** Argon adds 40 types (36 banks + PWM, Clocked, Sine and Square Noise), so 136 in all.
That supersedes the 2026-10-21 "128 is enough" decision above. The type can't simply be 8 bits wide: patch
bytes are saved masked to 0x7F, dumps are SysEx, and panel → master → slave send `B0 id val`. Agreed
(2026-11-03):
- Keep the flat list and add a bit 7 per oscillator: 0–55 Carbon, 56–95 Cobalt, 96–131 Argon banks 0–35,
  132–135 the Osc2 extras, 136–255 free (custom banks). Existing Carbon and Iron patches keep their
  numbers. A 2-bit family field would renumber the Cobalt types already saved as 56–95.
- Store bit 7 in XCore's byte +0x65 (Carbon 0–5, bits 0–2): bits 0–3 combine mode (room for Argon's 8 OscMod
  modes as 6–13), bit 4 Osc1 type bit 7, bit 5 Osc2 type bit 7, bit 6 spare (Osc2 Tune Mode?). Stock patches
  have bits 4–6 clear. Readers of +0x65 must mask; the Carbon slave has 5 `ldrb [#0x65]` (0x41F072, 0x41F492,
  0x4298DE, 0x42AE16, 0x42B358), next to the type readers at 0x42A1B4/D4, 0x42AE98/9E, 0x42B456/5C.
  Master (≤ 10) and panel (≤ 19) counts include other structs; not audited.
- Transport: new link IDs for the two bits (above 0xC6 like the multi IDs). Panel sends bit 7 first, then the
  type ID; the type setter does the load using the stored bit. External CC 62/63 keep selecting 0–127 (panel
  clears bit 7); the full range needs an NRPN. Knob, encoder, setter clamps, names (17-byte table, 96 → 136+)
  and the patched MODALapp need the new range.
- Argon Spread (7 bits) had no byte yet, and was deferred until it was clear how it fits Carbon's oscillator
  stage. It is +0x63 now: see "Freeing +0x63" and "Argon Spread on Iron".

**Free space in Iron** (image ends: slave 0x4A7400, master 0x48F000, panel 0x451A00).

| | flash | RAM |
|---|---|---|
| slave | ~355 KB to 0x500000 (1 MB part, see below), + ~17 KB in gaps | 0x20431AA8–0x20440000 (57 KB) and 0x20444AAC (end of glue view) – 0x2045F000 (105 KB): ~163 KB |
| master | 52 KB (to user storage 0x49C000) | ~43 KB (0x2044FFF0–0x20452000, 0x20452254–0x20454000, 0x2045413C–0x2045B000) |
| panel | ~185 KB (to 0x480000 on a SAM4E8) | record copy ends 0x2001FE60, multi RAM at 0x2001FF00: 5 more records fit, then the newlib heap |

**Argon slave oscillator cost.**

| part | flash | RAM |
|---|---|---|
| bank renderer + procedural generators (closure of 0x419228) | 26 KB | — |
| WavMod 0x414038 | 5 KB | — |
| mip builder 0x41AA48 + FFT | 5 KB | scratch 0x20403920, 0x2040A17C, 0x2040C9C0 (~20 KB) |
| wave data: 60 stored waves (120 KB), generator tables, FFT tables (149 tables, 0x457BEC–0x49366C) | ~210 KB (span 240 KB) | — |
| bank 0x1B (in `.data`) | 10 KB | 10 KB unless read from flash |
| 24 OscMod renderers (closure) | 82 KB | small per-voice state |
| mip tables: 2 osc × 5 waves × 12 levels × 1024 int16 (`level·0x800`, index `& 0x3FF`) | — | **240 KB** |

- Flash: ~330–360 KB against ~370 KB free. **It fits only just**: the slave is a 1 MB part (below).
- RAM: ~270 KB against ~163 KB. **Doesn't fit in Argon's layout.** Carbon's mips are 10 KB per slot
  (0x20413594–0x2042C594, 100 KB for 2 × 5): levels 0–3 share one 1024-sample table, levels 4–11 are
  512-sample tables, 12 = 11. Those buffers are free whenever that osc isn't on a Carbon wavetable Core.
  Storing Argon's levels in that layout (or a slightly larger one) fits; see the sound test below.
- Master: the panel needs wave previews. Argon's panel keeps 36 × 5 × 128 B (23 KB) and runs WavMod on
  them. In Iron the master sends previews, so ~23 KB of tables + WavMod there (52 KB free).
- Panel: names are small. Records beyond 5 need the record copy moved down into the heap.

**Hardware: the slaves are 1 MB parts.** Forum photos of an Argon8 (main board "Modal Electronics 2019",
rev 3.0.6; elektronauts thread 103786, post 788) show three Atmel **ATSAMV70Q20** (1 MB flash, 384 KB SRAM):
- U1 with an ISSI IS42S16100H-7TLI SDRAM (16 Mbit) next to it: the master. The Carbon and Argon masters
  reference the SDRAM controller (0x40084000; literals at Carbon 0x411B3C, 0x443BA4) and 0x70000000
  (e.g. 0x411A68). What they keep there isn't traced.
- U4_B0 and U4_B1: the two slaves. Their SDRAM footprints U5_B0/U5_B1 are empty, and the slave images never
  touch the SDRAM controller.
- The slave app doesn't read its flash size (the only EEFC access, 0x4103A4, sets wait states). Only one
  unit was seen; Carbon/Cobalt boards are assumed to be the same.

**Argon's reader and builder** (slave 3.2, from the Ring Mod WT renderer 0x41AD74 and the voice code at
0x440914):
- **Argon runs at 44.1 kHz**: increment = f / 44100 (0x440AC0), with f clamped to 18 kHz.
- Each sub-oscillator reads 2 adjacent levels × 2 neighbouring waves (Wave crossfade): table = pointer[wave]
  + level·0x800, index `& 0x3FF`, int16 linear interpolation, then int16 crossfades.
- Level choice: count k in 0–10 with NOTE[12k] < f, where NOTE (RAM 0x204036D0) is the MIDI note → Hz table
  (8.18 Hz × 2^k). +0x48 = min(count, 10), +0x49 = that − 1; weight +0x58 = 1 − (f − NOTE[12(c−1)]) /
  (NOTE[12c] − NOTE[12(c−1)]), linear in Hz. Level 11 is never read.
- Builder 0x41AA48 (measured on its output): levels 0, 1 and 2 are identical (in all 14,940 cases tested,
  WavMods and Simplify included); level L ≥ 3 keeps harmonics up to 512 / 2^(L−2). The top harmonic of each
  level keeps only its cosine part (the copy loop counts floats, not complex bins), and every level is
  normalized to peak 32500. Carbon's builder keeps the same harmonic counts (its level L+1 = Argon level L)
  but not these two quirks.

**Sound test: Argon waves in Carbon's layout** (2026-11-03; scratchpad `fmt_test.py`, `fmt_run.py`).
Reference: Argon's builder (emulated) and a model of its reader, at 44.1 kHz. Notes 24–108 every 6 semitones,
all 36 × 5 waves (WavMod off), plus 6 banks × 11 WavMods. Metric: in-band (< 20 kHz) harmonic magnitudes,
gain-matched relative error in dB (Hann, 0.34 s).

| candidate | result |
|---|---|
| Carbon's own Core reader (Argon wave in place of wave 41, Core 33 PM WT 1 at Contour 0, through 0x41A130) | close at low notes; worst −16 to −6 dB at notes 48–84 and −5 to −0 dB above; brighter and more aliasing up high |
| Carbon's builder + Argon's reader | worst −24 to −0 dB from note 54 up (the builder quirks above matter at high notes) |
| **Argon's builder, levels stored in Carbon's 10 KB slot** (L0 = L1 = L2 at 1024, L3–L10 decimated 2:1 to 512; exact, content ≤ 256 harmonics) | median −46 to −93 dB. Worst −14 dB at note 36 (C2), −17 to −39 dB at notes 30–60: linear interpolation on the 512-sample level 3–6 softens the top harmonics of low notes, up to 24% lower spectral centroid on the brightest waves |
| same, L3–L4 kept at 1024 (12 KB per wave, 120 KB) | identical to Argon up to note 48; worst −39 dB above |
| same, L3–L5 kept at 1024 (13 KB per wave, 130 KB) | identical up to note 60; worst −45 dB above |
| Argon's tables played at 96 kHz instead of 44.1 kHz | worst −44 dB (low notes), below −58 dB from note 42 up |

So: keep Argon's builder; store levels 0–4 at 1024 samples and 5–10 at 512 (12 KB per wave, +20 KB over
Carbon's buffers), and run the reader at 96 kHz with increments f / 96000. The renderers' table reads need
per-level pointers, and the index and wrap mask must follow each level's length. Not tested: CPU cost,
Spread, and the OscMod renderers themselves.

## Argon oscillators on Carbon (`tools/iron.py`, 2026-11-03)

Status: checked in emulation (unicorn) only, not yet on hardware. Types 96–131 = Argon banks 0–35, with
Contour = Wave and Param B = WavMod (`B·33 >> 7`, 0–32). Types 132–135 = PWM, Clocked, Sine and Square Noise
(see "Argon PWM and noises" below); all three MCUs clamp to 135. The OscMod modes are XCore 6–11 (see "Argon
OscMod on Iron" below) and Spread ("Argon Spread on Iron").
`carbon_cobalt.py` was renamed `iron.py`; `build` now also takes the Argon8 3.2 directory.

**Slave.**
- Copied from the Argon 3.2 slave: code 0x412E40–0x41AC10 and 0x44A744–0x44D210 (the bank renderer 0x419228,
  WavMod 0x414038 and builder 0x41AA48 with everything they call: 154 functions, traced by recursive descent
  over branches, `tbb`/`tbh` tables and code pointers in literal pools), data 0x457BEC–0x49648C (their tables,
  the 60 stored waves, the FFT instance 0x49366C and its twiddle/bit-reversal tables, whose two pointers are
  relocated too), and bank 0x1B's samples from the `.data` image (RAM 0x204005E8–0x20402DEC, never written).
  All at the same address mod 16, from 0x4AA000 (the glue's text before it, 8 KB since the PWM and noises);
  the image ends 0x4F5A00 (then the OscMod glue, to 0x4F7C00; the Argon filters follow, to 0x4FAAB0: 21 KB left).
- Literals: 359 words in the copied code point into these ranges or into the code's RAM (builder spectrum
  0x20403920, complex buffer 0x2040A17C, wave buffer 0x2040C9C0, WavMod scratch 0x2040DA78, mode per osc
  0x2040A0D4, mapped to 0x20431AB0+). A by-value scan over the copies finds exactly the traced set plus two
  chance matches (0x414074 in WavMod's `tbh` table, 0x44BB8C in an untraced pool), which the tool skips.
  The `.data` level pointers 0x2040058C/0x204005BC are read only by the two builder outputs replaced below.
- The builder calls `0x41A99C(len, cbuf, osc, wave, level)` per level (IFFT, normalize, `imag · 32500` →
  int16) and `0x41A8F4(len, osc, wave)` for its fixed-wave fallback; their literals (0x41AC00, 0x41AC08) point
  at the glue's `ar_level` / `ar_fixed`, which keep level 0 (= 1 = 2), 3, 4 at 1024 samples and every second
  sample of 5–10 (12 KB per wave). Levels 1, 2 and 11 skip the IFFT. 8 wave slots live in the glue's `.bss`
  (0x20445000), 2 at 0x20437AE0.
- Glue `tools/glue/argon_glue.c`: `ar_set_core` (Core loader hook) adds the type's bit 7, stores types
  56–135 and builds the tables when the bank or WavMod changed (Square Noise: bank 0x7E); `ar_setter` (setter hook) takes 0xB4/0xB7
  (Param B; a WavMod change sets the osc's reload flag 0x20406F57/58, so the main loop calls the loader
  again), 0xDA/0xDB (bit 7) and 0xC6 (XCore: bits 4–5 kept here, the stock setter gets bits 0–3);
  `argon_render` (dispatcher, types ≥ 96) is Argon's reader at 96 kHz (Wave → position fixed 2026-11-03, see
  "Argon OscMod on Iron"; 32-bit phase in state word 0, so
  Carbon's note-on reset applies). While a build runs the osc renders silence. Core clamps 0x42A1AC/CC → 127.
- Checked: all 36 banks (WavMod off) and 5 banks × 6 WavMods (incl. Simplify 9/10 and 32): every stored level
  equals Argon's builder output bit for bit (330 waves). Rendering through 0x41A130 matches a numpy model of
  the reader to 1.5e-7. Carbon and Cobalt Cores render bit-identically to the previous build. RAM above
  0x20431AA8 starts random. Build: 5.6–7.2 M instructions, 504 bytes of stack (it runs in the main loop);
  render: 23.3 k instructions per block (Cobalt mean 17.9 k, max 25.7 k).

**Master** (`tools/glue/argon_master.c`). Hook on the panel parameter receive 0x44027C (the multi glue's
hook chains onto it): 0xDA/0xDB set +0x65 bit 4/5 and go to both slave links through 0x42AF48 (so in a multi
only to the edited part's slave: the IDs are in the multi's patch-ID bitmap); 0xC6 gets the edit buffer's
bits added before the stock setter stores it and forwards it. XCore setter clamp 0x430642 → stub that clamps
bits 0–3 (to 11 since the OscMod modes) and keeps bits 4–5. Core clamps → 127. Preview hook: the type gets bit 7 from +0x65; types
96–131 use Argon's panel preview table (0x44AAA8, 23 KB copied), crossfaded `(a·(32−f) + b·f + 16) >> 5`
with c = Contour >> 5. That table uses the master's byte convention (31 = zero, 0–63; a square is 63 then 0).
Checked: Carbon/Cobalt previews unchanged, all 360 Argon cases correct, the ID paths in both builds. Types
132–135: see "Argon PWM and noises".
- WavMod on the preview (2026-11-03): with Param B's WavMod (`B·33 >> 7`) ≠ 0, both crossfaded waves first go
  through Argon's panel WavMod `wavmod(float *pts, 128, mode)` (Argon panel 0x418AA0, code 0x4176E8–0x418D8C:
  it and its 23 mode functions, reached through code pointers in its literal pools; 51 literal words, the same
  set by a value scan as by recursive descent). Points in as `(63 − b)·(1/31.5) − 1` (one `vfma`) and out as
  `trunc((x + 1)·0.5·63)`, clamped 0–63, b = 63 − that: the Argon panel's draw code 0x41F138–0x41F2F6. Data: a
  1024-float half sine 0x446518 and sine 0x451600, scratch 0x2000B92C (one copy of the points) → master RAM
  0x2045300C, points 0x20453210. It calls libgcc's f2d/dmul/ddiv/d2f through literals; Carbon's master has that
  whole span (Argon 0x43BE64–0x43C85A) byte for byte at 0x446078, so the literals point there. Its one libm call
  (0x4391A4, newlib **tan**, soft double) is only from Simplify (modes 9/10, `tan(fc·π/44100)` with fc 3200 /
  1600, the one-pole coefficient); the glue's `am_tan` returns newlib's exact results for those two arguments
  (checked: math.tan gives the same bits). The glue is now built for the M7 FPU (`argon_master.c`). Flash:
  +14 KB (master free space after multi: 14 KB). Checked in unicorn against the Argon panel's own WavMod run on
  its image: 36 banks × 32 modes × 2 (osc, Contour) = 2304 previews equal, both builds; the WavMod is
  stateless between calls; B < 4 (WavMod 0) leaves the plain wave.

**Panel** (`tools/glue/argon_panel.c`). The panel keeps the full type in its patch copy +0x31/+0x32.
- Send queue 0x425EE4 (`send(id, value)`: a per-ID byte array 0x20006B18 and an ID list, flushed by 0x425654 as
  `B0 id val`; knob, encoder and MIDI in all use it): 0x3E/0x3F queue 0xDA/0xDB = bit 7 first, then bits 0–6.
  Its second instruction is a PC-relative `ldr`, so the trampoline rebuilds it with `movw/movt`.
- Patch receive 0x428D34 applies a patch through setter(id, value, 1) per byte, so the setter hook
  (0x426D2C, chained with the multi's) moves XCore's bits 4–5 into bit 7 of +0x31/+0x32 when flag = 1 and
  passes the mode on. XCore from MIDI (flag 0) has no type bits.
- MIDI out 0x42542C: a type ≥ 128 goes out as ID 0xDA/0xDB, which the NRPN encoder maps to 36:15/36:16 with
  data MSB 1. NRPN in 36:15/36:16 → ID 0x3E/0x3F, value = CC 6 ≠ 0 ? 128 + CC 38 : CC 38 (the buffer holds
  CC 99/98/6/38 values at +2/+5/+8/+11).
- Records 9/10 max 135, name and setter clamps 135, Shift+Contour knob max (`movs r0,#0x7f` at 0x4362CA /
  0x4363C4) 135 (131 before the PWM and noises). Names: Argon's bank names (checked against its panel
  strings); Contour titled Wave, Param B titled WavMod; value text of records 265/266 on types 96–131 and
  135 shows the WavMod name (hook on 0x41BB4C, chained with the multi's).
- Checked: queue split, setter split, patch receive (+0x31 = 2, +0x65 = 0x13 → type 130, XCore 3), encoder
  on record 9 from 126 to 131 and back (no wrap, the encoder clamps to the record's unsigned max), names,
  NRPN in/out, MIDI out, with and without multi. No panel readers of +0x31/+0x32 use `ldrsb`.
- Hooks on one function are chained by the tool's `hook(..., hooked)`: a later hook's "original" is the
  earlier hook's glue function.

### Argon PWM and noises (types 132–135, 2026-11-03)

Argon has them on osc 2 only, as Osc2 Bank values 0x7B–0x7E. The Bank setter (ID 0x3F, 0x44796C) sets per-voice
flags (voice structs 0x204214F8, stride 0x4A0: +0 noise on, +1 kind 0 Clocked / 1 Sine / 2 Square, +2 PWM on)
and for 0x7E builds bank 0x7E into osc 2's tables (`builder(1024, 1, 0x7E)`, so with osc 2's WavMod): the bank
renderer's case 0x7E is a square in wave 0 (+1 then −1) and the fixed fallback for waves 1–4. The voice code
0x4402F8 picks one of 8 combined osc 1 + osc 2 renderers by OscMod mode (table above). In Ring Mod (PWM
0x420F54, noise 0x428DF0) osc 2 is plain, so that's the reference. Everything below reads Osc2 Wave as
u = usat16(W · 0x86C4 >> 15) (W = Wave << 8, 127 → 0x7FFF; after a one-pole smoother, a = 0.04 at 44.1 kHz).
- **PWM**: float phase 0..1 (+0xCC, increment +0xD0); width w = ssat17(int((u/32768 · 0.474 + 0.5) · 65535)) / 65535
  (0.5 at Wave 0, 0.983 at 127); naive output −1 from the cycle start, +1 from the width on. Each edge adds a
  4-tap residual (polynomials in the sub-sample position d with 1/6, 1/3, 1/24, 1/12, 1/8, 1/4, 1/2 terms) into a
  delay line +0xE8..+0xF4; the naive state enters at tap 1, the output is tap 0, ×30000. The rising edge's
  position is (p − w) / ((w_prev − w) + inc) (+0xF8 = last width), so a moving width stays band-limited; +0xE4
  marks the rising edge done for the cycle, also when it falls in the same sample as the wrap.
- **Noise source** 0x412DD0: xorshift32 (13, 17, 5; seed 1 at init 0x412D6C), sample = (int16)(0x8001 + (x >> 16)),
  128 per block in 0x20409C94; voices 1–3 get it × 0xFD1 / 0x89B / 0x329 (int16).
- **Clocked Noise**: per sample acc += 1 / ((u/32767)² · 150 + 1) (the square rounded first, then one `vfma`);
  when it passes 1 the held value takes the noise sample. From every sample at Wave 0 to every ~167 at 127.
- **Sine / Square Noise**: the noise goes through a fixed-point Chamberlin state-variable lowpass per voice
  (0x20421464, 0x24 bytes): g = f² with f = usat15(0xFFFF − 2u), damping 0x5A66002C (Q30, ≈ 1.41), two steps per
  sample (the first on the mean of the last two inputs, input = noise << 12, `smmulr` products × 4), output the
  mean of the two lowpass values >> 12. f stays 0x7FFF up to Wave 60 and reaches 0 at 122, where the filter stops
  and its output holds (a DC level; 0 in the tests, which start from a cleared filter). The tone: Sine reads the 1024-float sine 0x483D14 at the
  osc 2 phase (linear), × 32500; Square reads osc 2's wave 0 tables with the bank reader's level pair and
  weight. Mix m = usat15(2u) / 32767 (1 from Wave 61): Sine `m·(noise − tone) + tone`, Square
  `m·noise + (1 − m)·tone`, then truncated to int16.
- Output: osc 2's two Spread sub-oscillators averaged, `× 32000 >> 15`, as for the banks; Iron leaves out
  that common factor, as `argon_render` does for the banks.

**Port.** `tools/glue/argon_x2.h` holds the generators (PWM sample, noise tick, noise source, width and mix),
transcribed from the decompile and the disassembly; `argon_glue.c` renders them (types ≥ 132 in
`argon_render`):
- PWM at 96 kHz with increment f / 96000, float phase in state word 0 (Carbon zeroes it on note-on; any value
  outside 0..1, e.g. a bank's integer phase after a type change, restarts at 0).
- The noise part (sample and hold, filter, noise source) is clocked at 44.1 kHz from the 96 kHz loop
  (+44100/96000 per sample, one Argon sample per wrap), so its rates are Argon's. Clocked Noise holds the value;
  the filtered noise is interpolated linearly between the last two Argon samples (one Argon sample late). One
  xorshift stream for all voices and oscillators.
- Tones at 96 kHz with a 32-bit phase in state word 0, like the bank reader (Argon's float phase rounds every
  step to float precision; the 32-bit phase is finer). Square Noise's tables: `build(osc, 0x7E, WavMod)`, so
  Param B rebuilds them; its preview, as on Argon's panel, has no WavMod.
- Contour (with its modulation) → W = Contour · 32512 (0x7FFF at 1); no extra smoothing (Carbon's contour is
  per control sample already). Output in float, without Argon's int16 truncation (the tests never exceeded it).
- Per voice and oscillator: the BLEP state, the clock, the held value and the filter (`xs`, reset when the
  osc's type changes; the .bss starts random, so the glue's init clears the type marks).
- Master: PWM previews as Argon's panel draws them (0x41EF08): 63 for the first (Wave >> 1) + 64 points, then 0.
  The noises use Argon's preview entries 37–39 (entry 36 is empty), copied after the 36 banks, crossfaded as
  the banks. Flash: +1.9 KB tables, +0.3 KB code (12 KB left with multi).
- Panel: names from Argon's panel strings (the name block now runs to 0x44A036), Contour titled Wave, Param B
  titled WavMod on Square Noise and Param B on the other three.

Checked (unicorn):
- `argon_x2.h` compiled on the host, at 44.1 kHz with voice 0's noise stream, against Argon's own Ring Mod
  renderers run on the Argon slave image (osc 1 silent, OscMod 0, Wave smoother set to pass its input): PWM,
  Clocked, Sine and Square Noise, Wave 0–127 (10 values), 55 Hz–9 kHz: every sample within 1 of Argon's int16
  (most bit-exact; the ±1 is the final truncation after differently fused multiply-adds).
- The Iron slave renders types 132–135 (both oscs, 6 Contours, 3 pitches, 6 blocks) equal to a host model of
  the 96 kHz loop to 5e-9; Square Noise's tables equal Argon's builder for bank 0x7E with 6 WavMods; types
  0–131 render bit-identically to the previous build (both builds of the master: previews too).
- Clocked Noise changes value as often per second as Argon's (Wave 10: 21886 vs 21881/s, 127: 258 vs 262/s).
- Panel: names, setter clamp (255 → 135), encoder stops at 135, Param B text and wave-screen titles
  (`1 - Param B`, `2 - WavMod`, `1 - Wave`), both builds; the stock panel tests differ only in the new range.
- Cost per block (incl. dispatcher): PWM 15.3 k, Clocked 8.9 k, Sine 23.9 k, Square 30.4 k instructions (bank
  23.9 k, Carbon's Cores up to 19.7 k, Cobalt up to 25.7 k). Square Noise is the heaviest type in Iron; not
  checked on hardware. Building its tables: 1.7 M instructions.

Open: hardware test; whether the slave update path takes a 949 KB image (the earlier Iron slave was
605 KB); CPU headroom for Square Noise on every voice.

### Argon OscMod vs Carbon XCore (2026-11-03)

Which of Argon's 8 OscMod modes Carbon's XCore modes already give, before porting them. Source: the Ghidra
decompiles of Argon's wavetable renderers (table in "Argon's oscillator engine"), checked in unicorn where
marked.

**Argon's parameters.** Mode = Osc Mode (patch +0x0B, ID 0x15, 0–112) >> 4, per voice +0x470. Amount = OscMod
(+0x09, ID 0x13) << 8, 0x7FFF from 124 (`> 0x7B0C`), smoothed into +0x448, plus the mod matrix. Every renderer
ends `out = o1' + Mix·(o2 − o1')` (Mix 0..0xFFFF): only **osc 1** is changed (o1'), osc 2 is mixed in plain.
Each oscillator is two sub-oscillators (Spread); with Spread 0 they're equal, so below o1 = osc 1, o2 = osc 2,
both −1..1, m = Amount / 32768.

| Mode | what it does to osc 1 | Carbon XCore | needs |
|---|---|---|---|
| 0 Phase Mod | o2 · m³ added to osc 1's read phase (earlier analysis) | none | osc 1's phase input, per sample |
| 1 Ring Mod | `0.9686·o1 + m·(0.9918·o1·o2 − 0.9686·o1)`; Mix's o2 also × 0.9686 | **XCore 0** | — |
| 2 Amp Mod | `o1 + m·(0.9766·o1·(o2 + 1)/2 − o1)` | **XCore 0** at depth ≈ m/2 | — |
| 3 Hard Sync | osc 1 reads its wave at a second phase that restarts at each wrap of its own phase, running at 1 + 5m × the pitch (+0x98 ratio, set by the voice code 0x440960); BLEP at the restart | none | osc 1's phase |
| 4 Wind Sync | the same self-sync without BLEP, the wave × a 1024-float window (0x46CC30) read at the master phase | none | osc 1's phase |
| 5 Shaper | osc 1 through a polynomial morph x → x³ → x⁵ (index m · 1.99, linear between neighbours), anti-aliased by first-order ADAA (antiderivatives x²/2, x⁴/4, x⁶/6; midpoint when the step is < 1e-4) | none (XCore 3 squares osc 2 gated by osc 1) | only osc 1's output |
| 6 Inverter | osc 1 × +1 from its cycle start, × −1 from phase m; BLEP at both switches, scaled by the wave's value there | none | osc 1's phase |
| 7 Sync RM | osc 1 hard-synced to **osc 2** (always, BLEP at the reset), then crossfaded by m into (synced osc 1) × (osc 2 one sample late), × 30000/32768 | none (the ring part is XCore 0) | osc 1's phase, reset by osc 2 |

**Ring Mod and Amp Mod = XCore 0 with the oscillators swapped.** XCore 0 changes Carbon's **osc 2** and sums
both by Level: `L1·B + L2·(A + x·(A·B − A))`, where A is Carbon's osc 2 and B its osc 1. With A = Argon's osc 1
and B = Argon's osc 2 (g = Mix·33000/2^31, 0..1):
- Ring Mod: x = 0.9918m / l, L2 = l = (0.9686(1 − m) + 0.9918m)(1 − g), L1 = 0.9686g. Without the small
  scale factors: x = m, L1 = Mix, L2 = 1 − Mix.
- Amp Mod: `o1 + m(k·o1(o2 + 1) − o1)` = `o1(1 − m + km) + km·o1·o2` with k = 0.4883, so x = km / l,
  L2 = l = (1 − m + 2km)(1 − g), L1 = g: x runs 0..0.5 (0.247 at m = ½), L2 1..0.977. Argon's full Amp Mod is
  XCore 0 at XMod 50% with Level 2 at −0.2 dB.

Checked: Argon's own Ring Mod (0x41AD74) and Amp Mod (0x41B720) renderers run in unicorn (banks 0/0, 5/12,
30/2, Waves and pitches differing per osc, Amount 0 / ½ / 1, Mix 0 / ½, 512 samples each), each sub-oscillator
output recorded: the formulas above give Argon's int16 output to ≤ 2.2 LSB (the int16 truncations).
`scratchpad/om/rm_am.py`.

Differences that remain:
- Carbon's Levels go through its gain curve (0x452298) and are two knobs; Argon's Mix is one linear crossfade.
  The values above are gains, so a converted patch needs the curve inverted.
- With Spread, Argon multiplies sub-oscillator pairs (`(a1·a2 + b1·b2)/2`) rather than the averaged
  oscillators. So does Iron: see "Argon Spread on Iron".
- Rate and format: Carbon combines float at 96 kHz, Argon int16 at 44.1 kHz.

**What has to be ported** (done: see "Argon OscMod on Iron" below, which runs all six on every engine with
a history of osc 2 instead of inside the renderers). Phase Mod, Hard Sync, Wind Sync, Shaper, Inverter and
Sync RM: 6 modes, which fit the 8 reserved XCore values (6–13). Only Shaper works on an oscillator's output alone, so it can be a buffer
stage like XCore 0–4 and work with every engine. The other five need the changed oscillator's phase (Phase Mod
and Sync RM also the other oscillator's output or wraps), so they have to be done inside the renderer and,
without more work, only for the Argon types (96–135). If they follow XCore's convention (Carbon's osc 2 is the
one changed), Carbon's render order (osc 1, then osc 2) already gives Phase Mod's modulator and Sync RM's master
first.

### Argon OscMod on Iron (XCore 6–11, 2026-11-03)

Status: checked in emulation (unicorn) only, not yet on hardware. XCore 6 Phase Mod, 7 Hard Sync, 8 Wind Sync,
9 Poly Shaper (Argon's "Shaper", renamed against Carbon's XCore 3), 10 Inverter, 11 Sync RM, for every
oscillator type. Ring Mod and Amp Mod are XCore 0 with the oscillators swapped (previous section). As
XCore 0–5 do, the modes change Carbon's **osc 2** (Argon's osc 1); Carbon's osc 1 is the modulator / sync
source (Argon's osc 2) and is added by Level 1; XMod is the amount (x = XMod 0–1; Argon's `amount / 32768`).

**Argon's modes in detail** (from the decompiles; the WT renderers in the table above; o1 = Argon's osc 1):
- Phase Mod (0x41F6CC): **linear FM, not phase modulation**: osc 1's phase accumulator gets
  `inc + 0.05 · m³ · o2` per 44.1 kHz sample, so up to ±2205 Hz, through zero.
- Hard Sync (0x41C0DC): osc 1 syncs **itself**. Its reading phase (+0x90, increment +0x94) restarts at
  `frac · ratio` each time its own phase (+0x50) wraps; ratio +0x98 = `1 + 5 · amount / 32767` (voice code
  0x440960, per block), and the mip level is chosen for the scaled pitch. Output `31000 · s` (s = wave / 32500)
  with the 4-tap BLEP (2 samples late).
- Wind Sync (0x41CFF0): the same without BLEP, × window 0x46CC30 (`sin(π i / 1024)`) at the master phase.
- Shaper (0x41DA54): table in the previous section; output `32000 · y`.
- Inverter (0x41E57C): sign +1 from the cycle start, −1 once the phase ≥ `amount / 32768`; BLEP at both
  (height 2 × the wave's value, the threshold's position `(p − m) / (m_prev − m + inc)`); output × 0.91.
- Sync RM (0x420070): osc 1 synced to **osc 2**'s wraps (slave restarts at `frac · inc1 / inc2`, BLEP), then
  `s + m · (ring − s)`, output × 30000. Argon bug: of the two sub-oscillators' ring terms, one is truncated to
  int while still in −1..1 (`(int)(1/32500 · o2 · s)`, then × 30000), so it is 0 almost always, and the ring
  comes out at **half level** (`0.5 · s · o2`). Iron keeps the half level (not the rare ±30000 spikes).

**How Iron does it** (`tools/glue/oscmod_glue.c`). The engines (22 Carbon renderers, 40 Cobalt algorithms,
the Argon glue) don't take a phase input, so every engine's output is treated as a periodic wave at the
pitch the dispatcher gives it (state +0x10):
- A per-voice **history** of osc 2's output (int16 × 16384, 1792 entries) and the block itself (float) are
  read at any time with linear interpolation. Playing osc 2 at phase `α + δ` is reading it `D = P · frac(−δ)`
  samples back (P = 96000 / f). Below 54 Hz (P > 1788) each entry holds the mean of 2, 4 or 8 samples (the
  history is merged or expanded in place when that changes, with some hysteresis).
- α (osc 2's phase) and β (osc 1's) are tracked in every XCore mode as 32-bit phases from the note-on:
  Carbon's note-on reset 0x410F88 zeroes both engines' phases (its two callers' literals 0x41EBBC / 0x41EF30
  go through `om_note`). Cobalt types' output is 16 samples late (the upsampler): their α / β start at −16
  increments.
- Phase Mod: δ accumulates Argon's increment (0.05 · 44100 / 96000 per 96 kHz sample · m³ · osc 1).
- Hard / Wind Sync: osc 2 is rendered at `ratio` × its pitch (the note frequency into the dispatcher's
  pitch setup 0x412594 is scaled by a stub, capped so the slave stays under 9.5 kHz); the master phase runs at
  the unscaled pitch; at each master wrap the read delay jumps to `α(t_wrap) · P` (osc 2's last phase 0) and
  Argon's BLEP takes the step (Hard Sync). Sync RM: the same with β (osc 1) as the master and osc 2 at its
  own pitch, then the ring with osc 1 two samples late.
- Shaper: the ADAA terms in closed form, `(x + xp)/2`, `(x + xp)(x² + xp²)/4`, `(x + xp)(x⁴ + x²xp² + xp⁴)/6`
  (Argon divides by `x − xp`, with the midpoint below 1e-4); same values, no division.
- Inverter: the sign by α, Argon's BLEP and gain.
- Hooks: block function 0x41EF38's entry (`om_block` keeps its output buffer: osc 1's samples are there when
  osc 2 renders), osc 2's two render literals 0x41F274 / 0x41F654 (= dispatcher; `om_render2` renders into its
  own buffer and writes the result), the dispatcher's `vldr s0 ; mov r0,r4 ; blx r2` at 0x41A15C (→ stub →
  `om_pitch(f, osc, state)`), slave XCore clamp 0x4298D6 (5 → 11). XMod per control sample: 0x20412B34, or
  0x20412F34 when its modulation is on (0x20410AAB). The stock combine for XCore ≥ 6 is the plain sum
  `o1 · g1 + o2 · g2`.
- Memory: glue text 8.2 KB after the Argon copy (0x4F5A00); `.bss` 1.3 KB after the Cobalt glue's
  (0x204444B0); histories at 0x2043DAE0 (voices 0, 1; after Argon's two RAM wave slots) and 0x2045D200
  (voices 2, 3; after the Argon glue's `.bss`), 7 KB each. Keyed on a magic word (RAM starts random).
- Master: XCore clamp → 11. Panel: names for 0–11 (17-byte table, new copy; clamp 0x41BCE8), setter clamp
  0x4274D8, record 12's max → 11.

**Argon's Wave position (fix to the bank reader).** All of Argon's renderers place Wave at
`u38 · 4 / 32767` with `u38 = usat16(W · 0x86C4 >> 15)` (0–4.21: the last wave from Wave ≈ 122); Iron's
reader had `Contour · 127 / 32` (the last wave only at 127). `argon_render` now uses `Contour · 4.1787`
(Contour 1: 4.2113), equal to Argon's to 1e-4 without its integer steps, computed per control sample (the
reader is no slower than before). Found because the OscMod comparison didn't match at Wave ≠ 0.

Checked (unicorn):
- Against Argon's own WT renderers (Argon slave image; Spread 0, Mix 0; Iron: osc 2 = Argon's osc 1 bank,
  osc 1 = Argon's osc 2, Level 1 = 0): harmonic magnitudes below 5 kHz of a steady stretch, 3 bank pairs × 4
  XMods per mode (`scratchpad/om/cmp.py`). Max error: Hard Sync 0.24 %, Wind Sync 0.23 %, Inverter 0.28 %,
  Sync RM 0.83 %, Poly Shaper 2.3 % (at full XMod on a saw, where Argon aliases the x⁵); Phase Mod 0.03–0.4 %
  at XMod ≤ 40, sines within 0.3 % except 1:1 / 1:2 ratios at full depth (≤ 3 %, the modulator's phase is
  sampled at 44.1 kHz on Argon), bright waves at full depth up to 20 % (both alias heavily: at XMod 127 a
  110 Hz carrier is read up to 21× faster). Down to 14 Hz (averaged history): syncs ≤ 0.8 %, Phase Mod on
  sines ≤ 0.3 %.
- Identities on Carbon, Cobalt and Argon types: Phase Mod at XMod 0 = osc 2 exactly; Hard Sync at XMod 0 =
  0.954 × osc 2 (2 samples late) to 1e-7; Inverter at XMod 127 = 0.91 × osc 2 to 0.7 %.
- XCore 0–5 through the whole block function: bit-identical to the previous build (24 combinations). 20 types
  (all families) × 6 modes × 3 XMods finite and bounded; 400 blocks of random XCore / XMod / note changes and
  2000 → 12 → 2000 Hz sweeps (history conversions) without a non-finite sample.
- Carbon and Cobalt types render bit-identically to HEAD; types 132–135 as before (model 4.7e-9, Square Noise
  tables 6/6); Argon banks equal the reader model with the new position to 5e-7 (they differ from the
  previous build at Contour > 0, as intended). Master and panel regression outputs unchanged in both builds;
  panel names, setter (255 → 11) and encoder (stops at 11) checked in both.
- Cost (instructions per block, 4 voices, whole block function): Argon bank on both oscs 235k with XCore 0,
  299k Phase Mod, 285k Hard Sync, 267k Poly Shaper, 266k Inverter, 288k Sync RM; Square Noise on both 289k →
  352k with Phase Mod (the heaviest before this was 289k). Per voice in the glue: Phase Mod 18k, syncs
  14–15k, Shaper 9.5k, Inverter 9.2k. Not checked on hardware.

Limits: exact for periodic engines; on noise, chaos and detuned stacks the history wraps one nominal period,
so Phase Mod and the syncs add discontinuities there. The waveform display shows osc 2 alone. The patched
MODALapp names XCore 6–11 (`oscmod`).

### Argon Spread: how it works, and how it fits Iron (2026-11-04)

The analysis the port is based on. Evidence: the Ghidra decompile, Argon's own voice function and all 24
renderers run in unicorn, and experiments on the Iron slave of the time (`scratchpad/sp/`). What was built
differs in places: see "Argon Spread on Iron" below.

**Conclusion: Spread should work on all oscillator types.** It isn't tied to wavetables: on Argon it is a second
copy of the oscillator pair at a pitch ratio. Argon-only would save almost nothing (Argon banks are among the
most expensive types to run twice) and would leave Carbon + Argon patches half spread.

**What it is on Argon.**
- One control for both oscillators: patch +0x0A, ID 0x14, 0–127. Mod destination 0x1F ("Osc Spread").
- Each oscillator has two sub-oscillators: sub 0 at pitch, sub 1 at pitch × t0[Spread]. Output is their mean.
- t0 is the first of three 128-entry tables at 0x48E748, **byte for byte Cobalt's Param B ratio table `co_ratio`
  (0x455D4C)**, which Iron already has. Argon inherited Cobalt's 4-accumulator layout: the voice code fills 8
  slots (stride 0x7C, osc 1 / osc 2 alternating), but every renderer reads slots 0–3 only (read trace of all 24;
  garbage in the other slots leaves the output identical). So t1 / t2 are computed and never heard.

| Spread | panel shows (0x41CFE0, kind 6) | sub 1 |
|---|---|---|
| 0 | number | 1 (subs equal) |
| 1–63 | number | 0.47 … 31.7 cents **flat**, one-sided, ~0.5 cents a step |
| 64–71 / 72–79 / 80–87 / 88–95 | Maj 3rd / 4th / 5th / Oct | 5/4, 4/3, 3/2, 2 |
| 96–103 / 104–111 / 112–119 / 120–127 | Oct 5th / 5th- / Oct- / Oct-- | 3, 3/4, 1/2, 1/4 |

  Within a block of 8 only t1 / t2 move, so Argon has just 8 distinct interval settings. "5th-" is 3/4 (a fourth
  down). Checked on sines: partials at f and f·t0, about equal in level.
- **Unmodulated** (0x442D94 → 0x430814, per block): t0[Spread], no smoothing or interpolation.
- **Modulated** (0x4402F8, when destination 0x1F has a route): Spread < 64: index + fraction, clamped to 0–63,
  interpolated (the fraction is masked `& 0x3F` out of 8 bits, a harmless quirk). Spread ≥ 64: clamped to
  64–127, no interpolation, so it steps. Modulation can't cross between the two ranges.
- **Start phase** (0x4308B0). Free Run off: for index 1–63, sub 1 starts at a pseudo-random phase (table 0x47CB08
  picked by the noise block, scaled per voice, 8 values per slot), sub 0 at 0; for index 0 and ≥ 64 all at 0.
  Free Run on: for index 0 and ≥ 64, sub 1 copies sub 0's phase; detune values leave it alone.
- **Subs pair up across the oscillators.** Ring / Amp Mod multiply a1·a2 and b1·b2; Phase Mod feeds sub k of osc 2
  into sub k of osc 1; Sync RM syncs sub k to sub k. So Spread is really two whole oscillator pairs, averaged.
- **Noise doesn't spread.** Osc 2's noise part is common to both subs (corr 1.000); only the tone part spreads.
  Clocked Noise is unchanged by Spread (output identical at Spread 0, 30, 80). PWM spreads as a wave.

**Does it work on every Iron engine? Yes.** Test (`inst2.py`): render a type at f and a second instance at f·r
alternately, swapping its state around the dispatcher call, and compare each with a reference run alone.

| swapped | Carbon | Cobalt | Argon banks | Argon extras |
|---|---|---|---|---|
| dispatcher state only (0x148 bytes) | 56/56 exact | 0/40 | 36/36 exact | 0/4 |
| + `cv_state`, `cv_hist`, `xs*`, `xs_rng` | 56/56 | 40/40 | 36/36 | 4/4 |

Second row: bit-exact on both oscillators, r = 1.5 and 0.9818 (272/272). So no engine has hidden state beyond
those. Not exercised: Cobalt's `cv_rand` (only reached for unaligned Param B on Spread algorithms; it only sets
start phases). Shared PWM state with a single swap isn't a small error: it blew up to 1e7.

**Start phase on any engine: pre-roll.** Writing a phase into state word 0 only works for some types (Argon banks
as uint32, 42/56 Carbon as float, PWM as float, no Cobalt). Instead, render one discarded block at
f_s = φ · 96000 / 256: the instance then sits at phase φ with no knowledge of its state. Every type periodic
enough to measure hit φ = 1/4 (100/100: 41 Carbon, 22 Cobalt, 36 Argon banks, PWM). The other 36 aren't periodic
at the test settings, so they're unjudged; for noise and chaos the start phase doesn't matter anyway. Cost: one
extra render per oscillator on a note-on block, only at Spread 1–63.

**Design for Iron.**
- Spread 0 skips everything: bit-identical to today, no CPU. Stock patches stay as they are. (Since 2026-11-10 silent
  voices aren't rendered at any Spread: see "Silent voices at Spread 0".)
- `om_render2` renders the second instance of **both** oscillators during osc 2's pass (so only temporary
  buffers are needed), with `om_pitch` applying t0; `co_ratio` already holds t0. Going from Spread 0 to non-zero
  copies the live state into the shadow, so the sub starts in phase, as on Argon.
- Combine per pair, then average, as Argon does. Means-then-combine would add cross terms
  (a1·b2 + b1·a2) and, worse, feed OscMod's history a non-periodic signal, which is its documented failure case
  (see "Limits" above). So XCore 6–11 need a second `struct om` and history per voice, and XCore 0–4 need glue
  copies of their formulas, with the stock combine forced to a plain sum as XCore ≥ 6 does.
- Noise, to match Argon: restore `xs_rng` before the second render, so both instances draw the same stream;
  skip the second instance altogether on Clocked Noise. Carbon and Cobalt noise types have no Argon reference.
- Control: t0 per block unmodulated; a new mod destination with Argon's two clamps. Both have how-to sections.

**The two real obstacles.**

*RAM.* The ~163 KB in "Free space in Iron" is spent: what's left is 1568 + 512 + 334 bytes (2.4 KB, in three
gaps). Needed: dispatcher shadows 2.6 KB, Cobalt 3.1 KB, extras 0.5 KB, buffers 2 KB, `struct om` 0.3 KB, so
~8.5 KB, plus 14 KB for the second histories (22.5 KB). Fix: Carbon's mip pool (50 KB per osc) is untouched
while that osc isn't on a Carbon wavetable Core (0 reads and writes in the trace; the halves are per osc), and
Argon's tables only exist in that case, so 2 of the 10 Argon wave slots (one per osc) can move there and free
24 KB. Still to check: going back to a Carbon Core reloads its tables. Splitting the existing histories in two
would drop the 14 KB, with averaging starting below ~108 Hz instead of 54 Hz.

*CPU.* Instructions per block, 4 voices, whole oscillator stage; "+ Spread" = 8 extra renders (+1.5k each for the
swaps, an estimate) and, for Phase Mod, a second OscMod pass. "Load" adds the Standard filter (168k) against
800k cycles (2.67 ms at 300 MHz). That assumes 1 instruction per cycle, and leaves out the rest of the slave's
block work, so **it ranks the combinations; it doesn't predict real headroom.** 300 MHz is PLLA ×25 (0x20183F01
at 0x4106F8) from an assumed 12 MHz crystal.

| both oscs | now, XCore 0 | + Spread | load | now, Phase Mod | + Spread | load |
|---|---|---|---|---|---|---|
| Cobalt 94 | 176k | 319k | 61% | 232k | 432k | 75% |
| Carbon 20 | 183k | 329k | 62% | 245k | 454k | 78% |
| Spread Saw | 214k | 395k | 70% | 272k | 511k | 85% |
| Argon bank | 235k | 437k | 76% | 299k | 564k | 92% |
| Square Noise | 289k | 546k | 89% | 352k | 671k | 105% |

Reference: Argon's own oscillator stage (both subs always on) is 255–313k per 2.90 ms, 88–108k per ms, and that
is known to run. Iron with Spread is 120–252k per ms, so **it goes beyond anything proven by stock firmware**.
Argon-only wouldn't help: those rows are the same cost either way. Measure first: a test build that forces the
second render with no UI, timed on hardware, before building the rest. If heavy combinations don't fit, the
fallbacks are skipping OscMod on sub 1 or limiting voices, not limiting engines.

**Storage.** +0x63 is free for it: see "Freeing +0x63" below.

**Open at the time.** Hardware CPU test (still open); which knob (Patch+Level2); whether Cobalt's Spread
algorithms (their own 4 subs through the same table) should simply run twice like everything else (they do).

### Argon Spread on Iron (2026-11-04)

Status: first hardware test failed (2026-11-04), on the block deadline: see "Spread and the block deadline". The fix is
checked in emulation only, **not yet on hardware**. Spread is on every oscillator type and every XCore. Patch +0x63, ID 0xC2 (Argon's Osc2 Tune Mode, unused on Carbon), 0–127:
Osc menu after XMod, Patch+Level1 (Patch+Level2 until 2026-11-04, the knob Spread has on an Argon8), NRPN 36:18, mod
destination 60 "Osc Spread" (after Osc XMod in the Dest list). Up to 63 it shows a number, then Argon's interval names.

**Second instances without copying.** The dispatcher's state pointer is in r4 right where Iron already has the
pitch stub, so the stub swaps it for `om_sub_state`: the second instance is a second state block, not a swap around
each render (the analysis's estimate). That works because nothing else owns the state. Every literal into
0x2042DBA4–0x2042E5E4 is one of the note-on reset, boot init, the dispatcher, or the Tune and Fine setters, so only
+0xE8 / +0xEC are copied, per render. Cobalt's and the osc 2 extras' state are selected by `co_sub`. Drift
(0x412248) keeps its random walk in the state too, so each instance drifts on its own; they share the global RNG,
so Spread changes the first instance's random draws, which is inaudible but means a run with Drift's fields compared
to a run without Spread won't match bytewise there.

**RAM.** The analysis planned on the mip pool being free only while an osc isn't on a Carbon wavetable Core. It's
better than that. Across all 55 loading Cores, both oscs, Contour 0–127 and 30 Hz–8 kHz, Carbon only ever reads and
writes the **first 10 KB (+2 bytes) of each 50 KB half**; the boot code sets up pointers to the other four slots, and
nothing dereferences them. So Argon's slots 8 and 9 (osc 2's waves 3, 4) go at `0x2041FD94 + 0x2800`, clear of
anything Carbon does, and `ar_tab_a` is the only change. `ready[]` is cleared on leaving for a Carbon type as well, so
coming back rebuilds rather than relying on that measurement. That frees 24 KB:

| Where | What |
|---|---|
| 0x20437AE0 | histories of voices 0, 1 (7 KB), then the second instances' four (14 KB), then the OscMod glue's `.bss` (6.9 KB) |
| 0x2043F3C0 | Cobalt's second instances (3.1 KB) |
| 0x204444C0 | Argon filter `.bss`, then the moved mod variables (where OscMod's `.bss` was) |
| Argon glue `.bss` | `xs*` doubled (+0.5 KB); history of voices 2, 3 ends 16 bytes below the audio DMA buffer |

Free now: 2.5 KB at 0x2043E9C0, 0.8 KB at 0x20444CA0. Flash: 12 KB left to 0x500000.

**The block.** `om_render1` (third dispatcher literal 0x41FA90) keeps osc 1's contour, since osc 2's overwrites it,
and the noise generator's value. `om_render2` then renders the first pair as before, then osc 2's and osc 1's second
instances, runs the mode on the second pair and averages both oscillators. Per XCore:
- 0–3 aren't linear, so they run in glue on both pairs, and `om_combine` (read by a stub at 0x41F492 instead of
  XCore) makes the stock combine a plain sum. XCore 2's filter uses the stock variable for the first pair.
- 4 and 5 are linear in osc 2 and don't use osc 1, so they stay stock on the means. Their sine follows the voice,
  not the pair: with a second pair this isn't "two whole pairs", but Argon has no such mode to compare with.
- 6–11 run a second `struct om` and history.

**Differences from the analysis.**
- *No pre-roll.* A detuned second instance simply isn't reset at note-on. It stopped wherever its last note left it,
  while the first resets, which gives Argon's "pseudo-random phase" with no extra render on the note-on block, where
  CPU is worst. Interval values and index 0 copy the freshly reset first instance, as on Argon.
- *Not reset except after a type change.* Engines read each other's state words differently (below), so a second
  instance that keeps running after one would stay corrupt where a note-on cures the first. `sub_type` records what it
  was seeded for, and the first note-on after a change, or after Spread starts, copies the first instance.
- *Clocked Noise* isn't rendered twice, and the first instance's state stands in for it, pitch and sync ratio included.

**Argon's modulation** (0x4402F8, `m = ctrl + lfoA + depth·lfoB`, saturated): `(Spread << 8) + (m >> 1)`. Below 64
it clamps to 0–0x3FFF, index + 6-bit fraction, `(t0[i]·(63 − fr) + t0[i+1]·fr) / 63`, t0[63] alone at index 63. From
64 it clamps to 0x4000–0x7FFF with no interpolation, and **lfoB counts double**. Sampled per block, first sample of
the LFO buffers. Argon's allowed sources for destination 0x1F are all of them, as Iron's row 60.

**Destination 60** cost less than the how-to feared; see the updated "How to: add a mod destination".

**Checked (emulation).** Whole block function 0x41EF38 unless noted; 17 oscillator pairs covering every family.
- *Spread 0 is free:* all 204 (pair, XCore) combinations bit-identical to the build before Spread, Argon tables in
  their new place included.
- *The machinery at ratio 1:* a slot on destination 60 with no modulation at Spread 0 runs everything at t0 = 1.
  Equal to no slot: exact for XCore 4–11, within 1.2e-7 for 0–3, so the glue copies of the stock combine match it.
  With Param B 0, as Cobalt's Spread algorithms otherwise draw different random start phases per instance.
- *Two independent pairs:* at Spread 80 (×1.5) and 112 (×0.5), output against the mean of two separate machines at
  f and f·ratio, 15 pairs × 10 modes × 2: within 1.8e-7, except Hard and Wind Sync at ×1.5, within 9.1e-5, where
  the ratio and the sync factor multiply in another order. The reference has to get its ratio through +0xE8: by the
  note, it comes through the glide's rounding, 1–2 ULP away, which flips every rounding in the float phase accumulator
  and leaves a constant 7e-6 cycle offset (1e-3 at output), which looks like a bug and isn't.
- *Against Argon's own code:* all 127 ratios to 4e-8. Modulation against Argon's voice function with planted control
  and LFO values, 1920 cases (10 Spreads × 6 × 4 × 4 × 2 polarities): same index every time, ratio within 5e-6.
  Partial levels on a sine bank, Spread 30–112: 0.491 / 0.491 on Iron, 0.492 / 0.492 on Argon.
- *Noise:* Clocked Noise at Spread 30, 80 identical to Spread 0; Sine and Square Noise's noise side within 1.2e-7.
- *Stress:* 8 seeds, about 3200 blocks of random edits, types (with a note-on), notes, modulation: all finite, peak 3.1.
- *After the deadline fix:* these whole-block checks are the same source built with `MAX_INSTANCES` 8 and an open
  envelope planted, with the same results (204 of 204 at Spread 0 against the build before Spread). The real build,
  84 cases (6 pairs × 7 XCore × 2 Spreads): sounding voices bit-identical to the uncapped build, silent ones exactly 0,
  four sounding exactly Spread 0 after the fade block. Stress with voices opening and closing at random, 6 seeds: all
  finite, peak 2.0.
- *Control:* slave, master and panel tests extended to 60, both builds; panel names, encoder walk, text, knob, clamps,
  Level2 and Shift+Level2 unchanged, mod assign, NRPN both ways, patch receive. Multi: an edit reaches only the
  focused part's slave, parts carry their Spread. The earlier "Freeing +0x63" tests (300 factory patches through
  master, slave, panel) still pass. MEG slots on 60 leave the moved variables alone.
- *Stack:* 40 bytes deeper at most (1376 from the block function's entry, Spread Saw).

**Spread and the block deadline (the first hardware test, 2026-11-04).** With a second instance on all four voices,
moving Spread 0 → 1 on a held note left a fixed-pitch drone that outlived the note, ignored new notes and stopped only
at Spread 0, and everything played sounded wrong. Nothing was wrong in the oscillators, which is why the whole-block tests
above passed: **the audio task went over its deadline**, and this is how the slave fails when it does.
- The tick (PIO pin handler 0x411268) flips the output halves unconditionally: write offset 0x20402054, DMA source, and
  sets the request 0x2040671E. The main loop runs the task 0x425F74 and clears the request **after** it, so a tick during
  a long task is lost. The VCA loop at the end of the task reads the write offset per sample.
- So with a task of 1–2 periods, it starts on every other tick and its VCA loop always lands in the same half. **The
  other half is never written again**: what it held when the overrun began plays every other tick, a 5.3 ms loop, so
  187.5 Hz and its harmonics whatever is played. The VCA can't stop it, as it's past the VCA. A note must be sounding
  when the overrun starts, or the frozen half is silence, and then only the live half is chopped at 187.5 Hz. Messages
  still get through between tasks, so Spread going back to 0 cures it.
- Reproduced with the real task under this tick model, real note messages, and a period Spread 0 fits and Spread 1
  doesn't: held note 258 Hz, then 188 / 375 / 562 Hz with 29 of 60 blocks frozen; rms 0.165 with the amp envelope at 0
  900 blocks after note-off; a new note buried under it; gone at Spread 0. Raising Spread with nothing sounding: 737 of
  737 ticks lost, tail silent. For the harness: a partial boot leaves Tune, Fine and the voice's pitch at 0.
- **The load table this section had was wrong.** It counted the oscillators and 168k for the filter. The whole task
  at Spread 0 is 437k instructions on Carbon 20, of which the oscillators are 179k: envelopes, mod engine and filter are
  258k. Second instances on all voices cost 1.49× the task at XCore 0 and 1.71× at Phase Mod. If 1.49× overran, stock
  takes **more than 2/3 of the block**, whatever the clock and wait states are.

So the budget is what the slave is known to manage, four oscillator pairs. Stock renders silent voices too, so with Spread
on (`sub_plan`, in `om_block`; the amp envelope 0x20403ED8 is ready by then, from 0x421BB0) silent voices aren't rendered,
which pays for second instances, up to `MAX_INSTANCES` = 4 first and second together:

| Voices sounding on a slave | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| With a second instance | 1 | 2 | 1, the newest | 0 |
| Steady cost / same patch at Spread 0 | 0.73–0.86 | ≤ 1.06 | ≤ 1.04 | ≤ 1.01 |

Notes alternate between the slaves, so up to four notes all have Spread, five or six have two of them with it, seven or
eight none. In Multi that's per part: two notes, then one of three, then none of four. A voice is silent with its
envelope under 1e-5 throughout the block (until 2026-11-10 only at its two ends, which lost an envelope opening and
closing inside one block: see "Silent voices at Spread 0"); a release tail counts as sounding. The oldest voice
loses its second instance first, with one block's fade, and the voice that took its room waits out that block (see
"Clicks at the fifth note"). It can gain one mid-note when there's room, from the first instance, so in phase and
without a step. Without a second instance a voice is about 3 dB louder than the mean of two detuned ones.

Costs are 9 oscillator pairs × 5 XCore (0, 2, 6, 7, 11). The 1.06 is XCore 2 at two voices, as XCore 0–3 run in glue
then. Single blocks went over that: 1.18 when a voice faded (a fifth pair for a block, gone now: see below), 1.26 at
note-ons with XCore 6–11, where a note-on block costs more per pair: a four-note chord at Spread 0 costs 1.43 there. A
single overrun repeats one block once. At a deadline of 1.07× Spread 0, chords built up and released lost 2 ticks (6 with
XCore 6–11), the old build 737 of 737, and the tail was silent with nothing frozen (measured before the fix below).

**Clicks at the fifth note (hardware report, 2026-11-05).** Spread on, playing `patches/cobalt/400-V2 in Blue.syx`: clicks
going from 4 to 5 voices. Status: fixed in emulation, **not yet confirmed on hardware**, and the cause is inferred, as
the real deadline still isn't known.
- *Not the fade.* Against an uncapped build, 4 types × 6 XCore × 2 Spreads: bit-identical up to the note, no sample-level
  step at any point of the fade. On two detuned saws it's a smooth change of shape, under the attack of a new note. A
  sine pair puts its splatter at −60 dB (over 300 Hz away) for one block, −72 dB for 8. So a longer fade wouldn't have
  helped, and would have held the overload for longer.
- *The fifth pair.* A voice starting on a slave with two second instances rendered 3 + 2 pairs in that block, the only
  blocks that did: 571k on this patch, 1.156× Spread 0 steady, where a second note on a slave peaks at 526k, 1.065×. It's
  what sets 4 → 5 apart. As notes 1–4 don't click, the real deadline on this patch is probably above 1.065×.
- *What a miss sounds like.* Under the tick model with a deadline of 1.12×: one lost tick, jumps at two block edges of the
  mix, and a phase jump in voices that have nothing to do with the note. That's a real click on the whole slave, the only
  one found.
- *Fix.* Room only shrinks when a voice starts, so every fade has a voice to blame: `sub_plan` keeps that voice silent for
  the fade's block, so the fade's pair takes its place, and it enters in the next block with a 0.67 ms ramp
  (`sub_enter`, `ENTER_RAMP`). One that has already waited a block goes ahead, so a run of starts can't delay a voice twice.
  **No block renders more than 4 pairs now**, or 8 dispatcher calls: random playing, 4 patches × 2 seeds, 900 blocks each,
  had 10 and 12 before, never over 8 after.
- *Results.* This patch 571k → 528k (1.069×), and lost ticks at this note 1 → 0 for deadlines 1.07–1.15×. Under the tick
  model it now loses ticks at the same deadlines as a second note does (1.055–1.065: one each; 1.07: none). 5 types × 5 XCore: the fifth note costs at most 1% over notes 1–4 at XCore 0–2, and less than them
  at XCore 6–11, where it's now under a note-on at Spread 0. Spread 0 bit-identical (36 of 36), and so are the voices not involved.
- *Cost of it.* The fifth note or later can start one block (2.7 ms) late, and loses that block of its attack: the 0.67 ms
  ramp keeps the snap, but a fast filter envelope's first sweep is gone (in Blue, a 1 ms transient). Slow attacks don't
  change: the envelope is near 0 in that block. Some patches show no delay at all (Tektwing SQJS: lag 0, correlation 1.0).
- *Seen, not explained.* The waiting block isn't quite silent on Blue: filter input exactly 0, output a smooth 0.2 peak at the
  envelope's start, the same for any oscillator type and on a voice that has played before, so it comes from the filter or
  the envelope path, not from what's rendered. Not checked on stock. (2026-11-10: the L engine holds a DC level on
  zero input, see "Silent voices at Spread 0". Whether Blue's filter does the same wasn't checked.)
- *If it still clicks.* Then the fifth note isn't the only thing over the deadline, or it isn't the deadline. The next
  saving is the filter: 43k per voice per block, and it runs on silent voices. Skipping it there would pay for most of a pair,
  but it means stubs in Carbon's two wrappers (`engine(buf, state, voice, reso, warp)`), the glue's two loops, and care with
  state: the VCA is after the filter, so a voice stops with its filter at full level, and the cutoff smoother is inside.

**Not known:** the real margin. The hardware may manage 5 or 6 pairs, which would give three notes per slave all of
Spread. `MAX_INSTANCES` is the one number to try; 8 is the build that failed. The slave's busy pin (0x400E1000 +0x30 /
+0x34 around the task) would measure it directly. Heavy oscillators at Spread 0 with all four voices sounding are as
close to the deadline as they were: at the same cost per instruction Phase Mod on Square Noise may already be near it.
A late block there would freeze a half the same way.

**Silent voices at Spread 0 (2026-11-10).** Hardware report: `Cobalt8/.../169-RapidEye AT.syx`, imported, crackled and
glitched. Its audio path matched Cobalt in emulation (SVF resonance law within 6% at Reso 127, no NaNs, no steps), but
its task cost 594.7k a block against a 589.3k maximum over the 300 Carbon library patches. Confirmed on hardware as
load: `215-Mud Slugger` (639k) crackles too, and RapidEye without its MEG → Osc1 A slot (−15k) is clean. So the
deadline on this patch lies between about 580k (clean) and 595k (crackles) of this count. Instructions aren't
cycles, so other patches may cross it elsewhere.
- *Change.* `sub_plan` now runs at every Spread and `om_render1` / `om_render2` output zeros for a voice whose amp
  envelope is under 1e-5 throughout the block, as Spread on already did. The second-instance part of `sub_plan`
  still runs only with Spread on.
- *Bug found on the way, in Spread on as well.* The test looked only at the envelope's first and last control
  samples. Some Carbon patches have an amp envelope that opens and closes inside one block (library patch 73, Core
  5 / 35: 0 → 0.77 → 0.44 → its 1e-5 floor in 2.7 ms), and those notes were dropped entirely. `env_open` now scans
  the block's 128 control samples and stops at the first one above 1e-5: about 500 instructions per silent voice.
- *Cost, RapidEye, notes held on one slave (whole task, mean):* 1: 594k → 432k, 2: 596k → 488k, 3: 597k → 543k,
  4: 598k → 599k (+140 for `sub_plan`). About 55k per silent voice on this patch. Four voices sounding on a slave cost
  what they did, so eight notes, Unison, or long releases that keep all four voices open still reach the old load.
- *Same sound.* Notes started together, Drift 0: bit-identical to the old build, Free Run on or off, 1–4 notes, all
  26 filter types tried. With Spread on (6 patches × Spread 20 / 80, five overlapping notes): bit-identical. What
  differs comes from silent voices no longer running, so their state doesn't move on:
  - Random sources: Drift's walk (0x412248), noise and random modulation draw from shared generators, and silent
    voices no longer draw. Same statistics, other numbers (Cores 47 and 48 show it most).
  - Note starts: stock's silent voice ran its oscillators into its filter (the VCA is after it), so a note opened onto
    that history: a DC step left in the filter (library patch 2190: 0.45 decaying over 7 blocks, a thump on every
    note, where the note itself settles at 0.012), a resonance already ringing (Reso 127, patch 126: there it builds
    up over about 130 ms, as stock's first note after boot does). Here the filter has decayed to rest on zeros, so
    each note starts as a fresh voice would. Of the 1224 library patches, 168 have a note's first 6 blocks 25%+
    louder in stock, 86 quieter.
  - Oscillator state a note-on doesn't reset: some Cobalt algorithms (H-Sync Saw and Spread Tri on RapidEye: up to
    10% of the voice's level, for the whole note) carry on from where they stopped. Their value at a note-on was
    arbitrary in stock too.
- *Library, both builds* (`survey_skip.py`: 1224 patches, notes on 3 voices of a slave starting and ending at
  different times, up to 2 sounding together plus release tails): mean task 481.8k → 382.7k on Carbon, 500.1k →
  362.8k on the Cobalt conversions; the highest block 598.2k → 511.2k and 651.9k → 555.7k. Patches with a block over
  589.3k: 4 → 0 and 38 → 0. No block costs more than before; all output finite.
- *The filter of a silent voice* cost as much again (about 57k per voice per block on SVF), and each engine keeps
  control state that must track while the voice is silent, so it couldn't simply be skipped. Since 2026-11-11 it
  sleeps once it has come to rest, and keeps that state moving: see "Filter sleep" below. The measurements it was
  built on follow.
- *Where the task goes, and how the filters come to rest (2026-11-10, emulation, before filter sleep).*
  Plan for skipping the filter and the other savings: `PLAN_SLAVE_DSP.md`.
  - Whole task on RapidEye (SVF), instructions per block, by function:

    | Part | 1 note | 4 notes | Follows the sounding voices? |
    |---|---|---|---|
    | SVF engine 0x423558 | 225k | 231k | No: about 56k per voice, all four always |
    | Block function 0x41EF38, its own loops | 66k | 66k | No: 16.5k per voice, on zeroed buffers |
    | Oscillators (relocated Cobalt code, `cobalt_render`) | 54k | 218k | Yes (the change above) |
    | Mod engine 0x42530C 16k, envelopes 0x420490 15k, task and VCA loop 11k, fill 0x42BF38 11k, 0x41DFCC 10k, 0x41B048 7k, 0x41A800 4k, memset 2k | ~75k | ~75k | Fixed |
    | Total | 431k | 599k | |

    The block function's 16.5k per voice is its contour, level and combine loops: 0x41F280–0x41F340 about 31k for
    four voices, 0x41F480 about 25k, 0x41FA40 about 5k.
  - State of the Carbon engines, read from the decompile. Audio state is what a skipped voice may leave alone once it
    is at rest; control state has to be kept moving.

    | Engine | State | Audio state | Control state |
    |---|---|---|---|
    | SVF 0x423558 | 0x78 a voice at 0x2042C594 | +4, +8, +0x70; FIR history +0x2C..+0x68 (16 taps) | +0x18 cutoff smoother, +0x1C, +0x20 last Warp ramp sample, +0x28 FIR index (+256 a block, so the same mod 16) |
    | Dual 0x424244 | The same | SVF's plus +0xC, +0x10, +0x14 | The same |
    | L 0x421C70, Phaser 0x422858 | 0x68 a voice at 0x20412994, as float words | [1], [2], [3], [0x19]; FIR [9]..[0x18] | [4] cutoff smoother, [5], [6], [8] FIR index |

    All four advance `ca_glide[v]` once a block. The wrappers (0x424CFC for types 0–7, 0x423409 for 8–33) build the
    Reso and Warp ramps for all voices (pole 0.99, state 0x20412828 +0x10 / +0x14) before calling the engine, so
    those are not per-voice and keep running whatever is skipped. SVF and Dual have a NaN guard that zeroes the state.
  - Rest on zero input (voice silent, oscillators zeroed, largest audio state word per block):

    | Engine, setting | Result |
    |---|---|
    | SVF, Reso 25, Cutoff 71 | Under 1e-4 in 3 blocks, 1e-6 in 4, 1e-9 in 7. Never exactly 0: it ends as a denormal, about 3.9e-44 |
    | SVF, Reso 0, Cutoff 5 | Under 1e-6 in 117 blocks (0.3 s), 1e-9 in 228 |
    | SVF and Dual, Reso 127 | Self-oscillate: 0.4–0.75, no decay (SVF 0.45 after 670 blocks) |
    | L (type 8), Reso 25, mod slots cleared | Rests at a DC level, not at 0: 0.05331 in every pole, bitwise stable. The same after Cutoff 71 → 20 (the smoother [4] went 0.58 → 0.16) |
    | L, RapidEye's mod slots on | Never stationary: the state wanders with the modulation |
    | L and Phaser, Reso 127 | Self-oscillate, about 2 |

    So "skip the filter of a silent voice" needs a second condition, that the filter has come to rest, and "rest"
    isn't zero on L. Where L's DC level comes from and which controls move it hasn't been read (Cutoff doesn't, by
    this one measurement). Cobalt's 34–37 and Argon's cores haven't been measured.
  - The platform has nothing left to give: I-cache and D-cache are on from boot, the clock is 300 MHz with the
    flash wait states set, and the glue is built `-O2`. Stock doesn't use the DWT cycle counter.

**Limits.**
- Free Run on: Argon copies sub 0's phase to sub 1 at each note-on for index 0 and ≥ 64. Iron doesn't: om_note
  isn't called then, so they keep the relation they have.
- Argon's Free Run off start phase is pseudo-random from a table; here it is whatever has accumulated.
- Spread going to 0 with a note held drops the second pair at once (a step in timbre, as Spread isn't smoothed).
- Two voices losing their second instances in one block still means two fades in it: no fifth pair, as both new voices wait.
- Silent voices stop their phases and Drift (with Spread on, and since 2026-11-10 at any Spread), so Free Run's
  oscillators don't run on between notes (inaudible in one voice).
- Param B and Spread aren't randomised by Randomise Patch. The sequencer's lanes can't record it.
- The waveform display shows the first instance. The patched MODALapp has Spread and destination 60 (`spread`): see
  "Carbon editor: Spread and Osc2 Tune Mode".

**Found on the way, not Spread's, both fixed.**
- **Going from an Argon type to a Carbon Core without a note-on could crash the slave.** Argon banks, Sine Noise and
  Square Noise leave a uint32 phase in state word 0, and a Carbon Core reads it as a float (0x6CDD9000 = 2e27), then far
  outside its tables. A patch change does this; a Type knob going down didn't, as Cobalt's render writes 0.5 to that
  word on the way through. `leave_argon`, at the block's entry, clears word 0 on any way out of the Argon types, in both
  instances of every voice. It's there and not in `ar_set_core` because that can't reach the second instances, and it
  includes Argon → Cobalt because a voice not rendering with Spread on doesn't get Cobalt's 0.5.
  Seven Argon types × 56 Cores, both oscs, Spread off and on, also by way of a Cobalt type, 833 changes: **20 crashes and
  399 with wild or non-finite output before, none after**. A stress hopping between the families with no note-on, Free
  Run and Spread moving: crashes on 3 of 4 seeds before, none after. (The general stress with no note-on passes on the
  old build too, so it doesn't show this.)
- **Odd Distortion values stopped Cobalt types' note-on reset.** `cobalt_render` tested `ca_patch[0x02] & 1` as Free Run,
  and +0x02 is Distortion now. It reads `ar_free_run`, which moved into Cobalt's glue as that links first and Argon's
  imports from it; Cobalt's `init_view` leaves it alone. Through the real note-on 0x41ED84, 7 algorithms: Distortion 1, 3
  and 127 differed by up to 2.7 from Distortion 0, and now all match; with Free Run on they still don't reset.

**Stock, left alone.** The first block after a change to some Carbon Cores (13, 20, 33, 55 seen) can have 4 samples far
out of range, up to 12000, and it depends on phase. Unmodified Carbon 1.1 does it: (1, 33) → (55, 20) gives 357 there and 359
on Iron. They're the only out-of-range blocks left in the stress above.

### Filter sleep (2026-11-11)

Status: checked in emulation only, **not yet on hardware**. Part A of `PLAN_SLAVE_DSP.md`. Code: `tools/glue/filter_sleep.h`
(the rule, shared), `argon_filter.c` (Carbon's four engines and the Argon types), `cobalt_glue.c` (Cobalt 34–37 and the
shared counters, as it links first), `oscmod_glue.c` (`sub_plan` publishes `fs_open`).

**Rule.** A voice's filter sleeps in a block when its amp envelope is under 1e-5 throughout the block (`env_open`'s raw
result, kept per voice in `fs_open`, not `sub_sounding`: a voice waiting out a Spread fade runs its filter) and its
filter has been at rest for the last 2 blocks with the envelope shut. Rest is per engine: every audio state word under
1e-7 for the engines that rest at zero, every audio word moving by less than 1e-7 in the block for L and Phaser, and
bitwise still for Argon's integer Standard. A type change starts the count again. It wakes in the block its envelope
opens (`sub_plan` runs in the block function, before the filter), and the first block awake costs what every block did.
A filter that rings, self-oscillates or is moved by a mod slot doesn't come to rest, and runs as before.

**While asleep**, per engine (each value computed the way its engine computes it, fused multiply-adds included, so it
stays bit-exact):

| Engine | Hook | Audio state | Kept moving | Output |
|---|---|---|---|---|
| SVF 0x423558 (0–1), Dual 0x424244 (2–7) | wrapper literals 0x424DF8, 0x424DF4 | zeroed on going to sleep | +0x18 cutoff smoother (128 × `vfma`), +0x20 = Warp ramp [127], glide | zeros |
| L 0x421C70 (8–32), Phaser 0x422858 (33) | literals 0x423500, 0x423504 | left alone (rests at a DC level) | [4] cutoff smoother, glide | its last sample |
| Cobalt 0x43A648 (34–37), in `cobalt_filter_block` | the glue's voice loop | +4..+0x14 and the decimator history zeroed | +0 = Reso/127, +0x18 smoother, +0x1C Warp smoother (0.01·Warp/127 + 0.99·s per sample), glide | zeros |
| Argon Classic, Ladders, Sallen-Key (40–45) | `af_filter_block` | zeroed | `front_end` runs as before; Classic's Distortion smoothers `sd`, `sg` | zeros |
| Argon Standard (38–39) | `af_filter_block` | left alone (bitwise still) | `front_end`; Standard's five integer smoothers, Distortion's | its last sample |

The control state was read from each engine's code: the SVF's +0x1C and +0x6C and L's words 5, 6 and 0x19 are only
passed through, and the FIR indices (+0x28, L's word 8) gain 256 a block, so they stay the same mod 16. Cobalt builds T
as Carbon's engines do but takes Cutoff and Warp as int × (1/127) where they divide by 127. Its glide branch depends on
`cf_scaling_on`, which the glue always sets.

**Wake beyond the envelope.** Engines that rest at zero stay at zero on zero input whatever the controls do, so they
watch nothing. L rests at drive × 0.1 / (1 + k): its ladder adds 0.1 to the input before the drive (Warp), and k is
the Reso feedback. In exact arithmetic Cutoff doesn't move that level. So L also wakes when the Reso or Warp it runs on
at the last sample (ramp plus modulation) isn't what it slept on. Standard wakes when its cutoff coefficient, Reso or
Q smoother has moved, as F and Q move its state on zero input.

**Costs.** A shut voice that hasn't fallen asleep pays for the rest test, a few hundred instructions (see the
library line below). A block with four voices sounding pays the shim's fast path: +76 to +79 a block on Carbon's
engines and Cobalt. On Argon, every type comes out 600–2000 cheaper
than before, a register-allocation effect. Keeping the after-run work out of the voice loop mattered: with it inside,
Standard's loop spilled 7 more words a sample (+5k a block), and so did taking its smoothers out of its loop.
- RapidEye, one note held: 436k → 267k (mean). Mean cost in the scenarios below falls by 30–50% (SVF, Dual, Cobalt,
  Argon's zero-resting types). L and Phaser with RapidEye's slots never sleep, as the modulation keeps them moving
  (+0.7k a block for the test). Standard sleeps only without its Reso modulation (305k → 264k).
- Tick model, RapidEye, notes built up to four and released: the same lost ticks as before at 560k–640k deadlines,
  65 instead of 111 at 520k.

**Checked (emulation).**
- *RAM diff* (`fs_ram.py`): a voice plays, then a long silence in which Cutoff, aftertouch, AftT>Cutoff, Vintage,
  Reso and Warp move through the link (CC handler 0x42B800), with a slow glide (byte 0 at 110). Then notes on that
  voice and on voices that never played, and another silence. Carbon's RAM and the glue's filter state are compared
  just before each note. SVF, Dual, Cobalt 34 and 35, Argon 38, 40, 42 and 45: only the zeroed residuals differ
  (denormals, at most 1.4e-43), and the audio is bit-identical. L and Phaser with the slots cleared: the held state is
  a few ULP from stock's, which keeps drifting in the last bits after a Cutoff change, and the audio is within 1.0e-7.
- *Failing controls*, each a build with one item left out, all of which fail that check: the SVF smoother, the Warp
  sample, the glide (with glide on: RapidEye has none, and its Note>Cutoff hides it in the audio), Cobalt's Warp
  smoother, L's smoother, L's Reso/Warp watch (it wakes on the old DC level, 0.053 for 0.131, and the audio is off by
  2.4e-4), Standard's smoothers, Distortion's.
- *Audio* (`fs_audio.py`): every type 0–33 × Reso 0/64/127 × slots on Cutoff, Reso and Warp or none, with staggered
  notes and edits during the silences (204 cases). A four-note chord from boot is bit-identical in all of them.
  Everything else is bit-identical on 0–7, and within 1.2e-6 (8e-7 of the peak) on L and Phaser, at the first note
  after a sleep.
- *Through the link* (`fs_link.py`): filter type changes across every family while voices sleep (SVF → L → Cobalt →
  Standard → Ladder → Dual → SVF → Phaser → Sallen-Key → Cobalt → Classic → SVF), each followed by a note on a voice
  that slept, then an oscillator Core change, which skips the block function for a block (`fs_open` is then a block
  old, which is harmless: a filter at rest given zeros does nothing). With RapidEye's slots everything is
  bit-identical; without them, within 2.3e-7 (L and Phaser).
- *Library* (`survey_skip.py`, 1224 patches, notes on 3 voices of a slave, glue RAM zeroed: see below): mean task
  382.1k → 309.6k on Carbon, 362.9k → 281.3k on the Cobalt conversions. Highest block over the library 511.2k → 505.7k
  and 555.7k → 556.0k. Every output is finite. Each note's first 6 blocks: 3991 compared and none differs by 1%, so no
  sound is lost. The patch's highest block rose in 111 of 300 Carbon patches (at most +619) and 151 of 924 Cobalt
  patches (at most +894): their highest block in this test has a voice that is shut but not yet asleep, so it pays
  for the rest test (Cobalt's checks 37 words). Those blocks are well under the same patch's four-voice blocks, which
  rise by 76.
- *A trap found on the way.* The harness fills the glue's RAM with random bytes, as at power-on, and some Cobalt glue
  state isn't initialised at boot. A build whose glue `.bss` grows (16 bytes here) puts every later variable over
  other bytes, and some Cobalt conversions then sound different for whole notes: library patch 780 is silent for its
  first note and ~0.002 for the next ones, against 0.34. The first library run counted 75 "lost" note starts that
  were only this. With the RAM zeroed, those patches are bit-identical between the builds. Whether that uninitialised
  state matters on hardware hasn't been looked at.

**Limits.**
- Lowering the threshold to "bitwise" would keep the SVF awake for good: its state ends as a denormal that never
  reaches 0.
- A shut voice's input to the filter is taken to be zero, which it is when its oscillators don't render. If it
  weren't, the filter wouldn't come to rest, so it couldn't fall asleep on it. Once asleep, it isn't looked at.
- The FPU's flush-to-zero mode isn't known: the SVF's denormal residuals, zeroed here, may have cost cycles on hardware.

### Argon Osc2 Tune Mode on Iron (2026-11-04)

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

**First build's bug (found on hardware, 2026-11-04).** It sent 0xBF on to the slaves, so choosing Ratios set the mod wheel to
1 and left `ar_tune_mode` at 0: Ratios played as Semitones, though +0x27 was saved and loading that patch did turn it on. In
a Multi, 0xBF in the bitmap also kept the master's own wheel sends to the focused part's slave. Emulation missed all of it:
the tests called the slave's setter directly, and "the master forwards it" stopped at the master's send. A new parameter
has to be tested through `0x42B800` with the bytes the master actually sends.

**Checked (emulation).**
- *Master to slave, chained:* the master's own sends (0x44027C, a patch applied first) fed to the slave's CC handler 0x42B800.
  The build with the bug gives Semitones' pitches in Ratios. Fixed, Tune2 81, Tune1 64 / 76 / 52 / 100: osc 1 at 220 / 294 /
  165 / 494 Hz, osc 2 at 330 / 440 / 247 / 741 (×3/2 throughout; in Semitones osc 2 stays at 330). Osc 2 alone rendered at
  330 Hz on Carbon, Cobalt, Argon and PWM types. Link 0xBF messages leave Ratios on. In a Multi the edit reaches one slave as
  ID 0x34, and the master's wheel send reaches both. Whole task unchanged by the fix, to the instruction, in 3 heavy cases.
- *Semitones:* whole block against the previous build, 11 pairs over the families × 12 XCores × Spread 0 / 30, 264 cases:
  bit-identical.
- *Against Argon's voice function:* 7 Tunes × Spread 0, 30, 80: osc 2 / osc 1 per sub and sub 1 / sub 0 as in Iron.
- *Ratios:* all 128 Tunes × 4 voices within 5.6e-8 of the table; Fine (5 values); Osc1's Tune followed; a live osc 2 pitch
  route ignored (1.5 against 1.656 in Semitones); Spread 30, 64, 80, 112; Vintage against the formula above (not run
  on Argon); Hard Sync at the expected factors, capped at 9500 Hz. Measured pitch of osc 2 alone on Carbon, Cobalt, Argon
  and PWM types: 330 Hz from 220 at ×3/2. (Cobalt 62's strong sub-octave is the algorithm's: its spectrum is the same in
  Semitones at 330 Hz.)
- *Control:* ID, ID 0x34 and record paths on the slave; master edits, getters, 300 factory patches as Semitones, both
  builds; a Multi edit reaches only the focused part's slave, and parts keep their bit; panel record, menu, text, encoder,
  patch receive, both builds; NRPN both ways. `test_mod_*` as before: the six Patch+Level2 failures in the panel's are
  the same without this change, since Spread moved to Level1.
- *Block deadline:* the whole task 0x425F74, emulated instructions, 16 cases over 4 types × XCore 0 / 7 × Spread 0 / 30:
  Semitones +0.02–0.03% on the previous build. Ratios at ×4 −0.3 to +1.4%, depending on what the higher pitch does to the
  oscillator. Under the tick model, 4 patches with a period 5% over the previous build's longest task: nothing frozen, no
  more ticks lost than before. At 2% Ratios froze nothing either, though it lost one more tick than the previous build in 2
  of 4 patches (3 against 2, at the start). Semitones at Tune 127 did overrun there (59 ticks lost, 19 of 40 blocks frozen,
  Cobalt 60, XCore 7), and Ratios at Tune 127 didn't, so Ratios asks for no more than Tune already could. Instruction counts
  aren't cycles.

**Limits.** Going back to an older Iron or stock Carbon, a patch in Ratios plays as Semitones: its Tune2 then means
semitones. The patched MODALapp has it (`tune-mode`): see "Carbon editor: Spread and
Osc2 Tune Mode". The Argon import maps Argon's +0x62: see "Argon patch import".

### Freeing +0x63 (2026-11-04)

Spread needs 7 bits. A whole byte beats bits split over two bytes: it needs no masked readers, and the offset → ID
tables, the panel's cases and patch dumps treat it like any parameter. So Cutoff Scaling moved out of +0x63, as
Free Run moved out of +0x02.

**Why +0x63.** All 300 Carbon factory patches, per byte:
- +0x5F (Linked Sequence, ignored by the multi): 127 in 270 of them and 0–29 in the other 30, and the `--no-multi`
  build still uses it. Read as Spread, every stock patch would be heavily spread.
- +0x63: 0 in 232, 1 in 68. One bit of information. Any byte chosen needs converting: +0x66 and +0x67 were the only constant ones, and
  they're Param B.

**Layout.** +0x27 was LFO1/2/3 Sync in bits 0–2 (stock maximum 7).
- Bit 3 is Cutoff Scaling.
- Bit 5 is Osc2 Tune Mode: see "Argon Osc2 Tune Mode on Iron". Bit 6 is still free.
- Bit 4 is the layout bit: this record is in Iron's layout. Stock patches and those from older Iron builds have
  it clear. A value test alone can't work: Spread 1 and a stock Cutoff Scaling on are both +0x63 = 1.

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

**Free Run's misread.** "+0x02 = 1 and bit 6 clear" is now tested only without the layout bit, so a patch saved
from now on keeps Distortion 1 with Free Run off. A patch saved earlier with those values still loads as Free
Run on, Distortion 0.

**Limits.** Going back to an older Iron or stock Carbon, a patch saved here loses Cutoff Scaling (they read
+0x63), and a stock Carbon would read Spread as Cutoff Scaling. +0x63 is Spread now (ID 0xC2 in the three offset →
ID tables; see "Argon Spread on Iron").

**Checked (emulation only).**
- Master, both builds, a fresh emulator per record, apply run to its end (with SDRAM mapped): all 300 factory
  patches. +0x27, +0x63, Free Run and the record as expected. Against the previous build, the edit buffer differs
  only at +0x27 and +0x63. Also: a record in the new layout (+0x63 = 77, Distortion 1, Free Run off) left alone;
  the Init patch from flash; edits of 0xC5, 0x34, 0xC3 and XCore; both getters.
- Slave: the 300 converted records through patch receive 0x42B8A8. Its 128-byte patch copy and the scaling flag
  match the previous build given the same patches, on every record. +0x63 = 77 doesn't reach Cutoff Scaling.
- Panel, both builds: setter split, 60 records through patch receive, encoder on Cutoff Scaling and the three Syncs.
- Multi: Multi on with stock records, sent to both slaves converted. Edits of 0xC5, 0xC3, 0x34 reach only the
  focused part's slave. On the previous build 0xC3 reached both, which confirms the bitmap bug.
- App: it builds and links; `argon_dump` was not run.

## Filters (Argon 3.2, Cobalt 2.1, Carbon 1.1 slaves)

Decompiled with headless Ghidra (language `ARM:LE:32:Cortex`, TMode forced to 1, functions seeded from `bl`
targets plus odd code pointers in literal pools). REA's raw-binary import uses the generic ARM language and
finds only ~200 functions in these images. Only the slaves contain filter code: the keytrack constants shared
by every engine (135.504, −0.1015522, 22.727272) are absent from the masters.

**Parameters.** Panel ids are the same on both: Morph 0x21, Cutoff 0x22, Reso 0x23, Type 0x2A, Cutoff Scaling
0xC5. Both slaves keep the patch in RAM with Type at **+0x33**, Morph +0x17, Cutoff +0x18, Reso +0x19,
Note>Cutoff +0x58, AftT>Cutoff +0x5A, Velo>AEG +0x5B (slave setter switch, Argon 0x44796C / Cobalt 0x4430A8).
The tail differs: Cutoff Scaling is +0x65 on Argon and +0x63 on Cobalt, Vintage +0x64 vs +0x62. Argon filters
also read +0x02 (Distortion, id 0x0C), which Cobalt doesn't have. Type is clamped three times:

| | panel max (record) | master clamp | slave clamp |
|---|---|---|---|
| Argon | 7 (0x4535D4) | `cmp r6,#7` @ 0x42C09C | 8 @ 0x4489B4, copied to 0x20405920 |
| Cobalt | 30 (0x4485AC) | `cmp r6,#0x1e` @ 0x4307E0 | 30 @ 0x443AA8, then tail-calls 0x43A5E9(type) |

**Sample rate.** Argon slave runs at **44.1 kHz** and Cobalt at **48 kHz**. Each image has the same
cutoff→coefficient table generated for its own rate: Argon 0x4709BC starts 0.0002912, Cobalt 0x44C2A8 starts
0.0002676. The ratio is 1.0882 = 48000/44100, and both start at the same ~4.09 Hz. Smoothing constants differ
the same way (0.9997088 vs 0.9997324). The "vintage" table is byte-identical (Argon 0x48EE4C = Cobalt 0x456450).

**Argon dispatch** (block function 0x442E88, 4 voices × 128 samples). Oscillators render into int16 buffers
(0x4402F9 per voice), then:

| type | name | engine | domain |
|---|---|---|---|
| 0, 1 | Standard, Standard Notch | 0x4340B8 (20 KB, one loop per mod-routing combination), then 0x43FD5C | Q15 fixed point, coefficients interpolated from int16 tables 0x47231C/0x458FEC/0x46DC30; state 0x48/voice @ 0x20422778 |
| 2, 3 | Classic, Classic Notch | 0x4396D8 (8.8 KB), then 0x43FD5C | Q15; state 0x88/voice @ 0x2043ACFC |
| 4 | Ladder | 0x43BD68 (3.8 KB) | float |
| 5 | Ladder Hybrid | 0x43DD80 (3.8 KB) | float |
| 6 | Ladder Phaser | 0x43CDC0 (3.7 KB) | float |
| 7 | Sallen-Key | 0x43ED98 (2.5 KB) | float |
| 8 | (hidden: no filter) | none | the slave accepts it but the panel max is 7 |

Types ≥ 4 take the `else` branch: int16 × 1/32767 → float, then the switch at **0x43FCE8** (78 bytes) calls
`engine(state, buf)` for each voice. All four float engines share one state object per voice (0x78 bytes @
0x20414E84, stride 0x78; the voice index is stored inside it at word 0x1D). Any new type ≥ 9 already reaches
this switch, so adding engines on Argon means replacing that switch and raising the three clamps.

**Cobalt dispatch** (block function 0x43F410). All float. Voices render via 0x439775, then:

| type | names | engine | state/voice |
|---|---|---|---|
| 0–3 | Reso LP, Balanced LP, Balanced HP, Balanced Phase | 0x43A648 (7.6 KB, one loop per type, nonlinear: `vsqrt`) | 0x24 @ 0x2040B738 |
| 4–5 | SVF LP/BP/HP, SVF LP/Notch/HP | 0x43D578 (3 KB) | 0x6C @ 0x2040BC24 |
| 6–30 | the 25 "L …" modes | 0x43C7FC (3 KB) | 0x68 @ 0x2040B598 |

Engines are called as `engine(buf, state, voice)`. The "L" engine is a 4-pole zero-delay-feedback ladder with
saturation, run 2× per sample, with a 16-tap symmetric FIR decimator. Its output is a mix of the input and the 4
pole outputs, `Σ mix[type-6][k]·tap[k]`, from a 25 × 5 float table @ **0x44A0EC**: Xpander/Matrix-12-style pole
mixing (24LP = 0 0 0 0 1, 24HP = 1 −4 6 −4 1, …).

**Carbon 1.1 dispatch** (slave block function around 0x425F80, 48 kHz, all float). It has the same Type slot
(+0x33), and slot +0x17 is "Warp" (Cobalt's Morph). Clamps: panel max 33 (record 0x449434), master `cmp r6,#0x21`
@ 0x430D9C, slave 0x42A500. It dispatches **per block**: `type ≤ 7 ? 0x424CFD : 0x423409`. Each of those
214-byte wrappers smooths Reso (+0x19) and Warp (+0x17) into two shared 128-float ramps, then calls
`engine(buf, state, voice, reso_ramp, warp_ramp)` for each of the 4 voices:

| type | names | engine | state/voice |
|---|---|---|---|
| 0–1 | SVF LP/BP/HP, SVF LP/Notch/HP | 0x423558 (3 KB) | 0x78 @ 0x2042C594 |
| 2–7 | Dual LP/BP/HP, Dual LP Alt, Dual HP Alt, Dual Peaking | 0x424244 (2.4 KB) | same as SVF |
| 8–32 | the 25 "L …" modes | 0x421C70 (2.7 KB), mix table 0x4309AC (= Cobalt's) | 0x68 @ 0x20412994 |
| 33 | Adj Phaser | 0x422858 (2.7 KB) | same as L |

- **Carbon voice buffers run at 2× rate**: 0x400 bytes per voice, 256 samples per 128 output samples. The L and
  Adj Phaser engines feed both input samples of each pair into their 2× ladder and decimate with the 16-tap FIR.
  Cobalt's L engine instead gets 1× input and interpolates it up. Dual and SVF read only every other input
  sample (`ptr += 2`).
- **Dual**: two parallel 2-pole zero-delay-feedback SVFs, each with saturated resonance feedback. Warp spreads
  the two cutoffs in opposite directions, up to ±2 octaves (tables 0x441A98: 1→0.25 and 0x441298: 1→4,
  ~512 entries). Output = 1.2 × Σ of an 8-float row from the mode table at RAM 0x2040317C (.data, flash 0x46ACE4
  + offset): columns 1–3 are filter A's LP/BP/HP and 5–7 are filter B's. Example rows: Dual LP = LP_A + LP_B,
  Dual LP Alt = −0.9 LP_A + 1.2 LP_B, Dual HP Alt = LP_A − LP_B + 0.1 HP_B. Input gain is 0.6, clipped to ±4.
- **Adj Phaser**: the L ladder core with no table row. Warp computes the pole mix continuously:
  `x − 4·y1 + 12k(w²+2)·y2 − 8(w²+1)·y3 + 4(w²+1)·y4`.
- **SVF / L** are the same algorithms as Cobalt's but compiled separately, with retuned SVF constants and the
  2× input. On the "L" modes, Warp/Morph drives the input on both firmwares (`(1 + w·k)·x`).
- Mod-matrix values are float as on Cobalt, but the destination slots differ: Carbon engines index the
  routing table at +0x26/+0x28/+0x2A (cutoff, reso, warp), Cobalt at +0x20/+0x22/+0x24. The patch tail matches
  Cobalt (Cutoff Scaling +0x63).

**Porting assessment.**
- Every engine on both sides is a **leaf function**: no calls, about 25 RAM globals, 2–4 flash tables. So
  transplanting it as a binary is realistic: copy the code into free slave flash, rewrite its literal pool and
  give it its own state RAM. The 4 Argon float engines use the same 27 globals, and the 3 Cobalt engines the
  same ~25. One mapping table per direction therefore covers a whole family.
- The globals are the same things on both sides (both firmwares compile the same cutoff/keytrack/mod code;
  the polynomial and its constants are identical). What differs is their type: **Argon's per-sample mod-matrix
  buffers are int16** (0x20405B50/0x20407B50/0x20409B50, read with `ldrsh` and Q15 saturation), while
  **Cobalt's are float** (0x2040299C/0x2040699C/0x2040A99C). Relocating addresses isn't enough. Either patch
  those loads, or run a per-block shim that converts the few destinations a filter reads (cutoff/reso/morph ×
  4 voices × 128) into a scratch buffer in the other layout.
- Rate-dependent data: point the cutoff table at the host's own one (same shape, already right for its rate),
  and rescale the handful of 1/fs constants (e.g. 0.0002911 ↔ 0.0002675, the smoothing poles). The mix table,
  the FIR decimator and the vintage table don't depend on the rate.
- Patch offsets: +0x65 → +0x63 (Cutoff Scaling). The Argon engines' +0x02 Distortion drive has no Cobalt
  equivalent (use a constant or another parameter).
- **Easiest: Cobalt "L" modes → Argon.** One 3 KB engine and 25 new types. The Argon float path already feeds
  float blocks, so only the 0x43FCE8 switch, the clamps and the panel names change. **Also realistic: Argon
  Ladder / Hybrid / Phaser / Sallen-Key → Cobalt** (4 × ~3.5 KB plus a ≥31 branch in 0x43F410). **Hard:
  Argon Standard/Classic → Cobalt.** They are Q15 code wrapped around Argon's int16 voice path and int16
  coefficient tables, so a C reimplementation is more practical than a transplant. Cobalt's Reso LP/Balanced
  engine (7.6 KB, 228 literals) is portable in principle but is the largest float engine.
- **Carbon Dual (6 modes) and Adj Phaser → Cobalt: closest pair.** They share the sample rate, float mod values
  and patch tail. Glue: (a) a copy of Carbon's 214-byte wrapper (reso/warp ramps); (b) 2× input. Dual only takes
  even samples, so its stride can be patched to 1, or a shim can duplicate samples. Adj Phaser needs real
  2× input, so the shim should interpolate as Cobalt's L engine does. (c) Mod-routing offsets 0x26/0x28/0x2A →
  0x20/0x22/0x24. (d) The Dual mode table lives in RAM `.data`, so copy it into flash and repoint.
  Cobalt Reso LP/Balanced → Carbon is the reverse case: those engines expect 1× input, so a shim must decimate
  Carbon's 2× buffer first. Carbon → Argon has all the Cobalt → Argon issues plus the 2× input.
- Unknowns: CPU headroom on each slave (Cobalt's engines run 2× per sample), which state fields the type-change
  hooks (Argon flag at 0x20405920, Cobalt 0x43A5E9) reset, and where the second set of 4 voices runs.

## Cobalt filters on Carbon (`tools/iron.py`)

Status: checked in emulation (unicorn), not yet on hardware (2026-10-29). Carbon Types 34–37 = Cobalt types
0–3 (Reso LP, Balanced LP, Balanced HP, Balanced Phase). Every other Cobalt filter already exists on Carbon:
SVF (Carbon 0–1) and the 25 L modes (Carbon 8–32, identical mix table).

**Slave.**
- Cobalt engine 0x43A648–0x43C7AC (code + pools, 7.6 KB) → 0x4A4000, with its tables 0x44A90C (129 floats)
  and 0x44EC64 (1025 floats) after it. It is `filter(buf[128], state, voice)` and works in place at 48 kHz.
  It selects the loop by state +0x20 (1–3, else 0), and Cobalt's type-change hook 0x43A5E8 sets that byte
  and clears +4..+0x14 of all four voice states (0x24 each at 0x2040B738).
- Its only call is newlib `sqrtf` (0x445BB1). That call is reached only when `vsqrt` returned NaN. With
  Cobalt's `_LIB_VERSION` = 1 (_XOPEN_, .data 0x2040046C) it returns NaN too, so the glue supplies `vsqrt`.
  No test input reached it.
- RAM globals, paired by identical code in the Cobalt and Carbon SVF/L engines (Cobalt → Carbon):
  patch 0x2040B7C8 → 0x20413134; routing 0x204000C4 → 0x204020B8 **+6**; unipolar 0x2040A99C →
  0x20410964 **+3** (Carbon's filter destinations are three entries later: routing +0x26/+0x28/+0x2A vs
  +0x20/+0x22/+0x24, unipolar +0x14/+0x15 vs +0x11/+0x12; the engine reads nothing else there); mod
  ctrl/A/B 0x2040A9F8/0x2040299C/0x2040699C → 0x204109C4/0x20408964/0x2040C964 (same layout,
  `(slot·4+voice)·128+i`); mod-active bytes cutoff/warp/reso 0x20401F78/79/7A → 0x20406F28/29/2A;
  float per voice 0x20401F7C → 0x20406F2C; key tracking float[4] ×3 0x20400084/94/A4 → 0x20402058/68/78
  (same .data defaults 1, 1, 110); note per voice 0x2040AB30 → 0x20410B00 and its float table 0x20400D50
  → 0x20403CD8; int per voice 0x20401750 → 0x204046D8; 128 floats per voice (the per-sample cutoff
  input) 0x20401778 → 0x20406728; Vintage: off flag 0x204003B8+1 → 0x2040328C+1, row 0x20400D4C →
  0x20403CD4, amount 0x2040B3F4 → 0x204115C8, table 0x456450 → 0x4692D0 (identical).
- **Cutoff Scaling differs.** Cobalt clamps +0x63 to 0–2 and sets 0x2040B3F0 = (value ≠ 0). Value 0
  takes a separate path (int 0x20400170 × float[voice] 0x2040AB50; Carbon 0x2040216C / 0x20410B20).
  Values 1–2 index the factor table 0x20400174 = {0, 0, −67.18}. Carbon clamps to 0–1, and its table
  0x20402170 = {0, −67.18}. Its flag 0x204115C4 is written by the setter but never read: Carbon's engines
  have no scaling-0 path. So Carbon setting s behaves like Cobalt setting s+1. The glue keeps the flag at
  1 (always the table path) and points the table at Carbon's, so these types follow Carbon's Cutoff
  Scaling like the rest.
- Hook: the block function's per-block dispatch (0x426016: `type ≤ 7 ? 0x424CFD : 0x423409`) gets
  `cobalt_filter_block` in place of 0x423409 (literal 0x4261C8). For types 34–37 it halfband-decimates
  each voice's 256 samples (the oscillator glue's filter, 16 input samples of delay) into the first
  128 floats, which is where Carbon's own wrappers leave their output. It then runs the engine. Other
  types go on to 0x423409. On a type change it does what 0x43A5E8 does. Coming from another family it
  also clears the decimator history. First use is keyed on a volatile magic. Type clamp 0x42A500 → 37.
- Checked: 48 random trials (4 types × mod paths × Cutoff Scaling × Vintage × 3 blocks) of the relocated
  engine against Cobalt's with the same globals were bit-identical. Types 8–33 through the hook are
  identical to stock. Types 34–37 through the hook match "numpy decimation + stock Cobalt engine" within
  6e-7, also from random RAM. Sine sweeps with the cutoff buffer driven: Reso/Balanced LP corners sit
  where L 24dB LP's do, with a steeper slope. Balanced HP mirrors L 24dB HP. Balanced Phase is a notch
  that moves with cutoff. In the passband Balanced HP is ~7.5 dB and Reso LP ~2 dB below the L modes.
- **Balanced Phase vs Carbon's Adj Phaser (33).** They use the same pole mix
  (`x − 4y1 + 4(w²+2)y2 − 8(w²+1)y3 + 4(w²+1)y4`, w = 0.2 + 1.4·Warp) and the same cutoff, so the notches
  land in the same places. Balanced Phase runs that mix on Cobalt's balanced core: 1× rate, the nonlinear
  feedback solved with `vsqrt`, and the feedback taken from y4 minus a one-pole low-pass of it (0.0322,
  ~250 Hz, ×0.984). It then scales the output by 0.45·(1 − 0.38·Warp). In emulation, at Reso 0 they match
  within 0.5–1.7 dB once that gain is removed (low and mid cutoff; near the top they differ by up to 8 dB,
  which looks like the 48 vs 96 kHz rate). With Reso, Adj Phaser loses 10–14 dB evenly across its passband,
  peaks about 20 dB above it and self-oscillates (Reso 127). Balanced Phase keeps more of the region below
  ~250 Hz, peaks less and dies away to silence at Reso 127.

**Master.** Type clamp 0x430D9C → 37. The only other use of +0x33 is a generic last-value record
(0x204455A0 + 0x8E·n, +0x84).

**Panel.**
- Type record 16 max → 37. Setter clamp 0x4276C2 → 37. Patch+Cutoff (Type) knob max `movs r0,#0x21`
  0x436404 → 37.
- Names: value-to-text 0x41BB4C, record 16, `cmp r1,#0x21 ; bhi.w 0x41C730 ; tbh` at 0x41BD00 (each
  case is an inlined strcpy into r4). A stub strcpy's (0x43AED9) Cobalt's names (panel 0x4461BC) for
  34–37.
- Warp's title is "Drive" on L modes and "Morph" otherwise (0x421AC4, `type−8 ≤ 24`). 34–37 get "Morph",
  Cobalt's name for it.
- Graph: switch 0x4242B4 (`cmp r3,#0x21 ; bhi 0x42430C ; tbh`; renderers 0x4184A1 SVF, 0x418859 SVF
  Notch, 0x418A91 Dual, 0x418E59 L, 0x419141 Adj Phaser). Without the hook, the default draws whatever
  curve was there before. Cobalt's panel has its own renderers for types 0–3 (0x419A69 for 0–1, 0x419CB9
  for 2, 0x41A061 for 3; Cobalt switch 0x42388E). They lie back to back at 0x419A68–0x41A310, read only
  cutoff/reso/morph (not the type), and use the same helpers and cutoff table as Carbon's (byte-identical).
  They are copied with 19 literals relocated (patch 0x2000D318 → 0x2000D528, graph buffer 0x20007547 →
  0x2000773F). A stub sends 34–37 to them and resumes at 0x4244BC. In 60 random patches they matched
  Cobalt's output.

## Argon filters compared with Carbon and Cobalt (2026-11-03)

Question: which Argon filter types could be served by an engine Iron already has, and is Argon's
pre-filter drive the same as the Carbon/Cobalt filter drive? Method: reading the decompiled engines,
then running them in emulation. Argon: the block function's filter section, from 0x44305A (after the
oscillator render) to 0x4430E6 (where all types leave float output at sp+0x458…). This needs r6 = 0,
r4 = patch, and the inits 0x433F88 / 0x439658, plus voice index v at word 0x1D of each float-engine
state (0x20414E84 + 0x78·v). Carbon: the wrappers 0x424CFD / 0x423409 on a 96 kHz buffer. Parameters
go through each slave's setter (Argon 0x44796C, Carbon 0x429720), with Note>Cutoff and AftT>Cutoff at
64. With no note state, the keytrack path only works at the neutral setting. Small-signal impulse
responses were compared on a 40 Hz–16 kHz log grid: Carbon's Cutoff/Reso (and Warp for SVF) were
fitted to each Argon setting, and the result is the RMS / max dB difference after removing the level
offset. The cutoff smoothers need about 100 blocks to settle (Carbon 0.9995 per sample); fewer blocks
smear the steep slopes.

*Correction (2026-11-04):* Carbon's 96 kHz test input was first made by FFT zero-padding, which wraps
part of an impulse's pre-ringing to the end of the buffer. That made every Carbon-side response 2–3 dB
too low and gave steep high-passes a false low-frequency floor. Re-measured with a windowed-sinc
interpolator and the impulse inside the buffer: Carbon's L 24dB LP is within 0.4 dB of the level of
Argon's Ladder at Morph 0, and Carbon's L 24dB HP falls at 24 dB/oct (−75 dB at 40 Hz with a ~1 kHz
cutoff). The level and floor statements below are corrected. The RMS shape figures were taken after
removing the level offset, and the drive results came from sines; both stand.

**Argon setter IDs.** 0x21 Morph → +0x17 and 0x2040A14E (<<8); 0x22 Cutoff → +0x18 and 0x2040A136;
0x23 Reso → +0x19 and 0x2040A150; 0xC5 Cutoff Scaling → +0x65 and the flag 0x2040C9A4; Distortion
(0x0C) → +0x02, smoothed into 0x2040A15C each block. Distortion is mod destination 30 (`map + 0x3C` in
the dest → slot map).

**What each Argon type is.**

| Argon type | engine | structure | where Distortion acts |
|---|---|---|---|
| 0 Standard, 1 Standard Notch | 0x4340B8 | Chamberlin SVF in 32-bit fixed point, 2× (half-sample average), outputs soft-clipped `1.5x − 0.5x³`. Morph crossfades LP → BP → HP (Notch instead of BP on type 1). | after the filter (0x43FD5C) |
| 2 Classic, 3 Classic Notch | 0x4396D8 | trapezoidal SVF, float, 1× (44.1 kHz), int16 in/out. BP state clipped to ±1, then a cubic. Same LP → BP/Notch → HP crossfade. | after the filter (0x43FD5C) |
| 4 Ladder | 0x43BD68 | the "L" ladder core, see below. Mix: Morph < ½ fades y4 → y2 − 2y3 + y4; ≥ ½ fades on to u − 4y1 + 6y2 − 4y3 + y4. | input of the ladder |
| 5 Ladder Hybrid | 0x43DD80 | same core. Mix fades (0, −1, 2, −2, 0) → (1, −3, 4, −2, 0) with Morph. | input of the ladder |
| 6 Ladder Phaser | 0x43CDC0 | same core. Mix (1, −4 + m, 6, −4, 0); y4 is only used in the feedback. | input of the ladder |
| 7 Sallen-Key | 0x43ED98 | 2-pole Sallen-Key: a one-pole stage, then a second stage with saturated feedback through a one-pole. 2× with the same 16-tap FIR, output × 1.25. Morph fades LP2 → u − 2·y. | input of the filter |

Mix vectors are (u, y1, y2, y3, y4), where u is the ladder input after feedback, as in Carbon's L table.

**The three Argon ladders are Carbon's/Cobalt's L engine.** Same code shape, line for line:
- the 4-pole TPT ladder, G = g/(1+g), with the feedback solved through G⁴;
- run 2× per input sample, the first half fed (x + previous x)/2;
- feedback k·(0.75 − y4²/16) for |y4| < 2, k/|y4| beyond. This is the only nonlinearity: the stages
  are linear;
- the same 16-tap symmetric decimator;
- an output gain table indexed by drive.

The differences:
- the mix row: Argon computes it from Morph per sample; L takes a fixed row per type;
- the resonance scale: Argon 5.6248 + 0.46·d (Ladder) or 5.6265 + 0.378·d (Hybrid, Phaser); Carbon and
  Cobalt 4.3 × 1.38 = 5.934. In the fits Argon Reso r ≈ Carbon r − (0…20);
- the input: Carbon adds +0.1 DC and clips |x| at 4; Argon does neither;
- the drive constants (below);
- the rate: Argon 2 × 44.1 kHz, Carbon real 2 × 48 kHz.

Exact formula matches with L rows:

| Argon setting | L row | measured (rms dB) |
|---|---|---|
| Ladder, Morph 0 | L 24dB LP | 0.25–0.9, same level within 0.4 dB |
| Ladder, Morph ½ | L 12dB/12dB BP ÷ 4 | — |
| Ladder, Morph 1 | L 24dB HP | — |
| Hybrid, Morph 0 | L BP+Notch | 0.9–1.8 |
| Hybrid, Morph 1 | L HP+Notch | 0.9–1.8 |
| Phaser, Morph 0 | L Notch Alt | 0.6–1.4 |

- The max errors (8–17 dB) sit in the notches, where a fraction of a step of cutoff mismatch counts.
- The Morph ½ and Morph 1 rows can't be reached on Argon itself. Argon smooths Cutoff, Reso, Morph and
  Distortion with `s = (s·0xFE0B + v·0x1F400) >> 16`. The truncation makes it settle below the target:
  64 → 16221 (0.495), 127 → 32317 (0.986).
- So Ladder at Morph 64 keeps an LP4 residue about −40 dB below its BP, which shows as a notch and an
  LP floor below the band. At Morph 127 it keeps a BP residue about −31 dB down, so its HP flattens to
  12 dB/oct far below cutoff.
- Nothing else in Carbon or Cobalt matches the Phaser at Morph > 0. Adj Phaser and Balanced Phase use
  `x − 4y1 + 4(w²+2)y2 …`; their best fits are 3.4–9.7 dB rms off.

**Standard / Classic vs Carbon SVF LP/BP/HP and SVF LP/Notch/HP (types 0, 1).** These are the same kind
of filter (2-pole multimode, crossfade LP → BP or Notch → HP), but not the same algorithm.
- With Cutoff, Reso and Warp fitted, the small-signal match is 0.35–1.5 dB rms over most settings.
  The HP end with resonance is worse: Standard 4.9–6.6, Standard Notch 2.3–5.6, Classic Notch 3.1.
- Knob mappings differ. Argon Reso 0 ≈ Carbon Reso 21–58, and Argon's Morph positions don't line up
  with Warp. Standard loses up to 12 dB of passband at high Reso (sine, Reso 115: −12.4 dB; Carbon's SVF
  −1.5 dB).
- They distort differently. At Reso 115, 110 Hz, amplitude 0.7, Standard's H3 is −56 dB and Classic's
  −96 dB; Carbon SVF is −90 to −94 dB.
- Their Distortion is a separate per-voice shaper after the filter, which Carbon doesn't have:
  0x43FD5C, 794 bytes, int16. It is `y = x·(A+1)/(A·|x|+1) · g(A)` with A = Distortion·16 (pre-gain
  1–17, +20.6 dB small signal at 127) and g from 0x45DC1C (0.977 → 0.629). The amount is reduced for
  voices above 450 Hz.

**Sallen-Key: no counterpart.**
- At Morph 0, small signal, it is a plain 12 dB LP: Carbon SVF LP, Dual LP or L 12dB LP fit within
  0.14–0.7 dB rms (L 12dB LP is worse with resonance: 1.3–3.6).
- Its Morph end (u − 2y) matches nothing: 4–8 dB rms against L 12dB HP and SVF HP.
- It saturates far more than Carbon's SVF at the same tuning: H3 −45 dB vs −90 dB at Reso 115,
  amplitude 0.7.

**Drive.**
- Pre-filter drive exists only on the float types (Ladder, Hybrid, Phaser, Sallen-Key). On Standard and
  Classic, Distortion acts after the filter.
- On Carbon and Cobalt, only the L modes have a filter drive (Warp, titled "Drive"). Carbon's and
  Cobalt's L drive are identical: constants 5.65 and 0.1, and the same gain table (Cobalt 0x44AB10 =
  Carbon 0x441068, apart from a guard entry).

Argon ladders vs L modes:

| | Argon Ladder / Hybrid / Phaser | Carbon / Cobalt L modes |
|---|---|---|
| ladder input | x·(1 + 6d) | (clip(x, ±4) + 0.1)·(1 + 5.65w) |
| output gain (table) | 1/(1 + 2.8d) (0x45DF20) | 1/(1 + 1.4125w) |
| resonance | grows with drive (+8% / +6.7%) | independent of drive |

- Both put the gain at the input of the feedback loop, and the feedback saturator is the only
  nonlinearity. So **at Reso 0 neither drive distorts: it only changes level**.
- Measured small-signal level at full drive: Argon +5.0 dB, Carbon +8.6 dB (formula +5.3 / +8.8).
- With Reso 100 at the same tuning, 110 Hz, the odd harmonics agree within 0.5 dB at every drive (H3
  −50.6 / −50.6 dB at amplitude 0.25 and full drive; −30.4 / −29.9 at 0.7).
- Carbon adds even harmonics and DC from its +0.1 offset (H2 −44 dB at 0.25 and full drive, H4/H6 at
  higher levels). Argon has none (H2 at the −85 dB floor).
- Verdict: the same drive, apart from Carbon's offset, its stronger level rise and Argon's resonance
  boost.

Sallen-Key's drive is a different law: input × (0.7 + 1.8d), which is −3 dB at 0 and about +8 dB at
127 (measured −4.0 → +7.0 dB), with no output compensation and a fixed resonance (2.76·reso).

**What this meant for Iron.** See the next section for what was built. Reusing Carbon's L engine for the
ladders was dropped: it would still need Morph per sample, the drive → resonance coupling, Distortion
from +0x02 instead of Warp, and four of its constants changed, which leaves almost nothing reused. The
ladders share one core in C instead, next to Carbon's front end in C.

## Argon filters on Iron (types 38–45, `tools/glue/argon_filter.c`, 2026-11-04)

Status: checked in emulation (unicorn) only, not on hardware.

**Types and controls.**
- 38 Standard, 39 Standard Notch, 40 Classic, 41 Classic Notch, 42 Ladder, 43 Ladder Hybrid,
  44 Ladder Phaser, 45 Sallen-Key (Argon types 0–7).
- Warp is Argon's Morph (titled "Morph": the panel's `type − 8 ≤ 24` test already gives that).
- Distortion is new: ID 0xC1, patch +0x02, NRPN 36:17, Filter menu after Warp.
- Free Run moved to bit 6 of +0x65 to free +0x02 (below).

**Slave.**
- The glue (9.5 KB) sits after the OscMod glue, then Argon's tables (8, 2.7 KB). Its .bss (2 KB) is after
  OscMod's first history buffer, in the Argon scratch RAM.
- The filter dispatch literal (types > 7) points at `af_filter_block`. Types below 38 go on to
  `cobalt_filter_block` and from there to Carbon's wrapper. Type clamp 45.
- The image is 961,536 bytes and ends at 0x4FAAB0, leaving 21 KB.

**Front end.** `front_end()` is Carbon's L engine 0x421C70 up to its ladder, in C: cutoff knob smoother
(0.9995), AftT>Cutoff, Vintage, the per-sample input 0x20406728 (envelope), the cutoff / reso / warp mod
paths, key tracking with its log2 polynomial and Cutoff Scaling, and the glide state it advances. Reso
and Warp use the wrapper's 0.99 ramps. All globals are checked against the engine's literal pool at
build time (`CarbonSlave.FILTER_LITERALS`).
- Checked: a test build adds Carbon's own ladder (its constants and mix rows) to the same front end. Over
  24 random states (patch, flags, routing, ctrl and audio mod buffers, aftertouch, Vintage, key tracking,
  envelope) it matched Carbon's wrapper 0x423409 within 1e-6 relative, including the glide state.
- One change for the Argon types: the Cutoff knob uses Argon's scale (`Cutoff << 8` / 32767, 127 → 1)
  instead of `/ 127`. Carbon's is up to 0.8 semitone higher at the top.

**Coefficients.**
- Every Argon table is `tan(2πf/fs)` at its engine's rate: 0x4709BC at 88.2 kHz, 0x486B18 (Classic) at
  44.1 kHz. Carbon's 0x449850 is the same frequencies at 96 kHz. Verified to 4–5 digits.
- Ladders and Sallen-Key use Carbon's g directly.
- Classic, at 48 kHz, uses `tan(2·atan g)`, capped at 5.7113 as Argon's table is.
- Standard's F table 0x45C0F0 is `sin(2πf/fs)`, converted to Q31, so it uses `g / √(1+g²)`. Its cap
  (F = 0.5, i.e. f = 7350 Hz in Argon's units) becomes the same frequency at 96 kHz.

**Cores** (Argon addresses):

| core | Argon | port |
|---|---|---|
| Ladder / Hybrid / Phaser | 0x43BD68 / 0x43DD80 / 0x43CDC0 | shared code; per-type mix and reso scale (5.6248 + 0.46d, or 5.6265 + 0.378d); drive (1 + 6d); gain table 0x45DF20 |
| Sallen-Key | 0x43ED98 | input × (0.7 + 1.8d), k = 2.76·reso, output × 1.25 |
| Classic | 0x4396D8 | 1× at 48 kHz on the 96 kHz buffer decimated with the 16-tap FIR; reso curve 1 − (1 − r)², ×(1 − 0.293r) and ×32000 into int16 units, clamped as Argon stores it |
| Standard | 0x4340B8 | the fixed-point loop as Argon has it: 25-bit state saturation, the 1.5x − 0.5x³ shaper, reso tables 0x486614 / 0x47DA0C / 0x47DB10, morph tables 0x47231C / 0x458FEC / 0x46DC30, its 563/32204 integer smoothers |
| Distortion stage | 0x43FD5C | after Standard and Classic: integer smoothers 250/32517, gain table 0x45DC1C |

- All 2× cores take Carbon's two 96 kHz samples and decimate with Argon's FIR (the same taps as Carbon's).
- The Distortion stage's reduction above 450 Hz uses the voice's key-tracked pitch (key tracking
  `A·C`). Argon weights osc 1 and osc 2 by Mix, and its osc 2 branch tests osc 2's pitch but computes the
  factor from osc 1's (an Argon bug), so one pitch is as faithful as it gets.
- A type change clears the filter states, as Argon's type change does.

**Argon quirks reproduced.**
- `argon_scale()`: Argon's `(s·0xFE0B + v·0x1F400) >> 16` smoother settles at `255.49v − 130.8`, so
  Morph 127 is 0.986 and 64 is 0.495. It applies to Reso, Morph and Distortion in the ladders and the
  Sallen-Key, and to Reso and Morph in Classic.
- Standard's integer cutoff smoother settles at `0.998x − 130.8`, about 0.7 semitone low.
- Standard's reso and morph integers settle one below `byte << 8`. This picks the table entries at
  boundaries.

**One Argon bug not reproduced.** Its ladders compute `(x[n−1] + x[n]) / 2` for the first half-step,
but their unsaturated branch overwrites it and uses `x[n]`, so the ladder sees each sample twice. Iron
gives every branch Carbon's true 96 kHz sample. A test-only switch (`AF_ARGON_INPUT`) reproduces it.

**Checks** (all in emulation):
- *Cores against Argon's filter section, same settled controls and input.*
  - Ladders and Sallen-Key: 1e-4 relative at low resonance, 0.1–0.9% at high resonance and self-oscillation.
  - Classic: 3e-4 to 2.5e-3 RMS.
  - Standard: 3e-4 to 6e-3 RMS.
  - Two traps: Argon's controls need about 1,500 blocks to settle (per-block smoothers 0.96 and 0.98),
    and self-oscillating states carry over between cases unless cleared.
- *Built slave against Argon, at the same knob values.*
  - Multitone of 20 sines from 50 Hz to 10 kHz, 32k-point, small signal, 7 settings per type: Iron − Argon
    is 0.16–0.6 dB RMS. The maximum is 0.3–1.4 dB, mostly at 10 kHz, where the rates differ (96 vs
    88.2 kHz, and Argon's held input).
  - Exceptions: Ladder and Phaser at Morph 127 with Reso 90 differ deep in the stopband, at Argon's
    int16 noise floor.
  - Harmonics, 110 Hz at 0.5, Distortion 0 / 64 / 127: H1 within 0.1–0.5 dB; H3–H7 within 0.3–1.4 dB
    where above the noise floor.
  - Sines at 40 / 100 / 400 Hz: within 0.03 dB.
- *Robustness.* 720 blocks of random types (Carbon, Cobalt, Argon), settings, mod states and input up
  to ±4: no non-finite output.
  - Peaks of 20 on the Phaser and Hybrid at ±4 white noise with high drive (their high-pass-like mixes).
    Carbon's L reaches 12 on the same input.
  - Argon never sees more than ±1 at its filters (int16 oscillator buffers); Carbon's oscillator sum can.
- *Regressions.* The panel, knob and wave tests and the master tests give the same output as before in
  both builds.
- *CPU* (instructions per block, 4 voices):

  | type | instructions |
  |---|---|
  | Standard | 168k |
  | Classic | 138k |
  | Ladders | 156–161k |
  | Sallen-Key | 138k |
  | Carbon L | 144k |
  | Carbon SVF | 176k |
  | Carbon Dual | 99k |
  | Cobalt Reso LP | 104k |

**Free Run and Distortion.**
- *Slave.*
  - `ar_setter` (argon_glue.c): 0xC1 stores +0x02; 0xC3 and XCore's bit 6 set `ar_free_run`.
  - The note-on test 0x41ED8C (`ldrb r3,[r4,#2] ; cmp r3,#0`) becomes a `bl` to a stub reading
    `ar_free_run`.
  - The offset → ID table maps +0x02 to 0xC1.
- *Master.*
  - Setter table: 0xC1 → stub storing +0x02. 0xC3 → stub setting or clearing +0x65 bit 6 (it was
    0x431772: clamp, then store +0x02).
  - XCore stub and `am_cc_in` keep bits 4–6.
  - Offset → ID table: +0x02 → 0xC1.
  - Last-value getter 0x43DFE8: 0xC1 → +0x02, 0xC3 → bit 6, 0xC6 → bits 0–3.
  - Mutate mode of +0x65 → 0. Mode 2 added a random step to the whole byte, which could flip the type
    bits and now Free Run.
  - Patch apply 0x440980 is hooked by `am_apply`, chained under the multi's hook: a record with
    +0x02 = 1 and bit 6 clear (stock Free Run on) becomes bit 6 set, +0x02 = 0, if it doesn't have the
    layout bit of "Freeing +0x63". It is changed in place
    in RAM; a flash record (Init patch 0x44E440) is applied from a copy. The applies' callers then send
    the edit buffer (`0x42F8D4(0, …)`), so the slaves and the panel get the converted record.
  - The multi's part loader converts the same way, since it sends its own part buffers to the slaves.
- *Panel.*
  - Distortion record after the multi records (index 275, or 267 without multi), group 4.
  - Filter menu 0x44BB40: Cutoff, Reso, Warp, Distortion, Type, Cutoff Scaling.
  - Patch receive's offset → ID table 0x4455EC: +0x02 → 0xC1.
  - All 20 ID switches:
    - 0xC1 gets a copy of the XMod case at +0x02;
    - except in the setter's switch, 0xC3 gets a copy of its own case reading +0x65 and `ubfx #6, #1`,
      and 0xC6 a copy reading +0x65 and `and #0xF`. Three XCore cases fall through into the switch's
      join code; their copies branch there.
  - `ap_setter` puts back what the setter's stock cases overwrite: Free Run's store into +0x02 and
    XCore's whole-byte store into +0x65.
  - The knob handler's own loads (Patch+XMod 0x435FF6, XCore 0x436972) call small stubs.
  - Patch+Warp turns Distortion (knob handler, see "Patch+Warp → Distortion" above).
  - NRPN 36:17 ↔ 0xC1; forward table entry 0xC1.
- *Checked.*
  - Master: setter, forwarding, getter and apply with five records, both builds. The no-multi apply
    stops at a peripheral read in its Linked Sequence load, after the patch bytes are applied.
  - Slave: setters and the note-on reset.
  - Panel, both builds:
    - the record and the menu; the Type names 34–45;
    - setter fix-ups for 0xC3, XCore with and without flag, and 0xC1;
    - the encoder on Free Run (toggles bit 6, stops at 1), XCore (keeps bit 6) and Distortion;
    - patch receive (+0x02 = 77, +0x65 = 0x43);
    - NRPN 36:17 in and out.
    The one unmapped access in that test (0x4168F0, at patch receive) also happens on the stock panel
    with the same record.
- *Not checked.* The whole chain on hardware.

**Panel graph.** Argon's renderers 0x41AB28–0x41B9DC (types 0/2/7, 1/3, 4, 5, 6) are copied with
30 literals relocated:

| Argon | Carbon |
|---|---|
| patch 0x2000E3A8 | 0x2000D528 |
| cutoff table 0x449704 | 0x4467C4 (identical) |
| graph buffer 0x200076E3 | 0x2000773F |
| f2d / dmul / d2f helpers | Carbon's identical copies |

Sallen-Key's `cmp r0,#7` (0x41AB52) becomes 45. Type names come from Argon's panel strings. The graph
and name stubs now cover 34–45.

**Limits.**
- The patched MODALapp has types 38–45 and Distortion and reads dumps in this layout (`argon-filters`,
  `dump-layout`, see "Carbon editor: Iron's Argon features"); checked offline only.
- An Iron patch saved with Free Run off and Distortion exactly 1 loads as Free Run on, Distortion 0.

## Distortion as a mod destination (destination 59, 2026-11-04)

Status: checked in emulation (unicorn) only, both builds, not on hardware. The patched MODALapp has it
(`argon-filters`): see "Carbon editor: Spread and Osc2 Tune Mode".

**Carbon's destinations.** 0–57 are named (0 Osc1 Contour … 19–21 Filter Cutoff / Reso / Warp … 57 FX3 F).
58 (0x3A) is "-": the panel's encoder lists it first (position 0), the slave's per-block compute skips
slots on it (0x4253D2), and its name text is the default "-". So Distortion takes 59 (0x3B). Every
per-destination table has 59 entries (0–58), on all three processors.

**Argon** (slave 3.2). Distortion is destination 30; route-map entry `0x204002BC + 0x3C`. The ladders
(0x43BD68 …) and the Distortion stage (0x43FD5C) read it per sample, under its own mod-active flag:
`d = sat15(ctrl[v] + smoothed + lfoA[v][i] + (dep · lfoB[v][i] >> 15))`, where
`dep = sat15(ctrl[v] + Distortion << 8)` (127 → 0x7FFF), mirrored (0x7FFF − dep) when the MEG
polarity byte (+0x1E) is 0. That is Carbon's Reso / Warp mod (front end 0x421C70). In the stage,
the modulated path drops the 450 Hz pitch reduction and uses the gain table interpolated and
unsmoothed (the plain path smooths it). The stage's depth reads voice 0's control value
(`ctrl + map · 8`); the ladders read the voice's own. Argon allows every source on it (table 0x475200).

**Slave** (`iron.py` slave step 10):
- Tables copied with a 60th entry and their literals repointed:
  - allowed pairs 0x44B5A8 (row 59: all 12 sources);
  - flags 0x44B444 (2, as for Warp: computed per voice);
  - destination → parameter ID 0x44B530 (0x7F). Removing the last slot on a destination re-applies that
    ID's value; 0xC1 has no case in that switch (it would apply 0) and the glue reads +0x02 itself.
- Bytes already 0 at index 59 (padding): 0x44B3CC and 0x44B56C (compute pass selection, 0 as for Warp).
  Also the MEG polarity bytes 0x20410964 / 0x20410A44, written by 0x424FD4 by destination and not
  otherwise referenced.
- Limits 0x3A → 0x3B:
  - route add 0x4250E0;
  - source setter 0x42B562;
  - destination setter 0x42B5FC;
  - the route clear loops in clear-all 0x42ADB0 and mod init 0x42BC24 (`add.w r2,r3,#0x76` → `#0x78`).
  The mod-active switch 0x424E1C stops at 0x26, so 59 gets no flag. Clear-all's reset gate (0x42ABEE,
  `≤ 0x3A`) skips 59, which needs no reset.
- The routing array 0x204020B8 (int16 per destination, .data) is followed by an int16 at 0x2040212E: patch
  +0x53's depth, written by the setter 0x429AD2 and read at 0x42B70E, .data value 0x7FFF. Its two
  literals point at a new int16 in free RAM (after the Argon filter glue's .bss). A stub before main
  (reset literal 0x410248 → 0x42BD15) sets it to 0x7FFF and route[59] to 0x7F.
- Glue (`argon_filter.c`, `front_end`):
  - The mod is on when a slot has source ≠ 0x7F and destination 59. The slave sets no mod-active flag
    for 59, and removing the last slot leaves `route[dst]` at that slot.
  - Then `ds = route[59]·4 + v`, `dd = ctrl[ds]`, `ddep = clamp01(+0x02/127 + dd)`, mirrored when the
    polarity byte [59] is 0.
  - Ladders and Sallen-Key: `d = clamp01(argon_scale(smoothed) + dd + lfoA + ddep·lfoB)`.
  - Standard and Classic: Argon's modulated stage path. Its depth uses the voice's own control value
    (Argon: voice 0).
  - Mod values are computed per sample from the buffers, not stored; a 128-float array no longer fit
    the glue's RAM.

**Master** (`iron.py` master step 7, after the multi): the same tables are copied:
- pairs 0x4521F8;
- flags 0x452070, entry 2 (its compute only does flag bit 0, the FX destinations, so it keeps the slot
  and skips it);
- destination → ID 0x45215C, entry 0x7F; 0x452198[59] is 0.

Limits:
- find-slot 0x4260FA;
- route add 0x42DE6C;
- destination setter 0x43CD5C.

The int16 after its routing array (0x204007D2, .data 0x7FFF, 5 literals) moves to `MOD_RAM` (0x20453FF0).
The boot stub sets it and route[59], then goes on to main or the multi's boot stub.

**Panel** (`iron.py` panel step 5b'):
- allowed pairs 0x444698 (2 literals, row 59 all sources);
- encoder order: position → destination 0x446A08 and destination → position 0x446490, 60 entries,
  Distortion at position 4 after Filter Cutoff / Reso / Warp;
- limits:
  - allowed() 0x4161CC;
  - destination setter 0x42663C;
  - mod assign in the knob handler 0x435ECE;
  - encoder clamp 0x42D54E (`cmp r0,#0x3a ; it ge ; movge r0,#0x3a`);
- ID → destination 0x444364: 0xC1 → 59;
- name: 0x41B420 hooked at entry, 59 → "Distortion" (the Argon8's name for it).

The encoder edits a pending destination (int8, literal 0x42D618) that is applied later. A second
encoder case (0x42F0E2) goes through the same order tables.

**Checks** (unicorn, scratchpad `test_mod_panel.py`, `test_mod_slave.py`, `test_mod_master.py`):
- *Panel, both builds.*
  - Names 21 / 58 / 59: Filter Warp / - / Distortion.
  - The encoder from Filter Warp goes +1 → 59, +1 → 0, then back 59, 21, 20. It clamps at "-" and at
    Global Pitch.
  - The setter takes 59 for ID 0x6C and refuses 60.
  - Patch+Warp while assigning LFO1 makes a slot (LFO1, 59); Warp makes (LFO1, 21).
- *Slave.*
  - At boot the moved int16 is 0x7FFF and route[59] is 0x7F.
  - The destination setter, a second slot on the same destination, remove and clear-all behave for 59
    as for 21. Clear-all leaves the moved int16 and +0x02 alone.
  - The per-block compute 0x42530C writes the same accumulators for a slot on 59 as on 21 (sources
    LFO1, MEG, Velo).
  - Filter glue at 110 Hz:
    - Ladder and Sallen-Key with a slot and zero mod are bit-identical to no slot;
    - Standard and Classic settle within 1.3e-3 of it (their modulated path's gain isn't smoothed);
    - +0.5 of LFO A raises the drive on all four;
    - all outputs are finite.
- *Master, both builds.*
  - Boot reaches main through the stubs with the moved int16 0x7FFF and route[59] 0x7F.
  - The destination setter stores 59 like 21 (slot, route, the same follow-up message) and refuses 60.
- *Not checked.*
  - Hardware.
  - The whole chain: panel → master → slaves and back.
  - The modulation's sound against an Argon8.
  - The app.

## Param B as a mod destination (destinations 61, 62, 2026-11-05)

Status: checked in emulation (unicorn) only, both builds, not on hardware. The patched MODALapp has them, and the Cobalt import keeps
its slots on Param B: see "Param B in the mod slots".

Only the Cobalt algorithms take it (user's decision, 2026-11-05). On Argon's types a slot does nothing: a WavMod is a mip
build (per oscillator, shared by the four voices, in the main loop), so it can't follow a per-voice modulation, and the WavMod
stays the one +0x66 / +0x67 picks. PWM and the noises don't read Param B but for Square Noise's WavMod, and Carbon's Cores
don't read it at all.

**Cobalt** (slave 2.1). Destinations 3, 4 ("Osc1 B", "Osc2 B"), all 12 sources allowed (panel rows 3, 4 of 0x443950). Route +6 / +8,
polarity byte [3] / [4], flags 0x2040AADA / 0x2040AADC. It's used in three places:
- *34 of the 40 algorithms* read it themselves, per sample, under the flag, with their usual
  `clamp(ctrl + p + lfoA + depth·lfoB)`. They read their own oscillator's only.
- *The voice function* (0x439774) on an algorithm with sub-oscillators (+0x264[osc], the six of `co_spread`: VA Sweep, Spread Saw, Spread
  Sqr, Spread Tri, PWM, PWM Dual, which don't read the flag themselves) recomputes the ratios once a block, first sample of the
  LFO buffers. B ≤ 63 (0x43A008): `p = B/63`, `depth = clamp01(p + ctrl)` mirrored when the polarity byte is 0,
  `x = clamp01(ctrl + (p + depth·lfoB) + lfoA)·63`, ratios interpolated between x and min(x + 1, 63). B ≥ 64 (0x43A200): `p = (B − 64)/63`,
  index `trunc(B + (ctrl + depth·lfoB + lfoA)·63)` clamped to 64–127, no interpolation.
- *Note-on* (0x4166A4): an algorithm with sub-oscillators randomises their phases on an aligned B too when the flag is on.

**Glue** (`cobalt_glue.c`). Algorithms read `cv_mod_*[route·4 + voice]`, and the view is refilled on every call, so B needs no buffers of
its own: routes 3, 4 stay at 0, and `cobalt_render` copies the routed slot's LFO buffers and control value into the voice's row of the view's
slot 0, which nothing else reads (checked: no read of it on any of the 40 with the flags off). So no RAM. Two oscillators can
share it because an algorithm only reads the one it's rendering. On as for Spread: scan the 8 slots (no mod-active flag, `route[]` goes stale).
`param_b_ratios` and `note_reset` are the voice function's. Spread's second instances go through the same path.

**Destinations.** As in "How to: add a mod destination", with two moves the notes didn't see coming:
- Slave route[62] is 0x20402134: not a scalar but a `float[4]`, one per voice (next variable 0x20402144). All 16 bytes move, 13 literals.
  Polarity [62] is an int16 (3 literals), moved too; the second array's [61], [62] are padding.
- Master route[62] is 0x204007D8: the **slot status array, 8 bytes**. It has 4 literals to it, and a fifth, 0x204007D7, to the byte
  *before* it, for a pre-increment walk (`ldrb r6,[r5,#1]!`, 0x43DD90). A search for literals equal to the address misses that one.

`md_ram` (slave): +0 int16 (patch +0x53's depth), +4 int16 (was route[60]'s; the notes called it a float, it's `ldrh`), +8, +12 polarity [60],
+16 polarity [62], +20 the float[4]. `MOD_RAM` (master): +0, +4, +8 the status array; it's full at 16 bytes.

**Panel.** Rows all 1, listed after Osc1 Contour and Osc2 Contour, names "Osc1 Param B", "Osc2 Param B" (Cobalt's are "Osc1 B", "Osc2 B";
Carbon's say "Osc1 Contour"), ID → destination 0xB4 → 61, 0xB7 → 62, which makes Patch+Contour's mod assign work.

**Checks** (unicorn; scripts in the session scratchpad, kept outside the repo). Both builds unless noted.
- *Against stock Cobalt, on its own memory layout.* Ratios through its real voice function, 1500 cases of random B, control values, LFOs and
  polarity: within 1.4e-7 (control: in 1217 the unmodulated ratio differs). All 40 algorithms × 2 oscillators × 4 settings × 3 blocks: stock code from
  the state Iron hands it, with Param B on another slot: Iron's samples **identical**, 960 of 960 blocks, and on the four that need a wider stimulus
  to show it (PWM Saw Erase, RM Sqr, RM Tri Sqr, RM Saw Sqr).
- *Through the link.* The real master's sends (0x44027C) into the slave's CC handler 0x42B800, then the task 0x425F74 under the tick: route[61], [62]
  and the slots as sent, B1 and B2 change the audio (route and B1 on the `--no-multi` master too); the previous build drops the slot. A slot on the other oscillator changes nothing. Removing it turns the
  flag off with route[61] stale. Spread on: finite and modulated.
- *No effect elsewhere.* 9 types (Carbon 0, 20; banks 96, 103, 131; 132–135) × Param B 0, 70, both slots at full depth: audio **bit-identical** to no slot,
  no rebuild, `ar_mode`, `built` and +0x66 / +0x67 unchanged. Controls: a Contour slot does move a bank, and Param B itself does pick the WavMod.
- *Unit tests, extended:* boot values, moved variables, setters take 62 and refuse 63, route bookkeeping, compute 0x42530C same as for Warp, MEG slots,
  status through 0x426130, names, encoder walks, Patch+Contour assign, allowed().
- *Regression.* Old against new, real factory patches: master patch apply 300 of 300 identical (edit buffer and every send); whole slave task 57 patches,
  4 voices, bit-identical. Three more (097-Carbonic Acid, 253-5th Avenue, 270-Disty Dancing: Cores 16, 52) couldn't be compared: they fault in the harness, identically on
  old, new and **stock** 1.1 (a table pointer the partial boot doesn't set), so that's the harness, not the firmware.
- *Not checked.* Hardware. The panel → master leg with the real link (the master was fed the CC). The sound against a Cobalt8.

**Load** (whole task, emulated instructions, 4 voices on a slave, both oscillators on the algorithm; not cycles). No slot: +0.1%, all 40. Both B
slots against no slots: the six ratio algorithms +3%, the others +8–10% mean, +7–9% peak (worst PWM Tri Sqr). Most of it's the algorithms' own per-sample
path, and a slot costs about 3% on any destination, so the fair comparison is two Contour slots: **at most +3%, and 2.5% less on Spread Sqr**. The highest
at XCore 0 is 600.9k against the 601.3k two Contour slots already take on Spread Sqr, so this is no new load class. Note-on peaks with Phase Mod: 918.6k against
910.9k, +0.8% on today's worst. Tick model, deadline 1.01 × the patch's two-Contour peak: 1 lost tick on VA Crushed and PWM Tri Sqr, none frozen, none at 1.05 ×.
The real deadline still isn't known (see "Spread and the block deadline").

## How to: put a parameter on a Patch+knob combination (panel, 2026-11-04)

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
| 14 | 0x436004 | Level1 (0x13, +0x09) | Glide (0x05, +0x00) | Iron: Spread (0xC2; Param B until 2026-11-03) |
| 15 | 0x435FE8 | XMod (0x12, +0x08) | XCore (0xC6, +0x65) | Free Run (0xC3) |
| 16 | 0x436190 | Level2 (0x14, +0x0A) | Drift (0x97, +0x05) | — (Iron used it until 2026-11-04) |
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
6. *Test in unicorn*, as in scratchpad `test_warp_knob.py`:
   - boot to main;
   - write UI +0 = &button 16's held flag (0x200050E0 + 16·12 + 5), UI +0xD, and UI +0xA = 0x7F;
   - open the display gates: 0x200075A7 = 0, 0x2000A174 = 1, 0x2000790A = 0;
   - hook 0x435AC0 to return the knob index, then call 0x435DE0(0, delta).
   Check the patch byte, the clamps at 0 and max, PATCH_USED, the setter / MIDI / send calls and the
   record found. Also check that the knob without Patch, and with shift, behaves as stock.
7. *Document* it in the README's panel controls, the iron.py docstring and these notes.

## How to: add a mod destination (all three processors, 2026-11-04)

Worked examples: Distortion as destination 59, Spread as 60, Param B as 61, 62 (`iron.py` slave step 10, master step 7,
panel step 5b'; the sections "Distortion as a mod destination" and "Param B as a mod destination" above have the addresses).
The constants are DEST_DIST, DEST_SPREAD, DEST_PARAM_B, N_DESTS (Carbon's count) and EXTRA_DESTS. The helpers:
- `extend_table(img, at, base, size, extra, n_refs, end)` copies a table plus `extra` to free flash. It
  repoints the literals and fails unless the stock image has exactly `n_refs` of them.
- `bump(img, addr, old, new)` patches a limit after `expect()`ing its stock bytes.
- `literal_refs(img, value, end)` lists the literals that point at an address.

**Carbon's model.** A slot is (source, destination, depth) at patch +0x68 + 3·n. Destinations 0–57 are
named, and 58 is "-". Every per-destination table has 59 entries (63 in Iron). The work splits by
processor:
- The panel lists and names the destinations, checks which sources may go to which, and maps a knob's
  ID to its destination for knob assign.
- The master stores the slot, keeps a routing array and forwards to the slaves. Its own engine computes
  only the FX destinations (flag bit 0).
- The slave keeps the routing array `route[dst]`, an int16: the slot whose buffers carry dst's mod. Each
  block it fills those buffers: the control value at 0x204109C4 [slot·4 + v], and LFO A / LFO B at
  0x20408964 / 0x2040C964 [(slot·4 + v)·128 + i].

**Every place that knows the count** (Iron's values, the stock `0x3A` is now `0x3E`):

| Processor | Table / limit | What to add for a new destination |
|---|---|---|
| panel | pairs 0x444698 (12 words per destination) | a row: 1 = source allowed (Argon's per-source table is 0x475200) |
| panel | order 0x446A08 / position 0x446490 | where it appears in the encoder's list, then recompute positions |
| panel | name 0x41B420 | a case in the name hook |
| panel | ID → destination 0x444364 | the parameter's ID → the new number (knob assign) |
| panel | limits 0x4161CC, 0x42663C, 0x435ECE, 0x42D54E | bump |
| master | pairs 0x4521F8, flags 0x452070, dest → ID 0x45215C, 0x452198 | an entry each |
| master | limits 0x4260FA, 0x42DE6C, 0x43CD5C | bump |
| master | routing array 0x2040075C | a free int16 at route[n] |
| slave | pairs 0x44B5A8, flags 0x44B444, dest → ID 0x44B530 | an entry each |
| slave | pass selection 0x44B3CC, 0x44B56C; polarity RAM 0x20410964, 0x20410A44 | an entry each (0 / unused, as for Warp) |
| slave | limits 0x4250E0, 0x42B562, 0x42B5FC; clear loops 0x42ADB0, 0x42BC24 (`#0x7E` = 2·count) | bump |
| slave | routing array 0x204020B8 | a free int16 at route[n], 0x7F at boot |

The entries:
- *Flags:* 2 means computed per voice, like Warp.
- *Dest → ID:* the ID re-applied when the last slot on the destination is removed. Use 0x7F unless the
  slave setter has a case for that ID and the parameter needs it.
- *Pass selection:* 0 as for Warp; look at a similar stock destination.

**Consuming it in the slave** (the DSP glue does this itself, see `argon_filter.c`, `front_end`):
- The slave's mod-active switch 0x424E1C stops at 0x26, so destinations above it get no flag. Removing
  the last slot also leaves `route[dst]` stale. So decide "modulated" by scanning the 8 patch slots for
  source ≠ 0x7F and destination = n.
- Then `s = route[n]·4 + v`, `c = ctrl[s]`, `depth = clamp01(value/127 + c)`, mirrored (1 − depth) when
  the polarity byte [n] is 0.
- Per sample: `c + lfoA[s·128 + i] + depth·lfoB[s·128 + i]`, as Carbon's Reso / Warp front end
  0x421C70 does.

**What sits past the arrays.** Index 59 was padding, and 60 wasn't, but each case is a small variable that can
move rather than the array around it. That's what Iron does for 60–62; the boot stubs copy the `.data` values from where
they were, so no load address is needed:
- `route[60]` and `[61]` overlap a word: slave 0x20402130 (an int16 and padding, 13 literals), master 0x204007D4 (20 literals). Moved.
- `route[62]`: slave 0x20402134 (`float[4]`, 13 literals), master 0x204007D8 (8 status bytes, 4 literals and one to the byte before). Moved whole.
- The polarity arrays have variables at [60]: 0x204109A0 and 0x20410A80 (2 literals each, `.bss`), and at [62] 0x204109A2 (3). Moved and zeroed. The
  arrays themselves can stay: only 0x424FD4 writes them, by destination, for source 3 (MEG).
- Bytes [60] of 0x44B3CC and 0x44B56C (slave; 1 there) and 0x452198 (master; a string starts there) aren't free. Each
  table has one literal, used by two instructions, and is copied.

**Before moving a variable,** find out what it is, not just how many literals point at it: look at how it's accessed (an index means an array, so
the next referenced address is its size) and search for literals at address − 1 and − 4 too (a pre-increment walk starts before the base).

**Destination 63 and up.** route[63] is free, and on the slave up to route[69], in what the `float[4]` left; on the master up to route[65], in
what the status array left, and `MOD_RAM` is full. Polarity [63] is free; [64] is 0x204109A4 (16 literals) and 0x20410A84 (2). Past one more,
relocating the routing array (74 / 79 literals) wins.

**Steps.**
1. Find how the source firmware does it (Argon: destination, route map, mod-active flag, formula).
   Write it down here.
2. Extend the tables and bump the limits on all three processors. Check the stock bytes and the literal
   counts.
3. Make the routing array slot free, and set it to 0x7F at boot: chain a stub on the reset handler's main
   literal, after any stub already there.
4. Read the mod in the consumer.
5. Panel: name, list position, allowed sources and the ID → destination entry.
6. Test in unicorn (scratchpad `test_mod_panel.py`, `test_mod_slave.py`, `test_mod_master.py`):
   - boot reaches main with the boot values;
   - the setters take n and refuse n+1;
   - route bookkeeping: set, a second slot on the same destination, remove, clear-all;
   - the slave's compute 0x42530C fills the same buffers for a slot on n as for one on a stock
     destination with the same flags;
   - the consumer: zero mod equals no mod, a mod changes the output, the output stays finite;
   - panel names, the encoder walk and its clamps, and Patch/knob mod assign.
7. The patched MODALapp has its own destination list, with its own table of allowed sources: see "Carbon editor: Spread
   and Osc2 Tune Mode". It has destinations 59 to 62: see also "Param B in the mod slots".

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
- Panel records 267–274 (Multi, Part, Patch A, Patch B, Mode, Split Note, Split Velo, FX) replace menu 28.
  Link IDs: 0xD0 Part, 0xD1/0xD2 Patch A hi/lo, 0xD3/0xD4 Patch B hi/lo, 0xD5 Mode, 0xD6 Split Note,
  0xD7 Split Velo, 0xD8 FX, 0xD9 Multi (on/off).
  No stock master, slave or panel code uses them, and they lie above the ID switches' range (≤ 0xC6), so no
  MIDI CC maps to them. The panel keeps their values at 0x2001FF00.
- A multi is the first 12 bytes of its sequence slot: "MLT1", Patch A, Patch B (u16 each), mode, split note,
  split velocity, FX part (0 in multis saved before FX existed). Loading anything else (a stock sequence,
  an empty slot) is refused: the master changes nothing and only resends the current fields, whose last
  value (Multi) clears the panel's load pending flag. Init Seq sets the default multi (A 0, B 1, Stack,
  C4, 64, FX A); Save Seq then writes it with the magic.
- Multi on/off (0xD9): the other fields only store their value while the multi is off. On runs the same
  activation as a multi load (both parts with stock apply). Off packs the edited part with its own FX
  (multi_pack), runs stock apply on it and sends it to both slaves (0x42F8D4 flags 3) and the panel. A
  multi load sends 0xD9 = 1 to the panel with the other fields; a patch apply that ends the multi sends
  0xD9 = 0. On keeps the Arp Status: the glue writes the edit buffer's byte 0x2C (ID 0x3A) into the edited
  part's record before stock apply, so a patch with the arp on doesn't start it (Load Multi still takes the
  patches' own). Off needs nothing: it reapplies the packed edit buffer, whose Arp Status is the current one.
- Part switch and patch changes without a cut: stock apply 0x440980 starts with 0x42C0BC (releases every
  voice), the mod reset 0x43BFFC and the FX reset 0x426B24, and its Arp Status setter (ID 0x3A) calls
  0x42C77C(1,1,1,0), which releases keyboard/MIDI voices; turning a latched arp off runs 0x4377CC, which
  calls 0x42C0BC. The other patch setters (direct path, flag 1) only update master state and send nothing.
  soft_apply runs setter(id, val, 1) for the bytes that differ, in offset order and with apply's
  0x20417C60/0x4531E8 mask. It skips the FX bytes, calls the arp engine 0x437E6C directly for Arp Status,
  and re-adds the mod slots (0x43BFFC, then 0x42DDC4 per slot) only when they differ. In emulation it leaves
  the edit buffer exactly as stock apply does outside the FX bytes. Loading a multi still uses stock apply.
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
  multi values instead, so the first build blocked Load Multi after one load, or from boot when the current
  patch had a Linked Sequence. Now mp_setter clears the flag when Multi (0xD9) comes from the master, the
  last value of every load answer, and the tool branches past the Linked Sequence test (`b 0x428D98`). The
  name message (0x4307C6) still sees the flag set, so the panel records the loaded multi's number. Its
  "loaded" popup also needs [0x2000A10B] = 1, and no code was found that sets it.
- LEDs: 0x4163E4(led, mode) sets one (mode 0 off, 1–3 on, 4–6 blink; state at 0x2000D5F0 + 16·led: +0
  mode, +1 lit, +8 blink time). The Play LED is 0x15; the stock refresh 0x41660C sets it from the
  sequencer state (0x2000A117). mp_led hooks 0x4163E4 and replaces the mode for LED 0x15 with Multi
  (1 or 0), so every stock write to it shows Multi; the glue also sets it whenever Multi changes (the
  encoder, Play, a value from the master).
- Master glue RAM 0x20454000. Hooks and repointed literals: `CarbonMaster.HOOKS` / `LITERALS` in the tool.
- Editors (MODALapp): the multi settings travel as NRPN 37:n = link ID 0xD0 + n (MSB 37 is outside the stock
  decoder's 32–36). Out: the panel glue calls 0x42542C([0x20006C18] channel, id, value, 1), what the answer to
  `64 01 03` uses for its values (flag 1: 0x415784(0xB, msg) per CC, gated by [0x2000A3A4]), with the NRPN
  encoder stub extended to 0xD0–0xD9 -> 37:0–9: from the encoder and Play, from values the master sends (setter
  flag 1) and after that answer (literal 0x430700 of its last call, 0x4211C8(msg, len), points at mp_dump).
  Values from MIDI in (setter flag 0) aren't echoed. Not the per-ID table 0x44568C: it only matters while
  [0x200074EA] is set, which is normally 0 (it is compared with counts elsewhere, not an editor flag), and its
  output 0x424F68 queues CCs with status (r0 − 0x50), B8 for the r0 = 8 it gets there; a first build that
  sent through it reached the app with nothing. The table is also 0xC8 bytes, followed by a 4-byte table and
  the 17-byte name table 0x445758. In: the NRPN decoder stub maps 37:0–9 to 0xD0–0xD9; the stock MIDI-in
  handler (0x428E0C) then runs setter(id, value, 0) and forwards `B0 id value` to the master
  (0x41F134(0xB, msg)). Its parameter popup (0x42012C(0, id, 1)) searches only the 265 stock records, so it
  shows nothing for them.
- Checked in emulation (unicorn, `uv run --with unicorn`): multi load, note routing in all four modes, edit
  masking per part, part switch, patch change, leaving the multi, boot, the slot 99 guard, the FX part
  (running FX type, FX edits, part switches, save with each part's own FX, panel values; Patch Gain and the
  master gain it sets, 2026-10-31); on the panel the
  encoder, value text, item draw, values from the master (no echo), stock records through the
  trampolines and Multi on/off (master: fields stored while off, on, off with the edited part and its own
  FX on both slaves, the 0xD9 reports, Arp Status kept by on and off; panel: Play press and release, Shift+Play press and release with
  0x20000208 = 1 and 2, button 20 + Play, Patch+Play, Record (with 0x20000208 = 1 and 2, and with Shift,
  Patch or button 20 held) and Shift+Play switching Part (2026-10-31), encoder, value text, value from the master, the
  Play LED through the stock refresh and stock LED writes). **Not yet tried on hardware.**
- Voice modes: each part keeps its patch's Voice Mode, within the 4 voices of its slave. The master's mode
  stays Poly (multi_voice_mode), because too much stock code reads it: release all, release by source,
  sustain and pressure then walk the voice table, which the glue keeps true in every mode. A Poly part
  takes the stock path as before
  (same bytes as the previous build). The others send from the glue with 0x42AC84, only to the part's slave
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
- Checked in emulation (2026-11-06), the real patched master with its link bytes captured: the same key
  sequences as stock's own modes at Glide Off, Legato and Auto give the same notes on the same number of
  voices on either part (294 runs, 0 differences; the previous build differs in 192). Random playing on all
  49 pairs of modes in the 4 multi modes (23,520 events) keeps the voice table equal to what the slaves were
  told, with no stuck notes (previous build: 192 of 196 fail, all but Poly/Poly). Voice Mode edit, Part
  switch, patch change, panic, sustain, MIDI out, MPE, leaving the multi, patch load; Poly/Poly byte for byte
  the previous build in all 4 multi modes. Those bytes fed to two Iron slaves, with Carbon and Cobalt patches:
  the voices compared render bit for bit what stock's mode renders on them, in Mono, Unison 2/4/8 and Stack
  2/4, with the expected voices on the part's slave and the other silent. On the slave, Glide Off restarts
  the envelope; Legato and Auto set its glide flag and don't restart it. Pitch itself wasn't measured (the
  partial boot leaves the table empty). **Not yet tried on hardware.**
- Lost note offs (slave, 2026-11-10): a note on for a voice that is still sounding puts its envelopes in state 1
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
  note to MIDI out, as before. Master-level settings other than the FX and Patch Gain (arp, Voice Width, …) follow the edit
  buffer, so they come from the part chosen by Part. The sequencer engine is still there without a menu; at boot it is initialised instead of loaded.
  Part edits live in RAM until saved with Save Patch.

## Boot screen (all three panels, `tools/boot_screen.py`)

One routine draws it: Argon 0x41C10C, Cobalt 0x41B928, Carbon 0x41ABB0. It is the same code in all three, apart from
addresses and the frame size. It is called repeatedly while booting. The display is a 128×64 **u8g2** instance at
0x2000CE20 (Carbon). Fonts are standard u8g2 fonts (23-byte header, RLE glyphs), and the helpers are the u8g2 ones
(Carbon: SetFont 0x411F10, GetStrWidth 0x411F38, DrawStr 0x411E84, DrawLine 0x412114, sprintf 0x43AE30).

- If the error flag (Carbon 0x2000A16C) is set, it draws the error screens instead ("Incorrect Firmware",
  "BOOT ERROR!" / "Please reboot...").
- Otherwise:
  - The name ("CARBON") is copied onto the stack at sp+0x24 with an inlined `ldm` + 7-byte store (6 bytes on Argon).
  - The suffix goes to sp+0x1c: "8M" if user-signature byte 4 is 2, "8X" if it is 4, else "8".
  - Name (large font) and suffix (second font) share a baseline at y = h_suffix/2 − h_small + 34 (31 on all three).
    They are centred together: x = 63 − (w_suffix/2 + w_name/2), with the suffix 2 px after the name.
  - The version line is `sprintf(buf, "v%d.%0d", maj, min)`, centred (64 − w/2) one small-font height lower.
    The version numbers are immediates (3.2 / 2.1 / 1.1). The buffer is 28 bytes, 24 on Cobalt.
  - A dash (x = c..c+10, y = 60) advances 1 px per call (counter at Carbon 0x2000759C, wraps at 128).
- **Patch points** (Carbon; Argon and Cobalt are listed in the tool):
  - Name: `add r1/r3, sp, #0x24` at 0x41AC06 / 0x41AC5A become `ldr r1/r3, [pc]` of the name literal 0x41AE34,
    which is repointed. The `ldm` copy still runs, so the new string must be word aligned with 8 bytes readable.
  - Suffix: `add r1/r3, sp, #0x1c` at 0x41AC14 / 0x41AC6E load the "8M" literal 0x41AE80 instead.
    The 8M branch's 3-byte copy from it is then dead.
  - Version format: literal 0x41AE54.
- **Settings > Version** is the parameter display routine's `sprintf(out, "CARBON8 %d.%0d", 1, 1)`, literal 0x41CCF8
  (Argon 0x41EE64, Cobalt 0x41E01C). On Argon its callers pass 20–30-byte buffers. The tool keeps the result to 13
  characters, the longest value the routine already writes.
- "Modal Electronics" / "CARBON8" (0x448C84) have no literal references in the panel.

## MODALapp connection (`tools/modalapp_patch_macos.py`)

MODALapp 3.0 (51), macOS arm64: a JUCE app built at -O0, stripped but with RTTI. Addresses are arm64 VMAs (file
offset = VMA − 0x100000000). The panel is the USB MIDI device (its descriptors: "Modal Electronics" / "CARBON8"
at 0x448C84).

**Handshake** (recorded on an Argon8M running Iron; the stock and patched apps send the same):
1. The app opens the port whose name matches a model record (CARBON8) and creates the device object
   (`MMK_Carbon_8_Device`, vtable 0x102B0DC18). It sends `F0 00 21 07 64 01 01 F7`.
2. Panel (0x42F978, broadcast `64 01 01`, answered only while [0x2000A174] is set):
   `F0 00 21 07 1D 01 02 <session 0x200050B4> <variant 0x20000208> F7`. The variant is user-signature byte 4,
   copied at boot (0x437EF8). The bootloader answers `01 7D` instead.
3. App state "Connecting" (0x100C44BDC): session 0 or 0x7F → it claims the unit with `… 1D 01 04 7D F7`
   (or 0x7E, chosen by 0x100003AA8); 0x7E means this instance; any other value means another app holds the unit
   ("Busy").
   The session byte stays set until power-off or a new `01 04`, so a script that claims it locks the app out.
4. App sends `F0 00 21 07 64 01 03 F7`. The panel (0x4304AE) dumps its state: the edit buffer as a patch dump
   (`1D 02`), the patch name (`1D 03`), `1D 04`, CCs/NRPNs, the sequence name (`1D 11`), transport, `1D 09 01 01`
   (version 1.1), `1D 2E` (54 bytes), `1D 19`, and forwards the request to the master. The master (0x441372)
   sends the current sequence as `1D 10` chunks, the last of which is 17 bytes.
5. State "Identifying": the device's identify method (vtable +0x70, Carbon 0x100BF4790, same code for every
   model) returns Application for a 17-byte message with byte 5 = 0x10, Bootloader for `01 7D`.

**Model records.** The static initializer 0x100C29D40 fills a map (global 0x102BFCFC8) with one record per model:
name (+0x08), short name (+0x10), display name (+0x18), lower-case name (+0x20), model byte (+0x28), flags,
variant letters (+0x40, `_` = plain) and a bitset (+0x48). ARGON8 and COBALT8 have "_MX", COBALT5 "S", CARBON8 "_". The consumers walk the letters to make one entry
per model and variant (0x100E12050 also builds the online manual URL from it). A Carbon reply with variant 2
(8M) completes every step above, but the app never lists the unit. With CARBON8's letters repointed to "_MX"
(`adrp`/`add` at 0x100C2A394, the string at 0x101AF96C6) it is listed. The Carbon device's 0x100BF68E0 sees every
message and, on `01 02` or `01 7D`, sets the device tree's Suffix from the variant byte: 2 "M", 4 "X", else "".

**Display name.** The record's strings are set at 0x100C2A340–0x100C2A35C: +0x08 and +0x18 both point at
"CARBON8" (0x101AF25D1), +0x10 at "CA8", +0x20 at "carbon8". With +0x10 and +0x18 pointed at marker strings,
the app showed the +0x18 one wherever it names the connected synth (checked on hardware, 2026-10-30), so
+0x18 is the display name. 0x100AC023C returns +0x10 or +0x18 for a model byte, depending on a flag; the
manuals menu (0x100E12050) builds its URLs from +0x20. The tool leaves +0x08, +0x10 and +0x20 as they were.
It puts the new name, followed by a copy of "CA8", in the zero padding at the end of __TEXT
(0x102A6A9B0–0x102A6C000), and rewrites the six instructions from 0x100C2A348:
`str x9 (+0x08)`, `adrp/add x10, name`, `str x10 (+0x18)`, `add x10, #len+1`, `str x10 (+0x10)`.

**Telling Iron from Carbon** (`iron-name`, 2026-11-05). Checked against the running app with a stand-in synth, **not
with a synth**. The display name above is a record's, so it names every Carbon-based firmware alike; this names the
one connected.
- *What's shown.* Each device has a ValueTree (0x100C2B700, `device` + 0x18), made when its port appears, with Name
  (the record's display name) and Suffix. The tab's title, `Modal_Tab_Button` 0x100DF9D58, is Name + Suffix, split at
  the first non-letter into two strings (+0x2E8, +0x2E0). So an 8M says CARBON8M, not CARBON8 as the README had it. Its
  listener (0x100DFAF68) only rebuilds the title for Suffix (+0x318), so writing Name alone changes nothing on screen.
  The Device Selection Box (0x100DE38DC) reads Name when it's built. The record lookups don't use the tree's Name: device
  creation (0x100AB61D0) matches the port name, record +0x08, and the plugin's restore (0x100E993F8) record +0x10.
- *The signal.* The layout bit, +0x27 bit 4, of a `1D 02`. `ap_state_record` sets it unconditionally in the connect
  dump, a patch load has it, and none of the 300 Carbon records in the corpus do (their +0x27 is 0-7). So no firmware
  change: `argon_dump` calls `show_iron`. Order on connecting, all on the message thread: tab built with CARBON8, then
  `01 02` sets Suffix, then the dump. The editor exists before any of it.
- *The change.* `show_iron` sets Name to `IRON8`, then Suffix to " " and back to the letter it held: Suffix has to change
  for the title to be rebuilt, and a dump doesn't change it. So the 8M / 8X letter stays the app's own, from the variant,
  and a custom name gets it too. The letter is read as "M", "X" or neither, as those are all 0x100BF68E0 sets, and
  `tree_get`'s reference doesn't outlive the first write. It's skipped when Name is right already. Nothing puts the old name back: dumps
  without the bit prove nothing (a stored record might lack it), and none is needed, as a port that goes and comes back
  gets a new tree and tab.
- *`--device-name` / `--set`* give the name to the glue (at the block's +0x10); only with `iron-name` off do they patch
  the record.

Checked: a script with virtual CoreMIDI ports called CARBON8 speaks the handshake, the patched app connects to it
under lldb (a copy with its own bundle identifier and `get-task-allow`), and a breakpoint at 0x100DF9E9C reads the
title strings. Iron dump on variants 0, 2, 4: `IRON8`, `IRON8M`, `IRON8X`. The same build and script without the bit:
`CARBON8`, `CARBON8M`. One session, port removed and back, Iron to stock and stock to Iron: the title follows, letter
included. Also `--device-name "NOVA 8"` (`NOVA 8M`), `--set iron/` (`IRON8X`), `--no-iron-name --device-name NOVA8`
(`NOVA8M`), and every `--no-*` planned. **Not checked:** the pixels (no screen capture
here), the Device Selection Box's list, the real connect dump reaching the app (the script sends a Carbon record with
the bit set), and anything with a synth. The script's patch name needs bank and slot at bytes 6 and 7, or the app
crashes on its index. Breakpoints on `getProperty` slow the dump's decoding by tens of seconds.

**Iron's colours** (`iron-colour`, 2026-11-05). Checked against the running app with a stand-in synth, **not with a
synth**.
- *Where the colours are.* One holder (getter 0x100251564, global at 0x102BFCFB0) has every LookAndFeel: Argon +0x5D0,
  Cobalt +0x7C0, Carbon +0x9C8 and +0xBB8 (`CarbonLookAndFeel`, constructor 0x1002656B8, argument 0 and 1), Element
  +0xDA8. The Carbon sections take one of the two at construction, so all Carbon-based synths share them. The colours
  are a juce::Array at LookAndFeel +0xE8 of {ID, ARGB}, sorted by ID (`setColour` 0x10169B110). The panels are
  0xFF888888 (Argon's 0xFF5D7080).
- *The change.* `swap_colours` rewrites the array's values through a table of grey and rust pairs, one way or back.
  `sendLookAndFeelChange` (0x101657A70) on the top level (0x1016453EC) repaints. The dark panels (0xFF272727) stay: the
  mod slots' menus keep the fill they were given at construction, so a warm dark tone left bands of grey in them.
- *When.* Modal_Tab_Bar has the tab on show at +0x1D0, and each tab its device's tree at +0x470. 0x100E010B4 is called
  after any change of tab, added or removed tabs included, so `iron_tab_show` wraps it. `show_iron` asks too, for the
  connect dump. Both read the tab on show's Name, so a dump from a unit in another tab changes nothing.
- *Contrast.* The labels share the panels' dark tone. Labels on the panel: stock 2.27:1 dark and 3.06:1 light; the
  first try (0x8E4B2C, 0x55291A) was 1.86:1 dark, so the panel went lighter and the dark tone darker (0x9A5230,
  0x381A0F): 2.74:1 and 4.99:1.

Checked: rendered in the app (`cacheDisplayInRect:` from an lldb expression; pixels, not breakpoints). Iron dump on
variants 0, 2, 4: panels 0x9A5230. No bit, variants 0, 2: 0x888888. `--no-iron-colour` with the bit: 0x888888. One session,
Iron, stock, Iron, nothing: rust, grey, rust, empty window. Two units, `IRON8M` and `CARBON8X`: the colour followed three
changes of tab (made as the bar's 0x100E05AD8 does: set +0x1D0, call 0x100E010B4). All six lower pages, opened with
real click events, are rust. **Left grey:** one line in the filter graph (0xFF505050, set at construction). **Not
checked:** menus that pop up, tooltips, the small-screen layout and anything with a synth.

**Carbon editor: Core names, Contour labels, waveform** (`cobalt-cores`, checked on hardware 2026-10-30):
- A header holds `static const char *[]` lists: 56 Core names, then 56 Contour knob names, then the XCore modes,
  LFO shapes and so on (first copy at 0x102A7B200). Each of the 258 compile units that include it builds its
  own `juce::StringArray` from them at startup: `mov w8, #0x1c0 ; mov x2, x8 ; adrp/add x1, table ;
  bl memcpy`, then `bl 0x101177420` (StringArray(this, &{ptr, count}), count 0x38).
- Oscillator section: constructor 0x1009C4E8C (vtable 0x102AF9B68). The Core sliders (+0x1E8 / +0x1F0) get the
  range 0..size−1 of the section's Core list (0x102BDC3F0) and its names as items. The Contour labels
  ("Sync Amount 1") come from the Contour list (0x102BDC408) by Core value (0x1009C8394). CC 0x3E / 0x3F
  (Osc1 / Osc2 Core) from the synth go through 0x1009C95F4, which sets the slider (clamped to the range), the
  waveform (0x1009C8598) and the label.
- The parameter tree itself allows 0–127 for Osc1Core / Osc2Core (0x100AA5BE0). The Carbon device's
  value-to-text (0x100BFCBAC) reads its own copy of the Core list.
- Waveform graph (widget +0x1C8 of the section's +0x188 / +0x190 sliders; class built at 0x100DCF3D8): Core at
  +0x5380, mode at +0x537C, parameters at +0x5368 (the Carbon editor only sets the first, Contour), samples at
  +0x12C. Every graph builds all three renderers (+0x5130, +0x5148, +0x5270). Mode 2 (Carbon,
  0x100DD02AC → 0x100DCC2D8) indexes a 56-entry table (0x101B7D630) by Core. Mode 1 (0x100DD021C →
  0x100DC0580, renderer +0x5148) switches over Cobalt's algorithm numbers: 0–39 in the panel's order, plus
  more (0x28–0x36), probably for Cobalt5S.
- The tool hooks every list's `bl 0x101177420` with a stub that copies the 56 pointers and appends the 40 Cobalt
  names or Param A names. It puts a stub in front of 0x100DD02AC that renders Cores ≥ 56 by setting
  +0x5380 to Core − 56, calling 0x100DD021C and restoring it.

**Carbon editor: filter Types** (`cobalt-filters`, checked on hardware 2026-10-30):
- Each of the same 258 compile units builds three filter Type lists at startup with variadic StringArray
  constructors (x1 = StringRef of the first name, x2–x7 and the stack for the rest): Argon's (`bl 0x10000B334`),
  Cobalt's (`bl 0x10000B3AC`: Reso LP, Balanced LP, Balanced HP, Balanced Phase, then the SVF/ladder types) and
  Carbon's (`bl 0x10000B604`, 34 names: SVF LP/BP/HP … Lad Adj Phaser, in the firmware's Type order).
- Carbon filter section: constructor 0x10098000C (vtable 0x102AF56B8). Its controls live in a "GraphTree"
  ValueTree (FilterType, Cutoff, Resonance, Warp, FilterCutoffScaling; message IDs 0x2A, 0x22, 0x23, 0x21,
  0xC5). 0x100981150 fills the Type slider (+0x1C0 of the +0x38 control) from the section's list (0x102BD9A20)
  and sets its range to 0..size−1.
- Filter graph: 0x100DBA5E0 (vtable 0x102B21428), mode at +0x15C (the Carbon section creates it with 1). The
  update (0x100DBCBA0) reads the first four GraphTree values and calls the mode-0 renderer 0x100DBC93C (Cobalt:
  0–1 Reso/Balanced LP, 2 Balanced HP, 3 Balanced Phase, 4–5 SVF, 6–30 ladders) or the mode-1 renderer
  0x100DBCA80 (Carbon: 0–1 SVF, 2–7 dual, 8–32 ladders, 33 Lad Adj Phaser, which shares Balanced Phase's
  drawing 0x100DBAFBC). Both take (graph, type, cutoff, reso, fourth).
- The tool replaces each `bl 0x10000B604` with a stub that builds the list from the same 34 names (read from the
  call's arguments) plus Cobalt's four. It also puts a stub in front of 0x100DBCA80 that tail-calls 0x100DBC93C
  with Type − 34 for Types ≥ 34.

**Carbon editor: Param B** (`param-b`, checked on hardware 2026-10-30):
- The app talks to the Carbon editor's sections in firmware parameter IDs. A section sends an ID ≥ 0x80 by
  turning `B0 id value` into CC 99/98/38/6 with a copy of the firmware's ID → NRPN switch (one copy per compile
  unit: 0x100BFAE70 for patch dumps, 0x1009C8608 in the oscillator section, …; jump tables of 0x47 entries).
  A patch dump (`1D 02`) is decoded by 0x100BFAA00 through the offset → ID table 0x101B71E40 (+0x66 was 0,
  +0x67 0xB7) and that switch, and the resulting CCs go to the device's listeners (0x100ACE740).
- Each editor has its own MIDI router (Carbon's in 0x100A01xxx; 0x1001F1EA0 is another editor's). It sends
  each ordinary CC to its sections by a per-CC bit mask, but CC 99/98/6/38 go only to one section (the call at
  0x100A02010) and to a JUCE NRPN detector (editor + 0x430). Completed NRPNs it knows (36:0 Drift, 36:9 Free
  Run, …) go to their section as `B0 id value`. That detector completes on CC 6, and the firmware sends CC 6
  (0) after CC 38 (value), so it would report 0 for these 36:x values; it isn't used for Param B.
- The oscillator section (0x1009C4E8C, allocated with 0x298 bytes at 0x1009FA114, editor + 0x280) is
  allocated with 0x2B0: +0x298 / +0x2A0 are the Param B knobs (the Contour knob's class: `make_unique`
  0x1000A0CE4, setValue at vtable +0x90, title Label at +0x1D0), +0x2A8 / +0x2A9 the last CC 99 / 98.
  Stubs: the end of the constructor makes the knobs; the destructor deletes them; the slider listener
  (0x1009C7884) sends them through the section's switch (patched for 0xB4/0xB7) and 0x1009FFAC4; the router's
  call at 0x100A02010 also hands CC 99/98/6/38 to the oscillator section, whose MIDI handler (0x1009C95F4) then
  tracks 99/98 and sets the knob on CC 38 of 36:13 / 36:14; the Contour label update (0x1009C8394) titles the
  knob. Both directions put the value in the graph's second parameter, 0x100801EC4(value, graph, 0, slot 1),
  which the Cobalt renderer reads as Param B.
- Layout (resized 0x1009C6C98): components are placed on a grid with 0x1000A1DF8(row, column, width, height,
  grid, component). The desktop grid is 40 columns × 72 rows; the small-screen grid (screen side ≤ 500
  points, flag +0xFBD of the settings object) is 30 × 36. On the desktop the Core menus and waveforms move 4
  columns inwards and the knobs take columns 0–8 and 32–40, rows 14–32. On small screens the waveforms narrow
  to 7 columns and the knobs (4 × 6) go beside them.

**Carbon editor: Multi panel** (`multi`, checked offline only, 2026-10-30):
- The editor (CarbonSection, constructor 0x1009F5C70, vtable 0x102AFB7F0) has a desktop grid of 60 × 48. Row 40,
  48 × 20, is shared by the Preset Manager (+0x300, 0x1009D4278), FX (+0x2C0), Sequencer (+0x2F8), Live (+0x2E8)
  and Settings (+0x308) panels, picked by the header buttons +0x378–+0x3A0 (Preset Manager, Modulation, FX,
  Sequencer, Keyboard, Settings). The small-screen layout uses 20 tabs instead (+0x3F0; 14 Seq, 15 Tracks).
- The Sequencer panel is a SequencerSubTab (vtable 0x102A9D7F8: 0/1 destructors, 31 paint, 40 resized),
  made by 0x100726454 (`operator new(0x178)`, the only allocation site, shared by five editors) with model 0x1D:
  a control panel (+0x158), a selection bar (+0x160) and the step/lane views (+0x130).
- juce::Component is 0xF8 bytes (vtable 0x102B5CB10, 51 slots after MouseListener's 11: 11 setName, 12
  setVisible, 31 paint, 40 resized). Helpers: addAndMakeVisible 0x10165495C, addChildComponent 0x101654798,
  setBounds(Rectangle) 0x10163B65C, getLocalBounds 0x1016451A0, findColour 0x101647248, fillAll 0x10127DC74.
- The Linked Seq menu (+0x330) is the menu class the Core menus use: a 0x2B0-byte slider (constructor
  0x10067C46C; title Label at +0x1C0, value Label +0x1C8, items +0x278). Items 0x10067D544(menu, index,
  String&), set value and text 0x10067D290(d0 value, menu, notification), range 0x1016DF9F8. It is an
  ArgonTextSlider (vtable 0x102AC8690) and paints with its LookAndFeel's colours 0x21070010–16. The header
  sets two extras on Linked Seq: 0x10067D690(menu, 1), a compact style that hides the title and makes the
  whole control the box, and 0x10067D620(menu, colour), the box's fill (the editor's 0x21070003; in a panel
  it drew black boxes). The oscillator section's Core menus use neither; the Multi page follows them. The editor's
  slider listener sends Linked Seq as `B0 B6 value` (NRPN 36:3). Sending: 0x1009FFAC4(editor, nrpn[12], 1).
- Preset Manager (vtable 0x102AFABB8): Patch / Seq / FX list buttons +0x1E8 / +0x1F0 / +0x1F8, kind at +0x498
  (0/1/2), Seq Bank +0x218 and FX Bank +0x220 buttons. Its right-click menu 0x1009D8174(this, event, kind, bank)
  offers Export / Import (Exp / Imp Banks on a bank button), and Rename except for sequences.
- Sequence data: the master answers `64 01 03` with the RAM sequence (`1D 10` chunks after 0x441108) and
  receives `1D 10 02 <n>` into RAM (0x441794); neither touches the multi in slot n's first 12 bytes.
- The binary uses LC_DYLD_INFO_ONLY (not chained fixups), has 112 bytes free after its load commands, and
  0x1B58 zero-filled bytes at the end of __DATA (after __common at 0x102BFE4A8). The tool inserts a 0x4000-byte
  r-x segment `__MULTI` before __LINKEDIT (VM 0x102C00000, LINKEDIT moves up by 0x4000 in memory and in the
  file, with every linkedit offset) and puts the glue's globals at 0x102BFF000. codesign re-signs it.

**Patch files and their model** (`cobalt-import`, checked offline only, 2026-10-31):
- A patch file is one patch dump, 137 bytes: `F0 00 21 07 <model> 02 <bank> <slot> <128-byte record> F7`. Byte 4 is
  the model (0x18 Argon8, 0x19 Cobalt8, 0x1D Carbon8), so it names the synth a file was made for. Bank/slot are
  where it was stored (n / 100, n % 100). No name inside: the app takes it from the file name.
- Carbon import: CarbonPresetSection::selectFilesForImport's FileChooser callback (std::function vtable
  0x102AFB1A0, call operator 0x1009F02DC → 0x1009F0B48) collects the `*.syx` files into section + 0x5B8, then
  0x1009DACFC asks for confirmation. Per file, 0x1009E1388 checks the size (0x89), reads the whole file into
  `x29 − 0xA1` (`blr` [vtable +0x20] at 0x1009E156C), and requires F0 (0x1009E1574) and F7, the Modal ID
  (0x10001C164), model 0x1D (0x1009E15B4, "' is not a CARBON SysEx message.") and type 02 ("' is not a CARBON
  patch."). The name must be valid (0x10016C2B0); then bytes 1–135 are queued to be sent (0x10015ED40,
  section + 0x518). The same function has the sequence and FX variants. It's the Carbon editor's only 137-byte
  read (`mov w2, #0x89`; the others belong to the other models' sections). The shared code at 0x100169278 with
  "' contains <model> … and cannot be imported as an Element patch." (model names 0x10016B5E0) is the
  Element-family path; Carbon doesn't use it.
- Cobalt 2.1 slave Mix (0x439D40): m = Mix · (1/127), Mix ≥ 126 → 1.0; the voice is `o1 + m·(o2 − o1)`.
- Carbon 1.1 slave Level (0x41F3FC): Level · (1/127) (0x41F214) plus mod, × 255, linear interpolation in the
  256-float curve 0x452298 (≈ cubic: index 128 ≈ 0.12); values ≥ 1.0 give 0.99006 (0x41F20C).
- Conversion: hook 0x1009E1574 → stub → glue `patch_import` (tools/glue/app_import.c) in the `__IRON` segment.
  Model → 0x1D; Alg +0x31/+0x32 → Core 56 + Alg (Alg clamped to 39); Param B +0x09/+0x0A →
  +0x66/+0x67; Mix → Level1/Level2 = the Levels whose gains are closest to min(1, 2(1 − m)) and min(1, 2m) of
  full (so Mix 63/64 → 127/127, Mix 0 → 127/0, Mix 108 → 84/127); XMod +0x08 = XCore +0x65 = 0. The rest below.
- How the mappings were found: value names from each panel's value-to-text routine (Cobalt 0x41C888, Carbon
  0x41BB4C, `(record index, value, out)`), mod destination names from 0x41C180 / 0x41B420 and source names
  from 0x41BFF4 / 0x41B294 (`(value, out)`), all run in unicorn with `.data` copied as the reset handler does.
  LFO waveforms and rates from the slaves' LFO code, also run in unicorn.
- **Filter** (Cobalt record 15, Carbon 16): Cobalt 0–3 Reso LP, Balanced LP/HP/Phase → Iron 34–37; 4–5
  SVF LP/BP/HP, SVF LP/Notch/HP → 0–1; 6–30 the 25 L modes → 8–32 (same names, same order). Morph and Warp are
  ID 0x21 at +0x17 on both. **Cutoff Scaling**: Cobalt 0 Legacy, 1 Relative, 2 Bipolar; Carbon 0 Relative,
  1 Bipolar → Legacy refitted (see "Legacy Cutoff Scaling in imported patches"), 0, 1 (see also "Cobalt filters on
  Carbon": Carbon s behaves like Cobalt s + 1).
- **LFO patch bytes** (offset → ID tables, Cobalt master 0x453FEC, Carbon 0x452EE8; they differ only at +0x64
  /+0x65): Rate +0x1A / +0x23 / +0x60, Depth +0x1B / +0x24 / +0x0B, Shape +0x1D / +0x26 / +0x61 (IDs 0x27,
  0x32, 0x15), Sync bits 0/1/2 of +0x27 (both). Cobalt Mode: LFO1 +0x2A (ID 0x38), LFO2 +0x2B (0x39), LFO3
  +0x28 (0x36), each 0–41 Retrig, 42–83 Free, 84 Sngl. Carbon: +0x28 (ID 0x36) packs the three Modes at bits
  0/2/4 (0 Retrig, 1 Free, 2 Sngl; the panel's text routine takes the whole byte), and the same IDs 0x38/0x39
  at +0x2A/+0x2B are LFO1/2 **Transform**, with LFO3 Transform at +0x64 (ID 0x0C). Transform shows value − 63;
  the slave keeps value / 127 (setter 0x42A20E, LFO state +0xCC).
- **LFO rate**: both slaves' rate setters (Cobalt 0x4116BC, Carbon 0x41A5BC, `(value, lfo)`) store the same
  Hz for every value (0.0001 Hz at 0 … 18 Hz at 127) at voice entry +0. Both start voices at 1 Hz with
  increment 1/48000 and advance 128 × increment per 128-sample block (Cobalt 128 samples per block, Carbon
  64 values of 2 × increment at stride 2). With Sync on, both panels name the same 20 divisions over the same
  value ranges (4 Bar at 0 … 1/64 at 114). So Rate and Sync are copied unchanged.
- **LFO shape**: Cobalt's slave (0x41153C) turns Shape into one of 7 waveforms, 18 values each (0–17 … 90–107,
  108), stored at LFO state +0x81 (0x2040D044 + 0x90·lfo); generator 0x412E8C switches to `fn(out, state, _)`:
  0 sine 0x4118D4, 1 triangle 0x411AB8, 2 square 0x41249C, 3 ramp up 0x4120C0, 4 ramp down 0x4122A4, 5 S&H
  with a short exponential slew 0x411C10, 6 S&H gliding linearly to each new value 0x411E48 (random seed at
  state +0x7C, LCG multiplier 0xB5F99). Carbon's (0x41A768) takes Shape / 9 (clamped 14) → state +0xD5
  (0x2042EA84 + 0xE4·lfo), so the 9 values of a Shape sound the same; generator 0x41DBE0 switches over 15
  `fn(out, state, _, voices)` (Sine-Saw 0x41B35C … S+H Slewed 0x41D17C; seed at +0xD0). Rendered at Transform
  63, Sine-Saw/Sine PW are a sine, the three Tri shapes a triangle, the Ramp> and Ramp< shapes plain ramps, Sqr
  Leaky a square (Sqr PWM the same square inverted), S+H Ramped plain steps and S+H Slewed a linear glide. Best
  fits (64 points per cycle): sine → Sine-Saw within 0.03, triangle → Tri Vari within 0.023, square → Sqr
  Leaky, ramps → Ramp> / Ramp< Shaped within 0.01 except 1–2 samples at the jump (half a sample later on
  Carbon). The S&H pair is matched by kind (their random sequences differ): Cobalt 5 → S+H Ramped, Cobalt 6 →
  S+H Slewed. The converter writes the middle of each Carbon range (4, 22, 58, 67, 94, 121, 126).
- **Mod matrix**: sources are the same on both (0 LFO1, 1 LFO2, 2 LFO3, 3 MEG, 4 Note, 5 Velo, 6 Expr, 7 AftT,
  8–11 JS X+/X−/Y+/Y−). Destinations: 0–1 Osc1/2 A = Contour, 5–15 Osc1/2 Pitch and LFO1–3 Rate/Shape/Depth are
  the same; Carbon inserts LFO1–3 Transform at 16–18, so Cobalt 16–54 (Filter Cutoff, Reso, Morph, FEG/AEG/MEG
  ADSR + Amount, Voice Glide, Global Pitch, FX Amount, FX1–3 A–F) are Carbon 19–57. Cobalt 2 Osc Mix, 3/4 Osc1/2
  B have no Carbon equivalent (Carbon 2–4 are XMod, Osc1/2 Level). Depth is 63 = 0 on both. The converter:
  Mix → Osc2 Level, plus (same source, Osc1 Level, 126 − depth) in the first free slot; Param B slots → Iron's 61 / 62
  (`param-b-mod`; cleared to (7F, 7F, 3F) without it).
- Not converted: LFO Shape modulation steps through 7 waveforms on Cobalt and 15 on Carbon, so a mod slot on a
  Shape destination sweeps different shapes. The S&H waveforms are matched by kind only. Mix modulation needs
  a free slot to keep both directions. Allowed source/destination pairs (Argon has a table) weren't compared.

### Carbon editor: Iron's Argon features (`dump-layout`, `argon-cores`, `oscmod`, `argon-filters`, checked offline only, 2026-11-04)

Iron's 2026-11-04 additions: types 96–135 (bit 7 in +0x65 bits 4/5), XCore 6–11, filter Types 38–45,
Distortion at +0x02, Free Run in bit 6 of +0x65. The glue is `tools/glue/app_argon.c`, linked into the
added segment (now `__IRON`, 0x8000 bytes, shared with the multi's glue: the Mach-O header has room for
one more segment only), after a 16-byte head (the features' flags) and two trampolines (the stock first
instruction of the decoder and of the waveform update, then a branch back). Its globals (the knob's
Slider::Listener vtable, the live filter sections, the NRPN state) are at 0x102BFF400 in the zero-filled
end of `__DATA`. With any of these features the name lists' data (tables and strings) moves into the
segment too: the editor block in `__TEXT`'s padding had 0x260 bytes left. The list stub's stack copy grew
from 128 to 160 pointers (136 types).

- **dump-layout**: `argon_dump` replaces the decoder 0x100BFAA00. It decodes a copy with +0x02 = Free Run
  (0/1, from bit 6) and +0x65 = XCore (bits 0–3), then sends 36:17 (Distortion = +0x02) and, per
  oscillator with its bit set, 36:15 / 36:16 (CC 6 = 1, CC 38 = the type's 7 bits) to the same listeners,
  as CC 99/98/6/38 built with controllerEvent. The router hands them to `argon_midi`.
- **argon-cores**: Core and Contour lists +40 (Iron's names; Contour "Wave"), Param B titles ("WavMod" on
  the banks and Square Noise, "Param B" on PWM, Clocked and Sine Noise), parameter list max 135 (`mov w7`
  at 0x100AA5C74 / 0x100AA6174). The Param B listener stub asks `argon_osc_listener` before the stock
  listener: a Core menu at 128–135 sends 36:15 / 36:16 (CC 6 = 1) through the section's sender (+0x168)
  and updates titles and waveform itself. `argon_midi` sets the menu to 128 + CC 38 on 36:15 / 36:16.
  `argon_osc_graph` replaces 0x1009C8598: banks → set_graph(widget, bank, 0) and WavMod = Param B · 33 >> 7
  (0x100DCFC60); 132–135 → modes 3–6. The Param B stubs' graph path calls `argon_wavmod`, which sets the
  WavMod when the graph is in mode 0 and the WavMod menu to Param B · 33 >> 7.
  WavMod menus: the oscillator section is allocated with 0x2B8 bytes (the Param B allocation stub zeroes
  +0x2B0, `struct oext`). The Param B constructor stub calls `argon_osc_attach` (two ArgonTextSliders,
  `menu_ctor` 0x10067C46C, title Label +0x1C0, 33 items with 0x10067D544, range 0–32, hidden children with
  their own Slider::Listener), the destructor stub `argon_osc_detach`, and the layout stubs
  `argon_osc_cells` before the grid layout: desktop (17, 0 / 32, 8, 12), centred on the knobs' (14, 0 / 32,
  8, 18) at the Core menus' height; small screens the knobs' own cells. `argon_osc_graph` (every Core
  change) shows the menu on the banks and Square Noise and the knob elsewhere (Component::setVisible,
  vtable slot 12 of the knob's Slider at +0x18 and of the menu). A menu change sets the knob (no
  notification), sends 36:13 / 36:14 with the lowest Param B that picks the WavMod, ⌈w · 128 / 33⌉, and
  updates the graph.
- **oscmod**: the XCore lists (header entry 112, `mov w8, #0x30`, 258 builds) get the 6 OscMod names.
- **argon-filters**: filter lists +8 (Iron's names). The filter section is allocated with 0x220 bytes
  (0x1009FA284) and keeps a `struct fext` at +0x210. After its constructor (the call at 0x1009FA2D0, x1 =
  the editor) `argon_filter_make` adds the Distortion knob (ArgonRotarySlider, the Contour knob's class:
  `make_knob` 0x1000A0CE4, Slider at +0x18, title Label at +0x1D0, setValue at vtable +0x90) with its own
  Slider::Listener, and an ArgonFilterGraph (0x250 bytes, constructor 0x100661038(this, sender = 0)) as a
  hidden child of the Carbon plotter (+0x1A0), with the section's Cutoff / Reso / Warp sliders attached
  (its rebuild 0x1006614BC returns at once without Cutoff and Reso sliders: the first build drew nothing)
  and setInterceptsMouseClicks(false, false) (0x101646F38; flags at +0xF0, bit 3 ignores clicks, bit 4
  allows the children's). Its paint (0x1006615E0) takes its colours from the LookAndFeel
  (0x101657DE0(laf, id)): 0x21070010 background, 0x21070009 outline, 0x21070013 the curve (stroke 1.5)
  and its fill. The Carbon editor's LookAndFeel doesn't set 0x21070013, so JUCE's fallback, black, was
  drawn; the Carbon graph's paint (0x100DB2620) strokes its curve in 0x21070036 (Component::findColour).
  The lookup at 0x100661654 goes through `argon_graph_colour` (graph at [x29 − 0x70]), which asks for
  0x21070036 for the glue's graphs and leaves the Argon editor's alone. The Carbon renderer stub calls `argon_filter_render` first:
  for Types 38–45 it writes Cutoff / Reso / Warp to +0x210 / +0x214 / +0x218, setType(Type − 38),
  rebuilds (0x1006614BC), shows and repaints it; for others it hides it. The destructor's body call
  (0x1009813BC, the only one: every destructor path goes through 0x1009813A4) deletes both first; the
  graph's own destructor doesn't remove its slider listeners, so the glue does (0x1016EB058(slider, graph
  + 0xF8)).
  Layout: the two grid layout calls (0x1009817A8 small, 0x100981BB4 desktop; `this` at [x29 − 0x40])
  go through stubs that add the knob's cell, lay out, and set the graph's bounds to the plotter's; the
  Type / Cutoff Scaling grid_add calls get new cells.
- **cobalt-import**: with dump-layout, Free Run (Cobalt +0x02) → +0x65 bit 6 and +0x02 = 0, and Cutoff Scaling →
  +0x27 bit 3 with the layout bit (`import_tab.flags`).

Filter section grid (resized 0x100981524; cells row, column, width, height). Small screens, 36 rows × 16
columns: title (0, 0, 14, 4), plotter (5, 2, 12, 6), Type (12, 4, 8, 4) → (12, 1, 8, 4), Cutoff (17, 1, 7, 9),
Scaling (18, 9.5, 4, 4) → (12, 10.5, 4, 4), Reso (26, 1, 7, 9), Warp (26, 8, 7, 9), Distortion (17, 8, 7, 9).
Desktop, 72 × 40: title (0, 0, 10, 6), plotter (3, 5, 30, 16), Type (22, 9, 22, 12) → (22, 2, 22, 12), Cutoff
(33, 0, 20, 18), Scaling (36, 24, 12, 12) → (22, 26, 12, 12), Reso (54, 0, 20, 18), Warp (54, 20, 20, 18),
Distortion (33, 20, 20, 18).

The waveform graph's modes, from its update (0x100DCFB80: 0, 4, 7 → 0x100DD0058, 1 Cobalt, 2 Carbon) and
draw (0x100DCFA24: one function per mode 0–8): mode 3's draw reads the first parameter and has no random
calls (PWM); 4–6 call rand (the noises). The Argon editor maps its slider to (bank, mode) in 0x1006ED678:
below 36 (24 on one variant) bank = value, mode 0; above, mode = clamp(value − 36 + 2, 2, 6).

ArgonFilterGraph's drag handler (0x100661910) checks its Cutoff / Reso slider pointers (+0x1E8 / +0x1F0).
With sliders attached it sets them with dontSendNotification (no MIDI) in every mouse mode, and in mode 0
(the default) also sends CC 34 through +0x238 (null here), hence no mouse clicks on it.

Checked offline (2026-11-04): every patch site is stock (`check`), every combination of `--no-*` plans and
applies, the copy builds and signs. In unicorn (the patched binary mapped, the app functions the new code
calls stubbed; script kept outside the repo): the dump decode (copy and NRPNs), the waveform modes and
WavMod, the Core listener and NRPN in, the name lists from real list sites (136 / 136 / 12 / 46 names), the
Param B titles, the knob (create, send 36:17, receive, delete), the Argon graph (fields, type, show / hide),
the layout cells, the router and the renderer stubs, and the Cobalt import against the tool's Python version
(300 random patches). Not checked: launching the copy, how the knob, the moved menus and the Argon graph
look, and anything with the synth.

Still open: the Warp knob titled "Morph" on Types 34–45; WavMod value names on the Param B knob; greying out
Distortion on Types 0–37.

### Carbon editor: Spread and Osc2 Tune Mode (`spread`, `tune-mode`, checked offline only, 2026-11-05)

**What reaches the app.** There are two kinds of `1D 02`:
- *Patch load:* the master sends its edit buffer, packed by 0x42F878 (a byte copy, `& 0x7F`), and the panel forwards it
  to USB raw (0x430EBC, 0x425254 with flag 1) while an editor is connected. It has the layout bit, Spread at +0x63, Tune
  Mode in bit 5 of +0x27 and the types' bit 7 in +0x65.
- *Connecting:* the panel answers `64 01 03` (0x4304AE) with 0x426370(0, 0, 0, 1). A null record makes it copy **the
  panel's own patch**, `& 0x7F`, to its stack. That copy has Cutoff Scaling at +0x63, the Syncs alone at +0x27, the
  types' bit 7 at +0x31 / +0x32 (so masked away), and neither Spread nor Tune Mode, which are RAM bytes (SPREAD_RAM,
  TUNE_MODE_RAM). Until 2026-11-05 it went out like that, so on connecting Spread showed 0, Tune Mode Semitones, and a
  type above 127 its low 7 bits.

**The fix is on the panel** (`ap_state_record`, `iron.py`): the master has no request that sends the edit buffer without
side effects (of its `1D` commands, those read all apply or re-init a patch; not all of the ~60 were read). A stub
replaces the end of the null branch (`add r4,sp,#4 ; b 0x426382` at 0x426452) and fixes the stack copy in place, so
no second buffer is needed: +0x27 gets the Syncs, Cutoff Scaling, the layout bit and Tune Mode, +0x63 Spread, and +0x65
the types' bit 7 beside XCore and Free Run. The panel's own copy isn't touched. Only the state request passes a null
record (the other caller, 0x428DD4, forwards a received record). `argon_dump` needed no change, and still sends 0 for
Spread and Tune Mode on a record without the layout bit, which is what an older Iron answers. The stock app reads a
connect dump as wrongly as it already read a patch load's.

**Osc1's Param B.** The panel's offset → ID table never got ID 0xB4 at +0x66, though the slaves' and the master's did, so a
patch load left the panel's Param B 1 at its last value, on its display and in this answer. It has it now.

**Checked** (unicorn, `test_state_record.py`, scratchpad, kept outside the repo; both builds): the panel booted through
its reset handler, a record loaded through the real receive 0x428D34, edits through the real setter, then
0x426370(0, 0, 0, 1) called directly (not through the 0x4304AE handler). Distortion, +0x27, the types, Spread, +0x65 and
both Param Bs come back as sent, from four records, edits on all of them and the two real Carbon patches in `patches/`;
a record passed in goes out untouched. The answers through the real `argon_dump` give the right NRPNs. Against the
previous build, over 202 records (those two and 200 random), the answer differs only at +0x27, +0x63, +0x65 and +0x66. The
previous build fails this test on those fields. Some bytes aren't kept on either build, so they are unrelated to this:
+0x5F (Linked Sequence, 127 reads 100) on a real patch, and +0x2D, +0x3A, +0x42, +0x49 on random records only (a real
patch's +0x42 of 9 survives; why random ones don't wasn't traced). Not on hardware.

**Spread knob.** The Argon editor's own (setup at 0x1006E9F74): ArgonRotaryTextSlider, 0x250 bytes, make_unique 0x1000DF3F0,
a juce::Slider at +0, title Label +0x1C0, value Label +0x1C8, value texts in a map at +0x220 (0x100679BC8(slider, value,
String&)), 0x100679C0C(slider, 1) sets +0x240, setValue 0x100679A44(d0, slider, notification), `String(int)` 0x10115DAF8.
Its paint (0x100678FBC) asks for the same colours as ArgonRotarySlider's (0x100674418), 0x21070010–16 in the same order,
so it should look like the Param B knobs. It isn't the class of Carbon's own Tune knobs (constructor 0x100658DB0).
`add_mouse` is left out: the section's only MouseListener override (0x1009C7870) does nothing.

**Tune Mode menu.** The WavMod menus' class, two items, range 0–1. Both controls live in `struct oext`, so the features
need `argon-cores`, and share its listener (`osc_control_changed`).

**Mod destinations** (the mod section, constructor 0x1009B6CA4). Sources and destinations are items `{String, int}` of
0x10 bytes (constructor 0x1009BBC28), in display order, in OwnedArrays at +0x348 and +0x330, each filled from an init list
by 0x1009BBC64. The int is the firmware's number + 1 (`-` is 59 and 128). The slot menus are rebuilt by 0x1009BF8D0: with
a source it walks the first 59 items (`subs w8, w8, #0x3b` at 0x1009BFAC0, the only count in the section) and reads the
table 0x101B67AE4 at [value − 1][source − 1], 12 words a row: 1 add, 2 add disabled, 0 leave out. 0x1009C06E4 reads
the same table. Rows 59 onwards are other data (strings), so the table is copied to the glue segment with rows 59 and
60 all 1, as in the firmware's, and both references are repointed. A destination from the synth is set with
setSelectedId(value + 1), with no clamp. `argon_mod_dests` replaces the destinations' fill (0x1009B863C) and inserts
Iron's items where the panel has them, which the OwnedArray then owns: Distortion (value 60, `argon-filters`) after Warp
(value 22), Osc Spread (value 61, `spread`) after Osc XMod (value 3). The walk's count is 59 plus the items added, because
the getter has no item past the end of the list; the table keeps both rows either way, since Osc Spread alone reads row 60.

**Layout.** Oscillator section cells (row, column, width, height), with Param B's moves. Desktop, 72 × 40: title (0, 0, 4,
6), Core menus (5, 8 / 24, 8, 12), graphs (12, 8 / 24, 8, 24), Param B (14, 0 / 32, 8, 18), Free (2, 18, 4, 18) → (5, 2, 4, 9),
XMod (18, 16, 8, 18), XCore (37.5, 16, 8, 14), Amount 1, Level 1, Amount 2, Level 2 (33, 0 / 8 / 24 / 32, 8, 18), Tune 1, Fine 1,
Drift, Tune 2, Fine 2 (54, 0 / 8 / 16 / 24 / 32, 8, 18). The centre column is full, and only 14 rows are free above Param
B 2, so Free moves into the empty corner under the title and Spread takes its place: (1, 16, 8, 17). Tune Mode is (2, 32, 8, 12).
Small screens, 36 × 30: Spread (7, 13, 4, 6), between Free and XMod; Tune Mode (15, 18, 4, 4), below Param B 2.

**Checked (2026-11-05).** In unicorn, the patched binary mapped and the app functions stubbed, script kept outside the
repo: `argon_dump` on layout and other records, with both controls and either alone; the knob and menu made, with all 128
value texts; sending; receiving in the firmware's order, CC 38 before CC 6; cells against the stock ones; the destination
list; the table's rows and references. The bytes the glue sends, through Iron's real NRPN decoder 0x4248F8: ID 0xC2 value
100, ID 0xBF value 1. Every `--no-*` plans and applies and the copy builds and signs. Before Distortion joined the list, the copy started and
ran for 8 seconds with no crash report, with no synth connected; the build with Distortion hasn't been started. **Not
checked:** the real knob and menu classes in the Carbon editor (it's only built once a synth connects), the Dest menus
with the new items, how they look, and anything with the synth.

### Param B in the mod slots (`param-b-mod`, 2026-11-05)

Status: the Dest menus checked in the running app with a stand-in synth, the import in the patched binary and Iron's firmware in
emulation. **Not with a synth**, and the Preset Manager's import wasn't run in the app.

**Dest menus.** `argon_mod_dests` adds Osc1 Param B (value 62) after Osc1 Contour (value 1) and Osc2 Param B (63) after Osc2 Contour (2), as
on the panel. It's a feature of its own because it needs an Iron from 2026-11-05: a master without 61 / 62 refuses them. `param-b-mod` is in
`ARGON_FEATURES`, so it brings the glue in by itself. `MOD_DEST_FEATURES` counts what each feature adds for the walk at 0x1009BFAC0.
The table now has rows 59–62, all 1, and `import_tab.pairs` the same 63 rows.

**Import.** Cobalt's 3 / 4 → 61 / 62, in the same slot, with the same source and depth, and `FLAG_PARAM_B` says the build has them. Nothing else
is needed:
- Cobalt's slave treats 3 / 4 as Iron treats 61 / 62: flags 2 and passes 0 (Cobalt's flags are at 0x44DD90, its IDs at 0x44DE70), all 12 sources.
- Two slots on one Param B work as on any destination: `route[]` holds the first, and both go into its buffers. 50 Cobalt patches do this.

**The price: Mix's second half.** A Mix slot takes two of Iron's slots. Clearing Param B used to leave room for the second one, and 474 of the 924
patches use all 8 slots. In 463 Mix slots, 280 got their second half before and 149 do now, so 266 patches rather than 152 have a Mix that only
moves Osc2 Level. Param B wins: a dropped slot loses that modulation altogether, and a Mix without its second half still moves Osc2.
Reusing zero-depth slots (depth 63) would only win back 20 halves, so it isn't done. The corpus has 357 patches with Param B slots, 531 slots.

**Checked** (scratchpad, kept outside the repo).
- *Running app, stand-in synth, a real imported patch.* Rendered: slots read `Osc1 Param B` and `Osc2 Param B`, with source and depth. The menu, opened with real
  click events, has them after each Contour, with the tick on the slot's destination. Picks: `B0 6D 3D` Osc1 Param B, `B0 6D 3E` Osc2 Param B, and 01, 03, 04, 05
  for the items around them. Control, `--no-param-b-mod`: neither in the menu.
- *Patched binaries, through the hook, 924 Cobalt, 1,213 Argon, 300 Carbon:* the glue equals `convert_patch`, with and without the feature. Without it, every
  record equals the last commit's build. With it, Argon and Carbon equal it too, and on Cobalt all 531 slots land in place and nothing else differs
  but where a Mix half goes.
- *Iron's firmware.* All 924 through master apply 0x440980: every slot survives (it packs them to the front, which is stock) and route[61], [62] are on one of them. Patch
  receive 0x42B8A8 sets the slave's route. Buffers for 61 and 62 equal Contour's, bit for bit, 5 sources × 4 depths (control: depth changes them), two slots on Param B equal two
  on Contour (control: they differ from one), and polarity equals Contour's for 12 sources × 2 depths (control: it varies).
- *Audio, 40 imported patches, with their slots against without.* Moved on 17. On 18 the buffers stay idle in the 0.3 s run (slow LFOs, or aftertouch and joystick at rest), 4 are too
  quiet to tell, and 1 has Param B at 127, so positive modulation clamps (it changes by 5.7e-6). No faults.
- *Load.* Whole task, 4 voices held, 36 blocks after 12, 32 imported patches (the 16 with the most slots and Param B slots, 16 at random), this conversion against the last commit's:
  median +4.7%, worst +11.3% (mean and peak alike; Cores 63 / 77, 8 slots, 4 on Param B). Two patches get cheaper. The highest peak is 616.9k, against 617.5k before, on the same patch, so nothing
  leaves the range imports already reach. Note-on peaks weren't measured here.
- *Builds.* `check` passes, and 136 feature sets plan and apply, the feature alone among them.

**Not checked.** A Cobalt patch rendered on stock Cobalt against the imported one on Iron (the parts were compared: tables, and the algorithms in "Param B as a mod destination"),
the import through the Preset Manager in the running app, and anything with a synth.

### Argon patch import (`argon-import`, and every file into Iron's layout, 2026-11-05)

Status: checked in emulation only, **not with the synth or in the running app**. The Preset Manager's import needs a
synth connected.

**Iron's layout for every model.** `patch_import` (`tools/glue/app_import.c`, Python `convert_patch`) is the hook's
entry now, and picks a converter by the model byte. The converted record has the layout bit, so the synth's `am_apply` leaves it alone. With Argon's tables it
doesn't fit in `__TEXT`'s 0x600 bytes, so block and stub moved to `__IRON`, which `cobalt-import` now creates if nothing
else does.
- *Carbon:* `am_convert`, in the app. A record with the layout bit is left alone: only a file that says it's Iron's can be
  told from a stock one, so a record from an Iron older than the layout bit is read as stock, as the synth does.
- *Cobalt:* as before, plus Cutoff Scaling → +0x27 and the layout bit.

**What the Argon firmware says.** The panels' value-to-text code, run on every value of every ID (booted to get `.data`),
agrees between Argon and Carbon except for the IDs below. The rest of a record (EGs, Arp, FX, Voice Mode, Glide, Octave,
Pitch Bend, the depth bytes +0x50–0x5C) is copied. Corrections to what was assumed before:
- **Osc2 Tune is +0x14, Fine +0x15** (offset → ID table).
- **+0x1C is AEG Amount** (dest → ID: 31 → 0x33), and +0x16 FEG Amount; the ADSRs are FEG at +0x0C, AEG at +0x10. The
  panel shows Argon's as −63..64 and Carbon's as 0..127. Argon (0x441E6C, 0x431E70): u = v << 9, 0xFFFF from 126, smoothed;
  above 0x7FFF the gain is ((u − 0x7FFF) / 0x7FFF)², below it the envelope is inverted, with 1 − x². Carbon: (v / 127)². So
  v' = 127 (u − 0x7FFF) / 0x7FFF. Two MPE patches are below 63; they get 127.
- **LFO Rate isn't Carbon's curve.** Argon (0x4400F4): 0.02 + 32 (v · 32 / 4095)³ Hz, up to 31 Hz. Carbon's table 0x44A858
  is 0.0001 + 18 (v / 127)³, within 0.003 octaves. Each Rate goes to the nearest Hz, within 0.15 octaves below 18 Hz (the
  slowest are the coarsest); copied, 4 Hz would have played at 2.3 Hz.
- **LFO2 Rate is two ranges** (0x4401A4). 0–63 is the whole curve at x = v / 64, and synced it's division v / 3 where LFO1's is
  v / 6, so Iron's is 2v. Copied, 4 Hz would have played at 0.29 Hz. From 64, Sync or not, it's the voice's pitch × ratio
  0x47B248, four Rates each: 1/128, 1/64, 1/32, 1/16, 1/8, 3/16, 1/4, 3/8, 1/2, 3/4, 1, 5/4, 4/3, 3/2, 2, 5/2. 176 of 1,213 patches
  use this with LFO2 routed. Iron can't do it. They're taken at middle C with Sync off, so from f/8 up they're 18 Hz.
- **LFO Shape is continuous** (0–127; generators 0x41155C, 0x411D4C): Shape << 7 picks a pair by >> 12, crossfaded by the rest:
  tables 0x451FEC sine, 0x454FEC a fatter sine, 0x44F3EC falling ramp, 0x4523EC square, then the square against a slewed
  S&H, all S&H from 125. It isn't Cobalt's 7 waveforms. Carbon's generator 0x41DBE0 was run for 13 Shapes × 64 Transforms at
  an exact 1024-sample cycle and fitted, phase aside: `ARGON_LFO_SHAPES`, RMS 0.014 at Shape 0, 0.1 on average, worst 0.21 at 79 (the
  ramp-to-square crossfade). From 112 it's S+H Ramped. The fit is for the unmodulated wave: a mod slot on Shape steps through
  Carbon's Shapes.
- **Sync** is a byte each, on from 64 (+0x27, +0x28). Bank 2's 36–122 play bank 35, 123–126 are the extras, and 127 is Clocked
  Noise (setter case 0x3F; 5 patches have it, and the panel shows nothing).
- **Sources** skip LFO3. **Destinations:** 3 is Global Pitch, 4 Osc2 Pitch, 5 Osc Mod Amt and 33 Osc1 Pitch, unlike Carbon's. See
  `ARGON_DESTS`.

**Oscillators.** Swapped, as "Argon OscMod on Iron" worked out. Mix: not as for Cobalt, whose "both full when centred" came out 6 dB
loud, with the wrong balance, in the renders below. Argon's crossfade is m = Mix / 128 (1 at 127), and the Levels are those
with gains 1 − m and m, as "Argon OscMod vs Carbon XCore" derived. Iron's Argon filters expect those levels too. Mod slots on
Mix: Osc1 Level at the slot's depth, Osc2 Level at the opposite depth in a free slot (175 patches have no free slot and keep only
the first half). XMod = 127 m with Argon's amount m (1 from 124); Amp Mod km / (1 − m + 2km). Phase Mod with amount 0 and no slot on
Osc Mod Amt, 195 patches, gets XCore 0: Phase Mod 0 is a plain sum and costs about 27% more of the block, which
matters for the block deadline (see "Spread and the block deadline").

**Ratios.** Iron's Osc2 follows Iron's Osc1, but it's Argon's Osc2 that follows, and that's Iron's Osc1. So Iron's Osc1 takes the upper
pitch, Tune(Tune1 + Tune2's semitones), with Fine1 + Fine2 + the just interval's distance from the semitones, and Iron's Osc2 the
inverse ratio with 126 − Fine2. A slot on Osc1 Pitch goes to Iron's Osc1, which moves both, and one on Osc2 Pitch, which Argon ignores in
Ratios, is cleared. `ratio` (0x45BEF0) is the just version of each Tune's semitones, up to 15.6 cents from them.

**Mod pairs.** Argon allows 7 pairs Carbon's table doesn't: LFO1 > LFO1 Rate, LFO2 > LFO2 Rate, LFO1 and MEG > LFO2 Shape, MEG > FEG
Amount, LFO1 and LFO2 > Voice Glide. They're cleared (43 slots in 1,213 patches), as is one Cobalt slot in 924, LFO1 > LFO2 Shape. The
glue reads the pairs from a copy of the app's table 0x101B67AE4, which equals the panel's, slave's and master's.

**Checked** (scratchpad, kept outside the repo). Corpus: 1,213 Argon, 924 Cobalt and 300 Carbon distinct files from the user's
libraries.
- *Glue against `convert_patch`:* entered through the real hook at 0x1009E1574 in the patched binary, 8,441 dumps per build (the
  corpus; random records; random bytes with the top bit set; three bad headers, left alone), with all features, without
  `argon-import`, and without `dump-layout` and what needs it: identical. The stub keeps x29 and sp and returns the first byte in w8.
- *Names, against the firmwares:* every converted record through Iron's real panel code against the original through Argon's or
  Cobalt's: oscillator types, filter, XCore, Tune, Fine, LFO Modes, and all mod slots by source and destination name. No
  differences, and no slot Iron's panel forbids, no duplicate pairs, no byte above 127.
- *Carbon against the real `am_convert`:* 300 factory patches through Iron's master apply 0x440980, raw and imported: same record, edit
  buffer and sends.
- *Master:* 164 Argon and 80 Cobalt records apply to the end and aren't rewritten; the edit buffer holds the same slots (the master
  closes gaps, so 2 of 120 Argon and 29 of 120 Cobalt records change order, and none loses one).
- *Audio, the oscillator section:* real patches with their mod slots, Drift, Vintage, Spread and Tune taken out, banks only, Osc1 at
  110 Hz and Osc2 at 165. The original through Argon's own renderers (0x41F6CC …, with its mip builder 0x41AA48 and the WavMod bytes), the
  converted record through patch receive 0x42B8A8 and Iron's block 0x41EF38. Harmonic magnitudes up to 5 kHz, after one overall gain: 56
  patches, 7 per Osc Mode, with an OscMod amount except where Ring and Amp Mod have none. Median error 1.25%, 51 under 5%, 55 under 10%, per
  mode at most 14.4% (Phase Mod), 1.4% (Ring), 1.3% (Amp), 7.3% (Hard Sync), 2.7% (Wind Sync), 1.6% (Shaper), 5.6% (Inverter), 6.4% (Sync
  RM). Level within 0.31 dB in all of them. Control: the same record with the two pitches exchanged, median 70–97% per mode. It can't see
  a swap where the oscillators nearly match (3.3% at the lowest), so it says little on those patches.
  Set the pitches before XCore goes on: a synced Osc2 runs at ratio × its pitch, and calibrating it afterwards gave a false 99.9%.
- *Ratios, through master and slave:* the record through 0x440980, its edit buffer through patch receive 0x42B8A8, pitch at the
  setup's end (0x412696). The 4 real patches: intervals within 0.3 cents, pitches within 0.3. 10 made up: within 2.3 cents, except as
  under Limits. Clearing the Tune Mode bit moves Osc2 (219.7 → 146.8 Hz), so the bit reaches the slave.
- *Build:* the 120 distinct feature sets from turning off up to 3 features plan and apply, and all sites are stock. A full build signs and verifies, and its `__IRON` and hook are byte for byte what these tests ran. The copy wasn't started.

**Not checked.** The import in the running app, with the synth. Filters, envelopes, FX and mod depths weren't rendered against Argon's:
the depth bytes are copied on the strength of the panels' text and the code's shape (LFO Depth: bipolar around 0x7FFF, cubed, on both).
AEG Amount is from reading the code. PWM and the noises were checked by name only, and Spread by its byte. Argon's filter cost and
OscMod together on the block deadline weren't measured per patch.

**Limits.**
- LFO2 from Rate 64 is audio-rate on Argon: Iron's patch has a slow LFO there, so FM-like sounds from it lose that character.
- LFO1 and LFO2 above 18 Hz play at 18 Hz (22 of LFO1's Rates).
- Carbon's waves start at their lowest point, so a Retrig sine starts a quarter cycle from Argon's.
- LFO Shape as a mod destination steps through Carbon's Shapes.
- In Ratios, Tune1 + Tune2 past ±24 semitones keeps the interval and loses the octave, and the tritone's inverse isn't in the table (20
  cents). None of the 4 real patches does either.
- Phase Mod at high depth on bright waves differs most (about 14% in the renders), as in "Argon OscMod on Iron": both alias.
- Cobalt keeps its Level mapping. It isn't its crossfade either (Mix 108 gives −10.5 dB where Cobalt has −15), so the same fix would
  apply, but it's unchanged here.

**Findings** (stock 3.0 (51) arm64; what the glue relies on):

- **Patch dump decoder 0x100BFAA00** `(device, msg, flag)`: `msg[5] != 2` → not a patch. For i in 0..127,
  id = table 0x101B71E40[i]; id 1–0x7F → `MidiMessage::controllerEvent(1, id, msg[8+i])` (0x100EE1930);
  id ≥ 0x80 → `{B1, id, value}` through switch 0x100BFAE70 into 12 bytes, sent as four 3-byte messages
  (0x100EDF69C(out, bytes, 3, 0.0), offsets from 0x101B6A590). Each message goes to
  0x100ACE740(0x100AD507C(dev + 0xB8), &msg, 0x100ADBE00(dev + 0x68)); destructor 0x100EDB8BC. `argon_dump`
  copies the dump, sets +0x65 &= 0x0F, +0x02 = (bit 6 ? 1 : 0) (stock ID 0xC3 = Free Run),
  clears bit 7 of the types, calls the stock decoder on the copy, then emits NRPN 36:17 (Distortion =
  original +0x02) and, for types ≥ 128, NRPN 36:15 / 36:16 (CC 6 = 1, CC 38 = low bits) the same way.
- **Iron's MIDI for types ≥ 128** (argon_panel.c `ap_midi_out`): only NRPN 36:15 / 36:16 is sent (CC 6 = 1,
  CC 38 = bits 0–6), no CC 62 / 63. The app's NRPN byte layout for 0x1009FFAC4 is
  `B0 63 msb B0 62 lsb B0 06 dmsb B0 26 value`.
- **Waveform graph** (class at 0x100DCF3D8): setMode 0x100DCF7A0(graph, mode, arg) stores +0x537C / +0x5380.
  Update 0x100DCFB80, draw 0x100DCFA24. Modes: 0 Argon bank (renderer +0x5130: 0x100DD6F3C sets bank 0–35
  and copies 5 × 1024 floats from 0x101B81F90 + bank · 0x5000; WavMod 0–32 at +0x10 via 0x100DCFC60(graph,
  wavmod) → 0x100DD6FEC; wave position from param 0 = Contour, 0x100DD0058), 1 Cobalt, 2 Carbon, 3 PWM
  (pulse from param 0), 4 Clocked Noise, 5 Sine Noise (bank 0 wave 0 + noise), 6 Square Noise (wave 3 +
  noise). The stock Argon editor (0x1006ED678) passes slider − 36 + 2 for its Osc2 extras, i.e. PWM as mode
  2, which looks off by one; use 3–6 for Iron's 132–135.
- The Carbon oscillator section sets its graphs only through 0x1009C8598(section, osc, core) →
  0x10080227C(widget = 0x1007CA004(section + 0x188 + 8·osc), arg, mode 2); graph = 0x10022D58C(widget +
  0x1C8). `argon_osc_graph` replaces its entry: 96–131 → (bank, mode 0) after setting WavMod from the Param B knob
  (value · 33 >> 7); 132–135 → (0, mode 3–6). The Param B "graph-b" stub path should also set WavMod.
- **Core out**: the listener (0x1009C7884) builds `B0 3E/3F value` in the global 0x102BDC518 and sends it with
  0x1009FEC64([section + 0x168], 1, msg); for ≥ 128 the hook must send NRPN 36:15/16 instead, then call
  0x1009C8394 (labels) and 0x1009C8598. **Core in**: CC 62/63 → 0x10067D290(value, menu_slider(section +
  0x1E8/0x1F0), 0), 0x1009C8598, 0x1009C8394; the Param B MIDI stub should do the same on CC 38 of 36:15/16
  with 128 + value.
- **Names already in the app** (__cstring 0x101AF0300–0x101AF0760): the 36 bank names (the app spells
  "Reso", "Fold"; Iron says "Reso 1", "Fold 1"), PWM, Clocked / Sine / Square Noise, the 33 WavMods, the
  Argon filters ("Sallen Key"; Iron says "Sallen-Key"), and Phase Mod / Hard Sync / Wind Sync / Inverter /
  Sync RM at 0x101AF7325…; "Distortion" at 0x101AF503A.
- **XCore list**: header table index 112 (6 entries: RM … Contour Single), built like the Core lists but
  with `mov w8, #0x30` and count 6; the XCore menu (+0x1F8) gets range 0..size − 1 of the section's list
  0x102BDC420 (0x1009C51A8), so extending the 258 list builds is enough.
- **Parameter tree** (0x100AA5xxx, 0x100AC0404(tree, id, name, …, min w6, max w7)): every Carbon entry is
  0–127, Osc1Core at 0x100AA5C74 / Osc2Core at 0x100AA6178's `mov w7, #0x7f`.
- **Filter graph**: the Carbon plotter (MMK_Filter_Plotter, +0x15C) has only modes 0 Cobalt / 1 Carbon. The
  Argon editor uses its own Component `ArgonFilterGraph` (vtable 0x102AC76B0, 0x250 bytes, ctor
  0x100661038(this, sender); fields +0x210/+0x214/+0x218 cutoff/reso/morph, +0x220 curve kind, +0x134 mouse
  mode: 0 sends CC 34 through +0x238, 1 moves the attached sliders). API: 0x1006647B0 / 0x100664818 /
  0x100664880 attach the cutoff / reso / morph juce::Slider (it listens to them), 0x1006648E8 setType(0–7;
  curve kinds 0 1 0 1 2 4 3 5 at +0x220), 0x100664ED8 re-read sliders and repaint. The glue attaches the
  filter section's three sliders and also writes the values itself.
- **Carbon filter section** (ctor 0x10098000C, vtable 0x102AF56B8: 31 paint 0x100981468, 40 resized
  0x100981524): ValueTree "GraphTree" (FilterType 0x2A, Cutoff 0x22, Resonance 0x23, Warp 0x21,
  FilterCutoffScaling 0xC5). Knobs Cutoff +0x1A8, Reso +0x1B0, Warp +0x1B8 (make_unique 0x1007E74C4, 0x308
  bytes, ctor 0x1007F850C, built from a config struct; its Slider is at +0x18, its title Label at +0x278),
  menus Type +0x1C0 / Scaling +0x1C8 (0x1007E75D4, 0x358 bytes), plotter +0x1A0 (0x1000B61D0, mode 1),
  "Filt" control +0x1D8. Allocated by 0x1009FA260 (operator new(0x210), constructor wrapper 0x100981284
  (section, editor, int, tree)) at editor + 0x288, next to the oscillator section (+0x280). It sends nothing
  itself (no call to the editor's senders in it); its values go through the GraphTree. The Distortion knob
  sends with the editor's NRPN sender instead.
- Room: __TEXT padding is nearly used; the Mach-O header has room for one more segment only, so the new glue
  shares the multi's segment (now `__IRON`, created when either is on).

## Legacy Cutoff Scaling in imported patches (`legacy_cutoff`, `tools/cutoff_laws.py`, 2026-11-06)

Iron has no Legacy, by choice (user, 2026-11-06): adding it needs a per-sample detour in Carbon's four engines, and
the slave has no flash to copy them (10.8 KB against 10.4 KB free). The import refits Legacy patches to Iron's Cutoff
instead, so no firmware changes. Legacy is value 0 on 820 of 924 Cobalt and 1211 of 1213 Argon records, and the
import used to read it as Relative.

**What Legacy is.** Not only key tracking: a different cutoff law. Relative and Bipolar are `135.504·x` semitones
above MIDI note 0 on every model, within 0.13, at every engine rate.

| source | y (before the law) | law | key term at Note>Cutoff k |
|---|---|---|---|
| Cobalt 0–3 | Cutoff/127 + mods | 0x44A90C, `20 kHz·y³`, at 48 kHz | `k·tan(πf/48000)` added to the coefficient |
| Cobalt 4–30 | same | .data 0x20400184 at 96 kHz (SVF and L read the same table) | `k·tan(πf/96000)`, same |
| Argon 4–7 | (Cutoff/127)² + mods | 0x46F9B8 at 88.2 kHz | `k·tan(πf/44100)`, same: at k = 1 the cutoff is about 2f |
| Argon 2–3 | (Cutoff/127)² + mods | 0x486718 at 44.1 kHz | same term: about f |
| Argon 0–1 | 0x45D518[Cutoff] + mods + key | about `22 kHz·y²` (fitted to renders) | in y: `k·(63/64)·0x486514[note]/32768` (√f per note) |

The coefficient term is fixed at note-on (sign × float per voice: Cobalt 0x20400170 × 0x2040AB50, Argon 0x20400370 ×
0x2040032C), so it has no glide. Cobalt picks 48 or 96 kHz for it by filter type at note-on. Carbon's note-on still
fills the same two globals, at 96 kHz, and nothing reads them.

**Modulation** adds to y before the law on all of them, in the same units on every model: FEG Amount reaches
`(v − 64)/63.75` at full envelope; a mod slot `(d − 63)/63` of its source (linear, measured through the note path; a
control source's 0x7FFF is 1, so Expr 6783 read 0.207); LFOs swing one way, 0 to m, and their Depth byte scales them by
`((v − 64)/64)²` (64 nothing, 0 and 127 full, under 64 inverted). AftT>Cutoff is `2(a − 0.5)` at full pressure. So the
bytes mean the same distance in y and only the law differs. No Legacy record in the corpus routes MEG, Note or AftT to
Cutoff; Y+, Y−, LFO1–3 and Velo are the ones in use. The slave doesn't read +0x50–+0x57.

**Keys.** The panel works out the keyboard (0x427548): `note = key + 36 + 12·((Octave >> 4) − 3)`, Octave being +0x1E,
which it steps by 16 and the master only stores. 24 instead of 36 on an X unit (variant 4). So a 37-key unit plays 36–72
at Octave 48–63. The fit assumes those 37 keys, as the user asked.

**The fit** (`legacy_cutoff`, the same integers in Python and `app_import.c`). The source's pitch is taken at 7 keys,
every 6 semitones. Note>Cutoff is the slope of those where the note rests (the sustain's level). Cutoff and FEG Amount
are the weighted line through the envelope's sustain (2), peak (1) and start (sustain²): a note hardly stays at the
start unless the sustain is near the peak. Bipolar goes on when there's a slope, as Iron's line then has to pass through
the keys' mean, usually below what Relative can reach. AftT>Cutoff and each cutoff slot go as far from the rest as they
do on the source, so a slot past the top of the law shrinks. Of 2437 records, the 406 that aren't Legacy convert
as before, and in the others only +0x16, +0x18, +0x27 bit 3, +0x58, +0x5A and slot depths differ.

**Checked** (2026-11-06).
- *Against the source*: real corpus patches, each rendered by the source's own engine in Legacy and by the same engine
  in Relative or Bipolar with the converted bytes, resonance peak compared at the lowest, middle and top key and each
  envelope position. The control is the old conversion. Semitones, median (p90):

| | at rest | peak | envelope start | full mod slot |
|---|---|---|---|---|
| Cobalt 0–3, 36 patches: converted | 0.38 (2.4) | 0.63 (9.6) | 4.1 (21) | 0.81 (2.9) |
| control | 24 (34) | 12.5 (34) | 27 (32) | 20 (78) |
| Argon Standard, 4 patches: converted | 0.77 (5.0) | 1.3 (2.7) | 7.3 (7.8) | |
| control | 5.0 (8.1) | 4.3 (5.2) | 2.6 (4.0) | |
| Argon Classic, 4: converted | 2.7 (4.0) | 0.83 (2.2) | 25 (25) | |
| control | 7.0 (22) | 5.0 (32) | 7.5 (7.5) | |
| Argon Ladder, 4: converted | 0.59 (2.5) | 0.33 (1.8) | 17 (17) | |
| control | 9.8 (11) | 4.0 (6.1) | 12 (12) | |

- *Cobalt SVF and L*: their engines rendered at 3 knobs, within 3% of the law. Key tracking agrees once the test's term
  is at 96 kHz, by arithmetic; it wasn't rendered again at that rate. No converted SVF or L patches were rendered.
- *Code*: `app_import.c` built for the host, and the real linked `patch_import` from a built app run in an arm64
  emulator, both give the Python's bytes on all 2437 records. The tool builds and signs (`__IRON` is 48 KB now, 38 KB used).

**Not checked.** By ear, on hardware, or in the running app. "Converted" above is the source's engine in Relative or
Bipolar, not Iron's slave: that relies on Iron's ports matching them. Argon's FEG was injected as a control mod at
Cobalt's scale, not through its envelope, and its slots and AftT>Cutoff weren't rendered. 12 Argon patches is a small sample.

**Limits.**
- One line can't follow a curve. Legacy's tracking flattens where the cutoff is high, so a strong Note>Cutoff with a
  big envelope is right at the keys' mean and off at the ends (19 semitones at a peak on the lowest key, the worst seen).
- The envelope's start is sacrificed: on Argon it's worse than the old conversion. It's heard in slow attacks, and in the
  release of a patch with Sustain above 0, where the cutoff falls further on the source than on Iron.
- The shape between those points differs: y is linear in time, so a Legacy sweep spends longer high up. Envelope
  times aren't changed.
- Velo is treated like the others, from 0 to full, rather than around a typical velocity.
- FEG Types other than ADSR are fitted as ADSR. Vintage isn't compensated.
- At Cutoff 127 Argon's Standard reaches 20 kHz on Legacy; Iron's stops at about 15 kHz, as Argon's Relative does.
- An edit on Iron behaves as Iron does: the patch sounds right, but the knobs don't move as Legacy's did.
- Patches already imported keep their bytes: import them again to get this.

## Feature differences (first pass: panel UI strings unique to each model)

- **Argon8 only:** wavetable/"Osc Spread"/"Voice Drift" engine names, the Argon filter set (Ladder,
  Sallen-Key, Classic/Standard Notch, Ladder Phaser …), the Argon shaper/derez/fold FX set, and sequencer
  settings (Metronome, Pre-Roll, Quantise, Transport) under different menu labels.
- **Cobalt8 only:** the Cobalt extended-VA oscillator algorithms (Chaos/Fractal/H-Sync/Metal/Noise AM/
  PWM/Reverse/Spread × Saw/Sqr/Tri, VA Crushed/Sweep), Balanced LP/HP/Phase and Reso LP filters, and
  Param A/B.
- **Carbon8 only:** Carbon's oscillator set (Alt Sync/Derez/Pinch/Scrunch/Shaper/Squash/Win Sync WT,
  Contour, Core/XCore), Dual LP/HP/BP/Peaking filters, Filter Warp, **LFO1–3 Transform**, S+H Ramped/
  Slewed, and per-oscillator Level and Contour.
- **Cobalt8 + Carbon8, not Argon8:** **a third LFO** (LFO2/LFO3 edit mode, LFO3 Rate/Shape/Depth), a
  Keyboard menu, Drift, and the "L …" notch/peaking/phaser filter family.

Most differences are DSP algorithms (master/slave) plus their UI tables (panel). Adding or porting one
needs code in the DSP images, the panel parameter/name tables, and the panel↔DSP messages.

## Open questions

- Map the panel↔master link (UART/I2C framing, `F0 00 21 07 <dev> …` command set). The parameter ID space
  and the master's ID → patch-byte dispatch are mapped (see "Patch storage"). The `f6`/`f7` fields of the
  panel records (display format?) are not decoded.
- Patch storage follow-ups: where the panel's patch copy is bulk-filled; the master's MIDI CC/NRPN → ID map;
  the 4 × 0x8E-byte master records at 0x204439BC that the get/set switches iterate over; and the
  sequencer's event format inside each slot (slot layout: see "Multi").
- Slave CPU headroom per block on each model (the main risk of the Carbon base), including the cost of a Cobalt alg at 96 kHz vs 48 kHz plus upsampling.
- Find the oscillator/FX algorithm dispatch tables in master/slave (needed for porting an engine). Filters are
  mapped (see "Filters").
- Free flash for injected code: images end at 0x456E00 (Argon panel), 0x486F80 (Argon master) and
  0x499B00 (Argon slave). Total flash size per MCU is not confirmed.
- Panel-side handling of the incoming `…7F` start message (entry into update mode) is not traced yet.
- Other user-signature fields and the variant differences (8 / 8X / 8M) are not mapped.
