# Carbon's oscillator stage and the Cobalt oscillators on it

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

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

On Iron the per-voice part of step 3 runs in `block_glue.c`, bit for bit the same (`slave-cpu.md`, "The block
function's loops, rebuilt"); what follows describes the stock code it copies.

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

**Cobalt 2.1 for comparison.** The voice function is 0x439774. It calls `alg(out[128], voice_state, osc)` through
the 40-case switch at 0x439490 for each oscillator, then crossfades `o1 + mix·(o2 − o1)` with Mix +0x08 (≥ 0x7E →
1.0) plus mod. There's no cross-mod stage. Its algorithms loop exactly 128 samples at 48 kHz, read Param A and B
themselves from the patch (+0x06/+0x07, +0x09/+0x0A) and keep 0x290 bytes of state per voice. How Iron hosts them
is the next section.

## Cobalt oscillators on Carbon (`tools/iron.py`)

Status: works on hardware (an Argon8 crossflashed to Carbon). Types 56–95 = Cobalt algorithms 0–39; Param B per
oscillator at +0x66 (ID **0xB4**) / +0x67 (ID **0xB7**).

**Free parameter IDs.** A new 8-bit ID has to fall to the default case in the panel records, the master setter
(0x431844 table), the slave setter (0x42972E), the slave CC handler's special IDs (0x42B69C: 0x01, 0x0B,
0x74–0x78, 0x7F, 0xAC–0xAF, 0xBE, 0xBF) and the master's generic CC handler (0x44027C, a `tbh` on ID), which
special-cases 0x00, 0x01, 0x0B, 0x74–0x7D, 0x7F, 0x96, 0xAB–0xB0, 0xB3, 0xB5, 0xB8, 0xBD and 0xC0. In stock Carbon
that left 0x04, 0x08, 0x0A, 0x41, 0x42, 0x4A, 0x61, 0x7A, 0x7E, 0xB4 and 0xC1; Iron uses 0xB4 and 0xC1, and IDs
below 0x80 are also MIDI CCs. IDs above 0xC6 are past the end of every switch (Iron: 0xD0–0xD9 multi, 0xDA / 0xDB
type bit 7). The generic path calls setter(id, val, 0) and then forwards the CC to both slave links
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
  Carbon's formula above, B from +0x66/+0x67, increments from state +0x10. The six RM algorithms (23–28) are the
  exception, see "Param A in the RM algorithms" below. It detects Carbon's note-on reset
  with a marker (it writes 0.5 to state word 0 after each call), runs the algorithm, clips to ±2, and
  upsamples with an 8-tap halfband (4 a side; within 0.02 dB to 15 kHz, −0.5 dB at 18 kHz, −1.5 dB at 20 kHz; images
  under −55 dB up to 15 kHz; still 8 input samples of delay. See `slave-cpu.md`, "The oscillators' upsampler").
- Hooks: dispatcher 0x41A164 (Core ≥ 56 → glue), Core loader 0x411DE0 (Cores ≥ 56 only store the Core
  and set 0x2040004C[osc]), setter entry 0x429720 (0xB4/0xB7 → +0x66/+0x67), Core clamps 0x42A1AC/0x42A1CC
  (55 → 127: the byte holds the type's low 7 bits), offset → ID table +0x66 = 0xB4. Code at 0x470000, tables 0x493000, glue 0x4A1000.
- Checked: all 40 algorithms × 2 oscillators through the patched dispatcher match stock Cobalt bit for bit
  (even samples) and the reference interpolation within 1e-5 (odd samples). Carbon Cores 0–55 render
  identically to stock. Contour mod path, note-on reset and patch load work.
- **Param A in the RM algorithms** (23–28, 0x4319E8 for RM Saw). They read RM Coarse from the patch byte:
  `A >> 3` picks one of 16 ratios (0x450178: 0.125 … 4), and RM Fine (B / 127, with its modulation) moves from that
  ratio to the next. Param A's modulation never reaches the index: with A's flag on, the ratio is multiplied by the
  exponential table 0x449CE8 read at `0.5 + 0.5·(ctrl + modA + clamp01(1 − ctrl)·modB)`, without A in the sum (a
  bend of the modulator's pitch). So an A that arrives through the mod input with patch A = 0, as the other
  algorithms get it, leaves Coarse at 0.125 and turns the Contour into that bend. For these six the glue
  (`param_a_rm`) writes the Contour byte +0x06/+0x07 to the view's patch, and sets A's flag only when Carbon's
  Contour modulation is on or XCore 5 is writing osc 2's contour array; the sum above (plus what XCore 5 added to
  the Contour) goes into the slot's audio input, its control and B inputs staying zero. The other 34 take A
  through the mod input unchanged: on stock Cobalt's own code, patch byte against mod input, static and with
  control, A and B modulation, they agree within 0.02 (relative RMS), except Reverse (0.18 with an LFO), Metal
  (0.10), FM Saw/Squ Squ (0.10) and Chaos (0.07), and PWM Tri Sqr at A = 127 (0.10); the Saw and Squ ones are edge
  timing from the algorithms' own smoothing of A (0.999 per sample, which the mod path skips).
  Checked in emulation only: Iron's block function against the stock algorithm for RM, static, relative residual
  0.0 for all six (before: 2–10); the dispatcher with Carbon's mod inputs against the stock algorithm with the
  same modulation, 5 cases × both oscillators, 0.000 (the mod-input path: 1.2–1.7); the other 34 algorithms
  bit-identical to the build before, modulated or not.
- Cost (emulated instructions per render call, glue included): Cobalt mean 17.9k, max 25.7k (Spread Sqr);
  Carbon Cores mean 13.7k, max 19.5k. Real cycle headroom is unknown.
- Stock Cobalt behaviour kept: Fold Tri emits ~−3900 on the first sample after a phase reset, FM Squ/Tri Squ
  ~1e6 for 4 samples at B 127. The ±2 clip covers these.
- **RAM that Carbon's startup doesn't clear.** Carbon's reset handler doesn't zero RAM above its own `.bss`, and
  at power-on it is random. The glue sets up its view on first use, keyed on `cv_magic`, which must be
  `static volatile uint32_t`: clang compiled a plain static (only ever assigned MAGIC) as a one-byte flag, the
  view was never set up on hardware, and the first Cobalt type took a BusFault. The slave has no fault handler
  (HardFault is `bkpt`), so the sound engine stops for good. **Any state in RAM that Carbon's startup doesn't
  clear must be keyed on a volatile magic word, and emulator tests should start from random RAM.**
- Finding a slave fault on hardware: a diagnostic build can replace the fault vectors (3–6) with handlers that
  record the stacked frame and CFSR/BFAR to RAM that survives a reset, and play the record back as beeps, with a
  parameter choosing the word. Things that turned out not to matter: DMA (one XDMAC channel, audio buffer
  0x2045F000 only), MPU/cache attributes (RAM 0x20400000–0x2045FFFF is write-back, D-cache invalidated only at
  boot) and stack depth (a full audio block on a Cobalt type needs ≤ 5.4 KB of the 8 KB stack, against 4.8 KB for
  Carbon). Carbon and Cobalt slaves have identical MPU/cache/vector setup.

**Master (Carbon 1.1).**
- Setter table entry 0xB4 → stub storing +0x66; Core clamps 0x4305CA/0x430606 → 127; offset → ID +0x66 = 0xB4.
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
  RAM, the previews match the zeroed-RAM output (414 cases, two calls each).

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
  menu; Cobalt's Param A and Param B records are `04 03` too. Iron's Param B
  records are `04 03` as well.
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
- Patch+Contour1/2 → Param B:
  the Contour1 (knob 2, 0x4362A4) and Contour2 (knob 5, 0x43639E) cases begin `ldr r3,=UI ; ldr r3,[r3]`,
  as the Level cases do (their shift layer is Core); stock has no Patch+Contour case. The tool replaces those
  two instructions with a `b.w` to a stub. If UI+0xD is set, the stub loads +0x66/+0x67, sets 0x200074D2, max 127, ID 0xB4/0xB7 → 0x435EA4. Otherwise it redoes the two
  loads and returns. The mod-destination table 0x444364 has 127 (none) for 0xB4/0xB7, as for Free Run.
- Checked in unicorn, both builds: record changes send the stock wave requests (Param B 1 like Contour1, 2 like
  Contour2); Patch+Contour1/2 edit +0x66/+0x67 (clamped 0–127), send 0xB4/0xB7 and set 0x200074D2; encoder edits
  of records 265/266 go through 0x42CDD0 as a Core edit does; without Patch, Contour1/2 and Core (shift) behave
  as stock. Not checked end to end: the panel ↔ master preview loop with a Param B change.
- Patch+Warp → Distortion: the Warp case (knob 18, 0x43627C: `ldr r3,=patch ; movs r0,#0x7f ;
  ldrb.w r9,[r3,#0x17] ; mov.w r10,#0x21 ; b 0x435EA4`) has no shift or Patch layer. The tool replaces its
  first two instructions with a `b.w` to a stub: with UI+0xD set it loads +0x02, sets 0x200074D2, max 127,
  ID 0xC1 → 0x435EA4; otherwise it redoes them and returns to 0x436280. The mod-destination table 0x444364
  has 59 for 0xC1 (Distortion is mod destination 59), so Patch+Warp while
  assigning a source assigns Distortion (see "Distortion as a mod destination").
- MIDI (`iron.py` panel step 7, checked on hardware): MIDI out 0x42542C(ch, id, val, flags)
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
  probably the polychain partner. [0x200074EA] is normally 0: it isn't an editor-session flag. The app gets parameters from 0x42542C's flag-1 output (0x415784, gated by [0x2000A3A4])
  whether or not the table has them: with [0x200074EA] clear, 0x42542C falls through to it for flags 3, which
  is how Param B from the panel reached the app. The tool sets 0xB4/0xB7 in the table anyway, so Param B is
  forwarded like the stock parameters.
