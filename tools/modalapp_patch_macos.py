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

The copy gets its own bundle identifier and name, so it doesn't share preferences, its sandbox
container or App Store updates with the stock app. It is signed ad hoc, without the App Store's
team entitlements.

Usage:
  modalapp_patch_macos.py build [--app SRC.app] [--out DEST.app] [--name NAME]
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

STRINGS = {"_": 0x101AF3DD0, "_MX": 0x101AF96C6}   # __cstring


def adrp(rd, pc, target):
    imm = (target >> 12) - (pc >> 12)
    return 0x90000000 | (imm & 3) << 29 | ((imm >> 2) & 0x7FFFF) << 5 | rd


def add_imm(rd, rn, imm12):
    return 0x91000000 | imm12 << 10 | rn << 5 | rd


def load_string(pc, rd, target):
    """adrp rd, target@PAGE ; add rd, rd, target@PAGEOFF"""
    return struct.pack("<II", adrp(rd, pc, target), add_imm(rd, rd, target & 0xFFF))


class Patch:
    def __init__(self, name, addr, old, new, what):
        self.name, self.addr, self.old, self.new, self.what = name, addr, old, new, what


# The model table builder 0x100C29xxx fills one record per model: name, short name, name, lower-case
# name, model byte, three flags, variant letters (record +0x38), and so on. CARBON8's record:
#   0x100C2A36C  mov w9, #0x1d               model byte
#   0x100C2A394  adrp x9, "_"@PAGE           variant letters
#   0x100C2A398  add x9, x9, "_"@PAGEOFF
#   0x100C2A39C  str x9, [sp, #0x120]
PATCHES = [
    Patch("carbon-variants", 0x100C2A394,
          load_string(0x100C2A394, 9, STRINGS["_"]), load_string(0x100C2A394, 9, STRINGS["_MX"]),
          'CARBON8 variant letters "_" -> "_MX" (accept 8M/8X units)'),
]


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
    for p in PATCHES:
        print(f"  {p.name:16} 0x{p.addr:X}  {patch_state(data, p):8} {p.what}")


def cmd_build(args):
    app = find_app(args.app)
    info = read_info(app)
    name = args.name
    if not name or "/" in name or ":" in name:
        sys.exit("--name: give a non-empty name without '/' or ':'")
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
        for p in PATCHES:
            if patch_state(data, p) != "stock":
                sys.exit(f"0x{p.addr:X}: unexpected bytes for {p.name}")
            off = p.addr - TEXT_VMADDR
            data[off:off + len(p.new)] = p.new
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
    c = sub.add_parser("check", help="verify the stock app and show the patch sites")
    c.add_argument("--app", help="stock MODALapp bundle (default: the one in /Applications)")
    args = ap.parse_args()
    {"build": cmd_build, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
