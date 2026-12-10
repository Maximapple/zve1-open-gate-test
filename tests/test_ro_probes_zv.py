"""Offline ELF, Unicorn syscall-safety, and CT6 lifecycle tests for read-only probes (am36, vs36)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(ROOT / "contrib/zv-e1/ro_probes"))
import zv_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402
import build_ro_probes as RP  # noqa: E402

PROBE_STEPS = ("am36", "vs36")
PROBE_FORMS = ("aspect-markers-probe", "var-shutter-probe")


def _fw_dev() -> Path | None:
    raw = (os.environ.get("ZV_FW_DEV") or os.environ.get("ZVE1_FW_DEV") or "").strip()
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_dir() else None


class ReadOnlyProbesTests(unittest.TestCase):
    def test_libraries_pinned_unique_levels_and_readonly_registry(self):
        lower = set()
        for step in PROBE_STEPS:
            self.assertIn(step, zv_run.WRITE_STEPS)
            self.assertIn(step, zv_run.READONLY_STEPS)
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertNotIn(name.lower(), lower)
            lower.add(name.lower())
            p = zv_run.S3 / name
            self.assertTrue(p.is_file(), step)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), RP.MAX_SO_BYTES, step)
            self.assertEqual(c.sha256(raw), sha, step)
            for pat in RP.LEAK_PATTERNS:
                self.assertNotIn(pat, raw, (step, pat))

        vals = [zv_run.LEVELS[k] for k in zv_run.WRITE_STEPS]
        self.assertEqual(len(vals), len(set(vals)))
        self.assertEqual(zv_run.LEVELS["am36"], 8436)
        self.assertEqual(zv_run.LEVELS["vs36"], 8536)

    def test_forms_launchers_and_kit_options(self):
        self.assertEqual(zv_apply.STEPS["aspect-markers-probe"], ("am36",))
        self.assertEqual(zv_apply.STEPS["var-shutter-probe"], ("vs36",))
        for form, step in zip(PROBE_FORMS, PROBE_STEPS):
            self.assertIn(form, zv_apply.READONLY_FORMS)
            self.assertIn(step, zv_apply.CUSTOM_OWN_CHECK)
            self.assertEqual(zv_apply.plan_for(zv_apply.STEPS[form], False), (step,))

        for name in ("aspect_markers_probe", "var_shutter_probe"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        for form in PROBE_FORMS:
            self.assertIn((form,), args)

    def test_dry_run_and_selftest_apply_and_runner(self):
        for form in PROBE_FORMS:
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "zv_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-300:], r.stderr[-300:]))

        for step in PROBE_STEPS:
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "zv_run.py"), step, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (step, flag, r.stdout[-300:], r.stderr[-300:]))

    def test_static_elf_audit_zero_write_syscalls(self):
        st_am = RP.static_elf_audit(zv_run.S3 / "libJit_zv_am36.so", [])
        st_vs = RP.static_elf_audit(zv_run.S3 / "libJit_zv_vs36.so", ["libsencore.so"])
        self.assertEqual(st_am["svc_count"], 1)
        self.assertEqual(st_vs["svc_count"], 1)

    def test_unicorn_readonly_execution_and_zero_writes(self):
        fw_dev = _fw_dev()
        if fw_dev is not None:
            appfw_raw = (fw_dev / "nflasha15_unpacked/lib/appFw.so").read_bytes()
            cpapp_raw = (fw_dev / "nflasha8_unpacked/cpapp-b.bin").read_bytes()
            self.assertEqual(c.sha256(appfw_raw), RP.APPFW_SHA256)
            self.assertEqual(c.sha256(cpapp_raw), RP.CPAPP_SHA256)
        else:
            appfw_raw = None
            cpapp_raw = None

        app_mem = RP.build_sim_appfw(appfw_raw)
        cp_mem = RP.build_sim_cpapp(cpapp_raw)
        app_snap = bytes(app_mem)
        cp_snap = bytes(cp_mem)

        for step, marker in (
            ("am36", "read-only 16-ratio aspect markers probe complete"),
            ("vs36", "read-only variable shutter probe complete"),
        ):
            so_path = zv_run.S3 / zv_run.WRITE_STEPS[step][0]
            txt, audit = RP.emulate_probe_elf(so_path, app_mem, cp_ram=cp_mem)
            self.assertIn(f"== level 36 verdict: READY: {marker}", txt)
            self.assertIn("== done, bytes written before this line:", txt)
            self.assertEqual(audit["pwrite64"], 0)
            self.assertTrue(all((f & 3) == 0 for f in audit["devmem_flags"]))
            self.assertTrue(all((f & 3) == 0 for f in audit["procmem_flags"]))
            self.assertTrue(all(d == 0 for d in audit["dma_dirs"]))
            self.assertTrue(all((p & 2) == 0 for p, _, _, _ in audit["mmap"]))
            non_res_opens = [(p, f) for p, f in audit["openat"] if p != "/tmp_wbshd/readcheck_result.txt"]
            self.assertTrue(all((f & 3) == 0 for _, f in non_res_opens), non_res_opens)
            self.assertEqual(bytes(app_mem), app_snap)
            self.assertEqual(bytes(cp_mem), cp_snap)

            # Dirty guard returns NOT READY with 0 writes
            txt_bad, audit_bad = RP.emulate_probe_elf(so_path, app_mem, cp_ram=cp_mem, dirty_guard_va=0x25156D8)
            self.assertIn("== level 36 verdict: NOT READY:", txt_bad)
            self.assertEqual(audit_bad["pwrite64"], 0)


if __name__ == "__main__":
    unittest.main()
