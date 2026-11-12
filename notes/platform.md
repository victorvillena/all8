# Platform: firmware container, images, model gate, memory, boot screen

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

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

Disassemble with the macOS system `objdump` (Apple LLVM) on the ELF that `modal_fw.py decode --elf` writes:
`objdump -d --triple=thumbv7em-none-eabihf --mcpu=cortex-m7 <file>.elf` for master and slave, `--mcpu=cortex-m4`
for the panel. The listing is useful for greps, since Ghidra misses functions.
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

**Hardware: the slaves are 1 MB parts.** Forum photos of an Argon8 (main board "Modal Electronics 2019",
rev 3.0.6; elektronauts thread 103786, post 788) show three Atmel **ATSAMV70Q20** (1 MB flash, 384 KB SRAM):
- U1 with an ISSI IS42S16100H-7TLI SDRAM (16 Mbit) next to it: the master. The Carbon and Argon masters
  reference the SDRAM controller (0x40084000; literals at Carbon 0x411B3C, 0x443BA4) and 0x70000000
  (e.g. 0x411A68). What they keep there isn't traced.
- U4_B0 and U4_B1: the two slaves. Their SDRAM footprints U5_B0/U5_B1 are empty, and the slave images never
  touch the SDRAM controller.
- The slave app doesn't read its flash size (the only EEFC access, 0x4103A4, sets wait states). Only one
  unit was seen; Carbon/Cobalt boards are assumed to be the same.

**Iron's images** (approximate: the tool's `check()` calls fail the build when a region overflows).
- Slave flash, in order: Cobalt's algorithms 0x470000, their tables 0x493000, the Cobalt glue 0x4A1000, Cobalt's
  filter engine 0x4A4000, the Argon glue, Argon's copied code and data 0x4AA000–0x4F5A00, then the OscMod glue and
  the Argon filter glue with its tables. 798 bytes are left below 0x500000. The stock SVF engine's room,
  0x423558–0x424118, holds the block function's glue (`block_glue.c`), with 572 bytes left.
- Slave RAM: stock `.bss` and stack end at 0x20431AA8; the audio DMA buffer is at 0x2045F000. Everything between
  is in use (table in "Argon Spread on Iron"), apart from gaps of about 2.5 KB at 0x2043E9C0 and 0.8 KB at
  0x20444CA0.
- Master flash: about 12 KB left before user storage (0x49C000), with the multi. RAM: preview scratch 0x20452000,
  WavMod scratch 0x20453000, `MOD_RAM` 0x20453FF0 (16 bytes, full), the multi glue's `.bss` 0x20454000.
- Panel flash is plentiful (~185 KB to 0x480000 on a SAM4E8). RAM: the record table is copied to the top of the
  newlib heap (0x2001DC00), the multi's values are at 0x2001FF00 and TUNE_MODE_RAM is 0x2001FFF1; more than a
  few new records need the record copy moved down into the heap.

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
