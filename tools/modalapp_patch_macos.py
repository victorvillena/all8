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
crossflashed Carbon 1.1, Stellite, ...), completes the whole handshake but matches no record, so
the app never lists it. Checked on hardware (2026-10-30): an Argon8M running Stellite answers
variant 2; the stock app doesn't list it, the patched copy does, with the same MIDI traffic.

Patches (arm64; the copy is thinned to arm64, as the Intel build isn't supported):
  carbon-variants  the CARBON8 record's variant string becomes the existing "_MX" string, so the app
                   accepts Carbon firmware on 8M and 8X hardware.
  device-name      (with --device-name or --set) the CARBON8 record's display name, which the app shows
                   for the connected synth and in its menus, points at a new string in the zero padding
                   at the end of __TEXT. The port name the app looks for, the short name and the
                   lower-case name used in manual URLs stay CARBON8 / CA8 / carbon8. Checked on hardware
                   (2026-10-30).
  cobalt-*         (feature cobalt-cores) the Carbon editor knows Cores 56-95 as Cobalt's 40 oscillators:
                   their names in the Core lists, their Param A names on the Contour knobs, and their
                   waveforms, drawn by the app's own Cobalt renderer. For Stellite; with a firmware whose
                   Cores stop at 55, the editor would offer Cores the synth doesn't have.
  filter-*         (feature cobalt-filters) the same for filter Types 34-37, Cobalt's four filters: their
                   names in the Type lists and their response in the filter graph.
  paramb-*         (feature param-b, needs cobalt-cores) a Param B knob per oscillator, titled with the
                   Core's Param B name, sent and received as NRPN 36:13 / 36:14 (Stellite's), and drawn in
                   the waveform. The Core menus and waveforms move inwards to make room. Checked on
                   hardware (2026-10-30).
  multi-*          (feature multi) the Sequencer panel becomes Stellite's Multi panel: a menu for each multi
                   setting, sent and received as NRPN 37:0-37:9. The glue (glue/app_multi.c) goes in a new
                   segment before __LINKEDIT. "Sequencer" / "Seq" labels say Multi, the Linked Seq menu is
                   gone, and the Preset Manager's multi list has no Seq Bank button or Export / Import.
  import-*         (feature cobalt-import, needs cobalt-cores) the Preset Manager imports Cobalt8 patch
                   files, converted by the glue (glue/app_import.c): the model byte becomes Carbon's, the
                   Algs become Cores 56-95, Param B moves to Stellite's +0x66/+0x67, Mix becomes the two
                   oscillator Levels (a centred Mix gives both full Level), and the filter Type, Cutoff
                   Scaling, LFO Shapes and Modes (Transform 0) and mod destinations are renumbered. Carbon
                   files import as before.

Every feature is built in unless it's turned off with --no-<feature>. Turning one off also turns off
the features that need it. The features are for Stellite; a firmware without Cores 56-95, filter Types
34-37, Param B or the multi over NRPN gets editor controls the synth doesn't have.

The copy gets its own bundle identifier and name, so it doesn't share preferences, its sandbox
container or App Store updates with the stock app. It is signed ad hoc, without the App Store's
team entitlements.

Usage:
  modalapp_patch_macos.py build [--app SRC.app] [--out DEST.app] [--name NAME]
                                [--device-name TEXT | --set SET_DIR]
                                [--no-cobalt-cores] [--no-cobalt-filters] [--no-param-b]
                                [--no-multi] [--no-cobalt-import]
  modalapp_patch_macos.py check [--app SRC.app]
"""
import argparse
import glob
import hashlib
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile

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
    """The name a set's panel shows on its boot screen (boot_screen.py): name + suffix, e.g. "STELLITE8"."""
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
# Cobalt Cores (Stellite's Cores 56-95) and their Param A names before building the list.
#
# The waveform graph keeps the Core at +0x5380 and draws it into its sample buffer (+0x12C) with the
# Carbon renderer, 0x100DD02AC, which looks up a 56-entry table. The graph also has the Cobalt
# renderer (mode 1, 0x100DD021C: the same buffer, Cobalt algorithm numbers, Param A and B). A stub in
# front of the Carbon renderer hands Cores 56-95 to it as algorithms 0-39. The Carbon editor only sets
# the graph's first parameter (Contour), so without param-b Param B reads 0.
COBALT_CORES = [   # (name as Stellite's panel shows it, Param A name, Param B name), from the Cobalt8 2.1 panel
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
NAME_TABLE = 0x102A7B200                   # the first copy: 56 Core names, then 56 Contour names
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
# builds the list from the same 34 names plus Cobalt's four (Stellite's Types 34-37).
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

# Param B (feature param-b). Stellite keeps each oscillator's Param B at patch +0x66 / +0x67 (parameter IDs
# 0xB4 / 0xB7) and, from the build that adds it, sends and accepts it as NRPN 36:13 / 36:14 with the
# value in CC 38 (carbon_cobalt.py, panel step 7). The app talks to the Carbon editor's sections in
# firmware parameter IDs: a section sends an ID >= 0x80 by turning `B0 id value` into a CC 99/98/38/6
# sequence with a copy of the firmware's ID -> NRPN switch (one per compile unit, 0x46 cases from 0x80),
# and receives the raw CCs. A patch dump (`1D 02`) is fed to the sections through the patch offset -> ID
# table and the same switch.
#   - The Carbon patch table gets ID 0xB4 at +0x66 (+0x67 is already 0xB7), and two copies of the
#     switch (the patch dump's and the oscillator section's) get cases 0xB4 / 0xB7: jump-table entries
#     pointing at stubs that fill 36:13 / 36:14 and join the common tail.
#   - The oscillator section (constructor 0x1009C4E8C, allocated with 0x298 bytes at 0x1009FA114) is
#     allocated with 0x2B0: +0x298 / +0x2A0 hold the two Param B knobs (unique_ptr, the class of the
#     Contour knob "Amount 1"), +0x2A8 / +0x2A9 the last CC 99 / CC 98 values. The allocation stub
#     zeroes them; the end of the constructor makes the knobs as the stock code makes the Contour knob;
#     the destructor deletes them.
#   - Hooks: the slider listener (0x1009C7884) sends a Param B knob's value as NRPN; the MIDI handler
#     (0x1009C95F4) tracks CC 99/98 and sets the knob on CC 38 of 36:13 / 36:14. The Carbon editor's MIDI
#     router (0x100A01xxx; the other editors have their own) doesn't give the sections CC 99/98/6/38: it runs them through an NRPN
#     detector and hands the few NRPNs it knows to their section as `B0 id value`. Stellite sends CC 38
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
OSC_SIZE, OSC_KNOBS, OSC_NRPN = 0x2B0, 0x298, 0x2A8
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


def name_list_inits(data):
    """{"core": [...], "contour": [...]}: the address of each `bl StringArray(init_list)` building a list."""
    def ptrs(addr):
        return data[addr - TEXT_VMADDR:addr - TEXT_VMADDR + 8 * N_CARBON_CORES]
    ref = {"core": ptrs(NAME_TABLE), "contour": ptrs(NAME_TABLE + 8 * N_CARBON_CORES)}
    sites = {"core": [], "contour": []}
    pat = struct.pack("<II", 0x52803808, mov(2, 8))      # mov w8, #0x1c0 ; mov x2, x8
    at = data.find(pat)
    while at >= 0:
        pc = at + TEXT_VMADDR
        a, b = text_word(data, pc + 8), text_word(data, pc + 12)
        if a & 0x9F00001F == 0x90000001 and b & 0xFFC003FF == 0x91000021 \
                and text_word(data, pc + 16) == branch(pc + 16, MEMCPY, link=True):
            table = adrp_target(pc + 8, a) + (b >> 10 & 0xFFF)
            kind = next((k for k, v in ref.items() if ptrs(table) == v), None)
            call = next((q for q in range(pc + 20, pc + 0x50, 4)
                         if text_word(data, q) == branch(q, STRINGARRAY_INIT, link=True)), None)
            if kind and call:
                sites[kind].append(call)
        at = data.find(pat, at + 4)
    for kind, found in sites.items():
        if len(found) != NAME_COPIES:
            sys.exit(f"found {len(found)} {kind} name lists, expected {NAME_COPIES}")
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


def router_stub(a, addr, osc, multi_midi):
    """The editor MIDI router's call for CC 99/98/6/38: the section it went to, then the oscillator
    section (Param B) and multi_midi(editor, message) (multi)"""
    addr["router-nrpn"] = a.pc
    a(ldr_x(9, SP, ROUTER_EDITOR), stp_pre(29, 30, -0x20), add_imm(29, SP, 0), stp(19, 9, 0x10), mov(19, 1))
    a.b(FN["section_midi"], link=True)
    if osc:
        a(ldr_x(8, SP, 0x18), add_imm(0, 8, EDITOR_OSC)); a.b(FN["osc_section"], link=True)
        a(cmp_imm(0, 0)); a.b("router-osc-done", EQ)
        a(add_imm(0, 0, OSC_LISTENER_IFACE), mov(1, 19), movz_w(2, 3)); a.b(FN["section_midi"], link=True)
        a.label("router-osc-done")
    if multi_midi:
        a(ldr_x(0, SP, 0x18), mov(1, 19)); a.b(multi_midi, link=True)
    a(ldr_x(19, SP, 0x10), ldp_post(29, 30, 0x20), RET)


def param_b_stubs(a, addr, multi_midi=None):
    """The Param B stubs, assembled into a after the other editor stubs (addr has "paramb-table")."""
    n_cores = N_CARBON_CORES + len(COBALT_CORES)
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
    a(str_x(31, 0, OSC_KNOBS), str_x(31, 0, OSC_KNOBS + 8), str_x(31, 0, OSC_NRPN), ldp_post(29, 30, 0x10), RET)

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
    leave()

    # destructor: delete the knobs, then the stock body
    addr["osc-dtor"] = a.pc
    a(stp_pre(29, 30, -0x20), add_imm(29, SP, 0), str_x(19, SP, 0x10), mov(19, 0), add_imm(0, 19, OSC_KNOBS + 8))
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
    a.b("listener-stock")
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

    router_stub(a, addr, True, multi_midi)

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
        a(mov(0, 20), mov(1, 21), mov(2, 22)); call("grid_layout")
        leave()


def editor_block(cores, filter_names, param_b=False, multi_midi=None):
    """(bytes at EDITOR_AT, {stub name: address}) for the Cobalt Cores (cores=True), filters
    (filter_names = the Carbon filter names' addresses) and Param B (its router stub also calls
    multi_midi, when given)"""
    # Data: per list a u32 count and the i32 offsets of its strings from the count, then new strings
    lists = {}
    if cores:
        lists["core"] = [c[0] for c in COBALT_CORES]
        lists["contour"] = [c[1] for c in COBALT_CORES]
    if filter_names:
        lists["filter"] = filter_names + COBALT_FILTERS
    if param_b:                                 # the Param B knob's title per Core (no list stub)
        lists["paramb"] = ["Param B"] * N_CARBON_CORES + [c[2] for c in COBALT_CORES] + [" 1", " 2"]
    tables = 16 + sum(4 + 4 * len(v) for v in lists.values())
    strings, where = b"", {}
    for s in (s for v in lists.values() for s in v if isinstance(s, str)):
        if s not in where:
            where[s] = EDITOR_AT + tables + len(strings)
            strings += s.encode() + b"\0"
    data, addr = bytes(16), {"empty": EDITOR_AT}             # {nullptr, 0}: an empty init_list
    for kind, items in lists.items():
        addr[kind + "-table"] = EDITOR_AT + len(data)
        data += struct.pack("<I", len(items))
        data += b"".join(struct.pack("<i", where.get(s, s) - addr[kind + "-table"]) for s in items)
    data += strings
    data += bytes(-len(data) % 16)

    a = Asm(EDITOR_AT + len(data))
    for kind in (k for k in lists if k != "paramb"):   # x0 = this, x1 = &{const char **, size}
        addr[kind + "-list"] = a.pc
        if kind == "filter":                    # replaces the whole variadic constructor
            a.adr(1, addr["empty"])
        a.adr(2, addr[kind + "-table"])
        a.b("list")
    a.label("list")                             # copy the list's pointers, append ours, build from all of them
    a(stp_pre(29, 30, -0x10), add_imm(29, SP, 0), sub_imm(SP, SP, 0x410),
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
    a.label("build")                            # list = {sp, x11} at sp+0x400 (room for 128 pointers)
    a(add_imm(12, SP, 0x400), add_imm(16, SP, 0), str_x(16, 12, 0), str_x(11, 12, 8), mov(1, 12))
    a.b(STRINGARRAY_INIT, link=True)
    a(add_imm(SP, SP, 0x410), ldp_post(29, 30, 0x10), RET)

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
        a(cmp_imm_w(1, N_CARBON_FILTERS)); a.b("cobalt-filter", HS)
        a(sub_imm(SP, SP, 0x30)); a.b(CARBON_FILTER_RENDER + 4)
        a.label("cobalt-filter")
        a(sub_imm_w(1, 1, N_CARBON_FILTERS)); a.b(COBALT_FILTER_RENDER)
    if param_b:
        param_b_stubs(a, addr, multi_midi)
    block = data + a.code()
    if EDITOR_AT + len(block) > IMPORT_AT:
        sys.exit("the editor stubs don't fit in __TEXT's padding")
    return block, addr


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


def editor_patches(data, cores, filters, param_b=False, multi_midi=None):
    filter_sites, filter_names = filter_list_inits(data) if filters else ([], None)
    block, addr = editor_block(cores, filter_names, param_b, multi_midi)
    what = " and ".join(w for w, on in (("Cobalt Core", cores), ("Cobalt filter", filters), ("Param B", param_b))
                        if on)
    patches = [Patch("editor-block", EDITOR_AT, bytes(len(block)), block,
                     f"{what} names and stubs (__TEXT padding)")]
    if cores:
        patches.append(Patch("cobalt-render", CARBON_RENDER, struct.pack("<I", sub_imm(SP, SP, 0x30)),
                             struct.pack("<I", branch(CARBON_RENDER, addr["render"])),
                             "waveform: Cores 56-95 drawn by the Cobalt renderer"))
        for kind, calls in name_list_inits(data).items():
            patches += [Patch(f"cobalt-{kind}", pc, struct.pack("<I", branch(pc, STRINGARRAY_INIT, link=True)),
                              struct.pack("<I", branch(pc, addr[kind + "-list"], link=True)),
                              f"{kind} name lists: 56 -> {N_CARBON_CORES + len(COBALT_CORES)} entries")
                        for pc in calls]
    if filters:
        patches.append(Patch("filter-render", CARBON_FILTER_RENDER, struct.pack("<I", sub_imm(SP, SP, 0x30)),
                             struct.pack("<I", branch(CARBON_FILTER_RENDER, addr["filter-render"])),
                             "filter graph: Types 34-37 drawn by the Cobalt renderer"))
        patches += [Patch("filter-names", pc, struct.pack("<I", branch(pc, FILTER_LIST_INIT, link=True)),
                          struct.pack("<I", branch(pc, addr["filter-list"], link=True)),
                          f"filter Type lists: 34 -> {N_CARBON_FILTERS + len(COBALT_FILTERS)} entries")
                    for pc in filter_sites]
    if param_b:
        patches += param_b_patches(data, addr)
    return patches


# Cobalt patch import (feature cobalt-import). The Carbon Preset Manager imports a patch file (Import, or
# Import Bank from Folder) in 0x1009E1388: it reads the whole file into a 137-byte stack buffer at
# x29 - 0xA1 (`blr` at 0x1009E156C), then requires F0 ... F7, the Modal ID, model 0x1D ("is not a
# CARBON SysEx message") and type 02 ("is not a CARBON patch"), and sends bytes 1-135 on. It is the
# Carbon editor's only 137-byte read. The first check, `ldurb w8, [x29, #-0xa1]` at 0x1009E1574, becomes
# a call to a stub that passes the buffer to the glue (glue/app_import.c, cobalt_import), then does that
# load. The glue turns a Cobalt8 patch dump (F0 00 21 07 19 02 <bank> <slot> <128 bytes> F7) into
# Stellite's format in place and leaves anything else alone, so Carbon files import as before and Argon
# files are still refused. What it converts (convert_cobalt_patch below does the same, for checking):
#   - Model byte 0x19 -> 0x1D.
#   - Osc1/2 Alg (+0x31/+0x32, 0-39) -> Core 56-95 (Stellite's Cobalt Cores, same order).
#   - Osc1/2 Param B (+0x09/+0x0A) -> +0x66/+0x67, where Stellite keeps it.
#   - Mix (+0x08): Cobalt crossfades o1 + m * (o2 - o1), m = Mix / 127 (126 and 127 -> 1; Cobalt 2.1
#     slave 0x439D40). Carbon sums o1 * g(Level1) + o2 * g(Level2). The louder oscillator gets full
#     Level and the other keeps Cobalt's ratio to it: relative gains min(1, 2(1 - m)) and min(1, 2m),
#     so a centred Mix gives both full Level. XMod (+0x08 on Carbon) and XCore (+0x65) are set to 0,
#     a plain sum.
#   - Filter Type (+0x33) renumbered: Cobalt 0-3 -> 34-37, 4-5 -> 0-1, 6-30 -> 8-32. Morph and Warp are
#     the same byte (+0x17). Cutoff Scaling (+0x63) Legacy/Relative/Bipolar -> Relative/Bipolar.
#   - LFOs: Rate and Sync are the same on both. Shape: Cobalt's 7 waveforms -> the Carbon Shapes that
#     render the same waveform at Transform 0. Mode: Cobalt's three bytes (+0x2A, +0x2B, +0x28) ->
#     Carbon's packed +0x28; Transform (+0x2A, +0x2B, +0x64 on Carbon) 63, which is 0.
#   - Mod matrix: destinations 16-54 move up 3 (Carbon has LFO1-3 Transform at 16-18); Mix -> Osc2
#     Level, plus Osc1 Level with the opposite depth in a free slot; Param B slots are cleared.
IMPORT_SITE = 0x1009E1574                  # ldurb w8, [x29, #-0xa1]: the buffer's first byte
IMPORT_BUF = -0xA1                         # the 137-byte buffer, from x29
IMPORT_AT = TEXT_PAD[1] - 0x600            # the end of __TEXT's padding, after the editor block
COBALT_MODEL, CARBON_MODEL = 0x19, 0x1D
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


def convert_cobalt_patch(dump):
    """What the glue does to a 137-byte patch dump, in Python (for checking the glue against)"""
    d = bytearray(dump)
    if len(d) != 137 or d[:4] != b"\xF0\x00\x21\x07" or d[4] != COBALT_MODEL or d[5] != 2 or d[136] != 0xF7:
        return d
    rec = d[8:136]
    d[4] = CARBON_MODEL
    for off in (0x31, 0x32):
        rec[off] = N_CARBON_CORES + min(rec[off], N_COBALT_ALGS - 1)
    rec[0x66], rec[0x67] = rec[0x09], rec[0x0A]
    rec[0x09], rec[0x0A] = mix_levels()[rec[0x08] & 0x7F]
    rec[0x08] = rec[0x65] = 0
    t = min(rec[0x33], 30)
    rec[0x33] = 34 + t if t < 4 else t - 4 if t < 6 else t + 2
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
        elif s[1] in (3, 4) or s[1] > 54:       # Osc1/2 B: no destination on Stellite
            s[:] = EMPTY_SLOT
        elif s[1] > 15:
            s[1] += 3
    for m in mix:
        free = next((s for s in slots if empty(s)), None)
        if free is not None:
            free[:] = [m[0], 3, max(0, 126 - m[2])]
    rec[MOD_SLOTS:MOD_SLOTS + 24] = bytes(b for s in slots for b in s)
    d[8:136] = rec
    return d


def import_block():
    """(bytes at IMPORT_AT, stub address): the Mix -> Level tables, the glue, then the stub. The stub is
    called in place of the load at IMPORT_SITE, with the caller's x29. The glue may use the
    caller-saved registers: none is live after the read's blr."""
    arm64_obj, glue = load_app_glue("app_import")
    levels = mix_levels()
    tables = bytes(l1 for l1, _ in levels) + bytes(l2 for _, l2 in levels)
    text, addr = arm64_obj.link_object(glue, IMPORT_AT + len(tables), {"import_levels": IMPORT_AT})
    text += bytes(-len(text) % 4)
    a = Asm(IMPORT_AT + len(tables) + len(text))
    stub = a.pc
    a(sub_imm(0, 29, -IMPORT_BUF), stp_pre(29, 30, -0x10), add_imm(29, SP, 0))
    a.b(addr["cobalt_import"], link=True)
    a(ldp_post(29, 30, 0x10), ldurb(8, 29, IMPORT_BUF), RET)
    block = tables + text + a.code()
    if IMPORT_AT + len(block) > TEXT_PAD[1]:
        sys.exit("the import glue doesn't fit in __TEXT's padding")
    return block, stub


def import_patches():
    block, stub = import_block()
    return [
        Patch("import-block", IMPORT_AT, bytes(len(block)), block, "Cobalt patch converter (__TEXT padding)"),
        Patch("import-hook", IMPORT_SITE, struct.pack("<I", ldurb(8, 29, IMPORT_BUF)),
              struct.pack("<I", branch(IMPORT_SITE, stub, link=True)),
              "Preset Manager import: Cobalt8 patch files converted to Carbon/Stellite"),
    ]


# Multi (feature multi). Stellite replaces the sequencer with a 2-part multi and exchanges its settings
# with editors as NRPN 37:0-37:9 (carbon_cobalt.py). The Carbon editor's Sequencer panel (a
# SequencerSubTab at editor + 0x2F8, created by the make_unique 0x100726454 that all editors share)
# gets a Multi page on top of it: tools/glue/app_multi.c, linked into a new code segment that the tool
# inserts between __DATA and __LINKEDIT (there is no room left in __TEXT). Its globals go in the
# zero-filled end of __DATA, after __common.
#   - The subtab is allocated 0x10 bytes larger and keeps the page at +0x178; its vtable's destructors
#     and resized (slots 0, 1, 40) are hooked to delete and place the page.
#   - The Carbon editor's addChildComponent(subtab) makes the page.
#   - The editor MIDI router's call for CC 99/98/6/38 also hands them to the page (multi_midi).
#   - The header's "Sequencer" button and the small-screen "Seq" tab say "Multi". The header's Linked
#     Seq menu is left out (Stellite ignores a patch's Linked Sequence).
#   - In the Preset Manager, the "Seq" list (the multis, named and loaded as sequences) says "Multi". Its
#     Seq Bank button is hidden and its right-click menu (Export / Import) does nothing: Stellite sends
#     and receives the sequencer's data there, not the multis, and a received sequence would replace
#     the multi in its slot.
MULTI_SEG = "__MULTI"
MULTI_SEG_SIZE = 0x4000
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


def multi_block(base, router):
    """(bytes at base, {name: address}): the glue, the "Multi" string, the Preset Manager popup stub and,
    with router, the router stub"""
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
    if router:
        router_stub(a, addr, False, addr["multi_midi"])
    text += a.code()
    if len(text) > MULTI_SEG_SIZE:
        sys.exit("the multi glue doesn't fit in its segment")
    return text, addr


def multi_patches(addr, router):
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
    if router:
        patches.append(Patch("multi-router", ROUTER_NRPN, bl(ROUTER_NRPN, FN["section_midi"]),
                             bl(ROUTER_NRPN, addr["router-nrpn"]), "editor MIDI router: CC 99/98/6/38 also to the Multi page"))
    return patches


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
    seg = {"multi_midi": 0}
    seg.update({n: 0 for n in ("multi_subtab_new", "multi_attach", "multi-label", "preset-popup", "router-nrpn",
                               *SUBTAB_SLOTS.values())})
    for p in (PATCHES + name_patches("NAME") + editor_patches(data, True, True, True) + import_patches()
              + multi_patches(seg, False)):
        groups.setdefault(p.name, []).append(p)
    for name, ps in groups.items():
        states = sorted({patch_state(data, p) for p in ps})
        where = f"0x{ps[0].addr:X}" + (f" +{len(ps) - 1}" if len(ps) > 1 else "")
        print(f"  {name:16} {where:16} {'/'.join(states):8} {ps[0].what}")


# The build's features, all on unless turned off with --no-<name>: (name, help, features it needs).
# A feature comes after the ones it needs.
FEATURES = [
    ("cobalt-cores", "Carbon editor: Cores 56-95 are the Cobalt oscillators", ()),
    ("cobalt-filters", "Carbon editor: filter Types 34-37 are the Cobalt filters", ()),
    ("param-b", "Carbon editor: a Param B knob per oscillator (Stellite with Param B over NRPN)", ("cobalt-cores",)),
    ("multi", "Carbon editor: the Sequencer panel becomes Stellite's Multi panel (Stellite with the multi "
              "over NRPN)", ()),
    ("cobalt-import", "Carbon Preset Manager: import Cobalt8 patch files, converted to Stellite's format",
     ("cobalt-cores",)),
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
    if "multi" in feats and args.device_name is None and args.set is None:
        print("note: the Multi panel is for Stellite; give its name with --set or --device-name", file=sys.stderr)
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
        multi = []
        multi_midi = None
        if "multi" in feats:
            # the segment goes in before __LINKEDIT: nothing below it moves, so the other patches'
            # file offsets (VMA - 0x100000000) still hold
            seg_vm, seg_off = add_segment(data, MULTI_SEG, MULTI_SEG_SIZE)
            block, addr = multi_block(seg_vm, router="param-b" not in feats)
            data[seg_off:seg_off + len(block)] = block
            print(f"  multi-segment: {MULTI_SEG} at 0x{seg_vm:X} ({len(block)} bytes of glue and stubs)")
            multi = multi_patches(addr, router="param-b" not in feats)
            multi_midi = addr["multi_midi"]
        patches = PATCHES + (name_patches(check_name(device_name)) if device_name is not None else []) \
            + (editor_patches(data, "cobalt-cores" in feats, "cobalt-filters" in feats, "param-b" in feats, multi_midi)
               if feats & {"cobalt-cores", "cobalt-filters"} else []) \
            + (import_patches() if "cobalt-import" in feats else []) + multi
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
    n.add_argument("--device-name", help="name the app shows for a Carbon-based synth (default: CARBON8)")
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
