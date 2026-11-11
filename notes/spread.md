# Argon Spread

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Argon Spread (slave 3.2)

Evidence: the Ghidra decompile, and Argon's own voice function and all 24 renderers run in unicorn.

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

**Every Iron engine can run as a second instance.** Rendering a type at f and a second instance at f·r
alternately, each is bit-exact against a run alone, on all 136 types and both oscillators, once the instance has
its own dispatcher state (0x148 bytes), Cobalt state (`cv_state`, `cv_hist`) and osc 2 extras state (`xs*`,
`xs_rng`). No engine has hidden state beyond those. Sharing PWM's state between two instances isn't a small
error: it blew up to 1e7. Writing a start phase into state word 0 only works for some types (Argon banks as
uint32, 42 of 56 Carbon Cores as float, PWM as float, no Cobalt algorithm).

## Argon Spread on Iron

Status: the first hardware build, with a second instance on all four voices, went over the block deadline (see
"Spread and the block deadline"). The instance budget that followed is checked in emulation only, **not yet on
hardware**. Spread is on every oscillator type and every XCore, because on Argon it is a second copy of the
oscillator pair at a pitch ratio, not a wavetable feature. Patch +0x63, ID 0xC2 (Argon's Osc2 Tune Mode ID, unused
on Carbon), 0–127: Osc menu after XMod, Patch+Level1, NRPN 36:18, mod destination 60 "Osc Spread" (after Osc XMod
in the Dest list). Up to 63 it shows a number, then Argon's interval names. The ratio table t0 is `co_ratio`,
which Iron already had.

**Second instances without copying.** The dispatcher's state pointer is in r4 right where Iron already has the
pitch stub, so the stub swaps it for `om_sub_state`: the second instance is a second state block, not a swap around
each render. That works because nothing else owns the state. Every literal into
0x2042DBA4–0x2042E5E4 is one of the note-on reset, boot init, the dispatcher, or the Tune and Fine setters, so only
+0xE8 / +0xEC are copied, per render. Cobalt's and the osc 2 extras' state are selected by `co_sub`. Drift
(0x412248) keeps its random walk in the state too, so each instance drifts on its own; they share the global RNG,
so Spread changes the first instance's random draws, which is inaudible but means a run with Drift's fields compared
to a run without Spread won't match bytewise there.

**RAM.** Across all 55 loading Cores, both oscs, Contour 0–127 and 30 Hz–8 kHz, Carbon only ever reads and writes
the **first 10 KB (+2 bytes) of each 50 KB half** of its mip pool; the boot code sets up pointers to the other
four slots, and nothing dereferences them. So Argon's slots 8 and 9 (osc 2's waves 3, 4) live at
`0x2041FD94 + 0x2800`, clear of anything Carbon does. `ready[]` is cleared on leaving for a Carbon type as well,
so coming back rebuilds rather than relying on that measurement. What that room holds:

| Where | What |
|---|---|
| 0x20437AE0 | histories of voices 0, 1 (7 KB), then the second instances' four (14 KB), then the OscMod glue's `.bss` (6.9 KB) |
| 0x2043F3C0 | Cobalt's second instances (3.1 KB) |
| 0x204444C0 | Argon filter `.bss`, then the moved mod variables (where OscMod's `.bss` was) |
| Argon glue `.bss` | `xs*` doubled (+0.5 KB); history of voices 2, 3 ends 16 bytes below the audio DMA buffer |

**The block.** `om_render1` (third dispatcher literal 0x41FA90) keeps osc 1's contour, since osc 2's overwrites it,
and the noise generator's value. `om_render2` then renders the first pair as before, then osc 2's and osc 1's second
instances, runs the mode on the second pair and averages both oscillators. Per XCore:
- 0–3 aren't linear, so they run in glue on both pairs, and `om_combine` (read by a stub at 0x41F492 instead of
  XCore) makes the stock combine a plain sum. XCore 2's filter uses the stock variable for the first pair.
- 4 and 5 are linear in osc 2 and don't use osc 1, so they stay stock on the means. Their sine follows the voice,
  not the pair: with a second pair this isn't "two whole pairs", but Argon has no such mode to compare with.
- 6–11 run a second `struct om` and history.

**Start phase and resets.**
- A detuned second instance isn't reset at note-on. It stopped wherever its last note left it, while the first
  resets, which gives Argon's "pseudo-random phase" with no extra render on the note-on block, where CPU is
  worst. Interval values (≥ 64) and index 0 copy the freshly reset first instance, as on Argon.
- Engines read each other's state words differently, so a second instance that kept running after a type change
  would stay corrupt where a note-on cures the first. `sub_type` records what it was seeded for, and the first
  note-on after a type change, or after Spread starts, copies the first instance. Going from Spread 0 to non-zero
  mid-note copies the live state too, so the second instance starts in phase.
- Clocked Noise isn't rendered twice (Argon's noise doesn't spread), and the first instance's state stands in
  for it, pitch and sync ratio included. For Sine and Square Noise both instances draw the same noise stream.

**Argon's modulation** (0x4402F8, `m = ctrl + lfoA + depth·lfoB`, saturated): `(Spread << 8) + (m >> 1)`. Below 64
it clamps to 0–0x3FFF, index + 6-bit fraction, `(t0[i]·(63 − fr) + t0[i+1]·fr) / 63`, t0[63] alone at index 63. From
64 it clamps to 0x4000–0x7FFF with no interpolation, and **lfoB counts double**. Sampled per block, first sample of
the LFO buffers. Argon's allowed sources for destination 0x1F are all of them, as Iron's row 60.

**Checked (emulation).** Whole block function 0x41EF38, 17 oscillator pairs covering every family.
- *Spread 0 is free:* all 204 (pair, XCore) combinations are bit-identical to a build without Spread.
- *Two independent pairs:* at Spread 80 (×1.5) and 112 (×0.5), output against the mean of two separate machines
  at f and f·ratio, 15 pairs × 10 modes × 2: within 1.8e-7, except Hard and Wind Sync at ×1.5, within 9.1e-5,
  where the ratio and the sync factor multiply in another order. The reference has to get its ratio through
  +0xE8: set by the note, it comes through the glide's rounding, 1–2 ULP away, which leaves a constant 7e-6
  cycle offset (1e-3 at output). That looks like a bug and isn't.
- *Against Argon's own code:* all 127 ratios to 4e-8. Modulation against Argon's voice function with planted
  control and LFO values, 1920 cases: same index every time, ratio within 5e-6. Partial levels on a sine bank,
  Spread 30–112: 0.491 / 0.491 on Iron, 0.492 / 0.492 on Argon.
- *Noise:* Clocked Noise at Spread 30, 80 identical to Spread 0; Sine and Square Noise's noise side within 1.2e-7.
- *Stack:* 40 bytes deeper at most (1376 from the block function's entry, Spread Saw).

**Limits.**
- Free Run on: Argon copies sub 0's phase to sub 1 at each note-on for index 0 and ≥ 64. Iron doesn't: om_note
  isn't called then, so they keep the relation they have.
- Argon's Free Run off start phase is pseudo-random from a table; here it is whatever has accumulated.
- Spread going to 0 with a note held drops the second pair at once (a step in timbre, as Spread isn't smoothed).
- Two voices losing their second instances in one block still means two fades in it: no fifth pair, as both new voices wait.
- Silent voices stop their phases and Drift (at any Spread), so Free Run's
  oscillators don't run on between notes (inaudible in one voice).
- Param B and Spread aren't randomised by Randomise Patch. The sequencer's lanes can't record it.
- The waveform display shows the first instance. The patched MODALapp has Spread and destination 60 (`spread`): see
  "Carbon editor: Spread and Osc2 Tune Mode".

**State traps between engines, both handled.**
- **Going from an Argon type to a Carbon Core without a note-on could crash the slave.** Argon banks, Sine Noise and
  Square Noise leave a uint32 phase in state word 0, and a Carbon Core reads it as a float (0x6CDD9000 = 2e27), then far
  outside its tables. A patch change does this; a Type knob going down didn't, as Cobalt's render writes 0.5 to that
  word on the way through. `leave_argon`, at the block's entry, clears word 0 on any way out of the Argon types, in both
  instances of every voice. It's there and not in `ar_set_core` because that can't reach the second instances, and it
  includes Argon → Cobalt because a voice not rendering with Spread on doesn't get Cobalt's 0.5.
  Seven Argon types × 56 Cores, both oscs, Spread off and on, also by way of a Cobalt type, 833 changes: **20 crashes and
  399 with wild or non-finite output before, none after**. A stress hopping between the families with no note-on, Free
  Run and Spread moving: crashes on 3 of 4 seeds before, none after. (A general stress with no note-on doesn't show this:
  it passes without the fix too.)
- **Odd Distortion values stopped Cobalt types' note-on reset.** `cobalt_render` tested `ca_patch[0x02] & 1` as Free Run,
  and +0x02 is Distortion in Iron. It reads `ar_free_run`, which moved into Cobalt's glue as that links first and Argon's
  imports from it; Cobalt's `init_view` leaves it alone. Through the real note-on 0x41ED84, 7 algorithms: Distortion 1, 3
  and 127 differed by up to 2.7 from Distortion 0 before the fix, and all match after it; with Free Run on they still don't reset.

**Stock, left alone.** The first block after a change to some Carbon Cores (13, 20, 33, 55 seen) can have 4 samples far
out of range, up to 12000, and it depends on phase. Unmodified Carbon 1.1 does it: (1, 33) → (55, 20) gives 357 there and 359
on Iron. They're the only out-of-range blocks left in the stress above.
