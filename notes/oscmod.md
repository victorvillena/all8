# Argon OscMod and Carbon XCore

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Argon OscMod vs Carbon XCore

What Argon's 8 OscMod modes do, and which of them Carbon's XCore already gives. Source: the Ghidra decompiles of
Argon's wavetable renderers (table in "Argon's oscillator engine"), checked in unicorn where marked.

**Argon's parameters.** Mode = Osc Mode (patch +0x0B, ID 0x15, 0–112) >> 4, per voice +0x470. Amount = OscMod
(+0x09, ID 0x13) << 8, 0x7FFF from 124 (`> 0x7B0C`), smoothed into +0x448, plus the mod matrix. Every renderer
ends `out = o1' + Mix·(o2 − o1')` (Mix 0..0xFFFF): only **osc 1** is changed (o1'), osc 2 is mixed in plain.
Each oscillator is two sub-oscillators (Spread); with Spread 0 they're equal, so below o1 = osc 1, o2 = osc 2,
both −1..1, m = Amount / 32768.

| Mode | what it does to osc 1 | Carbon XCore | needs |
|---|---|---|---|
| 0 Phase Mod | o2 · m³ added to osc 1's read phase | none | osc 1's phase input, per sample |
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

Differences that remain:
- Carbon's Levels go through its gain curve (0x452298) and are two knobs; Argon's Mix is one linear crossfade.
  The values above are gains, so a converted patch needs the curve inverted.
- With Spread, Argon multiplies sub-oscillator pairs (`(a1·a2 + b1·b2)/2`) rather than the averaged
  oscillators. So does Iron: see "Argon Spread on Iron".
- Rate and format: Carbon combines float at 96 kHz, Argon int16 at 44.1 kHz.

Phase Mod, Hard Sync, Wind Sync, Shaper, Inverter and Sync RM have no XCore counterpart. Iron adds them as XCore
6–11 (next section).

## Argon OscMod on Iron (XCore 6–11)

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
- Memory: glue text after the Argon copy (0x4F5A00); a 7 KB history per voice and instance, and the glue's
  `.bss` (addresses: the RAM table in "Argon Spread on Iron"). Keyed on a magic word (RAM starts random).
- Master: XCore clamp → 11. Panel: names for 0–11 (17-byte table, new copy; clamp 0x41BCE8), setter clamp
  0x4274D8, record 12's max → 11.

**Argon's Wave position.** All of Argon's renderers place Wave at `u38 · 4 / 32767` with
`u38 = usat16(W · 0x86C4 >> 15)` (0–4.21, so the last wave is reached from Wave ≈ 122, not only at 127).
`argon_render` uses `Contour · 4.1787` (Contour 1: 4.2113), equal to Argon's to 1e-4 without its integer steps,
computed per control sample.

Checked (unicorn):
- Against Argon's own WT renderers (Argon slave image; Spread 0, Mix 0; Iron: osc 2 = Argon's osc 1 bank,
  osc 1 = Argon's osc 2, Level 1 = 0): harmonic magnitudes below 5 kHz of a steady stretch, 3 bank pairs × 4
  XMods per mode. Max error: Hard Sync 0.24 %, Wind Sync 0.23 %, Inverter 0.28 %,
  Sync RM 0.83 %, Poly Shaper 2.3 % (at full XMod on a saw, where Argon aliases the x⁵); Phase Mod 0.03–0.4 %
  at XMod ≤ 40, sines within 0.3 % except 1:1 / 1:2 ratios at full depth (≤ 3 %, the modulator's phase is
  sampled at 44.1 kHz on Argon), bright waves at full depth up to 20 % (both alias heavily: at XMod 127 a
  110 Hz carrier is read up to 21× faster). Down to 14 Hz (averaged history): syncs ≤ 0.8 %, Phase Mod on
  sines ≤ 0.3 %.
- Identities on Carbon, Cobalt and Argon types: Phase Mod at XMod 0 = osc 2 exactly; Hard Sync at XMod 0 =
  0.954 × osc 2 (2 samples late) to 1e-7; Inverter at XMod 127 = 0.91 × osc 2 to 0.7 %.
- Cost (instructions per block, 4 voices, whole block function): Argon bank on both oscs 235k with XCore 0,
  299k Phase Mod, 285k Hard Sync, 267k Poly Shaper, 266k Inverter, 288k Sync RM; Square Noise on both 289k →
  352k with Phase Mod (the heaviest before this was 289k). Per voice in the glue: Phase Mod 18k, syncs
  14–15k, Shaper 9.5k, Inverter 9.2k. Not checked on hardware.

Limits: exact for periodic engines; on noise, chaos and detuned stacks the history wraps one nominal period,
so Phase Mod and the syncs add discontinuities there. The waveform display shows osc 2 alone. The patched
MODALapp names XCore 6–11 (`oscmod`).
