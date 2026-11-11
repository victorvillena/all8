# Mod destinations: how to add one, and Iron's 59–62

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## How to: add a mod destination (all three processors)

Worked examples: Distortion as destination 59, Spread as 60, Param B as 61, 62 (`iron.py` slave step 10, master step 7,
panel step 5b'; the sections "Distortion as a mod destination" and "Param B as a mod destination" above have the addresses).
The constants are DEST_DIST, DEST_SPREAD, DEST_PARAM_B, N_DESTS (Carbon's count) and EXTRA_DESTS. The helpers:
- `extend_table(img, at, base, size, extra, n_refs, end)` copies a table plus `extra` to free flash. It
  repoints the literals and fails unless the stock image has exactly `n_refs` of them.
- `bump(img, addr, old, new)` patches a limit after `expect()`ing its stock bytes.
- `literal_refs(img, value, end)` lists the literals that point at an address.

**Carbon's model.** A slot is (source, destination, depth) at patch +0x68 + 3·n. Destinations 0–57 are
named, and 58 is "-". Every per-destination table has 59 entries (63 in Iron). The work splits by
processor:
- The panel lists and names the destinations, checks which sources may go to which, and maps a knob's
  ID to its destination for knob assign.
- The master stores the slot, keeps a routing array and forwards to the slaves. Its own engine computes
  only the FX destinations (flag bit 0).
- The slave keeps the routing array `route[dst]`, an int16: the slot whose buffers carry dst's mod. Each
  block it fills those buffers: the control value at 0x204109C4 [slot·4 + v], and LFO A / LFO B at
  0x20408964 / 0x2040C964 [(slot·4 + v)·128 + i].

**Every place that knows the count** (Iron's values, the stock `0x3A` is now `0x3E`):

| Processor | Table / limit | What to add for a new destination |
|---|---|---|
| panel | pairs 0x444698 (12 words per destination) | a row: 1 = source allowed (Argon's per-source table is 0x475200) |
| panel | order 0x446A08 / position 0x446490 | where it appears in the encoder's list, then recompute positions |
| panel | name 0x41B420 | a case in the name hook |
| panel | ID → destination 0x444364 | the parameter's ID → the new number (knob assign) |
| panel | limits 0x4161CC, 0x42663C, 0x435ECE, 0x42D54E | bump |
| master | pairs 0x4521F8, flags 0x452070, dest → ID 0x45215C, 0x452198 | an entry each |
| master | limits 0x4260FA, 0x42DE6C, 0x43CD5C | bump |
| master | routing array 0x2040075C | a free int16 at route[n] |
| slave | pairs 0x44B5A8, flags 0x44B444, dest → ID 0x44B530 | an entry each |
| slave | pass selection 0x44B3CC, 0x44B56C; polarity RAM 0x20410964, 0x20410A44 | an entry each (0 / unused, as for Warp) |
| slave | limits 0x4250E0, 0x42B562, 0x42B5FC; clear loops 0x42ADB0, 0x42BC24 (`#0x7E` = 2·count) | bump |
| slave | routing array 0x204020B8 | a free int16 at route[n], 0x7F at boot |

The entries:
- *Flags:* 2 means computed per voice, like Warp.
- *Dest → ID:* the ID re-applied when the last slot on the destination is removed. Use 0x7F unless the
  slave setter has a case for that ID and the parameter needs it.
- *Pass selection:* 0 as for Warp; look at a similar stock destination.

**Consuming it in the slave** (the DSP glue does this itself, see `argon_filter.c`, `front_end`):
- The slave's mod-active switch 0x424E1C stops at 0x26, so destinations above it get no flag. Removing
  the last slot also leaves `route[dst]` stale. So decide "modulated" by scanning the 8 patch slots for
  source ≠ 0x7F and destination = n.
- Then `s = route[n]·4 + v`, `c = ctrl[s]`, `depth = clamp01(value/127 + c)`, mirrored (1 − depth) when
  the polarity byte [n] is 0.
- Per sample: `c + lfoA[s·128 + i] + depth·lfoB[s·128 + i]`, as Carbon's Reso / Warp front end
  0x421C70 does.

**What sits past the arrays.** Index 59 was padding, and 60 wasn't, but each case is a small variable that can
move rather than the array around it. That's what Iron does for 60–62; the boot stubs copy the `.data` values from where
they were, so no load address is needed:
- `route[60]` and `[61]` overlap a word: slave 0x20402130 (an int16 and padding, 13 literals), master 0x204007D4 (20 literals). Moved.
- `route[62]`: slave 0x20402134 (`float[4]`, 13 literals), master 0x204007D8 (8 status bytes, 4 literals and one to the byte before). Moved whole.
- The polarity arrays have variables at [60]: 0x204109A0 and 0x20410A80 (2 literals each, `.bss`), and at [62] 0x204109A2 (3). Moved and zeroed. The
  arrays themselves can stay: only 0x424FD4 writes them, by destination, for source 3 (MEG).
- Bytes [60] of 0x44B3CC and 0x44B56C (slave; 1 there) and 0x452198 (master; a string starts there) aren't free. Each
  table has one literal, used by two instructions, and is copied.

**Before moving a variable,** find out what it is, not just how many literals point at it: look at how it's accessed (an index means an array, so
the next referenced address is its size) and search for literals at address − 1 and − 4 too (a pre-increment walk starts before the base).

**Destination 63 and up.** route[63] is free, and on the slave up to route[69], in what the `float[4]` left; on the master up to route[65], in
what the status array left, and `MOD_RAM` is full. Polarity [63] is free; [64] is 0x204109A4 (16 literals) and 0x20410A84 (2). Past one more,
relocating the routing array (74 / 79 literals) wins.

**Steps.**
1. Find how the source firmware does it (Argon: destination, route map, mod-active flag, formula).
   Write it down here.
2. Extend the tables and bump the limits on all three processors. Check the stock bytes and the literal
   counts.
3. Make the routing array slot free, and set it to 0x7F at boot: chain a stub on the reset handler's main
   literal, after any stub already there.
4. Read the mod in the consumer.
5. Panel: name, list position, allowed sources and the ID → destination entry.
6. Test in unicorn:
   - boot reaches main with the boot values;
   - the setters take n and refuse n+1;
   - route bookkeeping: set, a second slot on the same destination, remove, clear-all;
   - the slave's compute 0x42530C fills the same buffers for a slot on n as for one on a stock
     destination with the same flags;
   - the consumer: zero mod equals no mod, a mod changes the output, the output stays finite;
   - panel names, the encoder walk and its clamps, and Patch/knob mod assign.
7. The patched MODALapp has its own destination list, with its own table of allowed sources: see "Carbon editor: Spread
   and Osc2 Tune Mode". It has destinations 59 to 62: see also "Param B in the mod slots".

## Distortion as a mod destination (destination 59)

Status: checked in emulation (unicorn) only, both builds, not on hardware. The patched MODALapp has it
(`argon-filters`): see "Carbon editor: Spread and Osc2 Tune Mode".

**Carbon's destinations.** 0–57 are named (0 Osc1 Contour … 19–21 Filter Cutoff / Reso / Warp … 57 FX3 F).
58 (0x3A) is "-": the panel's encoder lists it first (position 0), the slave's per-block compute skips
slots on it (0x4253D2), and its name text is the default "-". So Distortion takes 59 (0x3B). Every
per-destination table has 59 entries (0–58), on all three processors.

**Argon** (slave 3.2). Distortion is destination 30; route-map entry `0x204002BC + 0x3C`. The ladders
(0x43BD68 …) and the Distortion stage (0x43FD5C) read it per sample, under its own mod-active flag:
`d = sat15(ctrl[v] + smoothed + lfoA[v][i] + (dep · lfoB[v][i] >> 15))`, where
`dep = sat15(ctrl[v] + Distortion << 8)` (127 → 0x7FFF), mirrored (0x7FFF − dep) when the MEG
polarity byte (+0x1E) is 0. That is Carbon's Reso / Warp mod (front end 0x421C70). In the stage,
the modulated path drops the 450 Hz pitch reduction and uses the gain table interpolated and
unsmoothed (the plain path smooths it). The stage's depth reads voice 0's control value
(`ctrl + map · 8`); the ladders read the voice's own. Argon allows every source on it (table 0x475200).

**Slave** (`iron.py` slave step 10):
- Tables copied with a 60th entry and their literals repointed:
  - allowed pairs 0x44B5A8 (row 59: all 12 sources);
  - flags 0x44B444 (2, as for Warp: computed per voice);
  - destination → parameter ID 0x44B530 (0x7F). Removing the last slot on a destination re-applies that
    ID's value; 0xC1 has no case in that switch (it would apply 0) and the glue reads +0x02 itself.
- Bytes already 0 at index 59 (padding): 0x44B3CC and 0x44B56C (compute pass selection, 0 as for Warp).
  Also the MEG polarity bytes 0x20410964 / 0x20410A44, written by 0x424FD4 by destination and not
  otherwise referenced.
- Limits 0x3A → 0x3B:
  - route add 0x4250E0;
  - source setter 0x42B562;
  - destination setter 0x42B5FC;
  - the route clear loops in clear-all 0x42ADB0 and mod init 0x42BC24 (`add.w r2,r3,#0x76` → `#0x78`).
  The mod-active switch 0x424E1C stops at 0x26, so 59 gets no flag. Clear-all's reset gate (0x42ABEE,
  `≤ 0x3A`) skips 59, which needs no reset.
- The routing array 0x204020B8 (int16 per destination, .data) is followed by an int16 at 0x2040212E: patch
  +0x53's depth, written by the setter 0x429AD2 and read at 0x42B70E, .data value 0x7FFF. Its two
  literals point at a new int16 in free RAM (after the Argon filter glue's .bss). A stub before main
  (reset literal 0x410248 → 0x42BD15) sets it to 0x7FFF and route[59] to 0x7F.
- Glue (`argon_filter.c`, `front_end`):
  - The mod is on when a slot has source ≠ 0x7F and destination 59. The slave sets no mod-active flag
    for 59, and removing the last slot leaves `route[dst]` at that slot.
  - Then `ds = route[59]·4 + v`, `dd = ctrl[ds]`, `ddep = clamp01(+0x02/127 + dd)`, mirrored when the
    polarity byte [59] is 0.
  - Ladders and Sallen-Key: `d = clamp01(argon_scale(smoothed) + dd + lfoA + ddep·lfoB)`.
  - Standard and Classic: Argon's modulated stage path. Its depth uses the voice's own control value
    (Argon: voice 0).
  - Mod values are computed per sample from the buffers, not stored; a 128-float array no longer fit
    the glue's RAM.

**Master** (`iron.py` master step 7, after the multi): the same tables are copied:
- pairs 0x4521F8;
- flags 0x452070, entry 2 (its compute only does flag bit 0, the FX destinations, so it keeps the slot
  and skips it);
- destination → ID 0x45215C, entry 0x7F; 0x452198[59] is 0.

Limits:
- find-slot 0x4260FA;
- route add 0x42DE6C;
- destination setter 0x43CD5C.

The int16 after its routing array (0x204007D2, .data 0x7FFF, 5 literals) moves to `MOD_RAM` (0x20453FF0).
The boot stub sets it and route[59], then goes on to main or the multi's boot stub.

**Panel** (`iron.py` panel step 5b'):
- allowed pairs 0x444698 (2 literals, row 59 all sources);
- encoder order: position → destination 0x446A08 and destination → position 0x446490, 60 entries,
  Distortion at position 4 after Filter Cutoff / Reso / Warp;
- limits:
  - allowed() 0x4161CC;
  - destination setter 0x42663C;
  - mod assign in the knob handler 0x435ECE;
  - encoder clamp 0x42D54E (`cmp r0,#0x3a ; it ge ; movge r0,#0x3a`);
- ID → destination 0x444364: 0xC1 → 59;
- name: 0x41B420 hooked at entry, 59 → "Distortion" (the Argon8's name for it).

The encoder edits a pending destination (int8, literal 0x42D618) that is applied later. A second
encoder case (0x42F0E2) goes through the same order tables.

**Checked** (unicorn, both builds). Panel: names, the encoder walk and its clamps, setter limits, Patch+Warp mod
assign. Slave: boot values, route bookkeeping as for destination 21, and the per-block compute 0x42530C writing
the same accumulators for a slot on 59 as on 21. Filter glue at 110 Hz: Ladder and Sallen-Key with a slot and
zero mod are bit-identical to no slot, Standard and Classic settle within 1.3e-3 of it (their modulated path's
gain isn't smoothed), and +0.5 of LFO A raises the drive on all four. Not checked: hardware, the whole chain
panel → master → slaves and back, and the modulation's sound against an Argon8.

## Param B as a mod destination (destinations 61, 62)

Status: checked in emulation (unicorn) only, both builds, not on hardware. The patched MODALapp has them, and the Cobalt import keeps
its slots on Param B: see "Param B in the mod slots".

Only the Cobalt algorithms take it (user's decision). On Argon's types a slot does nothing: a WavMod is a mip
build (per oscillator, shared by the four voices, in the main loop), so it can't follow a per-voice modulation, and the WavMod
stays the one +0x66 / +0x67 picks. PWM and the noises don't read Param B but for Square Noise's WavMod, and Carbon's Cores
don't read it at all.

**Cobalt** (slave 2.1). Destinations 3, 4 ("Osc1 B", "Osc2 B"), all 12 sources allowed (panel rows 3, 4 of 0x443950). Route +6 / +8,
polarity byte [3] / [4], flags 0x2040AADA / 0x2040AADC. It's used in three places:
- *34 of the 40 algorithms* read it themselves, per sample, under the flag, with their usual
  `clamp(ctrl + p + lfoA + depth·lfoB)`. They read their own oscillator's only.
- *The voice function* (0x439774) on an algorithm with sub-oscillators (+0x264[osc], the six of `co_spread`: VA Sweep, Spread Saw, Spread
  Sqr, Spread Tri, PWM, PWM Dual, which don't read the flag themselves) recomputes the ratios once a block, first sample of the
  LFO buffers. B ≤ 63 (0x43A008): `p = B/63`, `depth = clamp01(p + ctrl)` mirrored when the polarity byte is 0,
  `x = clamp01(ctrl + (p + depth·lfoB) + lfoA)·63`, ratios interpolated between x and min(x + 1, 63). B ≥ 64 (0x43A200): `p = (B − 64)/63`,
  index `trunc(B + (ctrl + depth·lfoB + lfoA)·63)` clamped to 64–127, no interpolation.
- *Note-on* (0x4166A4): an algorithm with sub-oscillators randomises their phases on an aligned B too when the flag is on.

**Glue** (`cobalt_glue.c`). Algorithms read `cv_mod_*[route·4 + voice]`, and the view is refilled on every call, so B needs no buffers of
its own: routes 3, 4 stay at 0, and `cobalt_render` copies the routed slot's LFO buffers and control value into the voice's row of the view's
slot 0, which nothing else reads (checked: no read of it on any of the 40 with the flags off). So no RAM. Two oscillators can
share it because an algorithm only reads the one it's rendering. On as for Spread: scan the 8 slots (no mod-active flag, `route[]` goes stale).
`param_b_ratios` and `note_reset` are the voice function's. Spread's second instances go through the same path.

**Destinations.** As in "How to: add a mod destination", with two moves that are easy to miss:
- Slave route[62] is 0x20402134: not a scalar but a `float[4]`, one per voice (next variable 0x20402144). All 16 bytes move, 13 literals.
  Polarity [62] is an int16 (3 literals), moved too; the second array's [61], [62] are padding.
- Master route[62] is 0x204007D8: the **slot status array, 8 bytes**. It has 4 literals to it, and a fifth, 0x204007D7, to the byte
  *before* it, for a pre-increment walk (`ldrb r6,[r5,#1]!`, 0x43DD90). A search for literals equal to the address misses that one.

`md_ram` (slave): +0 int16 (patch +0x53's depth), +4 int16 (was route[60]'s, read with `ldrh`), +8, +12 polarity [60],
+16 polarity [62], +20 the float[4]. `MOD_RAM` (master): +0, +4, +8 the status array; it's full at 16 bytes.

**Panel.** Rows all 1, listed after Osc1 Contour and Osc2 Contour, names "Osc1 Param B", "Osc2 Param B" (Cobalt's are "Osc1 B", "Osc2 B";
Carbon's say "Osc1 Contour"), ID → destination 0xB4 → 61, 0xB7 → 62, which makes Patch+Contour's mod assign work.

**Checks** (unicorn). Both builds unless noted.
- *Against stock Cobalt, on its own memory layout.* Ratios through its real voice function, 1500 cases of random B, control values, LFOs and
  polarity: within 1.4e-7 (control: in 1217 the unmodulated ratio differs). All 40 algorithms × 2 oscillators × 4 settings × 3 blocks: stock code from
  the state Iron hands it, with Param B on another slot: Iron's samples **identical**, 960 of 960 blocks, and on the four that need a wider stimulus
  to show it (PWM Saw Erase, RM Sqr, RM Tri Sqr, RM Saw Sqr).
- *Through the link.* The real master's sends (0x44027C) into the slave's CC handler 0x42B800, then the task 0x425F74 under the tick: route[61], [62]
  and the slots as sent, B1 and B2 change the audio (route and B1 on the `--no-multi` master too); a build without the destinations drops the slot. A slot on the other oscillator changes nothing. Removing it turns the
  flag off with route[61] stale. Spread on: finite and modulated.
- *No effect elsewhere.* 9 types (Carbon 0, 20; banks 96, 103, 131; 132–135) × Param B 0, 70, both slots at full depth: audio **bit-identical** to no slot,
  no rebuild, `ar_mode`, `built` and +0x66 / +0x67 unchanged. Controls: a Contour slot does move a bank, and Param B itself does pick the WavMod.
- *Not checked.* Hardware. The panel → master leg with the real link (the master was fed the CC). The sound
  against a Cobalt8.
- *A harness trap.* Factory patches 097-Carbonic Acid, 253-5th Avenue and 270-Disty Dancing (Cores 16, 52) fault
  in the slave harness, identically on stock 1.1: a table pointer the partial boot doesn't set.

**Load** (whole task, emulated instructions, 4 voices on a slave, both oscillators on the algorithm; not cycles). No slot: +0.1%, all 40. Both B
slots against no slots: the six ratio algorithms +3%, the others +8–10% mean, +7–9% peak (worst PWM Tri Sqr). Most of it's the algorithms' own per-sample
path, and a slot costs about 3% on any destination, so the fair comparison is two Contour slots: **at most +3%, and 2.5% less on Spread Sqr**. The highest
at XCore 0 is 600.9k against the 601.3k two Contour slots already take on Spread Sqr, so this is no new load class. Note-on peaks with Phase Mod: 918.6k against
910.9k, +0.8% on today's worst. Tick model, deadline 1.01 × the patch's two-Contour peak: 1 lost tick on VA Crushed and PWM Tri Sqr, none frozen, none at 1.05 ×.
The real deadline still isn't known (see "Spread and the block deadline").
