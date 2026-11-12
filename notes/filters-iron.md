# Cobalt and Argon filters on Iron

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Cobalt filters on Carbon (`tools/iron.py`)

Status: checked in emulation (unicorn), not yet on hardware. Carbon Types 34–37 = Cobalt types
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

## Argon filters on Iron (types 38–45, `tools/glue/argon_filter.c`)

Status: checked in emulation (unicorn) only, not on hardware.

**Types and controls.**
- 38 Standard, 39 Standard Notch, 40 Classic, 41 Classic Notch, 42 Ladder, 43 Ladder Hybrid,
  44 Ladder Phaser, 45 Sallen-Key (Argon types 0–7).
- Warp is Argon's Morph (titled "Morph": the panel's `type − 8 ≤ 24` test already gives that).
- Distortion is new: ID 0xC1, patch +0x02, NRPN 36:17, Filter menu after Warp.
- Free Run moved to bit 6 of +0x65 to free +0x02 (below).

**Slave.**
- The glue (9.5 KB) sits after the OscMod glue, then Argon's tables (8, 2.7 KB). Its .bss (2 KB) is at
  0x204444C0 (see the RAM table in "Argon Spread on Iron").
- The filter dispatch literal (types > 7) points at `af_filter_block`. Types below 38 go on to
  `cobalt_filter_block` and from there to Carbon's wrapper. Type clamp 45.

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
  - Both note-on loads of +0x02 become `bl`s to stubs reading `ar_free_run`: 0x41EAB6 (`ldrb r5,[r5,#2]`, a note
    on an idle voice) and 0x41ED8C (`ldrb r3,[r4,#2] ; cmp r3,#0`, after a steal fade). See `patch-storage.md`,
    "Free Run on the slave's two note-on paths".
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
    layout bit of "Iron's patch layout". It is changed in place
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
- *Checked* in unicorn, both builds: setters, forwarding, getters, patch apply and patch receive, the note-on
  reset, the encoder on Free Run, XCore and Distortion, NRPN 36:17 in and out. Not checked: the whole chain on
  hardware.

**Panel graph.** Argon's renderers 0x41AB28–0x41B9DC (types 0/2/7, 1/3, 4, 5, 6) are copied with
30 literals relocated:

| Argon | Carbon |
|---|---|
| patch 0x2000E3A8 | 0x2000D528 |
| cutoff table 0x449704 | 0x4467C4 (identical) |
| graph buffer 0x200076E3 | 0x2000773F |
| f2d / dmul / d2f helpers | Carbon's identical copies |

Sallen-Key's `cmp r0,#7` (0x41AB52) becomes 45. Type names come from Argon's panel strings. The graph
and name stubs cover 34–45.

**Limits.**
- The patched MODALapp has types 38–45 and Distortion and reads dumps in this layout (`argon-filters`,
  `dump-layout`, see "Carbon editor: Iron's Argon features"); checked offline only.
- An Iron patch from before the layout bit, saved with Free Run off and Distortion exactly 1, loads as Free Run on, Distortion 0.
