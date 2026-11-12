# Slave CPU: the block deadline, silent voices, filter sleep

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## The block deadline, the instance budget and silent voices

These came out of Spread (`spread.md`), but they apply to anything that adds work to the slave's audio task.

**Spread and the block deadline.** With a second instance on all four voices, moving Spread 0 → 1 on a held note
left a fixed-pitch drone that outlived the note, ignored new notes and stopped only at Spread 0, and everything
played sounded wrong. Nothing was wrong in the oscillators: **the audio task went over its deadline**, and this
is how the slave fails when it does.
- The tick (PIO pin handler 0x411268) flips the output halves unconditionally: write offset 0x20402054, DMA source, and
  sets the request 0x2040671E. The main loop runs the task 0x425F74 and clears the request **after** it, so a tick during
  a long task is lost. The VCA loop at the end of the task reads the write offset per sample.
- So with a task of 1–2 periods, it starts on every other tick and its VCA loop always lands in the same half. **The
  other half is never written again**: what it held when the overrun began plays every other tick, a 5.3 ms loop, so
  187.5 Hz and its harmonics whatever is played. The VCA can't stop it, as it's past the VCA. A note must be sounding
  when the overrun starts, or the frozen half is silence, and then only the live half is chopped at 187.5 Hz. Messages
  still get through between tasks, so Spread going back to 0 cures it.
- Reproduced in emulation with the real task under this tick model (held note 258 Hz, then 188 / 375 / 562 Hz
  with 29 of 60 blocks frozen, still sounding 900 blocks after note-off). For a harness: a partial boot leaves
  Tune, Fine and the voice's pitch at 0.
- **Count the whole task, not the oscillators.** At Spread 0 the task is 437k instructions on Carbon 20, of which
  the oscillators are 179k: envelopes, mod engine and filter are 258k. Second instances on all voices cost 1.49×
  the task at XCore 0 and 1.71× at Phase Mod. Since 1.49× overran, stock takes **more than 2/3 of the block**,
  whatever the clock and wait states are. Instruction counts rank cases; they aren't cycles. The clock is
  300 MHz: PLLA ×25 (0x20183F01 at 0x4106F8) from an assumed 12 MHz crystal.

So the budget is what the slave is known to manage, four oscillator pairs. Stock renders silent voices too, so with Spread
on (`sub_plan`, in `om_block`; the amp envelope 0x20403ED8 is ready by then, from 0x421BB0) silent voices aren't rendered,
which pays for second instances, up to `MAX_INSTANCES` = 4 first and second together:

| Voices sounding on a slave | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| With a second instance | 1 | 2 | 1, the newest | 0 |
| Steady cost / same patch at Spread 0 | 0.73–0.86 | ≤ 1.06 | ≤ 1.04 | ≤ 1.01 |

Notes alternate between the slaves, so up to four notes all have Spread and five or six have two of them with it. So
that Spread never drops out, **the master keeps a patch with Spread on to 6 voices** (`spread_voice` and `pick_voice` in
`multi_master.c`): a seventh note steals as stock does, from voices 0–5 only, so a slave never sounds four. In Multi a
Poly part with Spread keeps to 3 of its 4 voices: two notes, then one of three. A voice is silent with its
envelope under 1e-5 throughout the block (see "Silent voices at Spread 0"); a release tail counts as sounding. The oldest voice
loses its second instance first, with one block's fade, and the voice that took its room waits out that block (see
"Clicks at the fifth note"). It can gain one mid-note when there's room, from the first instance, so in phase and
without a step. Without a second instance a voice is about 3 dB louder than the mean of two detuned ones.

Steady costs are over 9 oscillator pairs × 5 XCore (0, 2, 6, 7, 11). The 1.06 is XCore 2 at two voices, as XCore
0–3 run in glue then. Note-on blocks cost more per pair: up to 1.26 with XCore 6–11, where a four-note chord at
Spread 0 costs 1.43. A single overrun repeats one block once.

**Clicks at the fifth note.** A voice starting on a slave that has two second instances would render 3 + 2 pairs
in that block: 1.156× Spread 0 steady on `patches/cobalt/400-V2 in Blue.syx`, which clicked on hardware going from
4 to 5 voices, where a second note on a slave peaks at 1.065×. Under the tick model a miss there loses one tick:
jumps at two block edges of the mix and a phase jump in voices that have nothing to do with the note, a real
click on the whole slave. So `sub_plan` keeps the starting voice silent for the fade's block, the fade's pair
takes its place, and the voice enters in the next block with a 0.67 ms ramp (`sub_enter`, `ENTER_RAMP`). One that
has already waited a block goes ahead, so a run of starts can't delay a voice twice. **No block renders more
than 4 pairs**, or 8 dispatcher calls.
- The fade itself doesn't click: there is no sample-level step at any point of it, and on a sine pair its
  splatter is at −60 dB for one block. A longer fade would only hold the overload for longer.
- The price: the fifth note or later can start one block (2.7 ms) late and loses that block of its attack. The
  ramp keeps the snap, but a fast filter envelope's first sweep is gone (in Blue, a 1 ms transient). Slow attacks
  don't change.
- Not confirmed on hardware, and the cause is inferred, as the real deadline isn't known. As notes 1–4 don't
  click, the deadline on this patch is probably above 1.065×.
- Seen, not explained: the waiting block isn't quite silent on Blue (filter input exactly 0, output a smooth 0.2
  peak at the envelope's start, the same for any oscillator type), so it comes from the filter or the envelope
  path. The L engine holds a DC level on zero input (below); whether Blue's filter does the same wasn't checked.

**Not known:** the real margin. The hardware may manage 5 or 6 pairs, which would give three notes per slave all of
Spread. `MAX_INSTANCES` is the one number to try; 8 is the build that failed. The slave's busy pin (0x400E1000 +0x30 /
+0x34 around the task) would measure it directly. Heavy oscillators at Spread 0 with all four voices sounding are as
close to the deadline as they were: at the same cost per instruction Phase Mod on Square Noise may already be near it.
A late block there would freeze a half the same way.

**Four voices sounding, by model** (emulation, `local_tools/b2_cost4.py`: every corpus record converted, four notes
held on one slave, the build with filter sleep and the block function's skip, which don't apply here). Steady mean:
Carbon 468k, Cobalt 466k, **Argon 585k**. Peak above 580k: 21 of 300 Carbon, 120 of 924 Cobalt, **1141 of 1213 Argon**,
up to 900k. Library patch 1812, the median Argon, costs 618k, of which about 420k is Argon's oscillators and filter.
On this count most Argon conversions are past the deadline measured on RapidEye with four voices sounding. Only
Cobalt and Carbon patches have been tried on hardware.

**Stack 4 and release tails** (emulation, `local_tools/stack4_tail.py`; not confirmed on hardware). RapidEye is a
Stack 4 patch with a 1.2 s amp release (Release 64: the envelope stays above 1e-5 for 463 blocks after the note off).
A Stack 4 key plays on 0xD or 0xE of both slaves, and the master gives the next key the other pair, so a key pressed
inside the previous key's tail has all four voices of both slaves sounding. One key alone: 365k a block, 472k in its
note-on block. A line of keys 180 blocks apart: every block from the second key on is 634k (640k at most), and under
a 590k deadline every one of them loses a tick. With the shorter upsampler below: 620k and 626k. With the rebuilt SVF
as well: 583k and 589k. With the block function's loops rebuilt too: 563k and 569k at these keys (60–70), and more
higher up the keyboard (the table below). None of the silent-voice savings apply. Poly needs 7–8 notes inside
1.2 s to get there, and Stack 2 needs 4. The slave renders a 0xD note bit for bit as the same notes on channels 0 and 1.
- *Pitch* (`local_tools/stack4_pitch.py`: keys two semitones apart, each inside the last one's tail). The Cobalt
  algorithms do extra work at every waveform wrap (the band-limiting correction, about 190 instructions in line),
  so their cost follows the note. Nothing else in the task does. Four voices sounding, mean and highest block:

  | Lowest key | 24 | 48 | 60 | 72 | 78 | 84 | 90 | 96 | 102 | 108 |
  |---|---|---|---|---|---|---|---|---|---|---|
  | Before the block function's loops were rebuilt: mean | 583.0k | 584.1k | 585.4k | 588.1k | 590.3k | 593.5k | 598.0k | 604.2k | 613.1k | 625.9k |
  | The same: highest | 585.5k | 585.6k | 586.0k | 588.9k | 591.8k | 595.0k | 600.3k | 607.2k | 617.0k | 630.9k |
  | Now: mean | 562.5k | 563.5k | 564.9k | 567.6k | 569.8k | 573.0k | 577.5k | 583.7k | 592.6k | 605.4k |
  | Now: highest | 564.9k | 565.0k | 565.5k | 568.4k | 571.3k | 574.5k | 579.8k | 586.6k | 596.5k | 610.4k |

  Of the 36k that four voices gain between keys 36–47 and 96–107, 31k is in one of RapidEye's two algorithms
  (relocated code 0x473720–0x473FA0).
- *On hardware* (the build before the block function's loops were rebuilt, RapidEye, Stack 4): the low and middle
  registers are clean and the high octaves crackle. That agrees with that build's rows and with a limit near 590k.
  Which key it starts at wasn't noted. The current build hasn't been on hardware: by the table it should be clean
  to about key 96 and still crackle in the top octave.
- *Harness trap:* without the envelope init 0x41E838 the amp release ends inside the note-off block whatever
  Release is, so runs that skip it (`fs_tick.py`, the surveys) never had a release tail in them.

**Silent voices at Spread 0.** Stock renders all four voices of a slave whatever is sounding. Iron doesn't:
`sub_plan` runs at every Spread, and `om_render1` / `om_render2` output zeros for a voice whose amp envelope is
under 1e-5 throughout the block. `env_open` scans the block's 128 control samples and stops at the first one above
1e-5, about 500 instructions per silent voice. Looking only at the block's two ends dropped notes whose envelope
opens and closes inside one block (library patch 73, Core 5 / 35: 0 → 0.77 → 0.44 → its 1e-5 floor in 2.7 ms).
The second-instance part of `sub_plan` still runs only with Spread on.
- *Why: the deadline, measured on hardware.* `Cobalt8/.../169-RapidEye AT.syx`, imported, crackled and glitched.
  Its audio path matched Cobalt in emulation, but its task cost 594.7k instructions a block against a 589.3k
  maximum over the 300 Carbon library patches. `215-Mud Slugger` (639k) crackles too, and RapidEye without its
  MEG → Osc1 A slot (−15k) is clean. **So the deadline on this patch lies between about 580k (clean) and 595k
  (crackles) of this count.** Instructions aren't cycles, so other patches may cross it elsewhere.
- *Cost, RapidEye, notes held on one slave (whole task, mean):* 1: 594k → 432k, 2: 596k → 488k, 3: 597k → 543k,
  4: 598k → 599k (+140 for `sub_plan`). About 55k per silent voice on this patch. Four voices sounding on a slave
  cost what they did, so eight notes, Unison, or long releases that keep all four voices open still reach the
  old load.
- *Same sound.* Notes started together, Drift 0: bit-identical to rendering every voice, Free Run on or off, 1–4
  notes, all 26 filter types tried, and with Spread on. What differs comes from silent voices no longer running,
  so their state doesn't move on:
  - Random sources: Drift's walk (0x412248), noise and random modulation draw from shared generators, and silent
    voices no longer draw. Same statistics, other numbers (Cores 47 and 48 show it most).
  - Note starts: stock's silent voice ran its oscillators into its filter (the VCA is after it), so a note opened onto
    that history: a DC step left in the filter (library patch 2190: 0.45 decaying over 7 blocks, a thump on every
    note, where the note itself settles at 0.012), a resonance already ringing (Reso 127, patch 126: there it builds
    up over about 130 ms, as stock's first note after boot does). Here the filter has decayed to rest on zeros, so
    each note starts as a fresh voice would. Of the 1224 library patches, 168 have a note's first 6 blocks 25%+
    louder in stock, 86 quieter.
  - Oscillator state a note-on doesn't reset: some Cobalt algorithms (H-Sync Saw and Spread Tri on RapidEye: up to
    10% of the voice's level, for the whole note) carry on from where they stopped. Their value at a note-on was
    arbitrary in stock too.
- *Library* (`survey_skip.py`: 1224 patches, notes on 3 voices of a slave starting and ending at different times):
  mean task 481.8k → 382.7k on Carbon, 500.1k → 362.8k on the Cobalt conversions; the highest block 598.2k →
  511.2k and 651.9k → 555.7k. No block costs more than before.
- *The filter of a silent voice* cost as much again (about 57k per voice per block on SVF). It sleeps once it has
  come to rest: see "Filter sleep" below. The measurements that was built on follow.
- *Where the task goes, and how the filters come to rest (emulation, measured before filter sleep).*
  Plan for skipping the filter and the other savings: `PLAN_SLAVE_DSP.md`.
  - Whole task on RapidEye (SVF), instructions per block, by function:

    | Part | 1 note | 4 notes | Follows the sounding voices? |
    |---|---|---|---|
    | SVF engine 0x423558 | 225k | 231k | No: about 56k per voice, all four always |
    | Block function 0x41EF38, its own loops | 66k | 66k | No: 16.5k per voice, on zeroed buffers |
    | Oscillators (relocated Cobalt code, `cobalt_render`) | 54k | 218k | Yes (the change above) |
    | Mod engine 0x42530C 16k, envelopes 0x420490 15k, task and VCA loop 11k, fill 0x42BF38 11k, 0x41DFCC 10k, 0x41B048 7k, 0x41A800 4k, memset 2k | ~75k | ~75k | Fixed |
    | Total | 431k | 599k | |

    The block function's 16.5k per voice is its contour, level and combine loops: 0x41F280–0x41F340 about 31k for
    four voices, 0x41F480 about 25k, 0x41FA40 about 5k.
  - State of the Carbon engines, read from the decompile. Audio state is what a skipped voice may leave alone once it
    is at rest; control state has to be kept moving.

    | Engine | State | Audio state | Control state |
    |---|---|---|---|
    | SVF 0x423558 | 0x78 a voice at 0x2042C594 | +4, +8, +0x70; FIR history +0x2C..+0x68 (16 taps) | +0x18 cutoff smoother, +0x1C, +0x20 last Warp ramp sample, +0x28 FIR index (+256 a block, so the same mod 16) |
    | Dual 0x424244 | The same | SVF's plus +0xC, +0x10, +0x14 | The same |
    | L 0x421C70, Phaser 0x422858 | 0x68 a voice at 0x20412994, as float words | [1], [2], [3], [0x19]; FIR [9]..[0x18] | [4] cutoff smoother, [5], [6], [8] FIR index |

    All four advance `ca_glide[v]` once a block. The wrappers (0x424CFC for types 0–7, 0x423409 for 8–33) build the
    Reso and Warp ramps for all voices (pole 0.99, state 0x20412828 +0x10 / +0x14) before calling the engine, so
    those are not per-voice and keep running whatever is skipped. SVF and Dual have a NaN guard that zeroes the state.
  - Rest on zero input (voice silent, oscillators zeroed, largest audio state word per block):

    | Engine, setting | Result |
    |---|---|
    | SVF, Reso 25, Cutoff 71 | Under 1e-4 in 3 blocks, 1e-6 in 4, 1e-9 in 7. Never exactly 0: it ends as a denormal, about 3.9e-44 |
    | SVF, Reso 0, Cutoff 5 | Under 1e-6 in 117 blocks (0.3 s), 1e-9 in 228 |
    | SVF and Dual, Reso 127 | Self-oscillate: 0.4–0.75, no decay (SVF 0.45 after 670 blocks) |
    | L (type 8), Reso 25, mod slots cleared | Rests at a DC level, not at 0: 0.05331 in every pole, bitwise stable. The same after Cutoff 71 → 20 (the smoother [4] went 0.58 → 0.16) |
    | L, RapidEye's mod slots on | Never stationary: the state wanders with the modulation |
    | L and Phaser, Reso 127 | Self-oscillate, about 2 |

    So "skip the filter of a silent voice" needs a second condition, that the filter has come to rest, and "rest"
    isn't zero on L. Where L's DC level comes from and which controls move it hasn't been read (Cutoff doesn't, by
    this one measurement). Cobalt's 34–37 and Argon's cores haven't been measured.
  - The platform has nothing left to give: I-cache and D-cache are on from boot, the clock is 300 MHz with the
    flash wait states set, and the glue is built `-O2`. Stock doesn't use the DWT cycle counter.

## Filter sleep

Status: checked in emulation only, **not yet on hardware**. Part A of `PLAN_SLAVE_DSP.md`. Code: `tools/glue/filter_sleep.h`
(the rule, shared), `argon_filter.c` (Carbon's four engines and the Argon types), `cobalt_glue.c` (Cobalt 34–37 and the
shared counters, as it links first), `oscmod_glue.c` (`sub_plan` publishes `fs_open`).

**Rule.** A voice's filter sleeps in a block when its amp envelope is under 1e-5 throughout the block (`env_open`'s raw
result, kept per voice in `fs_open`, not `sub_sounding`: a voice waiting out a Spread fade runs its filter) and its
filter has been at rest for the last 2 blocks with the envelope shut. Rest is per engine: every audio state word under
1e-7 for the engines that rest at zero, every audio word moving by less than 1e-7 in the block for L and Phaser, and
bitwise still for Argon's integer Standard. A type change starts the count again. It wakes in the block its envelope
opens (`sub_plan` runs in the block function, before the filter), and the first block awake costs what every block did.
A filter that rings, self-oscillates or is moved by a mod slot doesn't come to rest, and runs as before.

**While asleep**, per engine (each value computed the way its engine computes it, fused multiply-adds included, so it
stays bit-exact):

| Engine | Hook | Audio state | Kept moving | Output |
|---|---|---|---|---|
| SVF 0x423558 (0–1), Dual 0x424244 (2–7) | wrapper literals 0x424DF8, 0x424DF4 | zeroed on going to sleep | +0x18 cutoff smoother (128 × `vfma`), +0x20 = Warp ramp [127], glide | zeros |
| L 0x421C70 (8–32), Phaser 0x422858 (33) | literals 0x423500, 0x423504 | left alone (rests at a DC level) | [4] cutoff smoother, glide | its last sample |
| Cobalt 0x43A648 (34–37), in `cobalt_filter_block` | the glue's voice loop | +4..+0x14 and the decimator history zeroed | +0 = Reso/127, +0x18 smoother, +0x1C Warp smoother (0.01·Warp/127 + 0.99·s per sample), glide | zeros |
| Argon Classic, Ladders, Sallen-Key (40–45) | `af_filter_block` | zeroed | `front_end` runs as before; Classic's Distortion smoothers `sd`, `sg` | zeros |
| Argon Standard (38–39) | `af_filter_block` | left alone (bitwise still) | `front_end`; Standard's five integer smoothers, Distortion's | its last sample |

The control state was read from each engine's code: the SVF's +0x1C and +0x6C and L's words 5, 6 and 0x19 are only
passed through, and the FIR indices (+0x28, L's word 8) gain 256 a block, so they stay the same mod 16. Cobalt builds T
as Carbon's engines do but takes Cutoff and Warp as int × (1/127) where they divide by 127. Its glide branch depends on
`cf_scaling_on`, which the glue always sets.

**Wake beyond the envelope.** Engines that rest at zero stay at zero on zero input whatever the controls do, so they
watch nothing. L rests at drive × 0.1 / (1 + k): its ladder adds 0.1 to the input before the drive (Warp), and k is
the Reso feedback. In exact arithmetic Cutoff doesn't move that level. So L also wakes when the Reso or Warp it runs on
at the last sample (ramp plus modulation) isn't what it slept on. Standard wakes when its cutoff coefficient, Reso or
Q smoother has moved, as F and Q move its state on zero input.

**Costs.** A shut voice that hasn't fallen asleep pays for the rest test, a few hundred instructions (see the
library line below). A block with four voices sounding pays the shim's fast path: +76 to +79 a block on Carbon's
engines and Cobalt. On Argon, every type comes out 600–2000 cheaper
than before, a register-allocation effect. Keeping the after-run work out of the voice loop mattered: with it inside,
Standard's loop spilled 7 more words a sample (+5k a block), and so did taking its smoothers out of its loop.
- RapidEye, one note held: 436k → 267k (mean). Mean cost in the scenarios below falls by 30–50% (SVF, Dual, Cobalt,
  Argon's zero-resting types). L and Phaser with RapidEye's slots never sleep, as the modulation keeps them moving
  (+0.7k a block for the test). Standard sleeps only without its Reso modulation (305k → 264k).
- Tick model, RapidEye, notes built up to four and released: the same lost ticks as before at 560k–640k deadlines,
  65 instead of 111 at 520k.

**Checked (emulation).**
- *RAM diff* (`fs_ram.py`): a voice plays, then a long silence in which Cutoff, aftertouch, AftT>Cutoff, Vintage,
  Reso and Warp move through the link (CC handler 0x42B800), with a slow glide (byte 0 at 110). Then notes on that
  voice and on voices that never played, and another silence. Carbon's RAM and the glue's filter state are compared
  just before each note. SVF, Dual, Cobalt 34 and 35, Argon 38, 40, 42 and 45: only the zeroed residuals differ
  (denormals, at most 1.4e-43), and the audio is bit-identical. L and Phaser with the slots cleared: the held state is
  a few ULP from stock's, which keeps drifting in the last bits after a Cutoff change, and the audio is within 1.0e-7.
- *Failing controls*, each a build with one item left out, all of which fail that check: the SVF smoother, the Warp
  sample, the glide (with glide on: RapidEye has none, and its Note>Cutoff hides it in the audio), Cobalt's Warp
  smoother, L's smoother, L's Reso/Warp watch (it wakes on the old DC level, 0.053 for 0.131, and the audio is off by
  2.4e-4), Standard's smoothers, Distortion's.
- *Audio and link* (`fs_audio.py`, `fs_link.py`): every type 0–33 × Reso 0/64/127 × slots on Cutoff, Reso and Warp
  or none, with staggered notes and edits during the silences (204 cases), and filter type changes across every
  family through the link while voices sleep, each followed by a note on a voice that slept. Bit-identical on
  SVF, Dual, Cobalt and Argon's types; within 1.2e-6 on L and Phaser, at the first note after a sleep. An
  oscillator Core change skips the block function for a block, so `fs_open` is then a block old, which is
  harmless: a filter at rest given zeros does nothing.
- *Library* (`survey_skip.py`, 1224 patches, notes on 3 voices of a slave): mean task 382.1k → 309.6k on Carbon,
  362.9k → 281.3k on the Cobalt conversions. Each note's first 6 blocks: 3991 compared and none differs by 1%. A
  patch's highest block can rise by up to 0.9k where a voice is shut but not yet asleep, as it pays for the rest
  test; those blocks are well under the same patch's four-voice blocks, which rise by 76.
- *A trap found on the way.* The harness fills the glue's RAM with random bytes, as at power-on, and some Cobalt glue
  state isn't initialised at boot. A build whose glue `.bss` grows (16 bytes here) puts every later variable over
  other bytes, and some Cobalt conversions then sound different for whole notes: library patch 780 is silent for its
  first note and ~0.002 for the next ones, against 0.34. The first library run counted 75 "lost" note starts that
  were only this. With the RAM zeroed, those patches are bit-identical between the builds. Whether that uninitialised
  state matters on hardware hasn't been looked at.

**Limits.**
- Lowering the threshold to "bitwise" would keep the SVF awake for good: its state ends as a denormal that never
  reaches 0.
- A shut voice's input to the filter is taken to be zero, which it is when its oscillators don't render. If it
  weren't, the filter wouldn't come to rest, so it couldn't fall asleep on it. Once asleep, it isn't looked at.
- The FPU's flush-to-zero mode isn't known: the SVF's denormal residuals, zeroed here, may have cost cycles on hardware.

## Silent voices in the block function

Status: checked in emulation only, **not yet on hardware**. Part B1 of `PLAN_SLAVE_DSP.md`. Code: `oscmod_glue.c`
(`om_block`, `om_render1`, `om_skip_voice`) and two stubs in `tools/iron.py`.

**What is skipped.** For a voice whose oscillators don't render (`sub_sounding` 0: its amp envelope is shut, or it
waits out a Spread fade), the block function's own per-voice work only combined zeros, about 15.7k instructions a
voice:
- Osc 1's pass: `om_render1` writes the zeros straight into the voice's output buffer and returns 1, and a stub at
  0x41FA4A then skips the copy from 0x2042C9A4. The call to 0x41233C before the render still runs.
- Osc 2's pass: the voice body is `bf_voice` now ("The block function's loops, rebuilt" below). It reads
  `om_skip[voice]` and, when it is set, only calls `om_skip_voice` before the body's tail at 0x41F4E8. That skips the
  XMod-with-modulation loop, XCore 5's contour loop, osc 2's render call, the level loops and the combine. The pending note on (0x41ED84 and the steal-fade path) at
  0x41F4E8 still runs: it reads everything it needs from the stack and the callee-saved s16 (π) and s19 (0).
- The contour, level and XMod smoothing at the top of each pass isn't per voice and runs as before.

**What a skipped body would have changed**, read from the code (0x41EF38–0x41FCCA, decompile and assembly):

| Word | Written by | Here |
|---|---|---|
| 0x20406704[v], the XCore 4 / 5 sine phase | XCore 5's contour loop (128 × `p = inc + p; p -= (int)p`, when patch +0x65 is 5), XCore 4's combine (256 × the same with inc × 0.5) | iterated the same way in `om_skip_voice`, bit-exact |
| 0x204066F4[v], XCore 2's filter | XCore 2's combine | a silent voice is skipped only once it is under 1e-7 (`fs_small`), and is then set to 0. Above that the body runs as before |
| `om_combine` | `om_render2` | set to XCore, as `om_render2` does for a silent voice |
| 0x20412F34 (XMod with modulation), 0x20410BA8 (XCore 5's contour), 0x2042CDA4 (osc 2's buffer), 0x2042F530 / 0x2042F730 (the level gains), 0x2042C9A4 (osc 1's render) | each voice body, before it reads them | left as the last voice that ran left them. The only literals pointing at them are in the block function |

The increment 0x2040003C[v] is read as the loop would read it. A note on zeroes the phase (0x410F88) unless Free Run
is on (see "Free Run on the slave's two note-on paths" in `patch-storage.md`).

**Cost.** `om_block` fills `om_skip` only when fewer than four envelopes are open: with all four open it costs a
compare. Skipping fewer voices than it could is always safe, so a voice kept waiting in a four-voice block runs its
body as it did. The stubs use 16-bit literal loads and `cbz`/`cbnz`. A block with four voices sounding costs
+55 on average, +63 at most, and that is where the deadline is.
- RapidEye, notes held on one slave (whole task, mean, filter sleep included): 1: 266k → 219k, 2: 377k → 345k,
  3: 488k → 472k, 4: 599.4k → 599.5k. The block function's own share goes from 66k to 19k with one note.
- Library (`survey_skip.py`, 1224 patches, notes on 3 voices of a slave): mean task 309.6k → 268.4k on Carbon,
  281.3k → 243.5k on the Cobalt conversions; every patch's highest block falls, by 12.4k or more.
- Tick model (`fs_tick.py`, RapidEye, notes built up to four and released): the same lost ticks or fewer at
  480k–640k deadlines (SVF at 480k: 111 → 65), and the highest block +56.

**Checked (emulation)** with the RAM zeroed, as the build's glue layout differs (see "A trap found on the way"
above), and again from random RAM. Scripts `b1_*.py` in `local_tools/`.
- *Staggered notes, silences, RAM* (`b1_run.py`, `b1_cmp.py`): XCore 0–11 × Free Run off / on × Spread 0 / 50 ×
  Carbon, Cobalt, Argon types and RapidEye's own, with an XMod edit through the link in a silence (192 cases).
  Audio bit-identical. Carbon's RAM before each note differs only in the scratch buffers above and in XCore 2's
  zeroed residue (denormals, at most 2.8e-45).
- *Through the link*: XCore changed through the CC handler during a silence (to 0, 2, 4, 5, 9, from 0, 2, 4, 5,
  7): 200 cases, bit-identical. The edits change the sound (up to 0.14 between targets), so the test sees them.
- *Library*: all 924 Cobalt conversions and 295 of the 300 Carbon patches bit-identical. The other five use XCore
  2: four differ only in the sign of zeros, and library patch 150 by up to 2e-7 (−114 dB under its peak) in the
  note after a silence, which is the zeroed residue carried into the note. No note start differs by 1%.
- *Failing controls.* Without the phase shadow, XCore 4 and 5 fail the RAM check, and with Free Run on (and +0x02
  set, for the steal-fade path) the next notes differ by up to 1.65. Skipping XCore 2 voices before their filter
  rests fails `b1_lp.py` (a note 1–10 blocks after the envelope shut, XMod 0–64) in 45 of 60 cases, by up to 5e-6;
  the build itself passes all 60 bit-identically.

## The oscillators' upsampler

Status: checked in emulation only, **not yet on hardware**. Code: `cobalt_render` in `tools/glue/cobalt_glue.c` (`up`,
`UP_TAPS`). Unlike the savings above, this one **changes the sound**, slightly, and it helps a slave with all four
voices sounding.

The Cobalt types render at 48 kHz and the glue doubles that with a halfband interpolator, once per oscillator per
voice. It had 8 taps a side and now has 4, with the delay left at 8 input samples, so the latency other code counts
on (`latency()` in `oscmod_glue.c`, Spread's second instances) is the same. The filters' decimator (types 34–37)
keeps the old 8-tap table.

| | 10 kHz | 15 kHz | 16 kHz | 18 kHz | 20 kHz |
|---|---|---|---|---|---|
| Old: passband, image | 0.00 dB, −67 dB | +0.01, −63 | −0.01, −65 | +0.02, −53 | −0.17, −34 |
| New: passband, image | −0.02 dB, −55 dB | −0.02, −55 | −0.10, −39 | −0.54, −24 | −1.51, −16 |

The image of f is at 48 kHz − f, so the weaker rejection is of images above 30 kHz of content above 18 kHz.
- *Cost:* 1.7k per oscillator, so 3.4k a voice. RapidEye, four voices held: 599.5k → 585.8k (`cobalt_render`
  itself 56.1k → 42.4k). Carbon and Argon types don't go through it and cost what they did.
- *Sound* (RapidEye, two notes, Spread 0 and 60, against the build before): level −0.01 dB, the difference is
  55–58 dB under the signal, no lag, and by band 0.02 dB or less up to 15 kHz and −0.25 dB in 15–20 kHz. Only this
  one patch was rendered: `patches/cobalt/*.syx` loaded raw don't select Cobalt types, so they don't test it.
- 3 taps a side would save another 3k or so on four voices, for −0.8 dB at 18 kHz or images at −43 dB. Not taken.
- What is left in `cobalt_render` (5.3k an oscillator) is the Param A loop with its modulation, the clip, and this
  loop at about 15 instructions an input sample. The compiler already unrolls all three.

## The SVF engine, rebuilt

Status: checked in emulation only, **not yet on hardware**. Code: `svf_run` in `tools/glue/argon_filter.c`, called by
`fs_svf` in place of Carbon's engine 0x423558 (types 0 and 1; `ca_svf_tab` 0x462B90 is its coefficient table). The
output and the state are **bit for bit the engine's**.

The engine's arithmetic can't be made cheaper without changing its sound: each of the two 96 kHz steps an output
sample solves the nonlinear loop with two divides and three soft-clip gains. What was around it could:
- its 16-tap decimator kept the history in a ring and masked 18 indices an output sample. Here the 16 samples are
  copied in line at the start of a block and back at the end (256 writes a block, so the ring's index and layout
  come out the same);
- it worked out each modulation buffer's address again for every sample, from the route table. Here once a block;
- the rest is the compiler: fewer moves and spills than the stock build.

The operations are the engine's own, in its order, with its fused multiply-adds where it has them (`fs_vfma`,
`fs_vfms`, under `fp contract(off)`; `__builtin_fmaf` becomes a call to `fmaf` with `-fno-builtin`). The clamps that
the engine does on the bits (sign and exponent) are done the same way, as −0 and NaN take a side there. The setup
(`svf_key`: key tracking, Cutoff Scaling, the glide progress, a rational log2) is once a block.

- *Cost:* the engine 57.7k → 48.5k a voice a block. RapidEye, four voices held: 585.8k → 548.8k. The Stack 4 line
  with release tails ("Stack 4 and release tails"): 620k → 583k, highest block 626k → 589k.
- *Checked* against a build that differs only in calling the stock engine (`fs_svf` → `ca_svf`), whole task:
  - `fs_audio.py` types 0 and 1 × Reso 0 / 64 / 127 × slots on Cutoff, Reso and Warp or none, staggered notes and
    edits through the link, 760 blocks each: all 12 bit-identical over the whole stream.
  - `fs_ram.py` with glide 110, 7 cases (both types, Reso 127, slots on and off, and RapidEye variants with
    Note>Cutoff 0 / 64 / 127, Cutoff 0 / 127, Cutoff Scaling flipped, Warp 0 / 64 / 127, Vintage, AftT>Cutoff, with
    aftertouch, Vintage, Cutoff, Reso and Warp moved in the silences): Carbon's whole RAM identical at every dump,
    audio bit-identical.
  - `survey_skip.py`: all 1224 library patches bit-identical, and no patch's highest block rose.
- *Failing control:* the first build had two of the decimator's eight coefficients wrong in the seventh digit, and
  every `fs_audio.py` case failed by one or two ULP from the second block.
- *Not exercised:* the blow-up path (a state word Inf or NaN at the end of a block: the output, the history and the
  state are zeroed). It is written as the engine has it, but nothing in the tests reached it. A Warp ramp outside
  0..1 with no Warp slot would index past the engine's four outputs, there as here.
- *Flash:* +2.9 KB of glue. The stock engine 0x423558–0x424118 (3008 bytes) is no longer called by anything, and
  the block function's glue has been put there (next section).
- *Not done:* Dual (0x424244, types 2–7) has the same decimator and the same addressing, and would take the same
  treatment. It needs about 3 KB of flash: see the next section for what is left.

## The block function's loops, rebuilt

Status: checked in emulation only, **not yet on hardware**. Code: `tools/glue/block_glue.c` (`bf_voice` and three
loops in assembly), one change in `om_render1`, and the patch at 0x41EFBC in `tools/iron.py`. The output and
everything left in Carbon's RAM are **bit for bit the stock body's**. Unlike the silent-voice savings, this one helps
a slave with all four voices sounding.

Osc 2's voice body of the block function 0x41EF38 (what it does: `oscillator-stage.md`, "Oscillator combine stage and
XMod") is no longer run. Its head, 0x41EFBC, is now `ldr r0,[sp] ; ldr r1,[sp,#8] ; bl bf_voice ; b 0x41F4E8`: the
voice, its buffer, and then the body's own tail with the pending note on. `bf_voice` does the body's five steps: XMod
with its modulation, XCore 5's contour, osc 2's render (`om_render2`), both Levels through the gain curve, and the
combine by `om_combine`. It writes the same scratch arrays at the same addresses.

What is cheaper:
- *The combine.* The stock loop worked out three addresses a sample for the two gains and XMod, which change every
  second sample, and stored osc 1's product only to load it again: 24 instructions a sample. XCore 0 (`bf_mix0`) and
  the plain sum (`bf_mix`, XCore 5–11 and any mode the glue ran itself for Spread) are in assembly, 21 and 14
  instructions a pair. XCore 1–4 are C.
- *The Levels with a slot routed* (`bf_level_mod`, assembly): 22 instructions a control sample against 30. One
  unsigned compare of the bits takes both clamps out of line. Written in C the compiler did no better than the stock
  code (it spends two instructions on every load from a stream), which is why these three loops are by hand.
- *Osc 1's copy.* `om_render1` now renders a sounding voice straight into its buffer and returns 1, as it already
  did with the zeros of a silent one, so the 256-word copy from 0x2042C9A4 never runs. That scratch buffer is no
  longer written.

The arithmetic is the body's own, in its order, with its fused operations (`vfma`, `vfnms`) where it has them and
nowhere else (`fp contract(off)`). Its clamps are on the bits and are kept so: a set sign gives 0, so −0 does; an
exponent of 0 or more gives the top (1, or 0.990062 for a gain), so Inf and NaN do. XCore 1's compare is the body's
`le`, which an unordered compare passes.

- *Cost:* the block function with four voices sounding 66k → 45.5k, so 20.5k off every such block. RapidEye's
  Stack 4 line: the table in "Stack 4 and release tails". A block with silent voices costs 51 more at most (the
  call), on patches far from the deadline.
- *Checked* against the build before (the same tools at the commit before, whole task):
  - `bf_run.py` / `bf_cmp.py`: XCore 0–6 and 9 × slots routed to none, XMod, Level 1, Level 2, both Levels, all
    three × Carbon types, Cobalt types, RapidEye's own, with Spread 50 on two of the routings; staggered notes, an
    XMod edit through the link, four dumps of Carbon's whole RAM. All 192: audio bit-identical, RAM identical
    (0x2042C9A4 apart). Both gains reach both clamps, and XMod with modulation its upper clamp in one routing and its
    lower in another (counted by the test, several hundred thousand control samples each).
  - `b1_run.py` / `b1_cmp.py` (XCore 0–11 × Free Run × Spread 0 / 50 × Carbon, Cobalt, Argon types and RapidEye's):
    all 192 bit-identical.
  - `survey_skip.py`: all 1224 library patches bit-identical. Mean task 238.9k → 234.4k on the Cobalt conversions
    and 264.7k → 260.6k on Carbon, the highest block 533.4k → 522.6k and 489.3k → 478.5k. Three patches' highest
    block rose, by 51.
- *Failing control:* with one fused multiply-add of `bf_mix0` done as a multiply and an add, all 6 XCore 0 cases of
  a 12-case subset fail, by up to 1.25e-6, and the 6 XCore 2 cases pass.
- *Not exercised:* Inf or NaN in a Level or in XMod, and XCore 1's unordered compare. They are written as the body
  has them.
- *Flash:* the glue is 2436 bytes in the stock SVF's 3008. Left: 572 bytes there and **798 bytes** at the end of the
  part. The stock body is dead code now and could be reused: roughly 0x41EFC8–0x41F206, 0x41F2A0–0x41F4E8,
  0x41F560–0x41F648 and 0x41F6A4–0x41FA38, about 2.3 KB in four pieces. The literal pools between them are still
  read by the code that runs (the passes' heads, the tail, osc 1's pass), and the ranges haven't been checked
  word by word.
- *What is left in the block function* (45.5k for four voices): the Levels 27.9k, the combine 13.5k, the contour and
  level smoothing and the note-on handling about 4k.
