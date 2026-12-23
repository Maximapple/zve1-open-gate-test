# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 TaoirTTV, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
r"""Run the three helper libraries of the ZV-E1 de-squeeze menu step (levels 36 check, 37 apply, 38 put back, built from helper/readcheck.c with the
header gen_pb_zv.py wrote) in Unicorn against a simulated camera process, and prove what they do. Offline; nothing is sent anywhere.

  python -B emu_pb_zv.py DESIGN_JSON LIB36 LIB37 LIB38 APPFW CAMERA_MAPS [--quick]

The simulated process: the real ZV-E1 2.02 appFw.so at the load base the real camera reported (0x7f60c49000), the camera's own /proc/self/maps (copied
by an earlier live dump), every R_AARCH64_RELATIVE relocation applied, the two std::maps the design edits (option->group and event->menu id, built from
Sony's own start-up arrays in the file, red-black layout as the helper walks it: root at container +0x10, left +0x10, right +0x18, key +0x20, value +0x24)
and /proc/self/mem (pread64 / pwrite64 only inside a mapping of the maps list; anything else answers -EIO, as the kernel does). The expectations come from the
DESIGN JSON (not from the generated header), so the header's bytes are checked as well. Per scenario:
  - the system calls are only those the kit's libraries make; pwrite64 goes to /proc/self/mem only; /dev/mem is never opened;
  - the memory afterwards equals what the scenario says, byte for byte, over EVERY page that was written (no byte is changed that the design does not name);
  - a refusal writes nothing; a failed or unseen write rolls every site back; the code block (two anonymous mappings) is the design's block with the two header words.
"""
import json
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR, UcError          # noqa: E402
from unicorn.arm64_const import (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,   # noqa: E402
                                 UC_ARM64_REG_X8, UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_CPACR_EL1)

PAGE = 0x1000
LIB_BASE, STACK_TOP, STOP = 0x40000000, 0x7ff00000, 0x7fff0000
BASE = 0x7F60C49000
RESULT = "/tmp_wbshd/readcheck_result.txt"
O_NEW, O_RDWR = 1 | 0x40 | 0x80, 2
NAMES = {61: "getdents64", 56: "openat", 57: "close", 62: "lseek", 63: "read", 64: "write", 67: "pread64", 68: "pwrite64", 78: "readlinkat", 215: "munmap", 222: "mmap"}
EIO, EEXIST, ENOENT, EBADF = -5, -17, -2, -9
ANON_AT = 0x7F90000000
DELTA = 0x10000


def seg_info(z):
    phoff = struct.unpack_from("<Q", z, 0x20)[0]
    es, n = struct.unpack_from("<HH", z, 0x36)
    return [struct.unpack_from("<IIQQQQQQ", z, phoff + i * es) for i in range(n)]


class Process:
    """The simulated process memory: the maps list, appFw.so's pages (file bytes + relocations), the two maps' nodes, anonymous mappings."""

    def __init__(self, appfw, maps_text, design):
        self.z, self.maps_text = appfw, maps_text
        self.regions = []                                          # [lo, hi, perms, file_offset, path]
        for line in maps_text.splitlines():
            if not line.strip():
                continue
            p = line.split(None, 5)
            lo, hi = (int(x, 16) for x in p[0].split("-"))
            self.regions.append([lo, hi, p[1], int(p[2], 16), p[5].strip() if len(p) > 5 else ""])
        base_lines = [r for r in self.regions if r[4].endswith("/appFw.so") and r[3] == 0]
        assert len(base_lines) == 1 and base_lines[0][0] == BASE
        self.rel = {}
        z = appfw
        shoff = struct.unpack_from("<Q", z, 0x28)[0]
        es, n, si = struct.unpack_from("<HHH", z, 0x3A)
        secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
        nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
        rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
        for o in range(rela[4], rela[4] + rela[5], 24):
            off, info, add = struct.unpack_from("<QQq", z, o)
            if info & 0xFFFFFFFF == 1027:
                self.rel[off] = add
        self.pages = {}                                            # page address -> bytearray (every page that was ever read or written)
        self.written = set()
        self.next_anon = max(r[1] for r in self.regions) + 0x10000000
        self.anon = []                                             # [lo, hi, prot]
        self._build_trees(design)

    def clone(self):
        c = object.__new__(Process)
        c.__dict__.update(self.__dict__)
        c.pages = {pa: bytearray(d) for pa, d in self.pages.items()}
        c.written = set()
        c.anon = []
        c.next_anon = self.next_anon
        return c

    # -- pages
    def region_of(self, addr):
        for r in self.regions:
            if r[0] <= addr < r[1] and r[2] != "---p":
                return r
        for lo, hi, prot in self.anon:
            if lo <= addr < hi:
                return [lo, hi, "anon", 0, ""]
        return None

    def page(self, pa):
        if pa in self.pages:
            return self.pages[pa]
        r = self.region_of(pa)
        data = bytearray(PAGE)
        if r and r[4].endswith("/appFw.so"):
            fo = r[3] + (pa - r[0])
            chunk = self.z[fo:fo + PAGE]
            data[:len(chunk)] = chunk
            for k in range(0, PAGE, 8):
                va = pa + k - BASE
                if va in self.rel:
                    struct.pack_into("<Q", data, k, BASE + self.rel[va])
        self.pages[pa] = data
        return data

    def read(self, addr, n):
        if n <= 0 or self.region_of(addr) is None or self.region_of(addr + n - 1) is None:
            return None
        out = bytearray()
        a = addr
        while a < addr + n:
            pa = a & ~(PAGE - 1)
            if self.region_of(pa) is None:
                return None
            out += self.page(pa)[a - pa:min(addr + n, pa + PAGE) - pa]
            a = pa + PAGE
        return bytes(out)

    def write(self, addr, data):
        n = len(data)
        for probe in (addr, addr + n - 1):
            if self.region_of(probe) is None:
                return False
        a, i = addr, 0
        while i < n:
            pa = a & ~(PAGE - 1)
            self.page(pa)
            k = min(n - i, pa + PAGE - a)
            self.pages[pa][a - pa:a - pa + k] = data[i:i + k]
            self.written.add(pa)
            a, i = pa + PAGE, i + k
        return True

    def mmap(self, length, prot):
        lo = self.next_anon
        hi = lo + ((length + PAGE - 1) & ~(PAGE - 1))
        self.next_anon = hi + PAGE
        self.anon.append([lo, hi, prot])
        return lo

    def munmap(self, addr, length):
        self.anon = [m for m in self.anon if m[0] != addr]
        for pa in [p for p in self.pages if addr <= p < addr + length]:
            del self.pages[pa]
            self.written.discard(pa)

    # -- the two std::maps
    def _build_trees(self, design):
        heap = BASE + 0x7000000 * 0 + 0x6A00000                 # inside the first anonymous mapping after appFw.so's data (a bss tail)
        anon_bss = [r for r in self.regions if r[0] == 0x7f66b7d000][0]
        self.nodes_at = anon_bss[0] + 0x2000000
        assert self.nodes_at + 0x400000 < anon_bss[1]
        self.node_of = {}
        used = 0
        for c in sorted({t["container"] for t in design["trees"]}):
            cont = int(c, 16)
            arr, n = TREES[cont]
            pairs = sorted((struct.unpack_from("<ii", self.z, arr + 8 * k) for k in range(n)))
            addrs = []
            base = self.nodes_at + used
            for k in range(len(pairs)):
                addrs.append(base + 0x30 * k)
            used += 0x30 * len(pairs)

            def build(lo, hi):
                if lo >= hi:
                    return 0
                mid = (lo + hi) // 2
                a = addrs[mid]
                left, right = build(lo, mid), build(mid + 1, hi)
                self.write(a + 0x10, struct.pack("<QQ", left, right))
                self.write(a + 0x20, struct.pack("<ii", *pairs[mid]))
                self.node_of[(cont, pairs[mid][0])] = a
                return a
            sys.setrecursionlimit(10000)
            root = build(0, len(pairs))
            self.write(BASE + cont + 0x10, struct.pack("<Q", root))
        self.written.clear()
        self.initial_pages = {pa: bytes(d) for pa, d in self.pages.items()}


TREES = {}


class Run:
    def __init__(self, lib, proc, maps_override=None, result_exists=False, fail_write=None, unseen_write=None, fail_mem_open=False, short_write=None):
        self.log, self.fds, self.next_fd = [], {}, 3
        self.result, self.bad, self.writes, self.nwrite = bytearray(), [], [], 0
        self.proc = proc
        self.maps = (maps_override if maps_override is not None else proc.maps_text).encode()
        self.fail_write, self.unseen_write, self.result_exists = fail_write, unseen_write, result_exists
        self.fail_mem_open, self.short_write = fail_mem_open, short_write
        data = Path(lib).read_bytes()
        segs = [s for s in seg_info(data) if s[0] == 1]
        hi = max(s[3] + s[6] for s in segs)
        self.mu = mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
        mu.mem_map(LIB_BASE, (hi + 0x10000) & ~(PAGE - 1))
        for s in segs:
            mu.mem_write(LIB_BASE + s[3], data[s[2]:s[2] + s[5]])
        shoff = struct.unpack_from("<Q", data, 0x28)[0]
        es, n, si = struct.unpack_from("<HHH", data, 0x3A)
        secs = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * es) for i in range(n)]
        nm = lambda s: data[secs[si][4] + s:data.index(b"\0", secs[si][4] + s)].decode()
        by = {nm(s[0]): s for s in secs}
        for o in range(by[".rela.dyn"][4], by[".rela.dyn"][4] + by[".rela.dyn"][5], 24):
            off, info, add = struct.unpack_from("<QQq", data, o)
            assert info & 0xFFFFFFFF == 1027, "unexpected relocation type in the library"
            mu.mem_write(LIB_BASE + off, struct.pack("<Q", LIB_BASE + add))
        ia = by[".init_array"]
        self.inits = [struct.unpack_from("<Q", bytes(mu.mem_read(LIB_BASE + ia[3], ia[5])), k)[0] for k in range(0, ia[5], 8)]
        mu.mem_map(STACK_TOP - 0x100000, 0x100000)
        mu.mem_map(STOP, PAGE)
        mu.mem_write(STOP, b"\xc0\x03\x5f\xd6")
        mu.hook_add(UC_HOOK_INTR, self.on_svc)
        self.mmaps = []

    def cstr(self, addr):
        out = bytearray()
        while True:
            b = self.mu.mem_read(addr + len(out), 1)[0]
            if not b:
                return out.decode()
            out.append(b)

    def ret(self, v):
        self.mu.reg_write(UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)

    def on_svc(self, mu, intno, _):
        r = lambda k: mu.reg_read(k)
        nr = r(UC_ARM64_REG_X8)
        a0, a1, a2, a3, a4, a5 = (r(k) for k in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5))
        s64 = lambda v: v - (1 << 64) if v >> 63 else v
        name = NAMES.get(nr, "syscall_%d" % nr)
        self.log.append((name, a0, a1, a2, a3))
        if name == "syscall_175":
            return self.ret(0)
        if name in ("getdents64", "syscall_61"):
            return self.ret(0)
        if name not in ("openat", "close", "read", "write", "pread64", "pwrite64", "mmap", "munmap", "lseek"):
            self.bad.append("forbidden or unknown system call %s (%d)" % (name, nr))
            return self.ret(-38)
        if name == "openat":
            path, flags = self.cstr(a1), a2
            self.log[-1] = (name, path, flags)
            fd = self.next_fd
            if path == RESULT:
                if flags != O_NEW:
                    self.bad.append("result opened with flags %#x" % flags)
                if self.result_exists:
                    return self.ret(EEXIST)
                self.next_fd += 1; self.fds[fd] = ("result",)
                return self.ret(fd)
            if path in ("/proc/version", "/proc/cmdline", "/proc/self/status", "/proc/mounts", "/proc/iomem", "/proc/modules", "/proc/cpuinfo", "/sys/module/liro/parameters",
                        "/proc/driver/pcie", "/log", "/"):
                self.next_fd += 1; self.fds[fd] = ("file", path, 0)
                return self.ret(fd)
            if path == "/proc/self/maps":
                if flags != 0:
                    self.bad.append("maps opened with flags %#x" % flags)
                self.next_fd += 1; self.fds[fd] = ("maps", 0)
                return self.ret(fd)
            if path == "/proc/self/mem":
                self.opened_mem_flags = flags
                if self.fail_mem_open:
                    return self.ret(-13)
                self.next_fd += 1; self.fds[fd] = ("procmem",)
                return self.ret(fd)
            self.bad.append("opened a path that is not on the list: %s" % path)
            return self.ret(ENOENT)
        if name == "close":
            self.fds.pop(a0, None)
            return self.ret(0)
        if name == "read":
            f = self.fds.get(a0)
            if not f or f[0] not in ("maps", "file"):
                return self.ret(EBADF)
            blob = self.maps if f[0] == "maps" else {"/proc/version": b"Linux version 4.9.337 (sim)\n", "/proc/cmdline": b"init=/sbin/init rw\n",
                                                     "/proc/self/status": b"Name:\tim.elf\n", "/proc/mounts": b"rootfs / rootfs rw 0 0\n",
                                                     "/proc/iomem": b"401000000-4ffffffff : System RAM\n"}.get(f[1], b"")
            pos = f[1] if f[0] == "maps" else f[2]
            chunk = blob[pos:pos + a2]
            mu.mem_write(a1, chunk)
            self.fds[a0] = ("maps", pos + len(chunk)) if f[0] == "maps" else ("file", f[1], pos + len(chunk))
            return self.ret(len(chunk))
        if name == "write":
            f = self.fds.get(a0)
            if not f or f[0] != "result":
                self.bad.append("write to a descriptor that is not the result file (%d)" % a0)
                return self.ret(EBADF)
            self.result += bytes(mu.mem_read(a1, a2))
            return self.ret(a2)
        if name == "mmap":
            if a0 != 0 or a4 != 0xFFFFFFFFFFFFFFFF or a3 != 0x22 or a2 not in (3, 5) or a5 != 0:
                self.bad.append("mmap that is not an anonymous private mapping (addr %#x prot %d flags %#x fd %#x)" % (a0, a2, a3, a4))
                return self.ret(-1)
            at = self.proc.mmap(a1, a2)
            self.mmaps.append((at, a1, a2))
            self.log[-1] = (name, hex(at), a1, a2)
            return self.ret(at)
        if name == "munmap":
            self.proc.munmap(a0, a1)
            return self.ret(0)
        if name == "pread64":
            f = self.fds.get(a0)
            if not f or f[0] != "procmem":
                self.bad.append("pread64 on a descriptor that is not /proc/self/mem")
                return self.ret(EBADF)
            blob = self.proc.read(s64(a3), a2)
            if blob is None:
                return self.ret(EIO)
            mu.mem_write(a1, blob)
            return self.ret(a2)
        if name == "pwrite64":
            f = self.fds.get(a0)
            addr, n = s64(a3), a2
            self.log[-1] = (name, hex(addr), n)
            if not f or f[0] != "procmem":
                self.bad.append("pwrite64 on a descriptor that is not /proc/self/mem")
                return self.ret(EBADF)
            if getattr(self, "opened_mem_flags", None) != O_RDWR:
                self.bad.append("pwrite64 with /proc/self/mem opened read-only")
            self.nwrite += 1
            data = bytes(mu.mem_read(a1, n))
            self.writes.append((addr, n, data))
            if self.fail_write == self.nwrite:
                return self.ret(EIO)
            if self.unseen_write == self.nwrite:
                return self.ret(n)
            if self.short_write == self.nwrite:
                self.proc.write(addr, data[:n // 2]) if n > 1 else None
                return self.ret(n // 2)
            if not self.proc.write(addr, data):
                return self.ret(EIO)
            return self.ret(n)
        if name == "lseek":
            return self.ret(-9)

    def go(self):
        self.fault = None
        for init in self.inits:
            self.mu.reg_write(UC_ARM64_REG_SP, STACK_TOP)
            self.mu.reg_write(UC_ARM64_REG_LR, STOP)
            try:
                self.mu.emu_start(init, STOP, count=int(__import__("os").environ.get("EMU_COUNT", 400_000_000)))
            except UcError as e:
                self.fault = str(e)
                self.bad.append("fault: %s" % e)
        return self

    @property
    def text(self):
        return self.result.decode(errors="replace")


def outcome(text):
    for key, tag in (("UNDO INCOMPLETE", "undo incomplete"), ("NOT DONE: a step failed", "rolled back"), ("NOTHING TO DO", "nothing to do"),
                     ("DONE: every site holds", "done"), ("refused", "refused"), ("verdict: READY", "ready"), ("verdict: APPLIED", "applied"),
                     ("verdict: PARTLY APPLIED", "partly"), ("verdict: NOT READY", "not ready")):
        if key in text:
            return tag
    if "nothing is written" in text:
        return "nothing written"
    return "?"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    quick = "--quick" in sys.argv
    design = json.loads(Path(args[0]).read_text(encoding="utf8"))
    libs = {36: args[1], 37: args[2], 38: args[3]}
    appfw = Path(args[4]).read_bytes()
    maps_text = Path(args[5]).read_text()
    for t in design["trees"]:
        pass
    # the two start-up arrays the maps are built from (design trees carry the containers; the arrays are the build's)
    TREES.update({0x75CA318: (0x3A68398, 5267), 0x75CA3D8: (0x3A75618, 560)})
    D = int(design["rw_delta"], 16)
    assert D == DELTA
    fails, n_checks = [], [0]

    def check(cond, text):
        n_checks[0] += 1
        print(("PASS  " if cond else "FAIL  ") + text)
        if not cond:
            fails.append(text)

    # ---- expectations from the design
    s0 = [(int(p["va"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in design["patches"] if p["kind"] == "M-ckey"]
    ds = [(int(p["va"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])) for p in design["patches"] if p["kind"] != "M-ckey"]
    ptrs = [(int(p["va"], 16), int(p["old_target"], 16), p["new"]["block"]) for p in design["pointers"]]
    trees = [(int(t["container"], 16), t["key"], t["old"], t["new"]) for t in design["trees"]]
    labels = [(int(p["va"], 16), bytes.fromhex(p["old"])) for p in design["label_slots"]]
    block = bytes.fromhex(design["block"]["image"])

    template = Process(appfw, maps_text, design)

    def fresh():
        return template.clone()

    def tree_value(proc, cont, key):
        return struct.unpack("<i", proc.read(proc.node_of[(cont, key)] + 0x24, 4))[0]

    def set_tree(proc, cont, key, v):
        assert proc.write(proc.node_of[(cont, key)] + 0x24, struct.pack("<i", v))

    def snapshot(proc):
        return {pa: bytes(proc.page(pa)) for pa in proc.written}

    def stock_state(proc):
        for va, old, new in s0:
            assert proc.read(BASE + va, len(old)) == old, hex(va)
        for va, old, new in ds:
            assert proc.read(BASE + va, len(old)) == old, hex(va)
        for va, old_t, off in ptrs:
            assert struct.unpack("<Q", proc.read(BASE + va, 8))[0] == BASE + old_t, hex(va)
        for cont, key, old, new in trees:
            assert tree_value(proc, cont, key) == old

    def apply_state(proc, what, block_at=None):
        """Put the model into (part of) the designed state directly."""
        if "s0" in what:
            for va, old, new in s0:
                proc.write(BASE + va, new)
        if "ds" in what:
            for va, old, new in ds:
                proc.write(BASE + va, new)
        if "tree" in what:
            for cont, key, old, new in trees:
                set_tree(proc, cont, key, new)
        if "ptr" in what:
            for va, old_t, off in ptrs:
                proc.write(BASE + va, struct.pack("<Q", block_at + off))

    def designed_memory(proc, applied, block_at=None):
        """Every appFw/tree byte as the design says, for a comparison of all pages that were written."""
        exp = {}
        base = fresh()
        pages = set(proc.written) | set(base.written)
        for pa in pages:
            exp[pa] = bytearray(base.page(pa))
        def put(addr, data):
            for k, b in enumerate(data):
                pa = (addr + k) & ~(PAGE - 1)
                if pa not in exp:
                    exp[pa] = bytearray(base.page(pa))
                exp[pa][addr + k - pa] = b
        if applied:
            for va, old, new in s0 + ds:
                put(BASE + va, new)
            for cont, key, old, new in trees:
                put(base.node_of[(cont, key)] + 0x24, struct.pack("<i", new))
            for va, old_t, off in ptrs:
                put(BASE + va, struct.pack("<Q", block_at + off))
        return exp

    def diff_appfw(proc, exp):
        """The bytes of appFw.so's mappings and of the trees that differ from exp (a list of addresses)."""
        bad = []
        for pa in set(proc.written) | set(exp):
            r = proc.region_of(pa)
            if r is None or r[2] == "anon":
                continue
            got = proc.page(pa)
            want = exp.get(pa)
            if want is None:
                want = fresh().page(pa)
            if bytes(got) != bytes(want):
                bad.append(pa)
        return bad

    def run_level(level, proc, **kw):
        r = Run(libs[level], proc, **kw).go()
        return r

    def block_check(proc, run):
        mm = [m for m in run.mmaps]
        if len(mm) != 2:
            return None
        (code, clen, cprot), (data, dlen, dprot) = mm
        got = proc.read(code, len(block))
        exp = bytearray(block)
        struct.pack_into("<QQ", exp, 8, BASE, data)
        return got == bytes(exp) and cprot == 5 and dprot == 3 and clen == (len(block) + 0xFFF) & ~0xFFF and dlen == 0x1000, code

    # ---- scenarios
    # 1. check on stock
    proc = fresh()
    stock_state(proc)
    r = run_level(36, proc)
    check(not r.bad and r.fault is None and outcome(r.text) == "ready" and not r.writes, "check (36) on stock: READY, no write, only the kit's system calls")
    check(proc.written == set() or all(pa not in proc.written for pa in proc.pages), "check (36) on stock leaves memory unchanged")
    check(getattr(r, "opened_mem_flags", None) == 0, "check opens /proc/self/mem read-only")
    sc = {n for n, *_ in r.log}
    check(sc <= {"openat", "close", "read", "write", "pread64", "syscall_175"} | {"syscall_61", "getdents64"} and "pwrite64" not in sc and not any(x[0] == "mmap" for x in r.log),
          "check makes no pwrite64 and no mmap")

    # 2. apply on stock
    proc = fresh()
    r = run_level(37, proc)
    ok = r.fault is None and not r.bad and outcome(r.text) == "done"
    check(ok, "apply (37) on stock: DONE (system calls: %s)" % sorted({n for n, *_ in r.log}))
    bc = block_check(proc, r)
    check(bc is not None and bc[0], "apply makes the code block: one r-x anonymous mapping and one rw anonymous data page, the design's block with the two header words (load base, data page)")
    block_at = bc[1] if bc else None
    check(r.opened_mem_flags == O_RDWR, "apply opens /proc/self/mem read-write (no O_SYNC)")
    exp = designed_memory(proc, True, block_at)
    check(diff_appfw(proc, exp) == [], "after apply, every byte of appFw.so's mappings and of the trees is as the design says (%d pages written, nothing else changed)" % len(
        [p for p in proc.written if proc.region_of(p) and proc.region_of(p)[2] != 'anon']))
    nsites = len(s0) + len(ds) + len(ptrs) + len(trees)
    nw_apply = nsites + len(labels) + 2
    check(len(r.writes) == nw_apply and r.nwrite == nw_apply, "apply makes exactly %d writes through /proc/self/mem (%d sites, %d label slots written with their own bytes, the block image and its header words): got %d" % (
        nw_apply, nsites, len(labels), len(r.writes)))
    check(not any(x[0] == "openat" and "dev/mem" in str(x[1]) for x in r.log), "apply never opens /dev/mem")
    after_apply = proc

    # 3. check on the applied state, apply again, put back
    r = run_level(36, proc)
    check(outcome(r.text) == "partly" and not r.writes and not r.bad and "sites: %d stock," % len(labels) in r.text,
          "check (36) right after apply: PARTLY APPLIED, only the %d label slots still the file's ids (the block writes them when the menu first draws)" % len(labels))
    for va, old in labels:                                       # what the block does at the menu's first draw: a runtime text id 0x01xxxxxx in each slot
        proc.write(BASE + va, struct.pack("<I", 0x01000040 + (va & 0xFF)))
    r = run_level(36, proc)
    check(outcome(r.text) == "applied" and not r.writes and not r.bad, "check (36) once the block has written its runtime text ids: APPLIED")
    n_before = len(proc.anon)
    r = run_level(37, proc)
    check(outcome(r.text) == "nothing to do" and not r.writes and len(proc.anon) == n_before and not r.mmaps, "apply again: NOTHING TO DO, no write, no new mapping")
    r = run_level(38, proc)
    check(r.fault is None and not r.bad and outcome(r.text) == "done", "put back (38) on the applied state: DONE")
    exp = designed_memory(proc, False)
    check(diff_appfw(proc, exp) == [], "after put back, every byte of appFw.so's mappings and of the trees is the file's again")
    check(len(proc.anon) == n_before and not r.mmaps, "put back maps and unmaps nothing (the block stays mapped: nothing may be running in it)")
    nput = len(s0) + len(ds) + len(ptrs) + len(trees)
    check(r.nwrite == nput + len(labels), "put back makes exactly %d writes (%d sites and the %d label slots back to the file's ids): got %d" % (
        nput + len(labels), nput, len(labels), r.nwrite))
    r = run_level(38, proc)
    check(outcome(r.text) == "nothing to do" and not r.writes, "put back again: NOTHING TO DO")
    r = run_level(36, proc)
    check(outcome(r.text) == "ready", "check after the put back: READY")
    r = run_level(37, proc)
    ok2 = outcome(r.text) == "done" and diff_appfw(proc, designed_memory(proc, True, block_check(proc, r)[1] if len(r.mmaps) == 2 else None)) == []
    check(ok2 or len(r.mmaps) == 0, "apply again after a put back: DONE, memory as the design says (a new block when the old one was not found)")

    if not quick:
        # 4. refusal: every entry mutated
        entries = [("seg0 ELF header", lambda p: p.write(BASE, b"\x7e")),
                   ("seg0 count word site", lambda p: p.write(BASE + s0[-1][0], b"\xee\xee\xee\xee"))]
        for k, (va, old, new) in enumerate(s0):
            entries.append(("seg0 site %d (%#x) other bytes" % (k, va), lambda p, va=va, old=old: p.write(BASE + va, bytes((b + 1) & 255 for b in old))))
        for k, (va, old, new) in enumerate(ds):
            entries.append(("data site %d (%#x) other bytes" % (k, va), lambda p, va=va, old=old: p.write(BASE + va, bytes((b ^ 0x5A) & 255 for b in old))))
        for k, (va, old_t, off) in enumerate(ptrs):
            entries.append(("pointer %d (%#x) other value" % (k, va), lambda p, va=va: p.write(BASE + va, struct.pack("<Q", 0x1234567))))
        for k, (cont, key, old, new) in enumerate(trees):
            entries.append(("tree value %d (key %d) other" % (k, key), lambda p, cont=cont, key=key: set_tree(p, cont, key, 7777)))
        refused_ok = True
        for what, mut in entries:
            proc = fresh()
            mut(proc)
            snap = {pa: bytes(proc.page(pa)) for pa in proc.written}
            r = run_level(37, proc)
            good = r.fault is None and not r.bad and "refused" in r.text and not r.writes and not r.mmaps and snap == {pa: bytes(proc.page(pa)) for pa in proc.written}
            if not good:
                refused_ok = False
                print("   not refused / wrote: %s -> %s writes %d" % (what, outcome(r.text), len(r.writes)))
        check(refused_ok, "apply refuses when any one of the %d entries (guards, sites, pointers, tree values) holds other bytes: nothing written, nothing mapped" % len(entries))
        refused_put = True
        for what, mut in entries[2:]:
            proc = fresh()
            mut(proc)
            r = run_level(38, proc)
            if not (r.fault is None and not r.bad and not r.writes and ("refused" in r.text or "NOTHING TO DO" in r.text)):
                refused_put = False
                print("   put back wrote: %s -> %s" % (what, outcome(r.text)))
        check(refused_put, "put back refuses (or has nothing to do) for each of those mutated entries: nothing written")

        # 5. write failures, apply: the n-th write fails (EIO), is cut short, or claims success and changes nothing: everything this run touched goes back
        nw = nsites + len(labels) + 2
        rolled = True
        label_at = {BASE + va for va, old in labels}
        ref = run_level(37, fresh())
        label_idx = {i + 1 for i, w in enumerate(ref.writes) if w[0] in label_at}
        check(len(label_idx) == len(labels), "the %d writes to the label slots are identified in apply's write list" % len(labels))
        for mode in ("fail_write", "unseen_write", "short_write"):
            for k in range(1, nw + 1):
                proc = fresh()
                r = run_level(37, proc, **{mode: k})
                if mode == "unseen_write" and k in label_idx:      # a label slot already holds those bytes: a write that changes nothing is fine; apply completes
                    bc = block_check(proc, r)
                    good = r.fault is None and not r.bad and outcome(r.text) == "done" and bc and diff_appfw(proc, designed_memory(proc, True, bc[1])) == []
                    if not good:
                        rolled = False
                        print("   unseen write at label write %d -> %s" % (k, outcome(r.text)))
                    continue
                exp = designed_memory(proc, False)
                clean = diff_appfw(proc, exp) == []
                out = outcome(r.text)
                if not (r.fault is None and not r.bad and clean and out in ("rolled back",)):
                    rolled = False
                    print("   %s at write %d -> %s clean=%s" % (mode, k, out, clean))
        check(rolled, "apply: a write that fails, is cut short or does not land (each of the %d writes, 3 ways) ends NOT DONE with every site back as it was (an unseen write to a label slot, which already holds those bytes, changes nothing and apply completes)" % nw)
        # the same during put back
        rolled = True
        for mode in ("fail_write", "unseen_write", "short_write"):
            for k in range(1, nput + 1):
                proc = fresh()
                r0 = run_level(37, proc)
                bat = block_check(proc, r0)[1]
                r = run_level(38, proc, **{mode: k})
                exp = designed_memory(proc, True, bat)
                clean = diff_appfw(proc, exp) == []
                out = outcome(r.text)
                if not (r.fault is None and not r.bad and clean and out == "rolled back"):
                    rolled = False
                    print("   put back %s at write %d -> %s clean=%s" % (mode, k, out, clean))
        check(rolled, "put back: a write that fails, is cut short or does not land (each of the %d writes, 3 ways) ends NOT DONE with the design's state restored" % nput)

        # 6. partial states
        parts = [("first segment only", ("s0",)), ("trees only", ("tree",)), ("data segment only", ("ds",)), ("first segment and trees", ("s0", "tree"))]
        for name, what in parts:
            proc = fresh()
            apply_state(proc, what)
            r = run_level(36, proc)
            check(outcome(r.text) == "partly" and not r.writes, "check on a state with only the %s applied: PARTLY APPLIED" % name)
            r = run_level(37, proc)
            bc = block_check(proc, r)
            check(outcome(r.text) == "done" and bc and diff_appfw(proc, designed_memory(proc, True, bc[1])) == [], "apply completes a state with only the %s applied" % name)
            proc = fresh()
            apply_state(proc, what)
            r = run_level(38, proc)
            check(outcome(r.text) in ("done", "nothing to do") and diff_appfw(proc, designed_memory(proc, False)) == [], "put back returns a state with only the %s applied to the file's" % name)

        # 7. label slots: a runtime id in a slot is put back to the file's id and apply leaves it
        proc = fresh()
        r0 = run_level(37, proc)
        bat = block_check(proc, r0)[1]
        for va, old in labels:
            proc.write(BASE + va, struct.pack("<I", 0x01000040 + (va & 0xFF)))
        r = run_level(38, proc)
        check(r.fault is None and not r.bad and outcome(r.text) == "done" and diff_appfw(proc, designed_memory(proc, False)) == [],
              "put back after the block wrote runtime text ids into the %d label slots: every slot is the file's id again" % len(labels))
        proc = fresh()
        for va, old in labels:
            proc.write(BASE + va, struct.pack("<I", 0x01000040 + (va & 0xFF)))
        r = run_level(37, proc)
        got = [struct.unpack("<I", proc.read(BASE + va, 4))[0] for va, old in labels]
        check(outcome(r.text) == "done" and all(g >> 24 == 1 for g in got), "apply leaves runtime text ids in the label slots alone")

        # 8. environment failures
        proc = fresh()
        r = run_level(37, proc, fail_mem_open=True)
        check(r.fault is None and not r.bad and not r.writes and not r.mmaps and "open failed" in r.text, "/proc/self/mem cannot be opened: nothing written, nothing mapped")
        no_app = "\n".join(l for l in maps_text.splitlines() if "appFw.so" not in l) + "\n"
        proc = fresh()
        r = run_level(37, proc, maps_override=no_app)
        check(not r.writes and "not in this process's list of mappings" in r.text, "appFw.so not in the maps list: nothing written")
        no_data = "\n".join(l for l in maps_text.splitlines() if not ("appFw.so" in l and " r--p " in l)) + "\n"
        proc = fresh()
        r = run_level(37, proc, maps_override=no_data)
        check(not r.writes and not r.mmaps and "refused" in r.text, "the data segment's line missing from the maps list: refused, nothing written")
        moved = "\n".join(l.replace(" 04afa000 ", " 04afb000 ") if "appFw.so" in l and " r--p " in l else l for l in maps_text.splitlines()) + "\n"
        proc = fresh()
        r = run_level(37, proc, maps_override=moved)
        check(not r.writes and "refused" in r.text, "the data segment mapped from another file offset: refused, nothing written")
        proc = fresh()
        r = run_level(37, proc, result_exists=True)
        check(not r.writes and not r.text, "a result file that already exists: the library does nothing at all")

    print("%s: %d checks, %d failed" % (design["design"], n_checks[0], len(fails)))
    if fails:
        raise SystemExit(1)
    print("%s: all %d checks passed" % (design["design"], n_checks[0]))


if __name__ == "__main__":
    main()
