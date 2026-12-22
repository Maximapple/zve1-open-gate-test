"""Offline Unicorn and lifecycle tests for battpct_zv_v1 (ZV-E1 2.02)."""
import json
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/battpct_zv_v1.json"
HEADER = CT6 / "helper/expected_pb_battpct_zv_v1.h"

CTN_USING = (
    0x1C4D188,
    0x1C4D1FC,
    bytes.fromhex(
        "fd7bbda9fd030091f35301a9b3830091f40300aae00313aa78b54594acc0319400004039c0010034"
        "32753194000040396001003500868052a3c30091a2a30091a1930091a02700b96091805260cc1fb8"
        "a02b00b9e00314aaaa96ff97e00313aa69b4459420008052f35341a9fd7bc3a8c0035fd6"
    ),
)
START_A = (
    0x2145B00,
    0x2145B60,
    bytes.fromhex(
        "e00316aa1fd3319453de1d941b0040397b010034e00313aa1ad33194d7921d941b004039a0a740b9"
        "1b001b2ae00313aa7b0300527b1f005315d23194e00316aa13d23194db00003402868052e00314aa"
        "a1658052d4faff973701001480808052"
    ),
)
START_B = (
    0x2145F34,
    0x2145F88,
    bytes.fromhex(
        "13d2319447dd1d941a0040391a010034e00313aa0ed23194cb911d941a004039e00313aa5a030052"
        "0cd13194bb030391e0031baa09d13194da000034df0600710286805281deff54c1658052a0feff17"
        "80808052"
    ),
)
PCT_USING = (
    0x2453FC0,
    0x2454080,
    bytes.fromhex(
        "1f040071f76303a9f40303aaf92300f93f3c00b9e1040054607841b9e0030035605841b975804639"
        "204800b9614a40b9826a40b9e003212a5f080071007c1f5300009f1a3f0000716032013901008052"
        "80a2423960360139e0c79f1aa002002a80000035c202d3971f000071e1179f1a802240b9613a0139"
        "1f04007121020054817a41b93f000071410080520000811a603200b9130000141f0c0071a1000054"
        "0000801215008052204800b9e0ffff17800240b995224139604a00b9dcffff17"
    ),
)
PCT_TOTAL = (
    0x2454834,
    0x2454894,
    bytes.fromhex(
        "800240b9816a40b90000010b604a00b980008052603200b9802241396000003580c2423940000034"
        "7f4200b9614a40b9000080523f0000710d010054802241392008003581c2423981000035ab00d397"
        "1f000071e0179f1a603a013980f240b9"
    ),
)


def _apply_design_patches(buf: bytearray, design: dict) -> None:
    for p in design["patches"]:
        off = int(p["file_off"], 16)
        new_b = bytes.fromhex(p["new"])
        old_b = bytes.fromhex(p["old"])
        assert buf[off:off + len(old_b)] == old_b
        buf[off:off + len(new_b)] = new_b


def _emulate_caution_using(patched: bool) -> list:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X30

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x1C32000, 0x2000), (0x1C4D000, 0x1000), (0x28AA000, 0x1000), (0x28BD000, 0x1000), (0x2DBA000, 0x1000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(CTN_USING[2])
    if patched:
        p = next(x for x in design["patches"] if x["id"] == "CTN-using")
        rel = int(p["file_off"], 16) - CTN_USING[0]
        code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(CTN_USING[0], bytes(code))

    ret_insn = b"\xc0\x03\x5f\xd6"
    for addr in (0x1C32C88, 0x28AA678, 0x28BD454, 0x2DBA780, 0x2DBA38C):
        mu.mem_write(addr, ret_insn)
    ng_ptr = 0x7001000
    acc_ptr = 0x7001010
    mu.mem_write(ng_ptr, b"\x01")
    mu.mem_write(acc_ptr, b"\x00")

    dialogs = []
    done = 0x7002000
    mu.mem_write(done, ret_insn)

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x28BD454:
            uc.reg_write(UC_ARM64_REG_X0, ng_ptr)
        elif addr == 0x28AA678:
            uc.reg_write(UC_ARM64_REG_X0, acc_ptr)
        elif addr == 0x1C32C88:
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            dialogs.append(struct.unpack("<I", uc.mem_read(x1, 4))[0])
        elif addr == done:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X0, 0x7003000)
    mu.reg_write(UC_ARM64_REG_X30, done)
    mu.emu_start(CTN_USING[0], done + 4, count=200)
    return dialogs


def _emulate_startup_caution(which: str, patched: bool) -> bool:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_W22, UC_ARM64_REG_X0, UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X29

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x1CA0000, 0x10000), (0x2144000, 0x3000), (0x28AA000, 0x1000), (0x28BD000, 0x1000), (0x2DBA000, 0x1000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    slice_info = START_A if which == "A" else START_B
    pid = "CTN-start-A" if which == "A" else "CTN-start-B"
    code = bytearray(slice_info[2])
    if patched:
        p = next(x for x in design["patches"] if x["id"] == pid)
        rel = int(p["file_off"], 16) - slice_info[0]
        code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(slice_info[0], bytes(code))

    ret_insn = b"\xc0\x03\x5f\xd6"
    for addr in (0x2DBA780, 0x2DBA38C, 0x28BD454, 0x28AA678, 0x1CAAFA8, 0x21446A4, 0x21459F8, 0x2145A00, 0x2145B48, 0x2145FC8):
        mu.mem_write(addr, ret_insn)
    ng_ptr, acc_ptr = 0x7001000, 0x7001010
    mu.mem_write(ng_ptr, b"\x01")
    mu.mem_write(acc_ptr, b"\x00")

    triggered = [False]

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x28BD454:
            uc.reg_write(UC_ARM64_REG_X0, ng_ptr)
        elif addr == 0x28AA678:
            uc.reg_write(UC_ARM64_REG_X0, acc_ptr)
        elif addr == 0x1CAAFA8:
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr in (0x21446A4, 0x2145B48, 0x2145A00):
            triggered[0] = True
            uc.emu_stop()
        elif addr in (0x2145FC8, 0x2145B5C):
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700D000)
    mu.reg_write(UC_ARM64_REG_X29, 0x700D100)
    mu.mem_write(0x700D100 + 0xA4, struct.pack("<I", 0))
    mu.reg_write(UC_ARM64_REG_X19, 0x7004000)
    mu.reg_write(UC_ARM64_REG_X20, 0x7005000)
    mu.reg_write(UC_ARM64_REG_W22, 0 if which == "A" else 1)
    mu.emu_start(slice_info[0], slice_info[1], count=200)
    return triggered[0]


def _emulate_percentage_using(patched: bool) -> tuple:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_SP,
        UC_ARM64_REG_W0,
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X1,
        UC_ARM64_REG_X19,
        UC_ARM64_REG_X3,
    )

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x1914000, 0x1000), (0x2453000, 0x2000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(PCT_USING[2])
    if patched:
        for pid in ("PCT-using-1", "PCT-using-2"):
            p = next(x for x in design["patches"] if x["id"] == pid)
            rel = int(p["file_off"], 16) - PCT_USING[0]
            code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(PCT_USING[0], bytes(code))
    mu.mem_write(0x1914B2C, b"\xc0\x03\x5f\xd6")
    mu.mem_write(0x24540A0, b"\xc0\x03\x5f\xd6")

    out_obj = 0x7002000
    in_obj = 0x7003000
    # Valid charge state + 75% capacity, but non-InfoLITHIUM NG byte = 1
    mu.mem_write(in_obj + 0x178, struct.pack("<I", 0))
    mu.mem_write(in_obj + 0x158, struct.pack("<I", 75))
    mu.mem_write(in_obj + 0x1A0, b"\x01")
    mu.mem_write(in_obj + 0x68, struct.pack("<I", 2))
    mu.mem_write(in_obj + 0x20, struct.pack("<I", 1))

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x1914B2C:
            uc.reg_write(UC_ARM64_REG_W0, 0)  # show percentage enabled
        elif addr == 0x24540A0:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X19, out_obj)
    mu.reg_write(UC_ARM64_REG_X0, 1)
    mu.reg_write(UC_ARM64_REG_X1, out_obj)
    mu.reg_write(UC_ARM64_REG_X3, in_obj)
    mu.emu_start(PCT_USING[0], 0x24540A4, count=200)
    pct_val = struct.unpack("<i", mu.mem_read(out_obj + 0x48, 4))[0]
    show_pct = mu.mem_read(out_obj + 0x4E, 1)[0]
    return pct_val, show_pct


def _emulate_percentage_total(patched: bool) -> int:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_W0, UC_ARM64_REG_X19, UC_ARM64_REG_X20

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x1914000, 0x1000), (0x2454000, 0x2000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(PCT_TOTAL[2])
    if patched:
        for pid in ("PCT-tot-1", "PCT-tot-2", "PCT-tot-3", "PCT-tot-4"):
            p = next(x for x in design["patches"] if x["id"] == pid)
            rel = int(p["file_off"], 16) - PCT_TOTAL[0]
            code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(PCT_TOTAL[0], bytes(code))
    mu.mem_write(0x1914B2C, b"\xc0\x03\x5f\xd6")
    mu.mem_write(0x2454978, b"\xc0\x03\x5f\xd6")

    out_obj = 0x7002000
    in_obj = 0x7003000
    mu.mem_write(in_obj + 0x0, struct.pack("<I", 75))
    mu.mem_write(in_obj + 0x68, struct.pack("<I", 0))
    mu.mem_write(in_obj + 0x48, b"\x01")
    mu.mem_write(in_obj + 0xB0, b"\x01")

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x1914B2C:
            uc.reg_write(UC_ARM64_REG_W0, 0)
        elif addr in (0x2454890, 0x2454978):
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X19, out_obj)
    mu.reg_write(UC_ARM64_REG_X20, in_obj)
    mu.emu_start(PCT_TOTAL[0], PCT_TOTAL[1], count=200)
    return mu.mem_read(out_obj + 0x4E, 1)[0]


def _emulate_pb_elf(so_path: Path, appfw_mem: bytearray, dirty_guard: bool = False, split_vma: bool = False) -> str:
    """Run libJit_zv_b36/b37/b38 constructor in AArch64 Unicorn with /proc/self/maps and /proc/self/mem."""
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X1,
        UC_ARM64_REG_X2,
        UC_ARM64_REG_X3,
        UC_ARM64_REG_X8,
        UC_ARM64_REG_X30,
        UC_ARM64_REG_SP,
    )

    AP_BASE = 0x10000000
    AP_END = 0x14AFA000
    ELF_BASE = 0x20000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(ELF_BASE, 0x20000)
    mu.mem_map(0x21000000, 0x10000)

    init_arr_sec = None
    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    if split_vma:
        maps_bytes = (
            f"{AP_BASE:x}-{AP_BASE + 0x17d7000:x} r--p 00000000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_BASE + 0x17d7000:x}-{AP_BASE + 0x17d8000:x} r-xp 017d7000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_BASE + 0x17d8000:x}-{AP_END:x} r-xp 017d8000 00:00 1 /usr/lib/appFw.so\n"
        ).encode("ascii")
    else:
        maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")
    guard_mem = bytearray(appfw_mem)
    if dirty_guard:
        guard_mem[0x2453FD4] ^= 0xFF

    fds = {}
    next_fd = [10]
    result_buf = bytearray()

    def on_intr(uc, _intno, _ud):
        nr = uc.reg_read(UC_ARM64_REG_X8)
        x0 = uc.reg_read(UC_ARM64_REG_X0)
        x1 = uc.reg_read(UC_ARM64_REG_X1)
        x2 = uc.reg_read(UC_ARM64_REG_X2)
        x3 = uc.reg_read(UC_ARM64_REG_X3)

        def read_cstr(addr):
            out = bytearray()
            while True:
                b = bytes(uc.mem_read(addr + len(out), 1))[0]
                if b == 0 or len(out) > 256:
                    break
                out.append(b)
            return out.decode("ascii", "replace")

        if nr == 56:  # openat
            p = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if p.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif p.endswith("/proc/self/mem"):
                fds[fd] = ("mem", 0)
            elif "readcheck_result.txt" in p:
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos:pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                uc.mem_write(x1, bytes(guard_mem[off:off + x2]))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                guard_mem[off:off + x2] = bytes(uc.mem_read(x1, x2))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 93:  # exit
            uc.emu_stop()
        else:
            uc.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(UC_ARM64_REG_SP, 0x2100E000)
    sentinel = ELF_BASE + 0x1F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(UC_ARM64_REG_X0, 0)
        mu.reg_write(UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)
    appfw_mem[:] = guard_mem
    return result_buf.decode("utf8", "replace")


class BattPctTests(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("b36", "b37", "b38"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)
        self.assertEqual(len(zv_run.LEVELS), len(set(zv_run.LEVELS.values())))

    def test_design_and_header_match_without_overlap(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(len(design["patches"]), 16)
        for g in design["guards"]:
            go, gl = int(g["file_off"], 16), g["length"]
            for p in design["patches"]:
                po, pl = int(p["file_off"], 16), p["length"]
                self.assertFalse(go < po + pl and po < go + gl)
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "battpct_zv_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)
        self.assertIn("0x2453fe4", text)
        self.assertIn("0x2145f50", text)

    def test_plan_launchers_and_kit_options(self):
        self.assertEqual(zv_apply.STEPS["battpct-check"], ("b36",))
        self.assertEqual(zv_apply.STEPS["battpct"], ("b36", "b37"))
        self.assertEqual(zv_apply.STEPS["battpct-putback"], ("b38",))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["battpct"], True), ("b36", "b37"))
        self.assertEqual(zv_apply.plan_for(zv_apply.STEPS["apply"] + ("b36", "b37"), True)[0], "check")
        for name in ("battpct_apply", "battpct_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("battpct",), args)
        self.assertIn(("battpct-putback",), args)
        self.assertIn(("--batt-pct",), [tuple(b["args"]) for b in d["boxes"]])

    def test_unicorn_caution_and_percentage_behavior(self):
        # Stock shows #0x430 caution when non-InfoLITHIUM flag=1 and accepted=0; patched skips it
        self.assertEqual(_emulate_caution_using(patched=False), [0x430])
        self.assertEqual(_emulate_caution_using(patched=True), [])
        self.assertTrue(_emulate_startup_caution("A", patched=False))
        self.assertFalse(_emulate_startup_caution("A", patched=True))
        self.assertTrue(_emulate_startup_caution("B", patched=False))
        self.assertFalse(_emulate_startup_caution("B", patched=True))

        # Stock suppresses % (show_pct=0) on NG=1; patched enables show_pct=1
        pct_stock, show_stock = _emulate_percentage_using(patched=False)
        self.assertEqual((pct_stock, show_stock), (75, 0))
        pct_patch, show_patch = _emulate_percentage_using(patched=True)
        self.assertEqual((pct_patch, show_patch), (75, 1))

        self.assertEqual(_emulate_percentage_total(patched=False), 0)
        self.assertEqual(_emulate_percentage_total(patched=True), 1)

    def test_unicorn_elf_lifecycle_and_guard_refusal(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        appfw_mem = bytearray(0x2500000)
        for g in design["guards"]:
            off = int(g["file_off"], 16)
            appfw_mem[off:off + g["length"]] = bytes.fromhex(g["bytes"])
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            appfw_mem[off:off + p["length"]] = bytes.fromhex(p["old"])
        stock_snap = bytes(appfw_mem)

        # b36 check -> READY, zero writes
        out36 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b36.so", appfw_mem)
        self.assertIn("readcheck 1 level 36", out36)
        self.assertIn("== level 36 verdict: READY", out36)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Dirty guard refuses b37 apply with 0 writes
        dirty = bytearray(stock_snap)
        out37_bad = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b37.so", dirty, dirty_guard=True)
        self.assertIn("!! refused:", out37_bad)
        self.assertNotIn("DONE:", out37_bad)
        self.assertEqual(appfw_mem[0x2453FE4:0x2453FE8], bytes.fromhex("75804639"))

        # b37 apply -> writes all 16 sites
        out37 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b37.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            self.assertEqual(appfw_mem[off:off + p["length"]], bytes.fromhex(p["new"]))

        # b36 check while applied -> APPLIED
        out36_app = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b36.so", appfw_mem)
        self.assertIn("== level 36 verdict: APPLIED", out36_app)

        # b38 putback -> exact stock restoration
        out38 = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b38.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Linux 4.9 split-VMA (r--p + r-xp) roundtrip
        out36_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b36.so", appfw_mem, split_vma=True)
        self.assertIn("== level 36 verdict: READY", out36_s)
        out37_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b37.so", appfw_mem, split_vma=True)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37_s)
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            self.assertEqual(appfw_mem[off:off + p["length"]], bytes.fromhex(p["new"]))
        out38_s = _emulate_pb_elf(zv_run.S3 / "libJit_zv_b38.so", appfw_mem, split_vma=True)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38_s)
        self.assertEqual(bytes(appfw_mem), stock_snap)

    def test_zv_apply_selftest(self):
        for cmd_args in (
            ["battpct-check"],
            ["battpct"],
            ["battpct-putback"],
            ["apply", "--batt-pct"],
            ["putback", "--batt-pct"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *cmd_args, "--selftest"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{cmd_args} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
