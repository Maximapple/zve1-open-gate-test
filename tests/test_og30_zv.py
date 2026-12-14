"""Offline tests for ZV-E1 2.02 29.97p (30p) Open Gate steps, designs, headers, ELFs, plans, and launchers."""
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DESIGNS = ROOT / "windows/tools/modding/designs"
HEADERS = CT6 / "helper"

sys.path.insert(0, str(CT6))
import ct1_common as c  # noqa: E402
import zv_apply  # noqa: E402
import zv_run  # noqa: E402

STEPS_30 = (
    "TO5", "TO6", "TO19", "TO20", "TON19", "TON20", "TOI19", "TOI20",
    "TW5", "TW6", "TW19", "TW20", "TWN19", "TWN20", "TWR19", "TWR20",
)
SENSOR_STEPS_30 = ("TO5", "TO6", "TW5", "TW6")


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
    if label in SENSOR_STEPS_30:
        assert needed == ["libsencore.so"], f"{label}: unexpected DT_NEEDED={needed}"
    else:
        assert needed == [], f"{label}: unexpected DT_NEEDED={needed}"
    assert all(x == 0 for x in init_array), f"{label}: non-zero pre-reloc .init_array"
    init_va = dt[25][0]
    init_sz = dt[27][0]
    rel_map = {r_off: r_add for r_off, r_info, r_add in relas if (r_info & 0xFFFFFFFF) == 1027}
    assert any((init_va + off) in rel_map for off in range(0, init_sz, 8)), f"{label}: no .init_array reloc"


class Og30ZvOffline(unittest.TestCase):
    def test_steps_pinned_distinct_case_insensitive_and_under_limit(self):
        lower_names = {v[0].lower() for k, v in zv_run.WRITE_STEPS.items() if k not in STEPS_30}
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

    def test_levels_unique_and_split_step_handles_multi_letter_prefixes(self):
        used = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(set(used)), len(used))
        self.assertEqual(zv_run._split_step("TO5"), ("TO", "5"))
        self.assertEqual(zv_run._split_step("TON19"), ("TON", "19"))
        self.assertEqual(zv_run._split_step("TOI20"), ("TOI", "20"))
        self.assertEqual(zv_run._split_step("TWR19"), ("TWR", "19"))

    def test_sensor_designs_and_headers_merge_all_four_ntsc_modes(self):
        for design_name, hdr_name in (
            ("ogsq_zv_30_v1.json", "expected_sites_ogsq_zv_30_v1.h"),
            ("ogh2816_zv_30_v1.json", "expected_sites_ogh2816_zv_30_v1.h"),
        ):
            d = json.loads((DESIGNS / design_name).read_text(encoding="utf8"))
            self.assertEqual(d["modes"], ["0x8c0", "0x28c0", "0x820", "0x2820"])
            self.assertEqual(d["hz_flag"], 0)
            self.assertEqual(len(d["stored_records"]), 4)
            self.assertEqual(len(d["patches"]), 78)
            hdr = (HEADERS / hdr_name).read_text(encoding="utf8")
            self.assertIn("#define N_RECS 4", hdr)
            self.assertIn("#define REC_VARIANTS 1", hdr)

    def test_encoder_designs_cover_24_25_30_and_do_not_overlap_hevc25(self):
        designs = {}
        for jname, want_descs in (
            ("ogfile2560_hs_s_zv_v3", 43),
            ("ogfile2560_hs_s_zv_v3nm", 43),
            ("ogfilesi2560_zv_v2", 6),
            ("ogfile4224_zv_v2", 43),
            ("ogfile4224nm_zv_v2", 43),
            ("ogfile4224r300_zv_v2", 43),
        ):
            d = json.loads((DESIGNS / f"{jname}.json").read_text(encoding="utf8"))
            designs[jname] = d
            self.assertEqual(d["rates"], ["23.98p", "25p", "29.97p"])
            self.assertEqual(len(d["descriptors"]), want_descs, jname)
            self.assertTrue((HEADERS / f"expected_mp_{jname}.h").is_file(), jname)

        si_patches = designs["ogfilesi2560_zv_v2"]["patches"]
        for other_name, other in designs.items():
            if other_name == "ogfilesi2560_zv_v2":
                continue
            for p in si_patches:
                a0, an = int(p["file_off"], 16), len(p["old"]) // 2
                for q in other["patches"]:
                    if p["binary"] != q["binary"]:
                        continue
                    b0, bn = int(q["file_off"], 16), len(q["old"]) // 2
                    if a0 < b0 + bn and b0 < a0 + an:
                        self.assertEqual(p["binary"], "libmpr.so", (other_name, p, q))
                        self.assertEqual((a0, p["old"], p["new"]), (b0, q["old"], q["new"]))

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
            (("apply30",), ("check", "L13", "TO5", "L16", "TO19", "S16", "C19")),
            (("putback30",), ("C20", "S17", "TO20", "L17", "TO6", "L14")),
            (("apply30", "--putback"), ("C20", "S17", "TO20", "L17", "TO6", "L14")),
            (("apply", "--rate30"), ("check", "L13", "TO5", "L16", "TO19", "S16", "C19")),
            (("apply", "--30p"), ("check", "L13", "TO5", "L16", "TO19", "S16", "C19")),
            (("putback", "--30"), ("C20", "S17", "TO20", "L17", "TO6", "L14")),
            (("apply30", "--no-meta"), ("check", "L13", "TO5", "L16", "TON19", "S16", "C19")),
            (("putback30", "--no-meta"), ("C20", "S17", "TON20", "L17", "TO6", "L14")),
            (("apply30", "--si"), ("check", "L13", "TO5", "L16", "TO19", "TOI19", "S16", "C19")),
            (("putback30", "--si"), ("C20", "S17", "TOI20", "TO20", "L17", "TO6", "L14")),
            (("apply30", "--no-screen"), ("check", "L13", "TO5", "L16", "TO19")),
            (("apply30", "--nr-off"), ("check", "L13", "TO5", "L16", "TO19", "S16", "C19", "V16", "Y16")),
            (("apply4224-30",), ("check", "L13", "N16", "TW5", "K16", "TW19", "S16", "C19")),
            (("putback4224-30",), ("C20", "S17", "TW20", "K17", "TW6", "N17", "L14")),
            (("apply4224_30",), ("check", "L13", "N16", "TW5", "K16", "TW19", "S16", "C19")),
            (("putback4224_30",), ("C20", "S17", "TW20", "K17", "TW6", "N17", "L14")),
            (("apply4224_30", "--putback"), ("C20", "S17", "TW20", "K17", "TW6", "N17", "L14")),
            (("apply4224", "--rate30"), ("check", "L13", "N16", "TW5", "K16", "TW19", "S16", "C19")),
            (("apply4224", "--30p"), ("check", "L13", "N16", "TW5", "K16", "TW19", "S16", "C19")),
            (("apply4224_30", "--rate300"), ("check", "L13", "N16", "TW5", "K16", "TWR19", "S16", "C19")),
            (("putback4224_30", "--rate300"), ("C20", "S17", "TWR20", "K17", "TW6", "N17", "L14")),
            (("apply4224_30", "--no-meta"), ("check", "L13", "N16", "TW5", "K16", "TWN19", "S16", "C19")),
            (("putback4224_30", "--no-meta"), ("C20", "S17", "TWN20", "K17", "TW6", "N17", "L14")),
        )
        for args, expected in cases:
            r = _run_apply(*args, "--dry-run")
            self.assertEqual(r.returncode, 0, (args, r.stdout[-300:], r.stderr[-300:]))
            self.assertEqual(tuple(_plan_steps(r.stdout)), expected, args)

        for bad in (
            ("apply30", "--rate300"),
            ("apply4224_30", "--si"),
            ("apply4224_30", "--rate300", "--no-meta"),
            ("apply30", "--si", "--no-meta"),
            ("applypal25", "--rate30"),
            ("apply4224pal25", "--rate30"),
        ):
            r = _run_apply(*bad, "--dry-run")
            self.assertNotEqual(r.returncode, 0, bad)

    def test_kit_options_and_launchers(self):
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        by_args = {tuple(a["args"]): a for a in ko["actions"]}
        for args in (("apply30",), ("putback30",), ("apply4224_30",), ("apply4224_30", "--rate300"), ("putback4224_30",)):
            self.assertIn(args, by_args, args)
        for apply_args in (("apply30",), ("apply4224_30",), ("apply4224_30", "--rate300")):
            self.assertIn("OFFLINE-EMULATED ONLY", by_args[apply_args]["text"])

        for stem in (
            "open_gate_apply_30p",
            "open_gate_putback_30p",
            "open_gate_apply_4224x2816_30p",
            "open_gate_putback_4224x2816_30p",
            "open_gate_apply_4224x2816_30p_300mbps",
            "open_gate_putback_4224x2816_30p_300mbps",
        ):
            mac = ROOT / "macos" / f"{stem}.command"
            win = ROOT / "windows" / f"{stem}.cmd"
            self.assertTrue(mac.is_file(), mac)
            self.assertTrue(win.is_file(), win)
            self.assertTrue(os.access(mac, os.X_OK), f"{mac} is not executable")
        for stem in ("open_gate_apply_30p", "open_gate_apply_4224x2816_30p", "open_gate_apply_4224x2816_30p_300mbps"):
            self.assertIn("OFFLINE-EMULATED ONLY", (ROOT / "macos" / f"{stem}.command").read_text(encoding="utf8"))
            self.assertIn("OFFLINE-EMULATED ONLY", (ROOT / "windows" / f"{stem}.cmd").read_text(encoding="utf8"))

    def test_elf_static_audit_all_libs(self):
        for step in STEPS_30:
            name, _, _ = zv_run.WRITE_STEPS[step]
            _audit_aarch64_elf((zv_run.S3 / name).read_bytes(), step)


if __name__ == "__main__":
    unittest.main()
