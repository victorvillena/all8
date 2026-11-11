# Argon8 wavetables (stock Argon, `tools/argon_wavetables.py`)

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## Argon8 wavetables (slave 3.2)

Tool: `tools/argon_wavetables.py` (`extract` dumps the stored banks as WAV, `build` writes a flashable
set with replaced banks). On hardware: custom names display and bank changes work. The wave display fix
is not yet tested there.

- **Renderer** `0x419228(float *out, int len, uint bank, int wave)`: `bank` 0x00–0x23 (36 banks) plus 0x7E
  (a special square; 0x24–0x7D render nothing), `wave` 0–4 (5 waves per bank; wave 4 is the switch default).
  - Banks 0x00–0x17 call generator functions (procedural, not yet mapped). Banks 9 and 10 also copy
    3 stored waves.
  - Banks **0x18–0x23 (60 waves)** copy 1024 int16 samples from flash × 1/32767.
  - Bank 0x1B's samples live in `.data` (RAM 0x204005EC, copied at boot from flash 0x4964CC+0x5EC).
  - The compiler folded each wave's first sample into a `vldr` literal. 33 of these are single-use
    (safe to patch). Four (0x419944, 0x41A4A0, 0x41A7B8, 0x41A104; all 0) are shared by 6/7/3/6 waves,
    so those slots need sample 0 = 0.
- **Mip builder** `0x41aa48(len=1024, osc, bank)`: renders the 5 waves into RAM 0x2040C9C0. Each one
  goes through an FFT (complex FFT @ 0x44AE3D, instance @ 0x49366C), and 12 band-limited levels are
  built by halving the harmonic count. A per-oscillator mode byte (RAM 0x2040A0D4[osc]) of 9 or 10
  caps the harmonics at 256 or 128. So the firmware band-limits any single cycle it is given.
- Only the slave renders waves (the master has no bank switch). Within the scanned literal pools,
  nothing besides the renderer references the stored samples. Pointer arithmetic from other
  bases can't be fully ruled out statically.
- The slave also holds 34 cycles of 256 interpolation-pair words, `(x[n+1], x[n])` per 32-bit word, at
  0x44F3EC–0x4573EC (sine @ 0x451FEC, saw @ 0x44F3EC, …). These are probably the basic/LFO shapes, not yet traced.
- Panel parameter table @ 0x453374 (260 × 32-byte records: `01 00 id16 min max f6 f7 grp name`).
  Osc1 Bank = id 62, max 35. Osc2 Bank = id 63, max 126 (the meaning of 126 vs 35 isn't known yet).
  Osc Wave = id 16/17 (0–127), WavMod = id 3/13 (0–32).
- **Bank names are panel-only.** They are not in the wave data, the slave, or the master. The panel's
  parameter display routine `0x41CFE0(kind, value, out)` handles `kind` 10 (Osc1 Bank) and 11 (Osc2 Bank)
  as a chain of `if (value == n)` branches. Each branch copies a literal string with an **inlined,
  fixed-length strcpy** (strlen+1 bytes). Strings sit at 0x449ED8–0x44A01C. Values 0x00–0x23 = the 36
  factory names. Osc2 only: 0x7B "PWM", 0x7C "Clocked Noise", 0x7D "Sine Noise", 0x7E "Square Noise"
  (hence its max of 126). 0x24–0x7A display an empty string.
  - Renaming in place means a new name can't be longer than the old one; shorter names are padded with NULs.
  - The tails "1" (0x449EE0) and "2" (0x449EE8) of "002 1"/"002 2" are also used by unrelated code
    (0x419BB2, 0x419BC4, 0x41EA56, 0x419BF6, 0x419C08), so don't edit them in place.
  - Each bank's pointer literal is loaded once, so pointing it at a new string in free panel flash is safe,
    but the copy length stays fixed. Longer names, or names for added banks, need the branch replaced by a table lookup.
  - **What `argon_wavetables.py build` does:** at 0x41D010 the routine runs `bls.w 0x41D1E8` (taken for kinds
    10/11). At that point r3 = value, r4 = output buffer, `{r4,r5,r6,lr}` has been pushed, and every case returns
    with `pop {r4,r5,r6,pc}`. The tool retargets that branch to a 32-byte stub appended at the old image end
    (0x456E00):
    - `value ≤ 0x23` → strcpy from a 36-entry pointer table (stock entries keep their original strings);
    - otherwise → `b.w 0x41D1E8`, so the Osc2 extras and blanks behave as before.
    - 0x41D1E8 has no other entry. Names are capped at 13 characters ("Clocked Noise" already uses this path)
      and limited to the panel's name-entry charset @ 0x452694.
    - Assumption: the panel's Bank value is the same number the slave renderer switches on. The panel's wave
      display indexes its table by the same value (below).
  - **Keep every patched Argon panel a whole number of 512-byte pages** (confirmed on hardware). The stock panel
    is an exact multiple (0x46E00). A build whose image ended half-way through a SAM4E page hung as soon as its
    appended stub ran, so the Argon panel bootloader apparently doesn't program a partial final page.
- **The panel draws the oscillator wave from its own copy**, not from the slave. Table @ 0x44AAA8: 36 banks ×
  5 waves × 128 bytes (to 0x4504A8), entry `bank * 5 + wave`, read only by the draw code at 0x41F136/0x41F290
  (pool word 0x41F348). Each byte is 0–62 with 31 = zero; it is drawn as `63 - b`, so positive is up. The draw
  routine crossfades entry `c` and `c + 1` with `c = Wave >> 5` and weight `(Wave & 31) / 32`. One path first
  converts the 128 points to floats (`(63 - b) / 31.5 - 1`, RAM 0x2000E434 + slot·0x200) and runs them through
  0x418AA1, the WavMod (`wavmod(pts, 128, mode)`, ported to Iron's master: see "Argon oscillators on Carbon").
  - Factory entries for banks 0x18 and 0x1A–0x1F match the slave samples as `round((s / 32767 + 1) * 31)` at
    every 8th sample (±1). Entries for **0x19 and 0x20–0x23 don't match their slave waves or any other slave
    data**, so the stock display already differs from the sound there. The slave renderer copies those banks
    straight from the addresses in the tool, so the sound side is right.
  - The build rewrites the entries of replaced banks in place (no size change). `--stock-names` still does this.
- Free slave flash: image ends at 0x499B00. The MCU must be a 384 KB-SRAM SAM E70/S70 (SP = 0x2044FD08),
  which come with ≥1 MB flash, so there is ≥ ~360 KB free for added banks.

Next steps for *adding* banks (instead of replacing): hook the renderer's `0x24–0x7D` default case to
read from a table appended after 0x499B00. Then raise the panel's Bank max (record @ 0x4534B4/0x4534D4)
and check whether the master clamps or rescales the bank value on its way to the slave.
