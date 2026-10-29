#!/usr/bin/env python3
"""Compile the glue sources and store each object as <name>.json for carbon_cobalt.py.

The JSON keeps the build tool free of a compiler dependency: it holds .text as hex (with any .rodata
appended), the .bss size, the defined symbols and the relocations. Rerun this after editing a glue
source:

    python3 tools/glue/make_glue.py            # uses `clang` from PATH
    python3 tools/glue/make_glue.py --cc /path/to/clang

Any clang with the ARM backend works (Apple's command-line tools clang does).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import thumb  # noqa: E402

COMMON = ["-O2", "-ffreestanding", "-fno-builtin", "-fno-common", "-fno-pic", "-fno-unwind-tables",
          "-fno-asynchronous-unwind-tables", "-Wall", "-Wextra", "-Werror"]
M7_FPU = ["--target=thumbv7em-none-eabihf", "-mcpu=cortex-m7", "-mfpu=fpv5-sp-d16", "-mfloat-abi=hard"]
M4_SOFT = ["--target=thumbv7em-none-eabi", "-mcpu=cortex-m4", "-mfloat-abi=soft"]
GLUES = {                          # source -> CPU flags
    "cobalt_glue.c": M7_FPU,       # Carbon slave (Cortex-M7, float DSP code)
    "multi_master.c": M4_SOFT,     # Carbon master (Cortex-M7), integer code only
    "multi_panel.c": M4_SOFT,      # Carbon panel (Cortex-M4)
}


def fold_rodata(obj):
    """Append the .rodata* sections to .text, moving their symbols and relocations along."""
    secs = obj["sections"]
    text = bytearray(secs[".text"][1])
    where = {".text": 0}
    for name, (sh_type, body, size) in secs.items():
        if sh_type == 1 and size and name.startswith(".rodata"):
            text += bytes(-len(text) % 8)
            where[name] = len(text)
            text += body
    relocs = []
    for sec, lst in obj["relocs"].items():
        if sec not in where:
            continue
        for off, rtype, name, ssec, value in lst:
            if ssec in where and ssec != ".text":
                ssec, value = ".text", value + where[ssec]
            relocs.append((off + where[sec], rtype, name, ssec, value))
    symbols = [(n, ".text" if s in where else s, v + where.get(s, 0)) for n, s, v in obj["symbols"]]
    secs[".text"] = (1, bytes(text), len(text))
    return {"sections": secs, "symbols": symbols, "relocs": {".text": relocs}}


def build(cc, src, cpu):
    with tempfile.TemporaryDirectory() as tmp:
        obj_path = os.path.join(tmp, "glue.o")
        subprocess.run([cc, *cpu, *COMMON, "-c", os.path.join(HERE, src), "-o", obj_path], check=True)
        obj = fold_rodata(thumb.read_elf_object(open(obj_path, "rb").read()))
    secs = obj["sections"]
    extra = [n for n, (t, _, size) in secs.items()
             if size and t in (1, 8) and n not in (".text", ".bss") and not n.startswith((".comment", ".note", ".rodata"))]
    if extra:
        sys.exit(f"{src}: unexpected sections {extra}: the glue must only use .text, .rodata and .bss")
    out = {
        "source": src,
        "cflags": cpu + COMMON,
        "text": secs[".text"][1].hex(),
        "bss_size": secs[".bss"][2] if ".bss" in secs else 0,
        "symbols": [[n, s, v] for n, s, v in obj["symbols"] if n and s in (".text", ".bss")],
        "relocs": [list(r) for r in obj["relocs"][".text"]],
    }
    path = os.path.join(HERE, os.path.splitext(src)[0] + ".json")
    with open(path, "w") as f:
        json.dump(out, f, indent=0)
        f.write("\n")
    print(f"{path}: .text {len(secs['.text'][1])} bytes, .bss {out['bss_size']} bytes, "
          f"{len(out['relocs'])} relocations")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cc", default="clang")
    ap.add_argument("sources", nargs="*", help="glue sources to build (default: all)")
    a = ap.parse_args()
    for src in a.sources or GLUES:
        build(a.cc, os.path.basename(src), GLUES[os.path.basename(src)])


if __name__ == "__main__":
    main()
