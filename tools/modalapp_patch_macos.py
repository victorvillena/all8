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
  cobalt-*         (with --cobalt-cores) the Carbon editor knows Cores 56-95 as Cobalt's 40 oscillators:
                   their names in the Core lists, their Param A names on the Contour knobs, and their
                   waveforms, drawn by the app's own Cobalt renderer. For Stellite; with a firmware whose
                   Cores stop at 55, the editor would offer Cores the synth doesn't have.
  filter-*         (with --cobalt-filters) the same for filter Types 34-37, Cobalt's four filters: their
                   names in the Type lists and their response in the filter graph.

The copy gets its own bundle identifier and name, so it doesn't share preferences, its sandbox
container or App Store updates with the stock app. It is signed ad hoc, without the App Store's
team entitlements.

Usage:
  modalapp_patch_macos.py build [--app SRC.app] [--out DEST.app] [--name NAME]
                                [--device-name TEXT | --set SET_DIR]
                                [--cobalt-cores] [--cobalt-filters]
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

STRINGS = {"_": 0x101AF3DD0, "_MX": 0x101AF96C6, "CA8": 0x101AF9732}   # __cstring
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
RET = 0xD65F03C0
HS = 2                                     # condition code: unsigned >=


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


# Cobalt Cores (--cobalt-cores). The Carbon editor names Core values with two lists of 56: the Core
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
# the graph's first parameter (Contour), so Param B reads 0.
COBALT_CORES = [   # (name as Stellite's panel shows it, Param A name), from the Cobalt8 2.1 panel
    ("VA Sweep", "Shape"), ("VA Crushed", "Shape"), ("Spread Saw", "Weight"), ("Spread Sqr", "Weight"),
    ("Spread Tri", "Weight"), ("PWM", "Width"), ("PWM Dual", "Width"), ("PWM Tri Sqr", "Width"),
    ("PWM Saw Erase", "Width"), ("PWM Tri Pinch", "Width"), ("H-Sync Saw", "Sync"), ("H-Sync Sqr", "Sync"),
    ("H-Sync Tri", "Sync"), ("Fractal Saw", "Sync"), ("Fractal Sqr", "Sync"), ("Fractal Tri", "Sync"),
    ("Reverse Saw", "Ratio"), ("Reverse Sqr", "Ratio"), ("Reverse Tri", "Ratio"), ("Wind Amp Sync", "Sync"),
    ("Metal Saw", "Sync"), ("Metal Sqr", "Sync"), ("Metal Tri", "Sync"), ("RM Saw", "RM Coarse"),
    ("RM Sqr", "RM Coarse"), ("RM Tri", "RM Coarse"), ("RM Tri Sqr", "RM Coarse"), ("RM Saw Sqr", "RM Coarse"),
    ("RM Saw Tri", "RM Coarse"), ("FM Saw Squ", "FM Depth"), ("FM Squ Squ", "FM Depth"),
    ("FM Tri Squ", "FM Depth"), ("Noise AM Saw", "AM Depth"), ("Noise AM Squ", "AM Depth"),
    ("Noise AM Tri", "AM Depth"), ("Chaos Saw", "Ratio"), ("Chaos Sqr", "Ratio"), ("Chaos Tri", "Ratio"),
    ("Fold Tri", "Fold"), ("Filt Noise", "Cutoff"),
]
N_CARBON_CORES = 56
NAME_TABLE = 0x102A7B200                   # the first copy: 56 Core names, then 56 Contour names
NAME_COPIES = 258
MEMCPY = 0x1019D62BC
STRINGARRAY_INIT = 0x101177420
CARBON_RENDER = 0x100DD02AC                # sub sp, sp, #0x30 ; ...
COBALT_RENDER = 0x100DD021C
GRAPH_CORE = 0x5380

# Cobalt filters (--cobalt-filters). Each of the same 258 compile units builds the Carbon filter Type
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


def editor_block(cores, filter_names):
    """(bytes at EDITOR_AT, {stub name: address}) for the Cobalt Cores (cores=True) and/or filters
    (filter_names = the Carbon filter names' addresses)"""
    # Data: per list a u32 count and the i32 offsets of its strings from the count, then new strings
    lists = {}
    if cores:
        lists["core"] = [n for n, _ in COBALT_CORES]
        lists["contour"] = [p for _, p in COBALT_CORES]
    if filter_names:
        lists["filter"] = filter_names + COBALT_FILTERS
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
    for kind in lists:                          # x0 = this, x1 = &{const char **, size}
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
    block = data + a.code()
    if EDITOR_AT + len(block) > TEXT_PAD[1]:
        sys.exit("the editor stubs don't fit in __TEXT's padding")
    return block, addr


def editor_patches(data, cores, filters):
    filter_sites, filter_names = filter_list_inits(data) if filters else ([], None)
    block, addr = editor_block(cores, filter_names)
    what = " and ".join(w for w, on in (("Cobalt Core", cores), ("Cobalt filter", filters)) if on)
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
    for p in PATCHES + name_patches("NAME") + editor_patches(data, True, True):
        groups.setdefault(p.name, []).append(p)
    for name, ps in groups.items():
        states = sorted({patch_state(data, p) for p in ps})
        where = f"0x{ps[0].addr:X}" + (f" +{len(ps) - 1}" if len(ps) > 1 else "")
        print(f"  {name:16} {where:16} {'/'.join(states):8} {ps[0].what}")


def cmd_build(args):
    app = find_app(args.app)
    info = read_info(app)
    name = args.name
    if not name or "/" in name or ":" in name:
        sys.exit("--name: give a non-empty name without '/' or ':'")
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
        patches = PATCHES + (name_patches(check_name(device_name)) if device_name is not None else []) \
            + (editor_patches(data, args.cobalt_cores, args.cobalt_filters)
               if args.cobalt_cores or args.cobalt_filters else [])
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
    b.add_argument("--cobalt-cores", action="store_true",
                   help="Carbon editor: Cores 56-95 are the Cobalt oscillators (Stellite)")
    b.add_argument("--cobalt-filters", action="store_true",
                   help="Carbon editor: filter Types 34-37 are the Cobalt filters (Stellite)")
    c = sub.add_parser("check", help="verify the stock app and show the patch sites")
    c.add_argument("--app", help="stock MODALapp bundle (default: the one in /Applications)")
    args = ap.parse_args()
    {"build": cmd_build, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
