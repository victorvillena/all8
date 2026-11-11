# Argon's oscillators and their port to Iron

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Argon oscillators compared with Carbon and Cobalt

Which of Argon's oscillators already exist on Carbon or Cobalt, and how Argon's engine works.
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

**What Carbon and Cobalt already had.** Only fragments:
- the VA bank's four shapes (Carbon's waves 0–3; Cobalt's VA Sweep passes through sine, tri and saw);
- WavMod 13 Tri Fold: Carbon's Fold family is the same formula, `|g·x − 3 − 4·floor((g·x − 1)/4)| − 1`, with g
  from Contour instead of 2.5 (Fold Tri at Contour 19 = Tri Fold within 0.5%);
- WavMod 1–3 Derez: the same idea in Carbon's Derez family (Argon holds 128 / 64 / 32 steps, raw; Carbon 2–2047
  steps from Contour, BLEP anti-aliased);
- Ring Mod and Amp Mod: XCore 0 with the oscillators swapped (see "Argon OscMod vs Carbon XCore");
- Clocked Noise: the same sample-and-hold design, clock `1/(150·k + 1)` per sample, with k = (Osc2 Wave)² on
  Argon and Contour³ on Carbon, and another random source (Carbon and Cobalt share an LCG, ×0xB5F99 + 0xF75).

None of Argon's 60 stored waves, its other 35 banks, its other WavMods or its other two-oscillator modes exist
on Carbon or Cobalt, so Iron copies Argon's code and tables. Carbon's own wavetable playback has the same shape
(a 1024-float wave → int16 mips, 5 slots per oscillator).

## Argon's wavetable reader and builder (slave 3.2)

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

**Why Iron stores the levels as it does.** Argon waves in several layouts, against Argon's builder (emulated) and
a model of its reader at 44.1 kHz: notes 24–108 every 6 semitones, all 36 × 5 waves, plus 6 banks × 11 WavMods.
Metric: in-band (< 20 kHz) harmonic magnitudes, gain-matched relative error in dB.

| candidate | result |
|---|---|
| Carbon's own Core reader (Argon wave in place of wave 41, Core 33 PM WT 1 at Contour 0, through 0x41A130) | close at low notes; worst −16 to −6 dB at notes 48–84 and −5 to −0 dB above; brighter and more aliasing up high |
| Carbon's builder + Argon's reader | worst −24 to −0 dB from note 54 up (the builder quirks above matter at high notes) |
| **Argon's builder, levels stored in Carbon's 10 KB slot** (L0 = L1 = L2 at 1024, L3–L10 decimated 2:1 to 512; exact, content ≤ 256 harmonics) | median −46 to −93 dB. Worst −14 dB at note 36 (C2), −17 to −39 dB at notes 30–60: linear interpolation on the 512-sample level 3–6 softens the top harmonics of low notes, up to 24% lower spectral centroid on the brightest waves |
| same, L3–L4 kept at 1024 (12 KB per wave, 120 KB) | identical to Argon up to note 48; worst −39 dB above |
| same, L3–L5 kept at 1024 (13 KB per wave, 130 KB) | identical up to note 60; worst −45 dB above |
| Argon's tables played at 96 kHz instead of 44.1 kHz | worst −44 dB (low notes), below −58 dB from note 42 up |

So Iron keeps Argon's builder, stores levels 0–4 at 1024 samples and 5–10 at 512 (12 KB per wave), and runs the
reader at 96 kHz with increments f / 96000.

## Argon oscillators on Carbon (`tools/iron.py`)

Status: checked in emulation (unicorn); no hardware result is recorded for the sound of these types. Types
96–131 = Argon banks 0–35, with Contour = Wave and Param B = WavMod (`B·33 >> 7`, 0–32). Types 132–135 = PWM,
Clocked, Sine and Square Noise (see "Argon PWM and noises" below); all three MCUs clamp to 135. The OscMod modes
are XCore 6–11 (see "Argon OscMod on Iron") and there is Spread ("Argon Spread on Iron"). `iron.py build` takes
the Argon8 3.2 directory as well as Carbon's and Cobalt's.

**Slave.**
- Copied from the Argon 3.2 slave: code 0x412E40–0x41AC10 and 0x44A744–0x44D210 (the bank renderer 0x419228,
  WavMod 0x414038 and builder 0x41AA48 with everything they call: 154 functions, traced by recursive descent
  over branches, `tbb`/`tbh` tables and code pointers in literal pools), data 0x457BEC–0x49648C (their tables,
  the 60 stored waves, the FFT instance 0x49366C and its twiddle/bit-reversal tables, whose two pointers are
  relocated too), and bank 0x1B's samples from the `.data` image (RAM 0x204005E8–0x20402DEC, never written).
  All at the same address mod 16, from 0x4AA000 (the glue's text before it, 8 KB)
  to 0x4F5A00; the OscMod glue and the Argon filters follow.
- Literals: 359 words in the copied code point into these ranges or into the code's RAM (builder spectrum
  0x20403920, complex buffer 0x2040A17C, wave buffer 0x2040C9C0, WavMod scratch 0x2040DA78, mode per osc
  0x2040A0D4, mapped to 0x20431AB0+). A by-value scan over the copies finds exactly the traced set plus two
  chance matches (0x414074 in WavMod's `tbh` table, 0x44BB8C in an untraced pool), which the tool skips.
  The `.data` level pointers 0x2040058C/0x204005BC are read only by the two builder outputs replaced below.
- The builder calls `0x41A99C(len, cbuf, osc, wave, level)` per level (IFFT, normalize, `imag · 32500` →
  int16) and `0x41A8F4(len, osc, wave)` for its fixed-wave fallback; their literals (0x41AC00, 0x41AC08) point
  at the glue's `ar_level` / `ar_fixed`, which keep level 0 (= 1 = 2), 3, 4 at 1024 samples and every second
  sample of 5–10 (12 KB per wave). Levels 1, 2 and 11 skip the IFFT. 8 wave slots live in the glue's `.bss`
  (0x20445000), 2 in the part of Carbon's mip pool it never uses
  (see "Argon Spread on Iron").
- Glue `tools/glue/argon_glue.c`: `ar_set_core` (Core loader hook) adds the type's bit 7, stores types
  56–135 and builds the tables when the bank or WavMod changed (Square Noise: bank 0x7E); `ar_setter` (setter hook) takes 0xB4/0xB7
  (Param B; a WavMod change sets the osc's reload flag 0x20406F57/58, so the main loop calls the loader
  again), 0xDA/0xDB (bit 7) and 0xC6 (XCore: bits 4–5 kept here, the stock setter gets bits 0–3);
  `argon_render` (dispatcher, types ≥ 96) is Argon's reader at 96 kHz (Wave position: see
  "Argon OscMod on Iron"; 32-bit phase in state word 0, so
  Carbon's note-on reset applies). While a build runs the osc renders silence. Core clamps 0x42A1AC/CC → 127.
- Checked: all 36 banks (WavMod off) and 5 banks × 6 WavMods (incl. Simplify 9/10 and 32): every stored level
  equals Argon's builder output bit for bit (330 waves). Rendering through 0x41A130 matches a numpy model of the
  reader. Build: 5.6–7.2 M instructions, 504 bytes of stack (it runs in the main loop); render: 23.3 k
  instructions per block (Cobalt mean 17.9 k, max 25.7 k).

**Master** (`tools/glue/argon_master.c`). Hook on the panel parameter receive 0x44027C (the multi glue's
hook chains onto it): 0xDA/0xDB set +0x65 bit 4/5 and go to both slave links through 0x42AF48 (so in a multi
only to the edited part's slave: the IDs are in the multi's patch-ID bitmap); 0xC6 gets the edit buffer's
bits added before the stock setter stores it and forwards it. XCore setter clamp 0x430642 → stub that clamps
bits 0–3 (to 11) and keeps bits 4–6. Core clamps → 127. Preview hook: the type gets bit 7 from +0x65; types
96–131 use Argon's panel preview table (0x44AAA8, 23 KB copied), crossfaded `(a·(32−f) + b·f + 16) >> 5`
with c = Contour >> 5. That table uses the master's byte convention (31 = zero, 0–63; a square is 63 then 0).
Checked: Carbon/Cobalt previews unchanged, all 360 Argon cases correct, the ID paths in both builds. Types
132–135: see "Argon PWM and noises".
- WavMod on the preview: with Param B's WavMod (`B·33 >> 7`) ≠ 0, both crossfaded waves first go
  through Argon's panel WavMod `wavmod(float *pts, 128, mode)` (Argon panel 0x418AA0, code 0x4176E8–0x418D8C:
  it and its 23 mode functions, reached through code pointers in its literal pools; 51 literal words, the same
  set by a value scan as by recursive descent). Points in as `(63 − b)·(1/31.5) − 1` (one `vfma`) and out as
  `trunc((x + 1)·0.5·63)`, clamped 0–63, b = 63 − that: the Argon panel's draw code 0x41F138–0x41F2F6. Data: a
  1024-float half sine 0x446518 and sine 0x451600, scratch 0x2000B92C (one copy of the points) → master RAM
  0x2045300C, points 0x20453210. It calls libgcc's f2d/dmul/ddiv/d2f through literals; Carbon's master has that
  whole span (Argon 0x43BE64–0x43C85A) byte for byte at 0x446078, so the literals point there. Its one libm call
  (0x4391A4, newlib **tan**, soft double) is only from Simplify (modes 9/10, `tan(fc·π/44100)` with fc 3200 /
  1600, the one-pole coefficient); the glue's `am_tan` returns newlib's exact results for those two arguments
  (checked: math.tan gives the same bits). The glue is built for the M7 FPU (`argon_master.c`). This part costs
  14 KB of flash. Checked in unicorn against the Argon panel's own WavMod run on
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
  0x4363C4) 135. Names: Argon's bank names (checked against its panel
  strings); Contour titled Wave, Param B titled WavMod; value text of records 265/266 on types 96–131 and
  135 shows the WavMod name (hook on 0x41BB4C, chained with the multi's).
- Checked: queue split, setter split, patch receive (+0x31 = 2, +0x65 = 0x13 → type 130, XCore 3), encoder
  on record 9 from 126 to 131 and back (no wrap, the encoder clamps to the record's unsigned max), names,
  NRPN in/out, MIDI out, with and without multi. No panel readers of +0x31/+0x32 use `ldrsb`.
- Hooks on one function are chained by the tool's `hook(..., hooked)`: a later hook's "original" is the
  earlier hook's glue function.

### Argon PWM and noises (types 132–135)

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
- Panel: names from Argon's panel strings (the name block runs to 0x44A036), Contour titled Wave, Param B
  titled WavMod on Square Noise and Param B on the other three.

Checked (unicorn):
- `argon_x2.h` compiled on the host, at 44.1 kHz with voice 0's noise stream, against Argon's own Ring Mod
  renderers run on the Argon slave image (osc 1 silent, OscMod 0, Wave smoother set to pass its input): PWM,
  Clocked, Sine and Square Noise, Wave 0–127, 55 Hz–9 kHz: every sample within 1 of Argon's int16.
- The Iron slave renders types 132–135 equal to a host model of the 96 kHz loop to 5e-9; Square Noise's tables
  equal Argon's builder for bank 0x7E. Clocked Noise changes value as often per second as Argon's.
- Cost per block (incl. dispatcher): PWM 15.3 k, Clocked 8.9 k, Sine 23.9 k, Square 30.4 k instructions (bank
  23.9 k, Carbon's Cores up to 19.7 k, Cobalt up to 25.7 k). Square Noise is the heaviest type in Iron. Building
  its tables: 1.7 M instructions.
