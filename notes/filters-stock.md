# The stock filters of all three models

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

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

**Porting notes.**
- Every engine on both sides is a **leaf function**: no calls, about 25 RAM globals, 2–4 flash tables. So
  transplanting one as a binary is realistic: copy the code into free slave flash, rewrite its literal pool and
  give it its own state RAM. The 4 Argon float engines use the same 27 globals, and the 3 Cobalt engines the same
  ~25, so one mapping table covers a family.
- The globals are the same things on both sides (the firmwares compile the same cutoff/keytrack/mod code; the
  polynomial and its constants are identical). What differs is their type: **Argon's per-sample mod-matrix
  buffers are int16** (0x20405B50/0x20407B50/0x20409B50, read with `ldrsh` and Q15 saturation), while
  **Cobalt's and Carbon's are float**.
- Rate-dependent data: the cutoff table (use the host's own, same shape) and a handful of 1/fs constants and
  smoothing poles. The mix table, the FIR decimator and the vintage table don't depend on the rate.
- Argon's Standard and Classic are Q15 code wrapped around its int16 voice path and int16 coefficient tables, so
  Iron reimplements Argon's filters in C ("Argon filters on Iron"). Cobalt's Reso LP/Balanced engine is
  transplanted as a binary (next section).

## Argon filters compared with Carbon and Cobalt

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

A trap: Carbon's 96 kHz test input has to be made with a windowed-sinc interpolator, with the impulse inside the
buffer. FFT zero-padding wraps part of an impulse's pre-ringing to the end of the buffer, which made every
Carbon-side response 2–3 dB too low and gave steep high-passes a false low-frequency floor.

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
