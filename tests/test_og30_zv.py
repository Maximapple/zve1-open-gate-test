"""Offline tests for ZV-E1 2.02 29.97p (30p) Open Gate steps, designs, headers, ELFs, plans, and launchers."""
import importlib.util
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
MOD = ROOT / "windows/tools/modding/zve1"
DESIGNS = ROOT / "windows/tools/modding/designs"
HEADERS = CT6 / "helper"

sys.path.insert(0, str(CT6))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402

STEPS_30 = (
    "O5", "O6", "O19", "O20", "ON19", "ON20", "OI19", "OI20",
    "W5", "W6", "W19", "W20", "WN19", "WN20", "WR19", "WR20",
)


def _run_apply(*args):
    return subprocess.run(
        [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
    )


def _plan_steps(stdout):
    return [
        ln.split()[1]
        for ln in stdout.splitlines()
        if ln[:4].strip().rstrip(".").isdigit() and len(ln.split()) > 1
    ]


def _audit_aarch64_elf(raw: bytes, label: str):
    assert len(raw) <= 65520, f"{label}: {len(raw)} > 65520"
    assert raw[:4] == b"\x7fELF" and raw[4] == 2, f"{label}: not ELF64"
    assert struct.unpack_from("<H", raw, 18)[0] == 183, f"{label}: not AArch64"
    e_phoff, e_shoff = struct.unpack_from("<QQ", raw, 0x20)
    e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from("<HHHH", raw, 0x36)
    loads, dyn = [], None
    for i in range(e_phnum):
        p = struct.unpack_from("<IIQQQQQQ", raw, e_phoff + i * e_phentsize)
        if p[0] == 1:
            loads.append(p)
        elif p[0] == 2:
            dyn = p
    init_array = []
    relas = []
    for i in range(e_shnum):
        s = struct.unpack_from("<IIQQQQIIQQ", raw, e_shoff + i * e_shentsize)
        sh_type, sh_off, sh_size = s[1], s[4], s[5]
        if sh_type == 14:
            init_array = list(struct.unpack_from(f"<{sh_size // 8}Q", raw, sh_off))
        elif sh_type == 4:
            for j in range(sh_size // 24):
                relas.append(struct.unpack_from("<QQq", raw, sh_off + j * 24))
    dt = {}
    if dyn:
        doff, dsz = dyn[2], dyn[5]
        for k in range(0, dsz, 16):
            tag, val = struct.unpack_from("<qQ", raw, doff + k)
            if tag == 0:
                break
            dt.setdefault(tag, []).append(val)
    needed = []
    if 5 in dt:
        str_va = dt[5][0]
        str_off = next(l[2] + (str_va - l[3]) for l in loads if l[3] <= str_va < l[3] + l[5])
        dynstr = raw[str_off:]
        for noff in dt.get(1, []):
            end = dynstr.find(b"\0", noff)
            needed.append(dynstr[noff:end].decode())
    if label in ("O5", "O6", "W5", "W6"):
        assert needed == ["libsencore.so"], f"{label}: unexpected DT_NEEDED={needed}"
    else:
        assert needed == [], f"{label}: unexpected DT_NEEDED={needed}"
    assert all(x == 0 for x in init_array), f"{label}: non-zero pre-reloc .init_array"
    init_va = dt[25][0]
    init_sz = dt[27][0]
    rel_map = {r_off: r_add for r_off, r_info, r_add in relas if (r_info & 0xFFFFFFFF) == 1027}
    assert any((init_va + off) in rel_map for off in range(0, init_sz, 8)), f"{label}: no .init_array reloc"


class Og30ZvOffline(unittest.TestCase):
    def test_all_16_steps_pinned_distinct_case_insensitive_and_under_limit(self):
        lower_names = set()
        for step in STEPS_30:
            self.assertIn(step, zv_run.WRITE_STEPS, step)
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertNotIn(name.lower(), lower_names, f"case-collision on {name}")
            lower_names.add(name.lower())
            path = zv_run.S3 / name
            self.assertTrue(path.is_file(), f"missing {path}")
            raw = path.read_bytes()
            self.assertLessEqual(len(raw), 65520, f"{name} exceeds 65520 B limit")
            self.assertEqual(c.sha256(raw), sha, f"sha mismatch for {step} ({name})")

    def test_levels_unique_and_split_step_handles_two_letter_prefixes(self):
        used = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(used)), len(used))
        self.assertEqual(zv_run._split_step("O5"), ("O", "5"))
        self.assertEqual(zv_run._split_step("ON19"), ("ON", "19"))
        self.assertEqual(zv_run._split_step("OI20"), ("OI", "20"))
        self.assertEqual(zv_run._split_step("WR19"), ("WR", "19"))

    def test_sensor_designs_and_headers_merge_all_four_ntsc_modes(self):
        for design_name, hdr_name in (
            ("ogsq_zv_30_v1.json", "expected_sites_ogsq_zv_30_v1.h"),
            ("ogh2816_zv_30_v1.json", "expected_sites_ogh2816_zv_30_v1.h"),
        ):
            d = json.loads((DESIGNS / design_name).read_text(encoding="utf8"))
            self.assertEqual(tuple(d["modes"]), ("0x8c0", "0x28c0", "0x820", "0x2820"))
            self.assertEqual(d["hz_flag"], 0)
            self.assertEqual(d["summary"]["records"], 4)
            self.assertEqual(d["summary"]["sites"], 78)
            self.assertEqual(d["summary"]["bytes"], 6352)
            hdr = (HEADERS / hdr_name).read_text(encoding="utf8")
            self.assertIn("#define N_RECS 4", hdr)
            self.assertIn("#define REC_VARIANTS 1", hdr)

    def test_encoder_designs_and_headers_cover_24_25_30p_without_conflicts(self):
        specs = (
            ("ogfile2560_hs_s_zv_v3.json", "expected_mp_ogfile2560_hs_s_zv_v3.h", True),
            ("ogfile2560_hs_s_zv_v3nm.json", "expected_mp_ogfile2560_hs_s_zv_v3nm.h", False),
            ("ogfilesi2560_zv_v2.json", "expected_mp_ogfilesi2560_zv_v2.h", True),
            ("ogfile4224_zv_v2.json", "expected_mp_ogfile4224_zv_v2.h", True),
            ("ogfile4224nm_zv_v2.json", "expected_mp_ogfile4224nm_zv_v2.h", False),
            ("ogfile4224r300_zv_v2.json", "expected_mp_ogfile4224r300_zv_v2.h", True),
        )
        designs = {}
        for jname, hname, expect_meta in specs:
            d = json.loads((DESIGNS / jname).read_text(encoding="utf8"))
            designs[jname] = d
            self.assertTrue((HEADERS / hname).is_file(), hname)
            if jname.startswith("ogfilesi"):
                self.assertEqual(len([p for p in d["patches"] if p["binary"] == "libmpr.so"]), 1, jname)
            else:
                l4_patches = [p for p in d["patches"] if p["binary"] == "libmpr.so" and p.get("kind") == "L4-mp4size"]
                if expect_meta:
                    self.assertGreater(len(l4_patches), 0, jname)
                else:
                    self.assertEqual(len(l4_patches), 0, jname)

        # S-I v2 (OI19) must not overlap av-cam.bin with Long-GOP v3 / v3nm,
        # and shared libmpr.so metadata sites must have identical old/new bytes.
        si_patches = designs["ogfilesi2560_zv_v2.json"]["patches"]
        for other_name in ("ogfile2560_hs_s_zv_v3.json", "ogfile2560_hs_s_zv_v3nm.json"):
            other_patches = designs[other_name]["patches"]
            for p in si_patches:
                a0, an = int(p["file_off"], 16), len(p["old"]) // 2
                for q in other_patches:
                    if p["binary"] != q["binary"]:
                        continue
                    b0, bn = int(q["file_off"], 16), len(q["old"]) // 2
                    if a0 < b0 + bn and b0 < a0 + an:
                        self.assertEqual(p["binary"], "libmpr.so", (other_name, p, q))
                        self.assertEqual((a0, p["old"], p["new"]), (b0, q["old"], q["new"]))

        # No overlap with hevc25_zv_v1 libmpr.so patches/guards.
        h25 = json.loads((DESIGNS / "hevc25_zv_v1.json").read_text(encoding="utf8"))
        h25_spans = [
            (int(s["off"], 16), len(s["old"]) // 2) for s in h25["sites"]
        ] + [
            (int(g["off"], 16), len(g["bytes"]) // 2) for g in h25["guards"]
        ]
        for jname, d in designs.items():
            for p in d["patches"]:
                if p["binary"] == "libmpr.so":
                    a0, an = int(p["file_off"], 16), len(p["old"]) // 2
                    self.assertFalse(
                        any(a0 < s0 + sn and s0 < a0 + an for s0, sn in h25_spans),
                        f"{jname} overlaps hevc25 at {a0:#x}",
                    )

    def test_dry_run_plans_and_refusals(self):
        cases = (
            (("apply30",), ("check", "L13", "O5", "L16", "O19", "S16", "C19")),
            (("putback30",), ("C20", "S17", "O20", "L17", "O6", "L14")),
            (("apply", "--rate30"), ("check", "L13", "O5", "L16", "O19", "S16", "C19")),
            (("putback", "--rate30"), ("C20", "S17", "O20", "L17", "O6", "L14")),
            (("apply30", "--no-meta"), ("check", "L13", "O5", "L16", "ON19", "S16", "C19")),
            (("putback30", "--no-meta"), ("C20", "S17", "ON20", "L17", "O6", "L14")),
            (("apply30", "--si"), ("check", "L13", "O5", "L16", "O19", "OI19", "S16", "C19")),
            (("putback30", "--si"), ("C20", "S17", "OI20", "O20", "L17", "O6", "L14")),
            (("apply4224-30",), ("check", "L13", "N16", "W5", "K16", "W19", "S16", "C19")),
            (("putback4224-30",), ("C20", "S17", "W20", "K17", "W6", "N17", "L14")),
            (("apply4224", "--rate30"), ("check", "L13", "N16", "W5", "K16", "W19", "S16", "C19")),
            (("apply4224-30", "--rate300"), ("check", "L13", "N16", "W5", "K16", "WR19", "S16", "C19")),
            (("putback4224-30", "--rate300"), ("C20", "S17", "WR20", "K17", "W6", "N17", "L14")),
            (("apply4224-30", "--no-meta"), ("check", "L13", "N16", "W5", "K16", "WN19", "S16", "C19")),
            (("putback4224-30", "--no-meta"), ("C20", "S17", "WN20", "K17", "W6", "N17", "L14")),
            (("apply30", "--no-screen"), ("check", "L13", "O5", "L16", "O19")),
            (("apply30", "--nr-off"), ("check", "L13", "O5", "L16", "O19", "S16", "C19", "V16", "Y16")),
        )
        for args, expected in cases:
            r = _run_apply(*args, "--dry-run")
            self.assertEqual(r.returncode, 0, (args, r.stdout[-300:], r.stderr[-300:]))
            self.assertEqual(tuple(_plan_steps(r.stdout)), expected, args)

        for bad in (
            ("apply30", "--rate300"),
            ("apply4224-30", "--si"),
            ("apply30", "--si", "--no-meta"),
            ("applypal25", "--rate30"),
            ("apply4224pal25", "--rate30"),
        ):
            r = _run_apply(*bad, "--dry-run")
            self.assertNotEqual(r.returncode, 0, bad)

    def test_kit_options_and_launchers(self):
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        by_args = {tuple(a["args"]): a for a in ko["actions"]}
        for args in (("apply30",), ("putback30",), ("apply4224-30",), ("putback4224-30",)):
            self.assertIn(args, by_args, args)
        for apply_args in (("apply30",), ("apply4224-30",)):
            self.assertIn("OFFLINE-EMULATED ONLY", by_args[apply_args]["text"])

        for stem in (
            "open_gate_apply_30p",
            "open_gate_putback_30p",
            "open_gate_apply_4224x2816_30p",
            "open_gate_putback_4224x2816_30p",
        ):
            mac = ROOT / "macos" / f"{stem}.command"
            win = ROOT / "windows" / f"{stem}.cmd"
            self.assertTrue(mac.is_file(), mac)
            self.assertTrue(win.is_file(), win)
            self.assertTrue(os.access(mac, os.X_OK), f"{mac} is not executable")
            self.assertIn("OFFLINE-EMULATED ONLY", mac.read_text(encoding="utf8"))
            self.assertIn("OFFLINE-EMULATED ONLY", win.read_text(encoding="utf8"))

    def test_elf_static_audit_all_16_libs(self):
        for step in STEPS_30:
            name, _, _ = zv_run.WRITE_STEPS[step]
            _audit_aarch64_elf((zv_run.S3 / name).read_bytes(), step)


if __name__ == "__main__":
    unittest.main()
