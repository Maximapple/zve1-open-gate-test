"""Offline test of libJit_zv_X21.so vs libJit_zv_check.so in Unicorn."""
import os
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_FETCH_UNMAPPED
from unicorn.arm64_const import *  # noqa: F403

HERE = Path(__file__).resolve().parent
SDB = HERE.parent
KIT = SDB.parent
CODE, STACK, HEAP = 0x400000, 0x70000000, 0x80000000
APP = {"/libmpr.so": 0x7F5CF00000, "/libsencore.so": 0x7F60000000, "/libJiritsu.so": 0x7F61000000}
LIBSIZE = 0x2CE000
RESULT = "/tmp_wbshd/readcheck_result.txt"
IMPORT = 0x1000


def tables():
    src = HERE / "dump_tables.c"
    if not src.is_file():
        src.write_text(
            '#include <stdio.h>\n'
            'typedef unsigned char u8;\ntypedef unsigned int u32;\ntypedef unsigned long u64;\n'
            '#include "stock_preflight.h"\n#include "zv_expected.h"\n'
            'static void hex(const u8 *b, u32 n) { for (u32 i = 0; i < n; i++) printf("%02x", b[i]); }\n'
            'int main(void) {\n'
            '    printf("id_files\\n");\n'
            '    for (u64 i = 0; i < sizeof id_files / sizeof id_files[0]; i++) { printf(" %s ", id_files[i].name); hex(id_files[i].sha256, 32); printf("\\n"); }\n'
            '    printf("lm_sites\\n");\n'
            '    for (u64 i = 0; i < sizeof lm_sites / sizeof lm_sites[0]; i++) { printf(" %lx %x ", lm_sites[i].offset, lm_sites[i].length); hex(lm_sites[i].stock, lm_sites[i].length); printf(" "); hex(lm_sites[i].target, lm_sites[i].length); printf("\\n"); }\n'
            '    printf("cp_sites\\n");\n'
            '    for (u64 i = 0; i < sizeof cp_sites / sizeof cp_sites[0]; i++) printf(" %s\\n", cp_sites[i].name);\n'
            '    return 0;\n'
            '}\n',
            encoding="utf8",
        )
    exe = HERE / "out" / "dump_tables"
    exe.parent.mkdir(exist_ok=True)
    if not exe.is_file():
        subprocess.run([os.environ.get("CC", "clang"), "-w", "-I", str(KIT), "-o", str(exe), str(src)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    t, cur = {"id_files": [], "cp_sites": [], "lm_sites": []}, None
    for line in out.splitlines():
        if not line.startswith(" "):
            cur = line if line in t else None
            continue
        p = line.split()
        if cur == "id_files":
            t[cur].append((p[0], bytes.fromhex(p[1])))
        elif cur == "lm_sites":
            t[cur].append({"offset": int(p[0], 16), "length": int(p[1], 16), "stock": bytes.fromhex(p[2]), "target": bytes.fromhex(p[3])})
        elif cur == "cp_sites":
            t[cur].append(p[0])
    return t


class Camera:
    def __init__(self, t, applied=False, apps=(543,)):
        self.apps = list(apps)
        self.libs = {n: b"\x5a" + bytes(4095) for n, _ in t["id_files"]}
        lm = bytearray(LIBSIZE)
        for e in t["lm_sites"]:
            lm[e["offset"]:e["offset"] + e["length"]] = e["target"] if applied else e["stock"]
        self.app_lm = bytes(lm)
        self.written = {}

    def maps(self, who):
        libs = APP if who == "app" else {}
        return b"".join(b"%x-%x r-xp 00000000 b3:0f 100 /usr/lib%s\n" % (b, b + LIBSIZE, n.encode()) for n, b in libs.items())

    def app_read(self, addr, n):
        for name, b in APP.items():
            if b <= addr < b + (LIBSIZE if name == "/libmpr.so" else 0x1000):
                data = self.app_lm if name == "/libmpr.so" else self.libs[name]
                off = addr - b
                return data[off:off + n]
        return None


class Run:
    STUB = 0x300000

    def __init__(self, lib, cam, self_has_lm=False, self_is_app=False):
        self.lib, self.cam, self.self_has_lm, self.self_is_app = lib, cam, self_has_lm, self_is_app
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.uc.mem_map(0, 0x400000)
        self.uc.mem_map(0x400000, 0x200000)
        self.uc.mem_map(STACK, 0x100000)
        self.uc.mem_map(HEAP, 0x4000000)
        self.uc.mem_map(APP["/libmpr.so"], (LIBSIZE + 0xFFF) & ~0xFFF)
        self.uc.mem_write(APP["/libmpr.so"], cam.app_lm[:(LIBSIZE + 0xFFF) & ~0xFFF])
        for nm in ("/libsencore.so", "/libJiritsu.so"):
            self.uc.mem_map(APP[nm], 0x1000)
            self.uc.mem_write(APP[nm], cam.libs[nm])
        self.load(lib)
        self.fds, self.next_fd, self.out, self.wrote, self.maps_made = {}, 3, bytearray(), [], []
        self.uc.hook_add(UC_HOOK_INTR, self.syscall)
        self.patch_imports()
        self.uc.hook_add(UC_HOOK_MEM_FETCH_UNMAPPED, self.import_call, None, IMPORT, IMPORT + 8, None)

    def patch_imports(self):
        lib = self.lib
        e_phoff, = struct.unpack_from("<Q", lib, 32)
        e_phentsize, e_phnum = struct.unpack_from("<HH", lib, 54)
        d = {}
        for i in range(e_phnum):
            p_type, _, p_off, _, _, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", lib, e_phoff + i * e_phentsize)
            if p_type == 2:
                for k in range(0, p_filesz, 16):
                    tag, val = struct.unpack_from("<qQ", lib, p_off + k)
                    if tag == 0:
                        break
                    d.setdefault(tag, val)
        symtab, strtab = d[6], d[5]
        u = self.uc
        A, T, F = self.STUB, self.STUB + 0x40, self.STUB + 0x80
        u.mem_write(A, b"".join(struct.pack("<I", w) for w in [0xD2A8F000, 0xF2A08000, 0xF2C8F000, 0xB9000020, 0xD65F03C0]))
        u.mem_write(T, b"".join(struct.pack("<I", w) for w in [0xD2800000, 0xD65F03C0]))
        u.mem_write(F, b"".join(struct.pack("<I", w) for w in [0xD2800000, 0xD65F03C0]))
        want = {"_Z9dmm_allocjPj": A, "_Z8dmm_freej": F, "sen_dma_transfer": T}
        e_shoff, = struct.unpack_from("<Q", lib, 40)
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", lib, 58)
        sh = [struct.unpack_from("<IIQQQQIIQQ", lib, e_shoff + i * e_shentsize) for i in range(e_shnum)]
        stro = sh[e_shstrndx][4]
        for x in sh:
            end = lib.find(b"\0", stro + x[0])
            if end < 0 or end - (stro + x[0]) > 256:
                continue
            nm = lib[stro + x[0]:end].decode()
            if nm not in (".rela.plt", ".rela.dyn"):
                continue
            for k in range(x[5] // 24):
                r_off, r_info, _ = struct.unpack_from("<QQq", lib, x[4] + k * 24)
                sym = r_info >> 32
                if not sym:
                    continue
                name_off, = struct.unpack_from("<I", lib, symtab + sym * 24)
                end_s = lib.find(b"\0", strtab + name_off)
                if end_s < 0 or end_s - (strtab + name_off) > 256:
                    continue
                s = lib[strtab + name_off:end_s].decode()
                if s in want:
                    u.mem_write(r_off, struct.pack("<Q", want[s]))

    def load(self, lib):
        e_phoff, = struct.unpack_from("<Q", lib, 32)
        e_phentsize, e_phnum = struct.unpack_from("<HH", lib, 54)
        d = {}
        for i in range(e_phnum):
            p_type, _, p_off, p_vaddr, _, p_filesz, p_memsz, _ = struct.unpack_from("<IIQQQQQQ", lib, e_phoff + i * e_phentsize)
            if p_type == 1:
                self.uc.mem_write(p_vaddr, lib[p_off:p_off + p_filesz])
                if p_memsz > p_filesz:
                    self.uc.mem_write(p_vaddr + p_filesz, bytes(p_memsz - p_filesz))
            elif p_type == 2:
                for k in range(0, p_filesz, 16):
                    tag, val = struct.unpack_from("<qQ", lib, p_off + k)
                    if tag == 0:
                        break
                    d.setdefault(tag, val)
        e_shoff, = struct.unpack_from("<Q", lib, 40)
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", lib, 58)
        sh = [struct.unpack_from("<IIQQQQIIQQ", lib, e_shoff + i * e_shentsize) for i in range(e_shnum)]
        stro = sh[e_shstrndx][4]
        self.init_array = 0
        for x in sh:
            end = lib.find(b"\0", stro + x[0])
            if end >= 0 and end - (stro + x[0]) <= 256 and lib[stro + x[0]:end] == b".init_array":
                self.init_array = x[3]
        if 7 in d:
            for i in range(d[0x6ffffff9]):
                off, info, add = struct.unpack_from("<QQq", lib, d[7] + i * 24)
                if info & 0xFFFFFFFF == 0x403:
                    self.uc.mem_write(off, struct.pack("<Q", add))

    def import_call(self, uc, *_):
        uc.reg_write(UC_ARM64_REG_X0, 0)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))
        return True

    def syscall(self, uc, *_):
        n = uc.reg_read(UC_ARM64_REG_X8)
        a = [uc.reg_read(getattr(sys.modules["unicorn.arm64_const"], "UC_ARM64_REG_X%d" % i)) for i in range(6)]
        uc.reg_write(UC_ARM64_REG_X0, self.dispatch(n, a) & 0xFFFFFFFFFFFFFFFF)

    def cstr(self, p):
        out = bytearray()
        while True:
            c = self.uc.mem_read(p, 1)[0]
            if not c:
                return out.decode()
            out.append(c)
            p += 1

    def dispatch(self, n, a):
        if n == 56:
            return self.open(self.cstr(a[1]))
        if n == 57:
            self.fds.pop(a[0], None)
            return 0
        if n == 63:
            e = self.fds.get(a[0])
            if not e or e[0] not in ("file", "result") or e[1] is None:
                return -21
            chunk = e[1][e[2]:e[2] + a[2]]
            self.uc.mem_write(a[1], chunk)
            self.fds[a[0]] = [e[0], e[1], e[2] + len(chunk)]
            return len(chunk)
        if n == 61:
            e = self.fds.get(a[0])
            if not e or e[0] != "dir":
                return -9
            names, start = e[1], e[2]
            if start:
                return 0
            out = bytearray()
            for i, nm in enumerate(names):
                padded = (19 + len(nm) + 1 + 7) // 8 * 8
                rec = struct.pack("<QqHB", i + 1, i + 1, padded, 8) + nm.encode() + b"\0"
                rec += bytes(padded - len(rec))
                out += rec
            self.fds[a[0]] = ["dir", [], len(names)]
            self.uc.mem_write(a[1], bytes(out))
            return len(out)
        if n == 64:
            data = bytes(self.uc.mem_read(a[1], a[2]))
            self.out += data
            e = self.fds.get(a[0])
            if e and e[0] == "result":
                self.wrote.append(RESULT)
                self.cam.written[RESULT] = bytes(self.out)
            return a[2]
        if n == 67:
            e = self.fds.get(a[0])
            if not e or e[0] != "mem":
                return -9
            blob = self.cam.app_read(a[3], a[2])
            if blob is None:
                return -14
            self.uc.mem_write(a[1], blob)
            return len(blob)
        if n == 222:
            dst = a[0] or (HEAP + 0x200000 + 0x10000 * len(self.maps_made))
            self.maps_made.append((dst, a[1]))
            self.uc.mem_write(dst, bytes((a[1] + 0xFFF) & ~0xFFF))
            return dst
        if n in (215, 175):
            return 0
        return -38

    def open(self, path):
        fd, self.next_fd = self.next_fd, self.next_fd + 1
        if path == RESULT:
            self.fds[fd] = ["result", b"", 0]
            return fd
        if path == "/proc":
            self.fds[fd] = ["dir", [str(p) for p in self.cam.apps] + ["1000", "1"], 0]
            return fd
        parts = path.split("/")
        pid = 999 if len(parts) >= 4 and parts[2] == "self" else (int(parts[2]) if len(parts) >= 3 and parts[1] == "proc" and parts[2].isdigit() else -1)
        if len(parts) >= 4 and parts[1] == "proc" and path.endswith("/comm"):
            nm = b"im.elf\n" if pid in self.cam.apps else (b"busybox\n" if pid == 1000 else b"init\n")
            self.fds[fd] = ("file", nm, 0)
            return fd
        if len(parts) >= 4 and parts[1] == "proc" and path.endswith("/maps"):
            who = "app" if (pid in self.cam.apps or (pid == 999 and self.self_is_app)) else "self"
            maps = self.cam.maps(who)
            if who == "self" and self.self_has_lm:
                maps += b"%x-%x r-xp 00000000 b3:0f 100 /usr/lib/libmpr.so\n" % (0x9000000000, 0x9000000000 + LIBSIZE)
            self.fds[fd] = ["file", maps, 0]
            return fd
        if len(parts) >= 4 and parts[1] == "proc" and path.endswith("/mem"):
            self.fds[fd] = ["mem", pid, 0]
            return fd
        if path == "/dev/mem":
            self.fds[fd] = ["file", bytes(1 << 20), 0]
            return fd
        if path in ("/proc/version", "/proc/cmdline", "/proc/iomem", "/proc/mounts", "/proc/modules", "/proc/meminfo", "/proc/self/status"):
            self.fds[fd] = ["file", b"\n", 0]
            return fd
        for n, b in self.cam.libs.items():
            if path.endswith(n):
                self.fds[fd] = ["file", b, 0]
                return fd
        return -2

    def go(self):
        ctor = struct.unpack_from("<Q", self.uc.mem_read(self.init_array, 8))[0]
        self.uc.reg_write(UC_ARM64_REG_SP, STACK + 0xF0000)
        self.uc.reg_write(UC_ARM64_REG_LR, 0)
        return self.uc.emu_start(ctor, 0, count=40_000_000)


def run(lib, cam, self_has_lm=False, self_is_app=False):
    r = Run(lib, cam, self_has_lm, self_is_app)
    r.go()
    return bytes(r.out).decode("utf8", "replace"), r


def lm_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith("lm ")]


def main():
    t = tables()
    check = (KIT / "libJit_zv_check.so").read_bytes()
    x21 = (SDB / "libJit_zv_X21.so").read_bytes()
    print("kit check %d bytes, X21 %d bytes; %d libmpr sites, %d coprocessor sites\n" % (len(check), len(x21), len(t["lm_sites"]), len(t["cp_sites"])))
    ok = True

    def assert_only_result(r):
        wrote = set(r.wrote) - {RESULT}
        return not wrote

    text, r = run(check, Camera(t), self_is_app=True)
    lm = lm_lines(text)
    c1 = len(lm) == len(t["lm_sites"]) and all(x.endswith("STOCK") for x in lm) and assert_only_result(r)
    print("%-16s %s (%d sites)" % ("kit-check-app", "PASS" if c1 else "FAIL", len(lm)))
    ok &= c1

    text, r = run(check, Camera(t), self_has_lm=False)
    lm = lm_lines(text)
    c2 = bool(lm) and all("NOT MAPPED" in x for x in lm) and assert_only_result(r)
    print("%-16s %s" % ("kit-check-self", "PASS" if c2 else "FAIL"))
    ok &= c2

    text, r = run(x21, Camera(t))
    lm = lm_lines(text)
    c3 = len(lm) == len(t["lm_sites"]) and all(x.endswith("STOCK") for x in lm) and "the camera application, process 543" in text and assert_only_result(r)
    print("%-16s %s (%d sites)" % ("x21-app", "PASS" if c3 else "FAIL", len(lm)))
    ok &= c3

    text, r = run(x21, Camera(t, applied=True))
    lm = lm_lines(text)
    c4 = len(lm) == len(t["lm_sites"]) and all(x.endswith("TARGET") for x in lm) and assert_only_result(r)
    print("%-16s %s" % ("x21-applied", "PASS" if c4 else "FAIL"))
    ok &= c4

    text, r = run(x21, Camera(t, apps=()))
    lm = lm_lines(text)
    c5 = any("im.elf" in x for x in text.splitlines()) and not any(x.endswith("STOCK") for x in lm) and assert_only_result(r)
    print("%-16s %s" % ("x21-noapp", "PASS" if c5 else "FAIL"))
    ok &= c5

    text, r = run(x21, Camera(t, apps=(543, 544)))
    lm = lm_lines(text)
    c6 = any("more than one process" in x for x in text.splitlines()) and not any(x.endswith(("STOCK", "TARGET")) for x in lm) and assert_only_result(r)
    print("%-16s %s" % ("x21-two", "PASS" if c6 else "FAIL"))
    ok &= c6

    print("\n%s" % ("ALL PASS" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
