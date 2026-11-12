# all8

Tools that add features to Modal Electronics **Argon8 / Cobalt8 / Carbon8** firmware:

| Tool | What you get |
|---|---|
| [`iron.py`](#iron-one-firmware-with-all-three-engines) | **Iron**: Carbon8 firmware with Cobalt8's and Argon8's oscillators and filters, Argon's OscMod, Spread and Tune Mode, and a 2-part multitimbral mode |
| [`modalapp_patch_macos.py`](#modalapp-for-iron) | A copy of MODALapp that connects to Iron, edits its new parameters and imports Cobalt8 and Argon8 patches |
| [`argon_wavetables.py`](#custom-wavetables-for-argon8) | Argon8 firmware with your own wavetables |
| [`boot_screen.py`](#boot-screen-name) | Any of the above, or stock firmware, with another name on the boot screen |
| [`modal_fw.py`](#firmware-files) | Firmware `.syx` files decoded to raw images and back |

The tools write firmware sets (`.syx` files) that you flash with the separate
[crossflash-8](https://github.com/victorvillena/crossflash-8) project, which also covers running one model's
firmware on another model's hardware.

How it all works (formats, addresses, how each feature was ported and checked) is in [`NOTES.md`](NOTES.md)
and [`notes/`](notes/).

## Requirements

- Python 3.8+. Nothing to install (`numpy` makes wavetable resampling faster if present).
- Your own official firmware `.syx` files, laid out as:

  ```
  firmwares/argon/Argon8_{panel,master,slave}_3-2.syx
  firmwares/cobalt/Cobalt8_{panel,master,slave}_2-1.syx
  firmwares/carbon/Carbon8_{panel,master,slave}_1-1.syx
  ```

  No firmware is distributed with this repo, and `firmwares/` is git-ignored. The tools only accept these
  exact versions.
- For flashing: a checkout of crossflash-8.
- For the MODALapp copy: an Apple Silicon Mac with MODALapp 3.0 (build 51) installed.

## Flashing a built set

```bash
# 1. Power the synth on while holding SHIFT/INIT (screen: "UPDATE / waiting for MODALapp connection")
# 2. From the crossflash-8 checkout:
python3 -m crossflash8.flash_alsa --dir /path/to/all8/out --pace-ms 20
```

It takes about 8½ minutes. The set's model has to match what the unit reports. To go back to stock, flash your
unmodified firmware directory the same way. The bootloader is never written, so an interrupted or bad flash is
recovered by flashing again. See crossflash-8's `docs/USING.md` for setup, troubleshooting and the macOS/Windows
`flash_mido` backend. Modifying and flashing firmware is at your own risk.

## Iron: one firmware with all three engines

```bash
python3 tools/iron.py build firmwares/carbon firmwares/cobalt firmwares/argon out/

# The same, keeping Carbon's sequencer instead of the Multi mode
python3 tools/iron.py build --no-multi firmwares/carbon firmwares/cobalt firmwares/argon out/

# Type numbers, for selecting by MIDI
python3 tools/iron.py cores      # oscillator types
python3 tools/iron.py filters    # filter Types
```

`out/` is a complete Carbon8 1.1 set. It boots as `IRON8` (`IRON8M`, `IRON8X` on those units), and Settings >
Version says `IRON8 1.1`. What follows is added to Carbon's own features.

### What it adds

| Feature | Where on the synth |
|---|---|
| Cobalt8's 40 oscillator algorithms | Core 56–95, after Carbon's own, named as on the Cobalt8 |
| Argon8's 36 wavetable banks | Core 96–131, named as on the Argon8 |
| Argon8's PWM, Clocked Noise, Sine Noise, Square Noise | Core 132–135, on either oscillator |
| **Param B** for each oscillator | Osc menu after Contour, or **Patch + Contour1 / Contour2** |
| Argon's OscMod modes | XCore 6–11 |
| Argon's **Spread** | Osc menu after XMod, or **Patch + Level1** |
| Argon's **Osc2 Tune Mode** (Semitones / Ratios) | Osc2 menu after Fine |
| Cobalt's Reso LP, Balanced LP, Balanced HP, Balanced Phase filters | Filter Type 34–37 |
| Argon's Standard, Standard Notch, Classic, Classic Notch, Ladder, Ladder Hybrid, Ladder Phaser, Sallen-Key filters | Filter Type 38–45 |
| Argon's **Distortion** | Filter menu after Warp, or **Patch + Warp** |
| Mod destinations **Distortion**, **Osc Spread**, **Osc1 Param B**, **Osc2 Param B** | In every mod slot's Dest list, or the same Patch + knob while choosing a destination |
| **Multi**: two patches at once, 4 voices each | Replaces the sequencer (see [Multi](#multi)) |

Iron also uses less of the DSPs' time than stock Carbon on the same patch.

### Oscillators

- **Cobalt types.** Contour is the algorithm's Param A and the new Param B is its Param B. While you edit them
  the screen shows the algorithm's own names (Shape, Sync, Spread, Sub, …) and the oscillator's waveform, as on
  the Cobalt8. Param B can be modulated, as on the Cobalt8.
- **Argon wavetables.** Contour is Argon's Wave: it moves through the bank's 5 waves and reaches the last one
  at 122, as on the Argon8. Param B, titled WavMod, picks Argon's WavMod by name (Off, Derez 1, … Sign Sub).
- **Argon PWM and noises.** Contour is Argon's Wave here too:
  - PWM: the pulse width, from a square at 0 to a very thin pulse at 127.
  - Clocked Noise: the sample-and-hold rate, from fastest at 0 to about 260 changes a second at 127.
  - Sine / Square Noise: a sine / square tone at 0, crossfading to noise by 61. Above that the noise gets
    darker, and from 122 it is silent.

  Param B is the WavMod on Square Noise and does nothing on the other three.
- Level, XMod, XCore, Drift, the mod matrix and the filters work on every type, and Contour modulation works on
  all of them.

Gotchas:

- Changing an Argon bank or its WavMod silences that oscillator for a moment (around 25 ms) while its tables
  are rebuilt. For the same reason, modulating Param B does nothing on Argon types, and nothing on Carbon's
  own Cores, which have no Param B.
- Param B can't be recorded into the sequencer's parameter lanes and isn't changed by Randomise Patch.

### OscMod (XCore 6–11)

They work on every oscillator type. XMod is the amount.

| XCore | Mode | What XMod does |
|---|---|---|
| 6 | Phase Mod | Osc1 modulates Osc2's frequency (linear, through zero, up to ±2.2 kHz) |
| 7 | Hard Sync | Osc2 syncs to itself at 1–6× its pitch: the sync sound, at the same pitch |
| 8 | Wind Sync | The same, with each cycle faded in and out by a window |
| 9 | Poly Shaper | Osc2 through a shaper morphing x → x³ → x⁵ (Argon's "Shaper"; Carbon's XCore 3 is also called Shaper) |
| 10 | Inverter | Osc2's polarity flips from a point in its cycle: inverted throughout at 0, plain at 127 |
| 11 | Sync RM | Osc2 hard-synced to Osc1, crossfading into Osc2 × Osc1 |

Gotchas:

- **The oscillators are the other way round from the Argon8.** As in Carbon's own XCore modes, the mode changes
  Osc2, and Osc1 is added by its Level. On the Argon8, OscMod changes Osc1. To rebuild an Argon patch by hand,
  put Argon's Osc1 on Iron's Osc2 and its OscMod amount on XMod. (The [patched MODALapp](#modalapp-for-iron)
  does this when it imports Argon patches.)
- Argon's Ring Mod and Amp Mod have no number of their own: use XCore 0 (RM) with the oscillators swapped, and
  for Amp Mod keep XMod at 50 % or less.
- The modes are exact on oscillators that repeat every cycle. On noise, chaos and detuned-stack types they work
  but sound rougher.
- The waveform display on the XMod and XCore screens shows Osc2 alone.

### Spread

A second copy of both oscillators at a pitch ratio, mixed with the first, as on the Argon8. It works on every
oscillator type and every XCore.

- 1–63 detunes the copy flat, up to 32 cents. From 64 it plays an interval, in steps of 8 values: Maj 3rd, 4th,
  5th, Oct, Oct 5th, 5th- (a fourth down), Oct-, Oct--.
- Modulation stays within 0–63 or within 64–127, as on the Argon8.
- As on the Argon8, Clocked Noise and the noise part of Sine and Square Noise don't spread.

Gotcha: **Spread costs polyphony.** The DSPs don't have the time to run it on every voice:

- A patch with Spread on plays at most six notes (a seventh steals the oldest). Up to four notes all have
  Spread; with five or six, only two do, the newest on each DSP.
- In Multi, a Poly part with Spread plays at most three notes and has Spread on up to two of them.
- Stack 4 and Unison 8 have no Spread on each DSP's fourth voice.
- A voice that loses Spread sounds a little louder, and the note that takes it can start up to 2.7 ms late.

### Osc2 Tune Mode

**Semitones** is Carbon's normal tuning. In **Ratios**, Osc2 follows Osc1's pitch at a just-intonation ratio
picked by Tune2: from ×1/4 at 0 through ×1 at 64 to ×4 at 127 (for example ×3/2 at 81 and ×2 at 93–96). Tune2
shows a number, as on the Argon8.

Gotcha: in Ratios, Osc1's Tune, Fine, pitch modulation and Drift carry over to Osc2, and Fine2 applies on top,
but Osc2's own pitch modulation and Drift do nothing, as on the Argon8.

### Filters

- On the Cobalt and Argon types, Warp is their Morph and is titled "Morph". Cutoff, Reso, the filter envelope,
  key tracking, Cutoff Scaling, Vintage and their mod destinations work as on Carbon's types, and the filter
  graph is the original model's.
- **Distortion** does what it does on the Argon8: a drive into the filter on the three Ladders and Sallen-Key,
  a saturator after the filter on Standard and Classic. It has no effect on the other filter types.

Gotchas:

- There is no Legacy Cutoff Scaling. Carbon's two settings behave like Cobalt's Relative and Bipolar. (The
  patched MODALapp adjusts Legacy patches when it imports them.)
- The Cobalt filters are quieter than Carbon's: Balanced HP by about 7.5 dB and Reso LP by about 2 dB.

### Multi

A multi plays two patches at once: **Patch A** on voices 1–4 and **Patch B** on voices 5–8. It takes the place
of the sequencer: the sequencer menu becomes the **Multi** menu, and Load / Save / Init Seq become **Load
Multi**, **Save Multi** and **Init Multi** (multis 0–98).

| Menu entry | What it does |
|---|---|
| **Multi** (Off / On) | Turns the multi on or off. **Play** does the same from anywhere, and its LED is lit while the multi is on. |
| **Part** (A / B) | The part you edit: the screen shows its patch, and knobs and menus change only that part. **Record** switches from anywhere (**Shift + Play** on the 8M, which has no Record button). |
| **Patch A**, **Patch B** | Each part's patch, shown by number and the start of its name. |
| **Mode** | Which part plays a note: **Stack** (both), **Key Split** (below Split Note plays A, the rest B), **Vel Split** (below Split Velo plays A, the rest B), **Alternate** (they take turns). |
| **Split Note**, **Split Velo** | The split points. |
| **FX** (A / B) | Whose effects and Patch Gain you hear. |
| **Arp Part** (Both / A / B) | The part the arpeggiator plays. |

How it behaves:

- Each part keeps its patch's Voice Mode, Glide and Legato with 4 voices: Stack 2 plays 2 notes at a time,
  Stack 4 one, and Unison 8 plays as Unison 4.
- **Saving.** Save Multi stores the menu's settings. A part's patch edits are saved with Save Patch while that
  part is selected.
- **FX.** The effects run once, on the mix of both parts, so one patch's FX and Patch Gain apply to the whole
  multi. The FX menu and Patch Gain always show and edit the ones you hear. They belong to the FX part's patch:
  select that part to save them.
- **Arp.** With Both, the arpeggiator takes every key. With A or B it takes only the keys the Mode sends to
  that part, and the other part's keys play normally (in Stack, a key is arpeggiated on one part and held on
  the other). The arp's settings come from the Arp Part's patch (part A's with Both). The arp menu always shows
  and edits the ones in use: select that part to save them. With Chord Latch on, the other part's keys aren't
  latched.
- Switching Part doesn't cut the sound. Changing Patch A or B restarts only that part. Loading a multi starts
  from silence and turns Multi on.
- Loading any patch turns Multi off and returns to normal 8-voice playing. Turning Multi off keeps the selected
  part's patch, with your edits, as the current patch on all 8 voices, which restarts the sound.
- Settings can be changed while Multi is off and take effect when it is turned on.

Gotchas:

- There is no sequencer in this build, Play doesn't start one, and patches' Linked Sequence does nothing. Build
  with `--no-multi` if you want the sequencer.
- Multis are stored in the sequence slots. A slot that holds a stock sequence loads as the default multi
  (patches 000 and 001, Stack).
- Changing Arp Part, or that part's patch, takes over the new patch's arp settings, Arp on/off included, which
  can cut held notes the way the Arp button does.
- Settings other than the FX and the arp that apply to the whole synth (Voice Width among them) come from the
  selected part.
- With Spread on, a part plays fewer notes (see [Spread](#spread)).

### Patches

- Stock Carbon patches load on Iron as they are.
- A patch saved on Iron is in Iron's own layout. Back on stock Carbon it loses Cutoff Scaling, and stock Carbon
  knows nothing of what Iron adds.

### MIDI

Everything goes out and comes in over USB and DIN. The new parameters are NRPNs (CC 99 : CC 98) that Carbon 1.1
doesn't use, with the value in CC 38:

| Parameter | NRPN |
|---|---|
| Osc1 / Osc2 Param B | 36:13 / 36:14 |
| Osc1 / Osc2 type 128–135 | 36:15 / 36:16, with CC 6 = 1 and CC 38 = type − 128 (types 0–127 stay on CC 62 / 63) |
| Distortion | 36:17 |
| Spread | 36:18 |
| Osc2 Tune Mode | 36:19 |
| Multi: Part, Patch A (high, low 7 bits), Patch B (high, low), Mode, Split Note, Split Velo, FX, Multi on/off | 37:0 – 37:9 |
| Multi: Arp Part | 37:12 |

## MODALapp for Iron

The stock MODALapp doesn't list a synth running Iron on an 8M or 8X unit (or any Carbon firmware crossflashed
to one), and knows nothing of Iron's parameters. This tool writes a patched copy of the app. The stock app
isn't changed.

```bash
# Check that the installed app is the supported version (MODALapp 3.0, build 51)
python3 tools/modalapp_patch_macos.py check

# Build ~/Applications/MODALapp Custom.app with everything below
python3 tools/modalapp_patch_macos.py build

# Show Iron under another name, or under the name a set's boot screen has
python3 tools/modalapp_patch_macos.py build --device-name "IRON 8"
python3 tools/modalapp_patch_macos.py build --set out/

# Only the 8M/8X fix, for stock Carbon 1.1 crossflashed to an Argon8M or Cobalt8X
python3 tools/modalapp_patch_macos.py build --no-cobalt-cores --no-cobalt-filters --no-multi --no-dump-layout --no-oscmod

# Elsewhere, under another app name, or replacing an earlier copy
python3 tools/modalapp_patch_macos.py build --out "/Applications/MODALapp Iron.app" --name "MODALapp Iron" --force
```

### What the copy does

- **Connects** to Carbon-based firmware on plain, M and X units.
- **Tells Iron from stock Carbon** by itself: a synth running Iron shows as `IRON8` (`IRON8M`, `IRON8X`) with a
  rust-coloured editor, anything else as `CARBON8` in the usual grey, so one copy works with both.
- **Oscillators:** all of Iron's types by name, with the right Contour label and waveform drawing; a Param B
  knob per oscillator (a WavMod menu on Argon types); XCore 6–11 by name; a Spread knob; an Osc2 Tune Mode menu.
- **Filters:** Types 34–45 by name with their own filter graphs, and a Distortion knob.
- **Mod slots:** Distortion, Osc Spread, Osc1 Param B and Osc2 Param B in the Dest menus.
- **Multi:** the Sequencer panel becomes a Multi panel with the synth's Multi menu.
- **Import:** the Preset Manager's Import and Import Bank from Folder take Cobalt8 and Argon8 patch files and
  convert them to Iron patches.

All of these follow the synth both ways: panel edits, patch loads, and the state on connecting.

Every feature can be left out with `--no-<feature>` (`build -h` lists them and what each needs). Leaving out one
that others need leaves those out too, with a note. They are meant for Iron as `iron.py` builds it: on another
firmware the editor would offer controls the synth doesn't have.

### Importing Cobalt8 and Argon8 patches

Import them as you would Carbon patch files. Each one is converted before it goes to the synth: oscillators,
filter, LFOs, mod matrix and levels are mapped to what sounds the same on Iron, including Legacy Cutoff Scaling,
which Iron doesn't have.

What doesn't come across exactly:

- **Both models:** a patch that modulates Osc Mix and uses all eight mod slots keeps only half of that
  modulation (Mix becomes two Levels, which needs a free slot).
- **Argon8:**
  - the two oscillators are swapped (see [OscMod](#oscmod-xcore-611)), so Argon's Osc1 is on Iron's Osc2;
  - LFO2 rates that follow the note, up to audio rate, are taken at middle C, and Iron's LFOs stop at 18 Hz, so
    FM-like sounds made that way lose their character. LFO1 and LFO2 faster than 18 Hz play at 18 Hz;
  - a retriggered sine LFO starts a quarter cycle apart from Argon's;
  - a few mod routings Iron doesn't allow are cleared (LFO1 > LFO1 Rate, LFO2 > LFO2 Rate, LFO1 or MEG > LFO2
    Shape, MEG > FEG Amount, LFO2 > Voice Glide);
  - a negative AEG Amount (an inverted envelope) becomes the full positive amount;
  - in Ratios, Tune sums past ±24 semitones lose an octave, and the tritone is 20 cents out.

### Gotchas

- **Apple Silicon only**, and only MODALapp 3.0 (build 51). If the App Store installs a later version, the
  tool refuses it until it is ported.
- The copy is a separate app with its own settings and files: patches and files saved in the stock app aren't
  visible from it, and App Store updates don't overwrite it.
- Only the displayed name changes. Manual links and firmware update menus still point at Carbon8.
- On connecting, the tab says `CARBON8` for a moment before it turns into `IRON8`.
- `--device-name` takes up to 32 printable ASCII characters. `--set` needs a Carbon-based set.
- In the Multi panel, Patch A / B show numbers only, and the header's Play and Record buttons are the stock
  ones.
- In the Preset Manager, the Multi list (the old Seq list) can load and name multis, but its Export / Import
  menu does nothing and there is no bank button for it.
- The editor's oscillator and filter sections are a little tighter to make room for the new controls. The rest
  of the app is unchanged.

## Custom wavetables for Argon8

Replaces the 12 stored wavetable banks of Argon8 3.2 (5 waves each) with your own. You only provide
single cycles; the synth band-limits them itself.

```bash
# Show what a set holds: every bank's name and whether its waves are factory or custom
python3 tools/argon_wavetables.py list out/

# Dump the stock banks as WAV files (one per bank, 5 frames x 1024 samples, 16-bit)
python3 tools/argon_wavetables.py extract firmwares/argon stock_waves/

# Build a flashable set with replaced banks
python3 tools/argon_wavetables.py build firmwares/argon out/ \
    --bank 0x18=my_table.wav --name "0x18=Glass Morph" \
    --bank 0x19=a.wav,b.wav,c.wav,d.wav,e.wav
```

The replaceable banks:

| bank | 0x18 | 0x19 | 0x1A | 0x1B | 0x1C | 0x1D | 0x1E | 0x1F | 0x20 | 0x21 | 0x22 | 0x23 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| factory name | Chew | Grit | Gnar | Wicked | Transient | Feedback | FM Organ | Metal | Fat | Filter | Vsync | Retro 2 |

**Waves.** `--bank BANK=…` takes either:

- **one multi-frame WAV**: exactly 5 frames, or a wavetable of 1024- or 2048-sample frames (such as a Serum
  export), from which the tool takes 5 evenly spaced frames. `--frame-size N` sets another frame size.
- **five single-cycle WAVs**, comma-separated, one per wave position.

Input may be 8/16/24/32-bit PCM or float, mono or stereo (stereo is mixed down). Each cycle is resampled to 1024
samples, has its DC offset removed and is normalized to full level (`--no-normalize` keeps the input level).

**Names.** `--name BANK=NAME` sets the name the synth shows for a replaced bank. Without one, banks are called
`Custom WT 1`, `Custom WT 2`, … `--stock-names` keeps the factory names instead. A name must be:

- 1–13 characters with no leading or trailing spaces, from `A–Z a–z 0–9`, space and `!?#&+-=,.':;<>@_()[]{}~`;
- different from every other bank's name and from PWM, Clocked Noise, Sine Noise and Square Noise, ignoring
  case. A bank you replace frees its factory name.

The synth's wave display shows your waves too.

Gotchas:

- Some wave positions need to start at zero, so a cycle there is rotated to start on a zero crossing. Only its
  starting phase changes.
- `build` only accepts the stock Argon8 3.2 set: to change a set you built, build it again from stock with all
  its banks.

## Boot screen name

Changes what the screen shows while the synth boots: the big model name (`CARBON`), the `8` / `8M` / `8X` after
it, and the `v1.1` line under it. It works on a stock set or one built by the other tools, for all three
models, and writes a copy of the set.

```bash
# What a set shows now (drawn in the terminal; --png writes a preview image)
python3 tools/boot_screen.py show out/

# "NOVA" instead of "IRON8"
python3 tools/boot_screen.py build out/ renamed/ --name NOVA --suffix ""

# "IRON8" with "Custom v1.1" underneath
python3 tools/boot_screen.py build out/ renamed/ --subtitle Custom
```

- `--name` replaces the model name, and also the Settings > Version entry (`NOVA 1.1`) when that fits in 13
  characters.
- `--suffix` replaces the suffix on every variant. Without it the unit's own `8` / `8M` / `8X` stays;
  `--suffix ""` removes it.
- `--subtitle` goes before the version on the small line. The version itself can't be removed.
- Text is printable ASCII, and the tool refuses anything too wide for the screen. It can be run again on its
  own output.

To have the patched MODALapp show the same name, build it with `--set renamed/`.

## Firmware files

`modal_fw.py` converts between Modal's firmware `.syx` files and raw images, for making your own changes.

```bash
# Summarize files: model, component, image size, checksum
python3 tools/modal_fw.py info firmwares/*/*.syx

# Decode to a raw image (--elf also writes an ELF for a disassembler)
python3 tools/modal_fw.py decode firmwares/argon/Argon8_slave_3-2.syx slave.bin --elf slave.elf

# Re-encode an edited image. --dev is the model of the unit you will flash:
#   0x18 Argon8, 0x19 Cobalt8, 0x1D Carbon8
python3 tools/modal_fw.py encode slave.bin Argon8_slave_3-2.syx --dev 0x18 --target slave
```

Where to go from there is in [`NOTES.md`](NOTES.md).
