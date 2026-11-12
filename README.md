# all8

Tools for building new features into Modal Electronics **Argon8 / Cobalt8 / Carbon8** firmware and
porting features between them. Reverse-engineering notes (formats, addresses, open questions) are
kept in [`NOTES.md`](NOTES.md).

Running one model's firmware on another model's hardware, and flashing in general, is handled by
the separate [crossflash-8](https://github.com/victorvillena/) project. This repo produces `.syx` sets that you
flash with its flasher.

> **Status:** custom wavetable builds have been flashed to an Argon8: bank names and bank switching
> work. The panel's wave display fix (below) has been checked offline only.

## Requirements

- Python 3.8+ (standard library only; `numpy` is used for faster resampling if installed)
- Your own official firmware `.syx` files, laid out as:

  ```
  firmwares/argon/Argon8_{panel,master,slave}_3-2.syx
  firmwares/cobalt/Cobalt8_{panel,master,slave}_2-1.syx
  firmwares/carbon/Carbon8_{panel,master,slave}_1-1.syx
  ```

  `firmwares/` is git-ignored. No firmware is distributed with this repo.
- For flashing: a checkout of crossflash-8 (Linux/ALSA is its verified path)

## Tools

### `tools/modal_fw.py`: firmware container codec

Converts between Modal's firmware SysEx files and raw ARM images (loaded at `0x00410000`).

```bash
# Summarize files: model, component, image size, reset vector, checksum and round-trip status
python3 tools/modal_fw.py info firmwares/*/*.syx

# Decode to a raw image; --elf also writes an ELF wrapper for disassembly
python3 tools/modal_fw.py decode firmwares/argon/Argon8_slave_3-2.syx slave.bin --elf slave.elf

# Re-encode an (edited) image. --dev is the model byte of the unit you will flash:
#   0x18 Argon8, 0x19 Cobalt8, 0x1D Carbon8 (it also selects the packet format the bootloader expects)
python3 tools/modal_fw.py encode slave.bin Argon8_slave_3-2.syx --dev 0x18 --target slave
```

Disassembling an image with the macOS system `objdump` (Apple LLVM):

```bash
objdump -d --triple=thumbv7em-none-eabihf --mcpu=cortex-m7 slave.elf  > slave.dis   # master / slave
objdump -d --triple=thumbv7em-none-eabihf --mcpu=cortex-m4 panel.elf  > panel.dis   # panel
```

The raw `.bin` also loads in Ghidra as `ARM:LE:32:v7` at base `0x00410000`. Ghidra misses some
functions in these images, so the objdump listing is useful for greps.

### `tools/argon_wavetables.py`: custom wavetables for Argon8 3.2

Replaces the 12 stored wavetable banks of the Argon8 slave DSP (banks `0x18`–`0x23`, 5 waves each)
with your own waves. The firmware band-limits every wave itself, so you only provide single cycles.
The tool only accepts the stock Argon8 3.2 slave image (SHA-256 check).

```bash
# Show what a set holds: every bank's name, whether its waves are factory or custom, and whether
# the panel's wave display matches them. Works on the stock set and on sets written by build.
python3 tools/argon_wavetables.py list out/

# Dump the stock banks as WAV files (one file per bank, 5 frames x 1024 samples, 16-bit),
# e.g. argon8_bank_0x18_Chew.wav
python3 tools/argon_wavetables.py extract firmwares/argon stock_waves/

# Build a flashable set with replaced banks
python3 tools/argon_wavetables.py build firmwares/argon out/ \
    --bank 0x18=my_table.wav --name "0x18=Glass Morph" \
    --bank 0x19=a.wav,b.wav,c.wav,d.wav,e.wav
```

Replaceable banks and their factory names:

| bank | 0x18 | 0x19 | 0x1A | 0x1B | 0x1C | 0x1D | 0x1E | 0x1F | 0x20 | 0x21 | 0x22 | 0x23 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| name | Chew | Grit | Gnar | Wicked | Transient | Feedback | FM Organ | Metal | Fat | Filter | Vsync | Retro 2 |

**Names.** `--name BANK=NAME` sets the name the panel shows for a replaced bank. Banks without a
name are called `Custom WT 1`, `Custom WT 2`, … in bank order, skipping any name already in use.
Rules:

- 1–13 characters, no leading/trailing spaces, only characters from the panel's name-entry set
  (`A–Z a–z 0–9`, space and `!?#&+-=,.':;<>@_()[]{}~`)
- unique among all 36 banks and Osc2's extra entries (PWM, Clocked Noise, Sine Noise, Square Noise),
  compared case-insensitively. A bank you replace frees its factory name for reuse.

The panel also draws the oscillator wave from its own small copy of every wave (128 points),
separate from what the slave plays. A build rewrites that copy for each replaced bank, so the
screen shows your waves. `--stock-names` keeps the factory names for replaced banks; the panel
still gets the new wave pictures.

`--bank BANK=…` accepts either:

- **one multi-frame WAV**: exactly 5 frames, or a wavetable of 1024- or 2048-sample frames (such as a
  Serum export). The tool takes 5 evenly spaced frames. Use `--frame-size N` for other frame sizes.
- **five single-cycle WAVs**, comma-separated, one per wave position.

Input may be 8/16/24/32-bit PCM or float WAV, mono or stereo (stereo is mixed down). Each cycle is
resampled to 1024 samples, its DC offset is removed, and it is peak-normalized (`--no-normalize`
keeps the input level). Some wave slots require their first sample to be 0. For those, the cycle is
rotated to start on a zero crossing, which only changes its starting phase.

The output directory holds a complete set: the patched panel and slave plus the stock master. The
tool only accepts the stock Argon8 3.2 panel and slave images (SHA-256 check).

### `tools/iron.py`: Cobalt8 and Argon8 oscillators and filters on Carbon8 1.1

(Called `carbon_cobalt.py` before the Argon oscillators were added, 2026-11-03.)

> **Status:** the oscillators work on hardware (Argon8 unit crossflashed to Carbon, 2026-10-21). Builds
> before 2026-10-21 killed the sound engine as soon as a Cobalt Core was selected (uninitialised RAM, see
> NOTES.md, "Cobalt oscillators on Carbon"); rebuild any set made earlier. The filters (Cobalt 2026-10-29,
> Argon 2026-11-04) and the Distortion, Free Run and Cutoff Scaling changes are checked in emulation only, not
> yet on hardware.

Builds a Carbon8 1.1 set in which the 40 Cobalt8 2.1 oscillator algorithms and Argon8 3.2's oscillators (its
36 wavetable banks, PWM and three noises) are extra oscillator types (Cores), Argon's OscMod modes are extra
XCore modes, and the four Cobalt8 filters Carbon lacks and Argon8's eight filters are extra filter types:

```bash
python3 tools/iron.py build firmwares/carbon firmwares/cobalt firmwares/argon out/
python3 tools/iron.py cores      # type number of each Cobalt algorithm and Argon oscillator
python3 tools/iron.py filters    # Type number of each Cobalt and Argon filter
```

- The set boots as `IRON8` (`IRON8M`, `IRON8X` on those units) over `Carbon+Cobalt+Argon v1.1`, and Settings >
  Version says `IRON8 1.1`. [`boot_screen.py`](#toolsboot_screenpy-boot-screen-name) can change that on the built set.
- Cores 0–55 are Carbon's own. Cores 56–95 are Cobalt's algorithms in Cobalt's order (56 VA Sweep …
  95 Filt Noise), named as on the Cobalt8.
- Each oscillator's **Contour** is the algorithm's Param A. When you edit it on a Cobalt Core, the
  screen shows the algorithm's own name for it (Shape, Sync, Width, …).
- A new **Param B** entry follows Contour in the Osc1 and Osc2 menus (patch bytes +0x66/+0x67, saved with
  the patch). On a Cobalt Core it is titled with the algorithm's name for it (Spread, Sub, Asym, …).
  Shortcut: hold **Patch** and turn **Contour1** / **Contour2** to change Osc1 / Osc2 Param B, the same way
  Patch+XMod sets Free Run. Like Contour (and like Param B on the Cobalt8), turning it shows the oscillator's
  waveform changing, titled `1 - Spread`, `2 - WavMod`, … (`1 - Param B` on a Carbon Core); in the menu it
  shows the value, as Contour does.
- Param B goes out and comes in over MIDI (USB and DIN) as NRPN 36:13 (Osc1) / 36:14 (Osc2), value in CC 38,
  numbers Carbon 1.1 doesn't use. A connected editor gets it like the other parameters, so the patched app's
  `param-b` knobs follow the panel.
- Level, XMod, XCore, Drift, the mod matrix and the filters work on Cobalt Cores as on Carbon's. Contour
  modulation reaches Param A.
- **Param B is a mod destination** (2026-11-05, checked in emulation only), for the Cobalt algorithms: Dest **Osc1 Param
  B** and **Osc2 Param B** follow Osc1 Contour and Osc2 Contour in the mod slots' Dest list (values 61 and 62), for
  every source, or Patch+Contour1 / Patch+Contour2 while choosing a destination. It works as on the Cobalt8: most
  algorithms take it per sample, and those with sub-oscillators (VA Sweep, Spread Saw, Spread Sqr, Spread Tri, PWM,
  PWM Dual) move their ratios once a block. On Argon's types a slot on it has no effect: the WavMod stays the one Param
  B picks, as a WavMod is a table build. Carbon's Cores have no Param B, so it does nothing there either. The patched
  MODALapp lists both (`param-b-mod`).
- The oscillator waveform display uses Cobalt's own preview renderer, with Param A and Param B.
- Param B can't be recorded into the sequencer's parameter lanes and isn't touched by Randomise Patch.
- Stock patches load unchanged (they hold 0 in +0x66/+0x67).
- **Argon wavetables** (2026-11-03, checked in emulation only, not yet on hardware): types 96–131 are
  Argon's 36 banks in Argon's order (96 VA … 131 Retro 2), named as on the Argon8. **Contour** is Argon's
  Wave (it moves through the bank's 5 waves and, as on the Argon8, reaches the last one at 122), with
  Contour's modulation. **Param B** (titled WavMod) picks
  Argon's WavMod, shown by name (Off, Derez 1, … Sign Sub; the 33 values are spread over 0–127). The tables
  are built by Argon's own code, so they are Argon's; they're played at Carbon's 96 kHz with Argon's
  octave mip selection. Changing the bank or WavMod rebuilds them, with an estimated 25 ms of silence on that
  oscillator. The waveform display shows the bank's waves with the WavMod applied, computed by Argon's own
  panel code (copied into the master). Argon's OscMod modes are XCore 6–11, and its Spread is below.
- **Argon PWM and noises** (2026-11-03, checked in emulation only, not yet on hardware): types 132–135 are
  Argon's Osc2-only extras, here on either oscillator: **PWM**, **Clocked Noise**, **Sine Noise** and
  **Square Noise**, named as on the Argon8. **Contour** is Argon's Wave for them too:
  - PWM: the pulse width, from a square at 0 to a pulse 2 % wide at 127 (where it almost disappears, as
    on the Argon8).
  - Clocked Noise: the sample-and-hold rate, from every sample at 0 down to about 260 changes a second at 127.
  - Sine / Square Noise: a sine / square tone at 0, crossfading to noise by 61; above that the noise
    filter closes, and from 122 they're silent, as on the Argon8.

  **Param B** is the WavMod on Square Noise (it shapes the square, as on the Argon8) and does nothing on
  the other three. The generators are Argon's code, ported to C and checked in emulation against the
  Argon8 slave's own renderers (at Argon's rate they agree to within one int16 step). The noise filter
  and the sample and hold run at Argon's 44.1 kHz, the pulse and the tones at Carbon's 96 kHz. The waveform display shows what the Argon8 shows: a pulse of the chosen width, and
  Argon's own pictures of the noises. Square Noise is the most expensive oscillator in Iron (in emulation
  about a quarter more instructions than a wavetable bank and 18 % more than the heaviest Cobalt
  algorithm). Whether the slaves keep up when every voice runs it on both oscillators isn't checked on
  hardware yet.
- **Argon OscMod** (2026-11-03, checked in emulation only, not yet on hardware): XCore 6–11 are Argon's
  OscMod modes, and they work on every oscillator type (Carbon, Cobalt and Argon):

  | XCore | mode | what XMod does |
  |---|---|---|
  | 6 | Phase Mod | Osc1 modulates Osc2's frequency (linear, through zero, up to ±2.2 kHz at full XMod) |
  | 7 | Hard Sync | Osc2 syncs to itself and plays at 1–6× its pitch (the sync sound; the pitch you hear stays) |
  | 8 | Wind Sync | the same, with each cycle faded in and out by a half-sine window, without anti-aliasing |
  | 9 | Poly Shaper | Osc2 through a shaper morphing x → x³ → x⁵ (Argon's "Shaper"; Carbon's XCore 3 is also called Shaper) |
  | 10 | Inverter | Osc2's polarity flips from a point in its cycle: inverted all through at 0, plain at 127 |
  | 11 | Sync RM | Osc2 hard-synced to Osc1, crossfading into Osc2 × Osc1 (at half level, as on the Argon8) |

  As in Carbon's own XCore modes, the mode changes **Osc2**, and Osc1 is added by its Level. On the Argon8
  it is the other way round (OscMod changes Osc1, and Mix adds Osc2), so an Argon patch maps onto Iron with
  the two oscillators swapped: Argon's Osc1 is Iron's Osc2 and its OscMod amount is XMod. Argon's **Ring
  Mod** and **Amp Mod** have no new number: they are XCore 0 (RM) with the oscillators swapped, Amp Mod at
  XMod up to 50 %. In emulation, on Argon banks, the six modes match the Argon8 slave's own renderers within
  about 1 % in harmonic content (Poly Shaper 2.3 %; Phase Mod within 4 % at moderate depth, more at full
  depth on bright waves, where the Argon8 aliases at 44.1 kHz).
  - The engines don't expose their phase, so Iron treats each one's output as a periodic wave at its pitch
    and keeps the last cycle of Osc2: Phase Mod reads it at a moving position, the syncs jump back to the
    start of the cycle (with Argon's anti-aliasing step). This is exact for periodic oscillators; on noise,
    chaos and detuned-stack Cores the modes still work but sound rougher. Below about 54 Hz the stored cycle
    is averaged over 2–8 samples (slightly duller there).
  - Hard Sync, Inverter and Sync RM delay Osc2 by 2 samples (21 µs), as on the Argon8.
  - Cost: on top of the oscillators, a mode adds 9k (Poly Shaper, Inverter) to 18k (Phase Mod) instructions
    per voice and block. In emulation, an Argon bank on both oscillators with Phase Mod costs 27 % more than
    with XCore 0; the heaviest setting (Square Noise on both, Phase Mod) is 22 % above the heaviest one
    before. Whether the slaves keep up isn't checked on hardware yet.
  - The waveform display (on the XMod and XCore screens) still shows Osc2 alone. The patched MODALapp
    names XCore 6–11 (feature `oscmod`).
- **Types above 127.** Patches keep bit 7 of each oscillator's type in XCore's byte (+0x65 bit 4 = Osc1,
  bit 5 = Osc2), so saved patches and SysEx dumps stay 7-bit; stock patches have those bits clear. Over MIDI,
  CC 62 / 63 still select types 0–127, and types 128–135 go out and come in as NRPN 36:15 (Osc1) / 36:16
  (Osc2) with CC 6 = bit 7 and CC 38 = bits 0–6. The patched MODALapp follows them (feature `argon-cores`).
- The slave image is now 962 KB of the slaves' 1 MB flash (they are ATSAMV70Q20, see NOTES.md). Earlier
  Iron slaves were 605 KB; that the update path takes the larger image is not yet checked on hardware.
- Filter Types 0–33 are Carbon's own. Types 34–37 are Cobalt's **Reso LP**, **Balanced LP**, **Balanced HP**
  and **Balanced Phase**, named as on the Cobalt8. Cutoff, Reso, Warp (Cobalt's Morph; titled "Morph" on
  these types), their mod destinations, key tracking, Cutoff Scaling and Vintage work on them as on
  Carbon's types. The filter graph uses Cobalt's own curves for them.
- Carbon's Cutoff Scaling has two settings, which behave like Cobalt's settings 1 and 2. Cobalt's
  setting 0 isn't reachable on these types, just as on Carbon's own.
- The Cobalt filters run at their own gain: in their passband, Balanced HP is about 7.5 dB and Reso LP
  about 2 dB quieter than Carbon's L modes.
- Types 38–45 are Argon's **Standard**, **Standard Notch**, **Classic**, **Classic Notch**, **Ladder**,
  **Ladder Hybrid**, **Ladder Phaser** and **Sallen-Key**, named as on the Argon8, with the Argon8's
  graphs. Warp is Argon's Morph on them (titled "Morph"). Cutoff, Reso, Warp, their mod destinations,
  the filter envelope, key tracking, Cutoff Scaling and Vintage drive them through Carbon's own filter
  front end (in C); Cutoff's knob scale is the Argon8's.
- A new **Distortion** entry follows Warp in the Filter menu (patch +0x02, MIDI NRPN 36:17, value in
  CC 38). Shortcut: hold **Patch** and turn **Warp**, as Patch+XMod sets Free Run. It does what the
  Argon8's Distortion does: a drive into the filter on the three Ladders and the Sallen-Key, a saturator
  after the filter on Standard and Classic (less of it on voices above 450 Hz, as on the Argon8). It has
  no effect on the other types.
- **Distortion is a mod destination** (2026-11-04, checked in emulation only), as on the Argon8: Dest
  **Distortion** follows Filter Warp in the mod slots' Dest list (value 59 in the slot's Dest byte and
  its parameter), and every source can drive it. Assigning by knob works too: while choosing a
  destination for a source, turn Warp with **Patch** held. It is applied the way the Argon8 applies it
  (and Carbon applies Reso and Warp mod): the control-rate sources add to Distortion, LFOs add their
  wave, and on Standard and Classic the modulated drive skips the 450 Hz reduction, as on the Argon8.
  The patched MODALapp has it too (feature `argon-filters`).
- **Free Run** moved from +0x02 to bit 6 of XCore's byte (+0x65) to make room. It works as before (Osc
  menu, Patch+XMod, MIDI). A stock Carbon patch with Free Run on (+0x02 = 1, that bit clear) loads as
  Free Run on and Distortion 0; the one patch this misreads is an Iron patch saved before Cutoff Scaling
  moved (below) with Free Run off and Distortion exactly 1, which loads with Free Run on and Distortion 0.
- **Spread** (2026-11-04, the first hardware test overloaded the slaves; the fix is checked in emulation only): Argon's Spread, on every oscillator type
  and every XCore. It is a second copy of both oscillators at a pitch ratio, averaged with the first, as on the
  Argon8. In the Osc menu after XMod, or hold **Patch** and turn **Level1**. From 1 to
  63 it detunes the copy flat, up to 32 cents; from 64 it plays an interval, in steps of 8 values: Maj 3rd, 4th, 5th,
  Oct, Oct 5th, 5th- (a fourth down), Oct-, Oct--. Saved in the patch, NRPN 36:18 (value in CC 38), and mod destination
  **Osc Spread**, after Osc XMod, for every source (or Patch+Level1 while choosing a destination); modulation stays
  within 0–63 or 64–127, as on the Argon8. As on the Argon8, the noise part of Sine and Square Noise and all of Clocked
  Noise don't spread. Spread 0 changes nothing and costs nothing.
  **A slave doesn't have the time for Spread on all its voices**, so it's limited by polyphony: up to four notes all
  have it, of five or six notes two do, the newest on each slave, and a patch with Spread on plays at most six notes
  (Poly and Stack 2; a seventh steals the oldest). In Multi, a Poly part with Spread plays at most three notes and has
  it on up to two, on the newest of three. Stack 4 and Unison 8 still have no Spread on a slave's fourth voice. A voice losing it fades out over a block and
  sounds a little louder, and the note that took it starts up to a block (2.7 ms) late, which keeps the slave within its
  time. The patched MODALapp has a Spread knob and the Osc Spread destination (feature `spread`).
- **Osc2 Tune Mode** (2026-11-04, checked in emulation only): Argon's, on every oscillator type and every XCore. The new
  **Tune Mode** entry follows Fine in the Osc2 menu. **Semitones** is Carbon's own tuning. In **Ratios**, Osc2 follows
  Osc1's pitch at a ratio that Tune2 picks: a just-intonation scale from ×1/4 (Tune 0) through ×1 (64) to ×4 (127), for
  example ×3/2 at 81 and ×2 at 93–96. Osc1's Tune, Fine, pitch modulation and Drift carry over to Osc2, and Fine2 still
  applies on top; Osc2's own pitch modulation and Drift do nothing, as on the Argon8. Tune2 still shows a number, as on
  the Argon8. Saved in the patch (bit 5 of +0x27; stock and older patches load as Semitones), NRPN 36:19 (value in
  CC 38). The patched MODALapp has a Tune Mode menu (feature `tune-mode`).
- **Cutoff Scaling** moved from +0x63 to bit 3 of the LFO Syncs' byte (+0x27), leaving +0x63 for Spread.
  It works as before (Filter menu, MIDI). Bit 4 of that byte marks a patch as saved in this layout, and any
  other patch, stock or from an older Iron, is converted when it loads. Patches saved now lose Cutoff Scaling
  on an older Iron or stock Carbon.
- The Argon filters are Argon's algorithms ported to C and run at Carbon's 96 kHz (Classic at 48 kHz).
  Against the Argon8's own filters in emulation, at the same settings: frequency response within
  0.2–0.6 dB RMS from 50 Hz to 10 kHz (up to ~1.4 dB at 10 kHz, where the rates differ), harmonics with
  Distortion within ~1 dB. Argon's own quirks are kept (Morph 127 is 0.986, not 1; Standard's cutoff
  settles slightly low). One isn't: Argon's ladders feed their first half-step the current sample instead
  of the mean they compute, which Iron replaces with Carbon's true 96 kHz sample.
- Their CPU cost is within the range of Carbon's own filters (138k–168k instructions per block, against
  144k for the L modes and 176k for SVF).
- The patched MODALapp has Types 38–45 and a Distortion knob, and reads patch dumps in this layout (features
  `argon-filters` and `dump-layout`).

**Multi (replaces the sequencer).** By default the set also gets a 2-part multitimbral mode. Build with
`--no-multi` to keep the sequencer instead:

```bash
python3 tools/iron.py build --no-multi firmwares/carbon firmwares/cobalt firmwares/argon out/
```

> **Status:** checked in emulation only (2026-10-29), not yet on hardware.

- A multi plays two patches at once: **Patch A** on voices 1–4 (the first DSP) and **Patch B** on voices 5–8
  (the second DSP). Each part has that slave's 4 voices and keeps its patch's Voice Mode: Mono, Poly, Unison 2,
  Unison 4 and Stack 2 and 4 as on one patch (so Stack 2 plays 2 notes at a time, and Stack 4 one), with its
  Glide and Legato. Unison 8 plays as Unison 4.
- **Mode** decides which part plays a note: **Stack** (both), **Key Split** (notes below **Split Note** play
  A, the rest B), **Vel Split** (velocities below **Split Velo** play A, the rest B), **Alternate** (A and B
  take turns).
- The sequencer menu becomes the **Multi** menu: Multi, Part, Patch A, Patch B, Mode, Split Note, Split Velo,
  FX, Arp Part. Patch A/B show the patch number and the start of its name.
- **Arp Part** (Both, A, B) picks the part the arpeggiator plays. With Both it takes every key, as before. With A
  or B it takes only the keys that the mode sends to that part and plays its notes there, while the other
  part's keys play normally (in Stack, a key is arpeggiated on one part and held on the other). With Chord
  Latch on, the other part's keys aren't latched and don't replace the latched chord. Saved with the multi;
  multis saved before it load as Both. Checked in emulation only.
- The arpeggiator's settings (Arp on/off, Octave, Direction, Division, Swing, Gate) come from the Arp Part's
  patch, or from part A with Both, and switching Part doesn't change them. The arp menu always shows and
  edits the settings in use, whichever part is selected; they belong to that patch, so select it to save
  them. Saving the other part keeps its own. Changing Arp Part, or that part's patch, takes the new patch's
  settings, Arp on/off included (switching the arp on or off this way cuts held notes, as the Arp button
  does).
- **Multi** (Off/On) turns the multi on or off; **Play** does the same from anywhere, and its LED is lit
  while the multi is on (Play no longer runs the sequencer). The other
  settings can be changed while it is off and take effect when it is turned on. Turning it off keeps the
  selected part's patch (with your edits and its own FX) as the current patch on all 8 voices; this
  restarts the sound. Turning the multi on or off doesn't change the arpeggiator's status (Load Multi
  still takes it from the patch).
- **Part** (A/B) chooses which part you edit: the screen shows that part's patch, and knob and menu edits
  change only that part. Save a part's edits with Save Patch while it is selected. **Record** (Shift+Play
  on the 8M, which has no Record button) switches between A and B from anywhere. On the 8 and 8X,
  Shift+Play does nothing.
- **FX** (A/B) chooses whose effects you hear. The FX run once, on the mix of both parts, so one patch's
  FX settings apply to the whole multi. Patch Gain is a gain on that mix as well, so it also comes from
  the FX part. The FX menu and Patch Gain always show and edit the values you hear, whichever part is
  selected. FX and Patch Gain edits belong to the FX part's patch: select that part to save them with Save
  Patch. Saving the other part keeps its own FX and Patch Gain. The FX choice is stored in the multi;
  older multis load with A.
- Load Seq, Save Seq and Init Seq become **Load Multi**, **Save Multi** and **Init Multi** (multis 0–98, stored
  in the sequence slots). Old sequences load as the default multi (patches 000 and 001, Stack).
- Loading a multi turns Multi on. Loading any patch turns it off and returns to the normal 8-voice mode.
- While a multi plays, the master-level settings other than the FX and the arpeggiator (Voice Width among
  them) come from the part selected by Part.
- Switching Part doesn't cut the sound: held notes keep playing and the FX and the arpeggiator keep running. Changing Patch A
  or B only restarts that part (and the FX, if it is the FX part). Loading a multi starts from silence.
- Linked Sequence is gone from the patch menu. Patches still keep the setting, but nothing reads it.
- A connected editor gets the multi settings as NRPN 37:0–37:9 (0 Part, 1/2 Patch A high/low 7 bits, 3/4 Patch B,
  5 Mode, 6 Split Note, 7 Split Velo, 8 FX, 9 Multi, 12 Arp Part; value in CC 38), when they change on the panel or with a
  multi load, and when it connects. NRPNs 37:x it sends set them. Numbers Carbon 1.1 doesn't use. They go out
  the way the panel answers the app's state request, so other software on that port sees them too. The app
  sending them to the synth is checked on hardware (2026-10-30); the synth sending them, in emulation only. The
  patched app's Multi panel (`multi`) uses them.

All three components are patched. The tool needs the stock Carbon8 1.1 set and the stock Cobalt8 2.1 set
(the Cobalt algorithms, previews, filter engine, filter curves and names are copied from it) and checks both by SHA-256. It uses only
the standard library. The glue is C (`tools/glue/cobalt_glue.c` for the slave, `multi_master.c` and
`multi_panel.c` for the multi), stored compiled as `.json` next to each source. After editing the C,
regenerate it with `python3 tools/glue/make_glue.py` (needs a clang with the ARM backend, such as Apple's
command-line tools).

### `tools/boot_screen.py`: boot screen name

> **Status:** checked offline only (disassembly and a render of the panel's own fonts), not yet on hardware.

Changes what the panel shows while it boots: the big model name (`CARBON`), the `8`/`8M`/`8X` after it,
and the `v1.1` line under it. It works on a stock set or on a set built by the other tools, for all three
models, and writes a copy of the set with only the panel changed.

```bash
# What a set shows now (drawn in the terminal; --png writes a 4x preview image)
python3 tools/boot_screen.py show out/

# "NOVA" instead of "IRON8"
python3 tools/boot_screen.py build out/ renamed/ --name NOVA --suffix ""

# "IRON8" with "Custom v1.1" underneath
python3 tools/boot_screen.py build out/ renamed/ --subtitle Custom
```

- `--name` replaces the model name, and also the Settings "Version" entry (`NOVA 1.1`) when that
  fits in 13 characters.
- `--suffix` replaces the suffix for every variant. Without it, the unit's own `8`/`8M`/`8X` stays, and
  `--suffix ""` removes it.
- `--subtitle` goes before the version on the small line. The version itself can't be removed.
- Text is printable ASCII. The tool measures it with the firmware's fonts and refuses anything wider than
  the 128-pixel screen. It can be run again on its own output.

### `tools/modalapp_patch_macos.py`: MODALapp that connects to custom firmwares

> **Status:** checked on hardware (2026-10-30): an Argon8M running Iron is listed by the patched copy and
> not by the stock app.

The stock MODALapp doesn't list a Carbon-based firmware running on an 8M or 8X unit, such as Iron or
stock Carbon 1.1 crossflashed to an Argon8M. The firmware completes the app's whole handshake, but its reply
carries the unit's hardware variant (M or X), and the app only knows plain Carbon8 units. The tool writes a
copy of the app that accepts Carbon firmware on all three variants. The stock app isn't changed.

```bash
# Check that the installed app is the known version (MODALapp 3.0, build 51)
python3 tools/modalapp_patch_macos.py check

# For Iron: ~/Applications/MODALapp Custom.app, with every feature below. A synth running Iron shows as
# IRON8 (IRON8M, IRON8X on those units), any other Carbon-based firmware as CARBON8
python3 tools/modalapp_patch_macos.py build

# ...or call Iron something else, or what a set's boot screen says
python3 tools/modalapp_patch_macos.py build --device-name "IRON 8"
python3 tools/modalapp_patch_macos.py build --set iron/

# Leave features out with --no-<feature>, e.g. for an Iron from before 2026-11-04 (no Argon types,
# OscMod, Argon filters or Distortion; Free Run still at patch +0x02)
python3 tools/modalapp_patch_macos.py build --set iron/ --no-dump-layout --no-oscmod

# Only the 8M/8X fix, for stock Carbon 1.1 crossflashed to an Argon8M or Cobalt8X
python3 tools/modalapp_patch_macos.py build --no-cobalt-cores --no-cobalt-filters --no-multi --no-dump-layout --no-oscmod

# Elsewhere, under another name, or replacing an earlier copy
python3 tools/modalapp_patch_macos.py build --out "/Applications/MODALapp Iron.app" --name "MODALapp Iron" --force
```

- The app tells Iron from other firmwares by itself (feature `iron-name`): a patch dump with Iron's layout bit, which
  Iron sends on connecting, makes it show the synth as `IRON8`, or `IRON8M`, `IRON8X` on those units, as on its boot
  screen. Anything else stays `CARBON8` (`CARBON8M`, `CARBON8X`), so the same app works with both. It needs an Iron
  from 2026-11-05 or later; one from 2026-11-04 shows the name from the first patch load, and an older one stays
  `CARBON8`. The tab
  says `CARBON8` for a moment on connecting, as does "Setting up your CARBON8...", until that dump arrives.
- The Carbon editor is rust instead of grey while the tab on show is a synth running Iron (feature `iron-colour`, needs
  `iron-name`), so an Iron stands out from a stock Carbon, as the Argon and Cobalt editors do. The colours go with the
  tab: with an Iron and a stock unit connected, each tab shows its own. `--no-iron-colour` keeps the grey.
- `--device-name` replaces `IRON8` (printable ASCII, up to 32 characters), and the unit's M or X still follows it.
  `--set` takes that name from what
  [`boot_screen.py`](#toolsboot_screenpy-boot-screen-name) put on the set's panel (`IRON` + `8`); the set must be
  Carbon-based, and a suffix left as stock counts as `8`. With `--no-iron-name`, or a feature it needs turned off,
  there's no detection: they name every Carbon-based synth instead, and without them the app says CARBON8.
- Only the displayed name changes. The app still finds the synth by its USB port name (CARBON8), and its
  manual links and firmware update menus still point at Carbon8.
- The features below are all built in unless turned off with `--no-<feature>` (`build -h` lists them), so the
  command stays the same as features are added. Turning off one that others need turns those off too, with a
  note (`--no-cobalt-cores` also leaves out `param-b`, `cobalt-import`, `argon-cores` and `argon-import`). They are for Iron: on a
  firmware without them, the editor offers controls the synth doesn't have.
- `cobalt-cores` makes the Carbon editor follow Iron's Cores 56–95 (Cobalt's 40 oscillators): the Core
  name, the Contour knob's label (Cobalt's Param A name, such as `Shape 1`) and the waveform, which the app draws
  with its own Cobalt renderer. Checked on hardware (2026-10-30). Without `param-b` the waveform is drawn with
  Param B at 0. The editor offers Cores up to 95.
- `cobalt-filters` does the same for Iron's filter Types 34–37 (Reso LP, Balanced LP, Balanced HP, Balanced
  Phase): the Type name and the filter graph, drawn by the app's Cobalt filter graph with Cutoff, Resonance and
  Warp. Checked on hardware (2026-10-30). The editor then offers Types up to 37.
- `param-b` (needs `cobalt-cores`) adds a Param B knob to each oscillator, titled with the Core's Param B
  name (`Spread 1`; `Param B 1` on a Carbon Core). The knob sends NRPN 36:13 / 36:14 and follows the synth's
  Param B, from the panel and from patch loads, and the waveform is drawn with it. The waveforms and Core menus
  move inwards to make room, so the section is a bit tighter. It needs an Iron build with Param B over
  NRPN (`carbon_cobalt.py`, now `iron.py`, from 2026-10-30); with an older one the knobs neither send nor follow anything.
  Checked on hardware (2026-10-30).
- `param-b-mod` (needs `param-b`) adds **Osc1 Param B** and **Osc2 Param B** to the mod slots' Dest menus, after Osc1
  Contour and Osc2 Contour, for every source, and makes `cobalt-import` keep Cobalt's slots on Param B. It needs an
  Iron with destinations 61 and 62 (2026-11-05 or later); with an older one, build with `--no-param-b-mod`.
- `multi` turns the Carbon editor's Sequencer panel into a Multi panel for Iron's multi mode: one menu
  each for Multi (Off/On), Part, Patch A, Patch B (000–499), Mode, Split Note, Split Velo, FX and Arp Part, as on the
  synth's Multi menu. The menus send NRPN 37:0–37:9 and 37:12 and follow the synth's values (panel edits, multi loads,
  and the state it sends on connecting). It needs an Iron set built by an `iron.py` (formerly `carbon_cobalt.py`) that sends the multi
  over NRPN (see its Multi section); with an older set the menus neither send nor follow anything.
  Also:
  - the header's Sequencer button (and the small-screen Seq tab) says Multi, and the header's Linked Seq menu is
    gone, as Iron ignores a patch's Linked Sequence;
  - in the Preset Manager, the Seq list, which holds the multis (named and loaded the way sequences are), says
    Multi. Its Seq Bank button is hidden and its right-click menu (Export / Import) does nothing: Iron
    exchanges the sequencer's data there, not the multis, and an imported sequence would replace the multi in
    its slot.
  - Patch A/B show numbers only, not names. The header's Play and Record buttons aren't changed (on the synth,
    Play turns the multi on or off).

  The glue (`tools/glue/app_multi.c`, compiled as `app_multi.json`) needs more room than the end of `__TEXT`
  has, so the tool adds a code segment (`__IRON`, shared with the Argon features' glue) to the copy. Checked
  offline only (2026-10-30): the copy is signed, launches, and the glue's links are checked by disassembly;
  not yet tried with the synth.
- `cobalt-import` (needs `cobalt-cores`) lets the Preset Manager's Import (and Import Bank from Folder)
  take Cobalt8 patch files (`F0 00 21 07 19 02 …`, 137 bytes) and converts each one to Iron's format
  before it goes to the synth:
  - the model byte becomes Carbon's (`0x19` → `0x1D`);
  - Osc1/Osc2 Alg 0–39 become Cores 56–95, the same oscillators;
  - Param B moves from Cobalt's +0x09/+0x0A to Iron's +0x66/+0x67;
  - Mix becomes the two oscillator Levels. Cobalt crossfades between the oscillators, Carbon adds them at their
    own Levels, so the louder oscillator gets full Level and the other keeps Cobalt's ratio to it, through
    Carbon's Level curve. A centred Mix gives both full Level; Mix 0 gives Osc1 alone. XMod and XCore are set to
    0 (a plain sum);
  - the filter Type is renumbered (Reso LP and the Balanced types are Iron's 34–37; SVF and the 25 L modes
    are Carbon's own). Morph is Warp, the same byte. Cutoff Scaling Legacy becomes Relative;
  - LFOs: Rate (free and synced) and Sync already mean the same on both. Each Cobalt waveform (sine, triangle,
    square, ramp up, ramp down and its two S&H) becomes the Carbon Shape that draws the same waveform at
    Transform 0 (Sine-Saw, Tri Vari, Sqr Leaky, Ramp> Shaped, Ramp< Shaped, S+H Ramped, S+H Slewed), and every
    Transform is set to 0. The Modes (Retrig/Free/Sngl) move into Carbon's packed Mode byte;
  - mod matrix: the destinations from Filter Cutoff on move up 3 places (Carbon has the three LFO Transforms
    before them). Osc1/Osc2 B become Iron's Osc1/Osc2 Param B, in the same slot with the same source and depth
    (cleared with `--no-param-b-mod`). Osc Mix becomes Osc2 Level, plus Osc1 Level with the opposite depth in a free
    slot when there is one, so the modulation still shifts the balance. Patches with all eight slots in use have no
    free slot, and then only Osc2 Level moves.

  - with `dump-layout`, Cobalt's Free Run goes to bit 6 of XCore's byte, where Iron now keeps it, and
    Distortion is 0.

  With `dump-layout`, every imported patch is saved in Iron's layout, with Cutoff Scaling in +0x27 and its
  layout bit set. A Carbon file gets the conversion the synth would otherwise do when the patch is loaded, so it
  sounds the same; a file already in Iron's layout, such as an export from this app, is left alone. The converter
  is C glue (`tools/glue/app_import.c`, compiled as `app_import.json`) in the `__IRON` segment. The value
  mappings were read from the firmwares (see NOTES.md, "Patch files and their model"). Not yet tried with the
  synth: see "Argon patch import" there for what was checked.
- `argon-import` (needs `cobalt-import`, `oscmod`, `argon-filters`, `spread` and `tune-mode`) does the same for
  Argon8 patch files (`F0 00 21 07 18 02 …`):
  - the two oscillators swap, because Argon's OscMod changes Osc1 and Iron's XCore changes Osc2. Argon's Osc1 is
    Iron's Osc2 everywhere: Bank, Wave, WavMod, Tune, Fine, and the mod destinations;
  - Banks become types 96–131, and Osc2's PWM and noises 132–135. Wave is Contour, WavMod is Param B;
  - Osc Mode becomes XCore: Phase Mod 6, Ring Mod and Amp Mod 0, Hard Sync 7, Wind Sync 8, Shaper 9, Inverter 10,
    Sync RM 11, with the OscMod amount as XMod. A Phase Mod patch with no amount and no modulation of it gets
    XCore 0, the same plain sum for less of the slave's time;
  - Mix becomes the two Levels at the crossfade's own gains, so a patch keeps its balance and its loudness. Spread,
    Osc2 Tune Mode, Distortion, Free Run, Vintage and Voice Width go to Iron's places;
  - the filter is Type 38–45, with Morph as Warp. AEG Amount moves to Carbon's scale;
  - the LFOs: each Rate moves to the value with the same Hz. LFO2's Rate 0–63 covers the whole range on Argon, so
    it's doubled when synced. Argon's continuous Shape becomes the closest Carbon Shape and Transform;
  - mod sources move up past LFO3, the destinations are renumbered and swapped, and Osc Mix becomes the two Levels
    as for Cobalt.

  Some of an Argon patch has no equivalent on Iron:
  - LFO2 Rate 64 and above follows the note, up to audio rate (f/128 … f*2.5). Iron's LFOs stop at 18 Hz and
    don't follow the note, so these are taken at middle C, and most become Iron's fastest rate;
  - LFO1 and LFO2 faster than 18 Hz play at 18 Hz;
  - a Retrig LFO starts a quarter cycle apart from Argon's on a sine, as Carbon's waves start at their lowest point;
  - Osc Mix on a full mod matrix keeps only the Osc1 Level half;
  - mod pairs Iron's panel doesn't allow are cleared (LFO1 > LFO1 Rate, LFO2 > LFO2 Rate, LFO1 or MEG > LFO2 Shape,
    MEG > FEG Amount, LFO2 > Voice Glide: 43 slots over 1,213 patches);
  - an AEG Amount below 0 inverts the envelope on Argon, which Carbon can't: it becomes the full amount;
  - in Ratios, Tune sums past ±24 semitones lose an octave, and the tritone's interval is 20 cents out.
- `dump-layout` reads patch dumps (`1D 02`: the synth's edit buffer on connecting and after every patch
  load) in Iron's layout from 2026-11-04: Distortion at +0x02, and in XCore's byte (+0x65) Free Run (bit 6)
  and bit 7 of each oscillator's type (bits 4 / 5), and Cutoff Scaling in the LFO Syncs' byte (+0x27 bit 3).
  Without it, the editor would show Free Run on whenever
  Distortion isn't 0, never show the real Free Run, give XCore values above 11, and show a type above 127 as
  its low 7 bits. Leave it out (`--no-dump-layout`) for an older Iron or stock Carbon, which keep Free Run at
  +0x02; that also leaves out `argon-cores` and `argon-filters`.
- `argon-cores` (needs `cobalt-cores`, `param-b` and `dump-layout`) makes the editor follow Iron's types
  96–135: Argon's 36 wavetable banks (VA … Retro 2), then PWM, Clocked Noise, Sine Noise and Square Noise.
  The Core menus list them under Iron's names and the Contour knob is titled `Wave`. On the banks and Square
  Noise, where Param B picks a WavMod, a `WavMod` menu with Argon's 33 WavMod names (Off, Derez 1 … Sign Sub)
  takes the Param B knob's place. It sends Param B (the lowest value that picks that WavMod) and follows the
  synth's Param B. The waveform is drawn by the app's own Argon renderer: the bank's wave at the
  Wave position, with the WavMod picked by Param B (0–127 over Argon's 33). PWM and the noises use the
  renderer's PWM and noise drawings. Types above 127 go out and come in as NRPN 36:15 / 36:16, as Iron sends
  them; 0–127 stay on CC 62 / 63.
- `oscmod` names XCore 6–11, Argon's OscMod modes: Phase Mod, Hard Sync, Wind Sync, Poly Shaper, Inverter
  and Sync RM. XCore was already sent and received whole, so nothing else changes.
- `argon-filters` (needs `cobalt-filters` and `dump-layout`) adds filter Types 38–45 (Standard, Standard
  Notch, Classic, Classic Notch, Ladder, Ladder Hybrid, Ladder Phaser, Sallen-Key) and a **Distortion** knob
  beside Cutoff (NRPN 36:17 both ways, also set from patch dumps). **Distortion** also joins the mod slots'
  Dest menus after Warp, for every source. For Types 38–45 the filter graph is the
  one from the app's Argon editor, laid over the Carbon graph and drawn with Cutoff, Resonance and Warp
  (Argon's Morph), in the Carbon graph's line colour. It follows the Cutoff, Resonance and Warp knobs; clicks on it go to the Carbon graph
  beneath, as on the other Types. To make room, the Type and Cutoff
  Scaling menus share the row under the graph.
- `spread` (needs `argon-cores`) adds a **Spread** knob above XMod (NRPN 36:18 both ways, also set from patch
  dumps): the Argon editor's own knob, showing a number up to 63 and then the interval names, as on the panel.
  **Osc Spread** joins the mod slots' Dest menus after Osc XMod, for every source. On the desktop layout the
  Free button moves to the corner under the section's title to make room.
- `tune-mode` (needs `argon-cores`) adds an Osc2 **Tune Mode** menu, Semitones or Ratios, on Osc2's side
  (NRPN 36:19 both ways, also set from patch dumps).

  Both follow the synth on connecting, on a patch load and when you change them. Types above 127 and Osc1's Param B
  are right on connecting too. All of that needs an Iron set from 2026-11-05 on: with an older one, Spread and Tune
  Mode show 0 and Semitones on connecting, until a patch is loaded or they're changed.

  The glue for these features is `tools/glue/app_argon.c` (compiled as `app_argon.json`), in the
  added segment. Checked offline only (2026-11-04): the copy builds and is signed, and in an emulator, with
  the app functions it calls stubbed, the new code sends and decodes the NRPNs above, decodes a patch dump
  in Iron's layout, builds the name lists (136 types, 12 XCores, 46 filter Types), picks the waveform modes
  and the Param B titles, shows the WavMod menus in place of the knob and maps them to Param B, and creates,
  lays out, feeds and deletes the Distortion knob and the Argon graph. Not yet
  launched or tried with the synth, so how the knob, the moved menus and the Argon graph look in the
  Carbon editor isn't checked.

- The stock app is found in `/Applications` by its bundle identifier, or given with `--app`. The tool checks it
  by version and by the SHA-256 of its arm64 code.
- The copy is Apple Silicon only (the Intel slice is dropped), signed ad hoc, and has its own bundle identifier
  (`com.modalelectronics-wt.modalapp.custom`). It keeps its own settings and sandbox container, so patches and
  files saved in the stock app aren't visible from it, and App Store updates don't overwrite it.
- After the App Store updates MODALapp, the tool refuses the new version until it's ported.
- Apart from these features, the app's editor is unchanged.

## Flashing a built set

Flash with crossflash-8's flasher. It sends whatever set is in the directory, provided the set's model
byte matches what the unit's bootloader reports:

```bash
# 1. Power the synth on while holding SHIFT/INIT (screen: "UPDATE / waiting for MODALapp connection")
# 2. From the crossflash-8 checkout:
python3 -m crossflash8.flash_alsa --dir /path/to/all8/out --pace-ms 20
```

It takes about 3½ minutes. To go back to stock, repeat with your unmodified firmware directory. The
bootloader is never written, so an interrupted or bad flash can be recovered the same way. See
crossflash-8's `docs/USING.md` for setup, troubleshooting, and the macOS/Windows `flash_mido` backend.
Modifying and flashing firmware is at your own risk.
