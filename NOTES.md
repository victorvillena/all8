# Modal Argon8 / Cobalt8 / Carbon8 firmware notes

This file is the overview that is always read: what the project is, what Iron adds, the rules that apply to
any change, and where the details are. The details live in `notes/`, one file per topic: read the one a task
needs. New material goes into the matching `notes/` file; only add here what every task needs.

**Focus:** this project builds new features and ports features from one firmware to another. Patching
firmware to run on a different model, and flashing it, is handled by `../../crossflash-8` (see
its README and `docs/USING.md`).

**Dev loop:** `modal_fw.py decode` → edit the image → `modal_fw.py encode --dev <target model byte>`
(the packet format follows `dev`: 0x18 → legacy 165-byte packets, others → 167-byte) → flash the
directory with `python3 -m crossflash8.flash_alsa --dir <dir> --pace-ms 20`. That flasher only checks
that the set's model byte matches what the bootloader reports. Per crossflash-8, the bootloader checks
no signature and no whole-image checksum, and it is never rewritten, so a bad image can be recovered
by re-flashing the stock set.

Inputs: `firmwares/{argon,cobalt,carbon}/*_{panel,master,slave}_*.syx` (Argon 3.2, Cobalt 2.1, Carbon 1.1).
Decoder/encoder: `tools/modal_fw.py`. All images are linked at 0x00410000. Model bytes: 0x18 Argon8,
0x19 Cobalt8, 0x1D Carbon8.

**Tools and glue:** every tool uses only the standard library and accepts only the stock images it was mapped
against (SHA-256 check: Carbon8 1.1, Cobalt8 2.1, Argon8 3.2; MODALapp 3.0 (51), arm64 slice). The code Iron adds
is C in `tools/glue/`, stored compiled as `<name>.json` next to each source so that a build needs no compiler:
slave `cobalt_glue.c`, `argon_glue.c`, `oscmod_glue.c`, `argon_filter.c`, `block_glue.c`; master `argon_master.c`,
`multi_master.c`; panel `argon_panel.c`, `multi_panel.c`; MODALapp `app_multi.c`, `app_import.c`, `app_argon.c`.
After editing a source, regenerate with `python3 tools/glue/make_glue.py` (any clang with the ARM backend, such as
Apple's command-line tools; `--cc` picks another).

**Goal and base:** one firmware with the features of all three, built on **Carbon 1.1** by `tools/iron.py`
("Iron"). Carbon was chosen because its own features span panel, master and slave and would be the hardest to
move, it already contains most of Cobalt (48 kHz float voice path, patch layout, third LFO, "L" filters), and
its slave had the most free RAM to host Argon.

What limits further work on this base:
- **Slave CPU.** The audio task has to finish inside one block, and stock Carbon already takes more than 2/3 of
  it (`notes/slave-cpu.md`).
- **Slave flash.** Argon's code and tables nearly fill the 1 MB part: 798 bytes are left at its end, 572 in the stock SVF
  engine's room, and about 2.3 KB of dead code in the block function (`notes/slave-cpu.md`, "The block function's loops, rebuilt").
- **Master.** About 12 KB of flash is left, and its 16-byte `MOD_RAM` is full (`notes/platform.md`, "Memory budget").

## What Iron adds to Carbon 1.1

| Feature | Numbers | Patch byte, ID | Panel, MIDI | Notes file |
|---|---|---|---|---|
| Cobalt oscillators | types 56–95 | Param B +0x66 / +0x67, IDs 0xB4 / 0xB7 | Patch+Contour1/2, NRPN 36:13 / 36:14 | `oscillator-stage.md` |
| Argon oscillators | types 96–131 banks, 132–135 PWM and noises | type bit 7 in +0x65 bits 4 / 5, link IDs 0xDA / 0xDB | NRPN 36:15 / 36:16 | `argon-oscillators.md` |
| Argon OscMod | XCore 6–11 | +0x65 bits 0–3, ID 0xC6 | | `oscmod.md` |
| Spread | 0–127 | +0x63, ID 0xC2 | Patch+Level1, NRPN 36:18 | `spread.md` |
| Osc2 Tune Mode | Semitones / Ratios | +0x27 bit 5, ID 0xBF (panel → master only) | Osc2 menu, NRPN 36:19 | `osc2-tune-mode.md` |
| Cobalt filters | Types 34–37 | | | `filters-iron.md` |
| Argon filters, Distortion | Types 38–45 | +0x02, ID 0xC1 | Patch+Warp, NRPN 36:17 | `filters-iron.md` |
| Mod destinations | 59 Distortion, 60 Osc Spread, 61 / 62 Osc1/2 Param B | | | `mod-destinations.md` |
| Moved stock parameters | Free Run, Cutoff Scaling | +0x65 bit 6 (ID 0xC3), +0x27 bit 3 (ID 0xC5) | | `patch-storage.md` |
| Layout bit (record is in Iron's layout) | | +0x27 bit 4 | | `patch-storage.md` |
| Multi (2 parts, replaces the sequencer) | | link IDs 0xD0–0xD9, 0xDC | Play, Record, NRPN 37:0–9, 37:12 | `multi.md` |
| Less slave CPU | silent voices not rendered, filter sleep, block function skipped for silent voices, 4 oscillator pairs a block at most, shorter upsampler for Cobalt types, SVF engine and the block function's loops rebuilt (bit-exact) | | | `slave-cpu.md` |

The patched MODALapp (`tools/modalapp_patch_macos.py`) connects to Iron, edits all of the above and imports
Cobalt and Argon patch files (`notes/modalapp.md`).

## Rules for any change

- **Patch bytes hold 7 bits** (saved masked with 0x7F, sent as SysEx and `B0 id val`). +0x27 and +0x65 are bit
  fields in Iron: every reader has to mask. Stock records lack the layout bit and are converted when applied.
- **Slave CPU is judged on the whole audio task**, peak blocks included, not on the code added. On hardware the
  limit lies between about 580k (clean) and 595k (crackles) emulated instructions per block on the RapidEye
  patch. Sustained overruns freeze half the output buffer into a drone; a single one clicks on the whole slave.
- **RAM above Carbon's `.bss` is random at power-on.** State kept there has to be keyed on a `volatile` magic
  word, and emulator tests should start from random RAM.
- **Test a new parameter through the link:** the master's real sends into the slave's CC handler 0x42B800, not
  the slave's setter alone. Some IDs are taken on one leg only (0xBF is the mod wheel from master to slave).
- **A new parameter ID** has to fall to the default case of every dispatcher on all three processors
  (`notes/oscillator-stage.md`, "Free parameter IDs"; `notes/osc2-tune-mode.md`).
- **Before moving a stock variable,** find out what it is, not only how many literals point at it: look for
  indexed access and for literals at address − 1 and − 4 (`notes/mod-destinations.md`).
- **Patched Argon panel images must be a whole number of 512-byte pages.**
- **Verify a port against the source firmware's own code** run in emulation, with a control that fails, and say
  in the notes what was checked on hardware and what only in emulation.
- The tool's `expect()` / `check()` guard every patch site and region; hooks on one function chain through
  `hook(..., hooked)`.

## Index

Section names are the ones the tools and the glue sources cite as `NOTES.md, "…"`.

| File in `notes/` | Sections |
|---|---|
| `platform.md` | "SysEx container", "Images", "Product gate" (user signature page), "Device ID", "Memory budget" (all models, the 1 MB slaves, Iron's images), "Boot screen", "Feature differences" |
| `patch-storage.md` | "Patch storage" (EEPROM, the 128-byte record on all three models, parameter IDs), "Iron's patch layout", "Mod matrix" (Argon 3.2) |
| `oscillator-stage.md` | "Oscillator combine stage and XMod" (Carbon's block function, render dispatch, XCore 0–5), "Cobalt oscillators on Carbon" (slave glue, master previews, panel records, menus, knobs, MIDI and NRPN, master ↔ slave link, free IDs) |
| `argon-wavetables.md` | "Argon8 wavetables" (stock Argon: renderer, mip builder, bank names, panel wave display, `tools/argon_wavetables.py`) |
| `argon-oscillators.md` | "Argon oscillators compared with Carbon and Cobalt" (Argon's oscillator engine, WavMod list), "Argon's wavetable reader and builder", "Argon oscillators on Carbon", "Argon PWM and noises" |
| `oscmod.md` | "Argon OscMod vs Carbon XCore", "Argon OscMod on Iron" |
| `spread.md` | "Argon Spread" (how Argon does it), "Argon Spread on Iron" (second instances, RAM table of the slave glue, modulation, limits, state traps between engines) |
| `slave-cpu.md` | "Spread and the block deadline" (how the slave fails on an overrun, the instance budget), "Clicks at the fifth note", "Silent voices at Spread 0" (task profile, filter state maps), "Filter sleep", "Silent voices in the block function", "The oscillators' upsampler", "The SVF engine, rebuilt", "The block function's loops, rebuilt" |
| `osc2-tune-mode.md` | "Argon Osc2 Tune Mode on Iron" |
| `filters-stock.md` | "Filters" (dispatch and engines of all three slaves), "Argon filters compared with Carbon and Cobalt" (what each Argon type is, drive) |
| `filters-iron.md` | "Cobalt filters on Carbon", "Argon filters on Iron" (front end, cores, Free Run and Distortion, panel graph) |
| `mod-destinations.md` | "How to: add a mod destination", "Distortion as a mod destination", "Param B as a mod destination" |
| `panel-knobs.md` | "How to: put a parameter on a Patch+knob combination" (knob handler, the case table, layers) |
| `multi.md` | "Multi" (master voices and link senders, patches, sequence storage, panel menus and buttons, what the tool builds, per-part voice modes, lost note offs) |
| `modalapp.md` | "MODALapp connection" (handshake, model records, Iron's name and colours, the Carbon editor's patches), "Patch files and their model" (Cobalt import), "Carbon editor: Iron's Argon features", "Carbon editor: Spread and Osc2 Tune Mode", "Param B in the mod slots", "Argon patch import", "Legacy Cutoff Scaling in imported patches" |
| `open-questions.md` | What has no hardware result yet, and what is unmapped in the stock firmware |

Other documents: `PLAN_SLAVE_DSP.md` (remaining CPU savings), `BUG_MULTI_STUCK_NOTES.md` (stuck notes in Multi).
