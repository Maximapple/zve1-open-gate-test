import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/ogfilesih2560_zv_v1.json"


class SiHevcStep(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("s29", "s30"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["sihevc"], ("s29",))
        self.assertEqual(zv_apply.STEPS["sihevc-putback"], ("s30",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["sihevc"], True), ("s29",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["sihevc-putback"], False), ("s30",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["applypal25"] + ("s29",), True)[0], "check")

    def test_design_is_data_only_and_disjoint_from_ogfile2560_and_hevc25(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(len(d["patches"]), 30)
        self.assertTrue(all(not p.get("code") for p in d["patches"]))
        by_bin = {}
        for p in d["patches"]:
            by_bin.setdefault(p["binary"], []).append((int(p["file_off"], 16), len(p["old"]) // 2))
        designs_dir = ROOT / "windows/tools/modding/designs"
        for fname in ("ogfile2560_hs_s_zv_v1.json", "ogfile2560_hs_s_zv_v2.json"):
            for p in json.loads((designs_dir / fname).read_text(encoding="utf8")).get("patches", []):
                spans = by_bin.get(p.get("binary"), ())
                a, n = int(p["file_off"], 16), len(p["old"]) // 2
                self.assertFalse(any(a < s + m and s < a + n for s, m in spans), "%s overlaps %s at %#x" % (fname, p["binary"], a))
        hevc = json.loads((designs_dir / "hevc25_zv_v1.json").read_text(encoding="utf8"))
        lm_spans = by_bin.get("libmpr.so", ())
        for item in hevc["sites"] + hevc["guards"]:
            a = int(item["off"], 16)
            n = len(item.get("old") or item["bytes"]) // 2
            self.assertFalse(any(a < s + m and s < a + n for s, m in lm_spans), "hevc25_zv_v1 overlaps at %#x" % a)

    def test_launchers_exist(self):
        for name in ("sihevc_apply", "sihevc_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/sihevc"
        for name in ("build_sihevc.py", "ogfilesih2560_zv_v1.json", "expected_mp_ogfilesih2560_zv_v1.h", "emulation_result_sihevc.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)

    def test_unicorn_split_vma_roundtrip(self):
        """Simulate Linux 4.9 splitting libmpr.so r-xp at 0x207000..0x208000 before mp_find_lib."""
        libmpr = os.environ.get("ZVE1_LIBMPR")
        avcam = os.environ.get("ZVE1_AVCAM")
        if not libmpr or not avcam or not Path(libmpr).is_file() or not Path(avcam).is_file():
            self.skipTest("set ZVE1_LIBMPR and ZVE1_AVCAM to run live Unicorn split-VMA emulation")
        import struct
        from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
        from unicorn import arm64_const as A

        sys.path.insert(0, str(ROOT / "contrib/zv-e1/sihevc"))
        import build_sihevc as B  # noqa: E402

        lm = Path(libmpr).read_bytes()
        av = Path(avcam).read_bytes()
        design = B.build_design(lm, av)
        exp_lm, exp_av = B.apply_design_bytes(design, lm, av)
        X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
        SO, LIB, AVVA, STACK, STOP = 0x10000000, 0x7F00000000, 0x60000000, 0x40000000, 0x50000000
        split_maps = (
            f"{LIB:x}-{LIB + 0x207000:x} r-xp 00000000 fc:8f 100 /usr/lib/libmpr.so\n"
            f"{LIB + 0x207000:x}-{LIB + 0x208000:x} r-xp 00207000 fc:8f 100 /usr/lib/libmpr.so\n"
            f"{LIB + 0x208000:x}-{LIB + B.LOAD0:x} r-xp 00208000 fc:8f 100 /usr/lib/libmpr.so\n"
        ).encode()

        def run_split(so_path: Path, lm_mem: bytes, av_mem: bytes):
            elf = so_path.read_bytes()
            off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
            ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
            for base, size in ((SO, 0x100000), (LIB, 0x2C8000), (AVVA, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
                mu.mem_map(base, size)
            for p in ph:
                if p[0] == 1:
                    mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
            mu.mem_write(LIB, lm_mem[:B.LOAD0].ljust(0x2C8000, b"\0"))
            av_buf = bytearray(av_mem)
            dyn = next(p for p in ph if p[0] == 2)
            tags = {}
            for o in range(dyn[2], dyn[2] + dyn[5], 16):
                t, v = struct.unpack_from("<qQ", elf, o)
                if t == 0:
                    break
                tags[t] = v
            va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
            for t, s in ((7, 8), (23, 2)):
                for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
                    where, info, add = struct.unpack_from("<QQq", elf, o)
                    assert (info & 0xFFFFFFFF) == 1027
                    mu.mem_write(SO + where, struct.pack("<Q", SO + add))
            ctor = struct.unpack("<Q", mu.mem_read(SO + tags[25], 8))[0]
            st = {"out": bytearray(), "writes": [], "files": {}, "av_first": 0x38D000, "av_span": 0x34000}

            def cstr(va):
                out = bytearray()
                while (b := mu.mem_read(va + len(out), 1)[0]):
                    out.append(b)
                return out.decode()

            def svc(uc, *_):
                nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
                ret = 0
                if nr == 56:
                    name = cstr(a[1])
                    if name.endswith("readcheck_result.txt"):
                        ret = 3
                    elif name == "/dev/mem":
                        ret = 4
                    elif name == "/proc/self/maps":
                        ret = 5
                        st["files"][5] = [split_maps, 0]
                    elif name == "/proc/self/mem":
                        ret = 6
                    else:
                        ret = -2
                elif nr == 57:
                    st["files"].pop(a[0], None)
                elif nr == 63 and a[0] in st["files"]:
                    buf, pos = st["files"][a[0]]
                    chunk = buf[pos:pos + a[2]]
                    if chunk:
                        uc.mem_write(a[1], chunk)
                    st["files"][a[0]][1] = pos + len(chunk)
                    ret = len(chunk)
                elif nr == 64:
                    if a[0] == 3:
                        st["out"] += uc.mem_read(a[1], a[2])
                    ret = a[2]
                elif nr == 67:
                    if a[0] == 4:
                        o = a[3] - B.AVCAM_PHYS
                        if st["av_first"] <= o and o + a[2] <= st["av_first"] + st["av_span"]:
                            uc.mem_write(a[1], bytes(uc.mem_read(AVVA + (o - st["av_first"]), a[2])))
                        else:
                            uc.mem_write(a[1], bytes(av_buf[o:o + a[2]]))
                        ret = a[2]
                    elif a[0] == 6:
                        uc.mem_write(a[1], bytes(uc.mem_read(a[3], a[2])))
                        ret = a[2]
                elif nr == 68:
                    assert a[0] == 6
                    data = bytes(uc.mem_read(a[1], a[2]))
                    uc.mem_write(a[3], data)
                    st["writes"].append((a[3] - LIB, len(data)))
                    ret = a[2]
                elif nr == 222:  # mmap
                    assert a[4] == 4
                    o = a[5] - B.AVCAM_PHYS
                    st["av_first"], st["av_span"] = o, a[1]
                    uc.mem_write(AVVA, bytes(av_buf[o:o + a[1]]))
                    ret = AVVA
                elif nr == 215:  # munmap
                    av_buf[st["av_first"]:st["av_first"] + st["av_span"]] = bytes(uc.mem_read(AVVA, st["av_span"]))
                    ret = 0
                elif nr == 175:
                    ret = 0
                elif nr in (61, 78, 160, 172, 173, 174, 176, 177):
                    ret = 0 if nr != 172 else 100
                elif nr == 226:  # mprotect
                    ret = 0
                else:
                    raise AssertionError(f"unexpected syscall {nr}")
                uc.reg_write(X(0), ret & ((1 << 64) - 1))

            mu.mem_write(STOP, struct.pack("<I", 0xD503201F))
            mu.hook_add(UC_HOOK_INTR, svc)
            mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x80000)
            mu.reg_write(X(30), STOP)
            mu.emu_start(ctor, STOP, count=4_000_000)
            lm_after = bytes(mu.mem_read(LIB, B.LOAD0)) + lm_mem[B.LOAD0:]
            return st["out"].decode("utf8", "replace"), lm_after, bytes(av_buf), st["writes"]

        rep, lm1, av1, w1 = run_split(zv_run.S3 / "libJit_zv_s29.so", lm, av)
        self.assertIn("DONE: every site holds the target bytes", rep)
        self.assertTrue(w1)
        self.assertEqual(lm1, exp_lm)
        self.assertEqual(av1, exp_av)
        rep, lm2, av2, w2 = run_split(zv_run.S3 / "libJit_zv_s30.so", lm1, av1)
        self.assertIn("DONE: every site holds the target bytes", rep)
        self.assertTrue(w2)
        self.assertEqual(lm2, lm)
        self.assertEqual(av2, av)


if __name__ == "__main__":
    unittest.main()
