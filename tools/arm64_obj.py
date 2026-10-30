"""Read an arm64 Mach-O object file (clang -c) and link it at a fixed address.

Used for the MODALapp glue (glue/app_multi.c): make_glue.py stores the object as JSON with
read_object(), and modalapp_patch_macos.py places it with link_object(). The object's sections are
kept in one blob at their object addresses; there is no .bss (the glue's globals are externs).
Supported relocations: BRANCH26, PAGE21 / PAGEOFF12 and GOT_LOAD_PAGE21 / GOT_LOAD_PAGEOFF12
(relaxed to adrp + add, as ld64 does for a target in the same image), with ADDEND. Anything else,
such as an absolute pointer, would need a rebase entry in the app and is refused.
"""
import struct

LC_SEGMENT_64, LC_SYMTAB = 0x19, 0x2
UNSIGNED, BRANCH26, PAGE21, PAGEOFF12, GOT_PAGE21, GOT_PAGEOFF12, ADDEND = 0, 2, 3, 4, 5, 6, 10
N_TYPE, N_SECT, N_UNDF = 0x0E, 0x0E, 0x00
S_ZEROFILL = 1


def read_object(data):
    """{"text": blob, "symbols": [[name, offset]], "relocs": [[offset, type, name, addend]]}"""
    magic, cpu, _, ftype, ncmds, _, _, _ = struct.unpack_from("<8I", data, 0)
    if magic != 0xFEEDFACF or cpu != 0x0100000C or ftype != 1:
        raise ValueError("not an arm64 Mach-O object")
    sections, symtab, at = [], None, 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<2I", data, at)
        if cmd == LC_SEGMENT_64:
            nsects, = struct.unpack_from("<I", data, at + 64)
            for i in range(nsects):
                s = at + 72 + 80 * i
                name = data[s:s + 16].rstrip(b"\0").decode()
                addr, sz, off, _, reloff, nreloc, flags = struct.unpack_from("<QQIIIII", data, s + 32)
                sections.append((name, addr, sz, off, reloff, nreloc, flags))
        elif cmd == LC_SYMTAB:
            symtab = struct.unpack_from("<4I", data, at + 8)
        at += size
    blob = bytearray(max(a + sz for _, a, sz, *_ in sections))
    for name, addr, sz, off, _, _, flags in sections:
        if flags & 0xFF == S_ZEROFILL and sz:
            raise ValueError(f"zero-fill section {name}: keep the glue's data in externs")
        if flags & 0xFF != S_ZEROFILL:
            blob[addr:addr + sz] = data[off:off + sz]
    symoff, nsyms, stroff, _ = symtab
    syms = []
    for i in range(nsyms):
        strx, ntype, nsect, _, value = struct.unpack_from("<IBBHQ", data, symoff + 16 * i)
        name = data[stroff + strx:data.index(b"\0", stroff + strx)].decode()
        syms.append((name, ntype & N_TYPE, value))
    relocs = []
    for sname, addr, _, _, reloff, nreloc, _ in sections:
        addend = 0
        for i in range(nreloc):
            r_addr, info = struct.unpack_from("<iI", data, reloff + 8 * i)
            num, extern, rtype = info & 0xFFFFFF, info >> 27 & 1, info >> 28
            if rtype == ADDEND:
                addend = num - (1 << 24) if num & 1 << 23 else num
                continue
            if rtype not in (BRANCH26, PAGE21, PAGEOFF12, GOT_PAGE21, GOT_PAGEOFF12) or not extern:
                raise ValueError(f"{sname}+{r_addr:#x}: unsupported relocation type {rtype} (extern {extern})")
            relocs.append([addr + r_addr, rtype, syms[num][0], addend])
            addend = 0
    defined = [[n, v] for n, t, v in syms if t == N_SECT]
    return {"text": bytes(blob), "symbols": defined, "relocs": relocs}


def c_name(sym):
    return sym[1:] if sym.startswith("_") else sym


def _page_off(insn, value):
    """imm12 of an add or a load/store (scaled by its access size) for the low 12 bits of value"""
    lo = value & 0xFFF
    if insn & 0x7F000000 == 0x11000000:                       # add (immediate)
        return insn & ~(0xFFF << 10) | lo << 10
    if insn & 0x3B000000 == 0x39000000:                       # ldr/str (unsigned immediate)
        scale = insn >> 30
        if insn >> 26 & 1 and insn >> 23 & 1 and scale == 0:  # 128-bit SIMD
            scale = 4
        if lo & (1 << scale) - 1:
            raise ValueError(f"misaligned page offset {value:#x}")
        return insn & ~(0xFFF << 10) | (lo >> scale) << 10
    raise ValueError(f"PAGEOFF12 on an unexpected instruction {insn:#010x}")


def link_object(obj, base, externs):
    """Place the blob at base. externs maps C names to addresses. Returns (bytes, {C name: address})."""
    blob = bytearray(bytes.fromhex(obj["text"]))
    local = {name: base + value for name, value in obj["symbols"]}
    for off, rtype, name, addend in obj["relocs"]:
        if name in local:
            S = local[name]
        elif c_name(name) in externs:
            S = externs[c_name(name)]
        else:
            raise KeyError(f"unresolved symbol {name!r}")
        S += addend
        P = base + off
        insn, = struct.unpack_from("<I", blob, off)
        if rtype == BRANCH26:
            delta = S - P
            if not -(1 << 27) <= delta < 1 << 27:
                raise ValueError(f"branch to {name} out of range")
            insn = insn & 0xFC000000 | delta >> 2 & 0x3FFFFFF
        elif rtype in (PAGE21, GOT_PAGE21):
            pages = (S >> 12) - (P >> 12)
            insn = insn & 0x9F00001F | (pages & 3) << 29 | (pages >> 2 & 0x7FFFF) << 5
        elif rtype == PAGEOFF12:
            insn = _page_off(insn, S)
        elif rtype == GOT_PAGEOFF12:                         # ldr xd, [xn, #got] -> add xd, xn, #off
            if insn & 0xFFC00000 != 0xF9400000:
                raise ValueError(f"GOT load at +{off:#x} isn't ldr x")
            insn = 0x91000000 | (S & 0xFFF) << 10 | insn & 0x3FF
        struct.pack_into("<I", blob, off, insn)
    return bytes(blob), {c_name(n): a for n, a in local.items()}
