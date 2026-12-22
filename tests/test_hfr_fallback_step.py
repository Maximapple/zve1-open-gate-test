import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class HfrFallbackStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("h15", "h16", "h17", "j16", "j17", "h36", "h37", "h38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["hfr-probe"], ("h15",))
        self.assertEqual(zv_apply.STEPS["hfr-check"], ("h15", "h36"))
        self.assertEqual(zv_apply.STEPS["hfr-fallback"], ("h15", "h36", "h16", "j16", "h37"))
        self.assertEqual(zv_apply.STEPS["hfr-fallback-putback"], ("h38", "j17", "h17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-probe"], False), ("h15",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-fallback"], True), ("h15", "h36", "h16", "j16", "h37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["hfr-fallback-putback"], False), ("h38", "j17", "h17"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_kit_options_entries(self):
        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf-8"))
        args = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("hfr-probe",), args)
        self.assertIn(("hfr-fallback",), args)
        self.assertIn(("hfr-fallback-putback",), args)

    def test_launchers_exist(self):
        for name in ("hfr_probe", "hfr_fallback_apply", "hfr_fallback_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_sources_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/hfr_fallback"
        for name in ("build_hfr_fallback.py", "hfr_probe_check.c", "hfr_fallback_zv_v3.json", "emulation_result_hfr_fallback.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)
        hdrs = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
        for name in ("expected_hfr_probe_check.h", "expected_words_hfr_cp_cave.h", "expected_words_hfr_cp_main.h", "expected_pb_hfr_fallback_zv_v3.h"):
            self.assertTrue((hdrs / name).is_file(), name)

    def test_unicorn_split_vma_roundtrip(self):
        """Simulate Linux 4.9 splitting libmpr.so r-xp at 0x67000..0x68000 (cave) before pb_run."""
        libmpr = os.environ.get("ZVE1_LIBMPR") or os.environ.get("ZV_LIBMPR")
        if not libmpr or not Path(libmpr).is_file():
            self.skipTest("set ZVE1_LIBMPR to run live Unicorn split-VMA emulation against libmpr.so")
        import hashlib
        import struct
        from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
        from unicorn import arm64_const as A

        sys.path.insert(0, str(ROOT / "contrib/zv-e1/hfr_fallback"))
        import build_hfr_fallback as B  # noqa: E402

        mpr = Path(libmpr).read_bytes()
        X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
        SOB, LIB_LO, STACK, STOP = 0x10000000, 0x7000000000, 0x40000000, 0x50000000
        LIB_END = (B.LM_LOAD0 + 0xFFF) & ~0xFFF
        split_maps = (
            f"{LIB_LO:x}-{LIB_LO + 0x67000:x} r-xp 00000000 00:01 100 /usr/lib/libmpr.so\n"
            f"{LIB_LO + 0x67000:x}-{LIB_LO + 0x68000:x} r-xp 00067000 00:01 100 /usr/lib/libmpr.so\n"
            f"{LIB_LO + 0x68000:x}-{LIB_LO + LIB_END:x} r-xp 00068000 00:01 100 /usr/lib/libmpr.so\n"
            f"{LIB_LO + 0x2d8000:x}-{LIB_LO + 0x43a000:x} rw-p 002c8000 00:01 100 /usr/lib/libmpr.so\n"
        ).encode()

        def run_split(so_path: Path, lib_mem: bytearray):
            elf = so_path.read_bytes()
            off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
            ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
            for base, size in ((SOB, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
                mu.mem_map(base, size)
            for p in ph:
                if p[0] == 1:
                    mu.mem_write(SOB + p[3], elf[p[2]:p[2] + p[5]])
            va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
            dyn = next(p for p in ph if p[0] == 2)
            tags = {}
            for o in range(dyn[2], dyn[2] + dyn[5], 16):
                t, v = struct.unpack_from("<qQ", elf, o)
                if t == 0:
                    break
                tags[t] = v
            for t, s in ((7, 8), (23, 2)):
                for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
                    where, info, add = struct.unpack_from("<QQq", elf, o)
                    assert (info & 0xFFFFFFFF) == 1027
                    mu.mem_write(SOB + where, struct.pack("<Q", SOB + add))
            ctor = struct.unpack("<Q", mu.mem_read(SOB + tags[25], 8))[0]
            st = {"out": bytearray(), "writes": [], "fds": {}}

            def svc(uc, _i, _):
                nr = uc.reg_read(X(8))
                a = [uc.reg_read(X(i)) for i in range(6)]
                r = 0
                if nr == 56:
                    raw = uc.mem_read(a[1], 128)
                    path = raw[:raw.index(0)].decode()
                    if path.endswith("readcheck_result.txt"):
                        r = 3
                    elif path == "/proc/self/maps":
                        r = 5
                        st["fds"][5] = [split_maps, 0]
                    elif path == "/proc/self/mem":
                        r = 6
                    elif path.startswith("/proc/"):
                        r = 7
                        st["fds"][7] = [b"im.elf\x00", 0]
                    else:
                        r = -2
                elif nr == 63 and a[0] in st["fds"]:
                    buf, pos = st["fds"][a[0]]
                    chunk = buf[pos:pos + a[2]]
                    if chunk:
                        uc.mem_write(a[1], chunk)
                    st["fds"][a[0]][1] = pos + len(chunk)
                    r = len(chunk)
                elif nr == 64:
                    if a[0] == 3:
                        st["out"].extend(uc.mem_read(a[1], a[2]))
                    r = a[2]
                elif nr == 67:
                    o = a[3] - LIB_LO
                    uc.mem_write(a[1], bytes(lib_mem[o:o + a[2]]))
                    r = a[2]
                elif nr == 68:
                    o = a[3] - LIB_LO
                    data = bytes(uc.mem_read(a[1], a[2]))
                    lib_mem[o:o + a[2]] = data
                    st["writes"].append((o, len(data)))
                    r = a[2]
                elif nr == 57:
                    st["fds"].pop(a[0], None)
                elif nr in (61, 78, 160, 172, 173, 174, 175, 176, 177):
                    r = 0 if nr != 172 else 100
                else:
                    raise AssertionError(f"unexpected syscall {nr}")
                uc.reg_write(X(0), r & ((1 << 64) - 1))

            mu.mem_write(STOP, struct.pack("<I", 0xD503201F))
            mu.hook_add(UC_HOOK_INTR, svc)
            mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x80000)
            mu.reg_write(X(30), STOP)
            mu.emu_start(ctor, STOP, count=2_000_000)
            return st["out"].decode("utf8", "replace"), st["writes"]

        mem = bytearray(mpr[:B.LM_LOAD0])
        stock_sha = hashlib.sha256(mem).hexdigest()
        txt, w = run_split(zv_run.S3 / "libJit_zv_h36.so", mem)
        self.assertIn("verdict: READY", txt)
        self.assertFalse(w)
        txt, w = run_split(zv_run.S3 / "libJit_zv_h37.so", mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", txt)
        self.assertTrue(w)
        txt, w = run_split(zv_run.S3 / "libJit_zv_h38.so", mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", txt)
        self.assertEqual(hashlib.sha256(mem).hexdigest(), stock_sha)


if __name__ == "__main__":
    unittest.main()
