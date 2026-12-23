# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
"""Small ELF helper for the ZV-E1 / A7C II appFw.so (no private database): load segments, relative relocations, option index, rows."""
import struct
from pathlib import Path


class Elf:
    def __init__(self, path):
        self.b = Path(path).read_bytes()
        phoff = struct.unpack_from("<Q", self.b, 0x20)[0]
        phentsize, phnum = struct.unpack_from("<HH", self.b, 0x36)
        self.loads = []
        for i in range(phnum):
            t, fl, off, va, pa, fs, ms, al = struct.unpack_from("<IIQQQQQQ", self.b, phoff + i * phentsize)
            if t == 1:
                self.loads.append((va, off, fs))
        shoff = struct.unpack_from("<Q", self.b, 0x28)[0]
        es, n, si = struct.unpack_from("<HHH", self.b, 0x3A)
        secs = [struct.unpack_from("<IIQQQQIIQQ", self.b, shoff + i * es) for i in range(n)]
        nm = lambda s: self.b[secs[si][4] + s:self.b.index(b"\0", secs[si][4] + s)].decode()
        rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
        self.rel = {}
        for o in range(rela[4], rela[4] + rela[5], 24):
            off, info, add = struct.unpack_from("<QQq", self.b, o)
            if info & 0xFFFFFFFF == 1027:
                self.rel[off] = add

    def off(self, va):
        for v, o, fs in self.loads:
            if v <= va < v + fs:
                return va - v + o
        raise KeyError(hex(va))

    def va(self, off):
        for v, o, fs in self.loads:
            if o <= off < o + fs:
                return off - o + v
        raise KeyError(hex(off))

    def u32(self, va): return struct.unpack_from("<I", self.b, self.off(va))[0]
    def u16(self, va): return struct.unpack_from("<H", self.b, self.off(va))[0]
    def u64(self, va): return struct.unpack_from("<Q", self.b, self.off(va))[0]

    def ptr(self, va):
        """The target of a relocated pointer word (its addend) or the raw word."""
        return self.rel.get(va, self.u64(va))

    def index_arrays(self, min_len=1000):
        """Every run {k, 0, ptr} with k = 0, 1, ... and a relative relocation at each pointer, of at least min_len entries: [(va, count)]."""
        out = []
        for v0, o0, n0 in self.loads:
            pos = o0 + (-o0 % 8)
            while pos + 16 <= o0 + n0:
                if struct.unpack_from("<iI", self.b, pos) == (0, 0) and (self.va(pos) + 8) in self.rel:
                    k = 0
                    while pos + 16 * (k + 1) <= o0 + n0 and struct.unpack_from("<iI", self.b, pos + 16 * k) == (k, 0) and (self.va(pos) + 16 * k + 8) in self.rel:
                        k += 1
                    if k >= min_len:
                        out.append((self.va(pos), k))
                    pos += 16 * max(k, 1)
                    continue
                pos += 8
        return out

    def index_array(self, min_len=1000):
        runs = self.index_arrays(min_len)
        return max(runs, key=lambda r: r[1]) if runs else None

    def kv_arrays(self, min_len=500):
        """Runs of 8-byte entries {k, value} with k = 0, 1, 2, ... in the first segment: [(va, count)]."""
        out = []
        v0, o0, n0 = self.loads[0]
        pos = 0
        while pos + 16 <= o0 + n0:
            if struct.unpack_from("<i", self.b, pos)[0] == 0 and struct.unpack_from("<i", self.b, pos + 8)[0] == 1:
                k = 2
                while pos + 8 * (k + 1) <= o0 + n0 and struct.unpack_from("<i", self.b, pos + 8 * k)[0] == k:
                    k += 1
                if k >= min_len:
                    out.append((self.va(pos), k))
                    pos += 8 * k
                    continue
            pos += 4
        return out

    def at(self, va, n):
        o = self.off(va)
        return self.b[o:o + n]

    def derive(self, setting, text_pair=None):
        """Menu pieces for the option rows of one setting: option index, rows, group array, event array and pairs, the leaf and its index. Follows the A7C II finder's method."""
        oi = max((a for a in self.index_arrays(1000)), key=lambda r: abs(r[1] - 5400) if False else 0) if False else None
        runs = [r for r in self.index_arrays(1000) if 4000 <= r[1] <= 7000]
        assert len(runs) == 1, runs
        oi = runs[0]
        rows = [k for k in range(oi[1]) if self.u32(self.rel[oi[0] + 16 * k + 8] + 0x64) == setting]
        res = dict(option_index=oi[0], options=oi[1], rows=rows, row_addrs=[self.rel[oi[0] + 16 * k + 8] for k in rows])
        arrs = self.kv_arrays()
        group = next(a for a, n in arrs if n == oi[1] and self.u32(a + 4) == 5)
        res["group_array"] = group
        nxt = group + 8 * oi[1]
        n_next = next(n for a, n in arrs if a == nxt)
        evarr = nxt + 8 * n_next
        pairs, a = [], evarr
        while True:
            k, v = struct.unpack_from("<II", self.at(a, 8))
            if not (0x2000000 <= k < 0x2300000 and v < 0x2000):
                break
            pairs.append((k, v))
            a += 8
        res["event_array"], res["event_pairs"] = evarr, len(pairs)
        gmap = dict(struct.unpack_from("<ii", self.at(group + 8 * k, 8)) for k in range(oi[1]))
        res["dsq_group"] = gmap[rows[0]]
        res["group_of_rows"] = [gmap[r] for r in rows]
        return res


def adrp_add_xrefs(elf, target_va):
    """Code addresses of `adrp xN, page` + `add xM, xN, #lo` pairs that make target_va (first segment only)."""
    import numpy as np
    out = []
    va, off, fs = elf.loads[0]
    w = np.frombuffer(elf.b[off:off + fs - fs % 4], dtype="<u4")
    for i in np.nonzero((w & 0x9f000000) == 0x90000000)[0]:
        x = int(w[i]); rd = x & 31
        imm = ((((x >> 5) & 0x7ffff) << 2) | ((x >> 29) & 3)) << 12
        if imm & (1 << 32):
            imm -= 1 << 33
        pc = va + int(i) * 4
        page = (pc & ~0xfff) + imm
        if page != (target_va & ~0xfff):
            continue
        for j in range(i + 1, min(i + 8, len(w))):
            v = int(w[j])
            if (v & 0xff800000) == 0x91000000 and ((v >> 5) & 31) == rd and page + (((v >> 10) & 0xfff) << (12 if (v >> 22) & 1 else 0)) == target_va:
                out.append(pc)
    return out


def function_start(elf, pc, limit=0x8000):
    """The nearest `stp x29, x30, [sp, #-N]!` at or before pc (aligned search)."""
    va, off, fs = elf.loads[0]
    p = pc
    while p > pc - limit:
        w = struct.unpack_from("<I", elf.b, off + p - va)[0]
        if (w & 0xffc07fff) == 0xa9807bfd:          # stp x29, x30, [sp, #imm]!
            return p
        p -= 4
    return None


def disasm(elf, va, count):
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    v0, off, fs = elf.loads[0]
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    return list(md.disasm(elf.b[off + va - v0:off + va - v0 + 4 * count], va))


def got_container(elf, fn, array_va, n=6000):
    """The container: the GOT slot loaded into x20 (adrp + ldr) last before `add xN, xN, #lo` makes array_va in menu_tables_static_init (the finder's method)."""
    regs, last = {}, None
    for x in disasm(elf, fn, n):
        op = x.op_str
        if x.mnemonic == "adrp":
            r, imm = op.split(", #")
            regs[r] = int(imm, 16)
        elif x.mnemonic == "ldr" and op.startswith("x20, [x20, #"):
            last = elf.rel.get(regs.get("x20", 0) + int(op.split("#")[1].rstrip("]"), 16))
        elif x.mnemonic == "add" and op.count(", ") == 2 and op.split(", ")[2].startswith("#"):
            d, s, imm = op.split(", ")
            if s in regs and regs[s] + int(imm[1:], 16) == array_va:
                return last
    return None


def leaf_index(elf, leaf_va, option_index_va):
    """The leaf index {n, 0, ptr}: walk back from the slot that points at the leaf while the leaf numbers fall (the finder's method). Returns (start va, count, leaf number)."""
    s = [a for a, v in elf.rel.items() if v == leaf_va and elf.u32(a - 4) == 0 and a < option_index_va][0] - 8
    while True:
        n0, pad = struct.unpack_from("<iI", elf.at(s - 16, 8))
        if pad != 0 or (s - 8) not in elf.rel or not (0 <= n0 < struct.unpack_from("<i", elf.at(s, 4))[0]):
            break
        s -= 16
    count = (option_index_va - s) // 16
    leaves = {struct.unpack_from("<i", elf.at(s + 16 * k, 4))[0]: elf.rel[s + 16 * k + 8] for k in range(count)}
    return s, count, next(n for n, a in leaves.items() if a == leaf_va)


def vtable_by_rtti(elf, mangled_name):
    """Vtable(s) of a class by its RTTI name string: typeinfo -> relocated pointer at vtable-8 -> vtable start. Returns [(vtable va, slot count)]."""
    name = mangled_name.encode() + b"\0"
    pos = elf.b.find(name)
    out = []
    while pos >= 0:
        nva = elf.va(pos)
        # typeinfo object: {vptr, name ptr, ...}: a relocated word at +8 whose addend is the name string
        for a, v in elf.rel.items():
            if v == nva:
                ti = a - 8
                for a2, v2 in elf.rel.items():
                    pass
                out.append(ti)
        pos = elf.b.find(name, pos + 1)
    res = []
    tis = set(out)
    for a, v in elf.rel.items():
        if v in tis and elf.u64(a - 8) == 0:          # vtable: [offset_to_top = 0, typeinfo, slot0, ...]
            start = a + 8
            n = 0
            while (start + 8 * n) in elf.rel and elf.rel[start + 8 * n] < elf.loads[0][2]:
                n += 1
            res.append((start, n))
    return res
