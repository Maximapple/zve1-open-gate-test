from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/shutter3"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "contrib/zv-e1/shutter3/shutterangle3_zv_v1.json"

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn import arm64_const as A
    import build_shutter3 as bs3
    _HAS_UNICORN = True
except ImportError:
    _HAS_UNICORN = False
    bs3 = None


def _find_zv_appfw() -> Path | None:
    if not _HAS_UNICORN:
        return None
    cand = os.environ.get("ZV_APPFW")
    if cand:
        p = Path(cand)
        return p if p.is_file() else None
    p = bs3.FWDEV / "nflasha15_unpacked/lib/appFw.so"
    return p if p.is_file() else None


class ShutterAngle3Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("u36", "u37", "u38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms_and_plan(self):
        self.assertEqual(zv_apply.STEPS["shutterangle3-check"], ("u36",))
        self.assertEqual(zv_apply.STEPS["shutterangle3"], ("u36", "u37"))
        self.assertEqual(zv_apply.STEPS["shutterangle3-putback"], ("u38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["shutterangle3"], True), ("u36", "u37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["shutterangle3-putback"], False), ("u38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"], True)[0], "check")

    def test_design_has_14_hooks_and_disjoint_from_dsqmenu(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        hooks = [p for p in d["patches"] if p.get("kind") != "S-cave"]
        self.assertEqual(len(hooks), 14)
        dsq = json.loads((ROOT / "windows/tools/modding/designs/dsqmenu_zv_v1.json").read_text(encoding="utf8"))
        s_spans = [(int(p["file_off"], 16), len(p["old"]) // 2) for p in d["patches"]]
        for site in dsq.get("sites", []):
            a, n = int(site["off"], 16), len(site["old"]) // 2
            self.assertFalse(any(a < s + m and s < a + n for s, m in s_spans), "dsqmenu overlaps at %#x" % a)

    def test_launchers_exist(self):
        for name in ("shutterangle3_apply", "shutterangle3_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    def test_source_and_emulation_log_present(self):
        base = ROOT / "contrib/zv-e1/shutter3"
        for name in ("build_shutter3.py", "shutterangle3_zv_v1.json", "expected_pb_shutterangle3_zv_v1.h", "emulation_result_shutter3.txt", "README.md"):
            self.assertTrue((base / name).is_file(), name)

    def test_fn_apply_shutter_passes_zero_cinema_flags_to_build_valid_list(self):
        """Static regression guard: fn_apply_shutter must pass w3=0, w4=0 to ADDR_BUILD_VALID_LIST
        (0x02d13e28) and must never call 0x01cac648 (is_2398p) or 0x01cac670 (is_24p)."""
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        cave_base = int(d["rx_cave"]["base"], 16)
        cave_size = int(d["rx_cave"]["padded_bytes"])
        cave = bytearray(cave_size)
        for p in d["patches"]:
            if p.get("kind") == "S-cave":
                off = int(p["va"], 16) - cave_base
                raw = bytes.fromhex(p["new"])
                cave[off:off + len(raw)] = raw

        fn_va = int(d["labels"]["fn_apply_shutter"], 16)
        end_va = int(d["labels"]["tramp_set_shut_seq"], 16)
        found_bl_build = False
        for va in range(fn_va, end_va, 4):
            w = struct.unpack_from("<I", cave, va - cave_base)[0]
            if (w & 0xFC000000) == 0x94000000:  # BL imm26
                imm = w & 0x3FFFFFF
                if imm & 0x2000000:
                    imm -= 0x4000000
                tgt = va + imm * 4
                self.assertNotIn(tgt, (0x01CAC648, 0x01CAC670), f"forbidden cinema-flag call at {va:#x} -> {tgt:#x}")
                if tgt == 0x02D13E28:
                    found_bl_build = True
                    # Preceding instructions must set w3=0 (movz w3, #0) and w4=0 (movz w4, #0)
                    prev = [struct.unpack_from("<I", cave, va - cave_base - 4 * k)[0] for k in range(1, 8)]
                    self.assertIn(0x52800003, prev, "missing movz w3, #0 before ADDR_BUILD_VALID_LIST")
                    self.assertIn(0x52800004, prev, "missing movz w4, #0 before ADDR_BUILD_VALID_LIST")
        self.assertTrue(found_bl_build, "BL ADDR_BUILD_VALID_LIST not found in fn_apply_shutter")

    def test_ntsc_2398p_real_build_valid_list_unicorn(self):
        """Unicorn regression test against real ZV-E1 2.02 ADDR_BUILD_VALID_LIST (0x02d13e28)
        and shutter table (0x045b0f98): verifies NTSC 23.98p never inserts phantom 1/24, 1/48,
        1/96 steps and always targets 1/50 at 180° from 1/40, 1/50, 1/60, 1/80, 1/100."""
        app_path = _find_zv_appfw()
        if not _HAS_UNICORN or app_path is None:
            self.skipTest("requires unicorn and ZV-E1 2.02 appFw.so (set ZV_APPFW)")

        z = app_path.read_bytes()
        self.assertEqual(hashlib.sha256(z).hexdigest(), bs3.ZV_SHA256)
        cave_new, labels, hook_specs, _, _, _ = bs3.build_artifacts(z)

        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))

        for base, sz in [
            (0x017D0000, 0x00018000),  # cave + ADDR_MEMSET_PLT
            (0x0259E000, 0x00002000),  # ADDR_MODEL_NOTIFY
            (0x025B4000, 0x00002000),  # ADDR_CTRL_LOCK/UNLOCK
            (0x0268E000, 0x00002000),  # ADDR_SET_SHUT_SEQ
            (0x028A9000, 0x00018000),  # pure leaf getters
            (0x028D4000, 0x00002000),  # ADDR_GET_LIMIT_MODE
            (0x02D0E000, 0x00008000),  # real ADDR_BUILD_VALID_LIST (0x02d13e28)
            (0x02DBA000, 0x00002000),  # lock acquire/release
            (0x045B0000, 0x00002000),  # real shutter table 0x045b0f98
        ]:
            mu.mem_map(base, sz)
            mu.mem_write(base, z[base:base + sz])
        mu.mem_write(bs3.RX_CAVE_BASE, cave_new)
        for _, va, new_b in hook_specs:
            if va == bs3.ADDR_SET_SHUT_SEQ:
                mu.mem_write(va, new_b)

        mu.mem_map(0x09691000, 0x2000)
        mu.mem_map(0x07E2A000, 0xC0000)
        mu.mem_map(0x10000000, 0x40000)
        STOP, STACK = 0x1003F000, 0x10030000

        G_SYSMODE = 0x07E5B370
        G_FLEX_TV = 0x07E4B238
        G_EXP_MODE = 0x07E4B328
        G_LIMIT_MODE = 0x07EC80E8
        G_CUR_SHUT = 0x07E43A80
        G_FF = 0x07E47EA0
        G_MOVIE_FPS_BASE = 0x07E47EF0

        # Real ZV-E1 1/3 EV hardware shutter list (f18==1, f1a==0: NO 1/24, 1/48, 1/96)
        hw_list = []
        in_range = False
        for i in range(0x5B):
            off = 0x045B0F98 + i * 0x20
            w0, w4, _, _, q10 = struct.unpack_from("<IIIIQ", z, off)
            f18, f1a = z[off + 0x18], z[off + 0x1A]
            if (w0, w4) == (1, 4):
                in_range = True
            if not in_range:
                continue
            if (w0, w4) in ((1, 4), (1, 8000)) or (f18 and f1a == 0):
                hw_list.append((q10 >> 32, q10 & 0xFFFFFFFF))
            if (w0, w4) == (1, 8000):
                break

        state = {"deltas": [], "valid_list": [], "w3w4": None}
        X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
        W = lambda n: getattr(A, f"UC_ARM64_REG_W{n}")

        def ret_stub(uc, val=None):
            if val is not None:
                uc.reg_write(X(0), val)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_LR))

        def on_code(uc, addr, sz, _):
            if addr in (bs3.ADDR_LOCK_ACQUIRE, bs3.ADDR_LOCK_RELEASE, bs3.ADDR_MODEL_NOTIFY):
                ret_stub(uc, 0)
            elif addr == bs3.ADDR_SYSMODE_IS_SQ:
                ret_stub(uc, 0)
            elif addr == bs3.ADDR_MEMSET_PLT:
                dst, val, n = uc.reg_read(X(0)), uc.reg_read(W(1)) & 0xFF, uc.reg_read(X(2))
                uc.mem_write(dst, bytes([val]) * n)
                ret_stub(uc, dst)
            elif addr == bs3.ADDR_BUILD_VALID_LIST:
                state["w3w4"] = (uc.reg_read(W(3)), uc.reg_read(W(4)))
            elif addr == bs3.ADDR_BUILD_VALID_LIST_RET:
                buf = uc.reg_read(X(0))
                cnt = struct.unpack("<Q", uc.mem_read(buf + 8, 8))[0]
                state["valid_list"] = [
                    (q >> 32, q & 0xFFFFFFFF)
                    for q in (struct.unpack("<Q", uc.mem_read(buf + 0x158 + 8 * i, 8))[0] for i in range(cnt))
                ]
            elif addr == bs3.ADDR_SET_SHUT_SEQ + 4:
                delta = struct.unpack("<i", struct.pack("<I", uc.reg_read(W(1))))[0]
                state["deltas"].append(delta)
                sp = uc.reg_read(A.UC_ARM64_REG_SP)
                x29, lr = struct.unpack("<QQ", uc.mem_read(sp, 16))
                uc.reg_write(A.UC_ARM64_REG_X29, x29)
                uc.reg_write(A.UC_ARM64_REG_LR, lr)
                uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x70)
                cn, cd = struct.unpack("<II", uc.mem_read(G_CUR_SHUT, 8))
                idx = max(0, min(len(hw_list) - 1, hw_list.index((cn, cd)) + delta))
                uc.mem_write(G_CUR_SHUT, struct.pack("<II", *hw_list[idx]))
                ret_stub(uc, 1)

        for sa in (
            bs3.ADDR_LOCK_ACQUIRE, bs3.ADDR_LOCK_RELEASE, bs3.ADDR_MODEL_NOTIFY,
            bs3.ADDR_SYSMODE_IS_SQ, bs3.ADDR_MEMSET_PLT,
            bs3.ADDR_BUILD_VALID_LIST, bs3.ADDR_BUILD_VALID_LIST_RET,
            bs3.ADDR_SET_SHUT_SEQ + 4,
        ):
            mu.hook_add(UC_HOOK_CODE, on_code, begin=sa, end=sa)

        def run_apply(fps_idx: int, angle_idx: int, start_cur: tuple[int, int]):
            state["deltas"].clear()
            state["valid_list"] = []
            state["w3w4"] = None
            mu.mem_write(bs3.RW_STATE_BASE + bs3.OFF_MAGIC, struct.pack("<I", bs3.STATE_MAGIC))
            mu.mem_write(bs3.RW_STATE_BASE + bs3.OFF_ENABLED, struct.pack("<I", 1))
            mu.mem_write(bs3.RW_STATE_BASE + bs3.OFF_ANGLE_IDX, struct.pack("<I", angle_idx))
            mu.mem_write(bs3.RW_STATE_BASE + bs3.OFF_GUARD, struct.pack("<I", 0))
            mu.mem_write(G_SYSMODE, struct.pack("<I", 16))      # Movie M
            mu.mem_write(G_FLEX_TV, struct.pack("<I", 0))
            mu.mem_write(G_EXP_MODE, struct.pack("<I", 1))      # 1/3 EV
            mu.mem_write(G_LIMIT_MODE, struct.pack("<I", 1))    # Movie (no BULB)
            mu.mem_write(G_FF, struct.pack("<I", 7))            # XAVC S 4K (slot 2)
            mu.mem_write(G_MOVIE_FPS_BASE + 2 * 0x28, struct.pack("<I", fps_idx))
            mu.mem_write(G_CUR_SHUT, struct.pack("<IIIIIIII", start_cur[0], start_cur[1], 0, 0, 1, 8000, 1, 4))
            mu.reg_write(A.UC_ARM64_REG_SP, STACK)
            mu.reg_write(A.UC_ARM64_REG_LR, STOP)
            mu.emu_start(labels["fn_apply_shutter"], STOP, count=200000)
            return struct.unpack("<II", mu.mem_read(G_CUR_SHUT, 8))

        # 1) NTSC 23.98p (fps_idx=4) + 180° (idx=6) from 1/40, 1/50, 1/60, 1/80, 1/100
        for start_cur, exp_deltas in [
            ((1, 40),  [+1]),
            ((1, 50),  []),
            ((1, 60),  [-1]),
            ((1, 80),  [-2]),
            ((1, 100), [-3]),
        ]:
            end_cur = run_apply(4, 6, start_cur)
            self.assertEqual(state["w3w4"], (0, 0))
            for phantom in ((1, 24), (1, 48), (1, 96)):
                self.assertNotIn(phantom, state["valid_list"])
            self.assertEqual(state["deltas"], exp_deltas, f"23.98p 180° from {start_cur}")
            self.assertEqual(end_cur, (1, 50), f"23.98p 180° from {start_cur}")

        # 2) NTSC 23.98p at 90° (idx=11), 360° (idx=0), 172.8° (idx=7)
        for ang_idx, start_cur, exp_cur in [
            (11, (1, 50), (1, 100)),
            (0,  (1, 50), (1, 25)),
            (7,  (1, 60), (1, 50)),
        ]:
            self.assertEqual(run_apply(4, ang_idx, start_cur), exp_cur)
            for phantom in ((1, 24), (1, 48), (1, 96)):
                self.assertNotIn(phantom, state["valid_list"])

        # 3) Other standard PAL/NTSC frame rates at 180° (idx=6)
        for fps_idx, exp_cur in [
            (3, (1, 50)),   # 25p
            (2, (1, 60)),   # 29.97p
            (1, (1, 100)),  # 50p
            (0, (1, 125)),  # 59.94p
            (5, (1, 250)),  # 119.88p
        ]:
            self.assertEqual(run_apply(fps_idx, 6, (1, 80)), exp_cur)

    def test_unicorn_split_vma_roundtrip(self):
        """Simulate Linux 4.9 splitting appFw.so r-xp at 0x017d7000 after an earlier mprotect."""
        appfw = _find_zv_appfw()
        if appfw is None:
            self.skipTest("set ZV_APPFW to run live Unicorn split-VMA emulation against appFw.so")
        from unicorn import UC_HOOK_INTR

        z = appfw.read_bytes()
        X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
        SO, APP, STACK, STOP = 0x10000000, 0x7F00000000, 0x40000000, 0x50000000
        split_maps = (
            f"{APP:x}-{APP + 0x017d7000:x} r-xp 00000000 fc:8f 108743 /usr/lib/appFw.so\n"
            f"{APP + 0x017d7000:x}-{APP + 0x017d8000:x} r-xp 017d7000 fc:8f 108743 /usr/lib/appFw.so\n"
            f"{APP + 0x017d8000:x}-{APP + bs3.APPFW_MAPPED:x} r-xp 017d8000 fc:8f 108743 /usr/lib/appFw.so\n"
        ).encode()

        def run_split(so_path: Path, app_mem: bytearray):
            elf = so_path.read_bytes()
            off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
            ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
            for base, size in ((SO, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
                mu.mem_map(base, size)
            mu.mem_map(APP, bs3.APPFW_MAPPED)
            mu.mem_write(APP, bytes(app_mem[:bs3.APPFW_MAPPED]))
            for p in ph:
                if p[0] == 1:
                    mu.mem_write(SO + p[3], elf[p[2]:p[2] + p[5]])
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
            st = {"out": bytearray(), "writes": [], "files": {}, "next": 10}

            def cstr(va):
                out = bytearray()
                while (b := mu.mem_read(va + len(out), 1)[0]):
                    out.append(b)
                return out.decode()

            def svc(uc, *_):
                nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
                ret = 0
                if nr == 56:
                    ret = st["next"]
                    st["next"] += 1
                    st["files"][ret] = [cstr(a[1]), 0]
                elif nr == 57:
                    st["files"].pop(a[0], None)
                elif nr == 63:
                    name, pos = st["files"][a[0]]
                    chunk = split_maps[pos:pos + a[2]] if name == "/proc/self/maps" else b""
                    if chunk:
                        uc.mem_write(a[1], chunk)
                    st["files"][a[0]][1] += len(chunk)
                    ret = len(chunk)
                elif nr == 64:
                    st["out"] += uc.mem_read(a[1], a[2])
                    ret = a[2]
                elif nr == 67:
                    o = a[3] - APP
                    uc.mem_write(a[1], bytes(app_mem[o:o + a[2]]))
                    ret = a[2]
                elif nr == 68:
                    o = a[3] - APP
                    data = bytes(uc.mem_read(a[1], a[2]))
                    app_mem[o:o + a[2]] = data
                    st["writes"].append((o, len(data)))
                    ret = a[2]
                elif nr in (61, 78, 160, 172, 173, 174, 175, 176, 177):
                    ret = 0 if nr != 172 else 100
                else:
                    raise AssertionError(f"unexpected syscall {nr}")
                uc.reg_write(X(0), ret & ((1 << 64) - 1))

            mu.mem_write(STOP, struct.pack("<I", 0xD503201F))
            mu.hook_add(UC_HOOK_INTR, svc)
            mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x80000)
            mu.reg_write(X(30), STOP)
            mu.emu_start(ctor, STOP, count=4_000_000)
            return st["out"].decode("utf8", "replace"), st["writes"]

        mem = bytearray(z[:bs3.APPFW_MAPPED])
        stock_sha = hashlib.sha256(mem).hexdigest()
        txt, w = run_split(zv_run.S3 / "libJit_zv_u36.so", mem)
        self.assertIn("verdict: READY", txt)
        self.assertFalse(w)
        txt, w = run_split(zv_run.S3 / "libJit_zv_u37.so", mem)
        self.assertIn("DONE:", txt)
        self.assertTrue(w)
        txt, w = run_split(zv_run.S3 / "libJit_zv_u38.so", mem)
        self.assertIn("DONE:", txt)
        self.assertEqual(hashlib.sha256(mem).hexdigest(), stock_sha)


if __name__ == "__main__":
    unittest.main()
