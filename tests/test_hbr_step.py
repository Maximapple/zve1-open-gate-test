import json
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/og_highbitrate_zv_v1.json"
HEADER = CT6 / "helper/expected_mp_hbr_zv_v1.h"
LOAD0 = 0x2C7EE4
AVCAM_PHYS = 0x401000000
WIDTH_GUARD_OFF = 0x3A54A4


def parse_mp_header(path: Path):
    txt = path.read_text(encoding="utf8")
    first = int(re.search(r"#define\s+MP_AV_FIRST\s+0x([0-9a-fA-F]+)UL", txt).group(1), 16)
    span = int(re.search(r"#define\s+MP_AV_BYTES\s+0x([0-9a-fA-F]+)UL", txt).group(1), 16)
    tables = {}
    for name in ("mp_av", "mp_lm"):
        m = re.search(rf"static const struct mp_site {name}\[\]\s*=\s*\{{(.*?)\}};", txt, re.S)
        rows = []
        for off_s, ln_s, kd_s, st_s, ch_s in re.findall(
            r"\{\s*0x([0-9a-fA-F]+),\s*(\d+),\s*(\d+),\s*\{\s*([^}]+)\},\s*\{\s*([^}]+)\}\s*\}", m.group(1)
        ):
            ln = int(ln_s)
            st = bytes(int(x.strip(), 16) for x in st_s.split(","))[:ln]
            ch = bytes(int(x.strip(), 16) for x in ch_s.split(","))[:ln]
            rows.append((int(off_s, 16), ln, int(kd_s), st, ch))
        tables[name] = rows
    return first, span, tables


def emu_mp_so(so_path: Path, lm_mem: bytes, av_mem: bytes, av_read_override=None, maps_override=None):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn import arm64_const as A

    X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
    elf = so_path.read_bytes()
    assert elf[:4] == b"\x7fELF" and struct.unpack_from("<H", elf, 0x12)[0] == 183 and len(elf) <= 65520
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SO, LIB, AVVA, STACK, STOP = 0x10000000, 0x7F00000000, 0x60000000, 0x40000000, 0x50000000
    lib_map_sz = (LOAD0 + 0xFFF) & ~0xFFF
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SO, 0x100000), (LIB, lib_map_sz), (AVVA, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
    mu.mem_write(LIB, lm_mem[:LOAD0].ljust(lib_map_sz, b"\0"))
    av_buf = bytearray(av_mem)

    dyn = next(p for p in ph if p[0] == 2)
    tags = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        assert t != 1
        tags[t] = v
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert info & 0xFFFFFFFF == 1027
            mu.mem_write(SO + where, struct.pack("<Q", SO + add))
    ctor = struct.unpack("<Q", mu.mem_read(SO + tags[25], 8))[0]

    st = {"out": bytearray(), "lm_writes": [], "files": {}, "next": 10, "av": None, "pread_hits": 0}
    maps = maps_override if maps_override is not None else f"7f00000000-{LIB + lib_map_sz:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n".encode()

    def cstr(va):
        out = bytearray()
        while (ch := mu.mem_read(va + len(out), 1)[0]):
            out.append(ch)
        return out.decode()

    def svc(uc, *_):
        nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
        ret = 0
        if nr == 56:
            ret = st["next"]
            st["next"] += 1
            st["files"][ret] = [cstr(a[1]), 0]
        elif nr == 57:
            st["files"].pop(a[0])
        elif nr == 63:
            name, pos = st["files"][a[0]]
            chunk = maps[pos:pos + a[2]] if name == "/proc/self/maps" else b""
            if chunk:
                uc.mem_write(a[1], chunk)
            st["files"][a[0]][1] += len(chunk)
            ret = len(chunk)
        elif nr == 64:
            st["out"] += uc.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 67:
            o = a[3] - AVCAM_PHYS
            if st["av"] is not None:
                mo, mn = st["av"]
                av_buf[mo:mo + mn] = bytes(uc.mem_read(AVVA, mn))
            data = bytes(av_buf[o:o + a[2]])
            if av_read_override is not None and o == av_read_override[0]:
                st["pread_hits"] += 1
                if st["pread_hits"] == av_read_override[1]:
                    data = bytes(b ^ 0xFF for b in data)
            uc.mem_write(a[1], data)
            ret = a[2]
        elif nr == 68:
            st["lm_writes"].append(a[3] - LIB)
            uc.mem_write(a[3], bytes(uc.mem_read(a[1], a[2])))
            ret = a[2]
        elif nr == 222:
            mo = a[5] - AVCAM_PHYS
            st["av"] = (mo, a[1])
            uc.mem_write(AVVA, bytes(av_buf[mo:mo + a[1]]))
            ret = AVVA
        elif nr == 215:
            mo, mn = st["av"]
            av_buf[mo:mo + mn] = bytes(uc.mem_read(AVVA, mn))
            st["av"] = None
        elif nr in (61, 175):
            ret = 0
        else:
            raise AssertionError(f"unhandled syscall {nr}")
        uc.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(A.UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor, STOP, count=200_000_000)
    assert mu.reg_read(A.UC_ARM64_REG_PC) == STOP and not st["files"] and st["av"] is None
    lm_after = bytes(mu.mem_read(LIB, LOAD0))
    return st["out"].decode(), lm_after, bytes(av_buf), st["lm_writes"]


class HbrStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("e19", "e20"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)
            self.assertIn(step, zv_run.LEVELS)

    def test_forms_and_cli_plans(self):
        self.assertEqual(zv_apply.STEPS["hbr"], ("e19",))
        self.assertEqual(zv_apply.STEPS["hbr-putback"], ("e20",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr"], True), ("e19",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hbr-putback"], False), ("e20",))
        for form in ("apply", "applypal25", "realrows", "realrowspal25"):
            r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), form, "--hbr", "--dry-run"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, form + ": " + r.stderr + r.stdout)
            self.assertIn("libJit_zv_e19.so", r.stdout)
        for bad in ("apply4224", "apply4224pal25", "putback4224", "putback4224pal25"):
            r_bad = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), bad, "--hbr", "--dry-run"],
                                   capture_output=True, text=True)
            self.assertNotEqual(r_bad.returncode, 0, bad)

    def test_desktop_window_lists_hbr(self):
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [a["args"] for a in d["actions"]]
        self.assertIn(["hbr"], action_args)
        self.assertIn(["hbr-putback"], action_args)
        box_args = [b["args"] for b in d["boxes"]]
        self.assertIn(["--hbr"], box_args)
        self.assertIn("--hbr", d["extra"])

    def test_design_is_avcam_data_only_disjoint_and_r19_matched(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        patches = d["patches"]
        self.assertEqual(len(patches), 160)
        self.assertEqual(len(d["profiles"]), 40)
        self.assertEqual(d["rates"], ["23.98p", "25p", "29.97p"])
        self.assertTrue(all(p["binary"] == "av-cam.bin" and not p.get("code") for p in patches))
        spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in patches]
        designs_dir = ROOT / "windows/tools/modding/designs"
        for fname in ("ogfile2560_hs_s_zv_v1.json", "ogfile2560_hs_s_zv_v2.json", "hevc25_zv_v1.json"):
            for p in json.loads((designs_dir / fname).read_text(encoding="utf8")).get("patches", []):
                if p.get("binary") == "av-cam.bin":
                    a, n = int(p["file_off"], 16), len(p["old"]) // 2
                    self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps at %#x" % (fname, a))
        # Crosscheck against R19 (ogfile4224r300_zv_v1.json)
        r19 = json.loads((designs_dir / "ogfile4224r300_zv_v1.json").read_text(encoding="utf8"))
        r19_map = {int(p["file_off"], 16): p["new"] for p in r19["patches"] if p["binary"] == "av-cam.bin"}
        same = sum(1 for p in patches if int(p["file_off"], 16) in r19_map and r19_map[int(p["file_off"], 16)] == p["new"])
        diff = sum(1 for p in patches if int(p["file_off"], 16) in r19_map and r19_map[int(p["file_off"], 16)] != p["new"])
        self.assertEqual((same, diff), (60, 0))

    def test_launchers_and_contrib_present(self):
        for name in ("hbr_apply", "hbr_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)
        base = ROOT / "contrib/zv-e1/hbr"
        for name in ("build_hbr.py", "og_highbitrate_zv_v1.json", "expected_mp_hbr_zv_v1.h", "emulation_result_hbr.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)

    def test_compiled_elf_unicorn_emulation(self):
        try:
            import unicorn  # noqa: F401
        except ImportError:
            self.skipTest("unicorn not installed")
        first, span, tables = parse_mp_header(HEADER)
        self.assertEqual(len(tables["mp_av"]), 203)
        self.assertEqual(sum(1 for _, _, kd, _, _ in tables["mp_av"] if kd == 1), 160)
        self.assertEqual(sum(1 for _, _, kd, _, _ in tables["mp_av"] if kd == 0), 43)
        self.assertTrue(any(off == WIDTH_GUARD_OFF and ln == 2 and kd == 0 and st == struct.pack("<H", 3840)
                            for off, ln, kd, st, _ in tables["mp_av"]))

        lm = bytearray(LOAD0)
        av = bytearray(first + span)
        for off, ln, _, st, _ in tables["mp_lm"]:
            lm[off:off + ln] = st
        for off, ln, _, st, _ in tables["mp_av"]:
            av[off:off + ln] = st
        lm_stock, av_stock = bytes(lm), bytes(av)
        av_exp = bytearray(av_stock)
        for off, ln, kd, _, ch in tables["mp_av"]:
            if kd == 1:
                av_exp[off:off + ln] = ch
        av_exp = bytes(av_exp)

        e19 = zv_run.S3 / "libJit_zv_e19.so"
        e20 = zv_run.S3 / "libJit_zv_e20.so"

        rep, lm1, av1, w = emu_mp_so(e19, lm_stock, av_stock)
        self.assertIn("DONE: every site holds the target bytes (apply)", rep)
        self.assertEqual((lm1, av1, len(w)), (lm_stock, av_exp, 0))

        rep, lm2, av2, w = emu_mp_so(e19, lm1, av1)
        self.assertIn("NOTHING TO DO", rep)
        self.assertEqual((lm2, av2, len(w)), (lm_stock, av1, 0))

        rep, lm3, av3, w = emu_mp_so(e20, lm1, av1)
        self.assertIn("DONE: every site holds the target bytes (put back)", rep)
        self.assertEqual((lm3, av3, len(w)), (lm_stock, av_stock, 0))

        rep, lm4, av4, w = emu_mp_so(e20, lm3, av3)
        self.assertIn("NOTHING TO DO", rep)
        self.assertEqual((lm4, av4, len(w)), (lm_stock, av_stock, 0))

        # Refusal when K19 or R19 (4224x2816) is applied -> 0 writes
        designs_dir = ROOT / "windows/tools/modding/designs"
        for fname4224 in ("ogfile4224_zv_v1.json", "ogfile4224r300_zv_v1.json"):
            d4224 = json.loads((designs_dir / fname4224).read_text(encoding="utf8"))
            bav = bytearray(av_stock)
            for p in d4224["patches"]:
                if p.get("binary") == "av-cam.bin":
                    o, n = int(p["file_off"], 16), bytes.fromhex(p["new"])
                    if o + len(n) <= len(bav):
                        bav[o:o + len(n)] = n
            rep, lma, ava, w = emu_mp_so(e19, lm_stock, bytes(bav))
            self.assertIn("nothing is written", rep, fname4224)
            self.assertEqual((lma, ava, len(w)), (lm_stock, bytes(bav), 0), fname4224)

        # Exhaustive 1-bit flip refusal across ALL 44 guards + ALL 160 sites -> 0 writes
        for off, _, _, _, _ in tables["mp_lm"]:
            blm = bytearray(lm_stock)
            blm[off] ^= 1
            rep, lma, ava, w = emu_mp_so(e19, bytes(blm), av_stock)
            self.assertIn("nothing is written", rep)
            self.assertEqual((lma, ava, len(w)), (bytes(blm), av_stock, 0))
        for off, _, kd, st, ch in tables["mp_av"]:
            bav = bytearray(av_stock)
            bav[off] ^= 0x80 if (kd == 1 and (st[0] ^ 1) == ch[0]) else 1
            rep, lma, ava, w = emu_mp_so(e19, lm_stock, bytes(bav))
            self.assertIn("nothing is written", rep, hex(off))
            self.assertEqual((lma, ava, len(w)), (lm_stock, bytes(bav), 0), hex(off))

        # Pass-1 mismatch refusal + post-write readback mismatch rollback (apply & putback)
        first_site = next(off for off, _, kd, _, _ in tables["mp_av"] if kd == 1)
        last_site = next(off for off, _, kd, _, _ in reversed(tables["mp_av"]) if kd == 1)
        rep, lma, ava, w = emu_mp_so(e19, lm_stock, av_stock, av_read_override=(first_site, 1))
        self.assertIn("differs from the mapping; nothing is written", rep)
        self.assertEqual((lma, ava, len(w)), (lm_stock, av_stock, 0))
        for so, bav in ((e19, av_stock), (e20, av_exp)):
            rep, lma, ava, w = emu_mp_so(so, lm_stock, bav, av_read_override=(last_site, 2))
            self.assertIn("NOT DONE: a step failed", rep)
            self.assertEqual((lma, ava, len(w)), (lm_stock, bav, 0))

    def test_split_vma_unicorn_emulation(self):
        try:
            import unicorn  # noqa: F401
        except ImportError:
            self.skipTest("unicorn not installed")
        first, span, tables = parse_mp_header(HEADER)
        lm = bytearray(LOAD0)
        av = bytearray(first + span)
        for off, ln, _, st, _ in tables["mp_lm"]:
            lm[off:off + ln] = st
        for off, ln, _, st, _ in tables["mp_av"]:
            av[off:off + ln] = st
        lm_stock, av_stock = bytes(lm), bytes(av)
        av_exp = bytearray(av_stock)
        for off, ln, kd, _, ch in tables["mp_av"]:
            if kd == 1:
                av_exp[off:off + ln] = ch
        av_exp = bytes(av_exp)

        LIB = 0x7F00000000
        lib_map_sz = (LOAD0 + 0xFFF) & ~0xFFF
        split_maps = (
            f"{LIB:x}-{LIB + 0x207000:x} r-xp 00000000 fd:00 42 /usr/lib/libmpr.so\n"
            f"{LIB + 0x207000:x}-{LIB + 0x208000:x} r-xp 00207000 fd:00 42 /usr/lib/libmpr.so\n"
            f"{LIB + 0x208000:x}-{LIB + lib_map_sz:x} r-xp 00208000 fd:00 42 /usr/lib/libmpr.so\n"
        ).encode()
        e19 = zv_run.S3 / "libJit_zv_e19.so"
        e20 = zv_run.S3 / "libJit_zv_e20.so"
        rep, lm1, av1, w = emu_mp_so(e19, lm_stock, av_stock, maps_override=split_maps)
        self.assertIn("DONE: every site holds the target bytes (apply)", rep)
        self.assertEqual((lm1, av1, len(w)), (lm_stock, av_exp, 0))
        rep, lm2, av2, w = emu_mp_so(e20, lm1, av1, maps_override=split_maps)
        self.assertIn("DONE: every site holds the target bytes (put back)", rep)
        self.assertEqual((lm2, av2, len(w)), (lm_stock, av_stock, 0))


if __name__ == "__main__":
    unittest.main()
