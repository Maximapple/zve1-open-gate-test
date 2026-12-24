# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import zv_apply  # noqa: E402   (adds the CT1 folder to the path)
import ct1_common as c  # noqa: E402
import zv_run  # noqa: E402


class Burst80Step(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        for step in ("W16", "W17", "T17"):
            name, sha, _ = zv_run.WRITE_STEPS[step]
            self.assertEqual(c.sha256((zv_run.S3 / name).read_bytes()), sha, step)

    def test_forms(self):
        self.assertEqual(zv_apply.STEPS["burst80"], ("W16",))
        self.assertEqual(zv_apply.STEPS["burst80-putback"], ("W17", "T17"))

    def test_the_step_that_wrote_the_saved_table_cannot_be_applied(self):
        self.assertNotIn("T16", zv_run.WRITE_STEPS)
        self.assertFalse([k for k, v in zv_apply.STEPS.items() if "T16" in v])

    def test_the_new_step_writes_six_pointers_and_no_saved_byte(self):
        import json
        d = json.loads((ROOT / "windows/tools/modding/designs/burst80_zv_v2.json").read_text(encoding="utf-8"))
        self.assertEqual([int(s["ram_address"], 16) for s in d["sites"]], [0x10E0EC4 + 4 * k for k in range(6)])
        self.assertEqual([int.from_bytes(bytes.fromhex(s["old"]), "little") for s in d["sites"]], [0x1A08998 + 16 * (k // 2) + k % 2 for k in range(6)])
        self.assertEqual({s["new"] for s in d["sites"]}, {"b83d4900"})                       # 0x493db8
        reader = next(bytes.fromhex(g["bytes"]) for g in d["guards"] if g["ram_address"] == "0x493db4")
        self.assertEqual(reader[4], 80)                                                      # the byte there, checked before anything is written
        head = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_burst80_zv_v2.h").read_text(encoding="ascii")
        self.assertIn("build " + d["build_id"], head)
        self.assertEqual({zv_run.STEP_BUILD["W16"], zv_run.STEP_BUILD["W17"]}, {d["build_id"]})

    def test_a_library_with_another_build_is_not_accepted(self):
        text = "readcheck 1 level 16\n== level 16: apply the words of burst80_zv_v2\nbuild %s\nDONE: every site holds the target bytes (apply)\n== done\n"
        was, zv_run.WHICH = zv_run.WHICH, "W16"
        try:
            self.assertTrue(zv_run.write_result((text % zv_run.STEP_BUILD["W16"]).encode())["s3"]["ok"])
            self.assertFalse(zv_run.write_result((text % ("0" * 32)).encode())["s3"]["ok"])
        finally:
            zv_run.WHICH = was

    def test_header_of_the_earlier_step_changes_only_the_first_interval_of_each_category(self):
        text = (ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_burst80_zv_v1.h").read_text(encoding="ascii")
        block = text.split("ram_words[] = {")[1].split("};")[0]            # the three changed words, not the guards
        rows = [l for l in block.splitlines() if l.strip().startswith("{ 0x")]
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertIn("0x64, 0x64", r)       # stock 100 ms
            self.assertIn("0x50, 0x50", r)       # new 80 ms

    def test_launchers_exist(self):
        for name in ("burst80_apply", "burst80_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())


if __name__ == "__main__":
    unittest.main()
