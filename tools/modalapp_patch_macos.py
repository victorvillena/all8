#!/usr/bin/env python3
"""Make a copy of MODALapp (macOS, 3.0 build 51) that connects to custom Modal firmwares.

The stock app finds a synth by its USB MIDI port name (CARBON8, ...), sends the identify request
`F0 00 21 07 64 01 01 F7` and gets the running firmware's reply:

    F0 00 21 07 <model> 01 02 <session> <variant> F7

`<variant>` is byte 4 of the panel's user signature, which the factory writes and no firmware
update changes: 2 on an "8M" unit, 4 on an "8X", anything else on a plain unit. The app keeps one
record per model (name, model byte, ...) with the variant letters that model ships in: "_MX" for
ARGON8 and COBALT8, "_" (plain only) for CARBON8. A unit whose firmware answers 0x1D but whose
variant byte says M or X, such as an Argon8M or Cobalt8X running a Carbon-based firmware (stock
crossflashed Carbon 1.1, Iron, ...), completes the whole handshake but matches no record, so
the app never lists it. Checked on hardware (2026-10-30): an Argon8M running Iron answers
variant 2; the stock app doesn't list it, the patched copy does, with the same MIDI traffic.

Patches (arm64; the copy is thinned to arm64, as the Intel build isn't supported):
  carbon-variants  the CARBON8 record's variant string becomes the existing "_MX" string, so the app
                   accepts Carbon firmware on 8M and 8X hardware.
  iron-name        (feature iron-name, needs dump-layout) a synth that sends a patch dump with Iron's layout bit
                   is shown as IRON8, or IRON8M / IRON8X on those units (--device-name or --set change the name
                   before the letter). Other Carbon-based firmwares stay CARBON8. The bit is in the dump the synth sends on connecting,
                   from Iron's 2026-11-05 builds; an Iron from 2026-11-04 shows it from the first patch load.
  iron-colour      (feature iron-colour, needs iron-name) the Carbon editor is rust instead of grey while the tab on
                   show is a synth running Iron. The colours go with the tab, as all Carbon-based synths share the
                   editor's LookAndFeels.
  device-name      (with --no-iron-name, and --device-name or --set) the CARBON8 record's display name, which
                   the app shows for any Carbon-based synth and in its menus, points at a new string in the
                   zero padding at the end of __TEXT. The port name the app looks for, the short name and the
                   lower-case name used in manual URLs stay CARBON8 / CA8 / carbon8. Checked on hardware
                   (2026-10-30).
  cobalt-*         (feature cobalt-cores) the Carbon editor knows Cores 56-95 as Cobalt's 40 oscillators:
                   their names in the Core lists, their Param A names on the Contour knobs, and their
                   waveforms, drawn by the app's own Cobalt renderer. For Iron; with a firmware whose
                   Cores stop at 55, the editor would offer Cores the synth doesn't have.
  filter-*         (feature cobalt-filters) the same for filter Types 34-37, Cobalt's four filters: their
                   names in the Type lists and their response in the filter graph.
  paramb-*         (feature param-b, needs cobalt-cores) a Param B knob per oscillator, titled with the
                   Core's Param B name, sent and received as NRPN 36:13 / 36:14 (Iron's), and drawn in
                   the waveform. The Core menus and waveforms move inwards to make room. Checked on
                   hardware (2026-10-30).
  multi-*          (feature multi) the Sequencer panel becomes Iron's Multi panel: a menu for each multi
                   setting, sent and received as NRPN 37:0-37:9 and 37:12. The glue (glue/app_multi.c) goes in a new
                   segment before __LINKEDIT (__IRON, shared with the Argon features' glue). "Sequencer" / "Seq" labels say Multi, the Linked Seq menu is
                   gone, and the Preset Manager's multi list has no Seq Bank button or Export / Import.
  import-*         (feature cobalt-import, needs cobalt-cores) the Preset Manager imports Cobalt8 patch
                   files, converted by the glue (glue/app_import.c): the model byte becomes Carbon's, the
                   Algs become Cores 56-95, Param B moves to Iron's +0x66/+0x67, Mix becomes the two
                   oscillator Levels (a centred Mix gives both full Level), and the filter Type, Cutoff
                   Scaling, LFO Shapes and Modes (Transform 0) and mod destinations are renumbered. Slots on
                   Param B go to Iron's destinations with param-b-mod, and are cleared without it. With
                   dump-layout every file ends up in Iron's layout (Free Run in bit 6 of +0x65, Cutoff
                   Scaling and the layout bit in +0x27): Carbon files get what the synth would do to them
                   on loading, and files already in that layout are left alone.
  argon-import     (feature argon-import, needs cobalt-import and the Argon features) the same for Argon8
                   patch files: the two oscillators swap (Argon's OscMod changes Osc1, Iron's XCore Osc2),
                   Banks become types 96-135, WavMod Param B, OscMod XCore and XMod, Mix the two Levels,
                   Spread +0x63, Osc2 Tune Mode bit 5 of +0x27, the filter Types 38-45; the LFOs' Rates
                   and morphing Shapes go onto Carbon's curve and its Shape + Transform, and the mod slots
                   are renumbered.
  dump-layout      (feature dump-layout) patch dumps are read in Iron's layout from 2026-11-04: Distortion at
                   +0x02, Free Run in bit 6 of XCore's byte +0x65, bit 7 of the oscillator types in its bits
                   4 / 5 (glue/app_argon.c, argon_dump).
  argon-*          (feature argon-cores, needs cobalt-cores, param-b and dump-layout) types 96-135, Argon's 36
                   wavetable banks, PWM and noises: their names in the Core lists, "Wave" on the Contour knob,
                   a WavMod menu (Argon's 33 names) in place of the Param B knob where Param B is a WavMod,
                   NRPN 36:15 / 36:16 for types above 127, and their waveforms, drawn by the app's Argon
                   renderer with the WavMod from Param B.
  oscmod-*         (feature oscmod) XCore 6-11, Argon's OscMod modes, in the XCore lists.
  argon-filter-*   (feature argon-filters, needs cobalt-filters and dump-layout) filter Types 38-45, Argon's
                   filters, drawn by the app's Argon filter graph over the Carbon one, and a Distortion knob
                   (NRPN 36:17) beside Cutoff; Type and Cutoff Scaling move to one row.
  mod-dests, mod-pairs  (features argon-filters, spread, param-b-mod) Iron's mod destinations in the mod slots'
                   Dest menus, where the panel has them: Distortion (argon-filters) after Warp, Osc Spread
                   (spread) after Osc XMod, Osc1 / Osc2 Param B (param-b-mod, needs param-b) after Osc1 / Osc2
                   Contour, each for every source.
  spread-*         (feature spread, needs argon-cores) a Spread knob above XMod, the Argon editor's own, showing
                   a number up to 63 and the interval names from 64 (the Free button moves to make room on the
                   desktop), NRPN 36:18 both ways and read from patch dumps.
  tune-mode        (feature tune-mode, needs argon-cores) an Osc2 Tune Mode menu, Semitones / Ratios, on Osc2's
                   side, NRPN 36:19 both ways, read from patch dumps.

Every feature is built in unless it's turned off with --no-<feature>. Turning one off also turns off
the features that need it. The features are for Iron; a firmware without Cores 56-95, filter Types
34-37, Param B or the multi over NRPN gets editor controls the synth doesn't have. Build an Iron from
before 2026-11-04 (or stock Carbon) with --no-dump-layout --no-oscmod: it keeps Free Run at +0x02. Build
an Iron without destinations 61 and 62 with --no-param-b-mod.

The copy gets its own bundle identifier and name, so it doesn't share preferences, its sandbox
container or App Store updates with the stock app. It is signed ad hoc, without the App Store's
team entitlements.

Usage:
  modalapp_patch_macos.py build [--app SRC.app] [--out DEST.app] [--name NAME]
                                [--device-name TEXT | --set SET_DIR]
                                [--no-cobalt-cores] [--no-cobalt-filters] [--no-param-b] [--no-param-b-mod]
                                [--no-multi] [--no-cobalt-import] [--no-dump-layout]
                                [--no-argon-cores] [--no-oscmod] [--no-argon-filters]
                                [--no-spread] [--no-tune-mode] [--no-argon-import] [--no-iron-name]
                                [--no-iron-colour]
  modalapp_patch_macos.py check [--app SRC.app]
"""
import argparse
import glob
import hashlib
import math
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile

import cutoff_laws

STOCK_ID = "com.modalelectronics-wt.modalapp"
STOCK_VERSION = ("3.0", "51")
STOCK_ARM64_SHA256 = "2914db37bb69ed675150c331b76539fd0e7511ab0de67a7c20d3bca8723cb94c"
TEXT_VMADDR = 0x100000000                  # __TEXT is mapped from file offset 0

DEFAULT_NAME = "MODALapp Custom"
DEFAULT_OUT = os.path.expanduser("~/Applications")
NEW_ID = STOCK_ID + ".custom"

# Kept from the stock entitlements. The App Store's application-identifier and team-identifier are
# dropped: they are restricted to Apple-signed code and stop an ad-hoc signed app from launching.
ENTITLEMENTS = {
    "com.apple.security.app-sandbox": True,
    "com.apple.security.files.user-selected.read-write": True,
    "com.apple.security.network.client": True,
}

STRINGS = {"_": 0x101AF3DD0, "_MX": 0x101AF96C6, "CA8": 0x101AF9732,      # __cstring
           "Sequencer": 0x101AF7547, "Seq": 0x101AF4E83}
TEXT_PAD = (0x102A6A9C0, 0x102A6C000)      # zeros between the end of __eh_frame (0x102A6A9B0) and __DATA_CONST
NAME_MAX = 32
IRON_NAME = "IRON8"                        # what the app calls a synth it finds running Iron (feature iron-name)


def adrp(rd, pc, target):
    imm = (target >> 12) - (pc >> 12)
    return 0x90000000 | (imm & 3) << 29 | ((imm >> 2) & 0x7FFFF) << 5 | rd


def add_imm(rd, rn, imm12):
    return 0x91000000 | imm12 << 10 | rn << 5 | rd


def str_sp(rt, imm):
    """str xt, [sp, #imm]"""
    return str_x(rt, SP, imm)


def mov(rd, rm):
    return 0xAA0003E0 | rm << 16 | rd


# The rest of the encoders the stubs below use (x registers unless the name says w; register 31 is sp
# as a base or for add/sub immediate, xzr elsewhere)
SP = 31
def movz(rd, imm16): return 0xD2800000 | imm16 << 5 | rd
def sub_imm(rd, rn, imm12): return 0xD1000000 | imm12 << 10 | rn << 5 | rd
def add_imm_w(rd, rn, imm12): return 0x11000000 | imm12 << 10 | rn << 5 | rd
def sub_imm_w(rd, rn, imm12): return 0x51000000 | imm12 << 10 | rn << 5 | rd
def add_reg(rd, rn, rm): return 0x8B000000 | rm << 16 | rn << 5 | rd
def cmp_reg(rn, rm): return 0xEB00001F | rm << 16 | rn << 5
def cmp_imm_w(rn, imm12): return 0x7100001F | imm12 << 10 | rn << 5
def ldr_x(rt, rn, imm): return 0xF9400000 | (imm // 8) << 10 | rn << 5 | rt
def str_x(rt, rn, imm): return 0xF9000000 | (imm // 8) << 10 | rn << 5 | rt
def ldr_w(rt, rn, imm): return 0xB9400000 | (imm // 4) << 10 | rn << 5 | rt
def ldr_x_idx(rt, rn, rm): return 0xF8607800 | rm << 16 | rn << 5 | rt     # ldr xt, [xn, xm, lsl #3]
def str_x_idx(rt, rn, rm): return 0xF8207800 | rm << 16 | rn << 5 | rt     # str xt, [xn, xm, lsl #3]
def ldrsw_idx(rt, rn, rm): return 0xB8A07800 | rm << 16 | rn << 5 | rt     # ldrsw xt, [xn, xm, lsl #2]
def ldr_w_reg(rt, rn, rm): return 0xB8606800 | rm << 16 | rn << 5 | rt     # ldr wt, [xn, xm]
def str_w_reg(rt, rn, rm): return 0xB8206800 | rm << 16 | rn << 5 | rt     # str wt, [xn, xm]
def stp_pre(rt, rt2, imm): return 0xA9800000 | ((imm // 8) & 0x7F) << 15 | rt2 << 10 | SP << 5 | rt
def ldp_post(rt, rt2, imm): return 0xA8C00000 | ((imm // 8) & 0x7F) << 15 | rt2 << 10 | SP << 5 | rt
def stp(rt, rt2, imm): return 0xA9000000 | (imm // 8) << 15 | rt2 << 10 | SP << 5 | rt      # [sp, #imm]
def ldp(rt, rt2, imm): return 0xA9400000 | (imm // 8) << 15 | rt2 << 10 | SP << 5 | rt
def movz_x(rd, imm16, shift=0): return 0xD2800000 | shift // 16 << 21 | imm16 << 5 | rd
def movk_x(rd, imm16, shift): return 0xF2800000 | shift // 16 << 21 | imm16 << 5 | rd
def subs_imm_w(rd, rn, imm12): return 0x71000000 | imm12 << 10 | rn << 5 | rd
def movz_w(rd, imm16): return 0x52800000 | imm16 << 5 | rd
def movn_w(rd, imm16): return 0x12800000 | imm16 << 5 | rd
def mov_w(rd, rm): return 0x2A0003E0 | rm << 16 | rd
def ldrb(rt, rn, imm): return 0x39400000 | imm << 10 | rn << 5 | rt
def strb(rt, rn, imm): return 0x39000000 | imm << 10 | rn << 5 | rt
def ldur_x(rt, rn, imm): return 0xF8400000 | (imm & 0x1FF) << 12 | rn << 5 | rt
def add_lsl3(rd, rn, rm): return 0x8B000C00 | rm << 16 | rn << 5 | rd     # add xd, xn, xm, lsl #3
def cmp_imm(rn, imm12): return 0xF100001F | imm12 << 10 | rn << 5
def cmp_reg_w(rn, rm): return 0x6B00001F | rm << 16 | rn << 5
def lsr_w(rd, rn, shift): return 0x53007C00 | shift << 16 | rn << 5 | rd
def and_w_7f(rd, rn): return 0x12001800 | rn << 5 | rd
def fmov_d_x(dd, xn): return 0x9E670000 | xn << 5 | dd
def fmov_d_d(dd, dn): return 0x1E604000 | dn << 5 | dd
def fcvtzs_w(wd, dn): return 0x1E780000 | dn << 5 | wd
def scvtf_d(dd, wn): return 0x1E620000 | wn << 5 | dd
def blr(rn): return 0xD63F0000 | rn << 5
def ldurb(rt, rn, imm): return 0x38400000 | (imm & 0x1FF) << 12 | rn << 5 | rt
RET = 0xD65F03C0
EQ, NE, HS, LO, HI = 0, 1, 2, 3, 8         # condition codes (HS/LO/HI unsigned)


def fmov_d(dd, value):
    """fmov dd, #value (the 8-bit floating-point immediates)"""
    for imm in range(256):
        b = imm >> 6 & 1
        bits = (imm >> 7) << 63 | ((b ^ 1) << 10 | (0xFF if b else 0) << 2 | imm >> 4 & 3) << 52 | (imm & 15) << 48
        if struct.unpack("<d", struct.pack("<Q", bits))[0] == value:
            return 0x1E601000 | imm << 13 | dd
    raise ValueError(f"fmov: {value} isn't an 8-bit immediate")


def load_d(dd, value):
    """dd = value, through x9"""
    bits = struct.unpack("<Q", struct.pack("<d", value))[0]
    if not bits:
        return [fmov_d_x(dd, 31)]
    words = [movz_x(9, bits >> 48, 48)] + [movk_x(9, bits >> s & 0xFFFF, s) for s in (32, 16, 0) if bits >> s & 0xFFFF]
    return words + [fmov_d_x(dd, 9)]


def branch(pc, target, link=False):
    return (0x94000000 if link else 0x14000000) | ((target - pc) >> 2 & 0x3FFFFFF)


class Asm:
    """Straight-line code at a known address, with forward and backward branches to named labels."""

    def __init__(self, base):
        self.base, self.words, self.labels, self.fixups = base, [], {}, []

    @property
    def pc(self):
        return self.base + 4 * len(self.words)

    def __call__(self, *words):
        self.words.extend(words)

    def label(self, name):
        self.labels[name] = self.pc

    def b(self, target, cond=None, link=False):
        """b / bl / b.<cond> to an address or a label"""
        self.fixups.append((len(self.words), target, cond, link))
        self.words.append(0)

    def adr(self, rd, target):
        self(adrp(rd, self.pc, target), add_imm(rd, rd, target & 0xFFF))

    def code(self):
        for i, target, cond, link in self.fixups:
            pc, t = self.base + 4 * i, self.labels.get(target, target)
            self.words[i] = (0x54000000 | ((t - pc) >> 2 & 0x7FFFF) << 5 | cond if cond is not None
                             else branch(pc, t, link))
        return struct.pack(f"<{len(self.words)}I", *self.words)


def load_string(pc, rd, target):
    """adrp rd, target@PAGE ; add rd, rd, target@PAGEOFF"""
    return struct.pack("<II", adrp(rd, pc, target), add_imm(rd, rd, target & 0xFFF))


class Patch:
    def __init__(self, name, addr, old, new, what):
        self.name, self.addr, self.old, self.new, self.what = name, addr, old, new, what


# The model table builder 0x100C29xxx fills one record per model: name, short name, display name,
# lower-case name, model byte, flags, variant letters (record +0x40), and so on. CARBON8's record:
#   0x100C2A36C  mov w9, #0x1d               model byte
#   0x100C2A394  adrp x9, "_"@PAGE           variant letters
#   0x100C2A398  add x9, x9, "_"@PAGEOFF
#   0x100C2A39C  str x9, [sp, #0x120]
PATCHES = [
    Patch("carbon-variants", 0x100C2A394,
          load_string(0x100C2A394, 9, STRINGS["_"]), load_string(0x100C2A394, 9, STRINGS["_MX"]),
          'CARBON8 variant letters "_" -> "_MX" (accept 8M/8X units)'),
]

# The same record's strings, with x9 = "CARBON8" already loaded:
#   0x100C2A348  mov x10, x9 ; str x10, [sp, #0xe8]     name (+0x08), what the port is matched against
#   0x100C2A350  adrp/add x10, "CA8" ; str x10, [sp, #0xf0]   short name (+0x10)
#   0x100C2A35C  str x9, [sp, #0xf8]                   display name (+0x18)
# One more adrp/add doesn't fit, so the new display name is followed by a copy of "CA8" and the short
# name is reached from it with an add.
NAME_SITE = 0x100C2A348
NAME_STOCK = (struct.pack("<II", mov(10, 9), str_sp(10, 0xE8)) + load_string(0x100C2A350, 10, STRINGS["CA8"])
              + struct.pack("<II", str_sp(10, 0xF0), str_sp(9, 0xF8)))


def name_patches(name):
    blob = name.encode() + b"\0" + b"CA8\0"
    code = (struct.pack("<I", str_sp(9, 0xE8)) + load_string(NAME_SITE + 4, 10, TEXT_PAD[0])
            + struct.pack("<III", str_sp(10, 0xF8), add_imm(10, 10, len(name) + 1), str_sp(10, 0xF0)))
    return [Patch("device-name", NAME_SITE, NAME_STOCK, code, f'CARBON8 display name -> "{name}"'),
            Patch("device-name-str", TEXT_PAD[0], bytes(len(blob)), blob, "the new name (__TEXT padding)")]


def check_name(name):
    if not 1 <= len(name) <= NAME_MAX or not all(" " <= c <= "~" for c in name):
        sys.exit(f"device name {name!r}: give 1 to {NAME_MAX} printable ASCII characters")
    return name


def set_name(set_dir):
    """The name a set's panel shows on its boot screen (boot_screen.py): name + suffix, e.g. "IRON8"."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import boot_screen
    _, _, panel = boot_screen.load_panel(boot_screen.find_set(set_dir)["panel"])
    try:
        m = boot_screen.identify(panel)
    except RuntimeError as e:
        sys.exit(f"{set_dir}: {e}")
    if m.name != "Carbon8":
        sys.exit(f"{set_dir}: a {m.name} panel; only Carbon-based sets are renamed in the app")
    name, suffix, _ = boot_screen.boot_text(panel, m)
    return name + suffix


# Cobalt Cores (feature cobalt-cores). The Carbon editor names Core values with two lists of 56: the Core
# names and the name of the Contour knob for each Core ("Sync Amount", ...). Both come from one
# `static const char *[112]` in a header, so each of the 258 compile units that include it builds its
# own juce::StringArray pair at startup:
#   mov w8, #0x1c0 ; mov x2, x8 ; adrp/add x1, table ; bl memcpy     (the 56 pointers, onto the stack)
#   ... x1 = &{stack copy, 56} ... bl 0x101177420                   (StringArray(this, &init_list))
# The oscillator section (constructor 0x1009C4E8C) gives its Core sliders the range 0..size-1 and
# labels the Contour knobs with the second list, so a Core value above 55 is clamped and the section
# keeps showing a Carbon Core. Every one of those calls is redirected to a stub that appends the 40
# Cobalt Cores (Iron's Cores 56-95) and their Param A names before building the list.
#
# The waveform graph keeps the Core at +0x5380 and draws it into its sample buffer (+0x12C) with the
# Carbon renderer, 0x100DD02AC, which looks up a 56-entry table. The graph also has the Cobalt
# renderer (mode 1, 0x100DD021C: the same buffer, Cobalt algorithm numbers, Param A and B). A stub in
# front of the Carbon renderer hands Cores 56-95 to it as algorithms 0-39. The Carbon editor only sets
# the graph's first parameter (Contour), so without param-b Param B reads 0.
COBALT_CORES = [   # (name as Iron's panel shows it, Param A name, Param B name), from the Cobalt8 2.1 panel
    ("VA Sweep", "Shape", "Spread"), ("VA Crushed", "Shape", "Crush"), ("Spread Saw", "Weight", "Spread"),
    ("Spread Sqr", "Weight", "Spread"), ("Spread Tri", "Weight", "Spread"), ("PWM", "Width", "Spread"),
    ("PWM Dual", "Width", "Spread"), ("PWM Tri Sqr", "Width", "Asym"), ("PWM Saw Erase", "Width", "Asym"),
    ("PWM Tri Pinch", "Width", "Asym"), ("H-Sync Saw", "Sync", "Sub"), ("H-Sync Sqr", "Sync", "Sub"),
    ("H-Sync Tri", "Sync", "Sub"), ("Fractal Saw", "Sync", "Asym"), ("Fractal Sqr", "Sync", "Asym"),
    ("Fractal Tri", "Sync", "Asym"), ("Reverse Saw", "Ratio", "Asym"), ("Reverse Sqr", "Ratio", "Asym"),
    ("Reverse Tri", "Ratio", "Asym"), ("Wind Amp Sync", "Sync", "Wind Shape"), ("Metal Saw", "Sync", "Carrier"),
    ("Metal Sqr", "Sync", "Carrier"), ("Metal Tri", "Sync", "Carrier"), ("RM Saw", "RM Coarse", "RM Fine"),
    ("RM Sqr", "RM Coarse", "RM Fine"), ("RM Tri", "RM Coarse", "RM Fine"), ("RM Tri Sqr", "RM Coarse", "RM Fine"),
    ("RM Saw Sqr", "RM Coarse", "RM Fine"), ("RM Saw Tri", "RM Coarse", "RM Fine"),
    ("FM Saw Squ", "FM Depth", "Mod Freq"), ("FM Squ Squ", "FM Depth", "Mod Freq"),
    ("FM Tri Squ", "FM Depth", "Mod Freq"), ("Noise AM Saw", "AM Depth", "Filter"),
    ("Noise AM Squ", "AM Depth", "Filter"), ("Noise AM Tri", "AM Depth", "Filter"), ("Chaos Saw", "Ratio", "Rand"),
    ("Chaos Sqr", "Ratio", "Rand"), ("Chaos Tri", "Ratio", "Rand"), ("Fold Tri", "Fold", "DC Offset"),
    ("Filt Noise", "Cutoff", "Morph"),
]
N_CARBON_CORES = 56
NAME_TABLE = 0x102A7B200                   # the first copy: 56 Core names, then 56 Contour names, ...
NAME_LISTS = {"core": (0, 56), "contour": (56, 56), "xcore": (112, 6)}   # (first entry, length)
NAME_COPIES = 258
MEMCPY = 0x1019D62BC
STRINGARRAY_INIT = 0x101177420
CARBON_RENDER = 0x100DD02AC                # sub sp, sp, #0x30 ; ...
COBALT_RENDER = 0x100DD021C
GRAPH_CORE = 0x5380

# Cobalt filters (feature cobalt-filters). Each of the same 258 compile units builds the Carbon filter Type
# list with a variadic StringArray constructor: x1 = StringRef "SVF LP/BP/HP", x2-x7 and 27 stack
# arguments the other names, `bl 0x10000B604`. The filter section (constructor 0x10098000C) takes the
# Type slider's items and range from it (0x100981150). Each of those calls is replaced by a stub that
# builds the list from the same 34 names plus Cobalt's four (Iron's Types 34-37).
#
# The filter graph (0x100DBA5E0, vtable 0x102B21428) is created with a mode (+0x15C): 0 Cobalt, 1 Carbon.
# Its update (0x100DBCBA0) reads Type, Cutoff, Resonance and the fourth control (Warp in the Carbon
# section) and calls the Cobalt (0x100DBC93C) or Carbon (0x100DBCA80) renderer with the same
# arguments: (graph, type, cutoff, reso, fourth). The Cobalt renderer's Types 0-3 are Reso LP, Balanced
# LP, Balanced HP and Balanced Phase. A stub in front of the Carbon renderer hands Types 34-37 to it
# as 0-3.
COBALT_FILTERS = ["Reso LP", "Balanced LP", "Balanced HP", "Balanced Phase"]
N_CARBON_FILTERS = 34
STRINGREF = 0x101141138
FILTER_LIST_INIT = 0x10000B604
CARBON_FILTER_RENDER = 0x100DBCA80         # sub sp, sp, #0x30 ; ...
COBALT_FILTER_RENDER = 0x100DBC93C

# Param B (feature param-b). Iron keeps each oscillator's Param B at patch +0x66 / +0x67 (parameter IDs
# 0xB4 / 0xB7) and, from the build that adds it, sends and accepts it as NRPN 36:13 / 36:14 with the
# value in CC 38 (iron.py, panel step 7). The app talks to the Carbon editor's sections in
# firmware parameter IDs: a section sends an ID >= 0x80 by turning `B0 id value` into a CC 99/98/38/6
# sequence with a copy of the firmware's ID -> NRPN switch (one per compile unit, 0x46 cases from 0x80),
# and receives the raw CCs. A patch dump (`1D 02`) is fed to the sections through the patch offset -> ID
# table and the same switch.
#   - The Carbon patch table gets ID 0xB4 at +0x66 (+0x67 is already 0xB7), and two copies of the
#     switch (the patch dump's and the oscillator section's) get cases 0xB4 / 0xB7: jump-table entries
#     pointing at stubs that fill 36:13 / 36:14 and join the common tail.
#   - The oscillator section (constructor 0x1009C4E8C, allocated with 0x298 bytes at 0x1009FA114) is
#     allocated with 0x2B8: +0x298 / +0x2A0 hold the two Param B knobs (unique_ptr, the class of the
#     Contour knob "Amount 1"), +0x2A8 / +0x2A9 the last CC 99 / CC 98 values, +0x2B0 app_argon.c's
#     state (argon-cores; 0 otherwise). The allocation stub
#     zeroes them; the end of the constructor makes the knobs as the stock code makes the Contour knob;
#     the destructor deletes them.
#   - Hooks: the slider listener (0x1009C7884) sends a Param B knob's value as NRPN; the MIDI handler
#     (0x1009C95F4) tracks CC 99/98 and sets the knob on CC 38 of 36:13 / 36:14. The Carbon editor's MIDI
#     router (0x100A01xxx; the other editors have their own) doesn't give the sections CC 99/98/6/38: it runs them through an NRPN
#     detector and hands the few NRPNs it knows to their section as `B0 id value`. Iron sends CC 38
#     (value) before CC 6 (0), so that detector would report 0 anyway. The router's call that passes
#     the raw CCs to one section (0x100A02010) is hooked to pass them to the oscillator section too
#     (its stock handler has no case for them). The Contour label
#     update (0x1009C8394, run when a Core changes) titles the knob with the Core's Param B name. Both
#     knob paths put the value in the waveform graph's second parameter (0x100801EC4 with slot 1), which
#     the Cobalt renderer reads as Param B.
#   - Layout (resized 0x1009C6C98, a grid of (row, column, width, height) cells): the desktop grid has 40
#     columns and 72 rows. The Core menus and waveforms move 4 columns inwards and the knobs go outside
#     them. The small-screen grid (30 x 36, used on screens under 500 points) narrows them instead.
PARAM_B_IDS = (0xB4, 0xB7)
PARAM_B_NRPN = ((0x24, 13), (0x24, 14))
CARBON_PATCH_IDS = 0x101B71E40             # Carbon device: patch offset -> ID, 128 bytes
OSC_NRPN_SWITCH = 0x1009C8608
NRPN_SWITCHES = {                          # copy: (jump table, adr base, default case, common tail)
    0x100BFAE70: (0x100BFBB5C, 0x100BFAEAC, 0x100BFBB0C, 0x100BFBB20),   # patch dumps
    OSC_NRPN_SWITCH: (0x1009C92F4, 0x1009C8644, 0x1009C92A4, 0x1009C92B8),
}
OSC_NEW = 0x1009FA118                      # bl operator new (x0 = 0x298)
OSC_SIZE, OSC_KNOBS, OSC_NRPN, OSC_EXT = 0x2B8, 0x298, 0x2A8, 0x2B0   # OSC_EXT: app_argon.c's state
OPERATOR_NEW = 0x1019D5D1C
OSC_CTOR_END = 0x1009C663C                 # bl 0x1016448a0: the Free button's last call, x1 = this + 0x100
OSC_DTOR_BODY = 0x1009C6AC8                # bl 0x1009c6940 (x0 = this), from the destructor
OSC_LISTENER = 0x1009C7884                 # stp x28, x27, [sp, #-0x20]!  (this, slider)
OSC_MIDI_IN = 0x1009C95F4                  # sub sp, sp, #0x50             (this, MidiMessage &, _)
OSC_LABELS = 0x1009C8394                   # sub sp, sp, #0x90             (this, osc)
OSC_LAYOUT = (0x1009C72AC, 0x1009C77D4)    # bl 0x1000a1e9c (grid, bounds): small screen, desktop
OSC_GRAPHS, OSC_CORE_MENUS = 0x188, 0x1E8  # unique_ptrs, osc 1 then osc 2
OSC_SEND = 0x168                           # pointer passed to the NRPN sender
ROUTER_NRPN = 0x100A02010                  # bl section_midi (x0 = a section's listener, x1 = the CC)
ROUTER_EDITOR = 0xE0                       # [sp, #0xe0] in the router: the Carbon editor
EDITOR_OSC = 0x280                         # editor + 0x280: the oscillator section (via osc_section)
OSC_LISTENER_IFACE = 0x108                 # section + 0x108: what section_midi takes
FN = {
    "free_listener": 0x1016448A0, "dtor_body": 0x1009C6940, "make_knob": 0x1000A0CE4,
    "knob_move": 0x1000A0D48, "knob_delete": 0x1000A0D90, "add_visible": 0x101646F88, "label": 0x1000A0DEC,
    "string": 0x101144B14, "string_plus": 0x101148DE0, "string_free": 0x101141468, "set_text": 0x10166EA50,
    "set_range": 0x1016DF9F8, "add_listener": 0x1016EAFC8, "add_mouse": 0x101658BBC, "value": 0x1016DFF20,
    "menu_slider": 0x1000C0574, "midi_data": 0x10001C0E4, "graph_param": 0x100801EC4,
    "send_nrpn": 0x1009FFAC4, "grid_add": 0x1000A1DF8, "grid_layout": 0x1000A1E9C,
    "osc_section": 0x1009FE424, "section_midi": 0x10027AC50,
}
KNOB_SET_VALUE = 0x90                      # knob vtable: setValue(d0, this, notification)
PARAM_B_CELLS = {                          # (row, column, width, height) of the knobs, osc 1 and 2
    "small": ((9, 8, 4, 6), (9, 18, 4, 6)),
    "desktop": ((14, 0, 8, 18), (14, 32, 8, 18)),
}
LAYOUT_MOVES = {                           # fmov d<n>, #old -> #new before a grid_add (column, width)
    0x1009C6F44: (2, 1), 0x1009C6F48: (8, 7), 0x1009C6F70: (20, 22), 0x1009C6F74: (8, 7),    # small: menus
    0x1009C6F9C: (2, 1), 0x1009C6FA0: (8, 7), 0x1009C6FC8: (20, 22), 0x1009C6FCC: (8, 7),    # small: graphs
    0x1009C73AC: (4, 8), 0x1009C73D8: (28, 24),                                              # desktop: graphs
    0x1009C7404: (4, 8), 0x1009C7430: (28, 24),                                              # desktop: menus
}

# Iron's Argon features (2026-11-04). Most of the code is glue/app_argon.c, in the glue segment (see the
# multi below), with its globals in the zero-filled end of __DATA. With any of these features the name
# lists' data goes in that segment too: __TEXT's padding only has room for the stubs.
#   dump-layout    Iron's patch layout: Distortion at +0x02, Free Run in bit 6 of +0x65, whose bits 4 / 5
#                  are bit 7 of the oscillator types. The patch dump decoder (0x100BFAA00: the record goes
#                  to the editor one byte at a time, through the offset -> ID table, as CCs and NRPNs) is
#                  replaced by argon_dump, which decodes a copy with Free Run at +0x02 (the table's ID
#                  there, 0xC3) and XCore alone at +0x65, then sends Distortion (36:17) and any type
#                  above 127 (36:15 / 36:16) as NRPNs, as Iron does live. A record with +0x27 bit 4 has
#                  Cutoff Scaling in bit 3 of that byte: the copy gets it back at +0x63 and the LFO Syncs
#                  alone at +0x27. The patch import writes that layout too. Without it (an Iron older than
#                  2026-11-04) dumps are decoded as before.
#   argon-cores    types 96-135 (Argon's 36 banks, PWM, Clocked / Sine / Square Noise): their names in the
#                  Core lists, "Wave" as their Contour title and "WavMod" as Param B's (Square Noise
#                  too); the parameter list's Osc1Core / Osc2Core range 0-135. A Core above 127 goes out
#                  as NRPN 36:15 / 36:16 (CC 6 = 1, CC 38 = bits 0-6) instead of CC 62 / 63 and comes in
#                  the same way (argon_osc_listener, argon_midi). The oscillator section's waveform update
#                  (0x1009C8598, (section, osc, Core) -> the graph's set-mode 0x10080227C(widget, arg,
#                  mode)) becomes argon_osc_graph: the graph's mode 0 is Argon's (arg = bank, the Contour
#                  knob as the Wave position, 0x100DCFC60(graph, WavMod 0-32) from Param B), modes 3-6
#                  are PWM, Clocked Noise, Sine Noise and Square Noise (the stock Argon editor passes
#                  2-5, one lower, for its Osc2 extras: mode 2 is the Carbon renderer). On the banks and
#                  Square Noise a WavMod menu (33 names) replaces the Param B knob: the oscillator section
#                  is allocated 8 bytes larger for the glue's state (+0x2B0), and the Param B
#                  constructor, destructor and layout stubs call argon_osc_attach / _detach / _cells.
#   oscmod         XCore 6-11 (Argon's OscMod): six more names in the XCore lists (the header's list at
#                  entry 112, built in the same 258 compile units); the XCore menu's range follows the
#                  list. XCore goes out as ID 0xC6 (an NRPN) already.
#   argon-filters  filter Types 38-45: Argon's names after Cobalt's; for the graph, the filter section gets
#                  an ArgonFilterGraph (the Argon editor's own filter graph: 0x250 bytes, constructor
#                  0x100661038(this, sender), Cutoff / Reso / Morph 0-127 at +0x210 / +0x214 / +0x218,
#                  setType 0x1006648E8, rebuild 0x1006614BC, which draws nothing without Cutoff and Reso
#                  sliders attached: the section's own are) as a hidden child of the Carbon graph that
#                  takes no mouse clicks, which the Carbon renderer stub shows and feeds for Types 38-45.
#                  Its curve is stroked in LookAndFeel colour 0x21070013, unset (black) in the Carbon
#                  editor's LookAndFeel: that lookup in its paint (0x100661654) gives our graphs the Carbon
#                  graph's curve colour, 0x21070036, instead. And a Distortion knob
#                  beside Cutoff, NRPN 36:17 both ways: the filter section (operator new 0x210 at
#                  0x1009FA284, constructor call 0x1009FA2D0 with x1 = the editor, destructor body call
#                  0x1009813BC) is allocated 0x10 bytes larger and keeps the glue's state at +0x210. The
#                  Type and Cutoff Scaling menus move to one row under the graph to make room.
#   spread         the oscillator section gets the Argon editor's Spread knob, an ArgonRotaryTextSlider
#                  (0x250 bytes, make_unique 0x1000DF3F0, a juce::Slider at +0, title Label at +0x1C0, value
#                  texts by 0x100679BC8), and NRPN 36:18 both ways. In the mod slots' destination menus, each
#                  destination is an item {String, firmware number + 1} in the mod section's OwnedArray
#                  (+0x330, filled by the call at 0x1009B863C), and each rebuild (0x1009BF8D0) walks the
#                  first 59 and looks up whether the slot's source allows them in the table 0x101B67AE4, one
#                  row of 12 words per firmware number. Past row 58 that table runs into other data, so a copy
#                  with rows 59 to 62 goes in the glue segment and the rebuild and 0x1009C06E4 read that.
#                  Iron allows every source on those rows. The Free button moves from above XMod to the
#                  corner under the section's title, for the knob, on the desktop only.
#   tune-mode      a menu of the Core menus' class, NRPN 36:19 both ways.
#                  Both are read from patch dumps. An Iron from before 2026-11-05 leaves them out of its answer
#                  to the editor's state request (0x426370), so with one they show 0 on connecting until a
#                  patch is loaded or they're changed.
ARGON_BANKS = [                            # types 96-131, Argon's banks 0-35 (Iron's names)
    "VA", "002 1", "002 2", "002 3", "002 4", "Retro", "Math", "Formant", "Terrain", "Peaks", "Complex 1",
    "Complex 2", "Harmonic 1", "Harmonic 2", "Jumble", "Perc", "Reso 1", "Reso 2", "Sweep", "Fold 1", "Fold 2",
    "Fold 3", "Min", "Chaos", "Chew", "Grit", "Gnar", "Wicked", "Transient", "Feedback", "FM Organ", "Metal",
    "Fat", "Filter", "Vsync", "Retro 2",
]
ARGON_X2 = ["PWM", "Clocked Noise", "Sine Noise", "Square Noise"]      # types 132-135
ARGON_CORES = [(n, "Wave", "WavMod") for n in ARGON_BANKS] + \
    [(n, "Wave", "WavMod" if n == "Square Noise" else "Param B") for n in ARGON_X2]
OSCMOD_NAMES = ["Phase Mod", "Hard Sync", "Wind Sync", "Poly Shaper", "Inverter", "Sync RM"]   # XCore 6-11
ARGON_FILTERS = ["Standard", "Standard Notch", "Classic", "Classic Notch", "Ladder", "Ladder Hybrid",
                 "Ladder Phaser", "Sallen-Key"]                # Types 38-45 (Argon's 0-7)
ARGON_FLAGS = {"argon-cores": 1, "argon-filters": 2, "dump-layout": 4, "spread": 8, "tune-mode": 16,
               "iron-name": 32, "iron-colour": 64, "param-b-mod": 128}     # app_argon.c F_*
ARGON_FEATURES = ("dump-layout", "argon-cores", "oscmod", "argon-filters", "spread", "tune-mode", "param-b-mod")
ARGON_DATA = 0x102BFF400                   # __DATA after the multi's globals (MULTI_DATA + 0x400)
ARGON_EXTERNS = {
    "op_new": OPERATOR_NEW, "op_delete": 0x1019D5CF8, "add_and_make_visible": 0x10165495C,
    "add_child": 0x101654798, "set_bounds": 0x10163B65C, "local_bounds": 0x1016451A0, "repaint": 0x1016429E8,
    "string_ctor": 0x101144B14, "string_dtor": 0x101141468, "label_set_text": 0x10166EA50,
    "slider_set_range": 0x1016DF9F8, "slider_value": 0x1016DFF20, "slider_add_listener": 0x1016EAFC8,
    "slider_drag_started": 0x1000A2B60, "slider_drag_ended": 0x1000A2B74, "send_nrpn": 0x1009FFAC4,
    "midi_data": 0x10001C0E4, "menu_set": 0x10067D290, "make_knob": 0x1000A0CE4, "uptr_delete": 0x1000A0D90,
    "osc_labels": OSC_LABELS, "set_graph": 0x10080227C, "graph_wavmod": 0x100DCFC60,
    "cc_event": 0x100EE1930, "midi_dtor": 0x100EDB8BC, "dev_listeners": 0x100AD507C,
    "dev_source": 0x100ADBE00, "dev_send": 0x100ACE740, "filter_make_stock": 0x100981284,
    "filter_dtor_stock": 0x1009812C8, "grid_add": FN["grid_add"], "grid_layout": FN["grid_layout"],
    "afg_ctor": 0x100661038, "afg_set_type": 0x1006648E8, "afg_update": 0x1006614BC,
    "afg_attach_cutoff": 0x1006647B0, "afg_attach_reso": 0x100664818, "afg_attach_morph": 0x100664880,
    "slider_remove_listener": 0x1016EB058, "set_intercepts_mouse": 0x101646F38, "menu_ctor": 0x10067C46C,
    "menu_add_item": 0x10067D544, "graph_param": 0x100801EC4, "laf_find_colour": 0x101657DE0,
    "make_text_knob": 0x1000DF3F0, "text_knob_mode": 0x100679C0C, "text_knob_add": 0x100679BC8,
    "text_knob_set": 0x100679A44, "string_from_int": 0x10115DAF8, "mod_item_ctor": 0x1009BBC28,
    "mod_list_stock": 0x1009BBC64, "device_tree": 0x100C2B700, "tree_dtor": 0x101214FEC, "tree_get": 0x101216538,
    "tree_set": 0x101216758, "ident_ctor": 0x1011435F4, "ident_dtor": 0x10113F59C, "var_ctor": 0x101184DE4,
    "var_dtor": 0x10113F570, "var_is": 0x1011861E8, "laf_holder": 0x100251564, "top_level": 0x1016453EC,
    "send_laf_change": 0x101657A70,
}
DUMP_DECODE = 0x100BFAA00                  # sub sp, sp, #0x170   (device **, const u8 *dump, flag)
TAB_SHOW = 0x100E010B4                     # sub sp, sp, #0x20    (Modal_Tab_Bar *)
OSC_GRAPH = 0x1009C8598                    # sub sp, sp, #0x30    (section, osc, Core)
CORE_RANGE = (0x100AA5C74, 0x100AA6174)    # mov w7, #0x7f: the parameter list's Osc1Core / Osc2Core max
FILTER_NEW = 0x1009FA284                   # bl operator new (x0 = 0x210)
FILTER_MAKE = 0x1009FA2D0                  # bl 0x100981284 (section, editor, int, tree)
FILTER_DTOR_BODY = 0x1009813BC             # bl 0x1009812C8 (section)
FILTER_CELLS = {                           # bl grid_add -> glue: the Type and Cutoff Scaling menus
    0x10098166C: "argon_cell_type_small", 0x1009816E8: "argon_cell_scaling_small",
    0x100981A20: "argon_cell_type_desktop", 0x100981AA8: "argon_cell_scaling_desktop",
}
FILTER_LAYOUT = {0x1009817A8: 0, 0x100981BB4: 1}   # bl grid_layout: small screen, desktop
FILTER_THIS = -0x40                        # [x29, #-0x40] in the filter section's resized: this
AFG_CURVE_COLOUR = 0x100661654             # ArgonFilterGraph::paint: bl LookAndFeel::findColour(0x21070013)
AFG_PAINT_THIS = -0x70                     # [x29, #-0x70] in that paint: this
MOD_DESTS_INIT = 0x1009B863C               # bl 0x1009BBC64 (x0 = the destinations' OwnedArray, x1 = &{items, 59})
MOD_DESTS_LOOP = 0x1009BFAC0               # subs w8, w8, #59: the rebuild's walk over the destinations
MOD_PAIRS = 0x101B67AE4                    # source allowed: [firmware destination][source], 12 words a row
MOD_PAIRS_REFS = {0x1009BFB08: 10, 0x1009C0728: 8}   # adrp/add of it: register
N_MOD_DESTS, MOD_ROW_WORDS, MOD_EXTRA_ROWS = 59, 12, 4   # the extra rows: firmware's 59 Distortion, 60 Osc Spread, 61, 62 Param B
MOD_ROWS = N_MOD_DESTS + MOD_EXTRA_ROWS    # app_import.c N_DESTS
MOD_DEST_FEATURES = {"argon-filters": 1, "spread": 1, "param-b-mod": 2}   # what each adds to the list (app_argon.c argon_mod_dests)
FREE_CELL = (0x1009C776C, 0x1009C7770, 0x1009C7774)   # desktop: fmov d0, #2 ; fmov d3, #18 ; fmov d1, d3 (row, height, column)

EDITOR_AT = TEXT_PAD[0] + 0x40             # after the device name


def text_word(data, addr):
    return struct.unpack_from("<I", data, addr - TEXT_VMADDR)[0]


def adrp_target(pc, word):
    pages = (word >> 29 & 3) | (word >> 5 & 0x7FFFF) << 2                # signed 21-bit page count
    pages -= (pages & 1 << 20) << 1
    return (pc & ~0xFFF) + (pages << 12)


def cstring(data, addr):
    off = addr - TEXT_VMADDR
    return data[off:data.index(b"\0", off)].decode()


def name_list_inits(data, kinds=("core", "contour")):
    """{kind: [...]}: the address of each `bl StringArray(init_list)` building one of the header's lists
    (NAME_LISTS: its first entry and length)"""
    def ptrs(kind, addr):
        n = NAME_LISTS[kind][1]
        return data[addr - TEXT_VMADDR:addr - TEXT_VMADDR + 8 * n]
    sites = {}
    for kind in kinds:
        first, n = NAME_LISTS[kind]
        ref, found = ptrs(kind, NAME_TABLE + 8 * first), []
        pat = struct.pack("<II", movz_w(8, 8 * n), mov(2, 8))      # mov w8, #size ; mov x2, x8
        at = data.find(pat)
        while at >= 0:
            pc = at + TEXT_VMADDR
            a, b = text_word(data, pc + 8), text_word(data, pc + 12)
            if a & 0x9F00001F == 0x90000001 and b & 0xFFC003FF == 0x91000021 \
                    and text_word(data, pc + 16) == branch(pc + 16, MEMCPY, link=True):
                table = adrp_target(pc + 8, a) + (b >> 10 & 0xFFF)
                call = next((q for q in range(pc + 20, pc + 0x50, 4)
                             if text_word(data, q) == branch(q, STRINGARRAY_INIT, link=True)), None)
                if ptrs(kind, table) == ref and call:
                    found.append(call)
            at = data.find(pat, at + 4)
        if len(found) != NAME_COPIES:
            sys.exit(f"found {len(found)} {kind} name lists, expected {NAME_COPIES}")
        sites[kind] = found
    return sites


def filter_list_inits(data):
    """(the address of each `bl 0x10000B604` building the Carbon filter list, the 34 name addresses)"""
    sites, names = [], None
    for at in range(0, len(data) - 4, 4):     # bl rel26 to FILTER_LIST_INIT from anywhere in __text
        w = struct.unpack_from("<I", data, at)[0]
        if w >> 26 == 0x25 and w == branch(at + TEXT_VMADDR, FILTER_LIST_INIT, link=True):
            site = at + TEXT_VMADDR
            # Replay the argument setup: adrp/add into a register, `bl StringRef` takes x1 as the first
            # name, `str x8, [x9, #k]` the stack arguments, x2-x7 the rest
            reg, first, stack = {}, None, {}
            for pc in range(site - 0x300, site, 4):
                w = text_word(data, pc)
                if w & 0x9F000000 == 0x90000000:
                    reg[w & 31] = adrp_target(pc, w)
                elif w & 0xFFC00000 == 0x91000000 and (w >> 5 & 31) == (w & 31) and (w & 31) in reg:
                    reg[w & 31] += w >> 10 & 0xFFF
                elif w == branch(pc, STRINGREF, link=True):
                    first, stack = reg.get(1), {}
                elif w & 0xFFC003FF == 0xF9000128:
                    stack[w >> 10 & 0xFFF] = reg.get(8)
            found = [first] + [reg.get(r) for r in range(2, 8)] + [stack.get(k) for k in range(len(stack))]
            if names is None:
                names = found
            elif found != names:
                sys.exit(f"0x{site:X}: a Carbon filter list with other names")
            sites.append(site)
    if len(sites) != NAME_COPIES or len(names) != N_CARBON_FILTERS or None in names \
            or cstring(data, names[0]) != "SVF LP/BP/HP" or cstring(data, names[-1]) != "Lad Adj Phaser":
        sys.exit(f"found {len(sites)} Carbon filter lists, expected {NAME_COPIES} of {N_CARBON_FILTERS} names")
    return sites, names


def router_stub(a, addr, osc, calls):
    """The editor MIDI router's call for CC 99/98/6/38: the section it went to, then the oscillator
    section (Param B) and each of calls, fn(editor, message) (multi_midi, argon_midi)"""
    addr["router-nrpn"] = a.pc
    a(ldr_x(9, SP, ROUTER_EDITOR), stp_pre(29, 30, -0x20), add_imm(29, SP, 0), stp(19, 9, 0x10), mov(19, 1))
    a.b(FN["section_midi"], link=True)
    if osc:
        a(ldr_x(8, SP, 0x18), add_imm(0, 8, EDITOR_OSC)); a.b(FN["osc_section"], link=True)
        a(cmp_imm(0, 0)); a.b("router-osc-done", EQ)
        a(add_imm(0, 0, OSC_LISTENER_IFACE), mov(1, 19), movz_w(2, 3)); a.b(FN["section_midi"], link=True)
        a.label("router-osc-done")
    for fn in calls:
        a(ldr_x(0, SP, 0x18), mov(1, 19)); a.b(fn, link=True)
    a(ldr_x(19, SP, 0x10), ldp_post(29, 30, 0x20), RET)


def param_b_stubs(a, addr, router_calls=(), n_cores=N_CARBON_CORES + len(COBALT_CORES), argon=None):
    """The Param B stubs, assembled into a after the other editor stubs (addr has "paramb-table").
    router_calls: what the router stub calls after the sections; n_cores: the Core types with a Param B
    title; argon: the glue's addresses (argon-cores)."""
    (msb, lsb), (msb2, lsb2) = PARAM_B_NRPN
    assert msb == msb2 and lsb2 == lsb + 1

    def enter():                                # frame 0x40: x19-x22 saved, locals at sp+0x30
        a(stp_pre(29, 30, -0x40), stp(19, 20, 0x10), stp(21, 22, 0x20), add_imm(29, SP, 0))

    def leave():
        a(ldp(21, 22, 0x20), ldp(19, 20, 0x10), ldp_post(29, 30, 0x40), RET)

    def call(name):
        a.b(FN.get(name, name), link=True)

    # ID -> NRPN switch cases (the switch's frame: [sp, #0x10] = {status, id, value}, [sp, #8] = out[12])
    for sw, (_, _, _, tail) in NRPN_SWITCHES.items():
        for pid, (m, l) in zip(PARAM_B_IDS, PARAM_B_NRPN):
            addr[f"nrpn-{sw:x}-{pid:x}"] = a.pc
            a(ldr_x(9, SP, 8), movz_w(8, m), strb(8, 9, 2), movz_w(8, l), strb(8, 9, 5), strb(31, 9, 8),
              ldr_x(8, SP, 0x10), ldrb(8, 8, 2), strb(8, 9, 0xB))
            a.b(tail)

    # operator new for the oscillator section, with room for the new fields, zeroed
    addr["osc-new"] = a.pc
    a(stp_pre(29, 30, -0x10), add_imm(29, SP, 0), movz_x(0, OSC_SIZE)); call(OPERATOR_NEW)
    a(str_x(31, 0, OSC_KNOBS), str_x(31, 0, OSC_KNOBS + 8), str_x(31, 0, OSC_NRPN), str_x(31, 0, OSC_EXT),
      ldp_post(29, 30, 0x10), RET)

    # end of the constructor (x0 = Free button, x1 = this + 0x100): its last call, then the two knobs,
    # made like the Contour knob
    addr["osc-ctor"] = a.pc
    enter()
    a(sub_imm(19, 1, 0x100)); call("free_listener")
    for osc in (0, 1):
        a(add_imm(20, 19, OSC_KNOBS + 8 * osc), add_imm(8, SP, 0x30)); call("make_knob")
        a(mov(0, 20), add_imm(1, SP, 0x30)); call("knob_move")
        a(add_imm(0, SP, 0x30)); call("knob_delete")
        a(ldr_x(21, 20, 0), mov(0, 19), add_imm(1, 21, 0x18), movn_w(2, 0)); call("add_visible")
        a(add_imm(0, 21, 0x18), fmov_d_x(0, 31), *load_d(1, 127.0), fmov_d(2, 1.0)); call("set_range")
        a(add_imm(0, 21, 0x18), add_imm(1, 19, 0xF8)); call("add_listener")
        a(ldr_x(8, 21, 0), ldr_x(8, 8, KNOB_SET_VALUE), mov(0, 21), fmov_d_x(0, 31), movz_w(1, 0), blr(8))
        a(add_imm(0, 21, 0x18), mov(1, 19), movz_w(2, 1)); call("add_mouse")
        a(mov(0, 19), movz_w(1, osc)); call("paramb-title")
    if argon:                                   # the WavMod menus (argon_osc_attach)
        a(mov(0, 19)); call(argon["argon_osc_attach"])
    leave()

    # destructor: delete the knobs, then the stock body
    addr["osc-dtor"] = a.pc
    a(stp_pre(29, 30, -0x20), add_imm(29, SP, 0), str_x(19, SP, 0x10), mov(19, 0))
    if argon:
        call(argon["argon_osc_detach"])
    a(add_imm(0, 19, OSC_KNOBS + 8))
    call("knob_delete")
    a(add_imm(0, 19, OSC_KNOBS)); call("knob_delete")
    a(mov(0, 19), ldr_x(19, SP, 0x10), ldp_post(29, 30, 0x20)); a.b(FN["dtor_body"])

    # title the knob of osc w1 with its Core's Param B name: table[Core] + table[96 + osc] (" 1" / " 2")
    a.label("paramb-title")
    enter()
    a(mov(19, 0), mov_w(20, 1), add_imm(8, 19, OSC_KNOBS), ldr_x_idx(21, 8, 20), cmp_imm(21, 0))
    a.b("title-done", EQ)
    a(add_imm(8, 19, OSC_CORE_MENUS), add_lsl3(0, 8, 20)); call("menu_slider"); call("value")
    a(fcvtzs_w(22, 0), movz_w(9, n_cores), cmp_reg_w(22, 9)); a.b("title-name", LO)
    a(movz_w(22, 0))
    a.label("title-name")
    a.adr(9, addr["paramb-table"])
    a(add_imm(10, 9, 4), ldrsw_idx(11, 10, 22), add_reg(1, 9, 11), add_imm(0, SP, 0x30)); call("string")
    a.adr(9, addr["paramb-table"])
    a(add_imm(10, 9, 4), add_imm_w(11, 20, n_cores), ldrsw_idx(11, 10, 11), add_reg(1, 9, 11),
      add_imm(0, SP, 0x30), add_imm(8, SP, 0x38)); call("string_plus")
    a(add_imm(0, 21, 0x1D0)); call("label")
    a(add_imm(1, SP, 0x38), movz_w(2, 0)); call("set_text")
    a(add_imm(0, SP, 0x38)); call("string_free")
    a(add_imm(0, SP, 0x30)); call("string_free")
    a.label("title-done")
    leave()

    # Contour label update (this, osc): the stock code, then the Param B title
    a.label("labels-stock")
    a(sub_imm(SP, SP, 0x90)); a.b(OSC_LABELS + 4)
    addr["osc-labels"] = a.pc
    enter()
    a(mov(19, 0), mov_w(20, 1)); call("labels-stock")
    a(cmp_imm_w(20, 1)); a.b("labels-done", HI)
    a(mov(0, 19), mov_w(1, 20)); call("paramb-title")
    a.label("labels-done")
    leave()

    # slider listener (this, slider): a Param B knob sends `B0 B4|B7 value` through the section's ID ->
    # NRPN switch and sender; anything else goes to the stock listener
    a.label("listener-stock")
    a(stp_pre(28, 27, -0x20)); a.b(OSC_LISTENER + 4)
    addr["osc-listener"] = a.pc
    for osc in (0, 1):
        a(ldr_x(9, 0, OSC_KNOBS + 8 * osc), add_imm(9, 9, 0x18), cmp_reg(1, 9)); a.b(f"send{osc}", EQ)
    if argon:                                   # a Core above 127: NRPN 36:15 / 36:16 (argon_osc_listener)
        a(stp_pre(29, 30, -0x20), add_imm(29, SP, 0), stp(0, 1, 0x10))
        a.b(argon["argon_osc_listener"], link=True)
        a(mov_w(9, 0), ldp(0, 1, 0x10), ldp_post(29, 30, 0x20), cmp_imm_w(9, 0)); a.b("listener-done", NE)
    a.b("listener-stock")
    a.label("listener-done")
    a(RET)
    a.label("send0")
    a(movz_w(2, 0)); a.b("send")
    a.label("send1")
    a(movz_w(2, 1))
    a.label("send")
    enter()
    a(mov(19, 0), mov_w(20, 2), mov(0, 1)); call("value")
    a(fcvtzs_w(21, 0), and_w_7f(21, 21), movz_w(8, 0xB0), strb(8, SP, 0x30), movz_w(8, PARAM_B_IDS[0]),
      cmp_imm_w(20, 0)); a.b("send-id", EQ)
    a(movz_w(8, PARAM_B_IDS[1]))
    a.label("send-id")
    a(strb(8, SP, 0x31), strb(21, SP, 0x32), add_imm(0, SP, 0x30), add_imm(1, SP, 0x34))
    call(OSC_NRPN_SWITCH)
    a(ldr_x(0, 19, OSC_SEND), add_imm(1, SP, 0x34), movz_w(2, 1)); call("send_nrpn")
    a.label("graph-b")                          # w20 = osc, w21 = value: the graph's Param B
    a(add_imm(8, 19, OSC_GRAPHS), ldr_x_idx(0, 8, 20), scvtf_d(0, 21), movz_w(1, 0), movz_w(2, 1))
    call("graph_param")
    if argon:                                   # WavMod on Argon banks
        a(mov(0, 19), mov_w(1, 20), mov_w(2, 21)); call(argon["argon_wavmod"])
    leave()

    # MIDI from the synth (this, message, _): the stock handler, then NRPN 36:13 / 36:14 -> the knobs
    a.label("midi-stock")
    a(sub_imm(SP, SP, 0x50)); a.b(OSC_MIDI_IN + 4)
    addr["osc-midi"] = a.pc
    enter()
    a(mov(19, 0), mov(20, 1)); call("midi-stock")
    a(mov(0, 20)); call("midi_data")
    a(ldrb(8, 0, 0), lsr_w(8, 8, 4), cmp_imm_w(8, 0xB)); a.b("midi-done", NE)
    a(ldrb(9, 0, 1), ldrb(10, 0, 2), cmp_imm_w(9, 99)); a.b("cc98", NE)
    a(strb(10, 19, OSC_NRPN)); a.b("midi-done")
    a.label("cc98")
    a(cmp_imm_w(9, 98)); a.b("cc38", NE)
    a(strb(10, 19, OSC_NRPN + 1)); a.b("midi-done")
    a.label("cc38")
    a(cmp_imm_w(9, 38)); a.b("midi-done", NE)
    a(ldrb(11, 19, OSC_NRPN), cmp_imm_w(11, msb)); a.b("midi-done", NE)
    a(ldrb(11, 19, OSC_NRPN + 1), sub_imm_w(20, 11, lsb), cmp_imm_w(20, 1)); a.b("midi-done", HI)
    a(mov_w(21, 10), add_imm(8, 19, OSC_KNOBS), ldr_x_idx(0, 8, 20), cmp_imm(0, 0)); a.b("midi-done", EQ)
    a(ldr_x(8, 0, 0), ldr_x(8, 8, KNOB_SET_VALUE), scvtf_d(0, 21), movz_w(1, 0), blr(8))
    a.b("graph-b")
    a.label("midi-done")
    leave()

    router_stub(a, addr, True, router_calls)

    # layout: the knobs' cells, then the stock layout call (x0 = grid, x1/x2 = bounds; this at x29 - 0xF0)
    for kind in ("small", "desktop"):
        addr[f"layout-{kind}"] = a.pc
        a(stp_pre(29, 30, -0x40), stp(19, 20, 0x10), stp(21, 22, 0x20), ldur_x(19, 29, -0xF0),
          add_imm(29, SP, 0), mov(20, 0), mov(21, 1), mov(22, 2))
        for osc, cell in enumerate(PARAM_B_CELLS[kind]):
            a(ldr_x(1, 19, OSC_KNOBS + 8 * osc), cmp_imm(1, 0)); a.b(f"cell-{kind}{osc}", EQ)
            a(add_imm(1, 1, 0x18), mov(0, 20))
            for d, v in enumerate(cell):
                a(*load_d(d, float(v)))
            call("grid_add")
            a.label(f"cell-{kind}{osc}")
        if argon:                               # the WavMod menus in the knobs' place
            a(mov(0, 20), mov(1, 19), movz_w(2, kind == "desktop")); call(argon["argon_osc_cells"])
        a(mov(0, 20), mov(1, 21), mov(2, 22)); call("grid_layout")
        leave()


def name_lists(cores, filter_names, param_b, feats=()):
    """{kind: [names]} for the list stubs and the Param B titles (strings, or addresses of the app's own
    for the filter list)"""
    argon = cores and "argon-cores" in feats
    extra = COBALT_CORES + (ARGON_CORES if argon else [])
    lists = {}
    if cores:
        lists["core"] = [c[0] for c in extra]
        lists["contour"] = [c[1] for c in extra]
    if "oscmod" in feats:
        lists["xcore"] = OSCMOD_NAMES
    if filter_names:
        lists["filter"] = filter_names + COBALT_FILTERS + (ARGON_FILTERS if "argon-filters" in feats else [])
    if param_b:                                 # the Param B knob's title per Core (no list stub)
        lists["paramb"] = ["Param B"] * N_CARBON_CORES + [c[2] for c in extra] + [" 1", " 2"]
    return lists


def list_data(base, lists):
    """(bytes at base, {"empty", kind + "-table": address}): per list a u32 count and the i32 offsets of
    its strings from the count, then the new strings"""
    tables = 16 + sum(4 + 4 * len(v) for v in lists.values())
    strings, where = b"", {}
    for s in (s for v in lists.values() for s in v if isinstance(s, str)):
        if s not in where:
            where[s] = base + tables + len(strings)
            strings += s.encode() + b"\0"
    data, addr = bytes(16), {"empty": base}                  # {nullptr, 0}: an empty init_list
    for kind, items in lists.items():
        addr[kind + "-table"] = base + len(data)
        data += struct.pack("<I", len(items))
        data += b"".join(struct.pack("<i", where.get(s, s) - addr[kind + "-table"]) for s in items)
    data += strings
    data += bytes(-len(data) % 16)
    return data, addr


def editor_block(cores, filter_names, param_b=False, router_calls=(), feats=(), glue=None, data_at=None):
    """(bytes at EDITOR_AT, {stub name: address}, list data) for the Cobalt Cores (cores=True), filters
    (filter_names = the Carbon filter names' addresses) and Param B (its router stub also calls
    router_calls), with the Argon features in feats (glue: app_argon's addresses). The list data goes at
    data_at when given (and is returned for the caller to place), else in front of the stubs."""
    lists = name_lists(cores, filter_names, param_b, feats)
    data, addr = list_data(data_at or EDITOR_AT, lists)
    argon_cores = cores and param_b and "argon-cores" in feats
    argon_filters = filter_names and "argon-filters" in feats
    n_cores = N_CARBON_CORES + len(COBALT_CORES) + (len(ARGON_CORES) if argon_cores else 0)
    if data_at is not None:
        tail, data = data, b""
    else:
        tail = b""

    a = Asm(EDITOR_AT + len(data))
    for kind in (k for k in lists if k != "paramb"):   # x0 = this, x1 = &{const char **, size}
        addr[kind + "-list"] = a.pc
        if kind == "filter":                    # replaces the whole variadic constructor
            a.adr(1, addr["empty"])
        a.adr(2, addr[kind + "-table"])
        a.b("list")
    a.label("list")                             # copy the list's pointers, append ours, build from all of them
    a(stp_pre(29, 30, -0x10), add_imm(29, SP, 0), sub_imm(SP, SP, 0x510),
      ldr_x(9, 1, 0), ldr_x(10, 1, 8), movz(11, 0))
    a.label("copy")
    a(cmp_reg(11, 10)); a.b("append", HS)
    a(ldr_x_idx(12, 9, 11), str_x_idx(12, SP, 11), add_imm(11, 11, 1)); a.b("copy")
    a.label("append")
    a(ldr_w(13, 2, 0), movz(15, 0))
    a.label("next")
    a(cmp_reg(15, 13)); a.b("build", HS)
    a(add_imm(14, 15, 1), ldrsw_idx(12, 2, 14), add_reg(12, 2, 12), str_x_idx(12, SP, 11),
      add_imm(11, 11, 1), add_imm(15, 15, 1)); a.b("next")
    a.label("build")                            # list = {sp, x11} at sp+0x500 (room for 160 pointers)
    a(add_imm(12, SP, 0x500), add_imm(16, SP, 0), str_x(16, 12, 0), str_x(11, 12, 8), mov(1, 12))
    a.b(STRINGARRAY_INIT, link=True)
    a(add_imm(SP, SP, 0x510), ldp_post(29, 30, 0x10), RET)

    if cores:
        addr["render"] = a.pc                   # x0 = graph
        a(movz(9, GRAPH_CORE), ldr_w_reg(10, 0, 9), cmp_imm_w(10, N_CARBON_CORES)); a.b("cobalt", HS)
        a(sub_imm(SP, SP, 0x30)); a.b(CARBON_RENDER + 4)
        a.label("cobalt")                       # render Core - 56 as a Cobalt algorithm, then put it back
        a(stp_pre(29, 30, -0x20), add_imm(29, SP, 0), str_x(19, SP, 0x10), mov(19, 0),
          sub_imm_w(10, 10, N_CARBON_CORES), str_w_reg(10, 0, 9))
        a.b(COBALT_RENDER, link=True)
        a(movz(9, GRAPH_CORE), ldr_w_reg(10, 19, 9), add_imm_w(10, 10, N_CARBON_CORES), str_w_reg(10, 19, 9),
          ldr_x(19, SP, 0x10), ldp_post(29, 30, 0x20), RET)
    if filter_names:
        addr["filter-render"] = a.pc            # x0 = graph, w1 = Type, w2-w4 = cutoff, reso, fourth
        if argon_filters:                       # Types 38-45: the Argon graph over it (argon_filter_render)
            a(stp_pre(29, 30, -0x40), add_imm(29, SP, 0), stp(0, 1, 0x10), stp(2, 3, 0x20), str_x(4, SP, 0x30))
            a.b(glue["argon_filter_render"], link=True)
            a(mov_w(9, 0), ldp(0, 1, 0x10), ldp(2, 3, 0x20), ldr_x(4, SP, 0x30), ldp_post(29, 30, 0x40),
              cmp_imm_w(9, 0)); a.b("filter-argon", NE)
        a(cmp_imm_w(1, N_CARBON_FILTERS)); a.b("cobalt-filter", HS)
        a(sub_imm(SP, SP, 0x30)); a.b(CARBON_FILTER_RENDER + 4)
        a.label("cobalt-filter")
        a(sub_imm_w(1, 1, N_CARBON_FILTERS)); a.b(COBALT_FILTER_RENDER)
        a.label("filter-argon")
        a(RET)
    if param_b:
        param_b_stubs(a, addr, router_calls, n_cores, glue if argon_cores else None)
    block = data + a.code()
    if EDITOR_AT + len(block) > TEXT_PAD[1]:
        sys.exit("the editor stubs don't fit in __TEXT's padding")
    return block, addr, tail


def param_b_patches(data, addr):
    def word(w):
        return struct.pack("<I", w)

    def bl(pc, target):
        return word(branch(pc, target, link=True))

    off = CARBON_PATCH_IDS + 0x66
    patches = [Patch("paramb-patch", off, b"\0", bytes([PARAM_B_IDS[0]]),
                     "patch dumps: +0x66 is ID 0xB4 (Param B 1)")]
    for sw, (table, base, default, _) in NRPN_SWITCHES.items():
        for pid in PARAM_B_IDS:
            entry = table + 4 * (pid - 0x80)
            patches.append(Patch("paramb-nrpn", entry, struct.pack("<i", default - base),
                                 struct.pack("<i", addr[f"nrpn-{sw:x}-{pid:x}"] - base),
                                 "ID -> NRPN switches: 0xB4 / 0xB7 -> 36:13 / 36:14"))
    patches += [
        Patch("paramb-alloc", OSC_NEW - 4, word(movz_x(0, 0x298)) + bl(OSC_NEW, OPERATOR_NEW),
              word(movz_x(0, 0x298)) + bl(OSC_NEW, addr["osc-new"]),
              f"oscillator section: 0x298 -> 0x{OSC_SIZE:X} bytes"),
        Patch("paramb-ctor", OSC_CTOR_END, bl(OSC_CTOR_END, FN["free_listener"]), bl(OSC_CTOR_END, addr["osc-ctor"]),
              "oscillator section: make the Param B knobs"),
        Patch("paramb-dtor", OSC_DTOR_BODY, bl(OSC_DTOR_BODY, FN["dtor_body"]), bl(OSC_DTOR_BODY, addr["osc-dtor"]),
              "oscillator section: delete them"),
        Patch("paramb-send", OSC_LISTENER, word(stp_pre(28, 27, -0x20)), word(branch(OSC_LISTENER, addr["osc-listener"])),
              "knob -> NRPN 36:13 / 36:14"),
        Patch("paramb-receive", OSC_MIDI_IN, word(sub_imm(SP, SP, 0x50)), word(branch(OSC_MIDI_IN, addr["osc-midi"])),
              "NRPN 36:13 / 36:14 -> knob and waveform"),
        Patch("paramb-router", ROUTER_NRPN, bl(ROUTER_NRPN, FN["section_midi"]), bl(ROUTER_NRPN, addr["router-nrpn"]),
              "editor MIDI router: CC 99/98/6/38 also to the oscillator section"),
        Patch("paramb-title", OSC_LABELS, word(sub_imm(SP, SP, 0x90)), word(branch(OSC_LABELS, addr["osc-labels"])),
              "knob title: the Core's Param B name"),
    ]
    for site, kind in zip(OSC_LAYOUT, ("small", "desktop")):
        patches.append(Patch("paramb-layout", site, bl(site, FN["grid_layout"]), bl(site, addr[f"layout-{kind}"]),
                             "layout: the knobs beside the waveforms"))
    for site, (old, new) in LAYOUT_MOVES.items():
        rd = text_word(data, site) & 31
        patches.append(Patch("paramb-layout", site, word(fmov_d(rd, old)), word(fmov_d(rd, new)),
                             "layout: the knobs beside the waveforms"))
    return patches


def editor_patches(data, cores, filters, param_b=False, router_calls=(), feats=(), glue=None, data_at=None):
    """(patches, list data for data_at): the editor block in __TEXT's padding and its hooks"""
    filter_sites, filter_names = filter_list_inits(data) if filters else ([], None)
    block, addr, tail = editor_block(cores, filter_names, param_b, router_calls, feats, glue, data_at)
    lists = name_lists(cores, filter_names, param_b, feats)
    what = " and ".join(w for w, on in (("Cobalt Core", cores), ("Cobalt filter", filters), ("Param B", param_b),
                                        ("XCore", "oscmod" in feats)) if on)
    patches = [Patch("editor-block", EDITOR_AT, bytes(len(block)), block,
                     f"{what} names and stubs (__TEXT padding)")]
    if cores:
        n = N_CARBON_CORES + len(lists["core"])
        patches.append(Patch("cobalt-render", CARBON_RENDER, struct.pack("<I", sub_imm(SP, SP, 0x30)),
                             struct.pack("<I", branch(CARBON_RENDER, addr["render"])),
                             "waveform: Cores 56-95 drawn by the Cobalt renderer"))
    kinds = (("core", "contour") if cores else ()) + (("xcore",) if "oscmod" in feats else ())
    for kind, calls in name_list_inits(data, kinds).items():
        first, n = NAME_LISTS[kind]
        name = "oscmod-xcore" if kind == "xcore" else f"cobalt-{kind}"
        patches += [Patch(name, pc, struct.pack("<I", branch(pc, STRINGARRAY_INIT, link=True)),
                          struct.pack("<I", branch(pc, addr[kind + "-list"], link=True)),
                          f"{kind} name lists: {n} -> {n + len(lists[kind])} entries")
                    for pc in calls]
    if filters:
        patches.append(Patch("filter-render", CARBON_FILTER_RENDER, struct.pack("<I", sub_imm(SP, SP, 0x30)),
                             struct.pack("<I", branch(CARBON_FILTER_RENDER, addr["filter-render"])),
                             "filter graph: Types 34-37 drawn by the Cobalt renderer"
                             + (", 38-45 by the Argon graph" if "argon-filters" in feats else "")))
        patches += [Patch("filter-names", pc, struct.pack("<I", branch(pc, FILTER_LIST_INIT, link=True)),
                          struct.pack("<I", branch(pc, addr["filter-list"], link=True)),
                          f"filter Type lists: 34 -> {len(lists['filter'])} entries")
                    for pc in filter_sites]
    if param_b:
        patches += param_b_patches(data, addr)
    return patches, tail


def argon_patches(addr, feats):
    """The hooks into glue/app_argon.c (addr: its symbols and stubs)"""
    def word(w):
        return struct.pack("<I", w)

    def bl(pc, target):
        return word(branch(pc, target, link=True))

    patches = []
    if "dump-layout" in feats:
        patches.append(Patch("dump-layout", DUMP_DECODE, word(sub_imm(SP, SP, 0x170)),
                             word(branch(DUMP_DECODE, addr["argon_dump"])),
                             "patch dumps: Distortion, Free Run and the type bits in Iron's layout"))
    if "iron-colour" in feats:
        patches.append(Patch("iron-colour", TAB_SHOW, word(sub_imm(SP, SP, 0x20)),
                             word(branch(TAB_SHOW, addr["iron_tab_show"])),
                             "tabs: Iron's colours in the Carbon editor while a synth running Iron is on show"))
    if "argon-cores" in feats:
        patches.append(Patch("argon-graph", OSC_GRAPH, word(sub_imm(SP, SP, 0x30)),
                             word(branch(OSC_GRAPH, addr["argon_osc_graph"])),
                             "waveform: types 96-135 drawn in the graph's Argon, PWM and noise modes"))
        for site in CORE_RANGE:
            patches.append(Patch("argon-range", site, word(movz_w(7, 0x7F)), word(movz_w(7, 135)),
                                 "parameter list: Osc1Core / Osc2Core 0-135"))
    if "argon-filters" in feats:
        patches += [
            Patch("argon-filter-new", FILTER_NEW, bl(FILTER_NEW, OPERATOR_NEW), bl(FILTER_NEW, addr["argon_filter_new"]),
                  "filter section: 0x210 -> 0x220 bytes"),
            Patch("argon-filter-make", FILTER_MAKE, bl(FILTER_MAKE, ARGON_EXTERNS["filter_make_stock"]),
                  bl(FILTER_MAKE, addr["argon_filter_make"]), "filter section: the Distortion knob and the Argon graph"),
            Patch("argon-filter-dtor", FILTER_DTOR_BODY, bl(FILTER_DTOR_BODY, ARGON_EXTERNS["filter_dtor_stock"]),
                  bl(FILTER_DTOR_BODY, addr["argon_filter_dtor"]), "filter section: delete them"),
        ]
        for site, fn in FILTER_CELLS.items():
            patches.append(Patch("argon-filter-cells", site, bl(site, FN["grid_add"]), bl(site, addr[fn]),
                                 "layout: Type and Cutoff Scaling on one row"))
        for site, kind in FILTER_LAYOUT.items():
            patches.append(Patch("argon-filter-layout", site, bl(site, FN["grid_layout"]),
                                 bl(site, addr[f"filter-layout-{kind}"]), "layout: Distortion beside Cutoff"))
        patches.append(Patch("argon-filter-colour", AFG_CURVE_COLOUR, bl(AFG_CURVE_COLOUR, ARGON_EXTERNS["laf_find_colour"]),
                             bl(AFG_CURVE_COLOUR, addr["graph-colour"]),
                             "Argon graph: the Carbon graph's curve colour (the Carbon LookAndFeel has no Argon one)"))
    new_dests = sum(n for feat, n in MOD_DEST_FEATURES.items() if feat in feats)
    if new_dests:
        patches += [
            Patch("mod-dests", MOD_DESTS_INIT, bl(MOD_DESTS_INIT, ARGON_EXTERNS["mod_list_stock"]),
                  bl(MOD_DESTS_INIT, addr["argon_mod_dests"]), "mod slots: Iron's destinations"),
            Patch("mod-dests", MOD_DESTS_LOOP, word(subs_imm_w(8, 8, N_MOD_DESTS)),
                  word(subs_imm_w(8, 8, N_MOD_DESTS + new_dests)), "mod slots: Iron's destinations"),
        ]
        for site, reg in MOD_PAIRS_REFS.items():
            patches.append(Patch("mod-pairs", site, load_string(site, reg, MOD_PAIRS), load_string(site, reg, addr["mod-pairs"]),
                                 "mod slots: the table of allowed sources, with Iron's destinations"))
    if "spread" in feats:
        row, height, column = FREE_CELL
        patches += [Patch("spread-free", site, word(old), word(new), "layout: the Free button under the title, for the Spread knob")
                    for site, old, new in ((row, fmov_d(0, 2.0), fmov_d(0, 5.0)), (height, fmov_d(3, 18.0), fmov_d(3, 9.0)),
                                           (column, fmov_d_d(1, 3), fmov_d(1, 2.0)))]
    return patches


def argon_block(base, feats, iron_name):
    """(bytes at base, {name: address}): the features' flags, the name for a synth running Iron, the
    trampolines for the three hooked entry points, glue/app_argon.c and the filter layout stubs"""
    arm64_obj, glue = load_app_glue("app_argon")
    flags = sum(v for k, v in ARGON_FLAGS.items() if k in feats)
    head = bytes([flags]) + bytes(15) + iron_name.encode().ljust(NAME_MAX + 16, b"\0")
    a = Asm(base + len(head))                   # the stock first instruction, then the rest of the function
    tramp = {"dump_stock": a.pc}
    a(sub_imm(SP, SP, 0x170)); a.b(DUMP_DECODE + 4)
    tramp["osc_graph_stock"] = a.pc
    a(sub_imm(SP, SP, 0x30)); a.b(OSC_GRAPH + 4)
    tramp["tab_show_stock"] = a.pc
    a(sub_imm(SP, SP, 0x20)); a.b(TAB_SHOW + 4)
    head += a.code()
    externs = dict(ARGON_EXTERNS, argon_flags=base, iron_name=base + 16, argon_globals=ARGON_DATA, **tramp)
    text, addr = arm64_obj.link_object(glue, base + len(head), externs)
    addr.update(tramp)
    text += bytes(-len(text) % 16)
    a = Asm(base + len(head) + len(text))
    for kind in (0, 1):                         # x0 = grid, x1/x2 = bounds, this at [x29, #-0x40]
        addr[f"filter-layout-{kind}"] = a.pc
        a(ldur_x(3, 29, FILTER_THIS), movz_w(4, kind))
        a.b(addr["argon_filter_layout"])
    addr["graph-colour"] = a.pc                 # x0 = LookAndFeel, w1 = colour ID, the graph at [x29, #-0x70]
    a(ldur_x(2, 29, AFG_PAINT_THIS))
    a.b(addr["argon_graph_colour"])
    return head + text + a.code(), addr


# Patch import (features cobalt-import, argon-import). The Carbon Preset Manager imports a patch file (Import,
# or Import Bank from Folder) in 0x1009E1388: it reads the whole file into a 137-byte stack buffer at
# x29 - 0xA1 (`blr` at 0x1009E156C), then requires F0 ... F7, the Modal ID, model 0x1D ("is not a
# CARBON SysEx message") and type 02 ("is not a CARBON patch"), and sends bytes 1-135 on. It is the
# Carbon editor's only 137-byte read. The first check, `ldurb w8, [x29, #-0xa1]` at 0x1009E1574, becomes
# a call to a stub that passes the buffer to the glue (glue/app_import.c, patch_import), then does that
# load. The glue turns a patch dump (F0 00 21 07 <model> 02 <bank> <slot> <128 bytes> F7) into Iron's format
# in place and leaves anything else alone. It goes in the glue segment, as it doesn't fit in __TEXT's padding
# with Argon's tables. What it converts (convert_patch below does the same, for checking):
#
# Carbon (with dump-layout): what the synth's am_convert does on loading, so that the saved record is Iron's
# from the start. A record with the layout bit is Iron's already and is left alone.
#
# Cobalt:
#   - Model byte 0x19 -> 0x1D.
#   - Osc1/2 Alg (+0x31/+0x32, 0-39) -> Core 56-95 (Iron's Cobalt Cores, same order).
#   - Osc1/2 Param B (+0x09/+0x0A) -> +0x66/+0x67, where Iron keeps it.
#   - Mix (+0x08): Cobalt crossfades o1 + m * (o2 - o1), m = Mix / 127 (126 and 127 -> 1; Cobalt 2.1
#     slave 0x439D40). Carbon sums o1 * g(Level1) + o2 * g(Level2). The louder oscillator gets full
#     Level and the other keeps Cobalt's ratio to it: relative gains min(1, 2(1 - m)) and min(1, 2m),
#     so a centred Mix gives both full Level. XMod (+0x08 on Carbon) and XCore (+0x65) are set to 0,
#     a plain sum.
#   - Filter Type (+0x33) renumbered: Cobalt 0-3 -> 34-37, 4-5 -> 0-1, 6-30 -> 8-32. Morph and Warp are
#     the same byte (+0x17). Cutoff Scaling (+0x63) Relative/Bipolar stay as they are. Iron has no Legacy, so a
#     Legacy patch has its Cutoff, FEG Amount, Note>Cutoff, AftT>Cutoff and cutoff mod depths refitted to Iron's
#     straight-line Cutoff over the keys its Octave plays (legacy_cutoff; NOTES.md, "Legacy Cutoff Scaling").
#   - LFOs: Rate and Sync are the same on both. Shape: Cobalt's 7 waveforms -> the Carbon Shapes that
#     render the same waveform at Transform 0. Mode: Cobalt's three bytes (+0x2A, +0x2B, +0x28) ->
#     Carbon's packed +0x28; Transform (+0x2A, +0x2B, +0x64 on Carbon) 63, which is 0.
#   - Mod matrix: destinations 16-54 move up 3 (Carbon has LFO1-3 Transform at 16-18); Mix -> Osc2
#     Level, plus Osc1 Level with the opposite depth in a free slot; Osc1/2 B -> Iron's 61 / 62 (param-b-mod).
#   - With dump-layout (Iron's 2026-11-04 layout), Free Run (Cobalt's +0x02) goes to bit 6 of +0x65 and
#     +0x02 (Distortion on Iron) is 0, and Cutoff Scaling goes to +0x27 with the layout bit. Without it,
#     Free Run stays at +0x02 and Cutoff Scaling at +0x63.
#
# Argon (all read from the Argon 3.2 firmware: see NOTES.md, "Argon patch import"):
#   - Model byte 0x18 -> 0x1D. Osc1 and Osc2 swap, in everything that has a side.
#   - Banks -> types 96-131 (bit 7 in +0x65); Osc2's 123-126 -> 132-135; Wave -> Contour; WavMod -> Param B.
#   - Osc Mode (+0x0B >> 4) -> XCore 6, 0, 0, 7, 8, 9, 10, 11; OscMod amount -> XMod (Amp Mod's is about
#     half: table). Mix -> the two Levels, at the crossfade's own gains. Spread +0x0A -> +0x63.
#   - Filter Type + 38, Cutoff Scaling as for Cobalt (with Argon's own Legacy laws), Free Run, Vintage, Voice Width and Linked Sequence
#     to Carbon's places. AEG Amount (+0x1C) is bipolar on Argon, and only positive on Carbon.
#   - LFOs: Rate is on another curve, and LFO2's first half covers all of it. Shape morphs sine, a fatter sine,
#     falling ramp, square, S&H: the Carbon Shape and Transform closest to each value. LFO3 is off.
#   - Ratios: Iron's Osc1 (Argon's Osc2) has the upper pitch, Iron's Osc2 the inverse ratio.
#   - Mod matrix: renumbered and swapped, with Mix as for Cobalt. Slots Iron's panel doesn't allow are cleared.
IMPORT_SITE = 0x1009E1574                  # ldurb w8, [x29, #-0xa1]: the buffer's first byte
IMPORT_BUF = -0xA1                         # the 137-byte buffer, from x29
ARGON_MODEL, COBALT_MODEL, CARBON_MODEL = 0x18, 0x19, 0x1D
N_COBALT_ALGS = 40
# Carbon 1.1 slave: an oscillator's gain is the curve 0x452298 (256 floats) at Level / 127 * 255,
# interpolated; Level 127 (1.0) is clamped to 0.99006. Gain x 10000 for Level 0-127:
LEVEL_GAIN = [
    0, 0, 8, 9, 10, 12, 13, 15, 17, 19, 21, 23, 26, 29, 32, 35, 39, 43, 47, 52, 57, 63, 69, 76, 83, 91,
    99, 108, 117, 128, 139, 150, 163, 176, 191, 206, 222, 239, 257, 277, 297, 319, 342, 366, 391, 418,
    447, 476, 508, 540, 575, 611, 649, 688, 729, 773, 818, 864, 913, 964, 1017, 1072, 1129, 1188, 1250,
    1314, 1380, 1448, 1518, 1591, 1667, 1744, 1824, 1907, 1992, 2079, 2170, 2262, 2357, 2455, 2555,
    2658, 2763, 2871, 2981, 3095, 3210, 3328, 3449, 3572, 3698, 3827, 3957, 4091, 4227, 4365, 4506,
    4649, 4795, 4942, 5093, 5245, 5400, 5557, 5717, 5878, 6042, 6208, 6376, 6546, 6718, 6891, 7067,
    7245, 7424, 7605, 7788, 7973, 8159, 8347, 8536, 8727, 8919, 9113, 9308, 9504, 9702, 9901,
]
# Carbon LFO Shape (value / 9 picks one of 15) for each Cobalt waveform (value / 18 picks one of 7):
# sine, triangle, square, ramp up, ramp down, S&H, S&H glide -> Sine-Saw, Tri Vari, Sqr Leaky, Ramp>
# Shaped, Ramp< Shaped, S+H Ramped, S+H Slewed, at the middle of their ranges
LFO_SHAPES = [4, 22, 58, 67, 94, 121, 126]
TRANSFORM_ZERO = 63
MOD_SLOTS, EMPTY_SLOT = 0x68, (0x7F, 0x7F, 63)


def mix_levels():
    """(Level1, Level2) for each Cobalt Mix value"""
    def level(rel):                             # the Level whose gain is closest to rel x full
        return min(range(128), key=lambda n: (abs(LEVEL_GAIN[n] - rel * LEVEL_GAIN[127]), n))
    out = []
    for mix in range(128):
        m = 1.0 if mix >= 126 else mix / 127
        out.append((level(min(1.0, 2 * (1 - m))), level(min(1.0, 2 * m))))
    return out


# Argon
FLAG_LAYOUT, FLAG_ARGON, FLAG_PARAM_B = 1, 2, 4   # import_tab.flags
FIRST_BANK_TYPE, TYPE_PWM, TYPE_CLOCKED = 96, 132, 133
XCORES = [6, 0, 0, 7, 8, 9, 10, 11]        # for each Argon Osc Mode (Phase Mod ... Sync RM)
ARGON_OSC2_PITCH, ARGON_OSC_MOD, ARGON_OSC1_PITCH = 4, 5, 33
DEST_CLEAR, DEST_MIX = 0xFF, 0xFE
# Argon's mod destination -> Iron's, the two oscillators swapped: Osc1/2 Wave, Mix, Global Pitch, Osc2 Pitch,
# Osc Mod Amt, LFO1/2 Rate, Shape and Depth, Filter Cutoff, Reso, Morph, FEG, AEG and MEG ADSR + Amount,
# Distortion, Osc Spread, Voice Glide, Osc1 Pitch, FX Amount, FX1-3 A-F, "-"
ARGON_DESTS = ([1, 0, DEST_MIX, 38, 5, 2, 7, 8, 10, 11, 13, 14] + list(range(19, 37)) + [59, 60, 37, 6]
               + list(range(39, 58)) + [DEST_CLEAR])
ARGON_LAST_SOURCE = 10
LFO_SYNC_ON, LFO2_KEYED = 64, 64
AEG_ZERO = 0x7FFF
# LFO2 from Rate 64: the voice's pitch x these, four Rates each (f/128 ... f*2.5). Iron has no key-tracked LFO:
# they're taken at middle C, so most of them are its fastest rate.
LFO2_RATIOS = [1 / 128, 1 / 64, 1 / 32, 1 / 16, 1 / 8, 3 / 16, 1 / 4, 3 / 8, 1 / 2, 3 / 4, 1, 5 / 4, 4 / 3, 3 / 2, 2, 5 / 2]
MIDDLE_C = 261.63
# (first Argon Shape, Carbon Shape, Transform): the closest of Carbon's waves over a cycle (phase aside) to
# Argon's at that Shape. Its Shape crossfades four tables, sine (0), a fatter sine (32), a falling ramp (64) and
# a square (96), then a slewed S&H, which has no fixed wave, so it starts at the middle of the last crossfade.
# Carbon's: 4 Sine-Saw, 31 Tri Low Sync, 40 Tri Clamp, 58 Sqr Leaky, 112 Ramp< Clamp, 121 S+H Ramped.
ARGON_LFO_SHAPES = [
    (0, 4, 63), (25, 40, 0), (34, 4, 60), (35, 4, 58), (36, 4, 56), (37, 4, 54), (38, 4, 52), (39, 4, 48),
    (40, 4, 46), (41, 4, 42), (42, 4, 40), (43, 4, 36), (44, 4, 32), (45, 4, 28), (46, 4, 24), (47, 4, 20),
    (48, 4, 14), (49, 4, 2), (57, 31, 2), (60, 112, 63), (67, 31, 2), (72, 4, 2), (79, 58, 38), (81, 58, 40),
    (82, 58, 42), (83, 58, 44), (85, 58, 46), (86, 58, 48), (88, 58, 50), (89, 58, 52), (91, 58, 54), (92, 58, 56),
    (93, 58, 58), (95, 58, 60), (96, 58, 63), (112, 121, 63),
]
# Each Tune's semitones, as the panels show them. A Tune in Ratios is the just version of these, in Argon's
# slave's table (0x45BEF0): the chromatic ratios below, with the octaves of the semitones
TUNE_SEMIS = [
    -24, -24, -24, -24, -23, -23, -22, -22, -21, -21, -21, -20, -20, -20, -19, -19, -19, -18, -18, -17, -17, -17,
    -16, -16, -15, -15, -15, -14, -14, -13, -13, -12, -12, -12, -12, -11, -11, -10, -10, -9, -9, -9, -8, -8, -8, -7,
    -7, -7, -6, -6, -5, -5, -5, -4, -4, -3, -3, -3, -2, -2, -1, -1, 0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 5,
    6, 6, 7, 7, 7, 8, 8, 9, 9, 9, 10, 10, 11, 11, 12, 12, 12, 12, 13, 13, 14, 14, 15, 15, 15, 16, 16, 16, 17, 17, 17,
    18, 18, 19, 19, 19, 20, 20, 21, 21, 21, 22, 22, 23, 23, 24, 24, 24, 24,
]
JUST_RATIOS = [1, 16 / 15, 9 / 8, 6 / 5, 5 / 4, 4 / 3, 64 / 45, 3 / 2, 8 / 5, 5 / 3, 16 / 9, 15 / 8]
FINE_ZERO, FINE_BIAS, FINE_CENTS = 63, 16, 100 / 63


def carbon_lfo_rate(hz):
    """The Carbon LFO Rate closest to hz: Carbon's table (slave 0x44A858) is 0.0001 + 18 (Rate / 127)^3"""
    return min(127, round(127 * (max(hz - 0.0001, 0) / 18) ** (1 / 3)))


def argon_mix_levels():
    """(Level of Argon's Osc1, of its Osc2) for each Mix. Argon crossfades o1 + m (o2 - o1), m = Mix / 128 and 1 at
    127 (setter ID 0x12), and Iron's Argon filters expect its levels, so these are the gains themselves."""
    def level(gain): return min(range(128), key=lambda n: (abs(LEVEL_GAIN[n] - gain * 10000), n))
    return [(level(1 - m), level(m)) for m in (1.0 if v == 127 else v / 128 for v in range(128))]


def argon_lfo_rates():
    """Iron's Rate for each of Argon's, Sync off, for LFO1 and LFO2. Argon's Hz (0x4400F4, 0x4401A4) is
    0.02 + 32 x^3, with x = Rate * 32 / 4095 on LFO1 and Rate / 64 on LFO2"""
    lfo1 = [carbon_lfo_rate(0.02 + 32 * (v * 32 / 4095) ** 3) for v in range(128)]
    lfo2 = [carbon_lfo_rate(0.02 + 32 * (v / 64) ** 3) if v < LFO2_KEYED
            else carbon_lfo_rate(LFO2_RATIOS[(v - LFO2_KEYED) // 4] * MIDDLE_C) for v in range(128)]
    return lfo1, lfo2


def argon_aeg_amount(v):
    """Argon's AEG Amount (+0x1C) -> Carbon's. Argon (slave 0x431E70, 0x441E6C) takes u = v << 9, full from 126,
    and its gain is ((u - 0x7FFF) / 0x7FFF)^2, 0 at 63; below that it inverts the envelope, which Carbon can't.
    Carbon's gain is (v / 127)^2."""
    if v >= 126 or v < 63:
        return 127
    return round(127 * max(v * 512 - AEG_ZERO, 0) / AEG_ZERO)


def argon_oscmod():
    """(XMod, XMod in Amp Mod) for each OscMod amount m: Argon's amount is m << 8, 0x7FFF from 124. Amp Mod is
    XCore 0 at km / (1 - m + 2km), k = 0.4883 (NOTES.md, "Argon OscMod vs Carbon XCore")"""
    def amount(v): return 1.0 if v >= 124 else v / 128
    def amp(m): return 0.4883 * m / (1 - m + 2 * 0.4883 * m)
    return [round(127 * amount(v)) for v in range(128)], [round(127 * amp(amount(v))) for v in range(128)]


def just_ratio(semis):
    octave, step = divmod(semis, 12)
    return JUST_RATIOS[step] * 2.0 ** octave


def tune_of(semis):
    """The Tune in the middle of a semitone's Tunes"""
    tunes = [t for t, s in enumerate(TUNE_SEMIS) if s == semis]
    return tunes[(len(tunes) - 1) // 2]


def import_pairs(data):
    """Each destination's allowed sources as two bytes, from the app's table, with Iron's destinations, which
    take every source (see mod_pairs)"""
    out = []
    for row in range(MOD_ROWS):
        words = struct.unpack_from(f"<{MOD_ROW_WORDS}I", data, MOD_PAIRS - TEXT_VMADDR + 4 * MOD_ROW_WORDS * row) \
            if row < N_MOD_DESTS else [1] * MOD_ROW_WORDS
        bits = sum(1 << source for source, w in enumerate(words) if w)
        out += [bits & 0xFF, bits >> 8]
    return out


def import_tables(data, iron_layout=True, argon=True, param_b=True):
    """struct import_tab of glue/app_import.c, field by field: [(name, values)]"""
    levels, argon_levels = mix_levels(), argon_mix_levels()
    xmod, xmod_amp = argon_oscmod()
    rate1, rate2 = argon_lfo_rates()
    shapes = [next(e for e in reversed(ARGON_LFO_SHAPES) if e[0] <= v) for v in range(128)]
    cents = [1200 * math.log2(just_ratio(s)) - 100 * s for s in TUNE_SEMIS]
    return [
        ("flags", [(FLAG_LAYOUT if iron_layout else 0) | (FLAG_ARGON if argon else 0) | (FLAG_PARAM_B if param_b else 0)]),
        ("level", [l1 for l1, _ in levels] + [l2 for _, l2 in levels]),
        ("argon_level", [l1 for l1, _ in argon_levels] + [l2 for _, l2 in argon_levels]),
        ("pairs", import_pairs(data)),
        ("xmod", xmod), ("xmod_amp", xmod_amp),
        ("rate", rate1 + rate2),
        ("shape", [e[1] for e in shapes]), ("transform", [e[2] for e in shapes]),
        ("aeg", [argon_aeg_amount(v) for v in range(128)]),
        ("dest", [d & 0xFF for d in ARGON_DESTS]),
        ("semis", [s + 24 for s in TUNE_SEMIS]),
        ("tune", [tune_of(s) for s in range(-24, 25)]),
        ("ratio_inverse", [tune_of(-s) for s in TUNE_SEMIS]),
        ("ratio_fine", [round(c / FINE_CENTS) + FINE_BIAS for c in cents]),
    ] + law_tables()


def carbon_to_iron(rec):
    """A stock Carbon record's Free Run and Cutoff Scaling in Iron's places, as the synth's am_convert"""
    if rec[0x27] & 0x10:
        return
    if not rec[0x65] & 0x40 and rec[0x02] == 1:
        rec[0x65] |= 0x40
        rec[0x02] = 0
    iron_layout_bytes(rec)


def iron_layout_bytes(rec):
    rec[0x27] = rec[0x27] & 7 | 0x10 | (8 if rec[0x63] else 0)
    rec[0x63] = 0


def add_mix_slots(slots, mix, dest):
    def empty(s): return s[0] == 0x7F or s[1] == 0x7F
    for m in mix:
        free = next((s for s in slots if empty(s)), None)
        if free is not None:
            free[:] = [m[0], dest, max(0, 126 - m[2])]


def pair_allowed(t, source, dest):
    return dest < MOD_ROWS and source < 12 and t["pairs"][2 * dest + (source >> 3)] >> (source & 7) & 1


# Legacy Cutoff Scaling (NOTES.md, "Legacy Cutoff Scaling in imported patches"). Iron's Cutoff is a straight line in
# semitones, Cobalt's and Argon's Legacy a curve whose key tracking adds up in the filter coefficient. y is the source's
# cutoff before its law, 16.16; pitches are semitones above MIDI note 0, 8 bits of fraction. All integer, as the glue.
LAW_RESO, LAW_SVF, LAW_LADDER, LAW_CLASSIC, LAW_STANDARD = range(5)
N_LAWS = 5
LAW_RATE = (48000.0, 96000.0, 88200.0, 44100.0, None)
KEY_RATE = (48000.0, 96000.0, 44100.0, 44100.0, None)   # Argon's key term is at 44.1 kHz on every engine
STANDARD_LAW_HZ = 22000.0                  # Standard: f = this * y * y, fitted to its renders, up to 20 kHz
LAW_TOP_HZ = 20000.0
NOTE0_HZ = 440.0 * 2.0 ** (-69 / 12)
CUTOFF_SEMIS = 135.504                     # Iron's Cutoff 0-1 in semitones (the firmwares' constant)
CUTOFF_TOP = round(CUTOFF_SEMIS * 256)
BIPOLAR_NOTE_Q8 = round(67.181 * 256)      # the note Bipolar leaves alone
KEYS, KEY_STEP, LOW_KEY = 7, 6, 36         # 37 keys, sampled every 6; the lowest key's note at Octave 0
N_SLOTS, DEPTH_ZERO, DEST_CUTOFF = 8, 63, 19
LFO_DEPTHS = {0: 0x1B, 1: 0x24, 2: 0x0B}   # source -> the LFO's Depth byte
OCTAVE_ZERO = 3                            # Octave byte >> 4
Q24, Q16, Q8 = 1 << 24, 1 << 16, 1 << 8


def note_hz(n): return 440.0 * 2.0 ** ((n - 69) / 12)


def law_tables():
    """The fields of struct import_tab for Legacy: every law's coefficient over y, coefficient at each semitone,
    each note's coefficient term (g_key) or y term (y_key), and Cutoff -> y"""
    def u32(values): return [b for v in values for b in struct.pack("<I", v)]
    standard_g = [min(STANDARD_LAW_HZ * (i / 128) ** 2, LAW_TOP_HZ) for i in range(129)]
    g_of_y = [cutoff_laws.RESO_G, cutoff_laws.SVF_G, cutoff_laws.LADDER_G, cutoff_laws.CLASSIC_G,
              [round(v * Q8) for v in standard_g]]
    semi_g, g_key, y_key, knob = [], [], [], []
    for law in range(N_LAWS):
        rate = LAW_RATE[law]
        def coefficient(hz): return round(hz * Q8) if rate is None else round(math.tan(math.pi * hz / rate) * Q24)
        semi_g.append([coefficient(min(NOTE0_HZ * 2.0 ** (s / 12), 0.49 * (rate or 60000.0))) for s in range(137)])
        g_key.append([0 if rate is None else round(math.tan(math.pi * min(note_hz(n), 0.49 * KEY_RATE[law])
                                                            / KEY_RATE[law]) * Q24) for n in range(128)])
        y_key.append([v * 2 * 63 // 64 for v in cutoff_laws.STANDARD_KEY] if rate is None else [0] * 128)
        if law == LAW_STANDARD:
            knob.append([v * 2 for v in cutoff_laws.STANDARD_KNOB])
        elif law in (LAW_LADDER, LAW_CLASSIC):
            knob.append([Q16 if c >= 127 else (c << 8) ** 2 * Q16 // 32767 ** 2 for c in range(128)])
        else:
            knob.append([c * Q16 // 127 for c in range(128)])
    flat = lambda rows: u32(v for row in rows for v in row)
    return [("law_g", flat(g_of_y)), ("law_semi", flat(semi_g)), ("law_g_key", flat(g_key)),
            ("law_y_key", flat(y_key)), ("law_knob", flat(knob))]


_law_data = {}


def law_field(name, law, n, i):
    if not _law_data:
        for field, values in law_tables():
            _law_data[field] = struct.unpack(f"<{len(values) // 4}I", bytes(values))
    return _law_data[name][law * n + i]


def tdiv(a, b):
    """a / b as C divides, b > 0"""
    return a // b if a >= 0 else -(-a // b)


def div_round(a, b):
    """a / b to the nearest, halves away from zero, b > 0"""
    return tdiv(a + b // 2 if a >= 0 else a - b // 2, b)


def law_pitch(law, y, key, note):
    """The source's pitch in Q8 semitones at y, Note>Cutoff key (-63..63) and note. Past either end of Iron's range
    it stops there, which is as far as the Cutoff can go."""
    y = max(0, min(y + tdiv(key * law_field("law_y_key", law, 128, note), 63), Q16))
    i = min(y >> 9, 127)
    a, b = law_field("law_g", law, 129, i), law_field("law_g", law, 129, i + 1)
    g = a + (b - a) * (y - (i << 9)) // 512 + tdiv(key * law_field("law_g_key", law, 128, note), 63)
    if g <= law_field("law_semi", law, 137, 0):
        return 0
    lo, hi = 0, 136
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if law_field("law_semi", law, 137, mid) <= g:
            lo = mid
        else:
            hi = mid
    a, b = law_field("law_semi", law, 137, lo), law_field("law_semi", law, 137, hi)
    return hi * Q8 if g >= b else lo * Q8 + (g - a) * Q8 // (b - a)


def law_mean(law, y, key, low):
    """law_pitch's mean over the keys"""
    return sum(law_pitch(law, y, key, min(low + KEY_STEP * j, 127)) for j in range(KEYS)) // KEYS


def lfo_amount(depth):
    """An LFO's reach at its Depth byte, Q16, signed: measured on the slave (0 and 127 are full, 64 nothing)"""
    if depth >= 127 or depth == 0:
        return Q16 if depth else -Q16
    d = depth - 64
    return tdiv(d * abs(d) * Q16, 4096)


def legacy_cutoff(rec, law):
    """rec: a converted record whose source had Legacy Cutoff Scaling, still holding the source's Cutoff, FEG Amount,
    FEG Sustain, Note>Cutoff, AftT>Cutoff and mod depths. Refits them to Iron's line; True if that wants Bipolar."""
    low = min(max(LOW_KEY + 12 * ((rec[0x1E] >> 4) - OCTAVE_ZERO), 0), 127)
    nk, feg, sustain = rec[0x58], rec[0x16], rec[0x0E] * Q16 // 127
    key = nk - 64 if nk > 63 else nk - 63
    amount = feg - 64 if feg > 63 else feg - 63
    y0 = law_field("law_knob", law, 128, rec[0x18])
    swing = tdiv(amount * Q16 * 4, 255)
    op = y0 + (swing * sustain >> 16)          # where the note rests

    # Note>Cutoff: the slope of the source's pitch over the keys, at rest, in Note>Cutoff's steps
    slope = 0
    if key:
        moment = sum((j - 3) * law_pitch(law, op, key, min(low + KEY_STEP * j, 127)) for j in range(KEYS))
        slope = max(-63, min(div_round(moment * 63, 28 * KEY_STEP * Q8), 63))

    # Cutoff and FEG Amount: the best line through the envelope's sustain (weight 2), peak (1) and start. A note
    # hardly stays at the start unless the sustain is near the peak, and then the start is all there is to go on,
    # so its weight is sustain squared
    start, rest = law_mean(law, y0, key, low), law_mean(law, op, key, low)
    beta, alpha = 0, start
    if amount:
        peak = law_mean(law, y0 + swing, key, low)
        w = sustain * sustain >> 16
        sum_w, sum_e, sum_ee = w + 3 * Q16, 2 * sustain + Q16, (2 * sustain * sustain >> 16) + Q16
        sum_t, sum_et = (w * start >> 16) + 2 * rest + peak, (2 * sustain * rest >> 16) + peak
        beta = div_round(((sum_w * sum_et >> 16) - (sum_e * sum_t >> 16)) << 16,
                         (sum_w * sum_ee >> 16) - (sum_e * sum_e >> 16))
        alpha = div_round((sum_t << 16) - beta * sum_e, sum_w)

    # back to bytes. Bipolar leaves its note alone, and Iron's line goes through the keys' mean there
    top = CUTOFF_TOP
    shift = tdiv(slope * ((low + KEY_STEP * (KEYS - 1) // 2) * Q8 - BIPOLAR_NOTE_Q8), 63)
    rec[0x18] = max(0, min(div_round((alpha - shift) * 127, top), 127))
    if key:
        rec[0x58] = 63 + slope if slope < 0 else 64 + slope
    if amount:
        d = max(-63, min(div_round(beta * 255, top * 4), 63))
        rec[0x16] = 64 + d if d >= 0 else 63 + d

    # AftT>Cutoff and the mod slots: as far from the note's rest as they reach on the source
    def reach(m):
        return div_round((law_mean(law, op + m, key, low) - rest) * Q16, top)
    at = rec[0x5A]
    if at < 63 or at > 64:
        rec[0x5A] = max(0, min(div_round((reach(tdiv((2 * at - 127) * Q16, 127)) + Q16) * 127, 2 * Q16), 127))
    for i in range(N_SLOTS):
        off = MOD_SLOTS + 3 * i
        if rec[off] == 0x7F or rec[off + 1] != DEST_CUTOFF or rec[off + 2] == DEPTH_ZERO:
            continue
        d = rec[off + 2] - DEPTH_ZERO
        source = lfo_amount(rec[LFO_DEPTHS[rec[off]]]) if rec[off] in LFO_DEPTHS else Q16
        if source == 0:
            continue
        new = div_round(reach(tdiv(d * source, 63)) * 63, abs(source))
        new = new if source > 0 else -new
        rec[off + 2] = max(0, min(DEPTH_ZERO + (new or (1 if d > 0 else -1)), 126))
    return slope != 0


def convert_cobalt(rec, t):
    iron_layout = t["flags"][0] & FLAG_LAYOUT
    for off in (0x31, 0x32):
        rec[off] = N_CARBON_CORES + min(rec[off], N_COBALT_ALGS - 1)
    rec[0x66], rec[0x67] = rec[0x09], rec[0x0A]
    mix = rec[0x08] & 0x7F
    rec[0x09], rec[0x0A] = t["level"][mix], t["level"][128 + mix]
    rec[0x08] = rec[0x65] = 0
    if iron_layout:                             # Cobalt's Free Run (+0x02, 0 / 1) -> +0x65 bit 6
        rec[0x65] = 0x40 if rec[0x02] else 0
        rec[0x02] = 0
    f = min(rec[0x33], 30)
    rec[0x33] = 34 + f if f < 4 else f - 4 if f < 6 else f + 2
    legacy = rec[0x63] == 0
    rec[0x63] = 1 if rec[0x63] >= 2 else 0
    def mode(v): return 0 if v < 42 else 1 if v < 84 else 2
    rec[0x28] = mode(rec[0x2A]) | mode(rec[0x2B]) << 2 | mode(rec[0x28]) << 4
    rec[0x2A] = rec[0x2B] = rec[0x64] = TRANSFORM_ZERO
    for off in (0x1D, 0x26, 0x61):
        rec[off] = LFO_SHAPES[min(rec[off] // 18, 6)]
    slots = [list(rec[MOD_SLOTS + 3 * i:MOD_SLOTS + 3 * i + 3]) for i in range(8)]
    def empty(s): return s[0] == 0x7F or s[1] == 0x7F
    mix = []
    for s in slots:
        if empty(s):
            continue
        if s[1] == 2:                           # Osc Mix -> Osc2 Level (+ Osc1 Level below)
            s[1] = 4
            mix.append(s)
        elif s[1] in (3, 4) and t["flags"][0] & FLAG_PARAM_B:   # Osc1/2 B -> Iron's 61, 62
            s[1] += 58
        elif s[1] in (3, 4) or s[1] > 54:
            s[:] = EMPTY_SLOT
        elif s[1] > 15:
            s[1] += 3
        if not empty(s) and not pair_allowed(t, s[0], s[1]):
            s[:] = EMPTY_SLOT
    add_mix_slots(slots, mix, 3)
    rec[MOD_SLOTS:MOD_SLOTS + 24] = bytes(b for s in slots for b in s)
    if legacy and legacy_cutoff(rec, LAW_RESO if f < 4 else LAW_SVF):
        rec[0x63] = 1
    if iron_layout:
        iron_layout_bytes(rec)


def convert_argon(rec, t):
    a = bytes(b & 0x7F for b in rec)
    rec[:] = a
    ratios = a[0x62] != 0
    def bank_type(bank):
        if bank == 127:
            return TYPE_CLOCKED
        return TYPE_PWM + bank - 123 if bank >= 123 else FIRST_BANK_TYPE + min(bank, 35)
    slots = [list(a[MOD_SLOTS + 3 * i:MOD_SLOTS + 3 * i + 3]) for i in range(8)]
    def empty(s): return s[0] == 0x7F or s[1] == 0x7F

    mode = a[0x0B] >> 4
    routed = any(not empty(s) and s[1] == ARGON_OSC_MOD for s in slots)
    xcore = 0 if mode == 0 and a[0x09] == 0 and not routed else XCORES[mode]
    rec[0x08] = (t["xmod_amp"] if mode == 2 else t["xmod"])[a[0x09]]

    type1, type2 = bank_type(a[0x32]), bank_type(min(a[0x31], 35))
    rec[0x31], rec[0x32] = type1 & 0x7F, type2 & 0x7F
    rec[0x65] = xcore | (type1 >> 7) << 4 | (type2 >> 7) << 5 | (0x40 if a[0x63] else 0)
    rec[0x06], rec[0x07] = a[0x07], a[0x06]
    def param_b(w): return (min(w, 32) * 128 + 32) // 33
    rec[0x66], rec[0x67] = param_b(a[0x5F]), param_b(a[0x5E])
    rec[0x09], rec[0x0A] = t["argon_level"][128 + a[0x08]], t["argon_level"][a[0x08]]
    rec[0x63] = a[0x0A]

    def clamp(v): return max(0, min(127, v))
    if ratios:
        semis = t["semis"][a[0x03]] + t["semis"][a[0x14]] - 48
        rec[0x03] = t["tune"][max(-24, min(24, semis)) + 24]
        rec[0x04] = clamp(a[0x04] + a[0x15] - FINE_ZERO + t["ratio_fine"][a[0x14]] - FINE_BIAS)
        rec[0x14] = t["ratio_inverse"][a[0x14]]
        rec[0x15] = clamp(2 * FINE_ZERO - a[0x15])
    else:
        rec[0x03], rec[0x04], rec[0x14], rec[0x15] = a[0x14], a[0x15], a[0x03], a[0x04]

    rec[0x33] = 38 + min(a[0x33], 7)
    rec[0x1C] = t["aeg"][a[0x1C]]

    sync1, sync2 = a[0x27] >= LFO_SYNC_ON, a[0x28] >= LFO_SYNC_ON and a[0x23] < LFO2_KEYED
    rec[0x1A] = a[0x1A] if sync1 else t["rate"][a[0x1A]]
    rec[0x23] = a[0x23] * 2 if sync2 else t["rate"][128 + a[0x23]]
    rec[0x1D], rec[0x26] = t["shape"][a[0x1D]], t["shape"][a[0x26]]
    rec[0x2A], rec[0x2B] = t["transform"][a[0x1D]], t["transform"][a[0x26]]
    def mode_of(v): return 0 if v < 42 else 1 if v < 84 else 2
    rec[0x28] = mode_of(a[0x2A]) | mode_of(a[0x2B]) << 2
    bipolar = a[0x65] >= 2
    rec[0x27] = int(sync1) | int(sync2) << 1 | 0x10 | (0x20 if ratios else 0)
    rec[0x0B], rec[0x60], rec[0x61], rec[0x64] = 127, 30, 0, TRANSFORM_ZERO
    rec[0x5E], rec[0x5F], rec[0x62] = a[0x60], a[0x61], a[0x64]

    mix = []
    for s in slots:
        if empty(s):
            s[:] = EMPTY_SLOT
            continue
        src, dst = s[0], s[1]
        to = t["dest"][dst] if dst < len(t["dest"]) else DEST_CLEAR
        if ratios and dst == ARGON_OSC2_PITCH:
            to = DEST_CLEAR
        if ratios and dst == ARGON_OSC1_PITCH:
            to = 5
        if src > ARGON_LAST_SOURCE or to == DEST_CLEAR:
            s[:] = EMPTY_SLOT
            continue
        s[0] = src if src < 2 else src + 1
        if to == DEST_MIX:                      # more Mix is more of Argon's Osc2, which is Iron's Osc1
            s[1] = 3
            mix.append(s)
        else:
            s[1] = to
        if not pair_allowed(t, s[0], s[1]):
            s[:] = EMPTY_SLOT
    add_mix_slots(slots, mix, 4)
    rec[MOD_SLOTS:MOD_SLOTS + 24] = bytes(b for s in slots for b in s)
    if a[0x65] == 0:
        filt = min(a[0x33], 7)
        bipolar = legacy_cutoff(rec, LAW_STANDARD if filt < 2 else LAW_CLASSIC if filt < 4 else LAW_LADDER)
    if bipolar:
        rec[0x27] |= 8


def convert_patch(dump, tables):
    """What the glue does to a 137-byte patch dump, in Python (for checking the glue against). tables:
    import_tables()"""
    t = dict(tables)
    d = bytearray(dump)
    if len(d) != 137 or d[:4] != b"\xF0\x00\x21\x07" or d[5] != 2 or d[136] != 0xF7:
        return d
    rec = d[8:136]
    if d[4] == CARBON_MODEL and t["flags"][0] & FLAG_LAYOUT:
        carbon_to_iron(rec)
    elif d[4] == COBALT_MODEL:
        d[4] = CARBON_MODEL
        convert_cobalt(rec, t)
    elif d[4] == ARGON_MODEL and t["flags"][0] & FLAG_ARGON:
        d[4] = CARBON_MODEL
        convert_argon(rec, t)
    d[8:136] = rec
    return d


def import_block(base, data, iron_layout=True, argon=True, param_b=True):
    """(bytes at base, stub address): the tables, the glue, then the stub. The stub is called in place of the load
    at IMPORT_SITE, with the caller's x29. The glue may use the caller-saved registers: none is live after the
    read's blr."""
    arm64_obj, glue = load_app_glue("app_import")
    tables = bytes(b for _, values in import_tables(data, iron_layout, argon, param_b) for b in values)
    tables += bytes(-len(tables) % 16)
    text, addr = arm64_obj.link_object(glue, base + len(tables), {"import_tab": base})
    text += bytes(-len(text) % 4)
    a = Asm(base + len(tables) + len(text))
    stub = a.pc
    a(sub_imm(0, 29, -IMPORT_BUF), stp_pre(29, 30, -0x10), add_imm(29, SP, 0))
    a.b(addr["patch_import"], link=True)
    a(ldp_post(29, 30, 0x10), ldurb(8, 29, IMPORT_BUF), RET)
    return tables + text + a.code(), stub


def import_patches(addr):
    return [
        Patch("import-hook", IMPORT_SITE, struct.pack("<I", ldurb(8, 29, IMPORT_BUF)),
              struct.pack("<I", branch(IMPORT_SITE, addr["import-stub"], link=True)),
              "Preset Manager import: Carbon, Cobalt8 and Argon8 patch files converted to Iron's format"),
    ]


# Multi (feature multi). Iron replaces the sequencer with a 2-part multi and exchanges its settings
# with editors as NRPN 37:0-37:9 and 37:12 (iron.py). The Carbon editor's Sequencer panel (a
# SequencerSubTab at editor + 0x2F8, created by the make_unique 0x100726454 that all editors share)
# gets a Multi page on top of it: tools/glue/app_multi.c, linked into a new code segment that the tool
# inserts between __DATA and __LINKEDIT (there is no room left in __TEXT; the Mach-O header has room
# for this one segment only, so the Argon features' glue shares it). Its globals go in the
# zero-filled end of __DATA, after __common.
#   - The subtab is allocated 0x10 bytes larger and keeps the page at +0x178; its vtable's destructors
#     and resized (slots 0, 1, 40) are hooked to delete and place the page.
#   - The Carbon editor's addChildComponent(subtab) makes the page.
#   - The editor MIDI router's call for CC 99/98/6/38 also hands them to the page (multi_midi).
#   - The header's "Sequencer" button and the small-screen "Seq" tab say "Multi". The header's Linked
#     Seq menu is left out (Iron ignores a patch's Linked Sequence).
#   - In the Preset Manager, the "Seq" list (the multis, named and loaded as sequences) says "Multi". Its
#     Seq Bank button is hidden and its right-click menu (Export / Import) does nothing: Iron sends
#     and receives the sequencer's data there, not the multis, and a received sequence would replace
#     the multi in its slot.
GLUE_SEG = "__IRON"                        # the glue segment: the multi's, the Argon features' and the import's glue
GLUE_SEG_SIZE = 0xC000
MULTI_DATA = 0x102BFF000                   # __DATA after __common (0x102BFE4A8), up to 0x102C00000
MULTI_GLOBALS = {"multi_vtables": MULTI_DATA, "multi_cache": MULTI_DATA + 0x200}
MULTI_EXTERNS = {
    "op_new": OPERATOR_NEW, "op_delete": 0x1019D5CF8, "component_ctor": 0x10164F790,
    "add_and_make_visible": 0x10165495C, "add_child": 0x101654798, "set_bounds": 0x10163B65C,
    "local_bounds": 0x1016451A0, "find_colour": 0x101647248, "fill_all": 0x10127DC74,
    "string_ctor": 0x101144B14, "string_dtor": 0x101141468, "label_set_text": 0x10166EA50,
    "menu_ctor": 0x10067C46C, "menu_add_item": 0x10067D544, "menu_set": 0x10067D290,
    "slider_set_range": 0x1016DF9F8,
    "slider_value": 0x1016DFF20, "slider_add_listener": 0x1016EAFC8, "slider_drag_started": 0x1000A2B60,
    "slider_drag_ended": 0x1000A2B74, "send_nrpn": 0x1009FFAC4, "midi_data": 0x10001C0E4,
    "subtab_dtor_stock": 0x1002C71D4, "subtab_delete_stock": 0x1002C728C, "subtab_resized_stock": 0x1002C738C,
}
SUBTAB_NEW = 0x100726478                   # bl operator new (x0 = 0x178)
SUBTAB_VTABLE = 0x102A9D7F8                # __DATA_CONST
SUBTAB_SLOTS = {0: "multi_subtab_dtor", 1: "multi_subtab_delete", 40: "multi_subtab_resized"}
EDITOR_ADD_SUBTAB = 0x1009F7718            # bl addChildComponent (x0 = editor, x1 = subtab, w2 = -1)
LINKED_SEQ_ADD = 0x1009F7BD8               # bl addAndMakeVisible (x1 = the Linked Seq menu)
MULTI_LABELS = {                           # adrp/add of a label's string: (register, stock string)
    0x1009F8BB4: (0, "Sequencer"),         # header button
    0x1009F65AC: (1, "Seq"),               # small-screen tab 14
    0x1009D46E0: (0, "Seq"),               # Preset Manager list
}
SEQ_BANK_SHOW = 0x1009D6E44                # mov w9, #1 -> setVisible(Seq Bank) on picking the Seq list
PRESET_POPUP = 0x1009D8174                 # stp x28, x27, [sp, #-0x20]!   (this, event, kind, bank)
PRESET_KIND = 0x498                        # the Preset Manager's list: 0 Patch, 1 Seq, 2 FX


def load_app_glue(name):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import arm64_obj
    import json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "glue", name + ".json")) as f:
        return arm64_obj, json.load(f)


def load_commands(data):
    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    cmds, at = [], 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, at)
        cmds.append((at, cmd, size))
        at += size
    return cmds, sizeofcmds


def add_segment(data, name, size):
    """Insert an r-x segment of size zero bytes before __LINKEDIT, in the file and in memory, and shift
    __LINKEDIT and everything that points into it. Returns the segment's VM address."""
    cmds, sizeofcmds = load_commands(data)
    segs = {data[at + 8:at + 24].rstrip(b"\0").decode(): at for at, cmd, _ in cmds if cmd == 0x19}
    le = segs["__LINKEDIT"]
    le_vm, _, le_off, _ = struct.unpack_from("<4Q", data, le + 24)
    first_sect = min(off for at, cmd, _ in cmds if cmd == 0x19
                     for i in range(struct.unpack_from("<I", data, at + 64)[0])
                     for off in struct.unpack_from("<I", data, at + 72 + 80 * i + 48) if off)   # zero-fill: 0
    if 32 + sizeofcmds + 72 > first_sect:
        sys.exit("no room in the Mach-O header for another segment")

    def shift(at, fmt):
        v, = struct.unpack_from(fmt, data, at)
        if v >= le_off:
            struct.pack_into(fmt, data, at, v + size)
    for at, cmd, _ in cmds:
        if cmd in (0x22, 0x80000022):                        # LC_DYLD_INFO(_ONLY): five (offset, size) pairs
            for k in range(5):
                shift(at + 8 + 8 * k, "<I")
        elif cmd == 0x2:                                     # LC_SYMTAB: symoff, stroff
            shift(at + 8, "<I")
            shift(at + 16, "<I")
        elif cmd == 0xB:                                     # LC_DYSYMTAB: toc, modtab, extrefsym, indirectsym, extrel, locrel
            for k in (32, 40, 48, 56, 64, 72):
                shift(at + k, "<I")
        elif cmd in (0x1D, 0x1E, 0x26, 0x29, 0x2B, 0x2E, 0x80000033, 0x80000034):   # linkedit_data_command
            shift(at + 8, "<I")
        elif cmd == 0x19 and at != le:
            vm, vmsize, off, fsize = struct.unpack_from("<4Q", data, at + 24)
            if off + fsize > le_off or vm + vmsize > le_vm:
                sys.exit("a segment after __LINKEDIT")
    struct.pack_into("<QQ", data, le + 24, le_vm + size, struct.unpack_from("<Q", data, le + 32)[0])
    struct.pack_into("<Q", data, le + 40, le_off + size)
    seg = struct.pack("<II16sQQQQIIII", 0x19, 72, name.encode(), le_vm, size, le_off, size, 5, 5, 0, 0)
    hdr_end = 32 + sizeofcmds
    data[le:hdr_end + 72] = seg + data[le:hdr_end]
    struct.pack_into("<II", data, 16, len(cmds) + 1, sizeofcmds + 72)
    data[le_off:le_off] = bytes(size)
    return le_vm, le_off


def multi_block(base):
    """(bytes at base, {name: address}): the glue, the "Multi" string and the Preset Manager popup stub"""
    arm64_obj, glue = load_app_glue("app_multi")
    externs = dict(MULTI_EXTERNS, **MULTI_GLOBALS)
    text, addr = arm64_obj.link_object(glue, base, externs)
    text += bytes(-len(text) % 16)
    addr["multi-label"] = base + len(text)
    text += b"Multi\0"
    text += bytes(-len(text) % 16)
    a = Asm(base + len(text))
    addr["preset-popup"] = a.pc                              # no Export / Import on the multis
    a(ldr_w(9, 0, PRESET_KIND), cmp_imm_w(9, 1)); a.b("popup-stock", NE)
    a(RET)
    a.label("popup-stock")
    a(stp_pre(28, 27, -0x20)); a.b(PRESET_POPUP + 4)
    text += a.code()
    return text, addr


def mod_pairs(data):
    """The table of allowed sources with Iron's destinations, which take every source"""
    size = 4 * MOD_ROW_WORDS * N_MOD_DESTS
    off = MOD_PAIRS - TEXT_VMADDR
    return bytes(data[off:off + size]) + struct.pack(f"<{MOD_ROW_WORDS}I", *[1] * MOD_ROW_WORDS) * MOD_EXTRA_ROWS


def glue_segment(data, base, feats, list_size, iron_name):
    """(bytes at base, {name: address}, list data address): the Argon glue, the multi glue, the router
    stub when there is no Param B to hold it, the mod table and room for list_size bytes of name
    list data"""
    blob, addr = b"", {}
    if feats & set(ARGON_FEATURES):
        block, addr = argon_block(base, feats, iron_name)
        blob += block + bytes(-len(block) % 16)
    if "multi" in feats:
        block, maddr = multi_block(base + len(blob))
        addr.update(maddr)
        blob += block + bytes(-len(block) % 16)
    calls = router_handlers(feats, addr)
    if "param-b" not in feats and calls:
        a = Asm(base + len(blob))
        router_stub(a, addr, False, calls)
        blob += a.code() + bytes(-len(a.code()) % 16)
    if feats & MOD_DEST_FEATURES.keys():
        addr["mod-pairs"] = base + len(blob)
        blob += mod_pairs(data)
    if "cobalt-import" in feats:
        block, addr["import-stub"] = import_block(base + len(blob), data, "dump-layout" in feats, "argon-import" in feats,
                                                  "param-b-mod" in feats)
        blob += block + bytes(-len(block) % 16)
    lists_at = base + len(blob) if list_size else None
    if len(blob) + list_size > GLUE_SEG_SIZE:
        sys.exit("the glue doesn't fit in its segment")
    return blob, addr, lists_at


def router_handlers(feats, addr):
    """What the editor MIDI router's stub calls with each CC 99/98/6/38, besides the sections"""
    return ([addr["multi_midi"]] if "multi" in feats else []) + \
        ([addr["argon_midi"]] if feats & {"argon-cores", "argon-filters"} else [])


def multi_patches(addr):
    def word(w):
        return struct.pack("<I", w)

    def bl(pc, target):
        return word(branch(pc, target, link=True))

    patches = [
        Patch("multi-subtab", SUBTAB_NEW, bl(SUBTAB_NEW, OPERATOR_NEW), bl(SUBTAB_NEW, addr["multi_subtab_new"]),
              "SequencerSubTab: 0x10 more bytes (the Multi page at +0x178)"),
        Patch("multi-attach", EDITOR_ADD_SUBTAB, bl(EDITOR_ADD_SUBTAB, MULTI_EXTERNS["add_child"]),
              bl(EDITOR_ADD_SUBTAB, addr["multi_attach"]), "Carbon editor: the Multi page over the Sequencer panel"),
        Patch("multi-linked-seq", LINKED_SEQ_ADD, bl(LINKED_SEQ_ADD, MULTI_EXTERNS["add_and_make_visible"]),
              bl(LINKED_SEQ_ADD, MULTI_EXTERNS["add_child"]), "Carbon editor: no Linked Seq menu"),
        Patch("multi-seq-bank", SEQ_BANK_SHOW, word(movz_w(9, 1)), word(movz_w(9, 0)),
              "Preset Manager: no Seq Bank button"),
        Patch("multi-popup", PRESET_POPUP, word(stp_pre(28, 27, -0x20)), word(branch(PRESET_POPUP, addr["preset-popup"])),
              "Preset Manager: no Export / Import on the multis"),
    ]
    stock_vt = {0: MULTI_EXTERNS["subtab_dtor_stock"], 1: MULTI_EXTERNS["subtab_delete_stock"],
                40: MULTI_EXTERNS["subtab_resized_stock"]}
    for slot, fn in SUBTAB_SLOTS.items():
        patches.append(Patch("multi-subtab-vt", SUBTAB_VTABLE + 8 * slot, struct.pack("<Q", stock_vt[slot]),
                             struct.pack("<Q", addr[fn]), "SequencerSubTab vtable: destructors and resized"))
    for site, (reg, old) in MULTI_LABELS.items():
        stock = load_string(site, reg, STRINGS[old])
        patches.append(Patch("multi-labels", site, stock, load_string(site, reg, addr["multi-label"]),
                             '"Sequencer" / "Seq" labels -> "Multi"'))
    return patches


def router_patch(addr):
    """The router's call for CC 99/98/6/38 -> the router stub in the glue segment (no Param B)"""
    return Patch("glue-router", ROUTER_NRPN, struct.pack("<I", branch(ROUTER_NRPN, FN["section_midi"], link=True)),
                 struct.pack("<I", branch(ROUTER_NRPN, addr["router-nrpn"], link=True)),
                 "editor MIDI router: CC 99/98/6/38 also to the Multi page and the Argon glue")


def find_app(path):
    if path:
        return path
    for cand in sorted(glob.glob("/Applications/MODALapp*.app")):
        try:
            with open(os.path.join(cand, "Contents/Info.plist"), "rb") as f:
                if plistlib.load(f).get("CFBundleIdentifier") == STOCK_ID:
                    return cand
        except OSError:
            pass
    sys.exit("no stock MODALapp found in /Applications; pass --app")


def read_info(app):
    with open(os.path.join(app, "Contents/Info.plist"), "rb") as f:
        info = plistlib.load(f)
    if info.get("CFBundleIdentifier") != STOCK_ID:
        sys.exit(f"{app}: bundle identifier is {info.get('CFBundleIdentifier')!r}, expected {STOCK_ID!r} "
                 "(point --app at the stock app, not a patched copy)")
    ver = (info.get("CFBundleShortVersionString"), info.get("CFBundleVersion"))
    if ver != STOCK_VERSION:
        sys.exit(f"{app}: version {ver[0]} ({ver[1]}); this tool knows {STOCK_VERSION[0]} ({STOCK_VERSION[1]})")
    return info


def thin_arm64(app, out_path):
    exe = os.path.join(app, "Contents/MacOS", read_info(app)["CFBundleExecutable"])
    subprocess.run(["lipo", exe, "-thin", "arm64", "-output", out_path], check=True)
    with open(out_path, "rb") as f:
        data = bytearray(f.read())
    digest = hashlib.sha256(data).hexdigest()
    if digest != STOCK_ARM64_SHA256:
        sys.exit(f"{exe}: arm64 slice SHA-256 {digest} isn't the known 3.0 (51) build")
    return data


def patch_state(data, p):
    off = p.addr - TEXT_VMADDR
    cur = bytes(data[off:off + len(p.old)])
    return "stock" if cur == p.old else "patched" if cur == p.new else "unknown"


def cmd_check(args):
    app = find_app(args.app)
    info = read_info(app)
    with tempfile.TemporaryDirectory() as tmp:
        data = thin_arm64(app, os.path.join(tmp, "MODALapp"))
    print(f"{app}: MODALapp {info['CFBundleShortVersionString']} ({info['CFBundleVersion']}), stock arm64 build")
    groups = {}
    patches, _ = plan(bytearray(data), {f[0] for f in FEATURES} - {"iron-name"}, "NAME", quiet=True)   # with the name's sites
    patches += [router_patch({"router-nrpn": 0})]                  # used when param-b is off
    for p in patches:
        groups.setdefault(p.name, []).append(p)
    for name, ps in groups.items():
        states = sorted({patch_state(data, p) for p in ps})
        where = f"0x{ps[0].addr:X}" + (f" +{len(ps) - 1}" if len(ps) > 1 else "")
        print(f"  {name:19} {where:16} {'/'.join(states):8} {ps[0].what}")


def plan(data, feats, device_name=None, quiet=False):
    """(patches, glue segment address or None) for the features: the glue segment, when one is needed, is
    added to data (before __LINKEDIT: nothing below it moves, so the patches' file offsets, VMA -
    0x100000000, still hold) and filled; the patches are left for the caller to apply"""
    named = "iron-name" in feats                # the name goes to the glue, for a synth found to run Iron
    patches = PATCHES + (name_patches(device_name) if device_name is not None and not named else [])
    cores, filters, param_b = "cobalt-cores" in feats, "cobalt-filters" in feats, "param-b" in feats
    editor = cores or filters or "oscmod" in feats
    argon = feats & set(ARGON_FEATURES)
    seg_vm, addr, lists_at = None, {}, None
    if "multi" in feats or argon or "cobalt-import" in feats:
        list_size = 0
        if argon and editor:                    # the name lists' data goes in the segment
            names = filter_list_inits(data)[1] if filters else None
            list_size = len(list_data(TEXT_PAD[0], name_lists(cores, names, param_b, feats))[0])
        seg_vm, seg_off = add_segment(data, GLUE_SEG, GLUE_SEG_SIZE)
        blob, addr, lists_at = glue_segment(data, seg_vm, feats, list_size, device_name or IRON_NAME if named else "")
        data[seg_off:seg_off + len(blob)] = blob
        if not quiet:
            print(f"  glue-segment: {GLUE_SEG} at 0x{seg_vm:X} ({len(blob) + list_size} bytes of glue, stubs and names)")
        if "multi" in feats:
            patches += multi_patches(addr)
        if argon:
            patches += argon_patches(addr, feats)
        if not param_b and router_handlers(feats, addr):
            patches.append(router_patch(addr))
    if editor:
        calls = router_handlers(feats, addr) if param_b else ()
        ps, tail = editor_patches(data, cores, filters, param_b, calls, feats, addr, lists_at)
        patches += ps
        if tail:
            off = seg_off + lists_at - seg_vm
            data[off:off + len(tail)] = tail
    if "cobalt-import" in feats:
        patches += import_patches(addr)
    return patches, seg_vm


# The build's features, all on unless turned off with --no-<name>: (name, help, features it needs).
# A feature comes after the ones it needs.
FEATURES = [
    ("cobalt-cores", "Carbon editor: Cores 56-95 are the Cobalt oscillators", ()),
    ("cobalt-filters", "Carbon editor: filter Types 34-37 are the Cobalt filters", ()),
    ("param-b", "Carbon editor: a Param B knob per oscillator (Iron with Param B over NRPN)", ("cobalt-cores",)),
    ("param-b-mod", "Carbon editor: Osc1 and Osc2 Param B in the mod slots' Dest menus, and Cobalt8 files keep their "
                    "slots on Param B (Iron with mod destinations 61, 62)", ("param-b",)),
    ("multi", "Carbon editor: the Sequencer panel becomes Iron's Multi panel (Iron with the multi "
              "over NRPN)", ()),
    ("cobalt-import", "Carbon Preset Manager: import Cobalt8 patch files, converted to Iron's format, and "
                      "put Carbon files in Iron's layout", ("cobalt-cores",)),
    ("dump-layout", "Carbon editor: patch dumps in Iron's 2026-11-04 layout (Distortion at +0x02, Free Run "
                    "and the type bits in XCore's byte)", ()),
    ("argon-cores", "Carbon editor: types 96-135 are Argon's banks, PWM and noises, with WavMod as Param B",
     ("cobalt-cores", "param-b", "dump-layout")),
    ("oscmod", "Carbon editor: XCore 6-11 are Argon's OscMod modes", ()),
    ("argon-filters", "Carbon editor: filter Types 38-45 are Argon's filters, drawn by the Argon filter "
                      "graph, a Distortion knob and the Distortion mod destination", ("cobalt-filters", "dump-layout")),
    ("spread", "Carbon editor: a Spread knob and the Osc Spread mod destination", ("argon-cores",)),
    ("tune-mode", "Carbon editor: an Osc2 Tune Mode menu", ("argon-cores",)),
    ("argon-import", "Carbon Preset Manager: import Argon8 patch files, converted to Iron's format",
     ("cobalt-import", "oscmod", "argon-filters", "spread", "tune-mode")),
    ("iron-name", "show a synth running Iron as IRON8, IRON8M or IRON8X, found from its patch dumps; any other Carbon-based "
                  "firmware stays CARBON8", ("dump-layout",)),
    ("iron-colour", "Carbon editor: rust colours in place of the greys while a synth running Iron is on show", ("iron-name",)),
]


def features(args):
    """The features to build: all but those turned off, and those that need one that is off"""
    on = set()
    for name, _, needs in FEATURES:
        if getattr(args, "no_" + name.replace("-", "_")):
            continue
        off = [n for n in needs if n not in on]
        if off:
            print(f"note: no {name}: it needs {', '.join(off)}", file=sys.stderr)
            continue
        on.add(name)
    return on


def cmd_build(args):
    app = find_app(args.app)
    info = read_info(app)
    name = args.name
    if not name or "/" in name or ":" in name:
        sys.exit("--name: give a non-empty name without '/' or ':'")
    feats = features(args)
    if "multi" in feats and "iron-name" not in feats and args.device_name is None and args.set is None:
        print("note: the Multi panel is for Iron; give its name with --set or --device-name", file=sys.stderr)
    device_name = set_name(args.set) if args.set else args.device_name
    out = args.out or os.path.join(DEFAULT_OUT, name + ".app")
    if os.path.abspath(out) == os.path.abspath(app):
        sys.exit("--out is the stock app")
    if os.path.exists(out):
        if not args.force:
            sys.exit(f"{out} exists; pass --force to replace it")
        with open(os.path.join(out, "Contents/Info.plist"), "rb") as f:
            if plistlib.load(f).get("CFBundleIdentifier") != NEW_ID:
                sys.exit(f"{out} isn't a copy made by this tool; not replacing it")
        shutil.rmtree(out)

    with tempfile.TemporaryDirectory() as tmp:
        exe_tmp = os.path.join(tmp, "MODALapp")
        data = thin_arm64(app, exe_tmp)
        patches, _ = plan(data, feats, check_name(device_name) if device_name is not None else None)
        shown = set()
        for p in patches:
            if patch_state(data, p) != "stock":
                sys.exit(f"0x{p.addr:X}: unexpected bytes for {p.name}")
            off = p.addr - TEXT_VMADDR
            data[off:off + len(p.new)] = p.new
            if p.name not in shown:
                shown.add(p.name)
                print(f"  {p.name}: {p.what}")
        with open(exe_tmp, "wb") as f:
            f.write(data)

        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        # ditto keeps the bundle's resource forks and permissions; the App Store receipt and the old
        # signature don't apply to the copy
        subprocess.run(["ditto", app, out], check=True)
        for gone in ("Contents/_MASReceipt", "Contents/_CodeSignature"):
            shutil.rmtree(os.path.join(out, gone), ignore_errors=True)
        exe = os.path.join(out, "Contents/MacOS", info["CFBundleExecutable"])
        shutil.copyfile(exe_tmp, exe)
        os.chmod(exe, 0o755)

        info = dict(info)
        info["CFBundleIdentifier"] = NEW_ID
        info["CFBundleName"] = info["CFBundleDisplayName"] = name
        with open(os.path.join(out, "Contents/Info.plist"), "wb") as f:
            plistlib.dump(info, f)

        ent = os.path.join(tmp, "entitlements.plist")
        with open(ent, "wb") as f:
            plistlib.dump(ENTITLEMENTS, f)
        subprocess.run(["xattr", "-cr", out], check=True)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", "--entitlements", ent, out], check=True)
        subprocess.run(["codesign", "--verify", "--strict", out], check=True)
    print(f"wrote {out} ({NEW_ID}, arm64, signed ad hoc)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write a patched copy of the app")
    b.add_argument("--app", help="stock MODALapp bundle (default: the one in /Applications)")
    b.add_argument("--out", help=f"output bundle (default: {DEFAULT_OUT}/<name>.app)")
    b.add_argument("--name", default=DEFAULT_NAME, help=f"app name (default: {DEFAULT_NAME!r})")
    b.add_argument("--force", action="store_true", help="replace an earlier copy made by this tool")
    n = b.add_mutually_exclusive_group()
    n.add_argument("--device-name", help=f"name the app shows for a synth running Iron, before the unit's M or X (default: {IRON_NAME}); "
                                         "with --no-iron-name, for every Carbon-based synth")
    n.add_argument("--set", help="take that name from a Carbon-based set's boot screen (boot_screen.py)")
    for feat, what, needs in FEATURES:
        b.add_argument("--no-" + feat, action="store_true",
                       help=f"leave out {feat}: {what}" + (f" (needs {', '.join(needs)})" if needs else ""))
    c = sub.add_parser("check", help="verify the stock app and show the patch sites")
    c.add_argument("--app", help="stock MODALapp bundle (default: the one in /Applications)")
    args = ap.parse_args()
    {"build": cmd_build, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
