# MODALapp: connection, editor patches, patch import

Part of the firmware notes. `../NOTES.md` has the overview, the standing rules and the index of sections.

## MODALapp connection (`tools/modalapp_patch_macos.py`)

MODALapp 3.0 (51), macOS arm64: a JUCE app built at -O0, stripped but with RTTI. Addresses are arm64 VMAs (file
offset = VMA − 0x100000000). The panel is the USB MIDI device (its descriptors: "Modal Electronics" / "CARBON8"
at 0x448C84).

**The copy.** `build` finds the stock app in `/Applications` by its bundle identifier (or takes `--app`), checks its
version and the SHA-256 of its arm64 code, thins the executable to arm64 with `lipo` (the Intel build isn't
supported), patches it, copies the bundle with `ditto` and signs it ad hoc with `codesign`, without the App Store's
team entitlements. The copy has its own name and bundle identifier (`com.modalelectronics-wt.modalapp.custom`), so
it has its own preferences and sandbox container and App Store updates don't touch it. A later MODALapp version is
refused until the tool is ported to it.

**Handshake** (recorded on an Argon8M running Iron; the stock and patched apps send the same):
1. The app opens the port whose name matches a model record (CARBON8) and creates the device object
   (`MMK_Carbon_8_Device`, vtable 0x102B0DC18). It sends `F0 00 21 07 64 01 01 F7`.
2. Panel (0x42F978, broadcast `64 01 01`, answered only while [0x2000A174] is set):
   `F0 00 21 07 1D 01 02 <session 0x200050B4> <variant 0x20000208> F7`. The variant is user-signature byte 4,
   copied at boot (0x437EF8). The bootloader answers `01 7D` instead.
3. App state "Connecting" (0x100C44BDC): session 0 or 0x7F → it claims the unit with `… 1D 01 04 7D F7`
   (or 0x7E, chosen by 0x100003AA8); 0x7E means this instance; any other value means another app holds the unit
   ("Busy").
   The session byte stays set until power-off or a new `01 04`, so a script that claims it locks the app out.
4. App sends `F0 00 21 07 64 01 03 F7`. The panel (0x4304AE) dumps its state: the edit buffer as a patch dump
   (`1D 02`), the patch name (`1D 03`), `1D 04`, CCs/NRPNs, the sequence name (`1D 11`), transport, `1D 09 01 01`
   (version 1.1), `1D 2E` (54 bytes), `1D 19`, and forwards the request to the master. The master (0x441372)
   sends the current sequence as `1D 10` chunks, the last of which is 17 bytes.
5. State "Identifying": the device's identify method (vtable +0x70, Carbon 0x100BF4790, same code for every
   model) returns Application for a 17-byte message with byte 5 = 0x10, Bootloader for `01 7D`.

**Model records.** The static initializer 0x100C29D40 fills a map (global 0x102BFCFC8) with one record per model:
name (+0x08), short name (+0x10), display name (+0x18), lower-case name (+0x20), model byte (+0x28), flags,
variant letters (+0x40, `_` = plain) and a bitset (+0x48). ARGON8 and COBALT8 have "_MX", COBALT5 "S", CARBON8 "_". The consumers walk the letters to make one entry
per model and variant (0x100E12050 also builds the online manual URL from it). A Carbon reply with variant 2
(8M) completes every step above, but the app never lists the unit. With CARBON8's letters repointed to "_MX"
(`adrp`/`add` at 0x100C2A394, the string at 0x101AF96C6) it is listed. The Carbon device's 0x100BF68E0 sees every
message and, on `01 02` or `01 7D`, sets the device tree's Suffix from the variant byte: 2 "M", 4 "X", else "".

**Display name.** The record's strings are set at 0x100C2A340–0x100C2A35C: +0x08 and +0x18 both point at
"CARBON8" (0x101AF25D1), +0x10 at "CA8", +0x20 at "carbon8". With +0x10 and +0x18 pointed at marker strings,
the app showed the +0x18 one wherever it names the connected synth (checked on hardware), so
+0x18 is the display name. 0x100AC023C returns +0x10 or +0x18 for a model byte, depending on a flag; the
manuals menu (0x100E12050) builds its URLs from +0x20. The tool leaves +0x08, +0x10 and +0x20 as they were.
It puts the new name, followed by a copy of "CA8", in the zero padding at the end of __TEXT
(0x102A6A9B0–0x102A6C000), and rewrites the six instructions from 0x100C2A348:
`str x9 (+0x08)`, `adrp/add x10, name`, `str x10 (+0x18)`, `add x10, #len+1`, `str x10 (+0x10)`.

**Telling Iron from Carbon** (`iron-name`). Checked against the running app with a stand-in synth, **not
with a synth**. The display name above is a record's, so it names every Carbon-based firmware alike; this names the
one connected.
- *What's shown.* Each device has a ValueTree (0x100C2B700, `device` + 0x18), made when its port appears, with Name
  (the record's display name) and Suffix. The tab's title, `Modal_Tab_Button` 0x100DF9D58, is Name + Suffix, split at
  the first non-letter into two strings (+0x2E8, +0x2E0). So an 8M says CARBON8M. Its
  listener (0x100DFAF68) only rebuilds the title for Suffix (+0x318), so writing Name alone changes nothing on screen.
  The Device Selection Box (0x100DE38DC) reads Name when it's built. The record lookups don't use the tree's Name: device
  creation (0x100AB61D0) matches the port name, record +0x08, and the plugin's restore (0x100E993F8) record +0x10.
- *The signal.* The layout bit, +0x27 bit 4, of a `1D 02`. `ap_state_record` sets it unconditionally in the connect
  dump, a patch load has it, and none of the 300 Carbon records in the corpus do (their +0x27 is 0-7). So no firmware
  change: `argon_dump` calls `show_iron`. Order on connecting, all on the message thread: tab built with CARBON8, then
  `01 02` sets Suffix, then the dump. The editor exists before any of it.
- *The change.* `show_iron` sets Name to `IRON8`, then Suffix to " " and back to the letter it held: Suffix has to change
  for the title to be rebuilt, and a dump doesn't change it. So the 8M / 8X letter stays the app's own, from the variant,
  and a custom name gets it too. The letter is read as "M", "X" or neither, as those are all 0x100BF68E0 sets, and
  `tree_get`'s reference doesn't outlive the first write. It's skipped when Name is right already. Nothing puts the old name back: dumps
  without the bit prove nothing (a stored record might lack it), and none is needed, as a port that goes and comes back
  gets a new tree and tab.
- *`--device-name` / `--set`* give the name to the glue (at the block's +0x10); only with `iron-name` off do they patch
  the record.

Checked with a script that speaks the handshake on virtual CoreMIDI ports called CARBON8, the patched app
connected to it under lldb (a copy with its own bundle identifier and `get-task-allow`) and a breakpoint at
0x100DF9E9C reading the title strings: `IRON8`, `IRON8M`, `IRON8X` on variants 0, 2, 4 with the bit, `CARBON8` /
`CARBON8M` without, following the port as it goes and comes back; also `--device-name`, `--set` and
`--no-iron-name`. **Not checked:** the Device Selection Box's list, the real connect dump reaching the app, and
anything with a synth. Traps: the script's patch name needs bank and slot at bytes 6 and 7, or the app crashes on
its index, and breakpoints on `getProperty` slow the dump's decoding by tens of seconds.

**Iron's colours** (`iron-colour`). Checked against the running app with a stand-in synth, **not with a
synth**.
- *Where the colours are.* One holder (getter 0x100251564, global at 0x102BFCFB0) has every LookAndFeel: Argon +0x5D0,
  Cobalt +0x7C0, Carbon +0x9C8 and +0xBB8 (`CarbonLookAndFeel`, constructor 0x1002656B8, argument 0 and 1), Element
  +0xDA8. The Carbon sections take one of the two at construction, so all Carbon-based synths share them. The colours
  are a juce::Array at LookAndFeel +0xE8 of {ID, ARGB}, sorted by ID (`setColour` 0x10169B110). The panels are
  0xFF888888 (Argon's 0xFF5D7080).
- *The change.* `swap_colours` rewrites the array's values through a table of grey and rust pairs, one way or back.
  `sendLookAndFeelChange` (0x101657A70) on the top level (0x1016453EC) repaints. The dark panels (0xFF272727) stay: the
  mod slots' menus keep the fill they were given at construction, so a warm dark tone left bands of grey in them.
- *When.* Modal_Tab_Bar has the tab on show at +0x1D0, and each tab its device's tree at +0x470. 0x100E010B4 is called
  after any change of tab, added or removed tabs included, so `iron_tab_show` wraps it. `show_iron` asks too, for the
  connect dump. Both read the tab on show's Name, so a dump from a unit in another tab changes nothing.
- *Contrast.* The labels share the panels' dark tone. Labels on the panel: stock 2.27:1 dark and 3.06:1 light; the
  first try (0x8E4B2C, 0x55291A) was 1.86:1 dark, so the panel went lighter and the dark tone darker (0x9A5230,
  0x381A0F): 2.74:1 and 4.99:1.

Checked by rendering in the app (`cacheDisplayInRect:` from an lldb expression): rust panels (0x9A5230) with the
bit, grey (0x888888) without it or with `--no-iron-colour`, following connects and changes of tab between an
`IRON8M` and a `CARBON8X`; all six lower pages are rust. **Left grey:** one line in the filter graph (0xFF505050,
set at construction). **Not checked:** menus that pop up, tooltips, the small-screen layout and anything with a
synth.

**Carbon editor: Core names, Contour labels, waveform** (`cobalt-cores`, checked on hardware):
- A header holds `static const char *[]` lists: 56 Core names, then 56 Contour knob names, then the XCore modes,
  LFO shapes and so on (first copy at 0x102A7B200). Each of the 258 compile units that include it builds its
  own `juce::StringArray` from them at startup: `mov w8, #0x1c0 ; mov x2, x8 ; adrp/add x1, table ;
  bl memcpy`, then `bl 0x101177420` (StringArray(this, &{ptr, count}), count 0x38).
- Oscillator section: constructor 0x1009C4E8C (vtable 0x102AF9B68). The Core sliders (+0x1E8 / +0x1F0) get the
  range 0..size−1 of the section's Core list (0x102BDC3F0) and its names as items. The Contour labels
  ("Sync Amount 1") come from the Contour list (0x102BDC408) by Core value (0x1009C8394). CC 0x3E / 0x3F
  (Osc1 / Osc2 Core) from the synth go through 0x1009C95F4, which sets the slider (clamped to the range), the
  waveform (0x1009C8598) and the label.
- The parameter tree itself allows 0–127 for Osc1Core / Osc2Core (0x100AA5BE0). The Carbon device's
  value-to-text (0x100BFCBAC) reads its own copy of the Core list.
- Waveform graph (widget +0x1C8 of the section's +0x188 / +0x190 sliders; class built at 0x100DCF3D8): Core at
  +0x5380, mode at +0x537C, parameters at +0x5368 (the Carbon editor only sets the first, Contour), samples at
  +0x12C. Every graph builds all three renderers (+0x5130, +0x5148, +0x5270). Mode 2 (Carbon,
  0x100DD02AC → 0x100DCC2D8) indexes a 56-entry table (0x101B7D630) by Core. Mode 1 (0x100DD021C →
  0x100DC0580, renderer +0x5148) switches over Cobalt's algorithm numbers: 0–39 in the panel's order, plus
  more (0x28–0x36), probably for Cobalt5S.
- The tool hooks every list's `bl 0x101177420` with a stub that copies the 56 pointers and appends the 40 Cobalt
  names or Param A names. It puts a stub in front of 0x100DD02AC that renders Cores ≥ 56 by setting
  +0x5380 to Core − 56, calling 0x100DD021C and restoring it.

**Carbon editor: filter Types** (`cobalt-filters`, checked on hardware):
- Each of the same 258 compile units builds three filter Type lists at startup with variadic StringArray
  constructors (x1 = StringRef of the first name, x2–x7 and the stack for the rest): Argon's (`bl 0x10000B334`),
  Cobalt's (`bl 0x10000B3AC`: Reso LP, Balanced LP, Balanced HP, Balanced Phase, then the SVF/ladder types) and
  Carbon's (`bl 0x10000B604`, 34 names: SVF LP/BP/HP … Lad Adj Phaser, in the firmware's Type order).
- Carbon filter section: constructor 0x10098000C (vtable 0x102AF56B8). Its controls live in a "GraphTree"
  ValueTree (FilterType, Cutoff, Resonance, Warp, FilterCutoffScaling; message IDs 0x2A, 0x22, 0x23, 0x21,
  0xC5). 0x100981150 fills the Type slider (+0x1C0 of the +0x38 control) from the section's list (0x102BD9A20)
  and sets its range to 0..size−1.
- Filter graph: 0x100DBA5E0 (vtable 0x102B21428), mode at +0x15C (the Carbon section creates it with 1). The
  update (0x100DBCBA0) reads the first four GraphTree values and calls the mode-0 renderer 0x100DBC93C (Cobalt:
  0–1 Reso/Balanced LP, 2 Balanced HP, 3 Balanced Phase, 4–5 SVF, 6–30 ladders) or the mode-1 renderer
  0x100DBCA80 (Carbon: 0–1 SVF, 2–7 dual, 8–32 ladders, 33 Lad Adj Phaser, which shares Balanced Phase's
  drawing 0x100DBAFBC). Both take (graph, type, cutoff, reso, fourth).
- The tool replaces each `bl 0x10000B604` with a stub that builds the list from the same 34 names (read from the
  call's arguments) plus Cobalt's four. It also puts a stub in front of 0x100DBCA80 that tail-calls 0x100DBC93C
  with Type − 34 for Types ≥ 34.

**Carbon editor: Param B** (`param-b`, checked on hardware):
- The app talks to the Carbon editor's sections in firmware parameter IDs. A section sends an ID ≥ 0x80 by
  turning `B0 id value` into CC 99/98/38/6 with a copy of the firmware's ID → NRPN switch (one copy per compile
  unit: 0x100BFAE70 for patch dumps, 0x1009C8608 in the oscillator section, …; jump tables of 0x47 entries).
  A patch dump (`1D 02`) is decoded by 0x100BFAA00 through the offset → ID table 0x101B71E40 (+0x66 was 0,
  +0x67 0xB7) and that switch, and the resulting CCs go to the device's listeners (0x100ACE740).
- Each editor has its own MIDI router (Carbon's in 0x100A01xxx; 0x1001F1EA0 is another editor's). It sends
  each ordinary CC to its sections by a per-CC bit mask, but CC 99/98/6/38 go only to one section (the call at
  0x100A02010) and to a JUCE NRPN detector (editor + 0x430). Completed NRPNs it knows (36:0 Drift, 36:9 Free
  Run, …) go to their section as `B0 id value`. That detector completes on CC 6, and the firmware sends CC 6
  (0) after CC 38 (value), so it would report 0 for these 36:x values; it isn't used for Param B.
- The oscillator section (0x1009C4E8C, allocated with 0x298 bytes at 0x1009FA114, editor + 0x280) is
  allocated with 0x2B0: +0x298 / +0x2A0 are the Param B knobs (the Contour knob's class: `make_unique`
  0x1000A0CE4, setValue at vtable +0x90, title Label at +0x1D0), +0x2A8 / +0x2A9 the last CC 99 / 98.
  Stubs: the end of the constructor makes the knobs; the destructor deletes them; the slider listener
  (0x1009C7884) sends them through the section's switch (patched for 0xB4/0xB7) and 0x1009FFAC4; the router's
  call at 0x100A02010 also hands CC 99/98/6/38 to the oscillator section, whose MIDI handler (0x1009C95F4) then
  tracks 99/98 and sets the knob on CC 38 of 36:13 / 36:14; the Contour label update (0x1009C8394) titles the
  knob. Both directions put the value in the graph's second parameter, 0x100801EC4(value, graph, 0, slot 1),
  which the Cobalt renderer reads as Param B.
- Layout (resized 0x1009C6C98): components are placed on a grid with 0x1000A1DF8(row, column, width, height,
  grid, component). The desktop grid is 40 columns × 72 rows; the small-screen grid (screen side ≤ 500
  points, flag +0xFBD of the settings object) is 30 × 36. On the desktop the Core menus and waveforms move 4
  columns inwards and the knobs take columns 0–8 and 32–40, rows 14–32. On small screens the waveforms narrow
  to 7 columns and the knobs (4 × 6) go beside them.

**Carbon editor: Multi panel** (`multi`, checked offline only):
- The editor (CarbonSection, constructor 0x1009F5C70, vtable 0x102AFB7F0) has a desktop grid of 60 × 48. Row 40,
  48 × 20, is shared by the Preset Manager (+0x300, 0x1009D4278), FX (+0x2C0), Sequencer (+0x2F8), Live (+0x2E8)
  and Settings (+0x308) panels, picked by the header buttons +0x378–+0x3A0 (Preset Manager, Modulation, FX,
  Sequencer, Keyboard, Settings). The small-screen layout uses 20 tabs instead (+0x3F0; 14 Seq, 15 Tracks).
- The Sequencer panel is a SequencerSubTab (vtable 0x102A9D7F8: 0/1 destructors, 31 paint, 40 resized),
  made by 0x100726454 (`operator new(0x178)`, the only allocation site, shared by five editors) with model 0x1D:
  a control panel (+0x158), a selection bar (+0x160) and the step/lane views (+0x130).
- juce::Component is 0xF8 bytes (vtable 0x102B5CB10, 51 slots after MouseListener's 11: 11 setName, 12
  setVisible, 31 paint, 40 resized). Helpers: addAndMakeVisible 0x10165495C, addChildComponent 0x101654798,
  setBounds(Rectangle) 0x10163B65C, getLocalBounds 0x1016451A0, findColour 0x101647248, fillAll 0x10127DC74.
- The Linked Seq menu (+0x330) is the menu class the Core menus use: a 0x2B0-byte slider (constructor
  0x10067C46C; title Label at +0x1C0, value Label +0x1C8, items +0x278). Items 0x10067D544(menu, index,
  String&), set value and text 0x10067D290(d0 value, menu, notification), range 0x1016DF9F8. It is an
  ArgonTextSlider (vtable 0x102AC8690) and paints with its LookAndFeel's colours 0x21070010–16. The header
  sets two extras on Linked Seq: 0x10067D690(menu, 1), a compact style that hides the title and makes the
  whole control the box, and 0x10067D620(menu, colour), the box's fill (the editor's 0x21070003; in a panel
  it drew black boxes). The oscillator section's Core menus use neither; the Multi page follows them. The editor's
  slider listener sends Linked Seq as `B0 B6 value` (NRPN 36:3). Sending: 0x1009FFAC4(editor, nrpn[12], 1).
- Preset Manager (vtable 0x102AFABB8): Patch / Seq / FX list buttons +0x1E8 / +0x1F0 / +0x1F8, kind at +0x498
  (0/1/2), Seq Bank +0x218 and FX Bank +0x220 buttons. Its right-click menu 0x1009D8174(this, event, kind, bank)
  offers Export / Import (Exp / Imp Banks on a bank button), and Rename except for sequences.
- Sequence data: the master answers `64 01 03` with the RAM sequence (`1D 10` chunks after 0x441108) and
  receives `1D 10 02 <n>` into RAM (0x441794); neither touches the multi in slot n's first 12 bytes.
- The binary uses LC_DYLD_INFO_ONLY (not chained fixups), has 112 bytes free after its load commands, and
  0x1B58 zero-filled bytes at the end of __DATA (after __common at 0x102BFE4A8). The tool inserts a 0x4000-byte
  r-x segment `__MULTI` before __LINKEDIT (VM 0x102C00000, LINKEDIT moves up by 0x4000 in memory and in the
  file, with every linkedit offset) and puts the glue's globals at 0x102BFF000. codesign re-signs it.

**Patch files and their model** (`cobalt-import`, checked offline only):
- A patch file is one patch dump, 137 bytes: `F0 00 21 07 <model> 02 <bank> <slot> <128-byte record> F7`. Byte 4 is
  the model (0x18 Argon8, 0x19 Cobalt8, 0x1D Carbon8), so it names the synth a file was made for. Bank/slot are
  where it was stored (n / 100, n % 100). No name inside: the app takes it from the file name.
- Carbon import: CarbonPresetSection::selectFilesForImport's FileChooser callback (std::function vtable
  0x102AFB1A0, call operator 0x1009F02DC → 0x1009F0B48) collects the `*.syx` files into section + 0x5B8, then
  0x1009DACFC asks for confirmation. Per file, 0x1009E1388 checks the size (0x89), reads the whole file into
  `x29 − 0xA1` (`blr` [vtable +0x20] at 0x1009E156C), and requires F0 (0x1009E1574) and F7, the Modal ID
  (0x10001C164), model 0x1D (0x1009E15B4, "' is not a CARBON SysEx message.") and type 02 ("' is not a CARBON
  patch."). The name must be valid (0x10016C2B0); then bytes 1–135 are queued to be sent (0x10015ED40,
  section + 0x518). The same function has the sequence and FX variants. It's the Carbon editor's only 137-byte
  read (`mov w2, #0x89`; the others belong to the other models' sections). The shared code at 0x100169278 with
  "' contains <model> … and cannot be imported as an Element patch." (model names 0x10016B5E0) is the
  Element-family path; Carbon doesn't use it.
- Cobalt 2.1 slave Mix (0x439D40): m = Mix · (1/127), Mix ≥ 126 → 1.0; the voice is `o1 + m·(o2 − o1)`.
- Carbon 1.1 slave Level (0x41F3FC): Level · (1/127) (0x41F214) plus mod, × 255, linear interpolation in the
  256-float curve 0x452298 (≈ cubic: index 128 ≈ 0.12); values ≥ 1.0 give 0.99006 (0x41F20C).
- Conversion: hook 0x1009E1574 → stub → glue `patch_import` (tools/glue/app_import.c) in the `__IRON` segment.
  Model → 0x1D; Alg +0x31/+0x32 → Core 56 + Alg (Alg clamped to 39); Param B +0x09/+0x0A →
  +0x66/+0x67; Mix → Level1/Level2 = the Levels whose gains are closest to min(1, 2(1 − m)) and min(1, 2m) of
  full (so Mix 63/64 → 127/127, Mix 0 → 127/0, Mix 108 → 84/127); XMod +0x08 = XCore +0x65 = 0. The rest below.
- How the mappings were found: value names from each panel's value-to-text routine (Cobalt 0x41C888, Carbon
  0x41BB4C, `(record index, value, out)`), mod destination names from 0x41C180 / 0x41B420 and source names
  from 0x41BFF4 / 0x41B294 (`(value, out)`), all run in unicorn with `.data` copied as the reset handler does.
  LFO waveforms and rates from the slaves' LFO code, also run in unicorn.
- **Filter** (Cobalt record 15, Carbon 16): Cobalt 0–3 Reso LP, Balanced LP/HP/Phase → Iron 34–37; 4–5
  SVF LP/BP/HP, SVF LP/Notch/HP → 0–1; 6–30 the 25 L modes → 8–32 (same names, same order). Morph and Warp are
  ID 0x21 at +0x17 on both. **Cutoff Scaling**: Cobalt 0 Legacy, 1 Relative, 2 Bipolar; Carbon 0 Relative,
  1 Bipolar → Legacy refitted (see "Legacy Cutoff Scaling in imported patches"), 0, 1 (see also "Cobalt filters on
  Carbon": Carbon s behaves like Cobalt s + 1).
- **LFO patch bytes** (offset → ID tables, Cobalt master 0x453FEC, Carbon 0x452EE8; they differ only at +0x64
  /+0x65): Rate +0x1A / +0x23 / +0x60, Depth +0x1B / +0x24 / +0x0B, Shape +0x1D / +0x26 / +0x61 (IDs 0x27,
  0x32, 0x15), Sync bits 0/1/2 of +0x27 (both). Cobalt Mode: LFO1 +0x2A (ID 0x38), LFO2 +0x2B (0x39), LFO3
  +0x28 (0x36), each 0–41 Retrig, 42–83 Free, 84 Sngl. Carbon: +0x28 (ID 0x36) packs the three Modes at bits
  0/2/4 (0 Retrig, 1 Free, 2 Sngl; the panel's text routine takes the whole byte), and the same IDs 0x38/0x39
  at +0x2A/+0x2B are LFO1/2 **Transform**, with LFO3 Transform at +0x64 (ID 0x0C). Transform shows value − 63;
  the slave keeps value / 127 (setter 0x42A20E, LFO state +0xCC).
- **LFO rate**: both slaves' rate setters (Cobalt 0x4116BC, Carbon 0x41A5BC, `(value, lfo)`) store the same
  Hz for every value (0.0001 Hz at 0 … 18 Hz at 127) at voice entry +0. Both start voices at 1 Hz with
  increment 1/48000 and advance 128 × increment per 128-sample block (Cobalt 128 samples per block, Carbon
  64 values of 2 × increment at stride 2). With Sync on, both panels name the same 20 divisions over the same
  value ranges (4 Bar at 0 … 1/64 at 114). So Rate and Sync are copied unchanged.
- **LFO shape**: Cobalt's slave (0x41153C) turns Shape into one of 7 waveforms, 18 values each (0–17 … 90–107,
  108), stored at LFO state +0x81 (0x2040D044 + 0x90·lfo); generator 0x412E8C switches to `fn(out, state, _)`:
  0 sine 0x4118D4, 1 triangle 0x411AB8, 2 square 0x41249C, 3 ramp up 0x4120C0, 4 ramp down 0x4122A4, 5 S&H
  with a short exponential slew 0x411C10, 6 S&H gliding linearly to each new value 0x411E48 (random seed at
  state +0x7C, LCG multiplier 0xB5F99). Carbon's (0x41A768) takes Shape / 9 (clamped 14) → state +0xD5
  (0x2042EA84 + 0xE4·lfo), so the 9 values of a Shape sound the same; generator 0x41DBE0 switches over 15
  `fn(out, state, _, voices)` (Sine-Saw 0x41B35C … S+H Slewed 0x41D17C; seed at +0xD0). Rendered at Transform
  63, Sine-Saw/Sine PW are a sine, the three Tri shapes a triangle, the Ramp> and Ramp< shapes plain ramps, Sqr
  Leaky a square (Sqr PWM the same square inverted), S+H Ramped plain steps and S+H Slewed a linear glide. Best
  fits (64 points per cycle): sine → Sine-Saw within 0.03, triangle → Tri Vari within 0.023, square → Sqr
  Leaky, ramps → Ramp> / Ramp< Shaped within 0.01 except 1–2 samples at the jump (half a sample later on
  Carbon). The S&H pair is matched by kind (their random sequences differ): Cobalt 5 → S+H Ramped, Cobalt 6 →
  S+H Slewed. The converter writes the middle of each Carbon range (4, 22, 58, 67, 94, 121, 126).
- **Mod matrix**: sources are the same on both (0 LFO1, 1 LFO2, 2 LFO3, 3 MEG, 4 Note, 5 Velo, 6 Expr, 7 AftT,
  8–11 JS X+/X−/Y+/Y−). Destinations: 0–1 Osc1/2 A = Contour, 5–15 Osc1/2 Pitch and LFO1–3 Rate/Shape/Depth are
  the same; Carbon inserts LFO1–3 Transform at 16–18, so Cobalt 16–54 (Filter Cutoff, Reso, Morph, FEG/AEG/MEG
  ADSR + Amount, Voice Glide, Global Pitch, FX Amount, FX1–3 A–F) are Carbon 19–57. Cobalt 2 Osc Mix, 3/4 Osc1/2
  B have no Carbon equivalent (Carbon 2–4 are XMod, Osc1/2 Level). Depth is 63 = 0 on both. The converter:
  Mix → Osc2 Level, plus (same source, Osc1 Level, 126 − depth) in the first free slot; Param B slots → Iron's 61 / 62
  (`param-b-mod`; cleared to (7F, 7F, 3F) without it).
- Not converted: LFO Shape modulation steps through 7 waveforms on Cobalt and 15 on Carbon, so a mod slot on a
  Shape destination sweeps different shapes. The S&H waveforms are matched by kind only. Mix modulation needs
  a free slot to keep both directions. Allowed source/destination pairs (Argon has a table) weren't compared.

### Carbon editor: Iron's Argon features (`dump-layout`, `argon-cores`, `oscmod`, `argon-filters`, checked offline only)

Iron's Argon additions: types 96–135 (bit 7 in +0x65 bits 4/5), XCore 6–11, filter Types 38–45,
Distortion at +0x02, Free Run in bit 6 of +0x65. The glue is `tools/glue/app_argon.c`, linked into the
added segment (`__IRON`, 48 KB, shared with the multi's glue: the Mach-O header has room for
one more segment only), after a 16-byte head (the features' flags) and two trampolines (the stock first
instruction of the decoder and of the waveform update, then a branch back). Its globals (the knob's
Slider::Listener vtable, the live filter sections, the NRPN state) are at 0x102BFF400 in the zero-filled
end of `__DATA`. With any of these features the name lists' data (tables and strings) moves into the
segment too: the editor block in `__TEXT`'s padding had 0x260 bytes left. The list stub's stack copy grew
from 128 to 160 pointers (136 types).

- **dump-layout**: `argon_dump` replaces the decoder 0x100BFAA00. It decodes a copy with +0x02 = Free Run
  (0/1, from bit 6) and +0x65 = XCore (bits 0–3), then sends 36:17 (Distortion = +0x02) and, per
  oscillator with its bit set, 36:15 / 36:16 (CC 6 = 1, CC 38 = the type's 7 bits) to the same listeners,
  as CC 99/98/6/38 built with controllerEvent. The router hands them to `argon_midi`.
- **argon-cores**: Core and Contour lists +40 (Iron's names; Contour "Wave"), Param B titles ("WavMod" on
  the banks and Square Noise, "Param B" on PWM, Clocked and Sine Noise), parameter list max 135 (`mov w7`
  at 0x100AA5C74 / 0x100AA6174). The Param B listener stub asks `argon_osc_listener` before the stock
  listener: a Core menu at 128–135 sends 36:15 / 36:16 (CC 6 = 1) through the section's sender (+0x168)
  and updates titles and waveform itself. `argon_midi` sets the menu to 128 + CC 38 on 36:15 / 36:16.
  `argon_osc_graph` replaces 0x1009C8598: banks → set_graph(widget, bank, 0) and WavMod = Param B · 33 >> 7
  (0x100DCFC60); 132–135 → modes 3–6. The Param B stubs' graph path calls `argon_wavmod`, which sets the
  WavMod when the graph is in mode 0 and the WavMod menu to Param B · 33 >> 7.
  WavMod menus: the oscillator section is allocated with 0x2B8 bytes (the Param B allocation stub zeroes
  +0x2B0, `struct oext`). The Param B constructor stub calls `argon_osc_attach` (two ArgonTextSliders,
  `menu_ctor` 0x10067C46C, title Label +0x1C0, 33 items with 0x10067D544, range 0–32, hidden children with
  their own Slider::Listener), the destructor stub `argon_osc_detach`, and the layout stubs
  `argon_osc_cells` before the grid layout: desktop (17, 0 / 32, 8, 12), centred on the knobs' (14, 0 / 32,
  8, 18) at the Core menus' height; small screens the knobs' own cells. `argon_osc_graph` (every Core
  change) shows the menu on the banks and Square Noise and the knob elsewhere (Component::setVisible,
  vtable slot 12 of the knob's Slider at +0x18 and of the menu). A menu change sets the knob (no
  notification), sends 36:13 / 36:14 with the lowest Param B that picks the WavMod, ⌈w · 128 / 33⌉, and
  updates the graph.
- **oscmod**: the XCore lists (header entry 112, `mov w8, #0x30`, 258 builds) get the 6 OscMod names.
- **argon-filters**: filter lists +8 (Iron's names). The filter section is allocated with 0x220 bytes
  (0x1009FA284) and keeps a `struct fext` at +0x210. After its constructor (the call at 0x1009FA2D0, x1 =
  the editor) `argon_filter_make` adds the Distortion knob (ArgonRotarySlider, the Contour knob's class:
  `make_knob` 0x1000A0CE4, Slider at +0x18, title Label at +0x1D0, setValue at vtable +0x90) with its own
  Slider::Listener, and an ArgonFilterGraph (0x250 bytes, constructor 0x100661038(this, sender = 0)) as a
  hidden child of the Carbon plotter (+0x1A0), with the section's Cutoff / Reso / Warp sliders attached
  (its rebuild 0x1006614BC returns at once without Cutoff and Reso sliders: the first build drew nothing)
  and setInterceptsMouseClicks(false, false) (0x101646F38; flags at +0xF0, bit 3 ignores clicks, bit 4
  allows the children's). Its paint (0x1006615E0) takes its colours from the LookAndFeel
  (0x101657DE0(laf, id)): 0x21070010 background, 0x21070009 outline, 0x21070013 the curve (stroke 1.5)
  and its fill. The Carbon editor's LookAndFeel doesn't set 0x21070013, so JUCE's fallback, black, was
  drawn; the Carbon graph's paint (0x100DB2620) strokes its curve in 0x21070036 (Component::findColour).
  The lookup at 0x100661654 goes through `argon_graph_colour` (graph at [x29 − 0x70]), which asks for
  0x21070036 for the glue's graphs and leaves the Argon editor's alone. The Carbon renderer stub calls `argon_filter_render` first:
  for Types 38–45 it writes Cutoff / Reso / Warp to +0x210 / +0x214 / +0x218, setType(Type − 38),
  rebuilds (0x1006614BC), shows and repaints it; for others it hides it. The destructor's body call
  (0x1009813BC, the only one: every destructor path goes through 0x1009813A4) deletes both first; the
  graph's own destructor doesn't remove its slider listeners, so the glue does (0x1016EB058(slider, graph
  + 0xF8)).
  Layout: the two grid layout calls (0x1009817A8 small, 0x100981BB4 desktop; `this` at [x29 − 0x40])
  go through stubs that add the knob's cell, lay out, and set the graph's bounds to the plotter's; the
  Type / Cutoff Scaling grid_add calls get new cells.
- **cobalt-import**: with dump-layout, Free Run (Cobalt +0x02) → +0x65 bit 6 and +0x02 = 0, and Cutoff Scaling →
  +0x27 bit 3 with the layout bit (`import_tab.flags`).

Filter section grid (resized 0x100981524; cells row, column, width, height). Small screens, 36 rows × 16
columns: title (0, 0, 14, 4), plotter (5, 2, 12, 6), Type (12, 4, 8, 4) → (12, 1, 8, 4), Cutoff (17, 1, 7, 9),
Scaling (18, 9.5, 4, 4) → (12, 10.5, 4, 4), Reso (26, 1, 7, 9), Warp (26, 8, 7, 9), Distortion (17, 8, 7, 9).
Desktop, 72 × 40: title (0, 0, 10, 6), plotter (3, 5, 30, 16), Type (22, 9, 22, 12) → (22, 2, 22, 12), Cutoff
(33, 0, 20, 18), Scaling (36, 24, 12, 12) → (22, 26, 12, 12), Reso (54, 0, 20, 18), Warp (54, 20, 20, 18),
Distortion (33, 20, 20, 18).

The waveform graph's modes, from its update (0x100DCFB80: 0, 4, 7 → 0x100DD0058, 1 Cobalt, 2 Carbon) and
draw (0x100DCFA24: one function per mode 0–8): mode 3's draw reads the first parameter and has no random
calls (PWM); 4–6 call rand (the noises). The Argon editor maps its slider to (bank, mode) in 0x1006ED678:
below 36 (24 on one variant) bank = value, mode 0; above, mode = clamp(value − 36 + 2, 2, 6).

ArgonFilterGraph's drag handler (0x100661910) checks its Cutoff / Reso slider pointers (+0x1E8 / +0x1F0).
With sliders attached it sets them with dontSendNotification (no MIDI) in every mouse mode, and in mode 0
(the default) also sends CC 34 through +0x238 (null here), hence no mouse clicks on it.

Checked offline: every patch site is stock (`check`), every combination of `--no-*` plans and applies, the copy
builds and signs. In unicorn (the patched binary mapped, the app functions the new code calls stubbed): the dump
decode, the waveform modes and WavMod, the Core listener and NRPN in, the name lists from real list sites (136 /
136 / 12 / 46 names), the Param B titles, the Distortion knob, the Argon graph, the layout cells, the router and
the renderer stubs. Not checked: how the knob, the moved menus and the Argon graph look, and anything with the
synth.

Still open: the Warp knob titled "Morph" on Types 34–45; WavMod value names on the Param B knob; greying out
Distortion on Types 0–37.

### Carbon editor: Spread and Osc2 Tune Mode (`spread`, `tune-mode`, checked offline only)

**What reaches the app.** There are two kinds of `1D 02`:
- *Patch load:* the master sends its edit buffer, packed by 0x42F878 (a byte copy, `& 0x7F`), and the panel forwards it
  to USB raw (0x430EBC, 0x425254 with flag 1) while an editor is connected. It has the layout bit, Spread at +0x63, Tune
  Mode in bit 5 of +0x27 and the types' bit 7 in +0x65.
- *Connecting:* the panel answers `64 01 03` (0x4304AE) with 0x426370(0, 0, 0, 1). A null record makes it copy **the
  panel's own patch**, `& 0x7F`, to its stack. That copy has Cutoff Scaling at +0x63, the Syncs alone at +0x27, the
  types' bit 7 at +0x31 / +0x32 (so masked away), and neither Spread nor Tune Mode, which are RAM bytes (SPREAD_RAM,
  TUNE_MODE_RAM). Sent as it is, Spread would show 0, Tune Mode Semitones, and a type above 127 its low 7 bits.

**The fix is on the panel** (`ap_state_record`, `iron.py`): the master has no request that sends the edit buffer without
side effects (of its `1D` commands, those read all apply or re-init a patch; not all of the ~60 were read). A stub
replaces the end of the null branch (`add r4,sp,#4 ; b 0x426382` at 0x426452) and fixes the stack copy in place, so
no second buffer is needed: +0x27 gets the Syncs, Cutoff Scaling, the layout bit and Tune Mode, +0x63 Spread, and +0x65
the types' bit 7 beside XCore and Free Run. The panel's own copy isn't touched. Only the state request passes a null
record (the other caller, 0x428DD4, forwards a received record). `argon_dump` needed no change, and still sends 0 for
Spread and Tune Mode on a record without the layout bit, which is what an older Iron answers. The stock app reads a
connect dump as wrongly as it already read a patch load's.

**Checked** (unicorn, both builds): the panel booted through its reset handler, a record loaded through the real
receive 0x428D34, edits through the real setter, then 0x426370(0, 0, 0, 1) called directly (not through the
0x4304AE handler). Distortion, +0x27, the types, Spread, +0x65 and both Param Bs come back as sent; a record
passed in goes out untouched. The panel's offset → ID table needs 0xB4 at +0x66 for this, as the slaves' and the
master's have: without it a patch load leaves the panel's Param B 1 at its last value. Some bytes aren't kept,
unrelated to this: +0x5F (Linked Sequence, 127 reads 100) on a real patch, and +0x2D, +0x3A, +0x42, +0x49 on
random records only (not traced). Not on hardware.

**Spread knob.** The Argon editor's own (setup at 0x1006E9F74): ArgonRotaryTextSlider, 0x250 bytes, make_unique 0x1000DF3F0,
a juce::Slider at +0, title Label +0x1C0, value Label +0x1C8, value texts in a map at +0x220 (0x100679BC8(slider, value,
String&)), 0x100679C0C(slider, 1) sets +0x240, setValue 0x100679A44(d0, slider, notification), `String(int)` 0x10115DAF8.
Its paint (0x100678FBC) asks for the same colours as ArgonRotarySlider's (0x100674418), 0x21070010–16 in the same order,
so it should look like the Param B knobs. It isn't the class of Carbon's own Tune knobs (constructor 0x100658DB0).
`add_mouse` is left out: the section's only MouseListener override (0x1009C7870) does nothing.

**Tune Mode menu.** The WavMod menus' class, two items, range 0–1. Both controls live in `struct oext`, so the features
need `argon-cores`, and share its listener (`osc_control_changed`).

**Mod destinations** (the mod section, constructor 0x1009B6CA4). Sources and destinations are items `{String, int}` of
0x10 bytes (constructor 0x1009BBC28), in display order, in OwnedArrays at +0x348 and +0x330, each filled from an init list
by 0x1009BBC64. The int is the firmware's number + 1 (`-` is 59 and 128). The slot menus are rebuilt by 0x1009BF8D0: with
a source it walks the first 59 items (`subs w8, w8, #0x3b` at 0x1009BFAC0, the only count in the section) and reads the
table 0x101B67AE4 at [value − 1][source − 1], 12 words a row: 1 add, 2 add disabled, 0 leave out. 0x1009C06E4 reads
the same table. Rows 59 onwards are other data (strings), so the table is copied to the glue segment with rows 59 and
60 all 1, as in the firmware's, and both references are repointed. A destination from the synth is set with
setSelectedId(value + 1), with no clamp. `argon_mod_dests` replaces the destinations' fill (0x1009B863C) and inserts
Iron's items where the panel has them, which the OwnedArray then owns: Distortion (value 60, `argon-filters`) after Warp
(value 22), Osc Spread (value 61, `spread`) after Osc XMod (value 3). The walk's count is 59 plus the items added, because
the getter has no item past the end of the list; the table keeps both rows either way, since Osc Spread alone reads row 60.

**Layout.** Oscillator section cells (row, column, width, height), with Param B's moves. Desktop, 72 × 40: title (0, 0, 4,
6), Core menus (5, 8 / 24, 8, 12), graphs (12, 8 / 24, 8, 24), Param B (14, 0 / 32, 8, 18), Free (2, 18, 4, 18) → (5, 2, 4, 9),
XMod (18, 16, 8, 18), XCore (37.5, 16, 8, 14), Amount 1, Level 1, Amount 2, Level 2 (33, 0 / 8 / 24 / 32, 8, 18), Tune 1, Fine 1,
Drift, Tune 2, Fine 2 (54, 0 / 8 / 16 / 24 / 32, 8, 18). The centre column is full, and only 14 rows are free above Param
B 2, so Free moves into the empty corner under the title and Spread takes its place: (1, 16, 8, 17). Tune Mode is (2, 32, 8, 12).
Small screens, 36 × 30: Spread (7, 13, 4, 6), between Free and XMod; Tune Mode (15, 18, 4, 4), below Param B 2.

**Checked** in unicorn (the patched binary mapped and the app functions stubbed): `argon_dump` on layout and
other records; the knob and menu made, with all 128 value texts; sending; receiving in the firmware's order, CC
38 before CC 6; the cells; the destination list; the table's rows and references. The bytes the glue sends,
through Iron's real NRPN decoder 0x4248F8: ID 0xC2 value 100, ID 0xBF value 1. **Not checked:** the real knob and
menu classes in the Carbon editor (it's only built once a synth connects), how they look, and anything with the
synth.

### Param B in the mod slots (`param-b-mod`)

Status: the Dest menus checked in the running app with a stand-in synth, the import in the patched binary and Iron's firmware in
emulation. **Not with a synth**, and the Preset Manager's import wasn't run in the app.

**Dest menus.** `argon_mod_dests` adds Osc1 Param B (value 62) after Osc1 Contour (value 1) and Osc2 Param B (63) after Osc2 Contour (2), as
on the panel. It's a feature of its own because it needs an Iron with destinations 61 / 62: an older master refuses them. `param-b-mod` is in
`ARGON_FEATURES`, so it brings the glue in by itself. `MOD_DEST_FEATURES` counts what each feature adds for the walk at 0x1009BFAC0.
The table has rows 59–62, all 1, and `import_tab.pairs` the same 63 rows.

**Import.** Cobalt's 3 / 4 → 61 / 62, in the same slot, with the same source and depth, and `FLAG_PARAM_B` says the build has them. Nothing else
is needed:
- Cobalt's slave treats 3 / 4 as Iron treats 61 / 62: flags 2 and passes 0 (Cobalt's flags are at 0x44DD90, its IDs at 0x44DE70), all 12 sources.
- Two slots on one Param B work as on any destination: `route[]` holds the first, and both go into its buffers. 50 Cobalt patches do this.

**The price: Mix's second half.** A Mix slot takes two of Iron's slots. Clearing Param B used to leave room for the second one, and 474 of the 924
patches use all 8 slots. In 463 Mix slots, 280 got their second half before and 149 do now, so 266 patches rather than 152 have a Mix that only
moves Osc2 Level. Param B wins: a dropped slot loses that modulation altogether, and a Mix without its second half still moves Osc2.
Reusing zero-depth slots (depth 63) would only win back 20 halves, so it isn't done. The corpus has 357 patches with Param B slots, 531 slots.

**Checked.**
- *Running app, stand-in synth, a real imported patch:* slots read `Osc1 Param B` and `Osc2 Param B`, with source
  and depth. The menu, opened with real click events, has them after each Contour. Picks send `B0 6D 3D` and
  `B0 6D 3E`.
- *Patched binaries, through the hook, 924 Cobalt, 1,213 Argon, 300 Carbon:* the glue equals `convert_patch`,
  with and without the feature; on Cobalt all 531 slots land in place.
- *Iron's firmware:* all 924 through master apply 0x440980: every slot survives (it packs them to the front,
  which is stock) and route[61], [62] are on one of them. Buffers for 61 and 62 equal Contour's bit for bit, and
  two slots on Param B equal two on Contour.
- *Load:* whole task, 4 voices held, 32 imported patches, against the conversion that clears Param B slots:
  median +4.7%, worst +11.3% (Cores 63 / 77, 8 slots, 4 on Param B). The highest peak is 616.9k against 617.5k,
  on the same patch, so nothing leaves the range imports already reach.

**Not checked.** A Cobalt patch rendered on stock Cobalt against the imported one on Iron (the parts were compared: tables, and the algorithms in "Param B as a mod destination"),
the import through the Preset Manager in the running app, and anything with a synth.

### Argon patch import (`argon-import`, and every file into Iron's layout)

Status: checked in emulation only, **not with the synth or in the running app**. The Preset Manager's import needs a
synth connected.

**Iron's layout for every model.** `patch_import` (`tools/glue/app_import.c`, Python `convert_patch`) is the hook's
entry, and picks a converter by the model byte. The converted record has the layout bit, so the synth's `am_apply` leaves it alone. With Argon's tables it
doesn't fit in `__TEXT`'s 0x600 bytes, so block and stub moved to `__IRON`, which `cobalt-import` creates if nothing
else does.
- *Carbon:* `am_convert`, in the app. A record with the layout bit is left alone: only a file that says it's Iron's can be
  told from a stock one, so a record from an Iron older than the layout bit is read as stock, as the synth does.
- *Cobalt:* as before, plus Cutoff Scaling → +0x27 and the layout bit.

**What the Argon firmware says.** The panels' value-to-text code, run on every value of every ID (booted to get `.data`),
agrees between Argon and Carbon except for the IDs below. The rest of a record (EGs, Arp, FX, Voice Mode, Glide, Octave,
Pitch Bend, the depth bytes +0x50–0x5C) is copied. Corrections to what was assumed before:
- **Osc2 Tune is +0x14, Fine +0x15** (offset → ID table).
- **+0x1C is AEG Amount** (dest → ID: 31 → 0x33), and +0x16 FEG Amount; the ADSRs are FEG at +0x0C, AEG at +0x10. The
  panel shows Argon's as −63..64 and Carbon's as 0..127. Argon (0x441E6C, 0x431E70): u = v << 9, 0xFFFF from 126, smoothed;
  above 0x7FFF the gain is ((u − 0x7FFF) / 0x7FFF)², below it the envelope is inverted, with 1 − x². Carbon: (v / 127)². So
  v' = 127 (u − 0x7FFF) / 0x7FFF. Two MPE patches are below 63; they get 127.
- **LFO Rate isn't Carbon's curve.** Argon (0x4400F4): 0.02 + 32 (v · 32 / 4095)³ Hz, up to 31 Hz. Carbon's table 0x44A858
  is 0.0001 + 18 (v / 127)³, within 0.003 octaves. Each Rate goes to the nearest Hz, within 0.15 octaves below 18 Hz (the
  slowest are the coarsest); copied, 4 Hz would have played at 2.3 Hz.
- **LFO2 Rate is two ranges** (0x4401A4). 0–63 is the whole curve at x = v / 64, and synced it's division v / 3 where LFO1's is
  v / 6, so Iron's is 2v. Copied, 4 Hz would have played at 0.29 Hz. From 64, Sync or not, it's the voice's pitch × ratio
  0x47B248, four Rates each: 1/128, 1/64, 1/32, 1/16, 1/8, 3/16, 1/4, 3/8, 1/2, 3/4, 1, 5/4, 4/3, 3/2, 2, 5/2. 176 of 1,213 patches
  use this with LFO2 routed. Iron can't do it. They're taken at middle C with Sync off, so from f/8 up they're 18 Hz.
- **LFO Shape is continuous** (0–127; generators 0x41155C, 0x411D4C): Shape << 7 picks a pair by >> 12, crossfaded by the rest:
  tables 0x451FEC sine, 0x454FEC a fatter sine, 0x44F3EC falling ramp, 0x4523EC square, then the square against a slewed
  S&H, all S&H from 125. It isn't Cobalt's 7 waveforms. Carbon's generator 0x41DBE0 was run for 13 Shapes × 64 Transforms at
  an exact 1024-sample cycle and fitted, phase aside: `ARGON_LFO_SHAPES`, RMS 0.014 at Shape 0, 0.1 on average, worst 0.21 at 79 (the
  ramp-to-square crossfade). From 112 it's S+H Ramped. The fit is for the unmodulated wave: a mod slot on Shape steps through
  Carbon's Shapes.
- **Sync** is a byte each, on from 64 (+0x27, +0x28). Bank 2's 36–122 play bank 35, 123–126 are the extras, and 127 is Clocked
  Noise (setter case 0x3F; 5 patches have it, and the panel shows nothing).
- **Sources** skip LFO3. **Destinations:** 3 is Global Pitch, 4 Osc2 Pitch, 5 Osc Mod Amt and 33 Osc1 Pitch, unlike Carbon's. See
  `ARGON_DESTS`.

**Oscillators.** Swapped, as "Argon OscMod on Iron" worked out. Mix: not as for Cobalt, whose "both full when centred" came out 6 dB
loud, with the wrong balance, in the renders below. Argon's crossfade is m = Mix / 128 (1 at 127), and the Levels are those
with gains 1 − m and m, as "Argon OscMod vs Carbon XCore" derived. Iron's Argon filters expect those levels too. Mod slots on
Mix: Osc1 Level at the slot's depth, Osc2 Level at the opposite depth in a free slot (175 patches have no free slot and keep only
the first half). XMod = 127 m with Argon's amount m (1 from 124); Amp Mod km / (1 − m + 2km). Phase Mod with amount 0 and no slot on
Osc Mod Amt, 195 patches, gets XCore 0: Phase Mod 0 is a plain sum and costs about 27% more of the block, which
matters for the block deadline (see "Spread and the block deadline").

**Ratios.** Iron's Osc2 follows Iron's Osc1, but it's Argon's Osc2 that follows, and that's Iron's Osc1. So Iron's Osc1 takes the upper
pitch, Tune(Tune1 + Tune2's semitones), with Fine1 + Fine2 + the just interval's distance from the semitones, and Iron's Osc2 the
inverse ratio with 126 − Fine2. A slot on Osc1 Pitch goes to Iron's Osc1, which moves both, and one on Osc2 Pitch, which Argon ignores in
Ratios, is cleared. `ratio` (0x45BEF0) is the just version of each Tune's semitones, up to 15.6 cents from them.

**Mod pairs.** Argon allows 7 pairs Carbon's table doesn't: LFO1 > LFO1 Rate, LFO2 > LFO2 Rate, LFO1 and MEG > LFO2 Shape, MEG > FEG
Amount, LFO1 and LFO2 > Voice Glide. They're cleared (43 slots in 1,213 patches), as is one Cobalt slot in 924, LFO1 > LFO2 Shape. The
glue reads the pairs from a copy of the app's table 0x101B67AE4, which equals the panel's, slave's and master's.

**Checked.** Corpus: 1,213 Argon, 924 Cobalt and 300 Carbon distinct files from the user's libraries.
- *Glue against `convert_patch`:* entered through the real hook at 0x1009E1574 in the patched binary, 8,441 dumps
  per build (the corpus, random records, bad headers), with and without the features: identical.
- *Names, against the firmwares:* every converted record through Iron's real panel code against the original
  through Argon's or Cobalt's: oscillator types, filter, XCore, Tune, Fine, LFO Modes, and all mod slots by source
  and destination name. No differences, and no slot Iron's panel forbids, no duplicate pairs, no byte above 127.
- *Carbon against the real `am_convert`:* 300 factory patches through Iron's master apply 0x440980, raw and
  imported: same record, edit buffer and sends.
- *Audio, the oscillator section:* real patches with their mod slots, Drift, Vintage, Spread and Tune taken out, banks only, Osc1 at
  110 Hz and Osc2 at 165. The original through Argon's own renderers (0x41F6CC …, with its mip builder 0x41AA48 and the WavMod bytes), the
  converted record through patch receive 0x42B8A8 and Iron's block 0x41EF38. Harmonic magnitudes up to 5 kHz, after one overall gain: 56
  patches, 7 per Osc Mode, with an OscMod amount except where Ring and Amp Mod have none. Median error 1.25%, 51 under 5%, 55 under 10%, per
  mode at most 14.4% (Phase Mod), 1.4% (Ring), 1.3% (Amp), 7.3% (Hard Sync), 2.7% (Wind Sync), 1.6% (Shaper), 5.6% (Inverter), 6.4% (Sync
  RM). Level within 0.31 dB in all of them. Control: the same record with the two pitches exchanged, median 70–97% per mode. It can't see
  a swap where the oscillators nearly match (3.3% at the lowest), so it says little on those patches.
  Set the pitches before XCore goes on: a synced Osc2 runs at ratio × its pitch, and calibrating it afterwards gave a false 99.9%.
- *Ratios, through master and slave:* the record through 0x440980, its edit buffer through patch receive 0x42B8A8, pitch at the
  setup's end (0x412696). The 4 real patches: intervals within 0.3 cents, pitches within 0.3. 10 made up: within 2.3 cents, except as
  under Limits. Clearing the Tune Mode bit moves Osc2 (219.7 → 146.8 Hz), so the bit reaches the slave.

**Not checked.** The import in the running app, with the synth. Filters, envelopes, FX and mod depths weren't rendered against Argon's:
the depth bytes are copied on the strength of the panels' text and the code's shape (LFO Depth: bipolar around 0x7FFF, cubed, on both).
AEG Amount is from reading the code. PWM and the noises were checked by name only, and Spread by its byte. Argon's filter cost and
OscMod together on the block deadline weren't measured per patch.

**Limits.**
- LFO2 from Rate 64 is audio-rate on Argon: Iron's patch has a slow LFO there, so FM-like sounds from it lose that character.
- LFO1 and LFO2 above 18 Hz play at 18 Hz (22 of LFO1's Rates).
- Carbon's waves start at their lowest point, so a Retrig sine starts a quarter cycle from Argon's.
- LFO Shape as a mod destination steps through Carbon's Shapes.
- In Ratios, Tune1 + Tune2 past ±24 semitones keeps the interval and loses the octave, and the tritone's inverse isn't in the table (20
  cents). None of the 4 real patches does either.
- Phase Mod at high depth on bright waves differs most (about 14% in the renders), as in "Argon OscMod on Iron": both alias.
- Cobalt keeps its Level mapping. It isn't its crossfade either (Mix 108 gives −10.5 dB where Cobalt has −15), so the same fix would
  apply, but it's unchanged here.

**Findings** (stock 3.0 (51) arm64; what the glue relies on):

- **Patch dump decoder 0x100BFAA00** `(device, msg, flag)`: `msg[5] != 2` → not a patch. For i in 0..127,
  id = table 0x101B71E40[i]; id 1–0x7F → `MidiMessage::controllerEvent(1, id, msg[8+i])` (0x100EE1930);
  id ≥ 0x80 → `{B1, id, value}` through switch 0x100BFAE70 into 12 bytes, sent as four 3-byte messages
  (0x100EDF69C(out, bytes, 3, 0.0), offsets from 0x101B6A590). Each message goes to
  0x100ACE740(0x100AD507C(dev + 0xB8), &msg, 0x100ADBE00(dev + 0x68)); destructor 0x100EDB8BC. `argon_dump`
  copies the dump, sets +0x65 &= 0x0F, +0x02 = (bit 6 ? 1 : 0) (stock ID 0xC3 = Free Run),
  clears bit 7 of the types, calls the stock decoder on the copy, then emits NRPN 36:17 (Distortion =
  original +0x02) and, for types ≥ 128, NRPN 36:15 / 36:16 (CC 6 = 1, CC 38 = low bits) the same way.
- **Iron's MIDI for types ≥ 128** (argon_panel.c `ap_midi_out`): only NRPN 36:15 / 36:16 is sent (CC 6 = 1,
  CC 38 = bits 0–6), no CC 62 / 63. The app's NRPN byte layout for 0x1009FFAC4 is
  `B0 63 msb B0 62 lsb B0 06 dmsb B0 26 value`.
- **Waveform graph** (class at 0x100DCF3D8): setMode 0x100DCF7A0(graph, mode, arg) stores +0x537C / +0x5380.
  Update 0x100DCFB80, draw 0x100DCFA24. Modes: 0 Argon bank (renderer +0x5130: 0x100DD6F3C sets bank 0–35
  and copies 5 × 1024 floats from 0x101B81F90 + bank · 0x5000; WavMod 0–32 at +0x10 via 0x100DCFC60(graph,
  wavmod) → 0x100DD6FEC; wave position from param 0 = Contour, 0x100DD0058), 1 Cobalt, 2 Carbon, 3 PWM
  (pulse from param 0), 4 Clocked Noise, 5 Sine Noise (bank 0 wave 0 + noise), 6 Square Noise (wave 3 +
  noise). The stock Argon editor (0x1006ED678) passes slider − 36 + 2 for its Osc2 extras, i.e. PWM as mode
  2, which looks off by one; use 3–6 for Iron's 132–135.
- The Carbon oscillator section sets its graphs only through 0x1009C8598(section, osc, core) →
  0x10080227C(widget = 0x1007CA004(section + 0x188 + 8·osc), arg, mode 2); graph = 0x10022D58C(widget +
  0x1C8). `argon_osc_graph` replaces its entry: 96–131 → (bank, mode 0) after setting WavMod from the Param B knob
  (value · 33 >> 7); 132–135 → (0, mode 3–6). The Param B "graph-b" stub path sets WavMod too.
- **Core out**: the listener (0x1009C7884) builds `B0 3E/3F value` in the global 0x102BDC518 and sends it with
  0x1009FEC64([section + 0x168], 1, msg); for ≥ 128 the hook sends NRPN 36:15/16 instead, then calls
  0x1009C8394 (labels) and 0x1009C8598. **Core in**: CC 62/63 → 0x10067D290(value, menu_slider(section +
  0x1E8/0x1F0), 0), 0x1009C8598, 0x1009C8394; the Param B MIDI stub does the same on CC 38 of 36:15/16
  with 128 + value.
- **Names already in the app** (__cstring 0x101AF0300–0x101AF0760): the 36 bank names (the app spells
  "Reso", "Fold"; Iron says "Reso 1", "Fold 1"), PWM, Clocked / Sine / Square Noise, the 33 WavMods, the
  Argon filters ("Sallen Key"; Iron says "Sallen-Key"), and Phase Mod / Hard Sync / Wind Sync / Inverter /
  Sync RM at 0x101AF7325…; "Distortion" at 0x101AF503A.
- **XCore list**: header table index 112 (6 entries: RM … Contour Single), built like the Core lists but
  with `mov w8, #0x30` and count 6; the XCore menu (+0x1F8) gets range 0..size − 1 of the section's list
  0x102BDC420 (0x1009C51A8), so extending the 258 list builds is enough.
- **Parameter tree** (0x100AA5xxx, 0x100AC0404(tree, id, name, …, min w6, max w7)): every Carbon entry is
  0–127, Osc1Core at 0x100AA5C74 / Osc2Core at 0x100AA6178's `mov w7, #0x7f`.
- **Filter graph**: the Carbon plotter (MMK_Filter_Plotter, +0x15C) has only modes 0 Cobalt / 1 Carbon. The
  Argon editor uses its own Component `ArgonFilterGraph` (vtable 0x102AC76B0, 0x250 bytes, ctor
  0x100661038(this, sender); fields +0x210/+0x214/+0x218 cutoff/reso/morph, +0x220 curve kind, +0x134 mouse
  mode: 0 sends CC 34 through +0x238, 1 moves the attached sliders). API: 0x1006647B0 / 0x100664818 /
  0x100664880 attach the cutoff / reso / morph juce::Slider (it listens to them), 0x1006648E8 setType(0–7;
  curve kinds 0 1 0 1 2 4 3 5 at +0x220), 0x100664ED8 re-read sliders and repaint. The glue attaches the
  filter section's three sliders and also writes the values itself.
- **Carbon filter section** (ctor 0x10098000C, vtable 0x102AF56B8: 31 paint 0x100981468, 40 resized
  0x100981524): ValueTree "GraphTree" (FilterType 0x2A, Cutoff 0x22, Resonance 0x23, Warp 0x21,
  FilterCutoffScaling 0xC5). Knobs Cutoff +0x1A8, Reso +0x1B0, Warp +0x1B8 (make_unique 0x1007E74C4, 0x308
  bytes, ctor 0x1007F850C, built from a config struct; its Slider is at +0x18, its title Label at +0x278),
  menus Type +0x1C0 / Scaling +0x1C8 (0x1007E75D4, 0x358 bytes), plotter +0x1A0 (0x1000B61D0, mode 1),
  "Filt" control +0x1D8. Allocated by 0x1009FA260 (operator new(0x210), constructor wrapper 0x100981284
  (section, editor, int, tree)) at editor + 0x288, next to the oscillator section (+0x280). It sends nothing
  itself (no call to the editor's senders in it); its values go through the GraphTree. The Distortion knob
  sends with the editor's NRPN sender instead.
- Room: __TEXT padding is nearly used; the Mach-O header has room for one more segment only, so the new glue
  shares the multi's segment (`__IRON`, created when either is on).

## Legacy Cutoff Scaling in imported patches (`legacy_cutoff`, `tools/cutoff_laws.py`)

Iron has no Legacy, by choice (user): adding it needs a per-sample detour in Carbon's four engines, and
the slave has no flash to copy them (10.8 KB against 10.4 KB free). The import refits Legacy patches to Iron's Cutoff
instead, so no firmware changes. Legacy is value 0 on 820 of 924 Cobalt and 1211 of 1213 Argon records, and the
import used to read it as Relative.

**What Legacy is.** Not only key tracking: a different cutoff law. Relative and Bipolar are `135.504·x` semitones
above MIDI note 0 on every model, within 0.13, at every engine rate.

| source | y (before the law) | law | key term at Note>Cutoff k |
|---|---|---|---|
| Cobalt 0–3 | Cutoff/127 + mods | 0x44A90C, `20 kHz·y³`, at 48 kHz | `k·tan(πf/48000)` added to the coefficient |
| Cobalt 4–30 | same | .data 0x20400184 at 96 kHz (SVF and L read the same table) | `k·tan(πf/96000)`, same |
| Argon 4–7 | (Cutoff/127)² + mods | 0x46F9B8 at 88.2 kHz | `k·tan(πf/44100)`, same: at k = 1 the cutoff is about 2f |
| Argon 2–3 | (Cutoff/127)² + mods | 0x486718 at 44.1 kHz | same term: about f |
| Argon 0–1 | 0x45D518[Cutoff] + mods + key | about `22 kHz·y²` (fitted to renders) | in y: `k·(63/64)·0x486514[note]/32768` (√f per note) |

The coefficient term is fixed at note-on (sign × float per voice: Cobalt 0x20400170 × 0x2040AB50, Argon 0x20400370 ×
0x2040032C), so it has no glide. Cobalt picks 48 or 96 kHz for it by filter type at note-on. Carbon's note-on still
fills the same two globals, at 96 kHz, and nothing reads them.

**Modulation** adds to y before the law on all of them, in the same units on every model: FEG Amount reaches
`(v − 64)/63.75` at full envelope; a mod slot `(d − 63)/63` of its source (linear, measured through the note path; a
control source's 0x7FFF is 1, so Expr 6783 read 0.207); LFOs swing one way, 0 to m, and their Depth byte scales them by
`((v − 64)/64)²` (64 nothing, 0 and 127 full, under 64 inverted). AftT>Cutoff is `2(a − 0.5)` at full pressure. So the
bytes mean the same distance in y and only the law differs. No Legacy record in the corpus routes MEG, Note or AftT to
Cutoff; Y+, Y−, LFO1–3 and Velo are the ones in use. The slave doesn't read +0x50–+0x57.

**Keys.** The panel works out the keyboard (0x427548): `note = key + 36 + 12·((Octave >> 4) − 3)`, Octave being +0x1E,
which it steps by 16 and the master only stores. 24 instead of 36 on an X unit (variant 4). So a 37-key unit plays 36–72
at Octave 48–63. The fit assumes those 37 keys, as the user asked.

**The fit** (`legacy_cutoff`, the same integers in Python and `app_import.c`). The source's pitch is taken at 7 keys,
every 6 semitones. Note>Cutoff is the slope of those where the note rests (the sustain's level). Cutoff and FEG Amount
are the weighted line through the envelope's sustain (2), peak (1) and start (sustain²): a note hardly stays at the
start unless the sustain is near the peak. Bipolar goes on when there's a slope, as Iron's line then has to pass through
the keys' mean, usually below what Relative can reach. AftT>Cutoff and each cutoff slot go as far from the rest as they
do on the source, so a slot past the top of the law shrinks. Of 2437 records, the 406 that aren't Legacy convert
as before, and in the others only +0x16, +0x18, +0x27 bit 3, +0x58, +0x5A and slot depths differ.

**Checked**.
- *Against the source*: real corpus patches, each rendered by the source's own engine in Legacy and by the same engine
  in Relative or Bipolar with the converted bytes, resonance peak compared at the lowest, middle and top key and each
  envelope position. The control is the old conversion. Semitones, median (p90):

| | at rest | peak | envelope start | full mod slot |
|---|---|---|---|---|
| Cobalt 0–3, 36 patches: converted | 0.38 (2.4) | 0.63 (9.6) | 4.1 (21) | 0.81 (2.9) |
| control | 24 (34) | 12.5 (34) | 27 (32) | 20 (78) |
| Argon Standard, 4 patches: converted | 0.77 (5.0) | 1.3 (2.7) | 7.3 (7.8) | |
| control | 5.0 (8.1) | 4.3 (5.2) | 2.6 (4.0) | |
| Argon Classic, 4: converted | 2.7 (4.0) | 0.83 (2.2) | 25 (25) | |
| control | 7.0 (22) | 5.0 (32) | 7.5 (7.5) | |
| Argon Ladder, 4: converted | 0.59 (2.5) | 0.33 (1.8) | 17 (17) | |
| control | 9.8 (11) | 4.0 (6.1) | 12 (12) | |

- *Cobalt SVF and L*: their engines rendered at 3 knobs, within 3% of the law. Key tracking agrees once the test's term
  is at 96 kHz, by arithmetic; it wasn't rendered again at that rate. No converted SVF or L patches were rendered.
- *Code*: `app_import.c` built for the host, and the real linked `patch_import` from a built app run in an arm64
  emulator, both give the Python's bytes on all 2437 records. The tool builds and signs (`__IRON` is 48 KB, 38 KB used).

**Not checked.** By ear, on hardware, or in the running app. "Converted" above is the source's engine in Relative or
Bipolar, not Iron's slave: that relies on Iron's ports matching them. Argon's FEG was injected as a control mod at
Cobalt's scale, not through its envelope, and its slots and AftT>Cutoff weren't rendered. 12 Argon patches is a small sample.

**Limits.**
- One line can't follow a curve. Legacy's tracking flattens where the cutoff is high, so a strong Note>Cutoff with a
  big envelope is right at the keys' mean and off at the ends (19 semitones at a peak on the lowest key, the worst seen).
- The envelope's start is sacrificed: on Argon it's worse than the old conversion. It's heard in slow attacks, and in the
  release of a patch with Sustain above 0, where the cutoff falls further on the source than on Iron.
- The shape between those points differs: y is linear in time, so a Legacy sweep spends longer high up. Envelope
  times aren't changed.
- Velo is treated like the others, from 0 to full, rather than around a typical velocity.
- FEG Types other than ADSR are fitted as ADSR. Vintage isn't compensated.
- At Cutoff 127 Argon's Standard reaches 20 kHz on Legacy; Iron's stops at about 15 kHz, as Argon's Relative does.
- An edit on Iron behaves as Iron does: the patch sounds right, but the knobs don't move as Legacy's did.
- Patches already imported keep their bytes: import them again to get this.
