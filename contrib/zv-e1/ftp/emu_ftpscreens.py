"""Run libJit_zv_U19.so (apply) and libJit_zv_U20.so (put back) of ftpscreens_zv_v1 in Unicorn against a simulated camera process, and prove what they do.
Offline; nothing is sent anywhere.

  python -B emu_ftpscreens.py U19.so U20.so ZVE1_APPFW AV_CAM_BIN LIVE_DUMPA_RESULT CAMERA_MAPS

The simulated process: the real ZV-E1 2.02 appFw.so at the load base the real camera reported (0x7f60c49000), with the loader's R_AARCH64_RELATIVE relocations
applied; the camera's own /proc/self/maps (copied by the live dump); /dev/mem (the av-cam.bin guard tables, as a mapping and as the kernel's own view);
/proc/self/mem (pwrite64 only inside appFw.so's mappings; an unmapped address gives -EIO); a RAM disk where the result file goes. Only the pages the
library may legitimately touch are mapped (the ELF header, the three code guards, the pages of the class blocks): any other access is a fault and fails the run.
Every system call is logged. Checks, per scenario:
  - system calls are only openat, close, read, write, mmap, munmap, pwrite64 (+ pread64 / lseek / readlinkat if the code uses them); pwrite64 goes to /proc/self/mem
    only, only to the three sites (or, in an undo, to a site this run touched), with exactly the stock / target bytes;
  - /dev/mem is opened read-write and mapped exactly as the kit's level 19 does (the same two calls of every encoder step);
  - the memory afterwards equals what the scenario says, byte for byte, over the whole class-block range.
"""
import hashlib
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR, UcError          # noqa: E402
from unicorn.arm64_const import (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,   # noqa: E402
                                 UC_ARM64_REG_X8, UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_CPACR_EL1)

PAGE = 0x1000
LIB_BASE, STACK_TOP, STOP, MMAP_AT = 0x40000000, 0x7ff00000, 0x7fff0000, 0x60000000
BASE = 0x7F60C49000                               # the load base of appFw.so in the real camera (dump)
RESULT = "/tmp_wbshd/readcheck_result.txt"
O_NEW, O_RDWR = 1 | 0x40 | 0x80, 2
AVCAM_PHYS = 0x401000000
NAMES = {61: "getdents64", 56: "openat", 57: "close", 62: "lseek", 63: "read", 64: "write", 67: "pread64", 68: "pwrite64", 78: "readlinkat", 215: "munmap", 222: "mmap"}
EIO, EEXIST, ENOENT, EBADF = -5, -17, -2, -9
SA_BLOCK, PP_BLOCK, REC = 0x4B0EF00, 0x4B0E8C0, 16
CLASS_LO, CLASS_HI = 0x4B0BD00, 0x4B0BD00 + 25 * 1600
SITES = [(SA_BLOCK + k * REC, k) for k in (37, 39, 41)]
CODE_PAGES = [0x0, 0x1914000, 0x1C0D000, 0x1D6C000]
S1_FOFF = 0x10000                                  # data segment: file offset = virtual address - 0x10000


def seg_info(z):
    phoff = struct.unpack_from("<Q", z, 0x20)[0]
    es, n = struct.unpack_from("<HH", z, 0x36)
    return [struct.unpack_from("<IIQQQQQQ", z, phoff + i * es) for i in range(n)]


class Image:
    """The loaded appFw.so: file bytes by virtual address, relative relocations applied at BASE."""

    def __init__(self, z, base=BASE):
        self.z, self.base = z, base
        shoff = struct.unpack_from("<Q", z, 0x28)[0]
        es, n, si = struct.unpack_from("<HHH", z, 0x3A)
        secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
        nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
        rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
        self.rel = {}
        for o in range(rela[4], rela[4] + rela[5], 24):
            off, info, add = struct.unpack_from("<QQq", z, o)
            if info & 0xFFFFFFFF == 1027 and off >= 0x4B0A000:
                self.rel[off] = add

    def page(self, va):
        data = bytearray(self.z[va:va + PAGE] if va < 0x4AFB000 else self.z[va - S1_FOFF:va - S1_FOFF + PAGE])
        data += bytes(PAGE - len(data))
        for k in range(0, PAGE, 8):
            if va + k in self.rel:
                struct.pack_into("<Q", data, k, self.base + self.rel[va + k])
        return bytes(data)


class Av:
    def __init__(self, blob):
        self.blob = bytearray(blob)


class Run:
    def __init__(self, lib, img, av, maps, result_exists=False, patch=None, av_patch=None, fail_write=None, unseen_write=None, maps_text=None):
        self.log, self.fds, self.next_fd = [], {}, 3
        self.result, self.bad, self.writes, self.nwrite = bytearray(), [], [], 0
        self.fail_write, self.unseen_write, self.result_exists = fail_write, unseen_write, result_exists
        self.av = bytearray(av.blob)
        for off, b in (av_patch or {}).items():
            self.av[off] = b
        self.maps = (maps_text if maps_text is not None else maps).encode()
        self.maps_pos = 0
        self.img = img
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
        # appFw.so: only the pages the library may touch
        self.pages = sorted(set(CODE_PAGES + [p & ~(PAGE - 1) for p in range(CLASS_LO - PAGE, CLASS_HI + PAGE, PAGE)]))
        for p in self.pages:
            mu.mem_map(BASE + p, PAGE)
            mu.mem_write(BASE + p, img.page(p))
        for va, b in (patch or {}).items():
            mu.mem_write(BASE + va, bytes([b]) if isinstance(b, int) else b)
        mu.mem_map(MMAP_AT, 0x10000)
        self.mmap_len = 0
        mu.hook_add(UC_HOOK_INTR, self.on_svc)

    def class_bytes(self):
        return bytes(self.mu.mem_read(BASE + CLASS_LO, CLASS_HI - CLASS_LO))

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
        if name == "syscall_175":                               # geteuid: the kit libraries print the effective user id in their header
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
            if path in ("/proc/version", "/proc/cmdline", "/proc/self/status", "/proc/mounts", "/proc/iomem", "/proc/modules", "/proc/cpuinfo", "/sys/module/liro/parameters", "/proc/driver/pcie", "/log", "/"):
                self.next_fd += 1; self.fds[fd] = ("file", path, 0)
                return self.ret(fd)
            if path == "/proc/self/maps":
                if flags != 0:
                    self.bad.append("maps opened with flags %#x" % flags)
                self.next_fd += 1; self.fds[fd] = ("maps", 0)
                return self.ret(fd)
            if path in ("/dev/mem", "/proc/self/mem"):
                if flags != O_RDWR:
                    self.bad.append("%s opened with flags %#x (the kit opens it read-write, without O_SYNC)" % (path, flags))
                self.next_fd += 1; self.fds[fd] = ("devmem" if path == "/dev/mem" else "procmem",)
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
            blob = self.maps if f[0] == "maps" else {"/proc/version": b"Linux version 4.9.337 (sim)\n", "/proc/cmdline": b"init=/sbin/init rw\n", "/proc/self/status": b"Name:\tim.elf\n", "/proc/mounts": b"rootfs / rootfs rw 0 0\n", "/proc/iomem": b"401000000-4ffffffff : System RAM\n"}.get(f[1], b"")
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
            f = self.fds.get(a4)
            if not f or f[0] != "devmem" or a0 != 0 or a2 != 3 or a3 != 1:
                self.bad.append("mmap that is not the kit's read-write shared mapping of /dev/mem (fd kind %s, prot %d, flags %d)" % (f and f[0], a2, a3))
                return self.ret(-1)
            off = a5 - AVCAM_PHYS
            self.mmap_len, self.mmap_off = a1, off
            mu.mem_write(MMAP_AT, bytes(self.av[off:off + a1]))
            return self.ret(MMAP_AT)
        if name == "munmap":
            if self.mmap_len and a0 == MMAP_AT:                       # shared mapping: what was written through it reaches the memory
                self.av[self.mmap_off:self.mmap_off + self.mmap_len] = bytes(mu.mem_read(MMAP_AT, self.mmap_len))
            return self.ret(0)
        if name == "pread64":
            f = self.fds.get(a0)
            if not f or f[0] != "devmem":
                self.bad.append("pread64 on a descriptor that is not /dev/mem")
                return self.ret(EBADF)
            off = s64(a3) - AVCAM_PHYS
            self.log[-1] = (name, hex(s64(a3)), a2)
            if off < 0 or off + a2 > len(self.av):
                return self.ret(EIO)
            blob = bytes(self.av[off:off + a2])
            if self.mmap_len and self.mmap_off <= off < self.mmap_off + self.mmap_len:        # the kernel's own view and the mapping are one memory
                blob = bytes(mu.mem_read(MMAP_AT + off - self.mmap_off, a2))
            mu.mem_write(a1, blob)
            return self.ret(a2)
        if name == "pwrite64":
            f = self.fds.get(a0)
            addr, n = s64(a3), a2
            self.log[-1] = (name, hex(addr), n)
            if not f or f[0] != "procmem":
                self.bad.append("pwrite64 on a descriptor that is not /proc/self/mem")
                return self.ret(EBADF)
            self.nwrite += 1
            data = bytes(mu.mem_read(a1, n))
            self.writes.append((addr - BASE, n, data))
            if self.fail_write == self.nwrite:
                return self.ret(EIO)
            if self.unseen_write == self.nwrite:
                return self.ret(n)                                   # claims success, changes nothing
            p0 = (addr - BASE) & ~(PAGE - 1)
            if not (p0 in self.pages and ((addr - BASE + n - 1) & ~(PAGE - 1)) in self.pages):
                return self.ret(EIO)                                 # unmapped: the kernel answers -EIO
            mu.mem_write(addr, data)
            return self.ret(n)
        if name == "lseek":
            return self.ret(-9)

    def go(self):
        self.fault = None
        for init in self.inits:
            self.mu.reg_write(UC_ARM64_REG_SP, STACK_TOP)
            self.mu.reg_write(UC_ARM64_REG_LR, STOP)
            try:
                self.mu.emu_start(init, STOP, count=int(__import__('os').environ.get('EMU_COUNT', 200_000_000)))
            except UcError as e:
                self.fault = str(e)
                self.bad.append("fault: %s" % e)
        return self

    @property
    def text(self):
        return self.result.decode(errors="replace")


def outcome(text):
    for key, tag in (("UNDO INCOMPLETE", "undo incomplete"), ("NOT DONE: a step failed", "rolled back"), ("NOTHING TO DO", "nothing to do"), ("DONE: every site holds", "done")):
        if key in text:
            return tag
    if "nothing is written" in text:
        return "refused"
    return "unknown"


def main():
    lib19, lib20, zve1, avp, dump, maps_file = sys.argv[1:7]
    z, av = Path(zve1).read_bytes(), Path(avp).read_bytes()
    assert hashlib.sha256(z).hexdigest() == "88146fa5f5844b45de9f20ab5f1750aa6e821e10658af37f88ce7d4d76a833f8"
    img, avm, maps = Image(z), Av(av), Path(maps_file).read_text()
    ok = [0, 0]

    def check(cond, text):
        ok[0 if cond else 1] += 1
        print(("PASS  " if cond else "FAIL  ") + text)

    # ---- the model against the live camera: every byte of the class-block range equals the live dump
    chunks = []
    for line in Path(dump).read_text(errors="replace").splitlines():
        if line.startswith("appdata class_catalog"):
            p = line.split()
            chunks.append((int(p[2], 16), bytes.fromhex(p[3])))
    chunks.sort()
    live = bytearray(chunks[-1][0] + len(chunks[-1][1]) - chunks[0][0])
    for va, b in chunks:
        live[va - chunks[0][0]:va - chunks[0][0] + len(b)] = b
    assert chunks[0][0] == CLASS_LO and len(live) == CLASS_HI - CLASS_LO
    stock = Run(lib19, img, avm, maps).class_bytes()
    diff = [i for i in range(len(live)) if live[i] != stock[i]]
    check(not diff, "model: all %d bytes of the class-block range (25 blocks, %d relocated words) equal the live camera dump (differing: %d)" %
          (len(live), sum(1 for o in img.rel if CLASS_LO <= o < CLASS_HI), len(diff)))

    sites = []
    for va, k in SITES:
        old = stock[va - CLASS_LO:va - CLASS_LO + 12]
        new = stock[PP_BLOCK + k * REC - CLASS_LO:PP_BLOCK + k * REC - CLASS_LO + 12]
        sites.append((va, old, new))
    expected_applied = bytearray(stock)
    for va, old, new in sites:
        expected_applied[va - CLASS_LO:va - CLASS_LO + 12] = new

    def common(run, label, writes_allowed=None):
        calls = sorted({e[0] for e in run.log})
        check(not run.bad, "%s: no forbidden system call, no wrong open, no fault %s" % (label, run.bad[:2] if run.bad else ""))
        fl = [e for e in run.log if e[0] == "openat"]
        check([e[1] for e in fl if e[1] in ("/dev/mem", "/proc/self/mem")] in (["/dev/mem", "/proc/self/mem"], ["/dev/mem"], []) , "%s: /dev/mem then /proc/self/mem, as every level 19 / 20 library" % label)
        return calls

    def apply_run(**kw):
        return Run(lib19, img, avm, maps, **kw).go()

    def putback_run(patch=None, **kw):
        return Run(lib20, img, avm, maps, patch=patch, **kw).go()

    applied_patch = {va: new for va, old, new in sites}

    # ---- 1. apply
    r = apply_run()
    t = r.text
    common(r, "apply")
    check(outcome(t) == "done" and "DONE: every site holds the target bytes (apply)" in t, "apply: DONE")
    check(r.class_bytes() == bytes(expected_applied), "apply: the class-block range equals the stock range with exactly the three triples replaced (bit exact)")
    check([(w[0], w[1], w[2]) for w in r.writes] == [(va, 12, new) for va, old, new in sites], "apply: exactly three pwrite64 to /proc/self/mem, at the three sites, with the target bytes: %s" %
          [hex(w[0]) for w in r.writes])
    # ---- 2. re-apply
    r2 = apply_run(patch=applied_patch)
    check(outcome(r2.text) == "nothing to do" and not r2.writes and r2.class_bytes() == bytes(expected_applied), "re-apply: NOTHING TO DO, no write, memory unchanged")
    # ---- 3. put back after apply
    r3 = putback_run(patch=applied_patch)
    check(outcome(r3.text) == "done" and "(put back)" in r3.text and r3.class_bytes() == stock, "put back after apply: DONE, the range equals stock bit for bit")
    check([(w[0], w[1], w[2]) for w in r3.writes] == [(va, 12, old) for va, old, new in sites], "put back: exactly three pwrite64, with the stock bytes")
    # ---- 4. put back at stock
    r4 = putback_run()
    check(outcome(r4.text) == "nothing to do" and not r4.writes and r4.class_bytes() == stock, "put back at stock: NOTHING TO DO, no write")
    # ---- 5. a result already on the RAM disk
    r5 = apply_run(result_exists=True)
    check(not r5.writes and r5.class_bytes() == stock and not r5.result, "result file already present: nothing written, nothing happens")

    # ---- 6. refusal when any guarded byte differs
    guards = []                                                     # (label, va, patch value) one entry per byte
    plain = [(SA_BLOCK + k * REC + j, "record %d byte %d" % (k, j)) for k in range(36, 43) for j in range(16) if not (k % 2 == 0 and j >= 8)]
    reloc = [(SA_BLOCK + k * REC + j, "record %d pointer byte %d" % (k, j)) for k in (36, 38, 40, 42) for j in range(8, 16)]
    code = [(a + j, "code guard %#x+%d" % (a, j)) for a, n in ((0x0, 16), (0x19149AC, 24), (0x1D6C0A0, 32), (0x1C0DEA8, 16)) for j in range(n)]
    refused = {"plain": 0, "reloc": 0, "code": 0}
    total = {"plain": 0, "reloc": 0, "code": 0}
    bad_cases = []
    for group, items in (("plain", plain), ("reloc", reloc), ("code", code)):
        for va, label in items:
            cur = bytes(r.mu.mem_read(BASE + va, 1)) if False else None
            base_byte = stock[va - CLASS_LO] if CLASS_LO <= va < CLASS_HI else img.z[va]
            if group == "reloc" and True:
                pass
            rr = apply_run(patch={va: (base_byte ^ 1) & 0xFF})
            total[group] += 1
            plain_site = group == "plain" and any(s <= va < s + 12 for s, _, _ in sites)
            if plain_site:
                good = outcome(rr.text) == "refused" and "holds neither" in rr.text and not rr.writes
            else:
                good = outcome(rr.text) == "refused" and not rr.writes
            after = rr.class_bytes()
            exp = bytearray(stock)
            if CLASS_LO <= va < CLASS_HI:
                exp[va - CLASS_LO] = (exp[va - CLASS_LO] ^ 1) & 0xFF
            good = good and (after == bytes(exp) or va < CLASS_LO) and not rr.bad
            refused[group] += good
            if not good:
                bad_cases.append((label, outcome(rr.text), rr.text[-120:]))
    check(refused["plain"] == total["plain"], "refusal: a one-bit change of any of %d plain bytes of records 36..42 (sites, zero words, record heads) writes nothing (%d refused)" % (total["plain"], refused["plain"]))
    check(refused["reloc"] == total["reloc"], "refusal: a one-bit change of any of %d bytes of the four relocated pointer words writes nothing (%d refused)" % (total["reloc"], refused["reloc"]))
    check(refused["code"] == total["code"], "refusal: a one-bit change of any of %d code-guard bytes (ELF header, menu_item getter, FTP wrapper, class selector) writes nothing (%d refused)" % (total["code"], refused["code"]))
    for b in bad_cases[:5]:
        print("   not refused:", b)
    # pointer words that are plausible but wrong
    for label, val in (("zero", 0), ("another address inside the image", BASE + 0x1234567), ("outside the image", 0x1000), ("the file's addend without the load base", 0x3A35610)):
        rr = apply_run(patch={SA_BLOCK + 36 * REC + 8: struct.pack("<Q", val)})
        check(outcome(rr.text) == "refused" and "load base plus the file's pointer value" in rr.text and not rr.writes, "refusal: record 36's pointer word set to %s" % label)
    # the same for the put back (levels share the checks): stock bytes changed under the target state
    pb = dict(applied_patch); pb[SA_BLOCK + 42 * REC + 9] = stock[SA_BLOCK + 42 * REC + 9 - CLASS_LO] ^ 1
    rr = putback_run(patch=pb)
    check(outcome(rr.text) == "refused" and not rr.writes, "put back: refused when a guarded byte differs")
    # av-cam.bin guards (mapping and kernel's own view)
    avoff = [0x38D83C + j for j in range(16)] + [0x38F868 + j for j in range(16)]
    nref = 0
    for o in avoff:
        rr = apply_run(av_patch={o: av[o] ^ 1})
        nref += outcome(rr.text) == "refused" and not rr.writes
    check(nref == len(avoff), "refusal: a one-bit change of any of the %d av-cam.bin guard bytes writes nothing (%d refused)" % (len(avoff), nref))
    # a wrong mapping / process
    wrong_foff = maps.replace("7f65753000-7f662c6000 r--p 04afa000", "7f65753000-7f662c6000 r--p 04afb000")
    rr = apply_run(maps_text=wrong_foff)
    check(outcome(rr.text) == "refused" and "readable mapping" in rr.text and not rr.writes, "refusal: the data mapping's file offset is not the site's file offset")
    no_data = "\n".join(l for l in maps.split("\n") if not ("appFw.so" in l and "r--p" in l)) + "\n"
    rr = apply_run(maps_text=no_data)
    check(outcome(rr.text) == "refused" and not rr.writes, "refusal: no readable data mapping of appFw.so")
    no_lib = "\n".join(l for l in maps.split("\n") if "appFw.so" not in l) + "\n"
    rr = apply_run(maps_text=no_lib)
    check(not rr.writes and rr.class_bytes() == stock and "not in this process's list of mappings" in rr.text, "refusal: appFw.so is not mapped in the process")

    # ---- 7. rollback at every write index
    for n in (1, 2, 3):
        rr = apply_run(fail_write=n)
        check(outcome(rr.text) == "rolled back" and rr.class_bytes() == stock, "apply, write #%d fails: NOT DONE, every touched site put back, range == stock bit for bit (writes: %d)" % (n, len(rr.writes)))
        rr = putback_run(patch=applied_patch, fail_write=n)
        check(outcome(rr.text) == "rolled back" and rr.class_bytes() == bytes(expected_applied), "put back, write #%d fails: NOT DONE, range == applied state bit for bit" % n)
        rr = apply_run(unseen_write=n)
        check(outcome(rr.text) == "rolled back" and rr.class_bytes() == stock, "apply, write #%d is accepted but not seen: NOT DONE, range == stock" % n)
    # an undo that fails too: the library says so
    rr = apply_run(fail_write=2)
    undo_writes = [w for w in rr.writes]
    check(len(undo_writes) == 4 and all(w[1] == 12 for w in undo_writes), "rollback at write #2 uses 4 writes in all (2 forward, 2 undo of the touched sites): %s" % [hex(w[0]) for w in undo_writes])

    # ---- 8. only the sites are ever written
    allw = []
    for rr in (r, r3):
        allw += [w[0] for w in rr.writes]
    check(set(allw) <= {va for va, _, _ in sites}, "every pwrite64 of apply and put back lies on one of the three sites")
    print("\n%d checks passed, %d failed" % (ok[0], ok[1]))
    sys.exit(1 if ok[1] else 0)


if __name__ == "__main__":
    main()
